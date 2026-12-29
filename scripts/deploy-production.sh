#!/usr/bin/env bash
set -Eeuo pipefail

REPO_DIR="/var/www/CRM-Glass-Entials"
cd "$REPO_DIR"

if [[ -n "$(git status --porcelain)" ]]; then
  echo "ERROR: Production working tree is not clean; refusing deployment."
  git status --short
  exit 1
fi

git fetch origin main
git checkout main
PREVIOUS_COMMIT="$(git rev-parse HEAD)"
git pull --ff-only origin main
NEW_COMMIT="$(git rev-parse HEAD)"

if [[ "$PREVIOUS_COMMIT" == "$NEW_COMMIT" ]]; then
  echo "Already up to date: $NEW_COMMIT"
fi

rollback() {
  local exit_code=$?
  trap - ERR
  echo "Deployment failed; rolling back code to $PREVIOUS_COMMIT"
  git reset --hard "$PREVIOUS_COMMIT" || true
  ./venv/bin/python -m pip install -r requirements.txt || true
  systemctl restart accounts.service || true
  systemctl restart crm.service || true
  exit "$exit_code"
}
trap rollback ERR

./venv/bin/python -m pip install -r requirements.txt
./venv/bin/python -m compileall -q app.py accounts routes services utils

# Database migrations are intentionally NOT run automatically.
systemctl restart accounts.service
systemctl restart crm.service

sleep 5

curl --fail --silent --show-error \
  -H "Host: accounts.glassentials.in" \
  -H "X-Forwarded-Proto: https" \
  http://127.0.0.1:8002/health

curl --fail --silent --show-error \
  -H "Host: glassentials.in" \
  -H "X-Forwarded-Proto: https" \
  http://127.0.0.1:8000/health

trap - ERR
echo "Deployment successful: $NEW_COMMIT"
