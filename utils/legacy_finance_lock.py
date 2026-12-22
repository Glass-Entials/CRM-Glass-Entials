"""Legacy CRM Finance route lockdown helper.

Once Finance modules are migrated to the GlassEntials Accounts Portal,
the legacy CRM blueprints remain registered strictly so bookmarks, deep links,
and legacy API probes return an explicit Accounts migration boundary rather
than 404 or mutating migrated financial tables from CRM.
"""

from flask import jsonify, make_response, render_template, request
from flask_login import current_user


def register_legacy_finance_lock(bp, *, module_title: str, target_path: str):
    """Attach a before_request guard locking down a migrated CRM Finance blueprint."""

    @bp.before_request
    def _block_migrated_finance_requests():
        # Preserve Flask-Login unauthenticated redirect / 401 behavior.
        if not getattr(current_user, "is_authenticated", False):
            return None

        resolved_target = target_path
        path = (request.path or "").lower()
        if path.startswith("/payments/received"):
            resolved_target = "/payments/received"
        elif path.startswith("/payments/"):
            resolved_target = "/payments/due"

        accept = (request.headers.get("Accept") or "").lower()
        is_api_or_binary = (
            "/api/" in path
            or request.is_json
            or "application/json" in accept
            or path.endswith("/pdf")
            or path.endswith("/generate")
            or path.endswith("/export")
            or "/receipt/" in path
            or "/attachment/" in path
        )

        if request.method in {"POST", "PUT", "PATCH", "DELETE"} or is_api_or_binary:
            return (
                jsonify(
                    {
                        "success": False,
                        "migrated": True,
                        "module": module_title,
                        "target_path": resolved_target,
                        "error": (
                            f"{module_title} has moved to GlassEntials Accounts Portal. "
                            "Direct CRM finance mutations and exports are disabled."
                        ),
                    }
                ),
                403,
            )

        from model import Organization, db

        active_org = None
        org_id = getattr(current_user, "organization_id", None)
        if org_id:
            active_org = db.session.get(Organization, org_id)

        resp = make_response(
            render_template(
                "accounts/migrated_to_accounts.html",
                module_title=module_title,
                target_path=resolved_target,
                active_org=active_org,
            ),
            200,
        )
        resp.headers["Cache-Control"] = "no-store"
        return resp
