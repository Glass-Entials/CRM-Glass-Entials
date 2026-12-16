"""Append-only Accounts audit logging with secret redaction & transaction isolation.

Uses the existing Phase 1 `AccAuditLog` table (`acc_audit_log`) without modifying
database schema or CRM models.
"""

from __future__ import annotations

import re
from typing import Any, Optional

from flask import has_request_context, request
from sqlalchemy import event as _sa_event
from sqlalchemy.orm import Session

from model import AccAuditLog, db

_REDACTED = "[REDACTED]"

# Explicit allowlist for safe integer/label keys that would otherwise match
# substring checks (for example `token_version`).
_SAFE_AUDIT_KEYS: frozenset[str] = frozenset(
    {
        "token_version",
        "session_token_version",
        "user_token_version",
        "previous_token_version",
        "new_token_version",
    }
)

_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "otp",
    "cookie",
    "authorization",
    "api_key",
    "apikey",
    "private_key",
    "credential",
    "session_id",
    "accounts_session",
    "code_verifier",
    "signature",
    "hash",
)

_BEARER_OR_SECRET_VAL_RE = re.compile(
    r"(?i)\b(bearer\s+[A-Za-z0-9\-._~+/]+=*|accounts_session=[^;\s]+|session=[^;\s]+)"
)
_KV_SECRET_VAL_RE = re.compile(
    r"(?i)\b(password|passwd|secret|otp|token|cookie|authorization|code_verifier)\s*[:=]\s*[^\s,;]+"
)

_AUDIT_ORM_GUARD_ATTACHED = False


class AuditLogImmutableError(RuntimeError):
    """Raised whenever application code attempts to update or delete `AccAuditLog`."""


def _is_sensitive_key(key: Any) -> bool:
    if not isinstance(key, str):
        return False
    norm = key.strip().lower()
    if norm in _SAFE_AUDIT_KEYS:
        return False
    return any(tok in norm for tok in _SENSITIVE_KEY_TOKENS)


def redact_audit_text(value: Optional[str], *, max_length: int = 255) -> str:
    """Redact inline tokens, cookies, and secret key-value fragments from text."""
    text_val = str(value or "")
    text_val = _BEARER_OR_SECRET_VAL_RE.sub(_REDACTED, text_val)
    text_val = _KV_SECRET_VAL_RE.sub(lambda m: f"{m.group(1)}={_REDACTED}", text_val)
    if len(text_val) > max_length:
        return text_val[: max_length - 3] + "..."
    return text_val


def sanitize_audit_metadata(payload: Any) -> Any:
    """Recursively sanitize metadata dicts/lists so secrets/OTPs/tokens never persist."""
    if payload is None:
        return None
    if isinstance(payload, dict):
        cleaned = {}
        for k, v in payload.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                cleaned[key_str] = _REDACTED
            else:
                cleaned[key_str] = sanitize_audit_metadata(v)
        return cleaned
    if isinstance(payload, (list, tuple, set, frozenset)):
        return [sanitize_audit_metadata(item) for item in payload]
    if isinstance(payload, str):
        return redact_audit_text(payload, max_length=1024)
    if isinstance(payload, (int, float, bool)):
        return payload
    return redact_audit_text(str(payload), max_length=512)


def _request_client_context() -> tuple[Optional[str], Optional[str]]:
    if not has_request_context():
        return None, None
    ip = (request.remote_addr or "")[:45] or None
    ua_raw = request.headers.get("User-Agent") or ""
    ua = redact_audit_text(ua_raw, max_length=255) if ua_raw else None
    return ip, ua


def install_audit_immutability_guards() -> None:
    """Attach scoped append-only update/delete guards onto `AccAuditLog` and `db.session`."""
    global _AUDIT_ORM_GUARD_ATTACHED
    if _AUDIT_ORM_GUARD_ATTACHED:
        return

    @_sa_event.listens_for(AccAuditLog, "before_update")
    def _prevent_acc_audit_orm_update(mapper, connection, target):
        raise AuditLogImmutableError("AccAuditLog records are append-only and cannot be updated.")

    @_sa_event.listens_for(AccAuditLog, "before_delete")
    def _prevent_acc_audit_orm_delete(mapper, connection, target):
        raise AuditLogImmutableError("AccAuditLog records are append-only and cannot be deleted.")

    @_sa_event.listens_for(db.session, "do_orm_execute")
    def _prevent_acc_audit_bulk_mutation(execute_state):
        if not (execute_state.is_update or execute_state.is_delete):
            return
        mapper = execute_state.bind_mapper
        table_name = getattr(getattr(mapper, "persist_selectable", None), "name", None)
        if table_name == AccAuditLog.__tablename__:
            raise AuditLogImmutableError(
                "Bulk update/delete on AccAuditLog is forbidden (append-only audit trail)."
            )

    _AUDIT_ORM_GUARD_ATTACHED = True


install_audit_immutability_guards()


def record_audit_event(
    *,
    event_type: str,
    summary: str,
    acc_organization_id: Optional[int] = None,
    actor_acc_user_id: Optional[int] = None,
    actor_crm_user_id: Optional[int] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[Any] = None,
    meta: Optional[dict[str, Any]] = None,
    standalone: bool = True,
    session=None,
) -> AccAuditLog:
    """Write a redacted append-only `AccAuditLog` entry.

    Transaction safety contract:
    - When `standalone=True` (default for security denials / auth events): executes
      using an independent `Session(bind=db.engine)` so it NEVER commits unrelated
      dirty business objects on Flask's `db.session`, and survives caller aborts/rollbacks.
    - When `standalone=False`: adds to the caller's session (`session or db.session`)
      without calling `commit()`, so it commits or rolls back atomically with the
      enclosing business transaction.
    """
    install_audit_immutability_guards()
    ip_address, user_agent = _request_client_context()

    sanitized_entity_id = (
        redact_audit_text(str(entity_id), max_length=64)
        if entity_id is not None
        else None
    )
    entry = AccAuditLog(
        acc_organization_id=acc_organization_id,
        actor_acc_user_id=actor_acc_user_id,
        actor_crm_user_id=actor_crm_user_id,
        event_type=str(event_type or "security.event")[:80],
        entity_type=str(entity_type)[:80] if entity_type else None,
        entity_id=sanitized_entity_id,
        summary=redact_audit_text(summary, max_length=255),
        meta_json=sanitize_audit_metadata(meta) if meta is not None else None,
        ip_address=ip_address,
        user_agent=user_agent,
    )

    if not standalone:
        target_session = session if session is not None else db.session
        target_session.add(entry)
        return entry

    # Independent short-lived transaction isolated from request `db.session` state.
    audit_session = Session(bind=db.engine, expire_on_commit=False)
    try:
        audit_session.add(entry)
        audit_session.commit()
        audit_session.expunge(entry)
        return entry
    except Exception:
        audit_session.rollback()
        raise
    finally:
        audit_session.close()


def record_rbac_denied(
    *,
    acc_organization_id: Optional[int],
    actor_acc_user_id: Optional[int],
    role: Optional[str],
    required_permissions: tuple[str, ...] | list[str],
    missing_permissions: tuple[str, ...] | list[str],
    reason: str = "permission_denied",
    endpoint: Optional[str] = None,
    standalone: bool = True,
    session=None,
) -> AccAuditLog:
    """Record a standardized RBAC or tenant-isolation denial event."""
    ep = endpoint
    if ep is None and has_request_context():
        ep = request.endpoint or request.path
    return record_audit_event(
        event_type="rbac.denied",
        summary=f"Access denied ({reason}) at {ep or 'unknown'}",
        acc_organization_id=acc_organization_id,
        actor_acc_user_id=actor_acc_user_id,
        entity_type="endpoint",
        entity_id=ep,
        meta={
            "reason": reason,
            "role": role,
            "required_permissions": list(required_permissions),
            "missing_permissions": list(missing_permissions),
            "method": request.method if has_request_context() else None,
            "path": request.path if has_request_context() else None,
        },
        standalone=standalone,
        session=session,
    )


def record_auth_security_event(
    *,
    event_type: str,
    summary: str,
    actor_acc_user_id: Optional[int] = None,
    acc_organization_id: Optional[int] = None,
    meta: Optional[dict[str, Any]] = None,
    standalone: bool = True,
    session=None,
) -> AccAuditLog:
    """Record authentication or session security events (`auth.*`) safely."""
    return record_audit_event(
        event_type=event_type,
        summary=summary,
        acc_organization_id=acc_organization_id,
        actor_acc_user_id=actor_acc_user_id,
        entity_type="acc_user" if actor_acc_user_id is not None else None,
        entity_id=actor_acc_user_id,
        meta=meta,
        standalone=standalone,
        session=session,
    )
