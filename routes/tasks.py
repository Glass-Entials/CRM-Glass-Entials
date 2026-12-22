import calendar
from datetime import datetime, date
from flask import Blueprint, abort, render_template, request, flash, redirect, url_for, current_app, jsonify
from flask_login import login_required, current_user
from model import (
    db, Task, Employee, Project, Lead, TaskStatus, DailyTask, UserRole,
    TaskActivity, TaskActivityType, CallResult, TaskFollowupRequest,
    TaskFollowupResponse, TaskFollowupPriority, TaskFollowupStatus,
    OrganizationMember, OrgMemberRole,
)
from utils.activity import log_activity, build_changes
from utils.notifications import create_notification
from utils.security import is_admin_or_accountant, tenant_record_id, role_value
from utils.timezone import utcnow, to_ist

tasks_bp = Blueprint("tasks", __name__)


@tasks_bp.route("/tasks")
@login_required
def tasks_list():
    from datetime import date
    org_id = current_user.organization_id
    
    query = Task.query.filter_by(organization_id=org_id).filter(Task.is_deleted.isnot(True))
    
    assigned_to = request.args.get("assigned_to")
    if assigned_to:
        query = query.filter_by(assigned_to=int(assigned_to))
        
    completed_today = request.args.get("completed_today")
    if completed_today:
        query = query.filter(Task.status == TaskStatus.COMPLETED, db.func.date(Task.updated_at) == date.today())
        
    overdue = request.args.get("overdue")
    if overdue:
        query = query.filter(Task.status.notin_([TaskStatus.COMPLETED, TaskStatus.CANCELLED]), db.func.date(Task.due_date) < date.today())
    
    all_tasks = query.order_by(Task.created_at.desc()).all()
    all_employees = Employee.query.filter_by(
        organization_id=org_id, is_deleted=False
    ).all()
    all_projects = Project.query.filter_by(
        organization_id=org_id, is_deleted=False
    ).all()
    return render_template(
        "tasks/tasks.html",
        tasks=all_tasks,
        employees=all_employees,
        projects=all_projects,
    )


@tasks_bp.route("/add-task", methods=["GET", "POST"])
@login_required
def add_task():
    org_id = current_user.organization_id
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        status_val = request.form.get("status", "Pending")

        due_date_str = request.form.get("due_date")
        due_date = datetime.strptime(due_date_str, "%Y-%m-%d") if due_date_str else None

        assigned_to_id = request.form.get("assigned_to")
        project_id = request.form.get("project_id")
        lead_id = request.form.get("lead_id")

        assigned_to_id = tenant_record_id(
            Employee, assigned_to_id, org_id, is_deleted=False
        )
        project_id = tenant_record_id(Project, project_id, org_id, is_deleted=False)
        lead_id = tenant_record_id(Lead, lead_id, org_id, is_deleted=False)

        if not title:
            flash("Task title is required.", "taskerror")
            return redirect(url_for("tasks.add_task"))

        status_map = {e.value: e for e in TaskStatus}

        new_task = Task(
            title=title,
            description=description,
            status=status_map.get(status_val, TaskStatus.PENDING),
            due_date=due_date,
            assigned_to=assigned_to_id,
            project_id=project_id,
            lead_id=lead_id,
            organization_id=org_id,
            created_by=current_user.id,
        )

        try:
            db.session.add(new_task)
            db.session.flush()

            # Notification for assignment
            if assigned_to_id:
                create_notification(
                    recipient_id=assigned_to_id,
                    title="New Task Assigned",
                    message=f"You have been assigned a new task: {new_task.title}",
                    link=url_for("tasks.view_task", task_id=new_task.id),
                    sender_id=(
                        current_user.employee.id if current_user.employee else None
                    ),
                    organization_id=org_id,
                )

            # Log activity. We use 'task' as entity_type, we can log it on project if it's related to a project too
            actor_id = current_user.employee.id if current_user.employee else None
            log_activity(
                "create", "task", new_task.title, org_id, actor_id, new_task.id
            )

            # Handle file uploads if present (supports multiple)
            if "file" in request.files:
                from utils.documents import handle_file_upload
                for file in request.files.getlist("file"):
                    if file and file.filename != "":
                        handle_file_upload(
                            file=file,
                            entity_type="task",
                            entity_id=new_task.id,
                            organization_id=org_id,
                            uploader_id=(
                                current_user.employee.id if current_user.employee else None
                            ),
                            description=f"Attached during task creation: {new_task.title}",
                        )

            db.session.commit()
            flash("Task created successfully!", "tasksuccess")
            return redirect(url_for("tasks.tasks_list"))
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Error: {str(e)}", exc_info=True)
            flash("An error occurred. Please try again.", "taskerror")
            return redirect(url_for("tasks.add_task"))

    employees = Employee.query.filter_by(organization_id=org_id, is_deleted=False).all()
    projects = Project.query.filter_by(organization_id=org_id, is_deleted=False).all()
    leads = Lead.query.filter_by(organization_id=org_id, is_deleted=False).all()

    # Pre-selects if coming from another module
    query_project_id = tenant_record_id(
        Project, request.args.get("project_id"), org_id, is_deleted=False
    )
    query_lead_id = tenant_record_id(
        Lead, request.args.get("lead_id"), org_id, is_deleted=False
    )

    return render_template(
        "tasks/addtask.html",
        employees=employees,
        projects=projects,
        leads=leads,
        pre_selected_project_id=query_project_id,
        pre_selected_lead_id=query_lead_id,
    )


@tasks_bp.route("/edit-task/<int:task_id>", methods=["GET", "POST"])
@login_required
def edit_task(task_id):
    org_id = current_user.organization_id
    task = Task.query.filter_by(id=task_id, organization_id=org_id).first_or_404()

    if request.method == "POST":
        # ── Snapshot old values BEFORE applying changes ────────────────
        old_title      = task.title
        old_status     = task.status
        old_due_date   = task.due_date
        old_assignee_id = task.assigned_to
        old_assignee_emp = Employee.query.get(old_assignee_id) if old_assignee_id else None
        old_assignee_name = old_assignee_emp.name if old_assignee_emp else "Unassigned"

        task.title = request.form.get("title", "").strip()
        task.description = request.form.get("description", "").strip()

        due_date_str = request.form.get("due_date")
        task.due_date = (
            datetime.strptime(due_date_str, "%Y-%m-%d") if due_date_str else None
        )

        # Parse assignment from form
        raw_assigned = request.form.get("assigned_to")
        new_assigned_id = tenant_record_id(
            Employee, raw_assigned, org_id, is_deleted=False
        )

        try:
            task.assigned_to = new_assigned_id

            project_id = request.form.get("project_id")
            task.project_id = tenant_record_id(
                Project, project_id, org_id, is_deleted=False
            )

            lead_id = request.form.get("lead_id")
            task.lead_id = tenant_record_id(Lead, lead_id, org_id, is_deleted=False)

            status_map = {e.value: e for e in TaskStatus}
            new_status_val = request.form.get("status")
            new_status = old_status
            if new_status_val:
                can_change_status = False
                if current_user.employee and current_user.employee.id in (task.created_by, task.assigned_to):
                    can_change_status = True
                if can_change_status:
                    new_status = status_map.get(new_status_val, task.status)
                    task.status = new_status

            # ── Resolve new assignee name ────────────────────────────────
            new_assignee_emp = Employee.query.get(new_assigned_id) if new_assigned_id else None
            new_assignee_name = new_assignee_emp.name if new_assignee_emp else "Unassigned"

            if task.assigned_to and task.assigned_to != old_assignee_id:
                create_notification(
                    recipient_id=task.assigned_to,
                    title="Task Assigned to You",
                    message=f"Task '{task.title}' has been assigned to you.",
                    link=url_for("tasks.view_task", task_id=task.id),
                    sender_id=(
                        current_user.employee.id if current_user.employee else None
                    ),
                    organization_id=org_id,
                )

            # ── Build structured diff ───────────────────────────────────
            old_due_str = old_due_date.strftime("%d %b %Y") if old_due_date else ""
            new_due_str = task.due_date.strftime("%d %b %Y") if task.due_date else ""

            actor_id = current_user.employee.id if current_user.employee else None
            changes = build_changes([
                ("Status",      old_status.value  if old_status  else "", new_status.value  if new_status  else ""),
                ("Assigned To", old_assignee_name,  new_assignee_name),
                ("Title",       old_title,           task.title),
                ("Due Date",    old_due_str,          new_due_str),
            ])
            log_activity("update", "task", task.title, org_id, actor_id, task.id, changes=changes)

            # Handle file uploads if present (supports multiple)
            if "file" in request.files:
                from utils.documents import handle_file_upload
                for file in request.files.getlist("file"):
                    if file and file.filename != "":
                        handle_file_upload(
                            file=file,
                            entity_type="task",
                            entity_id=task.id,
                            organization_id=org_id,
                            uploader_id=(
                                current_user.employee.id if current_user.employee else None
                            ),
                            description=f"Attached during task edit: {task.title}",
                        )

            db.session.commit()
            flash("Task updated successfully!", "tasksuccess")
            return redirect(url_for("tasks.tasks_list"))
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Error: {str(e)}", exc_info=True)
            flash("An error occurred. Please try again.", "taskerror")
            return redirect(url_for("tasks.edit_task", task_id=task_id))

    employees = Employee.query.filter_by(organization_id=org_id, is_deleted=False).all()
    projects = Project.query.filter_by(organization_id=org_id, is_deleted=False).all()
    leads = Lead.query.filter_by(organization_id=org_id, is_deleted=False).all()

    return render_template(
        "tasks/edittask.html",
        task=task,
        employees=employees,
        projects=projects,
        leads=leads,
    )


@tasks_bp.route("/delete-task/<int:task_id>", methods=["POST"])
@login_required
def delete_task(task_id):
    org_id = current_user.organization_id
    task = Task.query.filter_by(id=task_id, organization_id=org_id).first_or_404()
    try:
        actor_id = current_user.employee.id if current_user.employee else None
        log_activity("task_deleted", "task", task.title, org_id, actor_id, task.id)
        
        task.is_deleted = True
        task.deleted_at = datetime.utcnow()
        task.deleted_by = current_user.employee.id if current_user.employee else None
        
        db.session.commit()
        flash("Task deleted.", "tasksuccess")
    except Exception as e:
        db.session.rollback()
        flash("Failed to delete task.", "taskerror")
    return redirect(url_for("tasks.tasks_list"))


@tasks_bp.route("/update-task-status/<int:task_id>", methods=["POST"])
@login_required
def update_task_status(task_id):
    org_id = current_user.organization_id
    task = Task.query.filter_by(id=task_id, organization_id=org_id).first_or_404()

    # Authorization: only admin/manager, task creator, or assigned employee can update
    is_admin_or_manager = current_user.role in [UserRole.ADMIN, UserRole.MANAGER]
    emp_id = current_user.employee.id if current_user.employee else None
    is_assignee = emp_id is not None and task.assigned_to == emp_id
    is_creator = task.created_by == current_user.id

    if not (is_admin_or_manager or is_assignee or is_creator):
        return {"success": False, "message": "Unauthorized"}, 403

    status_val = request.form.get("status")
    if status_val:
        status_map = {e.value: e for e in TaskStatus}
        if status_val in status_map:
            old_status = task.status
            new_status = status_map[status_val]
            if old_status != new_status:
                task.status = new_status
                try:
                    changes = build_changes([
                        ("Status", old_status.value if old_status else "", new_status.value if new_status else ""),
                    ])
                    action = "completed" if new_status.value == "Completed" else "update"
                    log_activity(action, "task", task.title, org_id, emp_id, task.id, changes=changes)
                    db.session.commit()
                    return {"success": True, "message": "Status updated"}
                except Exception as e:
                    db.session.rollback()
                    return {"success": False, "message": str(e)}, 500
            return {"success": True, "message": "No change"}
    return {"success": False, "message": "Invalid status"}, 400


@tasks_bp.route("/view-task/<int:task_id>")
@login_required
def view_task(task_id):
    org_id = current_user.organization_id
    task = Task.query.filter_by(id=task_id, organization_id=org_id).first()
    if not task:
        flash("This task has been deleted or no longer exists.", "taskinfo")
        return redirect(url_for("tasks.tasks_list"))
    
    # Fetch activities newest-first, excluding soft-deleted, paginated
    page = request.args.get("act_page", 1, type=int)
    filter_type = request.args.get("filter", "all")
    search_q = request.args.get("q", "").strip()
    
    act_query = TaskActivity.query.filter_by(
        task_id=task_id,
        organization_id=org_id,
        is_deleted=False,
    )
    if filter_type != "all":
        type_map = {e.value.lower().replace(" ", "_"): e for e in TaskActivityType}
        matched = type_map.get(filter_type)
        if matched:
            act_query = act_query.filter(TaskActivity.activity_type == matched)
    if search_q:
        act_query = act_query.filter(TaskActivity.message.ilike(f"%{search_q}%"))
    
    activity_pagination = act_query.order_by(
        TaskActivity.created_at.desc()
    ).paginate(page=page, per_page=25, error_out=False)
    
    employees = Employee.query.filter_by(
        organization_id=org_id, is_deleted=False
    ).all()
    
    is_manager = current_user.role in [UserRole.ADMIN, UserRole.MANAGER]
    
    return render_template(
        "tasks/task_profile.html",
        task=task,
        activity_pagination=activity_pagination,
        activities=activity_pagination.items,
        employees=employees,
        TaskActivityType=TaskActivityType,
        CallResult=CallResult,
        is_manager=is_manager,
        filter_type=filter_type,
        search_q=search_q,
    )


_MONTH_NAMES = [
    (1, "January"), (2, "February"), (3, "March"), (4, "April"),
    (5, "May"), (6, "June"), (7, "July"), (8, "August"),
    (9, "September"), (10, "October"), (11, "November"), (12, "December"),
]


def _is_privileged_daily_task_user(user, org_id: int) -> bool:
    """Return True for Admin, Manager, Super Admin, Org Owner/Admin, or Accountant in org_id."""
    return is_admin_or_accountant(user, org_id)


def _get_current_org_employee(user, org_id: int):
    """Resolve the active Employee record for the authenticated user within org_id."""
    if not user or not getattr(user, "is_authenticated", False):
        return None
    return (
        Employee.query.filter_by(user_id=user.id, organization_id=org_id)
        .filter(Employee.is_deleted.isnot(True))
        .first()
    )


def _resolve_month_year(args, today_ist: date):
    """
    Resolve (year, month) from either ?month_num=&year= or ?month=YYYY-MM.
    Defaults cleanly to today_ist's (year, month).
    """
    year = today_ist.year
    month = today_ist.month

    month_num_raw = args.get("month_num")
    year_raw = args.get("year")
    month_str = (args.get("month") or "").strip()

    if month_num_raw or year_raw:
        try:
            if month_num_raw:
                m = int(month_num_raw)
                if 1 <= m <= 12:
                    month = m
            if year_raw:
                y = int(year_raw)
                if 2000 <= y <= 2100:
                    year = y
        except (TypeError, ValueError):
            pass
    elif month_str:
        try:
            parsed = datetime.strptime(month_str, "%Y-%m")
            if 2000 <= parsed.year <= 2100:
                year = parsed.year
                month = parsed.month
        except ValueError:
            pass

    return year, month


@tasks_bp.route("/daily-tasks")
@login_required
def daily_tasks_list():
    org_id = current_user.organization_id
    today_ist = to_ist(utcnow()).date()
    is_privileged = _is_privileged_daily_task_user(current_user, org_id)
    current_emp = _get_current_org_employee(current_user, org_id)

    # Determine view mode strictly on the backend:
    # - Employees are always locked to 'my_monthly' (ignore view_mode / employee_id params)
    # - Admin / Manager / Super Admin default to 'all_daily', or can switch to 'my_monthly'
    if not is_privileged:
        view_mode = "my_monthly"
    else:
        req_mode = (request.args.get("view_mode") or "").strip()
        view_mode = req_mode if req_mode in ("all_daily", "my_monthly") else "all_daily"

    sel_year, sel_month = _resolve_month_year(request.args, today_ist)
    last_day = calendar.monthrange(sel_year, sel_month)[1]
    month_start = date(sel_year, sel_month, 1)
    month_end = date(sel_year, sel_month, last_day)

    prev_year, prev_month = (sel_year - 1, 12) if sel_month == 1 else (sel_year, sel_month - 1)
    next_year, next_month = (sel_year + 1, 1) if sel_month == 12 else (sel_year, sel_month + 1)

    year_choices = sorted(
        set(range(today_ist.year - 3, today_ist.year + 2)) | {sel_year}
    )

    date_filter = request.args.get("date") or today_ist.strftime("%Y-%m-%d")
    emp_filter = request.args.get("employee_id") if (is_privileged and view_mode == "all_daily") else None
    from_date_str = (request.args.get("from_date") or "").strip()
    to_date_str = (request.args.get("to_date") or "").strip()

    effective_start = month_start
    effective_end = month_end
    all_daily_tasks = []

    base_query = DailyTask.query.filter_by(organization_id=org_id)

    if view_mode == "my_monthly":
        # Strictly scoped to logged-in user's own employee record
        if current_emp:
            query = base_query.filter(DailyTask.employee_id == current_emp.id)

            from_dt = None
            to_dt = None
            range_valid = True

            if from_date_str:
                try:
                    from_dt = datetime.strptime(from_date_str, "%Y-%m-%d").date()
                except ValueError:
                    flash("Invalid From Date format.", "taskerror")
                    from_date_str = ""
                    range_valid = False

            if to_date_str:
                try:
                    to_dt = datetime.strptime(to_date_str, "%Y-%m-%d").date()
                except ValueError:
                    flash("Invalid To Date format.", "taskerror")
                    to_date_str = ""
                    range_valid = False

            if range_valid and from_dt and to_dt and from_dt > to_dt:
                flash("From Date cannot be later than To Date.", "taskerror")
                range_valid = False

            if range_valid:
                if from_dt:
                    effective_start = max(month_start, from_dt)
                if to_dt:
                    effective_end = min(month_end, to_dt)

                if effective_start <= effective_end:
                    all_daily_tasks = (
                        query.filter(
                            DailyTask.date >= effective_start,
                            DailyTask.date <= effective_end,
                        )
                        .order_by(DailyTask.date.desc(), DailyTask.created_at.desc())
                        .all()
                    )
                else:
                    flash(
                        f"Selected date range falls outside {month_start.strftime('%B %Y')}.",
                        "taskerror",
                    )
    else:
        # Mode A (All Employees - Date Wise) — Admin / Manager / Super Admin only
        query = base_query
        if emp_filter:
            emp_id = tenant_record_id(Employee, emp_filter, org_id, is_deleted=False)
            if emp_id:
                query = query.filter_by(employee_id=emp_id)

        if date_filter:
            try:
                filter_date = datetime.strptime(date_filter, "%Y-%m-%d").date()
                query = query.filter_by(date=filter_date)
            except ValueError:
                flash("Invalid date filter provided.", "taskerror")

        all_daily_tasks = query.order_by(
            DailyTask.date.desc(), DailyTask.created_at.desc()
        ).all()

    employees = (
        Employee.query.filter_by(organization_id=org_id)
        .filter(Employee.is_deleted.isnot(True))
        .order_by(Employee.name.asc())
        .all()
        if is_privileged
        else []
    )

    total_hours = round(sum((t.hours_spent or 0.0) for t in all_daily_tasks), 2)

    return render_template(
        "tasks/daily_tasks.html",
        daily_tasks=all_daily_tasks,
        employees=employees,
        is_privileged=is_privileged,
        view_mode=view_mode,
        selected_date=date_filter,
        selected_emp=emp_filter,
        selected_month=sel_month,
        selected_year=sel_year,
        selected_month_str=f"{sel_year:04d}-{sel_month:02d}",
        selected_month_label=month_start.strftime("%B %Y"),
        month_start_str=month_start.strftime("%Y-%m-%d"),
        month_end_str=month_end.strftime("%Y-%m-%d"),
        effective_start_label=effective_start.strftime("%d %b %Y"),
        effective_end_label=effective_end.strftime("%d %b %Y"),
        from_date=from_date_str,
        to_date=to_date_str,
        prev_month=prev_month,
        prev_year=prev_year,
        next_month=next_month,
        next_year=next_year,
        month_choices=_MONTH_NAMES,
        year_choices=year_choices,
        total_hours=total_hours,
        total_logs=len(all_daily_tasks),
    )


@tasks_bp.route("/add-daily-task", methods=["GET", "POST"])
@login_required
def add_daily_task():
    org_id = current_user.organization_id
    is_privileged = _is_privileged_daily_task_user(current_user, org_id)
    employee = _get_current_org_employee(current_user, org_id)

    if not employee and not is_privileged:
        flash("Employee profile not found.", "taskerror")
        return redirect(url_for("tasks.daily_tasks_list"))

    today_ist = to_ist(utcnow()).date()

    if request.method == "POST":
        date_str = request.form.get("date")
        description = request.form.get("description", "").strip()
        hours = request.form.get("hours_spent")
        project_id = request.form.get("project_id")
        work_category = request.form.get("work_category", "General")

        for_someone_else = str(request.form.get("for_someone_else") or "").strip().lower() in (
            "1",
            "true",
            "on",
            "yes",
        )
        raw_emp_id = (request.form.get("employee_id") or "").strip()

        if for_someone_else or (
            raw_emp_id and (not employee or str(employee.id) != raw_emp_id)
        ):
            if not is_privileged:
                abort(403)
            if not raw_emp_id:
                flash("Please select an employee for this daily task.", "taskerror")
                return redirect(url_for("tasks.add_daily_task"))
            target_emp_id = tenant_record_id(
                Employee, raw_emp_id, org_id, allow_none=False, is_deleted=False
            )
        else:
            if not employee:
                flash(
                    "Please select an employee using 'Add on behalf of another employee'.",
                    "taskerror",
                )
                return redirect(url_for("tasks.add_daily_task"))
            target_emp_id = employee.id

        if not description:
            flash("Task description is required.", "taskerror")
            return redirect(url_for("tasks.add_daily_task"))

        try:
            task_date = (
                datetime.strptime(date_str, "%Y-%m-%d").date()
                if date_str
                else today_ist
            )
            new_daily_task = DailyTask(
                employee_id=target_emp_id,
                date=task_date,
                task_description=description,
                hours_spent=float(hours) if hours else None,
                work_category=work_category,
                project_id=tenant_record_id(
                    Project, project_id, org_id, is_deleted=False
                ),
                organization_id=org_id,
            )
            db.session.add(new_daily_task)
            db.session.flush()

            if "file" in request.files:
                file = request.files["file"]
                if file and file.filename != "":
                    from utils.documents import handle_file_upload

                    handle_file_upload(
                        file=file,
                        entity_type="daily_task",
                        entity_id=new_daily_task.id,
                        organization_id=org_id,
                        uploader_id=employee.id if employee else target_emp_id,
                        description=f"Attached to daily log: {task_date}",
                    )

            db.session.commit()
            flash("Daily task added successfully!", "tasksuccess")
            return redirect(url_for("tasks.daily_tasks_list"))
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Error: {str(e)}", exc_info=True)
            flash("An error occurred. Please try again.", "taskerror")
            return redirect(url_for("tasks.add_daily_task"))

    projects = Project.query.filter_by(organization_id=org_id, is_deleted=False).all()
    employees = (
        Employee.query.filter_by(organization_id=org_id)
        .filter(Employee.is_deleted.isnot(True))
        .order_by(Employee.name.asc())
        .all()
        if is_privileged
        else []
    )
    return render_template(
        "tasks/add_daily_task.html",
        today_date=today_ist.strftime("%Y-%m-%d"),
        projects=projects,
        can_add_for_others=is_privileged,
        employees=employees,
        current_emp=employee,
    )




# ===========================================================
#  DAILY TASK - EDIT / VIEW / DELETE
# ===========================================================

@tasks_bp.route("/daily-task/<int:task_id>/view")
@login_required
def view_daily_task(task_id):
    org_id = current_user.organization_id
    task = DailyTask.query.filter_by(id=task_id, organization_id=org_id).first_or_404()
    if not _is_privileged_daily_task_user(current_user, org_id):
        emp = _get_current_org_employee(current_user, org_id)
        if not emp or task.employee_id != emp.id:
            return jsonify({"error": "Access denied"}), 403
    docs = []
    for d in task.documents:
        docs.append({"id": d.id, "name": d.original_name, "url": url_for("documents.download_document", doc_id=d.id)})
    return jsonify({
        "id": task.id,
        "date": task.date.strftime("%d %b %Y"),
        "employee": task.employee.name,
        "work_category": task.work_category,
        "project": task.project.name if task.project else None,
        "task_description": task.task_description,
        "hours_spent": task.hours_spent,
        "created_at": task.created_at.strftime("%d %b %Y, %H:%M"),
        "documents": docs,
    })


@tasks_bp.route("/daily-task/<int:task_id>/edit", methods=["GET", "POST"])
@login_required
def edit_daily_task(task_id):
    org_id = current_user.organization_id
    task = DailyTask.query.filter_by(id=task_id, organization_id=org_id).first_or_404()
    if not _is_privileged_daily_task_user(current_user, org_id):
        emp = _get_current_org_employee(current_user, org_id)
        if not emp or task.employee_id != emp.id:
            flash("You can only edit your own work logs.", "taskerror")
            return redirect(url_for("tasks.daily_tasks_list"))
    if request.method == "POST":
        date_str = request.form.get("date")
        description = request.form.get("description", "").strip()
        hours = request.form.get("hours_spent")
        project_id = request.form.get("project_id")
        work_category = request.form.get("work_category", "General")
        if not description:
            flash("Task description is required.", "taskerror")
            return redirect(url_for("tasks.edit_daily_task", task_id=task_id))
        try:
            if date_str:
                task.date = datetime.strptime(date_str, "%Y-%m-%d").date()
            task.task_description = description
            task.hours_spent = float(hours) if hours else None
            task.work_category = work_category
            task.project_id = tenant_record_id(Project, project_id, org_id, is_deleted=False)
            if "file" in request.files:
                file = request.files["file"]
                if file and file.filename != "":
                    from utils.documents import handle_file_upload
                    handle_file_upload(file=file, entity_type="daily_task", entity_id=task.id,
                        organization_id=org_id,
                        uploader_id=(current_user.employee.id if current_user.employee else None),
                        description=f"Updated attachment: {task.date}")
            db.session.commit()
            flash("Work log updated successfully!", "tasksuccess")
            return redirect(url_for("tasks.daily_tasks_list"))
        except Exception as e:
            db.session.rollback()
            current_app.logger.error(f"Edit daily task error: {str(e)}", exc_info=True)
            flash("An error occurred. Please try again.", "taskerror")
            return redirect(url_for("tasks.edit_daily_task", task_id=task_id))
    projects = Project.query.filter_by(organization_id=org_id, is_deleted=False).all()
    return render_template("tasks/edit_daily_task.html", task=task, projects=projects)


@tasks_bp.route("/daily-task/<int:task_id>/delete", methods=["POST"])
@login_required
def delete_daily_task(task_id):
    org_id = current_user.organization_id
    task = DailyTask.query.filter_by(id=task_id, organization_id=org_id).first_or_404()
    is_priv = _is_privileged_daily_task_user(current_user, org_id)
    if not is_priv:
        emp = _get_current_org_employee(current_user, org_id)
        if not emp or task.employee_id != emp.id:
            flash("You can only delete your own work logs.", "taskerror")
            return redirect(url_for("tasks.daily_tasks_list"))
    try:
        db.session.delete(task)
        db.session.commit()
        flash("Work log deleted successfully.", "tasksuccess")
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Delete daily task error: {str(e)}", exc_info=True)
        flash("An error occurred while deleting. Please try again.", "taskerror")
    next_mode = (request.form.get("view_mode") or "").strip()
    if is_priv and next_mode in ("all_daily", "my_monthly"):
        return redirect(url_for("tasks.daily_tasks_list", view_mode=next_mode))
    return redirect(url_for("tasks.daily_tasks_list"))
# ═══════════════════════════════════════════════════════════
#  TASK ACTIVITY TIMELINE ROUTES
# ═══════════════════════════════════════════════════════════

import re as _re


def _parse_mentions(message, org_id):
    """Return list of Employee objects mentioned with @Name in message."""
    names = _re.findall(r"@([\w\s]+?)(?=\s|$|@|,|\.|!|\?)", message)
    mentioned = []
    for name in names:
        name = name.strip()
        if not name:
            continue
        emp = Employee.query.filter_by(
            name=name, organization_id=org_id, is_deleted=False
        ).first()
        if emp:
            mentioned.append(emp)
    return mentioned


@tasks_bp.route("/task/<int:task_id>/add-activity", methods=["POST"])
@login_required
def add_task_activity(task_id):
    org_id = current_user.organization_id
    task = Task.query.filter_by(id=task_id, organization_id=org_id).first_or_404()
    emp = current_user.employee
    if not emp:
        flash("Employee profile not found.", "taskerror")
        return redirect(url_for("tasks.view_task", task_id=task_id))

    activity_type_val = request.form.get("activity_type", "Comment")
    call_result_val = request.form.get("call_result", "").strip()
    message = request.form.get("message", "").strip()
    next_fu_str = request.form.get("next_follow_up_datetime", "").strip()

    if not message:
        flash("Activity message cannot be empty.", "taskerror")
        return redirect(url_for("tasks.view_task", task_id=task_id))

    type_map = {e.value: e for e in TaskActivityType}
    cr_map = {e.value: e for e in CallResult}

    activity_type = type_map.get(activity_type_val, TaskActivityType.COMMENT)
    call_result = cr_map.get(call_result_val) if call_result_val else None
    next_follow_up = None
    if next_fu_str:
        try:
            next_follow_up = datetime.strptime(next_fu_str, "%Y-%m-%dT%H:%M")
        except ValueError:
            pass

    try:
        activity = TaskActivity(
            task_id=task_id,
            organization_id=org_id,
            employee_id=emp.id,
            activity_type=activity_type,
            call_result=call_result,
            message=message,
            next_follow_up_datetime=next_follow_up,
        )
        db.session.add(activity)
        db.session.flush()  # get activity.id before commit

        # Handle file attachment
        if "attachment" in request.files:
            file = request.files["attachment"]
            if file and file.filename:
                from utils.documents import handle_file_upload
                handle_file_upload(
                    file=file,
                    entity_type="task_activity",
                    entity_id=activity.id,
                    organization_id=org_id,
                    uploader_id=emp.id,
                    description=f"Activity attachment – {activity_type.value}",
                )

        # Auto-create follow-up reminder notification
        if next_follow_up and task.assigned_to:
            create_notification(
                recipient_id=task.assigned_to,
                title="Follow-up Reminder",
                message=(
                    f"Reminder: Follow up on task '{task.title}' scheduled for "
                    f"{next_follow_up.strftime('%d %b %Y at %H:%M')}."
                ),
                link=url_for("tasks.view_task", task_id=task.id),
                sender_id=emp.id,
                organization_id=org_id,
            )

        # Mention notifications – @EmployeeName
        mentioned = _parse_mentions(message, org_id)
        for mentioned_emp in mentioned:
            if mentioned_emp.id != emp.id:
                create_notification(
                    recipient_id=mentioned_emp.id,
                    title="You were mentioned in a Task",
                    message=f"{emp.name} mentioned you in task '{task.title}'.",
                    link=url_for("tasks.view_task", task_id=task.id),
                    sender_id=emp.id,
                    organization_id=org_id,
                )

        # Notify task assignee about new activity (if not the one who added it)
        if task.assigned_to and task.assigned_to != emp.id:
            create_notification(
                recipient_id=task.assigned_to,
                title=f"New Activity on Task: {task.title}",
                message=(
                    f"{emp.name} logged a {activity_type.value} on task '{task.title}': "
                    f"{message[:100]}{'...' if len(message) > 100 else ''}"
                ),
                link=url_for("tasks.view_task", task_id=task.id),
                sender_id=emp.id,
                organization_id=org_id,
            )

        # Also notify the task creator (via their employee profile) if different from assignee and actor
        if task.creator and task.creator.employee:
            creator_emp_id = task.creator.employee.id
            already_notified = {task.assigned_to, emp.id}
            if creator_emp_id not in already_notified:
                create_notification(
                    recipient_id=creator_emp_id,
                    title=f"New Activity on Task: {task.title}",
                    message=(
                        f"{emp.name} logged a {activity_type.value} on task '{task.title}': "
                        f"{message[:100]}{'...' if len(message) > 100 else ''}"
                    ),
                    link=url_for("tasks.view_task", task_id=task.id),
                    sender_id=emp.id,
                    organization_id=org_id,
                )

        log_activity(
            "comment_added",
            "task",
            task.title,
            org_id,
            emp.id,
            task.id,
            comment_text=message,
        )
        db.session.commit()
        flash("Activity logged successfully.", "tasksuccess")
    except Exception as e:
        db.session.rollback()
        import traceback
        print(f"\n[ACTIVITY ERROR] {e}")
        traceback.print_exc()
        current_app.logger.error(f"Error adding task activity: {e}", exc_info=True)
        flash("Failed to log activity. Please try again.", "taskerror")

    return redirect(url_for("tasks.view_task", task_id=task_id))


@tasks_bp.route("/task/activity/<int:activity_id>/edit", methods=["POST"])
@login_required
def edit_task_activity(activity_id):
    org_id = current_user.organization_id
    activity = TaskActivity.query.filter_by(
        id=activity_id, organization_id=org_id, is_deleted=False
    ).first_or_404()

    emp = current_user.employee
    is_manager = current_user.role in [UserRole.ADMIN, UserRole.MANAGER]

    # Only author or manager can edit
    if not is_manager and (not emp or activity.employee_id != emp.id):
        flash("You are not allowed to edit this activity.", "taskerror")
        return redirect(url_for("tasks.view_task", task_id=activity.task_id))

    message = request.form.get("message", "").strip()
    if not message:
        flash("Activity message cannot be empty.", "taskerror")
        return redirect(url_for("tasks.view_task", task_id=activity.task_id))

    try:
        activity.message = message
        next_fu_str = request.form.get("next_follow_up_datetime", "").strip()
        activity.next_follow_up_datetime = (
            datetime.strptime(next_fu_str, "%Y-%m-%dT%H:%M") if next_fu_str else None
        )
        db.session.commit()
        flash("Activity updated.", "tasksuccess")
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error editing activity: {e}", exc_info=True)
        flash("Failed to update activity.", "taskerror")

    return redirect(url_for("tasks.view_task", task_id=activity.task_id))


@tasks_bp.route("/task/activity/<int:activity_id>/delete", methods=["POST"])
@login_required
def delete_task_activity(activity_id):
    org_id = current_user.organization_id
    activity = TaskActivity.query.filter_by(
        id=activity_id, organization_id=org_id, is_deleted=False
    ).first_or_404()

    emp = current_user.employee
    is_manager = current_user.role in [UserRole.ADMIN, UserRole.MANAGER]

    if not is_manager and (not emp or activity.employee_id != emp.id):
        flash("Not authorized to delete this activity.", "taskerror")
        return redirect(url_for("tasks.view_task", task_id=activity.task_id))

    task_id = activity.task_id
    try:
        activity.is_deleted = True  # Soft delete only
        db.session.commit()
        flash("Activity removed.", "tasksuccess")
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error deleting activity: {e}", exc_info=True)
        flash("Failed to remove activity.", "taskerror")

    return redirect(url_for("tasks.view_task", task_id=task_id))


# ─────────────────────────────────────────────────────────────────────────────
# REQUEST FOLLOW-UP
# ─────────────────────────────────────────────────────────────────────────────

@tasks_bp.route("/task/<int:task_id>/request-followup", methods=["POST"])
@login_required
def request_followup(task_id):
    org_id = current_user.organization_id
    task = Task.query.filter_by(id=task_id, organization_id=org_id).first_or_404()

    if not task.assigned_to:
        return jsonify({"success": False, "error": "Task has no assigned employee."}), 400

    requester_emp = current_user.employee
    if not requester_emp:
        return jsonify({"success": False, "error": "You must be an employee to request a follow-up."}), 403

    message = request.form.get("message", "").strip()
    priority_val = request.form.get("priority", "Normal")

    if not message:
        return jsonify({"success": False, "error": "Message is required."}), 400

    try:
        priority = TaskFollowupPriority(priority_val)
    except ValueError:
        priority = TaskFollowupPriority.NORMAL

    try:
        followup = TaskFollowupRequest(
            task_id=task.id,
            requested_by=requester_emp.id,
            requested_to=task.assigned_to,
            message=message,
            priority=priority,
            status=TaskFollowupStatus.PENDING,
        )
        db.session.add(followup)
        db.session.flush()

        # Notify the assigned employee
        create_notification(
            recipient_id=task.assigned_to,
            title="📢 Follow-up Requested",
            message=f"{requester_emp.name} requested a progress update for Task #{task.id}: {task.title}",
            link=url_for("tasks.view_task", task_id=task.id),
            sender_id=requester_emp.id,
            organization_id=org_id,
        )

        db.session.commit()
        return jsonify({"success": True, "message": "Follow-up request sent."})
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error requesting follow-up: {e}", exc_info=True)
        return jsonify({"success": False, "error": str(e)}), 500


# ─────────────────────────────────────────────────────────────────────────────
# SUBMIT FOLLOW-UP RESPONSE
# ─────────────────────────────────────────────────────────────────────────────

@tasks_bp.route("/task/followup/<int:request_id>/respond", methods=["POST"])
@login_required
def respond_followup(request_id):
    import os, uuid
    from werkzeug.utils import secure_filename

    org_id = current_user.organization_id
    followup_request = TaskFollowupRequest.query.join(Task).filter(
        TaskFollowupRequest.id == request_id,
        Task.organization_id == org_id
    ).first_or_404()

    emp = current_user.employee
    if not emp:
        return jsonify({"success": False, "error": "You must have an employee profile to respond."}), 403
        
    is_admin_or_mgr = current_user.role.value in ['admin', 'manager']
    if not (is_admin_or_mgr or emp.id == followup_request.requested_to or emp.id == followup_request.requested_by):
        return jsonify({"success": False, "error": f"Not authorized to respond. role={current_user.role.value}"}), 403

    remark = request.form.get("remark", "").strip()
    progress = request.form.get("progress_percentage", 0)
    current_status_val = request.form.get("current_status", "").strip()

    if not remark:
        return jsonify({"success": False, "error": "Remark is required."}), 400

    attachment_path = None
    file = request.files.get("attachment")
    if file and file.filename:
        ext = file.filename.rsplit(".", 1)[-1].lower()
        allowed = {"png", "jpg", "jpeg", "pdf", "doc", "docx", "xls", "xlsx"}
        if ext in allowed:
            unique_name = f"{uuid.uuid4().hex}.{ext}"
            upload_dir = os.path.join(current_app.root_path, "static", "uploads", "followups")
            os.makedirs(upload_dir, exist_ok=True)
            file.save(os.path.join(upload_dir, unique_name))
            attachment_path = unique_name

    try:
        current_status = TaskStatus(current_status_val) if current_status_val else None
    except ValueError:
        current_status = None

    try:
        response = TaskFollowupResponse(
            request_id=followup_request.id,
            progress_percentage=int(progress),
            current_status=current_status,
            remark=remark,
            attachment_path=attachment_path,
            responded_by=emp.id,
        )
        followup_request.status = TaskFollowupStatus.RESPONDED
        db.session.add(response)
        db.session.flush()

        # Notify the requester (manager)
        task = followup_request.task
        create_notification(
            recipient_id=followup_request.requested_by,
            title="✅ Follow-up Responded",
            message=f"{emp.name} submitted a follow-up update for Task #{task.id}: {task.title}",
            link=url_for("tasks.view_task", task_id=task.id),
            sender_id=emp.id,
            organization_id=org_id,
        )

        db.session.commit()
        return jsonify({"success": True, "message": "Follow-up response submitted."})
    except Exception as e:
        db.session.rollback()
        current_app.logger.error(f"Error responding follow-up: {e}", exc_info=True)
        return jsonify({"success": False, "error": str(e)}), 500
