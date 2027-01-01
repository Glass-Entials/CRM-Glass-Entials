"""Accounts Portal Expenses routes (CRUD, approvals, reimbursements, private receipts, CSV)."""

from __future__ import annotations

import datetime
import io
import json

from flask import (
    abort,
    flash,
    g,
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
    normalize_role,
    require_acc_permissions,
    require_active_org,
)
from accounts.security.audit import record_audit_event
from accounts.security.permissions import has_permission
from model import (
    Employee,
    Expense,
    ExpenseCategory,
    ExpenseStatus,
    Project,
    db,
)
from services.finance import resolve_actor_employee_id
from services.finance.expenses_service import (
    build_expenses_csv,
    list_expenses_context,
    resolve_private_receipt_path,
    save_expense_receipts,
)
from services.finance.quotations_service import soft_delete_finance_record
from utils.security import tenant_record_id


def _own_crm_employee(acc_user, crm_org_id: int):
    if acc_user is None or not acc_user.crm_user_id:
        return None
    return (
        Employee.query.filter_by(user_id=int(acc_user.crm_user_id), organization_id=int(crm_org_id))
        .filter(Employee.is_deleted.isnot(True))
        .first()
    )


def _is_expense_manager(member) -> bool:
    role_name = normalize_role(member.role) if member else None
    return role_name in ("owner", "admin", "accountant") or has_permission(role_name, "vouchers.post")


@acc_finance_bp.route("/expenses", methods=["GET"])
@acc_finance_bp.route("/expenses/", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def expenses_list():
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Expenses")

    member = g.active_acc_member
    is_priv = _is_expense_manager(member)
    own_emp = _own_crm_employee(acc_user, crm_org_id)

    selected_status = request.args.get("status", "").strip()
    selected_category = request.args.get("category", "").strip()
    selected_member = (request.args.get("member") or request.args.get("employee_id") or "").strip()
    selected_month = request.args.get("month", "").strip()
    search_query = request.args.get("q", "").strip()

    ctx = list_expenses_context(
        crm_org_id,
        is_privileged=is_priv,
        own_employee_id=own_emp.id if own_emp else None,
        selected_status=selected_status,
        selected_category=selected_category,
        selected_member=selected_member,
        selected_month=selected_month,
        search_query=search_query,
    )
    return render_template(
        "finance/expenses_list.html",
        org=acc_org,
        expenses=ctx["expenses"],
        categories=ctx["categories"],
        statuses=ctx["statuses"],
        team_members=ctx["team_members"],
        month_options=ctx["month_options"],
        current_month_key=ctx["current_month_key"],
        summary=ctx["summary"],
        is_privileged=is_priv,
        selected_status=selected_status,
        selected_category=selected_category,
        selected_member=selected_member,
        selected_month=selected_month,
        search_query=search_query,
    )


@acc_finance_bp.route("/expenses/export", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def export_expenses_csv():
    _acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Expenses")
    member = g.active_acc_member
    own_emp = _own_crm_employee(acc_user, crm_org_id)
    ctx = list_expenses_context(
        crm_org_id,
        is_privileged=_is_expense_manager(member),
        own_employee_id=own_emp.id if own_emp else None,
        selected_status=request.args.get("status", "").strip(),
        selected_category=request.args.get("category", "").strip(),
        selected_member=request.args.get("member", "").strip(),
        selected_month=request.args.get("month", "").strip(),
        search_query=request.args.get("q", "").strip(),
    )
    csv_bytes = build_expenses_csv(ctx["expenses"])
    return send_file(
        io.BytesIO(csv_bytes),
        mimetype="text/csv",
        as_attachment=True,
        download_name="expenses_report.csv",
    )


@acc_finance_bp.route("/expenses/add", methods=["GET", "POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.create")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def add_expense():
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Expenses")

    member = g.active_acc_member
    is_priv = _is_expense_manager(member)
    own_emp = _own_crm_employee(acc_user, crm_org_id)

    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        amount_raw = (request.form.get("amount") or "").strip()
        category_val = request.form.get("category", "Other")
        for_someone_else = str(request.form.get("for_someone_else") or "").strip().lower() in (
            "1", "true", "on", "yes"
        )
        raw_emp_id = (request.form.get("employee_id") or "").strip()

        if for_someone_else or (raw_emp_id and (not own_emp or str(own_emp.id) != raw_emp_id)):
            if not is_priv:
                abort(403)
            if not raw_emp_id:
                flash("Please select an employee for this expense.", "error")
                return redirect(url_for("acc_finance.add_expense"))
            target_emp_id = tenant_record_id(
                Employee, raw_emp_id, crm_org_id, allow_none=False, is_deleted=False
            )
        else:
            target_emp_id = own_emp.id if own_emp else resolve_actor_employee_id(acc_user, crm_org_id)
            if not target_emp_id:
                flash("Please select an employee for this expense.", "error")
                return redirect(url_for("acc_finance.add_expense"))

        if not title or not amount_raw:
            flash("Title and amount are required.", "error")
            return redirect(url_for("acc_finance.add_expense"))

        date_str = (request.form.get("date") or "").strip()
        date_obj = (
            datetime.datetime.strptime(date_str, "%Y-%m-%d")
            if date_str
            else datetime.datetime.utcnow()
        )
        travel_raw = (request.form.get("travel_data") or "").strip()
        if category_val == "Travel" and travel_raw:
            try:
                description = json.dumps(json.loads(travel_raw))
            except (json.JSONDecodeError, ValueError):
                description = travel_raw
        else:
            description = request.form.get("description", "")

        receipt_filename = None
        if "receipts" in request.files:
            receipt_filename = save_expense_receipts(request.files.getlist("receipts"))

        cat_map = {e.value: e for e in ExpenseCategory}
        proj_id = tenant_record_id(
            Project, request.form.get("project_id"), crm_org_id, is_deleted=False
        )

        new_exp = Expense(
            title=title,
            amount=float(amount_raw),
            date=date_obj,
            category=cat_map.get(category_val, ExpenseCategory.OTHER),
            description=description,
            receipt_path=receipt_filename,
            organization_id=crm_org_id,
            employee_id=target_emp_id,
            project_id=proj_id,
        )
        db.session.add(new_exp)
        db.session.flush()
        record_audit_event(
            event_type="finance.expense.created",
            summary=f"Created expense '{new_exp.title}' (₹{new_exp.amount:,.2f})",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            actor_crm_user_id=acc_user.crm_user_id,
            entity_type="expense",
            entity_id=new_exp.id,
            standalone=False,
        )
        db.session.commit()
        flash("Expense recorded successfully.", "success")
        return redirect(url_for("acc_finance.expenses_list"))

    projects = Project.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Project.name.asc()).all()
    employees = (
        Employee.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Employee.name.asc()).all()
        if is_priv
        else []
    )
    return render_template(
        "finance/expense_form.html",
        org=acc_org,
        expense=None,
        projects=projects,
        employees=employees,
        can_add_for_others=is_priv,
        current_emp=own_emp,
        categories=[e.value for e in ExpenseCategory],
        travel_rows=[],
        today_date=datetime.date.today().isoformat(),
        mode="create",
    )


@acc_finance_bp.route("/expenses/<int:expense_id>", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def view_expense(expense_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Expense")

    expense = Expense.query.filter_by(
        id=expense_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    member = g.active_acc_member
    is_priv = _is_expense_manager(member)
    own_emp = _own_crm_employee(acc_user, crm_org_id)
    if not is_priv and (not own_emp or expense.employee_id != own_emp.id):
        abort(403)

    travel_rows = None
    if expense.category == ExpenseCategory.TRAVEL and expense.description:
        try:
            parsed = json.loads(expense.description)
            if isinstance(parsed, list):
                travel_rows = parsed
        except (json.JSONDecodeError, ValueError):
            travel_rows = None

    receipt_files = [f.strip() for f in (expense.receipt_path or "").split(",") if f.strip()]

    return render_template(
        "finance/expense_view.html",
        org=acc_org,
        expense=expense,
        travel_rows=travel_rows,
        receipt_files=receipt_files,
        is_privileged=is_priv,
    )


@acc_finance_bp.route("/expenses/<int:expense_id>/edit", methods=["GET", "POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
def edit_expense(expense_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Edit Expense")

    expense = Expense.query.filter_by(
        id=expense_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    member = g.active_acc_member
    is_priv = _is_expense_manager(member)
    own_emp = _own_crm_employee(acc_user, crm_org_id)
    if not is_priv and (not own_emp or expense.employee_id != own_emp.id):
        abort(403)

    if request.method == "POST":
        expense.title = (request.form.get("title") or "").strip() or expense.title
        expense.amount = float(request.form.get("amount") or expense.amount)
        date_str = (request.form.get("date") or "").strip()
        if date_str:
            expense.date = datetime.datetime.strptime(date_str, "%Y-%m-%d")
        cat_map = {e.value: e for e in ExpenseCategory}
        category_val = request.form.get("category") or "Other"
        expense.category = cat_map.get(category_val, ExpenseCategory.OTHER)
        expense.project_id = tenant_record_id(
            Project, request.form.get("project_id"), crm_org_id, is_deleted=False
        )
        travel_raw = (request.form.get("travel_data") or "").strip()
        if category_val == "Travel" and travel_raw:
            try:
                expense.description = json.dumps(json.loads(travel_raw))
            except (json.JSONDecodeError, ValueError):
                expense.description = travel_raw
        else:
            expense.description = request.form.get("description", "")

        if "receipts" in request.files:
            new_receipts = save_expense_receipts(request.files.getlist("receipts"))
            if new_receipts:
                existing = [r.strip() for r in (expense.receipt_path or "").split(",") if r.strip()]
                existing.extend([r.strip() for r in new_receipts.split(",") if r.strip()])
                expense.receipt_path = ",".join(existing)

        record_audit_event(
            event_type="finance.expense.updated",
            summary=f"Updated expense '{expense.title}'",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            actor_crm_user_id=acc_user.crm_user_id,
            entity_type="expense",
            entity_id=expense.id,
            standalone=False,
        )
        db.session.commit()
        flash("Expense updated.", "success")
        return redirect(url_for("acc_finance.view_expense", expense_id=expense.id))

    travel_rows = []
    if expense.category == ExpenseCategory.TRAVEL and expense.description:
        try:
            parsed = json.loads(expense.description)
            if isinstance(parsed, list):
                travel_rows = parsed
        except (json.JSONDecodeError, ValueError):
            travel_rows = []

    projects = Project.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Project.name.asc()).all()
    return render_template(
        "finance/expense_form.html",
        org=acc_org,
        expense=expense,
        projects=projects,
        employees=[],
        can_add_for_others=False,
        current_emp=own_emp,
        categories=[e.value for e in ExpenseCategory],
        travel_rows=travel_rows,
        today_date=expense.date.strftime("%Y-%m-%d") if expense.date else datetime.date.today().isoformat(),
        mode="edit",
    )


@acc_finance_bp.route("/expenses/<int:expense_id>/status", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.post")
def update_expense_status(expense_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Expenses")

    expense = Expense.query.filter_by(
        id=expense_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    status_str = (request.form.get("status") or "").strip()
    status_map = {e.value: e for e in ExpenseStatus}
    if status_str in status_map:
        expense.status = status_map[status_str]
        record_audit_event(
            event_type="finance.expense.status_changed",
            summary=f"Set expense #{expense.id} status to {status_str}",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            actor_crm_user_id=acc_user.crm_user_id,
            entity_type="expense",
            entity_id=expense.id,
            standalone=False,
        )
        db.session.commit()
        flash(f"Expense status updated to {status_str}.", "success")
    return redirect(request.referrer or url_for("acc_finance.expenses_list"))


@acc_finance_bp.route("/expenses/<int:expense_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.reverse")
def delete_expense(expense_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Expenses")

    expense = Expense.query.filter_by(
        id=expense_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id)
    soft_delete_finance_record(
        expense,
        deleted_by_emp_id=actor_emp_id,
        deleted_by_acc_user_id=acc_user.id,
    )
    record_audit_event(
        event_type="finance.expense.deleted",
        summary=f"Soft-deleted expense #{expense.id} ({expense.title})",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="expense",
        entity_id=expense.id,
        standalone=False,
    )
    db.session.commit()
    flash("Expense deleted.", "info")
    return redirect(url_for("acc_finance.expenses_list"))


@acc_finance_bp.route("/expenses/<int:expense_id>/receipt/<path:filename>", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def view_expense_receipt(expense_id: int, filename: str):
    _acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        abort(404)
    expense = Expense.query.filter_by(
        id=expense_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    member = g.active_acc_member
    own_emp = _own_crm_employee(acc_user, crm_org_id)
    if not _is_expense_manager(member) and (not own_emp or expense.employee_id != own_emp.id):
        abort(403)

    target = resolve_private_receipt_path(expense, filename)
    if not target:
        abort(404)
    resp = send_file(target, as_attachment=False, conditional=False)
    resp.headers["Cache-Control"] = "no-store"
    return resp
