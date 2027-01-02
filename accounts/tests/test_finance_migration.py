"""End-to-end integration tests for Migrated Finance Modules in Accounts Portal."""

from __future__ import annotations

import datetime
import io
import os
import shutil
import tempfile
import unittest
from urllib.parse import parse_qs, urlparse

from flask import g, session
from flask_login import login_user
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from werkzeug.security import generate_password_hash

from accounts.security import (
    SESSION_ACTIVE_ORG_ID_KEY,
    SESSION_TOKEN_VERSION_KEY,
    bind_session_token_version,
)
from accounts.security.db_guard import (
    CRMWriteForbiddenError,
    accounts_oms_reconcile_context,
)
from accounts.tests.conftest import make_test_accounts_app
from model import (
    AccAuditLog,
    AccBankAccount,
    AccClient,
    AccInvoicePaymentAllocation,
    AccMemberStatus,
    AccOrgMember,
    AccOrgRole,
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccPaymentDetail,
    AccQuotationInvoiceLink,
    AccQuotationTerm,
    AccUpiAccount,
    AccUser,
    Customer,
    Employee,
    Expense,
    ExpenseCategory,
    ExpenseStatus,
    Invoice,
    InvoiceStatus,
    Lead,
    MasterOrderStatus,
    OrderMaster,
    OrderPaymentAllocation,
    Organization,
    OrganizationMember,
    OrgMemberRole,
    Payment,
    PaymentStatus,
    Product,
    Project,
    Quotation,
    QuotationDocType,
    QuotationSettings,
    QuotationStatus,
    User,
    UserRole,
    db,
)


class AccountsFinanceMigrationTests(unittest.TestCase):
    """Comprehensive tests for migrated Quotations, Invoices, Payments, Expenses & GST/Reports."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="acc_fin_test_")
        self.db_path = os.path.join(self.tmpdir, "finance_migration.db")
        self.priv_uploads = os.path.join(self.tmpdir, "private_uploads")
        self.static_uploads = os.path.join(self.tmpdir, "static_uploads")
        os.makedirs(self.priv_uploads, exist_ok=True)
        os.makedirs(self.static_uploads, exist_ok=True)

        self.app = make_test_accounts_app(
            f"sqlite:///{self.db_path.replace(os.sep, '/')}",
            extra_config={
                "WTF_CSRF_ENABLED": False,
                "PRIVATE_UPLOAD_FOLDER": self.priv_uploads,
                "UPLOAD_FOLDER": self.static_uploads,
            },
        )
        db_uri = f"sqlite:///{self.db_path.replace(os.sep, '/')}"
        self.setup_engine = create_engine(db_uri)
        with self.app.app_context():
            db.metadata.create_all(self.setup_engine)

        @self.app.route("/_test/fin-login/<int:user_id>/<int:org_id>", methods=["POST"])
        def _test_fin_login(user_id, org_id):
            u = db.session.get(AccUser, user_id)
            login_user(u)
            bind_session_token_version(u)
            session[SESSION_ACTIVE_ORG_ID_KEY] = org_id
            return {"ok": True}, 200

        self.ctx = self.app.app_context()
        self.ctx.push()

        now = datetime.datetime.utcnow()

        # Seed shared CRM parent records & Accounts records on the unguarded setup session
        SetupSession = sessionmaker(bind=self.setup_engine, expire_on_commit=False)
        setup_sess = SetupSession()
        try:
            self.crm_org1 = Organization(
                name="GlassEntials Primary Pvt Ltd",
                unique_code="GEFIN001",
            )
            self.crm_org2 = Organization(
                name="Foreign Tenant Corp",
                unique_code="GEFIN002",
            )
            setup_sess.add_all([self.crm_org1, self.crm_org2])
            setup_sess.flush()

            self.crm_u_owner = User(
                username="fin_owner",
                email="owner@glassfin.test",
                password=generate_password_hash("Pass123!"),
                role=UserRole.ADMIN,
                organization_id=self.crm_org1.id,
            )
            self.crm_u_acc = User(
                username="fin_acc",
                email="acc@glassfin.test",
                password=generate_password_hash("Pass123!"),
                role=UserRole.EMPLOYEE,
                organization_id=self.crm_org1.id,
            )
            self.crm_u_exec = User(
                username="fin_exec",
                email="exec@glassfin.test",
                password=generate_password_hash("Pass123!"),
                role=UserRole.EMPLOYEE,
                organization_id=self.crm_org1.id,
            )
            self.crm_u_viewer = User(
                username="fin_viewer",
                email="viewer@glassfin.test",
                password=generate_password_hash("Pass123!"),
                role=UserRole.EMPLOYEE,
                organization_id=self.crm_org1.id,
            )
            self.crm_u_foreign = User(
                username="fin_foreign",
                email="foreign@other.test",
                password=generate_password_hash("Pass123!"),
                role=UserRole.ADMIN,
                organization_id=self.crm_org2.id,
            )
            setup_sess.add_all(
                [self.crm_u_owner, self.crm_u_acc, self.crm_u_exec, self.crm_u_viewer, self.crm_u_foreign]
            )
            setup_sess.flush()

            self.emp_owner = Employee(
                user_id=self.crm_u_owner.id,
                name="Rohan Owner",
                position="Director",
                organization_id=self.crm_org1.id,
            )
            self.emp_acc = Employee(
                user_id=self.crm_u_acc.id,
                name="Kavita Accountant",
                position="Accountant",
                organization_id=self.crm_org1.id,
            )
            self.emp_exec = Employee(
                user_id=self.crm_u_exec.id,
                name="Sagar Finance Exec",
                position="Finance Executive",
                organization_id=self.crm_org1.id,
            )
            self.emp_viewer = Employee(
                user_id=self.crm_u_viewer.id,
                name="Neha Viewer",
                position="Coordinator",
                organization_id=self.crm_org1.id,
            )
            self.emp_foreign = Employee(
                user_id=self.crm_u_foreign.id,
                name="Foreign Owner",
                position="Director",
                organization_id=self.crm_org2.id,
            )
            setup_sess.add_all(
                [self.emp_owner, self.emp_acc, self.emp_exec, self.emp_viewer, self.emp_foreign]
            )
            setup_sess.add_all(
                [
                    OrganizationMember(
                        organization_id=self.crm_org1.id,
                        user_id=self.crm_u_owner.id,
                        role=OrgMemberRole.OWNER,
                        status="active",
                    ),
                    OrganizationMember(
                        organization_id=self.crm_org1.id,
                        user_id=self.crm_u_acc.id,
                        role=OrgMemberRole.MEMBER,
                        status="active",
                    ),
                ]
            )
            setup_sess.flush()

            self.acc_u_owner = AccUser(
                full_name="Rohan Owner",
                email="owner@glassfin.test",
                crm_user_id=self.crm_u_owner.id,
                email_verified_at=now,
                is_active=True,
            )
            self.acc_u_acc = AccUser(
                full_name="Kavita Accountant",
                email="acc@glassfin.test",
                crm_user_id=self.crm_u_acc.id,
                email_verified_at=now,
                is_active=True,
            )
            self.acc_u_exec = AccUser(
                full_name="Sagar Finance Exec",
                email="exec@glassfin.test",
                crm_user_id=self.crm_u_exec.id,
                email_verified_at=now,
                is_active=True,
            )
            self.acc_u_viewer = AccUser(
                full_name="Neha Viewer",
                email="viewer@glassfin.test",
                crm_user_id=self.crm_u_viewer.id,
                email_verified_at=now,
                is_active=True,
            )
            self.acc_u_foreign = AccUser(
                full_name="Foreign Owner",
                email="foreign@other.test",
                crm_user_id=self.crm_u_foreign.id,
                email_verified_at=now,
                is_active=True,
            )
            self.acc_u_standalone = AccUser(
                full_name="Standalone User",
                email="standalone@only.test",
                email_verified_at=now,
                is_active=True,
            )
            setup_sess.add_all(
                [
                    self.acc_u_owner,
                    self.acc_u_acc,
                    self.acc_u_exec,
                    self.acc_u_viewer,
                    self.acc_u_foreign,
                    self.acc_u_standalone,
                ]
            )
            setup_sess.flush()

            self.acc_org1 = AccOrganization(
                crm_organization_id=self.crm_org1.id,
                name="GlassEntials Primary Pvt Ltd",
                slug="glassentials-primary-fin",
                acc_code="ACCFIN01",
                origin=AccOrganizationOrigin.CRM_LINKED,
                status=AccOrganizationStatus.ACTIVE,
                gstin="24AABCG1234F1Z5",
                state_name="Gujarat",
                state_code="24",
                created_by_acc_user_id=self.acc_u_owner.id,
            )
            self.acc_org2 = AccOrganization(
                crm_organization_id=self.crm_org2.id,
                name="Foreign Tenant Corp",
                slug="foreign-tenant-fin",
                acc_code="ACCFIN02",
                origin=AccOrganizationOrigin.CRM_LINKED,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=self.acc_u_foreign.id,
            )
            self.acc_org_standalone = AccOrganization(
                crm_organization_id=None,
                name="Unlinked Standalone Biz",
                slug="unlinked-standalone-biz",
                acc_code="ACCSTD01",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=self.acc_u_standalone.id,
            )
            setup_sess.add_all([self.acc_org1, self.acc_org2, self.acc_org_standalone])
            setup_sess.flush()

            setup_sess.add_all(
                [
                    AccOrgMember(
                        acc_organization_id=self.acc_org1.id,
                        acc_user_id=self.acc_u_owner.id,
                        role=AccOrgRole.OWNER,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                    AccOrgMember(
                        acc_organization_id=self.acc_org1.id,
                        acc_user_id=self.acc_u_acc.id,
                        role=AccOrgRole.ACCOUNTANT,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                    AccOrgMember(
                        acc_organization_id=self.acc_org1.id,
                        acc_user_id=self.acc_u_exec.id,
                        role=AccOrgRole.FINANCE_EXECUTIVE,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                    AccOrgMember(
                        acc_organization_id=self.acc_org1.id,
                        acc_user_id=self.acc_u_viewer.id,
                        role=AccOrgRole.VIEWER,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                    AccOrgMember(
                        acc_organization_id=self.acc_org2.id,
                        acc_user_id=self.acc_u_foreign.id,
                        role=AccOrgRole.OWNER,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                    AccOrgMember(
                        acc_organization_id=self.acc_org_standalone.id,
                        acc_user_id=self.acc_u_standalone.id,
                        role=AccOrgRole.OWNER,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                ]
            )

            self.cust1 = Customer(
                name="Apex Glazing Pvt Ltd",
                email="billing@apex.test",
                phone_number="9876543210",
                gst_number="24AAACA9999B1Z2",
                address="SG Highway, Ahmedabad",
                state="Gujarat",
                organization_id=self.crm_org1.id,
                created_by=self.emp_owner.id,
            )
            self.cust_interstate = Customer(
                name="Mumbai Skyline Builders",
                email="accounts@mumbaisky.test",
                phone_number="9820011223",
                gst_number="27AAACM1111C1Z9",
                address="Lower Parel, Mumbai, Maharashtra",
                state="Maharashtra",
                organization_id=self.crm_org1.id,
                created_by=self.emp_owner.id,
            )
            self.cust_foreign = Customer(
                name="Foreign Secret Customer",
                email="secret@other.test",
                phone_number="9000000001",
                organization_id=self.crm_org2.id,
                created_by=self.emp_foreign.id,
            )
            setup_sess.add_all([self.cust1, self.cust_interstate, self.cust_foreign])
            setup_sess.flush()

            self.proj1 = Project(
                name="Skyline Curtain Wall",
                organization_id=self.crm_org1.id,
                customer_id=self.cust1.id,
                created_by=self.emp_owner.id,
            )
            self.lead1 = Lead(
                name="Skyline Phase 2 Facade",
                email="lead@apex.test",
                phone_number="9876543210",
                company="Apex Glazing Pvt Ltd",
                organization_id=self.crm_org1.id,
                created_by=self.emp_owner.id,
            )
            self.prod1 = Product(
                name="12mm Toughened Clear Glass",
                sku="GL-12T",
                hsn_code="7007",
                unit="Sq.ft",
                selling_price=450.0,
                gst_rate=18.0,
                organization_id=self.crm_org1.id,
            )
            setup_sess.add_all([self.proj1, self.lead1, self.prod1])
            setup_sess.flush()

            self.settings1 = QuotationSettings(
                organization_id=self.crm_org1.id,
                company_name="GlassEntials Primary Pvt Ltd",
                company_gstin="24AABCG1234F1Z5",
                company_state="Gujarat",
                number_prefix="GL",
                number_counter=1,
                invoice_counter=1,
            )
            setup_sess.add(self.settings1)
            setup_sess.commit()
            self.settings1_id = self.settings1.id
        finally:
            setup_sess.close()

    def tearDown(self):
        db.session.remove()
        db.engine.dispose()
        self.setup_engine.dispose()
        self.ctx.pop()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _acc_client(self, acc_user: AccUser, acc_org: AccOrganization):
        g.pop("_login_user", None)
        client = self.app.test_client()
        resp = client.post(f"/_test/fin-login/{acc_user.id}/{acc_org.id}")
        self.assertEqual(resp.status_code, 200)
        return client

    def test_01_quotations_crud_pdf_proforma_convert_to_invoice_and_oms_compat(self):
        client = self._acc_client(self.acc_u_owner, self.acc_org1)

        # Create quotation (prefilled with lead_id) & verify Refrens Glass studio UI elements
        form_get = client.get(f"/quotations/new?lead_id={self.lead1.id}")
        self.assertEqual(form_get.status_code, 200)
        form_html = form_get.get_data(as_text=True)
        self.assertIn("GlassEntials Primary Pvt Ltd", form_html)
        self.assertIn("qt-paper", form_html)
        self.assertNotIn("qt-sticky-bar", form_html)
        self.assertIn("qt-center-title-input", form_html)
        self.assertIn("qt-client-preview", form_html)
        self.assertIn("qt-tax-slabs", form_html)
        self.assertIn("qt-att-dropzone", form_html)
        self.assertIn("qt-ref-board", form_html)
        self.assertIn("Chargeable", form_html)
        self.assertIn("Unit of", form_html)
        self.assertIn("+ Add New Line", form_html)
        self.assertIn("+ Add New Group", form_html)
        self.assertIn("qt-sum-card", form_html)
        self.assertIn("Add Discounts", form_html)
        self.assertIn("Add Additional Charges", form_html)
        self.assertIn("Without Tax", form_html)
        self.assertIn("With Tax", form_html)
        self.assertIn("Extra Charges", form_html)
        self.assertIn("Summarise Total Quantity", form_html)
        self.assertIn("qt-tax-modal-backdrop", form_html)
        self.assertIn("Configure Tax", form_html)
        self.assertIn("1. Tax Type", form_html)
        self.assertIn("2. Place of Supply", form_html)
        self.assertIn("3. GST Type", form_html)
        self.assertIn("+ Add Cess", form_html)
        self.assertIn("Is Reverse Charge Applicable?", form_html)
        for marker in (
            "qt-draft-restore-bar",
            "+ Add Subtitle",
            "Suggest Quotation No:",
            "Quotation From",
            "Quotation For",
            "+ Add New Client",
            "Add Shipping &amp; Transport Details",
            "Bank Account Details",
            "UPI Details",
            "Use Signature Pad",
            "+ Add Terms &amp; Conditions",
            "+ Add Notes",
            "+ Add Attachments",
            "qt-header-cf-dropdown",
            "qt-header-cf-search",
            "qt-header-cf-create",
            "Shop Drawings",
            "Project Lead",
            "Application",
            "Freight &amp; Unloading",
            "qt-unified-client-select",
            "CRM Customers",
            "CRM Leads",
            "Accounts Clients",
            "Your Contact Details",
            "Advanced options",
            "Save As Draft",
            "Save &amp; Create New",
            "Save &amp; Continue",
        ):
            self.assertIn(marker, form_html)
        self.assertNotIn("qt-sec-extra-info", form_html)
        self.assertNotIn("+ Add Additional Info", form_html)

        # Check next-number API and invoice form compatibility
        next_num_res = client.get("/quotations/api/next-number")
        self.assertEqual(next_num_res.status_code, 200)
        self.assertTrue(next_num_res.get_json().get("number"))
        inv_form = client.get("/invoices/new")
        self.assertEqual(inv_form.status_code, 200)
        inv_html = inv_form.get_data(as_text=True)
        self.assertIn("fin-total-discount", inv_html)
        self.assertIn("fin-additional-charges", inv_html)

        post_res = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Quotation",
                "doc_type": "Quotation",
                "quotation_number": "GL/26/0001",
                "auto_preview_number": "GL/26/0001",
                "issue_date": "2026-12-20",
                "valid_until": "2027-01-20",
                "customer_id": str(self.cust1.id),
                "lead_id": str(self.lead1.id),
                "project_id": str(self.proj1.id),
                "status": "Sent",
                "group_name[]": ["Architectural Glass", "Architectural Glass"],
                "item_name[]": ["12mm Toughened Clear Glass", "Silicon Sealant"],
                "description[]": ["Facet glass supply", "0% exempt sample"],
                "hsn_sac[]": ["7007", "3214"],
                "formula_type[]": ["standard", "standard"],
                "dimensions[]": ["Inch", "Inch"],
                "width[]": ["24", "0"],
                "height[]": ["36", "0"],
                "quantity[]": ["2", "1"],
                "chargeable_quantity[]": ["100", ""],
                "unit[]": ["Sq.Ft", "Pcs"],
                "rate[]": ["500", "0"],
                "gst_rate[]": ["18", "0"],
                "advance_payment": "19000",
            },
            follow_redirects=True,
        )
        self.assertEqual(post_res.status_code, 200)
        view_html = post_res.get_data(as_text=True)
        self.assertIn("Architectural Glass", view_html)
        self.assertIn("Copy Summary", view_html)
        self.assertIn("qt-stepper", view_html)

        q = Quotation.query.filter_by(quotation_number="GL/26/0001").first()
        self.assertIsNotNone(q)
        self.assertEqual(q.items[0].dimensions, "Inch")
        self.assertAlmostEqual(float(q.items[0].width), 24.0)
        self.assertAlmostEqual(float(q.items[0].height), 36.0)
        self.assertAlmostEqual(float(q.items[0].chargeable_quantity), 100.0)
        self.assertAlmostEqual(float(q.items[1].gst_percentage), 0.0)
        self.assertAlmostEqual(float(q.subtotal), 50000.0)
        self.assertAlmostEqual(float(q.gst_amount), 9000.0)
        self.assertAlmostEqual(float(q.total_amount), 59000.0)
        self.assertAlmostEqual(float(q.balance_payment), 40000.0)
        self.assertEqual(q.lead_id, self.lead1.id)

        # Edit page + list page + customer company search render cleanly
        self.assertEqual(client.get(f"/quotations/{q.id}/edit").status_code, 200)
        list_res = client.get("/quotations/?q=GL/26/0001")
        self.assertEqual(list_res.status_code, 200)
        self.assertIn("GL/26/0001", list_res.get_data(as_text=True))

        # PDF generation returns real PDF bytes
        pdf_res = client.get(f"/quotations/{q.id}/pdf")
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res.mimetype, "application/pdf")
        self.assertTrue(pdf_res.data.startswith(b"%PDF"))
        pdf_res.close()

        # Duplicate creates Draft copy with next number
        dup_res = client.post(f"/quotations/{q.id}/duplicate", follow_redirects=False)
        self.assertEqual(dup_res.status_code, 302)
        self.assertEqual(Quotation.query.filter_by(organization_id=self.crm_org1.id, is_deleted=False).count(), 2)

        # Convert to Proforma Invoice
        prof_res = client.post(f"/quotations/{q.id}/convert-proforma", follow_redirects=False)
        self.assertEqual(prof_res.status_code, 302)
        db.session.refresh(q)
        self.assertEqual(q.doc_type, QuotationDocType.PROFORMA_INVOICE)

        # Convert Quotation -> Invoice (creates Invoice + AccQuotationInvoiceLink + sets ACCEPTED)
        conv_res = client.post(f"/quotations/{q.id}/convert-invoice", follow_redirects=False)
        self.assertEqual(conv_res.status_code, 302)
        inv = Invoice.query.filter_by(organization_id=self.crm_org1.id).first()
        self.assertIsNotNone(inv)
        self.assertAlmostEqual(float(inv.total_amount), 59000.0)
        link = AccQuotationInvoiceLink.query.filter_by(
            acc_organization_id=self.acc_org1.id, quotation_id=q.id, invoice_id=inv.id
        ).first()
        self.assertIsNotNone(link)

        # Duplicate conversion is idempotent & returns the existing linked invoice
        conv_dup = client.post(f"/quotations/{q.id}/convert-invoice", follow_redirects=True)
        self.assertEqual(conv_dup.status_code, 200)
        self.assertIn(inv.invoice_number, conv_dup.get_data(as_text=True))
        self.assertEqual(Invoice.query.filter_by(organization_id=self.crm_org1.id).count(), 1)

        # Soft-delete duplicate quote works for owner/accountant
        dup_q = Quotation.query.filter(Quotation.id != q.id, Quotation.organization_id == self.crm_org1.id).first()
        del_res = client.post(f"/quotations/{dup_q.id}/delete", follow_redirects=False)
        self.assertEqual(del_res.status_code, 302)
        db.session.refresh(dup_q)
        self.assertTrue(dup_q.is_deleted)

        # OMS OrderMaster quotation foreign-key link compatibility preserved
        with accounts_oms_reconcile_context():
            master_order = OrderMaster(
                master_order_number="ORD-QT-COMPAT-001",
                organization_id=self.crm_org1.id,
                customer_id=self.cust1.id,
                quotation_id=q.id,
                status=MasterOrderStatus.CONFIRMED.value,
                total_ordered_amount=q.total_amount,
                net_order_amount=q.total_amount,
                created_by_id=self.emp_owner.id,
            )
            db.session.add(master_order)
            db.session.commit()
        self.assertIsNotNone(master_order.id)
        self.assertEqual(master_order.quotation_id, q.id)

        # Audit log recorded immutable finance events
        audit_types = {a.event_type for a in AccAuditLog.query.filter_by(acc_organization_id=self.acc_org1.id).all()}
        self.assertTrue(
            {"finance.quotation.created", "finance.quotation.converted_to_invoice"}.issubset(audit_types)
        )

        # Configure Tax modal metadata persistence: IGST + Cess + Place of Supply + RCM, and NONE zeroing
        import json as _json
        cfg_res = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Quotation",
                "doc_type": "Quotation",
                "quotation_number": "GL/26/0099",
                "issue_date": "2026-12-20",
                "customer_id": str(self.cust1.id),
                "is_igst": "1",
                "additional_info": _json.dumps({
                    "tax_type": "GST (India)",
                    "place_of_supply": "Maharashtra",
                    "cess_rate": 2.0,
                    "reverse_charge": True,
                    "is_configured": True,
                }),
                "item_name[]": ["Tempered Glass"],
                "quantity[]": ["10"],
                "rate[]": ["1000"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=True,
        )
        self.assertEqual(cfg_res.status_code, 200)
        cfg_html = cfg_res.get_data(as_text=True)
        self.assertIn("Maharashtra", cfg_html)
        self.assertIn("Reverse Charge Applicable", cfg_html)
        q_cfg = Quotation.query.filter_by(quotation_number="GL/26/0099").first()
        self.assertIsNotNone(q_cfg)
        self.assertTrue(q_cfg.is_igst)
        self.assertAlmostEqual(float(q_cfg.subtotal), 10000.0)
        self.assertAlmostEqual(float(q_cfg.igst), 1800.0)
        self.assertAlmostEqual(float(q_cfg.gst_amount), 2000.0)  # 18% IGST + 2% Cess
        self.assertAlmostEqual(float(q_cfg.total_amount), 12000.0)

        cfg_pdf = client.get(f"/quotations/{q_cfg.id}/pdf")
        self.assertEqual(cfg_pdf.status_code, 200)
        self.assertTrue(cfg_pdf.data.startswith(b"%PDF"))
        cfg_pdf.close()

        none_res = client.post(
            f"/quotations/{q_cfg.id}/edit",
            data={
                "quotation_title": "Quotation",
                "doc_type": "Quotation",
                "quotation_number": "GL/26/0099",
                "issue_date": "2026-12-20",
                "customer_id": str(self.cust1.id),
                "additional_info": _json.dumps({
                    "tax_type": "NONE",
                    "place_of_supply": "Gujarat",
                    "cess_rate": 2.0,
                    "reverse_charge": False,
                    "is_configured": True,
                }),
                "item_name[]": ["Tempered Glass"],
                "quantity[]": ["10"],
                "rate[]": ["1000"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=True,
        )
        self.assertEqual(none_res.status_code, 200)
        self.assertIn("Tax (None)", none_res.get_data(as_text=True))
        db.session.refresh(q_cfg)
        self.assertAlmostEqual(float(q_cfg.gst_amount), 0.0)
        self.assertAlmostEqual(float(q_cfg.total_amount), 10000.0)

        # Full Refrens Studio metadata persistence: subtitle, walk-in client, shipping, bank, UPI, pad signature, contact & advanced options
        studio_res = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Proforma Invoice",
                "doc_type": "Proforma Invoice",
                "quotation_number": "GL/26/0105",
                "issue_date": "2026-12-30",
                "sig_type": "pad",
                "pad_data": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==",
                "signature_label": "Director",
                "additional_info": _json.dumps({
                    "tax_type": "GST (India)",
                    "place_of_supply": "Gujarat",
                    "subtitle": "Architectural Facade Supply",
                    "custom_header_fields": [{"label": "Tender Ref", "value": "TND-88"}],
                    "client_override": {
                        "company": "Aura Towers Pvt Ltd",
                        "name": "Rohan Patel",
                        "phone": "+919898989898",
                        "state": "Gujarat",
                    },
                    "shipping": {"enabled": True, "ship_to_name": "Aura Site", "city": "Ahmedabad", "state": "Gujarat"},
                    "bank": {"show": True, "bank_name": "HDFC Bank", "account_no": "50200012345", "ifsc": "HDFC0001234"},
                    "upi": {"show": True, "upi_id": "glassentials@okhdfcbank", "let_pay_any_amount": True},
                    "summary_custom_fields": [{"label": "Round Off", "value": "0.00"}],
                    "contact": {"show": True, "email": "desk@glassentials.com", "phone": "+919824298202"},
                    "extra_info_items": [{"label": "Warranty", "value": "5 Years Toughened"}],
                    "advanced": {"hsn_view": "separate", "show_sku": True},
                    "is_configured": True,
                }),
                "item_name[]": ["Clear Toughened 12mm"],
                "quantity[]": ["5"],
                "rate[]": ["400"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=True,
        )
        self.assertEqual(studio_res.status_code, 200)
        studio_html = studio_res.get_data(as_text=True)
        for view_marker in (
            "Architectural Facade Supply",
            "Tender Ref",
            "TND-88",
            "Aura Towers Pvt Ltd",
            "HDFC Bank",
            "glassentials@okhdfcbank",
            "5 Years Toughened",
            "desk@glassentials.com",
            "Drawn Signature",
        ):
            self.assertIn(view_marker, studio_html)

        q_studio = Quotation.query.filter_by(quotation_number="GL/26/0105").first()
        self.assertIsNotNone(q_studio)
        self.assertTrue(len(q_studio.signatures) == 1 and q_studio.signatures[0].pad_data.startswith("data:image/png"))
        studio_edit = client.get(f"/quotations/{q_studio.id}/edit")
        self.assertEqual(studio_edit.status_code, 200)
        self.assertIn("glassentials@okhdfcbank", studio_edit.get_data(as_text=True))

        # Create Accounts Client -> saved in acc_client -> selectable & rendered on Quotation
        cli_res = client.post(
            "/quotations/api/clients/create",
            json={
                "company": "Zenith Glass Facades",
                "name": "Meera Shah",
                "phone": "+919797979797",
                "email": "meera@zenithglass.in",
                "gstin": "24AAACZ1234A1Z5",
                "pan": "AAACZ1234A",
                "address": "Plot 44, GIDC Vatva",
                "city": "Ahmedabad",
                "state": "Gujarat",
                "pincode": "382445",
            },
        )
        self.assertEqual(cli_res.status_code, 201)
        cli_json = cli_res.get_json()
        self.assertTrue(cli_json["success"])
        ac = AccClient.query.filter_by(acc_organization_id=self.acc_org1.id, contact_name="Meera Shah").first()
        self.assertIsNotNone(ac)
        self.assertEqual(ac.company_name, "Zenith Glass Facades")
        self.assertEqual(ac.gstin, "24AAACZ1234A1Z5")

        # Verify AccClient appears in /quotations/new unified selector and links to new quotation
        form_with_ac = client.get("/quotations/new").get_data(as_text=True)
        self.assertIn(f"acc_client:{ac.id}", form_with_ac)
        self.assertIn("Zenith Glass Facades", form_with_ac)

        q_ac_res = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Quotation",
                "doc_type": "Quotation",
                "quotation_number": "GL/26/0110",
                "issue_date": "2026-12-30",
                "acc_client_id": str(ac.id),
                "item_name[]": ["Laminated Acoustic Glass"],
                "quantity[]": ["2"],
                "rate[]": ["1000"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=True,
        )
        self.assertEqual(q_ac_res.status_code, 200)
        q_ac_html = q_ac_res.get_data(as_text=True)
        self.assertIn("Zenith Glass Facades", q_ac_html)
        self.assertIn("24AAACZ1234A1Z5", q_ac_html)
        self.assertIn("meera@zenithglass.in", q_ac_html)

        # Verify selecting a CRM Lead directly without customer_id renders full lead details
        q_lead_res = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Quotation",
                "doc_type": "Quotation",
                "quotation_number": "GL/26/0111",
                "issue_date": "2026-12-30",
                "lead_id": str(self.lead1.id),
                "item_name[]": ["Float Glass 10mm"],
                "quantity[]": ["1"],
                "rate[]": ["1500"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=True,
        )
        self.assertEqual(q_lead_res.status_code, 200)
        self.assertIn(self.lead1.name, q_lead_res.get_data(as_text=True))

    def test_02_invoices_payments_allocations_oms_sync_and_reports(self):
        client = self._acc_client(self.acc_u_acc, self.acc_org1)

        # 1. Create intrastate invoice + interstate (IGST) invoice
        r_inv1 = client.post(
            "/invoices/new",
            data={
                "issue_date": "2026-12-10",
                "due_date": "2026-12-25",
                "customer_id": str(self.cust1.id),
                "status": "Sent",
                "item_name[]": ["Tempered Skylight Glass"],
                "description[]": ["Supply & install"],
                "hsn_sac[]": ["7007"],
                "quantity[]": ["2"],
                "unit[]": ["Nos"],
                "rate[]": ["10000"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=False,
        )
        self.assertEqual(r_inv1.status_code, 302)
        inv1 = Invoice.query.filter_by(customer_id=self.cust1.id).first()
        self.assertIsNotNone(inv1)
        self.assertAlmostEqual(float(inv1.total_amount), 23600.0)
        self.assertAlmostEqual(float(inv1.cgst), 1800.0)
        self.assertAlmostEqual(float(inv1.sgst), 1800.0)
        self.assertAlmostEqual(float(inv1.igst), 0.0)

        r_inv2 = client.post(
            "/invoices/new",
            data={
                "issue_date": "2026-12-12",
                "due_date": "2026-12-27",
                "customer_id": str(self.cust_interstate.id),
                "status": "Sent",
                "is_igst": "1",
                "item_name[]": ["Spider Fitting Assembly"],
                "description[]": ["SS 316 hardware"],
                "hsn_sac[]": ["8302"],
                "quantity[]": ["10"],
                "unit[]": ["Set"],
                "rate[]": ["2000"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=False,
        )
        self.assertEqual(r_inv2.status_code, 302)
        inv2 = Invoice.query.filter_by(customer_id=self.cust_interstate.id).first()
        self.assertAlmostEqual(float(inv2.igst), 3600.0)
        self.assertAlmostEqual(float(inv2.total_amount), 23600.0)

        # Printable invoice PDF view
        inv_pdf_html = client.get(f"/invoices/{inv1.id}/pdf")
        self.assertEqual(inv_pdf_html.status_code, 200)
        self.assertIn(inv1.invoice_number, inv_pdf_html.get_data(as_text=True))

        # 2. Record Due payment, then Mark Received via NEFT (10000 partial toward inv1)
        r_due = client.post(
            "/payments/add",
            data={
                "customer_id": str(self.cust1.id),
                "customer_name": self.cust1.name,
                "mobile": self.cust1.phone_number,
                "invoice_id": str(inv1.id),
                "amount": "23600",
                "due_date": "2026-12-25",
                "status": "Pending",
                "priority": "High",
                "payment_mode": "NEFT",
                "notes": "First stage invoice follow-up",
            },
            follow_redirects=False,
        )
        self.assertEqual(r_due.status_code, 302, r_due.get_data(as_text=True)[:1500])
        pay1 = Payment.query.filter_by(organization_id=self.crm_org1.id).first()
        self.assertIsNotNone(pay1)
        self.assertEqual(pay1.status, PaymentStatus.PENDING)
        detail1 = AccPaymentDetail.query.filter_by(payment_id=pay1.id).first()
        self.assertIsNotNone(detail1)
        self.assertEqual(detail1.payment_method, "NEFT")

        # Mark partial 10000 received using RTGS
        r_recv = client.post(
            f"/payments/{pay1.id}/mark-received",
            data={
                "payment_mode": "RTGS",
                "amount_received": "10000",
                "transaction_reference": "RTGS-AXIS-9988",
                "received_date": "2026-12-20",
                "invoice_id": str(inv1.id),
                "received_remarks": "Part tranche 1",
            },
            follow_redirects=False,
        )
        self.assertEqual(r_recv.status_code, 302)
        db.session.refresh(pay1)
        db.session.refresh(inv1)
        self.assertEqual(pay1.status, PaymentStatus.RECEIVED)
        self.assertAlmostEqual(float(pay1.amount), 10000.0)
        self.assertEqual(inv1.status, InvoiceStatus.PARTIALLY_PAID)

        # Record advance / second IMPS payment 20000 and allocate 13600 to settle inv1 (leaving 6400 advance!)
        r_adv = client.post(
            "/payments/add",
            data={
                "customer_id": str(self.cust1.id),
                "customer_name": self.cust1.name,
                "mobile": self.cust1.phone_number,
                "amount": "20000",
                "received_date": "2026-12-21",
                "status": "Received",
                "payment_mode": "IMPS",
                "transaction_reference": "IMPS-HDFC-7711",
                "is_advance": "1",
            },
            follow_redirects=False,
        )
        self.assertEqual(r_adv.status_code, 302)
        pay2 = Payment.query.filter(Payment.id != pay1.id, Payment.organization_id == self.crm_org1.id).first()
        self.assertIsNotNone(pay2)

        # Allocate 13600 to inv1 -> inv1 becomes PAID; 6400 remains unallocated advance!
        r_alloc = client.post(
            f"/payments/{pay2.id}/allocate",
            data={
                "invoice_id": str(inv1.id),
                "allocated_amount": "13600",
                "payment_mode": "IMPS",
                "reference_number": "IMPS-ALLOC-1",
            },
            follow_redirects=False,
        )
        self.assertEqual(r_alloc.status_code, 302)
        db.session.refresh(inv1)
        self.assertEqual(inv1.status, InvoiceStatus.PAID)
        from services.finance.payments_service import payment_unallocated_balance

        self.assertAlmostEqual(float(payment_unallocated_balance(pay2)), 6400.0)

        # Payment receipt & history render cleanly
        rec_res = client.get(f"/payments/{pay2.id}/receipt")
        self.assertEqual(rec_res.status_code, 200)
        self.assertIn("IMPS", rec_res.get_data(as_text=True))
        hist_res = client.get("/payments/history")
        self.assertEqual(hist_res.status_code, 200)
        self.assertIn("6,400.00", hist_res.get_data(as_text=True))

        # 3. OMS OrderPaymentAllocation bridge inside accounts_oms_reconcile_context works without DB guard error!
        with accounts_oms_reconcile_context():
            oms_ord = OrderMaster(
                master_order_number="ORD-FIN-001",
                organization_id=self.crm_org1.id,
                customer_id=self.cust_interstate.id,
                status=MasterOrderStatus.CONFIRMED.value,
                total_ordered_amount=23600,
                net_order_amount=23600,
                created_by_id=self.emp_owner.id,
            )
            db.session.add(oms_ord)
            db.session.commit()
        r_oms_alloc = client.post(
            f"/payments/{pay2.id}/allocate",
            data={
                "invoice_id": str(inv2.id),
                "order_id": str(oms_ord.id),
                "allocated_amount": "5000",
                "payment_mode": "IMPS",
            },
            follow_redirects=False,
        )
        self.assertEqual(r_oms_alloc.status_code, 302)
        self.assertIsNotNone(OrderPaymentAllocation.query.filter_by(order_id=oms_ord.id).first())

        # 4. GST Reports (GSTR-1 + GSTR-3B JSON, Excel, CSV) & Financial Reports
        gst_page = client.get("/gst-reports?report_type=monthly&year=2026&month=12")
        self.assertEqual(gst_page.status_code, 200)
        self.assertIn("GSTR-1", gst_page.get_data(as_text=True))
        self.assertIn("GSTR-3B", gst_page.get_data(as_text=True))

        gst_json = client.post(
            "/gst-reports/generate",
            data={"report_type": "monthly", "year": "2026", "month": "12"},
        )
        self.assertEqual(gst_json.status_code, 200)
        payload = gst_json.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["report"]["summary"]["total_invoices"], 2)
        self.assertIn("gstr3b", payload["report"])

        gst_xlsx = client.post(
            "/gst-reports/export",
            data={"report_type": "monthly", "year": "2026", "month": "12"},
        )
        self.assertEqual(gst_xlsx.status_code, 200)
        self.assertTrue(gst_xlsx.data.startswith(b"PK"))  # .xlsx zip signature
        gst_xlsx.close()

        gstr3b_csv = client.post(
            "/gst-reports/export-gstr3b",
            data={"report_type": "monthly", "year": "2026", "month": "12"},
        )
        self.assertEqual(gstr3b_csv.status_code, 200)
        self.assertIn(b"3.1(a),Outward Taxable Supplies (Taxable Value),40000.00", gstr3b_csv.data)
        gstr3b_csv.close()

        fin_rep = client.get("/reports/financial?report_type=monthly&year=2026&month=12")
        self.assertEqual(fin_rep.status_code, 200)
        fin_csv = client.get("/reports/financial/export?report_type=monthly&year=2026&month=12")
        self.assertEqual(fin_csv.status_code, 200)
        self.assertIn(b"Total Invoiced Revenue (Incl. GST),47200.00", fin_csv.data)
        fin_csv.close()

    def test_03_expenses_on_behalf_receipt_security_and_rbac_matrix(self):
        # 1. Accountant creates expense on behalf of Finance Executive WITH PNG receipt
        acc_client = self._acc_client(self.acc_u_acc, self.acc_org1)
        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"receipt-image-payload"
        r_exp = acc_client.post(
            "/expenses/add",
            data={
                "title": "Crane Hire Site B",
                "amount": "4500",
                "category": "Materials",
                "date": "2026-12-18",
                "for_someone_else": "1",
                "employee_id": str(self.emp_exec.id),
                "receipts": (io.BytesIO(png_bytes), "crane_bill.png"),
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(r_exp.status_code, 302)
        exp = Expense.query.filter_by(title="Crane Hire Site B").first()
        self.assertIsNotNone(exp)
        self.assertEqual(exp.employee_id, self.emp_exec.id)
        self.assertTrue(exp.receipt_path)

        # Approve -> Paid by Accountant (vouchers.post)
        r_appr = acc_client.post(f"/expenses/{exp.id}/status", data={"status": "Approved"}, follow_redirects=False)
        self.assertEqual(r_appr.status_code, 302)
        db.session.refresh(exp)
        self.assertEqual(exp.status, ExpenseStatus.APPROVED)

        # Private receipt download sets Cache-Control: no-store
        r_rec = acc_client.get(f"/expenses/{exp.id}/receipt/{exp.receipt_path}")
        self.assertEqual(r_rec.status_code, 200)
        self.assertIn("no-store", r_rec.headers.get("Cache-Control", ""))
        self.assertTrue(r_rec.data.startswith(b"\x89PNG"))
        r_rec.close()

        # Path traversal & cross-tenant receipt blocked
        self.assertEqual(acc_client.get(f"/expenses/{exp.id}/receipt/../evil.png").status_code, 404)
        foreign_client = self._acc_client(self.acc_u_foreign, self.acc_org2)
        self.assertEqual(foreign_client.get(f"/expenses/{exp.id}/receipt/{exp.receipt_path}").status_code, 404)
        self.assertEqual(foreign_client.get(f"/expenses/{exp.id}").status_code, 404)

        # 2. Viewer RBAC enforcement: can view list/reports, blocked (403) on create/edit/post/reverse/settings
        viewer_client = self._acc_client(self.acc_u_viewer, self.acc_org1)
        self.assertEqual(viewer_client.get("/quotations/").status_code, 200)
        self.assertEqual(viewer_client.get("/invoices").status_code, 200)
        self.assertEqual(viewer_client.get("/payments/due").status_code, 200)
        self.assertEqual(viewer_client.get("/expenses").status_code, 200)
        self.assertEqual(viewer_client.get("/gst-reports").status_code, 200)
        self.assertEqual(viewer_client.get("/reports/financial").status_code, 200)

        self.assertEqual(viewer_client.get("/quotations/new").status_code, 403)
        self.assertEqual(viewer_client.get("/invoices/new").status_code, 403)
        self.assertEqual(viewer_client.get("/payments/add").status_code, 403)
        self.assertEqual(viewer_client.get("/expenses/add").status_code, 403)
        self.assertEqual(viewer_client.get("/finance-settings").status_code, 403)
        self.assertEqual(viewer_client.post(f"/expenses/{exp.id}/status", data={"status": "Paid"}).status_code, 403)

        # 3. Finance Executive RBAC enforcement: can create drafts/expenses for self, blocked (403) on post/delete/settings/behalf
        exec_client = self._acc_client(self.acc_u_exec, self.acc_org1)
        self.assertEqual(exec_client.get("/quotations/new").status_code, 200)
        self.assertEqual(exec_client.post(f"/expenses/{exp.id}/status", data={"status": "Paid"}).status_code, 403)
        self.assertEqual(exec_client.post(f"/expenses/{exp.id}/delete").status_code, 403)
        self.assertEqual(exec_client.get("/finance-settings").status_code, 403)
        self.assertEqual(
            exec_client.post(
                "/expenses/add",
                data={
                    "title": "Forged Behalf Expense",
                    "amount": "100",
                    "category": "Other",
                    "for_someone_else": "1",
                    "employee_id": str(self.emp_owner.id),
                },
            ).status_code,
            403,
        )

        # 4. Accountant denied (403) on org.settings.manage; Owner allowed (200)
        self.assertEqual(acc_client.get("/finance-settings").status_code, 403)
        owner_client = self._acc_client(self.acc_u_owner, self.acc_org1)
        r_set = owner_client.get("/finance-settings")
        self.assertEqual(r_set.status_code, 200)
        r_set_post = owner_client.post(
            "/finance-settings",
            data={
                "section": "numbering",
                "number_prefix": "GE",
            },
            follow_redirects=False,
        )
        self.assertEqual(r_set_post.status_code, 302)
        s1 = db.session.get(QuotationSettings, self.settings1_id)
        self.assertEqual(s1.number_prefix, "GE")

        # 5. Standalone org with no CRM link renders explicit linking notice cleanly
        std_client = self._acc_client(self.acc_u_standalone, self.acc_org_standalone)
        std_res = std_client.get("/quotations/")
        self.assertEqual(std_res.status_code, 200)
        self.assertIn("requires a CRM-Linked Business", std_res.get_data(as_text=True))

    def test_04_db_guard_still_blocks_non_finance_crm_writes(self):
        with self.assertRaises(CRMWriteForbiddenError):
            cust = db.session.get(Customer, self.cust1.id)
            cust.name = "Tampered Name"
            db.session.flush()
        db.session.rollback()

    def test_05_crm_sso_deep_link_preserves_finance_next_path(self):
        from accounts.activation.handoff import sanitize_sso_next_path
        from utils.accounts_handoff import sign_crm_accounts_handoff

        self.assertEqual(sanitize_sso_next_path("/quotations/new?lead_id=42"), "/quotations/new?lead_id=42")
        self.assertIsNone(sanitize_sso_next_path("https://evil.test/phish"))

        token = sign_crm_accounts_handoff(
            secret=self.app.config["CRM_ACCOUNTS_HANDOFF_SECRET"],
            handoff_type="sso_launch",
            crm_org_id=self.crm_org1.id,
            crm_user_id=self.crm_u_owner.id,
            ttl_seconds=120,
            extra_claims={"next_path": f"/quotations/new?lead_id={self.lead1.id}"},
        )
        acc_anon = self.app.test_client()
        redeem_resp = acc_anon.get(
            f"/auth/sso?token={token}",
            follow_redirects=False,
        )
        self.assertEqual(redeem_resp.status_code, 302)
        self.assertIn(f"/quotations/new?lead_id={self.lead1.id}", redeem_resp.location)

        # Malicious open-redirect next_path in signed payload is stripped safely to /dashboard
        evil_token = sign_crm_accounts_handoff(
            secret=self.app.config["CRM_ACCOUNTS_HANDOFF_SECRET"],
            handoff_type="sso_launch",
            crm_org_id=self.crm_org1.id,
            crm_user_id=self.crm_u_owner.id,
            ttl_seconds=120,
            extra_claims={"next_path": "https://evil.test/steal"},
        )
        evil_resp = acc_anon.get(f"/auth/sso?token={evil_token}", follow_redirects=False)
        self.assertEqual(evil_resp.status_code, 302)
        self.assertTrue(evil_resp.location.endswith("/dashboard"))

    def test_06_browser_html_refresh_when_unauthenticated_or_expired_redirects_to_login(self):
        # Browser HTML GET without session -> 302 to /auth/login?next=...
        anon_client = self.app.test_client()
        browser_res = anon_client.get(
            "/quotations/new?lead_id=1",
            headers={"Accept": "text/html,application/xhtml+xml"},
            follow_redirects=False,
        )
        self.assertEqual(browser_res.status_code, 302)
        parsed = urlparse(browser_res.location)
        self.assertEqual(parsed.path, "/auth/login")
        qs = parse_qs(parsed.query)
        self.assertEqual(qs.get("next"), ["/quotations/new?lead_id=1"])

        # Following redirect renders the Sign In page cleanly
        login_page = anon_client.get(
            "/dashboard",
            headers={"Accept": "text/html"},
            follow_redirects=True,
        )
        self.assertEqual(login_page.status_code, 200)
        self.assertIn("Sign in to Accounts", login_page.get_data(as_text=True))

        # Stale / revoked session token_version on browser HTML GET also redirects to login
        stale_client = self._acc_client(self.acc_u_owner, self.acc_org1)
        with self.app.app_context():
            u = db.session.get(AccUser, self.acc_u_owner.id)
            u.token_version = int(u.token_version or 1) + 1
            db.session.commit()
        stale_res = stale_client.get(
            "/invoices",
            headers={"Accept": "text/html"},
            follow_redirects=False,
        )
        self.assertEqual(stale_res.status_code, 302)
        self.assertTrue(urlparse(stale_res.location).path.endswith("/auth/login"))

        # API / XHR / non-HTML requests still receive HTTP 401 JSON
        json_res = anon_client.get(
            "/quotations/",
            headers={"Accept": "application/json"},
            follow_redirects=False,
        )
        self.assertEqual(json_res.status_code, 401)
        self.assertEqual(json_res.get_json().get("error"), "unauthenticated")

        post_res = anon_client.post(
            "/quotations/new",
            headers={"Accept": "text/html"},
            follow_redirects=False,
        )
        self.assertEqual(post_res.status_code, 401)
        self.assertEqual(post_res.get_json().get("error"), "unauthenticated")

    def test_07_quotation_world_currencies_default_inr_and_selection(self):
        import json

        from services.finance.quotations_service import (
            WORLD_CURRENCIES,
            format_currency_in_words,
            parse_quotation_tax_config,
        )

        self.assertGreaterEqual(len(WORLD_CURRENCIES), 150)
        self.assertEqual(WORLD_CURRENCIES[0][0], "INR")

        client = self._acc_client(self.acc_u_owner, self.acc_org1)
        create_page = client.get("/quotations/new")
        self.assertEqual(create_page.status_code, 200)
        html = create_page.get_data(as_text=True)
        self.assertIn('id="qt-currency-select"', html)
        self.assertIn('value="INR"', html)
        self.assertIn("Indian Rupee (INR, ₹)", html)
        for sample_code in ("USD", "EUR", "GBP", "AED", "JPY", "AUD", "CAD", "SGD", "CHF", "SAR", "CNY", "ZAR", "BRL"):
            self.assertIn(f'value="{sample_code}"', html)

        # Save a quotation in USD and verify persistence, view, edit, and PDF
        usd_cfg = json.dumps(
            {
                "currency": "USD",
                "tax_type": "VAT",
                "place_of_supply": "Gujarat",
                "cess_rate": 0,
                "reverse_charge": False,
                "is_configured": True,
            }
        )
        resp_usd = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Export Glass Quote",
                "doc_type": "Quotation",
                "issue_date": "2026-12-30",
                "customer_id": str(self.cust1.id),
                "currency": "USD",
                "additional_info": usd_cfg,
                "item_name[]": ["Low-E Insulated Panel"],
                "width[]": ["0"],
                "height[]": ["0"],
                "quantity[]": ["10"],
                "unit[]": ["Pcs"],
                "rate[]": ["100"],
                "discount[]": ["0"],
                "discount_type[]": ["flat"],
                "gst_rate[]": ["10"],
                "status": "Draft",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp_usd.status_code, 302, resp_usd.get_data(as_text=True)[:1200])
        q_usd = Quotation.query.filter_by(
            organization_id=self.crm_org1.id, quotation_title="Export Glass Quote"
        ).first()
        self.assertIsNotNone(q_usd)
        self.assertIn("Dollars", q_usd.total_in_words or "")
        self.assertEqual(
            format_currency_in_words(1100.0, "USD"),
            "Dollars One Thousand One Hundred Only",
        )
        parsed_cfg = parse_quotation_tax_config(q_usd)
        self.assertEqual(parsed_cfg["currency"], "USD")
        self.assertEqual(parsed_cfg["currency_symbol"], "$")

        view_resp = client.get(f"/quotations/{q_usd.id}")
        self.assertEqual(view_resp.status_code, 200)
        view_html = view_resp.get_data(as_text=True)
        self.assertIn("USD &middot; US Dollar", view_html)
        self.assertIn("Total Value (USD)", view_html)
        self.assertIn("$1,100.00", view_html)

        edit_resp = client.get(f"/quotations/{q_usd.id}/edit")
        self.assertEqual(edit_resp.status_code, 200)
        edit_html = edit_resp.get_data(as_text=True)
        self.assertIn("Total (<span id=\"qt-sum-currency-code\">USD</span>)", edit_html)

        pdf_resp = client.get(f"/quotations/{q_usd.id}/pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertTrue(pdf_resp.data.startswith(b"%PDF"))

    def test_08_quotation_number_and_currency_format_modal_options(self):
        import json

        from services.finance.quotations_service import (
            format_formatted_money,
            parse_quotation_tax_config,
        )

        client = self._acc_client(self.acc_u_owner, self.acc_org1)
        page = client.get("/quotations/new")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        for marker in (
            "qt-num-modal-backdrop",
            "Number and Currency Format",
            "Change Number Systems",
            "Select Number Format",
            "India - English (Lakhs)",
            "United States - English (Millions)",
            "Choose From Other Countries",
            "Select Decimal Digits",
            "99.0000",
            "Apply Round-off to Quantity",
            "Apply Round-off to Rate",
            "Add Custom Currency Symbol",
        ):
            self.assertIn(marker, html)

        # Verify locale grouping, decimal precision, custom currency symbol, and round-off calculation
        self.assertEqual(
            format_formatted_money(
                12345679,
                "INR",
                {"number_format": "en-IN", "decimal_mode": "0"},
            ),
            "₹1,23,45,679",
        )
        self.assertEqual(
            format_formatted_money(
                12345679.5,
                "USD",
                {"number_format": "en-US", "decimal_mode": "3", "custom_currency_symbol": "US$"},
            ),
            "US$12,345,679.500",
        )
        self.assertEqual(
            format_formatted_money(
                12345679.25,
                "EUR",
                {"number_format": "de-DE", "decimal_mode": "2"},
            ),
            "€12.345.679,25",
        )

        fmt_cfg = json.dumps(
            {
                "currency": "EUR",
                "number_format": "en-US",
                "decimal_mode": "3",
                "round_quantity": True,
                "round_rate": True,
                "custom_currency_symbol": "EUR*",
                "tax_type": "VAT",
                "is_configured": True,
            }
        )
        post_resp = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Formatted Export Quote",
                "doc_type": "Quotation",
                "issue_date": "2026-12-30",
                "customer_id": str(self.cust1.id),
                "currency": "EUR",
                "additional_info": fmt_cfg,
                "item_name[]": ["Custom Facade Module"],
                "quantity[]": ["2.6"],
                "rate[]": ["100.4"],
                "gst_rate[]": ["10"],
                "status": "Draft",
            },
            follow_redirects=False,
        )
        self.assertEqual(post_resp.status_code, 302, post_resp.get_data(as_text=True)[:1000])
        q_fmt = Quotation.query.filter_by(
            organization_id=self.crm_org1.id, quotation_title="Formatted Export Quote"
        ).first()
        self.assertIsNotNone(q_fmt)
        # Quantity 2.6 -> 3.0; Rate 100.4 -> 100.0 => Subtotal 300.0 + 10% VAT = 330.0
        self.assertAlmostEqual(float(q_fmt.items[0].quantity), 3.0)
        self.assertAlmostEqual(float(q_fmt.items[0].rate), 100.0)
        self.assertAlmostEqual(float(q_fmt.subtotal), 300.0)
        self.assertAlmostEqual(float(q_fmt.total_amount), 330.0)

        saved_cfg = parse_quotation_tax_config(q_fmt)
        self.assertEqual(saved_cfg["number_format"], "en-US")
        self.assertEqual(saved_cfg["decimal_mode"], "3")
        self.assertEqual(saved_cfg["decimals"], 3)
        self.assertTrue(saved_cfg["round_quantity"])
        self.assertTrue(saved_cfg["round_rate"])
        self.assertEqual(saved_cfg["custom_currency_symbol"], "EUR*")

        view_resp = client.get(f"/quotations/{q_fmt.id}")
        self.assertEqual(view_resp.status_code, 200)
        self.assertIn("EUR*330.000", view_resp.get_data(as_text=True))

        pdf_resp = client.get(f"/quotations/{q_fmt.id}/pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertTrue(pdf_resp.data.startswith(b"%PDF"))

    def test_09_customize_columns_and_formulas_full_customization(self):
        import json

        from services.finance.quotations_service import (
            _safe_eval_formula,
            build_quotation_display_columns,
            parse_quotation_tax_config,
        )

        # Safe arithmetic evaluator works and blocks unsafe expressions
        self.assertAlmostEqual(_safe_eval_formula("width * height + col_pkg", {"width": 12, "height": 10, "col_pkg": 5}), 125.0)
        self.assertAlmostEqual(_safe_eval_formula("__import__('os').system('echo x')", {"width": 12}), 0.0)

        client = self._acc_client(self.acc_u_owner, self.acc_org1)
        form_get = client.get("/quotations/new")
        self.assertEqual(form_get.status_code, 200)
        form_html = form_get.get_data(as_text=True)
        for marker in (
            "qt-cols-modal-backdrop",
            "Customize Columns &amp; Formulas",
            "+ Add New Column",
            "Column Name",
            "Column Type",
            "Reset to Default",
            "qt-ref-table-header",
            "item_custom_values[]",
        ):
            self.assertIn(marker, form_html)

        custom_schema = [
            {"key": "desc", "label": "Glass Spec", "type": "TEXT", "visible": True, "private": False, "is_custom": False, "formula": "", "pinned": True},
            {"key": "w", "label": "Width", "type": "NUMBER", "visible": True, "private": False, "is_custom": False, "formula": ""},
            {"key": "h", "label": "Height", "type": "NUMBER", "visible": True, "private": False, "is_custom": False, "formula": ""},
            {"key": "uom", "label": "Unit of Measure", "type": "TEXT", "visible": False, "private": False, "is_custom": False, "formula": ""},
            {"key": "col_pkg", "label": "Packs", "type": "NUMBER", "visible": True, "private": False, "is_custom": True, "formula": ""},
            {"key": "col_score", "label": "Surface Score", "type": "FORMULA", "visible": True, "private": False, "is_custom": True, "formula": "width * height + col_pkg"},
            {"key": "col_cost", "label": "Internal Cost", "type": "CURRENCY", "visible": True, "private": True, "is_custom": True, "formula": ""},
            {"key": "qty", "label": "Quantity", "type": "NUMBER", "visible": True, "private": False, "is_custom": False, "formula": ""},
            {"key": "rate", "label": "Unit Price", "type": "CURRENCY", "visible": True, "private": False, "is_custom": False, "formula": ""},
            {"key": "gst", "label": "GST Rate", "type": "NUMBER", "visible": True, "private": False, "is_custom": False, "formula": ""},
            {"key": "amt", "label": "Amount", "type": "FORMULA", "visible": True, "private": False, "is_custom": False, "formula": ""},
            {"key": "tot", "label": "Total", "type": "FORMULA", "visible": True, "private": False, "is_custom": False, "formula": ""},
        ]
        cfg_json = json.dumps(
            {
                "currency": "INR",
                "tax_type": "GST (India)",
                "area_formula": "minimal_1",
                "columns_schema": custom_schema,
                "is_configured": True,
            }
        )
        post_resp = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Custom Goods Quote",
                "doc_type": "Quotation",
                "issue_date": "2026-12-31",
                "customer_id": str(self.cust1.id),
                "additional_info": cfg_json,
                "item_name[]": ["Laminated Acoustic Glass"],
                "width[]": ["12"],
                "height[]": ["10"],
                "quantity[]": ["2"],
                "rate[]": ["500"],
                "gst_rate[]": ["18"],
                "item_custom_values[]": [json.dumps({"col_pkg": "5", "col_cost": "220"})],
                "status": "Draft",
            },
            follow_redirects=False,
        )
        self.assertEqual(post_resp.status_code, 302, post_resp.get_data(as_text=True)[:1000])
        q_custom = Quotation.query.filter_by(
            organization_id=self.crm_org1.id, quotation_title="Custom Goods Quote"
        ).first()
        self.assertIsNotNone(q_custom)

        parsed_cfg = parse_quotation_tax_config(q_custom)
        self.assertEqual(parsed_cfg["area_formula"], "minimal_1")
        self.assertEqual(parsed_cfg["item_custom_rows"][0]["col_pkg"], "5")
        self.assertEqual(parsed_cfg["item_custom_rows"][0]["col_score"], "125.00")
        self.assertEqual(parsed_cfg["item_custom_rows"][0]["col_cost"], "220")

        pub_keys = [c["key"] for c in build_quotation_display_columns(parsed_cfg)]
        self.assertIn("col_pkg", pub_keys)
        self.assertIn("col_score", pub_keys)
        self.assertNotIn("col_cost", pub_keys)  # private excluded
        self.assertNotIn("uom", pub_keys)       # hidden excluded
        self.assertNotIn("hsn", pub_keys)       # removed built-in stays removed
        self.assertNotIn("disc", pub_keys)      # removed built-in stays removed

        # View shows custom public columns + renamed headers, hides private/hidden columns
        view_html = client.get(f"/quotations/{q_custom.id}").get_data(as_text=True)
        for v_mark in ("Glass Spec", "Unit Price", "Packs", "Surface Score", "125.00"):
            self.assertIn(v_mark, view_html)
        self.assertNotIn("Internal Cost", view_html)

        # Edit page retains private column & formula schema for internal team editing
        edit_html = client.get(f"/quotations/{q_custom.id}/edit").get_data(as_text=True)
        self.assertIn("Internal Cost", edit_html)
        self.assertIn("Surface Score", edit_html)

        # PDF generation succeeds cleanly with custom columns
        pdf_resp = client.get(f"/quotations/{q_custom.id}/pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertTrue(pdf_resp.data.startswith(b"%PDF"))

    def test_10_quotation_logo_upload_csp_blob_and_media_serving(self):
        import io
        from PIL import Image

        client = self._acc_client(self.acc_u_owner, self.acc_org1)
        new_resp = client.get("/quotations/new")
        self.assertEqual(new_resp.status_code, 200)
        csp = new_resp.headers.get("Content-Security-Policy", "")
        self.assertIn("blob:", csp)
        new_html = new_resp.get_data(as_text=True)
        self.assertIn('id="qt-header-logo-inp" class="qt-col-hidden"', new_html)

        img_buf = io.BytesIO()
        Image.new("RGBA", (32, 32), (37, 99, 235, 255)).save(img_buf, format="PNG")
        img_buf.seek(0)
        banner_buf = io.BytesIO()
        Image.new("RGBA", (120, 32), (15, 23, 42, 255)).save(banner_buf, format="PNG")
        banner_buf.seek(0)

        post_resp = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Logo Preview Quote",
                "doc_type": "Quotation",
                "issue_date": "2026-12-31",
                "customer_id": str(self.cust1.id),
                "header_banner": (banner_buf, "company_banner.png"),
                "header_logo": (img_buf, "company_logo.png"),
                "item_name[]": ["Clear Glass"],
                "quantity[]": ["1"],
                "rate[]": ["100"],
                "gst_rate[]": ["18"],
                "status": "Draft",
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(post_resp.status_code, 302, post_resp.get_data(as_text=True)[:1000])
        q_logo = Quotation.query.filter_by(
            organization_id=self.crm_org1.id, quotation_title="Logo Preview Quote"
        ).first()
        self.assertIsNotNone(q_logo)

        from services.finance.quotations_service import parse_quotation_tax_config

        cfg = parse_quotation_tax_config(q_logo)
        self.assertTrue(cfg["banner_path"].startswith("qbanner_"))
        self.assertTrue(cfg["logo_path"].startswith("qlogo_"))

        # Edit and View both render separate Header Banner & Business Logo via /finance-media/logos/<file>
        edit_html = client.get(f"/quotations/{q_logo.id}/edit").get_data(as_text=True)
        self.assertIn(f"/finance-media/logos/{cfg['banner_path']}", edit_html)
        self.assertIn(f"/finance-media/logos/{cfg['logo_path']}", edit_html)

        view_html = client.get(f"/quotations/{q_logo.id}").get_data(as_text=True)
        self.assertIn(f"/finance-media/logos/{cfg['banner_path']}", view_html)
        self.assertIn(f"/finance-media/logos/{cfg['logo_path']}", view_html)

        media_resp = client.get(f"/finance-media/logos/{cfg['logo_path']}")
        self.assertEqual(media_resp.status_code, 200)
        self.assertTrue(media_resp.data.startswith(b"\x89PNG"))
        media_resp.close()

    def test_11_sidebar_default_open_and_auto_collapsed_on_document_creation(self):
        client = self._acc_client(self.acc_u_owner, self.acc_org1)

        # Normal workspace pages keep sidebar expanded by default
        for open_url in ("/dashboard", "/quotations/", "/invoices/", "/expenses/"):
            html = client.get(open_url).get_data(as_text=True)
            self.assertIn('data-default-collapsed="false"', html, open_url)
            self.assertIn('data-sidebar-collapse', html, open_url)
            self.assertNotIn('class="ws-sidebar is-collapsed"', html, open_url)

        # Document creation & edit pages auto-collapse sidebar into narrow icon rail
        for doc_url in ("/quotations/new", "/invoices/new", "/payments/add", "/expenses/add"):
            html = client.get(doc_url).get_data(as_text=True)
            self.assertIn('data-default-collapsed="true"', html, doc_url)
            self.assertIn('class="ws-sidebar is-collapsed"', html, doc_url)
            self.assertIn('data-sidebar-collapse', html, doc_url)

    def test_12_bank_and_upi_details_persistence_and_section_formatting(self):
        client = self._acc_client(self.acc_u_owner, self.acc_org1)

        # Even if legacy QuotationSettings holds bank fields, new org with no acc_bank_account starts clean
        from services.finance import get_or_create_finance_settings

        legacy_s = get_or_create_finance_settings(self.crm_org1.id)
        legacy_s.bank_name = "Legacy Bank"
        legacy_s.bank_account_no = "999900001111"
        legacy_s.bank_ifsc = "LEGC0001111"
        legacy_s.beneficiary_name = "Legacy Holder"
        db.session.commit()

        # Clean slate: Refrens-style Bank & UPI empty-state cards and collapsed Add Signature appear
        empty_html = client.get("/quotations/new").get_data(as_text=True)
        self.assertIn("Add Bank Account Details", empty_html)
        self.assertIn("+ Add Bank Account", empty_html)
        self.assertNotIn("Legacy Holder", empty_html)
        self.assertNotIn("999900001111", empty_html)
        self.assertIn("Add UPI Details", empty_html)
        self.assertIn("+ Add UPI ID", empty_html)
        self.assertIn("Add Signature", empty_html)

        # Save Bank Account into acc_bank_account table (mirrors to QuotationSettings)
        r_bank = client.post(
            "/quotations/api/bank-accounts/save",
            json={
                "bank_name": "Axis Bank",
                "account_number": "900012345678",
                "ifsc_code": "utib0000123",
                "branch": "Navrangpura",
                "beneficiary_name": "GlassEntials Accounts",
                "account_type": "Current",
                "is_default": True,
            },
        )
        self.assertEqual(r_bank.status_code, 201)
        b_json = r_bank.get_json()
        self.assertTrue(b_json["success"])
        bank_row = AccBankAccount.query.filter_by(acc_organization_id=self.acc_org1.id).first()
        self.assertIsNotNone(bank_row)
        self.assertEqual(bank_row.ifsc_code, "UTIB0000123")
        self.assertTrue(bank_row.is_default)

        # Save UPI ID into acc_upi_account table
        r_upi = client.post(
            "/quotations/api/upi-accounts/save",
            json={
                "upi_id": "glassentials@okicici",
                "label": "Google Pay",
                "let_pay_any_amount": True,
                "is_default": True,
            },
        )
        self.assertEqual(r_upi.status_code, 201)
        u_json = r_upi.get_json()
        self.assertTrue(u_json["success"])
        upi_row = AccUpiAccount.query.filter_by(acc_organization_id=self.acc_org1.id).first()
        self.assertIsNotNone(upi_row)
        self.assertEqual(upi_row.upi_id, "glassentials@okicici")

        # Subsequent /quotations/new automatically loads both DB records in selectors & active display
        loaded_html = client.get("/quotations/new").get_data(as_text=True)
        self.assertIn("Axis Bank", loaded_html)
        self.assertIn("900012345678", loaded_html)
        self.assertIn("glassentials@okicici", loaded_html)

        # Edit existing DB bank & UPI rows
        r_bank_upd = client.post(
            "/quotations/api/bank-accounts/save",
            json={
                "id": bank_row.id,
                "bank_name": "Axis Bank",
                "account_number": "900012345678",
                "ifsc_code": "UTIB0000123",
                "branch": "C.G. Road",
                "beneficiary_name": "GlassEntials Pvt Ltd",
                "account_type": "Current",
                "is_default": True,
            },
        )
        self.assertEqual(r_bank_upd.status_code, 200)
        db.session.refresh(bank_row)
        self.assertEqual(bank_row.branch, "C.G. Road")

        # Cross-tenant isolation: foreign org cannot edit org1 bank or UPI record
        foreign_client = self._acc_client(self.acc_u_foreign, self.acc_org2)
        r_idor_bank = foreign_client.post(
            "/quotations/api/bank-accounts/save",
            json={"id": bank_row.id, "bank_name": "Evil", "account_number": "1234"},
        )
        self.assertEqual(r_idor_bank.status_code, 404)
        r_idor_upi = foreign_client.post(
            "/quotations/api/upi-accounts/save",
            json={"id": upi_row.id, "upi_id": "evil@upi"},
        )
        self.assertEqual(r_idor_upi.status_code, 404)

    def test_13_terms_and_conditions_separate_table_and_conversion(self):
        client = self._acc_client(self.acc_u_owner, self.acc_org1)

        # Create page renders convertible "+ Add Terms & Conditions" button & card controls
        form_html = client.get("/quotations/new").get_data(as_text=True)
        self.assertIn('data-qt-convert="true"', form_html)
        self.assertIn("Add New Term", form_html)
        self.assertIn("Add New Group", form_html)
        self.assertIn("Save as Default Terms", form_html)

        # Save reusable default terms into separate acc_quotation_term table
        r_def = client.post(
            "/quotations/api/terms/save-defaults",
            json={
                "terms": [
                    {"group_name": "", "term_text": "Applicable taxes will be extra."},
                    {"group_name": "", "term_text": "Work will resume after advance payment."},
                ]
            },
        )
        self.assertEqual(r_def.status_code, 200)
        self.assertTrue(r_def.get_json()["success"])
        def_rows = AccQuotationTerm.query.filter_by(
            acc_organization_id=self.acc_org1.id, quotation_id=None, is_default=True
        ).order_by(AccQuotationTerm.sort_order.asc()).all()
        self.assertEqual(len(def_rows), 2)
        self.assertEqual(def_rows[0].term_text, "Applicable taxes will be extra.")

        # New quotation page preloads org defaults in data-default-terms
        prefill_html = client.get("/quotations/new").get_data(as_text=True)
        self.assertIn("Applicable taxes will be extra.", prefill_html)
        self.assertIn("Work will resume after advance payment.", prefill_html)

        # Submitting a quotation persists ordered + grouped rows in acc_quotation_term
        r_create = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Quotation",
                "quotation_number": "GL/26/0201",
                "issue_date": "2026-12-31",
                "customer_id": str(self.cust1.id),
                "acc_terms_active": "1",
                "acc_term_group[]": ["", "", "Payment & Delivery"],
                "acc_term_text[]": [
                    "Applicable taxes will be extra.",
                    "Work will resume after advance payment.",
                    "50% advance against order confirmation.",
                ],
                "item_name[]": ["Toughened Glass 12mm"],
                "quantity[]": ["1"],
                "rate[]": ["2500"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=True,
        )
        self.assertEqual(r_create.status_code, 200)
        view_html = r_create.get_data(as_text=True)
        self.assertIn("Applicable taxes will be extra.", view_html)
        self.assertIn("Work will resume after advance payment.", view_html)
        self.assertIn("Payment &amp; Delivery", view_html)
        self.assertIn("50% advance against order confirmation.", view_html)

        q_obj = Quotation.query.filter_by(quotation_number="GL/26/0201").first()
        self.assertIsNotNone(q_obj)
        saved_terms = AccQuotationTerm.query.filter_by(
            quotation_id=q_obj.id, is_active=True
        ).order_by(AccQuotationTerm.sort_order.asc()).all()
        self.assertEqual(len(saved_terms), 3)
        self.assertEqual(saved_terms[2].group_name, "Payment & Delivery")

        # Edit page renders converted open Terms & Conditions card and hides convertible pill
        edit_html = client.get(f"/quotations/{q_obj.id}/edit").get_data(as_text=True)
        self.assertIn('id="qt-acc-terms-active" name="acc_terms_active" value="1"', edit_html)
        self.assertIn("50% advance against order confirmation.", edit_html)

        # PDF generation succeeds with acc_quotation_terms & full-bleed border-to-border banner helper
        from PIL import Image as _PILImage
        from reportlab.lib.pagesizes import A4 as _rl_A4
        from reportlab.lib.units import mm as _rl_mm
        from utils.quotation_pdf import _load_fullwidth_banner_rl_image

        tall_buf = io.BytesIO()
        _PILImage.new("RGB", (300, 110), (32, 32, 36)).save(tall_buf, format="PNG")
        page_w_pt = _rl_A4[0]
        full_banner = _load_fullwidth_banner_rl_image(
            tall_buf.getvalue(), target_width=page_w_pt, max_height=43 * _rl_mm
        )
        self.assertIsNotNone(full_banner)
        self.assertAlmostEqual(full_banner.drawWidth, page_w_pt, places=1)
        self.assertAlmostEqual(full_banner.drawHeight, 43 * _rl_mm, places=1)

        # Default terms auto-activate on /quotations/new and fall back cleanly on PDF/View if quote has none hidden
        self.assertIn('id="qt-acc-terms-active" name="acc_terms_active" value="1"', prefill_html)
        r_no_terms_quote = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Quotation",
                "quotation_number": "GL/26/0202",
                "issue_date": "2026-12-31",
                "customer_id": str(self.cust1.id),
                "item_name[]": ["Glass Sheet"],
                "quantity[]": ["1"],
                "rate[]": ["500"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=False,
        )
        self.assertEqual(r_no_terms_quote.status_code, 302)
        q_def_fb = Quotation.query.filter_by(quotation_number="GL/26/0202").first()
        view_fb_html = client.get(f"/quotations/{q_def_fb.id}").get_data(as_text=True)
        self.assertIn("Applicable taxes will be extra.", view_fb_html)
        pdf_fb_res = client.get(f"/quotations/{q_def_fb.id}/pdf")
        self.assertEqual(pdf_fb_res.status_code, 200)
        self.assertTrue(pdf_fb_res.data.startswith(b"%PDF"))
        pdf_fb_res.close()

        pdf_res = client.get(f"/quotations/{q_obj.id}/pdf")
        self.assertEqual(pdf_res.status_code, 200)
        self.assertTrue(pdf_res.data.startswith(b"%PDF"))
        pdf_res.close()

        # Duplicate clones acc_quotation_term rows cleanly
        dup_res = client.post(f"/quotations/{q_obj.id}/duplicate", follow_redirects=False)
        self.assertEqual(dup_res.status_code, 302)
        dup_q = Quotation.query.filter(
            Quotation.id != q_obj.id, Quotation.organization_id == self.crm_org1.id
        ).order_by(Quotation.id.desc()).first()
        self.assertIsNotNone(dup_q)
        dup_terms = AccQuotationTerm.query.filter_by(quotation_id=dup_q.id, is_deleted=False).all()
        self.assertEqual(len(dup_terms), 3)

    def test_14_accounts_portal_soft_delete_and_trash_restore(self):
        """Every delete/replace action in Accounts Portal soft-deletes and preserves records for Trash restore."""
        from model import (
            InvoiceItem,
            PaymentDocument,
            QuotationAttachment,
            QuotationCustomField,
            QuotationItem,
            QuotationTerm,
            QuotationTermGroup,
        )

        client = self._acc_client(self.acc_u_owner, self.acc_org1)

        # 1. Bank account soft-delete + Trash restore
        r_b = client.post(
            "/quotations/api/bank-accounts/save",
            json={"bank_name": "SoftDel Bank", "account_number": "777000111222", "is_default": True},
        )
        bank_id = r_b.get_json()["bank_account"]["id"]
        self.assertEqual(client.post(f"/quotations/api/bank-accounts/{bank_id}/delete").status_code, 200)
        b_row = db.session.get(AccBankAccount, bank_id)
        self.assertIsNotNone(b_row)
        self.assertTrue(b_row.is_deleted)
        self.assertIsNotNone(b_row.deleted_at)
        self.assertEqual(b_row.deleted_by_acc_user_id, self.acc_u_owner.id)
        self.assertNotIn("SoftDel Bank", client.get("/quotations/new").get_data(as_text=True))

        # 2. UPI ID soft-delete + Trash restore
        r_u = client.post(
            "/quotations/api/upi-accounts/save",
            json={"upi_id": "softdel@okaxis", "label": "Office", "is_default": True},
        )
        upi_id = r_u.get_json()["upi_account"]["id"]
        self.assertEqual(client.post(f"/quotations/api/upi-accounts/{upi_id}/delete").status_code, 200)
        u_row = db.session.get(AccUpiAccount, upi_id)
        self.assertIsNotNone(u_row)
        self.assertTrue(u_row.is_deleted)
        self.assertIsNotNone(u_row.deleted_at)
        self.assertNotIn("softdel@okaxis", client.get("/quotations/new").get_data(as_text=True))

        # 3. Accounts Client soft-delete
        r_c = client.post(
            "/quotations/api/clients/create",
            json={"company": "SoftDel Client Co", "name": "Priya Nair"},
        )
        cli_id = r_c.get_json()["client"]["id"]
        self.assertEqual(client.post(f"/quotations/api/clients/{cli_id}/delete").status_code, 200)
        c_row = db.session.get(AccClient, cli_id)
        self.assertIsNotNone(c_row)
        self.assertTrue(c_row.is_deleted)
        self.assertNotIn(f"acc_client:{cli_id}", client.get("/quotations/new").get_data(as_text=True))

        # 4. Default Terms replacement soft-deletes old rows instead of hard-deleting
        client.post("/quotations/api/terms/save-defaults", json={"terms": [{"term_text": "Old Term A"}]})
        client.post("/quotations/api/terms/save-defaults", json={"terms": [{"term_text": "New Term B"}]})
        old_term = AccQuotationTerm.query.filter_by(acc_organization_id=self.acc_org1.id, term_text="Old Term A").first()
        self.assertIsNotNone(old_term)
        self.assertTrue(old_term.is_deleted)

        # 5. Finance settings Annexure term soft-deletes (is_active=False, row kept)
        grp = QuotationTermGroup(organization_id=self.crm_org1.id, name="G1", is_active=True)
        db.session.add(grp)
        db.session.flush()
        sterm = QuotationTerm(group_id=grp.id, organization_id=self.crm_org1.id, term_title="T1", term_body="Body1", is_active=True)
        db.session.add(sterm)
        db.session.commit()
        self.assertEqual(client.post(f"/finance-settings/terms/{sterm.id}/delete").status_code, 302)
        db.session.refresh(sterm)
        self.assertFalse(sterm.is_active)

        # 6. Quotation attachment soft-delete preserves DB row + file on disk and blocks download
        r_q = client.post(
            "/quotations/new",
            data={
                "quotation_number": "GL/26/0301",
                "issue_date": "2026-12-31",
                "customer_id": str(self.cust1.id),
                "item_name[]": ["Glass Panel"],
                "quantity[]": ["1"],
                "rate[]": ["500"],
                "gst_rate[]": ["18"],
                "attachments[]": (io.BytesIO(b"%PDF-1.4 spec"), "spec.pdf"),
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(r_q.status_code, 302)
        q_att_parent = Quotation.query.filter_by(quotation_number="GL/26/0301").first()
        att = QuotationAttachment.query.filter_by(quotation_id=q_att_parent.id).first()
        self.assertIsNotNone(att)
        self.assertEqual(client.post(f"/quotations/attachment/{att.id}/delete").status_code, 200)
        att_row = db.session.get(QuotationAttachment, att.id)
        self.assertIsNotNone(att_row)
        self.assertTrue(att_row.is_deleted)
        self.assertEqual(client.get(f"/quotations/attachment/{att.id}").status_code, 404)

        # Editing quotation soft-deletes old QuotationItem rows instead of hard deleting
        r_qe = client.post(
            f"/quotations/{q_att_parent.id}/edit",
            data={
                "quotation_number": q_att_parent.quotation_number,
                "issue_date": "2026-12-31",
                "customer_id": str(self.cust1.id),
                "item_name[]": ["Glass Panel v2"],
                "quantity[]": ["2"],
                "rate[]": ["600"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=False,
        )
        self.assertEqual(r_qe.status_code, 302)
        db.session.refresh(q_att_parent)
        self.assertEqual([it.item_name for it in q_att_parent.items], ["Glass Panel v2"])
        old_q_item = QuotationItem.query.filter_by(
            quotation_id=q_att_parent.id, item_name="Glass Panel", is_deleted=True
        ).first()
        self.assertIsNotNone(old_q_item)

        # 6b. Invoice item soft-delete on edit + Invoice soft-delete + Payment document & allocation soft-delete
        r_inv = client.post(
            "/invoices/new",
            data={
                "customer_id": str(self.cust1.id),
                "issue_date": "2026-12-31",
                "item_name[]": ["Toughened Sheet"],
                "quantity[]": ["1"],
                "rate[]": ["1000"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=False,
        )
        self.assertEqual(r_inv.status_code, 302)
        inv_sd = Invoice.query.filter_by(organization_id=self.crm_org1.id).order_by(Invoice.id.desc()).first()
        self.assertIsNotNone(inv_sd)
        r_inv_ed = client.post(
            f"/invoices/{inv_sd.id}/edit",
            data={
                "customer_id": str(self.cust1.id),
                "issue_date": "2026-12-31",
                "item_name[]": ["Toughened Sheet v2"],
                "quantity[]": ["1"],
                "rate[]": ["1000"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=False,
        )
        self.assertEqual(r_inv_ed.status_code, 302)
        db.session.refresh(inv_sd)
        self.assertEqual([it.item_name for it in inv_sd.items], ["Toughened Sheet v2"])
        self.assertIsNotNone(
            InvoiceItem.query.filter_by(invoice_id=inv_sd.id, item_name="Toughened Sheet", is_deleted=True).first()
        )

        # Custom field & Term group soft-delete
        self.assertEqual(
            client.post("/finance-settings/custom-fields", data={"label": "Site Zone"}).status_code,
            302,
        )
        cf_sd = QuotationCustomField.query.filter_by(organization_id=self.crm_org1.id, label="Site Zone").first()
        self.assertEqual(client.post(f"/finance-settings/custom-fields/{cf_sd.id}/delete").status_code, 302)
        db.session.refresh(cf_sd)
        self.assertTrue(cf_sd.is_deleted)
        self.assertEqual(client.post(f"/finance-settings/terms/groups/{grp.id}/delete").status_code, 302)
        db.session.refresh(grp)
        self.assertTrue(grp.is_deleted)

        # 7. Payment + Document + Allocation soft-delete sets is_deleted=True
        r_p = client.post(
            "/payments/add",
            data={
                "customer_name": "Apex Glazing",
                "mobile": "9876543210",
                "amount": "1200",
                "due_date": "2026-12-31",
                "assigned_to": str(self.emp_owner.id),
                "mark_received_now": "1",
                "payment_mode": "NEFT",
                "invoice_id": str(inv_sd.id),
                "allocate_amount": "500",
                "documents": (io.BytesIO(b"%PDF-1.4 proof"), "proof.pdf"),
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(r_p.status_code, 302)
        pay = Payment.query.filter_by(organization_id=self.crm_org1.id).order_by(Payment.id.desc()).first()
        pdoc = PaymentDocument.query.filter_by(payment_id=pay.id).first()
        palloc = AccInvoicePaymentAllocation.query.filter_by(payment_id=pay.id, invoice_id=inv_sd.id).first()
        self.assertEqual(client.post(f"/payments/document/{pdoc.id}/delete").status_code, 302)
        db.session.refresh(pdoc)
        self.assertTrue(pdoc.is_deleted)
        self.assertEqual(client.get(f"/payments/document/{pdoc.id}").status_code, 404)

        self.assertEqual(client.post(f"/payments/allocation/{palloc.id}/delete").status_code, 302)
        db.session.refresh(palloc)
        self.assertTrue(palloc.is_deleted)

        self.assertEqual(client.post(f"/invoices/{inv_sd.id}/delete").status_code, 302)
        db.session.refresh(inv_sd)
        self.assertTrue(inv_sd.is_deleted)
        self.assertIsNotNone(inv_sd.deleted_at)
        self.assertEqual(client.get(f"/invoices/{inv_sd.id}").status_code, 404)

        self.assertEqual(client.post(f"/payments/{pay.id}/delete").status_code, 302)
        db.session.refresh(pay)
        self.assertTrue(pay.is_deleted)
        self.assertIsNotNone(pay.deleted_at)

        # 8. Trash lists all soft-deleted records and Restore recovers them cleanly (RBAC enforced)
        viewer_client = self._acc_client(self.acc_u_viewer, self.acc_org1)
        self.assertEqual(viewer_client.get("/trash").status_code, 403)

        client = self._acc_client(self.acc_u_owner, self.acc_org1)
        trash_html = client.get("/trash").get_data(as_text=True)
        for item_txt in (
            "SoftDel Bank",
            "softdel@okaxis",
            "SoftDel Client Co",
            "Old Term A",
            pay.payment_number,
            inv_sd.invoice_number,
            "spec.pdf",
            "proof.pdf",
            "Site Zone",
        ):
            self.assertIn(item_txt, trash_html)

        self.assertEqual(client.post(f"/trash/restore/bank_account/{bank_id}").status_code, 302)
        db.session.refresh(b_row)
        self.assertFalse(b_row.is_deleted)
        self.assertTrue(b_row.is_active)

        self.assertEqual(client.post(f"/trash/restore/invoice/{inv_sd.id}").status_code, 302)
        db.session.refresh(inv_sd)
        self.assertFalse(inv_sd.is_deleted)

        self.assertEqual(client.post(f"/trash/restore/payment/{pay.id}").status_code, 302)
        db.session.refresh(pay)
        self.assertFalse(pay.is_deleted)

        self.assertEqual(client.post(f"/trash/restore/payment_allocation/{palloc.id}").status_code, 302)
        db.session.refresh(palloc)
        self.assertFalse(palloc.is_deleted)

        self.assertEqual(client.post(f"/trash/restore/quotation_attachment/{att.id}").status_code, 302)
        db.session.refresh(att_row)
        self.assertFalse(att_row.is_deleted)

        self.assertEqual(client.post(f"/trash/restore/custom_field/{cf_sd.id}").status_code, 302)
        db.session.refresh(cf_sd)
        self.assertFalse(cf_sd.is_deleted)

    def test_15_additional_notes_rich_text_editor_and_sanitization(self):
        """Convertible Additional Notes card renders Refrens rich toolbar, counter, and sanitizes saved HTML."""
        client = self._acc_client(self.acc_u_owner, self.acc_org1)

        form_html = client.get("/quotations/new").get_data(as_text=True)
        self.assertIn('data-qt-section-btn="qt-sec-notes" data-qt-convert="true"', form_html)
        self.assertIn("Additional Notes", form_html)
        self.assertIn('id="qt-notes-editor"', form_html)
        self.assertIn('data-qt-note-cmd="bold"', form_html)
        self.assertIn('data-qt-note-cmd="italic"', form_html)
        self.assertIn('data-qt-note-cmd="strikeThrough"', form_html)
        self.assertIn('data-qt-note-cmd="insertHorizontalRule"', form_html)
        self.assertIn('data-qt-note-cmd="blockquote"', form_html)
        self.assertIn('data-qt-note-cmd="insertUnorderedList"', form_html)
        self.assertIn('data-qt-note-cmd="insertOrderedList"', form_html)
        self.assertIn("0 / 10000", form_html)
        self.assertIn('id="qt-contact-prefix"', form_html)
        self.assertIn('data-qt-section-btn="qt-sec-contact" data-qt-convert="true"', form_html)
        self.assertIn('data-qt-close-section="qt-sec-contact"', form_html)
        self.assertIn("email at", form_html)
        self.assertIn("call on", form_html)
        self.assertIn('id="qt-contact-dial"', form_html)
        self.assertIn('class="qt-adv-title">Advanced options</strong>', form_html)
        self.assertIn("Display Batch Details in columns", form_html)

        import json as _json
        raw_rich = (
            '<ul><li><b>Tempered</b> glass <i>delivery</i> <s>cancelled</s></li></ul>'
            '<blockquote onclick="evil()">Fragile handling</blockquote>'
            '<script>alert("xss")</script>'
            '<a href="javascript:alert(1)">bad</a> '
            '<a href="https://glassentials.in/specs">Specs</a>'
        )
        r_save = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Quotation",
                "quotation_number": "GL/27/0015",
                "issue_date": "2027-01-01",
                "customer_id": str(self.cust1.id),
                "notes": raw_rich,
                "additional_info": _json.dumps(
                    {
                        "contact": {
                            "show": True,
                            "prefix": "Questions? Reach us via",
                            "dial_code": "+91",
                            "email": "ratandeep.glassentials@gmail.com",
                            "phone": "+91 83027-00624",
                        },
                        "advanced": {
                            "hsn_view": "default",
                            "unit_display": "separate",
                            "tax_summary_mode": "none",
                            "show_hsn_summary": True,
                        },
                    }
                ),
                "item_name[]": ["Toughened Glass"],
                "hsn_sac[]": ["7007"],
                "quantity[]": ["1"],
                "rate[]": ["1000"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=True,
        )
        self.assertEqual(r_save.status_code, 200)
        q_row = Quotation.query.filter_by(quotation_number="GL/27/0015").first()
        self.assertIsNotNone(q_row)
        self.assertIn("<ul><li><b>Tempered</b> glass <i>delivery</i> <s>cancelled</s></li></ul>", q_row.notes)
        self.assertIn('<a href="https://glassentials.in/specs" target="_blank" rel="noopener noreferrer">Specs</a>', q_row.notes)
        self.assertNotIn("<script>", q_row.notes)
        self.assertNotIn("onclick", q_row.notes)
        self.assertNotIn("javascript:", q_row.notes)

        view_html = r_save.get_data(as_text=True)
        self.assertIn("qt-notes-view-rich", view_html)
        self.assertIn("<b>Tempered</b>", view_html)
        self.assertNotIn("javascript:alert", view_html)
        self.assertIn("Questions? Reach us via", view_html)
        self.assertIn("ratandeep.glassentials@gmail.com", view_html)
        self.assertIn("+91 83027-00624", view_html)
        self.assertIn("HSN / SAC Summary", view_html)
        self.assertNotIn("qt-slab-list", view_html)

        edit_html = client.get(f"/quotations/{q_row.id}/edit").get_data(as_text=True)
        self.assertIn("qt-collapsible-panel qt-notes-panel is-open", edit_html)
        self.assertIn("<b>Tempered</b>", edit_html)
        self.assertIn("83027-00624", edit_html)

    def test_16_executive_quotation_pdf_upi_qr_and_view_cards(self):
        """Executive ReportLab PDF & created view render UPI QR, group subtotals, signature, terms, and contact bar."""
        import base64 as _b64
        import io as _io
        import json as _json
        from PIL import Image as _PILImage

        from services.finance.quotations_service import (
            build_upi_payment_uri,
            build_upi_qr_data_uri,
            build_upi_qr_png_bytes,
        )

        # 1. Verify NPCI UPI deep-link URI & QR PNG generation
        uri_any = build_upi_payment_uri(
            "8238939979@okbizaxis",
            payee_name="Ribgyov Glasso",
            amount=765750.0,
            let_pay_any_amount=True,
        )
        self.assertIn("upi://pay?", uri_any)
        self.assertIn("pa=8238939979%40okbizaxis", uri_any)
        self.assertNotIn("am=", uri_any)

        uri_fixed = build_upi_payment_uri(
            "8238939979@okbizaxis",
            payee_name="Ribgyov Glasso",
            amount=765750.0,
            let_pay_any_amount=False,
        )
        self.assertIn("am=765750.00", uri_fixed)

        qr_png = build_upi_qr_png_bytes("8238939979@okbizaxis", payee_name="Ribgyov Glasso")
        self.assertTrue(qr_png.startswith(b"\x89PNG"))
        qr_data_uri = build_upi_qr_data_uri("8238939979@okbizaxis", payee_name="Ribgyov Glasso")
        self.assertTrue(qr_data_uri.startswith("data:image/png;base64,"))

        # Tiny valid PNG signature pad data URI
        sig_buf = _io.BytesIO()
        _PILImage.new("RGBA", (96, 36), (15, 23, 42, 255)).save(sig_buf, format="PNG")
        sig_pad_uri = "data:image/png;base64," + _b64.b64encode(sig_buf.getvalue()).decode("ascii")

        # 2. Create quotation with groups, Bank + UPI QR, drawn signature, rich notes, terms, HSN summary & contact
        client = self._acc_client(self.acc_u_owner, self.acc_org1)
        adv_info = {
            "currency": "INR",
            "tax_type": "GST (India)",
            "place_of_supply": "Gujarat",
            "bank": {
                "show": True,
                "beneficiary": "Ribgyov Glasso",
                "account_no": "3615194269",
                "ifsc": "CBIN0280553",
                "branch": "Thaltej",
                "bank_name": "Central Bank of India",
                "account_type": "Current",
            },
            "upi": {
                "show": True,
                "upi_id": "8238939979@okbizaxis",
                "label": "Ribgyov Glasso Business",
                "let_pay_any_amount": True,
            },
            "contact": {
                "show": True,
                "prefix": "For any enquiry, reach out via",
                "dial_code": "+91",
                "email": "quote@glassentials.com",
                "phone": "8238939979",
            },
            "advanced": {
                "hsn_view": "default",
                "unit_display": "separate",
                "tax_summary_mode": "show",
                "show_hsn_summary": True,
                "hide_group_subtotal": False,
            },
        }
        r_save = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Proforma Invoice",
                "doc_type": "Proforma Invoice",
                "quotation_number": "RGAH262712399",
                "issue_date": "2026-12-21",
                "due_date": "2026-12-28",
                "customer_id": str(self.cust1.id),
                "notes": "<p>All <b>aluminium profiles</b> supplied as per approved drawing.</p>",
                "signature_label": "Authorised Signatory",
                "signature_pad_data": sig_pad_uri,
                "acc_terms_active": "1",
                "acc_term_group[]": ["General Terms"],
                "acc_term_text[]": ["Prices valid for 15 days from issue date."],
                "additional_info": _json.dumps(adv_info),
                "item_name[]": [
                    "16 x 45 mm Aluminium Slim Partition",
                    "Top Pivot Hinge Hardware",
                ],
                "group_name[]": ["Partition Works", "Hardware"],
                "hsn_sac[]": ["7610", "8302"],
                "width[]": ["730", "0"],
                "height[]": ["3050", "0"],
                "quantity[]": ["2", "2"],
                "unit[]": ["SQF", "Nos"],
                "rate[]": ["750", "1200"],
                "gst_rate[]": ["18", "18"],
            },
            follow_redirects=False,
        )
        self.assertEqual(r_save.status_code, 302, r_save.get_data(as_text=True)[:1000])
        q_exec = Quotation.query.filter_by(quotation_number="RGAH262712399").first()
        self.assertIsNotNone(q_exec)

        # 3. Verify Created Quotation view shows 3-column settlement grid, QR image, group subtotals, & contact strip
        view_html = client.get(f"/quotations/{q_exec.id}").get_data(as_text=True)
        for marker in (
            "qt-view-settle-grid",
            "Scan to Pay via UPI",
            "data:image/png;base64,",
            "8238939979@okbizaxis",
            "3615194269",
            "CBIN0280553",
            "Subtotal &mdash; Partition Works",
            "qt-view-items-total",
            "qt-view-contact-strip",
            "quote@glassentials.com",
            "Prices valid for 15 days from issue date.",
            "Authorised Signatory",
        ):
            self.assertIn(marker, view_html)

        # 4. Verify executive ReportLab PDF builds cleanly without throwing and returns valid multi-object %PDF
        pdf_resp = client.get(f"/quotations/{q_exec.id}/pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp.mimetype, "application/pdf")
        self.assertTrue(pdf_resp.data.startswith(b"%PDF"))
        self.assertGreater(len(pdf_resp.data), 4000)

        # 5. Verify Quotations List KPI cards display aligned INR totals, accurate Sent/Draft separation, & count pills
        list_html = client.get("/quotations/").get_data(as_text=True)
        for kpi_mark in (
            "qt-kpi-grid-5",
            "qt-kpi-count-pill",
            "qt-kpi-icon",
            "1 in preparation",
            "0 awaiting approval",
            "qt-list-summary-pill",
            "1 shown",
        ):
            self.assertIn(kpi_mark, list_html)
        # Ensure Sent / Awaiting card does not show Draft amount when sent == 0
        sent_idx = list_html.find('data-qt-status-card="Sent"')
        self.assertNotEqual(sent_idx, -1)
        self.assertIn("₹0.00", list_html[sent_idx : sent_idx + 450])

    def test_17_upi_scanner_qr_image_upload_and_pdf(self):
        """Uploading a custom payment scanner QR image in Create/Edit Quotation displays in View, Edit, and PDF."""
        import io as _io
        import json as _json
        from PIL import Image as _PILImage
        from services.finance.quotations_service import parse_quotation_tax_config

        client = self._acc_client(self.acc_u_owner, self.acc_org1)
        new_html = client.get("/quotations/new").get_data(as_text=True)
        for marker in (
            'id="qt-btn-upload-scanner-empty"',
            'id="qt-upi-qr-inp"',
            'name="upi_qr_image"',
            "Scanner to Pay (QR Image)",
            'class="fin-input qt-amt-disp" type="text" inputmode="decimal"',
            'class="fin-input qt-tot-disp" type="text" inputmode="decimal"',
        ):
            self.assertIn(marker, new_html)
        self.assertNotIn('qt-amt-disp" type="text" readonly', new_html)
        self.assertNotIn('qt-tot-disp" type="text" readonly', new_html)

        scanner_buf = _io.BytesIO()
        _PILImage.new("RGB", (120, 120), (15, 23, 42)).save(scanner_buf, format="PNG")
        scanner_buf.seek(0)

        post_resp = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Scanner QR Quote",
                "quotation_number": "GL/27/0099",
                "issue_date": "2027-01-02",
                "customer_id": str(self.cust1.id),
                "additional_info": _json.dumps(
                    {"currency": "INR", "upi": {"show": True, "upi_id": ""}}
                ),
                "upi_qr_image": (scanner_buf, "gpay_scanner.png"),
                "item_name[]": ["Toughened Glass Panel"],
                "quantity[]": ["2"],
                "rate[]": ["1500"],
                "gst_rate[]": ["18"],
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(post_resp.status_code, 302, post_resp.get_data(as_text=True)[:1000])
        q_row = Quotation.query.filter_by(quotation_number="GL/27/0099").first()
        self.assertIsNotNone(q_row)

        cfg = parse_quotation_tax_config(q_row)
        qr_fname = cfg["upi"].get("qr_image_path", "")
        self.assertTrue(qr_fname.startswith("qupi_"))
        self.assertTrue(cfg["upi"].get("show"))

        view_html = client.get(f"/quotations/{q_row.id}").get_data(as_text=True)
        self.assertIn(f"/finance-media/logos/{qr_fname}", view_html)
        self.assertIn("Scan to Pay via UPI", view_html)

        edit_html = client.get(f"/quotations/{q_row.id}/edit").get_data(as_text=True)
        self.assertIn(f"/finance-media/logos/{qr_fname}", edit_html)
        self.assertIn("Custom scanner uploaded", edit_html)

        pdf_resp = client.get(f"/quotations/{q_row.id}/pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertTrue(pdf_resp.data.startswith(b"%PDF"))

    def test_18_persisted_logo_banner_and_scanner_defaults_across_quotations(self):
        """Uploading logo/banner/scanner once automatically pre-fills them on subsequent new quotations."""
        import io as _io
        from PIL import Image as _PILImage
        from services.finance.quotations_service import parse_quotation_tax_config

        client = self._acc_client(self.acc_u_owner, self.acc_org1)
        b1, l1, q1 = _io.BytesIO(), _io.BytesIO(), _io.BytesIO()
        _PILImage.new("RGB", (100, 20), (20, 20, 20)).save(b1, format="PNG")
        _PILImage.new("RGB", (40, 40), (197, 155, 79)).save(l1, format="PNG")
        _PILImage.new("RGB", (60, 60), (15, 23, 42)).save(q1, format="PNG")
        b1.seek(0)
        l1.seek(0)
        q1.seek(0)

        r1 = client.post(
            "/quotations/new",
            data={
                "quotation_title": "First Quote With Branding",
                "quotation_number": "GL/27/0201",
                "issue_date": "2027-01-02",
                "customer_id": str(self.cust1.id),
                "header_banner": (b1, "banner1.png"),
                "header_logo": (l1, "logo1.png"),
                "upi_qr_image": (q1, "qr1.png"),
                "item_name[]": ["Glass Item"],
                "quantity[]": ["1"],
                "rate[]": ["1000"],
                "gst_rate[]": ["18"],
            },
            content_type="multipart/form-data",
            follow_redirects=False,
        )
        self.assertEqual(r1.status_code, 302)
        first_q = Quotation.query.filter_by(quotation_number="GL/27/0201").first()
        cfg1 = parse_quotation_tax_config(first_q)
        saved_logo = cfg1["logo_path"]
        saved_banner = cfg1["banner_path"]
        saved_qr = cfg1["upi"]["qr_image_path"]
        self.assertTrue(saved_logo.startswith("qlogo_"))
        self.assertTrue(saved_banner.startswith("qbanner_"))
        self.assertTrue(saved_qr.startswith("qupi_"))

        # Opening Create New Quotation automatically pre-populates banner, logo, and scanner QR
        next_new_html = client.get("/quotations/new").get_data(as_text=True)
        self.assertIn(f"/finance-media/logos/{saved_logo}", next_new_html)
        self.assertIn(f"/finance-media/logos/{saved_banner}", next_new_html)
        self.assertIn(f"/finance-media/logos/{saved_qr}", next_new_html)

        # Submitting the second quotation with that default additional_info keeps the branding without re-uploading
        import json as _json
        r2 = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Second Quote Auto Branded",
                "quotation_number": "GL/27/0202",
                "issue_date": "2027-01-02",
                "customer_id": str(self.cust1.id),
                "additional_info": _json.dumps(cfg1),
                "item_name[]": ["Another Glass Item"],
                "quantity[]": ["1"],
                "rate[]": ["2000"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=False,
        )
        self.assertEqual(r2.status_code, 302)
        second_q = Quotation.query.filter_by(quotation_number="GL/27/0202").first()
        view2_html = client.get(f"/quotations/{second_q.id}").get_data(as_text=True)
        self.assertIn(f"/finance-media/logos/{saved_logo}", view2_html)
        self.assertIn(f"/finance-media/logos/{saved_qr}", view2_html)

    def test_19_finance_settings_banner_and_logo_persist_across_quotations(self):
        """Saving Banner and Logo once in Finance & Tax Settings pre-fills all new quotations permanently."""
        import io as _io
        from PIL import Image as _PILImage

        client = self._acc_client(self.acc_u_owner, self.acc_org1)
        fs_html = client.get("/finance-settings").get_data(as_text=True)
        self.assertIn("Quotation Header Banner (Default)", fs_html)
        self.assertIn('name="company_banner"', fs_html)
        self.assertIn("Company / Business Logo (Default)", fs_html)
        self.assertIn('name="company_logo"', fs_html)

        b_buf, l_buf = _io.BytesIO(), _io.BytesIO()
        _PILImage.new("RGB", (200, 40), (30, 30, 30)).save(b_buf, format="PNG")
        _PILImage.new("RGB", (60, 60), (197, 155, 79)).save(l_buf, format="PNG")
        b_buf.seek(0)
        l_buf.seek(0)

        r_save = client.post(
            "/finance-settings",
            data={
                "section": "company",
                "company_name": "Ribgyov Glasso",
                "company_banner": (b_buf, "default_banner.png"),
                "company_logo": (l_buf, "default_logo.png"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(r_save.status_code, 200)
        from services.finance import get_or_create_finance_settings

        acc_org_fresh = db.session.get(AccOrganization, self.acc_org1.id)
        st = get_or_create_finance_settings(self.crm_org1.id)
        self.assertTrue((st.company_logo or "").startswith("banner_"))
        self.assertTrue((acc_org_fresh.logo_filename or "").startswith("logo_"))

        fs_after = r_save.get_data(as_text=True)
        self.assertIn(f"/finance-media/logos/{st.company_logo}", fs_after)
        self.assertIn(f"/finance-media/logos/{acc_org_fresh.logo_filename}", fs_after)
        self.assertIn('name="remove_banner"', fs_after)
        self.assertIn('name="remove_logo"', fs_after)

        # Create New Quotation automatically receives both Finance Settings defaults
        q_new_html = client.get("/quotations/new").get_data(as_text=True)
        self.assertIn(f"/finance-media/logos/{st.company_logo}", q_new_html)
        self.assertIn(f"/finance-media/logos/{acc_org_fresh.logo_filename}", q_new_html)

        # Removing both in Finance Settings clears defaults cleanly
        r_clear = client.post(
            "/finance-settings",
            data={"section": "company", "company_name": "Ribgyov Glasso", "remove_banner": "1", "remove_logo": "1"},
            follow_redirects=True,
        )
        self.assertEqual(r_clear.status_code, 200)
        db.session.expire_all()
        acc_org_cleared = db.session.get(AccOrganization, self.acc_org1.id)
        st_cleared = get_or_create_finance_settings(self.crm_org1.id)
        self.assertIsNone(st_cleared.company_logo)
        self.assertIsNone(acc_org_cleared.logo_filename)

    def test_20_multiple_additional_charges_with_and_without_tax(self):
        """Users can add multiple Additional Charges mixing With Tax, Without Tax, flat, and % values."""
        from services.finance.quotations_service import parse_quotation_tax_config

        client = self._acc_client(self.acc_u_owner, self.acc_org1)
        new_html = client.get("/quotations/new").get_data(as_text=True)
        for marker in ('id="qt-chg-list"', 'id="qt-chg-row-template"', 'id="qt-btn-add-chg"'):
            self.assertIn(marker, new_html)

        # Item: 1000 @ 18% GST; Charges: Freight 500 (Without Tax), Packing 10% = 100 (With Tax), Install 200 (With Tax)
        # Expected: taxableBase=1000, chargesTaxable=300, chargesNonTax=500 -> GST 18% on 1300 = 234 -> Grand = 1000+300+500+234 = 2034
        r_save = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Multi Charge Quote",
                "quotation_number": "GL/27/0301",
                "issue_date": "2027-01-02",
                "customer_id": str(self.cust1.id),
                "extra_charge_label[]": ["Freight Charges", "Packing & Handling", "Installation Fee"],
                "extra_charge_value[]": ["500", "10", "200"],
                "extra_charge_type[]": ["flat", "percent", "flat"],
                "extra_charge_taxable[]": ["0", "1", "1"],
                "item_name[]": ["Tempered Glass Sheet"],
                "quantity[]": ["1"],
                "rate[]": ["1000"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=False,
        )
        self.assertEqual(r_save.status_code, 302, r_save.get_data(as_text=True)[:1000])
        q_mc = Quotation.query.filter_by(quotation_number="GL/27/0301").first()
        self.assertIsNotNone(q_mc)
        self.assertAlmostEqual(float(q_mc.subtotal), 1000.0, places=2)
        self.assertAlmostEqual(float(q_mc.additional_charges), 800.0, places=2)
        self.assertAlmostEqual(float(q_mc.gst_amount), 234.0, places=2)
        self.assertAlmostEqual(float(q_mc.total_amount), 2034.0, places=2)

        cfg = parse_quotation_tax_config(q_mc)
        self.assertEqual(len(cfg["additional_charges_items"]), 3)
        self.assertEqual(cfg["additional_charges_items"][1]["label"], "Packing & Handling")
        self.assertAlmostEqual(cfg["additional_charges_items"][1]["amount"], 100.0, places=2)
        self.assertTrue(cfg["additional_charges_items"][1]["taxable"])

        # Edit, View, & PDF all render all three separate charges cleanly
        edit_html = client.get(f"/quotations/{q_mc.id}/edit").get_data(as_text=True)
        view_html = client.get(f"/quotations/{q_mc.id}").get_data(as_text=True)
        for lbl in ("Freight Charges", "Packing &amp; Handling", "Installation Fee"):
            self.assertIn(lbl, edit_html)
            self.assertIn(lbl, view_html)
        self.assertIn("₹500.00", view_html)
        self.assertIn("₹100.00", view_html)
        self.assertIn("₹200.00", view_html)

        pdf_resp = client.get(f"/quotations/{q_mc.id}/pdf")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertTrue(pdf_resp.data.startswith(b"%PDF"))

    def test_21_taxable_additional_charge_service_modal_gst_and_trash(self):
        """Taxable Additional Charge services persist in acc_additional_charge, calculate GST accurately, and support Trash/Restore."""
        from model import AccAdditionalCharge
        from services.finance.quotations_service import parse_quotation_tax_config

        client = self._acc_client(self.acc_u_owner, self.acc_org1)

        # 1. Create a reusable Additional Charge Service ("Unloading", ₹2000, SAC 9965, 18% GST)
        r_svc = client.post(
            "/quotations/api/additional-charges/save",
            json={
                "name": "Unloading",
                "default_amount": 2000,
                "unit_type": "flat",
                "sac_hsn_code": "9965",
                "gst_rate": 18,
            },
        )
        self.assertEqual(r_svc.status_code, 201, r_svc.get_data(as_text=True))
        d_svc = r_svc.get_json()
        self.assertTrue(d_svc["success"])
        svc_id = d_svc["service"]["id"]
        self.assertEqual(d_svc["service"]["name"], "Unloading")
        self.assertAlmostEqual(d_svc["service"]["gst_rate"], 18.0, places=2)

        # Validation rejects empty Item Name
        r_bad = client.post(
            "/quotations/api/additional-charges/save",
            json={"name": "   ", "default_amount": 100, "gst_rate": 18},
        )
        self.assertEqual(r_bad.status_code, 400)

        # Update existing service
        r_upd = client.post(
            "/quotations/api/additional-charges/save",
            json={
                "id": svc_id,
                "name": "Unloading",
                "default_amount": 2000,
                "unit_type": "flat",
                "sac_hsn_code": "9965",
                "gst_rate": 18,
            },
        )
        self.assertEqual(r_upd.status_code, 200)

        # 2. Quotation Create renders taxable service container + modal + saved service
        new_html = client.get("/quotations/new").get_data(as_text=True)
        for marker in (
            'id="qt-chg-taxable-list"',
            'id="qt-chg-taxable-row-template"',
            'id="qt-add-chg-modal-backdrop"',
            "Unloading",
        ):
            self.assertIn(marker, new_html)

        # 3. Item ₹1.00 @ 0% GST + Taxable Service "Unloading" ₹2000 @ 18% GST -> GST ₹360 (CGST 180 + SGST 180), Grand ₹2361
        r_quote = client.post(
            "/quotations/new",
            data={
                "quotation_title": "Service Tax Quote",
                "quotation_number": "GL/27/0302",
                "issue_date": "2027-01-02",
                "customer_id": str(self.cust1.id),
                "extra_charge_label[]": ["Unloading"],
                "extra_charge_value[]": ["2000"],
                "extra_charge_type[]": ["flat"],
                "extra_charge_taxable[]": ["1"],
                "extra_charge_service_id[]": [str(svc_id)],
                "extra_charge_sac[]": ["9965"],
                "extra_charge_gst_rate[]": ["18"],
                "item_name[]": ["Sample Spacer"],
                "quantity[]": ["1"],
                "rate[]": ["1"],
                "gst_rate[]": ["0"],
            },
            follow_redirects=False,
        )
        self.assertEqual(r_quote.status_code, 302, r_quote.get_data(as_text=True)[:1000])
        q_srv = Quotation.query.filter_by(quotation_number="GL/27/0302").first()
        self.assertIsNotNone(q_srv)
        self.assertAlmostEqual(float(q_srv.subtotal), 1.0, places=2)
        self.assertAlmostEqual(float(q_srv.additional_charges), 2000.0, places=2)
        self.assertAlmostEqual(float(q_srv.cgst), 180.0, places=2)
        self.assertAlmostEqual(float(q_srv.sgst), 180.0, places=2)
        self.assertAlmostEqual(float(q_srv.gst_amount), 360.0, places=2)
        self.assertAlmostEqual(float(q_srv.total_amount), 2361.0, places=2)

        cfg = parse_quotation_tax_config(q_srv)
        self.assertEqual(len(cfg["additional_charges_items"]), 1)
        self.assertEqual(cfg["additional_charges_items"][0]["service_id"], svc_id)
        self.assertEqual(cfg["additional_charges_items"][0]["sac_code"], "9965")
        self.assertAlmostEqual(cfg["additional_charges_items"][0]["gst_rate"], 18.0, places=2)
        self.assertAlmostEqual(cfg["additional_charges_items"][0]["gst_amount"], 360.0, places=2)

        view_html = client.get(f"/quotations/{q_srv.id}").get_data(as_text=True)
        for token in ("Unloading", "GST 18%", "SAC 9965", "2,000.00", "180.00", "2,361.00"):
            self.assertIn(token, view_html)

        edit_html = client.get(f"/quotations/{q_srv.id}/edit").get_data(as_text=True)
        for token in ("Unloading", "GST 18%", "SAC 9965", "360.00", "2,001.00"):
            self.assertIn(token, edit_html)

        pdf_resp = client.get(f"/quotations/{q_srv.id}/pdf?download=1")
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertTrue(pdf_resp.data.startswith(b"%PDF"))
        self.assertIn(
            "Apex Glazing Pvt Ltd - GL-27-0302.pdf",
            pdf_resp.headers.get("Content-Disposition", ""),
        )

        # Verify Quotations list displays "Client Name" column header and resolves AccClient names
        r_ac_cli = client.post(
            "/quotations/api/clients/create",
            json={
                "company_name": "Crystal Facades Studio",
                "contact_name": "Neha Shah",
                "phone": "9898011223",
                "gstin": "24AABCC1122D1Z9",
            },
        )
        self.assertEqual(r_ac_cli.status_code, 201, r_ac_cli.get_data(as_text=True))
        ac_id = r_ac_cli.get_json()["client"]["id"]
        r_ac_q = client.post(
            "/quotations/new",
            data={
                "quotation_title": "AccClient List Quote",
                "quotation_number": "GL/27/0303",
                "issue_date": "2027-01-02",
                "acc_client_id": str(ac_id),
                "item_name[]": ["Toughened Glass"],
                "quantity[]": ["1"],
                "rate[]": ["100"],
                "gst_rate[]": ["18"],
            },
            follow_redirects=False,
        )
        self.assertEqual(r_ac_q.status_code, 302)
        list_html = client.get("/quotations/").get_data(as_text=True)
        self.assertIn("<th>Client Name</th>", list_html)
        self.assertNotIn("<th>Client / Lead</th>", list_html)
        self.assertIn("Crystal Facades Studio", list_html)

        search_html = client.get("/quotations/?q=Crystal").get_data(as_text=True)
        self.assertIn("GL/27/0303", search_html)
        self.assertIn("Crystal Facades Studio", search_html)

        q_ac = Quotation.query.filter_by(quotation_number="GL/27/0303").first()
        ac_pdf_resp = client.get(f"/quotations/{q_ac.id}/pdf?download=1")
        self.assertEqual(ac_pdf_resp.status_code, 200)
        self.assertIn(
            "Crystal Facades Studio - GL-27-0303.pdf",
            ac_pdf_resp.headers.get("Content-Disposition", ""),
        )

        # 4. Soft-delete + Trash Restore lifecycle & cross-tenant isolation
        r_del = client.post(f"/quotations/api/additional-charges/{svc_id}/delete")
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(r_del.get_json()["services"], [])
        svc_row = db.session.get(AccAdditionalCharge, svc_id)
        self.assertTrue(svc_row.is_deleted)

        trash_html = client.get("/trash").get_data(as_text=True)
        self.assertIn("Unloading", trash_html)
        self.assertIn(f"/trash/restore/additional_charge/{svc_id}", trash_html)

        r_res = client.post(f"/trash/restore/additional_charge/{svc_id}", follow_redirects=False)
        self.assertEqual(r_res.status_code, 302)
        db.session.expire_all()
        svc_restored = db.session.get(AccAdditionalCharge, svc_id)
        self.assertFalse(svc_restored.is_deleted)

        foreign_client = self._acc_client(self.acc_u_foreign, self.acc_org2)
        self.assertEqual(
            foreign_client.post(f"/quotations/api/additional-charges/{svc_id}/delete").status_code,
            404,
        )
        self.assertEqual(
            foreign_client.post(
                "/quotations/api/additional-charges/save",
                json={"id": svc_id, "name": "Hijack", "default_amount": 1, "gst_rate": 18},
            ).status_code,
            404,
        )


if __name__ == "__main__":
    unittest.main()
