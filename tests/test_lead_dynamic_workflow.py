import io
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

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
    LeadWorkflow,
    Customer,
    Quotation,
    QuotationStatus,
    CRMDocument,
)


class LeadDynamicWorkflowTestCase(unittest.TestCase):
    """End-to-end tests for redesigned Create Lead + Dynamic Lead Workflow Studio."""

    @classmethod
    def setUpClass(cls):
        cls.tmp_dir = tempfile.mkdtemp(prefix="lead_wf_docs_")
        cls.flask_app = app_module.app
        cls.flask_app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            WTF_CSRF_ENABLED=False,
            SESSION_COOKIE_SECURE=False,
            PRIVATE_UPLOAD_FOLDER=cls.tmp_dir,
        )
        cls.ctx = cls.flask_app.app_context()
        cls.ctx.push()
        db.create_all()

        org1 = Organization(name="LeadWF Org1", unique_code="LW001")
        org2 = Organization(name="LeadWF Foreign Org2", unique_code="LW002")
        db.session.add_all([org1, org2])
        db.session.flush()
        cls.org1_id = org1.id

        u1 = User(
            username="lw_admin1",
            email="lw_admin1@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org1.id,
        )
        u2 = User(
            username="lw_admin2",
            email="lw_admin2@glass.test",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org2.id,
        )
        db.session.add_all([u1, u2])
        db.session.flush()
        cls.u1_id = u1.id
        cls.u2_id = u2.id

        emp1 = Employee(user_id=u1.id, name="Kiran Desai", organization_id=org1.id)
        emp2 = Employee(user_id=u2.id, name="Foreign Rep", organization_id=org2.id)
        db.session.add_all([emp1, emp2])
        db.session.flush()
        cls.emp1_id = emp1.id
        db.session.commit()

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

    def test_01_add_lead_redesigned_ui_and_yes_sizes_to_converted_order_prefill(self):
        client = self._login(self.u1_id)

        # GET /add-lead renders new workflow-style form
        get_res = client.get("/add-lead")
        self.assertEqual(get_res.status_code, 200)
        add_html = get_res.get_data(as_text=True)
        self.assertIn("Create New Lead &amp; Dynamic Lifecycle", add_html)
        self.assertIn("Save Lead &amp; Continue Workflow", add_html)

        # POST /add-lead registers lead and redirects into /leads/<id>/workflow
        post_res = client.post(
            "/add-lead",
            data={
                "name": "Lodha Parkside Villa",
                "phone": "9811223344",
                "email": "lodha@glass.test",
                "company": "Worli Luxury Villa",
                "city": "mumbai",
                "state": "Maharashtra",
                "address": "Plot 12, Worli",
                "source": "Referral",
                "status": "New",
                "assigned_to": str(self.emp1_id),
                "notes": "Acoustic laminated railing glass",
                "save_action": "workflow",
            },
            follow_redirects=False,
        )
        self.assertEqual(post_res.status_code, 302)
        self.assertRegex(post_res.location, r"/leads/\d+/workflow$")

        lead = Lead.query.filter_by(name="Lodha Parkside Villa", organization_id=self.org1_id).first()
        self.assertIsNotNone(lead)
        self.assertEqual(lead.city, "Mumbai")

        # Open workflow page -> Box 2 (Requirements) shown, Box 3 hidden until requirements done
        wf_html = client.get(f"/leads/{lead.id}/workflow").get_data(as_text=True)
        self.assertIn('id="box-requirements"', wf_html)
        self.assertNotIn('id="box-sizes"', wf_html)

        # Save requirements with uploaded file -> unlocks Sizes Available? question
        req_res = client.post(
            f"/leads/{lead.id}/workflow/requirements",
            data={
                "requirement_summary": "13.52mm Laminated Glass for balcony",
                "requirement_files": (io.BytesIO(b"req drawing"), "balcony_req.pdf"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        self.assertEqual(req_res.status_code, 200)
        wf_html = req_res.get_data(as_text=True)
        self.assertIn("balcony_req.pdf", wf_html)
        self.assertIn('id="box-sizes"', wf_html)

        # Sizes available = YES -> opens Upload Size box directly
        yes_res = client.post(
            f"/leads/{lead.id}/workflow/sizes-available",
            data={"sizes_available": "YES"},
            follow_redirects=True,
        )
        self.assertIn('id="box-size-upload"', yes_res.get_data(as_text=True))
        self.assertNotIn('id="box-measurement"', yes_res.get_data(as_text=True))

        # Verify & confirm sizes -> unlocks Quotation Created?
        ver_res = client.post(
            f"/leads/{lead.id}/workflow/sizes-verify",
            data={
                "size_notes": "650 Sq.Ft verified",
                "size_files": (io.BytesIO(b"sizes sheet"), "sizes.xlsx"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        ver_html = ver_res.get_data(as_text=True)
        self.assertIn("sizes.xlsx", ver_html)
        self.assertIn('id="box-quotation"', ver_html)

        # Quotation created = NO -> shows Accounts Portal SSO button with Lead deep-link
        no_q_res = client.post(
            f"/leads/{lead.id}/workflow/quotation-created",
            data={"quotation_created": "NO"},
            follow_redirects=True,
        )
        no_q_html = no_q_res.get_data(as_text=True)
        self.assertIn("/org/accounts/sso?next_path=", no_q_html)
        self.assertIn(f"lead_id%3D{lead.id}", no_q_html)
        self.assertIn("Create Quotation in Accounts Portal", no_q_html)

        # Legacy CRM /quotations/new renders Accounts Portal migration notice (locked on CRM)
        q_mig_res = client.get(f"/quotations/new?lead_id={lead.id}&from_workflow=1")
        self.assertEqual(q_mig_res.status_code, 200)
        self.assertIn("GlassEntials Accounts", q_mig_res.get_data(as_text=True))

        # Save uploaded external quotation + mark Sent to Customer -> unlocks Decision
        client.post(
            f"/leads/{lead.id}/workflow/quotation-save",
            data={
                "external_quotation_ref": "QTN-EXT-001",
                "external_quotation_amount": "265000",
                "quotation_files": (io.BytesIO(b"%PDF-1.4 quote"), "quote.pdf"),
            },
            content_type="multipart/form-data",
        )
        sent_res = client.post(
            f"/leads/{lead.id}/workflow/quotation-status",
            data={"quotation_status": "SENT_TO_CUSTOMER"},
            follow_redirects=True,
        )
        self.assertIn('id="box-decision"', sent_res.get_data(as_text=True))

        # Customer decision = WON -> unlocks Create Customer & Create Order
        won_res = client.post(
            f"/leads/{lead.id}/workflow/decision",
            data={"decision": "WON", "decision_notes": "Client approved rate"},
            follow_redirects=True,
        )
        won_html = won_res.get_data(as_text=True)
        self.assertIn('id="box-conversion"', won_html)
        self.assertIn("Create Customer", won_html)
        self.assertIn(f"/orders/new?lead_id={lead.id}", won_html)

        # Convert to Customer -> final Lead status is "Converted to Customer"
        conv_res = client.post(
            f"/leads/{lead.id}/workflow/convert-customer",
            follow_redirects=True,
        )
        conv_html = conv_res.get_data(as_text=True)
        self.assertIn("Converted to Customer", conv_html)

        db.session.refresh(lead)
        self.assertEqual(lead.status, LeadStatus.CONVERTED_TO_CUSTOMER)
        cust = Customer.query.filter_by(lead_id=lead.id, organization_id=self.org1_id).first()
        self.assertIsNotNone(cust)

        # Create Order redirect prefills customer_id & title cleanly and renders redesigned Quotation/Payment section
        ord_form_html = client.get(f"/orders/new?lead_id={lead.id}&customer_id={cust.id}").get_data(as_text=True)
        self.assertIn(f"const prefillCustomerId = {cust.id};", ord_form_html)
        self.assertIn("Lodha Parkside Villa", ord_form_html)
        self.assertNotIn("Order Line Items &amp; Products", ord_form_html)
        self.assertNotIn("Commercial Terms &amp; Financial Summary", ord_form_html)
        self.assertIn("Quotation, Total Order Amount &amp; Payment", ord_form_html)
        self.assertIn('name="order_total_amount"', ord_form_html)
        self.assertIn('name="payment_received"', ord_form_html)
        self.assertIn('name="half_payment_received"', ord_form_html)
        self.assertIn("50% Payment Receive", ord_form_html)
        self.assertIn('name="quotation_additional_notes"', ord_form_html)
        self.assertIn('name="quotation_files"', ord_form_html)

    def test_02_no_sizes_branch_schedules_measurement_and_unlocks_size_upload_on_complete(self):
        client = self._login(self.u1_id)
        lead = Lead(
            name="Godrej Woods Clubhouse",
            phone_number="9822334455",
            city="Noida",
            address="Sector 43",
            organization_id=self.org1_id,
            created_by=self.emp1_id,
        )
        db.session.add(lead)
        db.session.commit()

        # Requirements -> Sizes = NO
        client.post(f"/leads/{lead.id}/workflow/requirements", data={"requirement_summary": "Clubhouse DGU facade"})
        no_res = client.post(
            f"/leads/{lead.id}/workflow/sizes-available",
            data={"sizes_available": "NO"},
            follow_redirects=True,
        )
        no_html = no_res.get_data(as_text=True)
        self.assertIn('id="box-measurement"', no_html)
        self.assertNotIn('id="box-size-upload"', no_html)

        # Schedule measurement
        sched_dt = (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        sched_res = client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp1_id),
                "measurement_scheduled_at": sched_dt,
                "measurement_site_address": "Sector 43 Clubhouse, Noida",
                "measurement_remarks": "Carry laser meter",
            },
            follow_redirects=True,
        )
        sched_html = sched_res.get_data(as_text=True)
        self.assertIn("Mark Measurement Completed", sched_html)
        self.assertNotIn('id="box-size-upload"', sched_html)

        # Complete measurement -> Size Upload box dynamically unlocks!
        comp_res = client.post(
            f"/leads/{lead.id}/workflow/measurement/complete",
            data={"measurement_remarks": "Laser readings complete"},
            follow_redirects=True,
        )
        comp_html = comp_res.get_data(as_text=True)
        self.assertIn('id="box-size-upload"', comp_html)

    def test_03_hold_lost_decisions_and_tenant_isolation(self):
        client1 = self._login(self.u1_id)
        lead_lost = Lead(
            name="Lost Test Lead",
            phone_number="9833445566",
            organization_id=self.org1_id,
            created_by=self.emp1_id,
        )
        db.session.add(lead_lost)
        db.session.commit()

        client1.post(f"/leads/{lead_lost.id}/workflow/quotation-status", data={"quotation_status": "SENT_TO_CUSTOMER"})
        client1.post(
            f"/leads/{lead_lost.id}/workflow/decision",
            data={"decision": "LOST", "decision_notes": "Budget mismatch"},
        )
        db.session.refresh(lead_lost)
        self.assertEqual(lead_lost.status, LeadStatus.CLOSED)

        # Foreign tenant blocked (404)
        client2 = self._login(self.u2_id)
        self.assertEqual(client2.get(f"/leads/{lead_lost.id}/workflow").status_code, 404)
        self.assertEqual(
            client2.post(f"/leads/{lead_lost.id}/workflow/convert-customer").status_code,
            404,
        )

    def test_04_ajax_workflow_responses_return_html_partial_without_redirect(self):
        client = self._login(self.u1_id)
        lead = Lead(
            name="AJAX No-Reload Lead",
            phone_number="9844556677",
            organization_id=self.org1_id,
            created_by=self.emp1_id,
        )
        db.session.add(lead)
        db.session.commit()

        page_res = client.get(f"/leads/{lead.id}/workflow")
        self.assertEqual(page_res.status_code, 200)
        page_html = page_res.get_data(as_text=True)
        self.assertIn('id="wfDynamicRoot"', page_html)
        self.assertIn('id="wfAjaxToast"', page_html)

        ajax_headers = {
            "Accept": "application/json",
            "X-Requested-With": "XMLHttpRequest",
        }
        req_res = client.post(
            f"/leads/{lead.id}/workflow/requirements",
            data={"requirement_summary": "10mm clear toughened facade"},
            headers=ajax_headers,
        )
        self.assertEqual(req_res.status_code, 200)
        req_json = req_res.get_json()
        self.assertTrue(req_json["success"])
        self.assertIn("html", req_json)
        self.assertIn('id="box-sizes"', req_json["html"])
        self.assertNotIn("<!DOCTYPE html>", req_json["html"])

        no_res = client.post(
            f"/leads/{lead.id}/workflow/sizes-available",
            data={"sizes_available": "NO"},
            headers=ajax_headers,
        )
        self.assertEqual(no_res.status_code, 200)
        no_json = no_res.get_json()
        self.assertTrue(no_json["success"])
        self.assertIn('id="box-measurement"', no_json["html"])
        self.assertEqual(no_json["workflow"]["sizes_available"], "NO")

        # Confirm saving Step 2 without extra summary still unlocks Step 3 (Sizes Available?)
        lead_blank = Lead(
            name="Quick Confirm Req Lead",
            phone_number="9855667788",
            organization_id=self.org1_id,
            created_by=self.emp1_id,
        )
        db.session.add(lead_blank)
        db.session.commit()

        blank_res = client.post(
            f"/leads/{lead_blank.id}/workflow/requirements",
            data={"requirement_summary": ""},
            headers=ajax_headers,
        )
        self.assertEqual(blank_res.status_code, 200)
        blank_json = blank_res.get_json()
        self.assertTrue(blank_json["success"])
        self.assertEqual(blank_json["workflow"]["current_stage"], "SIZE_AVAILABILITY_CHECK")
        self.assertTrue(blank_json["workflow"]["flags"]["show_sizes_question"])
        self.assertIn('id="box-sizes"', blank_json["html"])

        # Quotation save + stage progression AJAX transitions update UI partial cleanly
        client.post(f"/leads/{lead_blank.id}/workflow/sizes-available", data={"sizes_available": "YES"}, headers=ajax_headers)
        client.post(f"/leads/{lead_blank.id}/workflow/sizes-verify", data={"size_notes": "220 SqFt"}, headers=ajax_headers)
        q_yes = client.post(f"/leads/{lead_blank.id}/workflow/quotation-created", data={"quotation_created": "YES"}, headers=ajax_headers).get_json()
        self.assertIn('id="box-quotation-upload"', q_yes["html"])
        self.assertIn('id="box-quotation-status"', q_yes["html"])

        q_save = client.post(
            f"/leads/{lead_blank.id}/workflow/quotation-save",
            data={"external_quotation_ref": "QTN-99", "external_quotation_amount": "125000"},
            headers=ajax_headers,
        ).get_json()
        self.assertTrue(q_save["success"])
        self.assertIn("Quotation Saved", q_save["html"])
        self.assertIn("QTN-99", q_save["html"])

        q_sent = client.post(
            f"/leads/{lead_blank.id}/workflow/quotation-status",
            data={"quotation_status": "SENT_TO_CUSTOMER"},
            headers=ajax_headers,
        ).get_json()
        self.assertTrue(q_sent["success"])
        self.assertIn('id="box-decision"', q_sent["html"])

        # Lead profile Automatic Activity Log renders actor name ("By Kiran Desai") for completed workflow tasks
        profile_res = client.get(f"/view-lead/{lead_blank.id}")
        self.assertEqual(profile_res.status_code, 200)
        profile_html = profile_res.get_data(as_text=True)
        self.assertIn("Automatic Activity Log", profile_html)
        self.assertIn("Lead requirements updated.", profile_html)
        self.assertIn("By Kiran Desai", profile_html)

    def test_04_lead_profile_quotation_preview_download_delete_actions(self):
        client = self._login(self.u1_id)
        lead_q = Lead(
            name="Quotation Doc Lead",
            phone_number="9866778899",
            organization_id=self.org1_id,
            created_by=self.emp1_id,
        )
        db.session.add(lead_q)
        db.session.commit()

        client.post(f"/leads/{lead_q.id}/workflow/requirements", data={"requirement_summary": "Toughened glass"})
        client.post(f"/leads/{lead_q.id}/workflow/sizes-available", data={"sizes_available": "YES"})
        client.post(f"/leads/{lead_q.id}/workflow/sizes-verify", data={"size_notes": "150 SqFt"})

        up_res = client.post(
            f"/leads/{lead_q.id}/workflow/quotation-save",
            data={
                "external_quotation_ref": "QTN-PRE-01",
                "external_quotation_amount": "88000",
                "quotation_notes": "Includes 12mm toughened glass & hardware fitting",
                "quotation_files": (io.BytesIO(b"%PDF-1.4 quote sample"), "proposal_qtn.pdf"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(up_res.status_code, 302)

        q_doc = CRMDocument.query.filter_by(
            lead_id=lead_q.id,
            organization_id=self.org1_id,
            workflow_category="QUOTATION_PDF",
        ).first()
        self.assertIsNotNone(q_doc)

        profile_html = client.get(f"/view-lead/{lead_q.id}").get_data(as_text=True)
        self.assertIn("proposal_qtn.pdf", profile_html)
        self.assertIn("Includes 12mm toughened glass &amp; hardware fitting", profile_html)
        self.assertIn(f"/view-document/{q_doc.id}/proposal_qtn.pdf", profile_html)
        self.assertIn(f"/download-document/{q_doc.id}", profile_html)
        self.assertIn(f"/delete-document/{q_doc.id}", profile_html)
        self.assertIn("Preview", profile_html)
        self.assertIn("Download", profile_html)
        self.assertIn("Delete", profile_html)

        # Lead Workflow Quotation section also renders Preview, Download, and Delete options (not nested inside save form)
        wf_html = client.get(f"/leads/{lead_q.id}/workflow").get_data(as_text=True)
        self.assertIn("proposal_qtn.pdf", wf_html)
        self.assertIn('name="quotation_notes"', wf_html)
        self.assertIn("Includes 12mm toughened glass &amp; hardware fitting", wf_html)
        self.assertIn(f"/view-document/{q_doc.id}/proposal_qtn.pdf", wf_html)
        self.assertIn(f"/download-document/{q_doc.id}", wf_html)
        self.assertIn(f"/delete-document/{q_doc.id}", wf_html)
        self.assertIn("openWfDocPreviewModal(this)", wf_html)
        self.assertNotIn(f"/documents/download/{q_doc.id}", wf_html)

        # Preview inline and Download attachment both work
        view_res = client.get(f"/view-document/{q_doc.id}/proposal_qtn.pdf")
        self.assertEqual(view_res.status_code, 200)
        self.assertIn("inline", view_res.headers.get("Content-Disposition", ""))
        view_res.close()

        dl_res = client.get(f"/download-document/{q_doc.id}")
        self.assertEqual(dl_res.status_code, 200)
        self.assertIn("attachment", dl_res.headers.get("Content-Disposition", ""))
        dl_res.close()

        # Delete removes CRMDocument and logs deletion in activity log
        del_res = client.post(
            f"/delete-document/{q_doc.id}",
            data={"next": f"/view-lead/{lead_q.id}"},
            follow_redirects=False,
        )
        self.assertEqual(del_res.status_code, 302)
        self.assertTrue(del_res.location.endswith(f"/view-lead/{lead_q.id}"))
        self.assertIsNone(db.session.get(CRMDocument, q_doc.id))


if __name__ == "__main__":
    unittest.main()
