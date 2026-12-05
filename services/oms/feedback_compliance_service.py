"""
services/oms/feedback_compliance_service.py
Service managing OMS Order Feedback, Complaints, Resolution Tracking,
and Live Multi-Gate Compliance Scoring.
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import OperationalError, ProgrammingError

from model import (
    db,
    OrderMaster,
    OrderFeedbackCompliance,
    OrderStatusHistory,
    OrderDocumentType,
    OrderFittingStatus,
    OrderCustomerPaymentStatus,
    OrderVendorPaymentStatus,
)
from . import OMSValidationError, OMSTenantIsolationError
from .order_master_service import OrderMasterService


class FeedbackComplianceService:
    """Manages structured feedback/complaints and derives live order compliance scorecards."""

    ENTRY_TYPES = ("CUSTOMER_FEEDBACK", "COMPLAINT", "COMPLIANCE_CHECK", "INTERNAL_REMARK")
    CATEGORIES = ("QUALITY", "DELIVERY", "INSTALLATION", "BILLING", "DOCUMENTATION", "SAFETY", "SERVICE", "GENERAL")
    SEVERITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
    STATUSES = ("OPEN", "IN_REVIEW", "RESOLVED", "VERIFIED", "WAIVED")

    @staticmethod
    def _serialize_entry(entry: OrderFeedbackCompliance, order_obj: Optional[OrderMaster] = None) -> Dict[str, Any]:
        ord_ref = order_obj or getattr(entry, "order", None)
        return {
            "id": entry.id,
            "order_id": entry.order_id,
            "order_num": ord_ref.master_order_number if ord_ref else f"ORD-{entry.order_id}",
            "client_name": ord_ref.client_name if ord_ref else "—",
            "entry_type": entry.entry_type,
            "category": entry.category,
            "rating": entry.rating,
            "severity": entry.severity,
            "compliance_status": entry.compliance_status,
            "subject": entry.subject,
            "details": entry.details,
            "resolution_notes": entry.resolution_notes or "",
            "reported_by_name": entry.reported_by_name or (ord_ref.client_name if ord_ref else "Internal"),
            "created_by": entry.created_by.name if entry.created_by else "System",
            "resolved_by": entry.resolved_by.name if entry.resolved_by else None,
            "resolved_at": entry.resolved_at.strftime("%d %b %Y, %I:%M %p") if entry.resolved_at else None,
            "created_at": entry.created_at.strftime("%d %b %Y, %I:%M %p") if entry.created_at else "—",
            "created_at_iso": entry.created_at.isoformat() if entry.created_at else "",
        }

    @classmethod
    def list_entries(cls, org_id: int, order_id: Optional[int] = None, limit: int = 120) -> List[Dict[str, Any]]:
        """List structured feedback & compliance entries for an org or specific order."""
        try:
            q = (
                OrderFeedbackCompliance.query
                .filter(
                    OrderFeedbackCompliance.organization_id == org_id,
                    OrderFeedbackCompliance.is_deleted.isnot(True),
                )
            )
            if order_id is not None:
                q = q.filter(OrderFeedbackCompliance.order_id == order_id)
            rows = (
                q.order_by(OrderFeedbackCompliance.created_at.desc(), OrderFeedbackCompliance.id.desc())
                .limit(limit)
                .all()
            )
            return [cls._serialize_entry(r) for r in rows]
        except (OperationalError, ProgrammingError):
            # Safe fallback if migration has not yet been applied in a live environment
            return []

    @classmethod
    def create_entry(
        cls,
        org_id: int,
        order_id: int,
        entry_type: str,
        subject: str,
        details: str,
        category: str = "GENERAL",
        rating: Optional[Any] = None,
        severity: str = "MEDIUM",
        compliance_status: Optional[str] = None,
        reported_by_name: Optional[str] = None,
        actor_id: Optional[int] = None,
    ) -> OrderFeedbackCompliance:
        """Create a tenant-isolated feedback, complaint, or compliance entry."""
        order = OrderMasterService.lock_order(org_id, order_id)

        e_type = (entry_type or "CUSTOMER_FEEDBACK").strip().upper()
        if e_type not in cls.ENTRY_TYPES:
            raise OMSValidationError(f"Invalid entry type '{e_type}'. Allowed: {', '.join(cls.ENTRY_TYPES)}.")

        cat = (category or "GENERAL").strip().upper()
        if cat not in cls.CATEGORIES:
            cat = "GENERAL"

        sev = (severity or "MEDIUM").strip().upper()
        if sev not in cls.SEVERITIES:
            sev = "MEDIUM"

        clean_subj = (subject or "").strip()
        clean_det = (details or "").strip()
        if not clean_subj:
            raise OMSValidationError("Subject / summary is required.")
        if not clean_det:
            raise OMSValidationError("Detailed remarks are required.")

        parsed_rating = None
        if rating not in (None, "", "null"):
            try:
                parsed_rating = int(rating)
            except (ValueError, TypeError):
                raise OMSValidationError("Rating must be an integer between 1 and 5.")
            if parsed_rating < 1 or parsed_rating > 5:
                raise OMSValidationError("Rating must be between 1 and 5.")

        default_status = "VERIFIED" if e_type == "CUSTOMER_FEEDBACK" else "OPEN"
        c_status = (compliance_status or default_status).strip().upper()
        if c_status not in cls.STATUSES:
            c_status = default_status

        entry = OrderFeedbackCompliance(
            organization_id=org_id,
            order_id=order.id,
            entry_type=e_type,
            category=cat,
            rating=parsed_rating,
            severity=sev,
            compliance_status=c_status,
            subject=clean_subj[:200],
            details=clean_det,
            reported_by_name=(reported_by_name or "").strip()[:120] or order.client_name,
            created_by_id=actor_id or order.created_by_id,
            resolved_by_id=(actor_id or order.created_by_id) if c_status in ("RESOLVED", "VERIFIED", "WAIVED") else None,
            resolved_at=datetime.utcnow() if c_status in ("RESOLVED", "VERIFIED", "WAIVED") else None,
        )
        db.session.add(entry)
        db.session.flush()

        rating_str = f" ({parsed_rating}/5★)" if parsed_rating else ""
        hist = OrderStatusHistory(
            order_id=order.id,
            organization_id=org_id,
            status_type="FEEDBACK_COMPLIANCE",
            from_status=None,
            to_status=c_status,
            remarks=f"[{e_type.replace('_', ' ')} · {cat}{rating_str}] {clean_subj}",
            changed_by_id=actor_id or order.created_by_id,
        )
        db.session.add(hist)
        db.session.flush()
        return entry

    @classmethod
    def update_entry_status(
        cls,
        org_id: int,
        entry_id: int,
        new_status: str,
        resolution_notes: Optional[str] = None,
        actor_id: Optional[int] = None,
    ) -> OrderFeedbackCompliance:
        """Transition compliance/complaint status and record resolution audit notes."""
        entry = OrderFeedbackCompliance.query.filter_by(
            id=entry_id,
            organization_id=org_id,
            is_deleted=False,
        ).first()
        if not entry:
            raise OMSTenantIsolationError(f"Feedback/Compliance entry #{entry_id} not found in organization {org_id}.")

        target_status = (new_status or "").strip().upper()
        if target_status not in cls.STATUSES:
            raise OMSValidationError(f"Invalid status '{target_status}'. Allowed: {', '.join(cls.STATUSES)}.")

        prev_status = entry.compliance_status
        entry.compliance_status = target_status
        if resolution_notes is not None and resolution_notes.strip():
            entry.resolution_notes = resolution_notes.strip()

        if target_status in ("RESOLVED", "VERIFIED", "WAIVED"):
            entry.resolved_by_id = actor_id or entry.created_by_id
            entry.resolved_at = datetime.utcnow()
        elif target_status in ("OPEN", "IN_REVIEW"):
            entry.resolved_by_id = None
            entry.resolved_at = None

        entry.updated_at = datetime.utcnow()

        hist = OrderStatusHistory(
            order_id=entry.order_id,
            organization_id=org_id,
            status_type="FEEDBACK_COMPLIANCE",
            from_status=prev_status,
            to_status=target_status,
            remarks=f"{entry.subject}: {(resolution_notes or '').strip() or f'Status updated to {target_status}'}",
            changed_by_id=actor_id or entry.created_by_id or 1,
        )
        db.session.add(hist)
        db.session.flush()
        return entry

    @classmethod
    def compute_order_compliance(
        cls,
        order: OrderMaster,
        structured_entries: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Compute deterministic 6-gate compliance scorecard from live OMS & document records."""
        docs = [d for d in (order.documents or []) if not getattr(d, "is_deleted", False)]
        doc_types = {d.document_type for d in docs}
        consignments = [c for c in (order.consignments or []) if not getattr(c, "is_deleted", False)]
        deliveries = [d for d in (order.deliveries or []) if not getattr(d, "is_deleted", False)]
        fittings = [f for f in (order.fitting_visits or []) if not getattr(f, "is_deleted", False)]
        procs = [p for p in (order.procurements or []) if not getattr(p, "is_deleted", False)]
        bills = [b for b in (order.vendor_bills or []) if not getattr(b, "is_deleted", False)]
        entries = structured_entries if structured_entries is not None else cls.list_entries(order.organization_id, order.id)

        # Gate 1: Commercial & Order Docs
        has_comm_docs = bool(
            doc_types.intersection({
                OrderDocumentType.QUOTATION.value,
                OrderDocumentType.CUSTOMER_INVOICE.value,
                OrderDocumentType.PAYMENT_RECEIPT.value,
            })
            or order.quotation_id
            or order.customer_po_number
        )
        gate_comm = {
            "key": "DOC_COMMERCIAL",
            "label": "Commercial & Order Authorization",
            "requirement": "Quotation / Customer PO / Commercial Doc",
            "evidence": (
                f"{len(docs)} doc(s) uploaded"
                if docs else ("Linked Quotation / PO" if (order.quotation_id or order.customer_po_number) else "Missing commercial ref")
            ),
            "status": "PASSED" if has_comm_docs else "PENDING",
            "notes": order.customer_po_number or "Track customer authorization documents",
        }

        # Gate 2: Procurement & Vendor Bills
        if not procs and not order.vendor_allocations:
            gate_proc = {
                "key": "PROCUREMENT_BILL",
                "label": "Vendor PO & Tax Invoices",
                "requirement": "Supplier PI / PO & GST Vendor Bills",
                "evidence": "No supplier procurement",
                "status": "NA",
                "notes": "No vendor procurement recorded yet",
            }
        else:
            has_vendor_docs = bool(bills or doc_types.intersection({OrderDocumentType.PURCHASE_ORDER.value, OrderDocumentType.VENDOR_BILL.value, OrderDocumentType.VENDOR_PROFORMA_INVOICE.value}))
            gate_proc = {
                "key": "PROCUREMENT_BILL",
                "label": "Vendor PO & Tax Invoices",
                "requirement": f"{len(procs)} PO(s) · Vendor Bills / PI",
                "evidence": f"{len(bills)} bill(s) recorded",
                "status": "PASSED" if has_vendor_docs else "PENDING",
                "notes": "3-way AP compliance verified" if bills else "Record vendor bill or upload Supplier PI",
            }

        # Gate 3: Pre-Dispatch Arrival QC
        qc_total = 0
        qc_passed = 0
        qc_failed = 0
        qc_pending = 0
        for c in consignments:
            for ci in (c.items or []):
                if getattr(ci, "is_deleted", False):
                    continue
                qc_total += 1
                st = str(getattr(ci, "qc_status", "PENDING") or "PENDING").upper()
                if st in ("PASSED", "ACCEPTED"):
                    qc_passed += 1
                elif st in ("FAILED", "REJECTED", "PARTIAL"):
                    qc_failed += 1
                else:
                    qc_pending += 1

        if qc_total == 0:
            qc_gate_status = "PENDING" if procs or consignments else "NA"
            qc_evidence = "No consignment items inspected"
        elif qc_failed > 0:
            qc_gate_status = "FAILED"
            qc_evidence = f"{qc_failed} failed/partial · {qc_passed}/{qc_total} passed"
        elif qc_pending > 0:
            qc_gate_status = "PENDING"
            qc_evidence = f"{qc_passed}/{qc_total} passed · {qc_pending} pending"
        else:
            qc_gate_status = "PASSED"
            qc_evidence = f"{qc_passed}/{qc_total} QC passed"

        gate_qc = {
            "key": "PRE_DISPATCH_QC",
            "label": "Pre-Dispatch Material QC",
            "requirement": "100% consignment items pass QC",
            "evidence": qc_evidence,
            "status": qc_gate_status,
            "notes": "Inspect damaged/rejected items" if qc_failed > 0 else "Zero defect dispatch gate",
        }

        # Gate 4: POD & Delivery Challan Sign-off
        pod_signed_cnt = sum(1 for c in consignments if getattr(c, "pod_signed", False))
        has_challan_doc = OrderDocumentType.DELIVERY_CHALLAN.value in doc_types
        if not consignments and not deliveries:
            pod_status = "NA" if order.status == "DRAFT" else "PENDING"
            pod_evidence = "Not dispatched yet"
        elif (consignments and pod_signed_cnt == len(consignments)) or (deliveries and any(d.status == "DELIVERED" for d in deliveries)) or has_challan_doc:
            pod_status = "PASSED" if (not consignments or pod_signed_cnt == len(consignments) or has_challan_doc) else "PENDING"
            pod_evidence = f"{pod_signed_cnt}/{len(consignments)} POD signed · {len(deliveries)} challan(s)"
        else:
            pod_status = "PENDING"
            pod_evidence = f"{pod_signed_cnt}/{len(consignments)} POD signed"

        gate_pod = {
            "key": "POD_SIGNOFF",
            "label": "POD & Delivery Challan",
            "requirement": "Signed Proof of Delivery / Challan",
            "evidence": pod_evidence,
            "status": pod_status,
            "notes": "Upload signed Delivery Challan / mark POD signed",
        }

        # Gate 5: Site Unloading & Fitting Sign-off
        fit_signed_cnt = sum(1 for f in fittings if getattr(f, "client_signoff", False))
        if order.fitting_status == OrderFittingStatus.NOT_REQUIRED.value:
            fit_gate_status = "NA"
            fit_evidence = "Fitting not required"
        elif fittings and fit_signed_cnt == len(fittings):
            fit_gate_status = "PASSED"
            fit_evidence = f"{fit_signed_cnt}/{len(fittings)} visit(s) signed off"
        else:
            fit_gate_status = "PENDING"
            fit_evidence = f"{fit_signed_cnt}/{len(fittings)} visit(s) signed off"

        gate_fit = {
            "key": "FITTING_SIGNOFF",
            "label": "Site Fitting Client Sign-off",
            "requirement": "Technician visit & client handover sign-off",
            "evidence": fit_evidence,
            "status": fit_gate_status,
            "notes": "Mandatory before final closure" if fit_gate_status == "PENDING" else "Handover sign-off complete",
        }

        # Gate 6: Financial Closure Compliance
        cust_ok = order.customer_payment_status in (
            OrderCustomerPaymentStatus.PAID.value,
            OrderCustomerPaymentStatus.OVERPAID.value,
        )
        vend_ok = (not bills) or order.vendor_payment_status == OrderVendorPaymentStatus.PAID.value
        if cust_ok and vend_ok:
            fin_status = "PASSED"
        elif order.customer_payment_status == OrderCustomerPaymentStatus.UNPAID.value and float(order.net_order_amount or 0) <= 0:
            fin_status = "NA"
        else:
            fin_status = "PENDING"

        gate_fin = {
            "key": "FINANCIAL_SETTLEMENT",
            "label": "Financial Settlement",
            "requirement": "Customer receivables & vendor payables settled",
            "evidence": f"Cust: {order.customer_payment_status.replace('_', ' ')} · Vend: {order.vendor_payment_status.replace('_', ' ')}",
            "status": fin_status,
            "notes": "Collect balance due & clear vendor bills" if fin_status == "PENDING" else "Accounts reconciled",
        }

        gates = [gate_comm, gate_proc, gate_qc, gate_pod, gate_fit, gate_fin]
        applicable = [g for g in gates if g["status"] != "NA"]
        passed = [g for g in applicable if g["status"] == "PASSED"]
        failed = [g for g in applicable if g["status"] == "FAILED"]

        open_entries = [e for e in entries if e["compliance_status"] in ("OPEN", "IN_REVIEW")]
        resolved_entries = [e for e in entries if e["compliance_status"] in ("RESOLVED", "VERIFIED", "WAIVED")]
        ratings = [e["rating"] for e in entries if e.get("rating") is not None]
        avg_rating = round(sum(ratings) / len(ratings), 1) if ratings else None

        score_pct = round((len(passed) / len(applicable)) * 100) if applicable else 100
        has_critical_blocker = bool(
            failed
            or any(e["severity"] in ("HIGH", "CRITICAL") and e["compliance_status"] in ("OPEN", "IN_REVIEW") for e in entries)
        )
        if has_critical_blocker or score_pct < 50:
            compliance_label = "NON_COMPLIANT" if (has_critical_blocker or score_pct == 0) else "NEEDS_ATTENTION"
        elif score_pct == 100 and not open_entries:
            compliance_label = "COMPLIANT"
        else:
            compliance_label = "NEEDS_ATTENTION"

        return {
            "score_pct": score_pct,
            "passed_gates": len(passed),
            "applicable_gates": len(applicable),
            "failed_gates": len(failed),
            "compliance_label": compliance_label,
            "pod_signed_count": pod_signed_cnt,
            "consignment_count": len(consignments),
            "fitting_signed_count": fit_signed_cnt,
            "fitting_visit_count": len(fittings),
            "qc_passed_count": qc_passed,
            "qc_failed_count": qc_failed,
            "qc_pending_count": qc_pending,
            "docs_count": len(docs),
            "open_issues_count": len(open_entries),
            "resolved_issues_count": len(resolved_entries),
            "feedback_count": len(entries),
            "avg_rating": avg_rating,
            "gates": gates,
        }
