"""Accounts Portal Soft-Delete Trash & Restore routes across all Finance modules."""

from __future__ import annotations

import json

from flask import flash, redirect, render_template, url_for

from accounts.finance import (
    acc_finance_bp,
    get_finance_crm_context,
    render_crm_link_required_page,
)
from accounts.security import (
    acc_login_required,
    limit_by_user,
    require_acc_permissions,
    require_active_org,
)
from accounts.security.audit import record_audit_event
from model import (
    AccAdditionalCharge,
    AccBankAccount,
    AccClient,
    AccInvoicePaymentAllocation,
    AccQuotationTerm,
    AccUpiAccount,
    Expense,
    Invoice,
    Payment,
    PaymentDocument,
    Quotation,
    QuotationAttachment,
    QuotationCustomField,
    QuotationTerm,
    QuotationTermGroup,
    db,
)
from services.finance.invoices_service import sync_invoice_payment_status
from services.finance.quotations_service import parse_quotation_tax_config


def _restore_soft_deleted_row(row) -> None:
    if hasattr(row, "is_deleted"):
        row.is_deleted = False
    if hasattr(row, "is_active"):
        row.is_active = True
    if hasattr(row, "deleted_at"):
        row.deleted_at = None
    if hasattr(row, "deleted_by"):
        row.deleted_by = None
    if hasattr(row, "deleted_by_acc_user_id"):
        row.deleted_by_acc_user_id = None


@acc_finance_bp.route("/trash", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.reverse")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def trash_list():
    """List soft-deleted finance records in the active organization for audit & restore."""
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Trash & Restore")

    deleted_quotations = (
        Quotation.query.filter_by(organization_id=crm_org_id, is_deleted=True)
        .order_by(Quotation.id.desc())
        .limit(100)
        .all()
    )
    deleted_invoices = (
        Invoice.query.filter_by(organization_id=crm_org_id, is_deleted=True)
        .order_by(Invoice.id.desc())
        .limit(100)
        .all()
    )
    deleted_expenses = (
        Expense.query.filter_by(organization_id=crm_org_id, is_deleted=True)
        .order_by(Expense.id.desc())
        .limit(100)
        .all()
    )
    deleted_payments = (
        Payment.query.filter_by(organization_id=crm_org_id, is_deleted=True)
        .order_by(Payment.id.desc())
        .limit(100)
        .all()
    )
    deleted_payment_docs = (
        PaymentDocument.query.join(Payment, PaymentDocument.payment_id == Payment.id)
        .filter(Payment.organization_id == crm_org_id, PaymentDocument.is_deleted.is_(True))
        .order_by(PaymentDocument.id.desc())
        .limit(100)
        .all()
    )
    deleted_payment_allocations = (
        AccInvoicePaymentAllocation.query.filter_by(
            acc_organization_id=acc_org.id, is_deleted=True
        )
        .order_by(AccInvoicePaymentAllocation.id.desc())
        .limit(100)
        .all()
    )
    deleted_attachments = (
        QuotationAttachment.query.filter_by(organization_id=crm_org_id, is_deleted=True)
        .order_by(QuotationAttachment.id.desc())
        .limit(100)
        .all()
    )
    deleted_clients = (
        AccClient.query.filter_by(acc_organization_id=acc_org.id, is_deleted=True)
        .order_by(AccClient.id.desc())
        .limit(100)
        .all()
    )
    deleted_banks = (
        AccBankAccount.query.filter_by(acc_organization_id=acc_org.id, is_deleted=True)
        .order_by(AccBankAccount.id.desc())
        .limit(100)
        .all()
    )
    deleted_upis = (
        AccUpiAccount.query.filter_by(acc_organization_id=acc_org.id, is_deleted=True)
        .order_by(AccUpiAccount.id.desc())
        .limit(100)
        .all()
    )
    deleted_terms = (
        AccQuotationTerm.query.filter_by(acc_organization_id=acc_org.id, is_deleted=True)
        .order_by(AccQuotationTerm.id.desc())
        .limit(100)
        .all()
    )
    deleted_additional_charges = (
        AccAdditionalCharge.query.filter_by(acc_organization_id=acc_org.id, is_deleted=True)
        .order_by(AccAdditionalCharge.id.desc())
        .limit(100)
        .all()
    )
    deleted_settings_terms = (
        QuotationTerm.query.filter(
            QuotationTerm.organization_id == crm_org_id,
            db.or_(QuotationTerm.is_deleted.is_(True), QuotationTerm.is_active.is_(False)),
        )
        .order_by(QuotationTerm.id.desc())
        .limit(100)
        .all()
    )
    deleted_term_groups = (
        QuotationTermGroup.query.filter(
            QuotationTermGroup.organization_id == crm_org_id,
            db.or_(QuotationTermGroup.is_deleted.is_(True), QuotationTermGroup.is_active.is_(False)),
        )
        .order_by(QuotationTermGroup.id.desc())
        .limit(100)
        .all()
    )
    deleted_custom_fields = (
        QuotationCustomField.query.filter(
            QuotationCustomField.organization_id == crm_org_id,
            db.or_(QuotationCustomField.is_deleted.is_(True), QuotationCustomField.is_active.is_(False)),
        )
        .order_by(QuotationCustomField.id.desc())
        .limit(100)
        .all()
    )
    total_count = (
        len(deleted_quotations)
        + len(deleted_invoices)
        + len(deleted_expenses)
        + len(deleted_payments)
        + len(deleted_payment_docs)
        + len(deleted_payment_allocations)
        + len(deleted_attachments)
        + len(deleted_clients)
        + len(deleted_banks)
        + len(deleted_upis)
        + len(deleted_terms)
        + len(deleted_additional_charges)
        + len(deleted_settings_terms)
        + len(deleted_term_groups)
        + len(deleted_custom_fields)
    )
    return render_template(
        "finance/trash.html",
        org=acc_org,
        deleted_quotations=deleted_quotations,
        deleted_invoices=deleted_invoices,
        deleted_expenses=deleted_expenses,
        deleted_payments=deleted_payments,
        deleted_payment_docs=deleted_payment_docs,
        deleted_payment_allocations=deleted_payment_allocations,
        deleted_attachments=deleted_attachments,
        deleted_clients=deleted_clients,
        deleted_banks=deleted_banks,
        deleted_upis=deleted_upis,
        deleted_terms=deleted_terms,
        deleted_additional_charges=deleted_additional_charges,
        deleted_settings_terms=deleted_settings_terms,
        deleted_term_groups=deleted_term_groups,
        deleted_custom_fields=deleted_custom_fields,
        total_count=total_count,
    )


@acc_finance_bp.route("/trash/restore/<string:module>/<int:record_id>", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.reverse")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def trash_restore(module: str, record_id: int):
    """Restore a soft-deleted Finance record strictly scoped to the active organization."""
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Trash & Restore")

    label = module
    if module == "quotation":
        row = Quotation.query.filter_by(
            id=record_id, organization_id=crm_org_id, is_deleted=True
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = f"Quotation {row.quotation_number}"
    elif module == "invoice":
        row = Invoice.query.filter_by(
            id=record_id, organization_id=crm_org_id, is_deleted=True
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = f"Invoice {row.invoice_number}"
    elif module == "expense":
        row = Expense.query.filter_by(
            id=record_id, organization_id=crm_org_id, is_deleted=True
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = f"Expense #{row.id}"
    elif module == "payment":
        row = Payment.query.filter_by(
            id=record_id, organization_id=crm_org_id, is_deleted=True
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = f"Payment {row.payment_number}"
    elif module == "payment_document":
        row = (
            PaymentDocument.query.join(Payment, PaymentDocument.payment_id == Payment.id)
            .filter(
                PaymentDocument.id == record_id,
                Payment.organization_id == crm_org_id,
                PaymentDocument.is_deleted.is_(True),
            )
            .first_or_404()
        )
        _restore_soft_deleted_row(row)
        label = f"Document {row.original_name}"
    elif module == "payment_allocation":
        row = AccInvoicePaymentAllocation.query.filter_by(
            id=record_id, acc_organization_id=acc_org.id, is_deleted=True
        ).first_or_404()
        _restore_soft_deleted_row(row)
        if row.invoice_id:
            inv = Invoice.query.filter_by(
                id=row.invoice_id, organization_id=crm_org_id, is_deleted=False
            ).first()
            if inv is not None:
                db.session.flush()
                sync_invoice_payment_status(inv, acc_org)
        label = f"Payment Allocation #{row.id}"
    elif module == "quotation_attachment":
        row = QuotationAttachment.query.filter_by(
            id=record_id, organization_id=crm_org_id, is_deleted=True
        ).first_or_404()
        _restore_soft_deleted_row(row)
        if row.quotation is not None:
            cfg = parse_quotation_tax_config(row.quotation.additional_info)
            del_ids = [
                int(x)
                for x in (cfg.get("deleted_attachment_ids") or [])
                if str(x).isdigit() and int(x) != int(row.id)
            ]
            cfg["deleted_attachment_ids"] = del_ids
            row.quotation.additional_info = json.dumps(cfg)
        label = f"Attachment {row.original_name}"
    elif module == "client":
        row = AccClient.query.filter_by(
            id=record_id, acc_organization_id=acc_org.id, is_deleted=True
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = f"Client {row.company_name or row.contact_name}"
    elif module == "bank_account":
        row = AccBankAccount.query.filter_by(
            id=record_id, acc_organization_id=acc_org.id, is_deleted=True
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = f"Bank Account {row.bank_name}"
    elif module == "upi_account":
        row = AccUpiAccount.query.filter_by(
            id=record_id, acc_organization_id=acc_org.id, is_deleted=True
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = f"UPI ID {row.upi_id}"
    elif module == "quotation_term":
        row = AccQuotationTerm.query.filter_by(
            id=record_id, acc_organization_id=acc_org.id, is_deleted=True
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = "Quotation Term"
    elif module == "additional_charge":
        row = AccAdditionalCharge.query.filter_by(
            id=record_id, acc_organization_id=acc_org.id, is_deleted=True
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = f"Additional Charge Service {row.name}"
    elif module == "settings_term":
        row = QuotationTerm.query.filter(
            QuotationTerm.id == record_id,
            QuotationTerm.organization_id == crm_org_id,
            db.or_(QuotationTerm.is_deleted.is_(True), QuotationTerm.is_active.is_(False)),
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = f"Annexure Term {row.term_title}"
    elif module == "term_group":
        row = QuotationTermGroup.query.filter(
            QuotationTermGroup.id == record_id,
            QuotationTermGroup.organization_id == crm_org_id,
            db.or_(QuotationTermGroup.is_deleted.is_(True), QuotationTermGroup.is_active.is_(False)),
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = f"Terms Group {row.name}"
    elif module == "custom_field":
        row = QuotationCustomField.query.filter(
            QuotationCustomField.id == record_id,
            QuotationCustomField.organization_id == crm_org_id,
            db.or_(
                QuotationCustomField.is_deleted.is_(True),
                QuotationCustomField.is_active.is_(False),
            ),
        ).first_or_404()
        _restore_soft_deleted_row(row)
        label = f"Custom Field {row.label}"
    else:
        flash("Unknown trash category.", "error")
        return redirect(url_for("acc_finance.trash_list"))

    record_audit_event(
        event_type=f"finance.{module}.restored",
        summary=f"Restored soft-deleted {label}",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type=module,
        entity_id=record_id,
        standalone=False,
    )
    db.session.commit()
    flash(f"{label} restored.", "success")
    return redirect(url_for("acc_finance.trash_list"))
