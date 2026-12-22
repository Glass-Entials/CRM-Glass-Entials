"""Signed CRM -> Accounts handoff verifier and atomic single-use nonce consumption."""

from __future__ import annotations

import base64
import binascii
import datetime
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Optional

from flask import current_app, has_app_context
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from accounts.auth.forms import normalize_email
from accounts.security.db_guard import is_concurrent_db_conflict
from model import AccHandoffNonce, AccHandoffType, db

HANDOFF_ISSUER = "glassentials-crm"
HANDOFF_AUDIENCE = "glassentials-accounts"
MAX_HANDOFF_TTL_SECONDS = 120
MAX_HANDOFF_TOKEN_LENGTH = 4096
CLOCK_SKEW_LEEWAY_SECONDS = 5


def _b64url_decode(segment: str) -> bytes:
    padded = segment + ("=" * ((4 - len(segment) % 4) % 4))
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def _strict_pos_int(val: Any) -> Optional[int]:
    if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
        return None
    return int(val)


def _resolve_handoff_secrets() -> list[str]:
    secrets_list: list[str] = []
    if has_app_context():
        primary = str(current_app.config.get("CRM_ACCOUNTS_HANDOFF_SECRET") or "").strip()
        prev = str(current_app.config.get("CRM_ACCOUNTS_HANDOFF_SECRET_PREVIOUS") or "").strip()
        if primary:
            secrets_list.append(primary)
        if prev and prev != primary:
            secrets_list.append(prev)
    valid = [s for s in secrets_list if len(s.encode("utf-8")) >= 32]
    return valid


@dataclass(frozen=True)
class VerifiedHandoffClaims:
    handoff_type: str
    crm_org_id: int
    crm_user_id: int
    jti: str
    iat: int
    exp: int
    req_id: Optional[int] = None
    owner_mode: Optional[str] = None
    owner_email: Optional[str] = None
    next_path: Optional[str] = None


def sanitize_sso_next_path(raw_path: Any) -> Optional[str]:
    """Allowlist safe relative Accounts Portal destinations for CRM SSO deep-linking."""
    if not isinstance(raw_path, str):
        return None
    val = raw_path.strip()
    if (
        not val
        or len(val) > 250
        or not val.startswith("/")
        or val.startswith("//")
        or "\\" in val
        or "\r" in val
        or "\n" in val
    ):
        return None
    base_part = val.split("?", 1)[0]
    allowed_prefixes = (
        "/dashboard",
        "/quotations",
        "/invoices",
        "/payments",
        "/expenses",
        "/gst-reports",
        "/reports",
        "/finance-settings",
        "/organizations",
    )
    if any(base_part == p or base_part.startswith(p + "/") for p in allowed_prefixes):
        return val
    return None


@dataclass(frozen=True)
class HandoffVerifyResult:
    ok: bool
    message: str
    status_code: int
    claims: Optional[VerifiedHandoffClaims] = None
    reason: str = ""


def verify_and_consume_handoff(
    raw_token: str,
    *,
    expected_handoff_type: str,
    now_ts: Optional[int] = None,
) -> HandoffVerifyResult:
    """Verify HMAC-SHA256 handoff token & atomically consume single-use `jti`."""
    secrets_list = _resolve_handoff_secrets()
    if not secrets_list:
        return HandoffVerifyResult(
            ok=False,
            message="CRM handoff integration secret is not configured.",
            status_code=503,
            reason="secret_unconfigured",
        )

    token = str(raw_token or "").strip()
    if not token or len(token) > MAX_HANDOFF_TOKEN_LENGTH or token.count(".") != 1:
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff token is missing or malformed.",
            status_code=403,
            reason="malformed_token",
        )

    payload_b64, sig_b64 = token.split(".", 1)
    if not payload_b64 or not sig_b64:
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff token is malformed.",
            status_code=403,
            reason="malformed_token",
        )

    try:
        provided_sig = _b64url_decode(sig_b64)
        payload_raw = _b64url_decode(payload_b64)
    except (ValueError, binascii.Error, UnicodeEncodeError):
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff token encoding is invalid.",
            status_code=403,
            reason="invalid_encoding",
        )

    sig_matched = False
    for sec in secrets_list:
        expected_sig = hmac.new(
            sec.encode("utf-8"),
            payload_b64.encode("ascii"),
            hashlib.sha256,
        ).digest()
        if hmac.compare_digest(expected_sig, provided_sig):
            sig_matched = True
            break
    if not sig_matched:
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff signature verification failed.",
            status_code=403,
            reason="invalid_signature",
        )

    try:
        payload = json.loads(payload_raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff payload is invalid.",
            status_code=403,
            reason="invalid_payload",
        )

    if not isinstance(payload, dict):
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff payload is invalid.",
            status_code=403,
            reason="invalid_payload",
        )

    if payload.get("iss") != HANDOFF_ISSUER or payload.get("aud") != HANDOFF_AUDIENCE:
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff issuer or audience mismatch.",
            status_code=403,
            reason="invalid_issuer_or_audience",
        )

    htype = str(payload.get("handoff_type") or "").strip().lower()
    if htype != str(expected_handoff_type).strip().lower():
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff type does not match endpoint.",
            status_code=403,
            reason="handoff_type_mismatch",
        )

    crm_org_id = _strict_pos_int(payload.get("crm_org_id"))
    crm_user_id = _strict_pos_int(payload.get("crm_user_id"))
    if crm_org_id is None or crm_user_id is None:
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff organization or user claim is invalid.",
            status_code=403,
            reason="invalid_identity_claims",
        )

    jti = payload.get("jti")
    if not isinstance(jti, str) or not (8 <= len(jti.strip()) <= 64):
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff nonce claim is invalid.",
            status_code=403,
            reason="invalid_jti",
        )
    jti_clean = jti.strip()

    iat = _strict_pos_int(payload.get("iat"))
    exp = _strict_pos_int(payload.get("exp"))
    if iat is None or exp is None:
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff timestamp claims are invalid.",
            status_code=403,
            reason="invalid_timestamps",
        )

    ttl = exp - iat
    if ttl < 1 or ttl > MAX_HANDOFF_TTL_SECONDS:
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff lifetime exceeds the 120-second limit.",
            status_code=403,
            reason="invalid_ttl",
        )

    current_ts = int(time.time()) if now_ts is None else int(now_ts)
    if iat > current_ts + CLOCK_SKEW_LEEWAY_SECONDS:
        return HandoffVerifyResult(
            ok=False,
            message="Activation handoff issued-at timestamp is in the future.",
            status_code=403,
            reason="future_iat",
        )
    if current_ts > exp:
        return HandoffVerifyResult(
            ok=False,
            message="This activation handoff link has expired. Return to CRM and click the action again.",
            status_code=403,
            reason="expired",
        )

    req_id: Optional[int] = None
    owner_mode: Optional[str] = None
    owner_email: Optional[str] = None
    if htype == AccHandoffType.PATH_B_APPROVE.value:
        req_id = _strict_pos_int(payload.get("req_id"))
        if req_id is None:
            return HandoffVerifyResult(
                ok=False,
                message="Approval handoff is missing a valid activation request ID.",
                status_code=403,
                reason="invalid_req_id",
            )
        owner_mode = str(payload.get("owner_mode") or "self").strip().lower()
        if owner_mode not in ("self", "designated"):
            return HandoffVerifyResult(
                ok=False,
                message="Approval handoff owner designation mode is invalid.",
                status_code=403,
                reason="invalid_owner_mode",
            )
        if owner_mode == "designated":
            owner_email = normalize_email(payload.get("owner_email"))
            if not owner_email:
                return HandoffVerifyResult(
                    ok=False,
                    message="Approval handoff is missing a valid designated Owner email.",
                    status_code=403,
                    reason="invalid_owner_email",
                )

    next_path = sanitize_sso_next_path(payload.get("next_path")) if htype == AccHandoffType.SSO_LAUNCH.value else None

    claims = VerifiedHandoffClaims(
        handoff_type=htype,
        crm_org_id=crm_org_id,
        crm_user_id=crm_user_id,
        jti=jti_clean,
        iat=iat,
        exp=exp,
        req_id=req_id,
        owner_mode=owner_mode,
        owner_email=owner_email,
        next_path=next_path,
    )

    # Atomic single-use nonce insert: persists even if later authorization/conflict checks fail.
    nonce_row = AccHandoffNonce(
        jti=jti_clean,
        handoff_type=AccHandoffType(htype),
        crm_organization_id=crm_org_id,
        crm_user_id=crm_user_id,
        expires_at=datetime.datetime.utcfromtimestamp(exp),
        consumed_at=datetime.datetime.utcnow(),
    )
    db.session.add(nonce_row)
    try:
        db.session.commit()
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return HandoffVerifyResult(
            ok=False,
            message="This activation handoff link has already been used. Initiate a fresh action from CRM.",
            status_code=403,
            reason="replay_detected",
        )

    return HandoffVerifyResult(
        ok=True,
        message="Verified",
        status_code=200,
        claims=claims,
        reason="verified",
    )
