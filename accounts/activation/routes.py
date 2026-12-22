"""Flask routes for Path A & Path B CRM Organization Activation and Re-Auth Linking."""

from __future__ import annotations

from flask import flash, g, redirect, render_template, request, session, url_for

from accounts.activation import acc_activation_bp
from accounts.activation.services import (
    SESSION_PENDING_ACTIVATION_LINK_KEY,
    cancel_activation_request,
    complete_pending_activation_link,
    list_user_activation_requests,
    process_path_a_handoff,
    process_path_b_approval_handoff,
    process_sso_launch_handoff,
    submit_activation_request,
)
from accounts.auth.services import finalize_authenticated_session, issue_email_otp
from accounts.security import (
    SESSION_ACTIVE_ORG_ID_KEY,
    acc_login_required,
    limit_by_ip,
    limit_by_user,
)
from model import AccOtpPurpose, AccUser, db


def _client_ip() -> str | None:
    return request.remote_addr


@acc_activation_bp.route("/activation/handoff", methods=["GET"])
@limit_by_ip("ACCOUNTS_RL_LOGIN")
def path_a_handoff():
    raw_token = request.args.get("token", "")
    res = process_path_a_handoff(raw_token=raw_token)
    if res.outcome == "link_confirmation_required" and res.pending_link_payload is not None:
        session[SESSION_PENDING_ACTIVATION_LINK_KEY] = res.pending_link_payload
        flash(res.message, "info")
        return redirect(url_for("acc_activation.link_confirm"))

    if not res.ok:
        return (
            render_template(
                "activation/status_error.html",
                title="CRM Activation Unavailable",
                message=res.message,
                status_code=res.status_code,
            ),
            res.status_code,
        )

    if res.user is not None:
        finalize_authenticated_session(res.user)
    if res.organization is not None:
        if res.outcome == "pending_owner":
            session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)
            flash(res.message, "info")
            return redirect(url_for("acc_org.select_workspace"))
        session[SESSION_ACTIVE_ORG_ID_KEY] = int(res.organization.id)

    flash(res.message, "success")
    return redirect(url_for("acc_dash.home"))


@acc_activation_bp.route("/activation/approve-handoff", methods=["GET"])
@limit_by_ip("ACCOUNTS_RL_LOGIN")
def path_b_approve_handoff():
    raw_token = request.args.get("token", "")
    res = process_path_b_approval_handoff(raw_token=raw_token)
    if res.outcome == "link_confirmation_required" and res.pending_link_payload is not None:
        session[SESSION_PENDING_ACTIVATION_LINK_KEY] = res.pending_link_payload
        flash(res.message, "info")
        return redirect(url_for("acc_activation.link_confirm"))

    if not res.ok:
        return (
            render_template(
                "activation/status_error.html",
                title="Activation Request Approval Error",
                message=res.message,
                status_code=res.status_code,
            ),
            res.status_code,
        )

    if res.user is not None:
        finalize_authenticated_session(res.user)
    if res.organization is not None:
        if res.outcome == "pending_owner":
            session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)
            flash(res.message, "info" if res.delivery_succeeded else "warning")
            return redirect(url_for("acc_org.select_workspace"))
        session[SESSION_ACTIVE_ORG_ID_KEY] = int(res.organization.id)

    flash(res.message, "success")
    return redirect(url_for("acc_dash.home"))


@acc_activation_bp.route("/auth/sso", methods=["GET"])
@acc_activation_bp.route("/activation/sso", methods=["GET"])
@limit_by_ip("ACCOUNTS_RL_LOGIN")
def crm_sso_handoff():
    raw_token = request.args.get("token", "")
    res = process_sso_launch_handoff(raw_token=raw_token)
    if res.outcome == "link_confirmation_required" and res.pending_link_payload is not None:
        session[SESSION_PENDING_ACTIVATION_LINK_KEY] = res.pending_link_payload
        flash(res.message, "info")
        return redirect(url_for("acc_activation.link_confirm"))

    if not res.ok:
        return (
            render_template(
                "activation/status_error.html",
                title="CRM Single Sign-On Unavailable",
                message=res.message,
                status_code=res.status_code,
            ),
            res.status_code,
        )

    if res.user is not None:
        finalize_authenticated_session(res.user)
    if res.organization is not None:
        session[SESSION_ACTIVE_ORG_ID_KEY] = int(res.organization.id)

    flash(res.message, "success")
    from accounts.activation.handoff import sanitize_sso_next_path

    safe_next = sanitize_sso_next_path(res.next_path)
    return redirect(safe_next or url_for("acc_dash.home"))


@acc_activation_bp.route("/activation/link-confirm", methods=["GET", "POST"])
@limit_by_ip("ACCOUNTS_RL_LOGIN")
def link_confirm():
    pending = session.get(SESSION_PENDING_ACTIVATION_LINK_KEY)
    if not isinstance(pending, dict) or not pending.get("acc_user_id"):
        return redirect(url_for("acc_auth.login"))

    target_user = db.session.get(AccUser, int(pending["acc_user_id"]))
    if target_user is None:
        session.pop(SESSION_PENDING_ACTIVATION_LINK_KEY, None)
        return redirect(url_for("acc_auth.login"))

    has_password = bool(target_user.password_hash) and target_user.email_verified_at is not None
    if request.method == "GET":
        return render_template(
            "activation/link_confirm.html",
            email=target_user.email,
            has_password=has_password,
            mode=pending.get("mode", "path_a_activate"),
            error=None,
        )

    confirm_method = request.form.get("confirm_method", "password" if has_password else "otp")
    res = complete_pending_activation_link(
        pending_payload=pending,
        confirm_method=confirm_method,
        password=request.form.get("password"),
        otp_code=request.form.get("otp_code"),
    )
    if not res.ok:
        if res.status_code == 409:
            session.pop(SESSION_PENDING_ACTIVATION_LINK_KEY, None)
        return (
            render_template(
                "activation/link_confirm.html",
                email=target_user.email,
                has_password=has_password,
                mode=pending.get("mode", "path_a_activate"),
                error=res.message,
            ),
            res.status_code,
        )

    session.pop(SESSION_PENDING_ACTIVATION_LINK_KEY, None)
    if res.user is not None:
        finalize_authenticated_session(res.user)
    if res.organization is not None:
        if res.outcome == "pending_owner":
            session.pop(SESSION_ACTIVE_ORG_ID_KEY, None)
            flash(res.message, "info" if res.delivery_succeeded else "warning")
            return redirect(url_for("acc_org.select_workspace"))
        session[SESSION_ACTIVE_ORG_ID_KEY] = int(res.organization.id)

    flash(res.message, "success")
    from accounts.activation.handoff import sanitize_sso_next_path

    safe_next = sanitize_sso_next_path(res.next_path)
    return redirect(safe_next or url_for("acc_dash.home"))


@acc_activation_bp.route("/activation/link-send-otp", methods=["POST"])
@limit_by_ip("ACCOUNTS_RL_OTP_REQUEST")
def link_send_otp():
    pending = session.get(SESSION_PENDING_ACTIVATION_LINK_KEY)
    if not isinstance(pending, dict) or not pending.get("acc_user_id"):
        return redirect(url_for("acc_auth.login"))

    target_user = db.session.get(AccUser, int(pending["acc_user_id"]))
    if target_user is None or not bool(target_user.is_active):
        session.pop(SESSION_PENDING_ACTIVATION_LINK_KEY, None)
        return redirect(url_for("acc_auth.login"))

    otp_res = issue_email_otp(target_user, AccOtpPurpose.EMAIL_VERIFY, client_ip=_client_ip())
    if not otp_res.issued and otp_res.reason == "cooldown":
        return (
            render_template(
                "activation/link_confirm.html",
                email=target_user.email,
                has_password=bool(target_user.password_hash) and target_user.email_verified_at is not None,
                mode=pending.get("mode", "path_a_activate"),
                error=f"Please wait {otp_res.retry_after_seconds} seconds before requesting another code.",
            ),
            429,
        )
    flash("A verification code has been sent to your email address.", "info")
    return redirect(url_for("acc_activation.link_confirm"))


@acc_activation_bp.route("/activation/request", methods=["GET"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def request_page():
    user = g.current_acc_user
    requests_list = list_user_activation_requests(user.id)
    return render_template(
        "activation/request.html",
        user=user,
        requests_list=requests_list,
        form_data={},
        error=None,
    )


@acc_activation_bp.route("/activation/request", methods=["POST"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_ORG_CODE_LOOKUP")
def submit_request():
    user = g.current_acc_user
    unique_code = request.form.get("unique_code", "")
    requested_role = request.form.get("requested_role", "accountant")
    requester_note = request.form.get("requester_note", "")

    res = submit_activation_request(
        requester=user,
        unique_code=unique_code,
        requested_role=requested_role,
        note=requester_note,
    )
    if not res.ok:
        requests_list = list_user_activation_requests(user.id)
        return (
            render_template(
                "activation/request.html",
                user=user,
                requests_list=requests_list,
                form_data={
                    "unique_code": unique_code,
                    "requested_role": requested_role,
                    "requester_note": requester_note,
                },
                error=res.message,
            ),
            res.status_code,
        )

    flash(res.message, "success")
    return redirect(url_for("acc_activation.request_page"))


@acc_activation_bp.route("/activation/requests/<int:req_id>/cancel", methods=["POST"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def cancel_request(req_id: int):
    user = g.current_acc_user
    ok, msg, status_code = cancel_activation_request(requester=user, req_id=req_id)
    flash(msg, "info" if ok else "danger")
    if not ok:
        requests_list = list_user_activation_requests(user.id)
        return (
            render_template(
                "activation/request.html",
                user=user,
                requests_list=requests_list,
                form_data={},
                error=msg,
            ),
            status_code,
        )
    return redirect(url_for("acc_activation.request_page"))
