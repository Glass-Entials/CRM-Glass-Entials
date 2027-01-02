"""Accounts Portal Quotations routes (CRUD, lifecycle, Proforma, PDF, & Invoice conversion)."""

from __future__ import annotations

import datetime
import io
import json
import os
import traceback

from sqlalchemy.orm import joinedload

from flask import (
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from werkzeug.exceptions import HTTPException

from accounts.finance import (
    acc_finance_bp,
    get_finance_crm_context,
    list_org_products,
    render_crm_link_required_page,
)
from accounts.security import (
    acc_login_required,
    limit_by_user,
    require_acc_permissions,
    require_active_org,
)
from accounts.security.audit import record_audit_event
from accounts.security.permissions import can_edit_draft_voucher
from model import (
    AccAdditionalCharge,
    AccBankAccount,
    AccClient,
    AccQuotationInvoiceLink,
    AccQuotationTerm,
    AccUpiAccount,
    ActivityLog,
    Customer,
    Employee,
    Invoice,
    Lead,
    Project,
    Quotation,
    QuotationAttachment,
    QuotationCustomField,
    QuotationDocType,
    QuotationStatus,
    QuotationTermGroup,
    db,
)
from services.finance import (
    get_or_create_finance_settings,
    resolve_actor_employee_id,
    static_uploads_dir,
)
from services.finance.quotations_service import (
    INDIAN_STATES,
    NUMBER_FORMAT_LOCALES,
    WORLD_CURRENCIES,
    advance_counter_if_matching,
    build_header_field_catalog,
    build_quotation_display_columns,
    build_quotation_pdf_download_filename,
    build_quotation_term_sections,
    build_upi_qr_data_uri,
    calc_quotation_totals,
    convert_quotation_to_invoice,
    duplicate_quotation,
    filter_active_attachments,
    generate_quotation_number,
    get_history_logs_for_quotation,
    get_org_quotation_branding_defaults,
    list_org_additional_charges,
    list_org_payment_accounts,
    list_quotation_terms_for_form,
    list_saved_acc_terms_for_view,
    next_available_quotation_seq,
    parse_quotation_tax_config,
    render_quotation_pdf_bytes,
    resolve_quotation_client_info,
    save_quotation_from_form,
    serialize_acc_quotation_term,
    serialize_additional_charge,
    serialize_bank_account,
    serialize_upi_account,
    soft_delete_acc_record,
    soft_delete_finance_record,
    sync_default_bank_to_settings,
)
from utils.number_words import number_to_words


@acc_finance_bp.route("/quotations/", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_list():
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Quotations")

    status_filter = request.args.get("status", "all").strip()
    doc_type_filter = request.args.get("doc_type", "all").strip()
    search = request.args.get("q", "").strip()

    q = (
        Quotation.query.options(
            joinedload(Quotation.customer),
            joinedload(Quotation.lead),
        )
        .filter(Quotation.organization_id == crm_org_id, Quotation.is_deleted.is_(False))
    )
    if status_filter != "all":
        try:
            q = q.filter(Quotation.status == QuotationStatus(status_filter))
        except ValueError:
            pass
    if doc_type_filter != "all":
        try:
            q = q.filter(Quotation.doc_type == QuotationDocType(doc_type_filter))
        except ValueError:
            pass
    if search:
        like = f"%{search}%"
        q = q.outerjoin(Customer, Quotation.customer_id == Customer.id).outerjoin(
            Lead, Quotation.lead_id == Lead.id
        ).filter(
            db.or_(
                Quotation.quotation_number.ilike(like),
                Quotation.quotation_title.ilike(like),
                Customer.name.ilike(like),
                Customer.company.ilike(like),
                Lead.name.ilike(like),
                Lead.company.ilike(like),
                Quotation.additional_info.ilike(like),
            )
        )

    quotations = q.order_by(Quotation.created_at.desc(), Quotation.id.desc()).all()
    client_info_map = {q_row.id: resolve_quotation_client_info(q_row) for q_row in quotations}
    all_rows = Quotation.query.filter_by(organization_id=crm_org_id, is_deleted=False).all()
    total_cnt = len(all_rows)
    draft_rows = [r for r in all_rows if r.status == QuotationStatus.DRAFT]
    sent_rows = [r for r in all_rows if r.status == QuotationStatus.SENT]
    accepted_rows = [r for r in all_rows if r.status == QuotationStatus.ACCEPTED]
    rejected_rows = [r for r in all_rows if r.status == QuotationStatus.REJECTED]
    accepted_cnt = len(accepted_rows)
    stats = {
        "total": total_cnt,
        "draft": len(draft_rows),
        "sent": len(sent_rows),
        "accepted": accepted_cnt,
        "rejected": len(rejected_rows),
        "total_value": sum(float(r.total_amount or 0) for r in all_rows),
        "draft_value": sum(float(r.total_amount or 0) for r in draft_rows),
        "sent_value": sum(float(r.total_amount or 0) for r in sent_rows),
        "accepted_value": sum(float(r.total_amount or 0) for r in accepted_rows),
        "rejected_value": sum(float(r.total_amount or 0) for r in rejected_rows),
        "pipeline_value": sum(float(r.total_amount or 0) for r in (draft_rows + sent_rows)),
        "filtered_count": len(quotations),
        "filtered_value": sum(float(r.total_amount or 0) for r in quotations),
        "conversion_rate": round((accepted_cnt / total_cnt) * 100, 1) if total_cnt else 0.0,
    }

    links = AccQuotationInvoiceLink.query.filter_by(
        acc_organization_id=acc_org.id, is_deleted=False
    ).all()
    active_inv_ids = {
        int(i.id)
        for i in Invoice.query.filter_by(organization_id=crm_org_id, is_deleted=False).all()
    }
    converted_invoice_map = {
        int(lk.quotation_id): int(lk.invoice_id)
        for lk in links
        if int(lk.invoice_id) in active_inv_ids
    }

    settings = get_or_create_finance_settings(crm_org_id)
    return render_template(
        "finance/quotation_list.html",
        org=acc_org,
        quotations=quotations,
        client_info_map=client_info_map,
        stats=stats,
        status_filter=status_filter,
        doc_type_filter=doc_type_filter,
        search=search,
        settings=settings,
        converted_invoice_map=converted_invoice_map,
        now=datetime.datetime.now(),
    )


@acc_finance_bp.route("/quotations/new", methods=["GET", "POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.create")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def add_quotation():
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Quotations")

    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id)

    if request.method == "POST":
        if not actor_emp_id:
            flash("No active CRM employee record is available to bind this quotation.", "error")
            return redirect(url_for("acc_finance.add_quotation"))
        try:
            submitted_number = request.form.get("quotation_number", "").strip()
            auto_preview_number = request.form.get("auto_preview_number", "").strip()

            if submitted_number:
                conflict = Quotation.query.filter_by(quotation_number=submitted_number).first()
                if conflict:
                    if auto_preview_number and submitted_number == auto_preview_number:
                        initial_number = generate_quotation_number(crm_org_id)
                    else:
                        flash(
                            f"Quotation number '{submitted_number}' is already in use. Please choose another.",
                            "error",
                        )
                        return redirect(url_for("acc_finance.add_quotation"))
                else:
                    initial_number = submitted_number
                    advance_counter_if_matching(crm_org_id, initial_number)
            else:
                initial_number = generate_quotation_number(crm_org_id)

            quotation = Quotation(
                quotation_number=initial_number,
                organization_id=crm_org_id,
                created_by=actor_emp_id,
            )
            db.session.add(quotation)
            db.session.flush()

            save_quotation_from_form(
                quotation,
                request.form,
                request.files,
                crm_org_id,
                actor_emp_id,
                allow_number_change=False,
            )

            db.session.add(
                ActivityLog(
                    action="quotation_created",
                    entity_type="quotation",
                    entity_id=quotation.id,
                    entity_name=quotation.quotation_number,
                    description=f"Created {quotation.doc_type_display} {quotation.quotation_number} via Accounts",
                    actor_id=actor_emp_id,
                    organization_id=crm_org_id,
                )
            )

            if quotation.lead_id:
                try:
                    from accounts.security.db_guard import accounts_oms_reconcile_context
                    from services.lead_workflow_service import LeadWorkflowService

                    lead_obj = Lead.query.filter_by(
                        id=quotation.lead_id, organization_id=crm_org_id, is_deleted=False
                    ).first()
                    if lead_obj:
                        with accounts_oms_reconcile_context():
                            LeadWorkflowService.save_quotation_details(
                                org_id=crm_org_id,
                                lead=lead_obj,
                                quotation_id=quotation.id,
                                external_ref=quotation.quotation_number,
                                external_amount=float(quotation.total_amount or 0),
                                files=[],
                                actor_id=actor_emp_id,
                            )
                            db.session.flush()
                except Exception:
                    current_app.logger.warning("LeadWorkflow quote sync skipped", exc_info=True)

            record_audit_event(
                event_type="finance.quotation.created",
                summary=f"Created quotation {quotation.quotation_number} (₹{float(quotation.total_amount or 0):,.2f})",
                acc_organization_id=acc_org.id,
                actor_acc_user_id=acc_user.id,
                actor_crm_user_id=acc_user.crm_user_id,
                entity_type="quotation",
                entity_id=quotation.id,
                meta={"quotation_number": quotation.quotation_number, "total_amount": quotation.total_amount},
                standalone=False,
            )
            db.session.commit()
            flash(
                f"{quotation.doc_type_display} {quotation.quotation_number} created.",
                "success",
            )
            if request.form.get("save_and_new"):
                return redirect(url_for("acc_finance.add_quotation"))
            return redirect(url_for("acc_finance.view_quotation", quotation_id=quotation.id))
        except HTTPException:
            db.session.rollback()
            raise
        except Exception as exc:
            db.session.rollback()
            current_app.logger.error("Accounts quotation create error: %s\n%s", exc, traceback.format_exc())
            flash(f"Could not create quotation: {exc}", "error")

    settings = get_or_create_finance_settings(crm_org_id)
    customers = Customer.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Customer.name.asc()).all()
    leads = Lead.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Lead.name.asc()).all()
    projects = Project.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Project.name.asc()).all()
    products = list_org_products(crm_org_id)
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
    default_term_ids = [
        t.id for tg in term_groups if tg.is_default for t in tg.terms if t.is_active
    ]
    _, _, _, next_number = next_available_quotation_seq(crm_org_id, settings)

    prefill_lead_id = request.args.get("lead_id", type=int)
    prefill_lead = (
        Lead.query.filter_by(id=prefill_lead_id, organization_id=crm_org_id, is_deleted=False).first()
        if prefill_lead_id
        else None
    )
    prefill_customer_id = request.args.get("customer_id", type=int)
    if (
        not prefill_customer_id
        and prefill_lead
        and prefill_lead.converted_customer
        and not prefill_lead.converted_customer.is_deleted
    ):
        prefill_customer_id = prefill_lead.converted_customer.id

    today_date = datetime.date.today()
    default_valid_days = max(1, int(getattr(settings, "validity_days", None) or 30))
    default_due_date = today_date + datetime.timedelta(days=default_valid_days)
    last_quote = (
        Quotation.query.filter_by(organization_id=crm_org_id, is_deleted=False)
        .order_by(Quotation.id.desc())
        .first()
    )

    acc_clients = (
        AccClient.query.filter_by(
            acc_organization_id=acc_org.id, is_active=True, is_deleted=False
        )
        .order_by(AccClient.company_name.asc(), AccClient.contact_name.asc())
        .all()
    )
    bank_accounts, upi_accounts = list_org_payment_accounts(acc_org.id, settings=settings)
    default_bank = next((b for b in bank_accounts if b.get("is_default")), bank_accounts[0] if bank_accounts else None)
    default_upi = next((u for u in upi_accounts if u.get("is_default")), upi_accounts[0] if upi_accounts else None)
    acc_quotation_terms, acc_default_terms = list_quotation_terms_for_form(acc_org.id, quotation=None)
    additional_charge_services = list_org_additional_charges(acc_org.id)
    return render_template(
        "finance/quotation_form.html",
        org=acc_org,
        quotation=None,
        settings=settings,
        customers=customers,
        acc_clients=acc_clients,
        bank_accounts=bank_accounts,
        upi_accounts=upi_accounts,
        additional_charge_services=additional_charge_services,
        acc_quotation_terms=acc_quotation_terms,
        acc_default_terms=acc_default_terms,
        leads=leads,
        projects=projects,
        products=products,
        custom_fields=custom_fields,
        term_groups=term_groups,
        default_term_ids=default_term_ids,
        attached_term_ids=default_term_ids,
        next_number=next_number,
        last_quote=last_quote,
        today=today_date,
        default_due_date=default_due_date,
        existing_signature=None,
        has_dimensions=False,
        mode="create",
        prefill_lead=prefill_lead,
        prefill_customer_id=prefill_customer_id,
        tax_cfg=parse_quotation_tax_config(
            None,
            settings.company_state or "",
            settings=settings,
            default_bank=default_bank,
            default_upi=default_upi,
            default_branding=get_org_quotation_branding_defaults(
                crm_org_id, acc_org=acc_org, settings=settings
            ),
        ),
        header_cf_catalog=build_header_field_catalog(None, custom_fields),
        indian_states=INDIAN_STATES,
        world_currencies=WORLD_CURRENCIES,
        number_format_locales=NUMBER_FORMAT_LOCALES,
    )


@acc_finance_bp.route("/quotations/<int:quotation_id>/edit", methods=["GET", "POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def edit_quotation(quotation_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Quotations")

    quotation = Quotation.query.filter_by(
        id=quotation_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()

    member = g.active_acc_member
    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id)
    if not can_edit_draft_voucher(
        member.role,
        actor_acc_user_id=actor_emp_id or acc_user.id,
        draft_created_by_acc_user_id=quotation.created_by,
    ):
        abort(403)

    if request.method == "POST":
        try:
            save_quotation_from_form(
                quotation,
                request.form,
                request.files,
                crm_org_id,
                actor_emp_id or quotation.created_by,
                allow_number_change=True,
            )
            db.session.add(
                ActivityLog(
                    action="quotation_updated",
                    entity_type="quotation",
                    entity_id=quotation.id,
                    entity_name=quotation.quotation_number,
                    description=f"Updated {quotation.doc_type_display} {quotation.quotation_number} via Accounts",
                    actor_id=actor_emp_id or quotation.created_by,
                    organization_id=crm_org_id,
                )
            )
            record_audit_event(
                event_type="finance.quotation.updated",
                summary=f"Updated quotation {quotation.quotation_number} (₹{float(quotation.total_amount or 0):,.2f})",
                acc_organization_id=acc_org.id,
                actor_acc_user_id=acc_user.id,
                actor_crm_user_id=acc_user.crm_user_id,
                entity_type="quotation",
                entity_id=quotation.id,
                standalone=False,
            )
            db.session.commit()
            flash(f"Quotation {quotation.quotation_number} updated.", "success")
            return redirect(url_for("acc_finance.view_quotation", quotation_id=quotation.id))
        except ValueError as ve:
            db.session.rollback()
            flash(str(ve), "error")
            return redirect(url_for("acc_finance.edit_quotation", quotation_id=quotation.id))
        except HTTPException:
            db.session.rollback()
            raise
        except Exception as exc:
            db.session.rollback()
            current_app.logger.error("Accounts quotation edit error: %s", exc, exc_info=True)
            flash(f"Could not update quotation: {exc}", "error")

    settings = get_or_create_finance_settings(crm_org_id)
    customers = Customer.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Customer.name.asc()).all()
    leads = Lead.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Lead.name.asc()).all()
    projects = Project.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Project.name.asc()).all()
    products = list_org_products(crm_org_id)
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
    attached_term_ids = [tl.term_id for tl in quotation.term_links if tl.term_id]
    has_dimensions = any(
        (it.formula_type == "area_sqft") or float(it.width or 0) > 0 or float(it.height or 0) > 0
        for it in (quotation.items or [])
    )
    existing_signature = quotation.signatures[0] if quotation.signatures else None
    last_quote = (
        Quotation.query.filter(
            Quotation.organization_id == crm_org_id,
            Quotation.is_deleted.is_(False),
            Quotation.id != quotation.id,
        )
        .order_by(Quotation.id.desc())
        .first()
    )

    acc_clients = (
        AccClient.query.filter_by(
            acc_organization_id=acc_org.id, is_active=True, is_deleted=False
        )
        .order_by(AccClient.company_name.asc(), AccClient.contact_name.asc())
        .all()
    )
    bank_accounts, upi_accounts = list_org_payment_accounts(acc_org.id, settings=settings)
    default_bank = next((b for b in bank_accounts if b.get("is_default")), bank_accounts[0] if bank_accounts else None)
    default_upi = next((u for u in upi_accounts if u.get("is_default")), upi_accounts[0] if upi_accounts else None)
    acc_quotation_terms, acc_default_terms = list_quotation_terms_for_form(acc_org.id, quotation=quotation)
    additional_charge_services = list_org_additional_charges(acc_org.id)
    resolved_tax_cfg = parse_quotation_tax_config(
        quotation,
        settings.company_state or "",
        settings=settings,
        default_bank=default_bank,
        default_upi=default_upi,
    )
    return render_template(
        "finance/quotation_form.html",
        org=acc_org,
        quotation=quotation,
        settings=settings,
        customers=customers,
        acc_clients=acc_clients,
        bank_accounts=bank_accounts,
        upi_accounts=upi_accounts,
        additional_charge_services=additional_charge_services,
        acc_quotation_terms=acc_quotation_terms,
        acc_default_terms=acc_default_terms,
        active_attachments=filter_active_attachments(quotation, resolved_tax_cfg),
        leads=leads,
        projects=projects,
        products=products,
        custom_fields=custom_fields,
        term_groups=term_groups,
        default_term_ids=attached_term_ids,
        attached_term_ids=attached_term_ids,
        next_number=quotation.quotation_number,
        last_quote=last_quote,
        today=datetime.date.today(),
        default_due_date=quotation.due_date.date() if quotation.due_date else None,
        existing_signature=existing_signature,
        has_dimensions=has_dimensions,
        mode="edit",
        prefill_lead=None,
        prefill_customer_id=quotation.customer_id,
        tax_cfg=resolved_tax_cfg,
        header_cf_catalog=build_header_field_catalog(quotation, custom_fields),
        indian_states=INDIAN_STATES,
        world_currencies=WORLD_CURRENCIES,
        number_format_locales=NUMBER_FORMAT_LOCALES,
    )


@acc_finance_bp.route("/quotations/<int:quotation_id>", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def view_quotation(quotation_id: int):
    acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Quotations")

    quotation = Quotation.query.filter_by(
        id=quotation_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    settings = get_or_create_finance_settings(crm_org_id)
    term_sections = build_quotation_term_sections(quotation)
    signature = quotation.signatures[0] if quotation.signatures else None
    history_logs = get_history_logs_for_quotation(quotation, crm_org_id)

    link = AccQuotationInvoiceLink.query.filter_by(
        acc_organization_id=acc_org.id, quotation_id=quotation.id, is_deleted=False
    ).first()
    linked_invoice = (
        Invoice.query.filter_by(
            id=link.invoice_id, organization_id=crm_org_id, is_deleted=False
        ).first()
        if link
        else None
    )
    customers = Customer.query.filter_by(organization_id=crm_org_id, is_deleted=False).order_by(Customer.name.asc()).all()

    subtotal_val = float(quotation.subtotal or 0)
    raw_disc = float(quotation.total_discount or 0)
    if (quotation.total_discount_type or "flat") == "percent":
        discount_amount_display = subtotal_val * raw_disc / 100.0
    else:
        discount_amount_display = raw_disc

    resolved_tax_cfg = parse_quotation_tax_config(quotation, settings.company_state or "", settings=settings)
    acc_quotation_terms = list_saved_acc_terms_for_view(quotation)
    from_ov = resolved_tax_cfg.get("from_override") or {}
    upi_cfg = resolved_tax_cfg.get("upi") or {}
    upi_qr_uri = ""
    if upi_cfg.get("show"):
        custom_qr_fname = (upi_cfg.get("qr_image_path") or "").strip()
        if custom_qr_fname:
            upi_qr_uri = url_for("acc_finance.finance_media", folder="logos", filename=custom_qr_fname)
        elif upi_cfg.get("upi_id"):
            upi_qr_uri = build_upi_qr_data_uri(
                upi_cfg.get("upi_id") or "",
                payee_name=(from_ov.get("name") or settings.company_name or acc_org.name or "GlassEntials").strip(),
                amount=float(quotation.total_amount or 0),
                let_pay_any_amount=bool(upi_cfg.get("let_pay_any_amount", True)),
                currency=resolved_tax_cfg.get("currency") or "INR",
            )
    return render_template(
        "finance/quotation_view.html",
        org=acc_org,
        quotation=quotation,
        settings=settings,
        term_sections=term_sections,
        acc_quotation_terms=acc_quotation_terms,
        signature=signature,
        history_logs=history_logs,
        linked_invoice=linked_invoice,
        customers=customers,
        discount_amount_display=discount_amount_display,
        tax_cfg=resolved_tax_cfg,
        upi_qr_uri=upi_qr_uri,
        active_attachments=filter_active_attachments(quotation, resolved_tax_cfg),
        display_cols=build_quotation_display_columns(resolved_tax_cfg),
    )


@acc_finance_bp.route("/quotations/<int:quotation_id>/status", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.post")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def update_quotation_status(quotation_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM org link required"}), 400

    quotation = Quotation.query.filter_by(
        id=quotation_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    payload = (request.get_json(silent=True) if request.is_json else None) or request.form
    new_status = payload.get("status")
    try:
        quotation.status = QuotationStatus(new_status)
        if quotation.lead_id:
            try:
                from services.lead_workflow_service import LeadWorkflowService

                l_obj = Lead.query.filter_by(
                    id=quotation.lead_id, organization_id=crm_org_id, is_deleted=False
                ).first()
                if l_obj:
                    emp_id = resolve_actor_employee_id(acc_user, crm_org_id)
                    if quotation.status in (QuotationStatus.SENT, QuotationStatus.ACCEPTED):
                        LeadWorkflowService.update_quotation_workflow_status(
                            crm_org_id, l_obj, "SENT_TO_CUSTOMER", emp_id
                        )
                    else:
                        LeadWorkflowService.save_quotation_details(
                            crm_org_id,
                            l_obj,
                            quotation.id,
                            quotation.quotation_number,
                            float(quotation.total_amount or 0),
                            [],
                            emp_id,
                        )
            except Exception:
                pass
        record_audit_event(
            event_type="finance.quotation.status_changed",
            summary=f"Changed quotation {quotation.quotation_number} status to {quotation.status.value}",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            actor_crm_user_id=acc_user.crm_user_id,
            entity_type="quotation",
            entity_id=quotation.id,
            meta={"status": quotation.status.value},
            standalone=False,
        )
        db.session.commit()
        if request.is_json:
            return jsonify({"success": True, "status": quotation.status.value})
        flash(f"Quotation status updated to {quotation.status.value}.", "success")
    except Exception as exc:
        db.session.rollback()
        if request.is_json:
            return jsonify({"success": False, "error": str(exc)}), 400
        flash("Invalid quotation status.", "error")
    return redirect(url_for("acc_finance.view_quotation", quotation_id=quotation.id))


@acc_finance_bp.route("/quotations/<int:quotation_id>/duplicate", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.create")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def duplicate_quotation_route(quotation_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Quotations")

    src = Quotation.query.filter_by(
        id=quotation_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id) or src.created_by
    try:
        new_q = duplicate_quotation(src, org_id=crm_org_id, actor_employee_id=actor_emp_id)
        record_audit_event(
            event_type="finance.quotation.duplicated",
            summary=f"Duplicated {src.quotation_number} as {new_q.quotation_number}",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            actor_crm_user_id=acc_user.crm_user_id,
            entity_type="quotation",
            entity_id=new_q.id,
            standalone=False,
        )
        db.session.commit()
        flash(f"Duplicated as {new_q.quotation_number}.", "success")
        return redirect(url_for("acc_finance.edit_quotation", quotation_id=new_q.id))
    except Exception as exc:
        db.session.rollback()
        flash(f"Could not duplicate quotation: {exc}", "error")
        return redirect(url_for("acc_finance.view_quotation", quotation_id=src.id))


@acc_finance_bp.route("/quotations/<int:quotation_id>/convert-proforma", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.post")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def convert_to_proforma(quotation_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Quotations")

    quotation = Quotation.query.filter_by(
        id=quotation_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    quotation.doc_type = QuotationDocType.PROFORMA_INVOICE
    quotation.quotation_title = "Proforma Invoice"
    record_audit_event(
        event_type="finance.quotation.converted_proforma",
        summary=f"Converted {quotation.quotation_number} to Proforma Invoice",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="quotation",
        entity_id=quotation.id,
        standalone=False,
    )
    db.session.commit()
    flash("Converted to Proforma Invoice.", "success")
    return redirect(url_for("acc_finance.view_quotation", quotation_id=quotation.id))


@acc_finance_bp.route("/quotations/<int:quotation_id>/convert-invoice", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.post")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def convert_to_invoice(quotation_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Quotations")

    quotation = Quotation.query.filter_by(
        id=quotation_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id) or quotation.created_by
    cust_override = request.form.get("customer_id", type=int)

    try:
        invoice = convert_quotation_to_invoice(
            quotation=quotation,
            acc_org=acc_org,
            acc_user=acc_user,
            actor_employee_id=actor_emp_id,
            customer_id=cust_override,
            notes=request.form.get("notes"),
        )
        record_audit_event(
            event_type="finance.quotation.converted_to_invoice",
            summary=f"Converted quotation {quotation.quotation_number} to Invoice {invoice.invoice_number}",
            acc_organization_id=acc_org.id,
            actor_acc_user_id=acc_user.id,
            actor_crm_user_id=acc_user.crm_user_id,
            entity_type="invoice",
            entity_id=invoice.id,
            meta={"quotation_id": quotation.id, "invoice_number": invoice.invoice_number},
            standalone=False,
        )
        db.session.commit()
        flash(f"Converted to Invoice {invoice.invoice_number}.", "success")
        return redirect(url_for("acc_finance.view_invoice", invoice_id=invoice.id))
    except ValueError as ve:
        db.session.rollback()
        flash(str(ve), "error")
        return redirect(url_for("acc_finance.view_quotation", quotation_id=quotation.id))


@acc_finance_bp.route("/quotations/<int:quotation_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.reverse")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def delete_quotation(quotation_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Quotations")

    quotation = Quotation.query.filter_by(
        id=quotation_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    actor_emp_id = resolve_actor_employee_id(acc_user, crm_org_id)
    soft_delete_finance_record(
        quotation,
        deleted_by_emp_id=actor_emp_id,
        deleted_by_acc_user_id=acc_user.id,
    )
    record_audit_event(
        event_type="finance.quotation.deleted",
        summary=f"Soft-deleted quotation {quotation.quotation_number}",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="quotation",
        entity_id=quotation.id,
        standalone=False,
    )
    db.session.commit()
    flash(f"Quotation {quotation.quotation_number} deleted.", "info")
    return redirect(url_for("acc_finance.quotation_list"))


@acc_finance_bp.route("/quotations/<int:quotation_id>/pdf", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_pdf(quotation_id: int):
    _acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return render_crm_link_required_page("Quotations")

    quotation = Quotation.query.filter_by(
        id=quotation_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    settings = get_or_create_finance_settings(crm_org_id)
    try:
        pdf_bytes = render_quotation_pdf_bytes(quotation, settings)
        return send_file(
            io.BytesIO(pdf_bytes),
            mimetype="application/pdf",
            as_attachment=request.args.get("download") == "1",
            download_name=build_quotation_pdf_download_filename(quotation),
        )
    except Exception as exc:
        current_app.logger.error("Quotation PDF error: %s", exc, exc_info=True)
        flash(f"Could not generate PDF: {exc}", "error")
        return redirect(url_for("acc_finance.view_quotation", quotation_id=quotation.id))


@acc_finance_bp.route("/quotations/api/next-number", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def quotation_api_next_number():
    _acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"number": ""}), 400
    settings = get_or_create_finance_settings(crm_org_id)
    _, _, _, candidate = next_available_quotation_seq(crm_org_id, settings)
    return jsonify({"number": candidate})


@acc_finance_bp.route("/quotations/api/customer/<int:customer_id>", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def quotation_api_customer(customer_id: int):
    _acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"error": "crm_link_required"}), 400
    c = Customer.query.filter_by(
        id=customer_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    return jsonify(
        {
            "id": c.id,
            "name": c.name,
            "email": c.email,
            "phone": c.phone_number,
            "address": c.address or "",
            "city": c.city or "",
            "state": c.state or "",
            "gstin": c.gst_number or "",
            "company": c.company or "",
            "trade_name": c.trade_name or "",
        }
    )


@acc_finance_bp.route("/quotations/api/clients/create", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_api_create_client():
    """Persist a newly created Accounts-scoped client inside `acc_client`."""
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM organization link required"}), 400

    payload = (request.get_json(silent=True) if request.is_json else None) or request.form
    company_name = str(payload.get("company") or payload.get("company_name") or "").strip()[:200]
    contact_name = str(payload.get("name") or payload.get("contact_name") or "").strip()[:150]
    if not contact_name and not company_name:
        return jsonify({"success": False, "error": "Please enter a Contact Name or Company Name."}), 400
    if not contact_name:
        contact_name = company_name

    client_obj = AccClient(
        acc_organization_id=acc_org.id,
        crm_organization_id=crm_org_id,
        company_name=company_name or None,
        contact_name=contact_name,
        phone=str(payload.get("phone") or "").strip()[:30] or None,
        email=str(payload.get("email") or "").strip()[:120] or None,
        gstin=str(payload.get("gstin") or "").strip().upper()[:20] or None,
        pan=str(payload.get("pan") or "").strip().upper()[:15] or None,
        address=str(payload.get("address") or "").strip()[:500] or None,
        city=str(payload.get("city") or "").strip()[:100] or None,
        state=str(payload.get("state") or "").strip()[:100] or None,
        pincode=str(payload.get("pincode") or "").strip()[:20] or None,
        is_active=True,
        created_by_acc_user_id=acc_user.id,
    )
    db.session.add(client_obj)
    db.session.flush()
    record_audit_event(
        event_type="finance.client.created",
        summary=f"Created Accounts client '{company_name or contact_name}'",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="acc_client",
        entity_id=client_obj.id,
        standalone=False,
    )
    db.session.commit()

    return (
        jsonify(
            {
                "success": True,
                "client": {
                    "id": client_obj.id,
                    "value": f"acc_client:{client_obj.id}",
                    "source_type": "acc_client",
                    "company": client_obj.company_name or "",
                    "name": client_obj.contact_name or "",
                    "phone": client_obj.phone or "",
                    "email": client_obj.email or "",
                    "gstin": client_obj.gstin or "",
                    "pan": client_obj.pan or "",
                    "address": client_obj.address or "",
                    "city": client_obj.city or "",
                    "state": client_obj.state or "",
                    "pincode": client_obj.pincode or "",
                },
            }
        ),
        201,
    )


@acc_finance_bp.route("/quotations/api/bank-accounts/save", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_api_save_bank_account():
    """Create or update an organization-scoped Bank Account in `acc_bank_account`."""
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM organization link required"}), 400

    payload = (request.get_json(silent=True) if request.is_json else None) or request.form
    bank_id = payload.get("id")
    bank_name = str(payload.get("bank_name") or "").strip()[:150]
    account_number = str(payload.get("account_number") or payload.get("account_no") or "").strip()[:60]
    ifsc_code = str(payload.get("ifsc_code") or payload.get("ifsc") or "").strip().upper()[:30]
    branch = str(payload.get("branch") or "").strip()[:150]
    beneficiary_name = str(payload.get("beneficiary_name") or payload.get("beneficiary") or "").strip()[:150]
    account_type = str(payload.get("account_type") or "Current").strip()[:40] or "Current"
    is_default = str(payload.get("is_default") or "").lower() in ("1", "true", "yes", "on") or bool(
        payload.get("is_default") is True
    )

    if not bank_name or not account_number:
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Bank Name and Account Number are required.",
                }
            ),
            400,
        )

    existing_count = AccBankAccount.query.filter_by(
        acc_organization_id=acc_org.id, is_active=True, is_deleted=False
    ).count()
    if existing_count == 0:
        is_default = True

    row = None
    if bank_id and str(bank_id).isdigit():
        row = AccBankAccount.query.filter_by(
            id=int(bank_id), acc_organization_id=acc_org.id, is_active=True, is_deleted=False
        ).first()
        if not row:
            return jsonify({"success": False, "error": "Bank account not found."}), 404
        row.bank_name = bank_name
        row.account_number = account_number
        row.ifsc_code = ifsc_code or None
        row.branch = branch or None
        row.beneficiary_name = beneficiary_name or None
        row.account_type = account_type
        if is_default:
            row.is_default = True
        ev_type = "finance.bank_account.updated"
        ev_summary = f"Updated bank account {bank_name} ({account_number[-4:] if len(account_number) >= 4 else account_number})"
        status_code = 200
    else:
        row = AccBankAccount(
            acc_organization_id=acc_org.id,
            crm_organization_id=crm_org_id,
            bank_name=bank_name,
            account_number=account_number,
            ifsc_code=ifsc_code or None,
            branch=branch or None,
            beneficiary_name=beneficiary_name or None,
            account_type=account_type,
            is_default=is_default,
            is_active=True,
            created_by_acc_user_id=acc_user.id,
        )
        db.session.add(row)
        db.session.flush()
        ev_type = "finance.bank_account.created"
        ev_summary = f"Added bank account {bank_name} ({account_number[-4:] if len(account_number) >= 4 else account_number})"
        status_code = 201

    if row.is_default:
        AccBankAccount.query.filter(
            AccBankAccount.acc_organization_id == acc_org.id,
            AccBankAccount.id != row.id,
        ).update({"is_default": False}, synchronize_session=False)
        settings = get_or_create_finance_settings(crm_org_id)
        sync_default_bank_to_settings(settings, row)

    record_audit_event(
        event_type=ev_type,
        summary=ev_summary,
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="acc_bank_account",
        entity_id=row.id,
        standalone=False,
    )
    db.session.commit()

    all_rows = (
        AccBankAccount.query.filter_by(
            acc_organization_id=acc_org.id, is_active=True, is_deleted=False
        )
        .order_by(AccBankAccount.is_default.desc(), AccBankAccount.id.asc())
        .all()
    )
    return (
        jsonify(
            {
                "success": True,
                "bank_account": serialize_bank_account(row),
                "bank_accounts": [serialize_bank_account(r) for r in all_rows],
            }
        ),
        status_code,
    )


@acc_finance_bp.route("/quotations/api/upi-accounts/save", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_api_save_upi_account():
    """Create or update an organization-scoped UPI ID in `acc_upi_account`."""
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM organization link required"}), 400

    payload = (request.get_json(silent=True) if request.is_json else None) or request.form
    upi_row_id = payload.get("id")
    upi_id = str(payload.get("upi_id") or "").strip()[:120]
    label = str(payload.get("label") or "").strip()[:120]
    let_pay_any_amount = str(payload.get("let_pay_any_amount") if "let_pay_any_amount" in payload else "true").lower() in (
        "1",
        "true",
        "yes",
        "on",
    ) or (payload.get("let_pay_any_amount") is True)
    is_default = str(payload.get("is_default") or "").lower() in ("1", "true", "yes", "on") or (
        payload.get("is_default") is True
    )

    if not upi_id or "@" not in upi_id:
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Please enter a valid UPI ID (e.g. business@okicici).",
                }
            ),
            400,
        )

    existing_count = AccUpiAccount.query.filter_by(
        acc_organization_id=acc_org.id, is_active=True, is_deleted=False
    ).count()
    if existing_count == 0:
        is_default = True

    row = None
    if upi_row_id and str(upi_row_id).isdigit():
        row = AccUpiAccount.query.filter_by(
            id=int(upi_row_id), acc_organization_id=acc_org.id, is_active=True, is_deleted=False
        ).first()
        if not row:
            return jsonify({"success": False, "error": "UPI ID record not found."}), 404
        row.upi_id = upi_id
        row.label = label or None
        row.let_pay_any_amount = let_pay_any_amount
        if is_default:
            row.is_default = True
        ev_type = "finance.upi_account.updated"
        ev_summary = f"Updated UPI ID {upi_id}"
        status_code = 200
    else:
        row = AccUpiAccount(
            acc_organization_id=acc_org.id,
            crm_organization_id=crm_org_id,
            upi_id=upi_id,
            label=label or None,
            let_pay_any_amount=let_pay_any_amount,
            is_default=is_default,
            is_active=True,
            created_by_acc_user_id=acc_user.id,
        )
        db.session.add(row)
        db.session.flush()
        ev_type = "finance.upi_account.created"
        ev_summary = f"Added UPI ID {upi_id}"
        status_code = 201

    if row.is_default:
        AccUpiAccount.query.filter(
            AccUpiAccount.acc_organization_id == acc_org.id,
            AccUpiAccount.id != row.id,
        ).update({"is_default": False}, synchronize_session=False)

    record_audit_event(
        event_type=ev_type,
        summary=ev_summary,
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="acc_upi_account",
        entity_id=row.id,
        standalone=False,
    )
    db.session.commit()

    all_rows = (
        AccUpiAccount.query.filter_by(
            acc_organization_id=acc_org.id, is_active=True, is_deleted=False
        )
        .order_by(AccUpiAccount.is_default.desc(), AccUpiAccount.id.asc())
        .all()
    )
    return (
        jsonify(
            {
                "success": True,
                "upi_account": serialize_upi_account(row),
                "upi_accounts": [serialize_upi_account(r) for r in all_rows],
            }
        ),
        status_code,
    )


@acc_finance_bp.route("/quotations/api/terms/save-defaults", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_api_save_default_terms():
    """Persist organization-scoped reusable default Terms & Conditions in `acc_quotation_term`."""
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM organization link required"}), 400

    payload = (request.get_json(silent=True) if request.is_json else None) or {}
    terms_in = payload.get("terms") if isinstance(payload, dict) else None
    if not isinstance(terms_in, list):
        return jsonify({"success": False, "error": "Invalid terms list."}), 400

    for prev_def in AccQuotationTerm.query.filter(
        AccQuotationTerm.acc_organization_id == acc_org.id,
        AccQuotationTerm.quotation_id.is_(None),
        AccQuotationTerm.is_default.is_(True),
        AccQuotationTerm.is_deleted.is_(False),
    ).all():
        soft_delete_acc_record(prev_def, deleted_by_acc_user_id=acc_user.id)

    saved_rows = []
    sort_i = 0
    for item in terms_in[:100]:
        if not isinstance(item, dict):
            continue
        txt = str(item.get("term_text") or "").strip()
        if not txt:
            continue
        grp = str(item.get("group_name") or "").strip()[:150]
        row = AccQuotationTerm(
            acc_organization_id=acc_org.id,
            crm_organization_id=crm_org_id,
            quotation_id=None,
            group_name=grp or None,
            term_text=txt,
            sort_order=sort_i,
            is_default=True,
            is_active=True,
            is_deleted=False,
            created_by_acc_user_id=acc_user.id,
        )
        db.session.add(row)
        saved_rows.append(row)
        sort_i += 1

    db.session.flush()
    record_audit_event(
        event_type="finance.quotation_terms.defaults_saved",
        summary=f"Saved {len(saved_rows)} default quotation terms in acc_quotation_term",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="acc_quotation_term",
        standalone=False,
    )
    db.session.commit()

    return jsonify(
        {
            "success": True,
            "terms": [serialize_acc_quotation_term(r) for r in saved_rows],
        }
    )


@acc_finance_bp.route("/quotations/api/bank-accounts/<int:bank_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_api_delete_bank_account(bank_id: int):
    """Soft-delete an organization-scoped Bank Account in `acc_bank_account`."""
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM organization link required"}), 400

    row = AccBankAccount.query.filter_by(
        id=int(bank_id), acc_organization_id=acc_org.id, is_deleted=False
    ).first()
    if not row:
        return jsonify({"success": False, "error": "Bank account not found."}), 404

    was_default = bool(row.is_default)
    soft_delete_acc_record(row, deleted_by_acc_user_id=acc_user.id)

    remaining = (
        AccBankAccount.query.filter_by(
            acc_organization_id=acc_org.id, is_active=True, is_deleted=False
        )
        .filter(AccBankAccount.id != row.id)
        .order_by(AccBankAccount.is_default.desc(), AccBankAccount.id.asc())
        .all()
    )
    if was_default and remaining:
        remaining[0].is_default = True
        settings = get_or_create_finance_settings(crm_org_id)
        sync_default_bank_to_settings(settings, remaining[0])

    record_audit_event(
        event_type="finance.bank_account.soft_deleted",
        summary=f"Soft-deleted bank account {row.bank_name}",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="acc_bank_account",
        entity_id=row.id,
        standalone=False,
    )
    db.session.commit()
    return jsonify(
        {
            "success": True,
            "bank_accounts": [serialize_bank_account(r) for r in remaining],
        }
    )


@acc_finance_bp.route("/quotations/api/upi-accounts/<int:upi_row_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_api_delete_upi_account(upi_row_id: int):
    """Soft-delete an organization-scoped UPI ID in `acc_upi_account`."""
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM organization link required"}), 400

    row = AccUpiAccount.query.filter_by(
        id=int(upi_row_id), acc_organization_id=acc_org.id, is_deleted=False
    ).first()
    if not row:
        return jsonify({"success": False, "error": "UPI ID record not found."}), 404

    was_default = bool(row.is_default)
    soft_delete_acc_record(row, deleted_by_acc_user_id=acc_user.id)

    remaining = (
        AccUpiAccount.query.filter_by(
            acc_organization_id=acc_org.id, is_active=True, is_deleted=False
        )
        .filter(AccUpiAccount.id != row.id)
        .order_by(AccUpiAccount.is_default.desc(), AccUpiAccount.id.asc())
        .all()
    )
    if was_default and remaining:
        remaining[0].is_default = True

    record_audit_event(
        event_type="finance.upi_account.soft_deleted",
        summary=f"Soft-deleted UPI ID {row.upi_id}",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="acc_upi_account",
        entity_id=row.id,
        standalone=False,
    )
    db.session.commit()
    return jsonify(
        {
            "success": True,
            "upi_accounts": [serialize_upi_account(r) for r in remaining],
        }
    )


@acc_finance_bp.route("/quotations/api/additional-charges/save", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_api_save_additional_charge():
    """Create or update a reusable taxable Additional Charge Service in `acc_additional_charge`."""
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM organization link required"}), 400

    payload = (request.get_json(silent=True) if request.is_json else None) or request.form
    svc_id = payload.get("id")
    name = str(payload.get("name") or "").strip()[:100]
    sac_hsn_code = str(payload.get("sac_hsn_code") or "").strip()[:30]
    unit_type = "percent" if str(payload.get("unit_type") or "flat").strip().lower() == "percent" else "flat"
    try:
        default_amount = max(0.0, float(payload.get("default_amount") or 0))
    except (ValueError, TypeError):
        default_amount = 0.0
    try:
        gst_rate = min(100.0, max(0.0, float(payload.get("gst_rate") if payload.get("gst_rate") is not None else 18.0)))
    except (ValueError, TypeError):
        gst_rate = 0.0

    if not name:
        return jsonify({"success": False, "error": "Item Name is required."}), 400

    row = None
    if svc_id and str(svc_id).isdigit():
        row = AccAdditionalCharge.query.filter_by(
            id=int(svc_id), acc_organization_id=acc_org.id, is_active=True, is_deleted=False
        ).first()
        if not row:
            return jsonify({"success": False, "error": "Additional charge service not found."}), 404
        row.name = name
        row.default_amount = default_amount
        row.unit_type = unit_type
        row.sac_hsn_code = sac_hsn_code or None
        row.gst_rate = gst_rate
        ev_type = "finance.additional_charge.updated"
        ev_summary = f"Updated additional charge service {name}"
        status_code = 200
    else:
        row = AccAdditionalCharge(
            acc_organization_id=acc_org.id,
            crm_organization_id=crm_org_id,
            name=name,
            default_amount=default_amount,
            unit_type=unit_type,
            sac_hsn_code=sac_hsn_code or None,
            gst_rate=gst_rate,
            is_active=True,
            is_deleted=False,
            created_by_acc_user_id=acc_user.id,
        )
        db.session.add(row)
        db.session.flush()
        ev_type = "finance.additional_charge.created"
        ev_summary = f"Created additional charge service {name}"
        status_code = 201

    record_audit_event(
        event_type=ev_type,
        summary=ev_summary,
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="acc_additional_charge",
        entity_id=row.id,
        standalone=False,
    )
    db.session.commit()

    return (
        jsonify(
            {
                "success": True,
                "service": serialize_additional_charge(row),
                "services": list_org_additional_charges(acc_org.id),
            }
        ),
        status_code,
    )


@acc_finance_bp.route("/quotations/api/additional-charges/<int:svc_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_api_delete_additional_charge(svc_id: int):
    """Soft-delete an organization-scoped Additional Charge Service in `acc_additional_charge`."""
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM organization link required"}), 400

    row = AccAdditionalCharge.query.filter_by(
        id=int(svc_id), acc_organization_id=acc_org.id, is_deleted=False
    ).first()
    if not row:
        return jsonify({"success": False, "error": "Additional charge service not found."}), 404

    soft_delete_acc_record(row, deleted_by_acc_user_id=acc_user.id)
    record_audit_event(
        event_type="finance.additional_charge.soft_deleted",
        summary=f"Soft-deleted additional charge service {row.name}",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="acc_additional_charge",
        entity_id=row.id,
        standalone=False,
    )
    db.session.commit()

    return jsonify(
        {
            "success": True,
            "services": list_org_additional_charges(acc_org.id),
        }
    )


@acc_finance_bp.route("/quotations/api/clients/<int:client_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_api_delete_client(client_id: int):
    """Soft-delete an Accounts-scoped client in `acc_client`."""
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM organization link required"}), 400

    row = AccClient.query.filter_by(
        id=int(client_id), acc_organization_id=acc_org.id, is_deleted=False
    ).first()
    if not row:
        return jsonify({"success": False, "error": "Client not found."}), 404

    soft_delete_acc_record(row, deleted_by_acc_user_id=acc_user.id)
    record_audit_event(
        event_type="finance.client.soft_deleted",
        summary=f"Soft-deleted Accounts client '{row.company_name or row.contact_name}'",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="acc_client",
        entity_id=row.id,
        standalone=False,
    )
    db.session.commit()
    return jsonify({"success": True})


@acc_finance_bp.route("/quotations/api/terms/<int:term_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
@limit_by_user("ACCOUNTS_RL_API_DEFAULT")
def quotation_api_delete_term(term_id: int):
    """Soft-delete a single term row in `acc_quotation_term`."""
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False, "error": "CRM organization link required"}), 400

    row = AccQuotationTerm.query.filter_by(
        id=int(term_id), acc_organization_id=acc_org.id, is_deleted=False
    ).first()
    if not row:
        return jsonify({"success": False, "error": "Term not found."}), 404

    soft_delete_acc_record(row, deleted_by_acc_user_id=acc_user.id)
    record_audit_event(
        event_type="finance.quotation_term.soft_deleted",
        summary=f"Soft-deleted term #{row.id}",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="acc_quotation_term",
        entity_id=row.id,
        standalone=False,
    )
    db.session.commit()
    return jsonify({"success": True})


@acc_finance_bp.route("/quotations/api/calculate", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def quotation_api_calculate():
    data = request.get_json(silent=True) or {}
    try:
        totals = calc_quotation_totals(
            data.get("items", []),
            data.get("total_discount", 0),
            data.get("total_discount_type", "flat"),
            data.get("additional_charges", 0),
            data.get("additional_charges_taxable", False),
            data.get("is_igst", False),
        )
        totals["total_in_words"] = number_to_words(totals["total_amount"])
        totals["words"] = totals["total_in_words"]
        return jsonify({"success": True, "result": totals})
    except Exception as exc:
        return jsonify({"success": False, "error": str(exc)}), 400


@acc_finance_bp.route("/quotations/attachment/<int:att_id>", methods=["GET"])
@acc_login_required
@require_active_org
@require_acc_permissions("records.view")
def quotation_download_attachment(att_id: int):
    _acc_org, crm_org_id, _acc_user = get_finance_crm_context()
    if crm_org_id is None:
        abort(404)
    att = QuotationAttachment.query.filter_by(
        id=att_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    if getattr(att, "is_deleted", False) or (att.quotation and att.quotation.is_deleted):
        abort(404)
    if att.quotation:
        cfg = parse_quotation_tax_config(att.quotation.additional_info)
        if int(att.id) in set(cfg.get("deleted_attachment_ids") or []):
            abort(404)
    base = os.path.realpath(static_uploads_dir("quotation_attachments"))
    target = os.path.realpath(os.path.join(base, att.filename))
    if not target.startswith(base + os.sep) or not os.path.isfile(target):
        abort(404)
    resp = send_file(target, as_attachment=True, download_name=att.original_name)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@acc_finance_bp.route("/quotations/attachment/<int:att_id>/delete", methods=["POST"])
@acc_login_required
@require_active_org
@require_acc_permissions("vouchers.edit_draft")
def quotation_delete_attachment(att_id: int):
    acc_org, crm_org_id, acc_user = get_finance_crm_context()
    if crm_org_id is None:
        return jsonify({"success": False}), 400
    att = QuotationAttachment.query.filter_by(
        id=att_id, organization_id=crm_org_id, is_deleted=False
    ).first_or_404()
    soft_delete_finance_record(att)
    q_obj = att.quotation
    if q_obj is not None:
        cfg = parse_quotation_tax_config(q_obj.additional_info)
        del_ids = [int(x) for x in (cfg.get("deleted_attachment_ids") or []) if str(x).isdigit()]
        if int(att.id) not in del_ids:
            del_ids.append(int(att.id))
        cfg["deleted_attachment_ids"] = del_ids
        cfg["is_configured"] = True
        q_obj.additional_info = json.dumps(cfg)
    record_audit_event(
        event_type="finance.quotation.attachment_deleted",
        summary=f"Soft-deleted quotation attachment #{att_id} ({att.original_name})",
        acc_organization_id=acc_org.id,
        actor_acc_user_id=acc_user.id,
        actor_crm_user_id=acc_user.crm_user_id,
        entity_type="quotation_attachment",
        entity_id=att_id,
        standalone=False,
    )
    db.session.commit()
    return jsonify({"success": True})
