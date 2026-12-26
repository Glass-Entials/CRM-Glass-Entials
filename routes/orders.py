"""
routes/orders.py
Unified Order Cockpit & Lifecycle Management Blueprint.
Provides full dashboard, detail cockpit, multi-vendor allocation,
procurement, deliveries, site fitting visits, and financial reconciliation endpoints.
"""
from decimal import Decimal
from datetime import datetime, date
from typing import Optional
import io
import re
from flask import (
    Blueprint,
    render_template,
    request,
    flash,
    redirect,
    url_for,
    jsonify,
    current_app,
    send_file,
)
from flask_login import login_required, current_user
from sqlalchemy import or_, desc, func
from utils.india_cities import canonicalize_city_name
from model import (
    db,
    OrderMaster,
    OrderItem,
    Customer,
    Lead,
    Vendor,
    VendorCategory,
    VendorBusinessType,
    VendorPaymentTerms,
    LeadSource,
    LeadStatus,
    CustomerStatus,
    Product,
    Quotation,
    LeadWorkflow,
    Project,
    Task,
    TaskStatus,
    Employee,
    Payment,
    PaymentStatus,
    PaymentMode,
    Invoice,
    OrderDelivery,
    OrderConsignment,
    OrderConsignmentStatus,
    OrderDriverAssignmentHistory,
    DriverMaster,
    OrderFittingVisit,
    OrderStatusHistory,
    OrderVendorProcurement,
    OrderItemVendorAllocation,
    OrderPaymentAllocation,
    VendorBill,
    VendorPayment,
    OrderFeedbackCompliance,
    OrderClosureChecklist,
    OrderDocument,
    MasterOrderStatus,
    OrderProcurementStatus,
    OrderDeliveryStatus,
    OrderFittingStatus,
    OrderCustomerPaymentStatus,
    OrderVendorPaymentStatus,
    OrderPaymentAllocationType,
    OrderClosureType,
    OrderDocumentType,
    VendorDocument,
)
from services.oms import (
    OrderMasterService,
    ProcurementService,
    DeliveryService,
    FinancialReconciliationService,
    OMSDocumentService,
    OMSNotificationService,
    OMSReportingService,
    OMSExportService,
    DriverService,
    FeedbackComplianceService,
    OrderClosureService,
    OMSError,
    OMSValidationError,
    OMSTransitionError,
    OMSInvariantError,
    OMSTenantIsolationError,
)
from services.oms.order_master_service import detect_lead_customer
from utils.security import require_roles, safe_redirect_target
orders_bp = Blueprint("orders", __name__, url_prefix="/orders")


def _get_org_id() -> int:
    return current_user.organization_id



def _get_actor_id() -> Optional[int]:
    if hasattr(current_user, "employee") and current_user.employee:
        return current_user.employee.id
    return None



@orders_bp.route("/", methods=["GET"])
@login_required
def list_orders():
    """
    Premium Order Tracking Dashboard view.
    Information-rich order tracking with horizontal workflow indicators,
    multi-supplier allocations, QC tracking, financial summaries, and latest milestones.
    """
    org_id = _get_org_id()
    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 15, type=int)
    search_query = request.args.get("q", "").strip()
    status_filter = request.args.get("status")
    procurement_filter = request.args.get("procurement_status")
    delivery_filter = request.args.get("delivery_status")
    payment_filter = request.args.get("customer_payment_status")
    vendor_filter = request.args.get("vendor_id", type=int)
    pm_filter = request.args.get("pm_id", type=int)
    due_date_filter = request.args.get("due_date")
    sort_by = request.args.get("sort_by", "newest")
    scope = request.args.get("scope", "active")

    res = OrderMasterService.list_orders(
        org_id=org_id,
        page=page,
        per_page=per_page,
        search_query=search_query if search_query else None,
        status_filter=status_filter if status_filter else None,
        procurement_status_filter=procurement_filter if procurement_filter else None,
        delivery_status_filter=delivery_filter if delivery_filter else None,
        customer_payment_status_filter=payment_filter if payment_filter else None,
        vendor_id=vendor_filter,
        assigned_to_id=pm_filter,
        due_date_filter=due_date_filter,
        sort_by=sort_by,
        scope=scope,
    )

    # Aggregated metrics for cockpit header cards
    total_rev = float(
        db.session.query(func.coalesce(func.sum(OrderMaster.net_order_amount), Decimal("0.00")))
        .filter(OrderMaster.organization_id == org_id, OrderMaster.is_deleted == False)
        .scalar()
    )
    total_paid = float(
        db.session.query(func.coalesce(func.sum(OrderMaster.total_customer_paid), Decimal("0.00")))
        .filter(OrderMaster.organization_id == org_id, OrderMaster.is_deleted == False)
        .scalar()
    )

    from services.oms.status_engine import ACTIVE_MASTER_STATUSES

    metrics = {
        "total_active_orders": OrderMaster.query.filter(
            OrderMaster.organization_id == org_id,
            OrderMaster.is_deleted == False,
            OrderMaster.status.in_(ACTIVE_MASTER_STATUSES),
        ).count(),
        "total_orders": OrderMaster.query.filter_by(organization_id=org_id, is_deleted=False).count(),
        "draft_orders": OrderMaster.query.filter_by(
            organization_id=org_id,
            status=MasterOrderStatus.DRAFT.value,
            is_deleted=False
        ).count(),
        "in_procurement": OrderMaster.query.filter(
            OrderMaster.organization_id == org_id,
            OrderMaster.is_deleted == False,
            OrderMaster.status.in_([MasterOrderStatus.IN_PROCUREMENT.value, MasterOrderStatus.PARTIALLY_RECEIVED.value])
        ).count(),
        "in_delivery": OrderMaster.query.filter(
            OrderMaster.organization_id == org_id,
            OrderMaster.is_deleted == False,
            OrderMaster.status.in_([MasterOrderStatus.IN_DELIVERY.value, MasterOrderStatus.PARTIALLY_DELIVERED.value])
        ).count(),
        "in_fitting": OrderMaster.query.filter_by(
            organization_id=org_id,
            status=MasterOrderStatus.IN_FITTING.value,
            is_deleted=False
        ).count(),
        "completed": OrderMaster.query.filter(
            OrderMaster.organization_id == org_id,
            OrderMaster.is_deleted == False,
            OrderMaster.status.in_([MasterOrderStatus.COMPLETED.value, MasterOrderStatus.CLOSED.value])
        ).count(),
        "total_revenue": total_rev,
        "total_collected": total_paid,
        "total_outstanding": max(0.0, total_rev - total_paid),
    }

    # Fetch lookup data for dashboard filters
    vendors = Vendor.query.filter_by(organization_id=org_id, is_deleted=False).order_by(Vendor.company_name.asc()).all()
    project_managers = (
        Employee.query.filter_by(organization_id=org_id)
        .filter(Employee.is_deleted.isnot(True))
        .order_by(Employee.name.asc())
        .all()
    )

    from services.oms.order_master_service import VALID_MASTER_TRANSITIONS
    LIFECYCLE_ORDER = [
        "CONFIRMED",
        "IN_PROCUREMENT",
        "PARTIALLY_RECEIVED",
        "RECEIVED",
        "IN_DELIVERY",
        "PARTIALLY_DELIVERED",
        "DELIVERED",
        "IN_FITTING",
        "COMPLETED",
        "CLOSED",
        "ON_HOLD",
        "CANCELLED",
        "DRAFT",
    ]
    status_labels_map = {
        "DRAFT": "Draft (Pending Confirmation)",
        "CONFIRMED": "Confirmed (Ready for Procurement)",
        "IN_PROCUREMENT": "In Procurement / PO Issued",
        "PARTIALLY_RECEIVED": "Partially Received from Vendor",
        "RECEIVED": "Fabrication Complete / QC Passed",
        "IN_DELIVERY": "In Delivery / Out for Transit",
        "PARTIALLY_DELIVERED": "Partially Delivered to Site",
        "DELIVERED": "Delivered / POD Signed",
        "IN_FITTING": "Site Installation / Fitting Active",
        "COMPLETED": "Completed & Handed Over",
        "CLOSED": "Closed & Reconciled",
        "ON_HOLD": "Put On Hold",
        "CANCELLED": "Cancel Order",
    }
    valid_transitions_by_status = {}
    for st_val, allowed in VALID_MASTER_TRANSITIONS.items():
        ordered = [s for s in LIFECYCLE_ORDER if s in allowed]
        for s in allowed:
            if s not in ordered:
                ordered.append(s)
        valid_transitions_by_status[st_val] = ordered

    if request.is_json or request.headers.get("Accept") == "application/json":
        serialized_orders = [
            {
                "id": o.id,
                "master_order_number": o.master_order_number,
                "customer_name": o.customer.name if o.customer else None,
                "lead_id": o.lead_id,
                "lead_ref": getattr(o, "tracking_card", {}).get("lead_ref"),
                "status": o.status,
                "procurement_status": o.procurement_status,
                "delivery_status": o.delivery_status,
                "fitting_status": o.fitting_status,
                "customer_payment_status": o.customer_payment_status,
                "net_order_amount": float(o.net_order_amount),
                "total_customer_paid": float(o.total_customer_paid),
                "order_date": o.order_date.strftime("%Y-%m-%d") if o.order_date else None,
                "tracking_card": getattr(o, "tracking_card", {}),
            }
            for o in res.items
        ]
        return jsonify({
            "success": True,
            "metrics": metrics,
            "orders": serialized_orders,
            "pagination": {
                "page": res.page,
                "per_page": res.per_page,
                "total": res.total,
                "pages": res.pages,
            }
        })

    return render_template(
        "orders/list.html",
        orders=res["items"],
        pagination=res,
        metrics=metrics,
        search_query=search_query,
        status_filter=status_filter,
        procurement_filter=procurement_filter,
        delivery_filter=delivery_filter,
        payment_filter=payment_filter,
        vendor_filter=vendor_filter,
        pm_filter=pm_filter,
        due_date_filter=due_date_filter,
        sort_by=sort_by,
        scope=scope,
        vendors=vendors,
        project_managers=project_managers,
        master_statuses=[s.value for s in MasterOrderStatus],
        valid_transitions_by_status=valid_transitions_by_status,
        status_labels_map=status_labels_map,
    )


def _compute_workplace_stages(cockpit: dict) -> list:
    """Compute 8-stage operational progress indicators from real OMS cockpit data."""
    order = cockpit.get("order", {})
    status = order.get("status") or MasterOrderStatus.DRAFT.value
    proc_status = order.get("procurement_status") or OrderProcurementStatus.DRAFT.value
    deliv_status = order.get("delivery_status") or OrderDeliveryStatus.SCHEDULED.value
    fit_status = order.get("fitting_status") or OrderFittingStatus.NOT_REQUIRED.value
    items = cockpit.get("items") or []
    procurements = cockpit.get("procurements") or []
    consignments = cockpit.get("consignments") or []

    post_confirm = {
        MasterOrderStatus.IN_PROCUREMENT.value,
        MasterOrderStatus.PARTIALLY_RECEIVED.value,
        MasterOrderStatus.RECEIVED.value,
        MasterOrderStatus.IN_DELIVERY.value,
        MasterOrderStatus.PARTIALLY_DELIVERED.value,
        MasterOrderStatus.DELIVERED.value,
        MasterOrderStatus.IN_FITTING.value,
        MasterOrderStatus.COMPLETED.value,
        MasterOrderStatus.CLOSED.value,
    }
    post_proc = {
        MasterOrderStatus.RECEIVED.value,
        MasterOrderStatus.IN_DELIVERY.value,
        MasterOrderStatus.PARTIALLY_DELIVERED.value,
        MasterOrderStatus.DELIVERED.value,
        MasterOrderStatus.IN_FITTING.value,
        MasterOrderStatus.COMPLETED.value,
        MasterOrderStatus.CLOSED.value,
    }
    post_deliv = {
        MasterOrderStatus.DELIVERED.value,
        MasterOrderStatus.IN_FITTING.value,
        MasterOrderStatus.COMPLETED.value,
        MasterOrderStatus.CLOSED.value,
    }

    s1_state = "warning" if status == MasterOrderStatus.CANCELLED.value else (
        "done" if status != MasterOrderStatus.DRAFT.value else "active"
    )
    has_alloc = any((it.get("allocated_quantity") or 0) > 0 or bool(it.get("allocations")) for it in items)
    s2_state = "done" if (has_alloc or bool(procurements) or status in post_confirm) else (
        "active" if status == MasterOrderStatus.CONFIRMED.value else "pending"
    )
    s3_state = "done" if (
        proc_status in (
            OrderProcurementStatus.PO_ISSUED.value,
            OrderProcurementStatus.ACKNOWLEDGED.value,
            OrderProcurementStatus.IN_TRANSIT.value,
            OrderProcurementStatus.PARTIALLY_RECEIVED.value,
            OrderProcurementStatus.RECEIVED.value,
        ) or bool(procurements) or status in post_proc
    ) else ("active" if s2_state == "done" else "pending")

    has_qc_issue = any(str(c.get("status") or "").upper() == "DAMAGED" for c in consignments)
    if has_qc_issue:
        s4_state = "warning"
    elif proc_status == OrderProcurementStatus.RECEIVED.value or status in post_proc:
        s4_state = "done"
    elif proc_status == OrderProcurementStatus.PARTIALLY_RECEIVED.value or bool(consignments):
        s4_state = "active"
    else:
        s4_state = "pending"

    s5_state = "done" if (
        deliv_status in (OrderDeliveryStatus.DELIVERED.value, OrderDeliveryStatus.PARTIALLY_DELIVERED.value)
        or status in {MasterOrderStatus.PARTIALLY_DELIVERED.value} | post_deliv
    ) else ("active" if (deliv_status == OrderDeliveryStatus.OUT_FOR_DELIVERY.value or status == MasterOrderStatus.IN_DELIVERY.value) else "pending")

    s6_state = "done" if (deliv_status == OrderDeliveryStatus.DELIVERED.value or status in post_deliv) else (
        "active" if (deliv_status == OrderDeliveryStatus.PARTIALLY_DELIVERED.value or status == MasterOrderStatus.PARTIALLY_DELIVERED.value) else "pending"
    )

    if fit_status == OrderFittingStatus.FAILED.value:
        s7_state = "warning"
    elif fit_status == OrderFittingStatus.COMPLETED.value or status in (MasterOrderStatus.COMPLETED.value, MasterOrderStatus.CLOSED.value) or (
        fit_status == OrderFittingStatus.NOT_REQUIRED.value and s6_state == "done"
    ):
        s7_state = "done"
    elif fit_status in (OrderFittingStatus.SCHEDULED.value, OrderFittingStatus.IN_PROGRESS.value, OrderFittingStatus.PARTIALLY_FITTED.value) or status == MasterOrderStatus.IN_FITTING.value:
        s7_state = "active"
    else:
        s7_state = "pending"

    if status in (MasterOrderStatus.COMPLETED.value, MasterOrderStatus.CLOSED.value):
        s8_state = "done"
    elif status in (MasterOrderStatus.CANCELLED.value, MasterOrderStatus.ON_HOLD.value):
        s8_state = "warning"
    elif s7_state == "done":
        s8_state = "active"
    else:
        s8_state = "pending"

    return [
        {"num": 1, "label": "Confirmed", "state": s1_state},
        {"num": 2, "label": "Allocated", "state": s2_state},
        {"num": 3, "label": "Vendor PO", "state": s3_state},
        {"num": 4, "label": "QC Cleared", "state": s4_state},
        {"num": 5, "label": "Dispatch", "state": s5_state},
        {"num": 6, "label": "Delivered", "state": s6_state},
        {"num": 7, "label": "Fitting (N/A)" if fit_status == OrderFittingStatus.NOT_REQUIRED.value else "Fitting", "state": s7_state},
        {"num": 8, "label": "Closure", "state": s8_state},
    ]


def _build_workplace_order_payload(org_id: int, order_id: int) -> dict:
    """Assemble selected order brief + section details for Order Workplace."""
    cockpit = OrderMasterService.get_order_cockpit_details(org_id, order_id)
    order_obj = OrderMaster.query.filter_by(id=order_id, organization_id=org_id, is_deleted=False).first()
    card = OrderMasterService.build_tracking_card_data(order_obj) if order_obj else {}

    # Normalize allocation supply dates for clean JSON serialization
    for it in cockpit.get("items", []):
        for alloc in it.get("allocations", []):
            sup_dt = alloc.get("expected_supply_date")
            if sup_dt is not None and not isinstance(sup_dt, str):
                alloc["expected_supply_date"] = sup_dt.strftime("%d %b %Y")

    cust_obj = order_obj.customer if order_obj else None
    lead_obj = order_obj.lead if order_obj else None
    city = (
        (cust_obj.city if cust_obj and getattr(cust_obj, "city", None) else None)
        or (lead_obj.city if lead_obj and getattr(lead_obj, "city", None) else None)
        or (order_obj.site_address if order_obj and order_obj.site_address else None)
        or "Site Location"
    )

    stages = _compute_workplace_stages(cockpit)
    order_dict = cockpit.get("order", {})
    status_val = order_dict.get("status") or MasterOrderStatus.DRAFT.value

    if status_val in (MasterOrderStatus.COMPLETED.value, MasterOrderStatus.CLOSED.value):
        progress_pct = 100
    else:
        done_cnt = sum(1 for s in stages if s["state"] == "done")
        active_cnt = sum(1 for s in stages if s["state"] == "active")
        progress_pct = min(99, round(((done_cnt + 0.5 * active_cnt) / 8.0) * 100))

    from services.oms.status_engine import STATUS_METADATA
    status_meta = STATUS_METADATA.get(status_val, {})
    progress_summary = status_meta.get("description") or f"Order is currently in {status_val.replace('_', ' ')} stage."

    # Linked CRM Tasks (from Project or Lead) + live OMS operational checkpoints
    open_tasks = []
    if order_obj and (order_obj.project_id or order_obj.lead_id):
        task_q = Task.query.filter_by(organization_id=org_id, is_deleted=False).filter(
            Task.status != TaskStatus.COMPLETED
        )
        if order_obj.project_id and order_obj.lead_id:
            task_q = task_q.filter(or_(Task.project_id == order_obj.project_id, Task.lead_id == order_obj.lead_id))
        elif order_obj.project_id:
            task_q = task_q.filter(Task.project_id == order_obj.project_id)
        else:
            task_q = task_q.filter(Task.lead_id == order_obj.lead_id)

        for t in task_q.order_by(Task.due_date.asc().nullslast(), Task.id.desc()).limit(6).all():
            t_status = t.status.value if hasattr(t.status, "value") else str(t.status or "Pending")
            open_tasks.append({
                "title": t.title,
                "owner": t.assignee.name if t.assignee else (card.get("assigned_pm") or "Unassigned"),
                "due": t.due_date.strftime("%d %b %Y") if t.due_date else "No due date",
                "status": t_status,
                "is_crm_task": True,
            })

    if not open_tasks and status_val not in (
        MasterOrderStatus.COMPLETED.value,
        MasterOrderStatus.CLOSED.value,
        MasterOrderStatus.CANCELLED.value,
    ):
        pm_name = card.get("assigned_pm") or "Operations"
        due_str = order_dict.get("expected_delivery_date") or "TBD"
        if order_dict.get("procurement_status") not in (OrderProcurementStatus.RECEIVED.value,):
            open_tasks.append({
                "title": "Complete vendor procurement & arrival QC",
                "owner": pm_name,
                "due": due_str,
                "status": (order_dict.get("procurement_status") or "PENDING").replace("_", " ").title(),
                "is_crm_task": False,
            })
        if order_dict.get("delivery_status") != OrderDeliveryStatus.DELIVERED.value:
            open_tasks.append({
                "title": "Confirm dispatch & customer delivery challan",
                "owner": pm_name,
                "due": due_str,
                "status": (order_dict.get("delivery_status") or "SCHEDULED").replace("_", " ").title(),
                "is_crm_task": False,
            })
        if order_dict.get("fitting_status") not in (
            OrderFittingStatus.NOT_REQUIRED.value,
            OrderFittingStatus.COMPLETED.value,
        ):
            open_tasks.append({
                "title": "Schedule & complete site unloading / fitting visit",
                "owner": pm_name,
                "due": order_dict.get("expected_fitting_date") or due_str,
                "status": (order_dict.get("fitting_status") or "PENDING").replace("_", " ").title(),
                "is_crm_task": False,
            })
        if (cockpit.get("financials", {}).get("customer_outstanding") or 0) > 0:
            open_tasks.append({
                "title": "Collect remaining customer payment balance",
                "owner": pm_name,
                "due": due_str,
                "status": "Pending",
                "is_crm_task": False,
            })

    try:
        tasks_url = url_for("tasks.tasks_list")
    except Exception:
        tasks_url = "/tasks"

    # Available org customer payments with remaining unallocated balance
    available_customer_payments = []
    org_payments = (
        Payment.query
        .filter_by(organization_id=org_id, is_deleted=False)
        .order_by(Payment.id.desc())
        .limit(60)
        .all()
    )
    if org_payments:
        pay_ids = [p.id for p in org_payments]
        alloc_sums = {
            pid: float(tot or 0)
            for pid, tot in (
                db.session.query(
                    OrderPaymentAllocation.payment_id,
                    func.coalesce(func.sum(OrderPaymentAllocation.allocated_amount), 0),
                )
                .filter(
                    OrderPaymentAllocation.organization_id == org_id,
                    OrderPaymentAllocation.payment_id.in_(pay_ids),
                )
                .group_by(OrderPaymentAllocation.payment_id)
                .all()
            )
        }
        for p in org_payments:
            tot_amt = float(p.amount or 0)
            used_amt = alloc_sums.get(p.id, 0.0)
            rem_amt = max(0.0, round(tot_amt - used_amt, 2))
            if rem_amt > 0.01:
                available_customer_payments.append({
                    "id": p.id,
                    "payment_number": p.payment_number,
                    "customer_name": p.customer_name,
                    "total_amount": tot_amt,
                    "remaining_amount": rem_amt,
                    "payment_mode": p.payment_mode.value if (p.payment_mode and hasattr(p.payment_mode, "value")) else (str(p.payment_mode) if p.payment_mode else "—"),
                    "status": p.status.value if (p.status and hasattr(p.status, "value")) else str(p.status or "Pending"),
                })

    # Unbilled PO items for quick Vendor Bill creation inside Workplace
    unbilled_pos = []
    if order_obj and order_obj.procurements:
        for po in order_obj.procurements:
            if getattr(po, "is_deleted", False):
                continue
            po_lines = []
            for pi in (po.items or []):
                if getattr(pi, "is_deleted", False):
                    continue
                cap = pi.accepted_quantity if (pi.accepted_quantity and pi.accepted_quantity > 0) else pi.quantity
                rem_qty = float(max(Decimal("0.000"), (cap or Decimal("0.000")) - (pi.billed_quantity or Decimal("0.000"))))
                if rem_qty > 0:
                    po_lines.append({
                        "id": pi.id,
                        "procurement_item_id": pi.id,
                        "description": (
                            pi.allocation.order_item.item_description
                            if (getattr(pi, "allocation", None) and getattr(pi.allocation, "order_item", None))
                            else f"PO Line #{pi.id}"
                        ),
                        "remaining_qty": rem_qty,
                        "unit_rate": float(pi.unit_rate or 0),
                    })
            if po_lines:
                unbilled_pos.append({
                    "id": po.id,
                    "po_number": po.po_number,
                    "vendor_name": po.vendor.company_name if po.vendor else "Vendor",
                    "lines": po_lines,
                })

    feedback_entries = FeedbackComplianceService.list_entries(org_id, order_id=order_id)
    compliance_summary = (
        FeedbackComplianceService.compute_order_compliance(order_obj, feedback_entries)
        if order_obj else {}
    )
    timeline_events, timeline_summary = (
        _build_order_timeline_events(order_obj, feedback_entries)
        if order_obj else ([], {})
    )
    closure_checklist = (
        OrderClosureService.get_closure_payload(
            org_id, order_id, order=order_obj, feedback_entries=feedback_entries
        )
        if order_obj else {}
    )

    cockpit["card"] = card
    cockpit["city"] = city
    cockpit["stages"] = stages
    cockpit["progress_pct"] = progress_pct
    cockpit["progress_summary"] = progress_summary
    cockpit["open_tasks"] = open_tasks[:6]
    cockpit["tasks_url"] = tasks_url
    cockpit["available_customer_payments"] = available_customer_payments
    cockpit["unbilled_pos"] = unbilled_pos
    cockpit["feedback_entries"] = feedback_entries
    cockpit["compliance_summary"] = compliance_summary
    cockpit["closure_checklist"] = closure_checklist
    cockpit["timeline_events"] = timeline_events
    cockpit["timeline_summary"] = timeline_summary
    cockpit["detail_url"] = url_for("orders.detail_order", order_id=order_id)
    cockpit["pdf_url"] = url_for("orders.export_order_pdf", order_id=order_id)
    cockpit["update_box_url"] = url_for("orders.update_order_box", order_id=order_id)
    return cockpit


def _ow_safe_order_urls(order_id: int):
    try:
        workplace_url = url_for("orders.order_workplace", order_id=order_id)
        cockpit_url = url_for("orders.detail_order", order_id=order_id)
    except Exception:
        workplace_url = f"/orders/workplace?order_id={order_id}"
        cockpit_url = f"/orders/{order_id}"
    return workplace_url, cockpit_url


def _build_orderwise_rows(org_id: int):
    """Return lightweight order rows with linked vendor & product summary counts."""
    orders = (
        OrderMaster.query
        .filter(OrderMaster.organization_id == org_id, OrderMaster.is_deleted.isnot(True))
        .order_by(OrderMaster.created_at.desc(), OrderMaster.id.desc())
        .all()
    )
    if not orders:
        return []

    order_ids = [o.id for o in orders]
    items = (
        OrderItem.query
        .filter(OrderItem.organization_id == org_id, OrderItem.is_deleted.isnot(True), OrderItem.order_id.in_(order_ids))
        .all()
    )
    allocs = (
        OrderItemVendorAllocation.query
        .filter(
            OrderItemVendorAllocation.organization_id == org_id,
            OrderItemVendorAllocation.is_deleted.isnot(True),
            OrderItemVendorAllocation.order_id.in_(order_ids),
        )
        .all()
    )
    pos = (
        OrderVendorProcurement.query
        .filter(
            OrderVendorProcurement.organization_id == org_id,
            OrderVendorProcurement.is_deleted.isnot(True),
            OrderVendorProcurement.order_id.in_(order_ids),
        )
        .all()
    )

    items_by_order = {}
    for it in items:
        items_by_order.setdefault(it.order_id, []).append(it)

    vendors_by_order = {}
    alloc_cost_by_order = {}
    for al in allocs:
        vendors_by_order.setdefault(al.order_id, {})
        if al.vendor and not al.vendor.is_deleted:
            vendors_by_order[al.order_id][al.vendor_id] = al.vendor.company_name
        alloc_cost_by_order[al.order_id] = alloc_cost_by_order.get(al.order_id, 0.0) + float(al.estimated_cost or 0)

    pos_by_order = {}
    po_total_by_order = {}
    for po in pos:
        pos_by_order.setdefault(po.order_id, []).append(po)
        po_total_by_order[po.order_id] = po_total_by_order.get(po.order_id, 0.0) + float(po.net_procurement_amount or 0)
        vendors_by_order.setdefault(po.order_id, {})
        if po.vendor and not po.vendor.is_deleted:
            vendors_by_order[po.order_id][po.vendor_id] = po.vendor.company_name

    rows = []
    for o in orders:
        v_map = vendors_by_order.get(o.id, {})
        v_names = sorted(v_map.values())
        o_items = items_by_order.get(o.id, [])
        o_pos = pos_by_order.get(o.id, [])
        po_val = po_total_by_order.get(o.id, 0.0) or alloc_cost_by_order.get(o.id, 0.0) or float(o.total_procurement_cost or 0)
        workplace_url, cockpit_url = _ow_safe_order_urls(o.id)
        rows.append({
            "id": o.id,
            "master_order_number": o.master_order_number,
            "order_title": o.order_title,
            "client_name": o.client_name,
            "status": o.status,
            "order_date": o.order_date.strftime("%d %b %Y") if o.order_date else "—",
            "expected_delivery": o.expected_delivery_date.strftime("%d %b %Y") if o.expected_delivery_date else "Not Scheduled",
            "net_order_amount": float(o.net_order_amount or 0),
            "vendor_count": len(v_map),
            "vendor_names": v_names,
            "item_count": len(o_items),
            "po_count": len(o_pos),
            "procurement_value": po_val,
            "workplace_url": workplace_url,
            "cockpit_url": cockpit_url,
        })
    return rows


def _build_order_vendor_breakdown(org_id: int, order_id: int):
    """Build detailed breakdown of all vendors and products for a given Master Order."""
    order = OrderMaster.query.filter(
        OrderMaster.id == order_id,
        OrderMaster.organization_id == org_id,
        OrderMaster.is_deleted.isnot(True),
    ).first()
    if not order:
        return None

    items = (
        OrderItem.query
        .filter(OrderItem.order_id == order_id, OrderItem.organization_id == org_id, OrderItem.is_deleted.isnot(True))
        .order_by(OrderItem.id.asc())
        .all()
    )
    allocs = (
        OrderItemVendorAllocation.query
        .filter(OrderItemVendorAllocation.order_id == order_id, OrderItemVendorAllocation.organization_id == org_id, OrderItemVendorAllocation.is_deleted.isnot(True))
        .order_by(OrderItemVendorAllocation.id.asc())
        .all()
    )
    pos = (
        OrderVendorProcurement.query
        .filter(OrderVendorProcurement.order_id == order_id, OrderVendorProcurement.organization_id == org_id, OrderVendorProcurement.is_deleted.isnot(True))
        .order_by(OrderVendorProcurement.id.desc())
        .all()
    )
    bills = (
        VendorBill.query
        .filter(VendorBill.order_id == order_id, VendorBill.organization_id == org_id, VendorBill.is_deleted.isnot(True))
        .all()
    )

    po_by_id = {po.id: po for po in pos}
    vendor_bucket = {}

    def _ensure_vendor(v_obj):
        if not v_obj or v_obj.is_deleted:
            return None
        if v_obj.id not in vendor_bucket:
            vendor_bucket[v_obj.id] = {
                "vendor_id": v_obj.id,
                "company_name": v_obj.company_name,
                "code": v_obj.code,
                "category": v_obj.category.name if v_obj.category else "—",
                "contact_person": v_obj.contact_person or "—",
                "phone": v_obj.phone or "—",
                "city": v_obj.city or "—",
                "status": v_obj.status_display,
                "detail_url": _safe_vendor_url(v_obj.id),
                "allocated_items_count": 0,
                "total_allocated_qty": 0.0,
                "estimated_cost": 0.0,
                "po_total_amount": 0.0,
                "billed_amount": 0.0,
                "paid_amount": 0.0,
                "pos": [],
                "_item_ids": set(),
            }
        return vendor_bucket[v_obj.id]

    allocs_by_item = {}
    for al in allocs:
        allocs_by_item.setdefault(al.order_item_id, []).append(al)
        vb = _ensure_vendor(al.vendor)
        if vb:
            vb["_item_ids"].add(al.order_item_id)
            vb["allocated_items_count"] = len(vb["_item_ids"])
            vb["total_allocated_qty"] += float(al.allocated_quantity or 0)
            vb["estimated_cost"] += float(al.estimated_cost or 0)

    for po in pos:
        vb = _ensure_vendor(po.vendor)
        if vb:
            vb["po_total_amount"] += float(po.net_procurement_amount or 0)
            vb["pos"].append({
                "id": po.id,
                "po_number": po.po_number,
                "status": po.status,
                "po_date": po.po_date.strftime("%d %b %Y") if po.po_date else "—",
                "net_amount": float(po.net_procurement_amount or 0),
            })

    for bill in bills:
        vb = _ensure_vendor(bill.vendor)
        if vb:
            vb["billed_amount"] += float(bill.total_amount or 0)
            vb["paid_amount"] += float(bill.paid_amount or 0)

    vendors_out = []
    for vb in vendor_bucket.values():
        vb.pop("_item_ids", None)
        vendors_out.append(vb)
    vendors_out.sort(key=lambda x: x["company_name"].lower())

    products_out = []
    for it in items:
        prod_name = it.product.name if it.product else it.item_description
        sku = it.product.sku if it.product and it.product.sku else ""
        unit = it.product.unit if it.product and it.product.unit else ""
        it_allocs = []
        for al in allocs_by_item.get(it.id, []):
            po_obj = po_by_id.get(al.procurement_id) if al.procurement_id else None
            it_allocs.append({
                "allocation_id": al.id,
                "vendor_id": al.vendor_id,
                "vendor_name": al.vendor.company_name if al.vendor else "Vendor",
                "vendor_code": al.vendor.code if al.vendor else "",
                "vendor_detail_url": _safe_vendor_url(al.vendor_id),
                "allocated_quantity": float(al.allocated_quantity or 0),
                "expected_rate": float(al.expected_rate or 0),
                "estimated_cost": float(al.estimated_cost or 0),
                "received_quantity": float(al.received_quantity or 0),
                "status": al.allocation_status,
                "po_number": po_obj.po_number if po_obj else "",
                "expected_supply_date": al.expected_supply_date.strftime("%d %b %Y") if al.expected_supply_date else "—",
            })
        products_out.append({
            "order_item_id": it.id,
            "product_name": prod_name,
            "item_description": it.item_description,
            "sku": sku,
            "unit": unit,
            "specifications": it.specifications or "—",
            "quantity": float(it.quantity or 0),
            "unit_price": float(it.unit_price or 0),
            "total_price": float(it.total_price or 0),
            "allocated_quantity": float(it.allocated_quantity or 0),
            "delivered_quantity": float(it.delivered_quantity or 0),
            "installed_quantity": float(it.installed_quantity or 0),
            "allocations": it_allocs,
        })

    workplace_url, cockpit_url = _ow_safe_order_urls(order.id)
    return {
        "order": {
            "id": order.id,
            "master_order_number": order.master_order_number,
            "order_title": order.order_title,
            "client_name": order.client_name,
            "status": order.status,
            "order_date": order.order_date.strftime("%d %b %Y") if order.order_date else "—",
            "expected_delivery": order.expected_delivery_date.strftime("%d %b %Y") if order.expected_delivery_date else "Not Scheduled",
            "net_order_amount": float(order.net_order_amount or 0),
            "total_procurement_cost": float(order.total_procurement_cost or 0),
            "workplace_url": workplace_url,
            "cockpit_url": cockpit_url,
        },
        "vendors": vendors_out,
        "products": products_out,
    }


def _build_vendor_metrics_map(org_id: int, vendor_ids: list):
    """Aggregate linked order counts, product counts, and cost per vendor."""
    metrics = {vid: {"orders_count": 0, "items_count": 0, "po_count": 0, "total_cost": 0.0} for vid in vendor_ids}
    if not vendor_ids:
        return metrics

    active_order_ids = {
        row[0] for row in db.session.query(OrderMaster.id).filter(
            OrderMaster.organization_id == org_id,
            OrderMaster.is_deleted.isnot(True),
        ).all()
    }
    if not active_order_ids:
        return metrics

    allocs = (
        OrderItemVendorAllocation.query
        .filter(
            OrderItemVendorAllocation.organization_id == org_id,
            OrderItemVendorAllocation.is_deleted.isnot(True),
            OrderItemVendorAllocation.vendor_id.in_(vendor_ids),
            OrderItemVendorAllocation.order_id.in_(active_order_ids),
        )
        .all()
    )
    pos = (
        OrderVendorProcurement.query
        .filter(
            OrderVendorProcurement.organization_id == org_id,
            OrderVendorProcurement.is_deleted.isnot(True),
            OrderVendorProcurement.vendor_id.in_(vendor_ids),
            OrderVendorProcurement.order_id.in_(active_order_ids),
        )
        .all()
    )

    ord_sets = {vid: set() for vid in vendor_ids}
    item_sets = {vid: set() for vid in vendor_ids}
    alloc_cost = {vid: 0.0 for vid in vendor_ids}
    po_cost = {vid: 0.0 for vid in vendor_ids}

    for al in allocs:
        ord_sets[al.vendor_id].add(al.order_id)
        item_sets[al.vendor_id].add(al.order_item_id)
        alloc_cost[al.vendor_id] += float(al.estimated_cost or 0)

    for po in pos:
        ord_sets[po.vendor_id].add(po.order_id)
        metrics[po.vendor_id]["po_count"] += 1
        po_cost[po.vendor_id] += float(po.net_procurement_amount or 0)

    for vid in vendor_ids:
        metrics[vid]["orders_count"] = len(ord_sets[vid])
        metrics[vid]["items_count"] = len(item_sets[vid])
        metrics[vid]["total_cost"] = po_cost[vid] if po_cost[vid] > 0 else alloc_cost[vid]

    return metrics


def _build_vendor_order_breakdown(org_id: int, vendor_id: int):
    """Build detailed breakdown of all orders and products supplied by a given Vendor."""
    vendor = Vendor.query.filter(
        Vendor.id == vendor_id,
        Vendor.organization_id == org_id,
        Vendor.is_deleted.isnot(True),
    ).first()
    if not vendor:
        return None

    allocs = (
        OrderItemVendorAllocation.query
        .join(OrderMaster, (OrderItemVendorAllocation.order_id == OrderMaster.id) & (OrderItemVendorAllocation.organization_id == OrderMaster.organization_id))
        .filter(
            OrderItemVendorAllocation.organization_id == org_id,
            OrderItemVendorAllocation.vendor_id == vendor_id,
            OrderItemVendorAllocation.is_deleted.isnot(True),
            OrderMaster.is_deleted.isnot(True),
        )
        .order_by(OrderMaster.created_at.desc(), OrderItemVendorAllocation.id.asc())
        .all()
    )
    pos = (
        OrderVendorProcurement.query
        .join(OrderMaster, (OrderVendorProcurement.order_id == OrderMaster.id) & (OrderVendorProcurement.organization_id == OrderMaster.organization_id))
        .filter(
            OrderVendorProcurement.organization_id == org_id,
            OrderVendorProcurement.vendor_id == vendor_id,
            OrderVendorProcurement.is_deleted.isnot(True),
            OrderMaster.is_deleted.isnot(True),
        )
        .order_by(OrderVendorProcurement.po_date.desc())
        .all()
    )
    bills = (
        VendorBill.query
        .join(OrderMaster, (VendorBill.order_id == OrderMaster.id) & (VendorBill.organization_id == OrderMaster.organization_id))
        .filter(
            VendorBill.organization_id == org_id,
            VendorBill.vendor_id == vendor_id,
            VendorBill.is_deleted.isnot(True),
            OrderMaster.is_deleted.isnot(True),
        )
        .all()
    )

    po_by_id = {po.id: po for po in pos}
    order_bucket = {}

    def _ensure_order(o_obj):
        if not o_obj or o_obj.is_deleted:
            return None
        if o_obj.id not in order_bucket:
            workplace_url, cockpit_url = _ow_safe_order_urls(o_obj.id)
            order_bucket[o_obj.id] = {
                "order_id": o_obj.id,
                "master_order_number": o_obj.master_order_number,
                "order_title": o_obj.order_title,
                "client_name": o_obj.client_name,
                "status": o_obj.status,
                "order_date": o_obj.order_date.strftime("%d %b %Y") if o_obj.order_date else "—",
                "expected_delivery": o_obj.expected_delivery_date.strftime("%d %b %Y") if o_obj.expected_delivery_date else "Not Scheduled",
                "items_count": 0,
                "allocated_qty": 0.0,
                "estimated_cost": 0.0,
                "po_amount": 0.0,
                "billed_amount": 0.0,
                "paid_amount": 0.0,
                "pos": [],
                "workplace_url": workplace_url,
                "cockpit_url": cockpit_url,
                "_item_ids": set(),
            }
        return order_bucket[o_obj.id]

    products_out = []
    for al in allocs:
        o_obj = al.order
        ob = _ensure_order(o_obj)
        if ob:
            ob["_item_ids"].add(al.order_item_id)
            ob["items_count"] = len(ob["_item_ids"])
            ob["allocated_qty"] += float(al.allocated_quantity or 0)
            ob["estimated_cost"] += float(al.estimated_cost or 0)

        it = al.order_item
        if it and not it.is_deleted:
            po_obj = po_by_id.get(al.procurement_id) if al.procurement_id else None
            _, cockpit_url = _ow_safe_order_urls(al.order_id)
            products_out.append({
                "allocation_id": al.id,
                "order_id": al.order_id,
                "master_order_number": o_obj.master_order_number if o_obj else f"ORD-{al.order_id}",
                "order_title": o_obj.order_title if o_obj else "",
                "client_name": o_obj.client_name if o_obj else "—",
                "product_name": it.product.name if it.product else it.item_description,
                "item_description": it.item_description,
                "sku": it.product.sku if it.product and it.product.sku else "",
                "unit": it.product.unit if it.product and it.product.unit else "",
                "specifications": it.specifications or "—",
                "allocated_quantity": float(al.allocated_quantity or 0),
                "expected_rate": float(al.expected_rate or 0),
                "estimated_cost": float(al.estimated_cost or 0),
                "received_quantity": float(al.received_quantity or 0),
                "allocation_status": al.allocation_status,
                "po_number": po_obj.po_number if po_obj else "",
                "expected_supply_date": al.expected_supply_date.strftime("%d %b %Y") if al.expected_supply_date else "—",
                "cockpit_url": cockpit_url,
            })

    for po in pos:
        ob = _ensure_order(po.order)
        if ob:
            ob["po_amount"] += float(po.net_procurement_amount or 0)
            ob["pos"].append({
                "po_number": po.po_number,
                "status": po.status,
                "po_date": po.po_date.strftime("%d %b %Y") if po.po_date else "—",
                "net_amount": float(po.net_procurement_amount or 0),
            })

    for bill in bills:
        ob = _ensure_order(bill.order)
        if ob:
            ob["billed_amount"] += float(bill.total_amount or 0)
            ob["paid_amount"] += float(bill.paid_amount or 0)

    orders_out = []
    for ob in order_bucket.values():
        ob.pop("_item_ids", None)
        orders_out.append(ob)

    v_detail_url = _safe_vendor_url(vendor.id)
    return {
        "vendor": {
            "id": vendor.id,
            "company_name": vendor.company_name,
            "code": vendor.code,
            "category": vendor.category.name if vendor.category else "—",
            "contact_person": vendor.contact_person or "—",
            "phone": vendor.phone or "—",
            "email": vendor.email or "—",
            "city": vendor.city or "—",
            "gstin": vendor.gstin or "—",
            "status": vendor.status_display,
            "verification": vendor.verification_display,
            "detail_url": v_detail_url,
            "edit_url": f"/vendors/{vendor.id}/edit",
        },
        "orders": orders_out,
        "products": products_out,
    }


def _build_transport_orderwise_rows(org_id: int, all_orders: list):
    """Return lightweight order rows with linked driver, vehicle, and transport summary."""
    if not all_orders:
        return []

    order_ids = [o.id for o in all_orders]
    cons_rows = (
        OrderConsignment.query
        .filter(
            OrderConsignment.organization_id == org_id,
            OrderConsignment.is_deleted.isnot(True),
            OrderConsignment.order_id.in_(order_ids),
        )
        .order_by(OrderConsignment.id.desc())
        .all()
    )
    delv_rows = (
        OrderDelivery.query
        .filter(
            OrderDelivery.organization_id == org_id,
            OrderDelivery.is_deleted.isnot(True),
            OrderDelivery.order_id.in_(order_ids),
        )
        .all()
    )
    hist_rows = (
        OrderDriverAssignmentHistory.query
        .filter(
            OrderDriverAssignmentHistory.organization_id == org_id,
            OrderDriverAssignmentHistory.order_id.in_(order_ids),
        )
        .order_by(OrderDriverAssignmentHistory.assigned_at.desc(), OrderDriverAssignmentHistory.id.desc())
        .all()
    )

    cons_by_order = {}
    drivers_by_order = {}
    transporters_by_order = {}
    primary_driver_info = {}
    for c in cons_rows:
        cons_by_order.setdefault(c.order_id, []).append(c)
        if c.transporter_name:
            transporters_by_order.setdefault(c.order_id, set()).add(c.transporter_name)
        if c.driver_name:
            drv_key = c.driver_id or c.driver_name
            drivers_by_order.setdefault(c.order_id, {})[drv_key] = c.driver_name
            if c.order_id not in primary_driver_info:
                vtype = c.vehicle_type_name or (c.vehicle_type.display_name if getattr(c, "vehicle_type", None) else "")
                primary_driver_info[c.order_id] = {
                    "driver_name": c.driver_name,
                    "driver_phone": c.driver_contact or "",
                    "vehicle_type_name": vtype,
                    "vehicle_number": c.vehicle_number or "",
                }

    for h in hist_rows:
        drivers_by_order.setdefault(h.order_id, {})[h.driver_id] = h.driver_name
        if h.order_id not in primary_driver_info:
            primary_driver_info[h.order_id] = {
                "driver_name": h.driver_name,
                "driver_phone": h.driver_phone or "",
                "vehicle_type_name": h.vehicle_type_name or "",
                "vehicle_number": h.vehicle_number or "",
            }

    delvs_by_order = {}
    for d in delv_rows:
        delvs_by_order.setdefault(d.order_id, []).append(d)

    rows = []
    for o in all_orders:
        d_map = drivers_by_order.get(o.id, {})
        o_cons = cons_by_order.get(o.id, [])
        o_delvs = delvs_by_order.get(o.id, [])
        t_names = sorted(transporters_by_order.get(o.id, set()))
        p_drv = primary_driver_info.get(o.id)
        workplace_url, cockpit_url = _ow_safe_order_urls(o.id)
        rows.append({
            "id": o.id,
            "master_order_number": o.master_order_number,
            "order_title": o.order_title,
            "client_name": o.client_name,
            "status": o.status,
            "delivery_status": o.delivery_status,
            "order_date": o.order_date.strftime("%d %b %Y") if o.order_date else "—",
            "expected_delivery": o.expected_delivery_date.strftime("%d %b %Y") if o.expected_delivery_date else "Not Scheduled",
            "driver_count": len(d_map),
            "driver_names": sorted(d_map.values()),
            "primary_driver": p_drv,
            "transporter_names": t_names,
            "consignment_count": len(o_cons),
            "delivery_count": len(o_delvs),
            "workplace_url": workplace_url,
            "cockpit_url": cockpit_url,
        })
    return rows


def _build_order_transport_breakdown(org_id: int, order_id: int):
    """Build detailed breakdown of all drivers, vehicles, consignments, and deliveries for an order."""
    order = OrderMaster.query.filter(
        OrderMaster.id == order_id,
        OrderMaster.organization_id == org_id,
        OrderMaster.is_deleted.isnot(True),
    ).first()
    if not order:
        return None

    cons_rows = (
        OrderConsignment.query
        .filter(
            OrderConsignment.order_id == order_id,
            OrderConsignment.organization_id == org_id,
            OrderConsignment.is_deleted.isnot(True),
        )
        .order_by(OrderConsignment.id.desc())
        .all()
    )
    delv_rows = (
        OrderDelivery.query
        .filter(
            OrderDelivery.order_id == order_id,
            OrderDelivery.organization_id == org_id,
            OrderDelivery.is_deleted.isnot(True),
        )
        .order_by(OrderDelivery.id.desc())
        .all()
    )
    hist_rows = (
        OrderDriverAssignmentHistory.query
        .filter(
            OrderDriverAssignmentHistory.order_id == order_id,
            OrderDriverAssignmentHistory.organization_id == org_id,
        )
        .order_by(OrderDriverAssignmentHistory.assigned_at.desc(), OrderDriverAssignmentHistory.id.desc())
        .all()
    )

    active_driver_ids = {c.driver_id for c in cons_rows if c.driver_id}
    driver_bucket = {}

    for c in cons_rows:
        if not (c.driver_id or c.driver_name):
            continue
        key = c.driver_id or f"manual:{c.driver_name}"
        if key not in driver_bucket:
            drv_obj = c.driver if c.driver_id else None
            vtype = c.vehicle_type_name or (c.vehicle_type.display_name if getattr(c, "vehicle_type", None) else "—")
            driver_bucket[key] = {
                "driver_id": c.driver_id,
                "driver_code": drv_obj.driver_code if drv_obj else "—",
                "driver_name": c.driver_name,
                "phone_number": c.driver_contact or (drv_obj.phone_number if drv_obj else "—"),
                "vehicle_type_name": vtype,
                "vehicle_number": c.vehicle_number or "",
                "status": drv_obj.status if drv_obj else "MANUAL",
                "currently_assigned": True,
                "assignment_count": 0,
                "last_assigned_at": c.created_at.strftime("%d %b %Y, %I:%M %p") if c.created_at else "—",
            }

    for h in hist_rows:
        key = h.driver_id
        if key not in driver_bucket:
            drv_obj = h.driver
            driver_bucket[key] = {
                "driver_id": h.driver_id,
                "driver_code": h.driver_code or (drv_obj.driver_code if drv_obj else "—"),
                "driver_name": h.driver_name,
                "phone_number": h.driver_phone or "—",
                "vehicle_type_name": h.vehicle_type_name or "—",
                "vehicle_number": h.vehicle_number or "",
                "status": drv_obj.status if drv_obj else "INACTIVE",
                "currently_assigned": h.driver_id in active_driver_ids,
                "assignment_count": 0,
                "last_assigned_at": h.assigned_at.strftime("%d %b %Y, %I:%M %p") if h.assigned_at else "—",
            }
        driver_bucket[key]["assignment_count"] += 1

    drivers_out = sorted(
        driver_bucket.values(),
        key=lambda x: (not x["currently_assigned"], (x["driver_name"] or "").lower()),
    )

    consignments_out = []
    for c in cons_rows:
        vtype = c.vehicle_type_name or (c.vehicle_type.display_name if getattr(c, "vehicle_type", None) else "")
        consignments_out.append({
            "id": c.id,
            "consignment_number": c.consignment_number,
            "transporter_name": c.transporter_name or "—",
            "pickup_location": c.pickup_location or "—",
            "lr_number": c.lr_number or "—",
            "driver_id": c.driver_id,
            "driver_name": c.driver_name or "Unassigned",
            "driver_contact": c.driver_contact or "",
            "vehicle_type_name": vtype,
            "vehicle_number": c.vehicle_number or "",
            "status": c.status,
            "dispatch_date": c.dispatch_date.strftime("%d %b %Y") if c.dispatch_date else "—",
            "expected_arrival_date": c.expected_arrival_date.strftime("%d %b %Y") if c.expected_arrival_date else "—",
            "shipping_cost": float(c.shipping_cost or 0),
            "pod_signed": bool(c.pod_signed),
        })

    deliveries_out = [
        {
            "id": d.id,
            "delivery_number": d.delivery_number,
            "challan_number": d.challan_number or "—",
            "recipient_name": d.recipient_name or "—",
            "recipient_phone": d.recipient_phone or "—",
            "status": d.status,
            "delivery_date": d.delivery_date.strftime("%d %b %Y") if d.delivery_date else "—",
        }
        for d in delv_rows
    ]

    assignments_out = [
        {
            "id": h.id,
            "driver_id": h.driver_id,
            "driver_code": h.driver_code or "—",
            "driver_name": h.driver_name,
            "driver_phone": h.driver_phone,
            "vehicle_type_name": h.vehicle_type_name,
            "vehicle_number": h.vehicle_number or "",
            "assignment_action": h.assignment_action,
            "remarks": h.remarks or "—",
            "assigned_by": h.assigned_by.name if h.assigned_by else "System",
            "assigned_at": h.assigned_at.strftime("%d %b %Y, %I:%M %p") if h.assigned_at else "—",
        }
        for h in hist_rows
    ]

    workplace_url, cockpit_url = _ow_safe_order_urls(order.id)
    return {
        "order": {
            "id": order.id,
            "master_order_number": order.master_order_number,
            "order_title": order.order_title,
            "client_name": order.client_name,
            "status": order.status,
            "delivery_status": order.delivery_status,
            "order_date": order.order_date.strftime("%d %b %Y") if order.order_date else "—",
            "expected_delivery": order.expected_delivery_date.strftime("%d %b %Y") if order.expected_delivery_date else "Not Scheduled",
            "shipping_address": order.shipping_address or order.site_address or "—",
            "workplace_url": workplace_url,
            "cockpit_url": cockpit_url,
        },
        "drivers": drivers_out,
        "consignments": consignments_out,
        "deliveries": deliveries_out,
        "assignments": assignments_out,
    }


def _build_driver_transport_rows(org_id: int):
    """Return all company drivers in org with linked OMS orders & assignment counts."""
    drivers = (
        DriverMaster.query
        .filter(DriverMaster.organization_id == org_id)
        .order_by(DriverMaster.driver_name.asc(), DriverMaster.id.desc())
        .all()
    )
    if not drivers:
        return []

    driver_ids = [d.id for d in drivers]
    active_order_ids = {
        row[0] for row in db.session.query(OrderMaster.id).filter(
            OrderMaster.organization_id == org_id,
            OrderMaster.is_deleted.isnot(True),
        ).all()
    }

    ord_sets = {did: set() for did in driver_ids}
    cons_counts = {did: 0 for did in driver_ids}
    assign_counts = {did: 0 for did in driver_ids}
    last_assigned = {did: "—" for did in driver_ids}

    if active_order_ids:
        cons_rows = (
            OrderConsignment.query
            .filter(
                OrderConsignment.organization_id == org_id,
                OrderConsignment.is_deleted.isnot(True),
                OrderConsignment.driver_id.in_(driver_ids),
                OrderConsignment.order_id.in_(active_order_ids),
            )
            .all()
        )
        for c in cons_rows:
            ord_sets[c.driver_id].add(c.order_id)
            cons_counts[c.driver_id] += 1

        hist_rows = (
            OrderDriverAssignmentHistory.query
            .filter(
                OrderDriverAssignmentHistory.organization_id == org_id,
                OrderDriverAssignmentHistory.driver_id.in_(driver_ids),
                OrderDriverAssignmentHistory.order_id.in_(active_order_ids),
            )
            .order_by(OrderDriverAssignmentHistory.assigned_at.desc(), OrderDriverAssignmentHistory.id.desc())
            .all()
        )
        for h in hist_rows:
            ord_sets[h.driver_id].add(h.order_id)
            assign_counts[h.driver_id] += 1
            if last_assigned[h.driver_id] == "—" and h.assigned_at:
                last_assigned[h.driver_id] = h.assigned_at.strftime("%d %b %Y")

    rows = []
    for d in drivers:
        vt = d.vehicle_type
        rows.append({
            "id": d.id,
            "driver_code": d.driver_code,
            "driver_name": d.driver_name,
            "phone_number": d.phone_number,
            "city": d.city or "",
            "vehicle_type_name": vt.display_name if vt else "—",
            "vehicle_type_status": vt.status if vt else "INACTIVE",
            "vehicle_number": d.vehicle_number or "",
            "vehicle_count": len(d.vehicles) if getattr(d, "vehicles", None) else (1 if d.vehicle_type_id else 0),
            "status": d.status,
            "orders_count": len(ord_sets[d.id]),
            "consignments_count": cons_counts[d.id],
            "assignments_count": assign_counts[d.id],
            "last_assigned_at": last_assigned[d.id],
        })
    return rows


def _build_driver_transport_breakdown(org_id: int, driver_id: int):
    """Build detailed breakdown of all OMS orders and consignments linked to a Driver."""
    drv = DriverMaster.query.filter_by(id=driver_id, organization_id=org_id).first()
    if not drv:
        return None

    cons_rows = (
        OrderConsignment.query
        .join(OrderMaster, (OrderConsignment.order_id == OrderMaster.id) & (OrderConsignment.organization_id == OrderMaster.organization_id))
        .filter(
            OrderConsignment.organization_id == org_id,
            OrderConsignment.driver_id == driver_id,
            OrderConsignment.is_deleted.isnot(True),
            OrderMaster.is_deleted.isnot(True),
        )
        .order_by(OrderConsignment.id.desc())
        .all()
    )
    hist_rows = (
        OrderDriverAssignmentHistory.query
        .join(OrderMaster, (OrderDriverAssignmentHistory.order_id == OrderMaster.id) & (OrderDriverAssignmentHistory.organization_id == OrderMaster.organization_id))
        .filter(
            OrderDriverAssignmentHistory.organization_id == org_id,
            OrderDriverAssignmentHistory.driver_id == driver_id,
            OrderMaster.is_deleted.isnot(True),
        )
        .order_by(OrderDriverAssignmentHistory.assigned_at.desc(), OrderDriverAssignmentHistory.id.desc())
        .all()
    )

    order_bucket = {}

    def _ensure_order(o_obj):
        if not o_obj or o_obj.is_deleted:
            return None
        if o_obj.id not in order_bucket:
            workplace_url, cockpit_url = _ow_safe_order_urls(o_obj.id)
            order_bucket[o_obj.id] = {
                "order_id": o_obj.id,
                "master_order_number": o_obj.master_order_number,
                "order_title": o_obj.order_title,
                "client_name": o_obj.client_name,
                "status": o_obj.status,
                "delivery_status": o_obj.delivery_status,
                "expected_delivery": o_obj.expected_delivery_date.strftime("%d %b %Y") if o_obj.expected_delivery_date else "Not Scheduled",
                "transporter_names": set(),
                "consignment_numbers": [],
                "assignment_role": "Historical",
                "last_assigned_at": "—",
                "workplace_url": workplace_url,
                "cockpit_url": cockpit_url,
            }
        return order_bucket[o_obj.id]

    cons_out = []
    for c in cons_rows:
        o_obj = c.order
        ob = _ensure_order(o_obj)
        if ob:
            ob["assignment_role"] = "Currently Assigned"
            ob["consignment_numbers"].append(c.consignment_number)
            if c.transporter_name:
                ob["transporter_names"].add(c.transporter_name)
        cons_out.append({
            "order_id": c.order_id,
            "master_order_number": o_obj.master_order_number if o_obj else f"ORD-{c.order_id}",
            "client_name": o_obj.client_name if o_obj else "—",
            "consignment_number": c.consignment_number,
            "transporter_name": c.transporter_name or "—",
            "pickup_location": c.pickup_location or "—",
            "status": c.status,
            "dispatch_date": c.dispatch_date.strftime("%d %b %Y") if c.dispatch_date else "—",
            "vehicle_number": c.vehicle_number or "",
            "pod_signed": bool(c.pod_signed),
        })

    logs_out = []
    for h in hist_rows:
        o_obj = h.order
        ob = _ensure_order(o_obj)
        ts = h.assigned_at.strftime("%d %b %Y, %I:%M %p") if h.assigned_at else "—"
        if ob and ob["last_assigned_at"] == "—":
            ob["last_assigned_at"] = ts
        logs_out.append({
            "id": h.id,
            "order_id": h.order_id,
            "master_order_number": o_obj.master_order_number if o_obj else f"ORD-{h.order_id}",
            "client_name": o_obj.client_name if o_obj else "—",
            "assignment_action": h.assignment_action,
            "vehicle_type_name": h.vehicle_type_name,
            "vehicle_number": h.vehicle_number or "",
            "remarks": h.remarks or "—",
            "assigned_by": h.assigned_by.name if h.assigned_by else "System",
            "assigned_at": ts,
        })

    orders_out = []
    for ob in order_bucket.values():
        ob["transporter_names"] = sorted(ob["transporter_names"])
        orders_out.append(ob)

    vt = drv.vehicle_type
    return {
        "driver": {
            "id": drv.id,
            "driver_code": drv.driver_code,
            "driver_name": drv.driver_name,
            "phone_number": drv.phone_number,
            "vehicle_type_name": vt.display_name if vt else "—",
            "vehicle_type_status": vt.status if vt else "INACTIVE",
            "vehicle_number": drv.vehicle_number or "",
            "status": drv.status,
            "updated_at": drv.updated_at.strftime("%d %b %Y, %I:%M %p") if drv.updated_at else "—",
        },
        "orders": orders_out,
        "consignments": cons_out,
        "assignments": logs_out,
    }


def _ow_client_key(order_obj: OrderMaster) -> str:
    if order_obj.customer_id:
        return f"cust_{order_obj.customer_id}"
    if order_obj.lead_id:
        return f"lead_{order_obj.lead_id}"
    return f"order_{order_obj.id}"


def _build_overall_payment_data(org_id: int, all_orders: list):
    """Build Orderwise, Customer Receivables, and Vendor Payables datasets for Workplace Payments."""
    order_ids = [o.id for o in all_orders]
    alloc_counts = {}
    bill_counts = {}
    if order_ids:
        alloc_counts = dict(
            db.session.query(OrderPaymentAllocation.order_id, func.count(OrderPaymentAllocation.id))
            .filter(OrderPaymentAllocation.organization_id == org_id, OrderPaymentAllocation.order_id.in_(order_ids))
            .group_by(OrderPaymentAllocation.order_id)
            .all()
        )
        bill_counts = dict(
            db.session.query(VendorBill.order_id, func.count(VendorBill.id))
            .filter(
                VendorBill.organization_id == org_id,
                VendorBill.is_deleted.isnot(True),
                VendorBill.order_id.in_(order_ids),
            )
            .group_by(VendorBill.order_id)
            .all()
        )

    overall_payments = []
    client_buckets = {}
    tot_net = 0.0
    tot_cust_paid = 0.0
    tot_cust_due = 0.0
    tot_vend_billed = 0.0
    tot_vend_paid = 0.0
    settled_orders = 0
    due_orders = 0
    now_dt = datetime.utcnow()

    for o in all_orders:
        net_amt = float(o.net_order_amount or 0)
        tax_amt = float(o.total_tax_amount or 0)
        cust_paid = float(o.total_customer_paid or 0)
        cust_due = max(0.0, net_amt - cust_paid)
        proc_cost = float(o.total_procurement_cost or 0)
        vend_billed = float(o.total_vendor_billed or 0)
        vend_paid = float(o.total_vendor_paid or 0)
        vend_due = max(0.0, vend_billed - vend_paid)
        gross_profit = net_amt - proc_cost
        gross_margin_pct = round((gross_profit / net_amt) * 100, 1) if net_amt > 0 else 0.0
        collection_pct = min(100, round((cust_paid / net_amt) * 100)) if net_amt > 0 else (100 if cust_paid > 0 else 0)
        cash_margin = cust_paid - vend_paid

        tot_net += net_amt
        tot_cust_paid += cust_paid
        tot_cust_due += cust_due
        tot_vend_billed += vend_billed
        tot_vend_paid += vend_paid
        if cust_due <= 0.01 and net_amt > 0:
            settled_orders += 1
        elif cust_due > 0.01:
            due_orders += 1

        is_overdue = bool(
            cust_due > 0.01
            and o.expected_delivery_date
            and o.expected_delivery_date < now_dt
            and o.status not in (MasterOrderStatus.COMPLETED.value, MasterOrderStatus.CLOSED.value, MasterOrderStatus.CANCELLED.value)
        )

        overall_payments.append({
            "order_id": o.id,
            "order_num": o.master_order_number,
            "client": o.client_name,
            "title": o.order_title,
            "status": o.status,
            "order_date": o.order_date.strftime("%d %b %Y") if o.order_date else "—",
            "net_amount": net_amt,
            "tax_amount": tax_amt,
            "customer_paid": cust_paid,
            "customer_due": cust_due,
            "collection_pct": collection_pct,
            "procurement_cost": proc_cost,
            "vendor_billed": vend_billed,
            "vendor_paid": vend_paid,
            "vendor_due": vend_due,
            "gross_profit": gross_profit,
            "gross_margin_pct": gross_margin_pct,
            "cash_margin": cash_margin,
            "cust_status": o.customer_payment_status,
            "vend_status": o.vendor_payment_status,
            "alloc_count": int(alloc_counts.get(o.id, 0)),
            "bill_count": int(bill_counts.get(o.id, 0)),
            "is_overdue": is_overdue,
        })

        ckey = _ow_client_key(o)
        if ckey not in client_buckets:
            c_phone = (
                (o.customer.phone_number if o.customer and getattr(o.customer, "phone_number", None) else None)
                or (o.lead.phone_number if o.lead and getattr(o.lead, "phone_number", None) else None)
                or "—"
            )
            c_city = (
                (o.customer.city if o.customer and getattr(o.customer, "city", None) else None)
                or (o.lead.city if o.lead and getattr(o.lead, "city", None) else None)
                or "—"
            )
            client_buckets[ckey] = {
                "client_key": ckey,
                "client_name": o.client_name,
                "client_type": o.client_type,
                "phone": c_phone,
                "city": c_city,
                "orders_count": 0,
                "total_value": 0.0,
                "total_paid": 0.0,
                "total_due": 0.0,
                "overdue_count": 0,
            }
        cb = client_buckets[ckey]
        cb["orders_count"] += 1
        cb["total_value"] += net_amt
        cb["total_paid"] += cust_paid
        cb["total_due"] += cust_due
        if is_overdue:
            cb["overdue_count"] += 1

    overall_payment_customers_rows = []
    for cb in client_buckets.values():
        tv = cb["total_value"]
        tp = cb["total_paid"]
        td = cb["total_due"]
        pct = min(100, round((tp / tv) * 100)) if tv > 0 else (100 if tp > 0 else 0)
        if td <= 0.01 and tp > 0:
            p_st = "PAID"
        elif tp > 0:
            p_st = "PARTIALLY_PAID"
        else:
            p_st = "UNPAID"
        cb["collection_pct"] = pct
        cb["payment_status"] = p_st
        overall_payment_customers_rows.append(cb)
    overall_payment_customers_rows.sort(key=lambda r: (-r["total_due"], (r["client_name"] or "").lower()))

    # Vendor Payables summary across active vendors
    vendors = (
        Vendor.query
        .filter(Vendor.organization_id == org_id, Vendor.is_deleted.isnot(True))
        .order_by(Vendor.company_name.asc())
        .all()
    )
    po_stats = {}
    bill_stats = {}
    if vendors:
        v_ids = [v.id for v in vendors]
        for vid, cnt, amt in (
            db.session.query(
                OrderVendorProcurement.vendor_id,
                func.count(OrderVendorProcurement.id),
                func.coalesce(func.sum(OrderVendorProcurement.net_procurement_amount), 0),
            )
            .join(OrderMaster, (OrderVendorProcurement.order_id == OrderMaster.id) & (OrderVendorProcurement.organization_id == OrderMaster.organization_id))
            .filter(
                OrderVendorProcurement.organization_id == org_id,
                OrderVendorProcurement.is_deleted.isnot(True),
                OrderMaster.is_deleted.isnot(True),
                OrderVendorProcurement.vendor_id.in_(v_ids),
            )
            .group_by(OrderVendorProcurement.vendor_id)
            .all()
        ):
            po_stats[vid] = (int(cnt or 0), float(amt or 0))

        for vid, cnt, btot, bpaid in (
            db.session.query(
                VendorBill.vendor_id,
                func.count(VendorBill.id),
                func.coalesce(func.sum(VendorBill.total_amount), 0),
                func.coalesce(func.sum(VendorBill.paid_amount), 0),
            )
            .join(OrderMaster, (VendorBill.order_id == OrderMaster.id) & (VendorBill.organization_id == OrderMaster.organization_id))
            .filter(
                VendorBill.organization_id == org_id,
                VendorBill.is_deleted.isnot(True),
                OrderMaster.is_deleted.isnot(True),
                VendorBill.vendor_id.in_(v_ids),
            )
            .group_by(VendorBill.vendor_id)
            .all()
        ):
            bill_stats[vid] = (int(cnt or 0), float(btot or 0), float(bpaid or 0))

    overall_payment_vendors_rows = []
    for v in vendors:
        po_cnt, po_val = po_stats.get(v.id, (0, 0.0))
        b_cnt, b_tot, b_paid = bill_stats.get(v.id, (0, 0.0, 0.0))
        b_due = max(0.0, b_tot - b_paid)
        if b_cnt == 0 and po_cnt == 0:
            ap_st = "NO_ACTIVITY"
        elif b_cnt > 0 and b_due <= 0.01:
            ap_st = "PAID"
        elif b_paid > 0:
            ap_st = "PARTIALLY_PAID"
        else:
            ap_st = "UNPAID"
        overall_payment_vendors_rows.append({
            "vendor_id": v.id,
            "company_name": v.company_name,
            "code": v.code,
            "payment_terms": v.payment_terms.value if getattr(v, "payment_terms", None) else "Standard",
            "po_count": po_cnt,
            "po_value": po_val,
            "bills_count": b_cnt,
            "total_billed": b_tot,
            "total_paid": b_paid,
            "total_due": b_due,
            "ap_status": ap_st,
        })
    overall_payment_vendors_rows.sort(key=lambda r: (-r["total_due"], -r["po_value"], (r["company_name"] or "").lower()))

    portfolio_pct = min(100, round((tot_cust_paid / tot_net) * 100)) if tot_net > 0 else 0
    payments_portfolio_kpis = {
        "total_net": round(tot_net, 2),
        "total_cust_paid": round(tot_cust_paid, 2),
        "total_cust_due": round(tot_cust_due, 2),
        "collection_pct": portfolio_pct,
        "total_vendor_billed": round(tot_vend_billed, 2),
        "total_vendor_paid": round(tot_vend_paid, 2),
        "total_vendor_due": round(max(0.0, tot_vend_billed - tot_vend_paid), 2),
        "operating_cash_margin": round(tot_cust_paid - tot_vend_paid, 2),
        "settled_orders": settled_orders,
        "due_orders": due_orders,
    }
    return (
        overall_payments,
        overall_payment_customers_rows,
        overall_payment_vendors_rows,
        payments_portfolio_kpis,
    )


def _build_order_payment_breakdown(org_id: int, order_id: int):
    """Detailed payment & payable breakdown for one Master Order inside Order Workplace."""
    order = (
        OrderMaster.query
        .filter(OrderMaster.id == order_id, OrderMaster.organization_id == org_id, OrderMaster.is_deleted.isnot(True))
        .first()
    )
    if not order:
        return None

    cockpit = _build_workplace_order_payload(org_id, order_id)
    fin = cockpit.get("financials", {})
    workplace_url, cockpit_url = _ow_safe_order_urls(order.id)
    return {
        "order": {
            "id": order.id,
            "master_order_number": order.master_order_number,
            "order_title": order.order_title,
            "client_name": order.client_name,
            "status": order.status,
            "customer_payment_status": order.customer_payment_status,
            "vendor_payment_status": order.vendor_payment_status,
            "workplace_url": workplace_url,
            "cockpit_url": cockpit_url,
        },
        "financials": fin,
        "allocations": cockpit.get("payments", []),
        "vendor_bills": cockpit.get("vendor_bills", []),
        "vendor_payments": cockpit.get("vendor_payments", []),
        "procurements": cockpit.get("procurements", []),
    }


def _build_client_payment_breakdown(org_id: int, client_key: str, all_orders: Optional[list] = None):
    """Customer/Lead account receivable breakdown across linked orders and CRM Payment receipts."""
    if not client_key:
        return None
    orders_pool = all_orders if all_orders is not None else (
        OrderMaster.query
        .filter(OrderMaster.organization_id == org_id, OrderMaster.is_deleted.isnot(True))
        .order_by(OrderMaster.created_at.desc(), OrderMaster.id.desc())
        .all()
    )
    matched_orders = [o for o in orders_pool if _ow_client_key(o) == client_key]
    if not matched_orders:
        return None

    first_ord = matched_orders[0]
    orders_out = []
    tot_val = 0.0
    tot_paid = 0.0
    tot_due = 0.0
    matched_order_ids = []
    for o in matched_orders:
        net_a = float(o.net_order_amount or 0)
        paid_a = float(o.total_customer_paid or 0)
        due_a = max(0.0, net_a - paid_a)
        tot_val += net_a
        tot_paid += paid_a
        tot_due += due_a
        matched_order_ids.append(o.id)
        orders_out.append({
            "order_id": o.id,
            "master_order_number": o.master_order_number,
            "order_title": o.order_title,
            "status": o.status,
            "order_date": o.order_date.strftime("%d %b %Y") if o.order_date else "—",
            "net_amount": net_a,
            "paid_amount": paid_a,
            "due_amount": due_a,
            "customer_payment_status": o.customer_payment_status,
        })

    allocs = (
        OrderPaymentAllocation.query
        .filter(
            OrderPaymentAllocation.organization_id == org_id,
            OrderPaymentAllocation.order_id.in_(matched_order_ids),
        )
        .order_by(OrderPaymentAllocation.allocation_date.desc(), OrderPaymentAllocation.id.desc())
        .all()
    )
    allocs_out = []
    for al in allocs:
        p = al.payment
        o_ref = al.order
        allocs_out.append({
            "id": al.id,
            "order_id": al.order_id,
            "master_order_number": o_ref.master_order_number if o_ref else f"ORD-{al.order_id}",
            "payment_number": p.payment_number if p else f"PAY-{al.payment_id}",
            "payment_mode": (p.payment_mode.value if (p and p.payment_mode and hasattr(p.payment_mode, "value")) else (str(p.payment_mode) if (p and p.payment_mode) else "—")),
            "transaction_reference": (p.transaction_reference or "—") if p else "—",
            "allocation_type": al.allocation_type,
            "amount": float(al.allocated_amount or 0),
            "allocation_date": al.allocation_date.strftime("%d %b %Y, %I:%M %p") if al.allocation_date else "—",
            "notes": al.notes or "",
        })

    pct = min(100, round((tot_paid / tot_val) * 100)) if tot_val > 0 else (100 if tot_paid > 0 else 0)
    return {
        "client": {
            "client_key": client_key,
            "client_name": first_ord.client_name,
            "client_type": first_ord.client_type,
            "phone": (
                (first_ord.customer.phone_number if first_ord.customer and getattr(first_ord.customer, "phone_number", None) else None)
                or (first_ord.lead.phone_number if first_ord.lead and getattr(first_ord.lead, "phone_number", None) else None)
                or "—"
            ),
            "city": (
                (first_ord.customer.city if first_ord.customer and getattr(first_ord.customer, "city", None) else None)
                or (first_ord.lead.city if first_ord.lead and getattr(first_ord.lead, "city", None) else None)
                or "—"
            ),
            "total_value": round(tot_val, 2),
            "total_paid": round(tot_paid, 2),
            "total_due": round(tot_due, 2),
            "collection_pct": pct,
        },
        "orders": orders_out,
        "allocations": allocs_out,
    }


def _build_vendor_payment_breakdown(org_id: int, vendor_id: int):
    """Vendor AP bills & disbursements breakdown across all OMS orders for a vendor."""
    vendor = Vendor.query.filter_by(id=vendor_id, organization_id=org_id, is_deleted=False).first()
    if not vendor:
        return None

    bills = (
        VendorBill.query
        .join(OrderMaster, (VendorBill.order_id == OrderMaster.id) & (VendorBill.organization_id == OrderMaster.organization_id))
        .filter(
            VendorBill.organization_id == org_id,
            VendorBill.vendor_id == vendor_id,
            VendorBill.is_deleted.isnot(True),
            OrderMaster.is_deleted.isnot(True),
        )
        .order_by(VendorBill.bill_date.desc(), VendorBill.id.desc())
        .all()
    )
    payouts = (
        VendorPayment.query
        .join(OrderMaster, (VendorPayment.order_id == OrderMaster.id) & (VendorPayment.organization_id == OrderMaster.organization_id))
        .filter(
            VendorPayment.organization_id == org_id,
            VendorPayment.vendor_id == vendor_id,
            VendorPayment.is_deleted.isnot(True),
            OrderMaster.is_deleted.isnot(True),
        )
        .order_by(VendorPayment.payment_date.desc(), VendorPayment.id.desc())
        .all()
    )
    pos = (
        OrderVendorProcurement.query
        .join(OrderMaster, (OrderVendorProcurement.order_id == OrderMaster.id) & (OrderVendorProcurement.organization_id == OrderMaster.organization_id))
        .filter(
            OrderVendorProcurement.organization_id == org_id,
            OrderVendorProcurement.vendor_id == vendor_id,
            OrderVendorProcurement.is_deleted.isnot(True),
            OrderMaster.is_deleted.isnot(True),
        )
        .all()
    )

    po_total = sum(float(p.net_procurement_amount or 0) for p in pos)
    tot_billed = sum(float(b.total_amount or 0) for b in bills)
    tot_paid = sum(float(b.paid_amount or 0) for b in bills)
    tot_due = max(0.0, tot_billed - tot_paid)

    bills_out = [
        {
            "id": b.id,
            "bill_number": b.bill_number,
            "order_id": b.order_id,
            "master_order_number": b.order.master_order_number if b.order else f"ORD-{b.order_id}",
            "po_number": b.procurement.po_number if b.procurement else "—",
            "bill_date": b.bill_date.strftime("%d %b %Y") if b.bill_date else "—",
            "due_date": b.due_date.strftime("%d %b %Y") if b.due_date else "—",
            "total_amount": float(b.total_amount or 0),
            "paid_amount": float(b.paid_amount or 0),
            "outstanding_amount": float(max(Decimal("0.00"), (b.total_amount or Decimal("0.00")) - (b.paid_amount or Decimal("0.00")))),
            "status": b.status,
        }
        for b in bills
    ]
    payouts_out = [
        {
            "id": vp.id,
            "payment_reference": vp.payment_reference,
            "bill_number": vp.bill.bill_number if vp.bill else f"BILL-{vp.bill_id}",
            "order_id": vp.order_id,
            "master_order_number": vp.order.master_order_number if vp.order else f"ORD-{vp.order_id}",
            "amount": float(vp.amount or 0),
            "payment_mode": vp.payment_mode or "—",
            "transaction_reference": vp.transaction_reference or "—",
            "payment_date": vp.payment_date.strftime("%d %b %Y") if vp.payment_date else "—",
            "created_by": vp.created_by.name if vp.created_by else "System",
        }
        for vp in payouts
    ]

    return {
        "vendor": {
            "id": vendor.id,
            "company_name": vendor.company_name,
            "code": vendor.code,
            "contact_person": vendor.contact_person or "—",
            "phone": vendor.phone or "—",
            "gstin": vendor.gstin or "—",
            "payment_terms": vendor.payment_terms.value if getattr(vendor, "payment_terms", None) else "Standard",
            "po_total": round(po_total, 2),
            "total_billed": round(tot_billed, 2),
            "total_paid": round(tot_paid, 2),
            "total_due": round(tot_due, 2),
            "profile_url": f"/vendors/{vendor.id}",
        },
        "bills": bills_out,
        "payouts": payouts_out,
    }


def _build_overall_compliance_data(org_id: int, all_orders: list, order_map: dict):
    """Build Orderwise Compliance, Unified Feedback/Issues Feed, and Doc/Signoff Audit datasets."""
    all_entries = FeedbackComplianceService.list_entries(org_id, order_id=None, limit=250)
    entries_by_order = {}
    for ent in all_entries:
        entries_by_order.setdefault(ent["order_id"], []).append(ent)

    overall_compliance_orders_rows = []
    overall_compliance_audit_rows = []
    score_sum = 0
    compliant_orders = 0
    attention_orders = 0
    open_issues_total = 0
    pending_signoffs = 0
    all_ratings = []

    for o in all_orders:
        o_entries = entries_by_order.get(o.id, [])
        comp = FeedbackComplianceService.compute_order_compliance(o, o_entries)
        score_sum += comp["score_pct"]
        if comp["compliance_label"] == "COMPLIANT":
            compliant_orders += 1
        else:
            attention_orders += 1
        open_issues_total += comp["open_issues_count"]
        if comp["consignment_count"] > comp["pod_signed_count"]:
            pending_signoffs += (comp["consignment_count"] - comp["pod_signed_count"])
        if comp["fitting_visit_count"] > comp["fitting_signed_count"]:
            pending_signoffs += (comp["fitting_visit_count"] - comp["fitting_signed_count"])
        for e in o_entries:
            if e.get("rating") is not None:
                all_ratings.append(e["rating"])

        overall_compliance_orders_rows.append({
            "order_id": o.id,
            "order_num": o.master_order_number,
            "client": o.client_name,
            "title": o.order_title,
            "status": o.status,
            "score_pct": comp["score_pct"],
            "passed_gates": comp["passed_gates"],
            "applicable_gates": comp["applicable_gates"],
            "compliance_label": comp["compliance_label"],
            "pod_signed_count": comp["pod_signed_count"],
            "consignment_count": comp["consignment_count"],
            "fitting_signed_count": comp["fitting_signed_count"],
            "fitting_visit_count": comp["fitting_visit_count"],
            "qc_failed_count": comp["qc_failed_count"],
            "docs_count": comp["docs_count"],
            "open_issues_count": comp["open_issues_count"],
            "avg_rating": comp["avg_rating"],
        })

        gate_map = {g["key"]: g for g in comp["gates"]}
        missing_items = [g["label"] for g in comp["gates"] if g["status"] in ("PENDING", "FAILED")]
        overall_compliance_audit_rows.append({
            "order_id": o.id,
            "order_num": o.master_order_number,
            "client": o.client_name,
            "status": o.status,
            "docs_count": comp["docs_count"],
            "comm_status": gate_map["DOC_COMMERCIAL"]["status"],
            "bill_status": gate_map["PROCUREMENT_BILL"]["status"],
            "qc_status": gate_map["PRE_DISPATCH_QC"]["status"],
            "pod_status": gate_map["POD_SIGNOFF"]["status"],
            "fitting_status": gate_map["FITTING_SIGNOFF"]["status"],
            "fin_status": gate_map["FINANCIAL_SETTLEMENT"]["status"],
            "score_pct": comp["score_pct"],
            "missing_items": missing_items,
        })

    # Unified Issues, Feedback & Exceptions Feed
    overall_feedback = []
    for ent in all_entries:
        overall_feedback.append({
            "entry_id": ent["id"],
            "order_id": ent["order_id"],
            "order_num": ent["order_num"],
            "client": ent["client_name"],
            "entry_type": ent["entry_type"],
            "category": ent["category"],
            "severity": ent["severity"],
            "rating": ent["rating"],
            "compliance_status": ent["compliance_status"],
            "source": ent["entry_type"].replace("_", " ").title(),
            "subject": ent["subject"],
            "detail": ent["details"],
            "resolution_notes": ent["resolution_notes"],
            "date": ent["created_at"],
            "can_resolve": True,
        })

    order_ids = list(order_map.keys())
    if order_ids:
        cons_rows = (
            OrderConsignment.query
            .filter(
                OrderConsignment.organization_id == org_id,
                OrderConsignment.is_deleted.isnot(True),
                OrderConsignment.order_id.in_(order_ids),
            )
            .all()
        )
        for c in cons_rows:
            o = order_map.get(c.order_id)
            ts = c.dispatch_date.strftime("%d %b %Y") if c.dispatch_date else "—"
            if c.failure_reason:
                overall_feedback.append({
                    "entry_id": None,
                    "order_id": c.order_id,
                    "order_num": o.master_order_number if o else f"ORD-{c.order_id}",
                    "client": o.client_name if o else "—",
                    "entry_type": "COMPLAINT",
                    "category": "DELIVERY",
                    "severity": "HIGH",
                    "rating": None,
                    "compliance_status": "OPEN",
                    "source": f"Transit Exception ({c.consignment_number})",
                    "subject": f"Consignment {c.consignment_number} Exception",
                    "detail": c.failure_reason,
                    "resolution_notes": "",
                    "date": ts,
                    "can_resolve": False,
                })
            for ci in (c.items or []):
                if getattr(ci, "is_deleted", False):
                    continue
                q_st = str(getattr(ci, "qc_status", "") or "").upper()
                if q_st in ("FAILED", "REJECTED", "PARTIAL"):
                    overall_feedback.append({
                        "entry_id": None,
                        "order_id": c.order_id,
                        "order_num": o.master_order_number if o else f"ORD-{c.order_id}",
                        "client": o.client_name if o else "—",
                        "entry_type": "COMPLIANCE_CHECK",
                        "category": "QUALITY",
                        "severity": "HIGH" if q_st in ("FAILED", "REJECTED") else "MEDIUM",
                        "rating": None,
                        "compliance_status": "OPEN",
                        "source": f"Arrival QC ({c.consignment_number})",
                        "subject": f"QC {q_st.title()}",
                        "detail": ci.qc_remarks or f"Item QC status recorded as {q_st}.",
                        "resolution_notes": "",
                        "date": ts,
                        "can_resolve": False,
                    })

        hist_rows = (
            OrderStatusHistory.query
            .filter(OrderStatusHistory.organization_id == org_id, OrderStatusHistory.order_id.in_(order_ids))
            .order_by(OrderStatusHistory.created_at.desc(), OrderStatusHistory.id.desc())
            .limit(80)
            .all()
        )
        for h in hist_rows:
            if h.status_type == "FEEDBACK_COMPLIANCE":
                continue
            if h.remarks:
                o = order_map.get(h.order_id)
                ts = h.created_at.strftime("%d %b %Y, %I:%M %p") if h.created_at else "—"
                overall_feedback.append({
                    "entry_id": None,
                    "order_id": h.order_id,
                    "order_num": o.master_order_number if o else f"ORD-{h.order_id}",
                    "client": o.client_name if o else "—",
                    "entry_type": "INTERNAL_REMARK",
                    "category": "GENERAL",
                    "severity": "LOW",
                    "rating": None,
                    "compliance_status": "VERIFIED",
                    "source": f"{h.status_type} ({h.to_status})",
                    "subject": f"Status Update: {h.to_status}",
                    "detail": h.remarks,
                    "resolution_notes": "",
                    "date": ts,
                    "can_resolve": False,
                })

        for o in all_orders:
            if o.notes:
                overall_feedback.append({
                    "entry_id": None,
                    "order_id": o.id,
                    "order_num": o.master_order_number,
                    "client": o.client_name,
                    "entry_type": "INTERNAL_REMARK",
                    "category": "GENERAL",
                    "severity": "LOW",
                    "rating": None,
                    "compliance_status": "VERIFIED",
                    "source": "Order Notes",
                    "subject": "Order Instructions / Notes",
                    "detail": o.notes,
                    "resolution_notes": "",
                    "date": o.order_date.strftime("%d %b %Y") if o.order_date else "—",
                    "can_resolve": False,
                })

    avg_score_pct = round(score_sum / len(all_orders)) if all_orders else 100
    avg_rating = round(sum(all_ratings) / len(all_ratings), 1) if all_ratings else None
    compliance_portfolio_kpis = {
        "avg_score_pct": avg_score_pct,
        "compliant_orders": compliant_orders,
        "attention_orders": attention_orders,
        "open_issues_total": open_issues_total,
        "pending_signoffs": pending_signoffs,
        "avg_rating": avg_rating,
        "reviews_count": len(all_ratings),
    }
    return (
        overall_compliance_orders_rows,
        overall_feedback,
        overall_compliance_audit_rows,
        compliance_portfolio_kpis,
    )


def _build_order_compliance_breakdown(org_id: int, order_id: int):
    """Detailed compliance gates, documents, feedback & remarks for one Master Order."""
    order = (
        OrderMaster.query
        .filter(OrderMaster.id == order_id, OrderMaster.organization_id == org_id, OrderMaster.is_deleted.isnot(True))
        .first()
    )
    if not order:
        return None

    entries = FeedbackComplianceService.list_entries(org_id, order_id=order.id)
    comp = FeedbackComplianceService.compute_order_compliance(order, entries)
    docs = [
        {
            "id": d.id,
            "title": d.title,
            "document_type": d.document_type,
            "file_size_formatted": f"{(d.file_size or 0) / 1024:.1f} KB" if (d.file_size or 0) < 1024 * 1024 else f"{(d.file_size or 0) / (1024 * 1024):.1f} MB",
            "is_customer_visible": bool(d.is_customer_visible),
            "uploaded_by": d.uploaded_by.name if d.uploaded_by else "System",
            "created_at": d.created_at.strftime("%d %b %Y") if d.created_at else "—",
            "download_url": f"/orders/{order.id}/documents/{d.id}/download",
            "preview_url": f"/orders/{order.id}/documents/{d.id}/preview",
        }
        for d in (order.documents or []) if not getattr(d, "is_deleted", False)
    ]

    op_remarks = []
    for c in (order.consignments or []):
        if getattr(c, "is_deleted", False):
            continue
        if c.failure_reason:
            op_remarks.append({
                "source": f"Consignment {c.consignment_number}",
                "detail": c.failure_reason,
                "date": c.dispatch_date.strftime("%d %b %Y") if c.dispatch_date else "—",
            })
    for h in sorted((order.status_history or []), key=lambda x: x.created_at or datetime.min, reverse=True)[:15]:
        if h.remarks and h.status_type != "FEEDBACK_COMPLIANCE":
            op_remarks.append({
                "source": f"{h.status_type} ({h.to_status})",
                "detail": h.remarks,
                "date": h.created_at.strftime("%d %b %Y, %I:%M %p") if h.created_at else "—",
            })

    workplace_url, cockpit_url = _ow_safe_order_urls(order.id)
    return {
        "order": {
            "id": order.id,
            "master_order_number": order.master_order_number,
            "order_title": order.order_title,
            "client_name": order.client_name,
            "status": order.status,
            "workplace_url": workplace_url,
            "cockpit_url": cockpit_url,
        },
        "compliance": comp,
        "documents": docs,
        "entries": entries,
        "operational_remarks": op_remarks,
    }


def _tl_stream_for_status_type(status_type: str) -> str:
    st = (status_type or "MASTER").upper()
    if st in ("PROCUREMENT", "VENDOR"):
        return "PROCUREMENT"
    if st in ("DELIVERY", "DISPATCH", "LOGISTICS", "DRIVER"):
        return "LOGISTICS"
    if st in ("FITTING", "INSTALLATION"):
        return "FITTING"
    if "PAYMENT" in st or "BILL" in st:
        return "FINANCE"
    if st in ("FEEDBACK_COMPLIANCE", "COMPLIANCE", "CLOSURE"):
        return "COMPLIANCE"
    return "LIFECYCLE"


def _make_tl_event(
    event_id: str,
    order_obj: OrderMaster,
    stream: str,
    event_type: str,
    title: str,
    detail: str,
    actor: str,
    dt_val: Optional[datetime],
    tone: str = "info",
    from_badge: Optional[str] = None,
    to_badge: Optional[str] = None,
    seq_tie: int = 0,
):
    sort_dt = dt_val or order_obj.created_at or datetime.min
    return {
        "event_id": event_id,
        "order_id": order_obj.id,
        "order_num": order_obj.master_order_number,
        "client": order_obj.client_name,
        "order_title": order_obj.order_title,
        "stream": stream,
        "event_type": event_type,
        "title": title,
        "from_badge": from_badge or "",
        "to_badge": to_badge or "",
        "detail": detail or "—",
        "actor": actor or "System",
        "date_group": sort_dt.strftime("%d %b %Y") if dt_val else (order_obj.order_date.strftime("%d %b %Y") if order_obj.order_date else "—"),
        "created_at": sort_dt.strftime("%d %b %Y, %I:%M %p") if dt_val else "—",
        "time_only": sort_dt.strftime("%I:%M %p") if dt_val else "—",
        "iso_ts": sort_dt.isoformat() if dt_val else "",
        "tone": tone,
        "_sort_key": (sort_dt, seq_tie),
    }


def _build_order_timeline_events(order: OrderMaster, feedback_entries: Optional[list] = None):
    """Aggregate chronological multi-stream events for a single Master Order."""
    events = []
    created_dt = order.created_at or order.order_date
    events.append(_make_tl_event(
        event_id=f"init-{order.id}",
        order_obj=order,
        stream="LIFECYCLE",
        event_type="Order Created",
        title=f"Master Order {order.master_order_number} Initialized",
        detail=f"{order.order_title} · Net Value ₹{float(order.net_order_amount or 0):,.0f}",
        actor=order.created_by.name if order.created_by else "System",
        dt_val=created_dt,
        tone="info",
        to_badge=order.status if not order.status_history else None,
        seq_tie=1,
    ))

    status_changes_cnt = 0
    for h in (order.status_history or []):
        status_changes_cnt += 1
        st_stream = _tl_stream_for_status_type(h.status_type)
        to_u = (h.to_status or "").upper()
        tone = "ok" if to_u in ("COMPLETED", "CLOSED", "DELIVERED", "PAID", "RESOLVED", "VERIFIED") else (
            "err" if to_u in ("CANCELLED", "ON_HOLD", "DAMAGED", "FAILED") else "info"
        )
        events.append(_make_tl_event(
            event_id=f"hist-{h.id}",
            order_obj=order,
            stream=st_stream,
            event_type=f"{h.status_type.replace('_', ' ').title()}",
            title=f"{(h.from_status or 'INIT').replace('_', ' ')} → {h.to_status.replace('_', ' ')}",
            from_badge=h.from_status or "INIT",
            to_badge=h.to_status,
            detail=h.remarks or "State transition recorded",
            actor=h.changed_by.name if h.changed_by else "System",
            dt_val=h.created_at,
            tone=tone,
            seq_tie=100 + h.id,
        ))

    for po in (order.procurements or []):
        if getattr(po, "is_deleted", False):
            continue
        v_name = po.vendor.company_name if po.vendor else "Vendor"
        events.append(_make_tl_event(
            event_id=f"po-{po.id}",
            order_obj=order,
            stream="PROCUREMENT",
            event_type="Purchase Order",
            title=f"PO {po.po_number} — {v_name}",
            to_badge=po.status,
            detail=f"Net PO Value ₹{float(po.net_procurement_amount or 0):,.0f}",
            actor=po.created_by.name if po.created_by else "System",
            dt_val=po.po_date or po.created_at,
            tone="info",
            seq_tie=200 + po.id,
        ))

    for da in (order.driver_assignments or []):
        veh = f"{da.vehicle_type_name}" + (f" ({da.vehicle_number})" if da.vehicle_number else "")
        events.append(_make_tl_event(
            event_id=f"drv-{da.id}",
            order_obj=order,
            stream="LOGISTICS",
            event_type=f"Driver {da.assignment_action.title()}",
            title=f"{da.driver_name} — {veh}",
            to_badge=da.assignment_action,
            detail=da.remarks or f"Contact: {da.driver_phone}",
            actor=da.assigned_by.name if da.assigned_by else "System",
            dt_val=da.assigned_at,
            tone="info",
            seq_tie=300 + da.id,
        ))

    for c in (order.consignments or []):
        if getattr(c, "is_deleted", False):
            continue
        events.append(_make_tl_event(
            event_id=f"cons-{c.id}",
            order_obj=order,
            stream="LOGISTICS",
            event_type="Consignment",
            title=f"Consignment {c.consignment_number} ({c.transporter_name or 'Transit'})",
            to_badge=c.status,
            detail=f"POD: {'Signed' if c.pod_signed else 'Pending'}" + (f" · LR: {c.lr_number}" if c.lr_number else ""),
            actor=c.driver_name or "Logistics",
            dt_val=c.dispatch_date or c.created_at,
            tone="ok" if c.pod_signed or c.status == "DELIVERED" else ("err" if c.failure_reason else "info"),
            seq_tie=350 + c.id,
        ))

    for d in (order.deliveries or []):
        if getattr(d, "is_deleted", False):
            continue
        events.append(_make_tl_event(
            event_id=f"delv-{d.id}",
            order_obj=order,
            stream="LOGISTICS",
            event_type="Delivery Challan",
            title=f"Delivery {d.delivery_number}" + (f" · Challan {d.challan_number}" if d.challan_number else ""),
            to_badge=d.status,
            detail=f"Recipient: {d.recipient_name or order.client_name}",
            actor=d.delivered_by.name if getattr(d, "delivered_by", None) else "Dispatch",
            dt_val=d.delivery_date or d.created_at,
            tone="ok" if d.status == "DELIVERED" else "info",
            seq_tie=380 + d.id,
        ))

    for fv in (order.fitting_visits or []):
        if getattr(fv, "is_deleted", False):
            continue
        events.append(_make_tl_event(
            event_id=f"fit-{fv.id}",
            order_obj=order,
            stream="FITTING",
            event_type="Site Fitting Visit",
            title=f"Visit {fv.visit_number} — {fv.technician.name if fv.technician else 'Unassigned'}",
            to_badge=fv.status,
            detail=f"Client Sign-off: {'Signed Off' if fv.client_signoff else 'Pending'}",
            actor=fv.technician.name if fv.technician else "Site Team",
            dt_val=fv.completed_at or fv.scheduled_date or fv.created_at,
            tone="ok" if fv.client_signoff or fv.status == "COMPLETED" else "warn",
            seq_tie=400 + fv.id,
        ))

    for pa in (order.payment_allocations or []):
        pnum = pa.payment.payment_number if pa.payment else f"PAY-{pa.payment_id}"
        events.append(_make_tl_event(
            event_id=f"pay-{pa.id}",
            order_obj=order,
            stream="FINANCE",
            event_type="Customer Receipt",
            title=f"Allocated {pnum} · ₹{float(pa.allocated_amount or 0):,.0f}",
            to_badge=pa.allocation_type,
            detail=pa.notes or "Customer payment allocation",
            actor=pa.allocated_by.name if pa.allocated_by else "Accounts",
            dt_val=pa.allocation_date or pa.created_at,
            tone="ok" if float(pa.allocated_amount or 0) > 0 else "warn",
            seq_tie=500 + pa.id,
        ))

    for vb in (order.vendor_bills or []):
        if getattr(vb, "is_deleted", False):
            continue
        events.append(_make_tl_event(
            event_id=f"vbill-{vb.id}",
            order_obj=order,
            stream="FINANCE",
            event_type="Vendor Bill",
            title=f"Bill {vb.bill_number} — {vb.vendor.company_name if vb.vendor else 'Vendor'}",
            to_badge=vb.status,
            detail=f"Total ₹{float(vb.total_amount or 0):,.0f} · Paid ₹{float(vb.paid_amount or 0):,.0f}",
            actor=vb.approved_by.name if vb.approved_by else "Accounts",
            dt_val=vb.bill_date or vb.created_at,
            tone="ok" if vb.status == "PAID" else "warn",
            seq_tie=550 + vb.id,
        ))

    for vp in (order.vendor_payments or []):
        if getattr(vp, "is_deleted", False):
            continue
        events.append(_make_tl_event(
            event_id=f"vpay-{vp.id}",
            order_obj=order,
            stream="FINANCE",
            event_type="Vendor Payout",
            title=f"Disbursed {vp.payment_reference} · ₹{float(vp.amount or 0):,.0f}",
            to_badge=vp.payment_mode,
            detail=f"Vendor: {vp.vendor.company_name if vp.vendor else 'Vendor'}" + (f" · Ref: {vp.transaction_reference}" if vp.transaction_reference else ""),
            actor=vp.created_by.name if vp.created_by else "Accounts",
            dt_val=vp.payment_date or vp.created_at,
            tone="ok",
            seq_tie=580 + vp.id,
        ))

    for rev in (order.revisions or []):
        events.append(_make_tl_event(
            event_id=f"rev-{rev.id}",
            order_obj=order,
            stream="COMPLIANCE",
            event_type=f"Revision #{rev.revision_number}",
            title=f"Order Snapshot Revision #{rev.revision_number}",
            detail=rev.change_reason or "Snapshot captured",
            actor=rev.created_by.name if rev.created_by else "System",
            dt_val=rev.created_at,
            tone="neutral",
            seq_tie=600 + rev.id,
        ))

    for doc in (order.documents or []):
        if getattr(doc, "is_deleted", False):
            continue
        events.append(_make_tl_event(
            event_id=f"doc-{doc.id}",
            order_obj=order,
            stream="COMPLIANCE",
            event_type="Document Upload",
            title=doc.title,
            to_badge=doc.document_type,
            detail=f"Compliance artifact ({doc.document_type.replace('_', ' ').title()})",
            actor=doc.uploaded_by.name if doc.uploaded_by else "System",
            dt_val=doc.created_at,
            tone="neutral",
            seq_tie=640 + doc.id,
        ))

    if order.exceptional_closure:
        ec = order.exceptional_closure
        events.append(_make_tl_event(
            event_id=f"exc-{ec.id}",
            order_obj=order,
            stream="COMPLIANCE",
            event_type="Exceptional Closure",
            title=f"{ec.closure_type.replace('_', ' ').title()}",
            to_badge=ec.closure_type,
            detail=ec.closure_reason,
            actor=ec.approved_by.name if ec.approved_by else "Admin",
            dt_val=ec.created_at,
            tone="err",
            seq_tie=700 + ec.id,
        ))
    else:
        chk = getattr(order, "closure_checklist", None)
        if chk and chk.closed_at:
            events.append(_make_tl_event(
                event_id=f"chk-close-{chk.id}",
                order_obj=order,
                stream="COMPLIANCE",
                event_type="Order Closure Checklist",
                title="8/8 Closure Checks Verified & Order Closed",
                to_badge="CLOSED",
                detail=chk.closure_remarks or "All delivery, unloading, fitting, payment, complaint & file checks verified.",
                actor=chk.closed_by.name if chk.closed_by else "System",
                dt_val=chk.closed_at,
                tone="ok",
                seq_tie=705 + chk.id,
            ))

    events.sort(key=lambda e: e["_sort_key"], reverse=True)
    for e in events:
        e.pop("_sort_key", None)

    now_dt = datetime.utcnow()
    ref_start = order.created_at or order.order_date or now_dt
    age_days = max(0, (now_dt - ref_start).days)
    is_overdue = bool(
        order.expected_delivery_date
        and order.expected_delivery_date < now_dt
        and order.status not in (MasterOrderStatus.COMPLETED.value, MasterOrderStatus.CLOSED.value, MasterOrderStatus.CANCELLED.value)
    )
    summary = {
        "total_events": len(events),
        "status_changes": status_changes_cnt,
        "logistics_events": sum(1 for e in events if e["stream"] in ("LOGISTICS", "PROCUREMENT", "FITTING")),
        "finance_events": sum(1 for e in events if e["stream"] == "FINANCE"),
        "compliance_events": sum(1 for e in events if e["stream"] == "COMPLIANCE"),
        "age_days": age_days,
        "is_overdue": is_overdue,
        "last_event_title": events[0]["title"] if events else "No activity",
        "last_event_stream": events[0]["stream"] if events else "LIFECYCLE",
        "last_event_actor": events[0]["actor"] if events else "System",
        "last_event_at": events[0]["created_at"] if events else "—",
    }
    return events, summary


def _build_overall_timeline_data(org_id: int, all_orders: list):
    """Build org-wide live timeline activity stream and orderwise execution summary."""
    all_events = []
    order_rows = []
    today_str = datetime.utcnow().strftime("%d %b %Y")
    total_transitions = 0
    overdue_orders = 0

    for o in all_orders:
        evts, summ = _build_order_timeline_events(o)
        total_transitions += summ["status_changes"]
        if summ["is_overdue"]:
            overdue_orders += 1
        all_events.extend(evts)
        order_rows.append({
            "order_id": o.id,
            "order_num": o.master_order_number,
            "client": o.client_name,
            "title": o.order_title,
            "status": o.status,
            "order_date": o.order_date.strftime("%d %b %Y") if o.order_date else "—",
            "expected_delivery": o.expected_delivery_date.strftime("%d %b %Y") if o.expected_delivery_date else "Not Set",
            "age_days": summ["age_days"],
            "is_overdue": summ["is_overdue"],
            "total_events": summ["total_events"],
            "status_changes": summ["status_changes"],
            "last_event_title": summ["last_event_title"],
            "last_event_stream": summ["last_event_stream"],
            "last_event_actor": summ["last_event_actor"],
            "last_event_at": summ["last_event_at"],
        })

    all_events.sort(key=lambda e: e.get("iso_ts") or "", reverse=True)
    overall_timeline = all_events[:150]
    events_today = sum(1 for e in all_events if e.get("date_group") == today_str)

    kpis = {
        "total_events": len(all_events),
        "events_today": events_today,
        "status_transitions": total_transitions,
        "active_orders": len(all_orders),
        "overdue_orders": overdue_orders,
    }
    return overall_timeline, order_rows, kpis


def _build_order_timeline_breakdown(org_id: int, order_id: int):
    """Orderwise timeline breakdown for one Master Order inside Order Workplace."""
    order = (
        OrderMaster.query
        .filter(OrderMaster.id == order_id, OrderMaster.organization_id == org_id, OrderMaster.is_deleted.isnot(True))
        .first()
    )
    if not order:
        return None
    events, summary = _build_order_timeline_events(order)
    workplace_url, cockpit_url = _ow_safe_order_urls(order.id)
    return {
        "order": {
            "id": order.id,
            "master_order_number": order.master_order_number,
            "order_title": order.order_title,
            "client_name": order.client_name,
            "status": order.status,
            "order_date": order.order_date.strftime("%d %b %Y") if order.order_date else "—",
            "expected_delivery": order.expected_delivery_date.strftime("%d %b %Y") if order.expected_delivery_date else "Not Set",
            "workplace_url": workplace_url,
            "cockpit_url": cockpit_url,
        },
        "summary": summary,
        "events": events,
    }


def _build_overall_workplace_data(org_id: int, all_orders: list):
    """Build organization-wide datasets for Order Workplace's Overall Left Sidebar."""
    order_map = {o.id: o for o in all_orders}
    order_ids = list(order_map.keys())

    # 1. Overall Vendor Operations (Orderwise + Vendorwise)
    overall_orders_vendorwise = _build_orderwise_rows(org_id)
    all_vendors = (
        Vendor.query
        .filter(Vendor.organization_id == org_id, Vendor.is_deleted.isnot(True))
        .order_by(Vendor.company_name.asc())
        .all()
    )
    v_metrics = _build_vendor_metrics_map(org_id, [v.id for v in all_vendors])
    overall_vendors_rows = []
    for v in all_vendors:
        vm = v_metrics.get(v.id, {})
        overall_vendors_rows.append({
            "id": v.id,
            "company_name": v.company_name,
            "code": v.code,
            "category": v.category.name if v.category else "—",
            "contact_person": v.contact_person or "—",
            "phone": v.phone or "—",
            "city": v.city or "—",
            "gstin": v.gstin or "—",
            "status": v.status_display,
            "orders_count": vm.get("orders_count", 0),
            "items_count": vm.get("items_count", 0),
            "total_cost": vm.get("total_cost", 0.0),
            "profile_url": f"/vendors/{v.id}",
        })

    initial_ow_order_breakdown = (
        _build_order_vendor_breakdown(org_id, overall_orders_vendorwise[0]["id"])
        if overall_orders_vendorwise else None
    )
    initial_ow_vendor_breakdown = (
        _build_vendor_order_breakdown(org_id, overall_vendors_rows[0]["id"])
        if overall_vendors_rows else None
    )

    # 2. Overall Transport & Delivery (Orderwise + Driverwise)
    overall_orders_transportwise = _build_transport_orderwise_rows(org_id, all_orders)
    overall_drivers_rows = _build_driver_transport_rows(org_id)
    initial_ow_transport_order_breakdown = (
        _build_order_transport_breakdown(org_id, overall_orders_transportwise[0]["id"])
        if overall_orders_transportwise else None
    )
    initial_ow_transport_driver_breakdown = (
        _build_driver_transport_breakdown(org_id, overall_drivers_rows[0]["id"])
        if overall_drivers_rows else None
    )

    overall_deliveries = []
    if order_ids:
        cons_rows = (
            OrderConsignment.query
            .filter(OrderConsignment.organization_id == org_id, OrderConsignment.is_deleted == False, OrderConsignment.order_id.in_(order_ids))
            .order_by(OrderConsignment.id.desc())
            .limit(80)
            .all()
        )
        for c in cons_rows:
            o = order_map.get(c.order_id)
            drv_summary = None
            if c.driver_name:
                vtype = c.vehicle_type_name or (c.vehicle_type.display_name if getattr(c, "vehicle_type", None) else "")
                vno = c.vehicle_number or ""
                parts = [c.driver_name]
                if c.driver_contact:
                    parts.append(c.driver_contact)
                if vtype:
                    parts.append(vtype)
                if vno:
                    parts.append(vno)
                drv_summary = " | ".join(parts)
            overall_deliveries.append({
                "order_id": c.order_id,
                "order_num": o.master_order_number if o else f"ORD-{c.order_id}",
                "client": o.client_name if o else "—",
                "kind": "Inbound Consignment",
                "ref_num": c.consignment_number,
                "partner": drv_summary or c.transporter_name or "Transporter",
                "status": c.status,
                "date": c.dispatch_date.strftime("%d %b %Y") if c.dispatch_date else "—",
                "extra": c.lr_number or c.vehicle_number or "—",
            })
        delv_rows = (
            OrderDelivery.query
            .filter(OrderDelivery.organization_id == org_id, OrderDelivery.is_deleted == False, OrderDelivery.order_id.in_(order_ids))
            .order_by(OrderDelivery.id.desc())
            .limit(80)
            .all()
        )
        for d in delv_rows:
            o = order_map.get(d.order_id)
            overall_deliveries.append({
                "order_id": d.order_id,
                "order_num": o.master_order_number if o else f"ORD-{d.order_id}",
                "client": o.client_name if o else "—",
                "kind": "Customer Delivery",
                "ref_num": d.delivery_number,
                "partner": d.recipient_name or (o.client_name if o else "Customer"),
                "status": d.status,
                "date": d.delivery_date.strftime("%d %b %Y") if d.delivery_date else "—",
                "extra": d.challan_number or "—",
            })

    # 3. Overall Unloading & Fitting Visits
    overall_fittings = []
    if order_ids:
        fit_rows = (
            OrderFittingVisit.query
            .filter(OrderFittingVisit.organization_id == org_id, OrderFittingVisit.is_deleted == False, OrderFittingVisit.order_id.in_(order_ids))
            .order_by(OrderFittingVisit.scheduled_date.desc(), OrderFittingVisit.id.desc())
            .limit(80)
            .all()
        )
        for f in fit_rows:
            o = order_map.get(f.order_id)
            overall_fittings.append({
                "order_id": f.order_id,
                "order_num": o.master_order_number if o else f"ORD-{f.order_id}",
                "client": o.client_name if o else "—",
                "visit_number": f.visit_number,
                "technician": f.technician.name if f.technician else "Unassigned",
                "scheduled_date": f.scheduled_date.strftime("%d %b %Y") if f.scheduled_date else "—",
                "status": f.status,
                "signoff": "Signed Off" if f.client_signoff else "Pending",
            })

    # 4. Overall Payments (Orderwise, Customer Receivables, Vendor Payables) & Closure Summary
    (
        overall_payments,
        overall_payment_customers_rows,
        overall_payment_vendors_rows,
        payments_portfolio_kpis,
    ) = _build_overall_payment_data(org_id, all_orders)

    initial_ow_payment_order_breakdown = (
        _build_order_payment_breakdown(org_id, overall_payments[0]["order_id"])
        if overall_payments else None
    )
    initial_ow_payment_client_breakdown = (
        _build_client_payment_breakdown(org_id, overall_payment_customers_rows[0]["client_key"], all_orders)
        if overall_payment_customers_rows else None
    )
    initial_ow_payment_vendor_breakdown = (
        _build_vendor_payment_breakdown(org_id, overall_payment_vendors_rows[0]["vendor_id"])
        if overall_payment_vendors_rows else None
    )

    # 5. Overall Feedback & Compliance + Overall Timeline
    (
        overall_compliance_orders_rows,
        overall_feedback,
        overall_compliance_audit_rows,
        compliance_portfolio_kpis,
    ) = _build_overall_compliance_data(org_id, all_orders, order_map)

    fb_by_order = {}
    for fb_item in overall_feedback:
        fb_by_order.setdefault(fb_item["order_id"], []).append(fb_item)

    overall_closure = []
    closure_ready_cnt = 0
    closure_closed_cnt = 0
    closure_not_ready_cnt = 0
    for o in all_orders:
        cl_payload = OrderClosureService.get_closure_payload(
            org_id, o.id, order=o, feedback_entries=fb_by_order.get(o.id, [])
        )
        r_state = cl_payload["readiness_state"]
        if r_state == "CLOSED":
            closure_closed_cnt += 1
        elif r_state == "READY":
            closure_ready_cnt += 1
        elif r_state == "NOT_READY":
            closure_not_ready_cnt += 1
        overall_closure.append({
            "order_id": o.id,
            "order_num": o.master_order_number,
            "client": o.client_name,
            "title": o.order_title,
            "status": o.status,
            "delivery_status": o.delivery_status,
            "fitting_status": o.fitting_status,
            "cust_payment": o.customer_payment_status,
            "vend_payment": o.vendor_payment_status,
            "checked_count": cl_payload["checked_count"],
            "total_count": cl_payload["total_count"],
            "readiness_state": r_state,
            "readiness_label": cl_payload["readiness_label"],
            "closed_at": cl_payload.get("closed_at") or "—",
        })
    closure_portfolio_kpis = {
        "total_orders": len(overall_closure),
        "ready_count": closure_ready_cnt,
        "not_ready_count": closure_not_ready_cnt,
        "closed_count": closure_closed_cnt,
    }

    initial_ow_compliance_order_breakdown = (
        _build_order_compliance_breakdown(org_id, overall_compliance_orders_rows[0]["order_id"])
        if overall_compliance_orders_rows else None
    )

    (
        overall_timeline,
        overall_timeline_orders_rows,
        timeline_portfolio_kpis,
    ) = _build_overall_timeline_data(org_id, all_orders)

    initial_ow_timeline_order_breakdown = (
        _build_order_timeline_breakdown(org_id, overall_timeline_orders_rows[0]["order_id"])
        if overall_timeline_orders_rows else None
    )

    return {
        "overall_orders_vendorwise": overall_orders_vendorwise,
        "overall_vendors_rows": overall_vendors_rows,
        "initial_ow_order_breakdown": initial_ow_order_breakdown,
        "initial_ow_vendor_breakdown": initial_ow_vendor_breakdown,
        "overall_orders_transportwise": overall_orders_transportwise,
        "overall_drivers_rows": overall_drivers_rows,
        "initial_ow_transport_order_breakdown": initial_ow_transport_order_breakdown,
        "initial_ow_transport_driver_breakdown": initial_ow_transport_driver_breakdown,
        "overall_deliveries": overall_deliveries,
        "overall_fittings": overall_fittings,
        "overall_payments": overall_payments,
        "overall_payment_customers_rows": overall_payment_customers_rows,
        "overall_payment_vendors_rows": overall_payment_vendors_rows,
        "payments_portfolio_kpis": payments_portfolio_kpis,
        "initial_ow_payment_order_breakdown": initial_ow_payment_order_breakdown,
        "initial_ow_payment_client_breakdown": initial_ow_payment_client_breakdown,
        "initial_ow_payment_vendor_breakdown": initial_ow_payment_vendor_breakdown,
        "overall_compliance_orders_rows": overall_compliance_orders_rows,
        "overall_compliance_audit_rows": overall_compliance_audit_rows,
        "compliance_portfolio_kpis": compliance_portfolio_kpis,
        "initial_ow_compliance_order_breakdown": initial_ow_compliance_order_breakdown,
        "overall_feedback": overall_feedback,
        "overall_timeline": overall_timeline,
        "overall_timeline_orders_rows": overall_timeline_orders_rows,
        "timeline_portfolio_kpis": timeline_portfolio_kpis,
        "initial_ow_timeline_order_breakdown": initial_ow_timeline_order_breakdown,
        "overall_closure": overall_closure,
        "closure_portfolio_kpis": closure_portfolio_kpis,
        "overall_counts": {
            "orders": len(all_orders),
            "vendors": len(overall_vendors_rows),
            "delivery": len(overall_deliveries),
            "fitting": len(overall_fittings),
            "payments": len(overall_payments),
            "feedback": len(overall_feedback),
            "timeline": len(overall_timeline),
            "closure": len(overall_closure),
        },
    }


@orders_bp.route("/workplace", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def order_workplace():
    """Order Workplace: overall sidebar control center + individual selected order preview."""
    org_id = _get_org_id()
    scope = request.args.get("scope", "all").strip()
    status_filter = request.args.get("status", "").strip()
    search_query = request.args.get("q", "").strip()
    selected_order_id = request.args.get("order_id", type=int)

    res = OrderMasterService.list_orders(
        org_id=org_id,
        scope=scope or "all",
        status=status_filter or None,
        search_query=search_query or None,
        sort_by="newest",
        page=1,
        per_page=100,
    )

    register_rows = []
    for ord_obj in res.items:
        card = OrderMasterService.build_tracking_card_data(ord_obj)
        cust_city = ord_obj.customer.city if ord_obj.customer and getattr(ord_obj.customer, "city", None) else None
        lead_city = ord_obj.lead.city if ord_obj.lead and getattr(ord_obj.lead, "city", None) else None
        city = cust_city or lead_city or ord_obj.site_address or "—"
        register_rows.append({
            "id": ord_obj.id,
            "master_order_number": ord_obj.master_order_number,
            "customer_name": card.get("customer_name") or "—",
            "project_title": card.get("project_title") or ord_obj.order_title or "Order",
            "city": city,
            "order_value_formatted": card.get("order_value_formatted") or "₹0",
            "status": ord_obj.status,
            "status_label": ord_obj.status.replace("_", " ").title(),
            "expected_delivery_formatted": card.get("expected_delivery_formatted") or "Not Scheduled",
            "is_overdue": bool(card.get("is_overdue")),
        })

    selected_payload = None
    if selected_order_id:
        try:
            selected_payload = _build_workplace_order_payload(org_id, selected_order_id)
        except OMSError:
            selected_order_id = None

    if selected_payload is None and register_rows:
        selected_order_id = register_rows[0]["id"]
        try:
            selected_payload = _build_workplace_order_payload(org_id, selected_order_id)
        except OMSError:
            selected_payload = None

    all_org_orders = (
        OrderMaster.query
        .filter(OrderMaster.organization_id == org_id, OrderMaster.is_deleted.isnot(True))
        .order_by(OrderMaster.created_at.desc(), OrderMaster.id.desc())
        .all()
    )
    overall_ctx = _build_overall_workplace_data(org_id, all_org_orders)

    project_managers = (
        Employee.query.filter_by(organization_id=org_id)
        .filter(Employee.is_deleted.isnot(True))
        .order_by(Employee.name.asc())
        .all()
    )

    active_drivers = DriverService.list_drivers(org_id=org_id, active_only=True, per_page=200)["drivers"]

    return render_template(
        "orders/workplace.html",
        register_rows=register_rows,
        total_orders=res.total,
        selected_order_id=selected_order_id,
        selected_payload=selected_payload,
        scope=scope,
        status_filter=status_filter,
        search_query=search_query,
        master_statuses=[s.value for s in MasterOrderStatus],
        project_managers=project_managers,
        active_drivers=active_drivers,
        **overall_ctx,
    )


@orders_bp.route("/<int:order_id>/assign-driver", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def assign_order_driver(order_id: int):
    """Assign or reassign a registered active driver to an OMS order / consignment."""
    org_id = _get_org_id()
    actor_id = _get_actor_id()
    wants_json = request.is_json or "application/json" in (request.headers.get("Accept") or "")
    data = request.get_json(silent=True) if request.is_json else request.form

    try:
        result = DriverService.assign_driver_to_order(
            org_id=org_id,
            order_id=order_id,
            driver_id=data.get("driver_id"),
            driver_vehicle_id=data.get("driver_vehicle_id"),
            consignment_id=data.get("consignment_id") or None,
            remarks=data.get("remarks"),
            transporter_name=data.get("transporter_name"),
            pickup_location=data.get("pickup_location"),
            actor_id=actor_id,
        )
        db.session.commit()
        action_word = "reassigned" if result["action"] == "REASSIGNED" else "assigned"
        msg = f"Driver {result['driver']['driver_name']} {action_word} successfully."
        if wants_json:
            return jsonify({
                "success": True,
                "message": msg,
                "action": result["action"],
                "driver": result["driver"],
                "payload": _build_workplace_order_payload(org_id, order_id),
            })
        flash(msg, "order_success")
    except OMSTenantIsolationError as e:
        db.session.rollback()
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 404
        flash(str(e), "order_error")
    except OMSError as e:
        db.session.rollback()
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(str(e), "order_error")
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed assigning driver to order")
        if wants_json:
            return jsonify({"success": False, "error": "Failed to assign driver."}), 500
        flash("Failed to assign driver.", "order_error")

    return redirect(url_for("orders.order_workplace", order_id=order_id))


@orders_bp.route("/api/<int:order_id>/workplace-preview", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def api_workplace_order_preview(order_id: int):
    """Fetch tenant-isolated live brief and section data for Order Workplace preview."""
    org_id = _get_org_id()
    try:
        payload = _build_workplace_order_payload(org_id, order_id)
        return jsonify({"success": True, "payload": payload})
    except OMSError as e:
        return jsonify({"success": False, "error": str(e)}), 404


@orders_bp.route("/api/workplace/vendor-order/<int:order_id>", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def api_workplace_vendor_order_breakdown(order_id: int):
    """Orderwise breakdown (vendors & products for an order) inside Order Workplace."""
    org_id = _get_org_id()
    payload = _build_order_vendor_breakdown(org_id, order_id)
    if not payload:
        return jsonify({"success": False, "error": "Order not found."}), 404
    return jsonify({"success": True, "payload": payload})


@orders_bp.route("/api/workplace/vendor/<int:vendor_id>", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def api_workplace_vendor_breakdown(vendor_id: int):
    """Vendorwise breakdown (orders & products for a vendor) inside Order Workplace."""
    org_id = _get_org_id()
    payload = _build_vendor_order_breakdown(org_id, vendor_id)
    if not payload:
        return jsonify({"success": False, "error": "Vendor not found."}), 404
    return jsonify({"success": True, "payload": payload})


@orders_bp.route("/api/workplace/transport-order/<int:order_id>", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def api_workplace_transport_order_breakdown(order_id: int):
    """Orderwise transport & driver breakdown for a given Master Order inside Order Workplace."""
    org_id = _get_org_id()
    payload = _build_order_transport_breakdown(org_id, order_id)
    if not payload:
        return jsonify({"success": False, "error": "Order not found."}), 404
    return jsonify({"success": True, "payload": payload})


@orders_bp.route("/api/workplace/transport-driver/<int:driver_id>", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def api_workplace_transport_driver_breakdown(driver_id: int):
    """Driverwise breakdown (orders & consignments linked to a driver) inside Order Workplace."""
    org_id = _get_org_id()
    payload = _build_driver_transport_breakdown(org_id, driver_id)
    if not payload:
        return jsonify({"success": False, "error": "Driver not found."}), 404
    return jsonify({"success": True, "payload": payload})


@orders_bp.route("/api/workplace/payment-order/<int:order_id>", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def api_workplace_payment_order_breakdown(order_id: int):
    """Orderwise financial, customer allocation, and vendor payable breakdown."""
    org_id = _get_org_id()
    payload = _build_order_payment_breakdown(org_id, order_id)
    if not payload:
        return jsonify({"success": False, "error": "Order not found."}), 404
    return jsonify({"success": True, "payload": payload})


@orders_bp.route("/api/workplace/payment-client", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def api_workplace_payment_client_breakdown():
    """Customer/Lead account receivable breakdown across linked orders."""
    org_id = _get_org_id()
    client_key = (request.args.get("key") or "").strip()
    payload = _build_client_payment_breakdown(org_id, client_key)
    if not payload:
        return jsonify({"success": False, "error": "Customer ledger not found."}), 404
    return jsonify({"success": True, "payload": payload})


@orders_bp.route("/api/workplace/payment-vendor/<int:vendor_id>", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def api_workplace_payment_vendor_breakdown(vendor_id: int):
    """Vendor AP bills & disbursements breakdown across orders."""
    org_id = _get_org_id()
    payload = _build_vendor_payment_breakdown(org_id, vendor_id)
    if not payload:
        return jsonify({"success": False, "error": "Vendor not found."}), 404
    return jsonify({"success": True, "payload": payload})


@orders_bp.route("/<int:order_id>/payments/quick-receive", methods=["POST"])
@orders_bp.route("/<int:order_id>/payments/collect", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def quick_receive_order_payment(order_id: int):
    """Record a received customer payment collection and link it to this order."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1
    wants_json = request.is_json or (request.headers.get("X-Requested-With") == "XMLHttpRequest")
    data = request.get_json(silent=True) if request.is_json else request.form

    order = OrderMaster.query.filter_by(id=order_id, organization_id=org_id, is_deleted=False).first()
    if not order:
        if wants_json:
            return jsonify({"success": False, "error": "Order not found."}), 404
        abort(404)

    def _redirect_target():
        ret_tab = (data.get("return_tab") or "tabCommercial").strip()
        base_url = url_for("orders.detail_order", order_id=order_id)
        return base_url if ret_tab == "profile" else f"{base_url}#tabCommercial"

    def _fail(msg: str, status: int = 400):
        if wants_json:
            return jsonify({"success": False, "error": msg}), status
        flash(msg, "order_error")
        return redirect(_redirect_target())

    try:
        amt = Decimal(str(data.get("amount") or "0"))
    except Exception:
        return _fail("Invalid payment amount.")
    if amt <= Decimal("0.00"):
        return _fail("Payment amount must be greater than 0.")

    payment_mode = str(data.get("payment_mode") or "Bank Transfer")
    alloc_type = str(data.get("allocation_type") or OrderPaymentAllocationType.DIRECT_PAYMENT.value).strip()
    txn_ref = (data.get("transaction_reference") or "").strip() or None
    notes = (data.get("notes") or "").strip() or None

    try:
        pay_rec = OrderMasterService.create_received_payment_record(
            org_id=org_id,
            order=order,
            amount=amt,
            payment_mode=payment_mode,
            transaction_reference=txn_ref,
            notes=notes,
            actor_id=actor_id,
            user_id=getattr(current_user, "id", None),
        )
        alloc = FinancialReconciliationService.allocate_customer_payment(
            org_id=org_id,
            order_id=order_id,
            payment_id=pay_rec.id,
            allocated_amount=amt,
            allocation_type=alloc_type,
            notes=notes,
            actor_id=actor_id,
        )
        db.session.commit()
        if wants_json:
            return jsonify({
                "success": True,
                "payment_id": pay_rec.id,
                "payment_number": pay_rec.payment_number,
                "allocation_id": alloc.id,
                "message": f"Payment {pay_rec.payment_number} collected and recorded.",
                "payload": _build_workplace_order_payload(org_id, order_id),
            })
        flash(f"Payment {pay_rec.payment_number} (₹{pay_rec.amount:,.2f}) collected and recorded.", "order_success")
        return redirect(_redirect_target())
    except OMSError as e:
        db.session.rollback()
        return _fail(str(e))
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed customer payment collection")
        return _fail("Failed to record customer payment.", 500)


@orders_bp.route("/api/workplace/compliance-order/<int:order_id>", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def api_workplace_compliance_order_breakdown(order_id: int):
    """Orderwise Compliance scorecard, documents, feedback & remarks breakdown."""
    org_id = _get_org_id()
    payload = _build_order_compliance_breakdown(org_id, order_id)
    if not payload:
        return jsonify({"success": False, "error": "Order not found."}), 404
    return jsonify({"success": True, "payload": payload})


@orders_bp.route("/<int:order_id>/feedback-compliance", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def create_order_feedback_compliance(order_id: int):
    """Create a structured feedback, complaint, or compliance check entry on an order."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1
    data = request.get_json(silent=True) if request.is_json else request.form

    try:
        entry = FeedbackComplianceService.create_entry(
            org_id=org_id,
            order_id=order_id,
            entry_type=data.get("entry_type", "CUSTOMER_FEEDBACK"),
            category=data.get("category", "GENERAL"),
            rating=data.get("rating"),
            severity=data.get("severity", "MEDIUM"),
            compliance_status=data.get("compliance_status"),
            subject=data.get("subject", ""),
            details=data.get("details", ""),
            reported_by_name=data.get("reported_by_name"),
            actor_id=actor_id,
        )
        db.session.commit()
        return jsonify({
            "success": True,
            "entry": FeedbackComplianceService._serialize_entry(entry),
            "message": "Feedback / Compliance entry logged.",
            "payload": _build_workplace_order_payload(org_id, order_id),
        })
    except OMSTenantIsolationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 404
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed creating order feedback/compliance entry")
        return jsonify({"success": False, "error": "Failed to save feedback & compliance entry."}), 500


@orders_bp.route("/api/workplace/feedback/<int:entry_id>/status", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def update_order_feedback_status(entry_id: int):
    """Update resolution/verification status on a structured feedback/compliance entry."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1
    data = request.get_json(silent=True) if request.is_json else request.form

    try:
        entry = FeedbackComplianceService.update_entry_status(
            org_id=org_id,
            entry_id=entry_id,
            new_status=data.get("compliance_status", "RESOLVED"),
            resolution_notes=data.get("resolution_notes"),
            actor_id=actor_id,
        )
        db.session.commit()
        return jsonify({
            "success": True,
            "entry": FeedbackComplianceService._serialize_entry(entry),
            "order_id": entry.order_id,
            "message": f"Entry marked as {entry.compliance_status}.",
            "payload": _build_workplace_order_payload(org_id, entry.order_id),
        })
    except OMSTenantIsolationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 404
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed updating feedback/compliance entry status")
        return jsonify({"success": False, "error": "Failed to update compliance status."}), 500


@orders_bp.route("/api/workplace/timeline-order/<int:order_id>", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def api_workplace_timeline_order_breakdown(order_id: int):
    """Orderwise multi-stream timeline & audit breakdown for a Master Order."""
    org_id = _get_org_id()
    payload = _build_order_timeline_breakdown(org_id, order_id)
    if not payload:
        return jsonify({"success": False, "error": "Order not found."}), 404
    return jsonify({"success": True, "payload": payload})


@orders_bp.route("/<int:order_id>/closure-checklist/save", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def save_order_closure_checklist(order_id: int):
    """Save interactive 8-point Order Closure Checklist selections in Order Workplace."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1
    data = request.get_json(silent=True) if request.is_json else request.form
    checks = data.get("checks") if isinstance(data, dict) and isinstance(data.get("checks"), dict) else data
    remarks = data.get("closure_remarks") if hasattr(data, "get") else None

    try:
        OrderClosureService.save_checklist(
            org_id=org_id,
            order_id=order_id,
            checks_data=checks or {},
            closure_remarks=remarks,
            actor_id=actor_id,
        )
        db.session.commit()
        return jsonify({
            "success": True,
            "message": "Order closure checklist saved.",
            "payload": _build_workplace_order_payload(org_id, order_id),
        })
    except OMSTenantIsolationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 404
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed saving order closure checklist")
        return jsonify({"success": False, "error": "Failed to save order closure checklist."}), 500


@orders_bp.route("/<int:order_id>/closure-checklist/sync", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def sync_order_closure_checklist(order_id: int):
    """Re-evaluate and sync checklist items from live CRM delivery, fitting, payment, and compliance state."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1
    try:
        OrderClosureService.sync_from_crm(org_id=org_id, order_id=order_id, actor_id=actor_id)
        db.session.commit()
        return jsonify({
            "success": True,
            "message": "Checklist synced from live CRM records.",
            "payload": _build_workplace_order_payload(org_id, order_id),
        })
    except OMSTenantIsolationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 404
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed syncing order closure checklist")
        return jsonify({"success": False, "error": "Failed to sync checklist from CRM."}), 500


@orders_bp.route("/<int:order_id>/closure-checklist/close", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def close_order_via_checklist(order_id: int):
    """Verify all 8 Order Closure Checklist checks are satisfied and close the Master Order."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1
    data = request.get_json(silent=True) if request.is_json else request.form
    checks = data.get("checks") if isinstance(data, dict) and isinstance(data.get("checks"), dict) else None
    remarks = data.get("closure_remarks") if hasattr(data, "get") else None

    try:
        order = OrderClosureService.close_order_with_checklist(
            org_id=org_id,
            order_id=order_id,
            checks_data=checks,
            closure_remarks=remarks,
            actor_id=actor_id,
        )
        db.session.commit()
        return jsonify({
            "success": True,
            "status": order.status,
            "message": f"Order {order.master_order_number} closed successfully.",
            "payload": _build_workplace_order_payload(org_id, order_id),
        })
    except OMSTenantIsolationError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 404
    except OMSError as e:
        db.session.rollback()
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Failed closing order via checklist")
        return jsonify({"success": False, "error": "Failed to close order."}), 500


@orders_bp.route("/api/leads/<int:lead_id>/confirm-to-order", methods=["POST"])
@login_required
def confirm_lead_to_order(lead_id: int):
    """
    Idempotent integration endpoint: Converts confirmed Lead into an OMS Master Order.
    Can be invoked by Lead Management upon reaching 'Order Confirmed'.
    """
    org_id = _get_org_id()
    actor_id = _get_employee_id()
    data = request.get_json(silent=True) or {}

    try:
        order = OrderMasterService.create_order_from_confirmed_lead(
            org_id=org_id,
            lead_id=lead_id,
            actor_id=actor_id,
            quotation_id=data.get("quotation_id"),
            project_id=data.get("project_id"),
            order_title=data.get("order_title"),
            notes=data.get("notes"),
            items_data=data.get("items"),
            selected_vendor_ids=data.get("selected_vendor_ids"),
            is_explicit_confirmation=data.get("is_explicit_confirmation", True),
        )
        return jsonify({
            "success": True,
            "order_id": order.id,
            "master_order_number": order.master_order_number,
            "status": order.status,
            "lead_id": order.lead_id,
            "customer_id": order.customer_id,
            "message": f"Master Order {order.master_order_number} successfully initialized from Lead #{lead_id}.",
        }), 200
    except (OMSValidationError, OMSTenantIsolationError) as e:
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception as e:
        logger.exception(f"Unexpected error in confirm_lead_to_order for lead #{lead_id}: {e}")
        return jsonify({"success": False, "error": "Internal server error."}), 500



def _generate_vendor_code(org_id: int) -> str:
    """Generate next sequential VEN-XXXXX code per tenant."""
    last = (
        Vendor.query
        .filter_by(organization_id=org_id)
        .order_by(Vendor.id.desc())
        .first()
    )
    next_seq = (last.id + 1) if last else 1
    return f"VEN-{next_seq:05d}"


# ── LIVE AJAX APIS FOR CUSTOMER & VENDOR ONBOARDING ─────────────────────────

def _safe_customer_url(cust_id):
    try:
        return url_for("customers.view_customer", customer_id=cust_id)
    except Exception:
        return f"/customers/{cust_id}"


def _safe_lead_url(lead_id):
    try:
        return url_for("leads.view_lead", lead_id=lead_id)
    except Exception:
        return f"/lead/{lead_id}"


def _safe_vendor_url(vendor_id):
    try:
        return url_for("vendors.vendor_detail", vendor_id=vendor_id)
    except Exception:
        return f"/vendors/{vendor_id}"


@orders_bp.route("/api/leads/search", methods=["GET"])
@login_required
def api_search_leads():
    """Live search leads by name, company, phone, email, or city within tenant."""
    org_id = _get_org_id()
    q = request.args.get("q", "").strip()
    query = Lead.query.filter_by(organization_id=org_id, is_deleted=False)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                Lead.name.ilike(like),
                Lead.company.ilike(like),
                Lead.phone_number.ilike(like),
                Lead.email.ilike(like),
                Lead.city.ilike(like),
                Lead.gst_number.ilike(like),
            )
        )
    limit = request.args.get("limit", 100, type=int)
    leads = query.order_by(Lead.name.asc()).limit(min(limit, 200)).all()
    results = [
        {
            "id": l.id,
            "name": l.name,
            "company": l.company or "",
            "phone_number": l.phone_number or "",
            "email": l.email or "",
            "city": l.city or "",
            "address": l.address or "",
            "state": l.state or "",
            "pincode": l.pincode or "",
            "gst_number": l.gst_number or "",
            "status": l.status.value if hasattr(l.status, "value") else str(l.status or ""),
        }
        for l in leads
    ]
    return jsonify({"success": True, "results": results})


@orders_bp.route("/api/leads/<int:lead_id>", methods=["GET"])
@login_required
def api_get_lead_detail(lead_id: int):
    """Fetch complete saved lead details and detect whether already associated with a Customer."""
    org_id = _get_org_id()
    try:
        l = Lead.query.filter_by(id=lead_id, organization_id=org_id, is_deleted=False).first()
        if not l:
            return jsonify({"success": False, "error": f"Lead #{lead_id} not found."}), 404

        detected_cust = detect_lead_customer(org_id, l)
        match_reason = None
        if detected_cust:
            if getattr(detected_cust, "lead_id", None) == l.id or getattr(l, "converted_customer", None) == detected_cust:
                match_reason = "Direct Lead Conversion Record"
            else:
                l_phone = "".join(filter(str.isdigit, str(getattr(l, "phone_number", "") or "")))
                c_phone = "".join(filter(str.isdigit, str(getattr(detected_cust, "phone_number", "") or "")))
                if len(l_phone) >= 10 and len(c_phone) >= 10 and l_phone[-10:] == c_phone[-10:]:
                    match_reason = "Matching Verified Mobile Number"
                else:
                    match_reason = "Matching Verified Email"

        return jsonify({
            "success": True,
            "lead": {
                "id": l.id,
                "name": l.name,
                "company": l.company or "",
                "phone_number": l.phone_number or "",
                "email": l.email or "",
                "address": l.address or "",
                "billing_address": l.address or "",
                "shipping_address": l.address or "",
                "site_address": l.address or "",
                "city": l.city or "",
                "state": l.state or "",
                "pincode": l.pincode or "",
                "gst_number": l.gst_number or "",
                "status": l.status.value if hasattr(l.status, "value") else str(l.status or ""),
                "notes": l.notes or "",
                "profile_url": _safe_lead_url(l.id),
            },
            "is_already_customer": bool(detected_cust),
            "associated_customer": {
                "id": detected_cust.id,
                "name": detected_cust.name,
                "company": detected_cust.company or "",
                "phone_number": detected_cust.phone_number or "",
                "email": detected_cust.email or "",
                "match_reason": match_reason,
                "profile_url": _safe_customer_url(detected_cust.id),
            } if detected_cust else None,
        })
    except Exception as e:
        current_app.logger.exception(f"Error retrieving lead #{lead_id} details")
        return jsonify({"success": False, "error": f"Failed to load lead details: {str(e)}"}), 500


@orders_bp.route("/api/customers/search", methods=["GET"])
@login_required
def api_search_customers():
    """Live search customers by name, company, phone, email, or ID within tenant."""
    org_id = _get_org_id()
    q = request.args.get("q", "").strip()
    query = Customer.query.filter_by(organization_id=org_id, is_deleted=False)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                Customer.name.ilike(like),
                Customer.company.ilike(like),
                Customer.phone_number.ilike(like),
                Customer.email.ilike(like),
                Customer.city.ilike(like),
                Customer.gst_number.ilike(like),
            )
        )
    limit = request.args.get("limit", 100, type=int)
    customers = query.order_by(Customer.name.asc()).limit(min(limit, 200)).all()
    results = [
        {
            "id": c.id,
            "name": c.name,
            "company": c.company or "",
            "phone_number": c.phone_number or "",
            "email": c.email or "",
            "city": c.city or "",
            "address": c.address or "",
            "state": c.state or "",
            "pincode": c.pincode or "",
            "gst_number": c.gst_number or "",
            "gst_status": c.gst_status or "",
            "business_type": c.business_type or "",
            "notes": c.notes or "",
        }
        for c in customers
    ]
    return jsonify({"success": True, "results": results})


@orders_bp.route("/api/customers/<int:customer_id>", methods=["GET"])
@login_required
def api_get_customer_detail(customer_id: int):
    """Fetch complete saved customer details for auto-populating order fields."""
    org_id = _get_org_id()
    c = Customer.query.filter_by(id=customer_id, organization_id=org_id, is_deleted=False).first()
    if not c:
        return jsonify({"success": False, "error": f"Customer #{customer_id} not found."}), 404

    return jsonify({
        "success": True,
        "customer": {
            "id": c.id,
            "name": c.name,
            "company": c.company or "",
            "phone_number": c.phone_number or "",
            "email": c.email or "",
            "address": c.address or "",
            "billing_address": c.address or "",
            "shipping_address": c.address or "",
            "site_address": c.address or "",
            "city": c.city or "",
            "state": c.state or "",
            "pincode": c.pincode or "",
            "business_type": c.business_type or "",
            "gst_status": c.gst_status or "",
            "gst_number": c.gst_number or "",
            "notes": c.notes or "",
            "profile_url": _safe_customer_url(c.id),
        }
    })


@orders_bp.route("/api/customers/inline", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def api_create_customer_inline():
    """Inline customer creation within the Master Order form."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1
    data = request.get_json() if request.is_json else request.form

    name = data.get("name", "").strip()
    email = data.get("email", "").strip()
    raw_phone = data.get("phone_number", "")
    phone_number = re.sub(r"\D", "", str(raw_phone))

    if not name:
        msg = "Customer name is required."
        return jsonify({"success": False, "error": msg, "message": msg}), 400
    if not phone_number or len(phone_number) != 10:
        msg = "Valid 10-digit mobile number is required."
        return jsonify({"success": False, "error": msg, "message": msg}), 400
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        msg = "A valid email address is required."
        return jsonify({"success": False, "error": msg, "message": msg}), 400

    # Duplicate checks in tenant
    existing_phone = Customer.query.filter_by(phone_number=phone_number, organization_id=org_id, is_deleted=False).first()
    if existing_phone:
        msg = f"Customer with phone '{phone_number}' already exists: '{existing_phone.name}'."
        return jsonify({"success": False, "error": msg, "message": msg}), 409

    if email:
        existing_email = Customer.query.filter_by(email=email, organization_id=org_id, is_deleted=False).first()
        if existing_email:
            msg = f"Customer with email '{email}' already exists: '{existing_email.name}'."
            return jsonify({"success": False, "error": msg, "message": msg}), 409

    gst_num = data.get("gst_number", "").strip().upper() or None
    billing_addr = data.get("billing_address") or data.get("address", "").strip() or None

    new_cust = Customer(
        name=name,
        company=data.get("company", "").strip() or None,
        phone_number=phone_number,
        email=email,
        address=billing_addr,
        city=canonicalize_city_name(data.get("city", "")),
        state=data.get("state", "").strip() or None,
        pincode=data.get("pincode", "").strip() or None,
        business_type=data.get("business_type", "").strip() or None,
        gst_status=data.get("gst_status", "").strip() or None,
        gst_number=gst_num,
        notes=data.get("notes", "").strip() or None,
        organization_id=org_id,
        created_by=actor_id,
    )
    db.session.add(new_cust)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": f"Customer '{new_cust.name}' created successfully.",
        "customer": {
            "id": new_cust.id,
            "name": new_cust.name,
            "company": new_cust.company or "",
            "phone_number": new_cust.phone_number,
            "email": new_cust.email,
            "address": new_cust.address or "",
            "billing_address": new_cust.address or "",
            "shipping_address": new_cust.address or "",
            "site_address": new_cust.address or "",
            "city": new_cust.city or "",
            "state": new_cust.state or "",
            "pincode": new_cust.pincode or "",
            "gst_number": new_cust.gst_number or "",
            "gst_status": new_cust.gst_status or "",
            "business_type": new_cust.business_type or "",
            "profile_url": _safe_customer_url(new_cust.id),
        }
    }), 201


@orders_bp.route("/api/leads/inline", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def api_create_lead_inline():
    """Inline Lead creation within the Master Order form."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1
    data = request.get_json() if request.is_json else request.form

    name = data.get("name", "").strip()
    email = data.get("email", "").strip() or None
    raw_phone = data.get("phone_number", "")
    phone_digits = re.sub(r"\D", "", str(raw_phone))
    if len(phone_digits) == 12 and phone_digits.startswith("91"):
        phone_digits = phone_digits[2:]
    phone_number = phone_digits or None

    if not name:
        msg = "Lead name is required."
        return jsonify({"success": False, "error": msg, "message": msg}), 400
    if not phone_number and not email:
        msg = "Please provide at least a Phone Number or Email."
        return jsonify({"success": False, "error": msg, "message": msg}), 400
    if phone_number and len(phone_number) != 10:
        msg = "Phone number must be exactly 10 digits."
        return jsonify({"success": False, "error": msg, "message": msg}), 400
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        msg = "A valid email address is required."
        return jsonify({"success": False, "error": msg, "message": msg}), 400

    # Duplicate checks in tenant (active leads)
    if phone_number:
        existing_phone = Lead.query.filter_by(phone_number=phone_number, organization_id=org_id, is_deleted=False).first()
        if existing_phone:
            msg = f"A lead with phone '{phone_number}' already exists in your organization: '{existing_phone.name}'."
            return jsonify({"success": False, "error": msg, "message": msg}), 409

    if email:
        existing_email = Lead.query.filter_by(email=email, organization_id=org_id, is_deleted=False).first()
        if existing_email:
            msg = f"A lead with email '{email}' already exists in your organization: '{existing_email.name}'."
            return jsonify({"success": False, "error": msg, "message": msg}), 409

    source_val = data.get("source", "Other")
    source_map = {e.value: e for e in LeadSource}
    lead_source = source_map.get(source_val, LeadSource.OTHER)

    status_val = data.get("status", "New")
    status_map = {e.value: e for e in LeadStatus}
    lead_status = status_map.get(status_val, LeadStatus.NEW)

    gst_num = data.get("gst_number", "").strip().upper() or None
    addr = data.get("address", "").strip() or None

    new_lead = Lead(
        name=name,
        company=data.get("company", "").strip() or None,
        phone_number=phone_number,
        email=email,
        address=addr,
        city=canonicalize_city_name(data.get("city", "")),
        state=data.get("state", "").strip() or None,
        pincode=data.get("pincode", "").strip() or None,
        gst_number=gst_num,
        notes=data.get("notes", "").strip() or None,
        source=lead_source,
        status=lead_status,
        organization_id=org_id,
        created_by=actor_id,
    )
    db.session.add(new_lead)
    db.session.commit()

    # Detect if this new lead matches an existing Customer in the CRM
    detected_cust = detect_lead_customer(org_id, new_lead)
    match_reason = None
    if detected_cust:
        match_reason = "Matching Verified Mobile Number or Email"

    return jsonify({
        "success": True,
        "message": f"Lead '{new_lead.name}' created successfully.",
        "lead": {
            "id": new_lead.id,
            "name": new_lead.name,
            "company": new_lead.company or "",
            "phone_number": new_lead.phone_number or "",
            "email": new_lead.email or "",
            "address": new_lead.address or "",
            "billing_address": new_lead.address or "",
            "shipping_address": new_lead.address or "",
            "site_address": new_lead.address or "",
            "city": new_lead.city or "",
            "state": new_lead.state or "",
            "pincode": new_lead.pincode or "",
            "gst_number": new_lead.gst_number or "",
            "status": new_lead.status.value if hasattr(new_lead.status, "value") else str(new_lead.status or ""),
            "notes": new_lead.notes or "",
            "profile_url": _safe_lead_url(new_lead.id),
        },
        "is_already_customer": bool(detected_cust),
        "associated_customer": {
            "id": detected_cust.id,
            "name": detected_cust.name,
            "company": detected_cust.company or "",
            "phone_number": detected_cust.phone_number or "",
            "email": detected_cust.email or "",
            "match_reason": match_reason,
            "profile_url": _safe_customer_url(detected_cust.id),
        } if detected_cust else None,
    }), 201


@orders_bp.route("/api/vendors/search", methods=["GET"])
@login_required
def api_search_vendors():
    """Live search vendors by company name, code, contact, phone, email, GSTIN, city."""
    org_id = _get_org_id()
    q = request.args.get("q", "").strip()
    query = Vendor.query.filter_by(organization_id=org_id, is_deleted=False)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                Vendor.company_name.ilike(like),
                Vendor.legal_name.ilike(like),
                Vendor.code.ilike(like),
                Vendor.contact_person.ilike(like),
                Vendor.phone.ilike(like),
                Vendor.email.ilike(like),
                Vendor.gstin.ilike(like),
                Vendor.city.ilike(like),
                Vendor.products_services.ilike(like),
            )
        )
    limit = request.args.get("limit", 100, type=int)
    vendors = query.order_by(Vendor.company_name.asc()).limit(min(limit, 200)).all()
    results = [
        {
            "id": v.id,
            "code": v.code,
            "company_name": v.company_name,
            "contact_person": v.contact_person or "",
            "phone": v.phone or "",
            "email": v.email or "",
            "city": v.city or "",
            "gstin": v.gstin or "",
            "category": v.category.name if v.category else "",
            "status": v.status_display,
        }
        for v in vendors
    ]
    return jsonify({"success": True, "results": results})


@orders_bp.route("/api/vendors/<int:vendor_id>", methods=["GET"])
@login_required
def api_get_vendor_detail(vendor_id: int):
    """Fetch complete saved vendor details for displaying in the order selection."""
    org_id = _get_org_id()
    v = Vendor.query.filter_by(id=vendor_id, organization_id=org_id, is_deleted=False).first()
    if not v:
        return jsonify({"success": False, "error": f"Vendor #{vendor_id} not found."}), 404

    is_privileged = (current_user.is_authenticated and current_user.role and current_user.role.value in ["admin", "manager"])
    if is_privileged:
        bank_data = {
            "bank_name": v.bank_name or "",
            "bank_account_no": v.bank_account_no or "",
            "bank_ifsc": v.bank_ifsc or "",
        }
    else:
        bank_data = {
            "bank_name": "••••••••" if v.bank_name else "",
            "bank_account_no": "••••••••" if v.bank_account_no else "",
            "bank_ifsc": "••••••••" if v.bank_ifsc else "",
        }

    return jsonify({
        "success": True,
        "vendor": {
            "id": v.id,
            "code": v.code,
            "company_name": v.company_name,
            "legal_name": v.legal_name or "",
            "category_id": v.category_id,
            "category": v.category.name if v.category else "",
            "contact_person": v.contact_person or "",
            "designation": v.designation or "",
            "phone": v.phone or "",
            "alt_phone": v.alt_phone or "",
            "email": v.email or "",
            "website": v.website or "",
            "gstin": v.gstin or "",
            "pan": v.pan or "",
            "business_type": v.business_type.value if v.business_type else "",
            "address": v.address or "",
            "city": v.city or "",
            "state": v.state or "",
            "pincode": v.pincode or "",
            "country": v.country or "India",
            "warehouse_address": v.warehouse_address or "",
            "payment_terms": v.payment_terms.value if v.payment_terms else "",
            "notes": v.notes or "",
            "profile_url": _safe_vendor_url(v.id),
            **bank_data,
        }
    })


@orders_bp.route("/api/vendors/inline", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def api_create_vendor_inline():
    """Inline vendor creation within the Master Order form."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1
    data = request.get_json() if request.is_json else request.form

    company_name = data.get("company_name", "").strip()
    if not company_name:
        msg = "Vendor / Business Name is required."
        return jsonify({"success": False, "error": msg, "message": msg}), 400

    existing = Vendor.query.filter_by(organization_id=org_id, company_name=company_name, is_deleted=False).first()
    if existing:
        msg = f"Vendor '{company_name}' already exists ({existing.code})."
        return jsonify({"success": False, "error": msg, "message": msg}), 409

    code = _generate_vendor_code(org_id)
    btype_val = data.get("business_type", "")
    btype_map = {e.value: e for e in VendorBusinessType}
    pt_val = data.get("payment_terms", "")
    pt_map = {e.value: e for e in VendorPaymentTerms}

    cat_id = data.get("category_id")
    if cat_id:
        try:
            cat_id = int(cat_id)
            c_check = VendorCategory.query.filter_by(id=cat_id, organization_id=org_id).first()
            if not c_check:
                cat_id = None
        except (ValueError, TypeError):
            cat_id = None

    is_privileged = (current_user.is_authenticated and current_user.role and current_user.role.value in ["admin", "manager"])
    bank_name = data.get("bank_name", "").strip() or None if is_privileged else None
    bank_account_no = data.get("bank_account_no", "").strip() or None if is_privileged else None
    bank_ifsc = data.get("bank_ifsc", "").strip().upper() or None if is_privileged else None

    new_vend = Vendor(
        code=code,
        company_name=company_name,
        legal_name=data.get("legal_name", "").strip() or None,
        category_id=cat_id,
        products_services=data.get("products_services", "").strip() or None,
        contact_person=data.get("contact_person", "").strip() or None,
        designation=data.get("designation", "").strip() or None,
        phone=data.get("phone", "").strip() or None,
        alt_phone=data.get("alt_phone", "").strip() or None,
        email=data.get("email", "").strip() or None,
        website=data.get("website", "").strip() or None,
        gstin=data.get("gstin", "").strip().upper() or None,
        pan=data.get("pan", "").strip().upper() or None,
        business_type=btype_map.get(btype_val),
        address=data.get("address", "").strip() or None,
        city=canonicalize_city_name(data.get("city", "")),
        state=data.get("state", "").strip() or None,
        pincode=data.get("pincode", "").strip() or None,
        country=data.get("country", "India").strip() or "India",
        warehouse_address=data.get("warehouse_address", "").strip() or None,
        payment_terms=pt_map.get(pt_val),
        bank_name=bank_name,
        bank_account_no=bank_account_no,
        bank_ifsc=bank_ifsc,
        notes=data.get("notes", "").strip() or None,
        organization_id=org_id,
        created_by=actor_id,
    )
    db.session.add(new_vend)
    db.session.commit()

    return jsonify({
        "success": True,
        "message": f"Vendor '{new_vend.company_name}' ({new_vend.code}) created successfully.",
        "vendor": {
            "id": new_vend.id,
            "code": new_vend.code,
            "company_name": new_vend.company_name,
            "contact_person": new_vend.contact_person or "",
            "phone": new_vend.phone or "",
            "email": new_vend.email or "",
            "city": new_vend.city or "",
            "gstin": new_vend.gstin or "",
            "category": new_vend.category.name if new_vend.category else "",
            "profile_url": _safe_vendor_url(new_vend.id),
        }
    }), 201


@orders_bp.route("/new", methods=["GET"])
@login_required
def new_order():
    """Form to create a new Master Order with full onboarding workflow."""
    org_id = _get_org_id()
    customers = Customer.query.filter_by(organization_id=org_id, is_deleted=False).order_by(Customer.name.asc()).all()
    leads = Lead.query.filter_by(organization_id=org_id, is_deleted=False).order_by(Lead.name.asc()).all()
    vendors = Vendor.query.filter_by(organization_id=org_id, is_deleted=False).order_by(Vendor.company_name.asc()).all()
    vendor_categories = VendorCategory.query.filter_by(organization_id=org_id, is_active=True).order_by(VendorCategory.name.asc()).all()
    products = Product.query.filter_by(organization_id=org_id, is_deleted=False).order_by(Product.name.asc()).all()
    projects = Project.query.filter_by(organization_id=org_id).order_by(Project.name.asc()).all()
    employees = Employee.query.filter_by(organization_id=org_id, is_deleted=False).order_by(Employee.name.asc()).all()
    active_drivers = DriverService.list_drivers(org_id=org_id, active_only=True, per_page=200)["drivers"]
    quotations = Quotation.query.filter_by(organization_id=org_id, is_deleted=False).order_by(Quotation.id.desc()).all()
    next_order_number = OrderMasterService.generate_order_number(org_id)
    is_privileged = (current_user.is_authenticated and current_user.role and current_user.role.value in ["admin", "manager"])

    prefill_lead_id = request.args.get("lead_id", type=int)
    prefill_customer_id = request.args.get("customer_id", type=int)
    prefill_order_title = ""
    prefill_total_amount = None
    prefill_quotation_id = None
    prefill_quotation_notes = ""
    if prefill_lead_id:
        p_lead = Lead.query.filter_by(id=prefill_lead_id, organization_id=org_id, is_deleted=False).first()
        if p_lead:
            prefill_order_title = f"{p_lead.name} — Glass & Architectural Order"
            if not prefill_customer_id and p_lead.converted_customer and not p_lead.converted_customer.is_deleted:
                prefill_customer_id = p_lead.converted_customer.id
            p_wf = LeadWorkflow.query.filter_by(lead_id=p_lead.id, organization_id=org_id).first()
            if p_wf:
                if p_wf.quotation_id:
                    prefill_quotation_id = p_wf.quotation_id
                if p_wf.external_quotation_amount is not None:
                    prefill_total_amount = float(p_wf.external_quotation_amount)
                if p_wf.quotation_notes:
                    prefill_quotation_notes = p_wf.quotation_notes
        else:
            prefill_lead_id = None
    if prefill_customer_id:
        p_cust = Customer.query.filter_by(id=prefill_customer_id, organization_id=org_id, is_deleted=False).first()
        if p_cust and not prefill_order_title:
            prefill_order_title = f"{p_cust.name} — Glass & Architectural Order"
        elif not p_cust:
            prefill_customer_id = None

    return render_template(
        "orders/create.html",
        customers=customers,
        leads=leads,
        vendors=vendors,
        vendor_categories=vendor_categories,
        products=products,
        quotations=quotations,
        projects=projects,
        employees=employees,
        active_drivers=active_drivers,
        next_order_number=next_order_number,
        is_privileged=is_privileged,
        vendor_business_types=[e.value for e in VendorBusinessType],
        vendor_payment_terms=[e.value for e in VendorPaymentTerms],
        prefill_lead_id=prefill_lead_id,
        prefill_customer_id=prefill_customer_id,
        prefill_order_title=prefill_order_title,
        prefill_total_amount=prefill_total_amount,
        prefill_quotation_id=prefill_quotation_id,
        prefill_quotation_notes=prefill_quotation_notes,
    )


@orders_bp.route("/", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def create_order():
    """Create a new Master Order with 7-section data, multiple vendors and line items."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    if request.is_json:
        data = request.get_json() or {}
        if "entity_mode" not in data:
            data["entity_mode"] = "lead" if ("lead_id" in data and not data.get("customer_id")) else "customer"
    else:
        # Form submission: parse sections
        entity_mode = request.form.get("entity_mode", "customer").strip().lower()
        lead_id = request.form.get("selected_lead_id", type=int) or request.form.get("lead_id", type=int)
        confirmed_override = request.form.get("confirmed_lead_override") in ["true", "True", "1", True, "yes"]
        order_total_amount = request.form.get("order_total_amount", type=float)
        half_payment_received = request.form.get("half_payment_received") in ["true", "True", "1", True, "on", "yes"]
        payment_received_raw = request.form.get("payment_received", type=float)
        if half_payment_received and order_total_amount is not None and (payment_received_raw is None or payment_received_raw == 0.0):
            payment_received = round(order_total_amount / 2.0, 2)
        else:
            payment_received = payment_received_raw
        quotation_additional_notes = request.form.get("quotation_additional_notes", "").strip() or None
        data = {
            "entity_mode": entity_mode,
            "customer_id": request.form.get("customer_id", type=int) if request.form.get("customer_id") else None,
            "lead_id": lead_id,
            "confirmed_lead_override": confirmed_override,
            "order_title": request.form.get("order_title", "").strip(),
            "action_type": request.form.get("action_type", "save_draft").strip(),
            "project_id": request.form.get("project_id", type=int) or None,
            "quotation_id": request.form.get("quotation_id", type=int) or None,
            "assigned_to_id": request.form.get("assigned_to_id", type=int) or None,
            "operations_employee_id": request.form.get("operations_employee_id", type=int) or None,
            "priority": request.form.get("priority", "Normal").strip(),
            "shipping_address": request.form.get("shipping_address", "").strip() or None,
            "billing_address": request.form.get("billing_address", "").strip() or None,
            "site_address": request.form.get("site_address", "").strip() or None,
            "notes": request.form.get("notes", "").strip() or None,
            "order_description": request.form.get("order_description", "").strip() or None,
            "order_total_amount": order_total_amount,
            "payment_received": payment_received,
            "quotation_additional_notes": quotation_additional_notes,
            "selected_vendor_ids": [int(v) for v in request.form.getlist("selected_vendor_ids") if str(v).isdigit()],
            "commercial_details": {
                "currency": request.form.get("currency", "INR").strip(),
                "payment_terms": request.form.get("payment_terms", "").strip(),
                "advance_required": request.form.get("advance_required") in ["true", "True", "1", True, "on", "yes"],
                "advance_percentage": request.form.get("advance_percentage", type=float) or 0.0,
                "advance_amount": request.form.get("advance_amount", type=float) or 0.0,
                "overall_discount": request.form.get("overall_discount", type=float) or 0.0,
                "additional_charges": request.form.get("additional_charges", type=float) or 0.0,
                "freight_charges": request.form.get("freight_charges", type=float) or 0.0,
                "gst_treatment": request.form.get("gst_treatment", "INTRA_STATE").strip(),
                "terms_and_conditions": request.form.get("terms_and_conditions", "").strip(),
            },
            "delivery_details": {
                "delivery_required": request.form.get("delivery_required") in ["true", "True", "1", True, "on", "yes"],
                "delivery_type": request.form.get("delivery_type", "DOORSTEP").strip(),
                "expected_delivery_date": request.form.get("expected_delivery_date", "").strip() or None,
                "delivery_instructions": request.form.get("delivery_instructions", "").strip() or None,
                "delivery_contact_person": request.form.get("delivery_contact_person", "").strip() or None,
                "delivery_contact_phone": request.form.get("delivery_contact_phone", "").strip() or None,
                "transporter_name": request.form.get("transporter_name", "").strip() or None,
                "pickup_location": request.form.get("pickup_location", "").strip() or None,
                "driver_id": request.form.get("driver_id", type=int) or request.form.get("assigned_driver_id", type=int) or None,
                "driver_vehicle_id": request.form.get("driver_vehicle_id", type=int) or None,
            },
            "installation_details": {
                "installation_required": request.form.get("installation_required") in ["true", "True", "1", True, "on", "yes"],
                "installation_address": request.form.get("installation_address", "").strip() or None,
                "site_contact_person": request.form.get("site_contact_person", "").strip() or None,
                "site_contact_phone": request.form.get("site_contact_phone", "").strip() or None,
                "site_readiness_status": request.form.get("site_readiness_status", "READY").strip(),
                "expected_fitting_date": request.form.get("expected_fitting_date", "").strip() or None,
                "installation_notes": request.form.get("installation_notes", "").strip() or None,
            },
            "items": []
        }

        # Parse items from indexed form fields
        item_indices = set()
        for k in request.form.keys():
            if k.startswith("item_description_"):
                idx = k.split("_")[-1]
                item_indices.add(idx)

        for idx in sorted(item_indices, key=lambda x: int(x) if x.isdigit() else 0):
            desc = request.form.get(f"item_description_{idx}", "").strip()
            qty = request.form.get(f"quantity_{idx}", 0)
            price = request.form.get(f"unit_price_{idx}", 0)
            tax = request.form.get(f"tax_rate_{idx}", 0)
            prod_id = request.form.get(f"product_id_{idx}", type=int) or None
            sku = request.form.get(f"sku_{idx}", "").strip() or None
            uom = request.form.get(f"uom_{idx}", "").strip() or None
            disc_type = request.form.get(f"discount_type_{idx}", "none").strip()
            disc_val = request.form.get(f"discount_val_{idx}", 0)
            disc_amt = request.form.get(f"discount_amount_{idx}", 0)
            alloc_vend = request.form.get(f"allocated_vendor_id_{idx}", type=int) or None
            it_notes = request.form.get(f"item_notes_{idx}", "").strip() or None

            specs_parts = []
            if sku: specs_parts.append(f"SKU: {sku}")
            if uom: specs_parts.append(f"UOM: {uom}")
            if it_notes: specs_parts.append(it_notes)
            combined_specs = " | ".join(specs_parts) if specs_parts else None

            if desc:
                data["items"].append({
                    "item_description": desc,
                    "product_id": prod_id,
                    "quantity": qty,
                    "unit_price": price,
                    "tax_rate": tax,
                    "discount_amount": disc_amt or disc_val,
                    "specifications": combined_specs,
                    "allocated_vendor_id": alloc_vend,
                })

    # Parse date strings if present
    order_date = None
    if data.get("order_date"):
        try:
            order_date = datetime.strptime(data["order_date"][:10], "%Y-%m-%d")
        except Exception:
            order_date = None

    exp_deliv_date = None
    deliv_date_str = data.get("expected_delivery_date") or data.get("delivery_details", {}).get("expected_delivery_date")
    if deliv_date_str:
        try:
            exp_deliv_date = datetime.strptime(deliv_date_str[:10], "%Y-%m-%d")
        except Exception:
            exp_deliv_date = None

    exp_fit_date = None
    fit_date_str = data.get("expected_fitting_date") or data.get("installation_details", {}).get("expected_fitting_date")
    if fit_date_str:
        try:
            exp_fit_date = datetime.strptime(fit_date_str[:10], "%Y-%m-%d")
        except Exception:
            exp_fit_date = None

    try:
        order = OrderMasterService.create_order(
            org_id=org_id,
            customer_id=data.get("customer_id"),
            lead_id=data.get("lead_id"),
            confirmed_lead_override=data.get("confirmed_lead_override", False),
            entity_mode=data.get("entity_mode", "customer"),
            order_title=data.get("order_title"),
            items_data=data.get("items", []),
            project_id=data.get("project_id"),
            quotation_id=data.get("quotation_id"),
            assigned_to_id=data.get("assigned_to_id"),
            shipping_address=data.get("shipping_address"),
            billing_address=data.get("billing_address"),
            site_address=data.get("site_address"),
            notes=data.get("notes") or data.get("order_description"),
            actor_id=actor_id,
            selected_vendor_ids=data.get("selected_vendor_ids"),
            commercial_details=data.get("commercial_details"),
            delivery_details=data.get("delivery_details"),
            installation_details=data.get("installation_details"),
            expected_delivery_date=exp_deliv_date,
            expected_fitting_date=exp_fit_date,
            action_type=data.get("action_type", "save_draft"),
            order_date=order_date,
            create_initial_revision=True,
            order_total_amount=data.get("order_total_amount", data.get("total_amount")),
            payment_received=data.get("payment_received"),
            quotation_additional_notes=data.get("quotation_additional_notes"),
        )

        # Handle uploaded quotation files from Section 04
        if not request.is_json and "quotation_files" in request.files:
            for q_file in request.files.getlist("quotation_files"):
                if q_file and q_file.filename:
                    try:
                        OMSDocumentService.save_order_document(
                            org_id=org_id,
                            order_id=order.id,
                            file=q_file,
                            document_type=OrderDocumentType.QUOTATION.value,
                            title=f"Quotation - {q_file.filename}",
                            uploaded_by_id=actor_id,
                        )
                    except Exception as q_doc_err:
                        current_app.logger.warning(f"Error saving quotation file: {q_doc_err}")

        # Handle attached documents if any
        if not request.is_json and "order_documents" in request.files:
            files = request.files.getlist("order_documents")
            for uploaded_file in files:
                if uploaded_file and uploaded_file.filename:
                    try:
                        OMSDocumentService.save_order_document(
                            org_id=org_id,
                            order_id=order.id,
                            file=uploaded_file,
                            document_type=OrderDocumentType.OTHER.value,
                            title=uploaded_file.filename,
                            uploaded_by_id=actor_id,
                        )
                    except Exception as doc_err:
                        current_app.logger.warning(f"Error saving order document: {doc_err}")

        # Handle Vendor Proforma Invoices attached in Section 02 (Vendor Details)
        if not request.is_json:
            for v_id in data.get("selected_vendor_ids", []):
                pi_key = f"vendor_pi_{v_id}"
                if pi_key in request.files:
                    v_file = request.files.get(pi_key)
                    if v_file and v_file.filename:
                        v_obj = Vendor.query.filter_by(id=v_id, organization_id=org_id).first()
                        v_name = v_obj.company_name if v_obj else f"Vendor #{v_id}"
                        try:
                            saved_pi = OMSDocumentService.save_order_document(
                                org_id=org_id,
                                order_id=order.id,
                                file=v_file,
                                document_type=OrderDocumentType.VENDOR_PROFORMA_INVOICE.value,
                                title=f"Vendor PI: {v_name} - {v_file.filename}",
                                uploaded_by_id=actor_id,
                            )
                            if v_obj:
                                v_doc = VendorDocument(
                                    vendor_id=v_obj.id,
                                    filename=os.path.basename(saved_pi.file_path),
                                    original_name=v_file.filename,
                                    file_type=v_file.filename.rsplit(".", 1)[-1].lower() if "." in v_file.filename else None,
                                    file_size=saved_pi.file_size,
                                    document_type="Proforma Invoice",
                                    description=f"Master Order {order.master_order_number} Proforma Invoice",
                                    uploaded_by=actor_id,
                                    organization_id=org_id,
                                )
                                db.session.add(v_doc)
                        except Exception as pi_err:
                            current_app.logger.warning(f"Error saving vendor PI for vendor #{v_id}: {pi_err}")

            if "vendor_pi_additional" in request.files:
                for add_file in request.files.getlist("vendor_pi_additional"):
                    if add_file and add_file.filename:
                        try:
                            OMSDocumentService.save_order_document(
                                org_id=org_id,
                                order_id=order.id,
                                file=add_file,
                                document_type=OrderDocumentType.VENDOR_PROFORMA_INVOICE.value,
                                title=f"Vendor PI - {add_file.filename}",
                                uploaded_by_id=actor_id,
                            )
                        except Exception as pi_err:
                            current_app.logger.warning(f"Error saving additional vendor PI: {pi_err}")

        # Handle Delivery Challan uploaded in Section 06 (Transit & Delivery Parameters)
        if not request.is_json and "delivery_challan_file" in request.files:
            delv_file = request.files.get("delivery_challan_file")
            if delv_file and delv_file.filename:
                try:
                    c_num = request.form.get("delivery_challan_number", "").strip() or None
                    c_date_raw = request.form.get("delivery_challan_date", "").strip()
                    c_date = datetime.strptime(c_date_raw, "%Y-%m-%d") if c_date_raw else datetime.utcnow()
                    doc_title = f"Delivery Challan - {c_num}" if c_num else f"Delivery Challan — {delv_file.filename}"
                    saved_dc = OMSDocumentService.save_order_document(
                        org_id=org_id,
                        order_id=order.id,
                        file=delv_file,
                        document_type=OrderDocumentType.DELIVERY_CHALLAN.value,
                        title=doc_title,
                        uploaded_by_id=actor_id,
                    )
                    delv_number = DeliveryService.generate_delivery_number(org_id)
                    cust_snap = (order.initial_snapshot.get("customer_snapshot", {}) if getattr(order, "initial_snapshot", None) else {}) or {}
                    rec_name = (
                        request.form.get("delivery_contact_person", "").strip()
                        or cust_snap.get("contact_person")
                        or (order.customer.name if order.customer else "Site Recipient")
                    )
                    rec_phone = (
                        request.form.get("delivery_contact_phone", "").strip()
                        or cust_snap.get("mobile")
                        or (order.customer.phone_number if order.customer else None)
                    )
                    delv_rec = OrderDelivery(
                        delivery_number=delv_number,
                        order_id=order.id,
                        organization_id=org_id,
                        delivery_date=c_date,
                        recipient_name=rec_name,
                        recipient_phone=rec_phone,
                        delivery_address=order.shipping_address or order.site_address,
                        challan_number=c_num or delv_number,
                        status=OrderDeliveryStatus.DELIVERED.value,
                        delivered_by_id=actor_id,
                        proof_of_delivery_document_id=saved_dc.id,
                        notes=f"Uploaded at order creation: {delv_file.filename}",
                    )
                    db.session.add(delv_rec)
                    order.delivery_status = OrderDeliveryStatus.DELIVERED.value
                    for it in order.items:
                        if not it.is_deleted:
                            it.delivered_quantity = it.quantity
                except Exception as dc_err:
                    current_app.logger.warning(f"Error saving order delivery challan: {dc_err}")

        # Handle separate Transport & Registered Driver Assignment in Section 06
        deliv_info = data.get("delivery_details") or {}
        create_driver_id = data.get("driver_id") or data.get("assigned_driver_id") or deliv_info.get("driver_id")
        create_driver_vehicle_id = data.get("driver_vehicle_id") or deliv_info.get("driver_vehicle_id")
        create_transporter = (data.get("transporter_name") or deliv_info.get("transporter_name") or "").strip() or None
        create_pickup = (data.get("pickup_location") or deliv_info.get("pickup_location") or "").strip() or None

        if create_driver_id:
            DriverService.assign_driver_to_order(
                org_id=org_id,
                order_id=order.id,
                driver_id=create_driver_id,
                driver_vehicle_id=create_driver_vehicle_id,
                transporter_name=create_transporter,
                pickup_location=create_pickup,
                remarks="Assigned during order creation",
                actor_id=actor_id,
            )
        elif create_transporter or create_pickup:
            now_str = datetime.utcnow().strftime("%Y%m%d%H%M%S")
            cons = OrderConsignment(
                order_id=order.id,
                organization_id=org_id,
                consignment_number=f"GLS-TRP-{now_str}-{order.id}",
                transporter_name=create_transporter,
                pickup_location=create_pickup,
                status="SCHEDULED",
            )
            db.session.add(cons)

        db.session.commit()

        status_msg = "confirmed" if order.status == MasterOrderStatus.CONFIRMED.value else "saved as draft"
        if request.is_json or request.headers.get("Accept") == "application/json":
            return jsonify({
                "success": True,
                "message": f"Order {order.master_order_number} {status_msg} successfully.",
                "order_id": order.id,
                "master_order_number": order.master_order_number,
                "status": order.status,
            }), 201

        flash(f"Order {order.master_order_number} {status_msg} successfully.", "order_success")
        return redirect(url_for("orders.detail_order", order_id=order.id))

    except OMSTenantIsolationError as e:
        db.session.rollback()
        msg = str(e)
        if request.is_json or request.headers.get("Accept") == "application/json":
            return jsonify({"success": False, "error": msg, "message": msg}), 403
        flash(f"Permission denied: {msg}", "order_error")
        return redirect(url_for("orders.new_order"))
    except OMSError as e:
        db.session.rollback()
        msg = str(e)
        if request.is_json or request.headers.get("Accept") == "application/json":
            return jsonify({"success": False, "error": msg, "message": msg}), 400
        flash(f"Failed to create order: {msg}", "order_error")
        return redirect(url_for("orders.new_order"))
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Unexpected error creating order")
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 500
        flash(f"An unexpected error occurred: {str(e)}", "order_error")
        return redirect(url_for("orders.new_order"))



@orders_bp.route("/<int:order_id>", methods=["GET"])
@login_required
def detail_order(order_id: int):
    """
    Unified Order Cockpit Single-Page Hub.
    Aggregates items, multi-vendor allocations, purchase orders, consignments,
    deliveries, site fitting visits, cash allocations, bills, and immutable history.
    """
    org_id = _get_org_id()
    try:
        cockpit_data = OrderMasterService.get_order_cockpit_details(org_id, order_id)
    except OMSError as e:
        flash(str(e), "order_error")
        return redirect(url_for("orders.list_orders"))

    if request.is_json or request.headers.get("Accept") == "application/json":
        return jsonify(cockpit_data)

    vendors = Vendor.query.filter_by(organization_id=org_id, is_deleted=False).order_by(Vendor.company_name.asc()).all()
    employees = Employee.query.filter_by(organization_id=org_id, is_deleted=False).order_by(Employee.name.asc()).all()
    # Payments available for allocation (customer payments)
    order_customer_id = cockpit_data["order"]["customer"]["id"] if cockpit_data["order"]["customer"] else None
    available_payments = Payment.query.filter_by(organization_id=org_id, is_deleted=False).order_by(Payment.id.desc()).limit(50).all()

    from services.oms.order_master_service import VALID_MASTER_TRANSITIONS
    current_status = cockpit_data["order"]["status"]
    if hasattr(current_status, "value"):
        current_status = current_status.value
    else:
        current_status = str(current_status or "")

    LIFECYCLE_ORDER = [
        "CONFIRMED",
        "IN_PROCUREMENT",
        "PARTIALLY_RECEIVED",
        "RECEIVED",
        "IN_DELIVERY",
        "PARTIALLY_DELIVERED",
        "DELIVERED",
        "IN_FITTING",
        "COMPLETED",
        "CLOSED",
        "ON_HOLD",
        "CANCELLED",
        "DRAFT",
    ]
    raw_valid = VALID_MASTER_TRANSITIONS.get(current_status, set())
    valid_transitions = [s for s in LIFECYCLE_ORDER if s in raw_valid]
    for s in raw_valid:
        if s not in valid_transitions:
            valid_transitions.append(s)

    master_statuses = [s for s in LIFECYCLE_ORDER if s in [m.value for m in MasterOrderStatus]]

    status_labels_map = {
        "DRAFT": "Stage 04: Order Drafted (Pending Confirmation)",
        "CONFIRMED": "Stage 04: Order Confirmed (Ready for Procurement)",
        "IN_PROCUREMENT": "Stage 05: Vendor & QC (In Procurement / PO Issued)",
        "PARTIALLY_RECEIVED": "Stage 05: Vendor & QC (Partially Received from Fabricator)",
        "RECEIVED": "Stage 05: Vendor & QC (Fabrication Complete / QC Passed)",
        "IN_DELIVERY": "Stage 06: Transport (Out for Delivery / In Transit)",
        "PARTIALLY_DELIVERED": "Stage 06: Transport (Partially Delivered to Site)",
        "DELIVERED": "Stage 07: Unloading & Fitting (Site Delivered / POD Signed)",
        "IN_FITTING": "Stage 07: Unloading & Fitting (Installation Active)",
        "COMPLETED": "Stage 07: Unloading & Fitting (Project Completed & Handover)",
        "CLOSED": "Stage 07: Closed & Reconciled",
        "ON_HOLD": "⏸ Put On Hold (Site / Client Delay)",
        "CANCELLED": "⛔ Cancel Order",
    }

    active_drivers = DriverService.list_drivers(org_id=org_id, active_only=True, per_page=200)["drivers"]

    return render_template(
        "orders/detail.html",
        cockpit=cockpit_data,
        vendors=vendors,
        employees=employees,
        active_drivers=active_drivers,
        available_payments=available_payments,
        master_statuses=[s.value for s in MasterOrderStatus],
        valid_transitions=valid_transitions,
        status_labels_map=status_labels_map,
    )



@orders_bp.route("/<int:order_id>/status", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def transition_status(order_id: int):
    """Transition master order status via validated state machine."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    to_status = data.get("to_status", "").strip()
    remarks = data.get("remarks", "").strip()
    wants_json = request.is_json or request.headers.get("Accept") == "application/json"

    try:
        prev_order = OrderMaster.query.filter_by(
            id=order_id, organization_id=org_id, is_deleted=False
        ).first()
        prev_status = prev_order.status if prev_order else None

        order = OrderMasterService.transition_order_status(
            org_id=org_id,
            order_id=order_id,
            to_status=to_status,
            remarks=remarks if remarks else None,
            actor_id=actor_id,
        )
        # Trigger real-time notification
        try:
            OMSNotificationService.notify_status_transition(
                org_id=org_id,
                order=order,
                from_status=prev_status,
                to_status=order.status,
                actor_id=actor_id,
            )
        except Exception:
            current_app.logger.warning("Failed to emit order status transition notification")

        db.session.commit()

        if wants_json:
            return jsonify({"success": True, "status": order.status, "message": f"Status updated to {order.status}."})
        flash(f"Order status updated to {order.status}.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Status transition failed: {str(e)}", "order_error")
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Error in status transition")
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 500
        flash(f"Unexpected error: {str(e)}", "order_error")

    next_url = request.form.get("next") or request.args.get("next")
    return redirect(safe_redirect_target(next_url, url_for("orders.detail_order", order_id=order_id)))


@orders_bp.route("/<int:order_id>/update-box", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def update_order_box(order_id: int):
    """
    Update information from individual boxes on the Order 360° Profile page.
    Supports: identity, customer, next_action, requirement, financials, vendor_progress, transport.
    """
    org_id = _get_org_id()
    actor_id = _get_actor_id()
    wants_json = request.is_json or request.headers.get("Accept") == "application/json"
    data = request.get_json(silent=True) or request.form

    order = OrderMaster.query.filter_by(id=order_id, organization_id=org_id, is_deleted=False).first()
    if not order:
        if wants_json:
            return jsonify({"success": False, "error": f"Order #{order_id} not found."}), 404
        flash("Order not found.", "order_error")
        return redirect(url_for("orders.list_orders"))

    box_name = data.get("box_name", "").strip()
    section_label = "Order details"

    try:
        if box_name == "identity":
            section_label = "Order Header Identity"
            if "order_title" in data:
                new_title = str(data.get("order_title") or "").strip()
                raw_notes = str(data.get("notes") if "notes" in data else (order.notes or "")).strip()
                if raw_notes.startswith("[") and "]" in raw_notes:
                    raw_notes = raw_notes[raw_notes.index("]") + 1:].strip()
                if new_title:
                    order.notes = f"[{new_title}] {raw_notes}" if raw_notes else f"[{new_title}]"
                else:
                    order.notes = raw_notes or None
            elif "notes" in data:
                order.notes = data["notes"].strip()
            if "priority" in data and data["priority"]:
                order.priority = str(data["priority"]).strip().upper()
            if "shipping_address" in data:
                order.shipping_address = data["shipping_address"].strip()
            if "billing_address" in data:
                order.billing_address = data["billing_address"].strip()
            if "site_address" in data:
                order.site_address = data["site_address"].strip()
            if "expected_delivery_date" in data:
                exp_str = str(data["expected_delivery_date"] or "").strip()
                if exp_str:
                    try:
                        order.expected_delivery_date = datetime.strptime(exp_str, "%Y-%m-%d")
                    except ValueError:
                        pass
                else:
                    order.expected_delivery_date = None
            if "net_order_amount" in data and str(data["net_order_amount"]).strip() != "":
                try:
                    val = Decimal(str(data["net_order_amount"]).replace(",", "").strip())
                    order.net_order_amount = val
                    order.total_ordered_amount = val
                except Exception:
                    pass
            if "assigned_to_id" in data:
                raw_pm = str(data["assigned_to_id"] or "").strip()
                if raw_pm == "":
                    order.assigned_to_id = None
                else:
                    try:
                        pm_id = int(raw_pm)
                        pm_emp = Employee.query.filter_by(id=pm_id, organization_id=org_id).first()
                        if pm_emp:
                            order.assigned_to_id = pm_emp.id
                    except (ValueError, TypeError):
                        pass

        elif box_name == "customer":
            section_label = "Customer & Lead Details"
            c_name = data.get("customer_name", "").strip()
            c_phone = data.get("customer_phone", "").strip()
            c_email = data.get("customer_email", "").strip()
            c_company = data.get("customer_company", "").strip()
            c_address = data.get("customer_address", "").strip()

            if order.customer:
                if c_name: order.customer.name = c_name
                if c_phone: order.customer.phone_number = c_phone
                if c_email: order.customer.email = c_email
                if c_company: order.customer.company = c_company
                if c_address: order.customer.address = c_address
            if order.lead:
                if c_name: order.lead.name = c_name
                if c_phone: order.lead.phone_number = c_phone
                if c_email: order.lead.email = c_email
                if c_company: order.lead.company = c_company
                if c_address: order.lead.address = c_address
                if "lead_source" in data and data["lead_source"]:
                    order.lead.source = data["lead_source"].strip()

            if "assigned_to_id" in data and data["assigned_to_id"]:
                try:
                    order.assigned_to_id = int(data["assigned_to_id"])
                except (ValueError, TypeError):
                    pass

        elif box_name == "next_action":
            section_label = "Next Action & Follow-up"
            if "next_action_notes" in data and data["next_action_notes"]:
                note_text = data["next_action_notes"].strip()
                if order.notes:
                    order.notes = f"{order.notes}\n[Follow-up]: {note_text}"
                else:
                    order.notes = f"[Follow-up]: {note_text}"
            if "expected_delivery_date" in data and data["expected_delivery_date"]:
                try:
                    order.expected_delivery_date = datetime.strptime(data["expected_delivery_date"].strip(), "%Y-%m-%d")
                except ValueError:
                    pass
            to_status = data.get("to_status", "").strip()
            if to_status and to_status != order.status:
                remarks = data.get("status_remarks", f"Updated next action to {to_status}")
                from services.oms.status_engine import OMSStatusEngine
                OMSStatusEngine.transition_master_status(
                    org_id=org_id,
                    order_id=order.id,
                    to_status=to_status,
                    remarks=remarks,
                    actor_id=actor_id,
                )

        elif box_name == "requirement":
            section_label = "Requirement & Quotation"
            glass_cat = data.get("glass_category", "").strip()
            est_area = data.get("est_area", "").strip()
            if (glass_cat or est_area) and order.items:
                first_item = next((it for it in order.items if not it.is_deleted), None)
                if first_item:
                    if glass_cat:
                        first_item.item_description = glass_cat
                    if est_area:
                        try:
                            first_item.quantity = Decimal(est_area.replace(",", ""))
                        except Exception:
                            pass
            if order.quotation:
                if "customer_decision" in data and data["customer_decision"]:
                    order.quotation.customer_decision = data["customer_decision"].strip()
                if "quotation_value" in data and data["quotation_value"]:
                    try:
                        val = float(str(data["quotation_value"]).replace(",", "").strip())
                        order.quotation.subtotal = val
                        order.net_order_amount = Decimal(str(val))
                        order.total_ordered_amount = Decimal(str(val))
                    except Exception:
                        pass
                if "quotation_status" in data and data["quotation_status"]:
                    order.quotation.status = data["quotation_status"].strip()

            if "requirement_notes" in data and data["requirement_notes"]:
                req_notes = data["requirement_notes"].strip()
                order.notes = f"{order.notes}\n[Requirement]: {req_notes}" if order.notes else req_notes

        elif box_name == "financials":
            section_label = "Order & Financials"
            if "customer_po_number" in data:
                order.customer_po_number = data["customer_po_number"].strip() or None
            if "customer_po_date" in data and data["customer_po_date"]:
                try:
                    order.customer_po_date = datetime.strptime(data["customer_po_date"].strip(), "%Y-%m-%d")
                except ValueError:
                    pass
            if "expected_delivery_date" in data and data["expected_delivery_date"]:
                try:
                    order.expected_delivery_date = datetime.strptime(data["expected_delivery_date"].strip(), "%Y-%m-%d")
                except ValueError:
                    pass
            if "net_order_amount" in data and data["net_order_amount"]:
                try:
                    val = Decimal(str(data["net_order_amount"]).replace(",", "").strip())
                    order.net_order_amount = val
                    order.total_ordered_amount = val
                except Exception:
                    pass
            if "customer_payment_status" in data and data["customer_payment_status"]:
                order.customer_payment_status = data["customer_payment_status"].strip()
            if "assigned_to_id" in data and data["assigned_to_id"]:
                try:
                    order.assigned_to_id = int(data["assigned_to_id"])
                except (ValueError, TypeError):
                    pass

        elif box_name == "vendor_progress":
            section_label = "Vendor & Site Progress"
            if "procurement_status" in data and data["procurement_status"]:
                order.procurement_status = data["procurement_status"].strip()
            if "delivery_status" in data and data["delivery_status"]:
                order.delivery_status = data["delivery_status"].strip()
            if "fitting_status" in data and data["fitting_status"]:
                order.fitting_status = data["fitting_status"].strip()
            if "milestones_notes" in data and data["milestones_notes"]:
                m_notes = data["milestones_notes"].strip()
                order.notes = f"{order.notes}\n[Milestone]: {m_notes}" if order.notes else m_notes
            if "vendor_ready_date" in data and data["vendor_ready_date"]:
                try:
                    order.expected_delivery_date = datetime.strptime(data["vendor_ready_date"].strip(), "%Y-%m-%d")
                except ValueError:
                    pass

            from services.oms.status_engine import OMSStatusEngine
            OMSStatusEngine.synchronize_order_master_status(order, actor_id=actor_id)

        elif box_name == "transport":
            section_label = "Transport & Delivery"
            cons = next((c for c in order.consignments if not c.is_deleted), None) if order.consignments else None
            if not cons:
                now_str = datetime.utcnow().strftime("%Y%m%d%H%M%S")
                cons = OrderConsignment(
                    order_id=order.id,
                    organization_id=org_id,
                    consignment_number=f"GLS-TRP-{now_str}",
                    status=OrderConsignmentStatus.DISPATCHED.value,
                )
                db.session.add(cons)
                db.session.flush()

            if "transporter_name" in data:
                cons.transporter_name = data["transporter_name"].strip()
            if "transit_status" in data and data["transit_status"]:
                cons.status = data["transit_status"].strip()
            if "driver_id" in data and str(data.get("driver_id") or "").strip():
                res_drv = DriverService.assign_driver_to_order(
                    org_id=org_id,
                    order_id=order.id,
                    driver_id=data.get("driver_id"),
                    driver_vehicle_id=data.get("driver_vehicle_id"),
                    consignment_id=cons.id,
                    transporter_name=data.get("transporter_name"),
                    pickup_location=data.get("pickup_location"),
                    remarks=data.get("logistics_notes") or "Assigned via transport details",
                    actor_id=actor_id,
                )
                cons = res_drv["consignment"]
            else:
                if "vehicle_number" in data:
                    cons.vehicle_number = data["vehicle_number"].strip()
                if "driver_name" in data:
                    cons.driver_name = data["driver_name"].strip()
                if "driver_contact" in data:
                    cons.driver_contact = data["driver_contact"].strip()
            if "pickup_location" in data:
                cons.pickup_location = data["pickup_location"].strip()
            if "shipping_cost" in data and data["shipping_cost"]:
                try:
                    cons.shipping_cost = Decimal(str(data["shipping_cost"]).replace(",", "").strip())
                except Exception:
                    pass
            if "dispatch_date" in data and data["dispatch_date"]:
                try:
                    cons.dispatch_date = datetime.strptime(data["dispatch_date"].strip(), "%Y-%m-%d")
                except ValueError:
                    pass
            if "expected_arrival_date" in data and data["expected_arrival_date"]:
                try:
                    cons.expected_arrival_date = datetime.strptime(data["expected_arrival_date"].strip(), "%Y-%m-%d")
                except ValueError:
                    pass
            if "site_receiver_name" in data:
                cons.site_receiver_name = data["site_receiver_name"].strip()
            if "site_receiver_contact" in data:
                cons.site_receiver_contact = data["site_receiver_contact"].strip()
            if "packing_verified" in data:
                cons.packing_verified = data["packing_verified"] in ("1", "true", "True", True, "on")
            if "pod_signed" in data:
                is_signed = data["pod_signed"] in ("1", "true", "True", True, "on")
                cons.pod_signed = is_signed
                if is_signed and not cons.pod_signed_at:
                    cons.pod_signed_at = datetime.utcnow()
            if "logistics_notes" in data and data["logistics_notes"]:
                cons.notes = data["logistics_notes"].strip()

            from services.oms.status_engine import OMSStatusEngine
            OMSStatusEngine.recalculate_delivery_status(order, actor_id=actor_id)
            OMSStatusEngine.synchronize_order_master_status(order, actor_id=actor_id)

        else:
            raise OMSError(f"Unknown box section: '{box_name}'")

        db.session.commit()
        if wants_json:
            return jsonify({"success": True, "message": f"{section_label} updated successfully."})
        flash(f"{section_label} updated successfully.", "order_success")

    except OMSError as e:
        db.session.rollback()
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Update failed: {str(e)}", "order_error")
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception(f"Error updating box '{box_name}' on order {order_id}")
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 500
        flash(f"An unexpected error occurred: {str(e)}", "order_error")

    next_url = request.form.get("next") or request.args.get("next")
    return redirect(safe_redirect_target(next_url, url_for("orders.detail_order", order_id=order_id)))


@orders_bp.route("/<int:order_id>/delete", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def delete_order(order_id: int):
    """Soft-delete a Master Order (sets is_deleted=True without removing DB records)."""
    org_id = _get_org_id()
    actor_id = _get_actor_id()
    wants_json = request.is_json or request.headers.get("Accept") == "application/json"
    data = request.get_json(silent=True) or request.form
    reason = (data.get("reason") or "").strip() if data else ""

    try:
        order = OrderMasterService.soft_delete_order(
            org_id=org_id,
            order_id=order_id,
            actor_id=actor_id,
            reason=reason or None,
        )
        db.session.commit()
        if wants_json:
            return jsonify({
                "success": True,
                "order_id": order.id,
                "master_order_number": order.master_order_number,
                "is_deleted": order.is_deleted,
                "message": f"Order {order.master_order_number} deleted successfully.",
            }), 200
        flash(f"Order {order.master_order_number} deleted successfully.", "order_success")
    except OMSTenantIsolationError as e:
        db.session.rollback()
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 404
        flash(str(e), "order_error")
    except OMSError as e:
        db.session.rollback()
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Delete failed: {str(e)}", "order_error")
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception(f"Unexpected error deleting order {order_id}")
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 500
        flash(f"An unexpected error occurred: {str(e)}", "order_error")

    next_url = request.form.get("next") or request.referrer
    return redirect(safe_redirect_target(next_url, url_for("orders.list_orders")))


@orders_bp.route("/<int:order_id>/documents/<int:doc_id>/preview", methods=["GET"])
@login_required
def preview_order_document(order_id: int, doc_id: int):
    """In-browser preview for PDF or image order documents."""
    org_id = _get_org_id()
    try:
        doc, file_path = OMSDocumentService.get_document_for_download(
            org_id=org_id,
            order_id=order_id,
            doc_id=doc_id,
        )
        return send_file(
            file_path,
            as_attachment=False,
            mimetype=doc.mime_type or "application/octet-stream",
        )
    except OMSError as e:
        flash(str(e), "order_error")
        return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/documents/<int:doc_id>/delete", methods=["POST"])
@login_required
@require_roles("admin", "manager")
def delete_order_document(order_id: int, doc_id: int):
    """Soft delete an order document."""
    org_id = _get_org_id()
    wants_json = request.is_json or request.headers.get("Accept") == "application/json"
    try:
        OMSDocumentService.soft_delete_document(
            org_id=org_id,
            order_id=order_id,
            doc_id=doc_id,
        )
        linked_delvs = OrderDelivery.query.filter_by(proof_of_delivery_document_id=doc_id, organization_id=org_id).all()
        for ld in linked_delvs:
            ld.is_deleted = True
        db.session.commit()
        if wants_json:
            return jsonify({"success": True, "message": "Document deleted."})
        flash("Document deleted successfully.", "order_success")
    except OMSError as e:
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Deletion failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/dashboard", methods=["GET"])
@login_required
def orders_dashboard():
    """Executive OMS Dashboard with bottleneck analytics and margins."""
    org_id = _get_org_id()
    from_date_str = request.args.get("from_date")
    to_date_str = request.args.get("to_date")
    customer_id = request.args.get("customer_id", type=int)
    status = request.args.get("status")

    from_date = None
    to_date = None
    if from_date_str:
        try:
            from_date = datetime.strptime(from_date_str, "%Y-%m-%d")
        except ValueError:
            pass
    if to_date_str:
        try:
            to_date = datetime.strptime(to_date_str, "%Y-%m-%d")
        except ValueError:
            pass

    metrics = OMSReportingService.get_dashboard_metrics(
        org_id=org_id,
        from_date=from_date,
        to_date=to_date,
        customer_id=customer_id,
        status=status,
    )

    overdue_orders = OMSReportingService.get_overdue_orders_list(org_id)

    if request.is_json or request.headers.get("Accept") == "application/json":
        return jsonify({
            "metrics": metrics,
            "overdue_orders": overdue_orders,
        })

    customers = Customer.query.filter_by(organization_id=org_id, is_deleted=False).order_by(Customer.name.asc()).all()
    return render_template(
        "orders/dashboard.html",
        metrics=metrics,
        overdue_orders=overdue_orders,
        customers=customers,
        current_status=status,
        from_date=from_date_str,
        to_date=to_date_str,
    )



@orders_bp.route("/overdue", methods=["GET"])
@login_required
def overdue_orders():
    """List overdue orders and optionally trigger notification alerts."""
    org_id = _get_org_id()
    trigger_alerts = request.args.get("alert", "false").lower() == "true"

    if trigger_alerts:
        notified = OMSNotificationService.check_and_notify_overdue_orders(org_id)
        flash(f"Overdue scan completed: {notified} alerts dispatched.", "order_info")

    overdue_list = OMSReportingService.get_overdue_orders_list(org_id)
    if request.is_json or request.headers.get("Accept") == "application/json":
        return jsonify({"overdue_orders": overdue_list})

    return redirect(url_for("orders.orders_dashboard"))



@orders_bp.route("/export/csv", methods=["GET"])
@login_required
def export_orders_csv():
    """Export filtered orders to Excel-compatible UTF-8 CSV."""
    org_id = _get_org_id()
    search = request.args.get("q")
    status = request.args.get("status")
    from_date_str = request.args.get("from_date")
    to_date_str = request.args.get("to_date")
    customer_id = request.args.get("customer_id", type=int)

    from_date = datetime.strptime(from_date_str, "%Y-%m-%d") if from_date_str else None
    to_date = datetime.strptime(to_date_str, "%Y-%m-%d") if to_date_str else None

    csv_bytes = OMSExportService.export_csv(
        org_id=org_id,
        search=search,
        status=status,
        from_date=from_date,
        to_date=to_date,
        customer_id=customer_id,
    )

    filename = f"orders_export_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.csv"
    return send_file(
        io.BytesIO(csv_bytes),
        mimetype="text/csv",
        as_attachment=True,
        download_name=filename,
    )



@orders_bp.route("/export/excel", methods=["GET"])
@login_required
def export_orders_excel():
    """Export filtered orders to styled Excel workbook (.xlsx)."""
    org_id = _get_org_id()
    search = request.args.get("q")
    status = request.args.get("status")
    from_date_str = request.args.get("from_date")
    to_date_str = request.args.get("to_date")
    customer_id = request.args.get("customer_id", type=int)

    from_date = datetime.strptime(from_date_str, "%Y-%m-%d") if from_date_str else None
    to_date = datetime.strptime(to_date_str, "%Y-%m-%d") if to_date_str else None

    excel_bytes = OMSExportService.export_excel(
        org_id=org_id,
        search=search,
        status=status,
        from_date=from_date,
        to_date=to_date,
        customer_id=customer_id,
    )

    filename = f"orders_export_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return send_file(
        io.BytesIO(excel_bytes),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        as_attachment=True,
        download_name=filename,
    )



@orders_bp.route("/<int:order_id>/pdf", methods=["GET"])
@login_required
def export_order_pdf(order_id: int):
    """Generate and download executive order summary PDF."""
    org_id = _get_org_id()
    try:
        pdf_bytes = OMSExportService.generate_order_summary_pdf(
            org_id=org_id,
            order_id=order_id,
        )
        filename = f"Order_Summary_{order_id}_{datetime.utcnow().strftime('%Y%m%d')}.pdf"
        return send_file(
            io.BytesIO(pdf_bytes),
            mimetype="application/pdf",
            as_attachment=True,
            download_name=filename,
        )
    except Exception as e:
        current_app.logger.error(f"PDF generation failed for order {order_id}: {e}", exc_info=True)
        flash(f"PDF generation failed: {str(e)}", "order_error")
        return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/items/<int:item_id>/allocate", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def allocate_vendors(order_id: int, item_id: int):
    """Allocate one or multiple vendors to a specific order line item."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    if request.is_json:
        allocations_data = request.get_json().get("allocations", [])
    else:
        vendor_id = request.form.get("vendor_id", type=int)
        alloc_qty = request.form.get("allocated_quantity", 0)
        rate = request.form.get("purchase_rate", 0)
        exp_date_str = request.form.get("expected_supply_date")
        exp_date = datetime.strptime(exp_date_str, "%Y-%m-%d") if exp_date_str else None
        allocations_data = [{
            "vendor_id": vendor_id,
            "allocated_quantity": alloc_qty,
            "purchase_rate": rate,
            "expected_supply_date": exp_date,
            "notes": request.form.get("notes")
        }]

    try:
        created_allocations = OrderMasterService.allocate_item_vendors(
            org_id=org_id,
            order_id=order_id,
            order_item_id=item_id,
            allocations_data=allocations_data,
            actor_id=actor_id,
        )
        db.session.commit()
        if request.is_json:
            return jsonify({"success": True, "count": len(created_allocations), "message": "Allocations saved successfully."})
        flash("Vendor allocation recorded successfully.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Allocation failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/procurements", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def create_procurement(order_id: int):
    """Issue a Purchase Order to a vendor from allocated items."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    if request.is_json:
        data = request.get_json() or {}
    else:
        data = {
            "vendor_id": request.form.get("vendor_id", type=int),
            "expected_delivery_date": request.form.get("expected_delivery_date"),
            "notes": request.form.get("notes"),
            "items": []
        }
        # Form checkboxes or multi-row items
        alloc_ids = request.form.getlist("allocation_id")
        for a_id in alloc_ids:
            qty = request.form.get(f"proc_qty_{a_id}")
            rate = request.form.get(f"proc_rate_{a_id}")
            data["items"].append({
                "allocation_id": int(a_id),
                "quantity": qty,
                "unit_rate": rate
            })

    try:
        exp_date = None
        exp_val = data.get("expected_delivery_date")
        if isinstance(exp_val, str) and exp_val.strip():
            exp_date = datetime.strptime(exp_val.strip(), "%Y-%m-%d")
        elif isinstance(exp_val, datetime):
            exp_date = exp_val

        po = ProcurementService.create_purchase_order(
            org_id=org_id,
            order_id=order_id,
            vendor_id=data.get("vendor_id"),
            items_data=data.get("items", []),
            expected_delivery_date=exp_date,
            notes=data.get("notes"),
            actor_id=actor_id,
        )
        try:
            order = OrderMaster.query.filter_by(id=order_id, organization_id=org_id).first()
            if order:
                OMSNotificationService.notify_procurement_po_issued(
                    org_id=org_id,
                    order=order,
                    po_number=po.po_number,
                    vendor_name=po.vendor.company_name if po.vendor else "Vendor",
                    amount=str(po.net_procurement_amount),
                    actor_id=actor_id,
                )
        except Exception:
            current_app.logger.warning("Failed to emit PO notification")
        db.session.commit()

        if request.is_json:
            return jsonify({"success": True, "po_id": po.id, "po_number": po.po_number, "message": f"PO {po.po_number} issued."})
        flash(f"Purchase Order {po.po_number} created successfully.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"PO creation failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/consignments", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def record_consignment(order_id: int):
    """Record transporter consignment for an order's Purchase Order."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    vendor_id = data.get("vendor_id", type=int) if not request.is_json else data.get("vendor_id")
    procurement_id = data.get("procurement_id", type=int) if not request.is_json else data.get("procurement_id")

    notes = data.get("notes") or ""
    if vendor_id:
        v = Vendor.query.filter_by(id=vendor_id, organization_id=org_id).first()
        if v:
            vendor_tag = f"[Vendor: {v.company_name or v.name}]"
            notes = f"{notes} {vendor_tag}".strip()

    items_data = data.get("items", []) if request.is_json else []
    if not items_data and not request.is_json:
        # Auto-include line items from form fields
        for k in request.form.keys():
            if k.startswith("cons_qty_"):
                proc_item_id = int(k.replace("cons_qty_", ""))
                qty = request.form.get(k)
                if qty and Decimal(str(qty)) > 0:
                    items_data.append({"procurement_item_id": proc_item_id, "shipped_quantity": qty})

    try:
        cons = ProcurementService.record_consignment(
            org_id=org_id,
            order_id=order_id,
            procurement_id=procurement_id,
            items_data=items_data,
            transporter_name=data.get("transporter_name"),
            tracking_number=data.get("tracking_number"),
            vehicle_number=data.get("vehicle_number"),
            driver_contact=data.get("driver_contact"),
            lr_number=data.get("lr_number"),
            eway_bill_number=data.get("eway_bill_number"),
            notes=notes or None,
            actor_id=actor_id,
        )
        driver_id_val = data.get("driver_id", type=int) if not request.is_json else data.get("driver_id")
        driver_vehicle_id_val = data.get("driver_vehicle_id", type=int) if not request.is_json else data.get("driver_vehicle_id")
        if driver_id_val:
            DriverService.assign_driver_to_order(
                org_id=org_id,
                order_id=order_id,
                driver_id=driver_id_val,
                driver_vehicle_id=driver_vehicle_id_val,
                consignment_id=cons.id,
                transporter_name=data.get("transporter_name"),
                remarks="Assigned while recording consignment",
                actor_id=actor_id,
            )
        db.session.commit()
        if request.is_json:
            return jsonify({"success": True, "consignment_number": cons.consignment_number, "message": f"Consignment {cons.consignment_number} recorded."})
        flash(f"Consignment {cons.consignment_number} recorded.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Consignment recording failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/consignments/<int:cons_id>/qc", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def record_consignment_qc(order_id: int, cons_id: int):
    """Record arrival inspection & QC for a consignment."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    items_qc = data.get("items_qc", []) if request.is_json else []
    if not items_qc and not request.is_json:
        for k in request.form.keys():
            if k.startswith("qc_accepted_"):
                c_item_id = int(k.replace("qc_accepted_", ""))
                acc = request.form.get(k, 0)
                dam = request.form.get(f"qc_damaged_{c_item_id}", 0)
                rej = request.form.get(f"qc_rejected_{c_item_id}", 0)
                rem = request.form.get(f"qc_remarks_{c_item_id}")
                items_qc.append({
                    "consignment_item_id": c_item_id,
                    "accepted_quantity": acc,
                    "damaged_quantity": dam,
                    "rejected_quantity": rej,
                    "qc_remarks": rem,
                })

    try:
        cons = ProcurementService.record_consignment_qc_arrival(
            org_id=org_id,
            consignment_id=cons_id,
            items_qc=items_qc,
            received_by_id=actor_id,
            notes=data.get("notes"),
            actor_id=actor_id,
        )
        try:
            order = OrderMaster.query.filter_by(id=order_id, organization_id=org_id).first()
            if order:
                tot_acc = sum(float(it.get("accepted_quantity", 0)) for it in items_qc)
                tot_rej = sum(float(it.get("rejected_quantity", 0)) for it in items_qc)
                OMSNotificationService.notify_consignment_arrival(
                    org_id=org_id,
                    order=order,
                    consignment_number=cons.consignment_number,
                    accepted_qty=tot_acc,
                    rejected_qty=tot_rej,
                    actor_id=actor_id,
                )
        except Exception:
            current_app.logger.warning("Failed to emit consignment QC notification")
        db.session.commit()

        if request.is_json:
            return jsonify({"success": True, "status": cons.status, "message": f"QC recorded for {cons.consignment_number}."})
        flash(f"QC recorded for {cons.consignment_number}.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"QC failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/deliveries", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def create_delivery(order_id: int):
    """Create a customer delivery challan."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    items_data = data.get("items", []) if request.is_json else []
    if not items_data and not request.is_json:
        for k in request.form.keys():
            if k.startswith("delv_qty_"):
                o_item_id = int(k.replace("delv_qty_", ""))
                qty = request.form.get(k)
                if qty and Decimal(str(qty)) > 0:
                    items_data.append({"order_item_id": o_item_id, "delivered_quantity": qty})

    try:
        delv = DeliveryService.create_delivery_challan(
            org_id=org_id,
            order_id=order_id,
            items_data=items_data,
            recipient_name=data.get("recipient_name"),
            recipient_phone=data.get("recipient_phone"),
            delivery_address=data.get("delivery_address"),
            challan_number=data.get("challan_number"),
            delivered_by_id=data.get("delivered_by_id", type=int) if not request.is_json else data.get("delivered_by_id"),
            notes=data.get("notes"),
            actor_id=actor_id,
        )
        db.session.commit()
        if request.is_json:
            return jsonify({"success": True, "delivery_number": delv.delivery_number, "message": f"Delivery challan {delv.delivery_number} created."})
        flash(f"Delivery challan {delv.delivery_number} created.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Delivery challan creation failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/deliveries/<int:delv_id>/confirm", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def confirm_delivery(order_id: int, delv_id: int):
    """Confirm site receipt of a delivery challan."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    items_conf = data.get("items_confirmation") if request.is_json else None

    try:
        delv = DeliveryService.confirm_delivery(
            org_id=org_id,
            delivery_id=delv_id,
            items_confirmation=items_conf,
            proof_doc_id=data.get("proof_doc_id"),
            notes=data.get("notes"),
            actor_id=actor_id,
        )
        try:
            order = OrderMaster.query.filter_by(id=order_id, organization_id=org_id).first()
            if order:
                OMSNotificationService.notify_delivery_dispatched(
                    org_id=org_id,
                    order=order,
                    delivery_number=delv.delivery_number,
                    actor_id=actor_id,
                )
        except Exception:
            current_app.logger.warning("Failed to emit delivery notification")
        db.session.commit()

        if request.is_json:
            return jsonify({"success": True, "message": f"Delivery {delv.delivery_number} confirmed."})
        flash(f"Delivery {delv.delivery_number} confirmed.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Delivery confirmation failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/upload-delivery-challan", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def upload_delivery_challan(order_id: int):
    """Upload physical/signed customer delivery challan document."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1
    wants_json = request.is_json or request.headers.get("Accept") == "application/json"

    file = request.files.get("file")
    if not file or not file.filename:
        if wants_json:
            return jsonify({"success": False, "error": "No delivery challan file selected"}), 400
        flash("Please select a delivery challan document to upload.", "order_error")
        return redirect(url_for("orders.detail_order", order_id=order_id))

    try:
        order = OrderMasterService.lock_order(org_id, order_id)
        challan_number = request.form.get("challan_number", "").strip() or None
        delivery_date_raw = request.form.get("delivery_date", "").strip()
        delivery_date = datetime.strptime(delivery_date_raw, "%Y-%m-%d") if delivery_date_raw else datetime.utcnow()
        recipient_name = request.form.get("recipient_name", "").strip() or (order.customer.name if order.customer else "Site Recipient")
        recipient_phone = request.form.get("recipient_phone", "").strip() or None
        delivery_address = request.form.get("delivery_address", "").strip() or order.shipping_address or order.site_address
        status_val = request.form.get("status", "").strip() or OrderDeliveryStatus.DELIVERED.value
        notes = request.form.get("notes", "").strip() or None

        doc_title = f"Delivery Challan - {challan_number}" if challan_number else f"Delivery Challan — {file.filename}"
        saved_doc = OMSDocumentService.save_order_document(
            org_id=org_id,
            order_id=order_id,
            file=file,
            document_type=OrderDocumentType.DELIVERY_CHALLAN.value,
            title=doc_title,
            uploaded_by_id=actor_id,
        )

        delv_number = DeliveryService.generate_delivery_number(org_id)
        delv = OrderDelivery(
            delivery_number=delv_number,
            order_id=order_id,
            organization_id=org_id,
            delivery_date=delivery_date,
            recipient_name=recipient_name,
            recipient_phone=recipient_phone,
            delivery_address=delivery_address,
            challan_number=challan_number or delv_number,
            status=status_val,
            delivered_by_id=actor_id,
            proof_of_delivery_document_id=saved_doc.id,
            notes=notes,
        )
        db.session.add(delv)

        if status_val == OrderDeliveryStatus.DELIVERED.value:
            for it in order.items:
                if not it.is_deleted:
                    it.delivered_quantity = it.quantity

        from services.oms.status_engine import OMSStatusEngine
        OMSStatusEngine.recalculate_delivery_status(order, actor_id=actor_id)
        OMSStatusEngine.synchronize_order_master_status(order, actor_id=actor_id)

        try:
            OMSNotificationService.notify_delivery_dispatched(
                org_id=org_id,
                order=order,
                delivery_number=delv.delivery_number,
                actor_id=actor_id,
            )
        except Exception:
            current_app.logger.warning("Failed to emit delivery dispatch notification")

        db.session.commit()

        if wants_json:
            return jsonify({
                "success": True,
                "message": f"Delivery challan {delv.challan_number} uploaded successfully.",
                "delivery_id": delv.id,
                "document_id": saved_doc.id,
            })
        flash(f"Delivery challan {delv.challan_number} uploaded successfully.", "order_success")

    except OMSError as e:
        db.session.rollback()
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Failed to upload delivery challan: {str(e)}", "order_error")
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Error uploading delivery challan")
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 500
        flash(f"An unexpected error occurred: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/deliveries/<int:delv_id>/delete", methods=["POST"])
@login_required
@require_roles("admin", "manager")
def delete_delivery(order_id: int, delv_id: int):
    """Delete / soft-delete a delivery challan."""
    org_id = _get_org_id()
    doc_id = request.form.get("doc_id", type=int)
    if delv_id and delv_id > 0:
        delv = OrderDelivery.query.filter_by(id=delv_id, order_id=order_id, organization_id=org_id, is_deleted=False).first()
        if delv:
            delv.is_deleted = True
            if delv.proof_of_delivery_document_id:
                doc = OrderDocument.query.filter_by(id=delv.proof_of_delivery_document_id, organization_id=org_id).first()
                if doc:
                    doc.is_deleted = True
    elif doc_id:
        doc = OrderDocument.query.filter_by(id=doc_id, order_id=order_id, organization_id=org_id).first()
        if doc:
            doc.is_deleted = True

    db.session.commit()
    flash("Delivery challan removed successfully.", "order_success")
    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/fitting-visits", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def schedule_fitting_visit(order_id: int):
    """Schedule a site installation/fitting visit."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    date_val = data.get("scheduled_date")
    if isinstance(date_val, str) and date_val.strip():
        sched_date = datetime.strptime(date_val.strip(), "%Y-%m-%d")
    elif isinstance(date_val, datetime):
        sched_date = date_val
    else:
        sched_date = datetime.utcnow()

    try:
        visit = DeliveryService.schedule_fitting_visit(
            org_id=org_id,
            order_id=order_id,
            scheduled_date=sched_date,
            technician_id=data.get("technician_id", type=int) if not request.is_json else data.get("technician_id"),
            notes=data.get("notes"),
            actor_id=actor_id,
        )
        db.session.commit()
        if request.is_json:
            return jsonify({"success": True, "visit_number": visit.visit_number, "message": f"Fitting visit {visit.visit_number} scheduled."})
        flash(f"Fitting visit {visit.visit_number} scheduled.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Scheduling visit failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/fitting-visits/<int:visit_id>/complete", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def complete_fitting_visit(order_id: int, visit_id: int):
    """Complete a site installation visit and record client signoff."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    signoff = True if data.get("client_signoff") in (True, "true", "on", "1") else False

    try:
        visit = DeliveryService.complete_fitting_visit(
            org_id=org_id,
            visit_id=visit_id,
            client_signoff=signoff,
            notes=data.get("notes"),
            actor_id=actor_id,
        )
        try:
            order = OrderMaster.query.filter_by(id=order_id, organization_id=org_id).first()
            if order:
                OMSNotificationService.notify_fitting_completed(
                    org_id=org_id,
                    order=order,
                    visit_number=visit.visit_number,
                    actor_id=actor_id,
                )
        except Exception:
            current_app.logger.warning("Failed to emit fitting completion notification")
        db.session.commit()

        if request.is_json:
            return jsonify({"success": True, "status": visit.status, "message": f"Visit {visit.visit_number} completed."})
        flash(f"Fitting visit {visit.visit_number} completed.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Completing visit failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/payments/allocate", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def allocate_payment(order_id: int):
    """Allocate customer payment to order ledger."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    payment_id = data.get("payment_id", type=int) if not request.is_json else data.get("payment_id")
    amount = data.get("allocated_amount")
    alloc_type = data.get("allocation_type", OrderPaymentAllocationType.DIRECT_PAYMENT.value)

    try:
        alloc = FinancialReconciliationService.allocate_customer_payment(
            org_id=org_id,
            order_id=order_id,
            payment_id=payment_id,
            allocated_amount=amount,
            allocation_type=alloc_type,
            invoice_id=data.get("invoice_id", type=int) if not request.is_json else data.get("invoice_id"),
            notes=data.get("notes"),
            actor_id=actor_id,
        )
        db.session.commit()
        if request.is_json:
            return jsonify({
                "success": True,
                "allocation_id": alloc.id,
                "message": "Payment allocated successfully.",
                "payload": _build_workplace_order_payload(org_id, order_id),
            })
        flash("Payment allocated successfully.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Payment allocation failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/vendor-bills", methods=["POST"])
@orders_bp.route("/<int:order_id>/vendor-bills", methods=["POST"], endpoint="record_vendor_bill")
@login_required
@require_roles("admin", "manager", "employee")
def create_vendor_bill(order_id: int):
    """Create 3-way matched vendor bill."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    procurement_id = data.get("procurement_id", type=int) if not request.is_json else data.get("procurement_id")
    bill_number = data.get("bill_number", "").strip()
    bill_date_val = data.get("bill_date")
    if isinstance(bill_date_val, str) and bill_date_val.strip():
        bill_date = datetime.strptime(bill_date_val.strip(), "%Y-%m-%d")
    elif isinstance(bill_date_val, datetime):
        bill_date = bill_date_val
    else:
        bill_date = datetime.utcnow()

    items_data = data.get("items", []) if request.is_json else []
    if not items_data and not request.is_json:
        for k in request.form.keys():
            if k.startswith("bill_qty_"):
                po_item_id = int(k.replace("bill_qty_", ""))
                qty = request.form.get(k)
                rate = request.form.get(f"bill_rate_{po_item_id}")
                tax = request.form.get(f"bill_tax_{po_item_id}", 0)
                if qty and Decimal(str(qty)) > 0:
                    items_data.append({
                        "procurement_item_id": po_item_id,
                        "billed_quantity": qty,
                        "unit_rate": rate,
                        "tax_amount": tax,
                    })

    try:
        bill = FinancialReconciliationService.create_vendor_bill(
            org_id=org_id,
            order_id=order_id,
            procurement_id=procurement_id,
            bill_number=bill_number,
            bill_date=bill_date,
            items_data=items_data,
            notes=data.get("notes"),
            actor_id=actor_id,
        )
        db.session.commit()
        if request.is_json:
            return jsonify({
                "success": True,
                "bill_id": bill.id,
                "bill_number": bill.bill_number,
                "message": f"Bill {bill.bill_number} created.",
                "payload": _build_workplace_order_payload(org_id, order_id),
            })
        flash(f"Vendor bill {bill.bill_number} created successfully.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Vendor bill creation failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/vendor-payments", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def record_vendor_payment(order_id: int):
    """Record payment payout against a vendor bill."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    bill_id = data.get("bill_id", type=int) if not request.is_json else data.get("bill_id")
    amount = data.get("amount")
    mode = data.get("payment_mode", "NEFT/RTGS")

    try:
        vpay = FinancialReconciliationService.record_vendor_payment(
            org_id=org_id,
            bill_id=bill_id,
            amount=amount,
            payment_mode=mode,
            payment_reference=data.get("payment_reference"),
            transaction_reference=data.get("transaction_reference"),
            notes=data.get("notes"),
            actor_id=actor_id,
        )
        db.session.commit()
        if request.is_json:
            return jsonify({
                "success": True,
                "payment_reference": vpay.payment_reference,
                "message": f"Vendor payment {vpay.payment_reference} recorded.",
                "payload": _build_workplace_order_payload(org_id, order_id),
            })
        flash(f"Vendor payment {vpay.payment_reference} recorded.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Vendor payment failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/financials", methods=["GET"])
@login_required
@require_roles("admin", "manager", "employee")
def order_financials(order_id: int):
    """Get full financial reconciliation metrics and profit margins."""
    org_id = _get_org_id()
    try:
        data = FinancialReconciliationService.reconcile_order_financials(org_id, order_id)
        return jsonify({"success": True, "financials": data})
    except OMSError as e:
        return jsonify({"success": False, "error": str(e)}), 400



@orders_bp.route("/<int:order_id>/close", methods=["POST"])
@login_required
@require_roles("admin", "manager")
def exceptional_close(order_id: int):
    """Exceptional closure (force cancel / terminate) of an order."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    closure_type = data.get("closure_type", OrderClosureType.CANCELLED.value)
    reason = data.get("closure_reason", "").strip()
    impact = data.get("financial_impact_notes")

    try:
        closure = OrderMasterService.exceptional_close_order(
            org_id=org_id,
            order_id=order_id,
            closure_type=closure_type,
            closure_reason=reason,
            financial_impact_notes=impact,
            actor_id=actor_id,
        )
        db.session.commit()
        if request.is_json:
            return jsonify({"success": True, "closure_type": closure.closure_type, "message": f"Order closed as {closure_type}."})
        flash(f"Order closed as {closure_type}.", "order_warning")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Closure failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/revisions", methods=["POST"])
@login_required
@require_roles("admin", "manager")
def create_revision(order_id: int):
    """Create an immutable snapshot revision of the order."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    data = request.get_json() if request.is_json else request.form
    reason = data.get("change_reason", "").strip()

    try:
        rev = OrderMasterService.create_order_revision(
            org_id=org_id,
            order_id=order_id,
            change_reason=reason,
            actor_id=actor_id,
        )
        db.session.commit()
        if request.is_json:
            return jsonify({"success": True, "revision_number": rev.revision_number, "message": f"Revision {rev.revision_number} generated."})
        flash(f"Revision {rev.revision_number} generated.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Revision creation failed: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/documents/upload", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def upload_order_document(order_id: int):
    """Securely upload one or more order documents with tenant isolation and quota checks."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1

    uploaded_files = (
        request.files.getlist("files")
        or request.files.getlist("files[]")
        or request.files.getlist("file")
    )
    valid_files = [f for f in uploaded_files if f and getattr(f, "filename", None) and f.filename.strip()]
    doc_type = request.form.get("document_type", OrderDocumentType.OTHER.value)
    title = (request.form.get("title") or "").strip()
    is_cust_visible = request.form.get("is_customer_visible") in ("true", "1", "True", True)
    wants_json = request.is_json or request.headers.get("Accept") == "application/json"

    if not valid_files:
        msg = "Please select at least one document to upload."
        if wants_json:
            return jsonify({"success": False, "error": msg}), 400
        flash(msg, "order_error")
        return redirect(url_for("orders.detail_order", order_id=order_id))

    saved_docs = []
    errors = []

    for f in valid_files:
        if len(valid_files) == 1:
            doc_title = title if title else f.filename
        else:
            doc_title = f"{title} - {f.filename}" if title else f.filename

        try:
            doc = OMSDocumentService.save_order_document(
                org_id=org_id,
                order_id=order_id,
                file=f,
                document_type=doc_type,
                title=doc_title,
                is_customer_visible=is_cust_visible,
                uploaded_by_id=actor_id,
            )
            saved_docs.append(doc)
        except OMSError as e:
            errors.append(f"{f.filename}: {str(e)}")
        except Exception as e:
            current_app.logger.exception(f"Unexpected error uploading document {f.filename}")
            errors.append(f"{f.filename}: {str(e)}")

    if not saved_docs and errors:
        err_msg = "Upload failed: " + "; ".join(errors)
        if wants_json:
            return jsonify({"success": False, "error": err_msg}), 400
        flash(err_msg, "order_error")
        return redirect(url_for("orders.detail_order", order_id=order_id))

    success_msg = f"{len(saved_docs)} document(s) uploaded successfully."
    if errors:
        success_msg += f" Note: {len(errors)} file(s) failed: " + "; ".join(errors)

    if wants_json:
        resp_payload = {
            "success": True,
            "uploaded_count": len(saved_docs),
            "documents": [
                {
                    "document_id": d.id,
                    "title": d.title,
                    "document_type": d.document_type,
                    "file_size": d.file_size,
                }
                for d in saved_docs
            ],
            "message": success_msg,
        }
        if len(saved_docs) == 1:
            resp_payload["document_id"] = saved_docs[0].id
        return jsonify(resp_payload), 201

    flash(success_msg, "order_success" if not errors else "order_warning")
    return redirect(url_for("orders.detail_order", order_id=order_id))



@orders_bp.route("/<int:order_id>/documents/<int:doc_id>/download", methods=["GET"])
@login_required
def download_order_document(order_id: int, doc_id: int):
    """Download an order document with strict tenant verification."""
    org_id = _get_org_id()
    try:
        doc, file_path = OMSDocumentService.get_document_for_download(
            org_id=org_id,
            order_id=order_id,
            doc_id=doc_id,
        )
        download_name = doc.title
        ext = file_path.rsplit(".", 1)[-1].lower() if "." in file_path else ""
        if ext and not download_name.lower().endswith(f".{ext}"):
            download_name = f"{download_name}.{ext}"

        return send_file(
            file_path,
            as_attachment=True,
            download_name=download_name,
            mimetype=doc.mime_type or "application/octet-stream",
        )
    except OMSError as e:
        flash(str(e), "order_error")
        return redirect(url_for("orders.detail_order", order_id=order_id))


@orders_bp.route("/<int:order_id>/vendor-proforma-invoice", methods=["POST"])
@login_required
@require_roles("admin", "manager", "employee")
def upload_vendor_proforma_invoice(order_id: int):
    """Upload a Vendor Proforma Invoice in the Order Cockpit Procurement tab."""
    org_id = _get_org_id()
    actor_id = _get_actor_id() or 1
    wants_json = request.is_json or request.headers.get("Accept") == "application/json"

    order = OrderMaster.query.filter_by(id=order_id, organization_id=org_id).first()
    if not order:
        if wants_json:
            return jsonify({"success": False, "error": "Order not found."}), 404
        flash("Order not found.", "order_error")
        return redirect(url_for("orders.list_orders"))

    vendor_id = request.form.get("vendor_id", type=int)
    if not vendor_id:
        if wants_json:
            return jsonify({"success": False, "error": "Please select a supplier / vendor."}), 400
        flash("Please select a vendor.", "order_error")
        return redirect(url_for("orders.detail_order", order_id=order_id))

    vendor = Vendor.query.filter_by(id=vendor_id, organization_id=org_id, is_deleted=False).first()
    if not vendor:
        if wants_json:
            return jsonify({"success": False, "error": f"Vendor #{vendor_id} not found."}), 404
        flash("Vendor not found.", "order_error")
        return redirect(url_for("orders.detail_order", order_id=order_id))

    file = request.files.get("file")
    if not file or not file.filename:
        if wants_json:
            return jsonify({"success": False, "error": "Please select a proforma invoice file to upload."}), 400
        flash("Please select a proforma invoice file to upload.", "order_error")
        return redirect(url_for("orders.detail_order", order_id=order_id))

    pi_number = request.form.get("pi_number", "").strip()
    notes = request.form.get("notes", "").strip()
    title_suffix = f" - {pi_number}" if pi_number else f" - {file.filename}"
    doc_title = f"Vendor PI: {vendor.company_name}{title_suffix}"

    try:
        saved_doc = OMSDocumentService.save_order_document(
            org_id=org_id,
            order_id=order.id,
            file=file,
            document_type=OrderDocumentType.VENDOR_PROFORMA_INVOICE.value,
            title=doc_title,
            is_customer_visible=False,
            uploaded_by_id=actor_id,
        )

        # Synchronize with VendorDocument master
        v_doc = VendorDocument(
            vendor_id=vendor.id,
            filename=os.path.basename(saved_doc.file_path),
            original_name=file.filename,
            file_type=file.filename.rsplit(".", 1)[-1].lower() if "." in file.filename else None,
            file_size=saved_doc.file_size,
            document_type="Proforma Invoice",
            description=f"Master Order {order.master_order_number} {f'(Ref: {pi_number})' if pi_number else ''} {f'- {notes}' if notes else ''}".strip(),
            uploaded_by=actor_id,
            organization_id=org_id,
        )
        db.session.add(v_doc)
        db.session.commit()

        if wants_json:
            return jsonify({
                "success": True,
                "message": f"Proforma invoice for {vendor.company_name} uploaded successfully.",
                "document_id": saved_doc.id,
                "title": saved_doc.title,
            }), 201

        flash(f"Vendor Proforma Invoice for {vendor.company_name} uploaded successfully.", "order_success")
    except OMSError as e:
        db.session.rollback()
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 400
        flash(f"Upload failed: {str(e)}", "order_error")
    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Unexpected error uploading vendor proforma invoice")
        if wants_json:
            return jsonify({"success": False, "error": str(e)}), 500
        flash(f"An unexpected error occurred: {str(e)}", "order_error")

    return redirect(url_for("orders.detail_order", order_id=order_id))

