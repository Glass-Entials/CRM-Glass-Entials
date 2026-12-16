"""Core authentication, Argon2id password, keyed HMAC-SHA256 OTP, and recovery services."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from typing import Optional

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from flask import current_app, has_app_context, session
from flask_login import login_user, logout_user

from accounts.auth.forms import (
    normalize_email,
    normalize_otp_code,
    normalize_phone_e164,
    validate_full_name,
    validate_password_strength,
)
from accounts.security.audit import record_auth_security_event
from accounts.security.tokens import (
    bind_session_token_version,
    clear_accounts_session_state,
    revoke_all_user_sessions,
)
from accounts.utils.email import send_otp_email, send_security_notice_email
from model import AccOtpPurpose, AccPasswordResetOtp, AccUser, db

# OWASP / SECURITY_MODEL.md baseline Argon2id configuration
_PASSWORD_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=65536,
    parallelism=1,
    hash_len=32,
    salt_len=16,
)
_DUMMY_ARGON2_HASH: Optional[str] = None

GENERIC_REGISTER_NOTICE = (
    "If your details are eligible, a 6-digit verification code has been sent to your email."
)
GENERIC_OTP_REQUEST_NOTICE = (
    "If an eligible account exists for that email, a 6-digit code has been sent."
)
GENERIC_LOGIN_FAILURE = "Invalid credentials."

SESSION_PENDING_VERIFY_EMAIL_KEY = "_acc_pending_verify_email"
SESSION_PENDING_RESET_EMAIL_KEY = "_acc_pending_reset_email"
SESSION_PENDING_2FA_KEY = "_acc_pending_2fa"
SESSION_PENDING_OAUTH_LINK_KEY = "_acc_pending_oauth_link"
SESSION_OAUTH_TX_KEY = "_acc_oauth_tx"


def _utcnow() -> datetime.datetime:
    return datetime.datetime.utcnow()


def _get_dummy_hash() -> str:
    global _DUMMY_ARGON2_HASH
    if _DUMMY_ARGON2_HASH is None:
        _DUMMY_ARGON2_HASH = _PASSWORD_HASHER.hash("Dummy-Constant-Timing-Check!9")
    return _DUMMY_ARGON2_HASH


def hash_password(raw_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _PASSWORD_HASHER.hash(raw_password)


def verify_password(stored_hash: Optional[str], candidate_password: str) -> tuple[bool, bool]:
    """Verify `candidate_password` against `stored_hash`.

    Returns `(is_valid, needs_rehash)`. Runs a dummy Argon2id verify when
    `stored_hash` is absent so response timing does not enumerate existence.
    """
    if not stored_hash:
        try:
            _PASSWORD_HASHER.verify(_get_dummy_hash(), candidate_password or "")
        except Exception:
            pass
        return False, False

    try:
        matched = _PASSWORD_HASHER.verify(stored_hash, candidate_password or "")
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False, False

    if not matched:
        return False, False
    return True, _PASSWORD_HASHER.check_needs_rehash(stored_hash)


def _get_otp_hmac_secret() -> str:
    if has_app_context():
        secret = str(current_app.config.get("ACCOUNTS_OTP_HMAC_SECRET") or "").strip()
        if secret:
            return secret
    raise RuntimeError("ACCOUNTS_OTP_HMAC_SECRET must be configured for OTP operations.")


def _otp_ttl_seconds() -> int:
    if has_app_context():
        return max(60, int(current_app.config.get("ACCOUNTS_OTP_TTL_SECONDS") or 600))
    return 600


def _otp_cooldown_seconds() -> int:
    if has_app_context():
        return max(1, int(current_app.config.get("ACCOUNTS_OTP_RESEND_COOLDOWN_SECONDS") or 60))
    return 60


def _otp_max_attempts() -> int:
    if has_app_context():
        return max(1, int(current_app.config.get("ACCOUNTS_OTP_MAX_ATTEMPTS") or 5))
    return 5


def is_mandatory_two_fa_enabled() -> bool:
    """Inspect OQ-PO-006 global 2FA policy flag (False until PO mandates)."""
    if has_app_context():
        return bool(current_app.config.get("ACCOUNTS_REQUIRE_MANDATORY_2FA", False))
    return False


def requires_email_2fa(user: AccUser) -> bool:
    """Return True if either user opted into 2FA or global policy mandates it."""
    return bool(getattr(user, "two_fa_enabled", False)) or is_mandatory_two_fa_enabled()


def generate_otp_code() -> str:
    """Generate a CSPRNG 6-digit numeric OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"


def compute_otp_hmac(
    *,
    purpose: AccOtpPurpose | str,
    acc_user_id: int,
    email: str,
    otp_nonce: str,
    otp_code: str,
) -> str:
    """Compute keyed HMAC-SHA256 digest matching `SECURITY_MODEL.md` Section 1."""
    purpose_val = purpose.value if isinstance(purpose, AccOtpPurpose) else str(purpose).strip().lower()
    email_norm = str(email or "").strip().lower()
    canonical = f"{purpose_val}:{int(acc_user_id)}:{email_norm}:{otp_nonce}:{otp_code}"
    secret = _get_otp_hmac_secret().encode("utf-8")
    return hmac.new(secret, canonical.encode("utf-8"), hashlib.sha256).hexdigest()


@dataclass
class OtpIssueResult:
    issued: bool
    reason: str
    retry_after_seconds: int = 0
    delivered: bool = False


def issue_email_otp(
    user: AccUser,
    purpose: AccOtpPurpose,
    *,
    client_ip: Optional[str] = None,
    bypass_cooldown: bool = False,
) -> OtpIssueResult:
    """Issue and email a single-use HMAC-SHA256 OTP enforcing cooldown & prior invalidation."""
    now = _utcnow()
    cooldown_seconds = _otp_cooldown_seconds()

    if not bypass_cooldown:
        latest = (
            db.session.query(AccPasswordResetOtp)
            .filter(
                AccPasswordResetOtp.acc_user_id == user.id,
                AccPasswordResetOtp.purpose == purpose,
            )
            .order_by(AccPasswordResetOtp.created_at.desc(), AccPasswordResetOtp.id.desc())
            .first()
        )
        if latest is not None and latest.created_at is not None:
            elapsed = (now - latest.created_at).total_seconds()
            if elapsed < cooldown_seconds:
                remaining = max(1, int(cooldown_seconds - elapsed))
                return OtpIssueResult(
                    issued=False,
                    reason="cooldown",
                    retry_after_seconds=remaining,
                    delivered=False,
                )

    # Invalidate prior active OTPs for (user, purpose) before issuing replacement.
    active_prior = (
        db.session.query(AccPasswordResetOtp)
        .filter(
            AccPasswordResetOtp.acc_user_id == user.id,
            AccPasswordResetOtp.purpose == purpose,
            AccPasswordResetOtp.used_at.is_(None),
            AccPasswordResetOtp.invalidated_at.is_(None),
        )
        .all()
    )
    for old_row in active_prior:
        old_row.invalidated_at = now

    otp_nonce = secrets.token_hex(16)
    otp_code = generate_otp_code()
    ttl_seconds = _otp_ttl_seconds()
    max_attempts = _otp_max_attempts()
    otp_hash = compute_otp_hmac(
        purpose=purpose,
        acc_user_id=user.id,
        email=user.email,
        otp_nonce=otp_nonce,
        otp_code=otp_code,
    )

    row = AccPasswordResetOtp(
        acc_user_id=user.id,
        purpose=purpose,
        email=user.email,
        otp_nonce=otp_nonce,
        otp_hash=otp_hash,
        attempt_count=0,
        max_attempts=max_attempts,
        expires_at=now + datetime.timedelta(seconds=ttl_seconds),
        created_ip=(str(client_ip)[:45] if client_ip else None),
    )
    db.session.add(row)
    db.session.commit()

    delivered = send_otp_email(
        to_email=user.email,
        full_name=user.full_name,
        purpose=purpose.value,
        otp_code=otp_code,
        ttl_minutes=max(1, ttl_seconds // 60),
        max_attempts=max_attempts,
    )
    record_auth_security_event(
        event_type="auth.otp_issued",
        summary=f"Issued {purpose.value} OTP for user {user.id}",
        actor_acc_user_id=user.id,
        meta={"purpose": purpose.value, "delivered": bool(delivered)},
        standalone=True,
    )
    return OtpIssueResult(
        issued=True,
        reason="issued",
        retry_after_seconds=0,
        delivered=delivered,
    )


def verify_email_otp(
    user: AccUser,
    purpose: AccOtpPurpose,
    raw_code: Optional[str],
    *,
    auto_commit: bool = True,
) -> tuple[bool, str]:
    """Verify a 6-digit OTP for `(user, purpose)` with expiry and attempt lockout.

    Wrong-attempt counter updates always commit immediately so failed attempts persist
    even if an enclosing flow rejects or returns early.
    """
    code = normalize_otp_code(raw_code)
    row = (
        db.session.query(AccPasswordResetOtp)
        .filter(
            AccPasswordResetOtp.acc_user_id == user.id,
            AccPasswordResetOtp.purpose == purpose,
            AccPasswordResetOtp.used_at.is_(None),
            AccPasswordResetOtp.invalidated_at.is_(None),
        )
        .order_by(AccPasswordResetOtp.created_at.desc(), AccPasswordResetOtp.id.desc())
        .first()
    )
    if row is None:
        return False, "invalid_or_expired"

    now = _utcnow()
    if row.expires_at <= now:
        row.invalidated_at = now
        db.session.commit()
        return False, "expired"

    if int(row.attempt_count or 0) >= int(row.max_attempts or 5):
        row.invalidated_at = now
        db.session.commit()
        return False, "too_many_attempts"

    if code is None:
        row.attempt_count = int(row.attempt_count or 0) + 1
        locked = row.attempt_count >= int(row.max_attempts or 5)
        if locked:
            row.invalidated_at = now
        db.session.commit()
        record_auth_security_event(
            event_type="auth.otp_failed",
            summary=f"Malformed {purpose.value} OTP submission for user {user.id}",
            actor_acc_user_id=user.id,
            meta={"purpose": purpose.value, "attempt_count": row.attempt_count, "locked": locked},
            standalone=True,
        )
        return False, "too_many_attempts" if locked else "invalid_code"

    expected = compute_otp_hmac(
        purpose=purpose,
        acc_user_id=user.id,
        email=row.email,
        otp_nonce=row.otp_nonce,
        otp_code=code,
    )
    if not hmac.compare_digest(expected, row.otp_hash):
        row.attempt_count = int(row.attempt_count or 0) + 1
        locked = row.attempt_count >= int(row.max_attempts or 5)
        if locked:
            row.invalidated_at = now
        db.session.commit()
        record_auth_security_event(
            event_type="auth.otp_failed",
            summary=f"Invalid {purpose.value} OTP attempt for user {user.id}",
            actor_acc_user_id=user.id,
            meta={"purpose": purpose.value, "attempt_count": row.attempt_count, "locked": locked},
            standalone=True,
        )
        return False, "too_many_attempts" if locked else "invalid_code"

    row.used_at = now
    if auto_commit:
        db.session.commit()
    return True, "verified"


def finalize_authenticated_session(user: AccUser) -> None:
    """Bind independent Flask-Login session & Phase 2 `token_version` cleanly."""
    session.pop(SESSION_PENDING_2FA_KEY, None)
    session.pop(SESSION_PENDING_VERIFY_EMAIL_KEY, None)
    session.pop(SESSION_OAUTH_TX_KEY, None)
    session.pop(SESSION_PENDING_OAUTH_LINK_KEY, None)
    login_user(user)
    bind_session_token_version(user)
    session.permanent = True


def logout_accounts_session() -> None:
    """Clear Accounts Flask-Login and security session keys without touching CRM."""
    uid = None
    try:
        raw_uid = session.get("_user_id")
        uid = int(raw_uid) if raw_uid is not None else None
    except (TypeError, ValueError):
        uid = None

    clear_accounts_session_state()
    session.pop(SESSION_PENDING_2FA_KEY, None)
    session.pop(SESSION_PENDING_VERIFY_EMAIL_KEY, None)
    session.pop(SESSION_PENDING_RESET_EMAIL_KEY, None)
    session.pop(SESSION_OAUTH_TX_KEY, None)
    session.pop(SESSION_PENDING_OAUTH_LINK_KEY, None)
    logout_user()

    if uid is not None:
        record_auth_security_event(
            event_type="auth.logout",
            summary=f"Accounts user {uid} signed out.",
            actor_acc_user_id=uid,
            standalone=True,
        )


@dataclass
class RegisterResult:
    ok: bool
    message: str
    email: Optional[str] = None
    created: bool = False
    error_field: Optional[str] = None


def register_user(
    *,
    full_name: str,
    email: str,
    password: str,
    confirm_password: str,
    phone: Optional[str] = None,
    client_ip: Optional[str] = None,
) -> RegisterResult:
    """Register a new Accounts user (`0` orgs) with non-enumerating duplicate handling."""
    clean_name, name_err = validate_full_name(full_name)
    if name_err:
        return RegisterResult(ok=False, message=name_err, error_field="full_name")

    norm_email = normalize_email(email)
    if not norm_email:
        return RegisterResult(ok=False, message="Enter a valid email address.", error_field="email")

    norm_phone, phone_err = normalize_phone_e164(phone)
    if phone_err:
        return RegisterResult(ok=False, message=phone_err, error_field="phone")

    if password != confirm_password:
        return RegisterResult(ok=False, message="Passwords do not match.", error_field="confirm_password")

    strong, pw_err = validate_password_strength(password)
    if not strong:
        return RegisterResult(ok=False, message=pw_err or "Weak password.", error_field="password")

    existing_email = db.session.query(AccUser).filter(AccUser.email == norm_email).first()
    existing_phone = (
        db.session.query(AccUser).filter(AccUser.phone_e164 == norm_phone).first()
        if norm_phone
        else None
    )
    if existing_email is not None or existing_phone is not None:
        record_auth_security_event(
            event_type="auth.register.duplicate_suppressed",
            summary="Suppressed duplicate registration without leaking account existence.",
            actor_acc_user_id=(existing_email or existing_phone).id,
            meta={
                "email_match": existing_email is not None,
                "phone_match": existing_phone is not None,
            },
            standalone=True,
        )
        return RegisterResult(
            ok=True,
            message=GENERIC_REGISTER_NOTICE,
            email=norm_email,
            created=False,
        )

    user = AccUser(
        full_name=clean_name,
        email=norm_email,
        phone_e164=norm_phone,
        password_hash=hash_password(password),
        email_verified_at=None,
        is_active=True,
        two_fa_enabled=False,
        token_version=1,
    )
    db.session.add(user)
    db.session.commit()

    issue_email_otp(user, AccOtpPurpose.EMAIL_VERIFY, client_ip=client_ip)
    record_auth_security_event(
        event_type="auth.register.created",
        summary=f"Registered Accounts user {user.id}",
        actor_acc_user_id=user.id,
        meta={"has_phone": bool(norm_phone)},
        standalone=True,
    )
    return RegisterResult(
        ok=True,
        message=GENERIC_REGISTER_NOTICE,
        email=user.email,
        created=True,
    )


def verify_registration_email(*, email: str, otp_code: str) -> tuple[bool, str, Optional[AccUser]]:
    """Verify an Accounts user's email using `AccOtpPurpose.EMAIL_VERIFY`."""
    norm_email = normalize_email(email)
    if not norm_email:
        return False, "Invalid or expired verification code.", None

    user = db.session.query(AccUser).filter(AccUser.email == norm_email).first()
    if user is None or not bool(user.is_active):
        return False, "Invalid or expired verification code.", None

    if user.email_verified_at is not None:
        return True, "Your email is already verified. You can sign in now.", user

    ok, reason = verify_email_otp(user, AccOtpPurpose.EMAIL_VERIFY, otp_code, auto_commit=False)
    if not ok:
        if reason == "expired":
            return False, "Your verification code has expired. Request a new code.", None
        if reason == "too_many_attempts":
            return False, "Too many invalid attempts. Request a new verification code.", None
        return False, "Invalid or expired verification code.", None

    user.email_verified_at = _utcnow()
    from model import AccOAuthIdentity

    unverified_oauth = (
        db.session.query(AccOAuthIdentity)
        .filter(
            AccOAuthIdentity.acc_user_id == user.id,
            AccOAuthIdentity.provider_email == user.email,
            AccOAuthIdentity.email_verified.is_(False),
        )
        .all()
    )
    for row in unverified_oauth:
        row.email_verified = True
    db.session.commit()
    record_auth_security_event(
        event_type="auth.email_verified",
        summary=f"Verified email for Accounts user {user.id}",
        actor_acc_user_id=user.id,
        standalone=True,
    )
    return True, "Email verified successfully. You can sign in now.", user


def resend_verification_otp(*, email: str, client_ip: Optional[str] = None) -> tuple[bool, str, int]:
    """Resend email verification OTP with generic non-enumerating messaging + 60s cooldown."""
    norm_email = normalize_email(email)
    if not norm_email:
        return True, GENERIC_OTP_REQUEST_NOTICE, 0

    user = db.session.query(AccUser).filter(AccUser.email == norm_email).first()
    if user is None or not bool(user.is_active) or user.email_verified_at is not None:
        return True, GENERIC_OTP_REQUEST_NOTICE, 0

    res = issue_email_otp(user, AccOtpPurpose.EMAIL_VERIFY, client_ip=client_ip)
    if not res.issued and res.reason == "cooldown":
        return False, f"Please wait {res.retry_after_seconds} seconds before requesting another code.", res.retry_after_seconds
    return True, GENERIC_OTP_REQUEST_NOTICE, 0


@dataclass
class LoginResult:
    status: str  # "authenticated" | "two_fa_required" | "email_unverified" | "invalid"
    message: str
    user: Optional[AccUser] = None
    retry_after_seconds: int = 0


def authenticate_password_login(
    *,
    identifier: str,
    password: str,
    client_ip: Optional[str] = None,
) -> LoginResult:
    """Authenticate an Accounts user via email OR canonical E.164 mobile + password."""
    raw_id = str(identifier or "").strip()
    user: Optional[AccUser] = None
    id_kind = "unknown"

    if "@" in raw_id:
        norm_email = normalize_email(raw_id)
        if norm_email:
            id_kind = "email"
            user = db.session.query(AccUser).filter(AccUser.email == norm_email).first()
    else:
        norm_phone, phone_err = normalize_phone_e164(raw_id)
        if norm_phone and not phone_err:
            id_kind = "phone_e164"
            user = db.session.query(AccUser).filter(AccUser.phone_e164 == norm_phone).first()

    if user is None:
        verify_password(None, password or "")
        return LoginResult(status="invalid", message=GENERIC_LOGIN_FAILURE)

    valid_pw, needs_rehash = verify_password(user.password_hash, password or "")
    if not valid_pw:
        record_auth_security_event(
            event_type="auth.login.failed",
            summary=f"Failed password login attempt for user {user.id}",
            actor_acc_user_id=user.id,
            meta={"identifier_kind": id_kind},
            standalone=True,
        )
        return LoginResult(status="invalid", message=GENERIC_LOGIN_FAILURE)

    if not bool(user.is_active):
        record_auth_security_event(
            event_type="auth.login.inactive_blocked",
            summary=f"Blocked login for deactivated Accounts user {user.id}",
            actor_acc_user_id=user.id,
            meta={"identifier_kind": id_kind},
            standalone=True,
        )
        return LoginResult(status="invalid", message=GENERIC_LOGIN_FAILURE)

    if needs_rehash:
        user.password_hash = hash_password(password)

    if user.email_verified_at is None:
        db.session.commit()
        issue_email_otp(user, AccOtpPurpose.EMAIL_VERIFY, client_ip=client_ip)
        record_auth_security_event(
            event_type="auth.login.unverified_blocked",
            summary=f"Blocked unverified email login for user {user.id}",
            actor_acc_user_id=user.id,
            standalone=True,
        )
        return LoginResult(
            status="email_unverified",
            message="Please verify your email address before signing in. A verification code has been sent.",
            user=user,
        )

    if requires_email_2fa(user):
        db.session.commit()
        otp_res = issue_email_otp(user, AccOtpPurpose.LOGIN_2FA, client_ip=client_ip)
        return LoginResult(
            status="two_fa_required",
            message=(
                f"Please wait {otp_res.retry_after_seconds} seconds or enter the active two-factor code sent to your email."
                if not otp_res.issued and otp_res.reason == "cooldown"
                else "Enter the 6-digit two-factor verification code sent to your email."
            ),
            user=user,
            retry_after_seconds=otp_res.retry_after_seconds,
        )

    user.last_login_at = _utcnow()
    db.session.commit()
    record_auth_security_event(
        event_type="auth.login.success",
        summary=f"Authenticated Accounts user {user.id} via {id_kind}",
        actor_acc_user_id=user.id,
        meta={"method": f"password:{id_kind}"},
        standalone=True,
    )
    return LoginResult(status="authenticated", message="Signed in successfully.", user=user)


def verify_two_factor_login(
    *,
    user_id: int,
    otp_code: str,
) -> tuple[bool, str, Optional[AccUser]]:
    """Verify staged Email 2FA challenge before establishing the Accounts session."""
    user = db.session.query(AccUser).filter(AccUser.id == int(user_id)).first()
    if user is None or not bool(user.is_active) or user.email_verified_at is None:
        return False, "Two-factor verification session is no longer valid.", None

    ok, reason = verify_email_otp(user, AccOtpPurpose.LOGIN_2FA, otp_code, auto_commit=False)
    if not ok:
        if reason == "expired":
            return False, "Two-factor code expired. Request a new code or sign in again.", None
        if reason == "too_many_attempts":
            return False, "Too many invalid attempts. Please sign in again.", None
        return False, "Invalid two-factor verification code.", None

    user.last_login_at = _utcnow()
    db.session.commit()
    record_auth_security_event(
        event_type="auth.2fa_verified",
        summary=f"Verified Email 2FA login for user {user.id}",
        actor_acc_user_id=user.id,
        standalone=True,
    )
    return True, "Two-factor authentication succeeded.", user


def request_password_reset(*, email: str, client_ip: Optional[str] = None) -> tuple[bool, str, int]:
    """Send password-reset HMAC OTP with non-enumerating output and 60s cooldown."""
    norm_email = normalize_email(email)
    if not norm_email:
        return True, GENERIC_OTP_REQUEST_NOTICE, 0

    user = db.session.query(AccUser).filter(AccUser.email == norm_email).first()
    if user is None or not bool(user.is_active):
        return True, GENERIC_OTP_REQUEST_NOTICE, 0

    res = issue_email_otp(user, AccOtpPurpose.PASSWORD_RESET, client_ip=client_ip)
    if not res.issued and res.reason == "cooldown":
        return False, f"Please wait {res.retry_after_seconds} seconds before requesting another code.", res.retry_after_seconds
    return True, GENERIC_OTP_REQUEST_NOTICE, 0


def confirm_password_reset(
    *,
    email: str,
    otp_code: str,
    new_password: str,
    confirm_password: str,
) -> tuple[bool, str, Optional[str]]:
    """Verify password reset OTP, update Argon2id password, and revoke all active sessions."""
    norm_email = normalize_email(email)
    if not norm_email:
        return False, "Invalid or expired verification code.", "otp_code"

    if new_password != confirm_password:
        return False, "Passwords do not match.", "confirm_password"

    strong, pw_err = validate_password_strength(new_password)
    if not strong:
        return False, pw_err or "Weak password.", "new_password"

    user = db.session.query(AccUser).filter(AccUser.email == norm_email).first()
    if user is None or not bool(user.is_active):
        return False, "Invalid or expired verification code.", "otp_code"

    ok, reason = verify_email_otp(user, AccOtpPurpose.PASSWORD_RESET, otp_code, auto_commit=False)
    if not ok:
        if reason == "expired":
            return False, "Reset code expired. Please request a new code.", "otp_code"
        if reason == "too_many_attempts":
            return False, "Too many invalid attempts. Please request a new reset code.", "otp_code"
        return False, "Invalid or expired verification code.", "otp_code"

    user.password_hash = hash_password(new_password)
    if user.email_verified_at is None:
        user.email_verified_at = _utcnow()

    # Increment token_version and emit auth.sessions_revoked atomically in one commit.
    revoke_all_user_sessions(
        user,
        reason="password_reset",
        actor_acc_user_id=user.id,
        commit=False,
        clear_current_session=True,
    )
    db.session.commit()

    record_auth_security_event(
        event_type="auth.password_reset.completed",
        summary=f"Completed password reset & session revocation for user {user.id}",
        actor_acc_user_id=user.id,
        standalone=True,
    )
    send_security_notice_email(
        to_email=user.email,
        full_name=user.full_name,
        headline="Your password was reset",
        message_text=(
            "Your GlassEntials Accounts password was changed and all active sessions "
            "were signed out. Sign in again using your new password."
        ),
    )
    return True, "Password updated successfully. All active sessions have been signed out.", None


def set_two_factor_enabled(
    *,
    user: AccUser,
    enabled: bool,
    current_password: Optional[str] = None,
) -> tuple[bool, str]:
    """Allow an authenticated user to enable/disable optional Email 2FA safely."""
    if not enabled and is_mandatory_two_fa_enabled():
        return False, "Two-factor authentication is mandatory under organization security policy."

    if user.password_hash:
        valid_pw, _ = verify_password(user.password_hash, current_password or "")
        if not valid_pw:
            return False, "Current password is required to update two-factor settings."

    user.two_fa_enabled = bool(enabled)
    db.session.commit()
    record_auth_security_event(
        event_type="auth.2fa.enabled" if enabled else "auth.2fa.disabled",
        summary=f"User {user.id} {'enabled' if enabled else 'disabled'} Email 2FA",
        actor_acc_user_id=user.id,
        standalone=True,
    )
    return True, (
        "Email two-factor authentication enabled."
        if enabled
        else "Email two-factor authentication disabled."
    )
