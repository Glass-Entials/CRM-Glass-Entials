"""Accounts extensions sharing root `model.db` (ADR-005-A1) with isolated runtime plugins."""

import os
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect

from model import db

# Independent Accounts runtime extensions (never shared with CRM's Flask app)
acc_login_manager = LoginManager()
acc_csrf = CSRFProtect()
acc_limiter = Limiter(
    key_func=get_remote_address,
    storage_uri=os.environ.get("ACCOUNTS_REDIS_URL")
    or os.environ.get("REDIS_URL")
    or "memory://",
    default_limits=["1000 per day", "300 per hour"],
)
acc_migrate = Migrate(directory=os.path.join(os.path.dirname(__file__), "migrations"))

__all__ = [
    "db",
    "acc_login_manager",
    "acc_csrf",
    "acc_limiter",
    "acc_migrate",
]
