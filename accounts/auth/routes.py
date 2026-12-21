"""Flask routes for GlassEntials Accounts Phase 3 Authentication & Identity."""

from __future__ import annotations

import time
from typing import Optional

from flask import flash, g, redirect, render_template, request, session, url_for

from accounts.auth import acc_auth_bp
from accounts.auth.forms import is_safe_next_url, normalize_email
from accounts.auth.oauth import (
    OAUTH_TX_TTL_SECONDS,
    build_oauth_authorization_url,
    confirm_pending_oauth_link,
    handle_oauth_callback,
    is_oauth_provider_configured,
)
from accounts.auth.services import (
    GENERIC_OTP_REQUEST_NOTICE,
    SESSION_PENDING_2FA_KEY,
    SESSION_PENDING_OAUTH_LINK_KEY,
    SESSION_PENDING_RESET_EMAIL_KEY,
    SESSION_PENDING_VERIFY_EMAIL_KEY,
    authenticate_password_login,
    confirm_password_reset,
    finalize_authenticated_session,
    is_mandatory_two_fa_enabled,
    issue_email_otp,
    logout_accounts_session,
    register_user,
    request_password_reset,
    resend_verification_otp,
    set_two_factor_enabled,
    verify_registration_email,
    verify_two_factor_login,
)
from accounts.security import (
    acc_login_required,
    limit_by_account,
    limit_by_ip,
    limit_by_user,
)
from model import AccOAuthIdentity, AccOtpPurpose, AccUser, db


def _client_ip() -> Optional[str]:
    return request.remote_addr


def _post_login_redirect() -> str:
    candidate = is_safe_next_url(request.args.get("next") or request.form.get("next"))
    if candidate:
        return candidate
    return url_for("acc_auth.account_status")


def _provider_flags() -> dict[str, bool]:
    return {
        "google_enabled": is_oauth_provider_configured("google"),
        "microsoft_enabled": is_oauth_provider_configured("microsoft"),
    }


@acc_auth_bp.route("/register", methods=["GET", "POST"])
@limit_by_account("ACCOUNTS_RL_LOGIN")
def register():
    if request.method == "GET":
        return render_template("auth/signup.html", form_data={}, error=None, **_provider_flags())

    full_name = request.form.get("full_name", "")
    email = request.form.get("email", "")
    phone = request.form.get("phone", "")
    password = request.form.get("password", "")
    confirm_password = request.form.get("confirm_password", "")

    res = register_user(
        full_name=full_name,
        email=email,
        phone=phone,
        password=password,
        confirm_password=confirm_password,
        client_ip=_client_ip(),
    )
    if not res.ok:
        return (
            render_template(
                "auth/signup.html",
                form_data={"full_name": full_name, "email": email, "phone": phone},
                error=res.message,
                **_provider_flags(),
            ),
            400,
        )

    session[SESSION_PENDING_VERIFY_EMAIL_KEY] = res.email
    flash(res.message, "info")
    return redirect(url_for("acc_auth.verify_email"))


@acc_auth_bp.route("/verify-email", methods=["GET", "POST"])
@limit_by_account("ACCOUNTS_RL_LOGIN")
def verify_email():
    staged_email = session.get(SESSION_PENDING_VERIFY_EMAIL_KEY, "")
    if request.method == "GET":
        query_email = normalize_email(request.args.get("email"))
        return render_template(
            "auth/verify_email.html",
            email=query_email or staged_email or "",
            error=None,
        )

    email = request.form.get("email") or staged_email or ""
    otp_code = request.form.get("otp_code", "")
    ok, msg, _user = verify_registration_email(email=email, otp_code=otp_code)
    if not ok:
        return (
            render_template("auth/verify_email.html", email=email, error=msg),
            400,
        )

    session.pop(SESSION_PENDING_VERIFY_EMAIL_KEY, None)
    flash(msg, "success")
    return redirect(url_for("acc_auth.login"))


@acc_auth_bp.route("/verify-email/resend", methods=["POST"])
@limit_by_account("ACCOUNTS_RL_OTP_REQUEST")
@limit_by_ip("ACCOUNTS_RL_OTP_REQUEST")
def resend_verify_email():
    email = request.form.get("email") or session.get(SESSION_PENDING_VERIFY_EMAIL_KEY, "")
    if normalize_email(email):
        session[SESSION_PENDING_VERIFY_EMAIL_KEY] = normalize_email(email)
    ok, msg, _wait = resend_verification_otp(email=email, client_ip=_client_ip())
    if not ok:
        return (
            render_template("auth/verify_email.html", email=email, error=msg),
            429,
        )
    flash(msg, "info")
    return redirect(url_for("acc_auth.verify_email"))


@acc_auth_bp.route("/login", methods=["GET", "POST"])
@limit_by_account("ACCOUNTS_RL_LOGIN")
@limit_by_ip("ACCOUNTS_RL_LOGIN")
def login():
    next_url = is_safe_next_url(request.args.get("next") or request.form.get("next")) or ""
    if request.method == "GET":
        return render_template(
            "auth/login.html",
            identifier="",
            next_url=next_url,
            error=None,
            **_provider_flags(),
        )

    identifier = request.form.get("identifier", "")
    password = request.form.get("password", "")
    res = authenticate_password_login(
        identifier=identifier,
        password=password,
        client_ip=_client_ip(),
    )

    if res.status == "authenticated" and res.user is not None:
        finalize_authenticated_session(res.user)
        return redirect(_post_login_redirect())

    if res.status == "two_fa_required" and res.user is not None:
        session[SESSION_PENDING_2FA_KEY] = {
            "user_id": res.user.id,
            "email": res.user.email,
            "next_url": next_url,
            "initiated_at": time.time(),
        }
        flash(res.message, "info")
        return redirect(url_for("acc_auth.two_factor_verify"))

    if res.status == "email_unverified" and res.user is not None:
        session[SESSION_PENDING_VERIFY_EMAIL_KEY] = res.user.email
        flash(res.message, "warning")
        return redirect(url_for("acc_auth.verify_email"))

    return (
        render_template(
            "auth/login.html",
            identifier=identifier,
            next_url=next_url,
            error=res.message,
            **_provider_flags(),
        ),
        401,
    )


@acc_auth_bp.route("/2fa", methods=["GET", "POST"])
@limit_by_ip("ACCOUNTS_RL_LOGIN")
def two_factor_verify():
    pending = session.get(SESSION_PENDING_2FA_KEY)
    if not isinstance(pending, dict) or not pending.get("user_id"):
        return redirect(url_for("acc_auth.login"))

    if (time.time() - float(pending.get("initiated_at") or 0)) > OAUTH_TX_TTL_SECONDS:
        session.pop(SESSION_PENDING_2FA_KEY, None)
        flash("Two-factor verification session expired. Please sign in again.", "warning")
        return redirect(url_for("acc_auth.login"))

    if request.method == "GET":
        return render_template(
            "auth/two_factor.html",
            email_hint=pending.get("email", ""),
            error=None,
        )

    otp_code = request.form.get("otp_code", "")
    ok, msg, user = verify_two_factor_login(
        user_id=int(pending["user_id"]),
        otp_code=otp_code,
    )
    if not ok or user is None:
        return (
            render_template(
                "auth/two_factor.html",
                email_hint=pending.get("email", ""),
                error=msg,
            ),
            401,
        )

    next_url = is_safe_next_url(pending.get("next_url"))
    finalize_authenticated_session(user)
    return redirect(next_url or url_for("acc_auth.account_status"))


@acc_auth_bp.route("/2fa/resend", methods=["POST"])
@limit_by_ip("ACCOUNTS_RL_OTP_REQUEST")
def two_factor_resend():
    pending = session.get(SESSION_PENDING_2FA_KEY)
    if not isinstance(pending, dict) or not pending.get("user_id"):
        return redirect(url_for("acc_auth.login"))
    user = db.session.get(AccUser, int(pending["user_id"]))
    if user is None or not bool(user.is_active):
        session.pop(SESSION_PENDING_2FA_KEY, None)
        return redirect(url_for("acc_auth.login"))

    res = issue_email_otp(user, AccOtpPurpose.LOGIN_2FA, client_ip=_client_ip())
    if not res.issued and res.reason == "cooldown":
        return (
            render_template(
                "auth/two_factor.html",
                email_hint=pending.get("email", ""),
                error=f"Please wait {res.retry_after_seconds} seconds before requesting another code.",
            ),
            429,
        )
    flash(GENERIC_OTP_REQUEST_NOTICE, "info")
    return redirect(url_for("acc_auth.two_factor_verify"))


@acc_auth_bp.route("/forgot-password", methods=["GET", "POST"])
@limit_by_account("ACCOUNTS_RL_OTP_REQUEST")
@limit_by_ip("ACCOUNTS_RL_OTP_REQUEST")
def forgot_password():
    if request.method == "GET":
        return render_template("auth/forgot_password.html", email="", error=None)

    email = request.form.get("email", "")
    ok, msg, _wait = request_password_reset(email=email, client_ip=_client_ip())
    if not ok:
        return (
            render_template("auth/forgot_password.html", email=email, error=msg),
            429,
        )

    norm_email = normalize_email(email)
    if norm_email:
        session[SESSION_PENDING_RESET_EMAIL_KEY] = norm_email
    flash(msg, "info")
    return redirect(url_for("acc_auth.reset_password"))


@acc_auth_bp.route("/reset-password", methods=["GET", "POST"])
@limit_by_account("ACCOUNTS_RL_LOGIN")
def reset_password():
    staged_email = session.get(SESSION_PENDING_RESET_EMAIL_KEY, "")
    if request.method == "GET":
        return render_template(
            "auth/reset_password.html",
            email=staged_email or "",
            error=None,
        )

    email = request.form.get("email") or staged_email or ""
    otp_code = request.form.get("otp_code", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    ok, msg, _field = confirm_password_reset(
        email=email,
        otp_code=otp_code,
        new_password=new_password,
        confirm_password=confirm_password,
    )
    if not ok:
        return (
            render_template("auth/reset_password.html", email=email, error=msg),
            400,
        )

    session.pop(SESSION_PENDING_RESET_EMAIL_KEY, None)
    flash(msg, "success")
    return redirect(url_for("acc_auth.login"))


@acc_auth_bp.route("/logout", methods=["POST"])
def logout():
    logout_accounts_session()
    flash("You have been signed out.", "info")
    return redirect(url_for("acc_auth.login"))


@acc_auth_bp.route("/<provider>/login", methods=["GET"])
@limit_by_ip("ACCOUNTS_RL_LOGIN")
def oauth_start(provider: str):
    redirect_uri = url_for("acc_auth.oauth_callback", provider=provider, _external=True)
    auth_url, err = build_oauth_authorization_url(
        provider_name=provider,
        redirect_uri=redirect_uri,
    )
    if err or not auth_url:
        status = 404 if err == "Unsupported OAuth provider." else 400
        return (
            render_template(
                "auth/login.html",
                identifier="",
                next_url="",
                error=err or "OAuth sign-in unavailable.",
                **_provider_flags(),
            ),
            status,
        )
    return redirect(auth_url)


@acc_auth_bp.route("/<provider>/callback", methods=["GET"])
@limit_by_ip("ACCOUNTS_RL_LOGIN")
def oauth_callback(provider: str):
    res = handle_oauth_callback(
        provider_name=provider,
        code=request.args.get("code"),
        state=request.args.get("state"),
        provider_error=request.args.get("error"),
        client_ip=_client_ip(),
    )
    if res.status == "authenticated" and res.user is not None:
        finalize_authenticated_session(res.user)
        return redirect(url_for("acc_auth.account_status"))

    if res.status == "two_fa_required" and res.user is not None:
        session[SESSION_PENDING_2FA_KEY] = {
            "user_id": res.user.id,
            "email": res.user.email,
            "next_url": "",
            "initiated_at": time.time(),
        }
        flash(res.message, "info")
        return redirect(url_for("acc_auth.two_factor_verify"))

    if res.status == "link_confirmation_required":
        flash(res.message, "info")
        return redirect(url_for("acc_auth.oauth_link_confirm"))

    if res.status == "email_verification_required" and res.user is not None:
        session[SESSION_PENDING_VERIFY_EMAIL_KEY] = res.user.email
        flash(res.message, "warning")
        return redirect(url_for("acc_auth.verify_email"))

    return (
        render_template(
            "auth/login.html",
            identifier="",
            next_url="",
            error=res.message,
            **_provider_flags(),
        ),
        res.http_status,
    )


@acc_auth_bp.route("/oauth/link-confirm", methods=["GET", "POST"])
@limit_by_ip("ACCOUNTS_RL_LOGIN")
def oauth_link_confirm():
    pending = session.get(SESSION_PENDING_OAUTH_LINK_KEY)
    if not isinstance(pending, dict) or not pending.get("acc_user_id"):
        return redirect(url_for("acc_auth.login"))

    target_user = db.session.get(AccUser, int(pending["acc_user_id"]))
    has_password = bool(target_user and target_user.password_hash)

    if request.method == "GET":
        return render_template(
            "auth/oauth_link_confirm.html",
            provider=str(pending.get("provider") or "").title(),
            email=pending.get("provider_email", ""),
            has_password=has_password,
            error=None,
        )

    confirm_method = request.form.get("confirm_method", "password" if has_password else "otp")
    res = confirm_pending_oauth_link(
        pending_payload=pending,
        confirm_method=confirm_method,
        password=request.form.get("password"),
        otp_code=request.form.get("otp_code"),
    )
    if res.status == "authenticated" and res.user is not None:
        finalize_authenticated_session(res.user)
        flash(res.message, "success")
        return redirect(url_for("acc_auth.account_status"))

    if res.status == "two_fa_required" and res.user is not None:
        session.pop(SESSION_PENDING_OAUTH_LINK_KEY, None)
        session[SESSION_PENDING_2FA_KEY] = {
            "user_id": res.user.id,
            "email": res.user.email,
            "next_url": "",
            "initiated_at": time.time(),
        }
        flash(res.message, "info")
        return redirect(url_for("acc_auth.two_factor_verify"))

    if res.status == "email_verification_required" and res.user is not None:
        session.pop(SESSION_PENDING_OAUTH_LINK_KEY, None)
        session[SESSION_PENDING_VERIFY_EMAIL_KEY] = res.user.email
        flash(res.message, "warning")
        return redirect(url_for("acc_auth.verify_email"))

    if res.http_status == 409:
        session.pop(SESSION_PENDING_OAUTH_LINK_KEY, None)

    return (
        render_template(
            "auth/oauth_link_confirm.html",
            provider=str(pending.get("provider") or "").title(),
            email=pending.get("provider_email", ""),
            has_password=has_password,
            error=res.message,
        ),
        res.http_status,
    )


@acc_auth_bp.route("/oauth/link-send-otp", methods=["POST"])
@limit_by_ip("ACCOUNTS_RL_OTP_REQUEST")
def oauth_link_send_otp():
    pending = session.get(SESSION_PENDING_OAUTH_LINK_KEY)
    if not isinstance(pending, dict) or not pending.get("acc_user_id"):
        return redirect(url_for("acc_auth.login"))
    user = db.session.get(AccUser, int(pending["acc_user_id"]))
    if user is None or not bool(user.is_active):
        session.pop(SESSION_PENDING_OAUTH_LINK_KEY, None)
        return redirect(url_for("acc_auth.login"))

    res = issue_email_otp(user, AccOtpPurpose.EMAIL_VERIFY, client_ip=_client_ip())
    if not res.issued and res.reason == "cooldown":
        return (
            render_template(
                "auth/oauth_link_confirm.html",
                provider=str(pending.get("provider") or "").title(),
                email=pending.get("provider_email", ""),
                has_password=bool(user.password_hash),
                error=f"Please wait {res.retry_after_seconds} seconds before requesting another code.",
            ),
            429,
        )
    flash("A confirmation verification code has been sent to your email.", "info")
    return redirect(url_for("acc_auth.oauth_link_confirm"))


@acc_auth_bp.route("/account", methods=["GET"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def account_status():
    from accounts.activation.services import evaluate_crm_user_deactivation

    user = g.current_acc_user
    linked = (
        db.session.query(AccOAuthIdentity)
        .filter(AccOAuthIdentity.acc_user_id == user.id)
        .all()
    )
    crm_info = evaluate_crm_user_deactivation(user)
    return render_template(
        "auth/account.html",
        user=user,
        linked_providers=[row.provider.value for row in linked],
        mandatory_two_fa=is_mandatory_two_fa_enabled(),
        crm_info=crm_info,
        error=None,
    )


@acc_auth_bp.route("/account/crm/unlink-send-otp", methods=["POST"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_OTP_REQUEST")
def crm_unlink_send_otp():
    user = g.current_acc_user
    if user.crm_user_id is None:
        flash("No CRM identity is linked to your profile.", "info")
        return redirect(url_for("acc_auth.account_status"))
    res = issue_email_otp(user, AccOtpPurpose.EMAIL_VERIFY, client_ip=_client_ip())
    if not res.issued and res.reason == "cooldown":
        flash(
            f"Please wait {res.retry_after_seconds} seconds before requesting another verification code.",
            "warning",
        )
        return redirect(url_for("acc_auth.account_status")), 429
    flash("A confirmation verification code has been sent to your email.", "info")
    return redirect(url_for("acc_auth.account_status"))


@acc_auth_bp.route("/account/crm/unlink", methods=["POST"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def crm_unlink_self():
    from accounts.activation.services import evaluate_crm_user_deactivation, unlink_own_crm_identity

    user = g.current_acc_user
    confirm_method = request.form.get(
        "confirm_method",
        "password" if user.password_hash else "otp",
    )
    ok, msg, status_code = unlink_own_crm_identity(
        user=user,
        confirm_method=confirm_method,
        password=request.form.get("password"),
        otp_code=request.form.get("otp_code"),
    )
    if not ok:
        linked = (
            db.session.query(AccOAuthIdentity)
            .filter(AccOAuthIdentity.acc_user_id == user.id)
            .all()
        )
        return (
            render_template(
                "auth/account.html",
                user=user,
                linked_providers=[row.provider.value for row in linked],
                mandatory_two_fa=is_mandatory_two_fa_enabled(),
                crm_info=evaluate_crm_user_deactivation(user),
                error=msg,
            ),
            status_code,
        )
    flash(msg, "success")
    return redirect(url_for("acc_auth.account_status"))


@acc_auth_bp.route("/2fa/toggle", methods=["POST"])
@acc_login_required
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def toggle_two_factor():
    user = g.current_acc_user
    desired = str(request.form.get("enabled") or "").strip().lower() in ("1", "true", "on", "yes")
    ok, msg = set_two_factor_enabled(
        user=user,
        enabled=desired,
        current_password=request.form.get("current_password"),
    )
    if not ok:
        from accounts.activation.services import evaluate_crm_user_deactivation

        linked = (
            db.session.query(AccOAuthIdentity)
            .filter(AccOAuthIdentity.acc_user_id == user.id)
            .all()
        )
        return (
            render_template(
                "auth/account.html",
                user=user,
                linked_providers=[row.provider.value for row in linked],
                mandatory_two_fa=is_mandatory_two_fa_enabled(),
                crm_info=evaluate_crm_user_deactivation(user),
                error=msg,
            ),
            400,
        )
    flash(msg, "success")
    return redirect(url_for("acc_auth.account_status"))
