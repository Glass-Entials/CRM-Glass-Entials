"""Workspace overview dashboard scoped by `@require_active_org` & `dashboard.view`."""

from __future__ import annotations

import datetime

from flask import g, render_template
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.exc import SQLAlchemyError

from accounts.dashboard import acc_dash_bp
from accounts.organizations.services import (
    list_active_usable_memberships,
    list_pending_invitations_for_user,
)
from accounts.repositories.crm_reader import CRMDashboardHealthDTO, CRMReaderRepository
from accounts.security import (
    acc_login_required,
    limit_by_user,
    normalize_role,
    require_acc_permissions,
    require_active_org,
)
from model import (
    AccInvitation,
    AccMemberStatus,
    AccOrgMember,
    AccOrganizationOrigin,
    db,
)


@acc_dash_bp.route("/dashboard", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("dashboard.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def home():
    from accounts.activation.services import sync_crm_org_lifecycle_state

    user = g.current_acc_user
    org = g.active_acc_org
    member = g.active_acc_member
    crm_lifecycle = getattr(g, "active_crm_lifecycle", None)
    if crm_lifecycle is None:
        crm_lifecycle = sync_crm_org_lifecycle_state(org, actor_acc_user_id=user.id)

    active_member_count = (
        db.session.query(AccOrgMember.id)
        .filter(
            AccOrgMember.acc_organization_id == org.id,
            AccOrgMember.status == AccMemberStatus.ACTIVE,
        )
        .count()
    )
    now = datetime.datetime.utcnow()
    pending_org_invites_count = (
        db.session.query(AccInvitation.id)
        .filter(
            AccInvitation.acc_organization_id == org.id,
            AccInvitation.accepted_at.is_(None),
            AccInvitation.revoked_at.is_(None),
            AccInvitation.expires_at > now,
        )
        .count()
    )

    health = CRMDashboardHealthDTO()
    recent_invoices = []
    recent_orders = []
    if org.origin == AccOrganizationOrigin.CRM_LINKED and org.crm_organization_id:
        health = CRMReaderRepository.get_dashboard_health_summary(org.crm_organization_id)
        try:
            tables = set(sa_inspect(db.engine).get_table_names())
            if "invoice" in tables:
                recent_invoices = CRMReaderRepository.list_invoices(
                    org.crm_organization_id, limit=3
                )
            if "order_master" in tables:
                recent_orders = CRMReaderRepository.list_orders(
                    org.crm_organization_id, limit=3
                )
        except SQLAlchemyError:
            recent_invoices = []
            recent_orders = []

    switcher_orgs = list_active_usable_memberships(user.id)
    pending_invites = list_pending_invitations_for_user(user.email)
    return render_template(
        "dashboard/index.html",
        user=user,
        org=org,
        workspace=org.workspace,
        member=member,
        role_name=normalize_role(member.role),
        active_member_count=active_member_count,
        pending_org_invites_count=pending_org_invites_count,
        health=health,
        recent_invoices=recent_invoices,
        recent_orders=recent_orders,
        switcher_orgs=switcher_orgs,
        pending_invites=pending_invites,
        crm_lifecycle=crm_lifecycle,
    )
