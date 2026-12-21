"""Best-effort CRM -> Accounts membership synchronization helpers.

Invoked after CRM organization/member mutations when shared `crm_db` Accounts tables
exist, ensuring eligible CRM employees are provisioned, suspended, removed, or
reactivated promptly without leaking CRM failures or breaking CRM-only schemas.
"""

from __future__ import annotations

import datetime
from typing import Optional

from flask import current_app
from sqlalchemy import inspect as sa_inspect

from accounts.activation.sync import (
    sync_crm_org_members_in_tx,
    sync_single_member_in_locked_org,
)
from accounts.repositories.crm_reader import CRMReaderRepository
from model import (
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccOrgWorkspace,
    db,
)

_REQUIRED_ACC_TABLES = frozenset(
    {"acc_organization", "acc_org_workspace", "acc_user", "acc_org_member"}
)


def _accounts_tables_present() -> bool:
    try:
        tables = set(sa_inspect(db.engine).get_table_names())
        return _REQUIRED_ACC_TABLES.issubset(tables)
    except Exception:
        return False


def sync_crm_member_to_accounts(
    *,
    crm_org_id: Optional[int],
    crm_user_id: Optional[int],
) -> None:
    """Sync a single CRM user/member state into the linked Accounts organization if active."""
    if not crm_org_id or not crm_user_id or crm_org_id <= 0 or crm_user_id <= 0:
        return
    if not _accounts_tables_present():
        return

    try:
        acc_org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .with_for_update()
            .filter(
                AccOrganization.crm_organization_id == int(crm_org_id),
                AccOrganization.origin == AccOrganizationOrigin.CRM_LINKED,
                AccOrganization.status == AccOrganizationStatus.ACTIVE,
            )
            .one_or_none()
        )
        if acc_org is None:
            db.session.rollback()
            return

        ws = (
            db.session.query(AccOrgWorkspace)
            .populate_existing()
            .filter(AccOrgWorkspace.acc_organization_id == int(acc_org.id))
            .one_or_none()
        )
        if ws is None or not bool(ws.crm_sync_enabled):
            db.session.rollback()
            return

        crm_org = CRMReaderRepository.get_organization_by_id(int(crm_org_id))
        if crm_org is None or not crm_org.has_crm_access:
            db.session.rollback()
            return

        crm_state = CRMReaderRepository.get_org_member_state(
            int(crm_org_id), int(crm_user_id)
        )
        sync_single_member_in_locked_org(
            acc_org=acc_org,
            crm_user_id=int(crm_user_id),
            crm_state=crm_state,
            now=datetime.datetime.utcnow(),
            emit_downgrade_audit=True,
        )
        ws.last_crm_sync_at = datetime.datetime.utcnow()
        db.session.commit()
    except Exception:
        db.session.rollback()
        if current_app:
            current_app.logger.warning(
                "CRM->Accounts member sync skipped after error (crm_org_id=%s, crm_user_id=%s)",
                crm_org_id,
                crm_user_id,
                exc_info=True,
            )


def sync_crm_org_to_accounts(*, crm_org_id: Optional[int]) -> None:
    """Reconcile linked Accounts org lifecycle state and active members from CRM."""
    if not crm_org_id or crm_org_id <= 0:
        return
    if not _accounts_tables_present():
        return

    try:
        acc_org = (
            db.session.query(AccOrganization)
            .populate_existing()
            .filter(
                AccOrganization.crm_organization_id == int(crm_org_id),
                AccOrganization.origin == AccOrganizationOrigin.CRM_LINKED,
            )
            .one_or_none()
        )
        if acc_org is None:
            db.session.rollback()
            return

        from accounts.activation.services import sync_crm_org_lifecycle_state

        lifecycle = sync_crm_org_lifecycle_state(acc_org)
        if (
            acc_org.status == AccOrganizationStatus.ACTIVE
            and not lifecycle.get("crm_paused")
            and lifecycle.get("crm_sync_enabled")
        ):
            locked_org = (
                db.session.query(AccOrganization)
                .populate_existing()
                .with_for_update()
                .filter(AccOrganization.id == int(acc_org.id))
                .one_or_none()
            )
            if locked_org is not None:
                sync_crm_org_members_in_tx(
                    locked_org,
                    now=datetime.datetime.utcnow(),
                )
                db.session.commit()
    except Exception:
        db.session.rollback()
        if current_app:
            current_app.logger.warning(
                "CRM->Accounts org sync skipped after error (crm_org_id=%s)",
                crm_org_id,
                exc_info=True,
            )
