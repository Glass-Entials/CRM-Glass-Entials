"""CRM Organization Activation (Path A + Path B), 5-Case Identity Resolution, & Policy Services."""

from __future__ import annotations

import datetime
import hashlib
import secrets
from dataclasses import dataclass
import threading
import time
from typing import Optional

from flask import current_app, has_app_context
from sqlalchemy import update as sa_update
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

from accounts.activation.handoff import verify_and_consume_handoff
from accounts.activation.sync import (
    OrgSyncSummary,
    _can_auto_reactivate_suspension,
    _can_auto_rejoin_after_removal,
    map_crm_role_to_acc_role,
    sync_crm_org_members_in_tx,
    sync_single_member_in_locked_org,
)
from accounts.auth.forms import normalize_email, normalize_phone_e164
from accounts.auth.services import verify_email_otp, verify_password
from accounts.config import (
    DEFAULT_CRM_STATUS_REVALIDATE_SECONDS,
    MAX_CRM_STATUS_REVALIDATE_SECONDS,
    SUPPORTED_CRM_ORG_SUSPENSION_POLICIES,
    SUPPORTED_CRM_USER_DEACTIVATION_POLICIES,
)
from accounts.organizations.services import (
    _allocate_unique_acc_code,
    _allocate_unique_slug,
    _invite_ttl_hours,
)
from accounts.repositories.crm_reader import (
    CRMOrgMemberStateDTO,
    CRMOrgUserCandidateDTO,
    CRMOrganizationDTO,
    CRMReaderRepository,
    CRMUserDTO,
)
from accounts.security.audit import record_audit_event, record_rbac_denied
from accounts.security.db_guard import is_concurrent_db_conflict
from accounts.security.permissions import (
    OWNER_RECOVERY_PERMISSIONS,
    READ_ONLY_PERMISSIONS,
    can_manage_member_target,
    normalize_role,
    resolve_precedence_role,
)
from accounts.utils.email import send_activation_notice_email, send_invitation_email, send_security_notice_email
from model import (
    AccAccountingMethod,
    AccActivationRequest,
    AccActivationRequestStatus,
    AccHandoffType,
    AccInvitation,
    AccInvitationPurpose,
    AccMemberStatus,
    AccOrgMember,
    AccOrgRole,
    AccOrgWorkspace,
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccOtpPurpose,
    AccRequestedRole,
    AccUser,
    db,
)

SESSION_PENDING_ACTIVATION_LINK_KEY = "_acc_pending_activation_link"


def _utcnow() -> datetime.datetime:
    return datetime.datetime.utcnow()


def _accounts_public_base_url() -> str:
    if has_app_context():
        val = str(current_app.config.get("ACCOUNTS_PUBLIC_BASE_URL") or "").strip().rstrip("/")
        if val:
            return val
    return "https://accounts.glassentials.in"


def _crm_public_base_url() -> str:
    if has_app_context():
        val = str(current_app.config.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
        if val:
            return val
    return "https://glassentials.in"


def _activation_request_ttl_hours() -> int:
    if has_app_context():
        return max(1, int(current_app.config.get("ACCOUNTS_ACTIVATION_REQUEST_TTL_HOURS") or 168))
    return 168


def get_crm_org_suspension_policy() -> str:
    if has_app_context():
        raw = current_app.config.get("ACCOUNTS_CRM_ORG_SUSPENSION_POLICY")
        val = str("pause_sync_allow_readonly" if raw is None else raw).strip().lower()
        if val not in SUPPORTED_CRM_ORG_SUSPENSION_POLICIES:
            raise ValueError(f"Unsupported ACCOUNTS_CRM_ORG_SUSPENSION_POLICY '{val}'.")
        return val
    return "pause_sync_allow_readonly"


def get_crm_user_deactivation_policy() -> str:
    if has_app_context():
        raw = current_app.config.get("ACCOUNTS_CRM_USER_DEACTIVATION_POLICY")
        val = str("alert_only" if raw is None else raw).strip().lower()
        if val not in SUPPORTED_CRM_USER_DEACTIVATION_POLICIES:
            raise ValueError(f"Unsupported ACCOUNTS_CRM_USER_DEACTIVATION_POLICY '{val}'.")
        return val
    return "alert_only"


def get_crm_status_revalidate_seconds() -> int:
    if has_app_context():
        raw = current_app.config.get(
            "ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS",
            DEFAULT_CRM_STATUS_REVALIDATE_SECONDS,
        )
        if isinstance(raw, bool):
            raise ValueError("ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS must be an integer.")
        val = int(raw if raw is not None else DEFAULT_CRM_STATUS_REVALIDATE_SECONDS)
        if val < 0 or val > MAX_CRM_STATUS_REVALIDATE_SECONDS:
            raise ValueError(
                f"ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS must be between 0 and {MAX_CRM_STATUS_REVALIDATE_SECONDS}."
            )
        return val
    return DEFAULT_CRM_STATUS_REVALIDATE_SECONDS


_CACHE_LOCK = threading.Lock()


def _get_crm_status_cache() -> dict[tuple[int, int], float]:
    if not has_app_context():
        return {}
    cache = current_app.extensions.get("acc_crm_status_cache")
    if cache is None:
        cache = {}
        current_app.extensions["acc_crm_status_cache"] = cache
    return cache


def invalidate_crm_user_cache(
    *, acc_user_id: Optional[int] = None, crm_user_id: Optional[int] = None
) -> None:
    """Clear bounded CRM active-status cache entries immediately on change or unlink."""
    if not has_app_context():
        return
    with _CACHE_LOCK:
        cache = _get_crm_status_cache()
        if acc_user_id is None and crm_user_id is None:
            cache.clear()
            return
        to_del = [
            key
            for key in cache
            if (acc_user_id is None or key[0] == int(acc_user_id))
            and (crm_user_id is None or key[1] == int(crm_user_id))
        ]
        for key in to_del:
            cache.pop(key, None)


def _verify_live_crm_admin(
    *,
    crm_org_id: int,
    crm_user_id: int,
) -> tuple[Optional[CRMOrganizationDTO], Optional[CRMUserDTO], Optional[str], int]:
    """Independently verify live CRM org status, active CRM user, and Owner/Admin membership."""
    crm_org = CRMReaderRepository.get_organization_by_id(crm_org_id)
    if crm_org is None or not crm_org.has_crm_access:
        return None, None, "CRM organization is suspended, archived, or unavailable.", 403

    crm_user = CRMReaderRepository.get_user_by_id(crm_user_id)
    if crm_user is None or not crm_user.is_active:
        return None, None, "CRM user account is inactive or does not exist.", 403

    crm_member = CRMReaderRepository.get_active_org_member(crm_org_id, crm_user_id)
    if crm_member is None or crm_member.role not in ("owner", "admin"):
        return (
            None,
            None,
            "Active CRM organization Owner or Administrator role is required.",
            403,
        )

    if not normalize_email(crm_user.email):
        return None, None, "CRM administrator account must have a valid email address.", 403

    return crm_org, crm_user, None, 200


def _verify_live_crm_member_for_sso(
    *,
    crm_org_id: int,
    crm_user_id: int,
) -> tuple[
    Optional[CRMOrganizationDTO],
    Optional[CRMOrgMemberStateDTO],
    Optional[CRMUserDTO],
    Optional[str],
    int,
]:
    """Independently verify active CRM org + live active CRM user/member eligibility for SSO."""
    crm_org = CRMReaderRepository.get_organization_by_id(crm_org_id)
    if crm_org is None or not crm_org.has_crm_access:
        return None, None, None, "CRM organization is suspended, archived, or unavailable.", 403

    crm_user = CRMReaderRepository.get_user_by_id(crm_user_id)
    if crm_user is None or not crm_user.is_active:
        return None, None, None, "CRM user account is inactive or does not exist.", 403

    crm_state = CRMReaderRepository.get_org_member_state(crm_org_id, crm_user_id)
    if crm_state is None or not crm_state.is_eligible:
        return (
            None,
            None,
            None,
            "Active CRM organization membership is required to access Accounts.",
            403,
        )

    if not normalize_email(crm_user.email):
        return None, None, None, "CRM user account must have a valid email address.", 403

    return crm_org, crm_state, crm_user, None, 200


def reconcile_crm_org_members(
    acc_org_id: int,
    *,
    actor_acc_user_id: Optional[int] = None,
) -> Optional[OrgSyncSummary]:
    """Lock and reconcile all CRM org members for an active CRM-linked Accounts org."""
    try:
        acc_org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .with_for_update()
            .filter(AccOrganization.id == int(acc_org_id))
            .one_or_none()
        )
        if acc_org is None:
            db.session.rollback()
            return None
        summary = sync_crm_org_members_in_tx(
            acc_org,
            now=_utcnow(),
            actor_acc_user_id=actor_acc_user_id,
            invalidate_cache_fn=invalidate_crm_user_cache,
        )
        db.session.commit()
        return summary
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return None


def reconcile_crm_linked_orgs_for_user(acc_user_id: int) -> None:
    """Reconcile any active CRM-linked orgs sharing a user's linked `crm_user_id`."""
    user = db.session.get(AccUser, int(acc_user_id))
    if user is None or user.crm_user_id is None:
        return

    crm_org_ids = set(CRMReaderRepository.list_active_org_ids_for_user(int(user.crm_user_id)))
    member_org_ids = {
        int(row[0])
        for row in (
            db.session.query(AccOrganization.id)
            .join(AccOrgMember, AccOrgMember.acc_organization_id == AccOrganization.id)
            .filter(
                AccOrgMember.acc_user_id == int(user.id),
                AccOrgMember.status != AccMemberStatus.REMOVED,
                AccOrganization.origin == AccOrganizationOrigin.CRM_LINKED,
                AccOrganization.status == AccOrganizationStatus.ACTIVE,
            )
            .all()
        )
    }
    candidate_ids = set(member_org_ids)
    if crm_org_ids:
        linked_ids = {
            int(row[0])
            for row in db.session.query(AccOrganization.id)
            .filter(
                AccOrganization.origin == AccOrganizationOrigin.CRM_LINKED,
                AccOrganization.status == AccOrganizationStatus.ACTIVE,
                AccOrganization.crm_organization_id.in_(crm_org_ids),
            )
            .all()
        }
        candidate_ids |= linked_ids

    for aid in sorted(candidate_ids):
        reconcile_crm_org_members(aid, actor_acc_user_id=user.id)


@dataclass
class _IdentityResolution:
    status: str  # "resolved" | "link_confirmation_required" | "conflict" | "inactive" | "unverified" | "none"
    acc_user: Optional[AccUser] = None
    created_user: bool = False
    message: str = ""
    status_code: int = 200


def _resolve_crm_identity(
    crm_user: CRMUserDTO,
    *,
    allow_auto_create: bool,
    now: datetime.datetime,
) -> _IdentityResolution:
    """Resolve an `AccUser` for a verified CRM user using the exact 5 Path A rules."""
    crm_email = normalize_email(crm_user.email)
    if not crm_email:
        return _IdentityResolution(
            status="conflict",
            message="CRM user account is missing a valid email address.",
            status_code=403,
        )

    user_by_crm = (
        db.session.query(AccUser)
        .populate_existing()
        .with_for_update()
        .filter(AccUser.crm_user_id == int(crm_user.id))
        .one_or_none()
    )
    user_by_email = (
        db.session.query(AccUser)
        .populate_existing()
        .with_for_update()
        .filter(AccUser.email == crm_email)
        .one_or_none()
    )

    # Case 4: Cross-link identity conflicts -> fail closed 409 Conflict
    if user_by_crm is not None and user_by_email is not None and user_by_crm.id != user_by_email.id:
        return _IdentityResolution(
            status="conflict",
            message="CRM identity conflict detected: email and CRM user link belong to different Accounts users.",
            status_code=409,
        )
    if (
        user_by_email is not None
        and user_by_email.crm_user_id is not None
        and int(user_by_email.crm_user_id) != int(crm_user.id)
    ):
        return _IdentityResolution(
            status="conflict",
            message="An Accounts user with this email is already linked to a different CRM identity.",
            status_code=409,
        )
    if user_by_crm is not None and user_by_crm.email != crm_email:
        return _IdentityResolution(
            status="conflict",
            message="This CRM identity is already linked to a different Accounts email address.",
            status_code=409,
        )

    candidate = user_by_crm or user_by_email
    if candidate is not None and not bool(candidate.is_active):
        return _IdentityResolution(
            status="inactive",
            acc_user=candidate,
            message="The matching Accounts user profile is deactivated.",
            status_code=403,
        )

    # Case 2: AccUser already linked to this exact CRM user ID and matching email
    if user_by_crm is not None:
        if user_by_crm.email_verified_at is None:
            return _IdentityResolution(
                status="unverified",
                acc_user=user_by_crm,
                message="Your Accounts email address must be verified before activating a business.",
                status_code=403,
            )
        return _IdentityResolution(status="resolved", acc_user=user_by_crm, created_user=False)

    # Case 3: Existing AccUser matches CRM email with crm_user_id IS NULL -> explicit re-auth required
    if user_by_email is not None:
        return _IdentityResolution(
            status="link_confirmation_required",
            acc_user=user_by_email,
            message="Confirm ownership of your existing Accounts profile to link your CRM identity.",
            status_code=200,
        )

    # No matching user yet
    if not allow_auto_create:
        return _IdentityResolution(status="none", acc_user=None, created_user=False)

    # Case 1: No matching AccUser -> auto-create verified CRM-linked AccUser
    safe_phone: Optional[str] = None
    norm_phone, phone_err = normalize_phone_e164(crm_user.phone_number)
    if norm_phone and not phone_err:
        if db.session.query(AccUser.id).filter(AccUser.phone_e164 == norm_phone).first() is None:
            safe_phone = norm_phone

    full_name = str(crm_user.username or "").strip()[:120] or crm_email.split("@", 1)[0][:120]
    new_user = AccUser(
        crm_user_id=int(crm_user.id),
        full_name=full_name,
        email=crm_email,
        phone_e164=safe_phone,
        password_hash=None,
        email_verified_at=now,
        is_active=True,
        two_fa_enabled=False,
        token_version=1,
        last_login_at=now,
        created_at=now,
        updated_at=now,
    )
    db.session.add(new_user)
    db.session.flush()
    return _IdentityResolution(status="resolved", acc_user=new_user, created_user=True)


def _create_crm_linked_org_with_owner(
    *,
    crm_org: CRMOrganizationDTO,
    actor_user: AccUser,
    now: datetime.datetime,
    owner_mode: str = "self",
    designated_owner_email: Optional[str] = None,
) -> tuple[AccOrganization, AccOrgMember, Optional[AccInvitation], Optional[str]]:
    """Insert `AccOrganization(crm_linked)`, `AccOrgWorkspace`, creator member, and optional Owner invite."""
    is_self = owner_mode == "self"
    org = AccOrganization(
        crm_organization_id=int(crm_org.id),
        name=crm_org.name[:150],
        legal_name=None,
        slug=_allocate_unique_slug(crm_org.name, requested_slug=crm_org.slug),
        acc_code=_allocate_unique_acc_code(),
        origin=AccOrganizationOrigin.CRM_LINKED,
        status=AccOrganizationStatus.ACTIVE if is_self else AccOrganizationStatus.PENDING_OWNER,
        created_by_acc_user_id=int(actor_user.id),
        created_at=now,
        updated_at=now,
    )
    db.session.add(org)
    db.session.flush()

    ws = AccOrgWorkspace(
        acc_organization_id=org.id,
        fiscal_year_start_month=4,
        base_currency="INR",
        accounting_method=AccAccountingMethod.ACCRUAL,
        crm_sync_enabled=bool(is_self),
        activated_at=now if is_self else None,
        activated_by_acc_user_id=int(actor_user.id) if is_self else None,
    )
    db.session.add(ws)

    actor_member = AccOrgMember(
        acc_organization_id=org.id,
        acc_user_id=int(actor_user.id),
        role=AccOrgRole.OWNER if is_self else AccOrgRole.ADMIN,
        status=AccMemberStatus.ACTIVE,
        active_slot_sentinel=1,
        invited_by_acc_user_id=int(actor_user.id),
        joined_at=now,
    )
    db.session.add(actor_member)

    owner_inv: Optional[AccInvitation] = None
    raw_owner_token: Optional[str] = None
    if not is_self and designated_owner_email:
        ttl_hours = _invite_ttl_hours(owner_designation=True)
        raw_owner_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_owner_token.encode("utf-8")).hexdigest()
        owner_inv = AccInvitation(
            acc_organization_id=org.id,
            email=designated_owner_email,
            role=AccOrgRole.OWNER,
            invitation_purpose=AccInvitationPurpose.DESIGNATED_OWNER,
            token_hash=token_hash,
            pending_slot_sentinel=1,
            invited_by_acc_user_id=int(actor_user.id),
            invited_by_crm_user_id=actor_user.crm_user_id,
            expires_at=now + datetime.timedelta(hours=ttl_hours),
            delivery_status="pending",
            created_at=now,
        )
        db.session.add(owner_inv)

    return org, actor_member, owner_inv, raw_owner_token


@dataclass
class ActivationHandoffResult:
    ok: bool
    outcome: str  # "activated" | "reentered" | "pending_owner" | "link_confirmation_required" | "error"
    message: str
    status_code: int = 200
    organization: Optional[AccOrganization] = None
    user: Optional[AccUser] = None
    pending_link_payload: Optional[dict] = None
    delivery_succeeded: bool = True
    next_path: Optional[str] = None


def _reenter_existing_crm_org(
    *,
    existing_org: AccOrganization,
    crm_org: CRMOrganizationDTO,
    crm_user: CRMUserDTO,
    claims_mode: str = "path_a_activate",
    pending_req: Optional[AccActivationRequest] = None,
) -> ActivationHandoffResult:
    """Handle Path A Case 5 idempotent re-entry vs 409 conflict on already-linked CRM org."""
    if existing_org.status in (AccOrganizationStatus.SUSPENDED, AccOrganizationStatus.ARCHIVED):
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message="This Accounts business workspace is suspended or archived.",
            status_code=403,
        )

    res = _resolve_crm_identity(crm_user, allow_auto_create=False, now=_utcnow())
    if res.status == "conflict":
        db.session.rollback()
        record_audit_event(
            event_type="activation.identity_conflict",
            summary=f"Path A identity conflict on existing org #{existing_org.id} for CRM user {crm_user.id}",
            acc_organization_id=existing_org.id,
            actor_crm_user_id=crm_user.id,
            meta={"crm_organization_id": crm_org.id},
            standalone=True,
        )
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message=res.message,
            status_code=409,
        )
    if res.status in ("inactive", "unverified"):
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message=res.message,
            status_code=403,
        )

    acc_user = res.acc_user
    if acc_user is None:
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message=(
                "This CRM organization is already linked to GlassEntials Accounts. "
                "Ask an organization Owner or Administrator for an invitation."
            ),
            status_code=409,
        )

    member = (
        db.session.query(AccOrgMember)
        .populate_existing()
        .with_for_update()
        .filter(
            AccOrgMember.acc_organization_id == existing_org.id,
            AccOrgMember.acc_user_id == acc_user.id,
            AccOrgMember.status != AccMemberStatus.REMOVED,
        )
        .one_or_none()
    )
    if (
        member is None
        or member.status != AccMemberStatus.ACTIVE
        or normalize_role(member.role) not in ("owner", "admin")
    ):
        db.session.rollback()
        record_audit_event(
            event_type="activation.duplicate_org_blocked",
            summary=f"Blocked non-owner/non-admin Path A entry for existing CRM org #{crm_org.id}",
            acc_organization_id=existing_org.id,
            actor_acc_user_id=acc_user.id,
            actor_crm_user_id=crm_user.id,
            meta={"crm_organization_id": crm_org.id},
            standalone=True,
        )
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message=(
                "This CRM organization is already linked to GlassEntials Accounts. "
                "Request an invitation from an Accounts Owner or Administrator."
            ),
            status_code=409,
        )

    if res.status == "link_confirmation_required":
        # User is already an active Owner/Admin by email, must confirm linking crm_user_id safely
        payload = {
            "mode": claims_mode,
            "acc_user_id": int(acc_user.id),
            "crm_org_id": int(crm_org.id),
            "crm_user_id": int(crm_user.id),
            "req_id": int(pending_req.id) if pending_req is not None else None,
            "exp": int(datetime.datetime.utcnow().timestamp()) + 600,
        }
        db.session.rollback()
        return ActivationHandoffResult(
            ok=True,
            outcome="link_confirmation_required",
            message=res.message,
            status_code=200,
            user=acc_user,
            organization=existing_org,
            pending_link_payload=payload,
        )

    if existing_org.status == AccOrganizationStatus.PENDING_OWNER:
        db.session.commit()
        return ActivationHandoffResult(
            ok=True,
            outcome="pending_owner",
            message="Organization is awaiting designated Owner invitation acceptance.",
            status_code=200,
            organization=existing_org,
            user=acc_user,
        )

    db.session.commit()
    record_audit_event(
        event_type="activation.path_a.reentered",
        summary=f"Idempotent Path A re-entry to '{existing_org.name}' by CRM user {crm_user.id}",
        acc_organization_id=existing_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=crm_user.id,
        entity_type="acc_organization",
        entity_id=existing_org.id,
        meta={"crm_organization_id": crm_org.id},
        standalone=True,
    )
    return ActivationHandoffResult(
        ok=True,
        outcome="reentered",
        message=f"Opened existing workspace '{existing_org.name}'.",
        status_code=200,
        organization=existing_org,
        user=acc_user,
    )


def process_path_a_handoff(*, raw_token: str) -> ActivationHandoffResult:
    """Verify signed Path A handoff, consume nonce, check live CRM authz, & resolve 5 cases."""
    verified = verify_and_consume_handoff(
        raw_token,
        expected_handoff_type=AccHandoffType.PATH_A_ACTIVATE.value,
    )
    if not verified.ok or verified.claims is None:
        record_audit_event(
            event_type="activation.handoff_rejected",
            summary=f"Rejected Path A handoff ({verified.reason})",
            meta={"reason": verified.reason, "handoff_type": "path_a_activate"},
            standalone=True,
        )
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message=verified.message,
            status_code=verified.status_code,
        )

    claims = verified.claims
    crm_org, crm_user, err_msg, err_code = _verify_live_crm_admin(
        crm_org_id=claims.crm_org_id,
        crm_user_id=claims.crm_user_id,
    )
    if err_msg or crm_org is None or crm_user is None:
        record_audit_event(
            event_type="activation.crm_auth_denied",
            summary=f"Blocked Path A handoff due to live CRM authorization failure (crm_org={claims.crm_org_id})",
            actor_crm_user_id=claims.crm_user_id,
            meta={"crm_organization_id": claims.crm_org_id},
            standalone=True,
        )
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message=err_msg or "CRM authorization failed.",
            status_code=err_code,
        )

    now = _utcnow()
    try:
        # Canonical lock order: AccOrganization (if present) -> AccOrgMember -> AccUser
        existing_org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .with_for_update()
            .filter(AccOrganization.crm_organization_id == crm_org.id)
            .one_or_none()
        )
        if existing_org is not None:
            return _reenter_existing_crm_org(
                existing_org=existing_org,
                crm_org=crm_org,
                crm_user=crm_user,
            )

        res = _resolve_crm_identity(crm_user, allow_auto_create=True, now=now)
        if res.status == "conflict":
            db.session.rollback()
            record_audit_event(
                event_type="activation.identity_conflict",
                summary=f"Path A Case 4 identity conflict for CRM user {crm_user.id}",
                actor_crm_user_id=crm_user.id,
                meta={"crm_organization_id": crm_org.id},
                standalone=True,
            )
            return ActivationHandoffResult(
                ok=False, outcome="error", message=res.message, status_code=409
            )
        if res.status in ("inactive", "unverified"):
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False, outcome="error", message=res.message, status_code=403
            )
        if res.status == "link_confirmation_required" and res.acc_user is not None:
            pending_payload = {
                "mode": "path_a_activate",
                "acc_user_id": int(res.acc_user.id),
                "crm_org_id": int(crm_org.id),
                "crm_user_id": int(crm_user.id),
                "exp": int(now.timestamp()) + 600,
            }
            db.session.rollback()
            return ActivationHandoffResult(
                ok=True,
                outcome="link_confirmation_required",
                message=res.message,
                status_code=200,
                user=res.acc_user,
                pending_link_payload=pending_payload,
            )

        acc_user = res.acc_user
        if acc_user is None:
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False, outcome="error", message="Could not resolve Accounts identity.", status_code=403
            )

        org, _member, _inv, _raw = _create_crm_linked_org_with_owner(
            crm_org=crm_org,
            actor_user=acc_user,
            now=now,
            owner_mode="self",
        )
        db.session.commit()
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message="This CRM organization was concurrently activated. Return to CRM and click Open Accounts again.",
            status_code=409,
        )

    reconcile_crm_org_members(org.id, actor_acc_user_id=acc_user.id)

    record_audit_event(
        event_type="activation.path_a.completed",
        summary=f"Activated CRM org #{crm_org.id} ('{org.name}') via Path A by CRM user {crm_user.id}",
        acc_organization_id=org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=crm_user.id,
        entity_type="acc_organization",
        entity_id=org.id,
        meta={
            "crm_organization_id": crm_org.id,
            "created_acc_user": res.created_user,
        },
        standalone=True,
    )
    return ActivationHandoffResult(
        ok=True,
        outcome="activated",
        message=f"'{org.name}' is now activated in GlassEntials Accounts.",
        status_code=200,
        organization=org,
        user=acc_user,
    )


def _complete_path_b_with_verified_admin(
    *,
    req_id: int,
    crm_org: CRMOrganizationDTO,
    crm_user: CRMUserDTO,
    admin_user: AccUser,
    owner_mode: str,
    owner_email: Optional[str],
    now: datetime.datetime,
) -> ActivationHandoffResult:
    """Atomically execute Path B approval after Admin identity & live CRM authz are verified."""
    locked_req = (
        db.session.query(AccActivationRequest)
        .populate_existing()
        .with_for_update()
        .filter(
            AccActivationRequest.id == int(req_id),
            AccActivationRequest.crm_organization_id == int(crm_org.id),
        )
        .one_or_none()
    )
    if locked_req is None:
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False, outcome="error", message="Activation request not found for this CRM organization.", status_code=404
        )
    if locked_req.status != AccActivationRequestStatus.PENDING:
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message=f"Activation request has already been {locked_req.status.value}.",
            status_code=409,
        )
    if locked_req.expires_at <= now:
        locked_req.status = AccActivationRequestStatus.EXPIRED
        db.session.commit()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message="This activation request has expired. The requester must submit a new request.",
            status_code=410,
        )

    existing_org = (
        db.session.query(AccOrganization)
        .populate_existing()
        .with_for_update()
        .filter(AccOrganization.crm_organization_id == int(crm_org.id))
        .one_or_none()
    )
    if existing_org is not None:
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message="An Accounts organization is already linked to this CRM organization. Invite the requester directly from Team Management.",
            status_code=409,
        )

    requester = (
        db.session.query(AccUser)
        .populate_existing()
        .with_for_update()
        .filter(AccUser.id == int(locked_req.requester_acc_user_id))
        .one_or_none()
    )
    if requester is None or not bool(requester.is_active) or requester.email_verified_at is None:
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message="Requester Accounts identity is no longer active or verified.",
            status_code=409,
        )

    effective_owner_mode = owner_mode
    resolved_owner_email: Optional[str] = admin_user.email if owner_mode == "self" else normalize_email(owner_email)
    if effective_owner_mode == "designated" and resolved_owner_email == admin_user.email:
        effective_owner_mode = "self"

    # Conditional claim guarantees request cannot be approved twice concurrently
    req_upd = db.session.execute(
        sa_update(AccActivationRequest)
        .where(
            AccActivationRequest.id == int(locked_req.id),
            AccActivationRequest.status == AccActivationRequestStatus.PENDING,
        )
        .values(
            status=AccActivationRequestStatus.APPROVED,
            reviewed_by_crm_user_id=int(crm_user.id),
            designated_owner_email=resolved_owner_email,
            reviewed_at=now,
            pending_req_sentinel=None,
            updated_at=now,
        )
    )
    if req_upd.rowcount != 1:
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message="Activation request was concurrently processed.",
            status_code=409,
        )

    org, _admin_mem, owner_inv, raw_owner_token = _create_crm_linked_org_with_owner(
        crm_org=crm_org,
        actor_user=admin_user,
        now=now,
        owner_mode=effective_owner_mode,
        designated_owner_email=resolved_owner_email,
    )

    is_self = effective_owner_mode == "self"
    requester_activated_now = False
    if is_self:
        if int(requester.id) != int(admin_user.id):
            req_role_enum = AccOrgRole(locked_req.requested_role.value)
            req_member = AccOrgMember(
                acc_organization_id=org.id,
                acc_user_id=int(requester.id),
                role=req_role_enum,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
                invited_by_acc_user_id=int(admin_user.id),
                joined_at=now,
            )
            db.session.add(req_member)
            requester_activated_now = True
        db.session.execute(
            sa_update(AccActivationRequest)
            .where(AccActivationRequest.id == int(locked_req.id))
            .values(fulfilled_at=now)
        )

    db.session.commit()

    if is_self:
        reconcile_crm_org_members(org.id, actor_acc_user_id=admin_user.id)

    delivered = True
    if not is_self and owner_inv is not None and raw_owner_token and resolved_owner_email:
        ttl_hours = _invite_ttl_hours(owner_designation=True)
        accept_url = f"{_accounts_public_base_url()}/invitations/{raw_owner_token}"
        delivered = bool(
            send_invitation_email(
                to_email=resolved_owner_email,
                org_name=org.name,
                role_name=AccOrgRole.OWNER.value,
                inviter_name=admin_user.full_name,
                accept_url=accept_url,
                expires_hours=ttl_hours,
                is_owner_designation=True,
            )
        )
        owner_inv.last_delivery_attempt_at = _utcnow()
        owner_inv.delivery_status = "sent" if delivered else "failed"
        owner_inv.delivery_error = (
            None if delivered else "Email delivery failed or mail transport unavailable."
        )
        db.session.commit()
        if not delivered:
            record_audit_event(
                event_type="member.invite_delivery_failed",
                summary=(
                    f"Designated Owner invitation email delivery failed during Path B approval "
                    f"for '{org.name}' ({resolved_owner_email})"
                ),
                acc_organization_id=org.id,
                actor_acc_user_id=admin_user.id,
                entity_type="acc_invitation",
                entity_id=owner_inv.id,
                meta={"email": resolved_owner_email, "purpose": "designated_owner", "recoverable": True},
                standalone=True,
            )

    record_audit_event(
        event_type="activation.path_b.approved",
        summary=(
            f"Approved Path B request #{locked_req.id} for '{org.name}' "
            f"(owner_mode={effective_owner_mode}, requester_role={locked_req.requested_role.value})"
        ),
        acc_organization_id=org.id,
        actor_acc_user_id=admin_user.id,
        actor_crm_user_id=crm_user.id,
        entity_type="acc_activation_request",
        entity_id=locked_req.id,
        meta={
            "crm_organization_id": crm_org.id,
            "requester_acc_user_id": requester.id,
            "requested_role": locked_req.requested_role.value,
            "owner_mode": effective_owner_mode,
            "requester_activated": requester_activated_now,
        },
        standalone=True,
    )

    if is_self:
        send_activation_notice_email(
            to_email=requester.email,
            recipient_name=requester.full_name,
            subject=f"Access approved for {org.name} on GlassEntials Accounts",
            headline="Organization Activation Approved",
            message_text=(
                f"Your activation request for '{org.name}' was approved. "
                f"Your membership ({locked_req.requested_role.value.replace('_', ' ').title()}) is now active."
            ),
            action_url=f"{_accounts_public_base_url()}/organizations/select",
            action_label="Open Workspaces",
        )
        return ActivationHandoffResult(
            ok=True,
            outcome="activated",
            message=f"Approved request and activated '{org.name}'.",
            status_code=200,
            organization=org,
            user=admin_user,
            delivery_succeeded=True,
        )

    send_activation_notice_email(
        to_email=requester.email,
        recipient_name=requester.full_name,
        subject=f"Request approved pending Owner acceptance for {org.name}",
        headline="Awaiting Designated Owner Acceptance",
        message_text=(
            f"Your administrator approved activation for '{org.name}'. Operations and team access "
            f"will unlock automatically as soon as the designated Owner ({resolved_owner_email}) accepts ownership."
        ),
        action_url=f"{_accounts_public_base_url()}/activation/request",
        action_label="View Request Status",
    )
    msg = (
        f"Approved request for '{org.name}'. Operations stay locked until {resolved_owner_email} accepts Owner invitation."
        if delivered
        else (
            f"Approved request for '{org.name}' in Pending Owner state, but email delivery to "
            f"{resolved_owner_email} failed. Use Owner Recovery on the Businesses page."
        )
    )
    return ActivationHandoffResult(
        ok=True,
        outcome="pending_owner",
        message=msg,
        status_code=200,
        organization=org,
        user=admin_user,
        delivery_succeeded=delivered,
    )


def complete_pending_activation_link(
    *,
    pending_payload: dict,
    confirm_method: str,
    password: Optional[str] = None,
    otp_code: Optional[str] = None,
) -> ActivationHandoffResult:
    """Complete Case 3 explicit re-auth confirmation and link `crm_user_id` safely."""
    if not isinstance(pending_payload, dict) or int(pending_payload.get("exp") or 0) < int(_utcnow().timestamp()):
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message="Confirmation session expired. Return to CRM and try again.",
            status_code=403,
        )

    acc_user_id = int(pending_payload.get("acc_user_id") or 0)
    crm_org_id = int(pending_payload.get("crm_org_id") or 0)
    crm_user_id = int(pending_payload.get("crm_user_id") or 0)
    mode = str(pending_payload.get("mode") or "path_a_activate")

    if mode == "sso_launch":
        crm_org, crm_state, crm_user, err_msg, err_code = _verify_live_crm_member_for_sso(
            crm_org_id=crm_org_id,
            crm_user_id=crm_user_id,
        )
    else:
        crm_org, crm_user, err_msg, err_code = _verify_live_crm_admin(
            crm_org_id=crm_org_id,
            crm_user_id=crm_user_id,
        )
        crm_state = None
    if err_msg or crm_org is None or crm_user is None:
        return ActivationHandoffResult(
            ok=False, outcome="error", message=err_msg or "CRM authorization failed.", status_code=err_code
        )

    user = db.session.query(AccUser).populate_existing().filter(AccUser.id == acc_user_id).one_or_none()
    if user is None or not bool(user.is_active):
        return ActivationHandoffResult(
            ok=False, outcome="error", message="Accounts user profile is unavailable.", status_code=403
        )

    method = str(confirm_method or "").strip().lower()
    if method == "password":
        if user.email_verified_at is None:
            return ActivationHandoffResult(
                ok=False,
                outcome="error",
                message="Your Accounts email is not yet verified. Verify ownership using an Email OTP code instead.",
                status_code=403,
            )
        if not user.password_hash:
            return ActivationHandoffResult(
                ok=False,
                outcome="error",
                message="This account uses SSO without a password. Verify using an Email OTP code instead.",
                status_code=400,
            )
        valid_pw, _ = verify_password(user.password_hash, password or "")
        if not valid_pw:
            return ActivationHandoffResult(
                ok=False, outcome="error", message="Incorrect Accounts password.", status_code=403
            )
    elif method == "otp":
        ok_otp, otp_reason = verify_email_otp(user, AccOtpPurpose.EMAIL_VERIFY, otp_code or "", auto_commit=False)
        if not ok_otp:
            msg = (
                "Verification code expired. Request a new code."
                if otp_reason == "expired"
                else "Invalid verification code."
            )
            return ActivationHandoffResult(ok=False, outcome="error", message=msg, status_code=403)
    else:
        return ActivationHandoffResult(
            ok=False, outcome="error", message="Choose password or Email OTP confirmation.", status_code=400
        )

    now = _utcnow()
    try:
        locked_user = (
            db.session.query(AccUser)
            .populate_existing()
            .with_for_update()
            .filter(AccUser.id == acc_user_id)
            .one_or_none()
        )
        if locked_user is None or not bool(locked_user.is_active):
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False, outcome="error", message="Accounts user profile is unavailable.", status_code=403
            )
        if locked_user.crm_user_id is not None and int(locked_user.crm_user_id) != int(crm_user.id):
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False,
                outcome="error",
                message="Accounts user is already linked to a different CRM identity.",
                status_code=409,
            )
        other_linked = (
            db.session.query(AccUser.id)
            .filter(AccUser.crm_user_id == int(crm_user.id), AccUser.id != locked_user.id)
            .first()
        )
        if other_linked is not None:
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False,
                outcome="error",
                message="This CRM identity is already linked to another Accounts profile.",
                status_code=409,
            )

        locked_user.crm_user_id = int(crm_user.id)
        if method == "otp" and locked_user.email_verified_at is None:
            locked_user.email_verified_at = now
        locked_user.last_login_at = now

        if mode == "path_b_approve":
            result = _complete_path_b_with_verified_admin(
                req_id=int(pending_payload.get("req_id") or 0),
                crm_org=crm_org,
                crm_user=crm_user,
                admin_user=locked_user,
                owner_mode=str(pending_payload.get("owner_mode") or "self"),
                owner_email=pending_payload.get("owner_email"),
                now=now,
            )
            if not result.ok:
                return result
        elif mode == "sso_launch":
            existing_org = (
                db.session.query(AccOrganization)
                .populate_existing()
                .with_for_update()
                .filter(AccOrganization.crm_organization_id == crm_org.id)
                .one_or_none()
            )
            if existing_org is None or existing_org.status != AccOrganizationStatus.ACTIVE:
                db.session.rollback()
                return ActivationHandoffResult(
                    ok=False,
                    outcome="error",
                    message="Accounts workspace is unavailable or not yet active.",
                    status_code=403,
                )
            ok_mem, _mem_row, mem_err, mem_code = _ensure_or_activate_crm_sso_member(
                acc_org=existing_org,
                acc_user=locked_user,
                crm_state=crm_state,
                now=now,
            )
            if not ok_mem:
                db.session.rollback()
                return ActivationHandoffResult(
                    ok=False, outcome="error", message=mem_err, status_code=mem_code
                )
            db.session.commit()
            invalidate_crm_user_cache(acc_user_id=locked_user.id, crm_user_id=crm_user.id)
            result = ActivationHandoffResult(
                ok=True,
                outcome="sso_authenticated",
                message=f"Linked CRM identity and signed in to '{existing_org.name}'.",
                status_code=200,
                organization=existing_org,
                user=locked_user,
                next_path=pending_payload.get("next_path"),
            )
        else:
            existing_org = (
                db.session.query(AccOrganization)
                .populate_existing()
                .with_for_update()
                .filter(AccOrganization.crm_organization_id == crm_org.id)
                .one_or_none()
            )
            if existing_org is not None:
                member = (
                    db.session.query(AccOrgMember)
                    .populate_existing()
                    .with_for_update()
                    .filter(
                        AccOrgMember.acc_organization_id == existing_org.id,
                        AccOrgMember.acc_user_id == locked_user.id,
                        AccOrgMember.status == AccMemberStatus.ACTIVE,
                    )
                    .one_or_none()
                )
                if member is None or normalize_role(member.role) not in ("owner", "admin"):
                    db.session.rollback()
                    return ActivationHandoffResult(
                        ok=False,
                        outcome="error",
                        message="This CRM organization is already linked to Accounts. Request an invitation instead.",
                        status_code=409,
                    )
                db.session.commit()
                result = ActivationHandoffResult(
                    ok=True,
                    outcome="pending_owner" if existing_org.status == AccOrganizationStatus.PENDING_OWNER else "reentered",
                    message=f"Linked CRM identity and opened '{existing_org.name}'.",
                    status_code=200,
                    organization=existing_org,
                    user=locked_user,
                )
            else:
                org, _member, _inv, _raw = _create_crm_linked_org_with_owner(
                    crm_org=crm_org,
                    actor_user=locked_user,
                    now=now,
                    owner_mode="self",
                )
                db.session.commit()
                reconcile_crm_org_members(org.id, actor_acc_user_id=locked_user.id)
                result = ActivationHandoffResult(
                    ok=True,
                    outcome="activated",
                    message=f"Linked CRM identity and activated '{org.name}'.",
                    status_code=200,
                    organization=org,
                    user=locked_user,
                )
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message="Could not complete identity link due to a concurrent update.",
            status_code=409,
        )

    record_audit_event(
        event_type="identity.crm_linked",
        summary=f"Linked CRM user #{crm_user.id} to Accounts user #{locked_user.id} via explicit {method} confirmation",
        acc_organization_id=result.organization.id if result.organization else None,
        actor_acc_user_id=locked_user.id,
        actor_crm_user_id=crm_user.id,
        entity_type="acc_user",
        entity_id=locked_user.id,
        meta={"confirm_method": method, "mode": mode},
        standalone=True,
    )
    return result


def _ensure_or_activate_crm_sso_member(
    *,
    acc_org: AccOrganization,
    acc_user: AccUser,
    crm_state: Optional[CRMOrgMemberStateDTO],
    now: datetime.datetime,
) -> tuple[bool, Optional[AccOrgMember], str, int]:
    """Ensure active `AccOrgMember` inside a locked `AccOrganization` for eligible SSO user."""
    if crm_state is None or not crm_state.is_eligible:
        return False, None, "Active CRM membership is required.", 403

    member = (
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
    if member is not None:
        if member.status == AccMemberStatus.ACTIVE:
            effective_role, decision = resolve_precedence_role(member.role, mapped_role)
            if decision == "upgraded":
                prev_role_val = member.role.value
                member.role = effective_role
                record_audit_event(
                    event_type="member.crm_sync_role_upgraded",
                    summary=(
                        f"Promoted member #{member.id} in '{acc_org.name}' from {prev_role_val} to "
                        f"{effective_role.value} during CRM SSO launch"
                    ),
                    acc_organization_id=acc_org.id,
                    actor_acc_user_id=acc_user.id,
                    actor_crm_user_id=crm_state.user_id,
                    entity_type="acc_org_member",
                    entity_id=member.id,
                    meta={
                        "previous_acc_role": prev_role_val,
                        "new_acc_role": effective_role.value,
                        "crm_role": crm_state.member_role,
                    },
                    standalone=False,
                )
            return True, member, "", 200
        ws = acc_org.workspace
        if (
            ws is not None
            and bool(ws.crm_sync_enabled)
            and _can_auto_reactivate_suspension(member.removal_reason)
        ):
            prev_role_val = member.role.value
            effective_role, decision = resolve_precedence_role(member.role, mapped_role)
            member.status = AccMemberStatus.ACTIVE
            member.removal_reason = None
            if decision == "upgraded":
                member.role = effective_role
            record_audit_event(
                event_type="member.crm_sync_reactivated",
                summary=f"Reactivated member #{member.id} during CRM SSO launch for '{acc_org.name}'",
                acc_organization_id=acc_org.id,
                actor_acc_user_id=acc_user.id,
                actor_crm_user_id=crm_state.user_id,
                entity_type="acc_org_member",
                entity_id=member.id,
                meta={
                    "previous_acc_role": prev_role_val,
                    "effective_role": member.role.value,
                    "role_decision": decision,
                },
                standalone=False,
            )
            return True, member, "", 200
        return False, None, "Your Accounts membership in this organization is suspended.", 403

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
        return (
            False,
            None,
            "Your Accounts membership in this organization was removed by an administrator.",
            403,
        )

    ws = acc_org.workspace
    if ws is None or not bool(ws.crm_sync_enabled):
        return (
            False,
            None,
            "Automatic employee synchronization is disabled for this workspace. Ask an Accounts administrator for an invitation.",
            403,
        )

    mapped_role = map_crm_role_to_acc_role(crm_state.member_role)
    new_member = AccOrgMember(
        acc_organization_id=int(acc_org.id),
        acc_user_id=int(acc_user.id),
        role=mapped_role,
        status=AccMemberStatus.ACTIVE,
        active_slot_sentinel=1,
        joined_at=now,
    )
    db.session.add(new_member)
    db.session.flush()
    record_audit_event(
        event_type="member.crm_sync_provisioned",
        summary=(
            f"Provisioned member #{new_member.id} ({mapped_role.value}) in '{acc_org.name}' "
            f"during CRM SSO launch for CRM user #{crm_state.user_id}"
        ),
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=crm_state.user_id,
        entity_type="acc_org_member",
        entity_id=new_member.id,
        meta={"initial_acc_role": mapped_role.value, "crm_role": crm_state.member_role},
        standalone=False,
    )
    return True, new_member, "", 200


def process_sso_launch_handoff(*, raw_token: str) -> ActivationHandoffResult:
    """Verify signed CRM SSO handoff, validate live CRM/Accounts eligibility, & provision safely."""
    verified = verify_and_consume_handoff(
        raw_token,
        expected_handoff_type=AccHandoffType.SSO_LAUNCH.value,
    )
    if not verified.ok or verified.claims is None:
        record_audit_event(
            event_type="auth.crm_sso_rejected",
            summary=f"Rejected CRM SSO handoff ({verified.reason})",
            meta={"reason": verified.reason, "handoff_type": AccHandoffType.SSO_LAUNCH.value},
            standalone=True,
        )
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message=verified.message,
            status_code=verified.status_code,
        )

    claims = verified.claims
    crm_org, crm_state, crm_user, err_msg, err_code = _verify_live_crm_member_for_sso(
        crm_org_id=claims.crm_org_id,
        crm_user_id=claims.crm_user_id,
    )
    if err_msg or crm_org is None or crm_state is None or crm_user is None:
        record_audit_event(
            event_type="auth.crm_sso_denied",
            summary=f"Blocked CRM SSO launch due to CRM eligibility failure (crm_org={claims.crm_org_id})",
            actor_crm_user_id=claims.crm_user_id,
            meta={"crm_organization_id": claims.crm_org_id},
            standalone=True,
        )
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message=err_msg or "CRM SSO authorization failed.",
            status_code=err_code,
        )

    now = _utcnow()
    try:
        acc_org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .with_for_update()
            .filter(AccOrganization.crm_organization_id == int(crm_org.id))
            .one_or_none()
        )
        if acc_org is None or acc_org.origin != AccOrganizationOrigin.CRM_LINKED:
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False,
                outcome="error",
                message="GlassEntials Accounts has not been activated for this CRM organization yet. Ask an administrator to activate it.",
                status_code=403,
            )
        if acc_org.status == AccOrganizationStatus.PENDING_OWNER:
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False,
                outcome="error",
                message="This Accounts workspace is awaiting designated Owner acceptance.",
                status_code=403,
            )
        if acc_org.status != AccOrganizationStatus.ACTIVE:
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False,
                outcome="error",
                message="This Accounts workspace is suspended or archived.",
                status_code=403,
            )

        res = _resolve_crm_identity(crm_user, allow_auto_create=True, now=now)
        if res.status == "conflict":
            db.session.rollback()
            record_audit_event(
                event_type="activation.identity_conflict",
                summary=f"CRM SSO identity conflict for CRM user {crm_user.id}",
                acc_organization_id=acc_org.id,
                actor_crm_user_id=crm_user.id,
                meta={"crm_organization_id": crm_org.id},
                standalone=True,
            )
            return ActivationHandoffResult(
                ok=False, outcome="error", message=res.message, status_code=409
            )
        if res.status in ("inactive", "unverified"):
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False, outcome="error", message=res.message, status_code=403
            )
        if res.status == "link_confirmation_required" and res.acc_user is not None:
            pending_payload = {
                "mode": "sso_launch",
                "acc_user_id": int(res.acc_user.id),
                "crm_org_id": int(crm_org.id),
                "crm_user_id": int(crm_user.id),
                "next_path": claims.next_path,
                "exp": int(now.timestamp()) + 600,
            }
            db.session.rollback()
            return ActivationHandoffResult(
                ok=True,
                outcome="link_confirmation_required",
                message=res.message,
                status_code=200,
                user=res.acc_user,
                organization=acc_org,
                pending_link_payload=pending_payload,
            )

        acc_user = res.acc_user
        if acc_user is None:
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False, outcome="error", message="Could not resolve Accounts identity.", status_code=403
            )

        ok_mem, member_row, mem_err, mem_code = _ensure_or_activate_crm_sso_member(
            acc_org=acc_org,
            acc_user=acc_user,
            crm_state=crm_state,
            now=now,
        )
        if not ok_mem or member_row is None:
            db.session.rollback()
            record_audit_event(
                event_type="auth.crm_sso_denied",
                summary=f"Blocked CRM SSO for CRM user #{crm_user.id} on '{acc_org.name}'",
                acc_organization_id=acc_org.id,
                actor_acc_user_id=acc_user.id,
                actor_crm_user_id=crm_user.id,
                meta={"reason": mem_err},
                standalone=True,
            )
            return ActivationHandoffResult(
                ok=False, outcome="error", message=mem_err, status_code=mem_code
            )

        acc_user.last_login_at = now
        member_role_val = member_row.role.value
        db.session.commit()
        invalidate_crm_user_cache(acc_user_id=acc_user.id, crm_user_id=crm_user.id)
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message="Could not complete Accounts SSO due to a concurrent update. Please try again.",
            status_code=409,
        )

    record_audit_event(
        event_type="auth.crm_sso_success",
        summary=f"CRM user #{crm_user.id} launched Accounts SSO into '{acc_org.name}'",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=crm_user.id,
        entity_type="acc_org_member",
        entity_id=member_row.id,
        meta={"role": member_role_val, "created_acc_user": res.created_user},
        standalone=True,
    )
    return ActivationHandoffResult(
        ok=True,
        outcome="sso_authenticated",
        message=f"Signed in to '{acc_org.name}'.",
        status_code=200,
        organization=acc_org,
        user=acc_user,
        next_path=claims.next_path,
    )


# ==============================================================================
# Path B: Staff Request Submission, Cancel, & CRM Admin Signed Approval Handoff
# ==============================================================================

_ALLOWED_PATH_B_ROLES = frozenset(r.value for r in AccRequestedRole)
_ANTI_ENUMERATION_MSG = (
    "Organization unavailable for activation request. Verify the exact organization code or ask an Owner for an invitation."
)


@dataclass
class PathBRequestResult:
    ok: bool
    message: str
    status_code: int = 200
    request_row: Optional[AccActivationRequest] = None


def submit_activation_request(
    *,
    requester: AccUser,
    unique_code: str,
    requested_role: str = "accountant",
    note: Optional[str] = None,
) -> PathBRequestResult:
    """Submit a Path B activation request using exact CRM `unique_code` with anti-enumeration."""
    if not isinstance(requester, AccUser) or not bool(requester.is_active) or requester.email_verified_at is None:
        return PathBRequestResult(
            ok=False,
            message="A verified, active Accounts profile is required to submit activation requests.",
            status_code=403,
        )

    code = str(unique_code or "").strip().upper()
    if not code or len(code) > 10 or not code.isalnum():
        return PathBRequestResult(ok=False, message="Enter a valid organization code.", status_code=400)

    role_norm = str(requested_role or "accountant").strip().lower()
    if role_norm == "owner":
        return PathBRequestResult(
            ok=False,
            message="Requesters cannot self-request the Owner role; Owner designation is controlled by the CRM Admin.",
            status_code=400,
        )
    if role_norm not in _ALLOWED_PATH_B_ROLES:
        return PathBRequestResult(ok=False, message="Invalid requested workspace role.", status_code=400)

    clean_note = str(note or "").strip()[:500] or None

    crm_org = CRMReaderRepository.get_organization_by_exact_code(code)
    if crm_org is None or not crm_org.has_crm_access:
        record_audit_event(
            event_type="activation.path_b.lookup_missed",
            summary=f"Path B lookup rejected for user #{requester.id}",
            actor_acc_user_id=requester.id,
            meta={"code_provided": True},
            standalone=True,
        )
        return PathBRequestResult(ok=False, message=_ANTI_ENUMERATION_MSG, status_code=400)

    existing_linked = (
        db.session.query(AccOrganization.id)
        .filter(AccOrganization.crm_organization_id == int(crm_org.id))
        .first()
    )
    if existing_linked is not None:
        record_audit_event(
            event_type="activation.path_b.already_linked_blocked",
            summary=f"Path B request rejected because CRM org #{crm_org.id} is already linked",
            actor_acc_user_id=requester.id,
            meta={"crm_organization_id": crm_org.id},
            standalone=True,
        )
        return PathBRequestResult(ok=False, message=_ANTI_ENUMERATION_MSG, status_code=400)

    now = _utcnow()
    try:
        existing_pending = (
            db.session.query(AccActivationRequest)
            .populate_existing()
            .with_for_update()
            .filter(
                AccActivationRequest.crm_organization_id == int(crm_org.id),
                AccActivationRequest.requester_acc_user_id == int(requester.id),
                AccActivationRequest.status == AccActivationRequestStatus.PENDING,
            )
            .one_or_none()
        )
        if existing_pending is not None:
            if existing_pending.expires_at > now:
                db.session.rollback()
                return PathBRequestResult(
                    ok=False,
                    message="You already have a pending activation request for this organization.",
                    status_code=409,
                )
            existing_pending.status = AccActivationRequestStatus.EXPIRED
            db.session.flush()

        ttl_hours = _activation_request_ttl_hours()
        req_row = AccActivationRequest(
            crm_organization_id=int(crm_org.id),
            requester_acc_user_id=int(requester.id),
            requested_role=AccRequestedRole(role_norm),
            requester_note=clean_note,
            status=AccActivationRequestStatus.PENDING,
            pending_req_sentinel=1,
            expires_at=now + datetime.timedelta(hours=ttl_hours),
            created_at=now,
            updated_at=now,
        )
        db.session.add(req_row)
        db.session.commit()
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return PathBRequestResult(
            ok=False,
            message="You already have a pending activation request for this organization.",
            status_code=409,
        )

    admin_contacts = CRMReaderRepository.list_active_org_admin_contacts(crm_org.id)
    crm_review_url = f"{_crm_public_base_url()}/org/settings#accounts-integration-card"
    for contact in admin_contacts:
        send_activation_notice_email(
            to_email=contact.email,
            recipient_name=contact.username,
            subject=f"New GlassEntials Accounts activation request for {crm_org.name}",
            headline="Accounts Workspace Activation Request",
            message_text=(
                f"{requester.full_name} ({requester.email}) requested activation of '{crm_org.name}' "
                f"in GlassEntials Accounts with requested role '{role_norm.replace('_', ' ').title()}'. "
                "Review and approve or reject this request in CRM Organization Settings."
            ),
            action_url=crm_review_url,
            action_label="Review in CRM Settings",
        )

    record_audit_event(
        event_type="activation.path_b.requested",
        summary=(
            f"User #{requester.id} submitted Path B request #{req_row.id} "
            f"for CRM org #{crm_org.id} ({role_norm})"
        ),
        actor_acc_user_id=requester.id,
        entity_type="acc_activation_request",
        entity_id=req_row.id,
        meta={"crm_organization_id": crm_org.id, "requested_role": role_norm},
        standalone=True,
    )
    return PathBRequestResult(
        ok=True,
        message="Activation request submitted. Your CRM Organization Owner/Admin has been notified to review it.",
        status_code=201,
        request_row=req_row,
    )


def list_user_activation_requests(acc_user_id: int) -> list[dict]:
    """List a user's Path B activation requests enriched with read-only CRM org names."""
    rows = (
        db.session.query(AccActivationRequest)
        .filter(AccActivationRequest.requester_acc_user_id == int(acc_user_id))
        .order_by(AccActivationRequest.created_at.desc(), AccActivationRequest.id.desc())
        .all()
    )
    now = _utcnow()
    items: list[dict] = []
    for row in rows:
        crm_org = CRMReaderRepository.get_organization_by_id(row.crm_organization_id)
        effective_status = row.status.value
        if effective_status == "pending" and row.expires_at <= now:
            effective_status = "expired"
        items.append(
            {
                "id": int(row.id),
                "crm_org_name": crm_org.name if crm_org else f"Organization #{row.crm_organization_id}",
                "requested_role": row.requested_role.value,
                "status": effective_status,
                "requester_note": row.requester_note,
                "review_note": row.review_note,
                "designated_owner_email": row.designated_owner_email,
                "expires_at": row.expires_at,
                "created_at": row.created_at,
                "reviewed_at": row.reviewed_at,
                "fulfilled_at": row.fulfilled_at,
            }
        )
    return items


def cancel_activation_request(*, requester: AccUser, req_id: int) -> tuple[bool, str, int]:
    """Allow requester to cancel their own pending Path B activation request."""
    try:
        row = (
            db.session.query(AccActivationRequest)
            .populate_existing()
            .with_for_update()
            .filter(
                AccActivationRequest.id == int(req_id),
                AccActivationRequest.requester_acc_user_id == int(requester.id),
            )
            .one_or_none()
        )
        if row is None:
            db.session.rollback()
            return False, "Activation request not found.", 404
        if row.status != AccActivationRequestStatus.PENDING:
            db.session.rollback()
            return False, "Only pending activation requests can be cancelled.", 409

        now = _utcnow()
        row.status = AccActivationRequestStatus.CANCELLED
        row.updated_at = now
        db.session.commit()
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return False, "Could not cancel request due to a concurrent update.", 409

    record_audit_event(
        event_type="activation.path_b.cancelled",
        summary=f"User #{requester.id} cancelled Path B activation request #{req_id}",
        actor_acc_user_id=requester.id,
        entity_type="acc_activation_request",
        entity_id=req_id,
        standalone=True,
    )
    return True, "Activation request cancelled.", 200


def process_path_b_approval_handoff(*, raw_token: str) -> ActivationHandoffResult:
    """Verify signed Path B CRM Admin approval handoff and activate/invite atomically."""
    verified = verify_and_consume_handoff(
        raw_token,
        expected_handoff_type=AccHandoffType.PATH_B_APPROVE.value,
    )
    if not verified.ok or verified.claims is None:
        record_audit_event(
            event_type="activation.handoff_rejected",
            summary=f"Rejected Path B approval handoff ({verified.reason})",
            meta={"reason": verified.reason, "handoff_type": "path_b_approve"},
            standalone=True,
        )
        return ActivationHandoffResult(
            ok=False, outcome="error", message=verified.message, status_code=verified.status_code
        )

    claims = verified.claims
    crm_org, crm_user, err_msg, err_code = _verify_live_crm_admin(
        crm_org_id=claims.crm_org_id,
        crm_user_id=claims.crm_user_id,
    )
    if err_msg or crm_org is None or crm_user is None:
        record_audit_event(
            event_type="activation.crm_auth_denied",
            summary=f"Blocked Path B approval due to live CRM authorization failure (crm_org={claims.crm_org_id})",
            actor_crm_user_id=claims.crm_user_id,
            meta={"crm_organization_id": claims.crm_org_id, "req_id": claims.req_id},
            standalone=True,
        )
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message=err_msg or "CRM authorization failed.",
            status_code=err_code,
        )

    now = _utcnow()
    owner_mode = claims.owner_mode or "self"
    owner_email = claims.owner_email
    try:
        res = _resolve_crm_identity(crm_user, allow_auto_create=True, now=now)
        if res.status == "conflict":
            db.session.rollback()
            record_audit_event(
                event_type="activation.identity_conflict",
                summary=f"Path B approval identity conflict for CRM user {crm_user.id}",
                actor_crm_user_id=crm_user.id,
                meta={"crm_organization_id": crm_org.id, "req_id": claims.req_id},
                standalone=True,
            )
            return ActivationHandoffResult(
                ok=False, outcome="error", message=res.message, status_code=409
            )
        if res.status in ("inactive", "unverified"):
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False, outcome="error", message=res.message, status_code=403
            )
        if res.status == "link_confirmation_required" and res.acc_user is not None:
            pending_payload = {
                "mode": "path_b_approve",
                "acc_user_id": int(res.acc_user.id),
                "crm_org_id": int(crm_org.id),
                "crm_user_id": int(crm_user.id),
                "req_id": int(claims.req_id or 0),
                "owner_mode": owner_mode,
                "owner_email": owner_email,
                "exp": int(now.timestamp()) + 600,
            }
            db.session.rollback()
            return ActivationHandoffResult(
                ok=True,
                outcome="link_confirmation_required",
                message=res.message,
                status_code=200,
                user=res.acc_user,
                pending_link_payload=pending_payload,
            )

        admin_user = res.acc_user
        if admin_user is None:
            db.session.rollback()
            return ActivationHandoffResult(
                ok=False, outcome="error", message="Could not resolve approving Accounts identity.", status_code=403
            )

        return _complete_path_b_with_verified_admin(
            req_id=int(claims.req_id or 0),
            crm_org=crm_org,
            crm_user=crm_user,
            admin_user=admin_user,
            owner_mode=owner_mode,
            owner_email=owner_email,
            now=now,
        )
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return ActivationHandoffResult(
            ok=False,
            outcome="error",
            message="Could not approve activation request due to a concurrent update.",
            status_code=409,
        )


# ==============================================================================
# CRM Identity Linking/Unlinking (OQ-PO-008) & CRM Suspension Policy (OQ-PO-002)
# ==============================================================================


def unlink_own_crm_identity(
    *,
    user: AccUser,
    confirm_method: str,
    password: Optional[str] = None,
    otp_code: Optional[str] = None,
) -> tuple[bool, str, int]:
    """Allow verified `AccUser` to unlink `crm_user_id` after explicit re-authentication."""
    if not isinstance(user, AccUser) or not bool(user.is_active) or user.email_verified_at is None:
        return False, "Verified active account required.", 403

    method = str(confirm_method or "").strip().lower()
    if method == "password":
        if not user.password_hash:
            return False, "Set an Accounts password or confirm via Email OTP instead.", 400
        ok_pw, _ = verify_password(user.password_hash, password or "")
        if not ok_pw:
            return False, "Current password is incorrect.", 403
    elif method == "otp":
        ok_otp, _reason = verify_email_otp(user, AccOtpPurpose.EMAIL_VERIFY, otp_code or "", auto_commit=False)
        if not ok_otp:
            return False, "Invalid or expired verification code.", 403
    else:
        return False, "Verification method required.", 400

    try:
        locked_user = (
            db.session.query(AccUser)
            .populate_existing()
            .with_for_update()
            .filter(AccUser.id == int(user.id))
            .one_or_none()
        )
        if locked_user is None or locked_user.crm_user_id is None:
            db.session.rollback()
            return False, "No CRM identity is currently linked to this Accounts profile.", 400

        prev_crm_user_id = int(locked_user.crm_user_id)
        locked_user.crm_user_id = None
        locked_user.updated_at = _utcnow()
        db.session.commit()
        invalidate_crm_user_cache(acc_user_id=locked_user.id, crm_user_id=prev_crm_user_id)
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return False, "Could not unlink CRM identity due to a concurrent update.", 409

    # Notify active Owners of any CRM-linked orgs the user belongs to (preserving all memberships)
    crm_org_ids = [
        int(row[0])
        for row in (
            db.session.query(AccOrgMember.acc_organization_id)
            .join(AccOrganization, AccOrgMember.acc_organization_id == AccOrganization.id)
            .filter(
                AccOrgMember.acc_user_id == locked_user.id,
                AccOrgMember.status == AccMemberStatus.ACTIVE,
                AccOrganization.origin == AccOrganizationOrigin.CRM_LINKED,
            )
            .all()
        )
    ]
    if crm_org_ids:
        owners = (
            db.session.query(AccUser)
            .join(AccOrgMember, AccOrgMember.acc_user_id == AccUser.id)
            .filter(
                AccOrgMember.acc_organization_id.in_(crm_org_ids),
                AccOrgMember.role == AccOrgRole.OWNER,
                AccOrgMember.status == AccMemberStatus.ACTIVE,
                AccUser.id != locked_user.id,
            )
            .all()
        )
        for owner_u in owners:
            send_security_notice_email(
                to_email=owner_u.email,
                full_name=owner_u.full_name,
                headline="Member unlinked CRM identity",
                message_text=(
                    f"{locked_user.full_name} ({locked_user.email}) unlinked their CRM user identity "
                    f"in Accounts. Their Accounts workspace memberships remain active unless modified by an Administrator."
                ),
            )

    record_audit_event(
        event_type="identity.crm_unlinked",
        summary=f"Accounts user #{locked_user.id} unlinked CRM user #{prev_crm_user_id}",
        actor_acc_user_id=locked_user.id,
        actor_crm_user_id=prev_crm_user_id,
        entity_type="acc_user",
        entity_id=locked_user.id,
        meta={"previous_crm_user_id": prev_crm_user_id, "confirm_method": method},
        standalone=True,
    )
    return True, "CRM identity unlinked. Your Accounts profile and standalone access remain intact.", 200


def admin_unlink_member_crm_identity(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
    target_member_id: int,
    reason: Optional[str] = None,
) -> tuple[bool, str, int]:
    """Authorized org-scoped Owner/Admin unlink of a member's `crm_user_id` (`OQ-PO-008`)."""
    actor_role = normalize_role(actor_member.role)
    if org.origin != AccOrganizationOrigin.CRM_LINKED or org.crm_organization_id is None:
        return False, "Administrative CRM unlinking is only applicable within CRM-linked organizations.", 400

    org_id = int(org.id)
    actor_user_id = int(actor_member.acc_user_id)
    clean_reason = str(reason or "admin_crm_unlink").strip()[:120] or "admin_crm_unlink"
    try:
        target = (
            db.session.query(AccOrgMember)
            .populate_existing()
            .with_for_update()
            .filter(
                AccOrgMember.id == int(target_member_id),
                AccOrgMember.acc_organization_id == org.id,
                AccOrgMember.status != AccMemberStatus.REMOVED,
            )
            .one_or_none()
        )
        if target is None:
            db.session.rollback()
            return False, "Member not found in this organization.", 404

        is_self = int(target.acc_user_id) == int(actor_member.acc_user_id)
        if is_self:
            db.session.rollback()
            return False, "Use your Account Security page with re-authentication to unlink your own CRM identity.", 400

        target_role = normalize_role(target.role)
        if not can_manage_member_target(actor_role, target_current_role=target_role, is_self=False):
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=org_id,
                actor_acc_user_id=actor_user_id,
                role=actor_role,
                required_permissions=("members.change_role",),
                missing_permissions=("members.change_role:owner",),
                reason="admin_cannot_unlink_owner_crm_identity",
                standalone=True,
            )
            return False, "You do not have permission to unlink this member's CRM identity.", 403

        target_user = (
            db.session.query(AccUser)
            .populate_existing()
            .with_for_update()
            .filter(AccUser.id == int(target.acc_user_id))
            .one_or_none()
        )
        if target_user is None or target_user.crm_user_id is None:
            db.session.rollback()
            return False, "This member does not currently have a linked CRM identity.", 400

        prev_crm_user_id = int(target_user.crm_user_id)
        target_user.crm_user_id = None
        target_user.updated_at = _utcnow()
        db.session.commit()
        invalidate_crm_user_cache(acc_user_id=target_user.id, crm_user_id=prev_crm_user_id)
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return False, "Could not unlink CRM identity due to a concurrent update.", 409

    send_security_notice_email(
        to_email=target_user.email,
        full_name=target_user.full_name,
        headline=f"CRM identity unlinked by {org.name} administrator",
        message_text=(
            f"An administrator of '{org.name}' unlinked CRM user #{prev_crm_user_id} from your "
            "GlassEntials Accounts profile. Your Accounts credentials and standalone access remain unaffected."
        ),
    )
    record_audit_event(
        event_type="identity.crm_admin_unlinked",
        summary=(
            f"Admin #{actor_member.acc_user_id} unlinked CRM user #{prev_crm_user_id} "
            f"from member #{target_user.id} in '{org.name}'"
        ),
        acc_organization_id=org.id,
        actor_acc_user_id=actor_member.acc_user_id,
        actor_crm_user_id=prev_crm_user_id,
        entity_type="acc_user",
        entity_id=target_user.id,
        meta={
            "target_acc_user_id": target_user.id,
            "previous_crm_user_id": prev_crm_user_id,
            "reason": clean_reason,
        },
        standalone=True,
    )
    return True, f"Unlinked CRM identity for {target_user.full_name}.", 200


def _crm_candidate_identifiers(cand: CRMOrgUserCandidateDTO) -> tuple[set[str], set[str]]:
    emails: set[str] = set()
    for raw_email in (cand.email, cand.employee_email):
        norm = normalize_email(raw_email)
        if norm:
            emails.add(norm)
    phones: set[str] = set()
    for raw_phone in (cand.phone_number, cand.employee_phone_number):
        norm_p, err = normalize_phone_e164(raw_phone)
        if norm_p and not err:
            phones.add(norm_p)
    return emails, phones


def _dedupe_candidates(items: list[CRMOrgUserCandidateDTO]) -> list[CRMOrgUserCandidateDTO]:
    seen: set[int] = set()
    out: list[CRMOrgUserCandidateDTO] = []
    for item in items:
        uid = int(item.user_id)
        if uid not in seen:
            seen.add(uid)
            out.append(item)
    return out


def list_crm_link_context_for_org(org: AccOrganization) -> dict:
    """Return read-only CRM user lookup maps & diagnostics for Team & Access Control."""
    empty = {
        "candidates_by_email": {},
        "candidates_by_phone": {},
        "linked_by_crm_id": {},
        "already_linked_by_email": {},
        "already_linked_by_phone": {},
        "inactive_by_email": {},
        "inactive_by_phone": {},
        "unlinked_candidates": [],
        "inactive_candidates": [],
        "lookup_error": False,
    }
    if org.origin != AccOrganizationOrigin.CRM_LINKED or org.crm_organization_id is None:
        return empty
    try:
        crm_candidates = CRMReaderRepository.list_org_user_candidates(org.crm_organization_id)
    except Exception:
        if has_app_context():
            current_app.logger.warning(
                "CRM user lookup failed for AccOrganization #%s (crm_org_id=%s)",
                org.id,
                org.crm_organization_id,
                exc_info=True,
            )
        empty["lookup_error"] = True
        return empty

    linked_rows = (
        db.session.query(AccUser.crm_user_id, AccUser.email)
        .filter(AccUser.crm_user_id.isnot(None))
        .all()
    )
    linked_acc_email_by_crm_id = {
        int(row[0]): str(row[1] or "")
        for row in linked_rows
        if row[0] is not None
    }

    candidates_by_email: dict[str, list[CRMOrgUserCandidateDTO]] = {}
    candidates_by_phone: dict[str, list[CRMOrgUserCandidateDTO]] = {}
    linked_by_crm_id: dict[int, CRMOrgUserCandidateDTO] = {}
    already_linked_by_email: dict[str, tuple[CRMOrgUserCandidateDTO, str]] = {}
    already_linked_by_phone: dict[str, tuple[CRMOrgUserCandidateDTO, str]] = {}
    inactive_by_email: dict[str, CRMOrgUserCandidateDTO] = {}
    inactive_by_phone: dict[str, CRMOrgUserCandidateDTO] = {}
    unlinked_candidates: list[CRMOrgUserCandidateDTO] = []
    inactive_candidates: list[CRMOrgUserCandidateDTO] = []

    for st in crm_candidates:
        crm_uid = int(st.user_id)
        emails, phones = _crm_candidate_identifiers(st)
        if crm_uid in linked_acc_email_by_crm_id:
            linked_by_crm_id[crm_uid] = st
            other_email = linked_acc_email_by_crm_id[crm_uid]
            for e in emails:
                already_linked_by_email.setdefault(e, (st, other_email))
            for p in phones:
                already_linked_by_phone.setdefault(p, (st, other_email))
            continue

        if not st.is_eligible:
            inactive_candidates.append(st)
            for e in emails:
                inactive_by_email.setdefault(e, st)
            for p in phones:
                inactive_by_phone.setdefault(p, st)
            continue

        unlinked_candidates.append(st)
        for e in emails:
            candidates_by_email.setdefault(e, []).append(st)
        for p in phones:
            candidates_by_phone.setdefault(p, []).append(st)

    return {
        "candidates_by_email": {k: _dedupe_candidates(v) for k, v in candidates_by_email.items()},
        "candidates_by_phone": {k: _dedupe_candidates(v) for k, v in candidates_by_phone.items()},
        "linked_by_crm_id": linked_by_crm_id,
        "already_linked_by_email": already_linked_by_email,
        "already_linked_by_phone": already_linked_by_phone,
        "inactive_by_email": inactive_by_email,
        "inactive_by_phone": inactive_by_phone,
        "unlinked_candidates": unlinked_candidates,
        "inactive_candidates": inactive_candidates,
        "lookup_error": False,
    }


def admin_link_member_crm_identity(
    *,
    org: AccOrganization,
    actor_member: AccOrgMember,
    target_member_id: int,
    crm_user_id: int | str | None,
    reason: Optional[str] = None,
) -> tuple[bool, str, int]:
    """Authorized org-scoped Owner/Admin link of a verified CRM org user to an existing Accounts member."""
    actor_role = normalize_role(actor_member.role)
    if org.origin != AccOrganizationOrigin.CRM_LINKED or org.crm_organization_id is None:
        return False, "Administrative CRM linking is only applicable within CRM-linked organizations.", 400

    org_id = int(org.id)
    org_name = str(org.name)
    crm_org_id = int(org.crm_organization_id)
    actor_user_id = int(actor_member.acc_user_id)

    try:
        parsed_crm_user_id = int(crm_user_id or 0)
    except (TypeError, ValueError):
        parsed_crm_user_id = 0
    if parsed_crm_user_id <= 0:
        return False, "Please select a valid CRM user to link.", 400

    clean_reason = str(reason or "admin_crm_link").strip()[:120] or "admin_crm_link"
    conflict_target_user_id: Optional[int] = None
    try:
        target = (
            db.session.query(AccOrgMember)
            .populate_existing()
            .with_for_update()
            .filter(
                AccOrgMember.id == int(target_member_id),
                AccOrgMember.acc_organization_id == org_id,
                AccOrgMember.status != AccMemberStatus.REMOVED,
            )
            .one_or_none()
        )
        if target is None:
            db.session.rollback()
            return False, "Member not found in this organization.", 404

        is_self = int(target.acc_user_id) == actor_user_id
        if is_self:
            db.session.rollback()
            return False, "Use CRM SSO or Account Security to link your own CRM identity.", 400

        target_role = normalize_role(target.role)
        if not can_manage_member_target(actor_role, target_current_role=target_role, is_self=False):
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=org_id,
                actor_acc_user_id=actor_user_id,
                role=actor_role,
                required_permissions=("members.change_role",),
                missing_permissions=("members.change_role:owner",),
                reason="admin_cannot_link_owner_crm_identity",
                standalone=True,
            )
            return False, "You do not have permission to link this member's CRM identity.", 403

        target_user = (
            db.session.query(AccUser)
            .populate_existing()
            .with_for_update()
            .filter(AccUser.id == int(target.acc_user_id))
            .one_or_none()
        )
        if target_user is None:
            db.session.rollback()
            return False, "Member user profile not found.", 404
        if not bool(target_user.is_active):
            db.session.rollback()
            return False, "Cannot link a CRM identity to an inactive Accounts user.", 409
        if target_user.email_verified_at is None:
            db.session.rollback()
            return False, "Member must verify their Accounts email before CRM linking.", 409
        if target_user.crm_user_id is not None:
            db.session.rollback()
            return False, "This member already has a linked CRM identity.", 409

        other_linked = (
            db.session.query(AccUser.id)
            .filter(AccUser.crm_user_id == parsed_crm_user_id, AccUser.id != target_user.id)
            .first()
        )
        if other_linked is not None:
            db.session.rollback()
            return False, "This CRM identity is already linked to another Accounts profile.", 409

        crm_state = CRMReaderRepository.get_org_user_candidate(crm_org_id, parsed_crm_user_id)
        if crm_state is None or not crm_state.is_eligible:
            db.session.rollback()
            return False, "Selected CRM user is not an active member of the linked CRM organization.", 400

        crm_emails, crm_phones = _crm_candidate_identifiers(crm_state)
        target_email = normalize_email(target_user.email)
        target_phone, _ = normalize_phone_e164(target_user.phone_e164)
        email_matches = bool(target_email and target_email in crm_emails)
        phone_matches = bool(target_phone and target_phone in crm_phones)
        if not email_matches and not phone_matches:
            conflict_target_user_id = int(target_user.id)
            db.session.rollback()
        else:
            target_user_id = int(target_user.id)
            target_user_email = str(target_user.email)
            target_user_name = str(target_user.full_name)
            target_user.crm_user_id = int(crm_state.user_id)
            target_user.updated_at = _utcnow()
            db.session.commit()
            invalidate_crm_user_cache(acc_user_id=target_user_id, crm_user_id=int(crm_state.user_id))
    except (IntegrityError, OperationalError, DBAPIError) as exc:
        if not isinstance(exc, IntegrityError) and not is_concurrent_db_conflict(exc):
            raise
        db.session.rollback()
        return False, "Could not link CRM identity due to a concurrent update.", 409

    if conflict_target_user_id is not None:
        record_audit_event(
            event_type="identity.crm_link_conflict",
            summary=(
                f"Blocked admin CRM link for member #{conflict_target_user_id} with CRM user "
                f"#{parsed_crm_user_id}: email mismatch"
            ),
            acc_organization_id=org_id,
            actor_acc_user_id=actor_user_id,
            actor_crm_user_id=parsed_crm_user_id,
            entity_type="acc_user",
            entity_id=conflict_target_user_id,
            meta={"target_acc_user_id": conflict_target_user_id, "crm_user_id": parsed_crm_user_id, "reason": "email_mismatch"},
            standalone=True,
        )
        return False, "Selected CRM user email does not match this member's Accounts email.", 409

    send_security_notice_email(
        to_email=target_user_email,
        full_name=target_user_name,
        headline=f"CRM identity linked by {org_name} administrator",
        message_text=(
            f"An administrator of '{org_name}' linked your GlassEntials CRM user #{crm_state.user_id} "
            "to your GlassEntials Accounts profile."
        ),
    )
    record_audit_event(
        event_type="identity.crm_admin_linked",
        summary=(
            f"Admin #{actor_user_id} linked CRM user #{crm_state.user_id} "
            f"to member #{target_user_id} in '{org_name}'"
        ),
        acc_organization_id=org_id,
        actor_acc_user_id=actor_user_id,
        actor_crm_user_id=int(crm_state.user_id),
        entity_type="acc_user",
        entity_id=target_user_id,
        meta={
            "target_acc_user_id": target_user_id,
            "crm_user_id": int(crm_state.user_id),
            "reason": clean_reason,
        },
        standalone=True,
    )
    return True, f"Linked CRM identity for {target_user_name}.", 200


def evaluate_crm_user_deactivation(
    acc_user: AccUser,
    *,
    crm_user_override: Optional[CRMUserDTO] = None,
    crm_lookup_error: bool = False,
) -> dict:
    """Apply configurable OQ-PO-008 CRM user deactivation policy without deleting standalone access."""
    policy = get_crm_user_deactivation_policy()
    if acc_user.crm_user_id is None:
        return {"linked": False, "crm_inactive": False, "crm_lookup_failed": False, "policy": policy}

    if crm_lookup_error:
        crm_u = None
        lookup_failed = True
    elif crm_user_override is not None:
        crm_u = crm_user_override
        lookup_failed = False
    else:
        try:
            crm_u = CRMReaderRepository.get_user_by_id(acc_user.crm_user_id)
            lookup_failed = crm_u is None
        except Exception:
            crm_u = None
            lookup_failed = True

    if lookup_failed:
        invalidate_crm_user_cache(acc_user_id=acc_user.id, crm_user_id=acc_user.crm_user_id)
        return {
            "linked": True,
            "crm_user": None,
            "crm_inactive": False,
            "crm_lookup_failed": True,
            "policy": policy,
            "suspended_crm_org_ids": [],
            "preserved_sole_owner_org_ids": [],
        }

    if crm_u is not None and crm_u.is_active:
        return {
            "linked": True,
            "crm_user": crm_u,
            "crm_inactive": False,
            "crm_lookup_failed": False,
            "policy": policy,
            "suspended_crm_org_ids": [],
            "preserved_sole_owner_org_ids": [],
        }

    invalidate_crm_user_cache(acc_user_id=acc_user.id, crm_user_id=acc_user.crm_user_id)
    suspended_org_ids: list[int] = []
    preserved_owner_org_ids: list[int] = []
    if policy == "suspend_crm_memberships":
        # Policy explicitly enabled: suspend non-sole-owner CRM_LINKED memberships only;
        # NEVER touch standalone `accounts_only` memberships, `acc_user`, or the last active Owner.
        rows = (
            db.session.query(AccOrgMember, AccOrganization)
            .populate_existing()
            .with_for_update()
            .join(AccOrganization, AccOrgMember.acc_organization_id == AccOrganization.id)
            .filter(
                AccOrgMember.acc_user_id == acc_user.id,
                AccOrgMember.status == AccMemberStatus.ACTIVE,
                AccOrganization.origin == AccOrganizationOrigin.CRM_LINKED,
            )
            .all()
        )
        for mem, linked_org in rows:
            if mem.role == AccOrgRole.OWNER:
                active_owners = (
                    db.session.query(AccOrgMember.id)
                    .filter(
                        AccOrgMember.acc_organization_id == linked_org.id,
                        AccOrgMember.role == AccOrgRole.OWNER,
                        AccOrgMember.status == AccMemberStatus.ACTIVE,
                    )
                    .count()
                )
                if active_owners <= 1:
                    preserved_owner_org_ids.append(int(linked_org.id))
                    continue
            mem.status = AccMemberStatus.SUSPENDED
            suspended_org_ids.append(int(linked_org.id))
        if suspended_org_ids:
            db.session.commit()

    record_audit_event(
        event_type="identity.crm_user_deactivated_evaluated",
        summary=(
            f"Detected inactive CRM user #{acc_user.crm_user_id} for Accounts user #{acc_user.id} "
            f"(policy={policy}, suspended_crm_orgs={len(suspended_org_ids)})"
        ),
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="acc_user",
        entity_id=acc_user.id,
        meta={
            "policy": policy,
            "suspended_crm_org_ids": suspended_org_ids,
            "preserved_sole_owner_org_ids": preserved_owner_org_ids,
        },
        standalone=True,
    )
    return {
        "linked": True,
        "crm_user": crm_u,
        "crm_inactive": True,
        "crm_lookup_failed": False,
        "policy": policy,
        "suspended_crm_org_ids": suspended_org_ids,
        "preserved_sole_owner_org_ids": preserved_owner_org_ids,
    }


def enforce_crm_user_boundary(acc_user: AccUser) -> dict:
    """Revalidate linked CRM user status at the authenticated-request boundary.

    Uses a bounded active-only cache (`ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS`) so active users
    do not hit the CRM database on every request, while inactive users and lookup failures
    are never cached and always evaluated live.
    """
    policy = get_crm_user_deactivation_policy()
    if acc_user.crm_user_id is None:
        return {"linked": False, "crm_inactive": False, "crm_lookup_failed": False, "policy": policy}

    ttl = get_crm_status_revalidate_seconds()
    key = (int(acc_user.id), int(acc_user.crm_user_id))
    now_mono = time.monotonic()
    if ttl > 0:
        with _CACHE_LOCK:
            cache = _get_crm_status_cache()
            exp_mono = cache.get(key)
            if exp_mono is not None and exp_mono > now_mono:
                return {
                    "linked": True,
                    "crm_inactive": False,
                    "crm_lookup_failed": False,
                    "policy": policy,
                    "cached": True,
                }
            if exp_mono is not None:
                cache.pop(key, None)

    try:
        crm_u = CRMReaderRepository.get_user_by_id(acc_user.crm_user_id)
        lookup_err = False
    except Exception:
        crm_u = None
        lookup_err = True

    if crm_u is not None and crm_u.is_active:
        if ttl > 0:
            with _CACHE_LOCK:
                cache = _get_crm_status_cache()
                if len(cache) >= 4096:
                    cache.clear()
                cache[key] = now_mono + float(ttl)
        return {
            "linked": True,
            "crm_user": crm_u,
            "crm_inactive": False,
            "crm_lookup_failed": False,
            "policy": policy,
            "cached": False,
        }

    return evaluate_crm_user_deactivation(
        acc_user,
        crm_user_override=crm_u,
        crm_lookup_error=lookup_err or crm_u is None,
    )


def set_crm_sync_enabled(
    acc_org: AccOrganization,
    *,
    actor: AccUser,
    enabled: bool,
) -> tuple[bool, str]:
    """Explicitly enable or disable CRM sync while preserving intent across CRM suspensions."""
    if acc_org.origin != AccOrganizationOrigin.CRM_LINKED or acc_org.crm_organization_id is None:
        return False, "CRM sync settings apply only to CRM-linked organizations."

    ws = (
        db.session.query(AccOrgWorkspace)
        .populate_existing()
        .with_for_update()
        .filter(AccOrgWorkspace.acc_organization_id == int(acc_org.id))
        .one_or_none()
    )
    if ws is None:
        return False, "Workspace settings not initialized."

    paused_by_crm = (ws.crm_sync_paused_reason or "").startswith("crm_org_")
    if paused_by_crm:
        if enabled:
            db.session.rollback()
            return False, "Cannot enable CRM sync while the linked CRM organization is suspended."
        ws.crm_sync_enabled = False
        ws.crm_sync_pre_suspend_enabled = False
        db.session.commit()
    else:
        ws.crm_sync_enabled = bool(enabled)
        ws.crm_sync_pre_suspend_enabled = None
        if enabled and ws.crm_sync_paused_reason == "manual_disabled":
            ws.crm_sync_paused_reason = None
        elif not enabled:
            ws.crm_sync_paused_reason = "manual_disabled"
        db.session.commit()

    record_audit_event(
        event_type="org.crm_sync_toggled",
        summary=f"Owner #{actor.id} set crm_sync_enabled={bool(enabled)} for '{acc_org.name}'",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=actor.id,
        entity_type="acc_org_workspace",
        entity_id=ws.id,
        meta={"crm_sync_enabled": bool(ws.crm_sync_enabled), "paused_by_crm": paused_by_crm},
        standalone=True,
    )
    return True, "CRM sync setting updated."


def sync_crm_org_lifecycle_state(
    acc_org: AccOrganization,
    *,
    actor_acc_user_id: Optional[int] = None,
) -> dict:
    """Enforce OQ-PO-002 CRM suspension/archival pause while preserving pre-suspend manual state."""
    policy = get_crm_org_suspension_policy()
    if acc_org.origin != AccOrganizationOrigin.CRM_LINKED or acc_org.crm_organization_id is None:
        ws = acc_org.workspace
        return {
            "is_crm_linked": False,
            "crm_paused": False,
            "crm_lookup_failed": False,
            "crm_status": None,
            "policy": policy,
            "crm_sync_enabled": bool(ws.crm_sync_enabled) if ws else False,
        }

    try:
        crm_org = CRMReaderRepository.get_organization_by_id(acc_org.crm_organization_id)
    except Exception:
        crm_org = None

    ws = (
        db.session.query(AccOrgWorkspace)
        .populate_existing()
        .with_for_update()
        .filter(AccOrgWorkspace.acc_organization_id == int(acc_org.id))
        .one_or_none()
    )
    if crm_org is None:
        db.session.rollback()
        return {
            "is_crm_linked": True,
            "crm_paused": True,
            "crm_lookup_failed": True,
            "crm_status": "unknown",
            "paused_reason": ws.crm_sync_paused_reason if ws else "crm_lookup_failed",
            "policy": policy,
            "crm_sync_enabled": bool(ws.crm_sync_enabled) if ws else False,
        }

    is_crm_inactive = not crm_org.has_crm_access  # suspended, archived, cancelled, pending
    if ws is None:
        db.session.rollback()
        return {
            "is_crm_linked": True,
            "crm_paused": is_crm_inactive,
            "crm_lookup_failed": False,
            "crm_status": crm_org.status,
            "paused_reason": f"crm_org_{crm_org.status}" if is_crm_inactive else None,
            "policy": policy,
            "crm_sync_enabled": False,
        }

    if is_crm_inactive:
        target_reason = f"crm_org_{crm_org.status}"
        already_crm_paused = (ws.crm_sync_paused_reason or "").startswith("crm_org_")
        changed = (not already_crm_paused) or bool(ws.crm_sync_enabled) or ws.crm_sync_paused_reason != target_reason
        if changed:
            if not already_crm_paused:
                ws.crm_sync_pre_suspend_enabled = bool(ws.crm_sync_enabled)
            elif ws.crm_sync_pre_suspend_enabled is None:
                # Defensive default for rows created before pre_suspend snapshot existed: never auto-enable unknown state
                ws.crm_sync_pre_suspend_enabled = False
            ws.crm_sync_enabled = False
            ws.crm_sync_paused_reason = target_reason
            pre_state = bool(ws.crm_sync_pre_suspend_enabled)
            db.session.commit()
            record_audit_event(
                event_type="org.crm_sync_paused",
                summary=f"Paused CRM sync for '{acc_org.name}' ({target_reason}); Accounts records preserved",
                acc_organization_id=acc_org.id,
                actor_acc_user_id=actor_acc_user_id,
                entity_type="acc_org_workspace",
                entity_id=ws.id,
                meta={
                    "crm_organization_id": crm_org.id,
                    "crm_status": crm_org.status,
                    "policy": policy,
                    "pre_suspend_enabled": pre_state,
                },
                standalone=True,
            )
        else:
            db.session.rollback()
        return {
            "is_crm_linked": True,
            "crm_paused": True,
            "crm_lookup_failed": False,
            "crm_status": crm_org.status,
            "paused_reason": ws.crm_sync_paused_reason,
            "policy": policy,
            "crm_sync_enabled": bool(ws.crm_sync_enabled),
        }

    if (ws.crm_sync_paused_reason or "").startswith("crm_org_"):
        restore_enabled = (
            bool(ws.crm_sync_pre_suspend_enabled)
            if ws.crm_sync_pre_suspend_enabled is not None
            else False
        )
        ws.crm_sync_pre_suspend_enabled = None
        if restore_enabled:
            ws.crm_sync_paused_reason = None
            ws.crm_sync_enabled = True
            db.session.commit()
            record_audit_event(
                event_type="org.crm_sync_resumed",
                summary=f"Resumed CRM sync for '{acc_org.name}' after CRM restoration ({crm_org.status})",
                acc_organization_id=acc_org.id,
                actor_acc_user_id=actor_acc_user_id,
                entity_type="acc_org_workspace",
                entity_id=ws.id,
                meta={"crm_organization_id": crm_org.id, "crm_status": crm_org.status},
                standalone=True,
            )
            reconcile_crm_org_members(acc_org.id, actor_acc_user_id=actor_acc_user_id)
        else:
            ws.crm_sync_paused_reason = "manual_disabled"
            ws.crm_sync_enabled = False
            db.session.commit()
            record_audit_event(
                event_type="org.crm_sync_restored_disabled",
                summary=(
                    f"Cleared CRM pause for '{acc_org.name}' after CRM restoration ({crm_org.status}); "
                    "preserved manually disabled sync state"
                ),
                acc_organization_id=acc_org.id,
                actor_acc_user_id=actor_acc_user_id,
                entity_type="acc_org_workspace",
                entity_id=ws.id,
                meta={"crm_organization_id": crm_org.id, "crm_status": crm_org.status},
                standalone=True,
            )
    else:
        db.session.rollback()

    return {
        "is_crm_linked": True,
        "crm_paused": False,
        "crm_lookup_failed": False,
        "crm_status": crm_org.status,
        "paused_reason": ws.crm_sync_paused_reason,
        "policy": policy,
        "crm_sync_enabled": bool(ws.crm_sync_enabled),
    }


def enforce_crm_org_suspension_policy(
    org: AccOrganization,
    member: AccOrgMember,
    crm_lifecycle: dict,
    *,
    perm_keys: tuple[str, ...] = (),
    http_method: str = "GET",
) -> Optional[tuple[str, str]]:
    """Enforce configured OQ-PO-002 policy at the authorization boundary.

    Returns `(reason, message)` when blocked, or `None` when allowed.
    """
    if org.origin != AccOrganizationOrigin.CRM_LINKED:
        return None
    if not crm_lifecycle.get("crm_paused"):
        return None

    policy = crm_lifecycle.get("policy") or get_crm_org_suspension_policy()
    role_name = normalize_role(member.role)

    if policy == "pause_sync_lock_non_owners":
        if role_name != "owner":
            return (
                "crm_org_suspended_locked_non_owner",
                "Workspace access is locked for non-owner members while the linked CRM organization is suspended.",
            )
        if perm_keys and "crm_sync.import" in perm_keys:
            return (
                "crm_sync_paused",
                "CRM synchronization imports are paused while the linked CRM organization is suspended.",
            )
        return None

    if policy == "pause_sync_allow_readonly":
        if not perm_keys:
            return None
        req_set = set(perm_keys)
        if "crm_sync.import" in req_set:
            return (
                "crm_org_readonly_paused",
                "Workspace is in read-only mode because the linked CRM organization is suspended.",
            )
        if req_set.issubset({"org.switch"}):
            return None
        if role_name == "owner" and req_set.issubset(OWNER_RECOVERY_PERMISSIONS):
            return None
        method_upper = str(http_method or "GET").strip().upper()
        if method_upper in ("GET", "HEAD", "OPTIONS") and req_set.issubset(
            READ_ONLY_PERMISSIONS | {"org.settings.manage"}
        ):
            return None
        return (
            "crm_org_readonly_paused",
            "Write operations are disabled because the linked CRM organization is suspended (read-only mode).",
        )

    raise ValueError(f"Unsupported ACCOUNTS_CRM_ORG_SUSPENSION_POLICY '{policy}'.")
