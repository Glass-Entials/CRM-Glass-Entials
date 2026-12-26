"""
services/lead_workflow_service.py
Service managing the dynamic end-to-end Lead Lifecycle & Qualification Workflow:
Lead Registration -> Requirement Collection -> Sizes Available? (Yes: Upload Sizes / No: Schedule & Complete Measurement -> Upload Sizes)
-> Quotation Created? (Yes: Upload/Link / No: Redirect to Create Quotation with Customer Details) -> Sent to Customer
-> Customer Decision (Won -> Create Customer + Create Order / Hold -> Follow-up Later / Lost -> Close Lead)
-> Converted to Customer.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy import not_, or_
from sqlalchemy.exc import OperationalError, ProgrammingError

from model import (
    db,
    Lead,
    LeadStatus,
    LeadWorkflow,
    LeadFollowUp,
    FollowUpMethod,
    FollowUpOutcome,
    CRMDocument,
    Customer,
    CustomerStatus,
    Quotation,
    QuotationStatus,
    OrderMaster,
    Employee,
)
from utils.documents import handle_file_upload
from utils.lead_log import log_lead_event
from utils.activity import log_activity
from utils.notifications import create_notification


class LeadWorkflowService:
    """Orchestrates stateful Lead workflow transitions, dynamic step visibility, and OMS/Quotation handoffs."""

    STAGE_META: Dict[str, Dict[str, Any]] = {
        "LEAD_REGISTRATION": {"label": "Lead Registration", "step": 1},
        "REQUIREMENT_COLLECTION": {"label": "Requirement Collection", "step": 2},
        "SIZE_AVAILABILITY_CHECK": {"label": "Sizes Available?", "step": 3},
        "MEASUREMENT_REQUIRED": {"label": "Measurement Required", "step": 3},
        "MEASUREMENT_SCHEDULED": {"label": "Site Visit Scheduled", "step": 3},
        "MEASUREMENT_CANCELLED": {"label": "Measurement Cancelled", "step": 3},
        "MEASUREMENT_COMPLETED": {"label": "Measurement Completed", "step": 4},
        "SIZE_RECEIVED": {"label": "Size Received", "step": 4},
        "SIZE_VERIFIED": {"label": "Size / Requirement Verified", "step": 4},
        "QUOTATION_CHECK": {"label": "Quotation Created?", "step": 5},
        "QUOTATION_PREPARATION": {"label": "Quotation Preparation", "step": 5},
        "INTERNAL_QUOTATION_CHECK": {"label": "Internal Quotation Check", "step": 5},
        "QUOTATION_SENT": {"label": "Quotation Sent to Customer", "step": 6},
        "CUSTOMER_DECISION": {"label": "Customer Decision", "step": 6},
        "WON_PRE_ORDER": {"label": "Won — Pre-Order Check", "step": 7},
        "HOLD_FOLLOW_UP": {"label": "Hold — Follow-up Later", "step": 6},
        "LOST_CLOSED": {"label": "Lost — Closed Lead", "step": 7},
        "CONVERTED_TO_CUSTOMER": {"label": "Converted to Customer", "step": 8},
    }

    @classmethod
    def exclude_auto_measurement_followups(cls, query):
        """Exclude legacy auto-generated site measurement scheduling follow-up rows."""
        return query.filter(
            or_(
                LeadFollowUp.method != FollowUpMethod.SITE_VISIT,
                LeadFollowUp.outcome.is_(None),
                LeadFollowUp.outcome != FollowUpOutcome.MEETING_SCHEDULED,
                LeadFollowUp.notes.is_(None),
                not_(LeadFollowUp.notes.like("Site measurement scheduled.%")),
            )
        )

    @classmethod
    def _load_workflow(cls, org_id: int, lead_id: int) -> Optional[LeadWorkflow]:
        try:
            return LeadWorkflow.query.filter_by(organization_id=org_id, lead_id=lead_id).first()
        except (OperationalError, ProgrammingError):
            return None

    @classmethod
    def get_or_create_workflow(
        cls, org_id: int, lead_id: int, actor_id: Optional[int] = None
    ) -> LeadWorkflow:
        wf = LeadWorkflow.query.filter_by(organization_id=org_id, lead_id=lead_id).first()
        if wf is None:
            lead = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first()
            init_stage = "REQUIREMENT_COLLECTION"
            if lead and (lead.converted_customer or lead.status == LeadStatus.CONVERTED_TO_CUSTOMER):
                init_stage = "CONVERTED_TO_CUSTOMER"
            elif lead and lead.status == LeadStatus.CLOSED:
                init_stage = "LOST_CLOSED"
            wf = LeadWorkflow(
                organization_id=org_id,
                lead_id=lead_id,
                workflow_stage=init_stage,
                measurement_site_address=(
                    ", ".join([p for p in (lead.address, lead.city, lead.state) if p]) if lead else None
                ),
                updated_by_id=actor_id,
            )
            db.session.add(wf)
            db.session.flush()
        return wf

    @classmethod
    def _save_uploaded_files(
        cls,
        files: List[Any],
        lead_id: int,
        org_id: int,
        actor_id: Optional[int],
        workflow_category: str,
        description_prefix: str,
    ) -> int:
        from werkzeug.exceptions import HTTPException

        effective_uploader_id = actor_id
        if not effective_uploader_id:
            lead = db.session.get(Lead, lead_id)
            if lead and lead.organization_id == org_id:
                effective_uploader_id = lead.assigned_to or lead.created_by
        if not effective_uploader_id:
            emp = Employee.query.filter_by(organization_id=org_id, is_deleted=False).first()
            effective_uploader_id = emp.id if emp else None

        saved = 0
        for f in (files or []):
            if not f or not getattr(f, "filename", ""):
                continue
            try:
                ok = handle_file_upload(
                    file=f,
                    entity_type="lead",
                    entity_id=lead_id,
                    organization_id=org_id,
                    uploader_id=effective_uploader_id,
                    description=f"{description_prefix}: {f.filename}",
                    workflow_category=workflow_category,
                )
            except HTTPException as ex:
                code = getattr(ex, "code", 400)
                if code == 413:
                    raise ValueError(f"File '{f.filename}' exceeds the maximum allowed upload size.")
                raise ValueError(
                    f"Unsupported file format for '{f.filename}'. Allowed formats: PDF, PNG, JPG, GIF, WEBP, DOC/DOCX, XLS/XLSX, CSV, TXT, DWG, DXF."
                )
            if ok:
                saved += 1
        return saved

    @classmethod
    def sync_linked_records(cls, org_id: int, lead: Lead, wf: Optional[LeadWorkflow]) -> Dict[str, Any]:
        """Find linked CRM quotations, converted customer, and OMS orders and sync workflow status cleanly."""
        conv_cust = Customer.query.filter_by(
            lead_id=lead.id, organization_id=org_id, is_deleted=False
        ).first()
        q_filters = [Quotation.lead_id == lead.id]
        o_filters = [OrderMaster.lead_id == lead.id]
        if conv_cust:
            q_filters.append(Quotation.customer_id == conv_cust.id)
            o_filters.append(OrderMaster.customer_id == conv_cust.id)

        linked_quotes = (
            Quotation.query.filter(
                Quotation.organization_id == org_id,
                Quotation.is_deleted.isnot(True),
                db.or_(*q_filters),
            )
            .order_by(Quotation.created_at.desc(), Quotation.id.desc())
            .all()
        )
        linked_orders = (
            OrderMaster.query.filter(
                OrderMaster.organization_id == org_id,
                OrderMaster.is_deleted.isnot(True),
                db.or_(*o_filters),
            )
            .order_by(OrderMaster.created_at.desc(), OrderMaster.id.desc())
            .all()
        )

        return {
            "converted_customer": conv_cust,
            "linked_quotes": linked_quotes,
            "linked_orders": linked_orders,
        }

    @classmethod
    def build_workflow_state(cls, lead: Lead) -> Dict[str, Any]:
        """Build complete UI state for the Dynamic Lead Creation & Lifecycle Studio."""
        org_id = lead.organization_id
        wf = cls._load_workflow(org_id, lead.id)
        linked = cls.sync_linked_records(org_id, lead, wf)
        conv_cust = linked["converted_customer"]
        linked_quotes = linked["linked_quotes"]
        linked_orders = linked["linked_orders"]

        all_docs = (
            CRMDocument.query.filter_by(lead_id=lead.id, organization_id=org_id)
            .order_by(CRMDocument.uploaded_at.desc(), CRMDocument.id.desc())
            .all()
        )
        docs_by_cat: Dict[str, List[Dict[str, Any]]] = {
            "REQUIREMENT": [],
            "SIZE_SHEET": [],
            "MEASUREMENT_PHOTO": [],
            "QUOTATION_PDF": [],
            "OTHER": [],
        }
        for d in all_docs:
            cat = (getattr(d, "workflow_category", None) or "").upper()
            if cat not in docs_by_cat:
                desc_u = (d.description or "").upper()
                if "[MEASUREMENT_PHOTO]" in desc_u:
                    cat = "MEASUREMENT_PHOTO"
                elif "[REQUIREMENT]" in desc_u or "REQUIREMENT" in desc_u:
                    cat = "REQUIREMENT"
                elif "[SIZE" in desc_u or "[MEASUREMENT" in desc_u:
                    cat = "SIZE_SHEET"
                elif "[QUOTATION" in desc_u:
                    cat = "QUOTATION_PDF"
                else:
                    cat = "OTHER"
            docs_by_cat[cat].append({
                "id": d.id,
                "name": d.original_name,
                "file_type": (d.file_type or "").upper(),
                "file_size_kb": round((d.file_size or 0) / 1024, 1),
                "description": d.description or "",
                "uploaded_by": d.uploader.name if d.uploader else "System",
                "uploaded_at": d.uploaded_at.strftime("%d %b %Y, %I:%M %p") if d.uploaded_at else "—",
            })

        req_done = bool(
            (wf and (wf.requirement_uploaded or (wf.requirement_summary or "").strip()))
            or docs_by_cat["REQUIREMENT"]
        )

        sizes_available = wf.sizes_available if wf else None
        measurement_status = wf.measurement_status if wf else "NOT_REQUIRED"
        size_verified = bool(wf and wf.size_verified)

        # Latest linked quotation (either selected or newest CRM quotation for this lead)
        active_quote = None
        if wf and wf.quotation_id:
            active_quote = next((q for q in linked_quotes if q.id == wf.quotation_id), None)
        if active_quote is None and linked_quotes:
            active_quote = linked_quotes[0]

        quotation_created = wf.quotation_created if wf else None
        if quotation_created is None and (active_quote or docs_by_cat["QUOTATION_PDF"]):
            quotation_created = "YES"

        quotation_status = wf.quotation_status if wf else "PENDING"
        if active_quote and active_quote.status in (QuotationStatus.SENT, QuotationStatus.ACCEPTED):
            quotation_status = "SENT_TO_CUSTOMER"
        elif quotation_status == "PENDING" and (active_quote or docs_by_cat["QUOTATION_PDF"] or (wf and wf.external_quotation_ref)):
            quotation_status = "PREPARATION"

        customer_decision = wf.customer_decision if wf else "PENDING"
        is_converted_customer = bool(conv_cust or lead.status == LeadStatus.CONVERTED_TO_CUSTOMER)
        if is_converted_customer and customer_decision == "PENDING":
            customer_decision = "WON"

        # Determine dynamic progressive box visibility
        show_requirements_box = True
        show_sizes_question = req_done or bool(sizes_available) or size_verified
        show_measurement_box = sizes_available == "NO"
        show_size_upload_box = (
            sizes_available == "YES"
            or (sizes_available == "NO" and measurement_status == "COMPLETED")
            or size_verified
        )
        show_quotation_box = size_verified or bool(quotation_created) or bool(active_quote)
        show_quotation_status_box = show_quotation_box and (
            quotation_created == "YES"
            or bool(active_quote)
            or bool(docs_by_cat["QUOTATION_PDF"])
            or bool(wf and (wf.external_quotation_ref or wf.quotation_notes))
        )
        show_decision_box = (quotation_status == "SENT_TO_CUSTOMER") or customer_decision in ("WON", "HOLD", "LOST")
        show_conversion_box = customer_decision == "WON" or is_converted_customer

        # Derive authoritative stage
        if is_converted_customer or linked_orders:
            current_stage = "CONVERTED_TO_CUSTOMER"
        elif customer_decision == "LOST" or lead.status == LeadStatus.CLOSED:
            current_stage = "LOST_CLOSED"
        elif customer_decision == "HOLD":
            current_stage = "HOLD_FOLLOW_UP"
        elif customer_decision == "WON":
            current_stage = "WON_PRE_ORDER"
        elif quotation_status == "SENT_TO_CUSTOMER":
            current_stage = "CUSTOMER_DECISION"
        elif quotation_status == "INTERNAL_CHECK":
            current_stage = "INTERNAL_QUOTATION_CHECK"
        elif quotation_status == "PREPARATION" or show_quotation_status_box:
            current_stage = "QUOTATION_PREPARATION"
        elif show_quotation_box and not show_quotation_status_box:
            current_stage = "QUOTATION_CHECK"
        elif size_verified:
            current_stage = "SIZE_VERIFIED"
        elif sizes_available == "NO" and measurement_status == "COMPLETED":
            current_stage = "MEASUREMENT_COMPLETED"
        elif sizes_available == "NO" and measurement_status == "SCHEDULED":
            current_stage = "MEASUREMENT_SCHEDULED"
        elif sizes_available == "NO" and measurement_status == "CANCELLED":
            current_stage = "MEASUREMENT_CANCELLED"
        elif sizes_available == "NO":
            current_stage = "MEASUREMENT_REQUIRED"
        elif sizes_available == "YES":
            current_stage = "SIZE_RECEIVED"
        elif req_done:
            current_stage = "SIZE_AVAILABILITY_CHECK"
        else:
            current_stage = "REQUIREMENT_COLLECTION"

        stage_info = cls.STAGE_META.get(current_stage, {"label": current_stage, "step": 2})

        # 8-Step Top Progress Rail for Lead Workflow Canvas
        active_step_num = stage_info["step"]
        steps_rail = [
            {"num": 1, "key": "REG", "label": "Lead Registered", "state": "done"},
            {"num": 2, "key": "REQ", "label": "Requirements", "state": "done" if req_done else ("active" if active_step_num == 2 else "pending")},
            {
                "num": 3,
                "key": "SIZE_Q",
                "label": "Measurement" if sizes_available == "NO" else "Sizes Available?",
                "state": "done" if (size_verified or measurement_status == "COMPLETED") else ("active" if active_step_num == 3 else "pending"),
            },
            {
                "num": 4,
                "key": "SIZE_VER",
                "label": "Size Verified",
                "state": "done" if size_verified else ("active" if active_step_num == 4 else "pending"),
            },
            {
                "num": 5,
                "key": "QUOTE",
                "label": "Quotation Prep",
                "state": "done" if quotation_status == "SENT_TO_CUSTOMER" else ("active" if active_step_num == 5 else "pending"),
            },
            {
                "num": 6,
                "key": "DECISION",
                "label": "Sent & Decision",
                "state": "done" if customer_decision in ("WON", "LOST") else ("active" if active_step_num == 6 else "pending"),
            },
            {
                "num": 7,
                "key": "OUTCOME",
                "label": "Lost / Closed" if customer_decision == "LOST" else "Won & Pre-Order",
                "state": "done" if (is_converted_customer or customer_decision == "LOST") else ("active" if active_step_num == 7 else "pending"),
            },
            {
                "num": 8,
                "key": "CONVERT",
                "label": "Converted to Customer",
                "state": "done" if is_converted_customer else ("active" if active_step_num == 8 else "pending"),
            },
        ]

        followups = (
            cls.exclude_auto_measurement_followups(
                LeadFollowUp.query.filter_by(lead_id=lead.id, organization_id=org_id)
            )
            .order_by(LeadFollowUp.follow_up_date.desc())
            .limit(10)
            .all()
        )

        from services.whatsmarketing_service import WhatsMarketingService
        from services.measurement_portal_service import MeasurementPortalService

        wa_safe_cfg = WhatsMarketingService.get_safe_settings_view(org_id)
        wa_latest_log = WhatsMarketingService.get_latest_measurement_log(
            org_id,
            lead.id,
            current_assignee_id=wf.measurement_assigned_to_id if wf else None,
            enforce_current_assignee=True,
            current_assignment_version=wf.measurement_assignment_version if wf else 0,
        )
        portal_summary = MeasurementPortalService.get_crm_portal_summary(org_id, lead.id, wf)

        year = lead.created_at.year if lead.created_at else datetime.utcnow().year
        return {
            "lead_id": lead.id,
            "lead_code": f"GLS-LEAD-{year}-{lead.id:05d}",
            "current_stage": current_stage,
            "current_stage_label": stage_info["label"],
            "active_step_num": active_step_num,
            "steps_rail": steps_rail,
            "requirement_done": req_done,
            "requirement_summary": (wf.requirement_summary if wf else "") or (lead.notes or ""),
            "sizes_available": sizes_available,
            "size_verified": size_verified,
            "size_notes": (wf.size_notes if wf else "") or "",
            "measurement_status": measurement_status,
            "measurement_assignee_id": wf.measurement_assigned_to_id if wf else (lead.assigned_to or None),
            "measurement_assignee_name": (
                wf.measurement_assignee.name
                if (wf and wf.measurement_assignee)
                else (lead.assignee.name if lead.assignee else "Unassigned")
            ),
            "measurement_scheduled_at": (
                wf.measurement_scheduled_at.strftime("%Y-%m-%dT%H:%M")
                if (wf and wf.measurement_scheduled_at)
                else ""
            ),
            "measurement_scheduled_display": (
                wf.measurement_scheduled_at.strftime("%d %b %Y, %I:%M %p")
                if (wf and wf.measurement_scheduled_at)
                else "Not scheduled"
            ),
            "measurement_site_address": (
                (wf.measurement_site_address if wf else None)
                or ", ".join([p for p in (lead.address, lead.city, lead.state) if p])
                or ""
            ),
            "measurement_completed_display": (
                wf.measurement_completed_at.strftime("%d %b %Y, %I:%M %p")
                if (wf and wf.measurement_completed_at)
                else None
            ),
            "measurement_remarks": (wf.measurement_remarks if wf else "") or "",
            "quotation_created": quotation_created,
            "quotation_status": quotation_status,
            "quotation_sent_display": (
                wf.quotation_sent_at.strftime("%d %b %Y, %I:%M %p")
                if (wf and wf.quotation_sent_at)
                else None
            ),
            "active_quote": {
                "id": active_quote.id,
                "number": active_quote.quotation_number,
                "status": active_quote.status.value if active_quote.status else "Draft",
                "amount": float(active_quote.total_amount or 0),
                "issue_date": active_quote.issue_date.strftime("%d %b %Y") if active_quote.issue_date else "—",
            } if active_quote else None,
            "external_quotation_ref": (wf.external_quotation_ref if wf else "") or "",
            "external_quotation_amount": wf.external_quotation_amount if wf else None,
            "quotation_notes": (wf.quotation_notes if wf else "") or "",
            "linked_quotes": [
                {
                    "id": q.id,
                    "number": q.quotation_number,
                    "status": q.status.value if q.status else "Draft",
                    "amount": float(q.total_amount or 0),
                }
                for q in linked_quotes
            ],
            "customer_decision": customer_decision,
            "decision_notes": (wf.decision_notes if wf else "") or "",
            "hold_followup_at": (
                wf.hold_followup_date.strftime("%Y-%m-%dT%H:%M")
                if (wf and wf.hold_followup_date)
                else ""
            ),
            "is_converted_customer": is_converted_customer,
            "converted_customer": {
                "id": conv_cust.id,
                "name": conv_cust.name,
                "city": conv_cust.city or "—",
            } if conv_cust else None,
            "linked_orders": [
                {
                    "id": o.id,
                    "number": o.master_order_number,
                    "status": o.status,
                    "amount": float(o.net_order_amount or 0),
                }
                for o in linked_orders
            ],
            "docs": docs_by_cat,
            "followups": [
                {
                    "id": f.id,
                    "method": f.method.value if f.method else "Call",
                    "notes": f.notes or "",
                    "date": f.follow_up_date.strftime("%d %b %Y, %I:%M %p") if f.follow_up_date else "—",
                    "is_done": bool(f.is_done),
                }
                for f in followups
            ],
            "whatsapp_enabled": bool(wa_safe_cfg.get("is_enabled") and wa_safe_cfg.get("has_webhook_url")),
            "whatsapp_log": wa_latest_log,
            "portal_status": portal_summary["portal_status"],
            "measurement_submissions": portal_summary["submissions"],
            "flags": {
                "show_requirements_box": show_requirements_box,
                "show_sizes_question": show_sizes_question,
                "show_measurement_box": show_measurement_box,
                "show_size_upload_box": show_size_upload_box,
                "show_quotation_box": show_quotation_box,
                "show_quotation_status_box": show_quotation_status_box,
                "show_decision_box": show_decision_box,
                "show_conversion_box": show_conversion_box,
            },
        }

    @classmethod
    def save_requirements(
        cls,
        org_id: int,
        lead: Lead,
        summary: str,
        files: List[Any],
        actor_id: Optional[int],
    ) -> LeadWorkflow:
        wf = cls.get_or_create_workflow(org_id, lead.id, actor_id=actor_id)
        if summary and summary.strip():
            wf.requirement_summary = summary.strip()
        cls._save_uploaded_files(
            files, lead.id, org_id, actor_id, "REQUIREMENT", "[REQUIREMENT]"
        )
        # Explicitly saving Step 2 confirms Requirements Collected even when discussed verbally without extra notes/files.
        wf.requirement_uploaded = True
        if not wf.workflow_stage or wf.workflow_stage in ("LEAD_REGISTRATION", "REQUIREMENT_COLLECTION"):
            wf.workflow_stage = "SIZE_AVAILABILITY_CHECK"
        if lead.status == LeadStatus.NEW:
            lead.status = LeadStatus.ACTIVE
        wf.updated_by_id = actor_id
        wf.updated_at = datetime.utcnow()
        if actor_id:
            log_lead_event(lead.id, "requirements_saved", "Lead requirements updated.", "📋", actor_id, org_id)
        return wf

    @classmethod
    def set_sizes_available(
        cls, org_id: int, lead: Lead, answer: str, actor_id: Optional[int]
    ) -> LeadWorkflow:
        ans = (answer or "").strip().upper()
        if ans not in ("YES", "NO"):
            raise ValueError("Sizes available answer must be YES or NO.")
        wf = cls.get_or_create_workflow(org_id, lead.id, actor_id=actor_id)
        prev_status = wf.measurement_status
        prev_assignee_id = wf.measurement_assigned_to_id
        prev_gen = wf.measurement_assignment_version or 1

        wf.requirement_uploaded = True
        wf.sizes_available = ans
        if ans == "YES":
            from services.measurement_portal_service import MeasurementPortalService

            wf.measurement_status = "NOT_REQUIRED"
            wf.workflow_stage = "SIZE_RECEIVED"
            MeasurementPortalService.revoke_active_tokens(
                org_id, lead.id, reason="Sizes marked available — measurement not required"
            )
            if prev_status == "SCHEDULED" and prev_assignee_id:
                wf._measurement_dispatch_event = "measurement_cancelled"
                wf._cancelled_assignee_id = prev_assignee_id
                wf._cancelled_assignment_version = prev_gen
                wf._cancelled_reason = "Sizes marked available — scheduled site measurement cancelled."
            else:
                wf._measurement_dispatch_event = None
        else:
            wf._measurement_dispatch_event = None
            if wf.measurement_status not in ("SCHEDULED", "COMPLETED"):
                wf.measurement_status = "REQUIRED"
                wf.workflow_stage = "MEASUREMENT_REQUIRED"
            if lead.status in (LeadStatus.NEW, LeadStatus.ACTIVE):
                lead.status = LeadStatus.PROSPECT
        wf.updated_by_id = actor_id
        wf.updated_at = datetime.utcnow()
        if actor_id:
            log_lead_event(
                lead.id,
                "sizes_availability_set",
                f"Sizes available marked as {ans}.",
                "📐",
                actor_id,
                org_id,
            )
        return wf

    @classmethod
    def schedule_measurement(
        cls,
        org_id: int,
        lead: Lead,
        assignee_id: Optional[int],
        scheduled_at_str: str,
        site_address: str,
        remarks: str,
        actor_id: Optional[int],
    ) -> LeadWorkflow:
        wf = cls.get_or_create_workflow(org_id, lead.id, actor_id=actor_id)
        prev_assignee_id = wf.measurement_assigned_to_id
        prev_scheduled_at = wf.measurement_scheduled_at
        prev_site_address = (wf.measurement_site_address or "").strip()
        prev_remarks = (wf.measurement_remarks or "").strip()
        prev_status = wf.measurement_status

        wf.sizes_available = "NO"
        wf.requirement_uploaded = True
        wf.measurement_status = "SCHEDULED"
        wf.workflow_stage = "MEASUREMENT_SCHEDULED"
        wf.measurement_assigned_to_id = assignee_id
        wf.measurement_site_address = (site_address or "").strip() or wf.measurement_site_address
        wf.measurement_remarks = (remarks or "").strip() or wf.measurement_remarks

        sched_dt = wf.measurement_scheduled_at or datetime.utcnow()
        if scheduled_at_str:
            for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                try:
                    sched_dt = datetime.strptime(scheduled_at_str.strip(), fmt)
                    break
                except ValueError:
                    continue
        wf.measurement_scheduled_at = sched_dt
        wf.updated_by_id = actor_id
        wf.updated_at = datetime.utcnow()
        if lead.status in (LeadStatus.NEW, LeadStatus.ACTIVE):
            lead.status = LeadStatus.PROSPECT

        # Track assignment version independently of WhatsApp logs (handles A -> B -> A and re-scheduling after CANCELLED/reset)
        if prev_assignee_id != assignee_id or (
            assignee_id and prev_status in ("CANCELLED", "NOT_REQUIRED", "REQUIRED")
        ):
            wf.measurement_assignment_version = (wf.measurement_assignment_version or 0) + 1
        elif not wf.measurement_assignment_version and assignee_id:
            wf.measurement_assignment_version = 1

        # Classify transition strictly into canonical WhatsMarketing event types
        dispatch_event = None
        if assignee_id:
            if (
                prev_assignee_id is None
                or prev_assignee_id != assignee_id
                or prev_status in ("CANCELLED", "NOT_REQUIRED", "REQUIRED")
            ):
                dispatch_event = "measurement_assignment"
            else:
                new_addr = (wf.measurement_site_address or "").strip()
                new_rem = (wf.measurement_remarks or "").strip()
                details_changed = (
                    prev_status != "SCHEDULED"
                    or prev_scheduled_at != sched_dt
                    or new_addr != prev_site_address
                    or new_rem != prev_remarks
                )
                if details_changed:
                    dispatch_event = "measurement_rescheduled"
        wf._measurement_dispatch_event = dispatch_event

        from services.measurement_portal_service import MeasurementPortalService

        db.session.flush()
        if assignee_id:
            rotate_tok = dispatch_event == "measurement_assignment"
            _tok_row, raw_tok = MeasurementPortalService.issue_token_for_workflow(
                org_id, lead, wf, actor_id=actor_id, rotate=rotate_tok
            )
            wf._portal_raw_token = raw_tok
        else:
            MeasurementPortalService.revoke_active_tokens(
                org_id, lead.id, reason="Technician unassigned"
            )
            wf._portal_raw_token = None

        # Site measurement is tracked inside Lead Workflow & System Log (do not clutter Follow-up History)
        if actor_id:
            if assignee_id and assignee_id != actor_id:
                create_notification(
                    recipient_id=assignee_id,
                    title="Site Measurement Assigned",
                    message=f"Site measurement scheduled for lead '{lead.name}'.",
                    link=f"/leads/{lead.id}/workflow",
                    sender_id=actor_id,
                    organization_id=org_id,
                )
            log_lead_event(
                lead.id,
                "measurement_scheduled",
                f"Site measurement scheduled for {sched_dt.strftime('%d %b %Y %I:%M %p')}.",
                "📏",
                actor_id,
                org_id,
            )
        return wf

    @classmethod
    def cancel_measurement(
        cls,
        org_id: int,
        lead: Lead,
        reason: str,
        actor_id: Optional[int],
    ) -> LeadWorkflow:
        wf = cls.get_or_create_workflow(org_id, lead.id, actor_id=actor_id)
        if wf.measurement_status != "SCHEDULED":
            raise ValueError("Only an active scheduled measurement appointment can be cancelled.")

        clean_reason = (reason or "").strip()
        prev_assignee_id = wf.measurement_assigned_to_id
        prev_gen = wf.measurement_assignment_version or 1

        wf.sizes_available = "NO"
        wf.measurement_status = "CANCELLED"
        wf.workflow_stage = "MEASUREMENT_CANCELLED"
        if clean_reason:
            wf.measurement_remarks = clean_reason
        wf.updated_by_id = actor_id
        wf.updated_at = datetime.utcnow()

        wf._measurement_dispatch_event = "measurement_cancelled" if prev_assignee_id else None
        wf._cancelled_assignee_id = prev_assignee_id
        wf._cancelled_assignment_version = prev_gen
        wf._cancelled_reason = clean_reason or "Scheduled measurement visit cancelled."

        from services.measurement_portal_service import MeasurementPortalService

        MeasurementPortalService.revoke_active_tokens(
            org_id, lead.id, reason=clean_reason or "Measurement cancelled"
        )

        if actor_id:
            if prev_assignee_id and prev_assignee_id != actor_id:
                create_notification(
                    recipient_id=prev_assignee_id,
                    title="Site Measurement Cancelled",
                    message=f"Site measurement for lead '{lead.name}' was cancelled.",
                    link=f"/leads/{lead.id}/workflow",
                    sender_id=actor_id,
                    organization_id=org_id,
                )
            log_lead_event(
                lead.id,
                "measurement_cancelled",
                f"Site measurement appointment cancelled. {clean_reason}".strip(),
                "🚫",
                actor_id,
                org_id,
            )
        return wf

    @classmethod
    def complete_measurement(
        cls,
        org_id: int,
        lead: Lead,
        remarks: str,
        files: List[Any],
        actor_id: Optional[int],
    ) -> LeadWorkflow:
        wf = cls.get_or_create_workflow(org_id, lead.id, actor_id=actor_id)
        prev_status = wf.measurement_status
        wf.sizes_available = "NO"
        wf.measurement_status = "COMPLETED"
        wf.measurement_completed_at = datetime.utcnow()
        if remarks:
            wf.measurement_remarks = remarks.strip()
        wf.workflow_stage = "MEASUREMENT_COMPLETED"
        wf.updated_by_id = actor_id
        wf.updated_at = datetime.utcnow()
        cls._save_uploaded_files(
            files, lead.id, org_id, actor_id, "SIZE_SHEET", "[MEASUREMENT]"
        )
        wf._measurement_dispatch_event = (
            "measurement_completed"
            if (prev_status != "COMPLETED" and wf.measurement_assigned_to_id)
            else None
        )
        if actor_id:
            log_lead_event(
                lead.id,
                "measurement_completed",
                "Site measurement marked Completed. Ready for size sheet upload.",
                "✅",
                actor_id,
                org_id,
            )
        return wf

    @classmethod
    def save_and_verify_sizes(
        cls,
        org_id: int,
        lead: Lead,
        size_notes: str,
        files: List[Any],
        actor_id: Optional[int],
    ) -> LeadWorkflow:
        wf = cls.get_or_create_workflow(org_id, lead.id, actor_id=actor_id)
        if not wf.sizes_available:
            wf.sizes_available = "YES"
        if size_notes:
            wf.size_notes = size_notes.strip()
        cls._save_uploaded_files(
            files, lead.id, org_id, actor_id, "SIZE_SHEET", "[SIZE SHEET]"
        )
        wf.size_verified = True
        wf.workflow_stage = "QUOTATION_CHECK"
        wf.updated_by_id = actor_id
        wf.updated_at = datetime.utcnow()
        if actor_id:
            log_lead_event(
                lead.id,
                "sizes_verified",
                "Sizes uploaded & verified — Quotation step unlocked.",
                "📐",
                actor_id,
                org_id,
            )
        return wf

    @classmethod
    def set_quotation_created(
        cls, org_id: int, lead: Lead, answer: str, actor_id: Optional[int]
    ) -> LeadWorkflow:
        ans = (answer or "").strip().upper()
        if ans not in ("YES", "NO"):
            raise ValueError("Quotation created answer must be YES or NO.")
        wf = cls.get_or_create_workflow(org_id, lead.id, actor_id=actor_id)
        wf.size_verified = True
        wf.quotation_created = ans
        wf.workflow_stage = "QUOTATION_PREPARATION" if ans == "YES" else "QUOTATION_CHECK"
        wf.updated_by_id = actor_id
        wf.updated_at = datetime.utcnow()
        return wf

    @classmethod
    def save_quotation_details(
        cls,
        org_id: int,
        lead: Lead,
        quotation_id: Optional[int],
        external_ref: str,
        external_amount: Optional[float],
        files: List[Any],
        actor_id: Optional[int],
        quotation_notes: Optional[str] = None,
    ) -> LeadWorkflow:
        wf = cls.get_or_create_workflow(org_id, lead.id, actor_id=actor_id)
        wf.size_verified = True
        wf.quotation_created = "YES"
        if quotation_id:
            q_obj = Quotation.query.filter_by(
                id=quotation_id, organization_id=org_id, is_deleted=False
            ).first()
            if q_obj:
                wf.quotation_id = q_obj.id
                if q_obj.status in (QuotationStatus.SENT, QuotationStatus.ACCEPTED):
                    wf.quotation_status = "SENT_TO_CUSTOMER"
                    wf.quotation_sent_at = wf.quotation_sent_at or datetime.utcnow()
                    wf.workflow_stage = "CUSTOMER_DECISION"
                else:
                    wf.quotation_status = "PREPARATION"
                    wf.workflow_stage = "QUOTATION_PREPARATION"
        if external_ref:
            wf.external_quotation_ref = external_ref.strip()
        if external_amount is not None:
            wf.external_quotation_amount = float(external_amount)
        if quotation_notes is not None:
            wf.quotation_notes = quotation_notes.strip() or None
        cls._save_uploaded_files(
            files, lead.id, org_id, actor_id, "QUOTATION_PDF", "[QUOTATION]"
        )
        if wf.quotation_status == "PENDING":
            wf.quotation_status = "PREPARATION"
            wf.workflow_stage = "QUOTATION_PREPARATION"
        wf.updated_by_id = actor_id
        wf.updated_at = datetime.utcnow()
        if actor_id:
            log_lead_event(
                lead.id,
                "quotation_linked",
                f"Quotation recorded/uploaded ({wf.external_quotation_ref or 'CRM Quotation'}).",
                "📄",
                actor_id,
                org_id,
            )
        return wf

    @classmethod
    def update_quotation_workflow_status(
        cls, org_id: int, lead: Lead, new_q_status: str, actor_id: Optional[int]
    ) -> LeadWorkflow:
        allowed = {"PREPARATION", "INTERNAL_CHECK", "SENT_TO_CUSTOMER"}
        target = (new_q_status or "").strip().upper()
        if target not in allowed:
            raise ValueError(f"Invalid quotation workflow status '{target}'.")

        wf = cls.get_or_create_workflow(org_id, lead.id, actor_id=actor_id)
        wf.quotation_created = "YES"
        wf.quotation_status = target

        if target == "PREPARATION":
            wf.workflow_stage = "QUOTATION_PREPARATION"
        elif target == "INTERNAL_CHECK":
            wf.workflow_stage = "INTERNAL_QUOTATION_CHECK"
        elif target == "SENT_TO_CUSTOMER":
            wf.quotation_sent_at = wf.quotation_sent_at or datetime.utcnow()
            wf.workflow_stage = "CUSTOMER_DECISION"
            # Sync linked CRM Quotation if currently Draft
            linked = cls.sync_linked_records(org_id, lead, wf)
            q_obj = wf.quotation or (linked["linked_quotes"][0] if linked["linked_quotes"] else None)
            if q_obj and q_obj.status == QuotationStatus.DRAFT:
                q_obj.status = QuotationStatus.SENT

        wf.updated_by_id = actor_id
        wf.updated_at = datetime.utcnow()
        if actor_id:
            log_lead_event(
                lead.id,
                "quotation_status_updated",
                f"Quotation status updated to {target.replace('_', ' ').title()}.",
                "📤" if target == "SENT_TO_CUSTOMER" else "📝",
                actor_id,
                org_id,
            )
        return wf

    @classmethod
    def record_customer_decision(
        cls,
        org_id: int,
        lead: Lead,
        decision: str,
        notes: str,
        hold_followup_str: str,
        actor_id: Optional[int],
    ) -> LeadWorkflow:
        dec = (decision or "").strip().upper()
        if dec not in ("WON", "HOLD", "LOST"):
            raise ValueError("Decision must be WON, HOLD, or LOST.")

        wf = cls.get_or_create_workflow(org_id, lead.id, actor_id=actor_id)
        wf.quotation_created = "YES"
        wf.quotation_status = "SENT_TO_CUSTOMER"
        wf.customer_decision = dec
        wf.decision_notes = (notes or "").strip() or wf.decision_notes
        wf.decision_at = datetime.utcnow()

        if dec == "WON":
            wf.workflow_stage = "CONVERTED_TO_CUSTOMER" if (lead.converted_customer or lead.status == LeadStatus.CONVERTED_TO_CUSTOMER) else "WON_PRE_ORDER"
            if lead.status not in (LeadStatus.CONVERTED_TO_CUSTOMER,):
                lead.status = LeadStatus.PROSPECT
            # Accept linked quote if Sent
            linked = cls.sync_linked_records(org_id, lead, wf)
            q_obj = wf.quotation or (linked["linked_quotes"][0] if linked["linked_quotes"] else None)
            if q_obj and q_obj.status == QuotationStatus.SENT:
                q_obj.status = QuotationStatus.ACCEPTED
        elif dec == "HOLD":
            wf.workflow_stage = "HOLD_FOLLOW_UP"
            lead.status = LeadStatus.INACTIVE
            fu_dt = datetime.utcnow()
            if hold_followup_str:
                for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                    try:
                        fu_dt = datetime.strptime(hold_followup_str.strip(), fmt)
                        break
                    except ValueError:
                        continue
            wf.hold_followup_date = fu_dt
            if actor_id:
                fu = LeadFollowUp(
                    lead_id=lead.id,
                    method=FollowUpMethod.CALL,
                    outcome=FollowUpOutcome.CALLBACK,
                    notes=f"Lead on Hold — Follow up later. {wf.decision_notes or ''}".strip(),
                    follow_up_date=fu_dt,
                    is_done=False,
                    created_by=actor_id,
                    organization_id=org_id,
                )
                db.session.add(fu)
        elif dec == "LOST":
            wf.workflow_stage = "LOST_CLOSED"
            lead.status = LeadStatus.CLOSED

        wf.updated_by_id = actor_id
        wf.updated_at = datetime.utcnow()
        if actor_id:
            log_lead_event(
                lead.id,
                f"lead_decision_{dec.lower()}",
                f"Customer decision marked {dec}. {wf.decision_notes or ''}".strip(),
                "🏆" if dec == "WON" else ("⏸" if dec == "HOLD" else "✖"),
                actor_id,
                org_id,
            )
        return wf

    @classmethod
    def convert_to_customer_from_workflow(
        cls, org_id: int, lead: Lead, actor_id: Optional[int]
    ) -> Customer:
        """Convert Won Lead to Customer (idempotent) and update Lead's final status to Converted to Customer."""
        existing = Customer.query.filter_by(
            lead_id=lead.id, organization_id=org_id, is_deleted=False
        ).first()
        if not existing:
            match_filters = []
            if lead.email:
                match_filters.append(Customer.email == lead.email)
            if lead.phone_number:
                match_filters.append(Customer.phone_number == lead.phone_number)
            if match_filters:
                existing = (
                    Customer.query.filter(
                        Customer.organization_id == org_id,
                        Customer.is_deleted.isnot(True),
                        db.or_(*match_filters),
                    )
                    .first()
                )
                if existing and not existing.lead_id:
                    existing.lead_id = lead.id

        if existing:
            cust = existing
        else:
            cust = Customer(
                lead_id=lead.id,
                name=lead.name,
                email=lead.email or f"lead{lead.id}@noemail.local",
                phone_number=lead.phone_number or "0000000000",
                address=lead.address,
                city=lead.city,
                company=lead.company,
                source=lead.source,
                status=CustomerStatus.NEW,
                notes=lead.notes,
                assigned_to=lead.assigned_to,
                created_by=actor_id or lead.created_by,
                organization_id=org_id,
                gst_number=lead.gst_number,
                trade_name=lead.trade_name,
                state=lead.state,
                pincode=lead.pincode,
                business_type=lead.business_type,
                gst_status=lead.gst_status,
            )
            db.session.add(cust)
            db.session.flush()

        lead.status = LeadStatus.CONVERTED_TO_CUSTOMER
        wf = cls.get_or_create_workflow(org_id, lead.id, actor_id=actor_id)
        wf.customer_decision = "WON"
        wf.workflow_stage = "CONVERTED_TO_CUSTOMER"
        wf.updated_by_id = actor_id
        wf.updated_at = datetime.utcnow()

        if actor_id:
            log_activity(
                "customer_added",
                "customer",
                cust.name,
                org_id,
                actor_id,
                cust.id,
                description=f"Converted Lead to Customer: {cust.name}",
            )
            log_lead_event(
                lead.id,
                "lead_converted",
                f"Lead converted to Customer ({cust.name}).",
                "🏆",
                actor_id,
                org_id,
            )
        return cust
