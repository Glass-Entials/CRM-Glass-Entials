"""
routes/org.py
Organization management routes (User-facing):
- View Settings
- Create Organization
- Join Organization
- Switch Organization (already in app.py or here)
"""

from flask import Blueprint, render_template, redirect, url_for, flash, request, current_app
from flask_login import login_required, current_user
from model import db, Organization, OrganizationMember, OrgMemberRole, UserRole
from utils.tenant import get_active_org, get_user_orgs, switch_org
from utils.security import require_roles, role_value
import random
import string

org_bp = Blueprint("org", __name__, url_prefix="/org")

def generate_unique_code(length=6):
    chars = string.ascii_uppercase + string.digits
    while True:
        code = ''.join(random.choices(chars, k=length))
        if not Organization.query.filter_by(unique_code=code).first():
            return code

@org_bp.route("/settings", methods=["GET"])
@login_required
def organization_settings():
    active_org = get_active_org()
    user_orgs = get_user_orgs()
    
    subscription = None
    if active_org:
        members = OrganizationMember.query.filter_by(
            organization_id=active_org.id, status='active'
        ).all()
        from model import SaaSSubscription
        subscription = SaaSSubscription.query.filter_by(organization_id=active_org.id).first()
    else:
        members = []
        
    from services.whatsmarketing_service import WhatsMarketingService

    wa_settings = WhatsMarketingService.get_safe_settings_view(active_org.id) if active_org else None
    is_org_admin = role_value(current_user) == UserRole.ADMIN.value

    return render_template(
        "org/settings.html", 
        active_org=active_org, 
        user_orgs=user_orgs, 
        members=members,
        subscription=subscription,
        wa_settings=wa_settings,
        is_org_admin=is_org_admin,
    )


@org_bp.route("/settings/whatsmarketing", methods=["POST"])
@login_required
@require_roles(UserRole.ADMIN)
def save_whatsmarketing_settings():
    from services.whatsmarketing_service import WhatsMarketingService

    active_org = get_active_org()
    if not active_org:
        flash("No active organization found.", "error")
        return redirect(url_for("org.organization_settings"))

    webhook_url = request.form.get("webhook_url", "")
    is_enabled = request.form.get("is_enabled") == "1"
    actor_id = current_user.employee.id if current_user.employee else None

    try:
        WhatsMarketingService.save_settings(
            org_id=active_org.id,
            webhook_url_input=webhook_url,
            is_enabled=is_enabled,
            actor_id=actor_id,
        )
        db.session.commit()
        flash("WhatsMarketing webhook integration settings saved.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed saving WhatsMarketing settings")
        flash("Could not save WhatsMarketing settings. Please try again.", "error")

    return redirect(url_for("org.organization_settings"))


@org_bp.route("/create", methods=["POST"])
@login_required
def create_organization():
    if get_active_org():
        flash("You are already part of an organization. You cannot create another one.", "error")
        return redirect(url_for("org.organization_settings"))

    name = request.form.get("name", "").strip()
    if not name:
        flash("Organization name is required.", "error")
        return redirect(url_for("org.organization_settings"))
        
    # Generate slug
    import re
    base_slug = re.sub(r'[^a-zA-Z0-9]+', '-', name.lower()).strip('-')
    
    org = Organization(
        name=name,
        unique_code=generate_unique_code(),
        created_by=current_user.id
    )
    db.session.add(org)
    db.session.flush() # To get org.id
    
    org.slug = f"{base_slug}-{org.id}"
    
    # Add creator as owner (owner counts as 1 member)
    from services.org_limits import check_member_limit
    # Flush so we can check org.member_count = 0 for new org, always allowed
    member = OrganizationMember(
        organization_id=org.id,
        user_id=current_user.id,
        role=OrgMemberRole.OWNER,
        status='active'
    )
    db.session.add(member)
    db.session.commit()
    
    # Switch to the new org
    switch_org(org.id)
    flash(f"Organization '{name}' created successfully!", "success")
    return redirect(url_for("org.organization_settings"))


@org_bp.route("/join", methods=["POST"])
@login_required
def join_organization():
    if get_active_org():
        flash("You are already part of an organization. You cannot join another one.", "error")
        return redirect(url_for("org.organization_settings"))

    code = request.form.get("code", "").strip().upper()
    if not code:
        flash("Unique code is required to join.", "error")
        return redirect(url_for("org.organization_settings"))
        
    org = Organization.query.filter_by(unique_code=code).first()
    if not org:
        flash("Invalid organization code.", "error")
        return redirect(url_for("org.organization_settings"))
        
    if org.is_suspended:
        flash("This organization is currently suspended.", "error")
        return redirect(url_for("org.organization_settings"))
        
    # Check if already a member
    existing = OrganizationMember.query.filter_by(
        user_id=current_user.id,
        organization_id=org.id
    ).first()
    
    if existing:
        if existing.status != 'active':
            existing.status = 'active'
            db.session.commit()
            switch_org(org.id)
            flash(f"Rejoined '{org.name}' successfully.", "success")
        else:
            flash(f"You are already a member of '{org.name}'.", "info")
            switch_org(org.id)
    else:
        # Enforce member limit server-side
        from services.org_limits import check_member_limit
        allowed, reason = check_member_limit(org)
        if not allowed:
            flash(reason, "error")
            return redirect(url_for("org.organization_settings"))
        member = OrganizationMember(
            organization_id=org.id,
            user_id=current_user.id,
            role=OrgMemberRole.MEMBER,
            status='active'
        )
        db.session.add(member)
        db.session.commit()
        switch_org(org.id)
        flash(f"Successfully joined '{org.name}'.", "success")
        
    return redirect(url_for("org.organization_settings"))
