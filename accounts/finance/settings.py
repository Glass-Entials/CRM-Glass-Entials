"""Accounts Portal Finance Configuration (Quotation/Invoice Numbering, GSTIN, Bank, Custom Fields & Terms)."""

from __future__ import annotations

import os
import uuid

from flask import flash, jsonify, redirect, render_template, request, url_for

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
    AccBankAccount,
    QuotationCustomField,
    QuotationTerm,
    QuotationTermGroup,
    db,
)
from services.finance import get_or_create_finance_settings, static_uploads_dir
from services.finance.quotations_service import soft_delete_finance_record
from utils.security import validate_upload

_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif", "webp"}


def _seed_defaults_for_org(org_id: int) -> None:
    defaults = [
        ("Unloading", "unloading", "text", 0),
        ("Freight & Unloading", "freight_unloading", "text", 1),
        ("Amendment No", "amendment_no", "text", 2),
        ("Measurements", "measurements", "text", 3),
        ("Quote Level", "quote_level", "text", 4),
        ("Sales Source", "sales_source", "text", 5),
        ("Delivery Terms", "delivery_terms", "textarea", 6),
        ("Payment Terms", "payment_terms", "textarea", 7),
        ("Shop Drawings", "shop_drawings", "text", 8),
        ("Project Lead", "project_lead_name", "text", 9),
        ("Application", "application", "text", 10),
        ("Manager in Charge", "manager_in_charge", "text", 11),
        ("References", "references", "text", 12),
        ("Delivery TAT", "delivery_tat", "text", 13),
        ("Mode of Delivery", "mode_of_delivery", "text", 14),
        ("Timeline", "timeline", "text", 15),
        ("Source", "source", "text", 16),
    ]
    for label, key, ftype, order in defaults:
        if not QuotationCustomField.query.filter_by(organization_id=org_id, field_key=key).first():
            db.session.add(
                QuotationCustomField(
                    organization_id=org_id,
                    label=label,
                    field_key=key,
                    field_type=ftype,
                    sort_order=order,
                    is_active=True,
                    is_default_visible=False,
                    is_system=True,
                )
            )

    if not QuotationTermGroup.query.filter_by(organization_id=org_id).first():
        grp = QuotationTermGroup(
            organization_id=org_id,
            name="Annexure-1",
            description="Standard Terms & Conditions",
            sort_order=0,
            is_active=True,
            is_default=True,
        )
        db.session.add(grp)
        db.session.flush()
        sample_terms = [
            ("Validity", "This quotation is valid for 30 days from the date of issue."),
            ("Payment Terms", "50% advance payment at confirmation. Balance before dispatch."),
            ("Delivery", "Delivery timeline communicated upon order confirmation."),
            ("Warranty", "1 year manufacturer warranty against manufacturing defects."),
        ]
        for idx, (title, body) in enumerate(sample_terms):
            db.session.add(
                QuotationTerm(
                    group_id=grp.id,
                    organization_id=org_id,
                    term_title=title,
                    term_body=body,
                    sort_order=idx,
                    is_active=True,
                    version=1,
                )
            )


@acc_finance_bp.route("/finance-settings", methods=["GET", "POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.settings.manage")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def finance_settings():
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Finance Settings")

    settings = get_or_create_finance_settings(crm_org_id)

    if request.method == "POST":
        section = request.form.get("section", "")
        if section == "company":
            settings.company_name = request.form.get("company_name") or None
            settings.company_address = request.form.get("company_address") or None
            settings.company_gstin = request.form.get("company_gstin") or None
            settings.company_pan = request.form.get("company_pan") or None
            settings.company_email = request.form.get("company_email") or None
            settings.company_phone = request.form.get("company_phone") or None
            settings.company_state = request.form.get("company_state") or None
            if request.form.get("remove_banner") == "1":
                settings.company_logo = None
            banner_file = request.files.get("company_banner") or request.files.get("header_banner")
            if banner_file and banner_file.filename:
                _, ext, _ = validate_upload(banner_file, _IMAGE_EXTENSIONS)
                bfname = f"banner_{uuid.uuid4().hex}.{ext}"
                banner_file.save(os.path.join(static_uploads_dir("logos"), bfname))
                settings.company_logo = bfname

            if request.form.get("remove_logo") == "1":
                acc_org.logo_filename = None
            logo_file = request.files.get("company_logo") or request.files.get("header_logo")
            if logo_file and logo_file.filename:
                _, ext, _ = validate_upload(logo_file, _IMAGE_EXTENSIONS)
                lfname = f"logo_{uuid.uuid4().hex}.{ext}"
                logo_file.save(os.path.join(static_uploads_dir("logos"), lfname))
                acc_org.logo_filename = lfname
            flash("Company billing profile, banner & logo saved.", "success")
        elif section == "numbering":
            settings.number_prefix = (request.form.get("number_prefix", "GL").strip().upper() or "GL")
            flash("Numbering prefix saved (existing counters preserved).", "success")
        elif section == "defaults":
            settings.validity_days = int(request.form.get("validity_days") or 30)
            settings.default_gst_rate = float(request.form.get("default_gst_rate") or 18)
            settings.default_sgst_rate = settings.default_gst_rate / 2
            settings.default_cgst_rate = settings.default_gst_rate / 2
            settings.default_igst_rate = settings.default_gst_rate
            settings.default_payment_terms = request.form.get("default_payment_terms") or None
            settings.default_delivery_terms = request.form.get("default_delivery_terms") or None
            settings.default_notes = request.form.get("default_notes") or None
            flash("Default GST & terms saved.", "success")
        elif section == "bank":
            settings.bank_name = request.form.get("bank_name") or None
            settings.bank_account_no = request.form.get("bank_account_no") or None
            settings.bank_ifsc = request.form.get("bank_ifsc") or None
            settings.bank_branch = request.form.get("bank_branch") or None
            settings.beneficiary_name = request.form.get("beneficiary_name") or None
            if settings.bank_name and settings.bank_account_no:
                def_bank = AccBankAccount.query.filter_by(
                    acc_organization_id=acc_org.id,
                    is_default=True,
                    is_active=True,
                    is_deleted=False,
                ).first()
                if def_bank is None:
                    def_bank = AccBankAccount(
                        acc_organization_id=acc_org.id,
                        crm_organization_id=crm_org_id,
                        bank_name=settings.bank_name,
                        account_number=settings.bank_account_no,
                        ifsc_code=settings.bank_ifsc,
                        branch=settings.bank_branch,
                        beneficiary_name=settings.beneficiary_name,
                        account_type="Current",
                        is_default=True,
                        is_active=True,
                        created_by_acc_user_id=acc_user.id,
                    )
                    db.session.add(def_bank)
                else:
                    def_bank.bank_name = settings.bank_name
                    def_bank.account_number = settings.bank_account_no
                    def_bank.ifsc_code = settings.bank_ifsc
                    def_bank.branch = settings.bank_branch
                    def_bank.beneficiary_name = settings.beneficiary_name
            flash("Bank details saved.", "success")
        elif section == "pdf":
            settings.pdf_footer_text = request.form.get("pdf_footer_text") or None
            settings.show_bank_details_on_pdf = request.form.get("show_bank_details_on_pdf") == "1"
            settings.show_signature_on_pdf = request.form.get("show_signature_on_pdf") == "1"
            settings.default_signature_label = request.form.get("default_signature_label", "Authorised Signatory")
            sig_file = request.files.get("default_signature")
            if sig_file and sig_file.filename:
                _, ext, _ = validate_upload(sig_file, _IMAGE_EXTENSIONS)
                fname = f"defaultsig_{uuid.uuid4().hex}.{ext}"
                sig_file.save(os.path.join(static_uploads_dir("signatures"), fname))
                settings.default_signature_path = fname
            flash("PDF settings saved.", "success")

        record_audit_event(
            event_type="finance.settings.updated",
            summary=f"Updated finance settings section '{section}'",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            actor_crm_user_id=acc_user.crm_user_id,
            entity_type="quotation_settings",
            entity_id=settings.id,
            standalone=False,
        )
        db.session.commit()
        return redirect(url_for("acc_finance.finance_settings"))

    custom_fields = (
        QuotationCustomField.query.filter_by(
            organization_id=crm_org_id, is_active=True, is_deleted=False
        )
        .order_by(QuotationCustomField.sort_order)
        .all()
    )
    term_groups = (
        QuotationTermGroup.query.filter_by(
            organization_id=crm_org_id, is_active=True, is_deleted=False
        )
        .order_by(QuotationTermGroup.sort_order)
        .all()
    )
    return render_template(
        "finance/finance_settings.html",
        org=acc_org,
        settings=settings,
        custom_fields=custom_fields,
        term_groups=term_groups,
    )


@acc_finance_bp.route("/finance-settings/seed-defaults", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.settings.manage")
def seed_finance_defaults():
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Finance Settings")
    _seed_defaults_for_org(crm_org_id)
    record_audit_event(
        event_type="finance.settings.seeded_defaults",
        summary="Seeded default Quotation custom fields & Annexure-1 terms",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        standalone=False,
    )
    db.session.commit()
    flash("Default quotation custom fields and Annexure-1 terms seeded.", "success")
    return redirect(url_for("acc_finance.finance_settings"))


@acc_finance_bp.route("/finance-settings/custom-fields", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.settings.manage")
def create_custom_field():
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False}), 400
    label = (request.form.get("label") or "").strip()
    if not label:
        flash("Field label is required.", "error")
        return redirect(url_for("acc_finance.finance_settings"))
    raw_key = (request.form.get("field_key") or label.lower().replace(" ", "_")).strip()
    field_key = "".join(c if (c.isalnum() or c == "_") else "_" for c in raw_key)[:50] or "custom_field"
    if not QuotationCustomField.query.filter_by(
        organization_id=crm_org_id, field_key=field_key, is_deleted=False
    ).first():
        db.session.add(
            QuotationCustomField(
                organization_id=crm_org_id,
                label=label[:100],
                field_key=field_key,
                field_type=request.form.get("field_type", "text"),
                is_active=True,
                is_default_visible=request.form.get("is_default_visible") == "1",
                sort_order=QuotationCustomField.query.filter_by(
                    organization_id=crm_org_id, is_deleted=False
                ).count(),
            )
        )
        record_audit_event(
            event_type="finance.custom_field.created",
            summary=f"Created quotation custom field '{label}'",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            standalone=False,
        )
        db.session.commit()
        flash("Custom field added.", "success")
    else:
        flash("Custom field key already exists.", "error")
    return redirect(url_for("acc_finance.finance_settings"))


@acc_finance_bp.route("/finance-settings/terms/groups", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.settings.manage")
def create_term_group():
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Finance Settings")
    name = (request.form.get("name") or "").strip()
    if name:
        db.session.add(
            QuotationTermGroup(
                organization_id=crm_org_id,
                name=name[:100],
                description=(request.form.get("description") or "").strip() or None,
                is_active=True,
                is_default=request.form.get("is_default") == "1",
                sort_order=QuotationTermGroup.query.filter_by(
                    organization_id=crm_org_id, is_deleted=False
                ).count(),
            )
        )
        record_audit_event(
            event_type="finance.term_group.created",
            summary=f"Created terms group '{name}'",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            standalone=False,
        )
        db.session.commit()
        flash("Terms group added.", "success")
    return redirect(url_for("acc_finance.finance_settings"))


@acc_finance_bp.route("/finance-settings/terms/add", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.settings.manage")
def create_term():
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Finance Settings")
    group_id = request.form.get("group_id", type=int)
    grp = QuotationTermGroup.query.filter_by(
        id=group_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    title = (request.form.get("term_title") or "").strip()
    body = (request.form.get("term_body") or "").strip()
    if title and body:
        db.session.add(
            QuotationTerm(
                group_id=grp.id,
                organization_id=crm_org_id,
                term_title=title[:150],
                term_body=body,
                is_active=True,
                sort_order=len(grp.terms),
            )
        )
        record_audit_event(
            event_type="finance.term.created",
            summary=f"Added term '{title}' to '{grp.name}'",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            standalone=False,
        )
        db.session.commit()
        flash("Term added.", "success")
    return redirect(url_for("acc_finance.finance_settings"))


@acc_finance_bp.route("/finance-settings/terms/<int:term_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.settings.manage")
def delete_term(term_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Finance Settings")
    term = QuotationTerm.query.filter_by(
        id=term_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    soft_delete_finance_record(term, deactivate=True)
    record_audit_event(
        event_type="finance.term.soft_deleted",
        summary=f"Soft-deleted term #{term_id} ({term.term_title})",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="quotation_term",
        entity_id=term.id,
        standalone=False,
    )
    db.session.commit()
    flash("Term removed (soft-deleted).", "info")
    return redirect(url_for("acc_finance.finance_settings"))


@acc_finance_bp.route("/finance-settings/custom-fields/<int:field_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.settings.manage")
def delete_custom_field(field_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Finance Settings")
    cf = QuotationCustomField.query.filter_by(
        id=field_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    soft_delete_finance_record(cf, deactivate=True)
    record_audit_event(
        event_type="finance.custom_field.soft_deleted",
        summary=f"Soft-deleted custom field '{cf.label}'",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="quotation_custom_field",
        entity_id=cf.id,
        standalone=False,
    )
    db.session.commit()
    flash(f"Custom field '{cf.label}' moved to Trash.", "info")
    return redirect(url_for("acc_finance.finance_settings"))


@acc_finance_bp.route("/finance-settings/terms/groups/<int:group_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("org.settings.manage")
def delete_term_group(group_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Finance Settings")
    grp = QuotationTermGroup.query.filter_by(
        id=group_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    soft_delete_finance_record(grp, deactivate=True)
    record_audit_event(
        event_type="finance.term_group.soft_deleted",
        summary=f"Soft-deleted terms group '{grp.name}'",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="quotation_term_group",
        entity_id=grp.id,
        standalone=False,
    )
    db.session.commit()
    flash(f"Terms group '{grp.name}' moved to Trash.", "info")
    return redirect(url_for("acc_finance.finance_settings"))
