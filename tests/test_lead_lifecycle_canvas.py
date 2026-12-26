import os
import sys
import unittest
from datetime import datetime, timedelta
from decimal import Decimal

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from flask import g
from werkzeug.security import generate_password_hash
import app as app_module
from model import (
    db,
    Organization,
    User,
    UserRole,
    Employee,
    Lead,
    LeadStatus,
    LeadSource,
    LeadFollowUp,
    FollowUpMethod,
    FollowUpOutcome,
    Quotation,
    QuotationStatus,
    Customer,
    OrderMaster,
    MasterOrderStatus,
    LeadWorkflow,
    MeasurementPortalToken,
)
from services.measurement_portal_service import MeasurementPortalService


class LeadLifecycleCanvasTestCase(unittest.TestCase):
    """Integration tests for the Lead Lifecycle & Pipeline Canvas."""

    @classmethod
    def setUpClass(cls):
        cls.flask_app = app_module.app
        cls.flask_app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            WTF_CSRF_ENABLED=False,
            SESSION_COOKIE_SECURE=False,
        )
        cls.ctx = cls.flask_app.app_context()
        cls.ctx.push()
        db.create_all()

        org1 = Organization(name="GlassEntials Canvas Org1", unique_code="LC001")
        org2 = Organization(name="Foreign Canvas Org2", unique_code="LC002")
        db.session.add_all([org1, org2])
        db.session.flush()
        cls.org1_id = org1.id

        u1 = User(
            username="lc_admin1",
            email="lc_admin1@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org1.id,
        )
        u2 = User(
            username="lc_admin2",
            email="lc_admin2@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org2.id,
        )
        db.session.add_all([u1, u2])
        db.session.flush()
        cls.u1_id = u1.id

        emp1 = Employee(user_id=u1.id, name="Pravin Sharma", organization_id=org1.id)
        emp2 = Employee(user_id=u2.id, name="Foreign Rep", organization_id=org2.id)
        db.session.add_all([emp1, emp2])
        db.session.flush()

        # Lead 1: New intake
        l_new = Lead(
            name="Oberoi Sky City Tower B",
            email="oberoi@lc.test",
            phone_number="9876543210",
            company="Borivali East Penthouse",
            city="Mumbai",
            source=LeadSource.WEBSITE,
            status=LeadStatus.NEW,
            organization_id=org1.id,
            assigned_to=emp1.id,
            created_by=emp1.id,
        )
        # Lead 2: Quotation sent + Overdue follow-up
        l_quote = Lead(
            name="Prestige Tech Park Cafe",
            email="prestige@lc.test",
            phone_number="9876543211",
            company="Whitefield Tech Hub",
            city="Bengaluru",
            source=LeadSource.REFERRAL,
            status=LeadStatus.PROSPECT,
            organization_id=org1.id,
            assigned_to=emp1.id,
            created_by=emp1.id,
        )
        # Lead 3: Converted Order
        l_ord = Lead(
            name="DLF CyberCity Boardroom",
            email="dlf@lc.test",
            phone_number="9876543212",
            company="CyberCity Tower 4",
            city="Gurugram",
            source=LeadSource.GOOGLE,
            status=LeadStatus.ACTIVE,
            organization_id=org1.id,
            assigned_to=emp1.id,
            created_by=emp1.id,
        )
        # Foreign org lead
        l_foreign = Lead(
            name="Foreign Secret Lead",
            email="foreign@lc.test",
            phone_number="9876543299",
            city="Delhi",
            organization_id=org2.id,
            assigned_to=emp2.id,
            created_by=emp2.id,
        )
        db.session.add_all([l_new, l_quote, l_ord, l_foreign])
        db.session.flush()
        cls.l_new_id = l_new.id
        cls.l_quote_id = l_quote.id

        # Quotation on l_quote
        q2 = Quotation(
            quotation_number="QTN-LC-2026-001",
            lead_id=l_quote.id,
            organization_id=org1.id,
            application="Fluted / Reeded Glass Partition",
            total_amount=218000.0,
            status=QuotationStatus.SENT,
            created_by=emp1.id,
        )
        db.session.add(q2)

        # Overdue follow-up on l_quote
        fu_overdue = LeadFollowUp(
            lead_id=l_quote.id,
            method=FollowUpMethod.CALL,
            notes="Call for quotation review",
            follow_up_date=datetime.utcnow() - timedelta(days=2),
            is_done=False,
            created_by=emp1.id,
            organization_id=org1.id,
        )
        db.session.add(fu_overdue)
        db.session.flush()
        cls.fu_overdue_id = fu_overdue.id

        # Customer + Order on l_ord
        cust3 = Customer(
            lead_id=l_ord.id,
            name=l_ord.name,
            email=l_ord.email,
            phone_number=l_ord.phone_number,
            city="Gurugram",
            organization_id=org1.id,
            created_by=emp1.id,
        )
        db.session.add(cust3)
        db.session.flush()

        ord3 = OrderMaster(
            master_order_number="GLS-ORD-2026-00042",
            organization_id=org1.id,
            customer_id=cust3.id,
            lead_id=l_ord.id,
            status=MasterOrderStatus.IN_DELIVERY.value,
            net_order_amount=Decimal("525000.00"),
            total_ordered_amount=Decimal("525000.00"),
            total_customer_paid=Decimal("200000.00"),
            created_by_id=emp1.id,
            assigned_to_id=emp1.id,
        )
        db.session.add(ord3)
        db.session.commit()
        cls.ord3_id = ord3.id

    @classmethod
    def tearDownClass(cls):
        db.session.remove()
        db.drop_all()
        cls.ctx.pop()

    def _login(self, user_id):
        g.pop("_login_user", None)
        client = self.flask_app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = str(user_id)
            sess["_fresh"] = True
        return client

    def test_01_lead_canvas_renders_live_stages_kpis_cards_and_isolation(self):
        client = self._login(self.u1_id)
        from utils.timezone import format_ist

        lead_new_obj = db.session.get(Lead, self.l_new_id)
        expected_created_date = format_ist(lead_new_obj.created_at, "%d %b %Y")

        for route_path in ("/leads", "/leads/canvas", "/leads/workplace"):
            resp = client.get(route_path)
            self.assertEqual(resp.status_code, 200)
            html = resp.get_data(as_text=True)

            for token in (
                "Lead Lifecycle &amp; Pipeline Canvas",
                "Active Pipeline",
                "Quotations Linked",
                "Follow-up Escalations",
                "Converted to Orders",
                "Oberoi Sky City Tower B",
                "Prestige Tech Park Cafe",
                "Fluted / Reeded Glass Partition",
                "QTN-LC-2026-001",
                "DLF CyberCity Boardroom",
                "GLS-ORD-2026-00042",
                "Created Date",
                "Created By",
                expected_created_date,
                "By Pravin Sharma",
                "OVERDUE",
                "id=\"logFollowupModal\"",
            ):
                self.assertIn(token, html)

            # Upper nav sub-tab strip removed; 4 KPI cards act as clickable tab switchers
            self.assertNotIn('class="lc-tabs-bar"', html)
            self.assertIn('id="lcActivePipelineBadge"', html)
            self.assertIn('id="timeFilter"', html)
            for opt_val in ("this_year", "this_month", "this_week", "last_3_days", "today", "custom"):
                self.assertIn(f'value="{opt_val}"', html)
            self.assertIn('id="customStartDate"', html)
            self.assertIn('id="customEndDate"', html)
            self.assertIn("data-created-date=", html)
            self.assertIn("data-stage-cnt=", html)
            for tab_key in ("pipeline", "quotations", "followups", "orders"):
                self.assertIn(f'data-lc-tab="{tab_key}"', html)
                self.assertIn(f"switchLeadCanvasTab('{tab_key}', this)", html)

            # Tenant isolation
            self.assertNotIn("Foreign Secret Lead", html)
            self.assertNotIn("Foreign Rep", html)

    def test_02_followup_log_and_done_redirects_cleanly_to_canvas(self):
        client = self._login(self.u1_id)
        fu_dt = (datetime.utcnow() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        add_resp = client.post(
            f"/lead/{self.l_new_id}/follow-up/add",
            data={
                "method": "WhatsApp",
                "notes": "Send glass brochure & schedule visit",
                "follow_up_date": fu_dt,
                "next": "/leads",
            },
            follow_redirects=False,
        )
        self.assertEqual(add_resp.status_code, 302)
        self.assertTrue(add_resp.location.endswith("/leads"))

        done_resp = client.post(
            f"/lead/follow-up/{self.fu_overdue_id}/done",
            data={"next": "/leads?tab=followups"},
            follow_redirects=False,
        )
        self.assertEqual(done_resp.status_code, 302)
        self.assertIn("/leads?tab=followups", done_resp.location)

        # Lead with multiple follow-ups appears once in grouped Follow-ups table with Pending count & expandable details
        fu_html = client.get("/leads?tab=followups").get_data(as_text=True)
        fu_table_part = fu_html.split('id="lcFollowupsTable"', 1)[1].split('id="lc-pane-quotations"', 1)[0]
        self.assertEqual(fu_table_part.count(f'data-fu-lead="{self.l_new_id}"'), 1)
        self.assertIn("1 Pending", fu_table_part)
        self.assertIn(f'id="lcFuDetails_{self.l_new_id}"', fu_table_part)
        self.assertIn("Send glass brochure &amp; schedule visit", fu_table_part)

    def test_03_quick_status_api_updates_lead_status(self):
        client = self._login(self.u1_id)
        res = client.post(
            f"/leads/api/{self.l_new_id}/quick-status",
            json={"status": "Prospect"},
        )
        self.assertEqual(res.status_code, 200)
        data = res.get_json()
        self.assertTrue(data["success"])
        self.assertEqual(data["status"], "Prospect")

    def test_04_lead_action_buttons_present_in_cards_table_and_workflow(self):
        client = self._login(self.u1_id)
        for route_path in ("/leads", "/leads/canvas", "/leads/workplace"):
            resp = client.get(route_path)
            self.assertEqual(resp.status_code, 200)
            html = resp.get_data(as_text=True)

            # Both Cards view and Table view have View, Edit, and Delete actions
            self.assertIn(f'/view-lead/{self.l_new_id}', html)
            self.assertIn(f'/edit-lead/{self.l_new_id}', html)
            self.assertIn(f'data-delete-url="/delete-lead/{self.l_new_id}"', html)
            self.assertIn('id="lcDeleteLeadModal"', html)
            self.assertIn('id="lcDeleteLeadForm"', html)

            cards_section = html.split('id="lcCardsGrid"', 1)[1].split('id="lcTableWrap"', 1)[0]
            table_section = html.split('id="lcTableWrap"', 1)[1].split('id="lc-pane-followups"', 1)[0]
            for section_html in (cards_section, table_section):
                self.assertIn(f'/view-lead/{self.l_new_id}', section_html)
                self.assertIn(f'/edit-lead/{self.l_new_id}', section_html)
                self.assertIn(f'data-delete-url="/delete-lead/{self.l_new_id}"', section_html)
                self.assertIn('>View<', section_html)
                self.assertIn('>Edit<', section_html)
                self.assertIn('>Delete<', section_html)

        wf_resp = client.get(f"/leads/{self.l_new_id}/workflow")
        self.assertEqual(wf_resp.status_code, 200)
        wf_html = wf_resp.get_data(as_text=True)
        self.assertIn(f'/edit-lead/{self.l_new_id}', wf_html)
        self.assertIn(f'/view-lead/{self.l_new_id}', wf_html)
        self.assertIn(f'data-delete-url="/delete-lead/{self.l_new_id}"', wf_html)
        self.assertIn('id="wfDeleteLeadModal"', wf_html)

    def test_05_lead_view_edit_and_delete_actions_work_and_isolate_tenants(self):
        emp1 = Employee.query.filter_by(organization_id=self.org1_id).first()
        u2 = User.query.filter_by(username="lc_admin2").first()
        foreign_lead = Lead.query.filter_by(organization_id=u2.organization_id).first()

        # Create a dedicated scratch lead for edit & delete testing so other tests stay untouched
        scratch_lead = Lead(
            name="Scratch Action Test Lead",
            email="scratch-action@lc.test",
            phone_number="9811122233",
            company="Scratch Glass Project",
            city="Pune",
            source=LeadSource.WEBSITE,
            status=LeadStatus.NEW,
            organization_id=self.org1_id,
            assigned_to=emp1.id,
            created_by=emp1.id,
        )
        db.session.add(scratch_lead)
        db.session.flush()

        wf = LeadWorkflow(
            lead_id=scratch_lead.id,
            organization_id=self.org1_id,
            measurement_status="SCHEDULED",
            measurement_assigned_to_id=emp1.id,
            measurement_assignment_version=1,
        )
        db.session.add(wf)
        db.session.flush()

        portal_tok, _raw_tok = MeasurementPortalService.issue_token_for_workflow(
            self.org1_id, scratch_lead, wf, actor_id=emp1.id
        )
        db.session.commit()
        self.assertIsNotNone(portal_tok)
        tok_id = portal_tok.id
        scratch_id = scratch_lead.id

        # Admin without linked Employee record should still be able to delete leads safely
        no_emp_admin = User(
            username="lc_no_emp_admin",
            email="lc_no_emp@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=self.org1_id,
        )
        db.session.add(no_emp_admin)
        db.session.commit()

        client = self._login(self.u1_id)

        # View lead (360 profile)
        view_resp = client.get(f"/view-lead/{scratch_id}")
        self.assertEqual(view_resp.status_code, 200)
        self.assertIn("Scratch Action Test Lead", view_resp.get_data(as_text=True))

        # Edit lead form GET + POST
        edit_get = client.get(f"/edit-lead/{scratch_id}")
        self.assertEqual(edit_get.status_code, 200)
        edit_post = client.post(
            f"/edit-lead/{scratch_id}",
            data={
                "name": "Scratch Lead Updated",
                "phone": "9811122233",
                "email": "scratch-updated@lc.test",
                "company": "Scratch Glass Updated",
                "city": "Pune",
                "source": LeadSource.WEBSITE.value,
                "status": LeadStatus.PROSPECT.value,
                "assigned_to": str(emp1.id),
            },
            follow_redirects=False,
        )
        self.assertEqual(edit_post.status_code, 302)
        db.session.expire_all()
        updated = Lead.query.get(scratch_id)
        self.assertEqual(updated.name, "Scratch Lead Updated")

        # Cross-tenant delete blocked with 404
        foreign_client = self._login(u2.id)
        cross_del = foreign_client.post(f"/delete-lead/{scratch_id}")
        self.assertEqual(cross_del.status_code, 404)
        self.assertFalse(Lead.query.get(scratch_id).is_deleted)

        # Same-org delete using admin with employee=None works without AttributeError
        no_emp_client = self._login(no_emp_admin.id)
        del_resp = no_emp_client.post(f"/delete-lead/{scratch_id}", follow_redirects=False)
        self.assertEqual(del_resp.status_code, 302)
        self.assertIn("/leads", del_resp.headers.get("Location", ""))

        db.session.expire_all()
        deleted_lead = Lead.query.get(scratch_id)
        self.assertTrue(deleted_lead.is_deleted)
        self.assertIsNotNone(deleted_lead.deleted_at)
        self.assertIsNone(deleted_lead.deleted_by)

        revoked_tok = MeasurementPortalToken.query.get(tok_id)
        self.assertTrue(revoked_tok.is_revoked)

        # Deleted lead disappears from active Leads workplace
        list_resp = client.get("/leads")
        self.assertEqual(list_resp.status_code, 200)
        self.assertNotIn("Scratch Lead Updated", list_resp.get_data(as_text=True))

        # Foreign-org view/delete remains isolated
        self.assertEqual(client.get(f"/view-lead/{foreign_lead.id}").status_code, 404)

        # Deleted lead returns 404 on view and edit
        self.assertEqual(client.get(f"/view-lead/{scratch_id}").status_code, 404)
        self.assertEqual(client.get(f"/edit-lead/{scratch_id}").status_code, 404)

    def test_06_optimized_view_and_edit_workflow_choices_and_details(self):
        emp1 = Employee.query.filter_by(organization_id=self.org1_id).first()
        no_emp_admin = User.query.filter_by(username="lc_no_emp_admin").first()
        if not no_emp_admin:
            no_emp_admin = User(
                username="lc_no_emp_admin",
                email="lc_no_emp@glass.test",
                password=generate_password_hash("Pass123!"),
                role=UserRole.ADMIN,
                organization_id=self.org1_id,
            )
            db.session.add(no_emp_admin)
            db.session.flush()

        rich_lead = Lead(
            name="Rich UI View Edit Lead",
            email="richui@lc.test",
            phone_number="9822233344",
            company="Rich Facade Pvt Ltd",
            city="Mumbai",
            state="Maharashtra",
            pincode="400001",
            address="BKC Plot 9",
            gst_number="27AAACR5055K1Z1",
            trade_name="Rich Glass Trade",
            business_type="Pvt Ltd",
            gst_status="Active",
            source=LeadSource.REFERRAL,
            status=LeadStatus.ACTIVE,
            organization_id=self.org1_id,
            assigned_to=emp1.id,
            created_by=emp1.id,
        )
        db.session.add(rich_lead)
        db.session.flush()

        rich_wf = LeadWorkflow(
            lead_id=rich_lead.id,
            organization_id=self.org1_id,
            workflow_stage="QUOTATION_PREPARATION",
            requirement_summary="12mm Toughened Acoustic Glass Partitions",
            requirement_uploaded=True,
            sizes_available="NO",
            measurement_status="SCHEDULED",
            measurement_assigned_to_id=emp1.id,
            measurement_assignment_version=1,
            size_verified=True,
            size_notes="380 Sq.Ft Verified",
            quotation_created="YES",
            external_quotation_ref="QTN-RICH-900",
            external_quotation_amount=315000.0,
            quotation_status="SENT_TO_CUSTOMER",
            customer_decision="PENDING",
        )
        db.session.add(rich_wf)
        db.session.flush()
        portal_tok, raw_tok = MeasurementPortalService.issue_token_for_workflow(
            self.org1_id, rich_lead, rich_wf, actor_id=emp1.id
        )
        db.session.commit()
        self.assertIsNotNone(portal_tok)

        client = self._login(self.u1_id)

        # 1. Workplace page includes 2-option Edit Choice Modal
        workplace_html = client.get("/leads").get_data(as_text=True)
        for token in (
            'id="lcEditChoiceModal"',
            "Edit Lead Details",
            "Edit in Workflow",
            "In Which Workflow Step?",
            'data-wf-anchor="box-requirements"',
            'data-wf-anchor="box-measurement"',
            'data-wf-anchor="box-quotation"',
            'data-wf-anchor="box-decision"',
        ):
            self.assertIn(token, workplace_html)

        # 2. View Lead page renders new lc-shell UI, GST details, workflow summary, edit choice modal, without raw token
        profile_html = client.get(f"/view-lead/{rich_lead.id}").get_data(as_text=True)
        for token in (
            "lc-shell",
            "27AAACR5055K1Z1",
            "Rich Glass Trade",
            "12mm Toughened Acoustic Glass Partitions",
            "QTN-RICH-900",
            "315,000",
            "Dynamic Lead Lifecycle Progress",
            'id="lpEditChoiceModal"',
        ):
            self.assertIn(token, profile_html)
        self.assertNotIn(raw_tok, profile_html)

        # 3. Edit Lead page renders current UI, both edit options, workflow step choices & Converted status
        edit_html = client.get(f"/edit-lead/{rich_lead.id}").get_data(as_text=True)
        for token in (
            "Edit in Lead Details OR Edit in a Workflow Step",
            "In Which Workflow Do You Want to Edit?",
            f"/leads/{rich_lead.id}/workflow#box-requirements",
            f"/leads/{rich_lead.id}/workflow#box-measurement",
            f"/leads/{rich_lead.id}/workflow#box-quotation",
            f"/leads/{rich_lead.id}/workflow#box-decision",
            'value="Converted to Customer"',
        ):
            self.assertIn(token, edit_html)

        # 4. Employee-less admin can edit and jump straight to chosen workflow step
        no_emp_client = self._login(no_emp_admin.id)
        post_wf = no_emp_client.post(
            f"/edit-lead/{rich_lead.id}",
            data={
                "name": "Rich UI View Edit Lead",
                "phone": "9822233344",
                "email": "richui@lc.test",
                "company": "Rich Facade Pvt Ltd",
                "city": "Mumbai",
                "source": LeadSource.REFERRAL.value,
                "status": LeadStatus.CONVERTED_TO_CUSTOMER.value,
                "assigned_to": str(emp1.id),
                "save_action": "workflow",
                "workflow_step": "box-quotation",
            },
            follow_redirects=False,
        )
        self.assertEqual(post_wf.status_code, 302)
        self.assertTrue(post_wf.headers.get("Location", "").endswith(f"/leads/{rich_lead.id}/workflow#box-quotation"))

        db.session.expire_all()
        self.assertEqual(Lead.query.get(rich_lead.id).status, LeadStatus.CONVERTED_TO_CUSTOMER)

        # 5. save_action=profile redirects cleanly to 360 profile
        post_prof = client.post(
            f"/edit-lead/{rich_lead.id}",
            data={
                "name": "Rich UI View Edit Lead",
                "phone": "9822233344",
                "email": "richui@lc.test",
                "city": "Mumbai",
                "source": LeadSource.REFERRAL.value,
                "status": LeadStatus.ACTIVE.value,
                "assigned_to": str(emp1.id),
                "save_action": "profile",
            },
            follow_redirects=False,
        )
        self.assertEqual(post_prof.status_code, 302)
        self.assertTrue(post_prof.headers.get("Location", "").endswith(f"/view-lead/{rich_lead.id}"))

    def test_07_site_measurement_does_not_create_or_display_auto_followups(self):
        emp1 = Employee.query.filter_by(organization_id=self.org1_id).first()
        lead = Lead(
            name="Measurement Clean Followup Lead",
            email="clean-fu@lc.test",
            phone_number="9833344455",
            city="Ahmedabad",
            source=LeadSource.WEBSITE,
            status=LeadStatus.NEW,
            organization_id=self.org1_id,
            assigned_to=emp1.id,
            created_by=emp1.id,
        )
        db.session.add(lead)
        db.session.commit()

        client = self._login(self.u1_id)
        sched_dt = (datetime.utcnow() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")

        # 1. Scheduling measurement must NOT create any LeadFollowUp entry
        sched_resp = client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(emp1.id),
                "measurement_scheduled_at": sched_dt,
                "measurement_site_address": "Prahlad Nagar",
                "measurement_remarks": "Call guard at gate",
            },
            follow_redirects=False,
        )
        self.assertIn(sched_resp.status_code, (200, 302))
        self.assertEqual(LeadFollowUp.query.filter_by(lead_id=lead.id).count(), 0)

        # 2. Simulate legacy auto-created measurement follow-up vs genuine manual follow-ups
        legacy_auto_fu = LeadFollowUp(
            lead_id=lead.id,
            method=FollowUpMethod.SITE_VISIT,
            outcome=FollowUpOutcome.MEETING_SCHEDULED,
            notes="Site measurement scheduled. Meet engineer",
            follow_up_date=datetime.utcnow() - timedelta(days=1),
            is_done=False,
            created_by=emp1.id,
            organization_id=self.org1_id,
        )
        manual_site_fu = LeadFollowUp(
            lead_id=lead.id,
            method=FollowUpMethod.SITE_VISIT,
            outcome=FollowUpOutcome.INTERESTED,
            notes="Client asked for site sample showcase",
            follow_up_date=datetime.utcnow() - timedelta(hours=3),
            is_done=False,
            created_by=emp1.id,
            organization_id=self.org1_id,
        )
        manual_call_fu = LeadFollowUp(
            lead_id=lead.id,
            method=FollowUpMethod.CALL,
            notes="Confirm glass thickness quote",
            follow_up_date=datetime.utcnow() + timedelta(days=2),
            is_done=False,
            created_by=emp1.id,
            organization_id=self.org1_id,
        )
        db.session.add_all([legacy_auto_fu, manual_site_fu, manual_call_fu])
        db.session.commit()

        # 3. Auto measurement follow-up is excluded from Lead Profile, Follow-Ups Dashboard, and Workplace
        for path in (f"/view-lead/{lead.id}", "/follow-ups", "/leads"):
            html = client.get(path).get_data(as_text=True)
            self.assertNotIn("Site measurement scheduled. Meet engineer", html)

        profile_html = client.get(f"/view-lead/{lead.id}").get_data(as_text=True)
        self.assertIn("Client asked for site sample showcase", profile_html)
        self.assertIn("Confirm glass thickness quote", profile_html)

    def test_08_manual_lead_priority_update_and_persistence(self):
        client = self._login(self.u1_id)
        lead = Lead.query.filter_by(organization_id=self.org1_id, is_deleted=False).first()
        self.assertIsNotNone(lead)
        lead.priority = None
        db.session.commit()

        # 1. Canvas renders clickable priority pill buttons
        canvas_html = client.get("/leads").get_data(as_text=True)
        self.assertIn(f"/leads/api/{lead.id}/priority", canvas_html)
        self.assertIn("openPriorityMenu(event, this)", canvas_html)

        # 2. Manual priority updates persist across reloads and log activity
        for target_prio in ("HIGH", "LOW", "URGENT", "MEDIUM"):
            resp = client.post(
                f"/leads/api/{lead.id}/priority",
                json={"priority": target_prio},
            )
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertTrue(data["success"])
            self.assertEqual(data["priority"], target_prio)
            self.assertTrue(data["is_manual"])

            db.session.expire_all()
            refreshed = db.session.get(Lead, lead.id)
            self.assertEqual(refreshed.priority, target_prio)

        reloaded_html = client.get("/leads").get_data(as_text=True)
        self.assertIn(f'data-lead-id="{lead.id}"', reloaded_html)
        self.assertIn('data-priority="MEDIUM"', reloaded_html)
        self.assertIn('data-manual="1"', reloaded_html)

        profile_html = client.get(f"/view-lead/{lead.id}").get_data(as_text=True)
        self.assertIn("Lead priority changed to MEDIUM by Pravin Sharma.", profile_html)

        # 3. Reset to AUTO clears manual override and recomputes priority
        reset_resp = client.post(
            f"/leads/api/{lead.id}/priority",
            json={"priority": "AUTO"},
        )
        self.assertEqual(reset_resp.status_code, 200)
        reset_data = reset_resp.get_json()
        self.assertTrue(reset_data["success"])
        self.assertFalse(reset_data["is_manual"])
        self.assertIn(reset_data["priority"], ("LOW", "MEDIUM", "HIGH", "URGENT"))
        db.session.expire_all()
        self.assertIsNone(db.session.get(Lead, lead.id).priority)

        # 4. Invalid priority rejected cleanly
        bad_resp = client.post(
            f"/leads/api/{lead.id}/priority",
            json={"priority": "CRITICAL"},
        )
        self.assertEqual(bad_resp.status_code, 400)
        self.assertFalse(bad_resp.get_json()["success"])

        # 5. Cross-tenant isolation prevents foreign org from updating priority
        foreign_user = User.query.filter_by(username="lc_admin2").first()
        foreign_client = self._login(foreign_user.id)
        idor_resp = foreign_client.post(
            f"/leads/api/{lead.id}/priority",
            json={"priority": "HIGH"},
        )
        self.assertEqual(idor_resp.status_code, 404)

    def test_09_won_hold_lost_outcome_colors_render_correctly(self):
        client = self._login(self.u1_id)
        emp1 = Employee.query.filter_by(organization_id=self.org1_id).first()

        lead_won = Lead(
            name="Outcome Won Lead",
            phone_number="9899001101",
            status=LeadStatus.PROSPECT,
            organization_id=self.org1_id,
            created_by=emp1.id,
        )
        lead_hold = Lead(
            name="Outcome Hold Lead",
            phone_number="9899001102",
            status=LeadStatus.INACTIVE,
            organization_id=self.org1_id,
            created_by=emp1.id,
        )
        lead_lost = Lead(
            name="Outcome Lost Lead",
            phone_number="9899001103",
            status=LeadStatus.CLOSED,
            organization_id=self.org1_id,
            created_by=emp1.id,
        )
        db.session.add_all([lead_won, lead_hold, lead_lost])
        db.session.flush()

        db.session.add_all([
            LeadWorkflow(
                organization_id=self.org1_id,
                lead_id=lead_won.id,
                workflow_stage="WON_PRE_ORDER",
                customer_decision="WON",
            ),
            LeadWorkflow(
                organization_id=self.org1_id,
                lead_id=lead_hold.id,
                workflow_stage="HOLD_FOLLOW_UP",
                customer_decision="HOLD",
            ),
            LeadWorkflow(
                organization_id=self.org1_id,
                lead_id=lead_lost.id,
                workflow_stage="LOST_CLOSED",
                customer_decision="LOST",
            ),
        ])
        db.session.commit()

        html = client.get("/leads").get_data(as_text=True)
        self.assertIn("Outcome Won Lead", html)
        self.assertIn("Outcome Hold Lead", html)
        self.assertIn("Outcome Lost Lead", html)
        self.assertIn("outcome-won", html)
        self.assertIn("outcome-hold", html)
        self.assertIn("outcome-lost", html)
        self.assertIn("Won Lead", html)
        self.assertIn("Hold — Follow-up Later", html)
        self.assertIn("Closed / Lost", html)
        self.assertIn('data-stage-key="HOLD"', html)
        self.assertIn('data-stage-key="CLOSED_LOST"', html)
        self.assertNotIn("Closed / Hold", html)


if __name__ == "__main__":
    unittest.main()
