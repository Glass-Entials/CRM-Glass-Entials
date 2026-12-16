"""Session `token_version` validation and global session revocation helpers.

Reuses existing `AccUser.token_version` (`acc_user.token_version`) without
introducing any new database columns or Phase 3 authentication routes.
"""

from __future__ import annotations

from typing import Optional

from flask import has_request_context, session as flask_session
from sqlalchemy import func as sa_func, select as sa_select, update as sa_update

from accounts.security.audit import record_auth_security_event
from model import AccUser, db

SESSION_TOKEN_VERSION_KEY = "_acc_token_version"
SESSION_ACTIVE_ORG_ID_KEY = "active_acc_org_id"


def parse_token_version(raw_value) -> Optional[int]:
    """Strictly parse a session/model `token_version` integer (>= 1); fail closed otherwise."""
    if isinstance(raw_value, bool) or raw_value is None:
        return None
    if isinstance(raw_value, int):
        return raw_value if raw_value >= 1 else None
    return None


def bind_session_token_version(acc_user: AccUser, sess=None) -> int:
    """Bind current `acc_user.token_version` into Flask session on login."""
    parsed = parse_token_version(getattr(acc_user, "token_version", None))
    if parsed is None:
        raise ValueError("Cannot bind invalid AccUser token_version into session.")
    target_session = sess if sess is not None else flask_session
    target_session[SESSION_TOKEN_VERSION_KEY] = parsed
    return parsed


def clear_accounts_session_state(sess=None) -> None:
    """Clear Accounts session version and workspace selection keys cleanly."""
    target_session = sess if sess is not None else (flask_session if has_request_context() else None)
    if target_session is None:
        return
    target_session.pop(SESSION_TOKEN_VERSION_KEY, None)
    target_session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)


def validate_session_token_version(
    acc_user: Optional[AccUser],
    sess=None,
) -> tuple[bool, Optional[str]]:
    """Validate that session `_acc_token_version` strictly matches `acc_user.token_version`."""
    if acc_user is None:
        return False, "unauthenticated"

    user_ver = parse_token_version(getattr(acc_user, "token_version", None))
    if user_ver is None:
        return False, "invalid_user_token_version"

    target_session = sess if sess is not None else flask_session
    raw_session_ver = target_session.get(SESSION_TOKEN_VERSION_KEY)
    session_ver = parse_token_version(raw_session_ver)
    if session_ver is None:
        return False, "missing_or_malformed_session_token_version"

    if session_ver != user_ver:
        return False, "stale_session_token_version"

    return True, None


def _resolve_user_id(acc_user_or_id) -> int:
    if isinstance(acc_user_or_id, AccUser):
        if acc_user_or_id.id is None:
            raise ValueError("AccUser must be persisted before incrementing token_version.")
        return int(acc_user_or_id.id)
    if isinstance(acc_user_or_id, bool) or not isinstance(acc_user_or_id, int):
        raise ValueError("Expected an AccUser instance or integer acc_user_id.")
    return int(acc_user_or_id)


def increment_user_token_version(
    acc_user_or_id,
    *,
    commit: bool = False,
) -> int:
    """Atomically increment `acc_user.token_version` in DB to invalidate prior sessions."""
    user_id = _resolve_user_id(acc_user_or_id)

    result = db.session.execute(
        sa_update(AccUser)
        .where(AccUser.id == user_id)
        .values(token_version=sa_func.coalesce(AccUser.token_version, 1) + 1)
    )
    if result.rowcount != 1:
        raise LookupError(f"AccUser id={user_id} not found for token_version increment.")

    new_version = db.session.execute(
        sa_select(AccUser.token_version).where(AccUser.id == user_id)
    ).scalar()
    if isinstance(acc_user_or_id, AccUser):
        db.session.expire(acc_user_or_id, ["token_version"])

    if commit:
        db.session.commit()

    return int(new_version)


def revoke_all_user_sessions(
    acc_user_or_id,
    *,
    reason: str = "global_session_revocation",
    actor_acc_user_id: Optional[int] = None,
    commit: bool = True,
    clear_current_session: bool = False,
) -> int:
    """Globally revoke every active session for `acc_user` after reset or compromise.

    Transaction semantics:
    - When `commit=True`: commits the `token_version` increment first, then persists
      `auth.sessions_revoked` on an isolated standalone transaction (never contending
      with an open SQLite write lock).
    - When `commit=False`: both `token_version` increment and `auth.sessions_revoked`
      audit insertion participate in the caller's `db.session` transaction so both
      commit or roll back atomically together.
    """
    user_id = _resolve_user_id(acc_user_or_id)
    new_version = increment_user_token_version(acc_user_or_id, commit=False)

    if clear_current_session and has_request_context():
        clear_accounts_session_state()

    if commit:
        db.session.commit()

    record_auth_security_event(
        event_type="auth.sessions_revoked",
        summary=f"Revoked all Accounts sessions for user {user_id} ({reason})",
        actor_acc_user_id=actor_acc_user_id if actor_acc_user_id is not None else user_id,
        meta={
            "target_acc_user_id": user_id,
            "reason": reason,
            "token_version": new_version,
        },
        standalone=bool(commit),
    )
    return new_version
