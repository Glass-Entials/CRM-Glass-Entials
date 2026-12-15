"""Standalone WSGI entrypoint for GlassEntials Accounts Portal."""

import os
from dotenv import load_dotenv

from accounts.app import create_app

_project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
load_dotenv(os.path.join(_project_root, ".env"))

application = create_app()
app = application
