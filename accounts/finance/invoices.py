"""Accounts Portal Invoices routes (CRUD, GST calc, PDF generation, status, & collections)."""

from __future__ import annotations

import datetime
import io

from flask import (
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

from accounts.finance import (
    acc_finance_bp,
    get_finance_crm_context,
    list_org_products,
    render_crm_link_required_page,
)
from accounts.security import (
    acc_login_required,
    limit_by_user,
    require_acc_permissions,
    require_active_org,
)
from accounts.security.audit import record_audit_event
from accounts.security.permissions import can_edit_draft_voucher
from model import (
    AccInvoicePaymentAllocation,
    AccQuotationInvoiceLink,
    ActivityLog,
    Customer,
    Invoice,
    InvoiceStatus,
    OrderMaster,
    Payment,
    PaymentStatus,
    Project,
    Quotation,
    db,
)
from services.finance import get_or_create_finance_settings, resolve_actor_employee_id
from services.finance.invoices_service import (
    calc_invoice_totals,
    generate_invoice_number,
    get_invoice_paid_amount,
    list_invoices_summary,
    next_invoice_number_preview,
    save_invoice_from_form,
)
from services.finance.payments_service import CANONICAL_PAYMENT_MODES
from services.finance.quotations_service import soft_delete_finance_record
from utils.number_words import number_to_words


@acc_finance_bp.route("/invoices", methods=["GET"])
@acc_finance_bp.route("/invoices/", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def invoice_list():
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Invoices")

    status_filter = request.args.get("status", "all").strip()
    customer_filter = request.args.get("customer_id", "").strip()
    search = request.args.get("q", "").strip().lower()

    all_invoices, invoices_data, kpis = list_invoices_summary(crm_org_id, acc_org_id=acc_org.id)
    filtered = []
    for row in invoices_data:
        if status_filter != "all" and row["status"] != status_filter:
            continue
        if customer_filter and str(row["customer_id"]) != customer_filter:
            continue
        if search:
            hay = f"{row['invoice_number']} {row['customer_name']} {row['company_name']} {row['project_name']}".lower()
            if search not in hay:
                continue
        filtered.append(row)

    customers = (
        Customer.query.filter_by(organization_id=crm_org_id, is_deleted=False)
        .order_by(Customer.name.asc())
        .all()
    )

    return render_template(
        "finance/invoice_list.html",
        org=acc_org,
        invoices=all_invoices,
        invoices_data=filtered,
        kpis=kpis,
        customers=customers,
        status_filter=status_filter,
        customer_filter=customer_filter,
        search=request.args.get("q", "").strip(),
    )


@acc_finance_bp.route("/invoices/new", methods=["GET", "POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.create")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def add_invoice():
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Invoices")

    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id)

    if request.method == "POST":
        if not actor_emp_id:
            flash("No active CRM employee record is available to bind this invoice.", "error")
            return redirect(url_for("acc_finance.add_invoice"))
        try:
            inv_num = generate_invoice_number(crm_org_id)
            invoice = Invoice(
                invoice_number=inv_num,
                organization_id=crm_org_id,
                created_by=actor_emp_id,
                customer_id=1,
            )
            db.session.add(invoice)
            db.session.flush()

            save_invoice_from_form(invoice, request.form, crm_org_id)
            db.session.add(
                ActivityLog(
                    action="invoice_created",
                    entity_type="invoice",
                    entity_id=invoice.id,
                    entity_name=invoice.invoice_number,
                    description=f"Created invoice {invoice.invoice_number} via Accounts",
                    actor_id=actor_emp_id,
                    organization_id=crm_org_id,
                )
            )
            record_audit_event(
                event_type="finance.invoice.created",
                summary=f"Created invoice {invoice.invoice_number} (₹{float(invoice.total_amount or 0):,.2f})",
                acc_organization_id=acc_org.id,
                actor_acc_user_id=acc_user.id,
                actor_crm_user_id=acc_user.crm_user_id,
                entity_type="invoice",
                entity_id=invoice.id,
                meta={"invoice_number": invoice.invoice_number, "total_amount": invoice.total_amount},
                standalone=False,
            )
            db.session.commit()
            flash(f"Invoice {invoice.invoice_number} created.", "success")
            return redirect(url_for("acc_finance.view_invoice", invoice_id=invoice.id))
        except Exception as exc:
            db.session.rollback()
            current_app.logger.error("Accounts invoice create error: %s", exc, exc_info=True)
            flash(f"Could not create invoice: {exc}", "error")

    customers = Customer.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Customer.name.asc()).all()
    projects = Project.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Project.name.asc()).all()
    products = list_org_products(crm_org_id)
    settings = get_or_create_finance_settings(crm_org_id)
    next_number = next_invoice_number_preview(crm_org_id)

    return render_template(
        "finance/invoice_form.html",
        org=acc_org,
        customers=customers,
        projects=projects,
        products=products,
        settings=settings,
        next_number=next_number,
        today=datetime.date.today(),
        mode="create",
        invoice=None,
    )


@acc_finance_bp.route("/invoices/<int:invoice_id>/edit", methods=["GET", "POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def edit_invoice(invoice_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Invoices")

    invoice = Invoice.query.filter_by(
        id=invoice_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    member = g.active_acc_member
    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id) or invoice.created_by
    if not can_edit_draft_voucher(
        member.role,
        actor_acc_user_id=actor_emp_id or acc_user.id,
        draft_created_by_acc_user_id=invoice.created_by,
    ):
        abort(403)

    if request.method == "POST":
        try:
            save_invoice_from_form(invoice, request.form, crm_org_id)
            db.session.add(
                ActivityLog(
                    action="invoice_updated",
                    entity_type="invoice",
                    entity_id=invoice.id,
                    entity_name=invoice.invoice_number,
                    description=f"Updated invoice {invoice.invoice_number} via Accounts",
                    actor_id=actor_emp_id,
                    organization_id=crm_org_id,
                )
            )
            record_audit_event(
                event_type="finance.invoice.updated",
                summary=f"Updated invoice {invoice.invoice_number} (₹{float(invoice.total_amount or 0):,.2f})",
                acc_organization_id=acc_org.id,
                actor_acc_user_id=acc_user.id,
                actor_crm_user_id=acc_user.crm_user_id,
                entity_type="invoice",
                entity_id=invoice.id,
                standalone=False,
            )
            db.session.commit()
            flash(f"Invoice {invoice.invoice_number} updated.", "success")
            return redirect(url_for("acc_finance.view_invoice", invoice_id=invoice.id))
        except Exception as exc:
            db.session.rollback()
            current_app.logger.error("Accounts invoice edit error: %s", exc, exc_info=True)
            flash(f"Could not update invoice: {exc}", "error")

    customers = Customer.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Customer.name.asc()).all()
    projects = Project.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Project.name.asc()).all()
    products = list_org_products(crm_org_id)
    settings = get_or_create_finance_settings(crm_org_id)

    return render_template(
        "finance/invoice_form.html",
        org=acc_org,
        customers=customers,
        projects=projects,
        products=products,
        settings=settings,
        invoice=invoice,
        next_number=invoice.invoice_number,
        today=datetime.date.today(),
        mode="edit",
    )


@acc_finance_bp.route("/invoices/<int:invoice_id>", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def view_invoice(invoice_id: int):
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Invoices")

    invoice = Invoice.query.filter_by(
        id=invoice_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    settings = get_or_create_finance_settings(crm_org_id)
    paid_amount = get_invoice_paid_amount(invoice, acc_org_id=acc_org.id)
    if invoice.status == InvoiceStatus.PAID and paid_amount == 0.0:
        paid_amount = float(invoice.total_amount or 0.0)
    balance_due = max(0.0, float(invoice.total_amount or 0.0) - paid_amount)

    allocations = (
        AccInvoicePaymentAllocation.query.filter_by(
            acc_organization_id=acc_org.id, invoice_id=invoice.id, is_deleted=False
        )
        .order_by(AccInvoicePaymentAllocation.created_at.desc())
        .all()
    )
    alloc_payment_map = {
        int(p.id): p
        for p in Payment.query.filter_by(organization_id=crm_org_id, is_deleted=False).all()
    }
    available_received_payments = [
        p
        for p in alloc_payment_map.values()
        if p.status == PaymentStatus.RECEIVED
    ]

    source_link = AccQuotationInvoiceLink.query.filter_by(
        acc_organization_id=acc_org.id, invoice_id=invoice.id, is_deleted=False
    ).first()
    source_quotation = (
        Quotation.query.filter_by(
            id=source_link.quotation_id, organization_id=crm_org_id, is_deleted=False
        ).first()
        if source_link
        else None
    )
    customer_history = (
        Invoice.query.filter(
            Invoice.organization_id == crm_org_id,
            Invoice.customer_id == invoice.customer_id,
            Invoice.id != invoice.id,
            Invoice.is_deleted.isnot(True),
        )
        .order_by(Invoice.issue_date.desc())
        .limit(8)
        .all()
    )
    customer_orders = (
        OrderMaster.query.filter(
            OrderMaster.organization_id == crm_org_id,
            OrderMaster.customer_id == invoice.customer_id,
            OrderMaster.is_deleted.isnot(True),
        )
        .order_by(OrderMaster.id.desc())
        .all()
    )

    return render_template(
        "finance/invoice_view.html",
        org=acc_org,
        invoice=invoice,
        settings=settings,
        paid_amount=paid_amount,
        balance_due=balance_due,
        allocations=allocations,
        alloc_payment_map=alloc_payment_map,
        available_received_payments=available_received_payments,
        source_quotation=source_quotation,
        customer_history=customer_history,
        customer_orders=customer_orders,
        payment_modes=CANONICAL_PAYMENT_MODES,
        today=datetime.date.today(),
    )


@acc_finance_bp.route("/invoices/<int:invoice_id>/status", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.post")
def update_invoice_status(invoice_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Invoices")

    invoice = Invoice.query.filter_by(
        id=invoice_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    new_status = (request.form.get("status") or "").strip()
    try:
        invoice.status = InvoiceStatus(new_status)
        record_audit_event(
            event_type="finance.invoice.status_changed",
            summary=f"Changed invoice {invoice.invoice_number} status to {invoice.status.value}",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            actor_crm_user_id=acc_user.crm_user_id,
            entity_type="invoice",
            entity_id=invoice.id,
            standalone=False,
        )
        db.session.commit()
        flash(f"Invoice status updated to {invoice.status.value}.", "success")
    except ValueError:
        flash("Invalid invoice status.", "error")
    return redirect(url_for("acc_finance.view_invoice", invoice_id=invoice.id))


@acc_finance_bp.route("/invoices/<int:invoice_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.reverse")
def delete_invoice(invoice_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Invoices")

    invoice = Invoice.query.filter_by(
        id=invoice_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id)
    soft_delete_finance_record(
        invoice,
        deleted_by_emp_id=actor_emp_id,
        deleted_by_acc_user_id=acc_user.id,
    )
    record_audit_event(
        event_type="finance.invoice.deleted",
        summary=f"Soft-deleted invoice {invoice.invoice_number}",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="invoice",
        entity_id=invoice.id,
        standalone=False,
    )
    db.session.commit()
    flash(f"Invoice {invoice.invoice_number} deleted.", "info")
    return redirect(url_for("acc_finance.invoice_list"))


@acc_finance_bp.route("/invoices/<int:invoice_id>/pdf", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def invoice_pdf(invoice_id: int):
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Invoices")

    invoice = Invoice.query.filter_by(
        id=invoice_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    settings = get_or_create_finance_settings(crm_org_id)
    paid_amount = get_invoice_paid_amount(invoice, acc_org_id=acc_org.id)
    if invoice.status == InvoiceStatus.PAID and paid_amount == 0.0:
        paid_amount = float(invoice.total_amount or 0.0)
    balance_due = max(0.0, float(invoice.total_amount or 0.0) - paid_amount)

    html_str = render_template(
        "finance/invoice_pdf.html",
        invoice=invoice,
        settings=settings,
        paid_amount=paid_amount,
        balance_due=balance_due,
    )
    try:
        from xhtml2pdf import pisa

        buf = io.BytesIO()
        result = pisa.CreatePDF(html_str, dest=buf, encoding="utf-8")
        if result.err:
            raise RuntimeError(f"Invoice PDF generation failed ({result.err} errors)")
        buf.seek(0)
        return send_file(
            buf,
            mimetype="application/pdf",
            as_attachment=request.args.get("download") == "1",
            download_name=f"{invoice.invoice_number.replace('/', '-')}.pdf",
        )
    except ImportError:
        return html_str, 200
    except Exception as exc:
        current_app.logger.error("Invoice PDF error: %s", exc, exc_info=True)
        flash(f"Could not generate Invoice PDF: {exc}", "error")
        return redirect(url_for("acc_finance.view_invoice", invoice_id=invoice.id))


@acc_finance_bp.route("/invoices/api/calculate", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def invoice_api_calculate():
    data = request.get_json(silent=True) or {}
    try:
        total_discount = float(data.get("total_discount", 0) or 0)
        total_discount_type = data.get("total_discount_type", "flat")
        additional_charges = float(data.get("additional_charges", 0) or 0)
        additional_charges_taxable = bool(data.get("additional_charges_taxable", False))
        is_igst = bool(data.get("is_igst", False))

        totals = calc_invoice_totals(
            data.get("items", []),
            total_discount,
            total_discount_type,
            additional_charges,
            additional_charges_taxable,
            is_igst,
        )
        totals["words"] = number_to_words(totals["total_amount"])
        totals["total_discount"] = totals["total_discount_amount"]
        totals["additional_charges"] = additional_charges
        totals["is_igst"] = is_igst
        return jsonify({"success": True, "result": totals})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
