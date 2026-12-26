import os
import re
from datetime import datetime, timedelta
from flask import (
    Blueprint,
    render_template,
    request,
    flash,
    redirect,
    url_for,
    current_app,
    abort,
    jsonify,
)
from flask_login import login_required, current_user
from sqlalchemy.orm import joinedload
from utils.india_cities import canonicalize_city_name
from utils.timezone import format_ist, to_ist
from model import (
    db,
    Lead,
    Employee,
    UserRole,
    LeadSource,
    LeadStatus,
    LeadActivity,
    LeadComment,
    LeadSystemLog,
    LeadWorkflow,
    ActivityType,
    Customer,
    CustomerStatus,
    LeadFollowUp,
    FollowUpMethod,
    FollowUpOutcome,
    Quotation,
    QuotationStatus,
    OrderMaster,
    MasterOrderStatus,
    Task,
    TaskStatus,
)
from utils.exports import export_to_csv, export_to_excel, export_to_pdf
from utils.activity import log_activity, build_changes
from utils.lead_log import log_lead_event
from utils.notifications import create_notification
from utils.security import tenant_record_id, safe_redirect_target, require_roles, role_value
from services.lead_workflow_service import LeadWorkflowService
from sqlalchemy.exc import OperationalError, ProgrammingError
import pandas as pd

leads_bp = Blueprint("leads", __name__)


STAGE_DEFINITIONS = [
    {"key": "NEW_LEAD", "label": "New Lead", "icon": "user", "tone": "slate"},
    {"key": "REQUIREMENT", "label": "Requirement", "icon": "file", "tone": "blue"},
    {"key": "MEASUREMENT_SCOPE", "label": "Measurement / Scope", "icon": "ruler", "tone": "indigo"},
    {"key": "QUOTATION_SENT", "label": "Quotation", "icon": "layers", "tone": "purple"},
    {"key": "FOLLOW_UP", "label": "Follow-up", "icon": "phone", "tone": "violet"},
    {"key": "ORDER_CONFIRMED", "label": "Order Confirmed", "icon": "check", "tone": "emerald"},
    {"key": "HOLD", "label": "Hold", "icon": "pause", "tone": "amber"},
    {"key": "CLOSED_LOST", "label": "Closed / Lost", "icon": "archive", "tone": "rose"},
]


VALID_LEAD_PRIORITIES = ("LOW", "MEDIUM", "HIGH", "URGENT")


def _resolve_lead_priority(lead, card_value: float = 0.0, is_overdue: bool = False, has_order: bool = False, has_pending_fu: bool = False):
    """Return `(priority_label, is_manual)` honoring explicit Lead.priority override."""
    manual_priority = (getattr(lead, "priority", None) or "").strip().upper()
    if manual_priority in VALID_LEAD_PRIORITIES:
        return manual_priority, True
    if is_overdue:
        return "URGENT", False
    if card_value >= 100000 or lead.status == LeadStatus.PROSPECT or has_order:
        return "HIGH", False
    if lead.status == LeadStatus.ACTIVE or has_pending_fu:
        return "MEDIUM", False
    return "LOW", False


def _compute_auto_lead_priority(lead, org_id: int) -> str:
    """Recompute automatic priority for a single lead when resetting manual override."""
    now_utc = datetime.utcnow()
    has_overdue = (
        LeadFollowUp.query.filter_by(lead_id=lead.id, organization_id=org_id, is_done=False)
        .filter(LeadFollowUp.follow_up_date.isnot(None), LeadFollowUp.follow_up_date < now_utc)
        .first()
        is not None
    )
    has_pending_fu = has_overdue or (
        LeadFollowUp.query.filter_by(lead_id=lead.id, organization_id=org_id, is_done=False)
        .first()
        is not None
    )
    conv_cust = Customer.query.filter_by(lead_id=lead.id, organization_id=org_id, is_deleted=False).first()
    has_order = False
    card_value = 0.0
    if conv_cust:
        latest_order = (
            OrderMaster.query.filter_by(customer_id=conv_cust.id, organization_id=org_id)
            .order_by(OrderMaster.id.desc())
            .first()
        )
        if latest_order:
            has_order = True
            card_value = float(latest_order.net_order_amount or 0)
    if card_value == 0.0:
        q_row = (
            Quotation.query.filter(
                Quotation.organization_id == org_id,
                Quotation.is_deleted.isnot(True),
                db.or_(
                    Quotation.lead_id == lead.id,
                    Quotation.customer_id == conv_cust.id if conv_cust else db.false(),
                ),
            )
            .order_by(Quotation.id.desc())
            .first()
        )
        if q_row:
            card_value = float(q_row.total_amount or 0)
    priority, _ = _resolve_lead_priority(
        lead,
        card_value=card_value,
        is_overdue=has_overdue,
        has_order=has_order,
        has_pending_fu=has_pending_fu,
    )
    return priority


def _build_lead_canvas_data(org_id: int, all_leads: list) -> dict:
    """Build live multi-stage Lead Lifecycle & Pipeline Canvas metrics, cards, and cross-module records."""
    now_utc = datetime.utcnow()
    lead_ids = [l.id for l in all_leads]

    # Batch load Customers converted from these leads
    cust_by_lead = {}
    cust_to_lead = {}
    if lead_ids:
        conv_customers = (
            Customer.query.filter(
                Customer.organization_id == org_id,
                Customer.is_deleted.isnot(True),
                Customer.lead_id.in_(lead_ids),
            )
            .all()
        )
        for c in conv_customers:
            cust_by_lead[c.lead_id] = c
            cust_to_lead[c.id] = c.lead_id

    cust_ids = list(cust_to_lead.keys())

    # Batch load Follow-ups for org leads
    fus_by_lead = {}
    if lead_ids:
        all_fus = (
            LeadWorkflowService.exclude_auto_measurement_followups(
                LeadFollowUp.query.filter(
                    LeadFollowUp.organization_id == org_id,
                    LeadFollowUp.lead_id.in_(lead_ids),
                )
            )
            .order_by(LeadFollowUp.follow_up_date.asc(), LeadFollowUp.id.asc())
            .all()
        )
        for fu in all_fus:
            fus_by_lead.setdefault(fu.lead_id, []).append(fu)

    # Batch load Quotations linked by lead_id or converted customer_id
    quotes_by_lead = {}
    if lead_ids or cust_ids:
        q_filter = []
        if lead_ids:
            q_filter.append(Quotation.lead_id.in_(lead_ids))
        if cust_ids:
            q_filter.append(Quotation.customer_id.in_(cust_ids))
        all_quotes = (
            Quotation.query.filter(
                Quotation.organization_id == org_id,
                Quotation.is_deleted.isnot(True),
                db.or_(*q_filter),
            )
            .order_by(Quotation.created_at.desc(), Quotation.id.desc())
            .all()
        )
        for q in all_quotes:
            target_lid = q.lead_id or cust_to_lead.get(q.customer_id)
            if target_lid:
                quotes_by_lead.setdefault(target_lid, []).append(q)

    # Batch load LeadWorkflows (graceful fallback if migration pending)
    wf_by_lead = {}
    if lead_ids:
        try:
            for wf_row in LeadWorkflow.query.filter(
                LeadWorkflow.organization_id == org_id,
                LeadWorkflow.lead_id.in_(lead_ids),
            ).all():
                wf_by_lead[wf_row.lead_id] = wf_row
        except (OperationalError, ProgrammingError):
            wf_by_lead = {}

    # Batch load OMS Master Orders linked by lead_id or converted customer_id
    orders_by_lead = {}
    if lead_ids or cust_ids:
        o_filter = []
        if lead_ids:
            o_filter.append(OrderMaster.lead_id.in_(lead_ids))
        if cust_ids:
            o_filter.append(OrderMaster.customer_id.in_(cust_ids))
        all_orders = (
            OrderMaster.query.filter(
                OrderMaster.organization_id == org_id,
                OrderMaster.is_deleted.isnot(True),
                db.or_(*o_filter),
            )
            .order_by(OrderMaster.created_at.desc(), OrderMaster.id.desc())
            .all()
        )
        for ord_obj in all_orders:
            target_lid = ord_obj.lead_id or cust_to_lead.get(ord_obj.customer_id)
            if target_lid:
                orders_by_lead.setdefault(target_lid, []).append(ord_obj)

    stage_counts = {s["key"]: 0 for s in STAGE_DEFINITIONS}
    cards = []
    followup_escalations = []
    followup_groups = []
    quotation_records = []
    converted_orders_rows = []

    active_pipeline_count = 0
    active_pipeline_value = 0.0
    quoted_count = 0
    quoted_value = 0.0
    converted_orders_count = 0
    converted_orders_value = 0.0
    collected_value = 0.0
    overdue_total_count = 0
    total_followup_logs = 0

    for lead in all_leads:
        year = lead.created_at.year if lead.created_at else now_utc.year
        lead_code = f"GLS-LEAD-{year}-{lead.id:05d}"
        conv_cust = cust_by_lead.get(lead.id)
        wf_row = wf_by_lead.get(lead.id)
        l_fus = fus_by_lead.get(lead.id, [])
        l_quotes = quotes_by_lead.get(lead.id, [])
        l_orders = orders_by_lead.get(lead.id, [])

        latest_quote = l_quotes[0] if l_quotes else None
        latest_order = l_orders[0] if l_orders else None

        pending_fus = [f for f in l_fus if not f.is_done]
        overdue_fus = [f for f in pending_fus if f.follow_up_date and f.follow_up_date < now_utc]
        upcoming_fus = [f for f in pending_fus if f.follow_up_date and f.follow_up_date >= now_utc]
        is_overdue = len(overdue_fus) > 0
        overdue_total_count += len(overdue_fus)
        total_followup_logs += len(l_fus)

        lead_fu_entries = []
        for fu in l_fus:
            is_fu_overdue = bool((not fu.is_done) and fu.follow_up_date and fu.follow_up_date < now_utc)
            fu_entry = {
                "id": fu.id,
                "lead_id": lead.id,
                "lead_code": lead_code,
                "lead_name": lead.name,
                "city": lead.city or "—",
                "owner": lead.assignee.name if lead.assignee else "Unassigned",
                "method": fu.method.value if fu.method else "Call",
                "outcome": fu.outcome.value if fu.outcome else "Pending",
                "notes": fu.notes or "Scheduled follow-up",
                "due_str": format_ist(fu.follow_up_date, "%d %b %Y, %I:%M %p") if fu.follow_up_date else "—",
                "is_done": bool(fu.is_done),
                "is_overdue": is_fu_overdue,
                "sort_ts": fu.follow_up_date.isoformat() if fu.follow_up_date else "",
            }
            followup_escalations.append(fu_entry)
            lead_fu_entries.append(fu_entry)

        if lead_fu_entries:
            lead_fu_entries.sort(key=lambda x: (0 if x["is_overdue"] else (1 if not x["is_done"] else 2), x["sort_ts"]))
            primary_fu = lead_fu_entries[0]
            followup_groups.append({
                "lead_id": lead.id,
                "lead_code": lead_code,
                "lead_name": lead.name,
                "city": lead.city or "—",
                "owner": lead.assignee.name if lead.assignee else "Unassigned",
                "pending_count": len(pending_fus),
                "overdue_count": len(overdue_fus),
                "total_count": len(lead_fu_entries),
                "primary_followup": primary_fu,
                "followups": lead_fu_entries,
                "sort_ts": primary_fu["sort_ts"],
            })

        # Value & Scope derivation
        ord_val = float(latest_order.net_order_amount or 0) if latest_order else 0.0
        ext_q_val = float(wf_row.external_quotation_amount or 0) if (wf_row and wf_row.external_quotation_amount) else 0.0
        q_val = float(latest_quote.total_amount or 0) if latest_quote else ext_q_val
        card_value = ord_val if latest_order else q_val

        # Determine Stage Key & Sub-badge (preferring LeadWorkflow when present)
        if latest_order:
            stage_key = "ORDER_CONFIRMED"
            stage_label = "Order Confirmed"
            sub_status = (latest_order.status or "CONFIRMED").replace("_", " ").title()
            ref_label = latest_order.master_order_number
            converted_orders_count += 1
            converted_orders_value += ord_val
            collected_value += float(latest_order.total_customer_paid or 0)
        elif conv_cust or lead.status == LeadStatus.CONVERTED_TO_CUSTOMER or (wf_row and wf_row.workflow_stage == "CONVERTED_TO_CUSTOMER"):
            stage_key = "ORDER_CONFIRMED"
            stage_label = "Converted to Customer"
            sub_status = "Customer Created · Ready for Order"
            ref_label = latest_quote.quotation_number if latest_quote else (wf_row.external_quotation_ref if (wf_row and wf_row.external_quotation_ref) else conv_cust.name if conv_cust else "Customer")
        elif wf_row and wf_row.customer_decision == "WON":
            stage_key = "ORDER_CONFIRMED"
            stage_label = "Won Lead"
            sub_status = "Won · Ready to Convert"
            ref_label = latest_quote.quotation_number if latest_quote else (wf_row.external_quotation_ref or "Won")
        elif lead.status in (LeadStatus.CLOSED, LeadStatus.INACTIVE) or (wf_row and wf_row.customer_decision in ("LOST", "HOLD")):
            is_hold_lead = (wf_row and wf_row.customer_decision == "HOLD") or (
                lead.status == LeadStatus.INACTIVE and not (wf_row and wf_row.customer_decision == "LOST")
            )
            stage_key = "HOLD" if is_hold_lead else "CLOSED_LOST"
            stage_label = "Hold — Follow-up Later" if is_hold_lead else "Closed / Lost"
            sub_status = (wf_row.customer_decision.title() if (wf_row and wf_row.customer_decision in ("LOST", "HOLD")) else lead.status.value)
            ref_label = latest_quote.quotation_number if latest_quote else "Archived"
        elif (latest_quote and latest_quote.status in (QuotationStatus.SENT, QuotationStatus.ACCEPTED)) or (wf_row and wf_row.quotation_status == "SENT_TO_CUSTOMER"):
            stage_key = "QUOTATION_SENT"
            stage_label = "Quotation Sent"
            sub_status = f"{latest_quote.status.value} to Customer" if latest_quote else "Sent to Customer"
            ref_label = latest_quote.quotation_number if latest_quote else (wf_row.external_quotation_ref or "Uploaded Quote")
        elif is_overdue or (pending_fus and lead.status in (LeadStatus.ACTIVE, LeadStatus.PROSPECT)):
            stage_key = "FOLLOW_UP"
            stage_label = "Follow-up"
            sub_status = f"{len(pending_fus)} Pending Follow-up" if pending_fus else "Follow-up Active"
            ref_label = latest_quote.quotation_number if latest_quote else "Pre-Order"
        elif (wf_row and wf_row.sizes_available == "NO") or (latest_quote and latest_quote.status == QuotationStatus.DRAFT) or lead.status == LeadStatus.PROSPECT:
            stage_key = "MEASUREMENT_SCOPE"
            stage_label = "Measurement / Scope"
            if wf_row and wf_row.size_verified:
                sub_status = "Size / Scope Verified"
            elif wf_row and wf_row.measurement_status == "COMPLETED":
                sub_status = "Measurement Completed"
            elif wf_row and wf_row.measurement_status == "SCHEDULED":
                sub_status = "Measurement Scheduled"
            elif latest_quote and latest_quote.status == QuotationStatus.DRAFT:
                sub_status = "Draft Quote Ready"
            else:
                sub_status = "Prospect Scope"
            ref_label = latest_quote.quotation_number if latest_quote else "Pre-Order"
        elif lead.status == LeadStatus.ACTIVE or (wf_row and wf_row.requirement_uploaded):
            stage_key = "REQUIREMENT"
            stage_label = "Requirement"
            sub_status = "Requirements Collected" if (wf_row and wf_row.requirement_uploaded) else "Collecting Specs"
            ref_label = "Pre-Order"
        else:
            stage_key = "NEW_LEAD"
            stage_label = "New Lead"
            sub_status = "Fresh Inquiry"
            ref_label = "Pre-Order"

        stage_counts[stage_key] = stage_counts.get(stage_key, 0) + 1

        if stage_key not in ("ORDER_CONFIRMED", "HOLD", "CLOSED_LOST"):
            active_pipeline_count += 1
            active_pipeline_value += card_value

        if latest_quote:
            quoted_count += 1
            quoted_value += q_val
            quotation_records.append({
                "quotation_id": latest_quote.id,
                "quotation_number": latest_quote.quotation_number,
                "lead_id": lead.id,
                "lead_code": lead_code,
                "lead_name": lead.name,
                "customer_name": conv_cust.name if conv_cust else lead.name,
                "city": lead.city or "—",
                "status": latest_quote.status.value if latest_quote.status else "Draft",
                "total_amount": q_val,
                "application": latest_quote.application or "Custom Glass Scope",
                "issue_date": latest_quote.issue_date.strftime("%d %b %Y") if latest_quote.issue_date else "—",
                "has_order": bool(latest_order),
            })

        if latest_order:
            net_o = float(latest_order.net_order_amount or 0)
            paid_o = float(latest_order.total_customer_paid or 0)
            converted_orders_rows.append({
                "order_id": latest_order.id,
                "order_number": latest_order.master_order_number,
                "lead_id": lead.id,
                "lead_code": lead_code,
                "client_name": latest_order.client_name,
                "order_title": latest_order.order_title,
                "status": latest_order.status,
                "delivery_status": latest_order.delivery_status,
                "fitting_status": latest_order.fitting_status,
                "payment_status": latest_order.customer_payment_status,
                "net_amount": net_o,
                "paid_amount": paid_o,
                "due_amount": max(0.0, net_o - paid_o),
                "order_date": latest_order.order_date.strftime("%d %b %Y") if latest_order.order_date else "—",
            })

        # Priority badge (manual override or automatic fallback)
        priority, priority_is_manual = _resolve_lead_priority(
            lead,
            card_value=card_value,
            is_overdue=is_overdue,
            has_order=bool(latest_order),
            has_pending_fu=bool(pending_fus),
        )

        # Next action & date
        next_fu = overdue_fus[0] if overdue_fus else (upcoming_fus[0] if upcoming_fus else None)
        if next_fu:
            next_text = (next_fu.notes or "").strip() or f"{next_fu.method.value if next_fu.method else 'Call'} scheduled"
            if len(next_text) > 54:
                next_text = next_text[:51] + "..."
            next_date_str = next_fu.follow_up_date.strftime("%b %d, %Y") if next_fu.follow_up_date else "—"
        elif latest_order:
            next_text = f"Track OMS {latest_order.master_order_number}"
            next_date_str = latest_order.expected_delivery_date.strftime("%b %d, %Y") if latest_order.expected_delivery_date else (latest_order.order_date.strftime("%b %d, %Y") if latest_order.order_date else "—")
        else:
            next_text = "Schedule initial discovery / follow-up"
            next_date_str = lead.created_at.strftime("%b %d, %Y") if lead.created_at else "—"

        spec_label = (
            (latest_quote.application if (latest_quote and latest_quote.application) else None)
            or (latest_quote.measurements if (latest_quote and latest_quote.measurements) else None)
            or (lead.business_type if lead.business_type else None)
            or (f"{lead.source.value} Inquiry" if lead.source else "General Glass Scope")
        )
        if (wf_row and wf_row.customer_decision == "LOST") or (
            lead.status == LeadStatus.CLOSED and not (wf_row and wf_row.customer_decision == "HOLD")
        ):
            outcome_tone = "lost"
        elif (wf_row and wf_row.customer_decision == "HOLD") or lead.status == LeadStatus.INACTIVE:
            outcome_tone = "hold"
        elif stage_key == "ORDER_CONFIRMED" or (wf_row and wf_row.customer_decision == "WON") or lead.status == LeadStatus.CONVERTED_TO_CUSTOMER:
            outcome_tone = "won"
        else:
            outcome_tone = ""

        location_line = ", ".join([p for p in (lead.company, lead.city) if p]) or (lead.address or "Location not specified")

        cards.append({
            "id": lead.id,
            "lead_code": lead_code,
            "name": lead.name,
            "location_line": location_line,
            "city": lead.city or "—",
            "company": lead.company or "—",
            "phone": lead.phone_number or "—",
            "email": lead.email or "—",
            "source": lead.source.value if lead.source else "Other",
            "raw_status": lead.status_display,
            "stage_key": stage_key,
            "stage_label": stage_label,
            "outcome_tone": outcome_tone,
            "sub_status": sub_status,
            "priority": priority,
            "priority_is_manual": priority_is_manual,
            "is_overdue": is_overdue,
            "overdue_count": len(overdue_fus),
            "pending_fu_count": len(pending_fus),
            "value": card_value,
            "owner_id": lead.assigned_to or "",
            "owner_name": lead.assignee.name if lead.assignee else "Unassigned",
            "created_by_name": lead.creator.name if lead.creator else "System",
            "created_at_str": format_ist(lead.created_at, "%d %b %Y") if lead.created_at else "—",
            "created_at_full": format_ist(lead.created_at, "%d %b %Y, %I:%M %p") if lead.created_at else "—",
            "created_date_iso": format_ist(lead.created_at, "%Y-%m-%d") if lead.created_at else "",
            "spec_label": spec_label,
            "ref_label": ref_label,
            "order_id": latest_order.id if latest_order else None,
            "quotation_id": latest_quote.id if latest_quote else None,
            "customer_id": conv_cust.id if conv_cust else None,
            "next_text": next_text,
            "next_date": next_date_str,
        })

    # Sort follow-ups: overdue first, then upcoming, then completed
    followup_escalations.sort(key=lambda x: (0 if x["is_overdue"] else (1 if not x["is_done"] else 2), x["sort_ts"]))
    followup_groups.sort(key=lambda x: (0 if x["overdue_count"] > 0 else (1 if x["pending_count"] > 0 else 2), x["sort_ts"]))

    stages_summary = [
        {**s, "count": stage_counts.get(s["key"], 0)}
        for s in STAGE_DEFINITIONS
    ]

    today_ist = to_ist(now_utc).date()
    time_bounds = {
        "today": {"start": today_ist.isoformat(), "end": today_ist.isoformat()},
        "last_3_days": {"start": (today_ist - timedelta(days=2)).isoformat(), "end": today_ist.isoformat()},
        "this_week": {"start": (today_ist - timedelta(days=today_ist.weekday())).isoformat(), "end": today_ist.isoformat()},
        "this_month": {"start": today_ist.replace(day=1).isoformat(), "end": today_ist.isoformat()},
        "this_year": {"start": today_ist.replace(month=1, day=1).isoformat(), "end": today_ist.isoformat()},
    }

    return {
        "cards": cards,
        "stages": stages_summary,
        "time_bounds": time_bounds,
        "kpis": {
            "active_pipeline_count": active_pipeline_count,
            "active_pipeline_value": active_pipeline_value,
            "quoted_count": quoted_count,
            "quoted_value": quoted_value,
            "overdue_count": overdue_total_count,
            "total_followup_logs": total_followup_logs,
            "converted_orders_count": converted_orders_count,
            "converted_orders_value": converted_orders_value,
            "collected_value": collected_value,
            "balance_due": max(0.0, converted_orders_value - collected_value),
        },
        "followup_escalations": followup_escalations,
        "followup_groups": followup_groups,
        "quotation_records": quotation_records,
        "converted_orders_rows": converted_orders_rows,
    }


@leads_bp.route("/leads")
@leads_bp.route("/leads/canvas")
@leads_bp.route("/leads/workplace")
@login_required
def leads_list():
    org_id = current_user.organization_id
    query = Lead.query.filter_by(organization_id=org_id, is_deleted=False)

    assigned_to = request.args.get("assigned_to")
    if assigned_to and str(assigned_to).isdigit():
        query = query.filter_by(assigned_to=int(assigned_to))

    all_leads = (
        query.options(joinedload(Lead.creator), joinedload(Lead.assignee))
        .order_by(Lead.created_at.desc(), Lead.id.desc())
        .all()
    )
    all_employees = Employee.query.filter_by(
        organization_id=org_id, is_deleted=False
    ).order_by(Employee.name.asc()).all()

    canvas = _build_lead_canvas_data(org_id, all_leads)
    now_dt = datetime.utcnow()
    default_fu_dt = now_dt.strftime("%Y-%m-%dT%H:%M")

    return render_template(
        "leads/Lead.html",
        leads=all_leads,
        employees=all_employees,
        canvas=canvas,
        follow_up_methods=[e.value for e in FollowUpMethod],
        follow_up_outcomes=[e.value for e in FollowUpOutcome],
        lead_sources=[e.value for e in LeadSource],
        lead_statuses=[e.value for e in LeadStatus],
        default_fu_dt=default_fu_dt,
    )


@leads_bp.route("/view-lead/<int:lead_id>")
@login_required
def view_lead(lead_id):
    lead = Lead.query.filter_by(
        id=lead_id, organization_id=current_user.organization_id, is_deleted=False
    ).first_or_404()
    now_utc = datetime.utcnow()
    follow_ups = (
        LeadWorkflowService.exclude_auto_measurement_followups(
            LeadFollowUp.query.filter_by(
                lead_id=lead_id, organization_id=current_user.organization_id
            )
        )
        .order_by(LeadFollowUp.created_at.desc())
        .all()
    )
    upcoming_fus = [
        fu
        for fu in follow_ups
        if (not fu.is_done and fu.follow_up_date and fu.follow_up_date >= now_utc)
    ]
    next_follow_up = min(upcoming_fus, key=lambda f: f.follow_up_date) if upcoming_fus else None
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
        LeadSystemLog.query.options(joinedload(LeadSystemLog.actor))
        .filter_by(lead_id=lead_id, organization_id=current_user.organization_id)
        .order_by(LeadSystemLog.created_at.desc(), LeadSystemLog.id.desc())
        .limit(100)
        .all()
    )
    wf = LeadWorkflowService.build_workflow_state(lead)
    portal_summary = {
        "portal_status": wf.get("portal_status"),
        "submissions": wf.get("measurement_submissions") or [],
    }
    return render_template(
        "leads/lead_profile.html",
        lead=lead,
        wf=wf,
        now_utc=now_utc,
        follow_ups=follow_ups,
        next_follow_up=next_follow_up,
        lead_tasks=lead_tasks,
        employees=all_employees,
        TaskStatus=TaskStatus,
        activities=activities,
        ActivityType=ActivityType,
        is_manager=is_manager,
        comments=comments,
        system_logs=system_logs,
        portal_summary=portal_summary,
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

            # Initialize dynamic Lead Workflow
            try:
                LeadWorkflowService.get_or_create_workflow(
                    current_user.organization_id,
                    new_lead.id,
                    actor_id=current_user.employee.id if current_user.employee else None,
                )
            except (OperationalError, ProgrammingError):
                pass

            db.session.commit()
            flash("Lead registered! Continue through the dynamic workflow steps below.", "leadssuccess")
            save_action = request.form.get("save_action", "workflow").strip()
            if save_action == "return_list":
                return redirect(url_for("leads.leads_list"))
            return redirect(url_for("leads.lead_workflow", lead_id=new_lead.id))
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
        id=lead_id, organization_id=current_user.organization_id, is_deleted=False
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
            new_status = status_map.get(request.form.get("status"), lead.status or LeadStatus.NEW)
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

            actor_emp_id = current_user.employee.id if current_user.employee else None
            actor_name = current_user.employee.name if current_user.employee else current_user.username
            if actor_emp_id:
                lead.updated_by = actor_emp_id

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
                    sender_id=actor_emp_id,
                    organization_id=current_user.organization_id,
                )
                log_lead_event(
                    lead.id,
                    "lead_assigned",
                    f"Lead reassigned to {new_assignee_name} by {actor_name}.",
                    "👤",
                    actor_emp_id,
                    current_user.organization_id,
                )

            if old_status and new_status and old_status != new_status:
                log_lead_event(
                    lead.id,
                    "status_changed",
                    f"Status changed from {old_status.value} to {new_status.value} by {actor_name}.",
                    "🔄",
                    actor_emp_id,
                    current_user.organization_id,
                )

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
                actor_emp_id,
                lead.id,
                changes=changes,
            )
            db.session.commit()
            flash("Lead updated!", "leadssuccess")
            save_action = (request.form.get("save_action") or "").strip().lower()
            if save_action == "workflow":
                wf_anchor = (request.form.get("workflow_step") or "").strip()
                target_url = url_for("leads.lead_workflow", lead_id=lead.id)
                if wf_anchor and re.match(r"^box-[a-z0-9-]+$", wf_anchor):
                    return redirect(f"{target_url}#{wf_anchor}")
                return redirect(target_url)
            if save_action == "profile":
                return redirect(url_for("leads.view_lead", lead_id=lead.id))
            return redirect(url_for("leads.leads_list"))
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Error: {str(e)}", exc_info=True)
            flash("An error occurred. Please try again.", "leadserror")
            return redirect(url_for("leads.edit_lead", lead_id=lead_id))

    employees = Employee.query.filter_by(
        organization_id=current_user.organization_id, is_deleted=False
    ).order_by(Employee.name.asc()).all()
    wf = LeadWorkflowService.build_workflow_state(lead)
    return render_template(
        "leads/editlead.html",
        lead=lead,
        lead_id=lead_id,
        employees=employees,
        wf=wf,
        LeadStatus=LeadStatus,
        LeadSource=LeadSource,
    )


@leads_bp.route("/delete-lead/<int:lead_id>", methods=["POST"])
@login_required
def delete_lead(lead_id):
    lead = Lead.query.filter_by(
        id=lead_id,
        organization_id=current_user.organization_id,
        is_deleted=False,
    ).first_or_404()
    emp_id = current_user.employee.id if current_user.employee else None
    lead.is_deleted = True
    lead.deleted_at = datetime.utcnow()
    lead.deleted_by = emp_id
    try:
        from services.measurement_portal_service import MeasurementPortalService

        MeasurementPortalService.revoke_active_tokens(
            current_user.organization_id,
            lead.id,
            reason="Lead deleted",
        )
    except Exception:
        current_app.logger.exception("Failed revoking measurement portal tokens on lead delete (lead_id=%s)", lead.id)
    log_activity(
        "delete",
        "lead",
        lead.name,
        current_user.organization_id,
        emp_id,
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
        new_c = LeadWorkflowService.convert_to_customer_from_workflow(
            current_user.organization_id,
            lead,
            actor_id=current_user.employee.id if current_user.employee else None,
        )

        # Notification for assignment
        if new_c.assigned_to and current_user.employee:
            create_notification(
                recipient_id=new_c.assigned_to,
                title="New Customer Assigned",
                message=f"A lead has been converted to a customer and assigned to you: {new_c.name}",
                link=url_for("customers.view_customer", customer_id=new_c.id),
                sender_id=current_user.employee.id,
                organization_id=current_user.organization_id,
            )

        db.session.commit()
        flash(f'Lead "{lead.name}" converted to customer!', "leadssuccess")
        next_url = request.args.get("next") or request.form.get("next")
        if next_url:
            return redirect(safe_redirect_target(next_url, url_for("leads.lead_workflow", lead_id=lead.id)))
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

    overdue_query = LeadWorkflowService.exclude_auto_measurement_followups(
        LeadFollowUp.query.join(Lead).filter(
            LeadFollowUp.organization_id == org_id,
            LeadFollowUp.is_done == False,
            LeadFollowUp.follow_up_date <= today,
            Lead.is_deleted == False,
        )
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
        LeadWorkflowService.exclude_auto_measurement_followups(
            LeadFollowUp.query.join(Lead).filter(
                LeadFollowUp.organization_id == org_id,
                LeadFollowUp.is_done == False,
                LeadFollowUp.follow_up_date > today,
                Lead.is_deleted == False,
            )
        )
        .order_by(LeadFollowUp.follow_up_date.asc())
        .all()
    )

    # Recent completed (last 15)
    completed = (
        LeadWorkflowService.exclude_auto_measurement_followups(
            LeadFollowUp.query.join(Lead).filter(
                LeadFollowUp.organization_id == org_id,
                LeadFollowUp.is_done == True,
                Lead.is_deleted == False,
            )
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

    next_url = request.form.get("next")
    default_dest = url_for("leads.view_lead", lead_id=lead_id) + "#followups"
    if not follow_date:
        flash("Follow-up date is required.", "leadserror")
        return redirect(safe_redirect_target(next_url, url_for("leads.view_lead", lead_id=lead_id, tab="followups")))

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

    return redirect(safe_redirect_target(next_url, default_dest))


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
    next_url = request.form.get("next")
    return redirect(safe_redirect_target(next_url, url_for("leads.view_lead", lead_id=fu.lead_id)))


@leads_bp.route("/leads/api/<int:lead_id>/quick-status", methods=["POST"])
@login_required
def quick_update_lead_status(lead_id):
    """Update a Lead's status cleanly from Lead Lifecycle Canvas."""
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    data = request.get_json(silent=True) or request.form
    new_status_val = (data.get("status") or "").strip()
    status_map = {e.value: e for e in LeadStatus}
    if new_status_val not in status_map:
        return jsonify({"success": False, "error": f"Invalid status '{new_status_val}'."}), 400

    old_val = lead.status_display
    lead.status = status_map[new_status_val]
    if current_user.employee:
        lead.updated_by = current_user.employee.id
    lead.updated_at = datetime.utcnow()

    try:
        if current_user.employee:
            log_lead_event(
                lead.id,
                "status_changed",
                f"{current_user.employee.name} updated status from {old_val} to {new_status_val}.",
                "🔄",
                current_user.employee.id,
                org_id,
            )
        db.session.commit()
        return jsonify({"success": True, "status": lead.status_display})
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Error updating lead status from canvas")
        return jsonify({"success": False, "error": "Failed to update lead status."}), 500


@leads_bp.route("/leads/api/<int:lead_id>/priority", methods=["POST"])
@login_required
def quick_update_lead_priority(lead_id):
    """Persist manual Lead priority selection from Lead Box or Lead List."""
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    data = request.get_json(silent=True) or request.form
    requested = (data.get("priority") or "").strip().upper()
    if requested not in (*VALID_LEAD_PRIORITIES, "AUTO"):
        return jsonify({
            "success": False,
            "error": "Invalid priority. Choose LOW, MEDIUM, HIGH, URGENT, or AUTO.",
        }), 400

    actor_emp = getattr(current_user, "employee", None)
    actor_id = actor_emp.id if actor_emp else None
    actor_name = actor_emp.name if actor_emp else "System"

    lead.priority = None if requested == "AUTO" else requested
    if actor_id:
        lead.updated_by = actor_id
    lead.updated_at = datetime.utcnow()

    effective_priority = (
        _compute_auto_lead_priority(lead, org_id)
        if lead.priority is None
        else lead.priority
    )
    log_msg = (
        f"Lead priority reset to automatic ({effective_priority}) by {actor_name}."
        if lead.priority is None
        else f"Lead priority changed to {effective_priority} by {actor_name}."
    )

    try:
        log_lead_event(
            lead.id,
            "lead_priority_changed",
            log_msg,
            "🏷️",
            actor_id,
            org_id,
        )
        db.session.commit()
        return jsonify({
            "success": True,
            "lead_id": lead.id,
            "priority": effective_priority,
            "is_manual": lead.priority is not None,
        })
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Error updating lead priority from canvas")
        return jsonify({"success": False, "error": "Failed to update lead priority."}), 500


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


# ─────────────────────────────────────────────────────────────
# DYNAMIC LEAD CREATION & LIFECYCLE WORKFLOW STUDIO
# ─────────────────────────────────────────────────────────────


def _wf_response(
    lead,
    message: str,
    ok: bool = True,
    status_code: int = 200,
    include_html: bool = False,
    tone: str = None,
):
    resolved_tone = tone or ("success" if ok else "error")
    accept_hdr = request.headers.get("Accept") or ""
    wants_json = (
        request.is_json
        or "application/json" in accept_hdr
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
    )
    if wants_json:
        should_render = (ok or include_html) and (lead is not None)
        wf_state = LeadWorkflowService.build_workflow_state(lead) if should_render else None
        html_fragment = None
        if should_render:
            employees = (
                Employee.query.filter_by(
                    organization_id=lead.organization_id, is_deleted=False
                )
                .order_by(Employee.name.asc())
                .all()
            )
            can_reconcile = role_value(current_user) in (
                UserRole.ADMIN.value,
                UserRole.MANAGER.value,
            )
            html_fragment = render_template(
                "leads/_lead_workflow_content.html",
                lead=lead,
                wf=wf_state,
                employees=employees,
                can_reconcile_whatsapp=can_reconcile,
            )
        return (
            jsonify({
                "success": ok,
                "tone": resolved_tone,
                "message": message,
                "workflow": wf_state,
                "lead_status": lead.status_display if lead else None,
                "html": html_fragment,
            }),
            status_code,
        )
    flash_cat = (
        "leadswarning"
        if resolved_tone == "warning"
        else ("leadssuccess" if ok else "leadserror")
    )
    flash(message, flash_cat)
    return redirect(url_for("leads.lead_workflow", lead_id=lead.id))


@leads_bp.route("/leads/<int:lead_id>/workflow", methods=["GET"])
@login_required
def lead_workflow(lead_id):
    """Interactive dynamic Lead Workflow Canvas for a registered Lead."""
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(
        id=lead_id, organization_id=org_id, is_deleted=False
    ).first_or_404()
    employees = (
        Employee.query.filter_by(organization_id=org_id, is_deleted=False)
        .order_by(Employee.name.asc())
        .all()
    )
    wf = LeadWorkflowService.build_workflow_state(lead)
    can_reconcile = role_value(current_user) in (
        UserRole.ADMIN.value,
        UserRole.MANAGER.value,
    )
    return render_template(
        "leads/lead_workflow.html",
        lead=lead,
        wf=wf,
        employees=employees,
        can_reconcile_whatsapp=can_reconcile,
    )


@leads_bp.route("/leads/<int:lead_id>/workflow/requirements", methods=["POST"])
@login_required
def lead_workflow_requirements(lead_id):
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    summary = request.form.get("requirement_summary", "") if not request.is_json else (request.get_json() or {}).get("requirement_summary", "")
    files = request.files.getlist("requirement_files") if "requirement_files" in request.files else []
    try:
        LeadWorkflowService.save_requirements(org_id, lead, summary, files, actor_id)
        db.session.commit()
        return _wf_response(lead, "Requirements saved. Choose whether sizes are available.")
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Failed saving lead requirements")
        return _wf_response(lead, f"Error saving requirements: {e}", ok=False, status_code=400)


def _dispatch_measurement_whatsapp(
    org_id: int,
    lead: Lead,
    wf,
    event_type: str,
    actor_id,
    base_msg: str,
    *,
    override_assignee_id=None,
    override_assignment_generation=None,
    context_notes=None,
):
    """Post-commit WhatsMarketing dispatch helper; never raises to break CRM workflow."""
    if not event_type:
        return base_msg, "success"
    try:
        from services.whatsmarketing_service import WhatsMarketingService

        wa_log = WhatsMarketingService.send_measurement_notification(
            org_id=org_id,
            lead=lead,
            wf=wf,
            event_type=event_type,
            actor_id=actor_id,
            override_assignee_id=override_assignee_id,
            override_assignment_generation=override_assignment_generation,
            context_notes=context_notes,
        )
        if wa_log:
            tech_name = wa_log.employee.name if wa_log.employee else "technician"
            ev_lbl = WhatsMarketingService.event_label(event_type)
            if wa_log.status == "SENT":
                return f"{base_msg} WhatsApp ({ev_lbl}) sent to {tech_name}.", "success"
            return f"{base_msg} (WhatsApp failed: {wa_log.error_message})", "warning"
    except Exception:
        current_app.logger.exception("Post-commit WhatsMarketing dispatch raised unexpectedly")
    return base_msg, "success"


@leads_bp.route("/leads/<int:lead_id>/workflow/sizes-available", methods=["POST"])
@login_required
def lead_workflow_sizes_available(lead_id):
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    data = request.get_json(silent=True) if request.is_json else request.form
    answer = (data.get("sizes_available") or "").strip().upper()
    try:
        wf = LeadWorkflowService.set_sizes_available(org_id, lead, answer, actor_id)
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return _wf_response(lead, str(e), ok=False, status_code=400)

    msg = (
        "Sizes marked available — upload and verify size sheets below."
        if answer == "YES"
        else "Measurement required — fill out the site visit schedule below."
    )
    msg, tone = _dispatch_measurement_whatsapp(
        org_id=org_id,
        lead=lead,
        wf=wf,
        event_type=getattr(wf, "_measurement_dispatch_event", None),
        actor_id=actor_id,
        base_msg=msg,
        override_assignee_id=getattr(wf, "_cancelled_assignee_id", None),
        override_assignment_generation=getattr(wf, "_cancelled_assignment_version", None),
        context_notes=getattr(wf, "_cancelled_reason", None),
    )
    return _wf_response(lead, msg, tone=tone)


@leads_bp.route("/leads/<int:lead_id>/workflow/measurement/schedule", methods=["POST"])
@login_required
def lead_workflow_schedule_measurement(lead_id):
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    data = request.get_json(silent=True) if request.is_json else request.form
    assignee_id = tenant_record_id(
        Employee, data.get("measurement_assigned_to_id"), org_id, is_deleted=False
    )
    try:
        wf = LeadWorkflowService.schedule_measurement(
            org_id=org_id,
            lead=lead,
            assignee_id=assignee_id,
            scheduled_at_str=data.get("measurement_scheduled_at", ""),
            site_address=data.get("measurement_site_address", ""),
            remarks=data.get("measurement_remarks", ""),
            actor_id=actor_id,
        )
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Failed scheduling measurement")
        return _wf_response(lead, str(e), ok=False, status_code=400)

    msg, resp_tone = _dispatch_measurement_whatsapp(
        org_id=org_id,
        lead=lead,
        wf=wf,
        event_type=getattr(wf, "_measurement_dispatch_event", None),
        actor_id=actor_id,
        base_msg="Measurement visit scheduled successfully.",
    )
    return _wf_response(lead, msg, tone=resp_tone)


@leads_bp.route("/leads/<int:lead_id>/workflow/measurement/cancel", methods=["POST"])
@login_required
def lead_workflow_cancel_measurement(lead_id):
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    data = request.get_json(silent=True) if request.is_json else request.form
    reason = data.get("cancellation_reason", "")
    try:
        wf = LeadWorkflowService.cancel_measurement(
            org_id=org_id,
            lead=lead,
            reason=reason,
            actor_id=actor_id,
        )
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return _wf_response(lead, str(e), ok=False, status_code=400)

    msg, resp_tone = _dispatch_measurement_whatsapp(
        org_id=org_id,
        lead=lead,
        wf=wf,
        event_type=getattr(wf, "_measurement_dispatch_event", None),
        actor_id=actor_id,
        base_msg="Scheduled measurement visit cancelled.",
        override_assignee_id=getattr(wf, "_cancelled_assignee_id", None),
        override_assignment_generation=getattr(wf, "_cancelled_assignment_version", None),
        context_notes=getattr(wf, "_cancelled_reason", None),
    )
    return _wf_response(lead, msg, tone=resp_tone)


@leads_bp.route("/leads/<int:lead_id>/workflow/measurement/whatsapp-retry", methods=["POST"])
@login_required
def lead_workflow_retry_whatsapp(lead_id):
    from model import WhatsAppNotificationLog
    from services.whatsmarketing_service import WhatsMarketingService

    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    data = request.get_json(silent=True) if request.is_json else request.form
    log_id_raw = data.get("log_id")
    try:
        log_id = int(log_id_raw)
    except (TypeError, ValueError):
        return _wf_response(lead, "Invalid WhatsApp notification log ID.", ok=False, status_code=400, include_html=True)

    log_row = WhatsAppNotificationLog.query.filter_by(
        id=log_id, organization_id=org_id, lead_id=lead.id
    ).first()
    if not log_row:
        abort(404)

    try:
        retry_log = WhatsMarketingService.retry_notification(
            org_id=org_id, log_id=log_row.id, actor_id=actor_id
        )
        ok = retry_log.status == "SENT"
        tech_name = retry_log.employee.name if retry_log.employee else "technician"
        if retry_log.status == "UNKNOWN":
            msg = f"WhatsApp delivery for {tech_name} is unconfirmed (UNKNOWN) — please reconcile manually."
            return _wf_response(lead, msg, ok=False, status_code=200, include_html=True, tone="warning")
        msg = (
            f"WhatsApp alert resent to {tech_name}."
            if ok
            else f"WhatsApp retry failed: {retry_log.error_message}"
        )
        return _wf_response(lead, msg, ok=ok, status_code=200, include_html=True)
    except Exception as e:
        db.session.rollback()
        return _wf_response(lead, str(e), ok=False, status_code=400, include_html=True)


@leads_bp.route("/leads/<int:lead_id>/workflow/measurement/whatsapp-reconcile", methods=["POST"])
@login_required
@require_roles(UserRole.ADMIN, UserRole.MANAGER)
def lead_workflow_reconcile_whatsapp(lead_id):
    from model import WhatsAppNotificationLog
    from services.whatsmarketing_service import WhatsMarketingService

    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    data = request.get_json(silent=True) if request.is_json else request.form
    log_id_raw = data.get("log_id")
    try:
        log_id = int(log_id_raw)
    except (TypeError, ValueError):
        return _wf_response(
            lead, "Invalid WhatsApp notification log ID.", ok=False, status_code=400, include_html=True
        )

    log_row = WhatsAppNotificationLog.query.filter_by(
        id=log_id, organization_id=org_id, lead_id=lead.id
    ).first()
    if not log_row:
        abort(404)

    resolution = data.get("resolution", "")
    note = data.get("note", "")
    try:
        updated = WhatsMarketingService.reconcile_notification(
            org_id=org_id,
            log_id=log_row.id,
            resolution=resolution,
            note=note,
            actor_id=actor_id,
        )
        msg = (
            "Notification manually reconciled as Delivered."
            if updated.status == "SENT"
            else "Notification marked Not Received — Retry WhatsApp is now unlocked."
        )
        return _wf_response(
            lead,
            msg,
            ok=True,
            status_code=200,
            include_html=True,
            tone="success" if updated.status == "SENT" else "warning",
        )
    except Exception as e:
        db.session.rollback()
        return _wf_response(lead, str(e), ok=False, status_code=400, include_html=True)


@leads_bp.route("/leads/<int:lead_id>/workflow/measurement/complete", methods=["POST"])
@login_required
def lead_workflow_complete_measurement(lead_id):
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    data = request.get_json(silent=True) if request.is_json else request.form
    files = request.files.getlist("measurement_files") if "measurement_files" in request.files else []
    try:
        wf = LeadWorkflowService.complete_measurement(
            org_id=org_id,
            lead=lead,
            remarks=data.get("measurement_remarks", ""),
            files=files,
            actor_id=actor_id,
        )
        db.session.commit()
    except Exception as e:
        db.session.rollback()
        return _wf_response(lead, str(e), ok=False, status_code=400)

    msg, resp_tone = _dispatch_measurement_whatsapp(
        org_id=org_id,
        lead=lead,
        wf=wf,
        event_type=getattr(wf, "_measurement_dispatch_event", None),
        actor_id=actor_id,
        base_msg="Measurement completed! Upload & confirm final sizes below.",
    )
    return _wf_response(lead, msg, tone=resp_tone)


@leads_bp.route("/leads/<int:lead_id>/workflow/sizes-verify", methods=["POST"])
@login_required
def lead_workflow_verify_sizes(lead_id):
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    data = request.get_json(silent=True) if request.is_json else request.form
    files = request.files.getlist("size_files") if "size_files" in request.files else []
    try:
        LeadWorkflowService.save_and_verify_sizes(
            org_id=org_id,
            lead=lead,
            size_notes=data.get("size_notes", ""),
            files=files,
            actor_id=actor_id,
        )
        db.session.commit()
        return _wf_response(lead, "Sizes confirmed & verified! Quotation step unlocked.")
    except Exception as e:
        db.session.rollback()
        return _wf_response(lead, str(e), ok=False, status_code=400)


@leads_bp.route("/leads/<int:lead_id>/workflow/quotation-created", methods=["POST"])
@login_required
def lead_workflow_quotation_created(lead_id):
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    data = request.get_json(silent=True) if request.is_json else request.form
    answer = (data.get("quotation_created") or "").strip().upper()
    try:
        LeadWorkflowService.set_quotation_created(org_id, lead, answer, actor_id)
        db.session.commit()
        return _wf_response(
            lead,
            "Upload your quotation file or link an existing quotation."
            if answer == "YES"
            else "Click 'Create Quotation' below to prefill customer details.",
        )
    except Exception as e:
        db.session.rollback()
        return _wf_response(lead, str(e), ok=False, status_code=400)


@leads_bp.route("/leads/<int:lead_id>/workflow/quotation-save", methods=["POST"])
@login_required
def lead_workflow_quotation_save(lead_id):
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    data = request.get_json(silent=True) if request.is_json else request.form
    files = request.files.getlist("quotation_files") if "quotation_files" in request.files else []
    q_id_raw = data.get("quotation_id")
    q_id = int(q_id_raw) if (q_id_raw and str(q_id_raw).isdigit()) else None
    amt_raw = data.get("external_quotation_amount")
    try:
        ext_amt = float(amt_raw) if (amt_raw not in (None, "")) else None
    except ValueError:
        ext_amt = None

    try:
        LeadWorkflowService.save_quotation_details(
            org_id=org_id,
            lead=lead,
            quotation_id=q_id,
            external_ref=data.get("external_quotation_ref", ""),
            external_amount=ext_amt,
            files=files,
            actor_id=actor_id,
            quotation_notes=data.get("quotation_notes"),
        )
        db.session.commit()
        return _wf_response(lead, "Quotation recorded! Update status when ready to send to customer.")
    except Exception as e:
        db.session.rollback()
        return _wf_response(lead, str(e), ok=False, status_code=400)


@leads_bp.route("/leads/<int:lead_id>/workflow/quotation-status", methods=["POST"])
@login_required
def lead_workflow_quotation_status(lead_id):
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    data = request.get_json(silent=True) if request.is_json else request.form
    q_status = data.get("quotation_status", "")
    try:
        LeadWorkflowService.update_quotation_workflow_status(org_id, lead, q_status, actor_id)
        db.session.commit()
        msg = (
            "Quotation marked Sent to Customer — Won / Hold / Lost decision unlocked!"
            if q_status.upper() == "SENT_TO_CUSTOMER"
            else f"Quotation status updated to {q_status.replace('_', ' ').title()}."
        )
        return _wf_response(lead, msg)
    except Exception as e:
        db.session.rollback()
        return _wf_response(lead, str(e), ok=False, status_code=400)


@leads_bp.route("/leads/<int:lead_id>/workflow/decision", methods=["POST"])
@login_required
def lead_workflow_decision(lead_id):
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    data = request.get_json(silent=True) if request.is_json else request.form
    decision = data.get("decision", "")
    try:
        LeadWorkflowService.record_customer_decision(
            org_id=org_id,
            lead=lead,
            decision=decision,
            notes=data.get("decision_notes", ""),
            hold_followup_str=data.get("hold_followup_date", ""),
            actor_id=actor_id,
        )
        db.session.commit()
        return _wf_response(lead, f"Customer decision recorded as {decision.upper()}.")
    except Exception as e:
        db.session.rollback()
        return _wf_response(lead, str(e), ok=False, status_code=400)


@leads_bp.route("/leads/<int:lead_id>/workflow/convert-customer", methods=["POST"])
@login_required
def lead_workflow_convert_customer(lead_id):
    org_id = current_user.organization_id
    lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first_or_404()
    actor_id = current_user.employee.id if current_user.employee else None
    try:
        cust = LeadWorkflowService.convert_to_customer_from_workflow(org_id, lead, actor_id)
        db.session.commit()
        return _wf_response(
            lead,
            f"Lead converted to Customer ({cust.name}) — status updated to 'Converted to Customer'!",
        )
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Failed converting lead to customer")
        return _wf_response(lead, str(e), ok=False, status_code=400)
