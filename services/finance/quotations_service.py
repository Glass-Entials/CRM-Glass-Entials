"""Shared Quotations domain service: totals, atomic numbering, lifecycle, PDF & invoice conversion."""

from __future__ import annotations

import ast
import datetime
import html as _html
from html.parser import HTMLParser
import json
import os
import re
import uuid
from collections import defaultdict
from typing import Optional

from flask import current_app
from werkzeug.utils import secure_filename

from model import (
    AccAdditionalCharge,
    AccAuditLog,
    AccBankAccount,
    AccClient,
    AccOrganization,
    AccQuotationInvoiceLink,
    AccQuotationTerm,
    AccUpiAccount,
    AccUser,
    ActivityLog,
    Customer,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    Lead,
    Project,
    Quotation,
    QuotationAttachment,
    QuotationCustomField,
    QuotationCustomFieldValue,
    QuotationDocType,
    QuotationItem,
    QuotationSettings,
    QuotationSignature,
    QuotationStatus,
    QuotationTaxSummary,
    QuotationTerm,
    QuotationTermLink,
    db,
)
from services.finance import get_or_create_finance_settings, static_uploads_dir
from services.finance.invoices_service import generate_invoice_number
from utils.number_words import number_to_words
from utils.security import tenant_record_id, validate_upload

IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}
ATTACHMENT_EXTENSIONS = {"pdf", "png", "jpg", "jpeg", "doc", "docx", "xls", "xlsx"}

INDIAN_STATES = (
    "Andaman and Nicobar Islands",
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chandigarh",
    "Chhattisgarh",
    "Dadra and Nagar Haveli and Daman and Diu",
    "Delhi",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jammu and Kashmir",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Ladakh",
    "Lakshadweep",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Puducherry",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
)

# Active ISO 4217 World Currencies: INR first as default, followed alphabetically by ISO code.
# Tuple fields: (code, name, symbol, major_word, minor_word)
WORLD_CURRENCIES = (
    ("INR", "Indian Rupee", "₹", "Rupees", "Paise"),
    ("AED", "UAE Dirham", "AED", "Dirhams", "Fils"),
    ("AFN", "Afghan Afghani", "؋", "Afghanis", "Puls"),
    ("ALL", "Albanian Lek", "L", "Leke", "Qindarka"),
    ("AMD", "Armenian Dram", "֏", "Drams", "Luma"),
    ("ANG", "Netherlands Antillean Guilder", "ƒ", "Guilders", "Cents"),
    ("AOA", "Angolan Kwanza", "Kz", "Kwanzas", "Centimos"),
    ("ARS", "Argentine Peso", "AR$", "Pesos", "Centavos"),
    ("AUD", "Australian Dollar", "A$", "Australian Dollars", "Cents"),
    ("AWG", "Aruban Florin", "ƒ", "Florins", "Cents"),
    ("AZN", "Azerbaijani Manat", "₼", "Manats", "Qepik"),
    ("BAM", "Bosnia-Herzegovina Convertible Mark", "KM", "Convertible Marks", "Fening"),
    ("BBD", "Barbadian Dollar", "Bds$", "Barbadian Dollars", "Cents"),
    ("BDT", "Bangladeshi Taka", "৳", "Taka", "Poisha"),
    ("BGN", "Bulgarian Lev", "лв", "Leva", "Stotinki"),
    ("BHD", "Bahraini Dinar", "BD", "Dinars", "Fils"),
    ("BIF", "Burundian Franc", "FBu", "Francs", "Centimes"),
    ("BMD", "Bermudian Dollar", "BD$", "Bermudian Dollars", "Cents"),
    ("BND", "Brunei Dollar", "B$", "Brunei Dollars", "Sen"),
    ("BOB", "Bolivian Boliviano", "Bs", "Bolivianos", "Centavos"),
    ("BRL", "Brazilian Real", "R$", "Reais", "Centavos"),
    ("BSD", "Bahamian Dollar", "B$", "Bahamian Dollars", "Cents"),
    ("BTN", "Bhutanese Ngultrum", "Nu.", "Ngultrum", "Chhertum"),
    ("BWP", "Botswana Pula", "P", "Pula", "Thebe"),
    ("BYN", "Belarusian Ruble", "Br", "Rubles", "Kapiejki"),
    ("BZD", "Belize Dollar", "BZ$", "Belize Dollars", "Cents"),
    ("CAD", "Canadian Dollar", "C$", "Canadian Dollars", "Cents"),
    ("CDF", "Congolese Franc", "FC", "Francs", "Centimes"),
    ("CHF", "Swiss Franc", "CHF", "Swiss Francs", "Rappen"),
    ("CLP", "Chilean Peso", "CLP$", "Chilean Pesos", "Centavos"),
    ("CNY", "Chinese Yuan", "¥", "Yuan", "Fen"),
    ("COP", "Colombian Peso", "COL$", "Colombian Pesos", "Centavos"),
    ("CRC", "Costa Rican Colon", "₡", "Colones", "Centimos"),
    ("CUP", "Cuban Peso", "$MN", "Cuban Pesos", "Centavos"),
    ("CVE", "Cape Verdean Escudo", "Esc", "Escudos", "Centavos"),
    ("CZK", "Czech Koruna", "Kč", "Koruny", "Halere"),
    ("DJF", "Djiboutian Franc", "Fdj", "Francs", "Centimes"),
    ("DKK", "Danish Krone", "kr", "Kroner", "Ore"),
    ("DOP", "Dominican Peso", "RD$", "Dominican Pesos", "Centavos"),
    ("DZD", "Algerian Dinar", "DA", "Dinars", "Centimes"),
    ("EGP", "Egyptian Pound", "E£", "Egyptian Pounds", "Piastres"),
    ("ERN", "Eritrean Nakfa", "Nfk", "Nakfa", "Cents"),
    ("ETB", "Ethiopian Birr", "Br", "Birr", "Santim"),
    ("EUR", "Euro", "€", "Euros", "Cents"),
    ("FJD", "Fijian Dollar", "FJ$", "Fijian Dollars", "Cents"),
    ("FKP", "Falkland Islands Pound", "FK£", "Pounds", "Pence"),
    ("GBP", "British Pound Sterling", "£", "Pounds", "Pence"),
    ("GEL", "Georgian Lari", "₾", "Lari", "Tetri"),
    ("GGP", "Guernsey Pound", "£", "Pounds", "Pence"),
    ("GHS", "Ghanaian Cedi", "₵", "Cedis", "Pesewas"),
    ("GIP", "Gibraltar Pound", "£", "Pounds", "Pence"),
    ("GMD", "Gambian Dalasi", "D", "Dalasis", "Bututs"),
    ("GNF", "Guinean Franc", "FG", "Francs", "Centimes"),
    ("GTQ", "Guatemalan Quetzal", "Q", "Quetzales", "Centavos"),
    ("GYD", "Guyanese Dollar", "GY$", "Guyanese Dollars", "Cents"),
    ("HKD", "Hong Kong Dollar", "HK$", "Hong Kong Dollars", "Cents"),
    ("HNL", "Honduran Lempira", "L", "Lempiras", "Centavos"),
    ("HTG", "Haitian Gourde", "G", "Gourdes", "Centimes"),
    ("HUF", "Hungarian Forint", "Ft", "Forint", "Filler"),
    ("IDR", "Indonesian Rupiah", "Rp", "Rupiah", "Sen"),
    ("ILS", "Israeli New Shekel", "₪", "Shekels", "Agorot"),
    ("IMP", "Isle of Man Pound", "£", "Pounds", "Pence"),
    ("IQD", "Iraqi Dinar", "IQD", "Dinars", "Fils"),
    ("IRR", "Iranian Rial", "IRR", "Rials", "Dinars"),
    ("ISK", "Icelandic Krona", "kr", "Kronur", "Aurar"),
    ("JEP", "Jersey Pound", "£", "Pounds", "Pence"),
    ("JMD", "Jamaican Dollar", "J$", "Jamaican Dollars", "Cents"),
    ("JOD", "Jordanian Dinar", "JD", "Dinars", "Piastres"),
    ("JPY", "Japanese Yen", "¥", "Yen", "Sen"),
    ("KES", "Kenyan Shilling", "KSh", "Shillings", "Cents"),
    ("KGS", "Kyrgyzstani Som", "с", "Som", "Tyiyn"),
    ("KHR", "Cambodian Riel", "៛", "Riels", "Sen"),
    ("KMF", "Comorian Franc", "CF", "Francs", "Centimes"),
    ("KPW", "North Korean Won", "₩", "Won", "Chon"),
    ("KRW", "South Korean Won", "₩", "Won", "Jeon"),
    ("KWD", "Kuwaiti Dinar", "KD", "Dinars", "Fils"),
    ("KYD", "Cayman Islands Dollar", "CI$", "Cayman Dollars", "Cents"),
    ("KZT", "Kazakhstani Tenge", "₸", "Tenge", "Tiyn"),
    ("LAK", "Lao Kip", "₭", "Kip", "Att"),
    ("LBP", "Lebanese Pound", "L£", "Pounds", "Piastres"),
    ("LKR", "Sri Lankan Rupee", "Rs", "Sri Lankan Rupees", "Cents"),
    ("LRD", "Liberian Dollar", "L$", "Liberian Dollars", "Cents"),
    ("LSL", "Lesotho Loti", "L", "Maloti", "Lisente"),
    ("LYD", "Libyan Dinar", "LD", "Dinars", "Dirhams"),
    ("MAD", "Moroccan Dirham", "MAD", "Dirhams", "Centimes"),
    ("MDL", "Moldovan Leu", "L", "Lei", "Bani"),
    ("MGA", "Malagasy Ariary", "Ar", "Ariary", "Iraimbilanja"),
    ("MKD", "Macedonian Denar", "ден", "Denars", "Deni"),
    ("MMK", "Myanmar Kyat", "K", "Kyat", "Pya"),
    ("MNT", "Mongolian Tugrik", "₮", "Tugriks", "Mongo"),
    ("MOP", "Macanese Pataca", "MOP$", "Patacas", "Avos"),
    ("MRU", "Mauritanian Ouguiya", "UM", "Ouguiya", "Khoums"),
    ("MUR", "Mauritian Rupee", "₨", "Mauritian Rupees", "Cents"),
    ("MVR", "Maldivian Rufiyaa", "Rf", "Rufiyaa", "Laari"),
    ("MWK", "Malawian Kwacha", "MK", "Kwacha", "Tambala"),
    ("MXN", "Mexican Peso", "MX$", "Pesos", "Centavos"),
    ("MYR", "Malaysian Ringgit", "RM", "Ringgit", "Sen"),
    ("MZN", "Mozambican Metical", "MT", "Meticais", "Centavos"),
    ("NAD", "Namibian Dollar", "N$", "Namibian Dollars", "Cents"),
    ("NGN", "Nigerian Naira", "₦", "Naira", "Kobo"),
    ("NIO", "Nicaraguan Cordoba", "C$", "Cordobas", "Centavos"),
    ("NOK", "Norwegian Krone", "kr", "Kroner", "Ore"),
    ("NPR", "Nepalese Rupee", "रू", "Nepalese Rupees", "Paisa"),
    ("NZD", "New Zealand Dollar", "NZ$", "New Zealand Dollars", "Cents"),
    ("OMR", "Omani Rial", "OMR", "Rials", "Baisa"),
    ("PAB", "Panamanian Balboa", "B/.", "Balboas", "Centesimos"),
    ("PEN", "Peruvian Sol", "S/", "Soles", "Centimos"),
    ("PGK", "Papua New Guinean Kina", "K", "Kina", "Toea"),
    ("PHP", "Philippine Peso", "₱", "Pesos", "Centavos"),
    ("PKR", "Pakistani Rupee", "Rs", "Pakistani Rupees", "Paisa"),
    ("PLN", "Polish Zloty", "zł", "Zlotych", "Groszy"),
    ("PYG", "Paraguayan Guarani", "₲", "Guaranies", "Centimos"),
    ("QAR", "Qatari Riyal", "QR", "Riyals", "Dirhams"),
    ("RON", "Romanian Leu", "lei", "Lei", "Bani"),
    ("RSD", "Serbian Dinar", "RSD", "Dinars", "Para"),
    ("RUB", "Russian Ruble", "₽", "Rubles", "Kopecks"),
    ("RWF", "Rwandan Franc", "FRw", "Francs", "Centimes"),
    ("SAR", "Saudi Riyal", "SAR", "Riyals", "Halalas"),
    ("SBD", "Solomon Islands Dollar", "SI$", "Dollars", "Cents"),
    ("SCR", "Seychellois Rupee", "SR", "Seychellois Rupees", "Cents"),
    ("SDG", "Sudanese Pound", "SDG", "Pounds", "Piastres"),
    ("SEK", "Swedish Krona", "kr", "Kronor", "Ore"),
    ("SGD", "Singapore Dollar", "S$", "Singapore Dollars", "Cents"),
    ("SHP", "Saint Helena Pound", "£", "Pounds", "Pence"),
    ("SLE", "Sierra Leonean Leone", "Le", "Leones", "Cents"),
    ("SOS", "Somali Shilling", "Sh", "Shillings", "Cents"),
    ("SRD", "Surinamese Dollar", "SRD", "Dollars", "Cents"),
    ("SSP", "South Sudanese Pound", "SSP", "Pounds", "Piastres"),
    ("STN", "Sao Tome and Principe Dobra", "Db", "Dobras", "Centimos"),
    ("SYP", "Syrian Pound", "SYP", "Pounds", "Piastres"),
    ("SZL", "Eswatini Lilangeni", "E", "Emalangeni", "Cents"),
    ("THB", "Thai Baht", "฿", "Baht", "Satang"),
    ("TJS", "Tajikistani Somoni", "SM", "Somoni", "Dirams"),
    ("TMT", "Turkmenistani Manat", "m", "Manat", "Tenge"),
    ("TND", "Tunisian Dinar", "DT", "Dinars", "Millimes"),
    ("TOP", "Tongan Pa'anga", "T$", "Pa'anga", "Seniti"),
    ("TRY", "Turkish Lira", "₺", "Turkish Lira", "Kurus"),
    ("TTD", "Trinidad and Tobago Dollar", "TT$", "Dollars", "Cents"),
    ("TWD", "New Taiwan Dollar", "NT$", "New Taiwan Dollars", "Cents"),
    ("TZS", "Tanzanian Shilling", "TSh", "Shillings", "Cents"),
    ("UAH", "Ukrainian Hryvnia", "₴", "Hryvnias", "Kopiykas"),
    ("UGX", "Ugandan Shilling", "USh", "Shillings", "Cents"),
    ("USD", "US Dollar", "$", "Dollars", "Cents"),
    ("UYU", "Uruguayan Peso", "$U", "Pesos", "Centesimos"),
    ("UZS", "Uzbekistani Som", "so'm", "Som", "Tiyin"),
    ("VES", "Venezuelan Bolivar", "Bs.S", "Bolivares", "Centimos"),
    ("VND", "Vietnamese Dong", "₫", "Dong", "Hao"),
    ("VUV", "Vanuatu Vatu", "VT", "Vatu", "Centimes"),
    ("WST", "Samoan Tala", "WS$", "Tala", "Sene"),
    ("XAF", "Central African CFA Franc", "FCFA", "CFA Francs", "Centimes"),
    ("XCD", "East Caribbean Dollar", "EC$", "East Caribbean Dollars", "Cents"),
    ("XCG", "Caribbean Guilder", "Cg", "Guilders", "Cents"),
    ("XOF", "West African CFA Franc", "CFA", "CFA Francs", "Centimes"),
    ("XPF", "CFP Franc", "₣", "CFP Francs", "Centimes"),
    ("YER", "Yemeni Rial", "﷼", "Rials", "Fils"),
    ("ZAR", "South African Rand", "R", "Rand", "Cents"),
    ("ZMW", "Zambian Kwacha", "ZK", "Kwacha", "Ngwee"),
    ("ZWG", "Zimbabwe Gold", "ZiG", "Zimbabwe Gold", "Cents"),
)

WORLD_CURRENCY_MAP = {
    code: {
        "code": code,
        "name": name,
        "symbol": symbol,
        "major": major,
        "minor": minor,
    }
    for code, name, symbol, major, minor in WORLD_CURRENCIES
}


def get_currency_meta(code: Optional[str]) -> dict:
    """Return metadata dict for an ISO 4217 currency code, defaulting to INR."""
    norm = str(code or "INR").strip().upper()[:10] or "INR"
    return dict(WORLD_CURRENCY_MAP.get(norm) or WORLD_CURRENCY_MAP["INR"])


def format_currency_in_words(amount: float, currency_code: Optional[str] = "INR") -> str:
    """Convert an amount to words using Indian system for INR or international scale for other currencies."""
    meta = get_currency_meta(currency_code)
    if meta["code"] == "INR":
        return number_to_words(float(amount or 0.0))

    from utils.number_words import _three_digits, _two_digits

    val = round(max(0.0, float(amount or 0.0)), 2)
    whole = int(val)
    minor_val = int(round((val - whole) * 100))
    if minor_val >= 100:
        whole += 1
        minor_val -= 100

    if whole == 0 and minor_val == 0:
        return f"Zero {meta['major']} Only"

    def _intl_words(n: int) -> str:
        if n == 0:
            return "Zero"
        scales = ("", "Thousand", "Million", "Billion", "Trillion")
        parts = []
        idx = 0
        while n > 0 and idx < len(scales):
            chunk = n % 1000
            if chunk:
                chunk_txt = _three_digits(chunk)
                if scales[idx]:
                    chunk_txt = f"{chunk_txt} {scales[idx]}"
                parts.insert(0, chunk_txt)
            n //= 1000
            idx += 1
        return " ".join(parts).strip()

    out = f"{meta['major']} {_intl_words(whole)}" if whole > 0 else ""
    if minor_val > 0:
        minor_txt = f"{_two_digits(minor_val)} {meta['minor']}"
        out = f"{out} and {minor_txt}" if out else minor_txt
    return f"{out} Only"


NUMBER_FORMAT_LOCALES = (
    ("en-IN", "India - English (Lakhs · 1,23,45,679)"),
    ("en-US", "United States - English (Millions · 12,345,679)"),
    ("en-GB", "United Kingdom - English (12,345,679)"),
    ("en-AE", "United Arab Emirates - English (12,345,679)"),
    ("en-SG", "Singapore - English (12,345,679)"),
    ("en-AU", "Australia - English (12,345,679)"),
    ("en-CA", "Canada - English (12,345,679)"),
    ("de-DE", "Germany / Eurozone (12.345.679,00)"),
    ("fr-FR", "France (12 345 679,00)"),
    ("de-CH", "Switzerland (12'345'679.00)"),
    ("es-ES", "Spain (12.345.679,00)"),
    ("pt-BR", "Brazil (12.345.679,00)"),
    ("ja-JP", "Japan (12,345,679)"),
    ("zh-CN", "China (12,345,679)"),
    ("en-ZA", "South Africa (12 345 679.00)"),
)

ALLOWED_NUMBER_FORMATS = {code for code, _label in NUMBER_FORMAT_LOCALES}


def _group_indian_digits(int_str: str) -> str:
    if len(int_str) <= 3:
        return int_str
    last3 = int_str[-3:]
    rest = int_str[:-3]
    groups = []
    while len(rest) > 2:
        groups.insert(0, rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.insert(0, rest)
    return ",".join(groups) + "," + last3


def _group_std_digits(int_str: str, sep: str = ",") -> str:
    if len(int_str) <= 3:
        return int_str
    parts = []
    while len(int_str) > 3:
        parts.insert(0, int_str[-3:])
        int_str = int_str[:-3]
    if int_str:
        parts.insert(0, int_str)
    return sep.join(parts)


def format_formatted_money(
    value,
    currency: Optional[str] = "INR",
    tax_cfg: Optional[dict] = None,
    with_symbol: bool = True,
) -> str:
    """Format monetary value respecting number system locale, decimal digits, and custom symbol."""
    cfg = tax_cfg if isinstance(tax_cfg, dict) else {}
    cur_code = currency or cfg.get("currency") or "INR"
    meta = get_currency_meta(cur_code)
    custom_sym = str(cfg.get("custom_currency_symbol") or "").strip()[:16]
    sym = custom_sym or meta["symbol"]
    num_fmt = str(cfg.get("number_format") or "en-IN").strip()
    if num_fmt not in ALLOWED_NUMBER_FORMATS:
        num_fmt = "en-IN"
    dec_mode = str(cfg.get("decimal_mode") or "default").strip().lower()
    if dec_mode in ("0", "1", "2", "3", "4"):
        decimals = int(dec_mode)
    else:
        decimals = 2

    if isinstance(value, str):
        value = value.replace(",", "").strip()
    try:
        val = float(value or 0.0)
    except (TypeError, ValueError):
        val = 0.0

    neg = val < 0
    raw = f"{abs(val):.{decimals}f}"
    if "." in raw:
        int_part, dec_part = raw.split(".", 1)
    else:
        int_part, dec_part = raw, ""

    if num_fmt == "en-IN":
        grouped = _group_indian_digits(int_part)
        dec_sep = "."
    elif num_fmt in ("de-DE", "es-ES", "pt-BR"):
        grouped = _group_std_digits(int_part, ".")
        dec_sep = ","
    elif num_fmt in ("fr-FR", "en-ZA"):
        grouped = _group_std_digits(int_part, " ")
        dec_sep = "," if num_fmt == "fr-FR" else "."
    elif num_fmt == "de-CH":
        grouped = _group_std_digits(int_part, "'")
        dec_sep = "."
    else:
        grouped = _group_std_digits(int_part, ",")
        dec_sep = "."

    num_str = f"{grouped}{dec_sep}{dec_part}" if decimals > 0 and dec_part else grouped
    if not with_symbol:
        return f"{'-' if neg else ''}{num_str}"
    sep = " " if (len(sym) > 1 and sym.replace(".", "").isalpha()) else ""
    return f"{'-' if neg else ''}{sym}{sep}{num_str}"


DEFAULT_ADVANCED_OPTIONS = {
    "hsn_view": "default",
    "unit_display": "separate",
    "tax_summary_mode": "show",
    "hide_pos": False,
    "show_hsn_summary": False,
    "orig_item_images": False,
    "thumbs_separate_col": False,
    "desc_full_width": False,
    "hide_group_subtotal": False,
    "show_sku": False,
    "show_serial_nos": False,
    "show_batch_details": False,
}

GOODS_COLUMN_TYPES = ("TEXT", "NUMBER", "DATE", "CURRENCY", "FORMULA")

DEFAULT_GOODS_COLUMNS = (
    {"key": "desc", "label": "Description of Goods", "type": "TEXT", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": True},
    {"key": "w", "label": "Width", "type": "NUMBER", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "h", "label": "Height", "type": "NUMBER", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "carea", "label": "Chargeable Area", "type": "FORMULA", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "qty", "label": "Quantity", "type": "NUMBER", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "gst", "label": "GST Rate", "type": "NUMBER", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "cunit", "label": "Charged Unit", "type": "FORMULA", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "unit", "label": "Unit", "type": "TEXT", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "uom", "label": "Unit of Measure", "type": "TEXT", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "hsn", "label": "HSN/SAC", "type": "TEXT", "visible": False, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "disc", "label": "Discount", "type": "CURRENCY", "visible": False, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "rate", "label": "Rate", "type": "CURRENCY", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "amt", "label": "Amount", "type": "FORMULA", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": False},
    {"key": "tot", "label": "Total", "type": "FORMULA", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": False},
)

BUILTIN_GOODS_COLUMN_MAP = {c["key"]: c for c in DEFAULT_GOODS_COLUMNS}


def default_goods_columns() -> list[dict]:
    """Return a fresh mutable list of default Goods table column definitions."""
    return [dict(c) for c in DEFAULT_GOODS_COLUMNS]


def clean_goods_columns_schema(raw_list) -> list[dict]:
    """Validate and normalize customizable Goods table columns, keeping built-in integrity."""
    if not isinstance(raw_list, list) or not raw_list:
        return default_goods_columns()

    out = []
    seen_keys = set()
    for idx, entry in enumerate(raw_list[:35]):
        if not isinstance(entry, dict):
            continue
        raw_key = str(entry.get("key") or "").strip()
        key = re.sub(r"[^a-zA-Z0-9_]", "", raw_key)[:40]
        if not key or key in seen_keys:
            continue
        builtin = BUILTIN_GOODS_COLUMN_MAP.get(key)
        is_custom = builtin is None
        if is_custom and not key.startswith("col_"):
            key = f"col_{key}"[:40]
            if key in seen_keys:
                continue

        default_lbl = builtin["label"] if builtin else f"Column {idx + 1}"
        lbl = str(entry.get("label") or "").strip()[:60] or default_lbl
        pinned = bool(builtin and builtin.get("pinned"))
        if pinned:
            col_type = builtin["type"]
        else:
            default_t = builtin["type"] if builtin else "TEXT"
            t_up = str(entry.get("type") or default_t).strip().upper()
            col_type = t_up if t_up in GOODS_COLUMN_TYPES else default_t

        visible = True if pinned else bool(entry.get("visible", True))
        private = False if pinned else bool(entry.get("private", False))
        formula = ""
        if col_type == "FORMULA" and not pinned:
            formula = str(entry.get("formula") or "").strip()[:160]

        seen_keys.add(key)
        out.append(
            {
                "key": key,
                "label": lbl,
                "type": col_type,
                "visible": visible,
                "private": private,
                "is_custom": is_custom,
                "formula": formula,
                "pinned": pinned,
            }
        )

    if "desc" not in seen_keys:
        out.insert(0, dict(BUILTIN_GOODS_COLUMN_MAP["desc"]))

    return out


def build_quotation_display_columns(tax_cfg: Optional[dict]) -> list[dict]:
    """Return ordered list of visible, non-private columns for Client View and PDF."""
    cfg = tax_cfg if isinstance(tax_cfg, dict) else {}
    schema = clean_goods_columns_schema(cfg.get("columns_schema"))
    return [
        dict(col)
        for col in schema
        if col.get("visible", True) and not col.get("private", False)
    ]


def _safe_eval_formula(expr: str, row_vars: dict[str, float], _depth: int = 0) -> float:
    """Safely evaluate basic arithmetic formulas (+, -, *, /, %) against numeric variables."""
    if not expr or _depth > 20:
        return 0.0
    try:
        tree = ast.parse(expr.strip()[:160], mode="eval")
    except SyntaxError:
        return 0.0

    def _eval(node, depth: int) -> float:
        if depth > 20:
            raise ValueError("Formula too deep")
        if isinstance(node, ast.Expression):
            return _eval(node.body, depth + 1)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return float(node.value)
        if isinstance(node, ast.Name):
            return float(row_vars.get(node.id.lower(), 0.0))
        if isinstance(node, ast.UnaryOp):
            operand = _eval(node.operand, depth + 1)
            if isinstance(node.op, ast.UAdd):
                return +operand
            if isinstance(node.op, ast.USub):
                return -operand
            raise ValueError("Unsupported unary operator")
        if isinstance(node, ast.BinOp):
            left = _eval(node.left, depth + 1)
            right = _eval(node.right, depth + 1)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right if right != 0 else 0.0
            if isinstance(node.op, ast.Mod):
                return left % right if right != 0 else 0.0
            raise ValueError("Unsupported binary operator")
        raise ValueError("Unsupported formula syntax")

    try:
        val = _eval(tree, 0)
        if not (val == val and abs(val) != float("inf")):
            return 0.0
        return float(val)
    except Exception:
        return 0.0


_SAFE_NOTE_TAGS = frozenset(
    {"b", "strong", "i", "em", "u", "s", "strike", "del", "p", "br", "div", "hr", "blockquote", "ul", "ol", "li", "a"}
)
_VOID_NOTE_TAGS = frozenset({"br", "hr"})


class _RichNotesSanitizer(HTMLParser):
    """Allowlist HTML sanitizer for Quotation Additional Notes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0
        self._plain_chunks: list[str] = []
        self._has_hr = False

    def handle_starttag(self, tag: str, attrs) -> None:
        t = (tag or "").lower()
        if t in ("script", "style"):
            self._skip_depth += 1
            return
        if self._skip_depth > 0 or t not in _SAFE_NOTE_TAGS:
            return
        if t == "hr":
            self._has_hr = True
        if t == "a":
            href = ""
            for k, v in attrs:
                if (k or "").lower() == "href" and v:
                    candidate = v.strip()
                    low = candidate.lower()
                    if low.startswith(("http://", "https://", "mailto:")):
                        href = candidate
                    elif "://" not in candidate and not low.startswith(("javascript:", "data:", "vbscript:")):
                        href = "https://" + candidate.lstrip("/")
                    break
            if href:
                self.parts.append(
                    f'<a href="{_html.escape(href, quote=True)}" target="_blank" rel="noopener noreferrer">'
                )
            else:
                self.parts.append("<a>")
            return
        self.parts.append(f"<{t}>")

    def handle_startendtag(self, tag: str, attrs) -> None:
        t = (tag or "").lower()
        if self._skip_depth > 0 or t not in _VOID_NOTE_TAGS:
            return
        if t == "hr":
            self._has_hr = True
        self.parts.append(f"<{t}>")

    def handle_endtag(self, tag: str) -> None:
        t = (tag or "").lower()
        if t in ("script", "style"):
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth > 0 or t not in _SAFE_NOTE_TAGS or t in _VOID_NOTE_TAGS:
            return
        self.parts.append(f"</{t}>")

    def handle_data(self, data: str) -> None:
        if self._skip_depth > 0 or not data:
            return
        self.parts.append(_html.escape(data, quote=False))
        self._plain_chunks.append(data)


def sanitize_rich_notes_html(raw_value: Optional[str], *, max_chars: int = 10000) -> Optional[str]:
    """Sanitize rich HTML or plain text notes, returning None if visually empty."""
    raw = str(raw_value or "").strip()
    if not raw:
        return None
    if "<" not in raw and ">" not in raw:
        trimmed = raw[:max_chars]
        return trimmed or None
    parser = _RichNotesSanitizer()
    parser.feed(raw)
    parser.close()
    plain_text = "".join(parser._plain_chunks).replace("\xa0", " ").strip()
    if not plain_text and not parser._has_hr:
        return None
    return "".join(parser.parts) or None


def serialize_bank_account(row: AccBankAccount) -> dict:
    return {
        "id": int(row.id),
        "bank_name": row.bank_name or "",
        "account_number": row.account_number or "",
        "ifsc_code": row.ifsc_code or "",
        "branch": row.branch or "",
        "beneficiary_name": row.beneficiary_name or "",
        "account_type": row.account_type or "Current",
        "is_default": bool(row.is_default),
    }


def serialize_upi_account(row: AccUpiAccount) -> dict:
    return {
        "id": int(row.id),
        "upi_id": row.upi_id or "",
        "label": row.label or "",
        "let_pay_any_amount": bool(row.let_pay_any_amount),
        "is_default": bool(row.is_default),
    }


def serialize_additional_charge(row: AccAdditionalCharge) -> dict:
    """Return a JSON-serializable representation of an Additional Charge Service."""
    return {
        "id": int(row.id),
        "name": row.name or "",
        "default_amount": float(row.default_amount or 0.0),
        "unit_type": "percent" if str(row.unit_type or "flat").lower() == "percent" else "flat",
        "sac_hsn_code": row.sac_hsn_code or "",
        "gst_rate": float(row.gst_rate or 0.0),
    }


def list_org_additional_charges(acc_org_id: int) -> list[dict]:
    """Return active, non-deleted saved Additional Charge Services for an organization."""
    from sqlalchemy.exc import SQLAlchemyError

    try:
        rows = (
            AccAdditionalCharge.query.filter_by(
                acc_organization_id=int(acc_org_id),
                is_active=True,
                is_deleted=False,
            )
            .order_by(AccAdditionalCharge.name.asc(), AccAdditionalCharge.id.asc())
            .all()
        )
        return [serialize_additional_charge(r) for r in rows]
    except SQLAlchemyError:
        db.session.rollback()
        return []


def soft_delete_acc_record(row, deleted_by_acc_user_id: Optional[int] = None, deactivate: bool = True) -> None:
    """Apply uniform soft-delete fields to an Accounts-owned model row."""
    now = datetime.datetime.utcnow()
    if hasattr(row, "is_deleted"):
        row.is_deleted = True
    if deactivate and hasattr(row, "is_active"):
        row.is_active = False
    if hasattr(row, "is_default"):
        row.is_default = False
    if hasattr(row, "deleted_at"):
        row.deleted_at = now
    if hasattr(row, "deleted_by_acc_user_id") and deleted_by_acc_user_id is not None:
        row.deleted_by_acc_user_id = int(deleted_by_acc_user_id)


def soft_delete_finance_record(
    row,
    *,
    deleted_by_emp_id: Optional[int] = None,
    deleted_by_acc_user_id: Optional[int] = None,
    deactivate: bool = False,
) -> None:
    """Apply uniform soft-delete metadata (`is_deleted`, `deleted_at`, actor) on Finance models."""
    now = datetime.datetime.utcnow()
    if hasattr(row, "is_deleted"):
        row.is_deleted = True
    if deactivate and hasattr(row, "is_active"):
        row.is_active = False
    if hasattr(row, "deleted_at"):
        row.deleted_at = now
    if hasattr(row, "deleted_by") and deleted_by_emp_id is not None:
        row.deleted_by = int(deleted_by_emp_id)
    if hasattr(row, "deleted_by_acc_user_id") and deleted_by_acc_user_id is not None:
        row.deleted_by_acc_user_id = int(deleted_by_acc_user_id)


def _soft_delete_quotation_children(model_cls, quotation: Quotation, rel_attr: str) -> None:
    """Soft-delete active child rows for `quotation` when rewriting items/taxes/links/signatures."""
    now = datetime.datetime.utcnow()
    model_cls.query.filter(
        model_cls.quotation_id == quotation.id,
        model_cls.is_deleted.isnot(True),
    ).update({"is_deleted": True, "deleted_at": now}, synchronize_session="fetch")
    if rel_attr in quotation.__dict__:
        db.session.expire(quotation, [rel_attr])


def list_org_payment_accounts(acc_org_id: int, settings=None) -> tuple[list[dict], list[dict]]:
    """Return active, non-deleted saved bank accounts and UPI IDs for an Accounts organization."""
    bank_rows = (
        AccBankAccount.query.filter_by(
            acc_organization_id=int(acc_org_id), is_active=True, is_deleted=False
        )
        .order_by(AccBankAccount.is_default.desc(), AccBankAccount.id.asc())
        .all()
    )
    upi_rows = (
        AccUpiAccount.query.filter_by(
            acc_organization_id=int(acc_org_id), is_active=True, is_deleted=False
        )
        .order_by(AccUpiAccount.is_default.desc(), AccUpiAccount.id.asc())
        .all()
    )
    banks = [serialize_bank_account(r) for r in bank_rows]
    upis = [serialize_upi_account(r) for r in upi_rows]
    return banks, upis


def sync_default_bank_to_settings(settings, bank_row: Optional[AccBankAccount]) -> None:
    """Keep legacy QuotationSettings bank fields synchronized with the primary AccBankAccount."""
    if not settings or not bank_row:
        return
    settings.bank_name = bank_row.bank_name or None
    settings.bank_account_no = bank_row.account_number or None
    settings.bank_ifsc = bank_row.ifsc_code or None
    settings.bank_branch = bank_row.branch or None
    settings.beneficiary_name = bank_row.beneficiary_name or None
    settings.show_bank_details_on_pdf = True


def get_org_quotation_branding_defaults(
    crm_org_id: Optional[int],
    *,
    acc_org=None,
    settings=None,
) -> dict:
    """Return persistent org branding defaults (Finance Settings banner/logo first, then latest quote uploads)."""
    out = {"banner_path": "", "logo_path": "", "upi_qr_image_path": ""}
    if not crm_org_id and acc_org is None and settings is None:
        return out
    logos_dir = os.path.realpath(static_uploads_dir("logos"))

    def _valid_logo_file(fname: str) -> str:
        clean = str(fname or "").strip()
        if not clean or ".." in clean or "/" in clean or "\\" in clean:
            return ""
        cand = os.path.realpath(os.path.join(logos_dir, clean))
        if not (cand == logos_dir or cand.startswith(logos_dir + os.sep)):
            return ""
        return clean if os.path.isfile(cand) else ""

    settings_banner = _valid_logo_file(getattr(settings, "company_logo", "") or "")
    settings_logo = _valid_logo_file(getattr(acc_org, "logo_filename", "") or "")

    banner_decided = False
    logo_decided = False
    qr_decided = False

    if settings_banner and settings_banner.startswith(("banner_", "qbanner_")):
        out["banner_path"] = settings_banner
        banner_decided = True
    if settings_logo:
        out["logo_path"] = settings_logo
        logo_decided = True

    if crm_org_id:
        rows = (
            Quotation.query.filter_by(organization_id=int(crm_org_id), is_deleted=False)
            .order_by(Quotation.id.desc())
            .limit(20)
            .all()
        )
        for row in rows:
            raw = getattr(row, "additional_info", None)
            if not raw or not isinstance(raw, str) or not raw.strip().startswith("{"):
                continue
            try:
                parsed = json.loads(raw)
            except (ValueError, TypeError):
                continue
            if not isinstance(parsed, dict):
                continue

            if not banner_decided:
                bp = _valid_logo_file(parsed.get("banner_path") or "")
                if parsed.get("hide_banner") and not bp:
                    banner_decided = True
                elif bp and not parsed.get("hide_banner"):
                    out["banner_path"] = bp
                    banner_decided = True

            if not logo_decided:
                lp = _valid_logo_file(parsed.get("logo_path") or "")
                if parsed.get("hide_logo") and not lp:
                    logo_decided = True
                elif lp and not parsed.get("hide_logo"):
                    out["logo_path"] = lp
                    logo_decided = True

            if not qr_decided:
                upi_blk = parsed.get("upi") if isinstance(parsed.get("upi"), dict) else {}
                if "qr_image_path" in upi_blk:
                    qp = _valid_logo_file(upi_blk.get("qr_image_path") or "")
                    if qp:
                        out["upi_qr_image_path"] = qp
                    qr_decided = True

            if banner_decided and logo_decided and qr_decided:
                break

    if not out["banner_path"] and not banner_decided and settings_banner:
        out["banner_path"] = settings_banner
    return out


def parse_quotation_tax_config(
    source=None,
    default_state: str = "",
    settings=None,
    default_bank: Optional[dict] = None,
    default_upi: Optional[dict] = None,
    default_branding: Optional[dict] = None,
) -> dict:
    """Parse structured tax & Refrens studio metadata stored in Quotation.additional_info JSON."""
    has_default_bank = bool(
        default_bank and (default_bank.get("bank_name") or default_bank.get("account_number"))
    )
    has_default_upi = bool(default_upi and default_upi.get("upi_id"))
    def_brand = default_branding or {}
    def_banner = str(def_brand.get("banner_path") or "").strip()[:200]
    def_logo = str(def_brand.get("logo_path") or "").strip()[:200]
    def_qr = str(def_brand.get("upi_qr_image_path") or "").strip()[:200]
    bank_show_default = has_default_bank
    defaults = {
        "currency": "INR",
        "currency_symbol": "₹",
        "currency_name": "Indian Rupee",
        "number_format": "en-IN",
        "decimal_mode": "default",
        "decimals": 2,
        "round_quantity": False,
        "round_rate": False,
        "custom_currency_symbol": "",
        "tax_type": "GST (India)",
        "place_of_supply": (default_state or "").strip() or "Gujarat",
        "cess_rate": 0.0,
        "cess_amount": 0.0,
        "reverse_charge": False,
        "is_configured": False,
        "subtitle": "",
        "hide_banner": False,
        "banner_path": def_banner,
        "hide_logo": False,
        "logo_path": def_logo,
        "custom_header_fields": [],
        "from_override": {},
        "client_override": {},
        "shipping": {"enabled": False, "ship_to_name": "", "address": "", "city": "", "state": ""},
        "bank": {
            "acc_bank_account_id": default_bank.get("id") if default_bank else None,
            "show": bank_show_default,
            "bank_name": (default_bank.get("bank_name") if default_bank else "") or "",
            "account_no": (default_bank.get("account_number") if default_bank else "") or "",
            "ifsc": (default_bank.get("ifsc_code") if default_bank else "") or "",
            "branch": (default_bank.get("branch") if default_bank else "") or "",
            "beneficiary": (default_bank.get("beneficiary_name") if default_bank else "") or "",
            "account_type": (default_bank.get("account_type") if default_bank else "Current") or "Current",
        },
        "upi": {
            "acc_upi_account_id": default_upi.get("id") if default_upi else None,
            "show": has_default_upi or bool(def_qr),
            "upi_id": (default_upi.get("upi_id") if default_upi else "") or "",
            "label": (default_upi.get("label") if default_upi else "") or "",
            "let_pay_any_amount": bool(default_upi.get("let_pay_any_amount", True)) if default_upi else True,
            "qr_image_path": def_qr,
        },
        "summary_visible": True,
        "summary_custom_fields": [],
        "additional_charges_items": [],
        "words_visible": True,
        "signature_visible": bool(getattr(settings, "show_signature_on_pdf", True)) if settings else True,
        "signature_mode": "Simple",
        "contact": {
            "show": True,
            "prefix": "For any enquiry, reach out via",
            "dial_code": "+91",
            "email": (getattr(settings, "company_email", "") or "") if settings else "",
            "phone": (getattr(settings, "company_phone", "") or "") if settings else "",
        },
        "extra_info_items": [],
        "advanced": dict(DEFAULT_ADVANCED_OPTIONS),
        "columns_schema": default_goods_columns(),
        "area_formula": "standard",
        "item_custom_rows": [],
        "deleted_attachment_ids": [],
    }
    raw = source.additional_info if hasattr(source, "additional_info") else source
    if not raw or not isinstance(raw, str):
        return defaults
    raw_s = raw.strip()
    if not raw_s.startswith("{"):
        return defaults
    try:
        parsed = json.loads(raw_s)
    except (ValueError, TypeError):
        return defaults
    if not isinstance(parsed, dict):
        return defaults

    cur_meta = get_currency_meta(parsed.get("currency"))
    num_fmt = str(parsed.get("number_format") or "en-IN").strip()
    if num_fmt not in ALLOWED_NUMBER_FORMATS:
        num_fmt = "en-IN"
    dec_mode = str(parsed.get("decimal_mode") or "default").strip().lower()
    if dec_mode not in ("default", "0", "1", "2", "3", "4"):
        dec_mode = "default"
    eff_dec = 2 if dec_mode == "default" else int(dec_mode)
    custom_sym = str(parsed.get("custom_currency_symbol") or "").strip()[:16]
    tax_type = str(parsed.get("tax_type") or "GST (India)").strip()[:40] or "GST (India)"
    pos = str(parsed.get("place_of_supply") or defaults["place_of_supply"]).strip()[:80]
    try:
        cess_rate = max(0.0, float(parsed.get("cess_rate") or 0))
    except (ValueError, TypeError):
        cess_rate = 0.0
    try:
        cess_amount = max(0.0, float(parsed.get("cess_amount") or 0))
    except (ValueError, TypeError):
        cess_amount = 0.0

    def _clean_kv_list(val):
        out = []
        if isinstance(val, list):
            for entry in val[:20]:
                if isinstance(entry, dict):
                    lbl = str(entry.get("label") or "").strip()[:80]
                    v = str(entry.get("value") or "").strip()[:300]
                    if lbl or v:
                        out.append({"label": lbl, "value": v})
        return out

    def _clean_dict(val, keys):
        out = {}
        src = val if isinstance(val, dict) else {}
        for k in keys:
            out[k] = str(src.get(k) or "").strip()[:240]
        return out

    bank_in = parsed.get("bank") if isinstance(parsed.get("bank"), dict) else {}
    upi_in = parsed.get("upi") if isinstance(parsed.get("upi"), dict) else {}
    ship_in = parsed.get("shipping") if isinstance(parsed.get("shipping"), dict) else {}
    contact_in = parsed.get("contact") if isinstance(parsed.get("contact"), dict) else {}
    adv_in = parsed.get("advanced") if isinstance(parsed.get("advanced"), dict) else {}

    adv_merged = dict(DEFAULT_ADVANCED_OPTIONS)
    for k, dv in DEFAULT_ADVANCED_OPTIONS.items():
        if k in adv_in:
            adv_merged[k] = bool(adv_in[k]) if isinstance(dv, bool) else str(adv_in[k] or dv)[:40]

    columns_schema = clean_goods_columns_schema(parsed.get("columns_schema"))
    raw_area_formula = str(parsed.get("area_formula") or "standard").strip()
    area_formula = raw_area_formula if raw_area_formula in ("standard", "minimal_1", "round_05") else "standard"
    raw_custom_rows = parsed.get("item_custom_rows")
    item_custom_rows = []
    if isinstance(raw_custom_rows, list):
        for r_dict in raw_custom_rows[:200]:
            if isinstance(r_dict, dict):
                cleaned_row = {}
                for rk, rv in list(r_dict.items())[:30]:
                    sk = re.sub(r"[^a-zA-Z0-9_]", "", str(rk or ""))[:40]
                    if sk:
                        cleaned_row[sk] = str(rv if rv is not None else "")[:300]
                item_custom_rows.append(cleaned_row)
            else:
                item_custom_rows.append({})

    raw_chg_items = parsed.get("additional_charges_items")
    cleaned_chg_items = []
    if isinstance(raw_chg_items, list):
        for entry in raw_chg_items[:50]:
            if isinstance(entry, dict):
                lbl = str(entry.get("label") or "").strip()[:120] or "Extra Charges"
                try:
                    val = max(0.0, float(entry.get("value") or 0))
                except (ValueError, TypeError):
                    val = 0.0
                utype = "percent" if str(entry.get("unit_type") or "flat").strip().lower() == "percent" else "flat"
                try:
                    amt = max(0.0, float(entry.get("amount") if entry.get("amount") is not None else val))
                except (ValueError, TypeError):
                    amt = val
                raw_sid = entry.get("service_id")
                sid = int(raw_sid) if raw_sid is not None and str(raw_sid).strip().isdigit() else None
                sac_c = str(entry.get("sac_code") or "").strip()[:30]
                raw_gr = entry.get("gst_rate")
                gst_r = None
                if raw_gr is not None and str(raw_gr).strip() != "":
                    try:
                        gst_r = max(0.0, float(raw_gr))
                    except (ValueError, TypeError):
                        gst_r = None
                try:
                    gst_a = max(0.0, float(entry.get("gst_amount") or 0.0))
                except (ValueError, TypeError):
                    gst_a = 0.0
                item_dict = {
                    "label": lbl,
                    "value": val,
                    "unit_type": utype,
                    "amount": amt,
                    "taxable": bool(entry.get("taxable")),
                }
                if sid is not None:
                    item_dict["service_id"] = sid
                if sac_c:
                    item_dict["sac_code"] = sac_c
                if gst_r is not None:
                    item_dict["gst_rate"] = gst_r
                    item_dict["gst_amount"] = gst_a
                cleaned_chg_items.append(item_dict)
    elif "additional_charges_items" not in parsed and hasattr(source, "additional_charges"):
        legacy_amt = float(getattr(source, "additional_charges", 0) or 0)
        if legacy_amt > 0:
            cleaned_chg_items.append(
                {
                    "label": str(getattr(source, "additional_charges_label", "") or "").strip()[:120] or "Extra Charges",
                    "value": legacy_amt,
                    "unit_type": "flat",
                    "amount": legacy_amt,
                    "taxable": bool(getattr(source, "additional_charges_taxable", False)),
                }
            )

    return {
        "currency": cur_meta["code"],
        "currency_symbol": custom_sym or cur_meta["symbol"],
        "currency_name": cur_meta["name"],
        "number_format": num_fmt,
        "decimal_mode": dec_mode,
        "decimals": eff_dec,
        "round_quantity": bool(parsed.get("round_quantity")),
        "round_rate": bool(parsed.get("round_rate")),
        "custom_currency_symbol": custom_sym,
        "tax_type": tax_type,
        "place_of_supply": pos,
        "cess_rate": cess_rate,
        "cess_amount": cess_amount,
        "reverse_charge": bool(parsed.get("reverse_charge")),
        "is_configured": True,
        "subtitle": str(parsed.get("subtitle") or "").strip()[:200],
        "hide_banner": bool(parsed.get("hide_banner")),
        "banner_path": str(parsed.get("banner_path") or "").strip()[:200],
        "hide_logo": bool(parsed.get("hide_logo")),
        "logo_path": str(parsed.get("logo_path") or "").strip()[:200],
        "custom_header_fields": _clean_kv_list(parsed.get("custom_header_fields")),
        "from_override": _clean_dict(parsed.get("from_override"), ("name", "address", "state", "gstin", "pan", "email", "phone")),
        "client_override": _clean_dict(parsed.get("client_override"), ("acc_client_id", "source_type", "company", "name", "phone", "email", "gstin", "pan", "address", "city", "state", "pincode")),
        "shipping": {
            "enabled": bool(ship_in.get("enabled")),
            **_clean_dict(ship_in, ("ship_to_name", "address", "city", "state")),
        },
        "bank": {
            "acc_bank_account_id": int(bank_in["acc_bank_account_id"]) if str(bank_in.get("acc_bank_account_id") or "").isdigit() else defaults["bank"]["acc_bank_account_id"],
            "show": bool(bank_in.get("show", defaults["bank"]["show"])),
            "bank_name": str(bank_in.get("bank_name") if "bank_name" in bank_in else defaults["bank"]["bank_name"]).strip()[:150],
            "account_no": str(bank_in.get("account_no") if "account_no" in bank_in else defaults["bank"]["account_no"]).strip()[:60],
            "ifsc": str(bank_in.get("ifsc") if "ifsc" in bank_in else defaults["bank"]["ifsc"]).strip()[:30],
            "branch": str(bank_in.get("branch") if "branch" in bank_in else defaults["bank"]["branch"]).strip()[:150],
            "beneficiary": str(bank_in.get("beneficiary") if "beneficiary" in bank_in else defaults["bank"]["beneficiary"]).strip()[:150],
            "account_type": str(bank_in.get("account_type") if "account_type" in bank_in else defaults["bank"]["account_type"]).strip()[:40] or "Current",
        },
        "upi": {
            "acc_upi_account_id": int(upi_in["acc_upi_account_id"]) if str(upi_in.get("acc_upi_account_id") or "").isdigit() else defaults["upi"]["acc_upi_account_id"],
            "show": bool(upi_in.get("show", defaults["upi"]["show"])),
            "upi_id": str(upi_in.get("upi_id") if "upi_id" in upi_in else defaults["upi"]["upi_id"]).strip()[:120],
            "label": str(upi_in.get("label") if "label" in upi_in else defaults["upi"]["label"]).strip()[:120],
            "let_pay_any_amount": bool(upi_in.get("let_pay_any_amount", defaults["upi"]["let_pay_any_amount"])),
            "qr_image_path": str(upi_in.get("qr_image_path") or "").strip()[:200],
        },
        "summary_visible": bool(parsed.get("summary_visible", True)),
        "summary_custom_fields": _clean_kv_list(parsed.get("summary_custom_fields")),
        "additional_charges_items": cleaned_chg_items,
        "words_visible": bool(parsed.get("words_visible", True)),
        "signature_visible": bool(parsed.get("signature_visible", defaults["signature_visible"])),
        "signature_mode": "Digital" if str(parsed.get("signature_mode")) == "Digital" else "Simple",
        "contact": {
            "show": bool(contact_in.get("show", True)),
            "prefix": str(contact_in.get("prefix") if "prefix" in contact_in else defaults["contact"]["prefix"]).strip()[:120] or "For any enquiry, reach out via",
            "dial_code": str(contact_in.get("dial_code") if "dial_code" in contact_in else defaults["contact"]["dial_code"]).strip()[:12] or "+91",
            "email": str(contact_in.get("email") if "email" in contact_in else defaults["contact"]["email"]).strip()[:120],
            "phone": str(contact_in.get("phone") if "phone" in contact_in else defaults["contact"]["phone"]).strip()[:40],
        },
        "extra_info_items": _clean_kv_list(parsed.get("extra_info_items")),
        "advanced": adv_merged,
        "columns_schema": columns_schema,
        "area_formula": area_formula,
        "item_custom_rows": item_custom_rows,
        "deleted_attachment_ids": [
            int(x) for x in (parsed.get("deleted_attachment_ids") or []) if str(x).isdigit()
        ][:200],
    }


def filter_active_attachments(quotation: Optional[Quotation], tax_cfg: Optional[dict] = None) -> list:
    """Return active (non-soft-deleted) quotation attachments."""
    if not quotation or not quotation.attachments:
        return []
    cfg = tax_cfg if tax_cfg is not None else parse_quotation_tax_config(quotation.additional_info)
    deleted_ids = {int(x) for x in (cfg.get("deleted_attachment_ids") or []) if str(x).isdigit()}
    return [
        att
        for att in quotation.attachments
        if not getattr(att, "is_deleted", False) and int(att.id) not in deleted_ids
    ]


STANDARD_HEADER_SPEC_FIELDS = (
    ("Amendment No", "amendment_no"),
    ("Manager in Charge", "manager_in_charge"),
    ("Sales Source", "sales_source"),
    ("Unloading", "unloading"),
    ("Freight & Unloading", "freight_unloading"),
    ("Delivery Terms", "delivery_terms"),
    ("Payment Terms", "payment_terms"),
    ("Shop Drawings", "shop_drawings"),
    ("Project Lead", "project_lead_name"),
    ("Application", "application"),
    ("References", "references"),
    ("Delivery TAT", "delivery_tat"),
    ("Mode of Delivery", "mode_of_delivery"),
    ("Timeline", "timeline"),
    ("Source", "source"),
)


def build_header_field_catalog(quotation=None, custom_fields=None) -> list[dict]:
    """Return deduplicated searchable header custom-field options for Quotation Create/Edit."""
    cf_vals = {}
    if quotation and getattr(quotation, "custom_field_values", None):
        for cfv in quotation.custom_field_values:
            cf_vals[cfv.field_id] = cfv.value or ""

    # Standard fields that already live as named inputs elsewhere in the form
    external_input_ids = {
        "delivery_terms": "delivery_terms",
        "payment_terms": "payment_terms",
        "freight_unloading": "freight_unloading",
        "references": "references",
        "delivery_tat": "delivery_tat",
        "mode_of_delivery": "mode_of_delivery",
    }

    catalog = []
    seen_keys = {"measurements", "quote_level"}
    seen_labels = {"measurements", "quote level"}

    # Map DB QuotationCustomField by field_key for value & cf_id lookup
    cf_by_key = {}
    for cf in (custom_fields or []):
        fk = str(getattr(cf, "field_key", "") or "").strip()
        if fk and fk not in cf_by_key:
            cf_by_key[fk] = cf

    for label, key in STANDARD_HEADER_SPEC_FIELDS:
        cf_obj = cf_by_key.get(key)
        col_val = (getattr(quotation, key, None) or "") if quotation else ""
        cf_val = cf_vals.get(cf_obj.id, "") if cf_obj else ""
        val = str(cf_val or col_val or "")
        # Never inject empty default_payment_terms / default_delivery_terms unless saved on quote
        catalog.append(
            {
                "key": key,
                "label": label,
                "cf_id": cf_obj.id if cf_obj else None,
                "input_name": key if (not cf_obj and key not in external_input_ids) else "",
                "sync_id": external_input_ids.get(key, ""),
                "value": val,
                "selected": bool(val.strip() and (key not in external_input_ids or bool(cf_val.strip()))),
            }
        )
        seen_keys.add(key)
        seen_labels.add(label.lower())

    for cf in (custom_fields or []):
        key = str(getattr(cf, "field_key", "") or "").strip()
        label = str(getattr(cf, "label", "") or "").strip()
        if not label or key in seen_keys or label.lower() in seen_labels:
            continue
        val = str(cf_vals.get(cf.id, getattr(cf, "default_value", "") or ""))
        catalog.append(
            {
                "key": key or f"cf_{cf.id}",
                "label": label,
                "cf_id": cf.id,
                "input_name": "",
                "sync_id": "",
                "value": val,
                "selected": bool(val.strip()),
            }
        )
        seen_keys.add(key)
        seen_labels.add(label.lower())

    return catalog


def next_available_quotation_seq(org_id: int, settings: QuotationSettings):
    """Find next unused sequential quotation number >= settings.number_counter."""
    prefix = (settings.number_prefix or "GL").strip() or "GL"
    year = datetime.datetime.now().strftime("%y")
    base_prefix = f"{prefix}/{year}/"

    seq = max(1, int(settings.number_counter or 1))
    existing_nums = (
        db.session.query(Quotation.quotation_number)
        .filter(Quotation.quotation_number.like(f"{base_prefix}%"))
        .all()
    )
    existing_set = set()
    max_existing_seq = 0
    for (qnum,) in existing_nums:
        if not qnum:
            continue
        existing_set.add(qnum)
        tail = qnum[len(base_prefix) :]
        if tail.isdigit():
            max_existing_seq = max(max_existing_seq, int(tail))

    if max_existing_seq >= seq:
        seq = max_existing_seq + 1

    while True:
        candidate = f"{base_prefix}{seq:04d}"
        if (
            candidate not in existing_set
            and not Quotation.query.filter_by(quotation_number=candidate).first()
        ):
            return prefix, year, seq, candidate
        seq += 1


def generate_quotation_number(org_id: int) -> str:
    """Generate next unique quotation number atomically using row-level lock."""
    settings = (
        QuotationSettings.query.filter_by(organization_id=int(org_id))
        .with_for_update()
        .first()
    )
    if not settings:
        settings = QuotationSettings(organization_id=int(org_id), number_counter=1)
        db.session.add(settings)
        db.session.flush()

    _, _, seq, candidate = next_available_quotation_seq(int(org_id), settings)
    settings.number_counter = seq + 1
    db.session.flush()
    return candidate


def advance_counter_if_matching(org_id: int, quotation_number: str) -> None:
    """Advance `QuotationSettings.number_counter` if manual number >= current seq."""
    settings = (
        QuotationSettings.query.filter_by(organization_id=int(org_id))
        .with_for_update()
        .first()
    )
    if not settings:
        return
    prefix = (settings.number_prefix or "GL").strip() or "GL"
    year = datetime.datetime.now().strftime("%y")
    base_prefix = f"{prefix}/{year}/"
    if quotation_number and quotation_number.startswith(base_prefix):
        tail = quotation_number[len(base_prefix) :]
        if tail.isdigit():
            used_seq = int(tail)
            if used_seq >= (settings.number_counter or 1):
                settings.number_counter = used_seq + 1
                db.session.flush()


def calc_quotation_totals(
    items_data,
    total_discount,
    total_discount_type,
    additional_charges,
    additional_charges_taxable,
    is_igst,
    tax_type: str = "GST (India)",
    cess_rate: float = 0.0,
    round_quantity: bool = False,
    round_rate: bool = False,
    extra_charges_items: Optional[list] = None,
) -> dict:
    """Compute subtotal, discounts, CGST/SGST/IGST/Cess splits, tax summary buckets & grand total."""
    subtotal = 0.0
    total_quantity = 0.0
    tax_buckets = defaultdict(float)
    tax_none = str(tax_type or "GST (India)").strip().upper() == "NONE"

    items_out = []
    for it in items_data:
        qty = float(it.get("quantity") or 1)
        rate = float(it.get("rate") or 0)
        c_qty = it.get("chargeable_quantity")
        if round_quantity:
            qty = float(round(qty))
            if c_qty is not None and str(c_qty).strip() != "":
                c_qty = float(round(float(c_qty)))
        if round_rate:
            rate = float(round(rate))

        if c_qty is not None and str(c_qty).strip() != "":
            base = float(c_qty) * rate
        else:
            base = qty * rate

        disc = float(it.get("discount") or 0)
        disc_type = it.get("discount_type", "flat")
        raw_gst = it.get("gst_percentage")
        gst = 0.0 if tax_none else (float(raw_gst) if raw_gst is not None and str(raw_gst).strip() != "" else 18.0)

        discount_amt = (base * disc / 100) if disc_type == "percent" else disc
        amount = max(base - discount_amt, 0)
        gst_amount = amount * gst / 100
        total_item = amount + gst_amount

        items_out.append(
            {
                **it,
                "quantity": qty,
                "rate": rate,
                "chargeable_quantity": c_qty,
                "amount": amount,
                "gst_amount": gst_amount,
                "total": total_item,
            }
        )
        subtotal += amount
        total_quantity += qty
        tax_buckets[gst] += amount

    if total_discount_type == "percent":
        disc_amt = subtotal * float(total_discount or 0) / 100
    else:
        disc_amt = float(total_discount or 0)
    taxable_base = max(subtotal - disc_amt, 0)
    resolved_charges_items = []
    charges_taxable_sum = 0.0
    charges_taxable_legacy_sum = 0.0
    service_tax_buckets = defaultdict(float)
    charges_nontax_sum = 0.0
    if extra_charges_items:
        for ch in extra_charges_items[:50]:
            if not isinstance(ch, dict):
                continue
            lbl = str(ch.get("label") or "").strip()[:120] or "Extra Charges"
            raw_v = max(0.0, float(ch.get("value") or 0))
            utype = "percent" if str(ch.get("unit_type") or "flat").strip().lower() == "percent" else "flat"
            amt = round((subtotal * raw_v / 100.0) if utype == "percent" else raw_v, 2)
            is_tax = bool(ch.get("taxable"))
            raw_sid = ch.get("service_id")
            sid = int(raw_sid) if raw_sid is not None and str(raw_sid).strip().isdigit() else None
            sac_c = str(ch.get("sac_code") or "").strip()[:30]
            raw_gr = ch.get("gst_rate")
            svc_gst_rate = None
            if is_tax and raw_gr is not None and str(raw_gr).strip() != "":
                try:
                    svc_gst_rate = 0.0 if tax_none else max(0.0, float(raw_gr))
                except (ValueError, TypeError):
                    svc_gst_rate = None
            if is_tax:
                charges_taxable_sum += amt
                if svc_gst_rate is not None:
                    service_tax_buckets[svc_gst_rate] += amt
                else:
                    charges_taxable_legacy_sum += amt
            else:
                charges_nontax_sum += amt
            ch_entry = {
                "label": lbl,
                "value": raw_v,
                "unit_type": utype,
                "amount": amt,
                "taxable": is_tax,
            }
            if sid is not None:
                ch_entry["service_id"] = sid
            if sac_c:
                ch_entry["sac_code"] = sac_c
            if svc_gst_rate is not None:
                ch_entry["gst_rate"] = svc_gst_rate
                ch_entry["gst_amount"] = round(amt * svc_gst_rate / 100.0, 2)
            resolved_charges_items.append(ch_entry)
        charges = charges_taxable_sum + charges_nontax_sum
    else:
        charges = float(additional_charges or 0)
        if additional_charges_taxable:
            charges_taxable_sum = charges
            charges_taxable_legacy_sum = charges
        else:
            charges_nontax_sum = charges

    sgst = cgst = igst = 0.0
    tax_summary_rows = []
    if not tax_none:
        merged_tax_rows = defaultdict(float)
        scale = taxable_base / subtotal if subtotal else 1.0
        for rate, taxable in tax_buckets.items():
            scaled = taxable * scale
            if charges_taxable_legacy_sum and subtotal > 0:
                scaled += charges_taxable_legacy_sum * (taxable / subtotal)
            merged_tax_rows[float(rate)] += scaled
        if charges_taxable_legacy_sum and subtotal <= 0:
            merged_tax_rows[18.0] += charges_taxable_legacy_sum
        for s_rate, s_amt in service_tax_buckets.items():
            if s_amt > 0:
                merged_tax_rows[float(s_rate)] += s_amt

        for rate in sorted(merged_tax_rows.keys()):
            scaled = merged_tax_rows[rate]
            if scaled <= 0:
                continue

            if is_igst:
                i_amt = scaled * rate / 100
                igst += i_amt
                tax_summary_rows.append(
                    {
                        "gst_rate": rate,
                        "taxable_amount": scaled,
                        "sgst_amount": 0,
                        "cgst_amount": 0,
                        "igst_amount": i_amt,
                        "total_tax": i_amt,
                    }
                )
            else:
                s_amt = scaled * (rate / 2) / 100
                c_amt = scaled * (rate / 2) / 100
                sgst += s_amt
                cgst += c_amt
                tax_summary_rows.append(
                    {
                        "gst_rate": rate,
                        "taxable_amount": scaled,
                        "sgst_amount": s_amt,
                        "cgst_amount": c_amt,
                        "igst_amount": 0,
                        "total_tax": s_amt + c_amt,
                    }
                )

    cess_pct = 0.0 if tax_none else max(0.0, float(cess_rate or 0))
    cess_base = taxable_base + charges_taxable_sum
    cess_amount = cess_base * cess_pct / 100.0
    gst_amount = sgst + cgst + igst + cess_amount
    total_amount = taxable_base + gst_amount + charges_taxable_sum + charges_nontax_sum

    return {
        "subtotal": subtotal,
        "items": items_out,
        "total_quantity": total_quantity,
        "total_discount": disc_amt,
        "is_igst": is_igst,
        "tax_type": tax_type,
        "cess_rate": cess_pct,
        "cess_amount": cess_amount,
        "additional_charges": charges,
        "charges_taxable_sum": charges_taxable_sum,
        "charges_nontax_sum": charges_nontax_sum,
        "charges_items": resolved_charges_items,
        "sgst": sgst,
        "cgst": cgst,
        "igst": igst,
        "gst_amount": gst_amount,
        "total_amount": total_amount,
        "tax_summary_rows": tax_summary_rows,
    }


def save_quotation_from_form(
    quotation: Quotation,
    form,
    files,
    org_id: int,
    employee_id: int,
    *,
    allow_number_change: bool = True,
) -> None:
    """Populate a Quotation (new or existing) from form data, preserving items, terms, signature & attachments."""
    custom_number = (form.get("quotation_number") or "").strip()
    if allow_number_change and custom_number and custom_number != quotation.quotation_number:
        conflict = Quotation.query.filter(
            Quotation.quotation_number == custom_number,
            Quotation.id != quotation.id,
        ).first()
        if conflict:
            raise ValueError(
                f"Quotation number '{custom_number}' is already used by another quotation."
            )
        quotation.quotation_number = custom_number

    quotation.quotation_title = form.get("quotation_title", "Quotation")
    doc_type_val = form.get("doc_type", "Quotation")
    try:
        quotation.doc_type = QuotationDocType(doc_type_val)
    except ValueError:
        quotation.doc_type = QuotationDocType.QUOTATION

    issue_date_str = form.get("issue_date")
    due_date_str = form.get("due_date") or form.get("valid_until")
    quotation.issue_date = (
        datetime.datetime.strptime(issue_date_str, "%Y-%m-%d")
        if issue_date_str
        else datetime.datetime.now()
    )
    quotation.due_date = (
        datetime.datetime.strptime(due_date_str, "%Y-%m-%d") if due_date_str else None
    )
    quotation.valid_till_type = form.get("valid_till_type", "date")
    vdays = form.get("valid_till_days")
    quotation.valid_till_days = int(vdays) if vdays else None

    quotation.customer_id = tenant_record_id(
        Customer, form.get("customer_id"), org_id, is_deleted=False
    )
    quotation.lead_id = tenant_record_id(
        Lead, form.get("lead_id"), org_id, is_deleted=False
    )
    quotation.project_id = tenant_record_id(
        Project, form.get("project_id"), org_id, is_deleted=False
    )

    for field in (
        "source",
        "timeline",
        "amendment_no",
        "measurements",
        "quote_level",
        "sales_source",
        "delivery_terms",
        "payment_terms",
        "shop_drawings",
        "project_lead_name",
        "application",
        "manager_in_charge",
        "references",
        "delivery_tat",
        "mode_of_delivery",
        "unloading",
        "freight_unloading",
    ):
        setattr(quotation, field, form.get(field) or None)

    quotation.total_discount = float(form.get("total_discount") or 0)
    quotation.total_discount_type = form.get("total_discount_type", "flat")
    quotation.additional_charges = float(form.get("additional_charges") or 0)
    quotation.additional_charges_taxable = form.get("additional_charges_taxable") == "1"
    quotation.additional_charges_label = form.get("additional_charges_label") or None
    quotation.is_igst = form.get("is_igst") == "1"

    quotation.advance_payment = float(form.get("advance_payment") or 0)
    quotation.mode_of_payment = form.get("mode_of_payment") or None
    quotation.balance_payment = float(form.get("balance_payment") or 0)

    quotation.notes = sanitize_rich_notes_html(form.get("notes"))
    quotation.additional_info = form.get("additional_info") or None
    quotation.terms_conditions = form.get("terms_conditions") or None
    quotation.signature_label = form.get("signature_label", "Authorised Signatory")

    status_val = form.get("status", "Draft")
    try:
        quotation.status = QuotationStatus(status_val)
    except ValueError:
        quotation.status = QuotationStatus.DRAFT

    _soft_delete_quotation_children(QuotationItem, quotation, "items")

    item_names = form.getlist("item_name[]")
    descriptions = form.getlist("description[]")
    group_names = form.getlist("group_name[]")
    formula_types = form.getlist("formula_type[]")
    dimensions_list = form.getlist("dimensions[]")
    widths = form.getlist("width[]")
    heights = form.getlist("height[]")
    quantities = form.getlist("quantity[]")
    chargeable_qtys = form.getlist("chargeable_quantity[]")
    units = form.getlist("unit[]")
    rates = form.getlist("rate[]")
    discounts = form.getlist("discount[]")
    discount_types = form.getlist("discount_type[]")
    gst_rates = form.getlist("gst_rate[]")
    hsn_sacs = form.getlist("hsn_sac[]")
    existing_images = form.getlist("existing_item_image[]")
    uploaded_item_images = files.getlist("item_image[]") if files is not None else []
    raw_custom_vals_list = form.getlist("item_custom_values[]")
    item_img_dir = static_uploads_dir("quotation_items") if files is not None else None

    items_data = []
    parsed_custom_rows_raw = []
    for i in range(len(item_names)):
        name = item_names[i].strip() if i < len(item_names) else ""
        desc = descriptions[i].strip() if i < len(descriptions) else ""
        if not name and not desc:
            continue
        raw_cv = raw_custom_vals_list[i] if i < len(raw_custom_vals_list) else ""
        row_custom_dict = {}
        if raw_cv and isinstance(raw_cv, str) and raw_cv.strip().startswith("{"):
            try:
                cv_parsed = json.loads(raw_cv)
                if isinstance(cv_parsed, dict):
                    for ck, cv in list(cv_parsed.items())[:30]:
                        sk = re.sub(r"[^a-zA-Z0-9_]", "", str(ck or ""))[:40]
                        if sk:
                            row_custom_dict[sk] = str(cv if cv is not None else "")[:300]
            except (ValueError, TypeError):
                pass
        parsed_custom_rows_raw.append(row_custom_dict)
        c_qty_val = None
        if i < len(chargeable_qtys) and str(chargeable_qtys[i]).strip() != "":
            c_qty_val = float(chargeable_qtys[i])

        saved_img_name = existing_images[i].strip() if i < len(existing_images) and existing_images[i] else None
        if files is not None and i < len(uploaded_item_images):
            up_img = uploaded_item_images[i]
            if up_img and getattr(up_img, "filename", ""):
                _, ext, _ = validate_upload(up_img, IMAGE_EXTENSIONS)
                fname = f"qitem_{uuid.uuid4().hex}.{ext}"
                up_img.save(os.path.join(item_img_dir, fname))
                saved_img_name = fname

        items_data.append(
            {
                "sort_order": i,
                "group_name": group_names[i].strip() if i < len(group_names) else "",
                "item_name": name,
                "description": desc,
                "image": saved_img_name,
                "dimensions": dimensions_list[i].strip() if i < len(dimensions_list) and dimensions_list[i] else None,
                "width": float(widths[i]) if i < len(widths) and widths[i] else 0,
                "height": float(heights[i]) if i < len(heights) and heights[i] else 0,
                "formula_type": (
                    formula_types[i].strip() if i < len(formula_types) and formula_types[i] else "standard"
                ),
                "quantity": float(quantities[i]) if i < len(quantities) and quantities[i] else 1,
                "chargeable_quantity": c_qty_val,
                "unit": units[i] if i < len(units) and units[i] else "Sq.Ft",
                "rate": float(rates[i]) if i < len(rates) and rates[i] else 0,
                "discount": float(discounts[i]) if i < len(discounts) and discounts[i] else 0,
                "discount_type": discount_types[i] if i < len(discount_types) and discount_types[i] else "flat",
                "gst_percentage": float(gst_rates[i]) if i < len(gst_rates) and str(gst_rates[i]).strip() != "" else 18.0,
                "hsn_sac": hsn_sacs[i].strip() if i < len(hsn_sacs) else "",
            }
        )

    tax_cfg = parse_quotation_tax_config(quotation.additional_info)
    if "currency" in form and str(form.get("currency") or "").strip():
        cur_meta = get_currency_meta(form.get("currency"))
        tax_cfg["currency"] = cur_meta["code"]
        tax_cfg["currency_symbol"] = tax_cfg.get("custom_currency_symbol") or cur_meta["symbol"]
        tax_cfg["currency_name"] = cur_meta["name"]
        if cur_meta["code"] != "INR":
            tax_cfg["is_configured"] = True
    acc_client_raw = (form.get("acc_client_id") or "").strip()
    if acc_client_raw and acc_client_raw.isdigit() and not quotation.customer_id:
        ac_obj = AccClient.query.filter_by(
            id=int(acc_client_raw), is_active=True, is_deleted=False
        ).first()
        if ac_obj and (ac_obj.crm_organization_id is None or int(ac_obj.crm_organization_id) == int(org_id)):
            tax_cfg["client_override"] = {
                "acc_client_id": str(ac_obj.id),
                "source_type": "acc_client",
                "company": ac_obj.company_name or "",
                "name": ac_obj.contact_name or "",
                "phone": ac_obj.phone or "",
                "email": ac_obj.email or "",
                "gstin": ac_obj.gstin or "",
                "pan": ac_obj.pan or "",
                "address": ac_obj.address or "",
                "city": ac_obj.city or "",
                "state": ac_obj.state or "",
                "pincode": ac_obj.pincode or "",
            }
            tax_cfg["is_configured"] = True

    chg_labels_in = form.getlist("extra_charge_label[]")
    chg_vals_in = form.getlist("extra_charge_value[]")
    chg_types_in = form.getlist("extra_charge_type[]")
    chg_taxables_in = form.getlist("extra_charge_taxable[]")
    chg_svc_ids_in = form.getlist("extra_charge_service_id[]")
    chg_sacs_in = form.getlist("extra_charge_sac[]")
    chg_gst_rates_in = form.getlist("extra_charge_gst_rate[]")
    extra_charges_items = []
    if chg_labels_in or chg_vals_in:
        row_len = max(len(chg_labels_in), len(chg_vals_in))
        for idx in range(min(row_len, 50)):
            lbl = (chg_labels_in[idx] if idx < len(chg_labels_in) else "").strip()[:120] or "Extra Charges"
            try:
                raw_v = max(0.0, float(chg_vals_in[idx] if idx < len(chg_vals_in) and chg_vals_in[idx] else 0))
            except (ValueError, TypeError):
                raw_v = 0.0
            utype = (
                "percent"
                if (idx < len(chg_types_in) and str(chg_types_in[idx]).strip().lower() == "percent")
                else "flat"
            )
            is_t = idx < len(chg_taxables_in) and str(chg_taxables_in[idx]).strip() in ("1", "true", "True", "yes")
            raw_sid = chg_svc_ids_in[idx].strip() if idx < len(chg_svc_ids_in) and chg_svc_ids_in[idx] else ""
            svc_id = int(raw_sid) if raw_sid.isdigit() else None
            sac_code = (chg_sacs_in[idx] if idx < len(chg_sacs_in) and chg_sacs_in[idx] else "").strip()[:30]
            raw_gr = chg_gst_rates_in[idx].strip() if idx < len(chg_gst_rates_in) and chg_gst_rates_in[idx] is not None else ""
            svc_gst_rate = None
            if is_t and raw_gr != "":
                try:
                    svc_gst_rate = max(0.0, float(raw_gr))
                except (ValueError, TypeError):
                    svc_gst_rate = None
            if svc_id is not None or raw_v > 0 or lbl not in ("Extra Charges", "Service Name"):
                ch_in = {
                    "label": lbl,
                    "value": raw_v,
                    "unit_type": utype,
                    "taxable": is_t,
                }
                if svc_id is not None:
                    ch_in["service_id"] = svc_id
                if sac_code:
                    ch_in["sac_code"] = sac_code
                if svc_gst_rate is not None:
                    ch_in["gst_rate"] = svc_gst_rate
                extra_charges_items.append(ch_in)
    elif tax_cfg.get("additional_charges_items"):
        extra_charges_items = list(tax_cfg["additional_charges_items"])

    totals = calc_quotation_totals(
        items_data,
        quotation.total_discount,
        quotation.total_discount_type,
        quotation.additional_charges,
        quotation.additional_charges_taxable,
        quotation.is_igst,
        tax_type=tax_cfg["tax_type"],
        cess_rate=tax_cfg["cess_rate"],
        round_quantity=bool(tax_cfg.get("round_quantity")),
        round_rate=bool(tax_cfg.get("round_rate")),
        extra_charges_items=extra_charges_items or None,
    )
    if extra_charges_items:
        quotation.additional_charges = float(totals["additional_charges"] or 0.0)
        quotation.additional_charges_taxable = bool(
            totals["charges_taxable_sum"] > 0 and totals["charges_nontax_sum"] == 0
        )
        quotation.additional_charges_label = (
            ", ".join(c["label"] for c in totals["charges_items"])[:200] or None
        )
        tax_cfg["additional_charges_items"] = totals["charges_items"]
        tax_cfg["is_configured"] = True
    elif chg_labels_in or chg_vals_in:
        tax_cfg["additional_charges_items"] = []
        quotation.additional_charges = 0.0
        quotation.additional_charges_taxable = False
        quotation.additional_charges_label = None
    elif quotation.additional_charges and float(quotation.additional_charges) > 0:
        tax_cfg["additional_charges_items"] = [
            {
                "label": quotation.additional_charges_label or "Extra Charges",
                "value": float(quotation.additional_charges),
                "unit_type": "flat",
                "amount": float(quotation.additional_charges),
                "taxable": bool(quotation.additional_charges_taxable),
            }
        ]
    cols_schema = clean_goods_columns_schema(tax_cfg.get("columns_schema"))
    has_custom_cols = any(c.get("is_custom") for c in cols_schema)
    final_custom_rows = []
    if has_custom_cols or any(parsed_custom_rows_raw):
        dec_places = int(tax_cfg.get("decimals", 2))
        for idx, it_out in enumerate(totals["items"]):
            base_dict = dict(parsed_custom_rows_raw[idx]) if idx < len(parsed_custom_rows_raw) else {}
            w_val = float(it_out.get("width") or 0.0)
            h_val = float(it_out.get("height") or 0.0)
            q_val = float(it_out.get("quantity") or 0.0)
            cq_val = float(it_out.get("chargeable_quantity") if it_out.get("chargeable_quantity") is not None else q_val)
            c_area_val = (cq_val / q_val) if q_val > 0 else 0.0
            row_vars = {
                "width": w_val,
                "w": w_val,
                "height": h_val,
                "h": h_val,
                "quantity": q_val,
                "qty": q_val,
                "chargeable_area": c_area_val,
                "carea": c_area_val,
                "charged_unit": cq_val,
                "chargeable_quantity": cq_val,
                "cunit": cq_val,
                "rate": float(it_out.get("rate") or 0.0),
                "discount": float(it_out.get("discount") or 0.0),
                "gst_rate": float(it_out.get("gst_percentage") or 0.0),
                "gst": float(it_out.get("gst_percentage") or 0.0),
                "amount": float(it_out.get("amount") or 0.0),
                "amt": float(it_out.get("amount") or 0.0),
                "total": float(it_out.get("total") or 0.0),
                "tot": float(it_out.get("total") or 0.0),
            }
            for col in cols_schema:
                if col.get("is_custom") and col.get("type") in ("NUMBER", "CURRENCY"):
                    raw_num = str(base_dict.get(col["key"]) or "0").replace(",", "").strip()
                    try:
                        num_v = float(raw_num or 0.0)
                    except (ValueError, TypeError):
                        num_v = 0.0
                    row_vars[col["key"].lower()] = num_v
                    slug_name = re.sub(r"[^a-zA-Z0-9]+", "_", col["label"].lower()).strip("_")
                    if slug_name and slug_name not in row_vars:
                        row_vars[slug_name] = num_v
            for col in cols_schema:
                if col.get("is_custom") and col.get("type") == "FORMULA":
                    res_val = _safe_eval_formula(col.get("formula") or "", row_vars)
                    base_dict[col["key"]] = f"{res_val:.{dec_places}f}"
                    row_vars[col["key"].lower()] = res_val
                    slug_name = re.sub(r"[^a-zA-Z0-9]+", "_", col["label"].lower()).strip("_")
                    if slug_name and slug_name not in row_vars:
                        row_vars[slug_name] = res_val
            final_custom_rows.append(base_dict)
        tax_cfg["item_custom_rows"] = final_custom_rows
        tax_cfg["is_configured"] = True
    else:
        tax_cfg["item_custom_rows"] = []

    if tax_cfg.get("is_configured") or tax_cfg.get("currency", "INR") != "INR":
        tax_cfg["is_configured"] = True
        tax_cfg["cess_amount"] = round(float(totals.get("cess_amount") or 0.0), 2)
        quotation.additional_info = json.dumps(tax_cfg)

    for it in totals["items"]:
        gst = it["gst_percentage"]
        half = gst / 2
        db.session.add(
            QuotationItem(
                quotation_id=quotation.id,
                sort_order=it["sort_order"],
                group_name=it.get("group_name"),
                item_name=it["item_name"],
                description=it["description"],
                image=it.get("image"),
                dimensions=it.get("dimensions"),
                formula_type=it.get("formula_type"),
                width=it["width"],
                height=it["height"],
                quantity=it["quantity"],
                chargeable_quantity=it.get("chargeable_quantity"),
                unit=it["unit"],
                rate=it["rate"],
                discount=it["discount"],
                discount_type=it["discount_type"],
                gst_percentage=gst,
                hsn_sac=it.get("hsn_sac", ""),
                sgst_rate=0 if quotation.is_igst else half,
                cgst_rate=0 if quotation.is_igst else half,
                igst_rate=gst if quotation.is_igst else 0,
                amount=it["amount"],
                gst_amount=it["gst_amount"],
                total=it["total"],
            )
        )

    quotation.subtotal = totals["subtotal"]
    quotation.total_quantity = totals["total_quantity"]
    quotation.sgst = totals["sgst"]
    quotation.cgst = totals["cgst"]
    quotation.igst = totals["igst"]
    quotation.gst_amount = totals["gst_amount"]
    quotation.total_amount = totals["total_amount"]
    quotation.total_in_words = format_currency_in_words(
        totals["total_amount"], tax_cfg.get("currency", "INR")
    )
    adv_val = float(quotation.advance_payment or 0)
    raw_bal = form.get("balance_payment")
    if raw_bal is None or str(raw_bal).strip() == "":
        quotation.balance_payment = max(float(totals["total_amount"]) - adv_val, 0.0)
    else:
        quotation.balance_payment = float(raw_bal or 0)

    _soft_delete_quotation_children(QuotationTaxSummary, quotation, "tax_summary")
    for row in totals["tax_summary_rows"]:
        db.session.add(
            QuotationTaxSummary(
                quotation_id=quotation.id,
                gst_rate=row["gst_rate"],
                taxable_amount=row["taxable_amount"],
                sgst_amount=row["sgst_amount"],
                cgst_amount=row["cgst_amount"],
                igst_amount=row["igst_amount"],
                total_tax=row["total_tax"],
            )
        )

    if files is not None:
        header_banner_file = files.get("header_banner")
        if header_banner_file and getattr(header_banner_file, "filename", ""):
            _, ext, _ = validate_upload(header_banner_file, IMAGE_EXTENSIONS)
            banner_fname = f"qbanner_{uuid.uuid4().hex}.{ext}"
            header_banner_file.save(os.path.join(static_uploads_dir("logos"), banner_fname))
            tax_cfg = parse_quotation_tax_config(quotation.additional_info)
            tax_cfg["banner_path"] = banner_fname
            tax_cfg["hide_banner"] = False
            tax_cfg["is_configured"] = True
            quotation.additional_info = json.dumps(tax_cfg)

        header_logo_file = files.get("header_logo")
        if header_logo_file and getattr(header_logo_file, "filename", ""):
            _, ext, _ = validate_upload(header_logo_file, IMAGE_EXTENSIONS)
            logo_fname = f"qlogo_{uuid.uuid4().hex}.{ext}"
            header_logo_file.save(os.path.join(static_uploads_dir("logos"), logo_fname))
            tax_cfg = parse_quotation_tax_config(quotation.additional_info)
            tax_cfg["logo_path"] = logo_fname
            tax_cfg["hide_logo"] = False
            tax_cfg["is_configured"] = True
            quotation.additional_info = json.dumps(tax_cfg)

        upi_qr_file = files.get("upi_qr_image")
        if upi_qr_file and getattr(upi_qr_file, "filename", ""):
            _, ext, _ = validate_upload(upi_qr_file, IMAGE_EXTENSIONS)
            qr_fname = f"qupi_{uuid.uuid4().hex}.{ext}"
            upi_qr_file.save(os.path.join(static_uploads_dir("logos"), qr_fname))
            tax_cfg = parse_quotation_tax_config(quotation.additional_info)
            upi_block = tax_cfg.get("upi") if isinstance(tax_cfg.get("upi"), dict) else {}
            upi_block["qr_image_path"] = qr_fname
            upi_block["show"] = True
            tax_cfg["upi"] = upi_block
            tax_cfg["is_configured"] = True
            quotation.additional_info = json.dumps(tax_cfg)

        sig_type = form.get("sig_type", "upload")
        pad_data = form.get("pad_data") or None
        sig_label = form.get("signature_label", "Authorised Signatory")
        sig_file = files.get("sig_upload")
        sig_image_path = None
        if sig_file and sig_file.filename:
            _, ext, _ = validate_upload(sig_file, IMAGE_EXTENSIONS)
            fname = f"sig_{uuid.uuid4().hex}.{ext}"
            sig_file.save(os.path.join(static_uploads_dir("signatures"), fname))
            sig_image_path = fname
        if sig_image_path or pad_data:
            _soft_delete_quotation_children(QuotationSignature, quotation, "signatures")
            db.session.add(
                QuotationSignature(
                    quotation_id=quotation.id,
                    sig_type=sig_type,
                    image_path=sig_image_path,
                    pad_data=pad_data,
                    label=sig_label,
                )
            )
        elif form.get("sig_reset") == "1":
            _soft_delete_quotation_children(QuotationSignature, quotation, "signatures")

        attach_files = files.getlist("attachments[]")
        att_dir = static_uploads_dir("quotation_attachments")
        for af in attach_files:
            if af and af.filename:
                original_name, ext, file_size = validate_upload(af, ATTACHMENT_EXTENSIONS)
                fname = f"att_{uuid.uuid4().hex}.{ext}"
                af.save(os.path.join(att_dir, fname))
                db.session.add(
                    QuotationAttachment(
                        quotation_id=quotation.id,
                        filename=fname,
                        original_name=original_name,
                        file_type=ext,
                        file_size=file_size,
                        organization_id=org_id,
                    )
                )

    attached_term_ids = form.getlist("term_ids[]")
    _soft_delete_quotation_children(QuotationTermLink, quotation, "term_links")
    for idx, tid in enumerate(attached_term_ids):
        try:
            term = QuotationTerm.query.filter(
                QuotationTerm.id == int(tid),
                QuotationTerm.organization_id == org_id,
                QuotationTerm.is_deleted.isnot(True),
            ).first()
            if term:
                db.session.add(
                    QuotationTermLink(
                        quotation_id=quotation.id,
                        term_id=term.id,
                        group_id=term.group_id,
                        sort_order=idx,
                    )
                )
        except (ValueError, TypeError):
            pass

    custom_field_ids = form.getlist("custom_field_id[]")
    custom_field_vals = form.getlist("custom_field_value[]")
    _soft_delete_quotation_children(QuotationCustomFieldValue, quotation, "custom_field_values")
    for fid, fval in zip(custom_field_ids, custom_field_vals):
        try:
            field_id = tenant_record_id(
                QuotationCustomField, fid, org_id, allow_none=False, is_deleted=False
            )
            db.session.add(
                QuotationCustomFieldValue(
                    quotation_id=quotation.id,
                    field_id=field_id,
                    value=fval,
                )
            )
        except (ValueError, TypeError):
            pass

    if "acc_terms_active" in form or "acc_term_text[]" in form:
        acc_terms_active = form.get("acc_terms_active", "1")
        term_texts = form.getlist("acc_term_text[]")
        term_groups = form.getlist("acc_term_group[]")
        for old_t in AccQuotationTerm.query.filter_by(
            quotation_id=quotation.id, is_deleted=False
        ).all():
            soft_delete_acc_record(old_t)
        acc_org_row = (
            AccOrganization.query.filter_by(
                crm_organization_id=int(org_id), is_deleted=False
            ).first()
            or AccOrganization.query.filter_by(crm_organization_id=int(org_id)).first()
        )
        saved_lines = []
        if acc_org_row is not None and acc_terms_active != "0":
            sort_i = 0
            for idx, raw_t in enumerate(term_texts):
                txt = str(raw_t or "").strip()
                if not txt:
                    continue
                grp_nm = str(term_groups[idx] if idx < len(term_groups) else "").strip()[:150]
                db.session.add(
                    AccQuotationTerm(
                        acc_organization_id=acc_org_row.id,
                        crm_organization_id=int(org_id),
                        quotation_id=quotation.id,
                        group_name=grp_nm or None,
                        term_text=txt,
                        sort_order=sort_i,
                        is_default=False,
                        is_active=True,
                        is_deleted=False,
                    )
                )
                saved_lines.append(f"{grp_nm}: {txt}" if grp_nm else txt)
                sort_i += 1
        if saved_lines:
            quotation.terms_conditions = "\n".join(saved_lines)
            tax_cfg_t = parse_quotation_tax_config(quotation.additional_info)
            if tax_cfg_t.get("terms_hidden"):
                tax_cfg_t["terms_hidden"] = False
                quotation.additional_info = json.dumps(tax_cfg_t)
        elif acc_terms_active == "0":
            quotation.terms_conditions = None
            tax_cfg_t = parse_quotation_tax_config(quotation.additional_info)
            tax_cfg_t["terms_hidden"] = True
            tax_cfg_t["is_configured"] = True
            quotation.additional_info = json.dumps(tax_cfg_t)


def serialize_acc_quotation_term(row: AccQuotationTerm) -> dict:
    return {
        "id": int(row.id),
        "group_name": row.group_name or "",
        "term_text": row.term_text or "",
        "sort_order": int(row.sort_order or 0),
    }


def list_quotation_terms_for_form(
    acc_org_id: int, quotation: Optional[Quotation] = None
) -> tuple[list[dict], list[dict]]:
    """Return `(quotation_terms, org_default_terms)` for the Quotation Terms & Conditions editor."""
    default_rows = (
        AccQuotationTerm.query.filter(
            AccQuotationTerm.acc_organization_id == int(acc_org_id),
            AccQuotationTerm.quotation_id.is_(None),
            AccQuotationTerm.is_default.is_(True),
            AccQuotationTerm.is_active.is_(True),
            AccQuotationTerm.is_deleted.is_(False),
        )
        .order_by(AccQuotationTerm.sort_order.asc(), AccQuotationTerm.id.asc())
        .all()
    )
    default_terms = [serialize_acc_quotation_term(r) for r in default_rows]

    q_terms = []
    if quotation is not None:
        q_rows = (
            AccQuotationTerm.query.filter_by(
                quotation_id=quotation.id, is_active=True, is_deleted=False
            )
            .order_by(AccQuotationTerm.sort_order.asc(), AccQuotationTerm.id.asc())
            .all()
        )
        if q_rows:
            q_terms = [serialize_acc_quotation_term(r) for r in q_rows]
        elif (quotation.terms_conditions or "").strip():
            for idx, ln in enumerate((quotation.terms_conditions or "").splitlines()):
                cleaned = ln.strip()
                if cleaned:
                    q_terms.append(
                        {"id": None, "group_name": "", "term_text": cleaned, "sort_order": idx}
                    )
    return q_terms, default_terms


def list_saved_acc_terms_for_view(quotation: Quotation) -> list[dict]:
    """Return ordered active, non-deleted AccQuotationTerm rows for View & PDF rendering."""
    if not quotation or not quotation.id:
        return []
    rows = (
        AccQuotationTerm.query.filter_by(
            quotation_id=quotation.id, is_active=True, is_deleted=False
        )
        .order_by(AccQuotationTerm.sort_order.asc(), AccQuotationTerm.id.asc())
        .all()
    )
    if rows:
        return [serialize_acc_quotation_term(r) for r in rows]

    if (quotation.terms_conditions or "").strip():
        return []

    tax_cfg = parse_quotation_tax_config(quotation.additional_info)
    if tax_cfg.get("terms_hidden"):
        return []

    # Fallback to organization default AccQuotationTerm or Finance Settings defaults if quote was saved without closing terms
    acc_org_row = (
        AccOrganization.query.filter_by(
            crm_organization_id=int(quotation.organization_id),
            is_deleted=False,
        ).first()
        if quotation.organization_id
        else None
    )
    if acc_org_row is not None:
        def_rows = (
            AccQuotationTerm.query.filter(
                AccQuotationTerm.acc_organization_id == acc_org_row.id,
                AccQuotationTerm.quotation_id.is_(None),
                AccQuotationTerm.is_default.is_(True),
                AccQuotationTerm.is_active.is_(True),
                AccQuotationTerm.is_deleted.is_(False),
            )
            .order_by(AccQuotationTerm.sort_order.asc(), AccQuotationTerm.id.asc())
            .all()
        )
        if def_rows:
            return [serialize_acc_quotation_term(r) for r in def_rows]

    return []


def build_quotation_term_sections(quotation: Quotation) -> list[dict]:
    """Group linked terms into ordered sections for display & PDF rendering."""
    group_map = {}
    for tl in sorted(quotation.term_links, key=lambda x: x.sort_order):
        grp = tl.group
        if grp and grp.id not in group_map:
            group_map[grp.id] = {"group": grp, "terms": []}
        if grp:
            group_map[grp.id]["terms"].append(
                {
                    "title": tl.custom_title or (tl.term.term_title if tl.term else ""),
                    "body": tl.custom_body or (tl.term.term_body if tl.term else ""),
                }
            )
    return list(group_map.values())


def build_upi_payment_uri(
    upi_id: str,
    *,
    payee_name: str = "",
    amount: float = 0.0,
    let_pay_any_amount: bool = True,
    currency: str = "INR",
) -> str:
    """Build a standard NPCI UPI deep-link URI for QR rendering."""
    import urllib.parse as _urlparse

    clean_vpa = "".join(ch for ch in str(upi_id or "").strip() if ord(ch) >= 32 and ch not in "\r\n\t")
    if not clean_vpa or "@" not in clean_vpa:
        return ""
    clean_name = "".join(ch for ch in str(payee_name or "").strip() if ord(ch) >= 32) or "Merchant"
    clean_cur = (str(currency or "INR").strip().upper() or "INR")[:10]
    params = [
        ("pa", clean_vpa),
        ("pn", clean_name[:80]),
        ("cu", clean_cur),
    ]
    try:
        num_amt = round(float(amount or 0), 2)
    except (ValueError, TypeError):
        num_amt = 0.0
    if not let_pay_any_amount and num_amt > 0:
        params.append(("am", f"{num_amt:.2f}"))
    return "upi://pay?" + _urlparse.urlencode(params)


def build_upi_qr_png_bytes(
    upi_id: str,
    *,
    payee_name: str = "",
    amount: float = 0.0,
    let_pay_any_amount: bool = True,
    currency: str = "INR",
    box_size: int = 6,
    border: int = 2,
) -> bytes:
    """Generate PNG bytes for a scannable NPCI UPI QR code."""
    uri = build_upi_payment_uri(
        upi_id,
        payee_name=payee_name,
        amount=amount,
        let_pay_any_amount=let_pay_any_amount,
        currency=currency,
    )
    if not uri:
        return b""
    try:
        import io as _io
        import qrcode
        from qrcode.constants import ERROR_CORRECT_M

        qr = qrcode.QRCode(
            version=None,
            error_correction=ERROR_CORRECT_M,
            box_size=max(2, int(box_size)),
            border=max(1, int(border)),
        )
        qr.add_data(uri)
        qr.make(fit=True)
        img = qr.make_image(fill_color="#0F172A", back_color="#FFFFFF")
        buf = _io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return b""


def build_upi_qr_data_uri(
    upi_id: str,
    *,
    payee_name: str = "",
    amount: float = 0.0,
    let_pay_any_amount: bool = True,
    currency: str = "INR",
) -> str:
    """Return a PNG data URI for embedding a UPI QR directly in HTML templates."""
    import base64 as _base64

    png_bytes = build_upi_qr_png_bytes(
        upi_id,
        payee_name=payee_name,
        amount=amount,
        let_pay_any_amount=let_pay_any_amount,
        currency=currency,
    )
    if not png_bytes:
        return ""
    return "data:image/png;base64," + _base64.b64encode(png_bytes).decode("ascii")


def render_quotation_pdf_bytes(quotation: Quotation, settings: QuotationSettings) -> bytes:
    """Render executive PDF bytes via xhtml2pdf, falling back to ReportLab Platypus when unavailable."""
    from utils.quotation_pdf import render_quotation_pdf, render_quotation_pdf_reportlab

    term_sections = build_quotation_term_sections(quotation)
    signature = quotation.signatures[0] if quotation.signatures else None
    try:
        return render_quotation_pdf(quotation, settings, term_sections, signature)
    except RuntimeError as exc:
        if "xhtml2pdf" not in str(exc).lower():
            raise
    return render_quotation_pdf_reportlab(quotation, settings, term_sections, signature)


def duplicate_quotation(
    src: Quotation, *, org_id: int, actor_employee_id: int
) -> Quotation:
    """Create a deep copy of `src` as a fresh Draft quotation with a new sequence number."""
    new_q = Quotation(
        quotation_number=generate_quotation_number(org_id),
        quotation_title=src.quotation_title,
        doc_type=src.doc_type,
        issue_date=datetime.datetime.now(),
        due_date=src.due_date,
        valid_till_type=src.valid_till_type,
        valid_till_days=src.valid_till_days,
        customer_id=src.customer_id,
        lead_id=src.lead_id,
        project_id=src.project_id,
        organization_id=org_id,
        source=src.source,
        timeline=src.timeline,
        amendment_no=src.amendment_no,
        measurements=src.measurements,
        quote_level=src.quote_level,
        sales_source=src.sales_source,
        delivery_terms=src.delivery_terms,
        payment_terms=src.payment_terms,
        shop_drawings=src.shop_drawings,
        project_lead_name=src.project_lead_name,
        application=src.application,
        manager_in_charge=src.manager_in_charge,
        references=src.references,
        delivery_tat=src.delivery_tat,
        mode_of_delivery=src.mode_of_delivery,
        unloading=src.unloading,
        freight_unloading=src.freight_unloading,
        total_discount=src.total_discount,
        total_discount_type=src.total_discount_type,
        additional_charges=src.additional_charges,
        additional_charges_taxable=src.additional_charges_taxable,
        additional_charges_label=src.additional_charges_label,
        is_igst=src.is_igst,
        notes=src.notes,
        additional_info=src.additional_info,
        terms_conditions=src.terms_conditions,
        signature_label=src.signature_label,
        status=QuotationStatus.DRAFT,
        created_by=actor_employee_id,
        subtotal=src.subtotal,
        total_quantity=src.total_quantity,
        sgst=src.sgst,
        cgst=src.cgst,
        igst=src.igst,
        gst_amount=src.gst_amount,
        total_amount=src.total_amount,
        total_in_words=src.total_in_words,
    )
    db.session.add(new_q)
    db.session.flush()

    for it in src.items:
        db.session.add(
            QuotationItem(
                quotation_id=new_q.id,
                sort_order=it.sort_order,
                group_name=it.group_name,
                item_name=it.item_name,
                description=it.description,
                image=it.image,
                dimensions=it.dimensions,
                formula_type=it.formula_type,
                width=it.width,
                height=it.height,
                quantity=it.quantity,
                chargeable_quantity=it.chargeable_quantity,
                unit=it.unit,
                rate=it.rate,
                discount=it.discount,
                discount_type=it.discount_type,
                gst_percentage=it.gst_percentage,
                hsn_sac=it.hsn_sac,
                sgst_rate=it.sgst_rate,
                cgst_rate=it.cgst_rate,
                igst_rate=it.igst_rate,
                amount=it.amount,
                gst_amount=it.gst_amount,
                total=it.total,
            )
        )
    for tl in src.term_links:
        db.session.add(
            QuotationTermLink(
                quotation_id=new_q.id,
                term_id=tl.term_id,
                group_id=tl.group_id,
                sort_order=tl.sort_order,
                custom_title=tl.custom_title,
                custom_body=tl.custom_body,
            )
        )
    for qt in (
        AccQuotationTerm.query.filter_by(
            quotation_id=src.id, is_active=True, is_deleted=False
        )
        .order_by(AccQuotationTerm.sort_order.asc(), AccQuotationTerm.id.asc())
        .all()
    ):
        db.session.add(
            AccQuotationTerm(
                acc_organization_id=qt.acc_organization_id,
                crm_organization_id=qt.crm_organization_id,
                quotation_id=new_q.id,
                group_name=qt.group_name,
                term_text=qt.term_text,
                sort_order=qt.sort_order,
                is_default=False,
                is_active=True,
                created_by_acc_user_id=qt.created_by_acc_user_id,
            )
        )
    return new_q


def convert_quotation_to_invoice(
    *,
    quotation: Quotation,
    acc_org: AccOrganization,
    acc_user: AccUser,
    actor_employee_id: int,
    customer_id: Optional[int] = None,
    notes: Optional[str] = None,
) -> Invoice:
    """Atomically convert a Quotation into a GST-compliant Invoice and record `AccQuotationInvoiceLink`."""
    crm_org_id = int(acc_org.crm_organization_id)
    target_customer_id = customer_id or quotation.customer_id
    if not target_customer_id and quotation.lead_id:
        lead_obj = Lead.query.filter_by(
            id=quotation.lead_id, organization_id=crm_org_id, is_deleted=False
        ).first()
        if lead_obj and lead_obj.converted_customer and not lead_obj.converted_customer.is_deleted:
            target_customer_id = int(lead_obj.converted_customer.id)

    if not target_customer_id:
        raise ValueError(
            "Select or link a CRM Customer on this Quotation before converting it to an Invoice."
        )

    tenant_record_id(
        Customer, target_customer_id, crm_org_id, allow_none=False, is_deleted=False
    )

    # Prevent accidental duplicate invoice creation if already converted unless explicitly creating another?
    existing_link = AccQuotationInvoiceLink.query.filter_by(
        acc_organization_id=acc_org.id,
        quotation_id=quotation.id,
        is_deleted=False,
    ).first()
    if existing_link is not None:
        existing_inv = Invoice.query.filter_by(
            id=existing_link.invoice_id, organization_id=crm_org_id, is_deleted=False
        ).first()
        if existing_inv is not None and existing_inv.status != InvoiceStatus.CANCELLED:
            return existing_inv

    now = datetime.datetime.utcnow()
    inv_number = generate_invoice_number(crm_org_id)
    subtotal_val = float(quotation.subtotal or 0.0)
    disc_val = float(quotation.total_discount or 0.0)
    if (quotation.total_discount_type or "flat") == "percent":
        taxable_amt = max(subtotal_val - (subtotal_val * disc_val / 100.0), 0.0)
    else:
        taxable_amt = max(subtotal_val - disc_val, 0.0)

    invoice = Invoice(
        invoice_number=inv_number,
        customer_id=int(target_customer_id),
        project_id=quotation.project_id,
        organization_id=crm_org_id,
        invoice_title="Tax Invoice",
        subtotal=subtotal_val,
        amount=taxable_amt,
        total_discount=disc_val,
        total_discount_type=quotation.total_discount_type or "flat",
        additional_charges=float(quotation.additional_charges or 0.0),
        additional_charges_taxable=bool(quotation.additional_charges_taxable),
        additional_charges_label=quotation.additional_charges_label,
        sgst=float(quotation.sgst or 0.0),
        cgst=float(quotation.cgst or 0.0),
        igst=float(quotation.igst or 0.0),
        gst_amount=float(quotation.gst_amount or 0.0),
        total_amount=float(quotation.total_amount or 0.0),
        total_in_words=quotation.total_in_words or number_to_words(float(quotation.total_amount or 0.0)),
        total_quantity=float(quotation.total_quantity or 0.0),
        status=InvoiceStatus.UNPAID,
        issue_date=now,
        due_date=quotation.due_date or (now + datetime.timedelta(days=15)),
        is_igst=bool(quotation.is_igst),
        notes=notes or quotation.notes,
        terms_conditions=quotation.terms_conditions,
        references=quotation.quotation_number,
        signature_label=quotation.signature_label or "Authorised Signatory",
        created_by=int(actor_employee_id),
    )
    db.session.add(invoice)
    db.session.flush()

    for q_it in sorted(quotation.items, key=lambda r: r.sort_order or 0):
        db.session.add(
            InvoiceItem(
                invoice_id=invoice.id,
                sort_order=q_it.sort_order,
                group_name=q_it.group_name,
                item_name=q_it.item_name,
                description=q_it.description,
                hsn_sac=q_it.hsn_sac,
                width=q_it.width,
                height=q_it.height,
                dimensions=q_it.dimensions,
                formula_type=q_it.formula_type,
                quantity=q_it.quantity,
                chargeable_quantity=q_it.chargeable_quantity,
                unit=q_it.unit,
                rate=q_it.rate,
                discount=q_it.discount,
                discount_type=q_it.discount_type,
                gst_percentage=q_it.gst_percentage,
                sgst_rate=q_it.sgst_rate,
                cgst_rate=q_it.cgst_rate,
                igst_rate=q_it.igst_rate,
                amount=q_it.amount,
                gst_amount=q_it.gst_amount,
                total=q_it.total,
            )
        )

    if quotation.status != QuotationStatus.ACCEPTED:
        quotation.status = QuotationStatus.ACCEPTED

    db.session.add(
        AccQuotationInvoiceLink(
            acc_organization_id=acc_org.id,
            crm_organization_id=crm_org_id,
            quotation_id=quotation.id,
            invoice_id=invoice.id,
            converted_by_acc_user_id=acc_user.id,
            notes=notes or f"Converted from {quotation.quotation_number}",
        )
    )
    db.session.add(
        ActivityLog(
            action="quotation_converted_to_invoice",
            entity_type="invoice",
            entity_id=invoice.id,
            entity_name=invoice.invoice_number,
            description=f"Converted {quotation.quotation_number} to Invoice {invoice.invoice_number}",
            actor_id=int(actor_employee_id),
            organization_id=crm_org_id,
        )
    )
    return invoice


def get_history_logs_for_quotation(quotation: Quotation, crm_org_id: int) -> list[dict]:
    """Return combined CRM ActivityLog + AccAuditLog history for a quotation."""
    crm_logs = (
        ActivityLog.query.filter(
            ActivityLog.organization_id == int(crm_org_id),
            ActivityLog.entity_type == "quotation",
            ActivityLog.entity_id == quotation.id,
        )
        .order_by(ActivityLog.created_at.desc())
        .limit(25)
        .all()
    )
    acc_logs = (
        AccAuditLog.query.filter(
            AccAuditLog.entity_type == "quotation",
            AccAuditLog.entity_id == str(quotation.id),
        )
        .order_by(AccAuditLog.created_at.desc())
        .limit(25)
        .all()
    )
    entries = []
    for row in crm_logs:
        entries.append(
            {
                "source": "CRM",
                "action": row.action,
                "summary": row.description or row.action,
                "created_at": row.created_at,
            }
        )
    for row in acc_logs:
        entries.append(
            {
                "source": "Accounts",
                "action": row.event_type,
                "summary": row.summary,
                "created_at": row.created_at,
            }
        )
    entries.sort(key=lambda e: e["created_at"] or datetime.datetime.min, reverse=True)
    return entries


def resolve_quotation_client_info(quotation: Quotation, tax_cfg: Optional[dict] = None) -> dict:
    """Resolve display name and secondary subtitle for Customer, AccClient/override, or Lead."""
    if getattr(quotation, "customer", None):
        c = quotation.customer
        name = (c.company or c.name or "").strip()
        sub_parts = [c.name if (c.company and c.name and c.name != name) else None, c.gst_number]
        return {
            "name": name,
            "sub": " · ".join(str(p).strip() for p in sub_parts if p and str(p).strip()),
            "kind": "customer",
        }

    cfg = tax_cfg if isinstance(tax_cfg, dict) else parse_quotation_tax_config(quotation.additional_info)
    cli_ov = cfg.get("client_override") or {}
    ov_company = str(cli_ov.get("company") or "").strip()
    ov_contact = str(cli_ov.get("name") or "").strip()
    if not (ov_company or ov_contact):
        raw_ac_id = cli_ov.get("acc_client_id")
        if raw_ac_id and str(raw_ac_id).isdigit():
            ac_row = AccClient.query.filter_by(id=int(raw_ac_id), is_deleted=False).first()
            if ac_row:
                ov_company = (ac_row.company_name or "").strip()
                ov_contact = (ac_row.contact_name or "").strip()
    if ov_company or ov_contact:
        name = ov_company or ov_contact
        sub_parts = [
            ov_contact if (ov_company and ov_contact and ov_contact != name) else None,
            cli_ov.get("gstin") or cli_ov.get("phone"),
        ]
        return {
            "name": name,
            "sub": " · ".join(str(p).strip() for p in sub_parts if p and str(p).strip()),
            "kind": "acc_client",
        }

    if getattr(quotation, "lead", None):
        ld = quotation.lead
        name = (ld.company or ld.name or "").strip()
        return {
            "name": name,
            "sub": f"Lead: {ld.name}" if (ld.name and name) else "",
            "kind": "lead",
        }

    return {"name": "", "sub": "", "kind": "walkin"}


def build_quotation_pdf_download_filename(quotation: Quotation) -> str:
    """Return a filesystem-safe '<Client Name> - <Quotation Number>.pdf' download filename."""
    client_name = resolve_quotation_client_info(quotation).get("name") or ""

    safe_client = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", client_name)
    safe_client = re.sub(r"\s+", " ", safe_client).strip(" .-_")[:80].strip(" .-_")

    raw_num = str(
        getattr(quotation, "quotation_number", "") or f"Quotation-{getattr(quotation, 'id', '')}"
    ).strip()
    safe_num = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", raw_num)
    safe_num = re.sub(r"\s+", "-", safe_num).strip(" .-") or "quotation"

    if safe_client:
        return f"{safe_client} - {safe_num}.pdf"
    return f"{safe_num}.pdf"
