"""Accounts Portal Soft-Delete Trash & Restore routes across all Finance modules."""

from __future__ import annotations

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
    AccBankAccount,
    AccClient,
    AccQuotationTerm,
    AccUpiAccount,
    Expense,
    Payment,
    Quotation,
    QuotationTerm,
    db,
)


def _restore_acc_fields(row) -> None:
    if hasattr(row, "is_deleted"):
        row.is_deleted = False
    if hasattr(row, "is_active"):
        row.is_active = True
    if hasattr(row, "deleted_at"):
        row.deleted_at = None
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
    deleted_settings_terms = (
        QuotationTerm.query.filter_by(organization_id=crm_org_id, is_active=False)
        .order_by(QuotationTerm.id.desc())
        .limit(100)
        .all()
    )
    total_count = (
        len(deleted_quotations)
        + len(deleted_expenses)
        + len(deleted_payments)
        + len(deleted_clients)
        + len(deleted_banks)
        + len(deleted_upis)
        + len(deleted_terms)
        + len(deleted_settings_terms)
    )
    return render_template(
        "finance/trash.html",
        org=acc_org,
        deleted_quotations=deleted_quotations,
        deleted_expenses=deleted_expenses,
        deleted_payments=deleted_payments,
        deleted_clients=deleted_clients,
        deleted_banks=deleted_banks,
        deleted_upis=deleted_upis,
        deleted_terms=deleted_terms,
        deleted_settings_terms=deleted_settings_terms,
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
        row.is_deleted = False
        label = f"Quotation {row.quotation_number}"
    elif module == "expense":
        row = Expense.query.filter_by(
            id=record_id, organization_id=crm_org_id, is_deleted=True
        ).first_or_404()
        row.is_deleted = False
        label = f"Expense #{row.id}"
    elif module == "payment":
        row = Payment.query.filter_by(
            id=record_id, organization_id=crm_org_id, is_deleted=True
        ).first_or_404()
        row.is_deleted = False
        label = f"Payment {row.payment_number}"
    elif module == "client":
        row = AccClient.query.filter_by(
            id=record_id, acc_organization_id=acc_org.id, is_deleted=True
        ).first_or_404()
        _restore_acc_fields(row)
        label = f"Client {row.company_name or row.contact_name}"
    elif module == "bank_account":
        row = AccBankAccount.query.filter_by(
            id=record_id, acc_organization_id=acc_org.id, is_deleted=True
        ).first_or_404()
        _restore_acc_fields(row)
        label = f"Bank Account {row.bank_name}"
    elif module == "upi_account":
        row = AccUpiAccount.query.filter_by(
            id=record_id, acc_organization_id=acc_org.id, is_deleted=True
        ).first_or_404()
        _restore_acc_fields(row)
        label = f"UPI ID {row.upi_id}"
    elif module == "quotation_term":
        row = AccQuotationTerm.query.filter_by(
            id=record_id, acc_organization_id=acc_org.id, is_deleted=True
        ).first_or_404()
        _restore_acc_fields(row)
        label = "Quotation Term"
    elif module == "settings_term":
        row = QuotationTerm.query.filter_by(
            id=record_id, organization_id=crm_org_id, is_active=False
        ).first_or_404()
        row.is_active = True
        label = f"Annexure Term {row.term_title}"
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
