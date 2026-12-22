import os
import re
import uuid
import json
from datetime import datetime, timedelta

from flask import (
    Blueprint,
    abort,
    render_template,
    request,
    flash,
    redirect,
    url_for,
    current_app,
)
from flask_login import login_required, current_user
from model import (
    db,
    Expense,
    ExpenseCategory,
    ExpenseStatus,
    Employee,
    Project,
    UserRole,
)
from werkzeug.utils import secure_filename
from utils.security import is_admin_or_accountant, tenant_record_id, safe_redirect_target

from utils.legacy_finance_lock import register_legacy_finance_lock

expenses_bp = Blueprint("expenses", __name__, url_prefix="/expenses")
register_legacy_finance_lock(expenses_bp, module_title="Expenses", target_path="/expenses")


def allowed_file(filename):
    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "pdf"}
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def save_uploaded_files(file_list):
    """Save a list of FileStorage objects; return comma-separated filenames string."""
    upload_root = (
        current_app.config.get("UPLOAD_FOLDER")
        or current_app.config.get("PRIVATE_UPLOAD_FOLDER")
        or os.path.join(current_app.root_path, "var", "uploads")
    )
    upload_dir = os.path.join(upload_root, "receipts")
    os.makedirs(upload_dir, exist_ok=True)
    saved = []
    for file in file_list:
        if file and file.filename != "" and allowed_file(file.filename):
            ext = file.filename.rsplit(".", 1)[1].lower()
            unique_name = f"{uuid.uuid4().hex}.{ext}"
            file.save(os.path.join(upload_dir, unique_name))
            saved.append(unique_name)
    return ",".join(saved) if saved else None


def _get_current_org_employee(user, org_id):
    if not user or not getattr(user, "is_authenticated", False) or not org_id:
        return None
    return (
        Employee.query.filter_by(user_id=user.id, organization_id=org_id)
        .filter(Employee.is_deleted.isnot(True))
        .first()
    )


def _active_org_employees(org_id):
    return (
        Employee.query.filter_by(organization_id=org_id)
        .filter(Employee.is_deleted.isnot(True))
        .order_by(Employee.name.asc())
        .all()
    )


@expenses_bp.route("/")
@login_required
def expenses_list():
    org_id = current_user.organization_id
    is_privileged = is_admin_or_accountant(current_user, org_id)

    # Permission Logic
    if is_privileged:
        # Owner/Admin sees everyone's expenses in the organization
        expenses = (
            Expense.query.filter_by(organization_id=org_id, is_deleted=False)
            .order_by(Expense.date.desc(), Expense.id.desc())
            .all()
        )
    else:
        # Employees see only their own expenses scoped to the organization
        if not current_user.employee:
            flash("Employee record not found for your user.", "profileerror")
            return redirect(url_for("home_page"))
        expenses = (
            Expense.query.filter_by(
                employee_id=current_user.employee.id,
                organization_id=org_id,
                is_deleted=False,
            )
            .order_by(Expense.date.desc(), Expense.id.desc())
            .all()
        )

    # Team member filter options + counts
    emp_counts = {}
    emp_fallback_names = {}
    for exp in expenses:
        if exp.employee_id:
            emp_counts[exp.employee_id] = emp_counts.get(exp.employee_id, 0) + 1
            if exp.employee and exp.employee_id not in emp_fallback_names:
                emp_fallback_names[exp.employee_id] = (
                    exp.employee.name,
                    exp.employee.position or "",
                )

    team_members = []
    if is_privileged:
        org_employees = (
            Employee.query.filter_by(organization_id=org_id, is_deleted=False)
            .order_by(Employee.name.asc())
            .all()
        )
        seen_emp_ids = set()
        for emp in org_employees:
            seen_emp_ids.add(emp.id)
            team_members.append({
                "id": str(emp.id),
                "name": emp.name,
                "position": emp.position or "",
                "count": emp_counts.get(emp.id, 0),
            })
        for eid, (ename, epos) in emp_fallback_names.items():
            if eid not in seen_emp_ids:
                team_members.append({
                    "id": str(eid),
                    "name": ename,
                    "position": epos,
                    "count": emp_counts.get(eid, 0),
                })
        team_members.sort(key=lambda m: m["name"].lower())
    elif current_user.employee:
        team_members.append({
            "id": str(current_user.employee.id),
            "name": current_user.employee.name,
            "position": current_user.employee.position or "",
            "count": len(expenses),
        })

    # Month filter options (YYYY-MM descending)
    now_dt = datetime.utcnow()
    current_month_key = now_dt.strftime("%Y-%m")
    first_of_this_month = now_dt.replace(day=1)
    last_month_dt = first_of_this_month - timedelta(days=1)
    last_month_key = last_month_dt.strftime("%Y-%m")

    month_counts = {}
    for exp in expenses:
        if exp.date:
            mk = exp.date.strftime("%Y-%m")
            month_counts[mk] = month_counts.get(mk, 0) + 1

    all_month_keys = set(month_counts.keys())
    all_month_keys.add(current_month_key)
    month_options = []
    for mk in sorted(all_month_keys, reverse=True):
        try:
            dt_obj = datetime.strptime(mk + "-01", "%Y-%m-%d")
            label = dt_obj.strftime("%B %Y")
        except ValueError:
            label = mk
        month_options.append({
            "value": mk,
            "label": label,
            "count": month_counts.get(mk, 0),
        })

    categories = [e.value for e in ExpenseCategory]
    statuses = [e.value for e in ExpenseStatus]
    selected_status = request.args.get("status", "").strip()
    selected_category = request.args.get("category", "").strip()
    raw_member = (request.args.get("member") or request.args.get("employee_id") or "").strip()
    selected_member = raw_member if (is_privileged and raw_member.isdigit()) else ""
    raw_month = request.args.get("month", "").strip()
    selected_month = raw_month if re.fullmatch(r"\d{4}-\d{2}", raw_month) else ""
    search_query = request.args.get("q", "").strip()

    return render_template(
        "accounts/expenses_list.html",
        expenses=expenses,
        categories=categories,
        statuses=statuses,
        team_members=team_members,
        month_options=month_options,
        current_month_key=current_month_key,
        last_month_key=last_month_key,
        is_privileged=is_privileged,
        selected_status=selected_status,
        selected_category=selected_category,
        selected_member=selected_member,
        selected_month=selected_month,
        search_query=search_query,
    )


@expenses_bp.route("/add", methods=["GET", "POST"])
@login_required
def add_expense():
    org_id = current_user.organization_id
    is_privileged = is_admin_or_accountant(current_user, org_id)
    current_emp = _get_current_org_employee(current_user, org_id)

    if not current_emp and not is_privileged:
        flash("Employee record not found for your user.", "profileerror")
        return redirect(url_for("home_page"))

    if request.method == "POST":
        title = request.form.get("title")
        amount = request.form.get("amount")
        category_val = request.form.get("category")
        project_id = request.form.get("project_id")

        for_someone_else = str(request.form.get("for_someone_else") or "").strip().lower() in (
            "1",
            "true",
            "on",
            "yes",
        )
        raw_emp_id = (request.form.get("employee_id") or "").strip()

        if for_someone_else or (
            raw_emp_id and (not current_emp or str(current_emp.id) != raw_emp_id)
        ):
            if not is_privileged:
                abort(403)
            if not raw_emp_id:
                flash("Please select an employee for this expense.", "expenseerror")
                return redirect(url_for("expenses.add_expense"))
            target_emp_id = tenant_record_id(
                Employee, raw_emp_id, org_id, allow_none=False, is_deleted=False
            )
        else:
            if not current_emp:
                flash(
                    "Please select an employee using 'Add on behalf of another employee'.",
                    "expenseerror",
                )
                return redirect(url_for("expenses.add_expense"))
            target_emp_id = current_emp.id

        # Date parsing
        date_str = request.form.get("date")
        date_obj = (
            datetime.strptime(date_str, "%Y-%m-%d") if date_str else datetime.utcnow()
        )

        if not title or not amount:
            flash("Title and amount are required.", "expenseerror")
            return redirect(url_for("expenses.add_expense"))

        # ── Handle description vs travel data ────────────────────────────────────
        travel_data_raw = request.form.get("travel_data", "").strip()
        if category_val == "Travel" and travel_data_raw:
            # Validate it's proper JSON before storing
            try:
                parsed = json.loads(travel_data_raw)
                description = json.dumps(parsed)   # Store clean JSON in description
            except (json.JSONDecodeError, ValueError):
                description = travel_data_raw
        else:
            description = request.form.get("description", "")

        # ── Handle multiple file uploads ─────────────────────────────────────────
        receipt_filename = None
        if "receipts" in request.files:
            files = request.files.getlist("receipts")
            receipt_filename = save_uploaded_files(files)

        category_map = {e.value: e for e in ExpenseCategory}

        new_expense = Expense(
            title=title,
            amount=float(amount),
            date=date_obj,
            category=category_map.get(category_val, ExpenseCategory.OTHER),
            description=description,
            receipt_path=receipt_filename,
            organization_id=org_id,
            employee_id=target_emp_id,
        )

        new_expense.project_id = tenant_record_id(
            Project, project_id, org_id, is_deleted=False
        )

        try:
            db.session.add(new_expense)
            db.session.commit()
            flash("Expense submitted successfully!", "expensesuccess")
            return redirect(url_for("expenses.expenses_list"))
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Error: {str(e)}", exc_info=True)
            flash("An error occurred. Please try again.", "expenseerror")
            return redirect(url_for("expenses.add_expense"))

    categories = [e.value for e in ExpenseCategory]
    projects = Project.query.filter_by(organization_id=org_id, is_deleted=False).all()
    today_date = datetime.utcnow().strftime("%Y-%m-%d")
    employees = _active_org_employees(org_id) if is_privileged else []
    return render_template(
        "accounts/add_expense.html",
        categories=categories,
        projects=projects,
        today_date=today_date,
        can_add_for_others=is_privileged,
        employees=employees,
        current_emp=current_emp,
    )


@expenses_bp.route("/status/<int:expense_id>", methods=["POST"])
@login_required
def update_status(expense_id):
    # Only Admin/Manager/Accountant can update status
    if not is_admin_or_accountant(current_user, current_user.organization_id):
        flash("Unauthorized.", "profileerror")
        return redirect(url_for("expenses.expenses_list"))

    expense = Expense.query.get_or_404(expense_id)
    if expense.organization_id != current_user.organization_id:
        flash("Unauthorized.", "profileerror")
        return redirect(url_for("expenses.expenses_list"))

    new_status = request.form.get("status")
    status_map = {e.value: e for e in ExpenseStatus}

    if new_status in status_map:
        expense.status = status_map[new_status]
        try:
            db.session.commit()
            flash(f"Expense {expense.title} updated to {new_status}.", "expensesuccess")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Error: {str(e)}", exc_info=True)
            flash("An error occurred. Please try again.", "expenseerror")

    next_url = request.form.get("next") or request.referrer
    return redirect(safe_redirect_target(next_url, url_for("expenses.expenses_list")))


@expenses_bp.route("/view/<int:expense_id>")
@login_required
def view_expense(expense_id):
    org_id = current_user.organization_id
    expense = Expense.query.filter_by(
        id=expense_id, organization_id=org_id, is_deleted=False
    ).first_or_404()

    # Permission Check: Admin/Manager/Accountant can see any organizational expense,
    # Employee can only see their own.
    if not is_admin_or_accountant(current_user, org_id):
        if not current_user.employee or expense.employee_id != current_user.employee.id:
            flash("Unauthorized access.", "profileerror")
            return redirect(url_for("expenses.expenses_list"))

    # Safety Check: Must belong to the same organization
    if expense.organization_id != org_id:
        flash("Unauthorized access.", "profileerror")
        return redirect(url_for("expenses.expenses_list"))

    travel_itinerary = None
    if expense.category_display == "Travel" and expense.description:
        try:
            parsed = json.loads(expense.description)
            if isinstance(parsed, list):
                travel_itinerary = parsed
        except Exception:
            travel_itinerary = None

    receipt_files = [f.strip() for f in expense.receipt_path.split(",")] if expense.receipt_path else []

    return render_template(
        "accounts/view_expense.html",
        expense=expense,
        travel_itinerary=travel_itinerary,
        receipt_files=receipt_files,
        ExpenseStatus=ExpenseStatus,
        UserRole=UserRole,
    )


@expenses_bp.route("/receipt/<int:expense_id>/<path:filename>")
@login_required
def view_receipt(expense_id, filename):
    """Serve expense receipt privately with tenant, RBAC/owner, and allowlist enforcement."""
    from flask import make_response, send_from_directory

    expense = Expense.query.filter_by(
        id=expense_id,
        organization_id=current_user.organization_id,
        is_deleted=False,
    ).first_or_404()

    if not is_admin_or_accountant(current_user, current_user.organization_id):
        if not current_user.employee or expense.employee_id != current_user.employee.id:
            abort(403)

    raw_name = (filename or "").strip()
    clean_name = os.path.basename(raw_name)
    if (
        not clean_name
        or clean_name != raw_name
        or ".." in raw_name
        or "/" in raw_name
        or "\\" in raw_name
        or "\x00" in raw_name
    ):
        abort(404)

    allowed_files = {
        item.strip()
        for item in (expense.receipt_path or "").split(",")
        if item.strip()
    }
    if clean_name not in allowed_files:
        abort(404)

    roots = [
        current_app.config.get("UPLOAD_FOLDER"),
        current_app.config.get("PRIVATE_UPLOAD_FOLDER"),
        current_app.config.get("LEGACY_UPLOAD_FOLDER"),
        os.path.join(current_app.root_path, "static", "uploads"),
    ]
    checked = set()
    for root in roots:
        if not root:
            continue
        directory = os.path.realpath(os.path.join(root, "receipts"))
        if directory in checked:
            continue
        checked.add(directory)
        candidate = os.path.realpath(os.path.join(directory, clean_name))
        try:
            if os.path.commonpath([candidate, directory]) == directory and os.path.isfile(candidate):
                resp = make_response(send_from_directory(directory, clean_name, max_age=0))
                resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
                return resp
        except ValueError:
            continue

    abort(404)


@expenses_bp.route("/edit/<int:expense_id>", methods=["GET", "POST"])
@login_required
def edit_expense(expense_id):
    expense = Expense.query.filter_by(
        id=expense_id, organization_id=current_user.organization_id, is_deleted=False
    ).first_or_404()
    # Check permissions
    if not is_admin_or_accountant(current_user, current_user.organization_id):
        if not current_user.employee or expense.employee_id != current_user.employee.id:
            flash("Unauthorized.", "profileerror")
            return redirect(url_for("expenses.expenses_list"))

    if request.method == "POST":
        expense.title = request.form.get("title")
        expense.amount = float(request.form.get("amount"))

        category_val = request.form.get("category")
        category_map = {e.value: e for e in ExpenseCategory}
        expense.category = category_map.get(category_val, expense.category)

        # Date
        date_str = request.form.get("date")
        if date_str:
            try:
                expense.date = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                pass

        # ── Description vs travel data ───────────────────────────────────────────
        travel_data_raw = request.form.get("travel_data", "").strip()
        if category_val == "Travel" and travel_data_raw:
            try:
                parsed = json.loads(travel_data_raw)
                expense.description = json.dumps(parsed)
            except (json.JSONDecodeError, ValueError):
                expense.description = travel_data_raw
        else:
            expense.description = request.form.get("description", "")

        # ── Handle new uploaded files (append to existing) ───────────────────────
        if "receipts" in request.files:
            files = request.files.getlist("receipts")
            new_filenames = save_uploaded_files(files)
            if new_filenames:
                if expense.receipt_path:
                    expense.receipt_path = expense.receipt_path + "," + new_filenames
                else:
                    expense.receipt_path = new_filenames

        # Update project
        proj_id = request.form.get("project_id")
        expense.project_id = tenant_record_id(
            Project, proj_id, current_user.organization_id, is_deleted=False
        )

        try:
            db.session.commit()
            flash("Expense updated successfully!", "expensesuccess")
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Error: {str(e)}", exc_info=True)
            flash("An error occurred. Please try again.", "expenseerror")
        return redirect(url_for("expenses.expenses_list"))

    org_id = current_user.organization_id
    projects = Project.query.filter_by(organization_id=org_id, is_deleted=False).all()
    categories = [e.value for e in ExpenseCategory]
    return render_template(
        "accounts/edit_expense.html",
        expense=expense,
        projects=projects,
        categories=categories,
    )


@expenses_bp.route("/delete/<int:expense_id>", methods=["POST"])
@login_required
def delete_expense(expense_id):
    expense = Expense.query.filter_by(
        id=expense_id, organization_id=current_user.organization_id, is_deleted=False
    ).first_or_404()
    # Check permissions
    if not is_admin_or_accountant(current_user, current_user.organization_id):
        if not current_user.employee or expense.employee_id != current_user.employee.id:
            flash("Unauthorized.", "profileerror")
            return redirect(url_for("expenses.expenses_list"))

    try:
        expense.is_deleted = True
        db.session.commit()
        flash("Expense deleted successfully.", "expensesuccess")
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error: {str(e)}", exc_info=True)
        flash("An error occurred. Please try again.", "expenseerror")

    next_url = request.form.get("next") or request.referrer
    return redirect(safe_redirect_target(next_url, url_for("expenses.expenses_list")))
