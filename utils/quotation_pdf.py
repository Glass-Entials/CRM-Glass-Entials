"""
PDF Generator for Quotations using xhtml2pdf (pisa).
Falls back gracefully if library not installed.
"""

import io
from flask import render_template_string
from jinja2 import Environment, FileSystemLoader, select_autoescape
import os


def render_quotation_pdf(quotation, settings, term_sections, signature):
    """
    Render quotation as a PDF bytes object.
    Uses xhtml2pdf which is pure-Python and works on Windows without GTK.
    """
    try:
        from xhtml2pdf import pisa
    except ImportError:
        raise RuntimeError("xhtml2pdf is not installed. Run: pip install xhtml2pdf")

    # Render the HTML template to string
    template_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)),
        "templates",
        "accounts",
        "quotation_pdf.html",
    )

    env = Environment(
        loader=FileSystemLoader(
            os.path.join(os.path.dirname(os.path.dirname(__file__)), "templates")
        ),
        autoescape=select_autoescape(["html", "xml"]),
    )
    from services.finance.quotations_service import (
        get_currency_meta,
        parse_quotation_tax_config,
    )

    def _pdf_qmoney(value, currency: str = "INR") -> str:
        meta = get_currency_meta(currency)
        try:
            num = float(str(value or 0).replace(",", "").strip() or 0.0)
        except (TypeError, ValueError):
            num = 0.0
        neg = num < 0
        sym = meta["symbol"]
        sep = " " if (len(sym) > 1 and sym.replace(".", "").isalpha()) else ""
        return f"{'-' if neg else ''}{sym}{sep}{abs(num):,.2f}"

    env.filters["qmoney"] = _pdf_qmoney
    tax_cfg = parse_quotation_tax_config(
        quotation, getattr(settings, "company_state", "") or "", settings=settings
    )
    template = env.get_template("accounts/quotation_pdf.html")
    html_str = template.render(
        quotation=quotation,
        settings=settings,
        term_sections=term_sections,
        signature=signature,
        tax_cfg=tax_cfg,
    )

    # Convert to PDF
    pdf_buffer = io.BytesIO()
    base_url = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static")

    result = pisa.CreatePDF(
        html_str,
        dest=pdf_buffer,
        encoding="utf-8",
        path=base_url,
    )

    if result.err:
        raise RuntimeError(f"PDF generation failed with {result.err} errors")

    pdf_buffer.seek(0)
    return pdf_buffer.read()
