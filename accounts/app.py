"""Independent Flask Application Factory for GlassEntials Accounts Portal."""

from __future__ import annotations

import os
from pathlib import Path

from flask import Flask, g, jsonify, redirect, url_for
from flask_login import current_user
from flask_talisman import Talisman
from sqlalchemy import text
from werkzeug.middleware.proxy_fix import ProxyFix

from accounts.config import build_accounts_config, validate_accounts_config
from accounts.extensions import (
    acc_csrf,
    acc_limiter,
    acc_login_manager,
    acc_migrate,
    db,
)
from accounts.security.audit import install_audit_immutability_guards
from accounts.security.db_guard import CRMWriteForbiddenError, install_crm_read_guard
from accounts.security.rate_limits import validate_rate_limit_config
from model import AccUser


def _configure_login_manager(app: Flask) -> None:
    acc_login_manager.init_app(app)
    acc_login_manager.session_protection = "strong"
    acc_login_manager.login_view = None

    @acc_login_manager.user_loader
    def _load_acc_user(user_id: str):
        try:
            uid = int(user_id)
        except (TypeError, ValueError):
            return None
        return db.session.get(AccUser, uid)


def _register_core_routes(app: Flask) -> None:
    @app.route("/", methods=["GET"])
    def index():
        if getattr(current_user, "is_authenticated", False) and isinstance(
            current_user._get_current_object(), AccUser
        ):
            return redirect(url_for("acc_dash.home"))
        return redirect(url_for("acc_auth.login"))

    @app.route("/health", methods=["GET"])
    def health():
        try:
            db.session.execute(text("SELECT 1"))
            return (
                jsonify(
                    {
                        "status": "ok",
                        "service": "glassentials-accounts",
                        "db": "connected",
                    }
                ),
                200,
            )
        except Exception:
            return (
                jsonify(
                    {
                        "status": "error",
                        "service": "glassentials-accounts",
                        "db": "unavailable",
                    }
                ),
                503,
            )


def _register_error_handlers(app: Flask) -> None:
    @app.errorhandler(400)
    def handle_400(_err):
        return jsonify({"error": "bad_request"}), 400

    @app.errorhandler(403)
    def handle_403(_err):
        return jsonify({"error": "forbidden"}), 403

    @app.errorhandler(404)
    def handle_404(_err):
        return jsonify({"error": "not_found"}), 404

    @app.errorhandler(429)
    def handle_429(_err):
        return jsonify({"error": "rate_limit_exceeded"}), 429

    @app.errorhandler(CRMWriteForbiddenError)
    def handle_crm_write_forbidden(_err):
        return jsonify({"error": "crm_write_forbidden"}), 403

    @app.errorhandler(500)
    def handle_500(_err):
        return jsonify({"error": "internal_server_error"}), 500


def create_app(test_config: dict | None = None) -> Flask:
    """Create and configure an isolated GlassEntials Accounts Flask application."""
    app = Flask("accounts")
    app.config.from_mapping(build_accounts_config())
    if test_config:
        app.config.update(test_config)

    # Enforce strict CRM read-only guard on Accounts by default.
    app.config.setdefault("ACCOUNTS_READONLY_CRM_GUARD", True)

    validate_accounts_config(app.config)
    validate_rate_limit_config(
        app.config,
        require_persistent_storage_in_prod=True,
    )

    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

    Talisman(
        app,
        force_https=bool(app.config.get("SESSION_COOKIE_SECURE", False)),
        strict_transport_security=bool(app.config.get("SESSION_COOKIE_SECURE", False)),
        frame_options="DENY",
        content_security_policy={
            "default-src": "'self'",
            "img-src": ["'self'", "data:"],
            "style-src": ["'self'", "https://fonts.googleapis.com"],
            "font-src": ["'self'", "https://fonts.gstatic.com"],
            "script-src": ["'self'"],
        },
        referrer_policy="strict-origin-when-cross-origin",
    )

    db.init_app(app)
    acc_csrf.init_app(app)
    acc_limiter.init_app(app)
    acc_migrate.init_app(app, db)
    _configure_login_manager(app)

    from accounts.activation import acc_activation_bp
    from accounts.activation import routes as _acc_activation_routes  # noqa: F401
    from accounts.auth import acc_auth_bp
    from accounts.auth import routes as _acc_auth_routes  # noqa: F401
    from accounts.dashboard import acc_dash_bp
    from accounts.dashboard import routes as _acc_dash_routes  # noqa: F401
    from accounts.finance import acc_finance_bp
    from accounts.finance import expenses as _acc_fin_expenses  # noqa: F401
    from accounts.finance import invoices as _acc_fin_invoices  # noqa: F401
    from accounts.finance import payments as _acc_fin_payments  # noqa: F401
    from accounts.finance import quotations as _acc_fin_quotations  # noqa: F401
    from accounts.finance import reports as _acc_fin_reports  # noqa: F401
    from accounts.finance import settings as _acc_fin_settings  # noqa: F401
    from accounts.memberships import acc_member_bp
    from accounts.memberships import routes as _acc_member_routes  # noqa: F401
    from accounts.organizations import acc_org_bp
    from accounts.organizations import routes as _acc_org_routes  # noqa: F401
    from accounts.organizations.services import list_active_usable_memberships
    from accounts.security.permissions import has_permission

    app.register_blueprint(acc_auth_bp)
    app.register_blueprint(acc_org_bp)
    app.register_blueprint(acc_member_bp)
    app.register_blueprint(acc_activation_bp)
    app.register_blueprint(acc_dash_bp)
    app.register_blueprint(acc_finance_bp)

    @app.context_processor
    def _inject_workspace_context():
        user = getattr(g, "current_acc_user", None)
        active_org = getattr(g, "active_acc_org", None)
        active_member = getattr(g, "active_acc_member", None)
        switcher_items = (
            list_active_usable_memberships(user.id)
            if isinstance(user, AccUser)
            else []
        )

        def _acc_has_perm(perm_key: str) -> bool:
            if active_member is None:
                return False
            return has_permission(active_member.role, perm_key)

        def _acc_asset_v(filename: str) -> str:
            static_root = app.static_folder or ""
            if static_root:
                target = Path(static_root) / filename
                try:
                    return str(int(os.stat(target).st_mtime))
                except OSError:
                    pass
            return "1"

        return {
            "acc_user": user,
            "acc_active_org": active_org,
            "acc_active_member": active_member,
            "acc_switcher_items": switcher_items,
            "acc_has_perm": _acc_has_perm,
            "acc_asset_v": _acc_asset_v,
        }

    def _format_indian_number(value, decimals: int = 2) -> str:
        if isinstance(value, str):
            value = value.replace(",", "").strip()
        if isinstance(value, str):
            value = value.replace(",", "").strip()
        try:
            num = float(value or 0.0)
        except (TypeError, ValueError):
            num = 0.0
        neg = num < 0
        num = abs(num)
        formatted = f"{num:.{decimals}f}"
        if "." in formatted:
            int_part, dec_part = formatted.split(".", 1)
            dec_suffix = f".{dec_part}"
        else:
            int_part, dec_suffix = formatted, ""
        if len(int_part) > 3:
            last3 = int_part[-3:]
            rest = int_part[:-3]
            groups = []
            while len(rest) > 2:
                groups.insert(0, rest[-2:])
                rest = rest[:-2]
            if rest:
                groups.insert(0, rest)
            int_part = ",".join(groups) + "," + last3
        return f"{'-' if neg else ''}{int_part}{dec_suffix}"

    @app.template_filter("inr")
    def _filter_inr(value, with_symbol: bool = True) -> str:
        formatted = _format_indian_number(value, 2)
        if not with_symbol:
            return formatted
        return f"-₹{formatted[1:]}" if formatted.startswith("-") else f"₹{formatted}"

    @app.template_filter("money")
    def _filter_money(value, currency: str = "INR") -> str:
        cur = str(currency or "INR").strip().upper()
        if cur in ("INR", "₹", "RS", "RS."):
            return _filter_inr(value, with_symbol=True)
        if isinstance(value, str):
            value = value.replace(",", "").strip()
        try:
            num = float(value or 0.0)
        except (TypeError, ValueError):
            num = 0.0
        neg = num < 0
        return f"{'-' if neg else ''}{cur} {abs(num):,.2f}"

    @app.template_filter("qmoney")
    def _filter_qmoney(value, currency: str = "INR", with_symbol: bool = True) -> str:
        from services.finance.quotations_service import get_currency_meta

        meta = get_currency_meta(currency)
        if meta["code"] == "INR":
            return _filter_inr(value, with_symbol=with_symbol)
        if isinstance(value, str):
            value = value.replace(",", "").strip()
        try:
            num = float(value or 0.0)
        except (TypeError, ValueError):
            num = 0.0
        neg = num < 0
        num_str = f"{abs(num):,.2f}"
        if not with_symbol:
            return f"{'-' if neg else ''}{num_str}"
        sym = meta["symbol"]
        sep = " " if (len(sym) > 1 and sym.replace(".", "").isalpha()) else ""
        return f"{'-' if neg else ''}{sym}{sep}{num_str}"

    @app.template_filter("std_date")
    def _filter_std_date(value) -> str:
        if not value:
            return "—"
        try:
            return value.strftime("%d %b %Y")
        except Exception:
            return str(value)

    @app.template_filter("std_datetime")
    def _filter_std_datetime(value) -> str:
        if not value:
            return "—"
        try:
            return value.strftime("%d %b %Y, %H:%M")
        except Exception:
            return str(value)

    @app.template_filter("origin_label")
    def _filter_origin_label(value) -> str:
        raw = getattr(value, "value", value)
        key = str(raw or "").strip().lower()
        if key == "crm_linked":
            return "CRM Linked"
        if key == "accounts_only":
            return "Standalone"
        return str(raw or "").replace("_", " ").title() or "Workspace"

    @app.template_filter("role_label")
    def _filter_role_label(value) -> str:
        raw = getattr(value, "value", value)
        txt = str(raw or "").strip().replace("_", " ")
        if txt.lower() == "admin":
            return "Administrator"
        return txt.title() if txt else "Member"

    @app.template_filter("status_tone")
    def _filter_status_tone(value) -> str:
        raw = getattr(value, "value", value)
        key = str(raw or "").strip().lower().replace("_", " ")
        if key in ("paid", "accepted", "approved", "active", "completed", "won"):
            return "success"
        if key in ("partially paid", "sent", "in progress", "approved active"):
            return "info"
        if key in ("pending", "draft", "unpaid", "pending owner", "pending review"):
            return "warn"
        if key in ("overdue", "rejected", "cancelled", "suspended", "expired", "failed"):
            return "danger"
        return "muted"

    install_crm_read_guard(app)
    install_audit_immutability_guards()
    _register_core_routes(app)
    _register_error_handlers(app)

    return app
