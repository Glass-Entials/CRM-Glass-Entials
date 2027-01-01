"""Shared Payments domain service: recording, modes (NEFT/RTGS/IMPS/UPI/Cheque/Cash), allocations & reconciliation."""

from __future__ import annotations

import datetime
import os
import uuid
from decimal import Decimal
from typing import Optional

from sqlalchemy import func
from werkzeug.utils import secure_filename

from accounts.security.db_guard import accounts_oms_reconcile_context
from model import (
    AccInvoicePaymentAllocation,
    AccOrganization,
    AccPaymentDetail,
    AccUser,
    Customer,
    Employee,
    Invoice,
    InvoiceStatus,
    Notification,
    OrderMaster,
    Payment,
    PaymentDocument,
    PaymentMode,
    PaymentPriority,
    PaymentRemark,
    PaymentStatus,
    db,
)
from services.finance import static_uploads_dir
from services.finance.invoices_service import (
    get_invoice_paid_amount,
    sync_invoice_payment_status,
)
from utils.security import tenant_record_id

# Supported canonical UI / accounting modes per GlassEntials requirements
CANONICAL_PAYMENT_MODES: tuple[str, ...] = (
    "NEFT",
    "RTGS",
    "IMPS",
    "UPI",
    "Cheque",
    "Cash",
    "Bank Transfer",
    "Card",
)

_DB_MODE_MAP: dict[str, PaymentMode] = {
    "neft": PaymentMode.BANK_TRANSFER,
    "rtgs": PaymentMode.BANK_TRANSFER,
    "imps": PaymentMode.BANK_TRANSFER,
    "bank transfer": PaymentMode.BANK_TRANSFER,
    "upi": PaymentMode.UPI,
    "cheque": PaymentMode.CHEQUE,
    "cash": PaymentMode.CASH,
    "card": PaymentMode.CARD,
}

_ALLOWED_DOC_EXTENSIONS = {
    "png",
    "jpg",
    "jpeg",
    "gif",
    "webp",
    "pdf",
    "doc",
    "docx",
    "xls",
    "xlsx",
}


def normalize_payment_method(raw_mode: Optional[str]) -> tuple[Optional[PaymentMode], Optional[str]]:
    """Map rich method (`NEFT`, `RTGS`, `IMPS`, `UPI`, `Cheque`, `Cash`, `Card`) to `(db_enum, display_label)`."""
    cleaned = str(raw_mode or "").strip()
    if not cleaned:
        return None, None
    key = cleaned.lower()
    if key not in _DB_MODE_MAP:
        raise ValueError(
            f"Unsupported payment mode '{cleaned}'. Choose one of: {', '.join(CANONICAL_PAYMENT_MODES)}."
        )
    # Canonical casing
    for label in CANONICAL_PAYMENT_MODES:
        if label.lower() == key:
            return _DB_MODE_MAP[key], label
    return _DB_MODE_MAP[key], cleaned


def display_payment_method(payment: Payment, detail: Optional[AccPaymentDetail] = None) -> str:
    """Return specific transfer channel (`NEFT`/`RTGS`/`IMPS`) if recorded, else enum value."""
    if detail and detail.payment_method:
        return detail.payment_method
    if payment.payment_mode:
        return (
            payment.payment_mode.value
            if hasattr(payment.payment_mode, "value")
            else str(payment.payment_mode)
        )
    return "—"


def next_payment_number(crm_org_id: int) -> str:
    """Generate sequential payment number like PAY-00042 without collisions."""
    last = (
        Payment.query.filter_by(organization_id=int(crm_org_id))
        .order_by(Payment.id.desc())
        .first()
    )
    seq = (int(last.id) + 1) if last else 1
    while Payment.query.filter_by(payment_number=f"PAY-{seq:05d}").first():
        seq += 1
    return f"PAY-{seq:05d}"


def payment_allocated_total(payment_id: int, crm_org_id: int) -> Decimal:
    """Return total invoice allocation amount already applied for `payment_id`."""
    total = (
        db.session.query(
            func.coalesce(func.sum(AccInvoicePaymentAllocation.allocated_amount), Decimal("0.00"))
        )
        .filter(
            AccInvoicePaymentAllocation.crm_organization_id == int(crm_org_id),
            AccInvoicePaymentAllocation.payment_id == int(payment_id),
            AccInvoicePaymentAllocation.invoice_id.isnot(None),
            AccInvoicePaymentAllocation.is_deleted.isnot(True),
        )
        .scalar()
    )
    return Decimal(str(total or "0.00"))


def payment_unallocated_balance(payment: Payment) -> Decimal:
    """Return unallocated advance/credit remaining on `payment`."""
    amt = Decimal(str(payment.amount or "0.00"))
    used = payment_allocated_total(payment.id, payment.organization_id)
    return max(Decimal("0.00"), amt - used)


def save_payment_documents(payment: Payment, files, uploader_user_id: Optional[int]) -> int:
    """Save uploaded proof files safely into shared receipts storage and create `PaymentDocument` rows."""
    saved = 0
    upload_dir = static_uploads_dir("receipts")
    for file in files or []:
        if not file or not getattr(file, "filename", ""):
            continue
        if "." not in file.filename:
            continue
        ext = file.filename.rsplit(".", 1)[1].lower()
        if ext not in _ALLOWED_DOC_EXTENSIONS:
            continue
        unique_name = f"{uuid.uuid4().hex}.{ext}"
        file.save(os.path.join(upload_dir, unique_name))
        db.session.add(
            PaymentDocument(
                payment_id=payment.id,
                filename=unique_name,
                original_name=secure_filename(file.filename) or unique_name,
                file_type=ext,
                uploaded_by=uploader_user_id,
            )
        )
        saved += 1
    return saved


def create_payment_record(
    *,
    acc_org: AccOrganization,
    acc_user: AccUser,
    crm_org_id: int,
    form,
    files=None,
    actor_employee_id: Optional[int] = None,
) -> Payment:
    """Create a Due/Scheduled or immediately Received/Advance payment, optionally allocating to an Invoice."""
    customer_id = tenant_record_id(Customer, form.get("customer_id"), crm_org_id, is_deleted=False)
    cust_obj = db.session.get(Customer, customer_id) if customer_id else None

    cust_name = ((form.get("customer_name") or (cust_obj.name if cust_obj else None)) or "").strip()
    comp_name = ((form.get("company_name") or (cust_obj.company if cust_obj else None)) or "").strip() or None
    mobile = ((form.get("mobile") or (cust_obj.phone_number if cust_obj else None)) or "").strip()
    email = ((form.get("email") or (cust_obj.email if cust_obj else None)) or "").strip() or None

    if not cust_name or not mobile:
        raise ValueError("Customer name and mobile number are required.")

    raw_amount = Decimal(str(form.get("amount") or "0").strip())
    if raw_amount <= Decimal("0.00"):
        raise ValueError("Payment amount must be greater than zero.")

    due_date_str = (form.get("due_date") or "").strip()
    due_date = (
        datetime.datetime.strptime(due_date_str, "%Y-%m-%d").date()
        if due_date_str
        else datetime.date.today()
    )
    assigned_emp_id = tenant_record_id(
        Employee, form.get("assigned_to"), crm_org_id, is_deleted=False
    )
    priority_val = (form.get("priority") or PaymentPriority.MEDIUM.value).strip()
    try:
        priority_enum = PaymentPriority(priority_val)
    except ValueError:
        priority_enum = PaymentPriority.MEDIUM

    record_as_received = str(form.get("mark_received_now") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    ) or str(form.get("status") or "").strip().lower() == "received"
    is_advance = str(form.get("is_advance") or "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )

    mode_raw = form.get("payment_mode") or form.get("payment_method")
    db_mode, display_mode = normalize_payment_method(mode_raw) if mode_raw else (None, None)
    tx_ref = (form.get("transaction_reference") or "").strip() or None
    rec_date_str = (form.get("received_date") or "").strip()
    rec_date = (
        datetime.datetime.strptime(rec_date_str, "%Y-%m-%d").date()
        if rec_date_str
        else datetime.date.today()
    )

    invoice_id = tenant_record_id(Invoice, form.get("invoice_id"), crm_org_id, is_deleted=False)
    if invoice_id:
        inv_obj = db.session.get(Invoice, invoice_id)
        if inv_obj and inv_obj.status == InvoiceStatus.CANCELLED:
            raise ValueError("Cannot link a payment to a cancelled invoice.")

    payment = Payment(
        payment_number=next_payment_number(crm_org_id),
        customer_name=cust_name,
        company_name=comp_name,
        mobile=mobile,
        email=email,
        amount=raw_amount,
        due_date=due_date,
        assigned_to=assigned_emp_id,
        priority=priority_enum,
        status=PaymentStatus.RECEIVED if record_as_received else PaymentStatus.PENDING,
        payment_mode=db_mode if record_as_received else None,
        transaction_reference=tx_ref if record_as_received else None,
        received_date=rec_date if record_as_received else None,
        received_remarks=(form.get("received_remarks") or "").strip() or None,
        received_by=actor_employee_id if record_as_received else None,
        invoice_id=None if (record_as_received and invoice_id) else invoice_id,
        notes=(form.get("notes") or "").strip() or None,
        organization_id=crm_org_id,
        created_by=acc_user.crm_user_id,
    )
    db.session.add(payment)
    db.session.flush()

    db.session.add(
        AccPaymentDetail(
            acc_organization_id=acc_org.id,
            crm_organization_id=crm_org_id,
            payment_id=payment.id,
            customer_id=customer_id,
            payment_method=display_mode,
            is_advance=bool(is_advance or (record_as_received and not invoice_id)),
            created_by_acc_user_id=acc_user.id,
        )
    )

    if record_as_received:
        db.session.add(
            PaymentRemark(
                payment_id=payment.id,
                remark=(
                    f"Payment recorded as Received ({display_mode or 'N/A'}"
                    f"{' · Advance' if is_advance else ''}). Ref: {tx_ref or 'N/A'}."
                ),
                created_by=acc_user.crm_user_id,
            )
        )
        if invoice_id:
            alloc_raw = (form.get("allocate_amount") or "").strip()
            alloc_amt = Decimal(alloc_raw) if alloc_raw else raw_amount
            allocate_payment_to_invoice(
                acc_org=acc_org,
                acc_user=acc_user,
                payment=payment,
                invoice_id=invoice_id,
                allocated_amount=alloc_amt,
                payment_method=display_mode,
                reference_number=tx_ref,
                is_advance=is_advance,
                notes=form.get("notes"),
                actor_employee_id=actor_employee_id,
            )

    if files:
        save_payment_documents(payment, files.getlist("documents"), acc_user.crm_user_id)

    if payment.assigned_to and payment.assigned_to != actor_employee_id:
        db.session.add(
            Notification(
                title="Due Payment Assigned",
                message=(
                    f"Payment {payment.payment_number} for {payment.customer_name} "
                    f"(₹{float(payment.amount):,.0f}) has been assigned to you."
                ),
                recipient_id=payment.assigned_to,
                sender_id=actor_employee_id,
                organization_id=crm_org_id,
                link=None,
            )
        )

    return payment


def mark_payment_received(
    *,
    acc_org: AccOrganization,
    acc_user: AccUser,
    payment: Payment,
    mode_raw: Optional[str],
    amount_received: Optional[str] = None,
    transaction_ref: Optional[str] = None,
    received_date_str: Optional[str] = None,
    received_remarks: Optional[str] = None,
    invoice_id: Optional[int] = None,
    is_advance: bool = False,
    actor_employee_id: Optional[int] = None,
) -> Payment:
    """Mark a pending Payment as Received, storing rich transfer channel & optional invoice allocation."""
    db_mode, display_mode = normalize_payment_method(mode_raw) if mode_raw else (None, None)
    if amount_received is not None and str(amount_received).strip():
        amt_dec = Decimal(str(amount_received).strip())
        if amt_dec <= Decimal("0.00"):
            raise ValueError("Received amount must be greater than zero.")
        payment.amount = amt_dec

    payment.status = PaymentStatus.RECEIVED
    payment.payment_mode = db_mode
    payment.transaction_reference = (transaction_ref or "").strip() or None
    payment.received_date = (
        datetime.datetime.strptime(received_date_str.strip(), "%Y-%m-%d").date()
        if received_date_str and received_date_str.strip()
        else datetime.date.today()
    )
    payment.received_remarks = (received_remarks or "").strip() or None
    payment.received_by = actor_employee_id

    target_inv_id = invoice_id or payment.invoice_id
    if target_inv_id and not payment.invoice_id:
        payment.invoice_id = int(target_inv_id)

    detail = AccPaymentDetail.query.filter_by(payment_id=payment.id, is_deleted=False).first()
    if detail is None:
        detail = AccPaymentDetail(
            acc_organization_id=acc_org.id,
            crm_organization_id=payment.organization_id,
            payment_id=payment.id,
            payment_method=display_mode,
            is_advance=bool(is_advance or not target_inv_id),
            created_by_acc_user_id=acc_user.id,
        )
        db.session.add(detail)
    else:
        if display_mode:
            detail.payment_method = display_mode
        if is_advance:
            detail.is_advance = True

    db.session.add(
        PaymentRemark(
            payment_id=payment.id,
            remark=(
                f"Payment marked as Received. Mode: {display_mode or 'N/A'}. "
                f"Ref: {payment.transaction_reference or 'N/A'}."
            ),
            created_by=acc_user.crm_user_id,
        )
    )

    if target_inv_id:
        inv = Invoice.query.filter_by(
            id=int(target_inv_id), organization_id=payment.organization_id, is_deleted=False
        ).first()
        if inv is not None and inv.status != InvoiceStatus.CANCELLED:
            inv_due = max(
                Decimal("0.00"),
                Decimal(str(inv.total_amount or 0))
                - Decimal(
                    str(
                        get_invoice_paid_amount(
                            inv, acc_org.id, exclude_payment_id=payment.id
                        )
                    )
                ),
            )
            remaining_pay = payment_unallocated_balance(payment)
            to_apply = min(remaining_pay, inv_due if inv_due > Decimal("0.00") else remaining_pay)
            if to_apply > Decimal("0.00"):
                allocate_payment_to_invoice(
                    acc_org=acc_org,
                    acc_user=acc_user,
                    payment=payment,
                    invoice_id=inv.id,
                    allocated_amount=to_apply,
                    payment_method=display_mode,
                    reference_number=payment.transaction_reference,
                    is_advance=is_advance,
                    notes=received_remarks,
                    actor_employee_id=actor_employee_id,
                )

    return payment


def allocate_payment_to_invoice(
    *,
    acc_org: AccOrganization,
    acc_user: AccUser,
    payment: Payment,
    invoice_id: int,
    allocated_amount: Decimal | float | str,
    payment_method: Optional[str] = None,
    reference_number: Optional[str] = None,
    is_advance: bool = False,
    notes: Optional[str] = None,
    actor_employee_id: Optional[int] = None,
    order_id: Optional[int] = None,
) -> AccInvoicePaymentAllocation:
    """Allocate a received payment (full, partial, or advance) against an Invoice & optionally OMS Order."""
    if payment.status != PaymentStatus.RECEIVED:
        raise ValueError("Only received payments can be allocated to an invoice.")

    crm_org_id = int(acc_org.crm_organization_id)
    invoice = Invoice.query.filter_by(
        id=int(invoice_id), organization_id=crm_org_id, is_deleted=False
    ).first()
    if invoice is None:
        raise ValueError("Invoice not found in this organization.")
    if invoice.status == InvoiceStatus.CANCELLED:
        raise ValueError("Cannot allocate payment to a cancelled invoice.")

    amt = Decimal(str(allocated_amount)).quantize(Decimal("0.01"))
    if amt <= Decimal("0.00"):
        raise ValueError("Allocation amount must be greater than zero.")

    unallocated = payment_unallocated_balance(payment)
    if amt > unallocated + Decimal("0.001"):
        raise ValueError(
            f"Allocation ₹{amt:,.2f} exceeds remaining unallocated balance ₹{unallocated:,.2f} on {payment.payment_number}."
        )

    inv_paid_before = Decimal(
        str(get_invoice_paid_amount(invoice, acc_org.id, exclude_payment_id=payment.id))
    )
    inv_total = Decimal(str(invoice.total_amount or 0)).quantize(Decimal("0.01"))
    inv_due = max(Decimal("0.00"), inv_total - inv_paid_before)
    if amt > inv_due + Decimal("0.01"):
        raise ValueError(
            f"Allocation ₹{amt:,.2f} exceeds remaining balance due ₹{inv_due:,.2f} on {invoice.invoice_number}."
        )

    detail = AccPaymentDetail.query.filter_by(payment_id=payment.id, is_deleted=False).first()
    method_label = payment_method or display_payment_method(payment, detail)
    if method_label == "—":
        method_label = None

    alloc = AccInvoicePaymentAllocation(
        acc_organization_id=acc_org.id,
        crm_organization_id=crm_org_id,
        payment_id=payment.id,
        invoice_id=invoice.id,
        allocated_amount=amt,
        payment_method=method_label,
        reference_number=reference_number or payment.transaction_reference,
        is_advance=bool(is_advance),
        notes=(notes or "").strip()[:500] or None,
        created_by_acc_user_id=acc_user.id,
    )
    db.session.add(alloc)
    if not payment.invoice_id:
        payment.invoice_id = invoice.id
    db.session.flush()

    sync_invoice_payment_status(invoice, acc_org)

    db.session.add(
        PaymentRemark(
            payment_id=payment.id,
            remark=f"Allocated ₹{float(amt):,.2f} to Invoice {invoice.invoice_number}.",
            created_by=acc_user.crm_user_id,
        )
    )

    # Optional OMS reconciliation when an order_id is provided and has capacity
    if order_id:
        from services.oms.financial_reconciliation_service import FinancialReconciliationService

        with accounts_oms_reconcile_context():
            FinancialReconciliationService.allocate_customer_payment(
                org_id=crm_org_id,
                order_id=int(order_id),
                payment_id=payment.id,
                allocated_amount=amt,
                allocation_type="INVOICE_SETTLEMENT",
                invoice_id=invoice.id,
                notes=notes,
                actor_id=actor_employee_id,
            )

    return alloc


def add_payment_remark(
    *,
    payment: Payment,
    remark_text: str,
    crm_user_id: Optional[int],
) -> PaymentRemark:
    cleaned = (remark_text or "").strip()
    if not cleaned:
        raise ValueError("Remark cannot be empty.")
    row = PaymentRemark(
        payment_id=payment.id,
        remark=cleaned,
        created_by=crm_user_id,
    )
    db.session.add(row)
    return row
