"""CRM -> Accounts automatic employee provisioning and membership synchronization.

Preserves strict tenant isolation, initial-only CRM role mapping, Accounts-owned
RBAC autonomy, conflict-safe identity linking, and append-only auditability.
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field
from typing import Optional

from accounts.auth.forms import normalize_email, normalize_phone_e164
from accounts.repositories.crm_reader import (
    CRMOrgMemberStateDTO,
    CRMReaderRepository,
)
from accounts.security.audit import record_audit_event
from accounts.security.permissions import resolve_precedence_role
from model import (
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


def _utcnow() -> datetime.datetime:
    return datetime.datetime.utcnow()


def map_crm_role_to_acc_role(crm_member_role: Optional[str]) -> AccOrgRole:
    """Map initial CRM organization role to initial Accounts RBAC role."""
    norm = str(crm_member_role or "").strip().lower()
    if norm == "owner":
        return AccOrgRole.OWNER
    if norm == "admin":
        return AccOrgRole.ADMIN
    return AccOrgRole.VIEWER


def _can_auto_rejoin_after_removal(removal_reason: Optional[str]) -> bool:
    """Allow automatic CRM re-entry unless an Accounts Admin explicitly removed/left in Accounts."""
    reason = str(removal_reason or "").strip().lower()
    if not reason:
        return True
    return reason.startswith("crm_")


def _can_auto_reactivate_suspension(removal_reason: Optional[str]) -> bool:
    """Only auto-reactivate memberships previously suspended by CRM sync."""
    reason = str(removal_reason or "").strip().lower()
    return reason.startswith("crm_")


def _count_active_owners_except(acc_org_id: int, exclude_member_id: int) -> int:
    return (
        db.session.query(AccOrgMember.id)
        .filter(
            AccOrgMember.acc_organization_id == int(acc_org_id),
            AccOrgMember.id != int(exclude_member_id),
            AccOrgMember.role == AccOrgRole.OWNER,
            AccOrgMember.status == AccMemberStatus.ACTIVE,
        )
        .count()
    )


@dataclass
class MemberSyncOutcome:
    action: str  # "unchanged" | "provisioned" | "role_upgraded" | "reactivated" | "suspended" | "removed" | "skipped" | "conflict" | "link_required"
    acc_user: Optional[AccUser] = None
    acc_member: Optional[AccOrgMember] = None
    detail: str = ""


@dataclass
class OrgSyncSummary:
    crm_org_id: int
    acc_org_id: int
    provisioned: int = 0
    role_upgraded: int = 0
    reactivated: int = 0
    suspended: int = 0
    removed: int = 0
    skipped: int = 0
    conflicts: int = 0
    errors: list[str] = field(default_factory=list)


def _resolve_acc_user_for_crm_member(
    crm_state: CRMOrgMemberStateDTO,
    *,
    allow_auto_create: bool,
    acc_org_id: int,
    now: datetime.datetime,
) -> tuple[Optional[AccUser], str]:
    """Safely locate or create an AccUser for an eligible CRM org member without silent takeover."""
    crm_email = normalize_email(crm_state.email)
    if not crm_email:
        return None, "invalid_email"

    user_by_crm = (
        db.session.query(AccUser)
        .populate_existing()
        .with_for_update()
        .filter(AccUser.crm_user_id == int(crm_state.user_id))
        .one_or_none()
    )
    user_by_email = (
        db.session.query(AccUser)
        .populate_existing()
        .with_for_update()
        .filter(AccUser.email == crm_email)
        .one_or_none()
    )

    if user_by_crm is not None and user_by_email is not None and user_by_crm.id != user_by_email.id:
        record_audit_event(
            event_type="identity.crm_sync_conflict",
            summary=f"CRM sync skipped user #{crm_state.user_id}: email & crm_user_id belong to different Accounts users",
            acc_organization_id=acc_org_id,
            actor_crm_user_id=crm_state.user_id,
            meta={"crm_organization_id": crm_state.organization_id, "reason": "split_identity"},
            standalone=True,
        )
        return None, "conflict"

    if (
        user_by_email is not None
        and user_by_email.crm_user_id is not None
        and int(user_by_email.crm_user_id) != int(crm_state.user_id)
    ):
        record_audit_event(
            event_type="identity.crm_sync_conflict",
            summary=f"CRM sync skipped user #{crm_state.user_id}: email already linked to another CRM user",
            acc_organization_id=acc_org_id,
            actor_crm_user_id=crm_state.user_id,
            meta={"crm_organization_id": crm_state.organization_id, "reason": "email_linked_other_crm"},
            standalone=True,
        )
        return None, "conflict"

    candidate = user_by_crm or user_by_email
    if candidate is not None and not bool(candidate.is_active):
        return candidate, "user_inactive"

    if user_by_crm is not None:
        if user_by_crm.email_verified_at is None:
            return user_by_crm, "user_unverified"
        return user_by_crm, "resolved"

    # Unlinked Accounts profile with matching email: require explicit link confirmation on SSO.
    if user_by_email is not None:
        return user_by_email, "link_required"

    if not allow_auto_create:
        return None, "none"

    safe_phone: Optional[str] = None
    norm_phone, phone_err = normalize_phone_e164(crm_state.phone_number)
    if norm_phone and not phone_err:
        if db.session.query(AccUser.id).filter(AccUser.phone_e164 == norm_phone).first() is None:
            safe_phone = norm_phone

    full_name = str(crm_state.username or "").strip()[:120] or crm_email.split("@", 1)[0][:120]
    new_user = AccUser(
        crm_user_id=int(crm_state.user_id),
        full_name=full_name,
        email=crm_email,
        phone_e164=safe_phone,
        password_hash=None,
        email_verified_at=now,
        is_active=True,
        two_fa_enabled=False,
        token_version=1,
        last_login_at=None,
        created_at=now,
        updated_at=now,
    )
    db.session.add(new_user)
    db.session.flush()
    record_audit_event(
        event_type="identity.crm_auto_provisioned",
        summary=f"Auto-provisioned Accounts user #{new_user.id} for CRM user #{crm_state.user_id}",
        acc_organization_id=acc_org_id,
        actor_acc_user_id=new_user.id,
        actor_crm_user_id=crm_state.user_id,
        entity_type="acc_user",
        entity_id=new_user.id,
        meta={"crm_organization_id": crm_state.organization_id},
        standalone=False,
    )
    return new_user, "created"


def sync_single_member_in_locked_org(
    *,
    acc_org: AccOrganization,
    crm_user_id: int,
    crm_state: Optional[CRMOrgMemberStateDTO],
    now: Optional[datetime.datetime] = None,
    actor_acc_user_id: Optional[int] = None,
    invalidate_cache_fn=None,
    emit_downgrade_audit: bool = False,
) -> MemberSyncOutcome:
    """Idempotently synchronize one CRM user into an already-locked CRM-linked `AccOrganization`."""
    ts = now or _utcnow()

    # Handle CRM ineligibility, suspension, deletion, or removal
    if crm_state is None or not crm_state.is_eligible:
        linked_user = (
            db.session.query(AccUser)
            .populate_existing()
            .with_for_update()
            .filter(AccUser.crm_user_id == int(crm_user_id))
            .one_or_none()
        )
        if linked_user is None:
            return MemberSyncOutcome(action="unchanged", detail="no_linked_acc_user")

        mem = (
            db.session.query(AccOrgMember)
            .populate_existing()
            .with_for_update()
            .filter(
                AccOrgMember.acc_organization_id == int(acc_org.id),
                AccOrgMember.acc_user_id == int(linked_user.id),
                AccOrgMember.status != AccMemberStatus.REMOVED,
            )
            .one_or_none()
        )
        if mem is None:
            return MemberSyncOutcome(action="unchanged", acc_user=linked_user, detail="no_active_slot")

        if crm_state is None or crm_state.member_status == "removed":
            target_status = AccMemberStatus.REMOVED
            reason = "crm_member_removed"
        elif not crm_state.user_is_active:
            target_status = AccMemberStatus.SUSPENDED
            reason = "crm_user_inactive"
        elif crm_state.employee_deleted:
            target_status = AccMemberStatus.SUSPENDED
            reason = "crm_employee_deleted"
        else:
            target_status = AccMemberStatus.SUSPENDED
            reason = f"crm_member_{crm_state.member_status or 'inactive'}"

        if mem.role == AccOrgRole.OWNER and mem.status == AccMemberStatus.ACTIVE:
            if _count_active_owners_except(acc_org.id, mem.id) == 0:
                record_audit_event(
                    event_type="governance.sole_owner_crm_inactive",
                    summary=(
                        f"Sole active Owner #{linked_user.id} is inactive/removed in CRM for '{acc_org.name}'; "
                        f"Accounts ownership preserved pending owner transfer/recovery."
                    ),
                    acc_organization_id=acc_org.id,
                    actor_acc_user_id=actor_acc_user_id,
                    actor_crm_user_id=crm_user_id,
                    entity_type="acc_org_member",
                    entity_id=mem.id,
                    meta={"reason": reason},
                    standalone=False,
                )
                return MemberSyncOutcome(
                    action="skipped",
                    acc_user=linked_user,
                    acc_member=mem,
                    detail="sole_owner_preserved",
                )

        if target_status == AccMemberStatus.REMOVED:
            mem.status = AccMemberStatus.REMOVED
            mem.removed_at = ts
            mem.removed_by_acc_user_id = actor_acc_user_id
            mem.removal_reason = reason
            if invalidate_cache_fn is not None:
                invalidate_cache_fn(acc_user_id=linked_user.id, crm_user_id=crm_user_id)
            record_audit_event(
                event_type="member.crm_sync_removed",
                summary=f"Removed CRM-linked member #{mem.id} from '{acc_org.name}' ({reason})",
                acc_organization_id=acc_org.id,
                actor_acc_user_id=actor_acc_user_id,
                actor_crm_user_id=crm_user_id,
                entity_type="acc_org_member",
                entity_id=mem.id,
                meta={"target_acc_user_id": linked_user.id, "reason": reason},
                standalone=False,
            )
            return MemberSyncOutcome(action="removed", acc_user=linked_user, acc_member=mem, detail=reason)

        if mem.status == AccMemberStatus.SUSPENDED:
            return MemberSyncOutcome(
                action="unchanged",
                acc_user=linked_user,
                acc_member=mem,
                detail="already_suspended",
            )

        mem.status = AccMemberStatus.SUSPENDED
        mem.removal_reason = reason
        if invalidate_cache_fn is not None:
            invalidate_crm = invalidate_cache_fn
            invalidate_crm(acc_user_id=linked_user.id, crm_user_id=crm_user_id)
        record_audit_event(
            event_type="member.crm_sync_suspended",
            summary=f"Suspended CRM-linked member #{mem.id} in '{acc_org.name}' ({reason})",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=actor_acc_user_id,
            actor_crm_user_id=crm_user_id,
            entity_type="acc_org_member",
            entity_id=mem.id,
            meta={"target_acc_user_id": linked_user.id, "reason": reason},
            standalone=False,
        )
        return MemberSyncOutcome(action="suspended", acc_user=linked_user, acc_member=mem, detail=reason)

    # Eligible active CRM member
    acc_user, user_status = _resolve_acc_user_for_crm_member(
        crm_state,
        allow_auto_create=True,
        acc_org_id=acc_org.id,
        now=ts,
    )
    if user_status == "conflict":
        return MemberSyncOutcome(action="conflict", detail="identity_conflict")
    if user_status == "link_required":
        return MemberSyncOutcome(action="link_required", acc_user=acc_user, detail="link_confirmation_required")
    if acc_user is None or user_status in ("invalid_email", "user_inactive", "user_unverified", "none"):
        return MemberSyncOutcome(action="skipped", acc_user=acc_user, detail=user_status)

    existing_slot = (
        db.session.query(AccOrgMember)
        .populate_existing()
        .with_for_update()
        .filter(
            AccOrgMember.acc_organization_id == int(acc_org.id),
            AccOrgMember.acc_user_id == int(acc_user.id),
            AccOrgMember.status != AccMemberStatus.REMOVED,
        )
        .one_or_none()
    )
    mapped_role = map_crm_role_to_acc_role(crm_state.member_role)
    if existing_slot is not None:
        if existing_slot.status == AccMemberStatus.ACTIVE:
            effective_role, decision = resolve_precedence_role(existing_slot.role, mapped_role)
            if decision == "upgraded":
                prev_role_val = existing_slot.role.value
                existing_slot.role = effective_role
                record_audit_event(
                    event_type="member.crm_sync_role_upgraded",
                    summary=(
                        f"Promoted CRM-linked member #{existing_slot.id} in '{acc_org.name}' "
                        f"from {prev_role_val} to {effective_role.value}"
                    ),
                    acc_organization_id=acc_org.id,
                    actor_acc_user_id=actor_acc_user_id,
                    actor_crm_user_id=crm_user_id,
                    entity_type="acc_org_member",
                    entity_id=existing_slot.id,
                    meta={
                        "target_acc_user_id": acc_user.id,
                        "previous_acc_role": prev_role_val,
                        "new_acc_role": effective_role.value,
                        "crm_role": crm_state.member_role,
                    },
                    standalone=False,
                )
                return MemberSyncOutcome(
                    action="role_upgraded",
                    acc_user=acc_user,
                    acc_member=existing_slot,
                    detail=f"{prev_role_val}->{effective_role.value}",
                )
            if decision == "preserved_higher" and emit_downgrade_audit:
                record_audit_event(
                    event_type="member.crm_sync_downgrade_blocked",
                    summary=(
                        f"Preserved higher Accounts role {existing_slot.role.value} over CRM-mapped "
                        f"{mapped_role.value} for member #{existing_slot.id} in '{acc_org.name}'"
                    ),
                    acc_organization_id=acc_org.id,
                    actor_acc_user_id=actor_acc_user_id,
                    actor_crm_user_id=crm_user_id,
                    entity_type="acc_org_member",
                    entity_id=existing_slot.id,
                    meta={
                        "target_acc_user_id": acc_user.id,
                        "preserved_acc_role": existing_slot.role.value,
                        "crm_mapped_role": mapped_role.value,
                        "crm_role": crm_state.member_role,
                    },
                    standalone=False,
                )
            return MemberSyncOutcome(action="unchanged", acc_user=acc_user, acc_member=existing_slot)

        if not _can_auto_reactivate_suspension(existing_slot.removal_reason):
            return MemberSyncOutcome(
                action="skipped",
                acc_user=acc_user,
                acc_member=existing_slot,
                detail="accounts_admin_suspended",
            )

        prev_role_val = existing_slot.role.value
        effective_role, decision = resolve_precedence_role(existing_slot.role, mapped_role)
        existing_slot.status = AccMemberStatus.ACTIVE
        existing_slot.removal_reason = None
        if decision == "upgraded":
            existing_slot.role = effective_role
        record_audit_event(
            event_type="member.crm_sync_reactivated",
            summary=f"Reactivated CRM-linked member #{existing_slot.id} in '{acc_org.name}'",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=actor_acc_user_id,
            actor_crm_user_id=crm_user_id,
            entity_type="acc_org_member",
            entity_id=existing_slot.id,
            meta={
                "target_acc_user_id": acc_user.id,
                "previous_acc_role": prev_role_val,
                "effective_role": existing_slot.role.value,
                "role_decision": decision,
            },
            standalone=False,
        )
        return MemberSyncOutcome(action="reactivated", acc_user=acc_user, acc_member=existing_slot)

    # Check if previously manually removed in Accounts (preserve Accounts removal authority)
    latest_removed = (
        db.session.query(AccOrgMember)
        .filter(
            AccOrgMember.acc_organization_id == int(acc_org.id),
            AccOrgMember.acc_user_id == int(acc_user.id),
            AccOrgMember.status == AccMemberStatus.REMOVED,
        )
        .order_by(AccOrgMember.id.desc())
        .first()
    )
    if latest_removed is not None and not _can_auto_rejoin_after_removal(latest_removed.removal_reason):
        return MemberSyncOutcome(
            action="skipped",
            acc_user=acc_user,
            detail="accounts_admin_removed",
        )

    mapped_role = map_crm_role_to_acc_role(crm_state.member_role)
    new_member = AccOrgMember(
        acc_organization_id=int(acc_org.id),
        acc_user_id=int(acc_user.id),
        role=mapped_role,
        status=AccMemberStatus.ACTIVE,
        active_slot_sentinel=1,
        invited_by_acc_user_id=actor_acc_user_id,
        joined_at=ts,
    )
    db.session.add(new_member)
    db.session.flush()
    record_audit_event(
        event_type="member.crm_sync_provisioned",
        summary=(
            f"Provisioned member #{new_member.id} ({mapped_role.value}) in '{acc_org.name}' "
            f"from CRM user #{crm_user_id}"
        ),
        acc_organization_id=acc_org.id,
        actor_acc_user_id=actor_acc_user_id,
        actor_crm_user_id=crm_user_id,
        entity_type="acc_org_member",
        entity_id=new_member.id,
        meta={
            "target_acc_user_id": acc_user.id,
            "initial_acc_role": mapped_role.value,
            "crm_role": crm_state.member_role,
        },
        standalone=False,
    )
    return MemberSyncOutcome(action="provisioned", acc_user=acc_user, acc_member=new_member)


def sync_crm_org_members_in_tx(
    acc_org: AccOrganization,
    *,
    now: Optional[datetime.datetime] = None,
    actor_acc_user_id: Optional[int] = None,
    invalidate_cache_fn=None,
) -> OrgSyncSummary:
    """Reconcile all CRM members for an already-locked active CRM-linked `AccOrganization`."""
    ts = now or _utcnow()
    crm_org_id = int(acc_org.crm_organization_id or 0)
    summary = OrgSyncSummary(crm_org_id=crm_org_id, acc_org_id=int(acc_org.id))

    if (
        acc_org.origin != AccOrganizationOrigin.CRM_LINKED
        or crm_org_id <= 0
        or acc_org.status != AccOrganizationStatus.ACTIVE
    ):
        return summary

    ws = (
        db.session.query(AccOrgWorkspace)
        .populate_existing()
        .filter(AccOrgWorkspace.acc_organization_id == int(acc_org.id))
        .one_or_none()
    )
    if ws is None or not bool(ws.crm_sync_enabled):
        return summary

    crm_org = CRMReaderRepository.get_organization_by_id(crm_org_id)
    if crm_org is None or not crm_org.has_crm_access:
        return summary

    crm_states = CRMReaderRepository.list_org_member_states(crm_org_id)
    seen_crm_user_ids: set[int] = set()
    for state in crm_states:
        seen_crm_user_ids.add(int(state.user_id))
        res = sync_single_member_in_locked_org(
            acc_org=acc_org,
            crm_user_id=int(state.user_id),
            crm_state=state,
            now=ts,
            actor_acc_user_id=actor_acc_user_id,
            invalidate_cache_fn=invalidate_cache_fn,
        )
        if res.action == "provisioned":
            summary.provisioned += 1
        elif res.action == "role_upgraded":
            summary.role_upgraded += 1
        elif res.action == "reactivated":
            summary.reactivated += 1
        elif res.action == "suspended":
            summary.suspended += 1
        elif res.action == "removed":
            summary.removed += 1
        elif res.action == "conflict":
            summary.conflicts += 1
        elif res.action in ("skipped", "link_required"):
            summary.skipped += 1

    # Also catch CRM members deleted outright from `organization_member` table (rare hard-delete case)
    existing_linked_rows = (
        db.session.query(AccOrgMember, AccUser)
        .join(AccUser, AccOrgMember.acc_user_id == AccUser.id)
        .filter(
            AccOrgMember.acc_organization_id == int(acc_org.id),
            AccOrgMember.status != AccMemberStatus.REMOVED,
            AccUser.crm_user_id.isnot(None),
        )
        .all()
    )
    for _mem, linked_u in existing_linked_rows:
        cid = int(linked_u.crm_user_id)
        if cid not in seen_crm_user_ids:
            res = sync_single_member_in_locked_org(
                acc_org=acc_org,
                crm_user_id=cid,
                crm_state=None,
                now=ts,
                actor_acc_user_id=actor_acc_user_id,
                invalidate_cache_fn=invalidate_cache_fn,
            )
            if res.action == "removed":
                summary.removed += 1
            elif res.action == "suspended":
                summary.suspended += 1
            elif res.action == "skipped":
                summary.skipped += 1

    ws.last_crm_sync_at = ts
    return summary
