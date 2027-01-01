"""Shared Invoices domain service: GST calculation, numbering, balance & status tracking."""

from __future__ import annotations

import datetime
from collections import defaultdict
from decimal import Decimal
from typing import Optional

from model import (
    AccInvoicePaymentAllocation,
    AccOrganization,
    Customer,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    Payment,
    PaymentStatus,
    Project,
    QuotationSettings,
    db,
)
from utils.number_words import number_to_words
from utils.security import tenant_record_id


def next_invoice_number_preview(org_id: int) -> str:
    """Return read-only preview of the next Invoice number without mutating counters."""
    prefix = "INV"
    year = datetime.datetime.now().strftime("%y")
    settings = QuotationSettings.query.filter_by(organization_id=int(org_id)).first()
    next_seq = (int(settings.invoice_counter or 0) + 1) if settings else 1
    return f"{prefix}/{year}/{next_seq:04d}"


def generate_invoice_number(org_id: int) -> str:
    """Generate next Invoice number atomically using row-level lock without resetting sequence."""
    prefix = "INV"
    year = datetime.datetime.now().strftime("%y")
    settings = (
        QuotationSettings.query.filter_by(organization_id=int(org_id))
        .with_for_update()
        .first()
    )
    if not settings:
        settings = QuotationSettings(organization_id=int(org_id), invoice_counter=1)
        db.session.add(settings)
        db.session.flush()
        seq = 1
    else:
        seq = int(settings.invoice_counter or 0) + 1
        settings.invoice_counter = seq
        db.session.flush()

    while Invoice.query.filter_by(invoice_number=f"{prefix}/{year}/{seq:04d}").first():
        seq += 1
        settings.invoice_counter = seq
        db.session.flush()
    return f"{prefix}/{year}/{seq:04d}"


def calc_invoice_totals(
    items_data,
    total_discount,
    total_discount_type,
    additional_charges,
    additional_charges_taxable,
    is_igst,
) -> dict:
    """Calculate invoice line-item totals and CGST/SGST/IGST splits consistently."""
    subtotal = 0.0
    total_quantity = 0.0
    tax_buckets = defaultdict(float)

    items_out = []
    for it in items_data:
        qty = float(it.get("quantity") or 1)
        rate = float(it.get("rate") or 0)
        c_qty = it.get("chargeable_quantity")

        if c_qty is not None and str(c_qty).strip() != "":
            base = float(c_qty) * rate
        else:
            base = qty * rate

        disc = float(it.get("discount") or 0)
        disc_type = it.get("discount_type", "flat")
        gst = float(it.get("gst_percentage") or 18)

        discount_amt = (base * disc / 100) if disc_type == "percent" else disc
        amount = max(base - discount_amt, 0)
        gst_amount = amount * gst / 100
        total_item = amount + gst_amount

        items_out.append(
            {**it, "amount": amount, "gst_amount": gst_amount, "total": total_item}
        )
        subtotal += amount
        total_quantity += qty
        tax_buckets[gst] += amount

    if total_discount_type == "percent":
        disc_amt = subtotal * float(total_discount or 0) / 100
    else:
        disc_amt = float(total_discount or 0)
    taxable_base = max(subtotal - disc_amt, 0)
    charges = float(additional_charges or 0)

    sgst = cgst = igst = 0.0
    for rate, taxable in tax_buckets.items():
        scale = taxable_base / subtotal if subtotal else 1
        scaled = taxable * scale
        if additional_charges_taxable:
            scaled += charges * (taxable / subtotal if subtotal else 0)

        if is_igst:
            igst += scaled * rate / 100
        else:
            sgst += scaled * (rate / 2) / 100
            cgst += scaled * (rate / 2) / 100

    gst_amount = sgst + cgst + igst
    total_amount = (
        taxable_base + gst_amount + (0 if additional_charges_taxable else charges)
    )

    return {
        "subtotal": subtotal,
        "taxable_base": taxable_base,
        "items": items_out,
        "total_quantity": total_quantity,
        "total_discount_amount": disc_amt,
        "sgst": sgst,
        "cgst": cgst,
        "igst": igst,
        "gst_amount": gst_amount,
        "total_amount": total_amount,
    }


def save_invoice_from_form(invoice: Invoice, form, org_id: int) -> None:
    """Populate `invoice` and its `InvoiceItem` rows from form inputs."""
    invoice.invoice_title = form.get("invoice_title", "Tax Invoice")

    issue_date_str = form.get("issue_date")
    due_date_str = form.get("due_date")
    invoice.issue_date = (
        datetime.datetime.strptime(issue_date_str, "%Y-%m-%d")
        if issue_date_str
        else datetime.datetime.now()
    )
    invoice.due_date = (
        datetime.datetime.strptime(due_date_str, "%Y-%m-%d") if due_date_str else None
    )

    invoice.customer_id = tenant_record_id(
        Customer, form.get("customer_id"), org_id, allow_none=False, is_deleted=False
    )
    invoice.project_id = tenant_record_id(
        Project, form.get("project_id"), org_id, is_deleted=False
    )

    invoice.total_discount = float(form.get("total_discount") or 0)
    invoice.total_discount_type = form.get("total_discount_type", "flat")
    invoice.additional_charges = float(form.get("additional_charges") or 0)
    invoice.additional_charges_taxable = form.get("additional_charges_taxable") == "1"
    invoice.additional_charges_label = form.get("additional_charges_label") or None
    invoice.is_igst = form.get("is_igst") == "1"

    invoice.notes = form.get("notes") or None
    invoice.terms_conditions = form.get("terms_conditions") or None
    invoice.references = form.get("references") or None
    invoice.signature_label = form.get("signature_label", "Authorised Signatory")

    status_val = form.get("status", "Unpaid")
    try:
        invoice.status = InvoiceStatus(status_val)
    except ValueError:
        invoice.status = InvoiceStatus.UNPAID

    InvoiceItem.query.filter(
        InvoiceItem.invoice_id == invoice.id,
        InvoiceItem.is_deleted.isnot(True),
    ).update(
        {"is_deleted": True, "deleted_at": datetime.datetime.utcnow()},
        synchronize_session="fetch",
    )
    if "items" in invoice.__dict__:
        db.session.expire(invoice, ["items"])

    item_names = form.getlist("item_name[]")
    descriptions = form.getlist("description[]")
    hsn_sacs = form.getlist("hsn_sac[]")
    group_names = form.getlist("group_name[]")
    formula_types = form.getlist("formula_type[]")
    widths = form.getlist("width[]")
    heights = form.getlist("height[]")
    quantities = form.getlist("quantity[]")
    chargeable_qtys = form.getlist("chargeable_quantity[]")
    units = form.getlist("unit[]")
    rates = form.getlist("rate[]")
    discounts = form.getlist("discount[]")
    discount_types = form.getlist("discount_type[]")
    gst_rates = form.getlist("gst_rate[]")

    items_data = []
    for i in range(len(item_names)):
        name = item_names[i].strip() if i < len(item_names) else ""
        if not name:
            continue
        c_qty_val = None
        if i < len(chargeable_qtys) and chargeable_qtys[i]:
            c_qty_val = float(chargeable_qtys[i])
        items_data.append(
            {
                "sort_order": i,
                "group_name": group_names[i].strip() if i < len(group_names) else "",
                "item_name": name,
                "description": descriptions[i].strip() if i < len(descriptions) else "",
                "hsn_sac": hsn_sacs[i].strip() if i < len(hsn_sacs) else "",
                "width": float(widths[i]) if i < len(widths) and widths[i] else 0,
                "height": float(heights[i]) if i < len(heights) and heights[i] else 0,
                "formula_type": (
                    formula_types[i].strip() if i < len(formula_types) and formula_types[i] else "standard"
                ),
                "quantity": float(quantities[i]) if i < len(quantities) and quantities[i] else 1,
                "chargeable_quantity": c_qty_val,
                "unit": units[i] if i < len(units) and units[i] else "Sq.Ft",
                "rate": float(rates[i]) if i < len(rates) and rates[i] else 0,
                "discount": float(discounts[i]) if i < len(discounts) and discounts[i] else 0,
                "discount_type": discount_types[i] if i < len(discount_types) and discount_types[i] else "flat",
                "gst_percentage": float(gst_rates[i]) if i < len(gst_rates) and gst_rates[i] else 18,
            }
        )

    totals = calc_invoice_totals(
        items_data,
        invoice.total_discount,
        invoice.total_discount_type,
        invoice.additional_charges,
        invoice.additional_charges_taxable,
        invoice.is_igst,
    )

    for it in totals["items"]:
        gst = it["gst_percentage"]
        half = gst / 2
        db.session.add(
            InvoiceItem(
                invoice_id=invoice.id,
                sort_order=it["sort_order"],
                group_name=it.get("group_name"),
                item_name=it["item_name"],
                description=it["description"],
                hsn_sac=it.get("hsn_sac") or None,
                formula_type=it.get("formula_type"),
                width=it["width"],
                height=it["height"],
                quantity=it["quantity"],
                chargeable_quantity=it.get("chargeable_quantity"),
                unit=it["unit"],
                rate=it["rate"],
                discount=it["discount"],
                discount_type=it["discount_type"],
                gst_percentage=gst,
                sgst_rate=0 if invoice.is_igst else half,
                cgst_rate=0 if invoice.is_igst else half,
                igst_rate=gst if invoice.is_igst else 0,
                amount=it["amount"],
                gst_amount=it["gst_amount"],
                total=it["total"],
            )
        )

    invoice.subtotal = totals["subtotal"]
    invoice.amount = totals["taxable_base"]
    invoice.total_quantity = totals["total_quantity"]
    invoice.sgst = totals["sgst"]
    invoice.cgst = totals["cgst"]
    invoice.igst = totals["igst"]
    invoice.gst_amount = totals["gst_amount"]
    invoice.total_amount = totals["total_amount"]
    invoice.total_in_words = number_to_words(totals["total_amount"])


def invoice_paid_map(
    crm_org_id: int,
    acc_org_id: Optional[int] = None,
    *,
    exclude_payment_id: Optional[int] = None,
) -> dict[int, float]:
    """Compute received/allocated total per invoice without double-counting legacy + allocation rows."""
    paid_map: dict[int, float] = defaultdict(float)

    # 1. Explicit Accounts allocations against invoices (active allocations only)
    alloc_q = db.session.query(
        AccInvoicePaymentAllocation.invoice_id,
        AccInvoicePaymentAllocation.payment_id,
        AccInvoicePaymentAllocation.allocated_amount,
    ).filter(
        AccInvoicePaymentAllocation.crm_organization_id == int(crm_org_id),
        AccInvoicePaymentAllocation.invoice_id.isnot(None),
        AccInvoicePaymentAllocation.is_deleted.isnot(True),
    )
    if acc_org_id is not None:
        alloc_q = alloc_q.filter(
            AccInvoicePaymentAllocation.acc_organization_id == int(acc_org_id)
        )

    allocated_payment_ids_per_inv: dict[int, set[int]] = defaultdict(set)
    for inv_id, pay_id, amt in alloc_q.all():
        if inv_id is not None:
            paid_map[int(inv_id)] += float(amt or Decimal("0.00"))
            allocated_payment_ids_per_inv[int(inv_id)].add(int(pay_id))

    # Any payment that has an Accounts allocation record (active or soft-deleted) for an invoice
    # must rely on AccInvoicePaymentAllocation rather than falling back to Payment.amount.
    ever_allocated_q = db.session.query(
        AccInvoicePaymentAllocation.invoice_id,
        AccInvoicePaymentAllocation.payment_id,
    ).filter(
        AccInvoicePaymentAllocation.crm_organization_id == int(crm_org_id),
        AccInvoicePaymentAllocation.invoice_id.isnot(None),
    )
    if acc_org_id is not None:
        ever_allocated_q = ever_allocated_q.filter(
            AccInvoicePaymentAllocation.acc_organization_id == int(acc_org_id)
        )
    for inv_id, pay_id in ever_allocated_q.all():
        if inv_id is not None:
            allocated_payment_ids_per_inv[int(inv_id)].add(int(pay_id))

    # 2. Legacy CRM direct `Payment.invoice_id` where `status == RECEIVED` and not allocation-managed
    legacy_payments = Payment.query.filter_by(
        organization_id=int(crm_org_id),
        status=PaymentStatus.RECEIVED,
        is_deleted=False,
    ).all()
    for p in legacy_payments:
        if exclude_payment_id is not None and int(p.id) == int(exclude_payment_id):
            continue
        if p.invoice_id and p.id not in allocated_payment_ids_per_inv.get(int(p.invoice_id), set()):
            paid_map[int(p.invoice_id)] += float(p.amount or 0.0)

    return dict(paid_map)


def get_invoice_paid_amount(
    invoice: Invoice,
    acc_org_id: Optional[int] = None,
    *,
    exclude_payment_id: Optional[int] = None,
) -> float:
    """Return exact received/allocated amount for one invoice."""
    return invoice_paid_map(
        int(invoice.organization_id),
        acc_org_id=acc_org_id,
        exclude_payment_id=exclude_payment_id,
    ).get(int(invoice.id), 0.0)


def sync_invoice_payment_status(
    invoice: Invoice, acc_org: Optional[AccOrganization] = None
) -> float:
    """Recalculate invoice status (`Paid` / `Partially Paid` / `Unpaid` / `Overdue`) from collections."""
    paid = get_invoice_paid_amount(
        invoice, acc_org_id=acc_org.id if acc_org is not None else None
    )
    if invoice.status == InvoiceStatus.CANCELLED:
        return paid

    total = float(invoice.total_amount or 0.0)
    if paid >= max(total - 0.01, 0.0) and total > 0:
        invoice.status = InvoiceStatus.PAID
    elif paid > 0.009:
        invoice.status = InvoiceStatus.PARTIALLY_PAID
    else:
        if invoice.due_date and invoice.due_date.date() < datetime.date.today():
            invoice.status = InvoiceStatus.OVERDUE
        else:
            invoice.status = InvoiceStatus.UNPAID
    return paid


def list_invoices_summary(crm_org_id: int, acc_org_id: Optional[int] = None):
    """Return `(all_invoices, invoices_data, kpis)` for Accounts Portal invoice views."""
    all_invoices = (
        Invoice.query.filter(
            Invoice.organization_id == int(crm_org_id),
            Invoice.is_deleted.isnot(True),
        )
        .order_by(Invoice.created_at.desc(), Invoice.id.desc())
        .all()
    )
    paid_map = invoice_paid_map(int(crm_org_id), acc_org_id=acc_org_id)
    today = datetime.date.today()

    invoices_data = []
    total_invoiced = 0.0
    total_collected = 0.0
    total_outstanding = 0.0
    overdue_count = 0

    for inv in all_invoices:
        total = float(inv.total_amount or 0.0)
        received = paid_map.get(int(inv.id), 0.0)
        if inv.status == InvoiceStatus.PAID and received == 0.0:
            received = total
        due = max(0.0, total - received) if inv.status != InvoiceStatus.CANCELLED else 0.0
        gst = float(inv.gst_amount or 0.0)
        cust_name = getattr(inv.customer, "name", "") if inv.customer else ""
        comp_name = getattr(inv.customer, "company", "") if inv.customer else ""

        if inv.status != InvoiceStatus.CANCELLED:
            total_invoiced += total
            total_collected += received
            total_outstanding += due
            if inv.status == InvoiceStatus.OVERDUE or (
                due > 0 and inv.due_date and inv.due_date.date() < today
            ):
                overdue_count += 1

        invoices_data.append(
            {
                "id": inv.id,
                "invoice_number": inv.invoice_number,
                "status": inv.status.value if inv.status else "Unpaid",
                "issue_date": inv.issue_date.strftime("%Y-%m-%d") if inv.issue_date else "",
                "issue_date_display": inv.issue_date.strftime("%d %b %Y") if inv.issue_date else "—",
                "due_date_display": inv.due_date.strftime("%d %b %Y") if inv.due_date else "—",
                "customer_id": inv.customer_id,
                "customer_name": cust_name,
                "company_name": comp_name,
                "project_name": inv.project.name if inv.project else "",
                "total_amount": total,
                "payment_received": received,
                "amount_due": due,
                "gst_amount": gst,
                "is_igst": bool(inv.is_igst),
            }
        )

    kpis = {
        "count": len(all_invoices),
        "total_invoiced": total_invoiced,
        "total_collected": total_collected,
        "total_outstanding": total_outstanding,
        "overdue_count": overdue_count,
    }
    return all_invoices, invoices_data, kpis
