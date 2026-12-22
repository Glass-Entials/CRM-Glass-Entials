"""Shared Finance domain helpers for GlassEntials Accounts & CRM."""

from __future__ import annotations

import os
from typing import Optional

from flask import current_app, has_app_context

from model import AccOrganization, AccUser, Employee, Organization, QuotationSettings, db


def repo_root_path() -> str:
    """Return the repository root path regardless of whether CRM or Accounts initialized Flask."""
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def static_uploads_dir(*parts: str) -> str:
    """Return path inside `<repo_root>/static/uploads/...` creating it if absent."""
    base = os.path.join(repo_root_path(), "static", "uploads", *parts)
    os.makedirs(base, exist_ok=True)
    return base


def private_receipts_dir() -> str:
    """Return private receipt storage directory aligned with CRM & Accounts."""
    if has_app_context():
        configured = current_app.config.get("PRIVATE_UPLOAD_FOLDER")
        if configured:
            target = os.path.join(configured, "receipts")
            os.makedirs(target, exist_ok=True)
            return target
    target = os.path.join(repo_root_path(), "private_uploads", "receipts")
    os.makedirs(target, exist_ok=True)
    return target


def resolve_crm_org_id_for_acc_org(acc_org: Optional[AccOrganization]) -> Optional[int]:
    """Return `crm_organization_id` for a CRM-linked `AccOrganization`, else None."""
    if acc_org is None or acc_org.crm_organization_id is None:
        return None
    org_row = db.session.get(Organization, int(acc_org.crm_organization_id))
    return int(org_row.id) if org_row is not None else None


def resolve_actor_employee_id(
    acc_user: Optional[AccUser],
    crm_org_id: int,
) -> Optional[int]:
    """Resolve active CRM `Employee.id` for `acc_user` (or org fallback for FK integrity)."""
    if acc_user is not None and acc_user.crm_user_id:
        own = (
            Employee.query.filter(
                Employee.organization_id == int(crm_org_id),
                Employee.user_id == int(acc_user.crm_user_id),
                Employee.is_deleted.isnot(True),
            )
            .order_by(Employee.id.asc())
            .first()
        )
        if own is not None:
            return int(own.id)

    fallback = (
        Employee.query.filter(
            Employee.organization_id == int(crm_org_id),
            Employee.is_deleted.isnot(True),
        )
        .order_by(Employee.id.asc())
        .first()
    )
    return int(fallback.id) if fallback is not None else None


def get_or_create_finance_settings(crm_org_id: int) -> QuotationSettings:
    """Fetch `QuotationSettings` for `crm_org_id`, creating defaults if missing."""
    settings = QuotationSettings.query.filter_by(organization_id=int(crm_org_id)).first()
    if settings is None:
        settings = QuotationSettings(organization_id=int(crm_org_id))
        db.session.add(settings)
        db.session.commit()
    return settings
