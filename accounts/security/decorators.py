"""Server-side authentication, tenant resolution, and RBAC decorators.

Governing specifications:
- `docs/accounts/RBAC_MATRIX.md` (Section 3 enforcement chain)
- `docs/accounts/SECURITY_MODEL.md` (Section 2 session & `token_version` isolation)

Never trusts client-supplied organization IDs, roles, or permissions from query
parameters, headers, forms, cookies, or JSON payloads, and never consults CRM
authentication state.
"""

from __future__ import annotations

from functools import wraps
from typing import Optional

from flask import current_app, flash, g, jsonify, redirect, request, session, url_for
from flask_login import current_user, logout_user

from accounts.security.audit import record_auth_security_event, record_rbac_denied
from accounts.security.permissions import check_member_permissions, normalize_role
from accounts.security.tokens import (
    SESSION_ACTIVE_ORG_ID_KEY,
    clear_accounts_session_state,
    validate_session_token_version,
)
from model import (
    AccMemberStatus,
    AccOrgMember,
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccUser,
    db,
)


def _error_response(code: str, message: str, status_code: int, **extra):
    payload = {"error": code, "message": message}
    payload.update(extra)
    return jsonify(payload), status_code


def _wants_html_login_redirect() -> bool:
    """Return True for interactive browser GET/HEAD navigation expecting HTML."""
    if request.method not in ("GET", "HEAD"):
        return False
    path_lower = (request.path or "").lower()
    if request.is_json or "/api/" in path_lower:
        return False
    if (request.headers.get("X-Requested-With") or "").lower() == "xmlhttprequest":
        return False
    accept = (request.headers.get("Accept") or "").lower()
    if "text/html" not in accept:
        return False
    return "acc_auth.login" in current_app.view_functions


def _unauthenticated_response(code: str, message: str, **extra):
    """Redirect browser HTML GET/HEAD requests to Sign In; return 401 JSON otherwise."""
    if _wants_html_login_redirect():
        next_target = (
            request.full_path.rstrip("?")
            if request.query_string
            else request.path
        )
        flash(
            "Your session expired. Please sign in again."
            if code == "session_invalid"
            else "Please sign in to continue.",
            "info",
        )
        return redirect(url_for("acc_auth.login", next=next_target))
    return _error_response(code, message, 401, **extra)


def _resolve_redirect_destination(endpoint_name: str, config_key: str, default_path: str) -> str:
    if endpoint_name in current_app.view_functions:
        return url_for(endpoint_name)
    configured = str(current_app.config.get(config_key) or "").strip()
    return configured or default_path


def _load_verified_active_acc_user() -> tuple[Optional[AccUser], Optional[tuple]]:
    """Verify Accounts login identity, active status, verified email, and `token_version`."""
    try:
        candidate = current_user._get_current_object()
    except Exception:
        candidate = None

    if not getattr(current_user, "is_authenticated", False) or not isinstance(candidate, AccUser):
        # Flask-Login downgrades inactive users to AnonymousUser before the view runs;
        # inspect persisted session `_user_id` strictly to emit `auth.inactive_user_blocked`
        # and wipe residual session keys cleanly.
        raw_uid = session.get("_user_id")
        if raw_uid is not None:
            try:
                uid_int = int(raw_uid)
            except (TypeError, ValueError):
                uid_int = None
            if uid_int is not None:
                deactivated = (
                    db.session.query(AccUser)
                    .populate_existing()
                    .filter(AccUser.id == uid_int)
                    .one_or_none()
                )
                if deactivated is not None and not bool(deactivated.is_active):
                    clear_accounts_session_state()
                    session.pop("_user_id", None)
                    logout_user()
                    db.session.rollback()
                    record_auth_security_event(
                        event_type="auth.inactive_user_blocked",
                        summary="Blocked request for deactivated Accounts user.",
                        actor_acc_user_id=uid_int,
                        meta={"reason": "user_inactive"},
                        standalone=True,
                    )
                    return None, _error_response("account_inactive", "Account is deactivated.", 403)
        return None, _unauthenticated_response("unauthenticated", "Authentication required.")

    fresh_user = (
        db.session.query(AccUser)
        .populate_existing()
        .filter(AccUser.id == candidate.id)
        .one_or_none()
    )
    if fresh_user is None:
        clear_accounts_session_state()
        logout_user()
        return None, _unauthenticated_response("unauthenticated", "Account no longer exists.")

    if not bool(fresh_user.is_active):
        user_id = fresh_user.id
        clear_accounts_session_state()
        logout_user()
        db.session.rollback()
        record_auth_security_event(
            event_type="auth.inactive_user_blocked",
            summary="Blocked request for deactivated Accounts user.",
            actor_acc_user_id=user_id,
            meta={"reason": "user_inactive"},
            standalone=True,
        )
        return None, _error_response("account_inactive", "Account is deactivated.", 403)

    if fresh_user.email_verified_at is None:
        user_id = fresh_user.id
        db.session.rollback()
        record_auth_security_event(
            event_type="auth.unverified_email_blocked",
            summary="Blocked request for unverified Accounts email.",
            actor_acc_user_id=user_id,
            meta={"reason": "email_unverified"},
            standalone=True,
        )
        return None, _error_response("email_unverified", "Verified email is required.", 403)

    ok_ver, ver_reason = validate_session_token_version(fresh_user)
    if not ok_ver:
        user_id = fresh_user.id
        user_tv = fresh_user.token_version
        clear_accounts_session_state()
        logout_user()
        db.session.rollback()
        record_auth_security_event(
            event_type="auth.session_rejected",
            summary=f"Rejected stale/invalid Accounts session ({ver_reason}).",
            actor_acc_user_id=user_id,
            meta={"reason": ver_reason, "token_version": user_tv},
            standalone=True,
        )
        return None, _unauthenticated_response(
            "session_invalid",
            "Session expired or revoked. Please sign in again.",
            reason=ver_reason,
        )

    return fresh_user, None


def _run_crm_user_boundary_check(acc_user: AccUser):
    """Enforce OQ-PO-008 CRM user deactivation policy at the authenticated-request boundary."""
    from accounts.activation.services import enforce_crm_user_boundary

    try:
        g.acc_crm_user_state = enforce_crm_user_boundary(acc_user)
    except ValueError as exc:
        db.session.rollback()
        record_auth_security_event(
            event_type="auth.crm_policy_invalid",
            summary=str(exc)[:240],
            actor_acc_user_id=acc_user.id,
            meta={"reason": "unsupported_crm_deactivation_policy"},
            standalone=True,
        )
        return _error_response("forbidden", str(exc), 403, reason="unsupported_crm_policy")
    return None


def _verify_crm_org_boundary(acc_user: AccUser, member: AccOrgMember, org: AccOrganization):
    """Enforce OQ-PO-008 fail-closed lookup + OQ-PO-002 org suspension policy."""
    if org.origin != AccOrganizationOrigin.CRM_LINKED:
        g.active_crm_lifecycle = {"is_crm_linked": False, "crm_paused": False}
        return None

    crm_user_state = getattr(g, "acc_crm_user_state", None) or {}
    if crm_user_state.get("policy") == "suspend_crm_memberships" and crm_user_state.get("crm_lookup_failed"):
        role_name = normalize_role(member.role)
        org_id = org.id
        db.session.rollback()
        record_rbac_denied(
            acc_organization_id=org_id,
            actor_acc_user_id=acc_user.id,
            role=role_name,
            required_permissions=(),
            missing_permissions=(),
            reason="crm_identity_unverifiable",
            standalone=True,
        )
        return _error_response(
            "forbidden",
            "Unable to verify your linked CRM user status. Please visit Account Security or try again.",
            403,
            reason="crm_identity_unverifiable",
        )

    from accounts.activation.services import (
        enforce_crm_org_suspension_policy,
        sync_crm_org_lifecycle_state,
    )

    try:
        crm_lifecycle = sync_crm_org_lifecycle_state(org, actor_acc_user_id=acc_user.id)
        denied = enforce_crm_org_suspension_policy(
            org,
            member,
            crm_lifecycle,
            perm_keys=(),
            http_method=request.method,
        )
    except ValueError as exc:
        role_name = normalize_role(member.role)
        org_id = org.id
        db.session.rollback()
        record_rbac_denied(
            acc_organization_id=org_id,
            actor_acc_user_id=acc_user.id,
            role=role_name,
            required_permissions=(),
            missing_permissions=(),
            reason="unsupported_crm_org_suspension_policy",
            standalone=True,
        )
        return _error_response("forbidden", str(exc), 403, reason="unsupported_crm_policy")

    if denied is not None:
        reason, msg = denied
        role_name = normalize_role(member.role)
        org_id = org.id
        db.session.rollback()
        record_rbac_denied(
            acc_organization_id=org_id,
            actor_acc_user_id=acc_user.id,
            role=role_name,
            required_permissions=(),
            missing_permissions=(),
            reason=reason,
            standalone=True,
        )
        return _error_response("forbidden", msg, 403, reason=reason)

    g.active_crm_lifecycle = crm_lifecycle

    if (
        acc_user.crm_user_id is not None
        and org.crm_organization_id is not None
        and not crm_user_state.get("cached", False)
    ):
        from accounts.repositories.crm_reader import CRMReaderRepository
        from accounts.activation.services import reconcile_crm_org_members

        crm_state = CRMReaderRepository.get_org_member_state(
            org.crm_organization_id, acc_user.crm_user_id
        )
        org_level_inactive = crm_state is not None and (
            crm_state.member_status != "active" or crm_state.employee_deleted
        )
        user_level_blocked = (
            crm_state is not None
            and not crm_state.user_is_active
            and crm_user_state.get("policy") == "suspend_crm_memberships"
        )
        if org_level_inactive or user_level_blocked:
            reconcile_crm_org_members(org.id, actor_acc_user_id=acc_user.id)
            refreshed = (
                db.session.query(AccOrgMember)
                .populate_existing()
                .filter(AccOrgMember.id == member.id)
                .one_or_none()
            )
            if refreshed is None or refreshed.status != AccMemberStatus.ACTIVE:
                session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)
                reason = (
                    "membership_removed"
                    if (refreshed is None or refreshed.status == AccMemberStatus.REMOVED)
                    else "membership_suspended"
                )
                role_name = normalize_role(member.role)
                org_id = org.id
                db.session.rollback()
                record_rbac_denied(
                    acc_organization_id=org_id,
                    actor_acc_user_id=acc_user.id,
                    role=role_name,
                    required_permissions=(),
                    missing_permissions=(),
                    reason=reason,
                    standalone=True,
                )
                return _error_response(
                    "forbidden",
                    "Your CRM membership in this organization is inactive or removed.",
                    403,
                    reason=reason,
                )
    return None


def acc_login_required(fn):
    """Require an active, email-verified `AccUser` with matching `_acc_token_version`."""

    @wraps(fn)
    def _wrapped(*args, **kwargs):
        user, err_resp = _load_verified_active_acc_user()
        if err_resp is not None:
            return err_resp
        policy_err = _run_crm_user_boundary_check(user)
        if policy_err is not None:
            return policy_err
        g.current_acc_user = user
        return fn(*args, **kwargs)

    return _wrapped


def _parse_session_org_id(raw_value) -> tuple[Optional[int], bool]:
    """Return `(org_id, is_valid)`. `None` is valid (unset); malformed values are invalid."""
    if raw_value is None:
        return None, True
    if isinstance(raw_value, bool) or not isinstance(raw_value, int) or raw_value <= 0:
        return None, False
    return raw_value, True


def require_active_org(fn):
    """Resolve and validate active tenant membership + `acc_organization` on every request."""

    @wraps(fn)
    def _wrapped(*args, **kwargs):
        acc_user = getattr(g, "current_acc_user", None)
        if not isinstance(acc_user, AccUser):
            acc_user, err_resp = _load_verified_active_acc_user()
            if err_resp is not None:
                return err_resp
            policy_err = _run_crm_user_boundary_check(acc_user)
            if policy_err is not None:
                return policy_err
            g.current_acc_user = acc_user

        raw_org_id = session.get(SESSION_ACTIVE_ORG_ID_KEY)
        org_id, valid_session_org = _parse_session_org_id(raw_org_id)
        if not valid_session_org:
            session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=None,
                actor_acc_user_id=acc_user.id,
                role=None,
                required_permissions=(),
                missing_permissions=(),
                reason="malformed_active_acc_org_id",
                standalone=True,
            )
            return _error_response(
                "invalid_workspace_selection",
                "Invalid active organization selection in session.",
                403,
            )

        if org_id is None:
            active_rows = (
                db.session.query(AccOrgMember, AccOrganization)
                .populate_existing()
                .join(
                    AccOrganization,
                    AccOrgMember.acc_organization_id == AccOrganization.id,
                )
                .filter(
                    AccOrgMember.acc_user_id == acc_user.id,
                    AccOrgMember.status == AccMemberStatus.ACTIVE,
                )
                .order_by(AccOrgMember.id.asc())
                .all()
            )
            usable_pairs = [
                (m, o) for m, o in active_rows if o.status == AccOrganizationStatus.ACTIVE
            ]
            if len(usable_pairs) == 1:
                member, org = usable_pairs[0]
                boundary_err = _verify_crm_org_boundary(acc_user, member, org)
                if boundary_err is not None:
                    return boundary_err
                session[SESSION_ACTIVE_ORG_ID_KEY] = int(org.id)
                g.active_acc_org = org
                g.active_acc_member = member
                g.active_crm_org_id = org.crm_organization_id
                return fn(*args, **kwargs)

            # Single membership belonging to a non-active org (e.g. pending_owner) must stay locked (403).
            if len(usable_pairs) == 0 and len(active_rows) == 1:
                member, org = active_rows[0]
                return _deny_inactive_org(acc_user, member, org)

            if len(usable_pairs) == 0:
                return redirect(
                    _resolve_redirect_destination(
                        "acc_org.onboarding",
                        "ACCOUNTS_ONBOARDING_URL",
                        "/onboarding",
                    )
                )

            return redirect(
                _resolve_redirect_destination(
                    "acc_org.select_workspace",
                    "ACCOUNTS_ORG_PICKER_URL",
                    "/organizations/select",
                )
            )

        # Explicit org_id in session: always re-query fresh membership and org status.
        member = (
            db.session.query(AccOrgMember)
            .populate_existing()
            .filter(
                AccOrgMember.acc_organization_id == org_id,
                AccOrgMember.acc_user_id == acc_user.id,
                AccOrgMember.status != AccMemberStatus.REMOVED,
            )
            .one_or_none()
        )
        if member is None:
            removed_exists = (
                db.session.query(AccOrgMember.id)
                .filter(
                    AccOrgMember.acc_organization_id == org_id,
                    AccOrgMember.acc_user_id == acc_user.id,
                    AccOrgMember.status == AccMemberStatus.REMOVED,
                )
                .first()
                is not None
            )
            reason = "membership_removed" if removed_exists else "cross_tenant_or_non_member"
            session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=org_id,
                actor_acc_user_id=acc_user.id,
                role=None,
                required_permissions=(),
                missing_permissions=(),
                reason=reason,
                standalone=True,
            )
            return _error_response(
                "forbidden",
                "Active organization membership is required.",
                403,
                reason=reason,
            )

        if member.status != AccMemberStatus.ACTIVE:
            role_name = normalize_role(member.role)
            session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=org_id,
                actor_acc_user_id=acc_user.id,
                role=role_name,
                required_permissions=(),
                missing_permissions=(),
                reason="membership_suspended",
                standalone=True,
            )
            return _error_response(
                "forbidden",
                "Your membership in this organization is suspended.",
                403,
                reason="membership_suspended",
            )

        org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .filter(AccOrganization.id == org_id)
            .one_or_none()
        )
        if org is None:
            session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)
            db.session.rollback()
            record_rbac_denied(
                acc_organization_id=org_id,
                actor_acc_user_id=acc_user.id,
                role=normalize_role(member.role),
                required_permissions=(),
                missing_permissions=(),
                reason="organization_not_found",
                standalone=True,
            )
            return _error_response("forbidden", "Organization not found.", 403)

        if org.status != AccOrganizationStatus.ACTIVE:
            return _deny_inactive_org(acc_user, member, org)

        boundary_err = _verify_crm_org_boundary(acc_user, member, org)
        if boundary_err is not None:
            return boundary_err

        g.active_acc_org = org
        g.active_acc_member = member
        g.active_crm_org_id = org.crm_organization_id
        return fn(*args, **kwargs)

    return _wrapped


def _deny_inactive_org(acc_user: AccUser, member: AccOrgMember, org: AccOrganization):
    status_val = org.status.value if hasattr(org.status, "value") else str(org.status)
    reason_map = {
        AccOrganizationStatus.PENDING_OWNER.value: (
            "workspace_pending_owner",
            "Workspace awaiting designated Owner acceptance",
        ),
        AccOrganizationStatus.SUSPENDED.value: (
            "org_suspended",
            "Organization workspace is currently suspended.",
        ),
        AccOrganizationStatus.ARCHIVED.value: (
            "org_archived",
            "Organization workspace is archived.",
        ),
    }
    reason, message = reason_map.get(
        status_val,
        ("org_inactive", "Organization workspace is not active."),
    )
    role_name = normalize_role(member.role)
    org_id = org.id
    db.session.rollback()
    record_rbac_denied(
        acc_organization_id=org_id,
        actor_acc_user_id=acc_user.id,
        role=role_name,
        required_permissions=(),
        missing_permissions=(),
        reason=reason,
        standalone=True,
    )
    return _error_response("forbidden", message, 403, reason=reason)


def require_acc_permissions(*perm_keys: str):
    """Require all specified permissions for `g.active_acc_member` in `g.active_acc_org`."""

    def _decorator(fn):
        @wraps(fn)
        def _wrapped(*args, **kwargs):
            acc_user = getattr(g, "current_acc_user", None)
            org = getattr(g, "active_acc_org", None)
            member = getattr(g, "active_acc_member", None)

            if (
                not isinstance(acc_user, AccUser)
                or not isinstance(org, AccOrganization)
                or not isinstance(member, AccOrgMember)
                or int(member.acc_user_id) != int(acc_user.id)
                or int(member.acc_organization_id) != int(org.id)
                or member.status != AccMemberStatus.ACTIVE
                or org.status != AccOrganizationStatus.ACTIVE
            ):
                db.session.rollback()
                record_rbac_denied(
                    acc_organization_id=getattr(org, "id", None),
                    actor_acc_user_id=getattr(acc_user, "id", None),
                    role=normalize_role(getattr(member, "role", None)),
                    required_permissions=perm_keys,
                    missing_permissions=perm_keys,
                    reason="missing_active_tenant_context",
                    standalone=True,
                )
                return _error_response(
                    "forbidden",
                    "Active tenant membership context is required.",
                    403,
                    reason="missing_active_tenant_context",
                )

            granted, missing = check_member_permissions(member, *perm_keys, require_active=True)
            if not granted:
                role_name = normalize_role(member.role)
                org_id = org.id
                user_id = acc_user.id
                db.session.rollback()
                record_rbac_denied(
                    acc_organization_id=org_id,
                    actor_acc_user_id=user_id,
                    role=role_name,
                    required_permissions=perm_keys,
                    missing_permissions=missing,
                    reason="permission_denied",
                    standalone=True,
                )
                return _error_response(
                    "forbidden",
                    "You do not have permission to perform this action.",
                    403,
                    reason="permission_denied",
                    missing_permissions=list(missing),
                )

            if org.origin == AccOrganizationOrigin.CRM_LINKED:
                from accounts.activation.services import (
                    enforce_crm_org_suspension_policy,
                    sync_crm_org_lifecycle_state,
                )

                try:
                    crm_lifecycle = getattr(g, "active_crm_lifecycle", None)
                    if crm_lifecycle is None:
                        crm_lifecycle = sync_crm_org_lifecycle_state(
                            org, actor_acc_user_id=acc_user.id
                        )
                        g.active_crm_lifecycle = crm_lifecycle
                    denied = enforce_crm_org_suspension_policy(
                        org,
                        member,
                        crm_lifecycle,
                        perm_keys=perm_keys,
                        http_method=request.method,
                    )
                except ValueError as exc:
                    role_name = normalize_role(member.role)
                    org_id = org.id
                    db.session.rollback()
                    record_rbac_denied(
                        acc_organization_id=org_id,
                        actor_acc_user_id=acc_user.id,
                        role=role_name,
                        required_permissions=perm_keys,
                        missing_permissions=perm_keys,
                        reason="unsupported_crm_org_suspension_policy",
                        standalone=True,
                    )
                    return _error_response("forbidden", str(exc), 403, reason="unsupported_crm_policy")

                if denied is not None:
                    reason, msg = denied
                    role_name = normalize_role(member.role)
                    org_id = org.id
                    db.session.rollback()
                    record_rbac_denied(
                        acc_organization_id=org_id,
                        actor_acc_user_id=acc_user.id,
                        role=role_name,
                        required_permissions=perm_keys,
                        missing_permissions=perm_keys,
                        reason=reason,
                        standalone=True,
                    )
                    return _error_response("forbidden", msg, 403, reason=reason)

            return fn(*args, **kwargs)

        return _wrapped

    return _decorator
