"""Input normalization and validation helpers for GlassEntials Accounts auth."""

from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlparse

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,63}$")
_INDIAN_10_RE = re.compile(r"^[6-9]\d{9}$")
_INDIAN_12_RE = re.compile(r"^91[6-9]\d{9}$")
_E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")
_SPECIAL_CHAR_RE = re.compile(r"[^A-Za-z0-9\s]")
_OTP_6_RE = re.compile(r"^\d{6}$")


def normalize_email(raw_email: Optional[str]) -> Optional[str]:
    """Strip & lowercase email, returning None if malformed or empty."""
    if not isinstance(raw_email, str):
        return None
    candidate = raw_email.strip().lower()
    if not candidate or len(candidate) > 150 or not _EMAIL_RE.match(candidate):
        return None
    return candidate


def normalize_phone_e164(raw_phone: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """Canonicalize mobile numbers per `SECURITY_MODEL.md` Section 2.2.

    Returns `(normalized_phone, error_message)`:
    - Empty/whitespace input returns `(None, None)` so `UNIQUE(phone_e164)` permits SQL NULL.
    - 10 digits `^[6-9]\\d{9}$` -> `+91<digits>`
    - 12 digits `^91[6-9]\\d{9}$` -> `+<digits>`
    - Valid `^+ [1-9]\\d{6,14}$` -> preserved
    - Anything else returns `(None, "error...")`.
    """
    if raw_phone is None:
        return None, None
    stripped = re.sub(r"[\s\-().]", "", str(raw_phone))
    if not stripped:
        return None, None

    if _INDIAN_10_RE.match(stripped):
        return f"+91{stripped}", None
    if _INDIAN_12_RE.match(stripped):
        return f"+{stripped}", None
    if _E164_RE.match(stripped):
        return stripped, None

    return None, "Enter a valid mobile number (e.g. 9876543210 or +919876543210)."


def validate_full_name(raw_name: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    """Normalize and validate user full name."""
    cleaned = re.sub(r"\s+", " ", str(raw_name or "")).strip()
    if len(cleaned) < 2 or len(cleaned) > 120:
        return None, "Full name must be between 2 and 120 characters."
    return cleaned, None


def validate_password_strength(password: Optional[str]) -> tuple[bool, Optional[str]]:
    """Enforce strong password rules per `SECURITY_MODEL.md` Section 1."""
    if not isinstance(password, str) or len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if len(password) > 128:
        return False, "Password must not exceed 128 characters."
    if not any(ch.isupper() for ch in password):
        return False, "Password must contain at least one uppercase letter."
    if not any(ch.islower() for ch in password):
        return False, "Password must contain at least one lowercase letter."
    if not any(ch.isdigit() for ch in password):
        return False, "Password must contain at least one number."
    if not _SPECIAL_CHAR_RE.search(password):
        return False, "Password must contain at least one special character."
    return True, None


def normalize_otp_code(raw_code: Optional[str]) -> Optional[str]:
    """Validate strictly 6-digit numeric OTP code."""
    cleaned = re.sub(r"\s+", "", str(raw_code or ""))
    if not _OTP_6_RE.match(cleaned):
        return None
    return cleaned


def is_safe_next_url(target: Optional[str]) -> Optional[str]:
    """Accept strictly relative app paths for post-auth redirects (prevent open redirects)."""
    raw = str(target or "").strip()
    if not raw or not raw.startswith("/") or raw.startswith("//") or "\\" in raw:
        return None
    parsed = urlparse(raw)
    if parsed.scheme or parsed.netloc:
        return None
    return raw
