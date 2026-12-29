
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
PREVIOUS_PIP_FREEZE="$(mktemp /tmp/crm-pip-freeze.XXXXXX)"

# Snapshot currently working Python environment before deployment.
./venv/bin/python -m pip freeze > "$PREVIOUS_PIP_FREEZE"

git pull --ff-only origin main
NEW_COMMIT="$(git rev-parse HEAD)"

rollback() {
  local exit_code=$?
  trap - ERR

  echo "Deployment failed; rolling back code to $PREVIOUS_COMMIT"

  git reset --hard "$PREVIOUS_COMMIT" || true

  echo "Restoring previous Python package versions..."
  ./venv/bin/python -m pip install -r "$PREVIOUS_PIP_FREEZE" || true

  systemctl restart accounts.service || true
  systemctl restart crm.service || true

  rm -f "$PREVIOUS_PIP_FREEZE"
  exit "$exit_code"
}

trap rollback ERR

if [[ "$PREVIOUS_COMMIT" == "$NEW_COMMIT" ]]; then
  echo "Already up to date: $NEW_COMMIT"
fi

./venv/bin/python -m pip install -r requirements.txt
./venv/bin/python -m compileall -q app.py accounts routes services utils

# Database migrations are intentionally NOT run automatically.
systemctl restart accounts.service
systemctl restart crm.service

sleep 5

echo "Checking Accounts health..."
curl --fail --silent --show-error \
  -H "Host: accounts.glassentials.in" \
  -H "X-Forwarded-Proto: https" \
  http://127.0.0.1:8002/health

echo "Checking CRM health..."
curl --fail --silent --show-error \
  -H "Host: glassentials.in" \
  -H "X-Forwarded-Proto: https" \
  http://127.0.0.1:8000/health

trap - ERR
rm -f "$PREVIOUS_PIP_FREEZE"

echo "Deployment successful: $NEW_COMMIT"
