"""Shared test helpers for isolated Accounts Phase 1 tests."""

import sys
from pathlib import Path

_PROJECT_ROOT = str(Path(__file__).resolve().parents[2])
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)


def make_test_accounts_app(db_uri: str = "sqlite:///:memory:", extra_config: dict | None = None):
    """Build an isolated Accounts Flask app backed by a local test DB."""
    from accounts.app import create_app

    cfg = {
        "TESTING": True,
        "ACCOUNTS_ENV": "testing",
        "SQLALCHEMY_DATABASE_URI": db_uri,
        "ACCOUNTS_SECRET_KEY": "test-accounts-secret-key-not-for-production",
        "ACCOUNTS_OTP_HMAC_SECRET": "test-accounts-otp-hmac-secret-not-for-prod",
        "CRM_ACCOUNTS_HANDOFF_SECRET": "test-crm-accounts-handoff-secret-not-prod",
        "SESSION_COOKIE_SECURE": False,
        "WTF_CSRF_ENABLED": True,
    }
    if extra_config:
        cfg.update(extra_config)
    return create_app(cfg)
