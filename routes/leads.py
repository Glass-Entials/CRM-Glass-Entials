import os
import re
from datetime import datetime
from flask import (
    Blueprint,
    render_template,
    request,
    flash,
    redirect,
    url_for,
    current_app,
    abort,
)
from flask_login import login_required, current_user
from utils.india_cities import canonicalize_city_name
from model import (
    db,
    Lead,
    Employee,
    LeadSource,
    LeadStatus,
    LeadActivity,
    LeadComment,
    LeadSystemLog,
    ActivityType,
    Customer,
    CustomerStatus,
    LeadFollowUp,
    FollowUpMethod,
    FollowUpOutcome,
    Task,
    TaskStatus,
)
from utils.exports import export_to_csv, export_to_excel, export_to_pdf
from utils.activity import log_activity, build_changes
from utils.lead_log import log_lead_event
from utils.notifications import create_notification
from utils.security import tenant_record_id
import pandas as pd

leads_bp = Blueprint("leads", __name__)


@leads_bp.route("/leads")
@login_required
def leads_list():
    org_id = current_user.organization_id
    query = Lead.query.filter_by(organization_id=org_id, is_deleted=False)
    
    assigned_to = request.args.get("assigned_to")
    if assigned_to:
        query = query.filter_by(assigned_to=int(assigned_to))
        
    all_leads = query.order_by(Lead.created_at.desc()).all()
    all_employees = Employee.query.filter_by(
        organization_id=org_id, is_deleted=False
    ).all()
    return render_template("leads/Lead.html", leads=all_leads, employees=all_employees)


@leads_bp.route("/view-lead/<int:lead_id>")
@login_required
def view_lead(lead_id):
    lead = Lead.query.filter_by(
        id=lead_id, organization_id=current_user.organization_id
    ).first_or_404()
    now_utc = datetime.utcnow()
    follow_ups = (
        LeadFollowUp.query.filter_by(lead_id=lead_id)
        .order_by(LeadFollowUp.created_at.desc())
        .all()
    )
    lead_tasks = (
        Task.query.filter_by(lead_id=lead_id, organization_id=current_user.organization_id)
        .order_by(Task.created_at.desc())
        .all()
    )
    all_employees = Employee.query.filter_by(
        organization_id=current_user.organization_id, is_deleted=False
    ).all()
    activities = (
        LeadActivity.query.filter_by(lead_id=lead_id, organization_id=current_user.organization_id)
        .order_by(LeadActivity.created_at.desc())
        .all()
    )
    is_manager = current_user.role.value in ["admin", "manager"]
    comments = (
        LeadComment.query.filter_by(lead_id=lead_id, organization_id=current_user.organization_id)
        .order_by(LeadComment.created_at.desc())
        .all()
    )
    system_logs = (
        LeadSystemLog.query.filter_by(lead_id=lead_id, organization_id=current_user.organization_id)
        .order_by(LeadSystemLog.created_at.desc())
        .limit(100)
        .all()
    )
    return render_template(
        "leads/lead_profile.html",
        lead=lead,
        now_utc=now_utc,
        follow_ups=follow_ups,
        lead_tasks=lead_tasks,
        employees=all_employees,
        TaskStatus=TaskStatus,
        activities=activities,
        ActivityType=ActivityType,
        is_manager=is_manager,
        comments=comments,
        system_logs=system_logs,
    )


@leads_bp.route("/add-lead-comment/<int:lead_id>", methods=["POST"])
@login_required
def add_lead_comment(lead_id):
    lead = Lead.query.filter_by(id=lead_id, organization_id=current_user.organization_id).first_or_404()
    text = request.form.get("comment", "").strip()
    if not text:
        flash("Comment cannot be empty.", "leadserror")
        return redirect(url_for("leads.view_lead", lead_id=lead_id))
    try:
        c = LeadComment(
            lead_id=lead.id,
            comment=text,
            created_by=current_user.employee.id,
            organization_id=current_user.organization_id,
        )
        db.session.add(c)
        snippet = (text[:60] + "…") if len(text) > 60 else text
        log_lead_event(lead.id, "comment_added", f"{current_user.employee.name} added a comment: \"{snippet}\"", "💬", current_user.employee.id, current_user.organization_id)
        log_activity(
            "comment_added",
            "lead",
            lead.name,
            current_user.organization_id,
            current_user.employee.id,
            lead.id,
            comment_text=text,
        )
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error adding comment: {str(e)}", exc_info=True)
        flash("Could not post comment.", "leadserror")
    return redirect(url_for("leads.view_lead", lead_id=lead_id) + "#lead-comments-block")


@leads_bp.route("/delete-lead-comment/<int:comment_id>", methods=["POST"])
@login_required
def delete_lead_comment(comment_id):
    c = LeadComment.query.filter_by(id=comment_id, organization_id=current_user.organization_id).first_or_404()
    lead_id = c.lead_id
    is_manager = current_user.role.value in ["admin", "manager"]
    if not is_manager and c.created_by != current_user.employee.id:
        flash("You cannot delete this comment.", "leadserror")
        return redirect(url_for("leads.view_lead", lead_id=lead_id))
    try:
        db.session.delete(c)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error deleting comment: {str(e)}", exc_info=True)
    return redirect(url_for("leads.view_lead", lead_id=lead_id) + "#lead-comments-block")


@leads_bp.route("/add-lead", methods=["GET", "POST"])
@login_required
def add_lead():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip() or None
        phone_raw = request.form.get("phone", "").strip()
        phone_digits = re.sub(r"\D", "", phone_raw)
        if len(phone_digits) == 12 and phone_digits.startswith("91"):
            phone_digits = phone_digits[2:]
        phone_number = phone_digits or None

        assigned_to_id = request.form.get("assigned_to")
        assigned_to_id = tenant_record_id(
            Employee, assigned_to_id, current_user.organization_id, is_deleted=False
        )

        def _render_add_lead_error():
            employees = Employee.query.filter_by(
                organization_id=current_user.organization_id, is_deleted=False
            ).all()
            return render_template("leads/addLead.html", employees=employees, form_data=request.form)

        if not name:
            flash("Full Name is required.", "leadserror")
            return _render_add_lead_error()

        if not phone_number and not email:
            flash("Please provide at least a Phone Number or Email.", "leadserror")
            return _render_add_lead_error()

        if phone_number and len(phone_number) != 10:
            flash("Phone number must be exactly 10 digits.", "leadserror")
            return _render_add_lead_error()

        # Check phone duplicate (active and trash)
        existing_phone = None
        trash_phone = None
        if phone_number:
            existing_phone = Lead.query.filter_by(
                phone_number=phone_number,
                organization_id=current_user.organization_id,
                is_deleted=False,
            ).first()
            if not existing_phone:
                trash_phone = Lead.query.filter_by(
                    phone_number=phone_number,
                    organization_id=current_user.organization_id,
                    is_deleted=True,
                ).first()

        # Check email duplicate (active and trash)
        existing_email = None
        trash_email = None
        if email:
            existing_email = Lead.query.filter_by(
                email=email,
                organization_id=current_user.organization_id,
                is_deleted=False,
            ).first()
            if not existing_email:
                trash_email = Lead.query.filter_by(
                    email=email,
                    organization_id=current_user.organization_id,
                    is_deleted=True,
                ).first()

        if existing_phone and existing_email:
            if existing_phone.id == existing_email.id:
                flash(
                    f"A lead with this phone number ({phone_number}) and email ({email}) already exists: '{existing_phone.name}'.",
                    "leadserror",
                )
            else:
                flash(
                    f"Phone number '{phone_number}' is already registered to '{existing_phone.name}', and email '{email}' is already registered to '{existing_email.name}'.",
                    "leadserror",
                )
            return _render_add_lead_error()

        if existing_phone:
            flash(
                f"A lead with phone number '{phone_number}' already exists in your organization: '{existing_phone.name}'. Please use a different phone number or view the existing lead.",
                "leadserror",
            )
            return _render_add_lead_error()

        if existing_email:
            flash(
                f"A lead with email '{email}' already exists in your organization: '{existing_email.name}'. Please use a different email address or view the existing lead.",
                "leadserror",
            )
            return _render_add_lead_error()

        if trash_phone:
            flash(
                f"A lead with phone number '{phone_number}' already exists in the Trash ('{trash_phone.name}'). Please restore it from Trash or use a different phone number.",
                "leadserror",
            )
            return _render_add_lead_error()

        if trash_email:
            flash(
                f"A lead with email '{email}' already exists in the Trash ('{trash_email.name}'). Please restore it from Trash or use a different email address.",
                "leadserror",
            )
            return _render_add_lead_error()

        source_map = {e.value: e for e in LeadSource}
        status_map = {e.value: e for e in LeadStatus}

        new_lead = Lead(
            name=name,
            email=email,
            phone_number=phone_number,
            company=request.form.get("company"),
            address=request.form.get("address"),
            city=canonicalize_city_name(request.form.get("city")),
            notes=request.form.get("notes", ""),
            source=source_map.get(request.form.get("source"), LeadSource.OTHER),
            status=status_map.get(request.form.get("status"), LeadStatus.NEW),
            created_by=current_user.employee.id,
            assigned_to=assigned_to_id,
            organization_id=current_user.organization_id,
            # GST Fields
            gst_number=request.form.get("gst_number", "").strip(),
            trade_name=request.form.get("trade_name", "").strip(),
            state=request.form.get("state", "").strip(),
            pincode=request.form.get("pincode", "").strip(),
            business_type=request.form.get("business_type", "").strip(),
            gst_status=request.form.get("gst_status", "").strip(),
        )
        try:
            db.session.add(new_lead)
            db.session.flush()

            # Notification for assignment
            if assigned_to_id:
                assignee = Employee.query.get(assigned_to_id)
                create_notification(
                    recipient_id=assigned_to_id,
                    title="New Lead Assigned",
                    message=f"You have been assigned a new lead: {new_lead.name}",
                    link=url_for("leads.view_lead", lead_id=new_lead.id),
                    sender_id=current_user.employee.id,
                    organization_id=current_user.organization_id,
                )
                assignee_name = assignee.name if assignee else "someone"
                log_lead_event(new_lead.id, "lead_assigned", f"Lead assigned to {assignee_name}.", "👤", current_user.employee.id, current_user.organization_id)

            log_lead_event(new_lead.id, "lead_created", f"{current_user.employee.name} created the lead.", "🌱", current_user.employee.id, current_user.organization_id)
            log_activity(
                "create",
                "lead",
                new_lead.name,
                current_user.organization_id,
                current_user.employee.id,
                new_lead.id,
            )

            # Link to call log if call_id is present
            call_id = request.args.get("call_id", type=int)
            if call_id:
                try:
                    from model import CallLog
                    call = CallLog.query.get(call_id)
                    if call and call.organization_id == current_user.organization_id:
                        call.lead_id = new_lead.id
                        call.caller_name_snapshot = new_lead.name
                except Exception as ex:
                    current_app.logger.error(f"Failed to link call log: {ex}")

            db.session.commit()
            flash("Lead added!", "leadssuccess")
            return redirect(url_for("leads.leads_list"))
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Error: {str(e)}", exc_info=True)
            flash("An error occurred. Please try again.", "leadserror")
            return redirect(url_for("leads.add_lead"))

    employees = Employee.query.filter_by(
        organization_id=current_user.organization_id, is_deleted=False
    ).all()
    return render_template("leads/addLead.html", employees=employees)


@leads_bp.route("/edit-lead/<int:lead_id>", methods=["GET", "POST"])
@login_required
def edit_lead(lead_id):
    lead = Lead.query.filter_by(
        id=lead_id, organization_id=current_user.organization_id
    ).first_or_404()
    if request.method == "POST":
        # ── Snapshot old values BEFORE any changes ─────────────────────────
        old_status = lead.status
        old_source = lead.source
        old_assignee_id = lead.assigned_to
        old_assignee_emp = Employee.query.get(old_assignee_id) if old_assignee_id else None
        old_assignee_name = old_assignee_emp.name if old_assignee_emp else "Unassigned"
        old_name = lead.name
        old_city = lead.city

        lead.name = request.form.get("name", "").strip()
        lead.email = request.form.get("email", "").strip() or None
        phone_raw = request.form.get("phone", "").strip()
        phone_digits = re.sub(r"\D", "", phone_raw)
        if len(phone_digits) == 12 and phone_digits.startswith("91"):
            phone_digits = phone_digits[2:]
        lead.phone_number = phone_digits
        assigned_to_id = request.form.get("assigned_to")
        source_map = {e.value: e for e in LeadSource}
        status_map = {e.value: e for e in LeadStatus}

        if not lead.name or (not lead.phone_number and not lead.email):
            flash("Name and either Phone or Email are required.", "leadserror")
            return redirect(url_for("leads.edit_lead", lead_id=lead_id))
            
        if lead.phone_number and len(lead.phone_number) != 10:
            flash("Phone number must be exactly 10 digits.", "leadserror")
            return redirect(url_for("leads.edit_lead", lead_id=lead_id))

        if lead.phone_number:
            existing_phone = Lead.query.filter(
                Lead.phone_number == lead.phone_number,
                Lead.organization_id == current_user.organization_id,
                Lead.id != lead.id,
                Lead.is_deleted == False,
            ).first()
            if existing_phone:
                flash(
                    f"A lead with phone number '{lead.phone_number}' already exists: '{existing_phone.name}'.",
                    "leadserror",
                )
                return redirect(url_for("leads.edit_lead", lead_id=lead_id))

        if lead.email:
            existing_email = Lead.query.filter(
                Lead.email == lead.email,
                Lead.organization_id == current_user.organization_id,
                Lead.id != lead.id,
                Lead.is_deleted == False,
            ).first()
            if existing_email:
                flash(
                    f"A lead with email '{lead.email}' already exists: '{existing_email.name}'.",
                    "leadserror",
                )
                return redirect(url_for("leads.edit_lead", lead_id=lead_id))

        try:
            new_assignee_id = tenant_record_id(
                Employee,
                assigned_to_id,
                current_user.organization_id,
                is_deleted=False,
            )
            lead.assigned_to = new_assignee_id

            new_source = source_map.get(request.form.get("source"), LeadSource.OTHER)
            lead.source = new_source
            new_status = status_map.get(request.form.get("status"), LeadStatus.NEW)
            lead.status = new_status
            lead.company = request.form.get("company", "").strip()
            lead.address = request.form.get("address", "").strip()
            lead.city = canonicalize_city_name(request.form.get("city", "")) or ""
            lead.notes = request.form.get("notes", "").strip()

            # GST Fields
            lead.gst_number = request.form.get("gst_number", "").strip()
            lead.trade_name = request.form.get("trade_name", "").strip()
            lead.state = request.form.get("state", "").strip()
            lead.pincode = request.form.get("pincode", "").strip()
            lead.business_type = request.form.get("business_type", "").strip()
            lead.gst_status = request.form.get("gst_status", "").strip()

            lead.updated_by = current_user.employee.id

            # ── Resolve new assignee name ─────────────────────────────────
            new_assignee_emp = Employee.query.get(new_assignee_id) if new_assignee_id else None
            new_assignee_name = new_assignee_emp.name if new_assignee_emp else "Unassigned"

            # ── Notification on reassignment ──────────────────────────────
            if new_assignee_id and new_assignee_id != old_assignee_id:
                create_notification(
                    recipient_id=new_assignee_id,
                    title="Lead Assigned to You",
                    message=f"Lead '{lead.name}' has been assigned to you.",
                    link=url_for("leads.view_lead", lead_id=lead.id),
                    sender_id=current_user.employee.id,
                    organization_id=current_user.organization_id,
                )
                log_lead_event(lead.id, "lead_assigned", f"Lead reassigned to {new_assignee_name} by {current_user.employee.name}.", "👤", current_user.employee.id, current_user.organization_id)

            if old_status and new_status and old_status != new_status:
                log_lead_event(lead.id, "status_changed", f"Status changed from {old_status.value} to {new_status.value} by {current_user.employee.name}.", "🔄", current_user.employee.id, current_user.organization_id)

            # ── Build structured change diff ──────────────────────────────
            changes = build_changes([
                ("Status",      old_status.value  if old_status  else "", new_status.value  if new_status  else ""),
                ("Source",      old_source.value  if old_source  else "", new_source.value  if new_source  else ""),
                ("Assigned To", old_assignee_name, new_assignee_name),
                ("Name",        old_name,          lead.name),
                ("City",        old_city or "",    lead.city or ""),
            ])

            log_activity(
                "update",
                "lead",
                lead.name,
                current_user.organization_id,
                current_user.employee.id,
                lead.id,
                changes=changes,
            )
            db.session.commit()
            flash("Lead updated!", "leadssuccess")
            return redirect(url_for("leads.leads_list"))
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Error: {str(e)}", exc_info=True)
            flash("An error occurred. Please try again.", "leadserror")
            return redirect(url_for("leads.edit_lead", lead_id=lead_id))

    employees = Employee.query.filter_by(
        organization_id=current_user.organization_id, is_deleted=False
    ).all()
    return render_template(
        "leads/editlead.html", lead=lead, lead_id=lead_id, employees=employees
    )


@leads_bp.route("/delete-lead/<int:lead_id>", methods=["POST"])
@login_required
def delete_lead(lead_id):
    lead = Lead.query.filter_by(
        id=lead_id, organization_id=current_user.organization_id
    ).first_or_404()
    lead.is_deleted = True
    lead.deleted_at = datetime.utcnow()
    lead.deleted_by = current_user.employee.id
    log_activity(
        "delete",
        "lead",
        lead.name,
        current_user.organization_id,
        current_user.employee.id,
        lead.id,
    )
    db.session.commit()
    flash("Lead deleted.", "leadssuccess")
    return redirect(url_for("leads.leads_list"))


@leads_bp.route("/export-leads/<string:format>")
@login_required
def export_leads(format):
    leads = (
        Lead.query.filter_by(
            organization_id=current_user.organization_id, is_deleted=False
        )
        .order_by(Lead.created_at.desc())
        .all()
    )
    data = []
    for l in leads:
        data.append(
            {
                "id": str(l.id),
                "name": str(l.name or ""),
                "email": str(l.email or ""),
                "phone": str(l.phone_number or ""),
                "company": str(l.company or "—"),
                "source": str(l.source.value if l.source else "—"),
                "status": str(l.status.value if l.status else "New"),
                "created_date": (
                    l.created_at.strftime("%Y-%m-%d") if l.created_at else "—"
                ),
                "assigned_to": (
                    l.assignee.user.username
                    if l.assignee and l.assignee.user
                    else "Unassigned"
                ),
            }
        )
    headers = [
        "ID",
        "Name",
        "Email",
        "Phone",
        "Company",
        "Source",
        "Status",
        "Created_Date",
        "Assigned_To",
    ]
    filename = f"leads_report_{format}.{'csv' if format == 'csv' else ('xlsx' if format == 'excel' else 'pdf')}"

    if format == "csv":
        return export_to_csv(data, headers, filename)
    elif format == "excel":
        return export_to_excel(data, headers, filename)
    elif format == "pdf":
        return export_to_pdf(data, headers, filename, title="Leads Management Report")

    flash("Invalid format.", "leadserror")
    return redirect(url_for("leads.leads_list"))


@leads_bp.route("/convert-lead/<int:lead_id>")
@login_required
def convert_lead(lead_id):
    lead = Lead.query.filter_by(
        id=lead_id, organization_id=current_user.organization_id
    ).first_or_404()
    if lead.converted_customer:
        flash("Already converted.", "leadserror")
        return redirect(url_for("leads.leads_list"))

    if lead.email:
        existing = (
            Customer.query.filter(
                (Customer.email == lead.email)
                | (Customer.phone_number == lead.phone_number)
            )
            .filter_by(organization_id=current_user.organization_id)
            .first()
        )
    else:
        existing = (
            Customer.query.filter(
                (Customer.phone_number == lead.phone_number)
            )
            .filter_by(organization_id=current_user.organization_id)
            .first()
        )
        
    if existing:
        if existing.is_deleted:
            flash(
                f"This customer already exists in the Trash. <a href='{url_for('trash.trash_list', module='customers', search=existing.phone_number)}'>Click here to restore it</a> before converting this lead.", 
                "leadserror"
            )
        else:
            flash("Customer already exists with this email/phone.", "leadserror")
        return redirect(url_for("leads.leads_list"))

    try:
        new_c = Customer(
            lead_id=lead.id,
            name=lead.name,
            email=lead.email,
            phone_number=lead.phone_number,
            address=lead.address,
            city=lead.city,
            company=lead.company,
            source=lead.source,
            status=CustomerStatus.NEW,
            notes=lead.notes,
            assigned_to=lead.assigned_to,
            created_by=current_user.employee.id,
            organization_id=current_user.organization_id,
            gst_number=lead.gst_number,
            trade_name=lead.trade_name,
            state=lead.state,
            pincode=lead.pincode,
            business_type=lead.business_type,
            gst_status=lead.gst_status,
        )
        lead.status = LeadStatus.ACTIVE
        db.session.add(new_c)
        db.session.flush()

        # Notification for assignment
        if new_c.assigned_to:
            create_notification(
                recipient_id=new_c.assigned_to,
                title="New Customer Assigned",
                message=f"A lead has been converted to a customer and assigned to you: {new_c.name}",
                link=url_for("customers.view_customer", customer_id=new_c.id),
                sender_id=current_user.employee.id,
                organization_id=current_user.organization_id,
            )

        log_activity(
            "customer_added",
            "customer",
            new_c.name,
            current_user.organization_id,
            current_user.employee.id,
            new_c.id,
            description=f"Converted Lead to Customer: {new_c.name}",
        )
        log_lead_event(lead.id, "lead_converted", f"{current_user.employee.name} converted this lead to a customer.", "🏆", current_user.employee.id, current_user.organization_id)
        db.session.commit()
        flash(f'Lead "{lead.name}" converted to customer!', "leadssuccess")
        return redirect(url_for("customers.customers_list"))
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error: {str(e)}", exc_info=True)
        flash("An error occurred. Please try again.", "leadserror")
        return redirect(url_for("leads.leads_list"))


@leads_bp.route("/add-activity/<int:lead_id>", methods=["POST"])
@login_required
def add_activity(lead_id):
    lead = Lead.query.filter_by(
        id=lead_id, organization_id=current_user.organization_id
    ).first_or_404()
    activity_type = request.form.get("activity_type")
    description = request.form.get("description", "").strip()

    if not activity_type or not description:
        flash("Activity type and description are required.", "leadserror")
        return redirect(url_for("leads.view_lead", lead_id=lead_id))

    try:
        type_map = {e.value: e for e in ActivityType}
        new_act = LeadActivity(
            lead_id=lead.id,
            activity_type=type_map.get(activity_type, ActivityType.OTHER),
            description=description,
            created_by=current_user.employee.id,
            organization_id=current_user.organization_id,
        )
        db.session.add(new_act)
        log_lead_event(lead.id, "activity_logged", f"{current_user.employee.name} logged a {activity_type}: \"{description[:60]}\"", "📝", current_user.employee.id, current_user.organization_id)
        db.session.commit()
        flash("Activity logged!", "leadssuccess")
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error: {str(e)}", exc_info=True)
        flash("An error occurred. Please try again.", "leadserror")

    return redirect(url_for("leads.view_lead", lead_id=lead_id))


@leads_bp.route("/delete-lead-activity/<int:activity_id>", methods=["POST"])
@login_required
def delete_lead_activity(activity_id):
    activity = LeadActivity.query.filter_by(
        id=activity_id, organization_id=current_user.organization_id
    ).first_or_404()
    lead_id = activity.lead_id
    is_manager = current_user.role.value in ["admin", "manager"]
    if not is_manager and activity.created_by != current_user.employee.id:
        flash("You don't have permission to delete this activity.", "leadserror")
        return redirect(url_for("leads.view_lead", lead_id=lead_id))
    try:
        db.session.delete(activity)
        db.session.commit()
        flash("Activity deleted.", "leadssuccess")
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error: {str(e)}", exc_info=True)
        flash("An error occurred.", "leadserror")
    return redirect(url_for("leads.view_lead", lead_id=lead_id))


@leads_bp.route("/bulk-upload-leads", methods=["GET", "POST"])
@login_required
def bulk_upload_leads():
    if request.method == "POST":
        file = request.files.get("lead_file")
        if not file:
            flash("No file.", "leadserror")
            return redirect(url_for("leads.bulk_upload_leads"))
        try:
            try:
                df = pd.read_csv(file, encoding="utf-8").fillna("")
            except UnicodeDecodeError:
                file.seek(0)
                try:
                    df = pd.read_csv(file, encoding="cp1252").fillna("")
                except UnicodeDecodeError:
                    file.seek(0)
                    df = pd.read_csv(file, encoding="latin1").fillna("")
            col_map = {c.lower(): c for c in df.columns}
            if not {"name", "email", "phone"}.issubset(set(col_map.keys())):
                flash("Missing required columns.", "leadserror")
                return redirect(url_for("leads.bulk_upload_leads"))

            source_map = {e.value.lower(): e for e in LeadSource}
            status_map = {e.value.lower(): e for e in LeadStatus}

            for _, row in df.iterrows():
                email_col = col_map.get("email", "")
                phone_col = col_map.get("phone", "")
                email = str(row.get(email_col, "")).strip() if email_col else ""
                email = email if email else None
                phone_raw = str(row.get(phone_col, "")).strip() if phone_col else ""
                phone_number = re.sub(r"\D", "", phone_raw)

                if not phone_number:
                    continue

                if email:
                    existing = Lead.query.filter(
                        ((Lead.email == email) | (Lead.phone_number == phone_number)),
                        Lead.organization_id == current_user.organization_id,
                        Lead.is_deleted == False,
                    ).first()
                else:
                    existing = Lead.query.filter(
                        (Lead.phone_number == phone_number),
                        Lead.organization_id == current_user.organization_id,
                        Lead.is_deleted == False,
                    ).first()
                if not existing:
                    c_name = col_map.get("name", "")
                    c_comp = col_map.get("company", "")
                    c_addr = col_map.get("address", "")
                    c_city = col_map.get("city", "")
                    c_src = col_map.get("source", "")
                    c_stat = col_map.get("status", "")

                    s_val = str(row.get(c_src, "")).strip().lower() if c_src else ""
                    st_val = str(row.get(c_stat, "")).strip().lower() if c_stat else ""

                    new_l = Lead(
                        name=str(row.get(c_name, "")).strip() if c_name else "Unknown",
                        email=email,
                        phone_number=phone_number,
                        company=str(row.get(c_comp, "")).strip() if c_comp else None,
                        address=str(row.get(c_addr, "")).strip() if c_addr else None,
                        city=canonicalize_city_name(str(row.get(c_city, ""))) if c_city else None,
                        source=source_map.get(s_val, LeadSource.OTHER),
                        status=status_map.get(st_val, LeadStatus.NEW),
                        organization_id=current_user.organization_id,
                        created_by=current_user.employee.id,
                    )
                    db.session.add(new_l)
            db.session.commit()
            flash("Leads uploaded!", "leadssuccess")
            return redirect(url_for("leads.leads_list"))
        except Exception as e:
            current_app.logger.error(f"Error: {str(e)}", exc_info=True)
            flash("An error occurred. Please try again.", "leadserror")
    return render_template("leads/bulkuploadleads.html")


# ─────────────────────────────────────────────────────────────
# FOLLOW-UP MODULE
# ─────────────────────────────────────────────────────────────


@leads_bp.route("/leads/follow-ups")
@login_required
def all_follow_ups():
    """Global overview of all pending and upcoming follow-ups."""
    org_id = current_user.organization_id
    today = datetime.utcnow()

    assigned_to = request.args.get("assigned_to")
    due_today = request.args.get("due") == "today"

    overdue_query = LeadFollowUp.query.join(Lead).filter(
        LeadFollowUp.organization_id == org_id,
        LeadFollowUp.is_done == False,
        LeadFollowUp.follow_up_date <= today,
        Lead.is_deleted == False,
    )
    
    if assigned_to:
        overdue_query = overdue_query.filter(Lead.assigned_to == int(assigned_to))
        
    if due_today:
        from sqlalchemy import cast, Date
        overdue_query = overdue_query.filter(db.func.date(LeadFollowUp.follow_up_date) == today.date())
        
    overdue = overdue_query.order_by(LeadFollowUp.follow_up_date.asc()).all()

    # Upcoming follow-ups (next 30 days)
    from datetime import timedelta

    upcoming = (
        LeadFollowUp.query.join(Lead)
        .filter(
            LeadFollowUp.organization_id == org_id,
            LeadFollowUp.is_done == False,
            LeadFollowUp.follow_up_date > today,
            Lead.is_deleted == False,
        )
        .order_by(LeadFollowUp.follow_up_date.asc())
        .all()
    )

    # Recent completed (last 15)
    completed = (
        LeadFollowUp.query.join(Lead)
        .filter(
            LeadFollowUp.organization_id == org_id,
            LeadFollowUp.is_done == True,
            Lead.is_deleted == False,
        )
        .order_by(LeadFollowUp.updated_at.desc())
        .limit(15)
        .all()
    )

    active_leads = (
        Lead.query.filter_by(organization_id=org_id, is_deleted=False)
        .order_by(Lead.name)
        .all()
    )

    return render_template(
        "leads/follow_ups.html",
        overdue=overdue,
        upcoming=upcoming,
        completed=completed,
        today=today,
        leads=active_leads,
    )


@leads_bp.route("/lead/<int:lead_id>/follow-up/add", methods=["POST"])
@login_required
def add_follow_up(lead_id):
    lead = Lead.query.filter_by(
        id=lead_id, organization_id=current_user.organization_id
    ).first_or_404()

    method_val = request.form.get("method", "Call")
    outcome_val = request.form.get("outcome", "")
    notes = request.form.get("notes", "").strip()
    follow_date = request.form.get("follow_up_date", "").strip()
    next_date = request.form.get("next_follow_up_date", "").strip()

    if not follow_date:
        flash("Follow-up date is required.", "leadserror")
        return redirect(url_for("leads.view_lead", lead_id=lead_id, tab="followups"))

    try:
        method_map = {e.value: e for e in FollowUpMethod}
        outcome_map = {e.value: e for e in FollowUpOutcome}

        fu = LeadFollowUp(
            lead_id=lead.id,
            method=method_map.get(method_val, FollowUpMethod.CALL),
            outcome=outcome_map.get(outcome_val) if outcome_val else None,
            notes=notes,
            follow_up_date=datetime.strptime(follow_date, "%Y-%m-%dT%H:%M"),
            next_follow_up_date=(
                datetime.strptime(next_date, "%Y-%m-%dT%H:%M") if next_date else None
            ),
            is_done=False,
            created_by=current_user.employee.id,
            organization_id=current_user.organization_id,
        )
        db.session.add(fu)

        # Notify the assigned employee (if any)
        if lead.assigned_to and lead.assigned_to != current_user.employee.id:
            create_notification(
                recipient_id=lead.assigned_to,
                title="Follow-up Scheduled",
                message=f"A follow-up has been scheduled for lead '{lead.name}'.",
                link=url_for("leads.view_lead", lead_id=lead.id),
                sender_id=current_user.employee.id,
                organization_id=current_user.organization_id,
            )

        log_lead_event(lead.id, "follow_up_scheduled", f"{current_user.employee.name} scheduled a {method_val} follow-up.", "📅", current_user.employee.id, current_user.organization_id)
        log_activity(
            "follow_up_added",
            "lead",
            lead.name,
            current_user.organization_id,
            current_user.employee.id,
            lead.id,
        )
        db.session.commit()
        flash("Follow-up scheduled successfully!", "leadssuccess")
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error: {str(e)}", exc_info=True)
        flash("An error occurred. Please try again.", "leadserror")

    return redirect(url_for("leads.view_lead", lead_id=lead_id) + "#followups")


@leads_bp.route("/lead/follow-up/<int:fu_id>/done", methods=["POST"])
@login_required
def mark_follow_up_done(fu_id):
    fu = LeadFollowUp.query.filter_by(
        id=fu_id, organization_id=current_user.organization_id
    ).first_or_404()
    outcome_val = request.form.get("outcome", "")
    notes = request.form.get("notes", "").strip()

    outcome_map = {e.value: e for e in FollowUpOutcome}
    fu.is_done = True
    if outcome_val:
        fu.outcome = outcome_map.get(outcome_val, fu.outcome)
    if notes:
        fu.notes = notes
    fu.updated_at = datetime.utcnow()

    log_lead_event(fu.lead_id, "follow_up_done", f"Follow-up ({fu.method.value if fu.method else ''}) completed by {current_user.employee.name}.", "📞", current_user.employee.id, current_user.organization_id)
    db.session.commit()
    flash("Follow-up marked as done.", "leadssuccess")
    return redirect(url_for("leads.view_lead", lead_id=fu.lead_id))


@leads_bp.route("/lead/follow-up/<int:fu_id>/delete", methods=["POST"])
@login_required
def delete_follow_up(fu_id):
    fu = LeadFollowUp.query.filter_by(
        id=fu_id, organization_id=current_user.organization_id
    ).first_or_404()
    lead_id = fu.lead_id
    db.session.delete(fu)
    db.session.commit()
    flash("Follow-up deleted.", "leadssuccess")
    return redirect(url_for("leads.view_lead", lead_id=lead_id))


@leads_bp.route("/lead/<int:lead_id>/add-task", methods=["POST"])
@login_required
def add_lead_task(lead_id):
    lead = Lead.query.filter_by(
        id=lead_id, organization_id=current_user.organization_id
    ).first_or_404()

    title = request.form.get("title", "").strip()
    description = request.form.get("description", "").strip()
    due_date_str = request.form.get("due_date", "").strip()
    assigned_to_id = request.form.get("assigned_to")

    if not title:
        flash("Task title is required.", "leadserror")
        return redirect(url_for("leads.view_lead", lead_id=lead_id) + "#tasks")

    try:
        due_date = datetime.strptime(due_date_str, "%Y-%m-%dT%H:%M") if due_date_str else None
    except ValueError:
        due_date = None

    assigned_to_id = tenant_record_id(
        Employee, assigned_to_id, current_user.organization_id, is_deleted=False
    ) if assigned_to_id else None

    try:
        task = Task(
            title=title,
            description=description,
            due_date=due_date,
            status=TaskStatus.PENDING,
            lead_id=lead_id,
            assigned_to=assigned_to_id,
            created_by=current_user.id,
            organization_id=current_user.organization_id,
        )
        db.session.add(task)
        db.session.flush()
        assignee = Employee.query.get(assigned_to_id) if assigned_to_id else None
        assignee_txt = f" assigned to {assignee.name}" if assignee else ""
        log_lead_event(lead_id, "task_created", f"📋 Task \"{title}\"{assignee_txt} created by {current_user.employee.name}.", "📋", current_user.employee.id, current_user.organization_id)
        db.session.commit()
        flash("Task created successfully!", "leadssuccess")
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error creating task: {str(e)}", exc_info=True)
        flash("An error occurred while creating the task.", "leadserror")

    return redirect(url_for("leads.view_lead", lead_id=lead_id) + "#tasks")


@leads_bp.route("/lead/task/<int:task_id>/complete", methods=["POST"])
@login_required
def complete_lead_task(task_id):
    task = Task.query.filter_by(
        id=task_id, organization_id=current_user.organization_id
    ).first_or_404()
    lead_id = task.lead_id
    task.status = TaskStatus.COMPLETED
    task.updated_at = datetime.utcnow()
    log_lead_event(lead_id, "task_completed", f"Task \"{task.title}\" marked as completed by {current_user.employee.name}.", "✅", current_user.employee.id, current_user.organization_id)
    db.session.commit()
    flash("Task marked as completed.", "leadssuccess")
    return redirect(url_for("leads.view_lead", lead_id=lead_id) + "#tasks")


@leads_bp.route("/lead/task/<int:task_id>/delete", methods=["POST"])
@login_required
def delete_lead_task(task_id):
    task = Task.query.filter_by(
        id=task_id, organization_id=current_user.organization_id
    ).first_or_404()
    lead_id = task.lead_id
    db.session.delete(task)
    db.session.commit()
    flash("Task deleted.", "leadssuccess")
    return redirect(url_for("leads.view_lead", lead_id=lead_id) + "#tasks")
