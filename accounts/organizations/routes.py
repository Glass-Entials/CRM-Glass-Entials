"""Routes for Onboarding Hub, Business Creation, Workspace Picker, Switcher, & Settings."""

from __future__ import annotations

from flask import flash, g, redirect, render_template, request, session, url_for

from accounts.organizations import acc_org_bp
from accounts.organizations.services import (
    archive_organization,
    create_standalone_business,
    list_pending_invitations_for_user,
    list_user_memberships,
    switch_active_workspace,
    update_organization_settings,
)
from accounts.security import (
    SESSION_ACTIVE_ORG_ID_KEY,
    acc_login_required,
    limit_by_user,
    require_acc_permissions,
    require_active_org,
)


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

    flash(res.message, "success" if form_data["owner_mode"] == "self" else "info")
    if form_data["owner_mode"] == "designated" and form_data["designated_owner_email"].strip().lower() != user.email:
        return redirect(url_for("acc_org.select_workspace"))
    return redirect(url_for("acc_dash.home"))


@acc_org_bp.route("/organizations/select", methods=["GET"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def select_workspace():
    user = g.current_acc_user
    memberships = list_user_memberships(user.id)
    pending_invites = list_pending_invitations_for_user(user.email)
    return render_template(
        "organizations/select.html",
        user=user,
        memberships=memberships,
        pending_invites=pending_invites,
        active_org_id=session.get(SESSION_ACTIVE_ORG_ID_KEY),
    )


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
        return (
            render_template(
                "organizations/select.html",
                user=user,
                memberships=memberships,
                pending_invites=pending_invites,
                active_org_id=session.get(SESSION_ACTIVE_ORG_ID_KEY),
                error=msg,
            ),
            status_code,
        )

    flash(msg, "success")
    return redirect(url_for("acc_dash.home"))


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
        return render_template(
            "organizations/settings.html",
            org=org,
            workspace=org.workspace,
            member=member,
            error=None,
        )

    ok, msg = update_organization_settings(
        org=org,
        actor=user,
        name=request.form.get("name", ""),
        legal_name=request.form.get("legal_name", ""),
        gstin=request.form.get("gstin", ""),
        pan=request.form.get("pan", ""),
        state_name=request.form.get("state_name", ""),
        state_code=request.form.get("state_code", ""),
        fiscal_year_start_month=request.form.get("fiscal_year_start_month", "4"),
        base_currency=request.form.get("base_currency", "INR"),
        accounting_method=request.form.get("accounting_method", "accrual"),
    )
    if not ok:
        return (
            render_template(
                "organizations/settings.html",
                org=org,
                workspace=org.workspace,
                member=member,
                error=msg,
            ),
            400,
        )

    flash(msg, "success")
    return redirect(url_for("acc_org.settings"))


@acc_org_bp.route("/organizations/archive", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.archive")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def archive():
    org = g.active_acc_org
    user = g.current_acc_user
    _ok, msg = archive_organization(org=org, actor=user)
    flash(msg, "info")
    return redirect(url_for("acc_org.select_workspace"))
