"""Shared Expenses domain service: filters, private receipt storage, approvals & CSV exports."""

from __future__ import annotations

import csv
import datetime
import io
import os
import re
import uuid
from typing import Optional

from flask import current_app
from werkzeug.utils import secure_filename

from model import (
    Employee,
    Expense,
    ExpenseCategory,
    ExpenseStatus,
    db,
)
from services.finance import private_receipts_dir, repo_root_path

ALLOWED_RECEIPT_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "pdf", "webp"}


def save_expense_receipts(files) -> Optional[str]:
    """Save uploaded receipt files into private storage and return comma-joined filenames."""
    saved_files: list[str] = []
    target_dir = private_receipts_dir()
    for file in files or []:
        if not file or not getattr(file, "filename", ""):
            continue
        if "." not in file.filename:
            continue
        ext = file.filename.rsplit(".", 1)[1].lower()
        if ext not in ALLOWED_RECEIPT_EXTENSIONS:
            continue
        safe_base = secure_filename(file.filename.rsplit(".", 1)[0])[:40] or "receipt"
        unique_name = f"{uuid.uuid4().hex}_{safe_base}.{ext}"
        file.save(os.path.join(target_dir, unique_name))
        saved_files.append(unique_name)
    return ",".join(saved_files) if saved_files else None


def resolve_private_receipt_path(expense: Expense, raw_filename: str) -> Optional[str]:
    """Strict path traversal & `expense.receipt_path` membership check returning verified path or None."""
    cleaned = str(raw_filename or "").strip()
    if (
        not cleaned
        or ".." in cleaned
        or "/" in cleaned
        or "\\" in cleaned
        or "\x00" in cleaned
    ):
        return None

    stored_files = [
        f.strip() for f in (expense.receipt_path or "").split(",") if f.strip()
    ]
    if cleaned not in stored_files:
        return None

    candidate_dirs = [private_receipts_dir()]
    legacy_dir = os.path.join(repo_root_path(), "static", "uploads", "receipts")
    if legacy_dir not in candidate_dirs:
        candidate_dirs.append(legacy_dir)

    for base_dir in candidate_dirs:
        real_base = os.path.realpath(base_dir)
        real_target = os.path.realpath(os.path.join(real_base, cleaned))
        if real_target.startswith(real_base + os.sep) and os.path.isfile(real_target):
            return real_target
    return None


def list_expenses_context(
    crm_org_id: int,
    *,
    is_privileged: bool,
    own_employee_id: Optional[int],
    selected_status: str = "",
    selected_category: str = "",
    selected_member: str = "",
    selected_month: str = "",
    search_query: str = "",
) -> dict:
    """Query tenant-scoped expenses and build filter dropdown metadata."""
    base_q = Expense.query.filter_by(organization_id=int(crm_org_id), is_deleted=False)
    if not is_privileged:
        if own_employee_id:
            base_q = base_q.filter_by(employee_id=int(own_employee_id))
        else:
            base_q = base_q.filter(Expense.id == -1)

    all_visible = base_q.order_by(Expense.date.desc(), Expense.id.desc()).all()

    emp_counts: dict[int, int] = {}
    emp_fallback: dict[int, tuple[str, str]] = {}
    month_counts: dict[str, int] = {}
    for exp in all_visible:
        if exp.employee_id:
            emp_counts[exp.employee_id] = emp_counts.get(exp.employee_id, 0) + 1
            if exp.employee and exp.employee_id not in emp_fallback:
                emp_fallback[exp.employee_id] = (
                    exp.employee.name,
                    exp.employee.position or "",
                )
        if exp.date:
            mk = exp.date.strftime("%Y-%m")
            month_counts[mk] = month_counts.get(mk, 0) + 1

    team_members = []
    if is_privileged:
        org_employees = (
            Employee.query.filter_by(organization_id=int(crm_org_id), is_deleted=False)
            .order_by(Employee.name.asc())
            .all()
        )
        seen_ids = set()
        for emp in org_employees:
            seen_ids.add(emp.id)
            team_members.append(
                {
                    "id": str(emp.id),
                    "name": emp.name,
                    "position": emp.position or "",
                    "count": emp_counts.get(emp.id, 0),
                }
            )
        for eid, (ename, epos) in emp_fallback.items():
            if eid not in seen_ids:
                team_members.append(
                    {
                        "id": str(eid),
                        "name": ename,
                        "position": epos,
                        "count": emp_counts.get(eid, 0),
                    }
                )
        team_members.sort(key=lambda m: m["name"].lower())
    elif own_employee_id:
        own_emp = db.session.get(Employee, int(own_employee_id))
        if own_emp:
            team_members.append(
                {
                    "id": str(own_emp.id),
                    "name": own_emp.name,
                    "position": own_emp.position or "",
                    "count": len(all_visible),
                }
            )

    now_dt = datetime.datetime.utcnow()
    current_month_key = now_dt.strftime("%Y-%m")
    all_month_keys = set(month_counts.keys()) | {current_month_key}
    month_options = []
    for mk in sorted(all_month_keys, reverse=True):
        try:
            label = datetime.datetime.strptime(mk + "-01", "%Y-%m-%d").strftime("%B %Y")
        except ValueError:
            label = mk
        month_options.append({"value": mk, "label": label, "count": month_counts.get(mk, 0)})

    # Apply filters in Python consistently so totals match displayed rows
    filtered = []
    q_lower = search_query.strip().lower()
    valid_month = selected_month if re.fullmatch(r"\d{4}-\d{2}", selected_month or "") else ""
    valid_member = selected_member if (is_privileged and (selected_member or "").isdigit()) else ""

    for exp in all_visible:
        if selected_status and (exp.status.value if exp.status else "") != selected_status:
            continue
        if selected_category and (exp.category.value if exp.category else "") != selected_category:
            continue
        if valid_member and str(exp.employee_id) != valid_member:
            continue
        if valid_month and (not exp.date or exp.date.strftime("%Y-%m") != valid_month):
            continue
        if q_lower:
            hay = " ".join(
                [
                    exp.title or "",
                    exp.description or "",
                    exp.employee.name if exp.employee else "",
                    exp.project.name if exp.project else "",
                ]
            ).lower()
            if q_lower not in hay:
                continue
        filtered.append(exp)

    total_amount = sum(float(e.amount or 0) for e in filtered)
    pending_amount = sum(float(e.amount or 0) for e in filtered if e.status == ExpenseStatus.PENDING)
    approved_amount = sum(float(e.amount or 0) for e in filtered if e.status == ExpenseStatus.APPROVED)
    paid_amount = sum(float(e.amount or 0) for e in filtered if e.status == ExpenseStatus.PAID)

    return {
        "expenses": filtered,
        "all_count": len(all_visible),
        "categories": [e.value for e in ExpenseCategory],
        "statuses": [e.value for e in ExpenseStatus],
        "team_members": team_members,
        "month_options": month_options,
        "current_month_key": current_month_key,
        "summary": {
            "total_amount": total_amount,
            "pending_amount": pending_amount,
            "approved_amount": approved_amount,
            "paid_amount": paid_amount,
            "count": len(filtered),
        },
    }


def build_expenses_csv(expenses: list[Expense]) -> bytes:
    """Export filtered Expense rows as RFC-4180 UTF-8 CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["ID", "Date", "Title", "Employee", "Category", "Project", "Amount", "Status"]
    )
    for exp in expenses:
        writer.writerow(
            [
                exp.id,
                exp.date.strftime("%Y-%m-%d") if exp.date else "",
                exp.title or "",
                exp.employee.name if exp.employee else "",
                exp.category.value if exp.category else "Other",
                exp.project.name if exp.project else "",
                f"{float(exp.amount or 0):.2f}",
                exp.status.value if exp.status else "Pending",
            ]
        )
    return buf.getvalue().encode("utf-8")
