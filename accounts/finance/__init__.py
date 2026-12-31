"""GlassEntials Accounts Portal Finance package & tenant workspace context helpers."""

from __future__ import annotations

import os
from typing import Optional

from flask import Blueprint, g, render_template, send_file

from accounts.security import acc_login_required, require_acc_permissions, require_active_org
from model import Product
from services.finance import resolve_crm_org_id_for_acc_org, static_uploads_dir

acc_finance_bp = Blueprint("acc_finance", __name__)


def get_finance_crm_context() -> tuple[Optional[object], Optional[int], Optional[object]]:
    """Return `(acc_org, crm_org_id, acc_user)` for the active workspace."""
    acc_org = getattr(g, "active_acc_org", None)
    acc_user = getattr(g, "current_acc_user", None)
    crm_org_id = resolve_crm_org_id_for_acc_org(acc_org)
    return acc_org, crm_org_id, acc_user


def render_crm_link_required_page(module_name: str):
    """Graceful notice when an Accounts-only workspace opens shared CRM Finance modules."""
    acc_org = getattr(g, "active_acc_org", None)
    return (
        render_template(
            "finance/crm_link_required.html",
            org=acc_org,
            module_name=module_name,
        ),
        200,
    )


@acc_finance_bp.route("/finance-media/<folder>/<path:filename>", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def finance_media(folder: str, filename: str):
    """Serve Finance logos/signatures safely from repo static/uploads with traversal guards."""
    allowed_folders = {"logos", "signatures", "quotation_items"}
    if folder not in allowed_folders:
        return ("Not found", 404)
    cleaned = str(filename or "").strip()
    if not cleaned or ".." in cleaned or "/" in cleaned or "\\" in cleaned or "\x00" in cleaned:
        return ("Not found", 404)
    base_dir = os.path.realpath(static_uploads_dir(folder))
    target = os.path.realpath(os.path.join(base_dir, cleaned))
    if not target.startswith(base_dir + os.sep) or not os.path.isfile(target):
        return ("Not found", 404)
    resp = send_file(target, as_attachment=False, conditional=False)
    resp.headers["Cache-Control"] = "no-store"
    return resp


def list_org_products(crm_org_id: int) -> list[Product]:
    """Read active CRM products/pricing catalog for Quotation & Invoice item selection."""
    return (
        Product.query.filter(
            Product.organization_id == int(crm_org_id),
            Product.is_deleted.isnot(True),
        )
        .order_by(Product.name.asc())
        .all()
    )
