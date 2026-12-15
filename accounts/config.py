"""Independent configuration & fail-closed validation for GlassEntials Accounts."""

import os
from datetime import timedelta
from urllib.parse import urlparse


_WEAK_SECRET_VALUES = {
    "",
    "secret",
    "secret123",
    "dev",
    "dev-secret",
    "changeme",
    "change-me",
    "test",
    "password",
}

_REQUIRED_PROD_SECRETS = (
    "ACCOUNTS_SECRET_KEY",
    "ACCOUNTS_OTP_HMAC_SECRET",
    "CRM_ACCOUNTS_HANDOFF_SECRET",
)

_MIN_PROD_SECRET_LENGTH = 32


def is_accounts_production_mode(config_mapping=None) -> bool:
    """Return True when Accounts is configured to run in production mode."""
    source = config_mapping or os.environ
    env_val = str(
        source.get("ACCOUNTS_ENV")
        or source.get("FLASK_ENV")
        or os.environ.get("ACCOUNTS_ENV")
        or os.environ.get("FLASK_ENV")
        or "development"
    )
    return env_val.strip().lower() == "production"


def _default_dev_db_uri() -> str:
    """Safe isolated local SQLite URI for development (never live production DB)."""
    accounts_dir = os.path.abspath(os.path.dirname(__file__))
    project_root = os.path.dirname(accounts_dir)
    var_dir = os.path.join(project_root, "var")
    os.makedirs(var_dir, exist_ok=True)
    db_path = os.path.join(var_dir, "accounts_dev.db").replace("\\", "/")
    return f"sqlite:///{db_path}"


def resolve_accounts_database_uri(env=None) -> str:
    """Resolve Accounts SQLAlchemy URI safely per ADR-005 without touching prod in dev."""
    source = env or os.environ
    explicit = str(source.get("ACCOUNTS_DATABASE_URL") or "").strip()
    if explicit:
        return explicit

    shared_db_url = str(source.get("DATABASE_URL") or "").strip()
    if shared_db_url:
        return shared_db_url

    if is_accounts_production_mode(source):
        return ""
    return _default_dev_db_uri()


def _validate_secret_value(name: str, value: str, *, prod_mode: bool) -> str:
    raw = str(value or "").strip()
    if not raw or raw.lower() in _WEAK_SECRET_VALUES:
        raise ValueError(f"{name} must be configured with a strong secret value.")
    if prod_mode and len(raw) < _MIN_PROD_SECRET_LENGTH:
        raise ValueError(
            f"{name} must be at least {_MIN_PROD_SECRET_LENGTH} characters in production."
        )
    return raw


def _validate_database_uri(uri: str, *, prod_mode: bool) -> str:
    raw = str(uri or "").strip()
    if not raw:
        raise ValueError("SQLALCHEMY_DATABASE_URI must be set before Accounts startup.")
    parsed = urlparse(raw)
    if not parsed.scheme or "://" not in raw:
        raise ValueError("SQLALCHEMY_DATABASE_URI is malformed.")
    scheme_lower = parsed.scheme.lower()
    if prod_mode and scheme_lower.startswith("sqlite"):
        raise ValueError("SQLite database URIs are forbidden in Accounts production mode.")
    allowed_prefixes = ("mysql", "sqlite", "postgresql")
    if not any(scheme_lower.startswith(prefix) for prefix in allowed_prefixes):
        raise ValueError("SQLALCHEMY_DATABASE_URI uses an unsupported database backend.")
    return raw


def validate_accounts_config(config_mapping: dict) -> None:
    """Fail-closed validation for Accounts configuration, secrets, DB, and cookies."""
    prod_mode = is_accounts_production_mode(config_mapping)
    testing = bool(config_mapping.get("TESTING", False))

    if prod_mode and testing:
        raise RuntimeError("TESTING=True is forbidden when production mode is enabled.")

    db_uri = _validate_database_uri(
        config_mapping.get("SQLALCHEMY_DATABASE_URI", ""), prod_mode=prod_mode
    )
    config_mapping["SQLALCHEMY_DATABASE_URI"] = db_uri

    cookie_name = str(config_mapping.get("SESSION_COOKIE_NAME") or "").strip()
    if cookie_name != "accounts_session":
        raise RuntimeError("SESSION_COOKIE_NAME must be locked to 'accounts_session'.")

    if config_mapping.get("SESSION_COOKIE_DOMAIN") is not None:
        raise RuntimeError("SESSION_COOKIE_DOMAIN must remain None (host-only cookie).")

    if prod_mode:
        resolved_secrets = {}
        for key_name in _REQUIRED_PROD_SECRETS:
            resolved_secrets[key_name] = _validate_secret_value(
                key_name, config_mapping.get(key_name, ""), prod_mode=True
            )

        crm_secret = str(os.environ.get("SECRET_KEY") or "").strip()
        if crm_secret and resolved_secrets["ACCOUNTS_SECRET_KEY"] == crm_secret:
            raise RuntimeError(
                "ACCOUNTS_SECRET_KEY must be distinct from CRM SECRET_KEY."
            )
        if (
            resolved_secrets["ACCOUNTS_OTP_HMAC_SECRET"]
            == resolved_secrets["ACCOUNTS_SECRET_KEY"]
        ):
            raise RuntimeError(
                "ACCOUNTS_OTP_HMAC_SECRET must be distinct from ACCOUNTS_SECRET_KEY."
            )
        if (
            resolved_secrets["CRM_ACCOUNTS_HANDOFF_SECRET"]
            == resolved_secrets["ACCOUNTS_SECRET_KEY"]
            or (
                crm_secret
                and resolved_secrets["CRM_ACCOUNTS_HANDOFF_SECRET"] == crm_secret
            )
        ):
            raise RuntimeError(
                "CRM_ACCOUNTS_HANDOFF_SECRET must be distinct from app SECRET_KEYs."
            )
        if not config_mapping.get("SESSION_COOKIE_SECURE", False):
            raise RuntimeError(
                "SESSION_COOKIE_SECURE must be True in Accounts production mode."
            )
    else:
        for key_name in _REQUIRED_PROD_SECRETS:
            val = str(config_mapping.get(key_name) or "").strip()
            if val:
                _validate_secret_value(key_name, val, prod_mode=False)

    config_mapping["SECRET_KEY"] = config_mapping.get("ACCOUNTS_SECRET_KEY")


class AccountsConfig:
    """Default configuration for the independent GlassEntials Accounts Flask app."""

    ACCOUNTS_ENV = os.environ.get(
        "ACCOUNTS_ENV", os.environ.get("FLASK_ENV", "development")
    )
    TESTING = False

    # Fail closed in production; non-production explicit local defaults allow safe boot/dev.
    _is_prod = is_accounts_production_mode({"ACCOUNTS_ENV": ACCOUNTS_ENV})
    ACCOUNTS_SECRET_KEY = os.environ.get("ACCOUNTS_SECRET_KEY") or (
        "" if _is_prod else "accounts-local-dev-secret-key-not-for-prod"
    )
    SECRET_KEY = ACCOUNTS_SECRET_KEY
    ACCOUNTS_OTP_HMAC_SECRET = os.environ.get("ACCOUNTS_OTP_HMAC_SECRET") or (
        "" if _is_prod else "accounts-local-dev-otp-hmac-key-not-for-prod"
    )
    CRM_ACCOUNTS_HANDOFF_SECRET = os.environ.get("CRM_ACCOUNTS_HANDOFF_SECRET") or (
        "" if _is_prod else "accounts-local-dev-handoff-key-not-for-prod"
    )

    SQLALCHEMY_DATABASE_URI = resolve_accounts_database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
    }

    # Strict session & cookie isolation from CRM (ADR-002)
    SESSION_COOKIE_NAME = "accounts_session"
    SESSION_COOKIE_DOMAIN = None
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = (
        True
        if _is_prod
        else os.environ.get("ACCOUNTS_SESSION_COOKIE_SECURE", "false").lower() == "true"
    )
    PERMANENT_SESSION_LIFETIME = timedelta(
        seconds=int(os.environ.get("ACCOUNTS_SESSION_LIFETIME", 28800))
    )
    WTF_CSRF_TIME_LIMIT = int(os.environ.get("WTF_CSRF_TIME_LIMIT", 28800))

    # Multi-layer CRM read-only guard switch (scoped exclusively to Accounts)
    ACCOUNTS_READONLY_CRM_GUARD = True
    MAX_CONTENT_LENGTH = int(os.environ.get("ACCOUNTS_MAX_CONTENT_LENGTH", 5 * 1024 * 1024))
    RATELIMIT_STORAGE_URI = (
        os.environ.get("ACCOUNTS_REDIS_URL")
        or os.environ.get("REDIS_URL")
        or "memory://"
    )
