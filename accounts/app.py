"""Independent Flask Application Factory for GlassEntials Accounts Portal."""

from __future__ import annotations

from flask import Flask, jsonify, redirect, url_for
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
            return redirect(url_for("acc_auth.account_status"))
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

    from accounts.auth import acc_auth_bp
    from accounts.auth import routes as _acc_auth_routes  # noqa: F401

    app.register_blueprint(acc_auth_bp)

    install_crm_read_guard(app)
    install_audit_immutability_guards()
    _register_core_routes(app)
    _register_error_handlers(app)

    return app
