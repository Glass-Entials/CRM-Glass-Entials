"""
services/oms/closure_service.py
Service managing the 8-point Order Closure Checklist, live CRM auto-evaluation,
checklist persistence, and gated Master Order closure transitions.
"""
from datetime import datetime
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import or_
from sqlalchemy.exc import OperationalError, ProgrammingError

from model import (
    db,
    OrderMaster,
    OrderClosureChecklist,
    OrderDocumentType,
    OrderFittingStatus,
    OrderCustomerPaymentStatus,
    OrderVendorPaymentStatus,
    OrderDeliveryStatus,
    MasterOrderStatus,
    Task,
    TaskStatus,
)
from . import OMSValidationError, OMSTenantIsolationError
from .order_master_service import OrderMasterService
from .status_engine import OMSStatusEngine
from .feedback_compliance_service import FeedbackComplianceService


class OrderClosureService:
    """Evaluates live closure readiness, persists the 8-point checklist, and gates Order Closure."""

    CHECKLIST_DEFS: List[Dict[str, str]] = [
        {
            "key": "all_items_delivered",
            "title": "All order items delivered",
            "subtitle": "Delivery quantities reconciled",
        },
        {
            "key": "delivery_proof_recorded",
            "title": "Delivery proof recorded",
            "subtitle": "Receiver and photos / POD saved",
        },
        {
            "key": "unloading_complete",
            "title": "Unloading complete or not applicable",
            "subtitle": "Unloading status verified",
        },
        {
            "key": "fitting_complete",
            "title": "Fitting complete or not applicable",
            "subtitle": "Fitting status verified",
        },
        {
            "key": "payment_satisfied",
            "title": "Payment condition satisfied or authorized",
            "subtitle": "Accounts verified balance / exception",
        },
        {
            "key": "complaints_resolved",
            "title": "Complaints resolved or not applicable",
            "subtitle": "No unresolved service issue",
        },
        {
            "key": "feedback_recorded",
            "title": "Feedback recorded or exception approved",
            "subtitle": "Feedback process completed",
        },
        {
            "key": "tasks_docs_complete",
            "title": "Pending tasks reviewed and documents attached",
            "subtitle": "Order file complete",
        },
    ]

    CHECKLIST_KEYS: Tuple[str, ...] = tuple(item["key"] for item in CHECKLIST_DEFS)

    @classmethod
    def _coerce_bool(cls, val: Any) -> bool:
        if isinstance(val, bool):
            return val
        if isinstance(val, (int, float)):
            return bool(val)
        if isinstance(val, str):
            return val.strip().lower() in ("1", "true", "yes", "on", "checked")
        return False

    @classmethod
    def _count_open_crm_tasks(cls, order: OrderMaster) -> int:
        if not (order.project_id or order.lead_id):
            return 0
        try:
            q = Task.query.filter(
                Task.organization_id == order.organization_id,
                Task.is_deleted.isnot(True),
                Task.status != TaskStatus.COMPLETED,
            )
            if order.project_id and order.lead_id:
                q = q.filter(or_(Task.project_id == order.project_id, Task.lead_id == order.lead_id))
            elif order.project_id:
                q = q.filter(Task.project_id == order.project_id)
            else:
                q = q.filter(Task.lead_id == order.lead_id)
            return int(q.count())
        except (OperationalError, ProgrammingError):
            return 0

    @classmethod
    def evaluate_live_checks(
        cls,
        order: OrderMaster,
        feedback_entries: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """Derive live CRM verification status and concise evidence per closure check."""
        items = [it for it in (order.items or []) if not getattr(it, "is_deleted", False)]
        consignments = [c for c in (order.consignments or []) if not getattr(c, "is_deleted", False)]
        deliveries = [d for d in (order.deliveries or []) if not getattr(d, "is_deleted", False)]
        fittings = [f for f in (order.fitting_visits or []) if not getattr(f, "is_deleted", False)]
        docs = [d for d in (order.documents or []) if not getattr(d, "is_deleted", False)]
        bills = [b for b in (order.vendor_bills or []) if not getattr(b, "is_deleted", False)]

        if feedback_entries is None:
            feedback_entries = FeedbackComplianceService.list_entries(order.organization_id, order_id=order.id)

        # 1. All order items delivered
        total_items = len(items)
        delivered_items = sum(
            1 for it in items
            if (it.delivered_quantity or Decimal("0")) >= (it.quantity or Decimal("0"))
            and (it.quantity or Decimal("0")) > Decimal("0")
        )
        all_deliv_ok = (
            (total_items > 0 and delivered_items == total_items)
            or order.delivery_status == OrderDeliveryStatus.DELIVERED.value
        )
        deliv_evidence = (
            f"{delivered_items}/{total_items} items delivered"
            if total_items > 0
            else f"Delivery status: {(order.delivery_status or 'SCHEDULED').replace('_', ' ').title()}"
        )

        # 2. Delivery proof recorded
        pod_signed_cnt = sum(1 for c in consignments if getattr(c, "pod_signed", False))
        delivered_challans_with_proof = sum(
            1 for d in deliveries
            if d.status == OrderDeliveryStatus.DELIVERED.value
            and (bool(d.recipient_name) or bool(d.proof_of_delivery_document_id))
        )
        proof_docs = [
            d for d in docs
            if d.document_type in (
                OrderDocumentType.DELIVERY_CHALLAN.value,
                OrderDocumentType.SITE_PHOTO.value,
            )
        ]
        proof_ok = bool(pod_signed_cnt > 0 or delivered_challans_with_proof > 0 or proof_docs)
        if pod_signed_cnt > 0:
            proof_evidence = f"{pod_signed_cnt}/{max(1, len(consignments))} POD signed"
        elif delivered_challans_with_proof > 0 or proof_docs:
            proof_evidence = f"{delivered_challans_with_proof} POD receipt(s) · {len(proof_docs)} proof doc(s)"
        else:
            proof_evidence = "No POD / site delivery proof recorded"

        # 3. Unloading complete or not applicable
        is_post_delivery = order.status in (
            MasterOrderStatus.DELIVERED.value,
            MasterOrderStatus.IN_FITTING.value,
            MasterOrderStatus.COMPLETED.value,
            MasterOrderStatus.CLOSED.value,
        )
        unloading_docs = [
            d for d in docs
            if d.document_type in (OrderDocumentType.SITE_PHOTO.value, OrderDocumentType.FITTING_REPORT.value)
        ]
        unloading_ok = bool(
            order.fitting_status in (OrderFittingStatus.COMPLETED.value, OrderFittingStatus.IN_PROGRESS.value)
            or (all_deliv_ok and (bool(unloading_docs) or order.status in (MasterOrderStatus.COMPLETED.value, MasterOrderStatus.CLOSED.value)))
        )
        unloading_evidence = (
            "Site unloading verified" if unloading_ok else ("Pending site verification" if is_post_delivery else "Awaiting delivery")
        )

        # 4. Fitting complete or not applicable
        fit_signed_cnt = sum(1 for f in fittings if getattr(f, "client_signoff", False))
        if order.fitting_status == OrderFittingStatus.NOT_REQUIRED.value:
            fitting_ok = bool(all_deliv_ok or is_post_delivery)
            fitting_evidence = "Fitting not required (supply-only)"
        elif order.fitting_status == OrderFittingStatus.COMPLETED.value:
            fitting_ok = True
            fitting_evidence = f"{fit_signed_cnt}/{max(1, len(fittings))} visit(s) completed"
        else:
            fitting_ok = False
            fitting_evidence = (
                f"{fit_signed_cnt}/{len(fittings)} visit(s) signed off"
                if fittings
                else f"Fitting: {(order.fitting_status or 'PENDING').replace('_', ' ').title()}"
            )

        # 5. Payment condition satisfied or authorized
        net_total = Decimal(order.net_order_amount or Decimal("0.00"))
        cust_paid = Decimal(order.total_customer_paid or Decimal("0.00"))
        cust_ok = order.customer_payment_status in (
            OrderCustomerPaymentStatus.PAID.value,
            OrderCustomerPaymentStatus.OVERPAID.value,
        ) or (net_total <= Decimal("0.00") and cust_paid >= Decimal("0.00"))
        vend_ok = (not bills) or order.vendor_payment_status == OrderVendorPaymentStatus.PAID.value
        pay_ok = bool(cust_ok and vend_ok and net_total > Decimal("0.00"))
        pay_evidence = (
            f"Customer: {(order.customer_payment_status or 'UNPAID').replace('_', ' ').title()}"
            f" · Vendor: {(order.vendor_payment_status or 'UNPAID').replace('_', ' ').title()}"
        )

        # 6. Complaints resolved or not applicable
        complaints = [e for e in feedback_entries if e.get("entry_type") == "COMPLAINT"]
        open_complaints = [
            e for e in complaints
            if e.get("compliance_status") in ("OPEN", "IN_REVIEW")
        ]
        open_compliance_issues = [
            e for e in feedback_entries
            if e.get("entry_type") == "COMPLIANCE_CHECK"
            and e.get("compliance_status") in ("OPEN", "IN_REVIEW")
            and e.get("severity") in ("HIGH", "CRITICAL")
        ]
        has_open_issue = bool(open_complaints or open_compliance_issues)
        complaints_ok = (not has_open_issue) and (bool(complaints) or is_post_delivery)
        if has_open_issue:
            complaints_evidence = f"{len(open_complaints)} open complaint(s) · {len(open_compliance_issues)} critical issue(s)"
        elif complaints:
            complaints_evidence = f"All {len(complaints)} complaint(s) resolved"
        else:
            complaints_evidence = "0 open complaints" if is_post_delivery else "No complaints logged yet"

        # 7. Feedback recorded or exception approved
        fb_only = [e for e in feedback_entries if e.get("entry_type") == "CUSTOMER_FEEDBACK"]
        fb_waived = [
            e for e in feedback_entries
            if e.get("category") == "SERVICE" and e.get("compliance_status") in ("VERIFIED", "WAIVED")
        ]
        fb_ok = bool(fb_only or fb_waived)
        fb_evidence = (
            f"{len(fb_only)} customer feedback entry(s)"
            if fb_only
            else ("Feedback exception approved" if fb_waived else "Feedback not recorded yet")
        )

        # 8. Pending tasks reviewed and documents attached
        open_tasks_cnt = cls._count_open_crm_tasks(order)
        tasks_docs_ok = bool(open_tasks_cnt == 0 and len(docs) > 0)
        tasks_docs_evidence = f"{open_tasks_cnt} pending task(s) · {len(docs)} document(s)"

        return {
            "all_items_delivered": {"met": all_deliv_ok, "evidence": deliv_evidence},
            "delivery_proof_recorded": {"met": proof_ok, "evidence": proof_evidence},
            "unloading_complete": {"met": unloading_ok, "evidence": unloading_evidence},
            "fitting_complete": {"met": fitting_ok, "evidence": fitting_evidence},
            "payment_satisfied": {"met": pay_ok, "evidence": pay_evidence},
            "complaints_resolved": {"met": complaints_ok, "evidence": complaints_evidence},
            "feedback_recorded": {"met": fb_ok, "evidence": fb_evidence},
            "tasks_docs_complete": {"met": tasks_docs_ok, "evidence": tasks_docs_evidence},
        }

    @classmethod
    def _load_saved_row(cls, org_id: int, order_id: int) -> Optional[OrderClosureChecklist]:
        try:
            return OrderClosureChecklist.query.filter_by(
                organization_id=org_id, order_id=order_id
            ).first()
        except (OperationalError, ProgrammingError):
            return None

    @classmethod
    def get_closure_payload(
        cls,
        org_id: int,
        order_id: int,
        order: Optional[OrderMaster] = None,
        feedback_entries: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Build complete Closure Checklist state for an order (persisted values + live CRM checks)."""
        ord_obj = order or OrderMaster.query.filter_by(
            id=order_id, organization_id=org_id, is_deleted=False
        ).first()
        if not ord_obj:
            raise OMSTenantIsolationError(f"Order #{order_id} not found in organization #{org_id}.")

        saved = cls._load_saved_row(org_id, order_id)
        live_map = cls.evaluate_live_checks(ord_obj, feedback_entries=feedback_entries)
        is_closed = ord_obj.status == MasterOrderStatus.CLOSED.value
        is_cancelled = ord_obj.status == MasterOrderStatus.CANCELLED.value

        items_out: List[Dict[str, Any]] = []
        checked_count = 0
        auto_met_count = 0

        for item_def in cls.CHECKLIST_DEFS:
            k = item_def["key"]
            live_info = live_map.get(k, {"met": False, "evidence": ""})
            auto_met = bool(live_info["met"])
            if auto_met:
                auto_met_count += 1

            if saved is not None:
                checked = bool(getattr(saved, k, False))
            elif is_closed:
                checked = True
            else:
                checked = auto_met

            if checked:
                checked_count += 1

            items_out.append({
                "key": k,
                "title": item_def["title"],
                "subtitle": item_def["subtitle"],
                "checked": checked,
                "auto_met": auto_met,
                "evidence": live_info["evidence"],
            })

        total_count = len(cls.CHECKLIST_DEFS)
        all_checked = checked_count == total_count
        can_transition_to_closed = ord_obj.status in (
            MasterOrderStatus.DELIVERED.value,
            MasterOrderStatus.IN_FITTING.value,
            MasterOrderStatus.COMPLETED.value,
        )

        if is_closed:
            readiness_state = "CLOSED"
            readiness_label = "Closed"
        elif is_cancelled:
            readiness_state = "CANCELLED"
            readiness_label = "Cancelled"
        elif all_checked:
            readiness_state = "READY"
            readiness_label = "Ready"
        else:
            readiness_state = "NOT_READY"
            readiness_label = "Not Ready"

        return {
            "order_id": ord_obj.id,
            "order_status": ord_obj.status,
            "is_closed": is_closed,
            "is_cancelled": is_cancelled,
            "can_transition_to_closed": can_transition_to_closed,
            "has_saved_checklist": saved is not None,
            "readiness_state": readiness_state,
            "readiness_label": readiness_label,
            "checked_count": checked_count,
            "total_count": total_count,
            "auto_met_count": auto_met_count,
            "all_checked": all_checked,
            "closure_remarks": saved.closure_remarks if saved else "",
            "updated_by": (saved.updated_by.name if (saved and saved.updated_by) else None),
            "updated_at": (saved.updated_at.strftime("%d %b %Y, %I:%M %p") if (saved and saved.updated_at) else None),
            "closed_by": (saved.closed_by.name if (saved and saved.closed_by) else None),
            "closed_at": (
                saved.closed_at.strftime("%d %b %Y, %I:%M %p")
                if (saved and saved.closed_at)
                else (ord_obj.completed_at.strftime("%d %b %Y, %I:%M %p") if (is_closed and ord_obj.completed_at) else None)
            ),
            "items": items_out,
        }

    @classmethod
    def _upsert_checklist_row(
        cls,
        org_id: int,
        order_id: int,
        checks_data: Optional[Dict[str, Any]],
        closure_remarks: Optional[str],
        actor_id: Optional[int],
    ) -> OrderClosureChecklist:
        row = OrderClosureChecklist.query.filter_by(
            organization_id=org_id, order_id=order_id
        ).first()
        if row is None:
            row = OrderClosureChecklist(
                organization_id=org_id,
                order_id=order_id,
            )
            db.session.add(row)

        if checks_data is not None:
            for k in cls.CHECKLIST_KEYS:
                if k in checks_data:
                    setattr(row, k, cls._coerce_bool(checks_data.get(k)))

        if closure_remarks is not None:
            cleaned = closure_remarks.strip()
            row.closure_remarks = cleaned or None

        if actor_id:
            row.updated_by_id = actor_id
        row.updated_at = datetime.utcnow()
        return row

    @classmethod
    def save_checklist(
        cls,
        org_id: int,
        order_id: int,
        checks_data: Dict[str, Any],
        closure_remarks: Optional[str] = None,
        actor_id: Optional[int] = None,
    ) -> OrderClosureChecklist:
        """Persist checklist selections for an order."""
        order = OrderMasterService.lock_order(org_id, order_id)
        if order.status in (MasterOrderStatus.CLOSED.value, MasterOrderStatus.CANCELLED.value):
            raise OMSValidationError(f"Order is already {order.status}; checklist is locked.")

        row = cls._upsert_checklist_row(
            org_id=org_id,
            order_id=order_id,
            checks_data=checks_data,
            closure_remarks=closure_remarks,
            actor_id=actor_id or order.created_by_id,
        )
        db.session.flush()
        return row

    @classmethod
    def sync_from_crm(
        cls,
        org_id: int,
        order_id: int,
        actor_id: Optional[int] = None,
    ) -> OrderClosureChecklist:
        """Evaluate live CRM state and save matching checklist values."""
        order = OrderMasterService.lock_order(org_id, order_id)
        if order.status in (MasterOrderStatus.CLOSED.value, MasterOrderStatus.CANCELLED.value):
            raise OMSValidationError(f"Order is already {order.status}; checklist is locked.")

        live_map = cls.evaluate_live_checks(order)
        checks_data = {k: bool(live_map[k]["met"]) for k in cls.CHECKLIST_KEYS}
        row = cls._upsert_checklist_row(
            org_id=org_id,
            order_id=order_id,
            checks_data=checks_data,
            closure_remarks=None,
            actor_id=actor_id or order.created_by_id,
        )
        db.session.flush()
        return row

    @classmethod
    def close_order_with_checklist(
        cls,
        org_id: int,
        order_id: int,
        checks_data: Optional[Dict[str, Any]] = None,
        closure_remarks: Optional[str] = None,
        actor_id: Optional[int] = None,
    ) -> OrderMaster:
        """
        Validate all 8 closure checks are verified and transition Master Order to CLOSED.
        """
        order = OrderMasterService.lock_order(org_id, order_id)
        effective_actor = actor_id or order.created_by_id

        if order.status == MasterOrderStatus.CANCELLED.value:
            raise OMSValidationError("Cancelled orders cannot be closed through the Order Closure Checklist.")

        if order.status == MasterOrderStatus.CLOSED.value:
            raise OMSValidationError(f"Order {order.master_order_number} is already CLOSED.")

        row = cls._upsert_checklist_row(
            org_id=org_id,
            order_id=order_id,
            checks_data=checks_data,
            closure_remarks=closure_remarks,
            actor_id=effective_actor,
        )
        db.session.flush()

        missing_titles = [
            item["title"]
            for item in cls.CHECKLIST_DEFS
            if not bool(getattr(row, item["key"], False))
        ]
        if missing_titles:
            raise OMSValidationError(
                "The order cannot be closed while required delivery, service, payment or complaint checks are incomplete: "
                + "; ".join(missing_titles[:3])
                + ("..." if len(missing_titles) > 3 else "")
            )

        # Synchronize lifecycle from delivered/fitted child state before transitioning to CLOSED
        OMSStatusEngine.synchronize_order_master_status(order, actor_id=effective_actor)

        if order.status not in (
            MasterOrderStatus.DELIVERED.value,
            MasterOrderStatus.IN_FITTING.value,
            MasterOrderStatus.COMPLETED.value,
        ):
            raise OMSValidationError(
                f"Order is currently '{order.status.replace('_', ' ')}'. "
                "Record item delivery (or complete active fulfillment stages) before closing via checklist, "
                "or use Exceptional Closure from the Order Cockpit."
            )

        remark_text = (closure_remarks or row.closure_remarks or "").strip()
        audit_remark = (
            f"Order Closure Checklist (8/8 checks verified) completed. {remark_text}".strip()
            if remark_text
            else "Order Closure Checklist (8/8 checks verified) completed."
        )

        order = OMSStatusEngine.transition_master_status(
            org_id=org_id,
            order_id=order_id,
            to_status=MasterOrderStatus.CLOSED.value,
            remarks=audit_remark,
            actor_id=effective_actor,
        )

        now = datetime.utcnow()
        row.closed_by_id = effective_actor
        row.closed_at = now
        row.updated_by_id = effective_actor
        row.updated_at = now
        db.session.flush()

        try:
            from utils.activity_service import ActivityService
            ActivityService.log(
                action="order_closed_checklist",
                entity_type="order",
                entity_id=order.id,
                entity_name=order.master_order_number,
                description=audit_remark,
            )
        except Exception:
            pass

        return order
