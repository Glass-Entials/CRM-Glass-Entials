"""Standalone WSGI entrypoint for GlassEntials Accounts Portal."""

import os
from dotenv import load_dotenv

# Load project-root .env BEFORE importing accounts.app or accounts.config
# so environment-dependent Accounts configuration reads populated variables.
_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
load_dotenv(os.path.join(_project_root, ".env"))

from accounts.app import create_app  # noqa: E402

application = create_app()
app = application
