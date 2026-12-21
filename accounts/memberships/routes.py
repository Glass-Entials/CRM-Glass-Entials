"""Flask routes for Team Invitations, Explicit Acceptance, & Membership Lifecycle."""

from __future__ import annotations

from flask import flash, g, redirect, render_template, request, url_for
from flask_login import current_user

from accounts.auth.services import finalize_authenticated_session
from accounts.memberships import acc_member_bp
from accounts.memberships.services import (
    accept_invitation_existing_user,
    accept_invitation_register_new_user,
    change_member_role,
    create_member_invitation,
    inspect_invitation_token,
    leave_organization,
    list_organization_team_view,
    reactivate_member,
    reissue_member_invitation,
    remove_member,
    revoke_member_invitation,
    suspend_member,
)
from accounts.security import (
    acc_login_required,
    limit_by_ip,
    limit_by_user,
    normalize_role,
    require_acc_permissions,
    require_active_org,
)
from model import AccUser, db


def _resolve_verified_session_user() -> AccUser | None:
    try:
        candidate = current_user._get_current_object()
    except Exception:
        return None
    if not getattr(current_user, "is_authenticated", False) or not isinstance(candidate, AccUser):
        return None
    fresh = (
        db.session.query(AccUser)
        .populate_existing()
        .filter(AccUser.id == candidate.id)
        .one_or_none()
    )
    if fresh is None or not bool(fresh.is_active) or fresh.email_verified_at is None:
        return None
    return fresh


@acc_member_bp.route("/memberships/", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("members.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def team_list():
    org = g.active_acc_org
    actor_member = g.active_acc_member
    team_data = list_organization_team_view(org.id)
    actor_role = normalize_role(actor_member.role)
    invitable_roles = (
        ["owner", "admin", "accountant", "finance_executive", "viewer"]
        if actor_role == "owner"
        else ["admin", "accountant", "finance_executive", "viewer"]
    )
    return render_template(
        "memberships/team.html",
        org=org,
        actor_member=actor_member,
        actor_role=actor_role,
        invitable_roles=invitable_roles,
        **team_data,
    )


@acc_member_bp.route("/memberships/invite", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("members.invite")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def invite_member():
    org = g.active_acc_org
    actor_member = g.active_acc_member
    res = create_member_invitation(
        org=org,
        actor_member=actor_member,
        email=request.form.get("email", ""),
        role_name=request.form.get("role", ""),
    )
    if not res.ok:
        flash(res.message, "danger")
        if res.status_code in (403, 409, 400):
            actor_role = normalize_role(actor_member.role)
            invitable_roles = (
                ["owner", "admin", "accountant", "finance_executive", "viewer"]
                if actor_role == "owner"
                else ["admin", "accountant", "finance_executive", "viewer"]
            )
            team_data = list_organization_team_view(org.id)
            return (
                render_template(
                    "memberships/team.html",
                    org=org,
                    actor_member=actor_member,
                    actor_role=actor_role,
                    invitable_roles=invitable_roles,
                    error=res.message,
                    **team_data,
                ),
                res.status_code,
            )
    flash(res.message, "success" if res.delivery_succeeded else "warning")
    return redirect(url_for("acc_member.team_list"))


@acc_member_bp.route("/memberships/invitations/<int:invite_id>/reissue", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("members.invite")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def reissue_invite(invite_id: int):
    org = g.active_acc_org
    actor_member = g.active_acc_member
    res = reissue_member_invitation(
        org=org,
        actor_member=actor_member,
        invite_id=invite_id,
    )
    if not res.ok:
        flash(res.message, "danger")
        actor_role = normalize_role(actor_member.role)
        invitable_roles = (
            ["owner", "admin", "accountant", "finance_executive", "viewer"]
            if actor_role == "owner"
            else ["admin", "accountant", "finance_executive", "viewer"]
        )
        team_data = list_organization_team_view(org.id)
        return (
            render_template(
                "memberships/team.html",
                org=org,
                actor_member=actor_member,
                actor_role=actor_role,
                invitable_roles=invitable_roles,
                error=res.message,
                **team_data,
            ),
            res.status_code,
        )
    flash(res.message, "success" if res.delivery_succeeded else "warning")
    return redirect(url_for("acc_member.team_list"))


@acc_member_bp.route("/memberships/invitations/<int:invite_id>/revoke", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("members.invite")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def revoke_invite(invite_id: int):
    org = g.active_acc_org
    actor_member = g.active_acc_member
    ok, msg, status = revoke_member_invitation(
        org=org,
        actor_member=actor_member,
        invite_id=invite_id,
    )
    if not ok:
        actor_role = normalize_role(actor_member.role)
        invitable_roles = (
            ["owner", "admin", "accountant", "finance_executive", "viewer"]
            if actor_role == "owner"
            else ["admin", "accountant", "finance_executive", "viewer"]
        )
        team_data = list_organization_team_view(org.id)
        return (
            render_template(
                "memberships/team.html",
                org=org,
                actor_member=actor_member,
                actor_role=actor_role,
                invitable_roles=invitable_roles,
                error=msg,
                **team_data,
            ),
            status,
        )
    flash(msg, "info")
    return redirect(url_for("acc_member.team_list"))


@acc_member_bp.route("/memberships/invitations/<int:invite_id>/accept-direct", methods=["POST"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def accept_invite_direct(invite_id: int):
    user = g.current_acc_user
    res = accept_invitation_existing_user(invitation_id=invite_id, user=user)
    if not res.ok:
        flash(res.message, "danger")
        return redirect(url_for("acc_org.select_workspace")), res.status_code
    flash(res.message, "success")
    return redirect(url_for("acc_dash.home"))


@acc_member_bp.route("/invitations/<raw_token>", methods=["GET", "POST"])
@limit_by_ip("ACCOUNTS_RL_LOGIN")
def accept_invitation(raw_token: str):
    inv, org, state = inspect_invitation_token(raw_token)
    if state != "valid" or inv is None or org is None:
        status_map = {
            "not_found": (404, "Invitation link is invalid."),
            "already_accepted": (410, "This invitation has already been accepted."),
            "revoked": (410, "This invitation has been revoked."),
            "expired": (410, "This invitation has expired."),
            "org_unavailable": (403, "Target business workspace is currently unavailable."),
        }
        code, err_msg = status_map.get(state, (400, "Invitation unavailable."))
        return (
            render_template(
                "memberships/accept_invitation.html",
                invitation=inv,
                org=org,
                raw_token=raw_token,
                state=state,
                signed_in_user=None,
                existing_account=False,
                error=err_msg,
            ),
            code,
        )

    signed_in_user = _resolve_verified_session_user()
    existing_account = (
        db.session.query(AccUser.id).filter(AccUser.email == inv.email).first() is not None
    )

    if request.method == "GET":
        return render_template(
            "memberships/accept_invitation.html",
            invitation=inv,
            org=org,
            raw_token=raw_token,
            state="valid",
            signed_in_user=signed_in_user,
            existing_account=existing_account,
            login_next_url=url_for(
                "acc_auth.login",
                next=url_for("acc_member.accept_invitation", raw_token=raw_token),
            ),
            error=None,
        )

    if signed_in_user is not None:
        res = accept_invitation_existing_user(invitation_id=inv.id, user=signed_in_user)
        if not res.ok:
            return (
                render_template(
                    "memberships/accept_invitation.html",
                    invitation=inv,
                    org=org,
                    raw_token=raw_token,
                    state="valid",
                    signed_in_user=signed_in_user,
                    existing_account=existing_account,
                    error=res.message,
                ),
                res.status_code,
            )
        flash(res.message, "success")
        return redirect(url_for("acc_dash.home"))

    if existing_account:
        return (
            render_template(
                "memberships/accept_invitation.html",
                invitation=inv,
                org=org,
                raw_token=raw_token,
                state="valid",
                signed_in_user=None,
                existing_account=True,
                login_next_url=url_for(
                    "acc_auth.login",
                    next=url_for("acc_member.accept_invitation", raw_token=raw_token),
                ),
                error="Sign in with your matching verified account before accepting this invitation.",
            ),
            401,
        )

    res = accept_invitation_register_new_user(
        raw_token=raw_token,
        full_name=request.form.get("full_name", ""),
        phone=request.form.get("phone", ""),
        password=request.form.get("password", ""),
        confirm_password=request.form.get("confirm_password", ""),
    )
    if not res.ok or res.user is None:
        return (
            render_template(
                "memberships/accept_invitation.html",
                invitation=inv,
                org=org,
                raw_token=raw_token,
                state="valid",
                signed_in_user=None,
                existing_account=False,
                error=res.message,
            ),
            res.status_code,
        )

    finalize_authenticated_session(res.user)
    # Re-bind active organization in session cleanly after finalize_authenticated_session
    from accounts.security.tokens import SESSION_ACTIVE_ORG_ID_KEY
    from flask import session as sess

    if res.organization is not None:
        sess[SESSION_ACTIVE_ORG_ID_KEY] = int(res.organization.id)
    flash(res.message, "success")
    return redirect(url_for("acc_dash.home"))


@acc_member_bp.route("/memberships/<int:member_id>/role", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("members.change_role")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def update_role(member_id: int):
    org = g.active_acc_org
    actor_member = g.active_acc_member
    ok, msg, status = change_member_role(
        org=org,
        actor_member=actor_member,
        target_member_id=member_id,
        new_role_name=request.form.get("role", ""),
    )
    if not ok:
        flash(msg, "danger")
        return redirect(url_for("acc_member.team_list")), status
    flash(msg, "success")
    return redirect(url_for("acc_member.team_list"))


@acc_member_bp.route("/memberships/<int:member_id>/suspend", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("members.remove")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def suspend(member_id: int):
    org = g.active_acc_org
    actor_member = g.active_acc_member
    ok, msg, status = suspend_member(
        org=org,
        actor_member=actor_member,
        target_member_id=member_id,
        reason=request.form.get("reason", ""),
    )
    if not ok:
        flash(msg, "danger")
        return redirect(url_for("acc_member.team_list")), status
    flash(msg, "info")
    return redirect(url_for("acc_member.team_list"))


@acc_member_bp.route("/memberships/<int:member_id>/reactivate", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("members.change_role")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def reactivate(member_id: int):
    org = g.active_acc_org
    actor_member = g.active_acc_member
    ok, msg, status = reactivate_member(
        org=org,
        actor_member=actor_member,
        target_member_id=member_id,
    )
    if not ok:
        flash(msg, "danger")
        return redirect(url_for("acc_member.team_list")), status
    flash(msg, "success")
    return redirect(url_for("acc_member.team_list"))


@acc_member_bp.route("/memberships/<int:member_id>/remove", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("members.remove")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def remove(member_id: int):
    org = g.active_acc_org
    actor_member = g.active_acc_member
    ok, msg, status = remove_member(
        org=org,
        actor_member=actor_member,
        target_member_id=member_id,
        reason=request.form.get("reason", ""),
    )
    if not ok:
        flash(msg, "danger")
        return redirect(url_for("acc_member.team_list")), status
    flash(msg, "info")
    return redirect(url_for("acc_member.team_list"))


@acc_member_bp.route("/memberships/<int:member_id>/unlink-crm", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("members.change_role")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def unlink_member_crm(member_id: int):
    from accounts.activation.services import admin_unlink_member_crm_identity

    org = g.active_acc_org
    actor_member = g.active_acc_member
    ok, msg, status = admin_unlink_member_crm_identity(
        org=org,
        actor_member=actor_member,
        target_member_id=member_id,
        reason=request.form.get("reason", ""),
    )
    if not ok:
        flash(msg, "danger")
        return redirect(url_for("acc_member.team_list")), status
    flash(msg, "info")
    return redirect(url_for("acc_member.team_list"))


@acc_member_bp.route("/memberships/leave", methods=["POST"])
@acc_login_required
@require_active_org
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def leave():
    org = g.active_acc_org
    actor_member = g.active_acc_member
    ok, msg, status = leave_organization(org=org, actor_member=actor_member)
    if not ok:
        flash(msg, "danger")
        return redirect(url_for("acc_dash.home")), status
    flash(msg, "info")
    return redirect(url_for("acc_org.select_workspace"))
