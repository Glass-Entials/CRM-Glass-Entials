"""Invitation, history-safe rejoin, and Last-Owner-guarded membership lifecycle services."""

from __future__ import annotations

import datetime
import hashlib
import logging
import re
import secrets
from dataclasses import dataclass
from typing import Optional

from flask import current_app, has_app_context, has_request_context, session
from sqlalchemy import and_, or_, update as sa_update
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from accounts.auth.forms import (
    normalize_email,
    normalize_phone_e164,
    validate_full_name,
    validate_password_strength,
)
from accounts.auth.services import hash_password
from accounts.security.audit import record_audit_event, record_rbac_denied
from accounts.security.db_guard import is_concurrent_db_conflict
from accounts.security.permissions import can_manage_member_target, normalize_role
from accounts.security.tokens import SESSION_ACTIVE_ORG_ID_KEY
from accounts.utils.email import send_activation_notice_email, send_invitation_email, send_security_notice_email
from model import (
    AccActivationRequest,
    AccActivationRequestStatus,
    AccInvitation,
    AccInvitationPurpose,
    AccMemberStatus,
    AccOrgMember,
    AccOrgRole,
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccUser,
    db,
)

logger = logging.getLogger(__name__)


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
    delivery_succeeded: bool = True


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
        delivery_status="pending",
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
            delivery_succeeded=False,
        )

    inviter = db.session.get(AccUser, actor_member.acc_user_id)
    accept_url = f"{_public_base_url()}/invitations/{raw_token}"
    delivered = bool(
        send_invitation_email(
            to_email=norm_email,
            org_name=org.name,
            role_name=norm_role,
            inviter_name=inviter.full_name if inviter else "Team Administrator",
            accept_url=accept_url,
            expires_hours=ttl_hours,
            is_owner_designation=False,
        )
    )
    invitation.last_delivery_attempt_at = _utcnow()
    invitation.delivery_status = "sent" if delivered else "failed"
    invitation.delivery_error = (
        None if delivered else "Email delivery failed or mail transport unavailable."
    )
    db.session.commit()

    record_audit_event(
        event_type="member.invited",
        summary=(
            f"Invited {norm_email} to '{org.name}' as {norm_role}"
            if delivered
            else f"Created invitation #{invitation.id} for {norm_email} to '{org.name}' ({norm_role}) with failed delivery"
        ),
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_invitation",
        entity_id=invitation.id,
        meta={
            "email": norm_email,
            "role": norm_role,
            "delivery_status": invitation.delivery_status,
        },
        standalone=True,
    )
    if not delivered:
        record_audit_event(
            event_type="member.invite_delivery_failed",
            summary=f"Invitation #{invitation.id} email delivery failed for {norm_email}",
            acc_organization_id=org.id,
            actor_acc_user_id=actor_member.acc_user_id,
            entity_type="acc_invitation",
            entity_id=invitation.id,
            meta={"email": norm_email, "role": norm_role, "recoverable": True},
            standalone=True,
        )
        return InviteCreateResult(
            ok=True,
            message=(
                f"Invitation created for {norm_email}, but email delivery failed. "
                "Use Retry / Reissue in Pending Invitations."
            ),
            status_code=201,
            invitation=invitation,
            raw_token=raw_token,
            delivery_succeeded=False,
        )

    return InviteCreateResult(
        ok=True,
        message=f"Invitation sent to {norm_email} ({norm_role.replace('_', ' ').title()}).",
        status_code=201,
        invitation=invitation,
        raw_token=raw_token,
        delivery_succeeded=True,
    )


def reissue_member_invitation(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
    invite_id: int,
) -> InviteCreateResult:
    """Revoke a prior unaccepted team invitation and reissue a fresh expiring token."""
    inv_hint = (
        db.session.query(AccInvitation.id, AccInvitation.email)
        .filter(
            AccInvitation.id == int(invite_id),
            AccInvitation.acc_organization_id == org.id,
        )
        .one_or_none()
    )
    if inv_hint is None:
        return InviteCreateResult(
            ok=False,
            message="Invitation not found in this organization.",
            status_code=404,
            delivery_succeeded=False,
        )

    existing_user = db.session.query(AccUser).filter(AccUser.email == inv_hint.email).first()
    existing_user_id = int(existing_user.id) if existing_user is not None else None

    now = _utcnow()
    ttl_hours = _invite_ttl_hours(owner_designation=False)
    raw_token = secrets.token_urlsafe(32)
    revoked_ids: list[int] = []
    replacement: Optional[AccInvitation] = None
    inv_email = inv_hint.email
    inv_role = ""
    org_id_val = int(org.id)
    org_name_val = org.name

    try:
        # Canonical lock order: AccOrganization -> AccOrgMember (actor & target) -> AccInvitation (id ASC)
        locked_org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .with_for_update()
            .filter(AccOrganization.id == org_id_val)
            .one_or_none()
        )
        if locked_org is None or locked_org.status != AccOrganizationStatus.ACTIVE:
            db.session.rollback()
            return InviteCreateResult(
                ok=False,
                message="Target business workspace is not active.",
                status_code=403,
                delivery_succeeded=False,
            )
        org_name_val = locked_org.name

        member_user_ids = [int(actor_member.acc_user_id)]
        if existing_user_id is not None and existing_user_id != int(actor_member.acc_user_id):
            member_user_ids.append(existing_user_id)
        locked_members = (
            db.session.query(AccOrgMember)
            .populate_existing()
            .with_for_update()
            .filter(
                AccOrgMember.acc_organization_id == org_id_val,
                AccOrgMember.acc_user_id.in_(member_user_ids),
                AccOrgMember.status != AccMemberStatus.REMOVED,
            )
            .order_by(AccOrgMember.id.asc())
            .all()
        )
        fresh_actor_member = next(
            (m for m in locked_members if m.acc_user_id == int(actor_member.acc_user_id)),
            None,
        )
        if fresh_actor_member is None or fresh_actor_member.status != AccMemberStatus.ACTIVE:
            db.session.rollback()
            return InviteCreateResult(
                ok=False,
                message="Active membership is required to reissue invitations.",
                status_code=403,
                delivery_succeeded=False,
            )

        actor_role = normalize_role(fresh_actor_member.role)

        locked_invites = (
            db.session.query(AccInvitation)
            .populate_existing()
            .with_for_update()
            .filter(
                AccInvitation.acc_organization_id == org_id_val,
                or_(
                    AccInvitation.id == int(invite_id),
                    and_(
                        AccInvitation.email == inv_hint.email,
                        AccInvitation.accepted_at.is_(None),
                        AccInvitation.revoked_at.is_(None),
                    ),
                ),
            )
            .order_by(AccInvitation.id.asc())
            .all()
        )
        inv = next((i for i in locked_invites if i.id == int(invite_id)), None)
        if inv is None:
            db.session.rollback()
            return InviteCreateResult(
                ok=False,
                message="Invitation not found in this organization.",
                status_code=404,
                delivery_succeeded=False,
            )
        if inv.accepted_at is not None:
            db.session.rollback()
            return InviteCreateResult(
                ok=False,
                message="This invitation has already been accepted.",
                status_code=409,
                delivery_succeeded=False,
            )
        if inv.invitation_purpose == AccInvitationPurpose.DESIGNATED_OWNER:
            db.session.rollback()
            return InviteCreateResult(
                ok=False,
                message="Designated Owner invitations must be reissued through Owner recovery.",
                status_code=400,
                delivery_succeeded=False,
            )

        inv_email = inv.email
        inv_role = normalize_role(inv.role) or ""
        if not inv_role or not can_manage_member_target(
            actor_role,
            target_current_role=inv_role,
            target_new_role=inv_role,
        ):
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=org_id_val,
                actor_acc_user_id=actor_member.acc_user_id,
                role=actor_role,
                required_permissions=("members.invite",),
                missing_permissions=("members.invite:owner",),
                reason="privilege_escalation_reissue_blocked",
                standalone=True,
            )
            return InviteCreateResult(
                ok=False,
                message="Only an Owner can reissue an Owner invitation.",
                status_code=403,
                delivery_succeeded=False,
            )

        if existing_user_id is not None:
            existing_slot = next(
                (m for m in locked_members if m.acc_user_id == existing_user_id),
                None,
            )
            if existing_slot is not None:
                db.session.rollback()
                return InviteCreateResult(
                    ok=False,
                    message="This user already has an active or suspended membership in this business.",
                    status_code=409,
                    delivery_succeeded=False,
                )

        for old in locked_invites:
            if old.email == inv_email and old.accepted_at is None and old.revoked_at is None:
                old.revoked_at = now
                revoked_ids.append(int(old.id))
        db.session.flush()

        replacement = AccInvitation(
            acc_organization_id=org_id_val,
            email=inv_email,
            role=inv.role,
            invitation_purpose=AccInvitationPurpose.MEMBER_JOIN,
            token_hash=hash_invitation_token(raw_token),
            pending_slot_sentinel=1,
            invited_by_acc_user_id=actor_member.acc_user_id,
            expires_at=now + datetime.timedelta(hours=ttl_hours),
            delivery_status="pending",
            created_at=now,
        )
        db.session.add(replacement)
        db.session.commit()
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return InviteCreateResult(
            ok=False,
            message="Could not reissue invitation due to a concurrent update.",
            status_code=409,
            delivery_succeeded=False,
        )

    inviter = db.session.get(AccUser, actor_member.acc_user_id)
    accept_url = f"{_public_base_url()}/invitations/{raw_token}"
    delivered = bool(
        send_invitation_email(
            to_email=inv_email,
            org_name=org_name_val,
            role_name=inv_role,
            inviter_name=inviter.full_name if inviter else "Team Administrator",
            accept_url=accept_url,
            expires_hours=ttl_hours,
            is_owner_designation=False,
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
        event_type="member.invite_reissued",
        summary=(
            f"Reissued invitation #{replacement.id} for {inv_email} in '{org_name_val}' "
            f"(delivery={delivery_status})"
        ),
        acc_organization_id=org_id_val,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_invitation",
        entity_id=replacement.id,
        meta={
            "email": inv_email,
            "role": inv_role,
            "revoked_invitation_ids": revoked_ids,
            "delivery_status": delivery_status,
        },
        standalone=True,
    )
    if not delivered:
        record_audit_event(
            event_type="member.invite_delivery_failed",
            summary=f"Reissued invitation #{replacement.id} email delivery failed for {inv_email}",
            acc_organization_id=org_id_val,
            actor_acc_user_id=actor_member.acc_user_id,
            entity_type="acc_invitation",
            entity_id=replacement.id,
            meta={"email": inv_email, "role": inv_role, "recoverable": True},
            standalone=True,
        )
        return InviteCreateResult(
            ok=True,
            message=(
                f"Previous invitation revoked and replacement created for {inv_email}, "
                "but email delivery failed. Retry when mail service is available."
            ),
            status_code=200,
            invitation=replacement,
            raw_token=raw_token,
            delivery_succeeded=False,
        )

    return InviteCreateResult(
        ok=True,
        message=f"Replacement invitation sent to {inv_email}.",
        status_code=200,
        invitation=replacement,
        raw_token=raw_token,
        delivery_succeeded=True,
    )


def revoke_member_invitation(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
    invite_id: int,
) -> tuple[bool, str, int]:
    """Revoke a pending invitation strictly within `org.id` using canonical lock order."""
    try:
        locked_org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .with_for_update()
            .filter(AccOrganization.id == int(org.id))
            .one_or_none()
        )
        if locked_org is None or locked_org.status == AccOrganizationStatus.ARCHIVED:
            db.session.rollback()
            return False, "Organization is unavailable.", 404

        locked_actor = (
            db.session.query(AccOrgMember)
            .populate_existing()
            .with_for_update()
            .filter(
                AccOrgMember.id == int(actor_member.id),
                AccOrgMember.acc_organization_id == locked_org.id,
                AccOrgMember.status != AccMemberStatus.REMOVED,
            )
            .one_or_none()
        )
        if locked_actor is None or locked_actor.status != AccMemberStatus.ACTIVE:
            db.session.rollback()
            return False, "Active membership required to revoke invitations.", 403

        inv = (
            db.session.query(AccInvitation)
            .populate_existing()
            .with_for_update()
            .filter(
                AccInvitation.id == int(invite_id),
                AccInvitation.acc_organization_id == locked_org.id,
            )
            .one_or_none()
        )
        if inv is None:
            db.session.rollback()
            return False, "Invitation not found in this organization.", 404

        if inv.accepted_at is not None or inv.revoked_at is not None:
            db.session.rollback()
            return False, "Invitation is no longer pending.", 400

        actor_role = normalize_role(locked_actor.role)
        inv_role = normalize_role(inv.role)
        if not can_manage_member_target(actor_role, target_current_role=inv_role):
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=locked_org.id,
                actor_acc_user_id=locked_actor.acc_user_id,
                role=actor_role,
                required_permissions=("members.invite",),
                missing_permissions=("members.invite:owner",),
                reason="privilege_escalation_revoke_blocked",
                standalone=True,
            )
            return False, "Only an Owner can revoke an Owner invitation.", 403

        now = _utcnow()
        inv_id_val = int(inv.id)
        inv_email_val = inv.email
        inv.revoked_at = now
        inv.is_deleted = True
        inv.deleted_at = now
        inv.deleted_by_acc_user_id = actor_member.acc_user_id
        db.session.commit()
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return False, "Could not revoke invitation due to a concurrent update.", 409

    record_audit_event(
        event_type="member.invite_revoked",
        summary=f"Revoked invitation #{inv_id_val} for {inv_email_val}",
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_invitation",
        entity_id=inv_id_val,
        meta={"email": inv_email_val, "role": inv_role},
        standalone=True,
    )
    return True, f"Invitation for {inv_email_val} revoked.", 200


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

    inv_hint = (
        db.session.query(AccInvitation.id, AccInvitation.acc_organization_id)
        .filter(AccInvitation.id == int(invitation_id))
        .one_or_none()
    )
    if inv_hint is None:
        return AcceptInviteResult(ok=False, message="Invitation not found.", status_code=404)

    now = _utcnow()
    org: Optional[AccOrganization] = None
    inv: Optional[AccInvitation] = None
    new_member: Optional[AccOrgMember] = None
    activated_org = False

    try:
        # Canonical lock order: AccOrganization -> AccOrgMember (id ASC) -> AccInvitation (id ASC)
        org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .with_for_update()
            .filter(AccOrganization.id == int(inv_hint.acc_organization_id))
            .one_or_none()
        )
        if org is None or org.status in (AccOrganizationStatus.SUSPENDED, AccOrganizationStatus.ARCHIVED):
            db.session.rollback()
            return AcceptInviteResult(ok=False, message="Target business is unavailable.", status_code=403)

        locked_members = (
            db.session.query(AccOrgMember)
            .populate_existing()
            .with_for_update()
            .filter(
                AccOrgMember.acc_organization_id == org.id,
                AccOrgMember.status != AccMemberStatus.REMOVED,
                or_(
                    AccOrgMember.acc_user_id == user.id,
                    AccOrgMember.role == AccOrgRole.OWNER,
                ),
            )
            .order_by(AccOrgMember.id.asc())
            .all()
        )
        existing_slot = next((m for m in locked_members if m.acc_user_id == user.id), None)
        existing_active_owners = sum(
            1 for m in locked_members if m.role == AccOrgRole.OWNER and m.status == AccMemberStatus.ACTIVE
        )

        locked_invites = (
            db.session.query(AccInvitation)
            .populate_existing()
            .with_for_update()
            .filter(
                AccInvitation.acc_organization_id == org.id,
                or_(
                    AccInvitation.id == int(invitation_id),
                    and_(
                        AccInvitation.invitation_purpose == AccInvitationPurpose.DESIGNATED_OWNER,
                        AccInvitation.accepted_at.is_(None),
                        AccInvitation.revoked_at.is_(None),
                    ),
                ),
            )
            .order_by(AccInvitation.id.asc())
            .all()
        )
        inv = next((item for item in locked_invites if item.id == int(invitation_id)), None)
        if inv is None:
            db.session.rollback()
            return AcceptInviteResult(ok=False, message="Invitation not found.", status_code=404)

        if inv.accepted_at is not None:
            db.session.rollback()
            return AcceptInviteResult(ok=False, message="This invitation has already been accepted.", status_code=410)
        if inv.revoked_at is not None:
            db.session.rollback()
            return AcceptInviteResult(ok=False, message="This invitation has been revoked.", status_code=410)
        if inv.expires_at <= now:
            db.session.rollback()
            return AcceptInviteResult(ok=False, message="This invitation has expired.", status_code=410)

        if user.email != inv.email:
            inv_id_val = int(inv.id)
            inv_email_val = inv.email
            inv_org_id_val = int(inv.acc_organization_id)
            db.session.rollback()
            record_audit_event(
                event_type="member.invite_email_mismatch",
                summary=f"Blocked invitation #{inv_id_val} acceptance by mismatched user {user.id}",
                acc_organization_id=inv_org_id_val,
                actor_acc_user_id=user.id,
                entity_type="acc_invitation",
                entity_id=inv_id_val,
                standalone=True,
            )
            return AcceptInviteResult(
                ok=False,
                message=f"This invitation was sent to {inv_email_val}. Sign in with that email address to accept.",
                status_code=403,
            )

        if existing_slot is not None:
            db.session.rollback()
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

        is_designated_owner_flow = (
            inv.invitation_purpose == AccInvitationPurpose.DESIGNATED_OWNER
            or (org.status == AccOrganizationStatus.PENDING_OWNER and inv.role == AccOrgRole.OWNER)
        )
        if is_designated_owner_flow:
            if existing_active_owners > 0:
                db.session.rollback()
                return AcceptInviteResult(
                    ok=False,
                    message="This business already has an active Owner. Designated Owner recovery is no longer valid.",
                    status_code=409,
                )
            if (
                inv.invitation_purpose == AccInvitationPurpose.DESIGNATED_OWNER
                and org.status != AccOrganizationStatus.PENDING_OWNER
            ):
                db.session.rollback()
                return AcceptInviteResult(
                    ok=False,
                    message="This organization is not in Pending Owner state.",
                    status_code=409,
                )

        inv_id_val = int(inv.id)
        inv_role_val = inv.role.value
        org_id_val = int(org.id)
        org_name_val = org.name

        # Atomic conditional claim on AccInvitation prevents concurrent accept/revoke races even if FOR UPDATE is a no-op
        inv_upd = db.session.execute(
            sa_update(AccInvitation)
            .where(
                AccInvitation.id == inv_id_val,
                AccInvitation.accepted_at.is_(None),
                AccInvitation.revoked_at.is_(None),
            )
            .values(
                accepted_at=now,
                accepted_by_acc_user_id=user.id,
                pending_slot_sentinel=None,
            )
        )
        if inv_upd.rowcount != 1:
            db.session.rollback()
            return AcceptInviteResult(
                ok=False,
                message="This invitation was concurrently accepted or revoked.",
                status_code=409,
            )

        if is_designated_owner_flow:
            org_upd = db.session.execute(
                sa_update(AccOrganization)
                .where(
                    AccOrganization.id == org_id_val,
                    AccOrganization.status == AccOrganizationStatus.PENDING_OWNER,
                )
                .values(status=AccOrganizationStatus.ACTIVE, updated_at=now)
            )
            if org_upd.rowcount != 1:
                db.session.rollback()
                return AcceptInviteResult(
                    ok=False,
                    message="This organization is no longer awaiting designated Owner activation.",
                    status_code=409,
                )
            if org.workspace is not None:
                org.workspace.activated_at = now
                org.workspace.activated_by_acc_user_id = user.id
            activated_org = True
            for stale in locked_invites:
                if (
                    stale.id != inv_id_val
                    and stale.invitation_purpose == AccInvitationPurpose.DESIGNATED_OWNER
                    and stale.accepted_at is None
                    and stale.revoked_at is None
                ):
                    stale.revoked_at = now

        # Always insert a new active row so previous `removed` membership rows stay intact (ADR-003)
        new_member = AccOrgMember(
            acc_organization_id=org_id_val,
            acc_user_id=user.id,
            role=inv.role,
            status=AccMemberStatus.ACTIVE,
            active_slot_sentinel=1,
            invited_by_acc_user_id=inv.invited_by_acc_user_id,
            joined_at=now,
        )
        db.session.add(new_member)

        activated_requesters: list[tuple[int, int, str, str]] = []
        should_reconcile_crm = bool(
            activated_org
            and org.origin == AccOrganizationOrigin.CRM_LINKED
            and org.crm_organization_id is not None
        )
        if is_designated_owner_flow and org.origin == AccOrganizationOrigin.CRM_LINKED and org.crm_organization_id is not None:
            if org.workspace is not None:
                org.workspace.crm_sync_enabled = True
            pending_approved_reqs = (
                db.session.query(AccActivationRequest)
                .populate_existing()
                .with_for_update()
                .filter(
                    AccActivationRequest.crm_organization_id == int(org.crm_organization_id),
                    AccActivationRequest.status == AccActivationRequestStatus.APPROVED,
                    AccActivationRequest.fulfilled_at.is_(None),
                )
                .order_by(AccActivationRequest.id.asc())
                .all()
            )
            for req_row in pending_approved_reqs:
                req_row.fulfilled_at = now
                if int(req_row.requester_acc_user_id) == int(user.id):
                    continue
                req_user = db.session.get(AccUser, int(req_row.requester_acc_user_id))
                if req_user is None or not bool(req_user.is_active) or req_user.email_verified_at is None:
                    continue
                already_mem = (
                    db.session.query(AccOrgMember.id)
                    .filter(
                        AccOrgMember.acc_organization_id == org_id_val,
                        AccOrgMember.acc_user_id == int(req_user.id),
                        AccOrgMember.status != AccMemberStatus.REMOVED,
                    )
                    .first()
                )
                if already_mem is not None:
                    continue
                req_role_val = req_row.requested_role.value
                db.session.add(
                    AccOrgMember(
                        acc_organization_id=org_id_val,
                        acc_user_id=int(req_user.id),
                        role=AccOrgRole(req_role_val),
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                        invited_by_acc_user_id=inv.invited_by_acc_user_id,
                        joined_at=now,
                    )
                )
                activated_requesters.append(
                    (int(req_row.id), int(req_user.id), req_user.email, req_role_val)
                )

        db.session.commit()
        db.session.expire(inv)
        db.session.expire(org)
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return AcceptInviteResult(
            ok=False,
            message="Could not accept invitation due to a concurrent update. Please try again.",
            status_code=409,
        )

    if has_request_context():
        session[SESSION_ACTIVE_ORG_ID_KEY] = org_id_val
    record_audit_event(
        event_type="member.invite_accepted",
        summary=f"User {user.id} accepted invitation #{inv_id_val} to '{org_name_val}' as {inv_role_val}",
        acc_organization_id=org_id_val,
        actor_acc_user_id=user.id,
        entity_type="acc_org_member",
        entity_id=new_member.id,
        meta={"invitation_id": inv_id_val, "role": inv_role_val, "activated_org": activated_org},
        standalone=True,
    )
    if activated_org:
        record_audit_event(
            event_type="org.activated",
            summary=f"Designated Owner accepted and activated '{org_name_val}'",
            acc_organization_id=org_id_val,
            actor_acc_user_id=user.id,
            entity_type="acc_organization",
            entity_id=org_id_val,
            standalone=True,
        )
        if should_reconcile_crm:
            from accounts.activation.services import reconcile_crm_org_members

            reconcile_crm_org_members(org_id_val, actor_acc_user_id=user.id)
        for req_id_done, req_uid_done, req_email_done, req_role_done in activated_requesters:
            record_audit_event(
                event_type="activation.path_b.requester_activated",
                summary=(
                    f"Activated requester #{req_uid_done} ({req_role_done}) for '{org_name_val}' "
                    "after designated Owner acceptance"
                ),
                acc_organization_id=org_id_val,
                actor_acc_user_id=user.id,
                entity_type="acc_activation_request",
                entity_id=req_id_done,
                meta={"requester_acc_user_id": req_uid_done, "role": req_role_done},
                standalone=True,
            )
            send_activation_notice_email(
                to_email=req_email_done,
                recipient_name="",
                subject=f"Workspace active: {org_name_val} on GlassEntials Accounts",
                headline="Your Accounts Workspace Is Now Active",
                message_text=(
                    f"The designated Owner accepted ownership for '{org_name_val}'. "
                    f"Your {req_role_done.replace('_', ' ').title()} membership is now active."
                ),
                action_url=f"{_public_base_url()}/organizations/select",
                action_label="Open Workspaces",
            )

    return AcceptInviteResult(
        ok=True,
        message=f"Joined '{org_name_val}' as {inv_role_val.replace('_', ' ').title()}.",
        status_code=200,
        organization=db.session.get(AccOrganization, org_id_val),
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
    try:
        db.session.flush()
    except IntegrityError:
        db.session.rollback()
        return AcceptInviteResult(
            ok=False,
            message="An account already exists with this email or mobile number. Sign in to accept.",
            status_code=409,
        )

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
    """Change a non-Owner member's role; Owner promotion/demotion requires `transfer_ownership()`."""
    norm_new = normalize_role(new_role_name)
    if norm_new is None:
        return False, "Invalid target role.", 400

    actor_role_hint = normalize_role(actor_member.role)
    if norm_new == AccOrgRole.OWNER.value:
        record_rbac_denied(
            acc_organization_id=org.id,
            actor_acc_user_id=actor_member.acc_user_id,
            role=actor_role_hint,
            required_permissions=("members.change_role",),
            missing_permissions=("owner.transfer",),
            reason="owner_promotion_requires_transfer_workflow",
            standalone=True,
        )
        return (
            False,
            "Members cannot be promoted to Owner through role updates. Use Transfer Ownership instead.",
            403,
        )

    target_old_role: Optional[str] = None
    target_user_id: Optional[int] = None
    target_id_val = 0

    try:
        # Canonical lock order: AccOrganization -> active/suspended AccOrgMember rows (id ASC)
        locked_org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .with_for_update()
            .filter(AccOrganization.id == int(org.id))
            .one_or_none()
        )
        if locked_org is None or locked_org.status != AccOrganizationStatus.ACTIVE:
            db.session.rollback()
            return False, "Organization workspace is not active.", 403

        locked_members = (
            db.session.query(AccOrgMember)
            .populate_existing()
            .with_for_update()
            .filter(
                AccOrgMember.acc_organization_id == locked_org.id,
                AccOrgMember.status != AccMemberStatus.REMOVED,
            )
            .order_by(AccOrgMember.id.asc())
            .all()
        )

        locked_actor = next((m for m in locked_members if m.id == int(actor_member.id)), None)
        if locked_actor is None or locked_actor.status != AccMemberStatus.ACTIVE:
            db.session.rollback()
            return False, "Active membership required to change member roles.", 403

        target = next((m for m in locked_members if m.id == int(target_member_id)), None)
        if target is None or target.status == AccMemberStatus.REMOVED:
            db.session.rollback()
            return False, "Active or suspended member not found in this organization.", 404

        actor_role = normalize_role(locked_actor.role)
        target_old_role = normalize_role(target.role)
        is_self = int(target.acc_user_id) == int(locked_actor.acc_user_id)
        if not can_manage_member_target(
            actor_role,
            target_current_role=target_old_role,
            target_new_role=norm_new,
            is_self=is_self,
        ):
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=locked_org.id,
                actor_acc_user_id=locked_actor.acc_user_id,
                role=actor_role,
                required_permissions=("members.change_role",),
                missing_permissions=("members.change_role",),
                reason="member_role_escalation_or_self_blocked",
                standalone=True,
            )
            return False, "You do not have permission to assign or change this role.", 403

        if target_old_role == AccOrgRole.OWNER.value:
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=locked_org.id,
                actor_acc_user_id=locked_actor.acc_user_id,
                role=actor_role,
                required_permissions=("members.change_role",),
                missing_permissions=("owner.transfer",),
                reason="owner_demotion_requires_transfer_workflow",
                standalone=True,
            )
            return (
                False,
                "Existing Owner roles can only be changed through Transfer Ownership.",
                403,
            )

        if target_old_role == norm_new:
            db.session.rollback()
            return True, "Role unchanged.", 200

        target.role = _role_enum(norm_new)
        target_id_val = int(target.id)
        target_user_id = int(target.acc_user_id)

        remaining_owners = sum(
            1
            for m in locked_members
            if m.status == AccMemberStatus.ACTIVE and m.role == AccOrgRole.OWNER
        )
        if remaining_owners < 1:
            db.session.rollback()
            return False, "Cannot leave organization without an active Owner.", 409

        db.session.commit()
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return False, "Could not update member role due to a concurrent change. Please retry.", 409

    record_audit_event(
        event_type="member.role_changed",
        summary=f"Changed member #{target_id_val} role from {target_old_role} to {norm_new}",
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_org_member",
        entity_id=target_id_val,
        meta={"target_acc_user_id": target_user_id, "old_role": target_old_role, "new_role": norm_new},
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
    target.is_deleted = True
    target.deleted_at = now
    target.deleted_by_acc_user_id = actor_member.acc_user_id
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
    target.is_deleted = True
    target.deleted_at = now
    target.deleted_by_acc_user_id = actor_member.acc_user_id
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


@dataclass
class TransferOwnershipResult:
    ok: bool
    message: str
    status_code: int = 200
    new_owner_member_id: Optional[int] = None
    actor_new_role: Optional[str] = None
    delivery_succeeded: bool = True


def _send_transfer_notice_safe(
    *,
    org_id: int,
    participant_role: str,
    user_id: Optional[int],
    to_email: str,
    full_name: str,
    headline: str,
    message_text: str,
) -> bool:
    """Deliver post-commit ownership notice without rolling back or failing committed transfer."""
    try:
        delivered = bool(
            send_security_notice_email(
                to_email=to_email,
                full_name=full_name,
                headline=headline,
                message_text=message_text,
            )
        )
    except Exception as exc:
        logger.warning(
            "[AccountsTransfer] Post-commit notification exception org_id=%s participant=%s user_id=%s err=%s",
            org_id,
            participant_role,
            user_id,
            type(exc).__name__,
        )
        return False

    if not delivered:
        logger.warning(
            "[AccountsTransfer] Post-commit notification delivery failed org_id=%s participant=%s user_id=%s",
            org_id,
            participant_role,
            user_id,
        )
    return delivered


def transfer_ownership(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
    target_member_id: int | str,
    confirm_code: str = "",
    confirm_ack: bool = False,
    keep_actor_as: str = "admin",
) -> TransferOwnershipResult:
    """Atomically transfer organization ownership with explicit confirmation and FOR UPDATE locks."""
    actor_role = normalize_role(actor_member.role)
    if actor_role != AccOrgRole.OWNER.value or actor_member.status != AccMemberStatus.ACTIVE:
        record_rbac_denied(
            acc_organization_id=org.id,
            actor_acc_user_id=actor_member.acc_user_id,
            role=actor_role,
            required_permissions=("org.settings.manage",),
            missing_permissions=("owner.transfer",),
            reason="owner_transfer_requires_active_owner",
            standalone=True,
        )
        return TransferOwnershipResult(
            ok=False,
            message="Only an active Owner can transfer organization ownership.",
            status_code=403,
        )

    keep_norm = str(keep_actor_as or "admin").strip().lower()
    if keep_norm not in ("admin", "owner"):
        return TransferOwnershipResult(
            ok=False,
            message="Choose whether you remain as Admin or Co-Owner after transfer.",
            status_code=400,
        )

    try:
        target_id = int(target_member_id)
    except (TypeError, ValueError):
        target_id = 0
    if target_id <= 0 or target_id == int(actor_member.id):
        return TransferOwnershipResult(
            ok=False,
            message="Select another active team member to transfer ownership to.",
            status_code=400,
        )

    if not bool(confirm_ack) or str(confirm_code or "").strip().upper() != org.acc_code.upper():
        return TransferOwnershipResult(
            ok=False,
            message=f"Tick confirmation and enter exact workspace code '{org.acc_code}' to transfer ownership.",
            status_code=400,
        )

    now = _utcnow()
    org_name_val = org.name
    org_code_val = org.acc_code
    prev_target_role: Optional[str] = None
    target_user_id: Optional[int] = None
    actor_email: Optional[str] = None
    actor_name: Optional[str] = None
    target_email: Optional[str] = None
    target_name: Optional[str] = None

    try:
        # Canonical lock order: AccOrganization -> all non-removed AccOrgMember rows (id ASC)
        locked_org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .with_for_update()
            .filter(AccOrganization.id == int(org.id))
            .one_or_none()
        )
        if locked_org is None or locked_org.status != AccOrganizationStatus.ACTIVE:
            db.session.rollback()
            return TransferOwnershipResult(
                ok=False,
                message="Ownership transfer requires an active organization workspace.",
                status_code=403,
            )

        locked_members = (
            db.session.query(AccOrgMember)
            .populate_existing()
            .with_for_update()
            .filter(
                AccOrgMember.acc_organization_id == locked_org.id,
                AccOrgMember.status != AccMemberStatus.REMOVED,
            )
            .order_by(AccOrgMember.id.asc())
            .all()
        )

        locked_actor = next((m for m in locked_members if m.id == int(actor_member.id)), None)
        if (
            locked_actor is None
            or locked_actor.status != AccMemberStatus.ACTIVE
            or locked_actor.role != AccOrgRole.OWNER
        ):
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=locked_org.id,
                actor_acc_user_id=actor_member.acc_user_id,
                role=normalize_role(getattr(locked_actor, "role", None)),
                required_permissions=("org.settings.manage",),
                missing_permissions=("owner.transfer",),
                reason="owner_transfer_stale_actor_blocked",
                standalone=True,
            )
            return TransferOwnershipResult(
                ok=False,
                message="Your active Owner authorization could not be confirmed.",
                status_code=403,
            )

        locked_target = next((m for m in locked_members if m.id == target_id), None)
        if locked_target is None:
            db.session.rollback()
            return TransferOwnershipResult(
                ok=False,
                message="Selected member does not belong to this business workspace.",
                status_code=404,
            )
        if int(locked_target.acc_user_id) == int(locked_actor.acc_user_id):
            db.session.rollback()
            return TransferOwnershipResult(
                ok=False,
                message="Cannot transfer ownership to yourself.",
                status_code=400,
            )
        if locked_target.status != AccMemberStatus.ACTIVE:
            db.session.rollback()
            return TransferOwnershipResult(
                ok=False,
                message="Ownership can only be transferred to an active team member.",
                status_code=409,
            )

        target_user = db.session.get(AccUser, locked_target.acc_user_id)
        actor_user = db.session.get(AccUser, locked_actor.acc_user_id)
        if (
            target_user is None
            or not bool(target_user.is_active)
            or target_user.email_verified_at is None
        ):
            db.session.rollback()
            return TransferOwnershipResult(
                ok=False,
                message="The designated recipient must be an active, email-verified user.",
                status_code=400,
            )

        prev_target_role = normalize_role(locked_target.role)
        target_user_id = int(target_user.id)
        target_email = target_user.email
        target_name = target_user.full_name
        if actor_user is not None:
            actor_email = actor_user.email
            actor_name = actor_user.full_name

        locked_target.role = AccOrgRole.OWNER
        locked_target.updated_at = now
        if keep_norm == "admin":
            locked_actor.role = AccOrgRole.ADMIN
            locked_actor.updated_at = now

        remaining_owners = sum(
            1
            for m in locked_members
            if m.status == AccMemberStatus.ACTIVE and m.role == AccOrgRole.OWNER
        )
        if remaining_owners < 1:
            db.session.rollback()
            return TransferOwnershipResult(
                ok=False,
                message="Transfer aborted: organization must retain at least one active Owner.",
                status_code=409,
            )

        db.session.commit()
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return TransferOwnershipResult(
            ok=False,
            message="Ownership transfer conflicted with a concurrent membership update. Please retry.",
            status_code=409,
        )

    record_audit_event(
        event_type="org.owner_transferred",
        summary=(
            f"Transferred ownership of '{org_name_val}' ({org_code_val}) to member #{target_id} "
            f"(previous owner retained role '{keep_norm}')"
        ),
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        entity_type="acc_org_member",
        entity_id=target_id,
        meta={
            "from_member_id": int(actor_member.id),
            "from_acc_user_id": int(actor_member.acc_user_id),
            "actor_new_role": keep_norm,
            "to_member_id": target_id,
            "to_acc_user_id": target_user_id,
            "previous_target_role": prev_target_role,
        },
        standalone=True,
    )

    all_delivered = True
    if target_email:
        if not _send_transfer_notice_safe(
            org_id=int(org.id),
            participant_role="new_owner",
            user_id=target_user_id,
            to_email=target_email,
            full_name=target_name or target_email,
            headline=f"Ownership transferred for {org_name_val}",
            message_text=(
                f"You have been designated as an Owner of {org_name_val} ({org_code_val}) "
                f"on GlassEntials Accounts."
            ),
        ):
            all_delivered = False
    if actor_email:
        if not _send_transfer_notice_safe(
            org_id=int(org.id),
            participant_role="previous_owner",
            user_id=int(actor_member.acc_user_id),
            to_email=actor_email,
            full_name=actor_name or actor_email,
            headline=f"Ownership update for {org_name_val}",
            message_text=(
                f"Ownership of {org_name_val} ({org_code_val}) was transferred to {target_name or target_email}. "
                f"Your current workspace role is now {keep_norm.title()}."
            ),
        ):
            all_delivered = False

    base_msg = (
        f"Ownership transferred to {target_name or target_email}. "
        f"Your role is now {keep_norm.title()}."
    )
    if not all_delivered:
        base_msg = f"{base_msg} Notification email delivery failed; please notify recipients directly."

    return TransferOwnershipResult(
        ok=True,
        message=base_msg,
        status_code=200,
        new_owner_member_id=target_id,
        actor_new_role=keep_norm,
        delivery_succeeded=all_delivered,
    )


def list_organization_team_view(org_id: int) -> dict:
    """Fetch current & historical members alongside full invitation lifecycle status."""
    all_members = (
        db.session.query(AccOrgMember, AccUser)
        .join(AccUser, AccOrgMember.acc_user_id == AccUser.id)
        .filter(AccOrgMember.acc_organization_id == int(org_id))
        .order_by(AccOrgMember.joined_at.desc(), AccOrgMember.id.desc())
        .all()
    )
    active_and_suspended = [(m, u) for m, u in all_members if m.status != AccMemberStatus.REMOVED]
    historical_removed = [(m, u) for m, u in all_members if m.status == AccMemberStatus.REMOVED]
    active_owner_count = sum(
        1
        for m, _u in active_and_suspended
        if m.status == AccMemberStatus.ACTIVE and m.role == AccOrgRole.OWNER
    )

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
    accepted_invites = (
        db.session.query(AccInvitation)
        .filter(
            AccInvitation.acc_organization_id == int(org_id),
            AccInvitation.accepted_at.isnot(None),
        )
        .order_by(AccInvitation.accepted_at.desc(), AccInvitation.id.desc())
        .all()
    )
    expired_invites = (
        db.session.query(AccInvitation)
        .filter(
            AccInvitation.acc_organization_id == int(org_id),
            AccInvitation.accepted_at.is_(None),
            AccInvitation.revoked_at.is_(None),
            AccInvitation.expires_at <= now,
        )
        .order_by(AccInvitation.created_at.desc())
        .all()
    )
    revoked_invites = (
        db.session.query(AccInvitation)
        .filter(
            AccInvitation.acc_organization_id == int(org_id),
            AccInvitation.accepted_at.is_(None),
            AccInvitation.revoked_at.isnot(None),
        )
        .order_by(AccInvitation.revoked_at.desc(), AccInvitation.id.desc())
        .all()
    )
    return {
        "current_members": active_and_suspended,
        "historical_members": historical_removed,
        "pending_invites": pending_invites,
        "accepted_invites": accepted_invites,
        "expired_invites": expired_invites,
        "revoked_invites": revoked_invites,
        "active_owner_count": active_owner_count,
    }
