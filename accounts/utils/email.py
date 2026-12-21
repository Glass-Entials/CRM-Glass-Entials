"""Transactional SMTP & template rendering utility for GlassEntials Accounts.

Never logs OTP codes, password reset secrets, session tokens, or OAuth secrets.
Supports dependency injection via `app.extensions["acc_mail_sender"]` or
`ACCOUNTS_MAIL_SUPPRESS_SEND=True` in isolated local/test runs.
"""

from __future__ import annotations

import logging
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formatdate, make_msgid
from typing import Optional

from flask import current_app, has_app_context, render_template

logger = logging.getLogger(__name__)


def _resolve_smtp_settings() -> dict[str, object]:
    cfg = current_app.config if has_app_context() else {}
    return {
        "host": str(cfg.get("MAIL_SERVER") or os.environ.get("MAIL_SERVER") or "smtp.gmail.com"),
        "port": int(cfg.get("MAIL_PORT") or os.environ.get("MAIL_PORT") or 587),
        "use_tls": (
            bool(cfg["MAIL_USE_TLS"])
            if "MAIL_USE_TLS" in cfg
            else str(os.environ.get("MAIL_USE_TLS", "true")).lower() == "true"
        ),
        "username": str(cfg.get("MAIL_USERNAME") or os.environ.get("MAIL_USERNAME") or ""),
        "password": str(cfg.get("MAIL_PASSWORD") or os.environ.get("MAIL_PASSWORD") or ""),
        "sender": str(
            cfg.get("MAIL_DEFAULT_SENDER")
            or os.environ.get("MAIL_DEFAULT_SENDER")
            or "noreply@glassentials.in"
        ),
        "sender_name": str(
            cfg.get("MAIL_SENDER_NAME")
            or os.environ.get("ACCOUNTS_MAIL_SENDER_NAME")
            or "GlassEntials Accounts"
        ),
        "suppress_send": bool(cfg.get("ACCOUNTS_MAIL_SUPPRESS_SEND", False)),
    }


def _mask_email(recipient: str) -> str:
    raw = str(recipient or "").strip()
    if "@" not in raw:
        return "***"
    local, domain = raw.split("@", 1)
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}***@{domain}"


def send_accounts_email(
    *,
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
    category: str = "transactional",
) -> bool:
    """Deliver an Accounts transactional email safely without logging secrets."""
    recipient = str(to_email or "").strip().lower()
    if not recipient or "@" not in recipient:
        return False

    if has_app_context():
        custom_sender = current_app.extensions.get("acc_mail_sender")
        if callable(custom_sender):
            try:
                return bool(
                    custom_sender(
                        to_email=recipient,
                        subject=subject,
                        html_body=html_body,
                        text_body=text_body,
                        category=category,
                    )
                )
            except Exception as exc:
                logger.error(
                    "[AccountsEmail] Custom sender error category=%s recipient=%s err=%s",
                    category,
                    _mask_email(recipient),
                    type(exc).__name__,
                )
                return False

    settings = _resolve_smtp_settings()
    if settings["suppress_send"]:
        logger.info(
            "[AccountsEmail] Delivery suppressed category=%s recipient=%s",
            category,
            _mask_email(recipient),
        )
        return True

    if not settings["username"] or not settings["password"]:
        logger.warning(
            "[AccountsEmail] SMTP credentials unconfigured; skipping category=%s recipient=%s",
            category,
            _mask_email(recipient),
        )
        return False

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = f"{settings['sender_name']} <{settings['sender']}>"
        msg["To"] = recipient
        msg["Date"] = formatdate(localtime=False)
        domain = str(settings["sender"]).split("@")[-1] if "@" in str(settings["sender"]) else "glassentials.in"
        msg["Message-ID"] = make_msgid(domain=domain)

        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        with smtplib.SMTP(str(settings["host"]), int(settings["port"]), timeout=15) as server:
            server.ehlo()
            if settings["use_tls"]:
                server.starttls()
                server.ehlo()
            server.login(str(settings["username"]), str(settings["password"]))
            server.sendmail(str(settings["sender"]), [recipient], msg.as_string())

        logger.info(
            "[AccountsEmail] Sent category=%s recipient=%s",
            category,
            _mask_email(recipient),
        )
        return True
    except smtplib.SMTPException as exc:
        logger.error(
            "[AccountsEmail] SMTP failure category=%s recipient=%s err=%s",
            category,
            _mask_email(recipient),
            type(exc).__name__,
        )
    except Exception as exc:
        logger.error(
            "[AccountsEmail] Unexpected failure category=%s recipient=%s err=%s",
            category,
            _mask_email(recipient),
            type(exc).__name__,
        )
    return False


def send_otp_email(
    *,
    to_email: str,
    full_name: str,
    purpose: str,
    otp_code: str,
    ttl_minutes: int = 10,
    max_attempts: int = 5,
) -> bool:
    """Render and send a purpose-specific Accounts OTP email."""
    template_map = {
        "email_verify": (
            "Verify your GlassEntials Accounts email",
            "emails/verify_email.html",
            "emails/verify_email.txt",
        ),
        "password_reset": (
            "Reset your GlassEntials Accounts password",
            "emails/password_reset.html",
            "emails/password_reset.txt",
        ),
        "login_2fa": (
            "Your GlassEntials Accounts two-factor sign-in code",
            "emails/login_2fa.html",
            "emails/login_2fa.txt",
        ),
    }
    if purpose not in template_map:
        raise ValueError(f"Unsupported OTP email purpose '{purpose}'.")

    subject, html_tpl, txt_tpl = template_map[purpose]
    ctx = {
        "full_name": full_name or "there",
        "otp_code": otp_code,
        "ttl_minutes": int(ttl_minutes),
        "max_attempts": int(max_attempts),
        "purpose": purpose,
    }
    html_body = render_template(html_tpl, **ctx)
    text_body = render_template(txt_tpl, **ctx)
    return send_accounts_email(
        to_email=to_email,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
        category=f"otp.{purpose}",
    )


def send_security_notice_email(
    *,
    to_email: str,
    full_name: str,
    headline: str,
    message_text: str,
) -> bool:
    """Send a security notification email (e.g., password changed / OAuth linked)."""
    ctx = {
        "full_name": full_name or "there",
        "headline": headline,
        "message_text": message_text,
    }
    html_body = render_template("emails/security_notice.html", **ctx)
    text_body = render_template("emails/security_notice.txt", **ctx)
    return send_accounts_email(
        to_email=to_email,
        subject=f"GlassEntials Accounts security notice: {headline}",
        html_body=html_body,
        text_body=text_body,
        category="security_notice",
    )


def send_invitation_email(
    *,
    to_email: str,
    org_name: str,
    role_name: str,
    inviter_name: str,
    accept_url: str,
    expires_hours: int,
    is_owner_designation: bool = False,
) -> bool:
    """Send an expiring team or designated-owner invitation link cleanly."""
    role_label = role_name.replace("_", " ").title()
    subject = (
        f"You are designated Owner for {org_name} on GlassEntials Accounts"
        if is_owner_designation
        else f"Invitation to join {org_name} on GlassEntials Accounts ({role_label})"
    )
    ctx = {
        "org_name": org_name,
        "role_label": role_label,
        "inviter_name": inviter_name or "Workspace Administrator",
        "accept_url": accept_url,
        "expires_hours": int(expires_hours),
        "is_owner_designation": bool(is_owner_designation),
    }
    html_body = render_template("emails/team_invitation.html", **ctx)
    text_body = render_template("emails/team_invitation.txt", **ctx)
    return send_accounts_email(
        to_email=to_email,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
        category="invitation.owner" if is_owner_designation else "invitation.member",
    )


def send_activation_notice_email(
    *,
    to_email: str,
    recipient_name: str,
    subject: str,
    headline: str,
    message_text: str,
    action_url: Optional[str] = None,
    action_label: Optional[str] = None,
) -> bool:
    """Send a CRM organization activation lifecycle notice without exposing secrets."""
    ctx = {
        "recipient_name": recipient_name or "there",
        "headline": headline,
        "message_text": message_text,
        "action_url": action_url,
        "action_label": action_label or "Open Portal",
    }
    html_body = render_template("emails/activation_notice.html", **ctx)
    text_body = render_template("emails/activation_notice.txt", **ctx)
    return send_accounts_email(
        to_email=to_email,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
        category="activation.notice",
    )
