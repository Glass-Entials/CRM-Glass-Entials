"""Invitation, history-safe rejoin, and Last-Owner-guarded membership lifecycle services."""

from __future__ import annotations

import datetime
import hashlib
import re
import secrets
from dataclasses import dataclass
from typing import Optional

from flask import current_app, has_app_context, session
from sqlalchemy.exc import IntegrityError

from accounts.auth.forms import (
    normalize_email,
    normalize_phone_e164,
    validate_full_name,
    validate_password_strength,
)
from accounts.auth.services import hash_password
from accounts.security.audit import record_audit_event, record_rbac_denied
from accounts.security.permissions import can_manage_member_target, normalize_role
from accounts.security.tokens import SESSION_ACTIVE_ORG_ID_KEY
from accounts.utils.email import send_invitation_email, send_security_notice_email
from model import (
    AccInvitation,
    AccInvitationPurpose,
    AccMemberStatus,
    AccOrgMember,
    AccOrgRole,
    AccOrganization,
    AccOrganizationStatus,
    AccUser,
    db,
)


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


def hash_invitation_token(raw_token: str) -> str:
    """Deterministic SHA-256 hex digest (`64` chars) for CSPRNG `256`-bit tokens."""
    return hashlib.sha256(str(raw_token or "").encode("utf-8")).hexdigest()


def _role_enum(role_name: str) -> AccOrgRole:
    return AccOrgRole(role_name)


@dataclass
class InviteCreateResult:
    ok: bool
    message: str
    status_code: int = 200
    invitation: Optional[AccInvitation] = None
    raw_token: Optional[str] = None


def create_member_invitation(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
    email: str,
    role_name: str,
) -> InviteCreateResult:
    """Create a single-use SHA-256 expiring team invitation enforcing RBAC & uniqueness."""
    norm_email = normalize_email(email)
    if not norm_email:
        return InviteCreateResult(ok=False, message="Enter a valid invitee email address.", status_code=400)

    norm_role = normalize_role(role_name)
    if norm_role is None:
        return InviteCreateResult(ok=False, message="Invalid role selection.", status_code=400)

    actor_role = normalize_role(actor_member.role)
    if not can_manage_member_target(actor_role, target_new_role=norm_role):
        record_rbac_denied(
            acc_organization_id=org.id,
            actor_acc_user_id=actor_member.acc_user_id,
            role=actor_role,
            required_permissions=("members.invite",),
            missing_permissions=("members.invite:owner",),
            reason="privilege_escalation_invite_blocked",
            standalone=True,
        )
        return InviteCreateResult(
            ok=False,
            message="You cannot invite a member with the Owner role.",
            status_code=403,
        )

    existing_user = db.session.query(AccUser).filter(AccUser.email == norm_email).first()
    if existing_user is not None:
        existing_slot = (
            db.session.query(AccOrgMember)
            .with_for_update()
            .filter(
                AccOrgMember.acc_organization_id == org.id,
                AccOrgMember.acc_user_id == existing_user.id,
                AccOrgMember.status != AccMemberStatus.REMOVED,
            )
            .one_or_none()
        )
        if existing_slot is not None:
            if existing_slot.status == AccMemberStatus.SUSPENDED:
                return InviteCreateResult(
                    ok=False,
                    message="This user's membership is suspended. Reactivate them from the team table instead.",
                    status_code=409,
                )
            return InviteCreateResult(
                ok=False,
                message="This user is already an active member of this business.",
                status_code=409,
            )

    now = _utcnow()
    pending_existing = (
        db.session.query(AccInvitation)
        .with_for_update()
        .filter(
            AccInvitation.acc_organization_id == org.id,
            AccInvitation.email == norm_email,
            AccInvitation.accepted_at.is_(None),
            AccInvitation.revoked_at.is_(None),
        )
        .first()
    )
    if pending_existing is not None:
        if pending_existing.expires_at > now:
            return InviteCreateResult(
                ok=False,
                message="An active pending invitation already exists for this email address.",
                status_code=409,
            )
        # Clear stale expired slot so a fresh invitation can be issued cleanly
        pending_existing.revoked_at = now
        db.session.flush()

    ttl_hours = _invite_ttl_hours(owner_designation=False)
    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_invitation_token(raw_token)
    invitation = AccInvitation(
        acc_organization_id=org.id,
        email=norm_email,
        role=_role_enum(norm_role),
        invitation_purpose=AccInvitationPurpose.MEMBER_JOIN,
        token_hash=token_hash,
        pending_slot_sentinel=1,
        invited_by_acc_user_id=actor_member.acc_user_id,
        expires_at=now + datetime.timedelta(hours=ttl_hours),
        created_at=now,
    )
    db.session.add(invitation)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return InviteCreateResult(
            ok=False,
            message="An active pending invitation already exists for this email address.",
            status_code=409,
        )

    inviter = db.session.get(AccUser, actor_member.acc_user_id)
    accept_url = f"{_public_base_url()}/invitations/{raw_token}"
    send_invitation_email(
        to_email=norm_email,
        org_name=org.name,
        role_name=norm_role,
        inviter_name=inviter.full_name if inviter else "Team Administrator",
        accept_url=accept_url,
        expires_hours=ttl_hours,
        is_owner_designation=False,
    )
    record_audit_event(
        event_type="member.invited",
        summary=f"Invited {norm_email} to '{org.name}' as {norm_role}",
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_invitation",
        entity_id=invitation.id,
        meta={"email": norm_email, "role": norm_role},
        standalone=True,
    )
    return InviteCreateResult(
        ok=True,
        message=f"Invitation sent to {norm_email} ({norm_role.replace('_', ' ').title()}).",
        status_code=201,
        invitation=invitation,
        raw_token=raw_token,
    )


def revoke_member_invitation(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
    invite_id: int,
) -> tuple[bool, str, int]:
    """Revoke a pending invitation strictly within `org.id`."""
    inv = (
        db.session.query(AccInvitation)
        .filter(
            AccInvitation.id == int(invite_id),
            AccInvitation.acc_organization_id == org.id,
        )
        .one_or_none()
    )
    if inv is None:
        return False, "Invitation not found in this organization.", 404

    if inv.accepted_at is not None or inv.revoked_at is not None:
        return False, "Invitation is no longer pending.", 400

    actor_role = normalize_role(actor_member.role)
    inv_role = normalize_role(inv.role)
    if not can_manage_member_target(actor_role, target_current_role=inv_role):
        record_rbac_denied(
            acc_organization_id=org.id,
            actor_acc_user_id=actor_member.acc_user_id,
            role=actor_role,
            required_permissions=("members.invite",),
            missing_permissions=("members.invite:owner",),
            reason="privilege_escalation_revoke_blocked",
            standalone=True,
        )
        return False, "Only an Owner can revoke an Owner invitation.", 403

    inv.revoked_at = _utcnow()
    db.session.commit()
    record_audit_event(
        event_type="member.invite_revoked",
        summary=f"Revoked invitation #{inv.id} for {inv.email}",
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_invitation",
        entity_id=inv.id,
        meta={"email": inv.email, "role": inv_role},
        standalone=True,
    )
    return True, f"Invitation for {inv.email} revoked.", 200


def inspect_invitation_token(raw_token: str) -> tuple[Optional[AccInvitation], Optional[AccOrganization], str]:
    """Inspect an invitation token by SHA-256 hash without consuming it."""
    token = str(raw_token or "").strip()
    if not token:
        return None, None, "not_found"
    digest = hash_invitation_token(token)
    inv = db.session.query(AccInvitation).filter(AccInvitation.token_hash == digest).one_or_none()
    if inv is None:
        return None, None, "not_found"

    org = db.session.get(AccOrganization, inv.acc_organization_id)
    if org is None or org.status in (AccOrganizationStatus.SUSPENDED, AccOrganizationStatus.ARCHIVED):
        return inv, org, "org_unavailable"
    if inv.accepted_at is not None:
        return inv, org, "already_accepted"
    if inv.revoked_at is not None:
        return inv, org, "revoked"
    if inv.expires_at <= _utcnow():
        return inv, org, "expired"
    return inv, org, "valid"


@dataclass
class AcceptInviteResult:
    ok: bool
    message: str
    status_code: int = 200
    organization: Optional[AccOrganization] = None
    user: Optional[AccUser] = None


def accept_invitation_existing_user(
    *,
    invitation_id: int,
    user: AccUser,
) -> AcceptInviteResult:
    """Explicitly accept a valid invitation as an authenticated verified `AccUser`."""
    if not isinstance(user, AccUser) or not bool(user.is_active) or user.email_verified_at is None:
        return AcceptInviteResult(ok=False, message="Verified active user required.", status_code=403)

    inv = (
        db.session.query(AccInvitation)
        .with_for_update()
        .filter(AccInvitation.id == int(invitation_id))
        .one_or_none()
    )
    if inv is None:
        return AcceptInviteResult(ok=False, message="Invitation not found.", status_code=404)

    now = _utcnow()
    if inv.accepted_at is not None:
        return AcceptInviteResult(ok=False, message="This invitation has already been accepted.", status_code=410)
    if inv.revoked_at is not None:
        return AcceptInviteResult(ok=False, message="This invitation has been revoked.", status_code=410)
    if inv.expires_at <= now:
        return AcceptInviteResult(ok=False, message="This invitation has expired.", status_code=410)

    if user.email != inv.email:
        record_audit_event(
            event_type="member.invite_email_mismatch",
            summary=f"Blocked invitation #{inv.id} acceptance by mismatched user {user.id}",
            acc_organization_id=inv.acc_organization_id,
            actor_acc_user_id=user.id,
            entity_type="acc_invitation",
            entity_id=inv.id,
            standalone=True,
        )
        return AcceptInviteResult(
            ok=False,
            message=f"This invitation was sent to {inv.email}. Sign in with that email address to accept.",
            status_code=403,
        )

    org = (
        db.session.query(AccOrganization)
        .with_for_update()
        .filter(AccOrganization.id == inv.acc_organization_id)
        .one_or_none()
    )
    if org is None or org.status in (AccOrganizationStatus.SUSPENDED, AccOrganizationStatus.ARCHIVED):
        return AcceptInviteResult(ok=False, message="Target business is unavailable.", status_code=403)

    existing_slot = (
        db.session.query(AccOrgMember)
        .with_for_update()
        .filter(
            AccOrgMember.acc_organization_id == org.id,
            AccOrgMember.acc_user_id == user.id,
            AccOrgMember.status != AccMemberStatus.REMOVED,
        )
        .one_or_none()
    )
    if existing_slot is not None:
        if existing_slot.status == AccMemberStatus.SUSPENDED:
            return AcceptInviteResult(
                ok=False,
                message="Your membership in this business is suspended; invitation cannot reinstate access.",
                status_code=403,
            )
        return AcceptInviteResult(
            ok=False,
            message="You are already an active member of this business.",
            status_code=409,
        )

    # Always insert a new active row so previous `removed` membership rows stay intact (ADR-003)
    new_member = AccOrgMember(
        acc_organization_id=org.id,
        acc_user_id=user.id,
        role=inv.role,
        status=AccMemberStatus.ACTIVE,
        active_slot_sentinel=1,
        invited_by_acc_user_id=inv.invited_by_acc_user_id,
        joined_at=now,
    )
    db.session.add(new_member)

    activated_org = False
    if (
        inv.invitation_purpose == AccInvitationPurpose.DESIGNATED_OWNER
        or (org.status == AccOrganizationStatus.PENDING_OWNER and inv.role == AccOrgRole.OWNER)
    ):
        org.status = AccOrganizationStatus.ACTIVE
        if org.workspace is not None:
            org.workspace.activated_at = now
            org.workspace.activated_by_acc_user_id = user.id
        activated_org = True

    inv.accepted_at = now
    inv.accepted_by_acc_user_id = user.id

    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return AcceptInviteResult(ok=False, message="Could not accept invitation due to concurrent update.", status_code=409)

    session[SESSION_ACTIVE_ORG_ID_KEY] = int(org.id)
    record_audit_event(
        event_type="member.invite_accepted",
        summary=f"User {user.id} accepted invitation #{inv.id} to '{org.name}' as {inv.role.value}",
        acc_organization_id=org.id,
        actor_acc_user_id=user.id,
        entity_type="acc_org_member",
        entity_id=new_member.id,
        meta={"invitation_id": inv.id, "role": inv.role.value, "activated_org": activated_org},
        standalone=True,
    )
    if activated_org:
        record_audit_event(
            event_type="org.activated",
            summary=f"Designated Owner accepted and activated '{org.name}'",
            acc_organization_id=org.id,
            actor_acc_user_id=user.id,
            entity_type="acc_organization",
            entity_id=org.id,
            standalone=True,
        )

    return AcceptInviteResult(
        ok=True,
        message=f"Joined '{org.name}' as {inv.role.value.replace('_', ' ').title()}.",
        status_code=200,
        organization=org,
        user=user,
    )


def accept_invitation_register_new_user(
    *,
    raw_token: str,
    full_name: str,
    phone: Optional[str],
    password: str,
    confirm_password: str,
) -> AcceptInviteResult:
    """Register brand-new invitee (`AccUser` verified via CSPRNG email link) & accept atomically."""
    inv, org, state = inspect_invitation_token(raw_token)
    if inv is None or org is None or state != "valid":
        return AcceptInviteResult(ok=False, message="This invitation is invalid, revoked, or expired.", status_code=410)

    clean_name, name_err = validate_full_name(full_name)
    if name_err:
        return AcceptInviteResult(ok=False, message=name_err, status_code=400)

    norm_phone, phone_err = normalize_phone_e164(phone)
    if phone_err:
        return AcceptInviteResult(ok=False, message=phone_err, status_code=400)

    if password != confirm_password:
        return AcceptInviteResult(ok=False, message="Passwords do not match.", status_code=400)

    strong, pw_err = validate_password_strength(password)
    if not strong:
        return AcceptInviteResult(ok=False, message=pw_err or "Weak password.", status_code=400)

    if db.session.query(AccUser.id).filter(AccUser.email == inv.email).first() is not None:
        return AcceptInviteResult(
            ok=False,
            message="An account already exists for this email. Sign in to accept your invitation.",
            status_code=409,
        )
    if norm_phone and db.session.query(AccUser.id).filter(AccUser.phone_e164 == norm_phone).first() is not None:
        return AcceptInviteResult(ok=False, message="Mobile number is already registered with another account.", status_code=409)

    now = _utcnow()
    user = AccUser(
        full_name=clean_name,
        email=inv.email,
        phone_e164=norm_phone,
        password_hash=hash_password(password),
        email_verified_at=now,
        is_active=True,
        two_fa_enabled=False,
        token_version=1,
        last_login_at=now,
    )
    db.session.add(user)
    db.session.flush()

    res = accept_invitation_existing_user(invitation_id=inv.id, user=user)
    if not res.ok:
        db.session.rollback()
        return res
    return AcceptInviteResult(ok=True, message=res.message, status_code=200, organization=res.organization, user=user)


def _count_locked_active_owners(org_id: int) -> int:
    rows = (
        db.session.query(AccOrgMember.id)
        .with_for_update()
        .filter(
            AccOrgMember.acc_organization_id == int(org_id),
            AccOrgMember.role == AccOrgRole.OWNER,
            AccOrgMember.status == AccMemberStatus.ACTIVE,
        )
        .all()
    )
    return len(rows)


def _get_tenant_member_for_update(org_id: int, target_member_id: int) -> Optional[AccOrgMember]:
    return (
        db.session.query(AccOrgMember)
        .with_for_update()
        .filter(
            AccOrgMember.id == int(target_member_id),
            AccOrgMember.acc_organization_id == int(org_id),
        )
        .one_or_none()
    )


def change_member_role(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
    target_member_id: int,
    new_role_name: str,
) -> tuple[bool, str, int]:
    """Change a member's role enforcing Phase 2 RBAC boundaries & Last-Owner guard."""
    norm_new = normalize_role(new_role_name)
    if norm_new is None:
        return False, "Invalid target role.", 400

    target = _get_tenant_member_for_update(org.id, target_member_id)
    if target is None or target.status == AccMemberStatus.REMOVED:
        return False, "Active or suspended member not found in this organization.", 404

    actor_role = normalize_role(actor_member.role)
    target_old_role = normalize_role(target.role)
    is_self = int(target.acc_user_id) == int(actor_member.acc_user_id)
    if not can_manage_member_target(
        actor_role,
        target_current_role=target_old_role,
        target_new_role=norm_new,
        is_self=is_self,
    ):
        record_rbac_denied(
            acc_organization_id=org.id,
            actor_acc_user_id=actor_member.acc_user_id,
            role=actor_role,
            required_permissions=("members.change_role",),
            missing_permissions=("members.change_role",),
            reason="member_role_escalation_or_self_blocked",
            standalone=True,
        )
        return False, "You do not have permission to assign or change this role.", 403

    if target_old_role == AccOrgRole.OWNER.value and norm_new != AccOrgRole.OWNER.value:
        if _count_locked_active_owners(org.id) <= 1 and target.status == AccMemberStatus.ACTIVE:
            return False, "Cannot demote the sole Owner of this organization.", 400

    if target_old_role == norm_new:
        return True, "Role unchanged.", 200

    target.role = _role_enum(norm_new)
    db.session.commit()
    record_audit_event(
        event_type="member.role_changed",
        summary=f"Changed member #{target.id} role from {target_old_role} to {norm_new}",
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_org_member",
        entity_id=target.id,
        meta={"target_acc_user_id": target.acc_user_id, "old_role": target_old_role, "new_role": norm_new},
        standalone=True,
    )
    return True, f"Updated member role to {norm_new.replace('_', ' ').title()}.", 200


def suspend_member(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
    target_member_id: int,
    reason: Optional[str] = None,
) -> tuple[bool, str, int]:
    """Suspend a tenant member without releasing `active_slot_sentinel` (blocks invite bypass)."""
    target = _get_tenant_member_for_update(org.id, target_member_id)
    if target is None or target.status == AccMemberStatus.REMOVED:
        return False, "Member not found in this organization.", 404

    actor_role = normalize_role(actor_member.role)
    target_role = normalize_role(target.role)
    is_self = int(target.acc_user_id) == int(actor_member.acc_user_id)
    if not can_manage_member_target(actor_role, target_current_role=target_role, is_self=is_self):
        record_rbac_denied(
            acc_organization_id=org.id,
            actor_acc_user_id=actor_member.acc_user_id,
            role=actor_role,
            required_permissions=("members.remove",),
            missing_permissions=("members.remove",),
            reason="member_suspend_denied",
            standalone=True,
        )
        return False, "You cannot suspend this member.", 403

    if target.status == AccMemberStatus.SUSPENDED:
        return True, "Member is already suspended.", 200

    if target_role == AccOrgRole.OWNER.value and _count_locked_active_owners(org.id) <= 1:
        return False, "Cannot suspend the sole Owner of this organization.", 400

    clean_reason = re.sub(r"\s+", " ", str(reason or "")).strip()[:255] or "suspended_by_admin"
    target.status = AccMemberStatus.SUSPENDED
    target.removal_reason = clean_reason
    db.session.commit()
    record_audit_event(
        event_type="member.suspended",
        summary=f"Suspended member #{target.id} in '{org.name}'",
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_org_member",
        entity_id=target.id,
        meta={"target_acc_user_id": target.acc_user_id, "reason": clean_reason},
        standalone=True,
    )
    return True, "Member suspended.", 200


def reactivate_member(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
    target_member_id: int,
) -> tuple[bool, str, int]:
    """Reactivate a suspended member cleanly inside `org.id`."""
    target = _get_tenant_member_for_update(org.id, target_member_id)
    if target is None or target.status == AccMemberStatus.REMOVED:
        return False, "Suspended member not found in this organization.", 404

    actor_role = normalize_role(actor_member.role)
    target_role = normalize_role(target.role)
    is_self = int(target.acc_user_id) == int(actor_member.acc_user_id)
    if not can_manage_member_target(actor_role, target_current_role=target_role, is_self=is_self):
        record_rbac_denied(
            acc_organization_id=org.id,
            actor_acc_user_id=actor_member.acc_user_id,
            role=actor_role,
            required_permissions=("members.change_role",),
            missing_permissions=("members.change_role",),
            reason="member_reactivate_denied",
            standalone=True,
        )
        return False, "You cannot reactivate this member.", 403

    if target.status == AccMemberStatus.ACTIVE:
        return True, "Member is already active.", 200

    target.status = AccMemberStatus.ACTIVE
    target.removal_reason = None
    db.session.commit()
    record_audit_event(
        event_type="member.reactivated",
        summary=f"Reactivated member #{target.id} in '{org.name}'",
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_org_member",
        entity_id=target.id,
        meta={"target_acc_user_id": target.acc_user_id},
        standalone=True,
    )
    return True, "Member reactivated.", 200


def remove_member(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
    target_member_id: int,
    reason: Optional[str] = None,
) -> tuple[bool, str, int]:
    """Remove a member (`status=removed`, `active_slot_sentinel=NULL`) preserving history."""
    target = _get_tenant_member_for_update(org.id, target_member_id)
    if target is None or target.status == AccMemberStatus.REMOVED:
        return False, "Member not found in this organization.", 404

    actor_role = normalize_role(actor_member.role)
    target_role = normalize_role(target.role)
    is_self = int(target.acc_user_id) == int(actor_member.acc_user_id)
    if not can_manage_member_target(actor_role, target_current_role=target_role, is_self=is_self):
        record_rbac_denied(
            acc_organization_id=org.id,
            actor_acc_user_id=actor_member.acc_user_id,
            role=actor_role,
            required_permissions=("members.remove",),
            missing_permissions=("members.remove",),
            reason="member_remove_denied",
            standalone=True,
        )
        return False, "You cannot remove this member.", 403

    if (
        target_role == AccOrgRole.OWNER.value
        and target.status == AccMemberStatus.ACTIVE
        and _count_locked_active_owners(org.id) <= 1
    ):
        return False, "Cannot remove the sole Owner of this organization.", 400

    now = _utcnow()
    clean_reason = re.sub(r"\s+", " ", str(reason or "")).strip()[:255] or "removed_by_admin"
    target.status = AccMemberStatus.REMOVED
    target.removed_at = now
    target.removed_by_acc_user_id = actor_member.acc_user_id
    target.removal_reason = clean_reason
    db.session.commit()

    target_user = db.session.get(AccUser, target.acc_user_id)
    if target_user is not None:
        send_security_notice_email(
            to_email=target_user.email,
            full_name=target_user.full_name,
            headline=f"Membership ended for {org.name}",
            message_text=f"Your membership in '{org.name}' has ended ({clean_reason}).",
        )

    record_audit_event(
        event_type="member.removed",
        summary=f"Removed member #{target.id} from '{org.name}'",
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_org_member",
        entity_id=target.id,
        meta={"target_acc_user_id": target.acc_user_id, "reason": clean_reason},
        standalone=True,
    )
    return True, "Member removed. Historical membership record preserved.", 200


def leave_organization(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
) -> tuple[bool, str, int]:
    """Allow an active member to leave voluntarily unless they are the sole active Owner."""
    target = _get_tenant_member_for_update(org.id, actor_member.id)
    if target is None or target.status != AccMemberStatus.ACTIVE:
        return False, "Active membership not found.", 404

    if target.role == AccOrgRole.OWNER and _count_locked_active_owners(org.id) <= 1:
        record_audit_event(
            event_type="member.last_owner_blocked",
            summary=f"Blocked sole Owner {actor_member.acc_user_id} from leaving '{org.name}'",
            acc_organization_id=org.id,
            actor_acc_user_id=actor_member.acc_user_id,
            entity_type="acc_org_member",
            entity_id=target.id,
            standalone=True,
        )
        return False, "You are the sole Owner of this business. Assign another Owner before leaving.", 400

    now = _utcnow()
    target.status = AccMemberStatus.REMOVED
    target.removed_at = now
    target.removed_by_acc_user_id = actor_member.acc_user_id
    target.removal_reason = "left_voluntarily"
    db.session.commit()
    session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)

    record_audit_event(
        event_type="member.left",
        summary=f"User {actor_member.acc_user_id} left '{org.name}' voluntarily",
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_org_member",
        entity_id=target.id,
        standalone=True,
    )
    return True, f"You have left '{org.name}'.", 200


def list_organization_team_view(org_id: int) -> dict[str, list]:
    """Fetch current & historical members alongside pending invitations for team management UI."""
    all_members = (
        db.session.query(AccOrgMember, AccUser)
        .join(AccUser, AccOrgMember.acc_user_id == AccUser.id)
        .filter(AccOrgMember.acc_organization_id == int(org_id))
        .order_by(AccOrgMember.joined_at.desc(), AccOrgMember.id.desc())
        .all()
    )
    active_and_suspended = [(m, u) for m, u in all_members if m.status != AccMemberStatus.REMOVED]
    historical_removed = [(m, u) for m, u in all_members if m.status == AccMemberStatus.REMOVED]

    now = _utcnow()
    pending_invites = (
        db.session.query(AccInvitation)
        .filter(
            AccInvitation.acc_organization_id == int(org_id),
            AccInvitation.accepted_at.is_(None),
            AccInvitation.revoked_at.is_(None),
            AccInvitation.expires_at > now,
        )
        .order_by(AccInvitation.created_at.desc())
        .all()
    )
    return {
        "current_members": active_and_suspended,
        "historical_members": historical_removed,
        "pending_invites": pending_invites,
    }
