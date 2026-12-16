"""Google & Microsoft OAuth 2.0 Authorization Code + PKCE (S256) service (ADR-008)."""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import secrets
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlencode

import requests
from flask import current_app, has_app_context, session
from sqlalchemy.exc import IntegrityError

from accounts.auth.forms import normalize_email
from accounts.auth.services import (
    SESSION_OAUTH_TX_KEY,
    SESSION_PENDING_OAUTH_LINK_KEY,
    issue_email_otp,
    requires_email_2fa,
    verify_email_otp,
    verify_password,
)
from accounts.security.audit import record_auth_security_event
from accounts.utils.email import send_security_notice_email
from model import AccOAuthIdentity, AccOAuthProvider, AccOtpPurpose, AccUser, db

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"
GOOGLE_SCOPES = (
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
)

_MS_TENANT = "common"
MICROSOFT_AUTH_URL = f"https://login.microsoftonline.com/{_MS_TENANT}/oauth2/v2.0/authorize"
MICROSOFT_TOKEN_URL = f"https://login.microsoftonline.com/{_MS_TENANT}/oauth2/v2.0/token"
MICROSOFT_USERINFO_URL = "https://graph.microsoft.com/v1.0/me"
MICROSOFT_SCOPES = (
    "openid",
    "email",
    "profile",
    "User.Read",
)

OAUTH_TX_TTL_SECONDS = 600


def _utcnow() -> datetime.datetime:
    return datetime.datetime.utcnow()


def _parse_provider(provider_name: str) -> Optional[AccOAuthProvider]:
    cleaned = str(provider_name or "").strip().lower()
    if cleaned == AccOAuthProvider.GOOGLE.value:
        return AccOAuthProvider.GOOGLE
    if cleaned == AccOAuthProvider.MICROSOFT.value:
        return AccOAuthProvider.MICROSOFT
    return None


def get_oauth_provider_credentials(provider: AccOAuthProvider) -> dict[str, str]:
    cfg = current_app.config if has_app_context() else {}
    if provider == AccOAuthProvider.GOOGLE:
        return {
            "client_id": str(cfg.get("ACCOUNTS_GOOGLE_CLIENT_ID") or "").strip(),
            "client_secret": str(cfg.get("ACCOUNTS_GOOGLE_CLIENT_SECRET") or "").strip(),
        }
    return {
        "client_id": str(cfg.get("ACCOUNTS_MICROSOFT_CLIENT_ID") or "").strip(),
        "client_secret": str(cfg.get("ACCOUNTS_MICROSOFT_CLIENT_SECRET") or "").strip(),
    }


def is_oauth_provider_configured(provider_name: str) -> bool:
    provider = _parse_provider(provider_name)
    if provider is None:
        return False
    creds = get_oauth_provider_credentials(provider)
    return bool(creds["client_id"] and creds["client_secret"])


def generate_pkce_pair() -> tuple[str, str]:
    """Generate CSPRNG `code_verifier` & RFC 7636 `S256` `code_challenge`."""
    code_verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
    code_challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return code_verifier, code_challenge


def build_oauth_authorization_url(
    *,
    provider_name: str,
    redirect_uri: str,
) -> tuple[Optional[str], Optional[str]]:
    """Stage single-use `state` + `code_verifier` in session & return authorize URL."""
    provider = _parse_provider(provider_name)
    if provider is None:
        return None, "Unsupported OAuth provider."

    creds = get_oauth_provider_credentials(provider)
    if not creds["client_id"] or not creds["client_secret"]:
        return None, f"{provider.value.title()} sign-in is not configured."

    state = secrets.token_urlsafe(32)
    code_verifier, code_challenge = generate_pkce_pair()
    session[SESSION_OAUTH_TX_KEY] = {
        "provider": provider.value,
        "state": state,
        "code_verifier": code_verifier,
        "redirect_uri": redirect_uri,
        "issued_at": time.time(),
    }

    if provider == AccOAuthProvider.GOOGLE:
        params = {
            "client_id": creds["client_id"],
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(GOOGLE_SCOPES),
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "access_type": "online",
            "prompt": "select_account",
        }
        return f"{GOOGLE_AUTH_URL}?{urlencode(params)}", None

    params = {
        "client_id": creds["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(MICROSOFT_SCOPES),
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "response_mode": "query",
        "prompt": "select_account",
    }
    return f"{MICROSOFT_AUTH_URL}?{urlencode(params)}", None


def _decode_jwt_payload_unverified(jwt_token: Optional[str]) -> dict:
    """Decode middle claims of an ID token fetched directly over TLS from IdP."""
    raw = str(jwt_token or "").strip()
    parts = raw.split(".")
    if len(parts) != 3:
        return {}
    payload_b64 = parts[1]
    padded = payload_b64 + "=" * (-len(payload_b64) % 4)
    try:
        raw_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
        parsed = json.loads(raw_bytes.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def _has_microsoft_guest_marker(claims: dict) -> bool:
    """Detect `#EXT#` external B2B guest identities in Entra ID claims."""
    for field in ("userPrincipalName", "upn", "mail", "email", "preferred_username", "unique_name", "sub", "id"):
        val = str(claims.get(field) or "").lower()
        if "#ext#" in val:
            return True
    return False


def _exchange_code_for_tokens(
    *,
    provider: AccOAuthProvider,
    code: str,
    redirect_uri: str,
    code_verifier: str,
) -> dict:
    creds = get_oauth_provider_credentials(provider)
    token_url = GOOGLE_TOKEN_URL if provider == AccOAuthProvider.GOOGLE else MICROSOFT_TOKEN_URL
    payload = {
        "client_id": creds["client_id"],
        "client_secret": creds["client_secret"],
        "code": code,
        "redirect_uri": redirect_uri,
        "grant_type": "authorization_code",
        "code_verifier": code_verifier,
    }
    resp = requests.post(
        token_url,
        data=payload,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=(5, 10),
    )
    if resp.status_code >= 400:
        raise RuntimeError(f"OAuth token exchange HTTP {resp.status_code}")
    data = resp.json()
    if not isinstance(data, dict) or not data.get("access_token"):
        raise RuntimeError("OAuth token response missing access_token")
    return data


def _fetch_provider_profile(
    *,
    provider: AccOAuthProvider,
    token_data: dict,
) -> tuple[Optional[dict], Optional[str], int]:
    """Fetch and normalize user profile claims with strict security validation."""
    userinfo_url = GOOGLE_USERINFO_URL if provider == AccOAuthProvider.GOOGLE else MICROSOFT_USERINFO_URL
    resp = requests.get(
        userinfo_url,
        headers={"Authorization": f"Bearer {token_data['access_token']}"},
        timeout=(5, 10),
    )
    if resp.status_code >= 400:
        return None, "Unable to fetch identity profile from provider.", 401

    profile = resp.json()
    if not isinstance(profile, dict):
        return None, "Invalid identity profile payload.", 401

    id_claims = _decode_jwt_payload_unverified(token_data.get("id_token"))

    if provider == AccOAuthProvider.MICROSOFT:
        combined_claims = {**id_claims, **profile}
        if _has_microsoft_guest_marker(combined_claims):
            return None, "External guest (#EXT#) Microsoft accounts cannot access Accounts.", 403
        subject_id = str(profile.get("id") or id_claims.get("oid") or id_claims.get("sub") or "").strip()
        raw_email = (
            profile.get("mail")
            or profile.get("userPrincipalName")
            or id_claims.get("email")
            or id_claims.get("preferred_username")
            or ""
        )
        email_verified = (
            profile["email_verified"]
            if "email_verified" in profile
            else id_claims.get("email_verified")
        )
        display_name = str(profile.get("displayName") or profile.get("name") or id_claims.get("name") or "").strip()
    else:
        subject_id = str(profile.get("sub") or "").strip()
        raw_email = profile.get("email") or ""
        email_verified = profile.get("email_verified")
        display_name = str(profile.get("name") or "").strip()

    if not subject_id:
        return None, "OAuth provider response missing unique subject identifier.", 403

    norm_email = normalize_email(raw_email)
    if not norm_email or email_verified is not True:
        return None, "A verified email address from the OAuth provider is required.", 403

    return (
        {
            "provider": provider,
            "subject_id": subject_id[:255],
            "email": norm_email,
            "email_verified": True,
            "full_name": (display_name or norm_email.split("@")[0])[:120],
        },
        None,
        200,
    )


@dataclass
class OAuthCallbackResult:
    status: str  # "authenticated" | "two_fa_required" | "link_confirmation_required" | "error"
    message: str
    http_status: int = 200
    user: Optional[AccUser] = None
    retry_after_seconds: int = 0


def handle_oauth_callback(
    *,
    provider_name: str,
    code: Optional[str],
    state: Optional[str],
    provider_error: Optional[str] = None,
    client_ip: Optional[str] = None,
) -> OAuthCallbackResult:
    """Validate OAuth PKCE state (single-use replay-protected) & resolve identity."""
    # Consume session state immediately so callbacks cannot be replayed.
    tx = session.pop(SESSION_OAUTH_TX_KEY, None)

    provider = _parse_provider(provider_name)
    if provider is None:
        return OAuthCallbackResult(status="error", message="Unsupported OAuth provider.", http_status=404)

    if provider_error:
        record_auth_security_event(
            event_type="oauth.provider_error",
            summary=f"OAuth provider returned error for {provider.value}",
            meta={"provider": provider.value},
            standalone=True,
        )
        return OAuthCallbackResult(status="error", message="OAuth sign-in was cancelled or denied.", http_status=400)

    if not isinstance(tx, dict) or tx.get("provider") != provider.value:
        record_auth_security_event(
            event_type="oauth.state_invalid",
            summary=f"Rejected missing/replayed OAuth transaction for {provider.value}",
            meta={"provider": provider.value, "reason": "missing_or_mismatched_tx"},
            standalone=True,
        )
        return OAuthCallbackResult(status="error", message="Invalid or expired OAuth sign-in state.", http_status=403)

    issued_at = float(tx.get("issued_at") or 0)
    if (time.time() - issued_at) > OAUTH_TX_TTL_SECONDS:
        return OAuthCallbackResult(status="error", message="OAuth sign-in session expired. Please try again.", http_status=403)

    expected_state = str(tx.get("state") or "")
    provided_state = str(state or "")
    if not expected_state or not provided_state or not secrets.compare_digest(expected_state, provided_state):
        record_auth_security_event(
            event_type="oauth.state_invalid",
            summary=f"Rejected mismatched OAuth state for {provider.value}",
            meta={"provider": provider.value, "reason": "state_mismatch"},
            standalone=True,
        )
        return OAuthCallbackResult(status="error", message="Invalid OAuth state parameter.", http_status=403)

    if not code or not str(code).strip():
        return OAuthCallbackResult(status="error", message="Missing OAuth authorization code.", http_status=400)

    try:
        token_data = _exchange_code_for_tokens(
            provider=provider,
            code=str(code).strip(),
            redirect_uri=str(tx.get("redirect_uri") or ""),
            code_verifier=str(tx.get("code_verifier") or ""),
        )
    except Exception:
        record_auth_security_event(
            event_type="oauth.exchange_failed",
            summary=f"OAuth token exchange failed for {provider.value}",
            meta={"provider": provider.value},
            standalone=True,
        )
        return OAuthCallbackResult(status="error", message="Failed to complete OAuth sign-in with provider.", http_status=401)

    claims, profile_err, err_status = _fetch_provider_profile(provider=provider, token_data=token_data)
    if profile_err or not claims:
        record_auth_security_event(
            event_type="oauth.guest_rejected" if err_status == 403 and "#EXT#" in str(profile_err) else "oauth.profile_rejected",
            summary=f"OAuth profile rejected for {provider.value}: {profile_err}",
            meta={"provider": provider.value},
            standalone=True,
        )
        return OAuthCallbackResult(status="error", message=profile_err or "Identity rejected.", http_status=err_status)

    subject_id = claims["subject_id"]
    norm_email = claims["email"]
    now = _utcnow()

    # 1. Existing linked identity -> login cleanly
    existing_identity = (
        db.session.query(AccOAuthIdentity)
        .filter(
            AccOAuthIdentity.provider == provider,
            AccOAuthIdentity.provider_subject_id == subject_id,
        )
        .first()
    )
    if existing_identity is not None:
        user = db.session.get(AccUser, existing_identity.acc_user_id)
        if user is None or not bool(user.is_active):
            record_auth_security_event(
                event_type="oauth.inactive_blocked",
                summary=f"Blocked OAuth login for deactivated user {existing_identity.acc_user_id}",
                actor_acc_user_id=existing_identity.acc_user_id,
                meta={"provider": provider.value},
                standalone=True,
            )
            return OAuthCallbackResult(status="error", message="This account is deactivated.", http_status=403)

        existing_identity.provider_email = norm_email
        existing_identity.email_verified = True
        existing_identity.last_used_at = now
        if user.email_verified_at is None:
            user.email_verified_at = now

        if requires_email_2fa(user):
            db.session.commit()
            otp_res = issue_email_otp(user, AccOtpPurpose.LOGIN_2FA, client_ip=client_ip)
            return OAuthCallbackResult(
                status="two_fa_required",
                message="Enter the 6-digit two-factor verification code sent to your email.",
                http_status=200,
                user=user,
                retry_after_seconds=otp_res.retry_after_seconds,
            )

        user.last_login_at = now
        db.session.commit()
        record_auth_security_event(
            event_type="oauth.login.success",
            summary=f"Authenticated user {user.id} via {provider.value} OAuth",
            actor_acc_user_id=user.id,
            meta={"provider": provider.value},
            standalone=True,
        )
        return OAuthCallbackResult(status="authenticated", message="Signed in successfully.", http_status=200, user=user)

    # 2. Unlinked subject_id, matching AccUser email -> require explicit linking confirmation (never blind merge)
    existing_user = db.session.query(AccUser).filter(AccUser.email == norm_email).first()
    if existing_user is not None:
        if not bool(existing_user.is_active):
            return OAuthCallbackResult(status="error", message="This account is deactivated.", http_status=403)

        conflicting_provider = (
            db.session.query(AccOAuthIdentity)
            .filter(
                AccOAuthIdentity.acc_user_id == existing_user.id,
                AccOAuthIdentity.provider == provider,
            )
            .first()
        )
        if conflicting_provider is not None:
            record_auth_security_event(
                event_type="oauth.link.conflict",
                summary=f"Blocked {provider.value} OAuth link conflict for user {existing_user.id}",
                actor_acc_user_id=existing_user.id,
                meta={"provider": provider.value},
                standalone=True,
            )
            return OAuthCallbackResult(
                status="error",
                message=f"A different {provider.value.title()} account is already linked to this profile.",
                http_status=409,
            )

        session[SESSION_PENDING_OAUTH_LINK_KEY] = {
            "acc_user_id": existing_user.id,
            "provider": provider.value,
            "provider_subject_id": subject_id,
            "provider_email": norm_email,
            "created_at": time.time(),
        }
        record_auth_security_event(
            event_type="oauth.link.confirmation_required",
            summary=f"Staged explicit {provider.value} link confirmation for user {existing_user.id}",
            actor_acc_user_id=existing_user.id,
            meta={"provider": provider.value},
            standalone=True,
        )
        return OAuthCallbackResult(
            status="link_confirmation_required",
            message=f"Confirm your existing account before linking {provider.value.title()}.",
            http_status=200,
            user=existing_user,
        )

    # 3. Brand new user -> provision verified AccUser + AccOAuthIdentity
    user = AccUser(
        full_name=claims["full_name"],
        email=norm_email,
        password_hash=None,
        email_verified_at=now,
        is_active=True,
        two_fa_enabled=False,
        token_version=1,
        last_login_at=now,
    )
    db.session.add(user)
    db.session.flush()

    identity = AccOAuthIdentity(
        acc_user_id=user.id,
        provider=provider,
        provider_subject_id=subject_id,
        provider_email=norm_email,
        email_verified=True,
        linked_at=now,
        last_used_at=now,
    )
    db.session.add(identity)
    db.session.commit()

    record_auth_security_event(
        event_type="oauth.signup",
        summary=f"Provisioned Accounts user {user.id} via {provider.value} OAuth",
        actor_acc_user_id=user.id,
        meta={"provider": provider.value},
        standalone=True,
    )

    if requires_email_2fa(user):
        otp_res = issue_email_otp(user, AccOtpPurpose.LOGIN_2FA, client_ip=client_ip)
        return OAuthCallbackResult(
            status="two_fa_required",
            message="Enter the 6-digit two-factor verification code sent to your email.",
            http_status=200,
            user=user,
            retry_after_seconds=otp_res.retry_after_seconds,
        )

    return OAuthCallbackResult(status="authenticated", message="Account created and signed in.", http_status=200, user=user)


def confirm_pending_oauth_link(
    *,
    pending_payload: dict,
    confirm_method: str,
    password: Optional[str] = None,
    otp_code: Optional[str] = None,
) -> OAuthCallbackResult:
    """Verify user ownership (password or Email OTP) and link staged OAuth subject."""
    if not isinstance(pending_payload, dict):
        return OAuthCallbackResult(status="error", message="OAuth link confirmation session expired.", http_status=400)

    if (time.time() - float(pending_payload.get("created_at") or 0)) > OAUTH_TX_TTL_SECONDS:
        return OAuthCallbackResult(status="error", message="OAuth link confirmation session expired.", http_status=400)

    provider = _parse_provider(str(pending_payload.get("provider") or ""))
    uid = pending_payload.get("acc_user_id")
    subject_id = str(pending_payload.get("provider_subject_id") or "").strip()
    provider_email = normalize_email(pending_payload.get("provider_email"))
    if provider is None or not uid or not subject_id or not provider_email:
        return OAuthCallbackResult(status="error", message="Invalid OAuth link state.", http_status=400)

    user = db.session.get(AccUser, int(uid))
    if user is None or not bool(user.is_active):
        return OAuthCallbackResult(status="error", message="Account unavailable for OAuth linking.", http_status=403)

    if user.email != provider_email:
        return OAuthCallbackResult(status="error", message="Provider email does not match target account.", http_status=409)

    method = str(confirm_method or "").strip().lower()
    if method == "password":
        if not user.password_hash:
            return OAuthCallbackResult(status="error", message="This account uses OTP confirmation because no password is set.", http_status=400)
        ok_pw, _ = verify_password(user.password_hash, password or "")
        if not ok_pw:
            record_auth_security_event(
                event_type="oauth.link.confirm_failed",
                summary=f"Failed password confirmation for {provider.value} link on user {user.id}",
                actor_acc_user_id=user.id,
                meta={"provider": provider.value, "method": "password"},
                standalone=True,
            )
            return OAuthCallbackResult(status="error", message="Incorrect password.", http_status=403)
    elif method == "otp":
        ok_otp, reason = verify_email_otp(user, AccOtpPurpose.EMAIL_VERIFY, otp_code, auto_commit=False)
        if not ok_otp:
            return OAuthCallbackResult(
                status="error",
                message="Verification code invalid or expired." if reason != "too_many_attempts" else "Too many invalid attempts. Request a new code.",
                http_status=403,
            )
    else:
        return OAuthCallbackResult(status="error", message="Choose password or email verification code to confirm linking.", http_status=400)

    # Re-check conflicts under database uniqueness protections
    existing_same_provider = (
        db.session.query(AccOAuthIdentity)
        .filter(
            AccOAuthIdentity.acc_user_id == user.id,
            AccOAuthIdentity.provider == provider,
        )
        .first()
    )
    existing_same_subject = (
        db.session.query(AccOAuthIdentity)
        .filter(
            AccOAuthIdentity.provider == provider,
            AccOAuthIdentity.provider_subject_id == subject_id,
        )
        .first()
    )
    if existing_same_provider is not None or existing_same_subject is not None:
        db.session.rollback()
        record_auth_security_event(
            event_type="oauth.link.conflict",
            summary=f"Blocked duplicate/conflicting {provider.value} OAuth link on user {user.id}",
            actor_acc_user_id=user.id,
            meta={"provider": provider.value},
            standalone=True,
        )
        return OAuthCallbackResult(
            status="error",
            message=f"Conflicting {provider.value.title()} identity link detected.",
            http_status=409,
        )

    now = _utcnow()
    identity = AccOAuthIdentity(
        acc_user_id=user.id,
        provider=provider,
        provider_subject_id=subject_id,
        provider_email=provider_email,
        email_verified=True,
        linked_at=now,
        last_used_at=now,
    )
    if user.email_verified_at is None:
        user.email_verified_at = now
    user.last_login_at = now
    db.session.add(identity)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return OAuthCallbackResult(status="error", message="Conflicting OAuth identity link detected.", http_status=409)

    record_auth_security_event(
        event_type="oauth.linked",
        summary=f"Linked {provider.value} identity to user {user.id} via {method}",
        actor_acc_user_id=user.id,
        meta={"provider": provider.value, "method": method},
        standalone=True,
    )
    send_security_notice_email(
        to_email=user.email,
        full_name=user.full_name,
        headline=f"{provider.value.title()} sign-in linked",
        message_text=(
            f"{provider.value.title()} authentication was linked to your GlassEntials Accounts "
            "profile after explicit confirmation."
        ),
    )

    if requires_email_2fa(user):
        issue_email_otp(user, AccOtpPurpose.LOGIN_2FA)
        return OAuthCallbackResult(
            status="two_fa_required",
            message="Identity linked. Complete two-factor verification to finish signing in.",
            http_status=200,
            user=user,
        )

    return OAuthCallbackResult(status="authenticated", message="Identity linked and signed in.", http_status=200, user=user)
