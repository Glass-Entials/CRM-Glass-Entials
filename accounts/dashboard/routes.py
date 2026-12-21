"""Workspace overview dashboard scoped by `@require_active_org` & `dashboard.view`."""

from __future__ import annotations

from flask import g, render_template

from accounts.dashboard import acc_dash_bp
from accounts.organizations.services import (
    list_active_usable_memberships,
    list_pending_invitations_for_user,
)
from accounts.security import (
    acc_login_required,
    limit_by_user,
    normalize_role,
    require_acc_permissions,
    require_active_org,
)
from model import AccMemberStatus, AccOrgMember, db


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
        switcher_orgs=switcher_orgs,
        pending_invites=pending_invites,
        crm_lifecycle=crm_lifecycle,
    )
