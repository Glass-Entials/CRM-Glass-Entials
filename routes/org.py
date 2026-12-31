"""
routes/org.py
Organization management routes (User-facing):
- View Settings
- Create Organization
- Join Organization
- Switch Organization (already in app.py or here)
"""

from datetime import datetime
from urllib.parse import quote_plus
from flask import Blueprint, abort, render_template, redirect, url_for, flash, request, current_app
from flask_login import login_required, current_user
from sqlalchemy import inspect as sa_inspect, update as sa_update
from model import (
    db,
    AccActivationRequest,
    AccActivationRequestStatus,
    AccAuditLog,
    AccOrganization,
    AccUser,
    OrgAuditLog,
    Organization,
    OrganizationMember,
    OrgMemberRole,
    UserRole,
)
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
    wa_configs = WhatsMarketingService.list_webhook_configs_view(active_org.id) if active_org else []
    wa_photo_cfg = next(
        (c for c in wa_configs if c.get("event_type") == "measurement_photos_submitted"),
        None,
    )
    wa_events = WhatsMarketingService.event_choices()
    wa_legacy = WhatsMarketingService.get_legacy_migration_view(active_org.id) if active_org else None
    is_org_admin = role_value(current_user) == UserRole.ADMIN.value

    crm_org_member = None
    is_crm_org_admin_member = False
    acc_linked_org = None
    acc_pending_requests = []
    acc_can_launch_sso = False
    if active_org:
        crm_org_member = OrganizationMember.query.filter_by(
            organization_id=active_org.id,
            user_id=current_user.id,
            status="active",
        ).first()
        is_crm_org_admin_member = bool(
            crm_org_member
            and crm_org_member.role in (OrgMemberRole.OWNER, OrgMemberRole.ADMIN)
        )
        insp = sa_inspect(db.engine)
        if insp.has_table("acc_organization"):
            acc_linked_org = AccOrganization.query.filter_by(
                crm_organization_id=active_org.id
            ).first()
        emp_rec = getattr(current_user, "employee", None)
        emp_not_deleted = not bool(emp_rec and getattr(emp_rec, "is_deleted", False))
        acc_can_launch_sso = bool(
            _crm_user_eligible_for_sso(active_org, current_user)
            and emp_not_deleted
            and acc_linked_org is not None
            and acc_linked_org.status.value == "active"
        )
        if is_crm_org_admin_member and insp.has_table("acc_activation_request"):
            now_utc = datetime.utcnow()
            acc_pending_requests = (
                db.session.query(AccActivationRequest, AccUser)
                .join(AccUser, AccActivationRequest.requester_acc_user_id == AccUser.id)
                .filter(
                    AccActivationRequest.crm_organization_id == active_org.id,
                    AccActivationRequest.status == AccActivationRequestStatus.PENDING,
                    AccActivationRequest.expires_at > now_utc,
                )
                .order_by(AccActivationRequest.created_at.asc(), AccActivationRequest.id.asc())
                .all()
            )

    return render_template(
        "org/settings.html",
        active_org=active_org,
        user_orgs=user_orgs,
        members=members,
        subscription=subscription,
        wa_settings=wa_settings,
        wa_configs=wa_configs,
        wa_photo_cfg=wa_photo_cfg,
        wa_events=wa_events,
        wa_legacy=wa_legacy,
        is_org_admin=is_org_admin,
        is_crm_org_admin_member=is_crm_org_admin_member,
        acc_linked_org=acc_linked_org,
        acc_pending_requests=acc_pending_requests,
        acc_can_launch_sso=acc_can_launch_sso,
    )


def _require_authorized_crm_accounts_admin():
    """Verify live active CRM org access + org-scoped OWNER/ADMIN membership."""
    if not current_user.is_authenticated or not bool(getattr(current_user, "is_active", False)):
        abort(403)
    active_org = get_active_org()
    if not active_org or not active_org.has_crm_access:
        abort(403)
    member = OrganizationMember.query.filter_by(
        organization_id=active_org.id,
        user_id=current_user.id,
        status="active",
    ).first()
    if not member or member.role not in (OrgMemberRole.OWNER, OrgMemberRole.ADMIN):
        abort(403)
    return active_org, member


def _crm_user_eligible_for_sso(active_org, user) -> bool:
    """Verify active CRM membership (OrganizationMember or legacy/OAuth User/Employee link) and non-deleted employee."""
    from model import Employee

    if not active_org or not active_org.has_crm_access:
        return False
    if not getattr(user, "is_authenticated", False) or not bool(getattr(user, "is_active", False)):
        return False

    member_row = OrganizationMember.query.filter_by(
        organization_id=active_org.id,
        user_id=user.id,
    ).first()
    if member_row is not None:
        if str(member_row.status or "").strip().lower() != "active":
            return False
    else:
        emp_for_org = Employee.query.filter_by(
            user_id=user.id,
            organization_id=active_org.id,
        ).first()
        user_org_id = getattr(user, "organization_id", None)
        if (user_org_id is None or int(user_org_id) != int(active_org.id)) and emp_for_org is None:
            return False

    emp_rec = Employee.query.filter_by(
        user_id=user.id,
        organization_id=active_org.id,
    ).first()
    if emp_rec is not None and bool(emp_rec.is_deleted):
        return False
    return True


def _accounts_public_base_url() -> str:
    raw = str(current_app.config.get("ACCOUNTS_PUBLIC_BASE_URL") or "").strip().rstrip("/")
    return raw or "https://accounts.glassentials.in"


@org_bp.route("/settings/accounts/activate", methods=["POST"])
@login_required
def initiate_accounts_activation():
    from utils.accounts_handoff import sign_crm_accounts_handoff

    active_org, _member = _require_authorized_crm_accounts_admin()
    secret = str(current_app.config.get("CRM_ACCOUNTS_HANDOFF_SECRET") or "").strip()
    try:
        token = sign_crm_accounts_handoff(
            secret=secret,
            handoff_type="path_a_activate",
            crm_org_id=active_org.id,
            crm_user_id=current_user.id,
            ttl_seconds=120,
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("org.organization_settings") + "#accounts-integration-card")

    target_url = f"{_accounts_public_base_url()}/activation/handoff?token={quote_plus(token)}"
    return redirect(target_url)


@org_bp.route("/accounts/sso", methods=["GET", "POST"])
@login_required
def launch_accounts_sso():
    from utils.accounts_handoff import sign_crm_accounts_handoff

    active_org = get_active_org()
    if not _crm_user_eligible_for_sso(active_org, current_user):
        abort(403)

    insp = sa_inspect(db.engine)
    acc_org = (
        AccOrganization.query.filter_by(crm_organization_id=active_org.id).first()
        if insp.has_table("acc_organization")
        else None
    )
    if acc_org is None or acc_org.status.value != "active":
        flash(
            "GlassEntials Accounts has not been activated for this organization yet. Ask an Administrator to activate it.",
            "error",
        )
        return redirect(url_for("org.organization_settings") + "#accounts-integration-card")

    raw_next = (request.form.get("next_path") or request.args.get("next_path") or "").strip()
    extra_claims = None
    if (
        raw_next
        and len(raw_next) <= 250
        and raw_next.startswith("/")
        and not raw_next.startswith("//")
        and "\\" not in raw_next
    ):
        extra_claims = {"next_path": raw_next}

    secret = str(current_app.config.get("CRM_ACCOUNTS_HANDOFF_SECRET") or "").strip()
    try:
        token = sign_crm_accounts_handoff(
            secret=secret,
            handoff_type="sso_launch",
            crm_org_id=active_org.id,
            crm_user_id=current_user.id,
            ttl_seconds=120,
            extra_claims=extra_claims,
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("org.organization_settings") + "#accounts-integration-card")

    target_url = f"{_accounts_public_base_url()}/auth/sso?token={quote_plus(token)}"
    return redirect(target_url)


@org_bp.route("/settings/accounts/requests/<int:req_id>/approve", methods=["POST"])
@login_required
def approve_accounts_activation_request(req_id):
    from utils.accounts_handoff import sign_crm_accounts_handoff

    active_org, _member = _require_authorized_crm_accounts_admin()
    req_row = (
        db.session.query(AccActivationRequest)
        .filter(
            AccActivationRequest.id == int(req_id),
            AccActivationRequest.crm_organization_id == active_org.id,
        )
        .first()
    )
    if req_row is None:
        abort(404)
    if req_row.status != AccActivationRequestStatus.PENDING:
        flash("Activation request is no longer pending.", "error")
        return redirect(url_for("org.organization_settings") + "#accounts-integration-card"), 409
    if req_row.expires_at <= datetime.utcnow():
        db.session.execute(
            sa_update(AccActivationRequest)
            .where(
                AccActivationRequest.id == req_row.id,
                AccActivationRequest.status == AccActivationRequestStatus.PENDING,
            )
            .values(status=AccActivationRequestStatus.EXPIRED, pending_req_sentinel=None)
        )
        db.session.commit()
        flash("Activation request has expired.", "error")
        return redirect(url_for("org.organization_settings") + "#accounts-integration-card"), 410

    owner_mode = str(request.form.get("owner_mode") or "self").strip().lower()
    if owner_mode not in ("self", "designated"):
        flash("Select a valid Owner designation option.", "error")
        return redirect(url_for("org.organization_settings") + "#accounts-integration-card"), 400

    owner_email = ""
    if owner_mode == "designated":
        owner_email = str(request.form.get("designated_owner_email") or "").strip().lower()
        if "@" not in owner_email or "." not in owner_email.split("@", 1)[-1]:
            flash("Enter a valid email address for the designated Owner.", "error")
            return redirect(url_for("org.organization_settings") + "#accounts-integration-card"), 400

    secret = str(current_app.config.get("CRM_ACCOUNTS_HANDOFF_SECRET") or "").strip()
    extra = {"req_id": int(req_row.id), "owner_mode": owner_mode}
    if owner_mode == "designated":
        extra["owner_email"] = owner_email
    try:
        token = sign_crm_accounts_handoff(
            secret=secret,
            handoff_type="path_b_approve",
            crm_org_id=active_org.id,
            crm_user_id=current_user.id,
            ttl_seconds=120,
            extra_claims=extra,
        )
    except ValueError as exc:
        flash(str(exc), "error")
        return redirect(url_for("org.organization_settings") + "#accounts-integration-card")

    target_url = f"{_accounts_public_base_url()}/activation/approve-handoff?token={quote_plus(token)}"
    return redirect(target_url)


@org_bp.route("/settings/accounts/requests/<int:req_id>/reject", methods=["POST"])
@login_required
def reject_accounts_activation_request(req_id):
    active_org, _member = _require_authorized_crm_accounts_admin()
    now = datetime.utcnow()
    review_note = str(request.form.get("review_note") or "").strip()[:500] or None

    req_row = (
        db.session.query(AccActivationRequest)
        .filter(
            AccActivationRequest.id == int(req_id),
            AccActivationRequest.crm_organization_id == active_org.id,
        )
        .first()
    )
    if req_row is None:
        abort(404)
    if req_row.status != AccActivationRequestStatus.PENDING:
        flash("Activation request has already been processed.", "error")
        return redirect(url_for("org.organization_settings") + "#accounts-integration-card"), 409

    upd = db.session.execute(
        sa_update(AccActivationRequest)
        .where(
            AccActivationRequest.id == req_row.id,
            AccActivationRequest.crm_organization_id == active_org.id,
            AccActivationRequest.status == AccActivationRequestStatus.PENDING,
        )
        .values(
            status=AccActivationRequestStatus.REJECTED,
            reviewed_by_crm_user_id=current_user.id,
            review_note=review_note,
            reviewed_at=now,
            pending_req_sentinel=None,
            updated_at=now,
        )
    )
    if upd.rowcount != 1:
        db.session.rollback()
        flash("Activation request was concurrently processed.", "error")
        return redirect(url_for("org.organization_settings") + "#accounts-integration-card"), 409

    db.session.add(
        OrgAuditLog(
            organization_id=active_org.id,
            action="accounts_activation_rejected",
            performed_by=current_user.username,
            details=f"Rejected Accounts activation request #{req_row.id}",
            meta={"req_id": int(req_row.id)},
        )
    )
    db.session.add(
        AccAuditLog(
            actor_crm_user_id=current_user.id,
            event_type="activation.path_b.rejected",
            entity_type="acc_activation_request",
            entity_id=str(req_row.id),
            summary=f"CRM admin {current_user.id} rejected Path B request #{req_row.id} for CRM org #{active_org.id}",
            meta_json={"crm_organization_id": int(active_org.id), "has_review_note": bool(review_note)},
        )
    )
    db.session.commit()
    flash("Activation request rejected.", "success")
    return redirect(url_for("org.organization_settings") + "#accounts-integration-card")


def _require_org_for_whatsmarketing():
    active_org = get_active_org()
    if not active_org:
        flash("No active organization found.", "error")
        return None, None
    actor_id = current_user.employee.id if current_user.employee else None
    return active_org, actor_id


@org_bp.route("/settings/whatsmarketing/webhooks", methods=["POST"])
@login_required
@require_roles(UserRole.ADMIN)
def create_whatsmarketing_webhook():
    from services.whatsmarketing_service import WhatsMarketingService

    active_org, actor_id = _require_org_for_whatsmarketing()
    if not active_org:
        return redirect(url_for("org.organization_settings"))

    try:
        cfg = WhatsMarketingService.create_webhook_config(
            org_id=active_org.id,
            name=request.form.get("name", ""),
            event_type=request.form.get("event_type", ""),
            webhook_url=request.form.get("webhook_url", ""),
            is_enabled=request.form.get("is_enabled", "1") == "1",
            actor_id=actor_id,
        )
        db.session.commit()
        flash(
            f"Webhook '{cfg.name}' ({WhatsMarketingService.event_label(cfg.event_type)}) added successfully.",
            "success",
        )
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed creating WhatsMarketing webhook config")
        flash("Could not create WhatsMarketing webhook configuration.", "error")

    return redirect(url_for("org.organization_settings") + "#whatsmarketing-settings-card")


@org_bp.route("/settings/whatsmarketing/webhooks/<int:config_id>/edit", methods=["POST"])
@login_required
@require_roles(UserRole.ADMIN)
def edit_whatsmarketing_webhook(config_id):
    from services.whatsmarketing_service import WhatsMarketingService

    active_org, actor_id = _require_org_for_whatsmarketing()
    if not active_org:
        return redirect(url_for("org.organization_settings"))

    try:
        cfg = WhatsMarketingService.update_webhook_config(
            org_id=active_org.id,
            config_id=config_id,
            name=request.form.get("name", ""),
            event_type=request.form.get("event_type", ""),
            webhook_url_input=request.form.get("webhook_url", ""),
            is_enabled=request.form.get("is_enabled") == "1",
            actor_id=actor_id,
        )
        db.session.commit()
        flash(f"Webhook '{cfg.name}' updated cleanly.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed updating WhatsMarketing webhook config")
        flash("Could not update WhatsMarketing webhook configuration.", "error")

    return redirect(url_for("org.organization_settings") + "#whatsmarketing-settings-card")


@org_bp.route("/settings/whatsmarketing/webhooks/<int:config_id>/toggle", methods=["POST"])
@login_required
@require_roles(UserRole.ADMIN)
def toggle_whatsmarketing_webhook(config_id):
    from services.whatsmarketing_service import WhatsMarketingService

    active_org, actor_id = _require_org_for_whatsmarketing()
    if not active_org:
        return redirect(url_for("org.organization_settings"))

    raw_state = request.form.get("is_enabled")
    target_state = None if raw_state is None else (raw_state == "1")
    try:
        cfg = WhatsMarketingService.toggle_webhook_config(
            org_id=active_org.id,
            config_id=config_id,
            is_enabled=target_state,
            actor_id=actor_id,
        )
        db.session.commit()
        state_lbl = "enabled" if cfg.is_enabled else "disabled"
        flash(f"Webhook '{cfg.name}' is now {state_lbl}.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed toggling WhatsMarketing webhook config")
        flash("Could not update webhook status.", "error")

    return redirect(url_for("org.organization_settings") + "#whatsmarketing-settings-card")


@org_bp.route("/settings/whatsmarketing/webhooks/<int:config_id>/delete", methods=["POST"])
@login_required
@require_roles(UserRole.ADMIN)
def delete_whatsmarketing_webhook(config_id):
    from services.whatsmarketing_service import WhatsMarketingService

    active_org, _actor_id = _require_org_for_whatsmarketing()
    if not active_org:
        return redirect(url_for("org.organization_settings"))

    try:
        deleted_name = WhatsMarketingService.delete_webhook_config(
            org_id=active_org.id, config_id=config_id
        )
        db.session.commit()
        flash(
            f"Webhook '{deleted_name}' removed. Historical notification logs remain preserved.",
            "success",
        )
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed deleting WhatsMarketing webhook config")
        flash("Could not delete webhook configuration.", "error")

    return redirect(url_for("org.organization_settings") + "#whatsmarketing-settings-card")


@org_bp.route("/settings/whatsmarketing/webhooks/<int:config_id>/verify", methods=["POST"])
@login_required
@require_roles(UserRole.ADMIN)
def verify_whatsmarketing_webhook(config_id):
    from services.whatsmarketing_service import WhatsMarketingService

    active_org, _actor_id = _require_org_for_whatsmarketing()
    if not active_org:
        return redirect(url_for("org.organization_settings"))

    try:
        res = WhatsMarketingService.verify_webhook_config(
            org_id=active_org.id, config_id=config_id
        )
        state_note = "enabled" if res["is_enabled"] else "currently disabled"
        flash(
            f"Safe check passed for '{res['name']}' ({res['event_label']}, {res['masked_hint']}; {state_note}). No WhatsApp message sent.",
            "success",
        )
    except ValueError as exc:
        flash(f"Configuration check failed: {exc}", "error")
    except Exception:
        current_app.logger.exception("Failed verifying WhatsMarketing webhook config")
        flash("Could not verify webhook configuration.", "error")

    return redirect(url_for("org.organization_settings") + "#whatsmarketing-settings-card")


@org_bp.route("/settings/whatsmarketing/migrate-legacy", methods=["POST"])
@login_required
@require_roles(UserRole.ADMIN)
def migrate_legacy_whatsmarketing():
    from services.whatsmarketing_service import WhatsMarketingService

    active_org, actor_id = _require_org_for_whatsmarketing()
    if not active_org:
        return redirect(url_for("org.organization_settings"))

    action = request.form.get("action", "MIGRATE")
    target_event = request.form.get("target_event_type", "")
    webhook_name = request.form.get("webhook_name", "")
    try:
        cfg = WhatsMarketingService.migrate_legacy_settings(
            org_id=active_org.id,
            action=action,
            target_event_type=target_event,
            webhook_name=webhook_name,
            actor_id=actor_id,
        )
        db.session.commit()
        if cfg:
            flash(
                f"Legacy webhook confirmed and migrated to '{WhatsMarketingService.event_label(cfg.event_type)}'.",
                "success",
            )
        else:
            flash("Legacy single-webhook notice dismissed.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed migrating legacy WhatsMarketing settings")
        flash("Could not migrate legacy configuration.", "error")

    return redirect(url_for("org.organization_settings") + "#whatsmarketing-settings-card")


@org_bp.route("/settings/whatsmarketing", methods=["POST"])
@login_required
@require_roles(UserRole.ADMIN)
def save_whatsmarketing_settings():
    from services.whatsmarketing_service import WhatsMarketingService

    active_org, actor_id = _require_org_for_whatsmarketing()
    if not active_org:
        return redirect(url_for("org.organization_settings"))

    event_type = (request.form.get("event_type") or "").strip()
    if not event_type:
        flash("Please select an explicit CRM event type in WhatsMarketing Webhook Management.", "error")
        return redirect(url_for("org.organization_settings") + "#whatsmarketing-settings-card")

    webhook_url = request.form.get("webhook_url", "")
    is_enabled = request.form.get("is_enabled") == "1"

    try:
        WhatsMarketingService.save_settings(
            org_id=active_org.id,
            webhook_url_input=webhook_url,
            is_enabled=is_enabled,
            actor_id=actor_id,
            event_type=event_type,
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

    return redirect(url_for("org.organization_settings") + "#whatsmarketing-settings-card")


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
            from services.crm_accounts_sync import sync_crm_member_to_accounts

            sync_crm_member_to_accounts(crm_org_id=org.id, crm_user_id=current_user.id)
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
        from services.crm_accounts_sync import sync_crm_member_to_accounts

        sync_crm_member_to_accounts(crm_org_id=org.id, crm_user_id=current_user.id)
        switch_org(org.id)
        flash(f"Successfully joined '{org.name}'.", "success")
        
    return redirect(url_for("org.organization_settings"))
