"""Centralized Accounts rate-limiting helpers wrapping `acc_limiter`.

Uses the single shared `accounts.extensions.acc_limiter` instance initialized once
by `accounts.app.create_app()` (never re-initializing Flask-Limiter) and hashes
user-supplied identifiers before building Redis/memory counter keys so no
credentials, emails, phone numbers, or org codes leak into limiter storage.
"""

from __future__ import annotations

import hashlib
import hmac
from types import MappingProxyType
from typing import Callable, Iterable, Optional

from flask import current_app, g, has_app_context, has_request_context, request
from flask_login import current_user
from flask_limiter.util import get_remote_address

from accounts.config import is_accounts_production_mode
from accounts.extensions import acc_limiter
from model import AccUser

# Configurable Flask config keys -> safe default limits (`SECURITY_MODEL.md` Section 2.2)
DEFAULT_RATE_LIMITS: MappingProxyType[str, str] = MappingProxyType(
    {
        "ACCOUNTS_RL_LOGIN": "10 per minute",
        "ACCOUNTS_RL_OTP_REQUEST": "5 per hour",
        "ACCOUNTS_RL_ORG_CODE_LOOKUP": "5 per minute",
        "ACCOUNTS_RL_SWITCH_ORG": "30 per minute",
        "ACCOUNTS_RL_API_DEFAULT": "60 per minute",
    }
)


def _hash_identifier(raw_value: str) -> str:
    """Keyed digest so sensitive identifiers never appear plaintext in limiter keys."""
    normalized = str(raw_value or "").strip().lower().encode("utf-8")
    secret = ""
    if has_app_context():
        secret = str(
            current_app.config.get("ACCOUNTS_OTP_HMAC_SECRET")
            or current_app.config.get("ACCOUNTS_SECRET_KEY")
            or ""
        )
    if secret:
        digest = hmac.new(secret.encode("utf-8"), b"acc_rl:" + normalized, hashlib.sha256).hexdigest()
    else:
        digest = hashlib.sha256(b"acc_rl:" + normalized).hexdigest()
    return digest[:24]


def ip_rate_limit_key() -> str:
    """Client IP scope key (never contains secrets/PII)."""
    ip = get_remote_address() if has_request_context() else None
    return f"ip:{ip or 'unknown'}"


def user_rate_limit_key() -> str:
    """Hashed authenticated `AccUser.id` scope key (evaluated safely in `before_request`).

    Falls back cleanly to IP scope when unauthenticated, non-`AccUser`, or inactive.
    Never trusts client-supplied headers, query params, or payload user IDs.
    """
    acc_user = getattr(g, "current_acc_user", None)
    if not isinstance(acc_user, AccUser):
        try:
            candidate = current_user._get_current_object() if has_request_context() else None
        except Exception:
            candidate = None
        if (
            has_request_context()
            and getattr(current_user, "is_authenticated", False)
            and isinstance(candidate, AccUser)
        ):
            acc_user = candidate
        else:
            acc_user = None

    uid = getattr(acc_user, "id", None) if acc_user is not None else None
    is_active = bool(getattr(acc_user, "is_active", False)) if acc_user is not None else False
    if uid is not None and is_active:
        return f"usr:{_hash_identifier(f'uid:{int(uid)}')}"
    return ip_rate_limit_key()


def account_rate_limit_key(
    field_names: Iterable[str] = ("email", "identifier", "phone", "phone_e164", "unique_code"),
) -> str:
    """Hashed identifier + IP scope key reading JSON or form payload without leaking PII."""
    ip = get_remote_address() if has_request_context() else None
    raw_identifier = ""
    if has_request_context():
        payload = request.get_json(silent=True) if request.is_json else None
        for fname in field_names:
            val = None
            if isinstance(payload, dict) and payload.get(fname):
                val = payload.get(fname)
            elif request.form and request.form.get(fname):
                val = request.form.get(fname)
            if isinstance(val, str) and val.strip():
                raw_identifier = val.strip()
                break
    if not raw_identifier:
        return f"ip:{ip or 'unknown'}"
    return f"acct:{_hash_identifier(raw_identifier)}:ip:{ip or 'unknown'}"


def get_configured_rate_limit(config_key: str, default_limit: Optional[str] = None) -> str:
    """Resolve runtime-configurable limit string from `current_app.config`."""
    fallback = default_limit or DEFAULT_RATE_LIMITS.get(config_key, "60 per minute")
    if has_app_context():
        configured = str(current_app.config.get(config_key) or "").strip()
        if configured:
            return configured
    return fallback


def validate_rate_limit_config(
    config_mapping: dict,
    *,
    require_persistent_storage_in_prod: bool = True,
) -> None:
    """Validate isolated Accounts limiter namespace & production storage backend."""
    prefix = str(config_mapping.get("RATELIMIT_KEY_PREFIX") or "").strip()
    if not prefix or not prefix.startswith("accounts_"):
        raise RuntimeError(
            "RATELIMIT_KEY_PREFIX must use an explicit 'accounts_*' namespace."
        )

    storage_uri = str(config_mapping.get("RATELIMIT_STORAGE_URI") or "").strip()
    if not storage_uri:
        raise RuntimeError("RATELIMIT_STORAGE_URI must not be empty.")

    if is_accounts_production_mode(config_mapping) and require_persistent_storage_in_prod:
        if storage_uri.lower().startswith("memory://"):
            raise RuntimeError(
                "Production Accounts rate limiting requires persistent Redis storage (REDIS_URL / ACCOUNTS_REDIS_URL)."
            )


def _select_key_func(scope: str) -> Callable[[], str]:
    normalized = str(scope or "ip").strip().lower()
    if normalized == "account":
        return account_rate_limit_key
    if normalized == "user":
        return user_rate_limit_key
    if normalized == "ip":
        return ip_rate_limit_key
    raise ValueError(f"Unsupported rate-limit scope '{scope}'.")


def acc_rate_limit(
    config_key: str,
    *,
    default_limit: Optional[str] = None,
    scope: str = "ip",
    methods: Optional[tuple[str, ...]] = None,
):
    """Apply configurable rate limit using existing `acc_limiter` without re-init."""
    key_fn = _select_key_func(scope)
    return acc_limiter.limit(
        limit_value=lambda: get_configured_rate_limit(config_key, default_limit),
        key_func=key_fn,
        methods=list(methods) if methods else None,
    )


def limit_by_ip(config_key: str, *, default_limit: Optional[str] = None):
    return acc_rate_limit(config_key, default_limit=default_limit, scope="ip")


def limit_by_account(config_key: str, *, default_limit: Optional[str] = None):
    return acc_rate_limit(config_key, default_limit=default_limit, scope="account")


def limit_by_user(config_key: str, *, default_limit: Optional[str] = None):
    return acc_rate_limit(config_key, default_limit=default_limit, scope="user")
