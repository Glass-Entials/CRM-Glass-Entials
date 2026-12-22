"""Accounts Portal GST (GSTR-1, GSTR-3B, Tax Summaries) & Financial Reports routes."""

from __future__ import annotations

import datetime
import io

from flask import jsonify, render_template, request, send_file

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
from services.finance import get_or_create_finance_settings
from services.finance.reports_service import (
    build_financial_summary_csv,
    build_financial_summary_report,
    build_gst_excel_bytes,
    build_gst_full_report,
    build_gstr3b_csv,
    fy_range,
    monthly_range,
)


def _parse_period_params(src):
    report_type = (src.get("report_type") or "monthly").strip().lower()
    today = datetime.date.today()
    if report_type == "fy":
        fy_start = int(src.get("fy_year") or today.year)
        start, end = fy_range(fy_start)
        label = f"FY {fy_start}-{str(fy_start + 1)[2:]}"
    else:
        year = int(src.get("year") or today.year)
        month = int(src.get("month") or today.month)
        start, end = monthly_range(year, month)
        label = datetime.date(year, month, 1).strftime("%B %Y")
    return report_type, start, end, label


@acc_finance_bp.route("/gst-reports", methods=["GET"])
@acc_finance_bp.route("/gst-reports/", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def gst_reports():
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("GST Reports")

    today = datetime.date.today()
    report_type, start, end, label = _parse_period_params(request.args)
    report = build_gst_full_report(crm_org_id, start, end, label)

    years = list(range(today.year - 4, today.year + 2))
    months = [
        (i, datetime.date(2026, i, 1).strftime("%B"))
        for i in range(1, 13)
    ]
    fy_years = [(y, f"FY {y}-{str(y + 1)[2:]}") for y in years]

    return render_template(
        "finance/gst_report.html",
        org=acc_org,
        report=report,
        years=years,
        months=months,
        fy_years=fy_years,
        report_type=report_type,
        selected_year=int(request.args.get("year") or today.year),
        selected_month=int(request.args.get("month") or today.month),
        selected_fy=int(request.args.get("fy_year") or today.year),
    )


@acc_finance_bp.route("/gst-reports/tax-summary", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def tax_summary():
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Tax Summaries")

    today = datetime.date.today()
    report_type, start, end, label = _parse_period_params(request.args)
    report = build_gst_full_report(crm_org_id, start, end, label)
    years = list(range(today.year - 4, today.year + 2))
    months = [(i, datetime.date(2026, i, 1).strftime("%B")) for i in range(1, 13)]
    fy_years = [(y, f"FY {y}-{str(y + 1)[2:]}") for y in years]
    return render_template(
        "finance/tax_summary.html",
        org=acc_org,
        report=report,
        years=years,
        months=months,
        fy_years=fy_years,
        report_type=report_type,
        selected_year=int(request.args.get("year") or today.year),
        selected_month=int(request.args.get("month") or today.month),
        selected_fy=int(request.args.get("fy_year") or today.year),
    )


@acc_finance_bp.route("/gst-reports/generate", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def gst_generate_api():
    _acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM org link required"}), 400
    _rt, start, end, label = _parse_period_params(request.form)
    report = build_gst_full_report(crm_org_id, start, end, label)
    return jsonify({"success": True, "report": report})


@acc_finance_bp.route("/gst-reports/export", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def gst_export_excel():
    _acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("GST Reports")
    _rt, start, end, label = _parse_period_params(request.form)
    settings = get_or_create_finance_settings(crm_org_id)
    excel_bytes = build_gst_excel_bytes(crm_org_id, start, end, label, settings)
    filename = f"GSTR1_{label.replace(' ', '_')}.xlsx"
    return send_file(
        io.BytesIO(excel_bytes),
        as_attachment=True,
        download_name=filename,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@acc_finance_bp.route("/gst-reports/export-gstr3b", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def gst_export_3b_csv():
    _acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("GST Reports")
    _rt, start, end, label = _parse_period_params(request.form)
    report = build_gst_full_report(crm_org_id, start, end, label)
    csv_bytes = build_gstr3b_csv(report)
    filename = f"GSTR3B_{label.replace(' ', '_')}.csv"
    return send_file(
        io.BytesIO(csv_bytes),
        as_attachment=True,
        download_name=filename,
        mimetype="text/csv",
    )


@acc_finance_bp.route("/reports/financial", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def financial_reports():
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Financial Reports")

    today = datetime.date.today()
    report_type, start, end, label = _parse_period_params(request.args)
    summary = build_financial_summary_report(
        crm_org_id, start, end, acc_org_id=acc_org.id
    )
    years = list(range(today.year - 4, today.year + 2))
    months = [(i, datetime.date(2026, i, 1).strftime("%B")) for i in range(1, 13)]
    fy_years = [(y, f"FY {y}-{str(y + 1)[2:]}") for y in years]

    return render_template(
        "finance/financial_reports.html",
        org=acc_org,
        summary=summary,
        period_label=label,
        years=years,
        months=months,
        fy_years=fy_years,
        report_type=report_type,
        selected_year=int(request.args.get("year") or today.year),
        selected_month=int(request.args.get("month") or today.month),
        selected_fy=int(request.args.get("fy_year") or today.year),
    )


@acc_finance_bp.route("/reports/financial/export", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def export_financial_reports_csv():
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Financial Reports")
    _rt, start, end, label = _parse_period_params(request.args)
    summary = build_financial_summary_report(
        crm_org_id, start, end, acc_org_id=acc_org.id
    )
    csv_bytes = build_financial_summary_csv(summary, label)
    filename = f"Financial_Summary_{label.replace(' ', '_')}.csv"
    return send_file(
        io.BytesIO(csv_bytes),
        as_attachment=True,
        download_name=filename,
        mimetype="text/csv",
    )
