"""Routes for Onboarding Hub, Business Creation, Workspace Picker, Switcher, & Settings."""

from __future__ import annotations

from flask import flash, g, jsonify, redirect, render_template, request, session, url_for

from accounts.memberships.services import transfer_ownership
from accounts.organizations import acc_org_bp
from accounts.organizations.services import (
    archive_organization,
    create_standalone_business,
    get_organization_settings_context,
    get_pending_owner_invitation_status,
    get_pending_owner_recovery_map,
    list_pending_invitations_for_user,
    list_user_memberships,
    reissue_designated_owner_invitation,
    switch_active_workspace,
    update_organization_settings,
)
from accounts.security import (
    SESSION_ACTIVE_ORG_ID_KEY,
    acc_login_required,
    limit_by_user,
    normalize_role,
    require_acc_permissions,
    require_active_org,
)
from accounts.security.audit import record_rbac_denied


@acc_org_bp.route("/onboarding", methods=["GET"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def onboarding():
    user = g.current_acc_user
    memberships = list_user_memberships(user.id)
    pending_invites = list_pending_invitations_for_user(user.email)
    return render_template(
        "organizations/onboarding.html",
        user=user,
        memberships=memberships,
        pending_invites=pending_invites,
    )


@acc_org_bp.route("/organizations/create", methods=["GET", "POST"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def create_business():
    user = g.current_acc_user
    if request.method == "GET":
        return render_template(
            "organizations/create.html",
            form_data={},
            error=None,
        )

    form_data = {
        "name": request.form.get("name", ""),
        "legal_name": request.form.get("legal_name", ""),
        "slug": request.form.get("slug", ""),
        "gstin": request.form.get("gstin", ""),
        "pan": request.form.get("pan", ""),
        "address": request.form.get("address", ""),
        "state_name": request.form.get("state_name", ""),
        "state_code": request.form.get("state_code", ""),
        "fiscal_year_start_month": request.form.get("fiscal_year_start_month", "4"),
        "base_currency": request.form.get("base_currency", "INR"),
        "accounting_method": request.form.get("accounting_method", "accrual"),
        "owner_mode": request.form.get("owner_mode", "self"),
        "designated_owner_email": request.form.get("designated_owner_email", ""),
    }
    res = create_standalone_business(
        creator=user,
        name=form_data["name"],
        legal_name=form_data["legal_name"],
        requested_slug=form_data["slug"] or None,
        gstin=form_data["gstin"],
        pan=form_data["pan"],
        address=form_data["address"],
        state_name=form_data["state_name"],
        state_code=form_data["state_code"],
        fiscal_year_start_month=form_data["fiscal_year_start_month"],
        base_currency=form_data["base_currency"],
        accounting_method=form_data["accounting_method"],
        owner_mode=form_data["owner_mode"],
        designated_owner_email=form_data["designated_owner_email"],
    )
    if not res.ok:
        return (
            render_template(
                "organizations/create.html",
                form_data=form_data,
                error=res.message,
            ),
            res.status_code,
        )

    if not res.delivery_succeeded:
        flash(res.message, "warning")
    else:
        flash(res.message, "success" if form_data["owner_mode"] == "self" else "info")
    if form_data["owner_mode"] == "designated" and form_data["designated_owner_email"].strip().lower() != user.email:
        return redirect(url_for("acc_org.select_workspace"))
    return redirect(url_for("acc_dash.home"))


@acc_org_bp.route("/organizations/select", methods=["GET"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def select_workspace():
    from accounts.activation.services import reconcile_crm_linked_orgs_for_user

    user = g.current_acc_user
    reconcile_crm_linked_orgs_for_user(user.id)
    memberships = list_user_memberships(user.id)
    pending_invites = list_pending_invitations_for_user(user.email)
    owner_recovery_map = get_pending_owner_recovery_map(user, memberships)
    return render_template(
        "organizations/select.html",
        user=user,
        memberships=memberships,
        pending_invites=pending_invites,
        owner_recovery_map=owner_recovery_map,
        active_org_id=session.get(SESSION_ACTIVE_ORG_ID_KEY),
    )


@acc_org_bp.route("/organizations/<int:org_id>/owner-invitation", methods=["GET"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def inspect_owner_invitation(org_id: int):
    user = g.current_acc_user
    ok, data, msg, status_code = get_pending_owner_invitation_status(org_id=org_id, actor=user)
    if not ok or data is None:
        resp = jsonify({"ok": False, "message": msg})
        resp.status_code = status_code
        resp.headers["Cache-Control"] = "no-store"
        return resp
    payload = {
        "invitation_id": data["invitation_id"],
        "email": data["email"],
        "delivery_status": data["delivery_status"],
        "delivery_error": data["delivery_error"],
        "is_expired": data["is_expired"],
        "is_pending": data["is_pending"],
        "delivery_failed": data["delivery_failed"],
        "can_reissue": data["can_reissue"],
        "expires_at": data["expires_at"].isoformat() if data["expires_at"] else None,
        "last_delivery_attempt_at": (
            data["last_delivery_attempt_at"].isoformat() if data["last_delivery_attempt_at"] else None
        ),
        "revoked_at": data["revoked_at"].isoformat() if data["revoked_at"] else None,
    }
    resp = jsonify({"ok": True, "invitation": payload})
    resp.status_code = 200
    resp.headers["Cache-Control"] = "no-store"
    return resp


@acc_org_bp.route("/organizations/<int:org_id>/recover-owner-invite", methods=["POST"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def recover_owner_invite(org_id: int):
    user = g.current_acc_user
    req_email = request.form.get("designated_owner_email")
    if req_email is None and request.is_json:
        req_email = (request.get_json(silent=True) or {}).get("designated_owner_email")

    res = reissue_designated_owner_invitation(
        org_id=org_id,
        actor=user,
        requested_owner_email=req_email,
    )
    if not res.ok:
        flash(res.message, "danger")
        memberships = list_user_memberships(user.id)
        pending_invites = list_pending_invitations_for_user(user.email)
        owner_recovery_map = get_pending_owner_recovery_map(user, memberships)
        return (
            render_template(
                "organizations/select.html",
                user=user,
                memberships=memberships,
                pending_invites=pending_invites,
                owner_recovery_map=owner_recovery_map,
                active_org_id=session.get(SESSION_ACTIVE_ORG_ID_KEY),
                error=res.message,
            ),
            res.status_code,
        )

    flash(res.message, "success" if res.delivery_succeeded else "warning")
    return redirect(url_for("acc_org.select_workspace"))


@acc_org_bp.route("/organizations/switch", methods=["POST"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_SWITCH_ORG")
def switch_workspace():
    user = g.current_acc_user
    raw_id = request.form.get("target_org_id")
    if raw_id is None and request.is_json:
        raw_id = (request.get_json(silent=True) or {}).get("target_org_id")

    try:
        target_org_id = int(raw_id) if raw_id is not None and not isinstance(raw_id, bool) else None
    except (TypeError, ValueError):
        target_org_id = None

    ok, msg, status_code, _org = switch_active_workspace(
        user=user,
        target_org_id=target_org_id,
    )
    if not ok:
        flash(msg, "danger")
        memberships = list_user_memberships(user.id)
        pending_invites = list_pending_invitations_for_user(user.email)
        owner_recovery_map = get_pending_owner_recovery_map(user, memberships)
        return (
            render_template(
                "organizations/select.html",
                user=user,
                memberships=memberships,
                pending_invites=pending_invites,
                owner_recovery_map=owner_recovery_map,
                active_org_id=session.get(SESSION_ACTIVE_ORG_ID_KEY),
                error=msg,
            ),
            status_code,
        )

    flash(msg, "success")
    return redirect(url_for("acc_dash.home"))


def _render_settings_page(org, member, *, error: str | None = None, status_code: int = 200):
    ctx = get_organization_settings_context(org, actor_member=member)
    return (
        render_template(
            "organizations/settings.html",
            org=org,
            workspace=org.workspace,
            member=member,
            actor_role=normalize_role(member.role),
            settings_ctx=ctx,
            error=error,
        ),
        status_code,
    )


@acc_org_bp.route("/organizations/settings", methods=["GET", "POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.settings.manage")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def settings():
    org = g.active_acc_org
    user = g.current_acc_user
    member = g.active_acc_member

    if request.method == "GET":
        return _render_settings_page(org, member)

    ok, msg = update_organization_settings(
        org=org,
        actor=user,
        name=request.form.get("name", ""),
        legal_name=request.form.get("legal_name", ""),
        gstin=request.form.get("gstin", ""),
        pan=request.form.get("pan", ""),
        address=request.form.get("address", ""),
        state_name=request.form.get("state_name", ""),
        state_code=request.form.get("state_code", ""),
        fiscal_year_start_month=request.form.get("fiscal_year_start_month", "4"),
        base_currency=request.form.get("base_currency", "INR"),
        accounting_method=request.form.get("accounting_method", "accrual"),
    )
    if not ok:
        return _render_settings_page(org, member, error=msg, status_code=400)

    flash(msg, "success")
    return redirect(url_for("acc_org.settings"))


@acc_org_bp.route("/organizations/transfer-ownership", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.settings.manage")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def transfer_owner():
    org = g.active_acc_org
    member = g.active_acc_member
    actor_role = normalize_role(member.role)
    if actor_role != "owner":
        record_rbac_denied(
            acc_organization_id=org.id,
            actor_acc_user_id=member.acc_user_id,
            role=actor_role,
            required_permissions=("org.settings.manage",),
            missing_permissions=("owner.transfer",),
            reason="owner_transfer_requires_owner",
            standalone=True,
        )
        return _render_settings_page(
            org,
            member,
            error="Only an active Owner can transfer organization ownership.",
            status_code=403,
        )

    res = transfer_ownership(
        org=org,
        actor_member=member,
        target_member_id=request.form.get("target_member_id", ""),
        confirm_code=request.form.get("confirm_code", ""),
        confirm_ack=str(request.form.get("confirm_ack", "")).strip().lower() in ("1", "true", "on", "yes"),
        keep_actor_as=request.form.get("keep_actor_as", "admin"),
    )
    if not res.ok:
        return _render_settings_page(org, member, error=res.message, status_code=res.status_code)

    flash(res.message, "success" if res.delivery_succeeded else "warning")
    return redirect(url_for("acc_org.settings"))


@acc_org_bp.route("/organizations/archive", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.archive")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def archive():
    org = g.active_acc_org
    user = g.current_acc_user
    member = g.active_acc_member
    ok, msg, code = archive_organization(
        org=org,
        actor=user,
        confirm_code=request.form.get("confirm_code", ""),
        confirm_ack=str(request.form.get("confirm_ack", "")).strip().lower() in ("1", "true", "on", "yes"),
    )
    if not ok:
        return _render_settings_page(org, member, error=msg, status_code=code)

    flash(msg, "info")
    return redirect(url_for("acc_org.select_workspace"))
