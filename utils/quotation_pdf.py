"""Executive PDF generator for GlassEntials Quotations.

Primary renderer when xhtml2pdf is available (`render_quotation_pdf`), paired
with a full-featured Navy & Gold ReportLab Platypus renderer
(`render_quotation_pdf_reportlab`) that works natively on Windows and Linux
without external C/GTK/xhtml2pdf dependencies.
"""

from __future__ import annotations

import base64
import datetime as _dt
from html.parser import HTMLParser
import io
import os
import re
from typing import Any, Optional
from xml.sax.saxutils import escape as _xml_escape

from jinja2 import Environment, FileSystemLoader, select_autoescape


_HEX_NAVY = "#0F172A"
_HEX_NAVY_SOFT = "#1E293B"
_HEX_GOLD = "#C59B4F"
_HEX_GOLD_SOFT = "#FBF7EE"
_HEX_SLATE = "#475569"
_HEX_MUTED = "#64748B"
_HEX_BORDER = "#CBD5E1"
_HEX_SURFACE = "#F8FAFC"
_HEX_SURFACE_ALT = "#F1F5F9"

_FONT_CACHE: Optional[tuple[str, str, str, bool]] = None


def _repo_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def _safe_upload_path(folder: str, filename: str) -> Optional[str]:
    """Resolve an uploaded asset inside static/uploads/<folder> with traversal guards."""
    clean = str(filename or "").strip()
    if not clean or ".." in clean or clean.startswith(("/", "\\")):
        return None
    from services.finance import static_uploads_dir

    base_dir = os.path.realpath(static_uploads_dir(folder))
    candidate = os.path.realpath(os.path.join(base_dir, clean.replace("/", os.sep).lstrip(os.sep)))
    if not (candidate == base_dir or candidate.startswith(base_dir + os.sep)):
        return None
    return candidate if os.path.isfile(candidate) else None


def _default_banner_path() -> Optional[str]:
    candidate = os.path.join(_repo_root(), "static", "img", "invoice-quotation-header.png")
    return candidate if os.path.isfile(candidate) else None


def _fmt_std_date(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (_dt.date, _dt.datetime)):
        return value.strftime("%d %b %Y")
    return str(value)


def _register_pdf_fonts() -> tuple[str, str, str, bool]:
    """Register Unicode Sans TTF fonts (supports ₹ U+20B9) once, falling back to Helvetica."""
    global _FONT_CACHE
    if _FONT_CACHE is not None:
        return _FONT_CACHE

    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    candidates = [
        (
            "GE_Sans",
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/segoeuii.ttf",
        ),
        (
            "GE_Sans",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/ariali.ttf",
        ),
        (
            "GE_Sans",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
        ),
    ]
    for family, reg_path, bold_path, italic_path in candidates:
        if os.path.isfile(reg_path) and os.path.isfile(bold_path):
            try:
                pdfmetrics.registerFont(TTFont(family, reg_path))
                pdfmetrics.registerFont(TTFont(f"{family}-Bold", bold_path))
                eff_italic = f"{family}-Italic"
                if os.path.isfile(italic_path):
                    pdfmetrics.registerFont(TTFont(eff_italic, italic_path))
                else:
                    eff_italic = family
                pdfmetrics.registerFontFamily(
                    family,
                    normal=family,
                    bold=f"{family}-Bold",
                    italic=eff_italic,
                    boldItalic=f"{family}-Bold",
                )
                _FONT_CACHE = (family, f"{family}-Bold", eff_italic, True)
                return _FONT_CACHE
            except Exception:
                continue

    _FONT_CACHE = ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", False)
    return _FONT_CACHE


def _fmt_money_pdf(
    value: Any,
    *,
    currency: str,
    tax_cfg: dict,
    with_symbol: bool,
    supports_unicode: bool,
) -> str:
    from services.finance.quotations_service import format_formatted_money

    rendered = format_formatted_money(
        value,
        currency=currency,
        tax_cfg=tax_cfg,
        with_symbol=with_symbol,
    )
    if not supports_unicode and "₹" in rendered:
        rendered = rendered.replace("₹", "Rs. ")
    return rendered


def _load_rl_image(
    source: str | bytes | None,
    *,
    max_width: float,
    max_height: float,
    h_align: str = "LEFT",
):
    """Build a proportionally scaled ReportLab Image from file path, bytes, or data URI."""
    if not source:
        return None
    from reportlab.lib.utils import ImageReader
    from reportlab.platypus import Image as RLImage

    stream_or_path: Any = None
    if isinstance(source, (bytes, bytearray)):
        if not source:
            return None
        stream_or_path = io.BytesIO(bytes(source))
    elif isinstance(source, str):
        s = source.strip()
        if s.startswith("data:image/"):
            m = re.match(r"^data:image/[a-zA-Z0-9.+-]+;base64,(.+)$", s, re.DOTALL)
            if not m:
                return None
            try:
                raw_bytes = base64.b64decode(m.group(1), validate=True)
            except Exception:
                return None
            stream_or_path = io.BytesIO(raw_bytes)
        elif os.path.isfile(s):
            stream_or_path = s
        else:
            return None
    else:
        return None

    try:
        reader = ImageReader(stream_or_path)
        iw, ih = reader.getSize()
        if not iw or not ih:
            return None
        scale = min(max_width / float(iw), max_height / float(ih))
        draw_w = float(iw) * scale
        draw_h = float(ih) * scale
        if isinstance(stream_or_path, io.BytesIO):
            stream_or_path.seek(0)
        img = RLImage(stream_or_path, width=draw_w, height=draw_h, hAlign=h_align, mask="auto")
        return img
    except Exception:
        return None


def _prepare_fullbleed_banner_bytes(
    source: str | bytes | None,
    *,
    target_width: float,
    max_height: float,
) -> tuple[bytes, float] | None:
    """Prepare crisp edge-to-edge full-bleed banner PNG bytes + exact drawn height."""
    if not source:
        return None
    try:
        from PIL import Image as PILImage

        if isinstance(source, (bytes, bytearray)):
            im = PILImage.open(io.BytesIO(bytes(source)))
        elif isinstance(source, str) and os.path.isfile(source):
            im = PILImage.open(source)
        else:
            return None

        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA")
        iw, ih = im.size
        if not iw or not ih:
            return None

        canvas_w = 1600
        natural_h = target_width * (float(ih) / float(iw))
        eff_h = min(max_height, natural_h) if natural_h > max_height else natural_h
        canvas_h = max(120, int(round(canvas_w * (eff_h / float(target_width)))))
        scaled_w = max(1, int(round(iw * (canvas_h / float(ih)))))

        if scaled_w >= canvas_w:
            crop_w = int(round(ih * (canvas_w / float(canvas_h))))
            if 0 < crop_w < iw:
                left = (iw - crop_w) // 2
                im = im.crop((left, 0, left + crop_w, ih))
            canvas_img = im.resize((canvas_w, canvas_h), PILImage.Resampling.LANCZOS)
        else:
            resized = im.resize((scaled_w, canvas_h), PILImage.Resampling.LANCZOS)
            pad_total = canvas_w - scaled_w
            pad_left = int(round(pad_total * 0.35))
            pad_right = pad_total - pad_left
            canvas_img = PILImage.new(resized.mode, (canvas_w, canvas_h))

            if pad_left > 0:
                left_sample_w = max(8, min(32, scaled_w // 20))
                left_tile = resized.crop((0, 0, left_sample_w, canvas_h)).resize(
                    (pad_left, canvas_h), PILImage.Resampling.BICUBIC
                )
                canvas_img.paste(left_tile, (0, 0))
            canvas_img.paste(resized, (pad_left, 0))
            if pad_right > 0:
                # Mirror outer architectural bevel seamlessly without repeating logo/text
                mir_w = max(16, min(pad_right, int(scaled_w * 0.14)))
                mir_tile = resized.crop((scaled_w - mir_w, 0, scaled_w, canvas_h)).transpose(
                    PILImage.Transpose.FLIP_LEFT_RIGHT
                )
                x_cur = pad_left + scaled_w
                flip_toggle = False
                while x_cur < pad_left + scaled_w + pad_right:
                    chunk = mir_tile.transpose(PILImage.Transpose.FLIP_LEFT_RIGHT) if flip_toggle else mir_tile
                    rem = (pad_left + scaled_w + pad_right) - x_cur
                    if rem < chunk.width:
                        chunk = chunk.crop((0, 0, rem, canvas_h))
                    canvas_img.paste(chunk, (x_cur, 0))
                    x_cur += chunk.width
                    flip_toggle = not flip_toggle

        out_buf = io.BytesIO()
        canvas_img.save(out_buf, format="PNG")
        return out_buf.getvalue(), eff_h
    except Exception:
        return None


def _load_fullwidth_banner_rl_image(
    source: str | bytes | None,
    *,
    target_width: float,
    max_height: float,
):
    """Backward-compatible Flowable helper returning an edge-to-edge ReportLab Image."""
    res = _prepare_fullbleed_banner_bytes(
        source, target_width=target_width, max_height=max_height
    )
    if res is None:
        return _load_rl_image(source, max_width=target_width, max_height=max_height, h_align="CENTER")
    from reportlab.platypus import Image as RLImage

    png_bytes, eff_h = res
    return RLImage(io.BytesIO(png_bytes), width=target_width, height=eff_h, hAlign="CENTER")


class _NotesToRLParser(HTMLParser):
    """Convert sanitized rich-note HTML into structured ReportLab paragraphs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[tuple[str, str]] = []
        self._buf: list[str] = []
        self._list_stack: list[tuple[str, int]] = []
        self._in_blockquote = False

    def _flush(self, kind: str = "p") -> None:
        txt = "".join(self._buf).strip()
        self._buf.clear()
        if txt:
            self.blocks.append((kind, txt))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        if t in ("b", "strong"):
            self._buf.append("<b>")
        elif t in ("i", "em"):
            self._buf.append("<i>")
        elif t == "u":
            self._buf.append("<u>")
        elif t in ("s", "strike", "del"):
            self._buf.append("<strike>")
        elif t == "br":
            self._buf.append("<br/>")
        elif t == "a":
            href = dict(attrs).get("href") or ""
            if href.startswith(("http://", "https://", "mailto:")):
                self._buf.append(f'<a href="{_xml_escape(href)}" color="#1D4ED8"><u>')
            else:
                self._buf.append("<u>")
        elif t == "ul":
            self._flush("quote" if self._in_blockquote else "p")
            self._list_stack.append(("ul", 0))
        elif t == "ol":
            self._flush("quote" if self._in_blockquote else "p")
            self._list_stack.append(("ol", 0))
        elif t == "li":
            self._buf.clear()
        elif t == "blockquote":
            self._flush("p")
            self._in_blockquote = True
        elif t == "hr":
            self._flush("quote" if self._in_blockquote else "p")
            self.blocks.append(("hr", ""))
        elif t == "p":
            self._flush("quote" if self._in_blockquote else "p")

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("b", "strong"):
            self._buf.append("</b>")
        elif t in ("i", "em"):
            self._buf.append("</i>")
        elif t == "u":
            self._buf.append("</u>")
        elif t in ("s", "strike", "del"):
            self._buf.append("</strike>")
        elif t == "a":
            self._buf.append("</u></a>" if any("<a " in x for x in reversed(self._buf)) else "</u>")
        elif t == "li":
            if self._list_stack:
                kind, idx = self._list_stack[-1]
                idx += 1
                self._list_stack[-1] = (kind, idx)
                prefix = f"{idx}. " if kind == "ol" else "&bull; "
            else:
                prefix = "&bull; "
            txt = "".join(self._buf).strip()
            self._buf.clear()
            if txt:
                self.blocks.append(("li", prefix + txt))
        elif t in ("ul", "ol"):
            if self._list_stack:
                self._list_stack.pop()
        elif t == "blockquote":
            self._flush("quote")
            self._in_blockquote = False
        elif t == "p":
            self._flush("quote" if self._in_blockquote else "p")

    def handle_data(self, data: str) -> None:
        self._buf.append(_xml_escape(data))

    def finish(self) -> list[tuple[str, str]]:
        self._flush("quote" if self._in_blockquote else "p")
        return self.blocks


def _notes_html_to_flowables(raw_notes: str, styles: dict[str, Any]) -> list[Any]:
    """Turn quotation notes (HTML or plain text) into safe ReportLab flowables."""
    from reportlab.lib import colors
    from reportlab.platypus import HRFlowable, Paragraph, Table, TableStyle
    from services.finance.quotations_service import sanitize_rich_notes_html

    safe_html = sanitize_rich_notes_html(raw_notes) or ""
    if not safe_html:
        return []
    if "<" not in safe_html:
        lines = [_xml_escape(ln) for ln in safe_html.splitlines() if ln.strip()]
        return [Paragraph("<br/>".join(lines), styles["body"])]

    parser = _NotesToRLParser()
    parser.feed(safe_html)
    parser.close()
    blocks = parser.finish()
    out: list[Any] = []
    for kind, content in blocks:
        if kind == "hr":
            out.append(HRFlowable(width="100%", thickness=0.6, color=colors.HexColor(_HEX_BORDER), spaceBefore=3, spaceAfter=3))
        elif kind == "li":
            out.append(Paragraph(content, styles["note_li"]))
        elif kind == "quote":
            q_tbl = Table([[Paragraph(content, styles["note_quote"])]], colWidths=["100%"])
            q_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(_HEX_GOLD_SOFT)),
                        ("LINEBEFORE", (0, 0), (0, -1), 2.5, colors.HexColor(_HEX_GOLD)),
                        ("LEFTPADDING", (0, 0), (-1, -1), 8),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                        ("TOPPADDING", (0, 0), (-1, -1), 4),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                    ]
                )
            )
            out.append(q_tbl)
        else:
            out.append(Paragraph(content, styles["body"]))
    return out


def _make_numbered_canvas_class(footer_left: str, font_name: str, supports_unicode: bool):
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas as rl_canvas

    clean_left = footer_left if supports_unicode else footer_left.replace("₹", "Rs.")

    class _NumberedCanvas(rl_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states: list[dict[str, Any]] = []

        def showPage(self) -> None:
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self._draw_page_footer(total_pages)
                super().showPage()
            super().save()

        def _draw_page_footer(self, page_count: int) -> None:
            w, _ = self._pagesize
            self.saveState()
            self.setStrokeColor(colors.HexColor(_HEX_GOLD))
            self.setLineWidth(0.75)
            self.line(12 * mm, 13 * mm, w - 12 * mm, 13 * mm)
            self.setFont(font_name, 7.5)
            self.setFillColor(colors.HexColor(_HEX_MUTED))
            self.drawString(12 * mm, 8.8 * mm, clean_left[:96])
            self.setFillColor(colors.HexColor(_HEX_NAVY))
            self.drawRightString(w - 12 * mm, 8.8 * mm, f"Page {self._pageNumber} of {page_count}")
            self.restoreState()

    return _NumberedCanvas


def render_quotation_pdf_reportlab(
    quotation,
    settings,
    term_sections,
    signature,
) -> bytes:
    """Render an executive Navy & Gold GlassEntials Quotation PDF via ReportLab Platypus."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        HRFlowable,
        KeepTogether,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )
    from services.finance.quotations_service import (
        build_quotation_display_columns,
        build_upi_qr_png_bytes,
        list_saved_acc_terms_for_view,
        parse_quotation_tax_config,
    )

    f_reg, f_bold, f_ital, supports_unicode = _register_pdf_fonts()
    tax_cfg = parse_quotation_tax_config(
        quotation, getattr(settings, "company_state", "") or "", settings=settings
    )
    adv_cfg = tax_cfg.get("advanced") or {}
    cur_code = tax_cfg.get("currency") or "INR"
    cur_sym = tax_cfg.get("currency_symbol") or "₹"
    if not supports_unicode and "₹" in cur_sym:
        cur_sym = "Rs."

    def money(val: Any, *, with_symbol: bool = True) -> str:
        return _fmt_money_pdf(
            val,
            currency=cur_code,
            tax_cfg=tax_cfg,
            with_symbol=with_symbol,
            supports_unicode=supports_unicode,
        )

    def esc(val: Any) -> str:
        txt = "" if val is None else str(val)
        if not supports_unicode:
            txt = txt.replace("₹", "Rs.").replace("\u2014", "-").replace("\u2013", "-")
        return _xml_escape(txt)

    # Typography styles
    c_navy = colors.HexColor(_HEX_NAVY)
    c_navy_soft = colors.HexColor(_HEX_NAVY_SOFT)
    c_gold = colors.HexColor(_HEX_GOLD)
    c_gold_soft = colors.HexColor(_HEX_GOLD_SOFT)
    c_slate = colors.HexColor(_HEX_SLATE)
    c_muted = colors.HexColor(_HEX_MUTED)
    c_border = colors.HexColor(_HEX_BORDER)
    c_surface = colors.HexColor(_HEX_SURFACE)
    c_surface_alt = colors.HexColor(_HEX_SURFACE_ALT)

    styles: dict[str, ParagraphStyle] = {
        "doc_title": ParagraphStyle("GE_DocTitle", fontName=f_bold, fontSize=18, leading=21, textColor=c_navy),
        "doc_subtitle": ParagraphStyle("GE_DocSub", fontName=f_reg, fontSize=9, leading=12, textColor=c_slate),
        "meta_lbl": ParagraphStyle("GE_MetaLbl", fontName=f_bold, fontSize=8, leading=11, textColor=c_muted),
        "meta_val": ParagraphStyle("GE_MetaVal", fontName=f_bold, fontSize=8.5, leading=11, textColor=c_navy, alignment=TA_RIGHT),
        "section_kicker": ParagraphStyle("GE_Kicker", fontName=f_bold, fontSize=7.5, leading=10, textColor=c_gold),
        "party_name": ParagraphStyle("GE_PartyName", fontName=f_bold, fontSize=10.5, leading=13, textColor=c_navy, spaceAfter=2),
        "party_line": ParagraphStyle("GE_PartyLine", fontName=f_reg, fontSize=8.2, leading=11.2, textColor=c_slate),
        "spec_lbl": ParagraphStyle("GE_SpecLbl", fontName=f_bold, fontSize=7.5, leading=10, textColor=c_muted),
        "spec_val": ParagraphStyle("GE_SpecVal", fontName=f_bold, fontSize=8.2, leading=11, textColor=c_navy),
        "th": ParagraphStyle("GE_TH", fontName=f_bold, fontSize=7.2, leading=9.0, textColor=colors.white),
        "th_r": ParagraphStyle("GE_THR", fontName=f_bold, fontSize=7.2, leading=9.0, textColor=colors.white, alignment=TA_RIGHT),
        "th_c": ParagraphStyle("GE_THC", fontName=f_bold, fontSize=7.2, leading=9.0, textColor=colors.white, alignment=TA_CENTER),
        "td": ParagraphStyle("GE_TD", fontName=f_reg, fontSize=7.5, leading=9.8, textColor=c_navy),
        "td_r": ParagraphStyle("GE_TDR", fontName=f_reg, fontSize=7.4, leading=9.8, textColor=c_navy, alignment=TA_RIGHT),
        "td_c": ParagraphStyle("GE_TDC", fontName=f_reg, fontSize=7.5, leading=9.8, textColor=c_navy, alignment=TA_CENTER),
        "td_bold_r": ParagraphStyle("GE_TDBR", fontName=f_bold, fontSize=7.5, leading=9.8, textColor=c_navy, alignment=TA_RIGHT),
        "item_title": ParagraphStyle("GE_ItemTitle", fontName=f_bold, fontSize=7.9, leading=10.2, textColor=c_navy),
        "item_desc": ParagraphStyle("GE_ItemDesc", fontName=f_reg, fontSize=7.1, leading=9.3, textColor=c_slate),
        "grp_hdr": ParagraphStyle("GE_GrpHdr", fontName=f_bold, fontSize=8.2, leading=10.8, textColor=c_navy),
        "grp_sub": ParagraphStyle("GE_GrpSub", fontName=f_bold, fontSize=7.5, leading=10.0, textColor=c_navy, alignment=TA_RIGHT),
        "tot_row_lbl": ParagraphStyle("GE_TotRowL", fontName=f_bold, fontSize=8.2, leading=10.5, textColor=c_navy),
        "tot_row_val": ParagraphStyle("GE_TotRowV", fontName=f_bold, fontSize=7.8, leading=10.5, textColor=c_navy, alignment=TA_RIGHT),
        "card_title": ParagraphStyle("GE_CardTitle", fontName=f_bold, fontSize=8.5, leading=11, textColor=c_navy),
        "body": ParagraphStyle("GE_Body", fontName=f_reg, fontSize=8.2, leading=11.4, textColor=c_slate),
        "body_bold": ParagraphStyle("GE_BodyB", fontName=f_bold, fontSize=8.2, leading=11.4, textColor=c_navy),
        "note_li": ParagraphStyle("GE_NoteLI", fontName=f_reg, fontSize=8.2, leading=11.4, textColor=c_slate, leftIndent=10),
        "note_quote": ParagraphStyle("GE_NoteQ", fontName=f_ital, fontSize=8.0, leading=11, textColor=c_navy),
        "tot_lbl": ParagraphStyle("GE_TotLbl", fontName=f_reg, fontSize=8.4, leading=11.2, textColor=c_slate),
        "tot_val": ParagraphStyle("GE_TotVal", fontName=f_bold, fontSize=8.5, leading=11.2, textColor=c_navy, alignment=TA_RIGHT),
        "tot_slab": ParagraphStyle("GE_TotSlab", fontName=f_reg, fontSize=7.4, leading=9.8, textColor=c_muted),
        "tot_slab_r": ParagraphStyle("GE_TotSlabR", fontName=f_reg, fontSize=7.4, leading=9.8, textColor=c_muted, alignment=TA_RIGHT),
        "grand_lbl": ParagraphStyle("GE_GrandLbl", fontName=f_bold, fontSize=10, leading=13, textColor=colors.white),
        "grand_val": ParagraphStyle("GE_GrandVal", fontName=f_bold, fontSize=11, leading=13, textColor=c_gold, alignment=TA_RIGHT),
        "center_muted": ParagraphStyle("GE_CenterMuted", fontName=f_reg, fontSize=7.5, leading=10, textColor=c_muted, alignment=TA_CENTER),
        "center_bold": ParagraphStyle("GE_CenterBold", fontName=f_bold, fontSize=8.2, leading=10.5, textColor=c_navy, alignment=TA_CENTER),
        "term_grp": ParagraphStyle("GE_TermGrp", fontName=f_bold, fontSize=8.8, leading=12, textColor=c_navy, spaceBefore=5, spaceAfter=2),
        "term_item": ParagraphStyle("GE_TermItem", fontName=f_reg, fontSize=8.0, leading=11.2, textColor=c_slate, leftIndent=18, firstLineIndent=-18, spaceAfter=2.5),
        "annex_title": ParagraphStyle("GE_AnnexTitle", fontName=f_bold, fontSize=13, leading=16, textColor=colors.white),
        "annex_sub": ParagraphStyle("GE_AnnexSub", fontName=f_ital, fontSize=8.5, leading=11.5, textColor=c_slate, spaceAfter=6),
        "contact_bar": ParagraphStyle("GE_ContactBar", fontName=f_reg, fontSize=8.6, leading=12, textColor=colors.white, alignment=TA_CENTER),
    }

    page_w, page_h = A4
    margin_lr = 12 * mm
    top_margin = 11 * mm
    usable_w = page_w - 2 * margin_lr

    from_ov = tax_cfg.get("from_override") or {}
    from_name = (from_ov.get("name") or getattr(settings, "company_name", "") or "GlassEntials").strip()
    footer_custom = (getattr(settings, "pdf_footer_text", "") or "").strip()
    footer_left = f"{from_name} · {quotation.quotation_number}" + (f" · {footer_custom}" if footer_custom else "")

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=margin_lr,
        rightMargin=margin_lr,
        topMargin=top_margin,
        bottomMargin=17 * mm,
        title=f"{quotation.quotation_number} - {quotation.doc_type_display}",
        author=from_name,
    )

    story: list[Any] = []

    # 1. Full-Bleed Border-to-Border Top Banner (drawn at page edges 0..page_w on Page 1)
    banner_info: Optional[tuple[bytes, float]] = None
    if not tax_cfg.get("hide_banner"):
        banner_file = (
            _safe_upload_path("logos", tax_cfg.get("banner_path") or "")
            or _safe_upload_path("logos", getattr(settings, "company_logo", "") or "")
            or _default_banner_path()
        )
        banner_info = _prepare_fullbleed_banner_bytes(
            banner_file, target_width=page_w, max_height=43 * mm
        )
        if banner_info is not None:
            story.append(Spacer(1, max(0.0, banner_info[1] - top_margin + 3.5 * mm)))

    # 2. Header Split: Left Title + Subtitle + Clean Metadata | Right Company Logo
    logo_img = None
    if not tax_cfg.get("hide_logo") and tax_cfg.get("logo_path"):
        logo_file = _safe_upload_path("logos", tax_cfg.get("logo_path") or "")
        logo_img = _load_rl_image(logo_file, max_width=62 * mm, max_height=36 * mm, h_align="RIGHT")

    doc_title = quotation.quotation_title or quotation.doc_type_display or "Quotation"
    subtitle = (tax_cfg.get("subtitle") or "").strip()
    status_lbl = quotation.status.value if hasattr(quotation.status, "value") else str(quotation.status or "Draft")

    meta_val_left = ParagraphStyle("GE_MetaValLeft", fontName=f_bold, fontSize=8.5, leading=11, textColor=c_navy)
    meta_rows: list[list[Any]] = [
        [Paragraph("Quotation No", styles["meta_lbl"]), Paragraph(esc(quotation.quotation_number), meta_val_left)],
        [Paragraph("Quotation Date", styles["meta_lbl"]), Paragraph(esc(_fmt_std_date(quotation.issue_date)), meta_val_left)],
    ]
    if quotation.due_date:
        meta_rows.append([Paragraph("Due Date", styles["meta_lbl"]), Paragraph(esc(_fmt_std_date(quotation.due_date)), meta_val_left)])
    meta_rows.append([Paragraph("Status", styles["meta_lbl"]), Paragraph(esc(status_lbl), meta_val_left)])

    tax_type = tax_cfg.get("tax_type") or "GST (India)"
    if tax_type == "NONE":
        tax_label = "No Tax (NONE)"
    elif tax_type != "GST (India)":
        tax_label = tax_type
    else:
        tax_label = "Inter-state (IGST)" if quotation.is_igst else "Intra-state (CGST + SGST)"
    meta_rows.append([Paragraph("Tax Treatment", styles["meta_lbl"]), Paragraph(esc(tax_label), meta_val_left)])

    if tax_cfg.get("place_of_supply") and not adv_cfg.get("hide_pos"):
        meta_rows.append([Paragraph("Place of Supply", styles["meta_lbl"]), Paragraph(esc(tax_cfg.get("place_of_supply")), meta_val_left)])
    if quotation.references:
        meta_rows.append([Paragraph("Reference", styles["meta_lbl"]), Paragraph(esc(quotation.references), meta_val_left)])
    if tax_cfg.get("reverse_charge"):
        meta_rows.append([Paragraph("Reverse Charge", styles["meta_lbl"]), Paragraph("Applicable", meta_val_left)])
    for hf in (tax_cfg.get("custom_header_fields") or []):
        lbl = (hf.get("label") or "").strip()
        val = (hf.get("value") or "").strip()
        if lbl and val:
            meta_rows.append([Paragraph(esc(lbl), styles["meta_lbl"]), Paragraph(esc(val), meta_val_left)])

    meta_tbl = Table(meta_rows, colWidths=[30 * mm, 64 * mm])
    meta_tbl.setStyle(
        TableStyle(
            [
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 1.8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8),
            ]
        )
    )

    left_header_flows: list[Any] = [Paragraph(esc(doc_title), styles["doc_title"])]
    if subtitle:
        left_header_flows.append(Paragraph(esc(subtitle), styles["doc_subtitle"]))
    left_header_flows.append(Spacer(1, 2.5 * mm))
    left_header_flows.append(meta_tbl)

    right_col_w = 66 * mm
    right_cell: Any = logo_img if logo_img is not None else ""
    hdr_tbl = Table([[left_header_flows, right_cell]], colWidths=[usable_w - right_col_w, right_col_w])
    hdr_tbl.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (-1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ]
        )
    )
    story.append(hdr_tbl)

    story.append(Spacer(1, 4.5 * mm))

    # 3. Quotation From / Quotation For 2-Column Cards
    from_addr = from_ov.get("address") or getattr(settings, "company_address", "") or ""
    from_state = from_ov.get("state") or getattr(settings, "company_state", "") or ""
    from_gst = from_ov.get("gstin") or getattr(settings, "company_gstin", "") or ""
    from_pan = from_ov.get("pan") or getattr(settings, "company_pan", "") or ""
    from_phone = from_ov.get("phone") or getattr(settings, "company_phone", "") or ""
    from_email = from_ov.get("email") or getattr(settings, "company_email", "") or ""

    from_lines: list[Any] = [
        Paragraph("QUOTATION FROM", styles["section_kicker"]),
        Paragraph(esc(from_name), styles["party_name"]),
    ]
    if from_addr:
        from_lines.append(Paragraph(esc(from_addr), styles["party_line"]))
    if from_state:
        from_lines.append(Paragraph(f"State: {esc(from_state)}", styles["party_line"]))
    if from_gst:
        from_lines.append(Paragraph(f"<b>GSTIN:</b> {esc(from_gst)}", styles["party_line"]))
    if from_pan:
        from_lines.append(Paragraph(f"<b>PAN:</b> {esc(from_pan)}", styles["party_line"]))
    if from_email:
        from_lines.append(Paragraph(f"<b>Email:</b> {esc(from_email)}", styles["party_line"]))
    if from_phone:
        from_lines.append(Paragraph(f"<b>Phone:</b> {esc(from_phone)}", styles["party_line"]))

    cli_ov = tax_cfg.get("client_override") or {}
    ship_cfg = tax_cfg.get("shipping") or {}
    for_lines: list[Any] = [Paragraph("QUOTATION FOR", styles["section_kicker"])]

    if quotation.customer:
        c = quotation.customer
        for_lines.append(Paragraph(esc(c.company or c.name), styles["party_name"]))
        if c.company and c.name:
            for_lines.append(Paragraph(esc(c.name), styles["party_line"]))
        addr_parts = [p for p in [c.address, c.city, c.state, c.pincode] if p]
        if addr_parts:
            for_lines.append(Paragraph(esc(", ".join(addr_parts)), styles["party_line"]))
        if c.gst_number:
            for_lines.append(Paragraph(f"<b>GSTIN:</b> {esc(c.gst_number)}", styles["party_line"]))
        contact_parts = [p for p in [c.phone_number, c.email] if p]
        if contact_parts:
            for_lines.append(Paragraph(esc(" · ".join(contact_parts)), styles["party_line"]))
    elif cli_ov and (cli_ov.get("company") or cli_ov.get("name")):
        for_lines.append(Paragraph(esc(cli_ov.get("company") or cli_ov.get("name")), styles["party_name"]))
        if cli_ov.get("company") and cli_ov.get("name"):
            for_lines.append(Paragraph(esc(cli_ov.get("name")), styles["party_line"]))
        addr_parts = [p for p in [cli_ov.get("address"), cli_ov.get("city"), cli_ov.get("state"), cli_ov.get("pincode")] if p]
        if addr_parts:
            for_lines.append(Paragraph(esc(", ".join(addr_parts)), styles["party_line"]))
        if cli_ov.get("gstin"):
            for_lines.append(Paragraph(f"<b>GSTIN:</b> {esc(cli_ov.get('gstin'))}", styles["party_line"]))
        if cli_ov.get("pan"):
            for_lines.append(Paragraph(f"<b>PAN:</b> {esc(cli_ov.get('pan'))}", styles["party_line"]))
        contact_parts = [p for p in [cli_ov.get("phone"), cli_ov.get("email")] if p]
        if contact_parts:
            for_lines.append(Paragraph(esc(" · ".join(contact_parts)), styles["party_line"]))
    elif quotation.lead:
        ld = quotation.lead
        for_lines.append(Paragraph(esc(ld.company or ld.name), styles["party_name"]))
        if ld.company and ld.name:
            for_lines.append(Paragraph(esc(ld.name), styles["party_line"]))
        addr_parts = [p for p in [ld.address, ld.city, ld.state] if p]
        if addr_parts:
            for_lines.append(Paragraph(esc(", ".join(addr_parts)), styles["party_line"]))
        if ld.gst_number:
            for_lines.append(Paragraph(f"<b>GSTIN:</b> {esc(ld.gst_number)}", styles["party_line"]))
        contact_parts = [p for p in [ld.phone_number, ld.email] if p]
        if contact_parts:
            for_lines.append(Paragraph(esc(" · ".join(contact_parts)), styles["party_line"]))
    else:
        for_lines.append(Paragraph("Walk-in / General Quotation", styles["party_name"]))

    if getattr(quotation, "project", None):
        for_lines.append(Paragraph(f"<b>Project:</b> {esc(quotation.project.name)}", styles["party_line"]))
    if ship_cfg.get("enabled") and (ship_cfg.get("ship_to_name") or ship_cfg.get("address")):
        ship_txt = ", ".join(p for p in [ship_cfg.get("ship_to_name"), ship_cfg.get("address"), ship_cfg.get("city"), ship_cfg.get("state")] if p)
        for_lines.append(Spacer(1, 2))
        for_lines.append(Paragraph(f"<b>Ship To:</b> {esc(ship_txt)}", styles["party_line"]))

    gap_w = 4 * mm
    party_col_w = (usable_w - gap_w) / 2.0
    parties_tbl = Table([[from_lines, "", for_lines]], colWidths=[party_col_w, gap_w, party_col_w])
    parties_tbl.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("BACKGROUND", (0, 0), (0, 0), c_surface),
                ("BACKGROUND", (2, 0), (2, 0), c_surface),
                ("BOX", (0, 0), (0, 0), 0.6, c_border),
                ("BOX", (2, 0), (2, 0), 0.6, c_border),
                ("LINEABOVE", (0, 0), (0, 0), 1.8, c_navy),
                ("LINEABOVE", (2, 0), (2, 0), 1.8, c_gold),
                ("LEFTPADDING", (0, 0), (0, 0), 8),
                ("RIGHTPADDING", (0, 0), (0, 0), 8),
                ("TOPPADDING", (0, 0), (0, 0), 7),
                ("BOTTOMPADDING", (0, 0), (0, 0), 7),
                ("LEFTPADDING", (2, 0), (2, 0), 8),
                ("RIGHTPADDING", (2, 0), (2, 0), 8),
                ("TOPPADDING", (2, 0), (2, 0), 7),
                ("BOTTOMPADDING", (2, 0), (2, 0), 7),
                ("LEFTPADDING", (1, 0), (1, 0), 0),
                ("RIGHTPADDING", (1, 0), (1, 0), 0),
            ]
        )
    )
    story.append(parties_tbl)
    story.append(Spacer(1, 3.5 * mm))

    # 4. Specifications & Project Meta Strip
    spec_pairs: list[tuple[str, str]] = [
        (lbl, str(val).strip())
        for lbl, val in [
            ("Quote Level", quotation.quote_level),
            ("Amendment No", quotation.amendment_no),
            ("Delivery TAT", quotation.delivery_tat),
            ("Mode of Delivery", quotation.mode_of_delivery),
            ("Freight & Unloading", quotation.freight_unloading),
            ("Manager in Charge", quotation.manager_in_charge),
            ("Measurements", quotation.measurements),
            ("Sales Source", quotation.sales_source),
            ("Shop Drawings", quotation.shop_drawings),
        ]
        if val and str(val).strip()
    ]
    for cfv in (quotation.custom_field_values or []):
        if getattr(cfv, "value", None) and getattr(cfv, "field", None):
            spec_pairs.append((cfv.field.label, str(cfv.value).strip()))

    if spec_pairs:
        spec_rows: list[list[Any]] = []
        for idx in range(0, len(spec_pairs), 3):
            chunk = spec_pairs[idx : idx + 3]
            row_cells: list[Any] = []
            for lbl, val in chunk:
                row_cells.append([Paragraph(esc(lbl), styles["spec_lbl"]), Paragraph(esc(val), styles["spec_val"])])
            while len(row_cells) < 3:
                row_cells.append("")
            spec_rows.append(row_cells)
        spec_tbl = Table(spec_rows, colWidths=[usable_w / 3.0] * 3)
        spec_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), c_surface_alt),
                    ("BOX", (0, 0), (-1, -1), 0.5, c_border),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(spec_tbl)
        story.append(Spacer(1, 3.5 * mm))

    # 5. Items Table with Dynamic Columns, Advanced Options, Group Subtotals & Total Row
    raw_cols = build_quotation_display_columns(tax_cfg)
    hsn_mode = adv_cfg.get("hsn_view", "default")
    unit_mode = adv_cfg.get("unit_display", "separate")
    show_thumbs_col = bool(adv_cfg.get("thumbs_separate_col"))
    hide_grp_sub = bool(adv_cfg.get("hide_group_subtotal"))
    custom_rows = tax_cfg.get("item_custom_rows") or []

    active_cols = [
        col
        for col in raw_cols
        if not (
            (hsn_mode in ("hide", "merge_desc") and col.get("key") == "hsn")
            or (unit_mode == "with_qty" and col.get("key") == "unit")
        )
    ]

    # Minimum readable fixed widths (mm) so headers & currency numbers never break mid-token
    _COL_MIN_MM = {
        "w": 9.8,
        "h": 10.2,
        "carea": 12.6,
        "qty": 11.8,
        "cunit": 11.6,
        "unit": 9.2,
        "uom": 12.4,
        "hsn": 11.2,
        "disc": 13.0,
        "gst": 8.8,
        "rate": 14.5,
        "amt": 17.5,
        "tot": 18.2,
    }
    fixed_widths_mm: list[float] = [6.2]  # '#' column
    if show_thumbs_col:
        fixed_widths_mm.append(14.0)
    desc_idx: Optional[int] = None
    for col in active_cols:
        ck = col.get("key") or ""
        if ck == "desc":
            desc_idx = len(fixed_widths_mm)
            fixed_widths_mm.append(0.0)
        else:
            fixed_widths_mm.append(_COL_MIN_MM.get(ck, 14.0))

    non_desc_mm = sum(fixed_widths_mm)
    usable_mm = usable_w / mm
    if desc_idx is not None:
        desc_mm = max(36.0, usable_mm - non_desc_mm)
        fixed_widths_mm[desc_idx] = desc_mm
    total_mm = sum(fixed_widths_mm) or usable_mm
    # If table exceeds usable_mm (many custom columns), proportionally compress non-amt columns slightly
    scale_f = usable_mm / total_mm if total_mm > usable_mm else 1.0
    col_widths = [(w_mm * scale_f) * mm for w_mm in fixed_widths_mm]
    if total_mm < usable_mm and desc_idx is None:
        extra_each = (usable_mm - total_mm) / len(col_widths)
        col_widths = [cw + extra_each * mm for cw in col_widths]

    dense_tbl = len(active_cols) >= 9
    cell_lr_pad = 2.6 if dense_tbl else 4.2
    if dense_tbl:
        styles["th"].fontSize = 6.6
        styles["th"].leading = 8.2
        styles["th_r"].fontSize = 6.6
        styles["th_r"].leading = 8.2
        styles["th_c"].fontSize = 6.6
        styles["th_c"].leading = 8.2
        styles["td_r"].fontSize = 7.0
        styles["td_bold_r"].fontSize = 7.1
        styles["grp_sub"].fontSize = 7.0
        styles["tot_row_val"].fontSize = 7.3

    def _col_is_num(col: dict) -> bool:
        return col.get("type") in ("NUMBER", "CURRENCY", "FORMULA")

    header_row: list[Any] = [Paragraph("#", styles["th_c"])]
    if show_thumbs_col:
        header_row.append(Paragraph("Image", styles["th_c"]))
    for col in active_cols:
        st_h = styles["th_r"] if _col_is_num(col) else (styles["th_c"] if col.get("key") in ("w", "h", "unit", "uom", "hsn", "gst") else styles["th"])
        header_row.append(Paragraph(esc(col.get("label") or ""), st_h))

    table_data: list[list[Any]] = [header_row]
    table_style_cmds: list[Any] = [
        ("BACKGROUND", (0, 0), (-1, 0), c_navy),
        ("LINEBELOW", (0, 0), (-1, 0), 1.5, c_gold),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.6, c_border),
        ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#E2E8F0")),
        ("LEFTPADDING", (0, 0), (-1, -1), cell_lr_pad),
        ("RIGHTPADDING", (0, 0), (-1, -1), cell_lr_pad),
        ("TOPPADDING", (0, 0), (-1, -1), 4.0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.0),
    ]

    ncols = len(header_row)
    items = list(quotation.items or [])
    cur_grp: Optional[str] = None
    grp_subtotal = 0.0
    grp_qty = 0.0
    total_qty_sum = 0.0

    def _append_group_subtotal(grp_label: str, g_amt: float, g_qty: float) -> None:
        if hide_grp_sub or not grp_label:
            return
        r_idx = len(table_data)
        row_cells: list[Any] = ["" for _ in range(ncols)]
        desc_pos = 2 if show_thumbs_col else 1
        row_cells[desc_pos] = Paragraph(f"Subtotal &mdash; {esc(grp_label)}", styles["body_bold"])
        for ci, col in enumerate(active_cols):
            c_idx = ci + (2 if show_thumbs_col else 1)
            if col.get("key") == "cunit":
                row_cells[c_idx] = Paragraph(esc(f"{g_qty:g}"), styles["grp_sub"])
            elif col.get("key") in ("tot", "amt"):
                row_cells[c_idx] = Paragraph(esc(money(g_amt)), styles["grp_sub"])
        table_data.append(row_cells)
        table_style_cmds.extend(
            [
                ("BACKGROUND", (0, r_idx), (-1, r_idx), c_gold_soft),
                ("LINEABOVE", (0, r_idx), (-1, r_idx), 0.6, c_gold),
                ("LINEBELOW", (0, r_idx), (-1, r_idx), 0.6, c_border),
            ]
        )

    for idx, item in enumerate(items):
        row_cust = custom_rows[idx] if idx < len(custom_rows) else {}
        item_grp = (getattr(item, "group_name", None) or "").strip()

        if item_grp != (cur_grp or ""):
            if cur_grp:
                _append_group_subtotal(cur_grp, grp_subtotal, grp_qty)
            cur_grp = item_grp or None
            grp_subtotal = 0.0
            grp_qty = 0.0
            if cur_grp:
                g_idx = len(table_data)
                g_row = [Paragraph(esc(cur_grp), styles["grp_hdr"])] + [""] * (ncols - 1)
                table_data.append(g_row)
                table_style_cmds.extend(
                    [
                        ("SPAN", (0, g_idx), (-1, g_idx)),
                        ("BACKGROUND", (0, g_idx), (-1, g_idx), c_surface_alt),
                        ("LINEBELOW", (0, g_idx), (-1, g_idx), 0.8, c_border),
                    ]
                )

        ch_qty = float(getattr(item, "chargeable_quantity", None) or getattr(item, "quantity", 0) or 0)
        line_tot = float(getattr(item, "total", 0) or 0)
        grp_subtotal += line_tot
        grp_qty += ch_qty
        total_qty_sum += ch_qty

        r_idx = len(table_data)
        row_cells: list[Any] = [Paragraph(str(idx + 1), styles["td_c"])]
        thumb_path = _safe_upload_path("quotation_items", getattr(item, "image", "") or "")
        if show_thumbs_col:
            thumb_img = _load_rl_image(thumb_path, max_width=13 * mm, max_height=13 * mm, h_align="CENTER")
            row_cells.append(thumb_img if thumb_img is not None else Paragraph("-", styles["td_c"]))

        for col in active_cols:
            ck = col.get("key") or ""
            if ck == "desc":
                desc_flows: list[Any] = [Paragraph(esc(item.item_name or item.description or "Item"), styles["item_title"])]
                if hsn_mode == "merge_desc" and getattr(item, "hsn_sac", None):
                    desc_flows.append(Paragraph(f"HSN/SAC: {esc(item.hsn_sac)}", styles["item_desc"]))
                if item.item_name and item.description:
                    desc_flows.append(Paragraph(esc(item.description).replace("\n", "<br/>"), styles["item_desc"]))
                if getattr(item, "width", None) and getattr(item, "height", None):
                    dim_txt = f"Size: {float(item.width):g} x {float(item.height):g} {item.dimensions or 'Inch'} ({item.unit or ''})"
                    desc_flows.append(Paragraph(esc(dim_txt), styles["item_desc"]))
                if thumb_path and not show_thumbs_col:
                    inline_img = _load_rl_image(thumb_path, max_width=18 * mm, max_height=14 * mm, h_align="LEFT")
                    if inline_img is not None:
                        desc_flows.append(Spacer(1, 1.5))
                        desc_flows.append(inline_img)
                row_cells.append(desc_flows)
            elif ck == "w":
                w_val = getattr(item, "width", None)
                row_cells.append(Paragraph(esc(f"{float(w_val):g}" if w_val else "-"), styles["td_r"]))
            elif ck == "h":
                h_val = getattr(item, "height", None)
                row_cells.append(Paragraph(esc(f"{float(h_val):g}" if h_val else "-"), styles["td_r"]))
            elif ck == "carea":
                qv = float(getattr(item, "quantity", 0) or 1) or 1.0
                cqv = float(getattr(item, "chargeable_quantity", 0) or 0)
                carea_val = round(cqv / qv, 2) if cqv else 0
                row_cells.append(Paragraph(esc(f"{carea_val:g}" if carea_val else "-"), styles["td_r"]))
            elif ck == "qty":
                qv = float(getattr(item, "quantity", 0) or 0)
                q_str = f"{qv:g}" + (f" {item.unit}" if (unit_mode == "with_qty" and item.unit) else "")
                row_cells.append(Paragraph(esc(q_str), styles["td_r"]))
            elif ck == "cunit":
                row_cells.append(Paragraph(esc(f"{ch_qty:g}"), styles["td_r"]))
            elif ck == "unit":
                row_cells.append(Paragraph(esc(item.unit or "-"), styles["td_c"]))
            elif ck == "uom":
                row_cells.append(Paragraph(esc(item.dimensions or "-"), styles["td_c"]))
            elif ck == "hsn":
                row_cells.append(Paragraph(esc(item.hsn_sac or "-"), styles["td_c"]))
            elif ck == "disc":
                if getattr(item, "discount_type", "") == "percent":
                    d_str = f"{float(item.discount or 0):g}%"
                else:
                    d_str = money(item.discount or 0)
                row_cells.append(Paragraph(esc(d_str), styles["td_r"]))
            elif ck == "rate":
                row_cells.append(Paragraph(esc(money(item.rate or 0)), styles["td_r"]))
            elif ck == "amt":
                row_cells.append(Paragraph(esc(money(item.amount or 0)), styles["td_r"]))
            elif ck == "gst":
                row_cells.append(Paragraph(esc(f"{float(item.gst_percentage or 0):g}%"), styles["td_c"]))
            elif ck == "tot":
                row_cells.append(Paragraph(esc(money(item.total or 0)), styles["td_bold_r"]))
            elif col.get("is_custom"):
                cv = row_cust.get(ck, "")
                ctype = col.get("type")
                if ctype == "CURRENCY" and cv not in (None, ""):
                    row_cells.append(Paragraph(esc(money(cv)), styles["td_r"]))
                elif ctype in ("NUMBER", "FORMULA"):
                    row_cells.append(Paragraph(esc(cv if cv not in (None, "") else "0"), styles["td_r"]))
                else:
                    row_cells.append(Paragraph(esc(cv or "-"), styles["td"]))

        table_data.append(row_cells)
        if idx % 2 == 1:
            table_style_cmds.append(("BACKGROUND", (0, r_idx), (-1, r_idx), c_surface))

    if cur_grp:
        _append_group_subtotal(cur_grp, grp_subtotal, grp_qty)

    # Summary Total row at bottom of Items Table
    tot_r_idx = len(table_data)
    tot_row: list[Any] = ["" for _ in range(ncols)]
    tot_desc_col = 2 if show_thumbs_col else 1
    tot_row[tot_desc_col] = Paragraph("Total", styles["tot_row_lbl"])
    for ci, col in enumerate(active_cols):
        c_idx = ci + (2 if show_thumbs_col else 1)
        if col.get("key") == "cunit":
            tot_row[c_idx] = Paragraph(esc(f"{total_qty_sum:g}"), styles["tot_row_val"])
        elif col.get("key") == "amt":
            tot_row[c_idx] = Paragraph(esc(money(quotation.subtotal or 0)), styles["tot_row_val"])
        elif col.get("key") == "tot":
            tot_row[c_idx] = Paragraph(esc(money(sum(float(i.total or 0) for i in items))), styles["tot_row_val"])
    table_data.append(tot_row)
    table_style_cmds.extend(
        [
            ("BACKGROUND", (0, tot_r_idx), (-1, tot_r_idx), c_surface_alt),
            ("LINEABOVE", (0, tot_r_idx), (-1, tot_r_idx), 1.0, c_navy),
            ("LINEBELOW", (0, tot_r_idx), (-1, tot_r_idx), 1.0, c_navy),
        ]
    )

    items_tbl = Table(table_data, colWidths=col_widths, repeatRows=1, splitByRow=1)
    items_tbl.setStyle(TableStyle(table_style_cmds))
    story.append(items_tbl)
    story.append(Spacer(1, 3.5 * mm))

    # Optional HSN / SAC Summary Table (aggregated by HSN/SAC + GST Rate)
    if adv_cfg.get("show_hsn_summary") and items:
        hsn_map: dict[tuple[str, float], dict[str, float]] = {}
        for it in items:
            code = (getattr(it, "hsn_sac", None) or "-").strip() or "-"
            rate_val = float(getattr(it, "gst_percentage", 0) or 0)
            bucket = hsn_map.setdefault((code, rate_val), {"taxable": 0.0, "tax": 0.0})
            bucket["taxable"] += float(getattr(it, "amount", 0) or 0)
            bucket["tax"] += float(getattr(it, "gst_amount", 0) or 0)

        hsn_rows = [
            [
                Paragraph("HSN / SAC", styles["th"]),
                Paragraph("Taxable Value", styles["th_r"]),
                Paragraph("GST Rate", styles["th_r"]),
                Paragraph("Tax Amount", styles["th_r"]),
            ]
        ]
        for (code, rate_val), totals_b in hsn_map.items():
            hsn_rows.append(
                [
                    Paragraph(esc(code), styles["td"]),
                    Paragraph(esc(money(totals_b["taxable"])), styles["td_r"]),
                    Paragraph(esc(f"{rate_val:g}%"), styles["td_r"]),
                    Paragraph(esc(money(totals_b["tax"])), styles["td_r"]),
                ]
            )
        hsn_tbl = Table(hsn_rows, colWidths=[usable_w * 0.28, usable_w * 0.28, usable_w * 0.16, usable_w * 0.28], repeatRows=1)
        hsn_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), c_navy_soft),
                    ("LINEBELOW", (0, 0), (-1, 0), 1.0, c_gold),
                    ("BOX", (0, 0), (-1, -1), 0.5, c_border),
                    ("INNERGRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#E2E8F0")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ]
            )
        )
        story.append(Paragraph("HSN / SAC TAX SUMMARY", styles["section_kicker"]))
        story.append(Spacer(1, 1.5 * mm))
        story.append(hsn_tbl)
        story.append(Spacer(1, 4 * mm))

    # 6. Bottom Totals & Notes Grid (Left: Total in Words + Notes + Schedule | Right: Financial Summary)
    left_summary_flows: list[Any] = []
    if tax_cfg.get("words_visible", True) and quotation.total_in_words:
        words_box = Table(
            [[[Paragraph("TOTAL (IN WORDS)", styles["section_kicker"]), Paragraph(esc(quotation.total_in_words), styles["body_bold"])]]],
            colWidths=[usable_w * 0.52],
        )
        words_box.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), c_gold_soft),
                    ("LINEBEFORE", (0, 0), (0, -1), 2.5, c_gold),
                    ("BOX", (0, 0), (-1, -1), 0.5, c_border),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        left_summary_flows.append(words_box)
        left_summary_flows.append(Spacer(1, 2.5 * mm))

    if quotation.notes:
        notes_flows = _notes_html_to_flowables(quotation.notes, styles)
        if notes_flows:
            left_summary_flows.append(Paragraph("ADDITIONAL NOTES", styles["section_kicker"]))
            left_summary_flows.append(Spacer(1, 1 * mm))
            left_summary_flows.extend(notes_flows)
            left_summary_flows.append(Spacer(1, 2.5 * mm))

    if quotation.delivery_terms:
        left_summary_flows.append(Paragraph("DELIVERY TERMS", styles["section_kicker"]))
        left_summary_flows.append(Paragraph(esc(quotation.delivery_terms), styles["body"]))
        left_summary_flows.append(Spacer(1, 2 * mm))
    if quotation.payment_terms:
        left_summary_flows.append(Paragraph("PAYMENT TERMS", styles["section_kicker"]))
        left_summary_flows.append(Paragraph(esc(quotation.payment_terms), styles["body"]))
        left_summary_flows.append(Spacer(1, 2 * mm))

    if getattr(quotation, "advance_payment", None) or getattr(quotation, "mode_of_payment", None):
        left_summary_flows.append(Paragraph("PAYMENT SCHEDULE", styles["section_kicker"]))
        if getattr(quotation, "advance_payment", None):
            left_summary_flows.append(Paragraph(f"Advance Expected: <b>{esc(money(quotation.advance_payment))}</b>", styles["body"]))
        if getattr(quotation, "balance_payment", None):
            left_summary_flows.append(Paragraph(f"Balance Payable: <b>{esc(money(quotation.balance_payment))}</b>", styles["body"]))
        if getattr(quotation, "mode_of_payment", None):
            left_summary_flows.append(Paragraph(f"Preferred Mode: {esc(quotation.mode_of_payment)}", styles["body"]))

    right_summary_flows: list[Any] = []
    if tax_cfg.get("summary_visible", True):
        tot_rows: list[list[Any]] = [
            [Paragraph("Subtotal (Taxable)", styles["tot_lbl"]), Paragraph(esc(money(quotation.subtotal or 0)), styles["tot_val"])]
        ]
        raw_disc = float(quotation.total_discount or 0)
        if raw_disc:
            if getattr(quotation, "total_discount_type", "") == "percent":
                disc_amt = float(quotation.subtotal or 0) * raw_disc / 100.0
                disc_lbl = f"Discount ({raw_disc:g}%)"
            else:
                disc_amt = raw_disc
                disc_lbl = "Discount"
            tot_rows.append([Paragraph(esc(disc_lbl), styles["tot_lbl"]), Paragraph(f"- {esc(money(disc_amt))}", styles["tot_val"])])

        chg_items = tax_cfg.get("additional_charges_items") or []
        if chg_items:
            for chg in chg_items:
                add_lbl = chg.get("label") or "Additional Charges"
                if chg.get("taxable"):
                    tax_bits = ["With Tax"]
                    if chg.get("gst_rate") is not None:
                        tax_bits.append(f"GST {float(chg['gst_rate']):g}%")
                    if chg.get("sac_code"):
                        tax_bits.append(f"SAC {chg['sac_code']}")
                    add_lbl += " (" + " · ".join(tax_bits) + ")"
                tot_rows.append([Paragraph(esc(add_lbl), styles["tot_lbl"]), Paragraph(esc(money(chg.get("amount") or 0)), styles["tot_val"])])
        elif quotation.additional_charges:
            add_lbl = quotation.additional_charges_label or "Additional Charges"
            tot_rows.append([Paragraph(esc(add_lbl), styles["tot_lbl"]), Paragraph(esc(money(quotation.additional_charges)), styles["tot_val"])])

        if tax_type == "NONE":
            tot_rows.append([Paragraph("Tax (None)", styles["tot_lbl"]), Paragraph(esc(money(0)), styles["tot_val"])])
        elif tax_type != "GST (India)":
            tot_tax = float(quotation.cgst or 0) + float(quotation.sgst or 0) + float(quotation.igst or 0)
            tot_rows.append([Paragraph(esc(tax_type), styles["tot_lbl"]), Paragraph(esc(money(tot_tax)), styles["tot_val"])])
        else:
            if quotation.is_igst:
                tot_rows.append([Paragraph("IGST", styles["tot_lbl"]), Paragraph(esc(money(quotation.igst or 0)), styles["tot_val"])])
            else:
                tot_rows.append([Paragraph("CGST", styles["tot_lbl"]), Paragraph(esc(money(quotation.cgst or 0)), styles["tot_val"])])
                tot_rows.append([Paragraph("SGST", styles["tot_lbl"]), Paragraph(esc(money(quotation.sgst or 0)), styles["tot_val"])])

            if getattr(quotation, "tax_summary", None) and adv_cfg.get("tax_summary_mode", "show") != "none":
                for ts in quotation.tax_summary:
                    if quotation.is_igst:
                        slab_txt = f"IGST {money(ts.igst_amount)}"
                    else:
                        slab_txt = f"CGST {money(ts.cgst_amount)} + SGST {money(ts.sgst_amount)}"
                    tot_rows.append(
                        [
                            Paragraph(esc(f"  {int(ts.gst_rate or 0)}% GST on {money(ts.taxable_amount)}"), styles["tot_slab"]),
                            Paragraph(esc(slab_txt), styles["tot_slab_r"]),
                        ]
                    )

        if tax_cfg.get("cess_rate") and float(tax_cfg.get("cess_rate") or 0) > 0:
            tot_rows.append(
                [
                    Paragraph(esc(f"Cess ({float(tax_cfg['cess_rate']):g}%)"), styles["tot_lbl"]),
                    Paragraph(esc(money(tax_cfg.get("cess_amount") or 0)), styles["tot_val"]),
                ]
            )
        for sf in (tax_cfg.get("summary_custom_fields") or []):
            if sf.get("label"):
                tot_rows.append([Paragraph(esc(sf["label"]), styles["tot_lbl"]), Paragraph(esc(sf.get("value") or ""), styles["tot_val"])])

        grand_idx = len(tot_rows)
        tot_rows.append(
            [
                Paragraph(esc(f"Total ({cur_code})"), styles["grand_lbl"]),
                Paragraph(esc(money(quotation.total_amount or 0)), styles["grand_val"]),
            ]
        )
        sum_w = usable_w * 0.44
        sum_tbl = Table(tot_rows, colWidths=[sum_w * 0.54, sum_w * 0.46])
        sum_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, grand_idx - 1), c_surface),
                    ("BOX", (0, 0), (-1, -1), 0.7, c_border),
                    ("LINEBELOW", (0, 0), (-1, grand_idx - 1), 0.35, colors.HexColor("#E2E8F0")),
                    ("BACKGROUND", (0, grand_idx), (-1, grand_idx), c_navy),
                    ("LINEABOVE", (0, grand_idx), (-1, grand_idx), 1.6, c_gold),
                    ("LEFTPADDING", (0, 0), (-1, -1), 7),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                    ("TOPPADDING", (0, 0), (-1, grand_idx - 1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, grand_idx - 1), 4),
                    ("TOPPADDING", (0, grand_idx), (-1, grand_idx), 6.5),
                    ("BOTTOMPADDING", (0, grand_idx), (-1, grand_idx), 6.5),
                ]
            )
        )
        right_summary_flows.append(sum_tbl)

    if left_summary_flows or right_summary_flows:
        bottom_grid = Table(
            [[left_summary_flows or "", "", right_summary_flows or ""]],
            colWidths=[usable_w * 0.52, usable_w * 0.04, usable_w * 0.44],
        )
        bottom_grid.setStyle(
            TableStyle(
                [
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 0),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                    ("TOPPADDING", (0, 0), (-1, -1), 0),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                ]
            )
        )
        story.append(KeepTogether([bottom_grid]))
        story.append(Spacer(1, 5 * mm))

    # 7. Three-Column Settlement & Signatory Row: Bank Details | UPI QR | Authorised Signatory
    bank_cfg = tax_cfg.get("bank") or {}
    upi_cfg = tax_cfg.get("upi") or {}
    has_bank = bool(bank_cfg.get("show") and (bank_cfg.get("bank_name") or bank_cfg.get("account_no")))
    has_upi = bool(upi_cfg.get("show") and (upi_cfg.get("upi_id") or upi_cfg.get("qr_image_path")))
    show_sig = bool(tax_cfg.get("signature_visible", True) and getattr(settings, "show_signature_on_pdf", True))

    if has_bank or has_upi or show_sig:
        bank_flows: list[Any] = []
        if has_bank:
            bank_flows.append(Paragraph("BANK DETAILS", styles["section_kicker"]))
            bank_flows.append(Spacer(1, 1.5))
            if bank_cfg.get("beneficiary"):
                bank_flows.append(Paragraph(f"<b>Account Name:</b> {esc(bank_cfg['beneficiary'])}", styles["body"]))
            if bank_cfg.get("account_no"):
                bank_flows.append(Paragraph(f"<b>Account No:</b> {esc(bank_cfg['account_no'])}", styles["body"]))
            if bank_cfg.get("ifsc"):
                bank_flows.append(Paragraph(f"<b>IFSC Code:</b> {esc(bank_cfg['ifsc'])}", styles["body"]))
            if bank_cfg.get("account_type"):
                bank_flows.append(Paragraph(f"<b>Account Type:</b> {esc(bank_cfg['account_type'])}", styles["body"]))
            if bank_cfg.get("bank_name"):
                b_txt = bank_cfg["bank_name"] + (f" ({bank_cfg['branch']})" if bank_cfg.get("branch") else "")
                bank_flows.append(Paragraph(f"<b>Bank:</b> {esc(b_txt)}", styles["body"]))

        upi_flows: list[Any] = []
        if has_upi:
            upi_flows.append(Paragraph("Scan to pay via UPI", styles["center_bold"]))
            let_any = bool(upi_cfg.get("let_pay_any_amount", True))
            limit_note = (
                "Maximum 1 lakh per transaction via UPI"
                if let_any
                else f"Amount: {money(quotation.total_amount or 0)}"
            )
            upi_flows.append(Paragraph(esc(limit_note), styles["center_muted"]))
            upi_flows.append(Spacer(1, 2))
            custom_qr_path = _safe_upload_path("logos", upi_cfg.get("qr_image_path") or "")
            if custom_qr_path is not None:
                qr_img = _load_rl_image(custom_qr_path, max_width=29 * mm, max_height=29 * mm, h_align="CENTER")
            else:
                qr_bytes = build_upi_qr_png_bytes(
                    upi_cfg.get("upi_id") or "",
                    payee_name=from_name,
                    amount=float(quotation.total_amount or 0),
                    let_pay_any_amount=let_any,
                    currency=cur_code,
                )
                qr_img = _load_rl_image(qr_bytes, max_width=27 * mm, max_height=27 * mm, h_align="CENTER")
            if qr_img is not None:
                upi_flows.append(qr_img)
                upi_flows.append(Spacer(1, 2))
            if upi_cfg.get("upi_id"):
                upi_flows.append(Paragraph(esc(upi_cfg.get("upi_id")), styles["center_bold"]))
            if upi_cfg.get("label"):
                upi_flows.append(Paragraph(esc(upi_cfg.get("label")), styles["center_muted"]))

        sig_flows: list[Any] = []
        if show_sig:
            sig_flows.append(Paragraph(f"For <b>{esc(from_name)}</b>", styles["center_bold"]))
            sig_flows.append(Spacer(1, 2.5 * mm))
            sig_img = None
            if signature is not None:
                sig_file = _safe_upload_path("signatures", getattr(signature, "image_path", "") or "")
                sig_src = sig_file or (getattr(signature, "pad_data", "") or "")
                sig_img = _load_rl_image(sig_src, max_width=56 * mm, max_height=30 * mm, h_align="CENTER")
            if sig_img is not None:
                sig_flows.append(sig_img)
            else:
                sig_flows.append(Spacer(1, 18 * mm))
            sig_flows.append(Spacer(1, 2 * mm))
            sig_flows.append(HRFlowable(width="78%", thickness=0.75, color=c_navy, hAlign="CENTER"))
            sig_flows.append(Spacer(1, 1.5))
            sig_caption = quotation.signature_label or getattr(settings, "default_signature_label", "") or "Authorised Signatory"
            sig_flows.append(Paragraph(esc(sig_caption), styles["center_bold"]))

        settle_w = [usable_w * 0.36, usable_w * 0.32, usable_w * 0.32]
        settle_tbl = Table([[bank_flows or "", upi_flows or "", sig_flows or ""]], colWidths=settle_w)
        settle_style: list[Any] = [
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BACKGROUND", (0, 0), (-1, -1), c_surface),
            ("BOX", (0, 0), (-1, -1), 0.6, c_border),
            ("LINEABOVE", (0, 0), (-1, 0), 1.4, c_navy),
            ("LINEBEFORE", (1, 0), (1, 0), 0.5, c_border),
            ("LINEBEFORE", (2, 0), (2, 0), 0.5, c_border),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ]
        settle_tbl.setStyle(TableStyle(settle_style))
        story.append(KeepTogether([settle_tbl]))
        story.append(Spacer(1, 5 * mm))

    # 8. Extra Info Items
    extra_info = tax_cfg.get("extra_info_items") or []
    if extra_info:
        story.append(Paragraph("ADDITIONAL INFORMATION", styles["section_kicker"]))
        for ei in extra_info:
            if ei.get("label") or ei.get("value"):
                story.append(Paragraph(f"<b>{esc(ei.get('label'))}:</b> {esc(ei.get('value'))}", styles["body"]))
        story.append(Spacer(1, 4 * mm))

    # 9. Terms & Conditions (Structured `acc_quotation_term` or Legacy Text)
    from flask import has_app_context

    acc_terms = list_saved_acc_terms_for_view(quotation) if has_app_context() else []
    if acc_terms:
        story.append(HRFlowable(width="100%", thickness=0.8, color=c_gold, spaceAfter=4))
        story.append(Paragraph("TERMS &amp; CONDITIONS", styles["section_kicker"]))
        story.append(Spacer(1, 1.5 * mm))
        cur_tgrp = ""
        term_num = 0
        for trm in acc_terms:
            tgrp = (
                (trm.get("group_name") if isinstance(trm, dict) else getattr(trm, "group_name", ""))
                or ""
            ).strip()
            ttext = (
                (trm.get("term_text") if isinstance(trm, dict) else getattr(trm, "term_text", ""))
                or ""
            ).strip()
            if not ttext:
                continue
            if tgrp and tgrp != cur_tgrp:
                cur_tgrp = tgrp
                story.append(Paragraph(esc(cur_tgrp), styles["term_grp"]))
            term_num += 1
            story.append(Paragraph(f"<b>{term_num:02d}.</b> {esc(ttext)}", styles["term_item"]))
        story.append(Spacer(1, 4 * mm))
    elif getattr(quotation, "terms_conditions", None):
        story.append(HRFlowable(width="100%", thickness=0.8, color=c_gold, spaceAfter=4))
        story.append(Paragraph("TERMS &amp; CONDITIONS", styles["section_kicker"]))
        story.append(Spacer(1, 1.5 * mm))
        for raw_line in str(quotation.terms_conditions).splitlines():
            clean_line = raw_line.strip()
            if clean_line:
                story.append(Paragraph(esc(clean_line), styles["term_item"]))
        story.append(Spacer(1, 4 * mm))

    # 10. Annexure Pages (CRM Quotation Term Groups)
    for section in (term_sections or []):
        story.append(PageBreak())
        grp = section.get("group")
        grp_name = getattr(grp, "name", "") or "Annexure"
        annex_hdr = Table([[Paragraph(esc(grp_name), styles["annex_title"])]], colWidths=[usable_w])
        annex_hdr.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), c_navy),
                    ("LINEBELOW", (0, 0), (-1, -1), 1.8, c_gold),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ]
            )
        )
        story.append(annex_hdr)
        story.append(Spacer(1, 3 * mm))
        grp_desc = getattr(grp, "description", "") or ""
        if grp_desc:
            story.append(Paragraph(esc(grp_desc), styles["annex_sub"]))
        for t_idx, term in enumerate(section.get("terms") or [], start=1):
            t_title = (term.get("title") or "").strip()
            t_body = (term.get("body") or "").strip()
            clause = f"<b>{t_idx}. {esc(t_title)}</b> " if t_title else f"<b>{t_idx}.</b> "
            clause += esc(t_body)
            story.append(Paragraph(clause, styles["term_item"]))

    # 11. Closing Contact Enquiry Strip
    ct_cfg = tax_cfg.get("contact") or {}
    if ct_cfg.get("show") and (ct_cfg.get("email") or ct_cfg.get("phone")):
        prefix = (ct_cfg.get("prefix") or "For any enquiry, reach out via").strip()
        parts: list[str] = [esc(prefix)]
        if ct_cfg.get("email"):
            parts.append(f"email <b>{esc(ct_cfg['email'])}</b>")
        if ct_cfg.get("phone"):
            dial = (ct_cfg.get("dial_code") or "").strip()
            ph = str(ct_cfg["phone"]).strip()
            full_ph = ph if ph.startswith("+") or not dial else f"{dial} {ph}"
            parts.append(f"Whatsapp/Call <b>{esc(full_ph)}</b>")
        story.append(Spacer(1, 4 * mm))
        ct_bar = Table([[Paragraph(" &nbsp;|&nbsp; ".join(parts), styles["contact_bar"])]], colWidths=[usable_w])
        ct_bar.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), c_navy),
                    ("LINEABOVE", (0, 0), (-1, -1), 1.5, c_gold),
                    ("LEFTPADDING", (0, 0), (-1, -1), 10),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                    ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ]
            )
        )
        story.append(KeepTogether([ct_bar]))

    def _on_first_page(canv, _doc) -> None:
        if banner_info is not None:
            from reportlab.lib.utils import ImageReader

            b_bytes, b_h = banner_info
            canv.saveState()
            canv.drawImage(
                ImageReader(io.BytesIO(b_bytes)),
                0,
                page_h - b_h,
                width=page_w,
                height=b_h,
                mask="auto",
            )
            canv.setStrokeColor(c_gold)
            canv.setLineWidth(1.6)
            canv.line(0, page_h - b_h, page_w, page_h - b_h)
            canv.restoreState()

    canvas_cls = _make_numbered_canvas_class(footer_left, f_reg, supports_unicode)
    doc.build(story, onFirstPage=_on_first_page, canvasmaker=canvas_cls)
    buf.seek(0)
    return buf.read()


def render_quotation_pdf(quotation, settings, term_sections, signature):
    """Render quotation PDF bytes using xhtml2pdf when installed."""
    try:
        from xhtml2pdf import pisa
    except ImportError:
        raise RuntimeError("xhtml2pdf is not installed. Run: pip install xhtml2pdf")

    env = Environment(
        loader=FileSystemLoader(os.path.join(_repo_root(), "templates")),
        autoescape=select_autoescape(["html", "xml"]),
    )
    from services.finance.quotations_service import (
        build_quotation_display_columns,
        build_upi_qr_data_uri,
        format_formatted_money,
        list_saved_acc_terms_for_view,
        parse_quotation_tax_config,
        sanitize_rich_notes_html,
    )

    def _pdf_qmoney(value, currency: str = "INR", with_symbol: bool = True, tax_cfg=None) -> str:
        return format_formatted_money(
            value, currency=currency, tax_cfg=tax_cfg, with_symbol=with_symbol
        )

    def _pdf_safe_notes(raw_val) -> str:
        from markupsafe import Markup

        return Markup(sanitize_rich_notes_html(raw_val) or "")

    env.filters["qmoney"] = _pdf_qmoney
    env.filters["safe_notes_html"] = _pdf_safe_notes

    tax_cfg = parse_quotation_tax_config(
        quotation, getattr(settings, "company_state", "") or "", settings=settings
    )
    upi_cfg = tax_cfg.get("upi") or {}
    from_ov = tax_cfg.get("from_override") or {}
    payee = (from_ov.get("name") or getattr(settings, "company_name", "") or "GlassEntials").strip()
    upi_qr_uri = ""
    if upi_cfg.get("show"):
        custom_qr_fname = (upi_cfg.get("qr_image_path") or "").strip()
        if custom_qr_fname and _safe_upload_path("logos", custom_qr_fname):
            upi_qr_uri = f"uploads/logos/{custom_qr_fname}"
        elif upi_cfg.get("upi_id"):
            upi_qr_uri = build_upi_qr_data_uri(
                upi_cfg.get("upi_id") or "",
                payee_name=payee,
                amount=float(quotation.total_amount or 0),
                let_pay_any_amount=bool(upi_cfg.get("let_pay_any_amount", True)),
                currency=tax_cfg.get("currency") or "INR",
            )

    sig_src = ""
    if signature is not None:
        if getattr(signature, "image_path", None) and _safe_upload_path("signatures", signature.image_path):
            sig_src = f"uploads/signatures/{signature.image_path}"
        elif getattr(signature, "pad_data", None):
            sig_src = signature.pad_data

    template = env.get_template("accounts/quotation_pdf.html")
    html_str = template.render(
        quotation=quotation,
        settings=settings,
        term_sections=term_sections,
        acc_quotation_terms=list_saved_acc_terms_for_view(quotation),
        signature=signature,
        sig_src=sig_src,
        upi_qr_uri=upi_qr_uri,
        tax_cfg=tax_cfg,
        display_cols=build_quotation_display_columns(tax_cfg),
    )

    pdf_buffer = io.BytesIO()
    base_url = os.path.join(_repo_root(), "static")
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
