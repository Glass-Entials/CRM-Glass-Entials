"""Pure-stdlib HMAC-SHA256 signer for CRM -> Accounts activation handoffs (ADR-004).

Maintains clean isolation between CRM and Accounts: uses zero Flask/ORM state and
enforces dedicated >= 32-byte `CRM_ACCOUNTS_HANDOFF_SECRET` and <= 120s token TTL.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Mapping, Optional

HANDOFF_ISSUER = "glassentials-crm"
HANDOFF_AUDIENCE = "glassentials-accounts"
MAX_HANDOFF_TTL_SECONDS = 120


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def sign_crm_accounts_handoff(
    *,
    secret: str,
    handoff_type: str,
    crm_org_id: int,
    crm_user_id: int,
    ttl_seconds: int = MAX_HANDOFF_TTL_SECONDS,
    extra_claims: Optional[Mapping[str, Any]] = None,
) -> str:
    """Create a short-lived HMAC-SHA256 signed handoff token (`b64(payload).b64(sig)`)."""
    secret_str = str(secret or "").strip()
    if len(secret_str.encode("utf-8")) < 32:
        raise ValueError(
            "CRM_ACCOUNTS_HANDOFF_SECRET must be configured with at least 32 bytes."
        )

    htype = str(handoff_type or "").strip().lower()
    if htype not in ("path_a_activate", "path_b_approve", "sso_launch"):
        raise ValueError(f"Unsupported CRM handoff_type '{handoff_type}'.")

    if isinstance(crm_org_id, bool) or int(crm_org_id) <= 0:
        raise ValueError("Valid crm_org_id > 0 is required.")
    if isinstance(crm_user_id, bool) or int(crm_user_id) <= 0:
        raise ValueError("Valid crm_user_id > 0 is required.")

    ttl = int(ttl_seconds)
    if ttl < 1 or ttl > MAX_HANDOFF_TTL_SECONDS:
        raise ValueError(f"Handoff TTL must be between 1 and {MAX_HANDOFF_TTL_SECONDS} seconds.")

    now_ts = int(time.time())
    payload: dict[str, Any] = {
        "iss": HANDOFF_ISSUER,
        "aud": HANDOFF_AUDIENCE,
        "handoff_type": htype,
        "crm_org_id": int(crm_org_id),
        "crm_user_id": int(crm_user_id),
        "jti": secrets.token_hex(16),
        "iat": now_ts,
        "exp": now_ts + ttl,
    }
    if extra_claims:
        for k, v in extra_claims.items():
            if k not in payload and v is not None:
                payload[str(k)] = v

    payload_bytes = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig = hmac.new(
        secret_str.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"
