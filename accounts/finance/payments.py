"""Accounts Portal Payments routes (Due, Received, History, Allocations, Advances & Receipts)."""

from __future__ import annotations

import datetime
import os
from decimal import Decimal

from flask import (
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)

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
    AccInvoicePaymentAllocation,
    AccPaymentDetail,
    Customer,
    Employee,
    Invoice,
    InvoiceStatus,
    OrderMaster,
    Payment,
    PaymentDocument,
    PaymentPriority,
    PaymentRemark,
    PaymentStatus,
    db,
)
from services.finance import (
    get_or_create_finance_settings,
    resolve_actor_employee_id,
    static_uploads_dir,
)
from services.finance.invoices_service import sync_invoice_payment_status
from services.finance.payments_service import (
    CANONICAL_PAYMENT_MODES,
    add_payment_remark,
    allocate_payment_to_invoice,
    create_payment_record,
    display_payment_method,
    mark_payment_received,
    payment_unallocated_balance,
    save_payment_documents,
)
from services.finance.quotations_service import (
    soft_delete_acc_record,
    soft_delete_finance_record,
)
from utils.security import tenant_record_id


@acc_finance_bp.route("/payments/due", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def due_payments():
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Due Payments")

    q = Payment.query.filter_by(
        organization_id=crm_org_id, is_deleted=False, status=PaymentStatus.PENDING
    )
    search = request.args.get("search", "").strip()
    employee_id = request.args.get("employee_id", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()

    if search:
        like = f"%{search}%"
        q = q.filter(
            db.or_(
                Payment.customer_name.ilike(like),
                Payment.company_name.ilike(like),
                Payment.mobile.ilike(like),
                Payment.payment_number.ilike(like),
            )
        )
    if employee_id.isdigit():
        q = q.filter(Payment.assigned_to == int(employee_id))
    if date_from:
        q = q.filter(Payment.due_date >= datetime.datetime.strptime(date_from, "%Y-%m-%d").date())
    if date_to:
        q = q.filter(Payment.due_date <= datetime.datetime.strptime(date_to, "%Y-%m-%d").date())

    payments = q.order_by(Payment.due_date.asc(), Payment.id.desc()).all()
    today = datetime.date.today()
    employees = Employee.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Employee.name.asc()).all()
    open_invoices = (
        Invoice.query.filter(
            Invoice.organization_id == crm_org_id,
            Invoice.is_deleted.isnot(True),
            Invoice.status != InvoiceStatus.CANCELLED,
        )
        .order_by(Invoice.id.desc())
        .all()
    )

    return render_template(
        "finance/due_payments.html",
        org=acc_org,
        payments=payments,
        employees=employees,
        open_invoices=open_invoices,
        payment_modes=CANONICAL_PAYMENT_MODES,
        total_due_amount=sum(float(p.amount or 0) for p in payments),
        total_due_count=len(payments),
        assigned_count=sum(1 for p in payments if p.assigned_to),
        overdue_count=sum(1 for p in payments if p.due_date and p.due_date < today),
        today=today,
        filters={
            "search": search,
            "employee_id": employee_id,
            "date_from": date_from,
            "date_to": date_to,
        },
    )


@acc_finance_bp.route("/payments/received", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def received_payments():
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Received Payments")

    today = datetime.date.today()
    q = Payment.query.filter_by(
        organization_id=crm_org_id, is_deleted=False, status=PaymentStatus.RECEIVED
    )
    search = request.args.get("search", "").strip()
    mode_filter = request.args.get("payment_mode", "").strip()
    employee_id = request.args.get("employee_id", "").strip()
    date_from = request.args.get("date_from", "").strip()
    date_to = request.args.get("date_to", "").strip()

    if search:
        like = f"%{search}%"
        q = q.filter(
            db.or_(
                Payment.customer_name.ilike(like),
                Payment.company_name.ilike(like),
                Payment.payment_number.ilike(like),
                Payment.transaction_reference.ilike(like),
            )
        )
    if employee_id.isdigit():
        q = q.filter(Payment.received_by == int(employee_id))
    if date_from:
        q = q.filter(Payment.received_date >= datetime.datetime.strptime(date_from, "%Y-%m-%d").date())
    if date_to:
        q = q.filter(Payment.received_date <= datetime.datetime.strptime(date_to, "%Y-%m-%d").date())

    payments = q.order_by(Payment.received_date.desc(), Payment.id.desc()).all()
    detail_map = {
        int(d.payment_id): d
        for d in AccPaymentDetail.query.filter_by(
            acc_organization_id=acc_org.id, is_deleted=False
        ).all()
    }
    if mode_filter:
        payments = [
            p
            for p in payments
            if display_payment_method(p, detail_map.get(p.id)).lower() == mode_filter.lower()
        ]

    method_labels = {p.id: display_payment_method(p, detail_map.get(p.id)) for p in payments}
    unallocated_map = {p.id: float(payment_unallocated_balance(p)) for p in payments}
    employees = Employee.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Employee.name.asc()).all()

    return render_template(
        "finance/received_payments.html",
        org=acc_org,
        payments=payments,
        method_labels=method_labels,
        unallocated_map=unallocated_map,
        employees=employees,
        payment_modes=CANONICAL_PAYMENT_MODES,
        today_total=sum(float(p.amount or 0) for p in payments if p.received_date == today),
        month_total=sum(
            float(p.amount or 0)
            for p in payments
            if p.received_date and p.received_date.month == today.month and p.received_date.year == today.year
        ),
        grand_total=sum(float(p.amount or 0) for p in payments),
        total_transactions=len(payments),
        filters={
            "search": search,
            "payment_mode": mode_filter,
            "employee_id": employee_id,
            "date_from": date_from,
            "date_to": date_to,
        },
    )


@acc_finance_bp.route("/payments/history", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def payment_history():
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Payment History")

    status_filter = request.args.get("status", "all").strip()
    search = request.args.get("search", "").strip()

    q = Payment.query.filter_by(organization_id=crm_org_id, is_deleted=False)
    if status_filter == "Pending":
        q = q.filter(Payment.status == PaymentStatus.PENDING)
    elif status_filter == "Received":
        q = q.filter(Payment.status == PaymentStatus.RECEIVED)
    if search:
        like = f"%{search}%"
        q = q.filter(
            db.or_(
                Payment.customer_name.ilike(like),
                Payment.company_name.ilike(like),
                Payment.payment_number.ilike(like),
                Payment.transaction_reference.ilike(like),
            )
        )

    all_payments = q.order_by(Payment.created_at.desc(), Payment.id.desc()).all()
    detail_map = {
        int(d.payment_id): d
        for d in AccPaymentDetail.query.filter_by(
            acc_organization_id=acc_org.id, is_deleted=False
        ).all()
    }
    allocations = (
        AccInvoicePaymentAllocation.query.filter_by(
            acc_organization_id=acc_org.id, is_deleted=False
        )
        .order_by(AccInvoicePaymentAllocation.created_at.desc())
        .limit(100)
        .all()
    )
    inv_map = {
        int(i.id): i
        for i in Invoice.query.filter_by(organization_id=crm_org_id, is_deleted=False).all()
    }
    pay_map = {
        int(p.id): p
        for p in Payment.query.filter_by(organization_id=crm_org_id, is_deleted=False).all()
    }

    return render_template(
        "finance/payment_history.html",
        org=acc_org,
        payments=all_payments,
        detail_map=detail_map,
        method_labels={p.id: display_payment_method(p, detail_map.get(p.id)) for p in all_payments},
        unallocated_map={p.id: float(payment_unallocated_balance(p)) for p in all_payments},
        allocations=allocations,
        inv_map=inv_map,
        pay_map=pay_map,
        status_filter=status_filter,
        search=search,
    )


@acc_finance_bp.route("/payments/add", methods=["GET", "POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.create")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def add_payment():
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Add Payment")

    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id)
    if request.method == "POST":
        try:
            payment = create_payment_record(
                acc_org=acc_org,
                acc_user=acc_user,
                crm_org_id=crm_org_id,
                form=request.form,
                files=request.files,
                actor_employee_id=actor_emp_id,
            )
            record_audit_event(
                event_type="finance.payment.created",
                summary=f"Created payment {payment.payment_number} ({payment.status.value}) ₹{float(payment.amount):,.2f}",
                acc_organization_id=acc_org.id,
                actor_acc_user_id=acc_user.id,
                actor_crm_user_id=acc_user.crm_user_id,
                entity_type="payment",
                entity_id=payment.id,
                standalone=False,
            )
            db.session.commit()
            flash(f"Payment {payment.payment_number} saved.", "success")
            return redirect(url_for("acc_finance.view_payment", payment_id=payment.id))
        except Exception as exc:
            db.session.rollback()
            flash(f"Could not save payment: {exc}", "error")

    employees = Employee.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Employee.name.asc()).all()
    customers = Customer.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Customer.name.asc()).all()
    invoices = (
        Invoice.query.filter(
            Invoice.organization_id == crm_org_id,
            Invoice.is_deleted.isnot(True),
            Invoice.status != InvoiceStatus.CANCELLED,
        )
        .order_by(Invoice.id.desc())
        .all()
    )
    return render_template(
        "finance/payment_form.html",
        org=acc_org,
        payment=None,
        employees=employees,
        customers=customers,
        invoices=invoices,
        priorities=PaymentPriority,
        payment_modes=CANONICAL_PAYMENT_MODES,
        today=datetime.date.today().isoformat(),
        prefill_invoice_id=request.args.get("invoice_id", type=int),
    )


@acc_finance_bp.route("/payments/<int:payment_id>/edit", methods=["GET", "POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
def edit_payment(payment_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Edit Payment")

    payment = Payment.query.filter_by(
        id=payment_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()

    if request.method == "POST":
        try:
            due_date_str = request.form.get("due_date")
            assigned_emp_id = tenant_record_id(
                Employee, request.form.get("assigned_to"), crm_org_id, is_deleted=False
            )
            payment.customer_name = request.form["customer_name"].strip()
            payment.company_name = request.form.get("company_name", "").strip() or None
            payment.mobile = request.form["mobile"].strip()
            payment.email = request.form.get("email", "").strip() or None
            payment.amount = Decimal(str(request.form["amount"]))
            if due_date_str:
                payment.due_date = datetime.datetime.strptime(due_date_str, "%Y-%m-%d").date()
            payment.assigned_to = assigned_emp_id
            payment.priority = PaymentPriority(request.form.get("priority", PaymentPriority.MEDIUM.value))
            payment.notes = request.form.get("notes", "").strip() or None

            save_payment_documents(payment, request.files.getlist("documents"), acc_user.crm_user_id)
            record_audit_event(
                event_type="finance.payment.updated",
                summary=f"Updated payment {payment.payment_number}",
                acc_organization_id=acc_org.id,
                actor_acc_user_id=acc_user.id,
                actor_crm_user_id=acc_user.crm_user_id,
                entity_type="payment",
                entity_id=payment.id,
                standalone=False,
            )
            db.session.commit()
            flash(f"Payment {payment.payment_number} updated.", "success")
            return redirect(url_for("acc_finance.view_payment", payment_id=payment.id))
        except Exception as exc:
            db.session.rollback()
            flash(f"Could not update payment: {exc}", "error")

    employees = Employee.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Employee.name.asc()).all()
    customers = Customer.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Customer.name.asc()).all()
    invoices = (
        Invoice.query.filter(
            Invoice.organization_id == crm_org_id,
            Invoice.is_deleted.isnot(True),
            Invoice.status != InvoiceStatus.CANCELLED,
        )
        .order_by(Invoice.id.desc())
        .all()
    )
    return render_template(
        "finance/payment_form.html",
        org=acc_org,
        payment=payment,
        employees=employees,
        customers=customers,
        invoices=invoices,
        priorities=PaymentPriority,
        payment_modes=CANONICAL_PAYMENT_MODES,
        today=datetime.date.today().isoformat(),
        prefill_invoice_id=payment.invoice_id,
    )


@acc_finance_bp.route("/payments/<int:payment_id>", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def view_payment(payment_id: int):
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Payment Details")

    payment = Payment.query.filter_by(
        id=payment_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    detail = AccPaymentDetail.query.filter_by(payment_id=payment.id, is_deleted=False).first()
    allocations = (
        AccInvoicePaymentAllocation.query.filter_by(
            acc_organization_id=acc_org.id, payment_id=payment.id, is_deleted=False
        )
        .order_by(AccInvoicePaymentAllocation.created_at.desc())
        .all()
    )
    inv_map = {
        int(i.id): i
        for i in Invoice.query.filter_by(organization_id=crm_org_id, is_deleted=False).all()
    }
    open_invoices = [
        i for i in inv_map.values() if i.status != InvoiceStatus.CANCELLED
    ]
    orders = (
        OrderMaster.query.filter_by(organization_id=crm_org_id, is_deleted=False)
        .order_by(OrderMaster.id.desc())
        .all()
    )
    return render_template(
        "finance/payment_view.html",
        org=acc_org,
        payment=payment,
        payment_method=display_payment_method(payment, detail),
        detail=detail,
        unallocated_balance=float(payment_unallocated_balance(payment)),
        allocations=allocations,
        inv_map=inv_map,
        open_invoices=open_invoices,
        orders=orders,
        payment_modes=CANONICAL_PAYMENT_MODES,
        today=datetime.date.today().isoformat(),
    )


@acc_finance_bp.route("/payments/<int:payment_id>/receipt", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def payment_receipt(payment_id: int):
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Payment Receipt")

    payment = Payment.query.filter_by(
        id=payment_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    detail = AccPaymentDetail.query.filter_by(payment_id=payment.id).first()
    settings = get_or_create_finance_settings(crm_org_id)
    allocations = AccInvoicePaymentAllocation.query.filter_by(
        acc_organization_id=acc_org.id, payment_id=payment.id, is_deleted=False
    ).all()
    inv_map = {
        int(i.id): i
        for i in Invoice.query.filter_by(organization_id=crm_org_id, is_deleted=False).all()
    }
    return render_template(
        "finance/payment_receipt.html",
        org=acc_org,
        payment=payment,
        payment_method=display_payment_method(payment, detail),
        settings=settings,
        allocations=allocations,
        inv_map=inv_map,
    )


@acc_finance_bp.route("/payments/<int:payment_id>/mark-received", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.post")
def mark_payment_received_route(payment_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Payments")

    payment = Payment.query.filter_by(
        id=payment_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id)

    try:
        inv_id = tenant_record_id(Invoice, request.form.get("invoice_id"), crm_org_id, is_deleted=False)
        mark_payment_received(
            acc_org=acc_org,
            acc_user=acc_user,
            payment=payment,
            mode_raw=request.form.get("payment_mode"),
            amount_received=request.form.get("amount_received"),
            transaction_ref=request.form.get("transaction_reference"),
            received_date_str=request.form.get("received_date"),
            received_remarks=request.form.get("received_remarks"),
            invoice_id=inv_id,
            is_advance=request.form.get("is_advance") == "1",
            actor_employee_id=actor_emp_id,
        )
        record_audit_event(
            event_type="finance.payment.received",
            summary=f"Marked payment {payment.payment_number} as Received (₹{float(payment.amount):,.2f})",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            actor_crm_user_id=acc_user.crm_user_id,
            entity_type="payment",
            entity_id=payment.id,
            standalone=False,
        )
        db.session.commit()
        flash(f"Payment {payment.payment_number} marked as Received.", "success")
    except Exception as exc:
        db.session.rollback()
        flash(f"Could not mark payment received: {exc}", "error")
    return redirect(request.referrer or url_for("acc_finance.view_payment", payment_id=payment.id))


@acc_finance_bp.route("/payments/<int:payment_id>/allocate", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.post")
def allocate_payment_route(payment_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Payments")

    payment = Payment.query.filter_by(
        id=payment_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id)

    try:
        invoice_id = tenant_record_id(
            Invoice, request.form.get("invoice_id"), crm_org_id, allow_none=False, is_deleted=False
        )
        order_id = tenant_record_id(
            OrderMaster, request.form.get("order_id"), crm_org_id, is_deleted=False
        )
        alloc = allocate_payment_to_invoice(
            acc_org=acc_org,
            acc_user=acc_user,
            payment=payment,
            invoice_id=invoice_id,
            allocated_amount=request.form.get("allocated_amount") or "0",
            payment_method=request.form.get("payment_mode"),
            reference_number=request.form.get("reference_number"),
            is_advance=request.form.get("is_advance") == "1",
            notes=request.form.get("notes"),
            actor_employee_id=actor_emp_id,
            order_id=order_id,
        )
        record_audit_event(
            event_type="finance.payment.allocated",
            summary=f"Allocated ₹{float(alloc.allocated_amount):,.2f} from {payment.payment_number} to Invoice #{invoice_id}",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            actor_crm_user_id=acc_user.crm_user_id,
            entity_type="payment",
            entity_id=payment.id,
            standalone=False,
        )
        db.session.commit()
        flash("Payment allocated to invoice.", "success")
    except Exception as exc:
        db.session.rollback()
        flash(f"Allocation failed: {exc}", "error")

    next_target = request.form.get("return_to")
    if next_target == "invoice" and request.form.get("invoice_id", "").isdigit():
        return redirect(url_for("acc_finance.view_invoice", invoice_id=int(request.form["invoice_id"])))
    return redirect(url_for("acc_finance.view_payment", payment_id=payment.id))


@acc_finance_bp.route("/payments/<int:payment_id>/remark", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.create")
def add_payment_remark_route(payment_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Payments")

    payment = Payment.query.filter_by(
        id=payment_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    try:
        add_payment_remark(
            payment=payment,
            remark_text=request.form.get("remark", ""),
            crm_user_id=acc_user.crm_user_id,
        )
        record_audit_event(
            event_type="finance.payment.remark_added",
            summary=f"Added remark on payment {payment.payment_number}",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            entity_type="payment",
            entity_id=payment.id,
            standalone=False,
        )
        db.session.commit()
        flash("Remark added.", "success")
    except ValueError as ve:
        flash(str(ve), "error")
    return redirect(url_for("acc_finance.view_payment", payment_id=payment.id))


@acc_finance_bp.route("/payments/document/<int:doc_id>", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def download_payment_document(doc_id: int):
    _acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        abort(404)
    doc = (
        PaymentDocument.query.join(Payment, PaymentDocument.payment_id == Payment.id)
        .filter(
            PaymentDocument.id == doc_id,
            PaymentDocument.is_deleted.isnot(True),
            Payment.organization_id == crm_org_id,
            Payment.is_deleted.isnot(True),
        )
        .first_or_404()
    )
    base = os.path.realpath(static_uploads_dir("receipts"))
    target = os.path.realpath(os.path.join(base, doc.filename))
    if not target.startswith(base + os.sep) or not os.path.isfile(target):
        abort(404)
    resp = send_file(target, as_attachment=True, download_name=doc.original_name)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@acc_finance_bp.route("/payments/<int:payment_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.reverse")
def delete_payment(payment_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Payments")

    payment = Payment.query.filter_by(
        id=payment_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id)
    soft_delete_finance_record(
        payment,
        deleted_by_emp_id=actor_emp_id,
        deleted_by_acc_user_id=acc_user.id,
    )
    record_audit_event(
        event_type="finance.payment.deleted",
        summary=f"Soft-deleted payment {payment.payment_number} ({payment.customer_name})",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="payment",
        entity_id=payment.id,
        standalone=False,
    )
    db.session.commit()
    flash(f"Payment {payment.payment_number} deleted.", "info")
    return redirect(url_for("acc_finance.payment_history"))


@acc_finance_bp.route("/payments/document/<int:doc_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
def delete_payment_document(doc_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Payments")

    doc = (
        PaymentDocument.query.join(Payment, PaymentDocument.payment_id == Payment.id)
        .filter(
            PaymentDocument.id == doc_id,
            PaymentDocument.is_deleted.isnot(True),
            Payment.organization_id == crm_org_id,
            Payment.is_deleted.isnot(True),
        )
        .first_or_404()
    )
    soft_delete_finance_record(doc)
    record_audit_event(
        event_type="finance.payment_document.soft_deleted",
        summary=f"Soft-deleted payment document #{doc.id} ({doc.original_name})",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="payment_document",
        entity_id=doc.id,
        standalone=False,
    )
    db.session.commit()
    flash("Supporting document moved to Trash.", "info")
    return redirect(url_for("acc_finance.view_payment", payment_id=doc.payment_id))


@acc_finance_bp.route("/payments/allocation/<int:alloc_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.reverse")
def delete_payment_allocation(alloc_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Payments")

    alloc = AccInvoicePaymentAllocation.query.filter_by(
        id=alloc_id, acc_organization_id=acc_org.id, is_deleted=False
    ).first_or_404()
    soft_delete_acc_record(alloc, deleted_by_acc_user_id=acc_user.id)
    if alloc.invoice_id:
        inv = Invoice.query.filter_by(
            id=alloc.invoice_id, organization_id=crm_org_id, is_deleted=False
        ).first()
        if inv is not None:
            db.session.flush()
            sync_invoice_payment_status(inv, acc_org)
    record_audit_event(
        event_type="finance.payment_allocation.soft_deleted",
        summary=f"Soft-deleted payment allocation #{alloc.id}",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="payment_allocation",
        entity_id=alloc.id,
        standalone=False,
    )
    db.session.commit()
    flash("Payment allocation moved to Trash.", "info")
    return redirect(url_for("acc_finance.view_payment", payment_id=alloc.payment_id))


@acc_finance_bp.route("/payments/remark/<int:remark_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.reverse")
def delete_payment_remark(remark_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Payments")

    rem = (
        PaymentRemark.query.join(Payment, PaymentRemark.payment_id == Payment.id)
        .filter(
            PaymentRemark.id == remark_id,
            PaymentRemark.is_deleted.isnot(True),
            Payment.organization_id == crm_org_id,
            Payment.is_deleted.isnot(True),
        )
        .first_or_404()
    )
    soft_delete_finance_record(rem)
    record_audit_event(
        event_type="finance.payment_remark.soft_deleted",
        summary=f"Soft-deleted payment remark #{rem.id}",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="payment_remark",
        entity_id=rem.id,
        standalone=False,
    )
    db.session.commit()
    flash("Remark moved to Trash.", "info")
    return redirect(url_for("acc_finance.view_payment", payment_id=rem.payment_id))
