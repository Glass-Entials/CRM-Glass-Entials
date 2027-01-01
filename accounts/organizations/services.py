"""Business creation, workspace configuration, and session-scoped switcher services."""

from __future__ import annotations

import datetime
import hashlib
import re
import secrets
from dataclasses import dataclass
from typing import Optional

from flask import current_app, has_app_context, has_request_context, session
from sqlalchemy import update as sa_update
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from accounts.auth.forms import normalize_email
from accounts.security.audit import record_audit_event, record_rbac_denied
from accounts.security.db_guard import is_concurrent_db_conflict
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
    address: Optional[str] = None,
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

    raw_addr = re.sub(r"\s+", " ", str(address or "")).strip()
    if len(raw_addr) > 500:
        return None, "Business address cannot exceed 500 characters."
    clean_address = raw_addr or None

    clean_state = re.sub(r"\s+", " ", str(state_name or "")).strip()[:100] or None
    clean_state_code = re.sub(r"\s+", "", str(state_code or "")).upper() or None
    if clean_state_code and not re.match(r"^[A-Z0-9]{1,5}$", clean_state_code):
        return None, "Enter a valid state code (up to 5 letters or digits) or leave blank."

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
        "address": clean_address,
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
    owner_invitation: Optional[AccInvitation] = None
    delivery_succeeded: bool = True
    status_code: int = 200


@dataclass
class DesignatedOwnerRecoveryResult:
    ok: bool
    message: str
    status_code: int = 200
    invitation: Optional[AccInvitation] = None
    delivery_succeeded: bool = False


def create_standalone_business(
    *,
    creator: AccUser,
    name: str,
    legal_name: Optional[str] = None,
    requested_slug: Optional[str] = None,
    gstin: Optional[str] = None,
    pan: Optional[str] = None,
    address: Optional[str] = None,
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
        address=address,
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
        address=parsed["address"],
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
    owner_inv: Optional[AccInvitation] = None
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
            delivery_status="pending",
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
        if has_request_context():
            session[SESSION_ACTIVE_ORG_ID_KEY] = int(org.id)
        return CreateBusinessResult(
            ok=True,
            message=f"Business '{org.name}' created cleanly.",
            organization=org,
            member=creator_member,
            delivery_succeeded=True,
            status_code=201,
        )

    delivered = False
    if raw_owner_token and norm_owner_email and owner_inv is not None:
        accept_url = f"{_public_base_url()}/invitations/{raw_owner_token}"
        delivered = bool(
            send_invitation_email(
                to_email=norm_owner_email,
                org_name=org.name,
                role_name=AccOrgRole.OWNER.value,
                inviter_name=creator.full_name,
                accept_url=accept_url,
                expires_hours=owner_ttl_hours,
                is_owner_designation=True,
            )
        )
        owner_inv.last_delivery_attempt_at = _utcnow()
        owner_inv.delivery_status = "sent" if delivered else "failed"
        owner_inv.delivery_error = (
            None if delivered else "Email delivery failed or mail transport unavailable."
        )
        db.session.commit()

        record_audit_event(
            event_type="member.invited",
            summary=(
                f"Sent designated Owner invitation for '{org.name}' to {norm_owner_email}"
                if delivered
                else f"Created designated Owner invitation for '{org.name}' ({norm_owner_email}) with failed delivery"
            ),
            acc_organization_id=org.id,
            actor_acc_user_id=creator.id,
            entity_type="acc_invitation",
            entity_id=owner_inv.id,
            meta={
                "email": norm_owner_email,
                "role": "owner",
                "purpose": "designated_owner",
                "delivery_status": owner_inv.delivery_status,
            },
            standalone=True,
        )
        if not delivered:
            record_audit_event(
                event_type="member.invite_delivery_failed",
                summary=(
                    f"Designated Owner invitation email delivery failed for '{org.name}' "
                    f"({norm_owner_email})"
                ),
                acc_organization_id=org.id,
                actor_acc_user_id=creator.id,
                entity_type="acc_invitation",
                entity_id=owner_inv.id,
                meta={
                    "email": norm_owner_email,
                    "role": "owner",
                    "purpose": "designated_owner",
                    "recoverable": True,
                },
                standalone=True,
            )

    if not delivered:
        return CreateBusinessResult(
            ok=True,
            message=(
                f"Business '{org.name}' created in Pending Owner state, but email delivery to "
                f"{norm_owner_email} failed. Use Resend / Reissue Invitation on the workspace page."
            ),
            organization=org,
            member=creator_member,
            owner_invitation=owner_inv,
            delivery_succeeded=False,
            status_code=201,
        )

    return CreateBusinessResult(
        ok=True,
        message=(
            f"Business '{org.name}' created in Pending Owner state. "
            f"Operations remain locked until {norm_owner_email} accepts ownership."
        ),
        organization=org,
        member=creator_member,
        owner_invitation=owner_inv,
        delivery_succeeded=True,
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
    address: Optional[str] = None,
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
        address=address,
        state_name=state_name,
        state_code=state_code,
        fiscal_year_start_month=fiscal_year_start_month,
        base_currency=base_currency,
        accounting_method=accounting_method,
    )
    if err or not parsed:
        return False, err or "Invalid settings."

    try:
        locked_org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .with_for_update()
            .filter(AccOrganization.id == int(org.id))
            .one_or_none()
        )
        if locked_org is None or locked_org.status != AccOrganizationStatus.ACTIVE:
            db.session.rollback()
            return False, "Only active business workspaces can update settings."

        ws = (
            db.session.query(AccOrgWorkspace)
            .populate_existing()
            .with_for_update()
            .filter(AccOrgWorkspace.acc_organization_id == locked_org.id)
            .one_or_none()
        )
        if ws is None:
            ws = AccOrgWorkspace(acc_organization_id=locked_org.id)
            db.session.add(ws)

        now = _utcnow()
        locked_org.name = parsed["name"]
        locked_org.legal_name = parsed["legal_name"]
        locked_org.gstin = parsed["gstin"]
        locked_org.pan = parsed["pan"]
        locked_org.address = parsed["address"]
        locked_org.state_name = parsed["state_name"]
        locked_org.state_code = parsed["state_code"]
        locked_org.updated_at = now
        ws.fiscal_year_start_month = parsed["fiscal_year_start_month"]
        ws.base_currency = parsed["base_currency"]
        ws.accounting_method = parsed["accounting_method"]
        ws.updated_at = now
        db.session.commit()
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return False, "Could not save settings due to a concurrent update. Please retry."

    record_audit_event(
        event_type="org.settings_updated",
        summary=f"Updated workspace settings for '{locked_org.name}'",
        acc_organization_id=locked_org.id,
        actor_acc_user_id=actor.id,
        entity_type="acc_organization",
        entity_id=locked_org.id,
        meta={
            "base_currency": ws.base_currency,
            "accounting_method": ws.accounting_method.value,
            "fiscal_year_start_month": ws.fiscal_year_start_month,
            "has_address": bool(locked_org.address),
            "has_gstin": bool(locked_org.gstin),
            "has_pan": bool(locked_org.pan),
        },
        standalone=True,
    )
    return True, "Business settings updated."


def archive_organization(
    *,
    org: AccOrganization,
    actor: AccUser,
    confirm_code: str = "",
    confirm_ack: bool = False,
) -> tuple[bool, str, int]:
    """Archive an organization (`org.archive`, Owner only) with explicit confirmation."""
    now = _utcnow()
    revoked_count = 0
    try:
        locked_org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .with_for_update()
            .filter(AccOrganization.id == int(org.id))
            .one_or_none()
        )
        if locked_org is None:
            db.session.rollback()
            return False, "Organization not found.", 404
        if locked_org.status == AccOrganizationStatus.ARCHIVED:
            db.session.rollback()
            return False, "This business workspace is already archived.", 409

        actor_member = (
            db.session.query(AccOrgMember)
            .populate_existing()
            .with_for_update()
            .filter(
                AccOrgMember.acc_organization_id == locked_org.id,
                AccOrgMember.acc_user_id == int(actor.id),
                AccOrgMember.status != AccMemberStatus.REMOVED,
            )
            .one_or_none()
        )
        if (
            actor_member is None
            or actor_member.status != AccMemberStatus.ACTIVE
            or actor_member.role != AccOrgRole.OWNER
        ):
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=locked_org.id,
                actor_acc_user_id=actor.id,
                role=normalize_role(getattr(actor_member, "role", None)),
                required_permissions=("org.archive",),
                missing_permissions=("org.archive",),
                reason="archive_requires_active_owner",
                standalone=True,
            )
            return False, "Only an active Owner can archive this business workspace.", 403

        if not bool(confirm_ack) or (
            str(confirm_code or "").strip().upper() != locked_org.acc_code.upper()
        ):
            db.session.rollback()
            return (
                False,
                f"To archive this business, tick confirmation and enter exact workspace code '{locked_org.acc_code}'.",
                400,
            )

        open_invites = (
            db.session.query(AccInvitation)
            .populate_existing()
            .with_for_update()
            .filter(
                AccInvitation.acc_organization_id == locked_org.id,
                AccInvitation.accepted_at.is_(None),
                AccInvitation.revoked_at.is_(None),
            )
            .order_by(AccInvitation.id.asc())
            .all()
        )
        for inv in open_invites:
            inv.revoked_at = now
            inv.is_deleted = True
            inv.deleted_at = now
            inv.deleted_by_acc_user_id = actor.id
            revoked_count += 1

        locked_org.status = AccOrganizationStatus.ARCHIVED
        locked_org.archived_at = now
        locked_org.updated_at = now
        locked_org.is_deleted = True
        locked_org.deleted_at = now
        locked_org.deleted_by_acc_user_id = actor.id
        db.session.commit()
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return False, "Could not archive organization due to a concurrent update.", 409

    if has_request_context():
        session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)

    record_audit_event(
        event_type="org.archived",
        summary=f"Archived organization '{locked_org.name}' ({locked_org.acc_code})",
        acc_organization_id=locked_org.id,
        actor_acc_user_id=actor.id,
        entity_type="acc_organization",
        entity_id=locked_org.id,
        meta={
            "acc_code": locked_org.acc_code,
            "origin": locked_org.origin.value,
            "revoked_pending_invites": revoked_count,
        },
        standalone=True,
    )
    return True, f"Business '{locked_org.name}' has been archived.", 200


def get_organization_settings_context(
    org: AccOrganization,
    *,
    actor_member: Optional[AccOrgMember] = None,
) -> dict:
    """Gather organization status, ownership, and governance metadata for Settings UI."""
    rows = (
        db.session.query(AccOrgMember, AccUser)
        .join(AccUser, AccOrgMember.acc_user_id == AccUser.id)
        .filter(
            AccOrgMember.acc_organization_id == int(org.id),
            AccOrgMember.status != AccMemberStatus.REMOVED,
        )
        .order_by(AccOrgMember.joined_at.asc(), AccOrgMember.id.asc())
        .all()
    )
    active_owners = [
        (m, u) for m, u in rows if m.status == AccMemberStatus.ACTIVE and m.role == AccOrgRole.OWNER
    ]
    active_members = [(m, u) for m, u in rows if m.status == AccMemberStatus.ACTIVE]
    suspended_members = [(m, u) for m, u in rows if m.status == AccMemberStatus.SUSPENDED]
    actor_id = int(actor_member.id) if actor_member is not None else -1
    transfer_candidates = [
        (m, u)
        for m, u in active_members
        if int(m.id) != actor_id and bool(u.is_active) and u.email_verified_at is not None
    ]
    now = _utcnow()
    pending_invite_count = (
        db.session.query(AccInvitation.id)
        .filter(
            AccInvitation.acc_organization_id == int(org.id),
            AccInvitation.accepted_at.is_(None),
            AccInvitation.revoked_at.is_(None),
            AccInvitation.expires_at > now,
        )
        .count()
    )
    crm_org_summary = None
    if org.origin == AccOrganizationOrigin.CRM_LINKED and org.crm_organization_id:
        from accounts.repositories.crm_reader import CRMReaderRepository

        crm_org_summary = CRMReaderRepository.get_organization_by_id(org.crm_organization_id)

    return {
        "active_owner_count": len(active_owners),
        "active_member_count": len(active_members),
        "suspended_member_count": len(suspended_members),
        "pending_invite_count": pending_invite_count,
        "active_owners": active_owners,
        "transfer_candidates": transfer_candidates,
        "crm_org_summary": crm_org_summary,
    }


def _build_owner_invite_status_dict(inv: AccInvitation, *, now: Optional[datetime.datetime] = None) -> dict:
    ts = now or _utcnow()
    is_expired = inv.accepted_at is None and inv.revoked_at is None and inv.expires_at <= ts
    is_pending = inv.accepted_at is None and inv.revoked_at is None and inv.expires_at > ts
    delivery_status = str(inv.delivery_status or "pending")
    return {
        "invitation_id": int(inv.id),
        "email": inv.email,
        "delivery_status": delivery_status,
        "delivery_error": inv.delivery_error,
        "last_delivery_attempt_at": inv.last_delivery_attempt_at,
        "created_at": inv.created_at,
        "expires_at": inv.expires_at,
        "accepted_at": inv.accepted_at,
        "revoked_at": inv.revoked_at,
        "is_expired": is_expired,
        "is_pending": is_pending,
        "delivery_failed": delivery_status == "failed",
        "can_reissue": inv.accepted_at is None,
    }


def _authorize_pending_owner_recovery(
    *,
    org_id: int,
    actor: AccUser,
    for_update: bool = False,
) -> tuple[Optional[AccOrganization], Optional[AccOrgMember], Optional[str], int]:
    """Authorize recovery strictly against locked `AccOrganization` -> `AccOrgMember` rows."""
    org_q = db.session.query(AccOrganization).populate_existing().filter(AccOrganization.id == int(org_id))
    if for_update:
        org_q = org_q.with_for_update()
    org = org_q.one_or_none()

    member_q = (
        db.session.query(AccOrgMember)
        .populate_existing()
        .filter(
            AccOrgMember.acc_organization_id == int(org_id),
            AccOrgMember.acc_user_id == int(actor.id),
            AccOrgMember.status != AccMemberStatus.REMOVED,
        )
        .order_by(AccOrgMember.id.asc())
    )
    if for_update:
        member_q = member_q.with_for_update()
    member = member_q.one_or_none()

    fresh_actor = (
        db.session.query(AccUser)
        .populate_existing()
        .filter(AccUser.id == int(actor.id))
        .one_or_none()
    )
    if (
        fresh_actor is None
        or not bool(fresh_actor.is_active)
        or fresh_actor.email_verified_at is None
        or org is None
        or member is None
        or member.status != AccMemberStatus.ACTIVE
    ):
        role_for_audit = normalize_role(getattr(member, "role", None))
        if for_update:
            db.session.rollback()
        record_rbac_denied(
            acc_organization_id=int(org_id),
            actor_acc_user_id=actor.id,
            role=role_for_audit,
            required_permissions=("members.invite",),
            missing_permissions=("members.invite",),
            reason="pending_owner_recovery_unauthorized",
            standalone=True,
        )
        return None, None, "Only an active organization administrator can manage Owner recovery.", 403

    actor_role = normalize_role(member.role)
    if actor_role not in ("admin", "owner") or not has_permission(member.role, "members.invite"):
        org_audit_id = int(org.id)
        if for_update:
            db.session.rollback()
        record_rbac_denied(
            acc_organization_id=org_audit_id,
            actor_acc_user_id=actor.id,
            role=actor_role,
            required_permissions=("members.invite",),
            missing_permissions=("members.invite",),
            reason="pending_owner_recovery_role_denied",
            standalone=True,
        )
        return None, None, "Administrator permission is required to inspect or reissue the designated Owner invitation.", 403

    if org.status != AccOrganizationStatus.PENDING_OWNER:
        if for_update:
            db.session.rollback()
        return None, None, "This organization is not awaiting designated Owner activation.", 409

    return org, member, None, 200


def get_pending_owner_invitation_status(
    *,
    org_id: int,
    actor: AccUser,
) -> tuple[bool, Optional[dict], str, int]:
    """Return non-secret designated Owner invitation status for an authorized Admin."""
    org, _member, err, code = _authorize_pending_owner_recovery(org_id=org_id, actor=actor, for_update=False)
    if err or org is None:
        return False, None, err or "Unauthorized.", code

    latest = (
        db.session.query(AccInvitation)
        .filter(
            AccInvitation.acc_organization_id == org.id,
            AccInvitation.invitation_purpose == AccInvitationPurpose.DESIGNATED_OWNER,
        )
        .order_by(AccInvitation.created_at.desc(), AccInvitation.id.desc())
        .first()
    )
    if latest is None:
        return False, None, "No designated Owner invitation record exists for this business.", 404

    return True, _build_owner_invite_status_dict(latest), "OK", 200


def get_pending_owner_recovery_map(
    actor: AccUser,
    memberships: list[tuple[AccOrgMember, AccOrganization]],
) -> dict[int, dict]:
    """Batch-load designated Owner invitation statuses for Pending Owner orgs where actor is Admin/Owner."""
    eligible_org_ids = [
        int(org_item.id)
        for mem, org_item in memberships
        if org_item.status == AccOrganizationStatus.PENDING_OWNER
        and mem.status == AccMemberStatus.ACTIVE
        and normalize_role(mem.role) in ("admin", "owner")
    ]
    if not eligible_org_ids:
        return {}

    invites = (
        db.session.query(AccInvitation)
        .filter(
            AccInvitation.acc_organization_id.in_(eligible_org_ids),
            AccInvitation.invitation_purpose == AccInvitationPurpose.DESIGNATED_OWNER,
        )
        .order_by(AccInvitation.created_at.desc(), AccInvitation.id.desc())
        .all()
    )
    now = _utcnow()
    result: dict[int, dict] = {}
    for inv in invites:
        oid = int(inv.acc_organization_id)
        if oid not in result:
            result[oid] = _build_owner_invite_status_dict(inv, now=now)
    return result


def reissue_designated_owner_invitation(
    *,
    org_id: int,
    actor: AccUser,
    requested_owner_email: Optional[str] = None,
) -> DesignatedOwnerRecoveryResult:
    """Revoke prior designated Owner invite(s) and issue a fresh token to the exact original Owner email."""
    if not isinstance(actor, AccUser) or not bool(actor.is_active) or actor.email_verified_at is None:
        return DesignatedOwnerRecoveryResult(ok=False, message="Verified active user required.", status_code=403)

    now = _utcnow()
    owner_ttl_hours = _invite_ttl_hours(owner_designation=True)
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    org_name_snapshot = ""
    canonical_owner_email = ""
    revoked_ids: list[int] = []
    replacement: Optional[AccInvitation] = None

    try:
        # Canonical lock order: AccOrganization -> AccOrgMember (actor) -> AccInvitation (id ASC)
        org, member, err, code = _authorize_pending_owner_recovery(org_id=org_id, actor=actor, for_update=True)
        if err or org is None or member is None:
            return DesignatedOwnerRecoveryResult(ok=False, message=err or "Unauthorized.", status_code=code)

        org_name_snapshot = org.name
        actor_role = normalize_role(member.role)

        existing_invites = (
            db.session.query(AccInvitation)
            .populate_existing()
            .with_for_update()
            .filter(
                AccInvitation.acc_organization_id == org.id,
                AccInvitation.invitation_purpose == AccInvitationPurpose.DESIGNATED_OWNER,
            )
            .order_by(AccInvitation.id.asc())
            .all()
        )
        if not existing_invites:
            db.session.rollback()
            return DesignatedOwnerRecoveryResult(
                ok=False,
                message="No designated Owner invitation record exists to recover.",
                status_code=404,
            )

        if any(inv.accepted_at is not None for inv in existing_invites):
            db.session.rollback()
            return DesignatedOwnerRecoveryResult(
                ok=False,
                message="The designated Owner invitation has already been accepted.",
                status_code=409,
            )

        latest_invite = max(
            existing_invites,
            key=lambda item: (item.created_at or datetime.datetime.min, int(item.id)),
        )
        canonical_owner_email = latest_invite.email
        if requested_owner_email is not None and str(requested_owner_email).strip():
            req_norm = normalize_email(requested_owner_email)
            if req_norm != canonical_owner_email:
                db.session.rollback()
                record_rbac_denied(
                    acc_organization_id=org.id,
                    actor_acc_user_id=actor.id,
                    role=actor_role,
                    required_permissions=("owner.transfer",),
                    missing_permissions=("owner.transfer",),
                    reason="admin_cannot_change_designated_owner_email",
                    standalone=True,
                )
                return DesignatedOwnerRecoveryResult(
                    ok=False,
                    message=(
                        "Only an active Owner can authorize changing ownership. "
                        "Administrators may only reissue the invitation to the original designated Owner email."
                    ),
                    status_code=403,
                )

        # Also lock and revoke any stale pending invitation for the same org+email in deterministic id order
        all_pending_same_email = (
            db.session.query(AccInvitation)
            .populate_existing()
            .with_for_update()
            .filter(
                AccInvitation.acc_organization_id == org.id,
                AccInvitation.email == canonical_owner_email,
                AccInvitation.accepted_at.is_(None),
                AccInvitation.revoked_at.is_(None),
            )
            .order_by(AccInvitation.id.asc())
            .all()
        )
        for old_inv in all_pending_same_email:
            inv_upd = db.session.execute(
                sa_update(AccInvitation)
                .where(
                    AccInvitation.id == old_inv.id,
                    AccInvitation.accepted_at.is_(None),
                    AccInvitation.revoked_at.is_(None),
                )
                .values(revoked_at=now, pending_slot_sentinel=None)
            )
            if inv_upd.rowcount != 1:
                db.session.rollback()
                return DesignatedOwnerRecoveryResult(
                    ok=False,
                    message="Could not reissue designated Owner invitation due to a concurrent state change.",
                    status_code=409,
                )
            revoked_ids.append(int(old_inv.id))

        org_guard = db.session.execute(
            sa_update(AccOrganization)
            .where(
                AccOrganization.id == org.id,
                AccOrganization.status == AccOrganizationStatus.PENDING_OWNER,
            )
            .values(updated_at=now)
        )
        if org_guard.rowcount != 1:
            db.session.rollback()
            return DesignatedOwnerRecoveryResult(
                ok=False,
                message="This organization is no longer awaiting designated Owner activation.",
                status_code=409,
            )

        replacement = AccInvitation(
            acc_organization_id=org.id,
            email=canonical_owner_email,
            role=AccOrgRole.OWNER,
            invitation_purpose=AccInvitationPurpose.DESIGNATED_OWNER,
            token_hash=token_hash,
            pending_slot_sentinel=1,
            invited_by_acc_user_id=actor.id,
            expires_at=now + datetime.timedelta(hours=owner_ttl_hours),
            delivery_status="pending",
            created_at=now,
        )
        db.session.add(replacement)
        db.session.commit()
        db.session.expire(org)
        for old_inv in all_pending_same_email:
            db.session.expire(old_inv)
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return DesignatedOwnerRecoveryResult(
            ok=False,
            message="Could not reissue designated Owner invitation due to a concurrent update. Please try again.",
            status_code=409,
        )

    accept_url = f"{_public_base_url()}/invitations/{raw_token}"
    delivered = bool(
        send_invitation_email(
            to_email=canonical_owner_email,
            org_name=org_name_snapshot,
            role_name=AccOrgRole.OWNER.value,
            inviter_name=actor.full_name,
            accept_url=accept_url,
            expires_hours=owner_ttl_hours,
            is_owner_designation=True,
        )
    )
    delivery_status = "sent" if delivered else "failed"
    try:
        replacement.last_delivery_attempt_at = _utcnow()
        replacement.delivery_status = delivery_status
        replacement.delivery_error = (
            None if delivered else "Email delivery failed or mail transport unavailable."
        )
        db.session.commit()
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()

    record_audit_event(
        event_type="member.owner_invite_reissued",
        summary=(
            f"Reissued designated Owner invitation #{replacement.id} for '{org_name_snapshot}' "
            f"to {canonical_owner_email} (delivery={delivery_status})"
        ),
        acc_organization_id=org.id,
        actor_acc_user_id=actor.id,
        entity_type="acc_invitation",
        entity_id=replacement.id,
        meta={
            "email": canonical_owner_email,
            "role": "owner",
            "purpose": "designated_owner",
            "revoked_invitation_ids": revoked_ids,
            "delivery_status": delivery_status,
        },
        standalone=True,
    )
    if not delivered:
        record_audit_event(
            event_type="member.invite_delivery_failed",
            summary=(
                f"Designated Owner invitation email delivery failed on reissue for '{org_name_snapshot}' "
                f"({canonical_owner_email})"
            ),
            acc_organization_id=org.id,
            actor_acc_user_id=actor.id,
            entity_type="acc_invitation",
            entity_id=replacement.id,
            meta={
                "email": canonical_owner_email,
                "role": "owner",
                "purpose": "designated_owner",
                "recoverable": True,
            },
            standalone=True,
        )
        return DesignatedOwnerRecoveryResult(
            ok=True,
            message=(
                f"Previous invitation revoked and replacement issued for {canonical_owner_email}, "
                "but email delivery failed. Check mail transport settings and retry."
            ),
            status_code=200,
            invitation=replacement,
            delivery_succeeded=False,
        )

    return DesignatedOwnerRecoveryResult(
        ok=True,
        message=f"Replacement designated Owner invitation sent to {canonical_owner_email}.",
        status_code=200,
        invitation=replacement,
        delivery_succeeded=True,
    )
