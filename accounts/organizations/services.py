"""Business creation, workspace configuration, and session-scoped switcher services."""

from __future__ import annotations

import datetime
import hashlib
import re
import secrets
from dataclasses import dataclass
from typing import Optional

from flask import current_app, has_app_context, session

from accounts.auth.forms import normalize_email
from accounts.security.audit import record_audit_event, record_rbac_denied
from accounts.security.permissions import has_permission, normalize_role
from accounts.security.tokens import SESSION_ACTIVE_ORG_ID_KEY
from accounts.utils.email import send_invitation_email
from model import (
    AccAccountingMethod,
    AccInvitation,
    AccInvitationPurpose,
    AccMemberStatus,
    AccOrgMember,
    AccOrgRole,
    AccOrgWorkspace,
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccUser,
    db,
)

_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")
_PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]{1}$")
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
_SLUG_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")


def _utcnow() -> datetime.datetime:
    return datetime.datetime.utcnow()


def _public_base_url() -> str:
    if has_app_context():
        val = str(current_app.config.get("ACCOUNTS_PUBLIC_BASE_URL") or "").strip().rstrip("/")
        if val:
            return val
    return "https://accounts.glassentials.in"


def _invite_ttl_hours(*, owner_designation: bool = False) -> int:
    if has_app_context():
        key = "ACCOUNTS_OWNER_INVITE_TTL_HOURS" if owner_designation else "ACCOUNTS_INVITE_TTL_HOURS"
        default = 168 if owner_designation else 72
        return max(1, int(current_app.config.get(key) or default))
    return 168 if owner_designation else 72


def slugify_business_name(name: str) -> str:
    cleaned = _SLUG_NON_ALNUM_RE.sub("-", str(name or "").strip().lower()).strip("-")
    return (cleaned[:120] or "business").strip("-")


def _allocate_unique_slug(base_name: str, *, requested_slug: Optional[str] = None) -> str:
    base = slugify_business_name(requested_slug or base_name)
    candidate = base[:130]
    if db.session.query(AccOrganization.id).filter(AccOrganization.slug == candidate).first() is None:
        return candidate
    for _ in range(12):
        suffix = secrets.token_hex(3)
        cand = f"{base[:120]}-{suffix}"
        if db.session.query(AccOrganization.id).filter(AccOrganization.slug == cand).first() is None:
            return cand
    return f"org-{secrets.token_hex(6)}"


def _allocate_unique_acc_code() -> str:
    alphabet = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
    for _ in range(16):
        code = "ACC-" + "".join(secrets.choice(alphabet) for _ in range(6))
        if db.session.query(AccOrganization.id).filter(AccOrganization.acc_code == code).first() is None:
            return code
    return "ACC-" + secrets.token_hex(4).upper()


def _validate_org_metadata(
    *,
    name: str,
    legal_name: Optional[str] = None,
    gstin: Optional[str] = None,
    pan: Optional[str] = None,
    state_name: Optional[str] = None,
    state_code: Optional[str] = None,
    fiscal_year_start_month: int | str = 4,
    base_currency: str = "INR",
    accounting_method: str = "accrual",
) -> tuple[Optional[dict], Optional[str]]:
    clean_name = re.sub(r"\s+", " ", str(name or "")).strip()
    if len(clean_name) < 2 or len(clean_name) > 150:
        return None, "Business name must be between 2 and 150 characters."

    clean_legal = re.sub(r"\s+", " ", str(legal_name or "")).strip()[:200] or None
    clean_gstin = re.sub(r"\s+", "", str(gstin or "")).upper() or None
    if clean_gstin and not _GSTIN_RE.match(clean_gstin):
        return None, "Enter a valid 15-character GSTIN or leave blank."

    clean_pan = re.sub(r"\s+", "", str(pan or "")).upper() or None
    if clean_pan and not _PAN_RE.match(clean_pan):
        return None, "Enter a valid 10-character PAN or leave blank."

    clean_state = re.sub(r"\s+", " ", str(state_name or "")).strip()[:100] or None
    clean_state_code = re.sub(r"\s+", "", str(state_code or "")).upper()[:5] or None

    try:
        fy_month = int(fiscal_year_start_month)
    except (TypeError, ValueError):
        return None, "Fiscal year start month must be between 1 and 12."
    if fy_month < 1 or fy_month > 12:
        return None, "Fiscal year start month must be between 1 and 12."

    clean_curr = str(base_currency or "INR").strip().upper()
    if not _CURRENCY_RE.match(clean_curr):
        return None, "Base currency must be a 3-letter ISO code (e.g. INR, USD)."

    method_norm = str(accounting_method or "accrual").strip().lower()
    if method_norm == AccAccountingMethod.ACCRUAL.value:
        method_enum = AccAccountingMethod.ACCRUAL
    elif method_norm == AccAccountingMethod.CASH.value:
        method_enum = AccAccountingMethod.CASH
    else:
        return None, "Accounting method must be Accrual or Cash."

    return {
        "name": clean_name,
        "legal_name": clean_legal,
        "gstin": clean_gstin,
        "pan": clean_pan,
        "state_name": clean_state,
        "state_code": clean_state_code,
        "fiscal_year_start_month": fy_month,
        "base_currency": clean_curr,
        "accounting_method": method_enum,
    }, None


@dataclass
class CreateBusinessResult:
    ok: bool
    message: str
    organization: Optional[AccOrganization] = None
    member: Optional[AccOrgMember] = None
    status_code: int = 200


def create_standalone_business(
    *,
    creator: AccUser,
    name: str,
    legal_name: Optional[str] = None,
    requested_slug: Optional[str] = None,
    gstin: Optional[str] = None,
    pan: Optional[str] = None,
    state_name: Optional[str] = None,
    state_code: Optional[str] = None,
    fiscal_year_start_month: int | str = 4,
    base_currency: str = "INR",
    accounting_method: str = "accrual",
    owner_mode: str = "self",
    designated_owner_email: Optional[str] = None,
) -> CreateBusinessResult:
    """Atomically create an `accounts_only` business, workspace, and Owner/Admin membership."""
    if not isinstance(creator, AccUser) or not bool(creator.is_active) or creator.email_verified_at is None:
        return CreateBusinessResult(ok=False, message="Verified active user required.", status_code=403)

    parsed, val_err = _validate_org_metadata(
        name=name,
        legal_name=legal_name,
        gstin=gstin,
        pan=pan,
        state_name=state_name,
        state_code=state_code,
        fiscal_year_start_month=fiscal_year_start_month,
        base_currency=base_currency,
        accounting_method=accounting_method,
    )
    if val_err or not parsed:
        return CreateBusinessResult(ok=False, message=val_err or "Invalid business details.", status_code=400)

    mode = str(owner_mode or "self").strip().lower()
    if mode not in ("self", "designated"):
        return CreateBusinessResult(ok=False, message="Invalid owner designation option.", status_code=400)

    norm_owner_email: Optional[str] = None
    if mode == "designated":
        norm_owner_email = normalize_email(designated_owner_email)
        if not norm_owner_email:
            return CreateBusinessResult(
                ok=False,
                message="Enter a valid email address for the designated Owner.",
                status_code=400,
            )
        if norm_owner_email == creator.email:
            mode = "self"

    # Reject explicit duplicate slug if caller requested one manually; otherwise allocate unique slug
    if requested_slug:
        clean_req_slug = slugify_business_name(requested_slug)
        if db.session.query(AccOrganization.id).filter(AccOrganization.slug == clean_req_slug).first() is not None:
            return CreateBusinessResult(
                ok=False,
                message="A business with this URL slug already exists. Choose a different slug.",
                status_code=409,
            )
        final_slug = clean_req_slug
    else:
        final_slug = _allocate_unique_slug(parsed["name"])

    acc_code = _allocate_unique_acc_code()
    now = _utcnow()
    is_self = mode == "self"

    org = AccOrganization(
        crm_organization_id=None,
        name=parsed["name"],
        legal_name=parsed["legal_name"],
        slug=final_slug,
        acc_code=acc_code,
        origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
        status=AccOrganizationStatus.ACTIVE if is_self else AccOrganizationStatus.PENDING_OWNER,
        gstin=parsed["gstin"],
        pan=parsed["pan"],
        state_name=parsed["state_name"],
        state_code=parsed["state_code"],
        created_by_acc_user_id=creator.id,
        created_at=now,
        updated_at=now,
    )
    db.session.add(org)
    db.session.flush()

    workspace = AccOrgWorkspace(
        acc_organization_id=org.id,
        fiscal_year_start_month=parsed["fiscal_year_start_month"],
        base_currency=parsed["base_currency"],
        accounting_method=parsed["accounting_method"],
        crm_sync_enabled=False,
        activated_at=now if is_self else None,
        activated_by_acc_user_id=creator.id if is_self else None,
    )
    db.session.add(workspace)

    creator_member = AccOrgMember(
        acc_organization_id=org.id,
        acc_user_id=creator.id,
        role=AccOrgRole.OWNER if is_self else AccOrgRole.ADMIN,
        status=AccMemberStatus.ACTIVE,
        active_slot_sentinel=1,
        invited_by_acc_user_id=creator.id,
        joined_at=now,
    )
    db.session.add(creator_member)

    raw_owner_token: Optional[str] = None
    owner_ttl_hours = _invite_ttl_hours(owner_designation=True)
    if not is_self and norm_owner_email:
        raw_owner_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_owner_token.encode("utf-8")).hexdigest()
        owner_inv = AccInvitation(
            acc_organization_id=org.id,
            email=norm_owner_email,
            role=AccOrgRole.OWNER,
            invitation_purpose=AccInvitationPurpose.DESIGNATED_OWNER,
            token_hash=token_hash,
            pending_slot_sentinel=1,
            invited_by_acc_user_id=creator.id,
            expires_at=now + datetime.timedelta(hours=owner_ttl_hours),
            created_at=now,
        )
        db.session.add(owner_inv)

    db.session.commit()

    record_audit_event(
        event_type="org.created",
        summary=f"Created standalone business '{org.name}' ({org.acc_code}, mode={mode})",
        acc_organization_id=org.id,
        actor_acc_user_id=creator.id,
        entity_type="acc_organization",
        entity_id=org.id,
        meta={
            "origin": AccOrganizationOrigin.ACCOUNTS_ONLY.value,
            "status": org.status.value,
            "owner_mode": mode,
            "creator_role": creator_member.role.value,
        },
        standalone=True,
    )

    if is_self:
        session[SESSION_ACTIVE_ORG_ID_KEY] = int(org.id)
        return CreateBusinessResult(
            ok=True,
            message=f"Business '{org.name}' created cleanly.",
            organization=org,
            member=creator_member,
            status_code=201,
        )

    if raw_owner_token and norm_owner_email:
        accept_url = f"{_public_base_url()}/invitations/{raw_owner_token}"
        send_invitation_email(
            to_email=norm_owner_email,
            org_name=org.name,
            role_name=AccOrgRole.OWNER.value,
            inviter_name=creator.full_name,
            accept_url=accept_url,
            expires_hours=owner_ttl_hours,
            is_owner_designation=True,
        )
        record_audit_event(
            event_type="member.invited",
            summary=f"Sent designated Owner invitation for '{org.name}' to {norm_owner_email}",
            acc_organization_id=org.id,
            actor_acc_user_id=creator.id,
            entity_type="acc_invitation",
            meta={"email": norm_owner_email, "role": "owner", "purpose": "designated_owner"},
            standalone=True,
        )

    return CreateBusinessResult(
        ok=True,
        message=(
            f"Business '{org.name}' created in Pending Owner state. "
            f"Operations remain locked until {norm_owner_email} accepts ownership."
        ),
        organization=org,
        member=creator_member,
        status_code=201,
    )


def list_user_memberships(acc_user_id: int) -> list[tuple[AccOrgMember, AccOrganization]]:
    """Return all non-removed memberships ordered cleanly (ACTIVE orgs first)."""
    rows = (
        db.session.query(AccOrgMember, AccOrganization)
        .populate_existing()
        .join(AccOrganization, AccOrgMember.acc_organization_id == AccOrganization.id)
        .filter(
            AccOrgMember.acc_user_id == int(acc_user_id),
            AccOrgMember.status != AccMemberStatus.REMOVED,
        )
        .order_by(AccOrganization.name.asc(), AccOrgMember.id.asc())
        .all()
    )
    return rows


def list_active_usable_memberships(acc_user_id: int) -> list[tuple[AccOrgMember, AccOrganization]]:
    """Return strictly ACTIVE memberships in ACTIVE organizations (for switcher)."""
    return [
        (m, o)
        for m, o in list_user_memberships(acc_user_id)
        if m.status == AccMemberStatus.ACTIVE and o.status == AccOrganizationStatus.ACTIVE
    ]


def list_pending_invitations_for_user(email: Optional[str]) -> list[tuple[AccInvitation, AccOrganization]]:
    """List unexpired, unrevoked, unaccepted invitations matching the user's verified email."""
    norm = normalize_email(email)
    if not norm:
        return []
    now = _utcnow()
    return (
        db.session.query(AccInvitation, AccOrganization)
        .join(AccOrganization, AccInvitation.acc_organization_id == AccOrganization.id)
        .filter(
            AccInvitation.email == norm,
            AccInvitation.accepted_at.is_(None),
            AccInvitation.revoked_at.is_(None),
            AccInvitation.expires_at > now,
        )
        .order_by(AccInvitation.created_at.desc())
        .all()
    )


def switch_active_workspace(*, user: AccUser, target_org_id: Optional[int]) -> tuple[bool, str, int, Optional[AccOrganization]]:
    """Server-verified session-only workspace switch (ZERO DB mutations to user or CRM)."""
    if target_org_id is None or isinstance(target_org_id, bool) or int(target_org_id) <= 0:
        record_rbac_denied(
            acc_organization_id=None,
            actor_acc_user_id=user.id,
            role=None,
            required_permissions=("org.switch",),
            missing_permissions=("org.switch",),
            reason="invalid_switch_target",
            standalone=True,
        )
        return False, "Select a valid business workspace.", 400, None

    oid = int(target_org_id)
    member = (
        db.session.query(AccOrgMember)
        .populate_existing()
        .filter(
            AccOrgMember.acc_organization_id == oid,
            AccOrgMember.acc_user_id == user.id,
            AccOrgMember.status != AccMemberStatus.REMOVED,
        )
        .one_or_none()
    )
    if member is None or member.status != AccMemberStatus.ACTIVE:
        record_rbac_denied(
            acc_organization_id=oid,
            actor_acc_user_id=user.id,
            role=normalize_role(getattr(member, "role", None)),
            required_permissions=("org.switch",),
            missing_permissions=("org.switch",),
            reason="switch_denied_non_active_member",
            standalone=True,
        )
        return False, "Active membership in the target business is required.", 403, None

    if not has_permission(member.role, "org.switch"):
        record_rbac_denied(
            acc_organization_id=oid,
            actor_acc_user_id=user.id,
            role=normalize_role(member.role),
            required_permissions=("org.switch",),
            missing_permissions=("org.switch",),
            reason="switch_permission_denied",
            standalone=True,
        )
        return False, "You do not have permission to switch to this business.", 403, None

    org = (
        db.session.query(AccOrganization)
        .populate_existing()
        .filter(AccOrganization.id == oid)
        .one_or_none()
    )
    if org is None or org.status != AccOrganizationStatus.ACTIVE:
        record_rbac_denied(
            acc_organization_id=oid,
            actor_acc_user_id=user.id,
            role=normalize_role(member.role),
            required_permissions=("org.switch",),
            missing_permissions=("org.switch",),
            reason="switch_denied_inactive_org",
            standalone=True,
        )
        msg = (
            "Workspace awaiting designated Owner acceptance."
            if org is not None and org.status == AccOrganizationStatus.PENDING_OWNER
            else "Target business workspace is not active."
        )
        return False, msg, 403, None

    prev_org_id = session.get(SESSION_ACTIVE_ORG_ID_KEY)
    session[SESSION_ACTIVE_ORG_ID_KEY] = int(org.id)
    record_audit_event(
        event_type="org.switched",
        summary=f"Switched active workspace to '{org.name}' ({org.acc_code})",
        acc_organization_id=org.id,
        actor_acc_user_id=user.id,
        entity_type="acc_organization",
        entity_id=org.id,
        meta={"from_org_id": prev_org_id, "to_org_id": org.id},
        standalone=True,
    )
    return True, f"Switched to {org.name}.", 200, org


def update_organization_settings(
    *,
    org: AccOrganization,
    actor: AccUser,
    name: str,
    legal_name: Optional[str] = None,
    gstin: Optional[str] = None,
    pan: Optional[str] = None,
    state_name: Optional[str] = None,
    state_code: Optional[str] = None,
    fiscal_year_start_month: int | str = 4,
    base_currency: str = "INR",
    accounting_method: str = "accrual",
) -> tuple[bool, str]:
    """Update active business and workspace settings under RBAC (`org.settings.manage`)."""
    parsed, err = _validate_org_metadata(
        name=name,
        legal_name=legal_name,
        gstin=gstin,
        pan=pan,
        state_name=state_name,
        state_code=state_code,
        fiscal_year_start_month=fiscal_year_start_month,
        base_currency=base_currency,
        accounting_method=accounting_method,
    )
    if err or not parsed:
        return False, err or "Invalid settings."

    ws = org.workspace
    if ws is None:
        ws = AccOrgWorkspace(acc_organization_id=org.id)
        db.session.add(ws)

    org.name = parsed["name"]
    org.legal_name = parsed["legal_name"]
    org.gstin = parsed["gstin"]
    org.pan = parsed["pan"]
    org.state_name = parsed["state_name"]
    org.state_code = parsed["state_code"]
    ws.fiscal_year_start_month = parsed["fiscal_year_start_month"]
    ws.base_currency = parsed["base_currency"]
    ws.accounting_method = parsed["accounting_method"]
    db.session.commit()

    record_audit_event(
        event_type="org.settings_updated",
        summary=f"Updated workspace settings for '{org.name}'",
        acc_organization_id=org.id,
        actor_acc_user_id=actor.id,
        entity_type="acc_organization",
        entity_id=org.id,
        meta={"base_currency": ws.base_currency, "accounting_method": ws.accounting_method.value},
        standalone=True,
    )
    return True, "Business settings updated."


def archive_organization(*, org: AccOrganization, actor: AccUser) -> tuple[bool, str]:
    """Archive an organization (`org.archive`, Owner only)."""
    now = _utcnow()
    org.status = AccOrganizationStatus.ARCHIVED
    org.archived_at = now
    db.session.commit()
    session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)

    record_audit_event(
        event_type="org.archived",
        summary=f"Archived organization '{org.name}' ({org.acc_code})",
        acc_organization_id=org.id,
        actor_acc_user_id=actor.id,
        entity_type="acc_organization",
        entity_id=org.id,
        standalone=True,
    )
    return True, f"Business '{org.name}' has been archived."
