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

SUPPORTED_CRM_ORG_SUSPENSION_POLICIES = (
    "pause_sync_allow_readonly",
    "pause_sync_lock_non_owners",
)

SUPPORTED_CRM_USER_DEACTIVATION_POLICIES = (
    "alert_only",
    "suspend_crm_memberships",
)

DEFAULT_CRM_STATUS_REVALIDATE_SECONDS = 30
MAX_CRM_STATUS_REVALIDATE_SECONDS = 300


def is_accounts_production_mode(config_mapping=None) -> bool:
    """Return True when Accounts is configured to run in production mode."""
    source = os.environ if config_mapping is None else config_mapping
    env_val = str(
        source.get("ACCOUNTS_ENV")
        or source.get("FLASK_ENV")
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
    """Resolve Accounts DB URI strictly from ACCOUNTS_DATABASE_URL or dev SQLite.

    Never inherits CRM's generic DATABASE_URL implicitly; production requires an
    explicit ACCOUNTS_DATABASE_URL (which may target shared crm_db when configured).
    """
    source = os.environ if env is None else env
    explicit = str(source.get("ACCOUNTS_DATABASE_URL") or "").strip()
    if explicit:
        return explicit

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

    org_susp_policy = (
        str(config_mapping.get("ACCOUNTS_CRM_ORG_SUSPENSION_POLICY") or "pause_sync_allow_readonly")
        .strip()
        .lower()
    )
    if org_susp_policy not in SUPPORTED_CRM_ORG_SUSPENSION_POLICIES:
        raise RuntimeError(
            f"Unsupported ACCOUNTS_CRM_ORG_SUSPENSION_POLICY '{org_susp_policy}'."
        )

    user_deact_policy = (
        str(config_mapping.get("ACCOUNTS_CRM_USER_DEACTIVATION_POLICY") or "alert_only")
        .strip()
        .lower()
    )
    if user_deact_policy not in SUPPORTED_CRM_USER_DEACTIVATION_POLICIES:
        raise RuntimeError(
            f"Unsupported ACCOUNTS_CRM_USER_DEACTIVATION_POLICY '{user_deact_policy}'."
        )

    raw_reval = config_mapping.get(
        "ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS",
        DEFAULT_CRM_STATUS_REVALIDATE_SECONDS,
    )
    if isinstance(raw_reval, bool):
        raise RuntimeError("ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS must be an integer.")
    try:
        reval_secs = int(raw_reval)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS must be an integer.") from exc
    if reval_secs < 0 or reval_secs > MAX_CRM_STATUS_REVALIDATE_SECONDS:
        raise RuntimeError(
            f"ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS must be between 0 and {MAX_CRM_STATUS_REVALIDATE_SECONDS}."
        )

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


def resolve_accounts_redis_uri(env=None) -> str:
    """Resolve Accounts rate-limiter storage URI preferring ACCOUNTS_REDIS_URL."""
    source = os.environ if env is None else env
    accounts_redis = str(source.get("ACCOUNTS_REDIS_URL") or "").strip()
    if accounts_redis:
        return accounts_redis
    shared_redis = str(source.get("REDIS_URL") or "").strip()
    if shared_redis:
        return shared_redis
    return "memory://"


def build_accounts_config(env=None) -> dict:
    """Evaluate environment-dependent Accounts configuration dynamically."""
    source = os.environ if env is None else env
    accounts_env = str(
        source.get("ACCOUNTS_ENV")
        or source.get("FLASK_ENV")
        or "development"
    )
    prod_mode = is_accounts_production_mode({"ACCOUNTS_ENV": accounts_env})

    secret_key = str(source.get("ACCOUNTS_SECRET_KEY") or "").strip() or (
        "" if prod_mode else "accounts-local-dev-secret-key-not-for-prod"
    )
    otp_hmac_secret = str(source.get("ACCOUNTS_OTP_HMAC_SECRET") or "").strip() or (
        "" if prod_mode else "accounts-local-dev-otp-hmac-key-not-for-prod"
    )
    handoff_secret = str(source.get("CRM_ACCOUNTS_HANDOFF_SECRET") or "").strip() or (
        "" if prod_mode else "accounts-local-dev-handoff-key-not-for-prod"
    )

    return {
        "ACCOUNTS_ENV": accounts_env,
        "TESTING": False,
        "ACCOUNTS_SECRET_KEY": secret_key,
        "SECRET_KEY": secret_key,
        "ACCOUNTS_OTP_HMAC_SECRET": otp_hmac_secret,
        "CRM_ACCOUNTS_HANDOFF_SECRET": handoff_secret,
        "CRM_ACCOUNTS_HANDOFF_SECRET_PREVIOUS": str(
            source.get("CRM_ACCOUNTS_HANDOFF_SECRET_PREVIOUS") or ""
        ).strip(),
        "ACCOUNTS_ACTIVATION_REQUEST_TTL_HOURS": int(
            source.get("ACCOUNTS_ACTIVATION_REQUEST_TTL_HOURS") or 168
        ),
        "ACCOUNTS_CRM_ORG_SUSPENSION_POLICY": (
            str(source.get("ACCOUNTS_CRM_ORG_SUSPENSION_POLICY") or "pause_sync_allow_readonly")
            .strip()
            .lower()
        ),
        "ACCOUNTS_CRM_USER_DEACTIVATION_POLICY": (
            str(source.get("ACCOUNTS_CRM_USER_DEACTIVATION_POLICY") or "alert_only")
            .strip()
            .lower()
        ),
        "ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS": int(
            source.get("ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS")
            if source.get("ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS") not in (None, "")
            else DEFAULT_CRM_STATUS_REVALIDATE_SECONDS
        ),
        "SQLALCHEMY_DATABASE_URI": resolve_accounts_database_uri(source),
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "SQLALCHEMY_ENGINE_OPTIONS": {
            "pool_pre_ping": True,
            "pool_recycle": 280,
        },
        "SESSION_COOKIE_NAME": "accounts_session",
        "SESSION_COOKIE_DOMAIN": None,
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": (
            True
            if prod_mode
            else str(source.get("ACCOUNTS_SESSION_COOKIE_SECURE") or "false").lower() == "true"
        ),
        "PERMANENT_SESSION_LIFETIME": timedelta(
            seconds=int(source.get("ACCOUNTS_SESSION_LIFETIME") or 28800)
        ),
        "WTF_CSRF_TIME_LIMIT": int(source.get("WTF_CSRF_TIME_LIMIT") or 28800),
        "ACCOUNTS_READONLY_CRM_GUARD": True,
        "MAX_CONTENT_LENGTH": int(
            source.get("ACCOUNTS_MAX_CONTENT_LENGTH") or (5 * 1024 * 1024)
        ),
        "RATELIMIT_STORAGE_URI": resolve_accounts_redis_uri(source),
        "RATELIMIT_KEY_PREFIX": (
            str(source.get("ACCOUNTS_RATELIMIT_KEY_PREFIX") or "").strip()
            or "accounts_rl"
        ),
        "ACCOUNTS_PUBLIC_BASE_URL": (
            str(source.get("ACCOUNTS_PUBLIC_BASE_URL") or "").strip().rstrip("/")
            or "https://accounts.glassentials.in"
        ),
        "ACCOUNTS_REQUIRE_MANDATORY_2FA": (
            str(source.get("ACCOUNTS_REQUIRE_MANDATORY_2FA") or "false").strip().lower()
            == "true"
        ),
        "ACCOUNTS_OTP_TTL_SECONDS": int(
            source.get("ACCOUNTS_OTP_TTL_SECONDS") or 600
        ),
        "ACCOUNTS_OTP_RESEND_COOLDOWN_SECONDS": int(
            source.get("ACCOUNTS_OTP_RESEND_COOLDOWN_SECONDS") or 60
        ),
        "ACCOUNTS_OTP_MAX_ATTEMPTS": int(
            source.get("ACCOUNTS_OTP_MAX_ATTEMPTS") or 5
        ),
        "ACCOUNTS_MAIL_SUPPRESS_SEND": (
            str(source.get("ACCOUNTS_MAIL_SUPPRESS_SEND") or "false").strip().lower()
            == "true"
        ),
        "ACCOUNTS_GOOGLE_CLIENT_ID": (
            str(
                source.get("ACCOUNTS_GOOGLE_CLIENT_ID")
                or source.get("GOOGLE_CLIENT_ID")
                or ""
            ).strip()
        ),
        "ACCOUNTS_GOOGLE_CLIENT_SECRET": (
            str(
                source.get("ACCOUNTS_GOOGLE_CLIENT_SECRET")
                or source.get("GOOGLE_CLIENT_SECRET")
                or ""
            ).strip()
        ),
        "ACCOUNTS_MICROSOFT_CLIENT_ID": (
            str(
                source.get("ACCOUNTS_MICROSOFT_CLIENT_ID")
                or source.get("MICROSOFT_CLIENT_ID")
                or ""
            ).strip()
        ),
        "ACCOUNTS_MICROSOFT_CLIENT_SECRET": (
            str(
                source.get("ACCOUNTS_MICROSOFT_CLIENT_SECRET")
                or source.get("MICROSOFT_CLIENT_SECRET")
                or ""
            ).strip()
        ),
        "ACCOUNTS_INVITE_TTL_HOURS": int(
            source.get("ACCOUNTS_INVITE_TTL_HOURS") or 72
        ),
        "ACCOUNTS_OWNER_INVITE_TTL_HOURS": int(
            source.get("ACCOUNTS_OWNER_INVITE_TTL_HOURS") or 168
        ),
    }


class AccountsConfig:
    """Default configuration for the independent GlassEntials Accounts Flask app."""

    locals().update(build_accounts_config())
