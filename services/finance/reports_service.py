"""Shared GST (GSTR-1 + GSTR-3B) and Financial Summary reporting service."""

from __future__ import annotations

import csv
import datetime
import io

from model import (
    Expense,
    ExpenseStatus,
    Invoice,
    InvoiceStatus,
    Payment,
    PaymentStatus,
    Quotation,
    QuotationSettings,
    QuotationStatus,
    db,
)
from services.finance.invoices_service import invoice_paid_map
from services.gst_export_service import build_excel, build_gst_report, fy_range, monthly_range


def build_gstr3b_summary(crm_org_id: int, start: datetime.date, end: datetime.date) -> dict:
    """Compute GSTR-3B Table 3.1 outward supplies & Table 4 eligible expense tax estimate."""
    start_dt = datetime.datetime.combine(start, datetime.time.min)
    end_dt = datetime.datetime.combine(end, datetime.time.max)

    invoices = (
        Invoice.query.filter(
            Invoice.organization_id == int(crm_org_id),
            Invoice.is_deleted.isnot(True),
            Invoice.status != InvoiceStatus.CANCELLED,
            Invoice.issue_date >= start_dt,
            Invoice.issue_date <= end_dt,
        ).all()
    )

    outward_taxable = 0.0
    outward_igst = 0.0
    outward_cgst = 0.0
    outward_sgst = 0.0
    nil_exempt = 0.0

    for inv in invoices:
        taxable = float(inv.amount or 0.0)
        gst = float(inv.gst_amount or 0.0)
        if gst <= 0.0 and taxable > 0.0:
            nil_exempt += taxable
        else:
            outward_taxable += taxable
            outward_igst += float(inv.igst or 0.0)
            outward_cgst += float(inv.cgst or 0.0)
            outward_sgst += float(inv.sgst or 0.0)

    approved_expenses = (
        Expense.query.filter(
            Expense.organization_id == int(crm_org_id),
            Expense.is_deleted.isnot(True),
            Expense.status.in_((ExpenseStatus.APPROVED, ExpenseStatus.PAID)),
            Expense.date >= start_dt,
            Expense.date <= end_dt,
        ).all()
    )
    total_approved_expenses = sum(float(e.amount or 0.0) for e in approved_expenses)

    total_outward_tax = outward_igst + outward_cgst + outward_sgst
    return {
        "outward_taxable": round(outward_taxable, 2),
        "outward_igst": round(outward_igst, 2),
        "outward_cgst": round(outward_cgst, 2),
        "outward_sgst": round(outward_sgst, 2),
        "total_outward_tax": round(total_outward_tax, 2),
        "nil_exempt_taxable": round(nil_exempt, 2),
        "approved_expense_spend": round(total_approved_expenses, 2),
        "invoice_count": len(invoices),
        "expense_count": len(approved_expenses),
    }


def build_gst_full_report(crm_org_id: int, start: datetime.date, end: datetime.date, period_label: str) -> dict:
    """Return combined GSTR-1 + GSTR-3B + period summary."""
    report = build_gst_report(int(crm_org_id), start, end)
    report["period_label"] = period_label
    report["gstr3b"] = build_gstr3b_summary(int(crm_org_id), start, end)
    return report


def build_gst_excel_bytes(
    crm_org_id: int,
    start: datetime.date,
    end: datetime.date,
    period_label: str,
    settings: QuotationSettings,
) -> bytes:
    """Build multi-sheet GSTR-1 workbook via existing `gst_export_service`."""
    report = build_gst_report(int(crm_org_id), start, end)
    return build_excel(report, settings, period_label)


def build_gstr3b_csv(report: dict) -> bytes:
    """Export GSTR-3B summary table as CSV."""
    g3b = report.get("gstr3b") or {}
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Section", "Metric", "Amount (INR)"])
    writer.writerow(["Period", report.get("period_label", ""), ""])
    writer.writerow(["3.1(a)", "Outward Taxable Supplies (Taxable Value)", f"{g3b.get('outward_taxable', 0):.2f}"])
    writer.writerow(["3.1(a)", "Integrated Tax (IGST)", f"{g3b.get('outward_igst', 0):.2f}"])
    writer.writerow(["3.1(a)", "Central Tax (CGST)", f"{g3b.get('outward_cgst', 0):.2f}"])
    writer.writerow(["3.1(a)", "State/UT Tax (SGST)", f"{g3b.get('outward_sgst', 0):.2f}"])
    writer.writerow(["3.1(a)", "Total Outward Tax Liability", f"{g3b.get('total_outward_tax', 0):.2f}"])
    writer.writerow(["3.1(c)", "Nil Rated / Exempted Supplies", f"{g3b.get('nil_exempt_taxable', 0):.2f}"])
    writer.writerow(["Expenses", "Approved & Paid Business Expenses", f"{g3b.get('approved_expense_spend', 0):.2f}"])
    return buf.getvalue().encode("utf-8")


def build_financial_summary_report(
    crm_org_id: int,
    start: datetime.date,
    end: datetime.date,
    *,
    acc_org_id: int | None = None,
) -> dict:
    """Build consolidated Revenue, Collections, Receivables, Expenses, Quotations & Net Cashflow report."""
    start_dt = datetime.datetime.combine(start, datetime.time.min)
    end_dt = datetime.datetime.combine(end, datetime.time.max)

    invoices = (
        Invoice.query.filter(
            Invoice.organization_id == int(crm_org_id),
            Invoice.is_deleted.isnot(True),
            Invoice.issue_date >= start_dt,
            Invoice.issue_date <= end_dt,
        )
        .order_by(Invoice.issue_date.desc())
        .all()
    )
    valid_invoices = [i for i in invoices if i.status != InvoiceStatus.CANCELLED]
    paid_map = invoice_paid_map(int(crm_org_id), acc_org_id=acc_org_id)

    total_invoiced = sum(float(i.total_amount or 0) for i in valid_invoices)
    total_gst = sum(float(i.gst_amount or 0) for i in valid_invoices)
    total_receivable = 0.0
    for inv in valid_invoices:
        tot = float(inv.total_amount or 0)
        rcvd = paid_map.get(int(inv.id), 0.0)
        if inv.status == InvoiceStatus.PAID and rcvd == 0.0:
            rcvd = tot
        total_receivable += max(0.0, tot - rcvd)

    received_payments = (
        Payment.query.filter(
            Payment.organization_id == int(crm_org_id),
            Payment.is_deleted.isnot(True),
            Payment.status == PaymentStatus.RECEIVED,
            Payment.received_date >= start,
            Payment.received_date <= end,
        )
        .order_by(Payment.received_date.desc())
        .all()
    )
    pending_payments = (
        Payment.query.filter(
            Payment.organization_id == int(crm_org_id),
            Payment.is_deleted.isnot(True),
            Payment.status == PaymentStatus.PENDING,
        ).all()
    )

    total_collected = sum(float(p.amount or 0) for p in received_payments)
    total_pending_due = sum(float(p.amount or 0) for p in pending_payments)

    expenses = (
        Expense.query.filter(
            Expense.organization_id == int(crm_org_id),
            Expense.is_deleted.isnot(True),
            Expense.date >= start_dt,
            Expense.date <= end_dt,
        )
        .order_by(Expense.date.desc())
        .all()
    )
    total_expenses_all = sum(float(e.amount or 0) for e in expenses)
    total_expenses_approved_paid = sum(
        float(e.amount or 0)
        for e in expenses
        if e.status in (ExpenseStatus.APPROVED, ExpenseStatus.PAID)
    )

    expense_by_category: dict[str, float] = {}
    for exp in expenses:
        cat = exp.category.value if exp.category else "Other"
        expense_by_category[cat] = expense_by_category.get(cat, 0.0) + float(exp.amount or 0)

    quotations = (
        Quotation.query.filter(
            Quotation.organization_id == int(crm_org_id),
            Quotation.is_deleted.isnot(True),
            Quotation.issue_date >= start_dt,
            Quotation.issue_date <= end_dt,
        ).all()
    )
    quotations_total = sum(float(q.total_amount or 0) for q in quotations)
    quotations_accepted = sum(
        float(q.total_amount or 0) for q in quotations if q.status == QuotationStatus.ACCEPTED
    )

    return {
        "start": start,
        "end": end,
        "quotations_count": len(quotations),
        "quotations_total": round(quotations_total, 2),
        "quotations_accepted": round(quotations_accepted, 2),
        "invoices_count": len(valid_invoices),
        "cancelled_invoices_count": len(invoices) - len(valid_invoices),
        "total_invoiced": round(total_invoiced, 2),
        "total_gst": round(total_gst, 2),
        "total_collected": round(total_collected, 2),
        "total_receivable": round(total_receivable, 2),
        "total_pending_due": round(total_pending_due, 2),
        "total_expenses_all": round(total_expenses_all, 2),
        "total_expenses_approved_paid": round(total_expenses_approved_paid, 2),
        "net_operating_cashflow": round(total_collected - total_expenses_approved_paid, 2),
        "expense_by_category": sorted(
            expense_by_category.items(), key=lambda x: x[1], reverse=True
        ),
        "recent_invoices": valid_invoices[:10],
        "recent_payments": received_payments[:10],
        "recent_expenses": expenses[:10],
    }


def build_financial_summary_csv(summary: dict, period_label: str) -> bytes:
    """Export Financial Summary KPIs & category breakdown to CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["GlassEntials Financial Summary", period_label])
    writer.writerow([])
    writer.writerow(["Metric", "Value (INR)"])
    writer.writerow(["Quotations Count", summary["quotations_count"]])
    writer.writerow(["Quotations Pipeline Value", f"{summary['quotations_total']:.2f}"])
    writer.writerow(["Accepted Quotations Value", f"{summary['quotations_accepted']:.2f}"])
    writer.writerow(["Valid Invoices Count", summary["invoices_count"]])
    writer.writerow(["Total Invoiced Revenue (Incl. GST)", f"{summary['total_invoiced']:.2f}"])
    writer.writerow(["Total GST Output Tax", f"{summary['total_gst']:.2f}"])
    writer.writerow(["Payments Collected (Received)", f"{summary['total_collected']:.2f}"])
    writer.writerow(["Outstanding Invoice Receivables", f"{summary['total_receivable']:.2f}"])
    writer.writerow(["Scheduled Due Payments", f"{summary['total_pending_due']:.2f}"])
    writer.writerow(["Approved & Paid Expenses", f"{summary['total_expenses_approved_paid']:.2f}"])
    writer.writerow(["Net Operating Cashflow", f"{summary['net_operating_cashflow']:.2f}"])
    writer.writerow([])
    writer.writerow(["Expense Category", "Total (INR)"])
    for cat, val in summary["expense_by_category"]:
        writer.writerow([cat, f"{val:.2f}"])
    return buf.getvalue().encode("utf-8")


__all__ = [
    "monthly_range",
    "fy_range",
    "build_gstr3b_summary",
    "build_gst_full_report",
    "build_gst_excel_bytes",
    "build_gstr3b_csv",
    "build_financial_summary_report",
    "build_financial_summary_csv",
]
