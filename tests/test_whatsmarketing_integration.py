import json
import os
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import requests
from flask import g
from werkzeug.security import generate_password_hash

import app as app_module
from model import (
    db,
    Organization,
    OrganizationMember,
    OrgMemberRole,
    User,
    UserRole,
    Employee,
    Lead,
    LeadWorkflow,
    WhatsMarketingSettings,
    WhatsAppNotificationLog,
)


class WhatsMarketingIntegrationTestCase(unittest.TestCase):
    """Tests for Phase 1 WhatsMarketing webhook integration (all HTTP calls mocked)."""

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

        org1 = Organization(name="GlassCorp Alpha", unique_code="WM001")
        org2 = Organization(name="GlassCorp Beta", unique_code="WM002")
        db.session.add_all([org1, org2])
        db.session.flush()
        cls.org1_id = org1.id
        cls.org2_id = org2.id

        u_admin1 = User(
            username="wm_admin1",
            email="wm_admin1@glass.test",
            phone_number="9811100001",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org1.id,
        )
        u_tech1 = User(
            username="wm_tech1",
            email="wm_tech1@glass.test",
            phone_number="9822200001",
            password=generate_password_hash("Pass123!"),
            role=UserRole.EMPLOYEE,
            organization_id=org1.id,
        )
        u_tech2 = User(
            username="wm_tech2",
            email="wm_tech2@glass.test",
            phone_number="9833300002",
            password=generate_password_hash("Pass123!"),
            role=UserRole.EMPLOYEE,
            organization_id=org1.id,
        )
        u_admin2 = User(
            username="wm_admin2",
            email="wm_admin2@glass.test",
            phone_number="9844400003",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org2.id,
        )
        db.session.add_all([u_admin1, u_tech1, u_tech2, u_admin2])
        db.session.flush()
        cls.u_admin1_id = u_admin1.id
        cls.u_tech1_id = u_tech1.id
        cls.u_admin2_id = u_admin2.id

        db.session.add_all([
            OrganizationMember(organization_id=org1.id, user_id=u_admin1.id, role=OrgMemberRole.OWNER, status="active"),
            OrganizationMember(organization_id=org1.id, user_id=u_tech1.id, role=OrgMemberRole.MEMBER, status="active"),
            OrganizationMember(organization_id=org1.id, user_id=u_tech2.id, role=OrgMemberRole.MEMBER, status="active"),
            OrganizationMember(organization_id=org2.id, user_id=u_admin2.id, role=OrgMemberRole.OWNER, status="active"),
        ])

        emp_admin1 = Employee(
            user_id=u_admin1.id,
            name="Kiran Admin",
            phone_number="9811100001",
            organization_id=org1.id,
        )
        emp_tech1 = Employee(
            user_id=u_tech1.id,
            name="Ramesh Tech",
            phone_number="9822200001",
            position="Site Technician",
            organization_id=org1.id,
        )
        emp_tech2 = Employee(
            user_id=u_tech2.id,
            name="Suresh Tech",
            phone_number="9833300002",
            position="Senior Technician",
            organization_id=org1.id,
        )
        emp_admin2 = Employee(
            user_id=u_admin2.id,
            name="Foreign Admin",
            phone_number="9844400003",
            organization_id=org2.id,
        )
        db.session.add_all([emp_admin1, emp_tech1, emp_tech2, emp_admin2])
        db.session.flush()
        cls.emp_admin1_id = emp_admin1.id
        cls.emp_tech1_id = emp_tech1.id
        cls.emp_tech2_id = emp_tech2.id
        cls.emp_admin2_id = emp_admin2.id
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
            sess["active_org_id"] = db.session.get(User, user_id).organization_id
        return client

    def test_01_org_settings_rbac_and_secret_non_exposure(self):
        secret_hook = "https://hooks.whatsmarketing.example/secret-token-xyz987"
        emp_client = self._login(self.u_tech1_id)
        res_forbidden = emp_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": secret_hook, "is_enabled": "1"},
        )
        self.assertEqual(res_forbidden.status_code, 403)

        admin_client = self._login(self.u_admin1_id)
        # Reject invalid URL
        bad_res = admin_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": "not-a-url", "is_enabled": "1"},
            follow_redirects=True,
        )
        self.assertIn("valid http:// or https://", bad_res.get_data(as_text=True))

        # Valid save stores webhook server-side without exposing raw URL in rendered HTML
        ok_res = admin_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": secret_hook, "is_enabled": "1"},
            follow_redirects=True,
        )
        self.assertEqual(ok_res.status_code, 200)
        html = ok_res.get_data(as_text=True)
        self.assertNotIn(secret_hook, html)
        self.assertIn("Configured", html)
        self.assertIn("Enabled", html)

        # Disabling with blank URL preserves stored URL
        toggle_res = admin_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": "", "is_enabled": "0"},
            follow_redirects=True,
        )
        self.assertEqual(toggle_res.status_code, 200)
        cfg = WhatsMarketingSettings.query.filter_by(organization_id=self.org1_id).first()
        self.assertEqual(cfg.webhook_url, secret_hook)
        self.assertFalse(cfg.is_enabled)

    @patch("services.whatsmarketing_service.requests.post")
    def test_02_initial_assignment_reassignment_reschedule_and_duplicate_prevention(self, mock_post):
        admin_client = self._login(self.u_admin1_id)
        secret_hook = "https://hooks.whatsmarketing.example/org1-callback-a1b2"
        admin_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": secret_hook, "is_enabled": "1"},
        )

        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = '{"success": true, "id": "msg_101"}'
        mock_resp.json.return_value = {"success": True, "id": "msg_101"}
        mock_post.return_value = mock_resp

        lead = Lead(
            name="Oberoi Penthouse",
            phone_number="9899887766",
            city="Mumbai",
            address="Borivali East",
            notes="12mm clear glass railing",
            organization_id=self.org1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(lead)
        db.session.commit()

        admin_client.post(
            f"/leads/{lead.id}/workflow/requirements",
            data={"requirement_summary": "12mm clear toughened railing"},
        )
        admin_client.post(f"/leads/{lead.id}/workflow/sizes-available", data={"sizes_available": "NO"})

        dt1 = (datetime.utcnow() + timedelta(days=1)).replace(second=0, microsecond=0)
        dt1_str = dt1.strftime("%Y-%m-%dT%H:%M")

        # 1. Initial assignment -> 1 POST with exact flat payload
        res1 = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech1_id),
                "measurement_scheduled_at": dt1_str,
                "measurement_site_address": "Tower B, Borivali East",
                "measurement_remarks": "Call security at gate",
            },
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(res1.status_code, 200)
        self.assertEqual(mock_post.call_count, 1)

        call_kwargs = mock_post.call_args.kwargs
        self.assertEqual(mock_post.call_args.args[0], secret_hook)
        self.assertEqual(call_kwargs["timeout"], (5.0, 12.0))
        payload = call_kwargs["json"]
        self.assertEqual(
            set(payload.keys()),
            {
                "technicianphone",
                "technicianname",
                "leadid",
                "customername",
                "customerphone",
                "measurementdate",
                "measurementtime",
                "siteaddress",
                "requirements",
                "instructions",
                "coordinatorphone",
            },
        )
        self.assertEqual(payload["technicianphone"], "919822200001")
        self.assertEqual(payload["technicianname"], "Ramesh Tech")
        self.assertEqual(payload["customername"], "Oberoi Penthouse")
        self.assertEqual(payload["customerphone"], "919899887766")
        self.assertEqual(payload["siteaddress"], "Tower B, Borivali East")
        self.assertEqual(payload["requirements"], "12mm clear toughened railing")
        self.assertEqual(payload["instructions"], "Call security at gate")
        self.assertEqual(payload["coordinatorphone"], "919811100001")

        j1 = res1.get_json()
        self.assertIn("WhatsApp Sent", j1["html"])
        self.assertNotIn(secret_hook, j1["html"])
        self.assertNotIn(secret_hook, json.dumps(j1))

        # 2. Identical resubmit -> duplicate prevented (call_count stays 1)
        admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech1_id),
                "measurement_scheduled_at": dt1_str,
                "measurement_site_address": "Tower B, Borivali East",
                "measurement_remarks": "Call security at gate",
            },
        )
        self.assertEqual(mock_post.call_count, 1)

        # 3. Reschedule same technician (time changed) -> RESCHEDULED fires
        dt2_str = (dt1 + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")
        admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech1_id),
                "measurement_scheduled_at": dt2_str,
                "measurement_site_address": "Tower B, Borivali East",
                "measurement_remarks": "Call security at gate",
            },
        )
        self.assertEqual(mock_post.call_count, 2)
        latest_resched = (
            WhatsAppNotificationLog.query.filter_by(lead_id=lead.id)
            .order_by(WhatsAppNotificationLog.id.desc())
            .first()
        )
        self.assertEqual(latest_resched.event_type, "RESCHEDULED")

        # 4. Reassign to Technician 2 -> REASSIGNMENT fires with new phone
        admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech2_id),
                "measurement_scheduled_at": dt2_str,
                "measurement_site_address": "Tower B, Borivali East",
                "measurement_remarks": "Call security at gate",
            },
        )
        self.assertEqual(mock_post.call_count, 3)
        self.assertEqual(mock_post.call_args.kwargs["json"]["technicianphone"], "919833300002")
        latest_reassign = (
            WhatsAppNotificationLog.query.filter_by(lead_id=lead.id)
            .order_by(WhatsAppNotificationLog.id.desc())
            .first()
        )
        self.assertEqual(latest_reassign.event_type, "REASSIGNMENT")

    @patch("services.whatsmarketing_service.requests.post")
    def test_03_timeout_http_failure_no_rollback_and_manual_retry_plus_tenant_isolation(self, mock_post):
        admin_client = self._login(self.u_admin1_id)
        admin_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": "https://hooks.whatsmarketing.example/retry-test", "is_enabled": "1"},
        )

        lead = Lead(
            name="Timeout Recovery Lead",
            phone_number="9877665544",
            city="Pune",
            organization_id=self.org1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(lead)
        db.session.commit()

        # Timeout on schedule -> measurement MUST commit cleanly & log FAILED
        mock_post.side_effect = requests.exceptions.Timeout("connect timed out")
        dt_str = (datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        sched_res = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech1_id),
                "measurement_scheduled_at": dt_str,
                "measurement_site_address": "Koregaon Park, Pune",
                "measurement_remarks": "Basement parking entry",
            },
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(sched_res.status_code, 200)
        wf = LeadWorkflow.query.filter_by(lead_id=lead.id).first()
        self.assertIsNotNone(wf)
        self.assertEqual(wf.measurement_status, "SCHEDULED")

        sched_json = sched_res.get_json()
        self.assertTrue(sched_json["success"])
        self.assertEqual(sched_json["tone"], "warning")
        self.assertIn("WhatsApp Delivery Failed", sched_json["html"])
        self.assertIn("Retry WhatsApp", sched_json["html"])

        failed_log = (
            WhatsAppNotificationLog.query.filter_by(lead_id=lead.id)
            .order_by(WhatsAppNotificationLog.id.desc())
            .first()
        )
        self.assertEqual(failed_log.status, "FAILED")

        # HTTP 500 error on retry -> still FAILED with http_status=500
        err_resp = MagicMock()
        err_resp.status_code = 500
        err_resp.text = "Internal Gateway Error"
        mock_post.side_effect = None
        mock_post.return_value = err_resp

        retry_fail_res = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(failed_log.id)},
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(retry_fail_res.status_code, 200)
        retry_fail_json = retry_fail_res.get_json()
        self.assertFalse(retry_fail_json["success"])
        self.assertEqual(retry_fail_json["workflow"]["whatsapp_log"]["http_status"], 500)
        self.assertEqual(retry_fail_json["workflow"]["whatsapp_log"]["retry_count"], 1)

        # Foreign tenant cannot trigger retry on Org 1 log
        foreign_client = self._login(self.u_admin2_id)
        self.assertEqual(
            foreign_client.post(
                f"/leads/{lead.id}/workflow/measurement/whatsapp-retry",
                data={"log_id": str(failed_log.id)},
            ).status_code,
            404,
        )

        # Successful manual retry -> transitions UI badge to SENT
        admin_client = self._login(self.u_admin1_id)
        ok_resp = MagicMock()
        ok_resp.status_code = 200
        ok_resp.text = "Accepted"
        ok_resp.headers = {"Content-Type": "text/plain"}
        ok_resp.json.side_effect = ValueError("plain text")
        mock_post.return_value = ok_resp

        retry_ok_res = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(retry_fail_json["workflow"]["whatsapp_log"]["id"])},
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(retry_ok_res.status_code, 200)
        retry_ok_json = retry_ok_res.get_json()
        self.assertTrue(retry_ok_json["success"])
        self.assertIn("WhatsApp Sent", retry_ok_json["html"])
        self.assertEqual(retry_ok_json["workflow"]["whatsapp_log"]["retry_count"], 2)

        # Repeated retry on already-RETRIED original log or SENT retry log must NOT resend
        calls_before_replay = mock_post.call_count
        stale_retry = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(failed_log.id)},
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(stale_retry.status_code, 400)
        self.assertFalse(stale_retry.get_json()["success"])
        self.assertEqual(mock_post.call_count, calls_before_replay)

        sent_retry_replay = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(retry_ok_json["workflow"]["whatsapp_log"]["id"])},
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(sent_retry_replay.status_code, 400)
        self.assertFalse(sent_retry_replay.get_json()["success"])
        self.assertEqual(mock_post.call_count, calls_before_replay)

    @patch("services.whatsmarketing_service.requests.post")
    def test_04_hardening_aba_reassignment_unassign_malformed_http_and_claim_safety(self, mock_post):
        admin_client = self._login(self.u_admin1_id)
        admin_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": "https://hooks.whatsmarketing.example/hardening", "is_enabled": "1"},
        )

        lead = Lead(
            name="ABA Hardening Lead",
            phone_number="9866554433",
            city="Ahmedabad",
            organization_id=self.org1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(lead)
        db.session.commit()

        dt_str = (datetime.utcnow() + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")
        base_form = {
            "measurement_scheduled_at": dt_str,
            "measurement_site_address": "CG Road, Ahmedabad",
            "measurement_remarks": "Measure all 4 windows",
        }
        headers = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}

        # Helper responses
        ok_json = MagicMock(status_code=200, text='{"status": "ok"}', headers={"Content-Type": "application/json"})
        ok_json.json.return_value = {"status": "ok"}

        err_status_200 = MagicMock(
            status_code=200,
            text='{"status": "error", "message": "Invalid template parameter"}',
            headers={"Content-Type": "application/json"},
        )
        err_status_200.json.return_value = {"status": "error", "message": "Invalid template parameter"}

        err_ok_false = MagicMock(
            status_code=200,
            text='{"ok": false, "error": "Recipient opted out"}',
            headers={"Content-Type": "application/json"},
        )
        err_ok_false.json.return_value = {"ok": False, "error": "Recipient opted out"}

        malformed_json = MagicMock(
            status_code=200,
            text="{not-valid-json",
            headers={"Content-Type": "application/json"},
        )
        malformed_json.json.side_effect = ValueError("Expecting property name")

        # 1. Step A: Assign Tech 1 (SENT)
        mock_post.return_value = ok_json
        r_a1 = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": str(self.emp_tech1_id)},
            headers=headers,
        ).get_json()
        self.assertEqual(mock_post.call_count, 1)
        self.assertEqual(r_a1["workflow"]["whatsapp_log"]["status"], "SENT")

        # 2. Step B: Reassign to Tech 2 with explicit HTTP 200 status="error" -> FAILED for Tech 2
        mock_post.return_value = err_status_200
        r_b = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": str(self.emp_tech2_id)},
            headers=headers,
        ).get_json()
        self.assertEqual(mock_post.call_count, 2)
        self.assertEqual(r_b["tone"], "warning")
        self.assertEqual(r_b["workflow"]["whatsapp_log"]["status"], "FAILED")
        self.assertIn("Invalid template parameter", r_b["workflow"]["whatsapp_log"]["error_message"])

        # 3. Step A again (A -> B -> A within 5 min with SAME details!) -> MUST NOT be suppressed!
        mock_post.return_value = ok_json
        r_a2 = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": str(self.emp_tech1_id)},
            headers=headers,
        ).get_json()
        self.assertEqual(mock_post.call_count, 3)
        self.assertEqual(r_a2["tone"], "success")
        self.assertEqual(r_a2["workflow"]["whatsapp_log"]["status"], "SENT")
        self.assertEqual(r_a2["workflow"]["whatsapp_log"]["recipient_name"], "Ramesh Tech")

        # 4. Unassign technician -> UI hides stale status/retry card while preserving DB logs
        r_unassign = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": ""},
            headers=headers,
        ).get_json()
        self.assertEqual(mock_post.call_count, 3)
        self.assertIsNone(r_unassign["workflow"]["whatsapp_log"])
        self.assertNotIn("wm-delivery-status", r_unassign["html"])
        self.assertEqual(WhatsAppNotificationLog.query.filter_by(lead_id=lead.id).count(), 3)

        # 5. HTTP 200 ok=false and malformed JSON both fail cleanly and record FAILED
        mock_post.return_value = err_ok_false
        r_bad1 = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": str(self.emp_tech2_id)},
            headers=headers,
        ).get_json()
        self.assertEqual(r_bad1["workflow"]["whatsapp_log"]["status"], "FAILED")
        self.assertEqual(r_bad1["tone"], "warning")

        mock_post.return_value = malformed_json
        r_bad2 = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": str(self.emp_tech1_id)},
            headers=headers,
        ).get_json()
        self.assertEqual(r_bad2["workflow"]["whatsapp_log"]["status"], "FAILED")
        self.assertIn("malformed JSON", r_bad2["workflow"]["whatsapp_log"]["error_message"])

        # 6. Active RETRY_IN_PROGRESS lease protects against concurrent/double-submit retry
        bad2_id = r_bad2["workflow"]["whatsapp_log"]["id"]
        row_obj = db.session.get(WhatsAppNotificationLog, bad2_id)
        row_obj.status = "RETRY_IN_PROGRESS"
        row_obj.retry_claimed_at = datetime.utcnow()
        row_obj.retry_lease_expires_at = datetime.utcnow() + timedelta(seconds=45)
        db.session.commit()
        calls_locked = mock_post.call_count
        dbl = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(bad2_id)},
            headers=headers,
        )
        self.assertEqual(dbl.status_code, 400)
        self.assertIn("already in progress", dbl.get_json()["message"])
        self.assertEqual(mock_post.call_count, calls_locked)

        wf_html_active = admin_client.get(f"/leads/{lead.id}/workflow").get_data(as_text=True)
        self.assertIn("Retry In Progress", wf_html_active)
        self.assertNotIn("Recover &amp; Retry", wf_html_active)

    @patch("services.whatsmarketing_service.requests.post")
    def test_05_stale_lease_recovery_unknown_reconciliation_and_aba_disabled(self, mock_post):
        from sqlalchemy.exc import OperationalError as SAOperationalError
        from services.whatsmarketing_service import WhatsMarketingService

        admin_client = self._login(self.u_admin1_id)
        admin_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": "https://hooks.whatsmarketing.example/reliability", "is_enabled": "1"},
        )

        lead = Lead(
            name="Lease Recovery Lead",
            phone_number="9855443322",
            city="Surat",
            organization_id=self.org1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(lead)
        db.session.commit()

        dt_str = (datetime.utcnow() + timedelta(days=4)).strftime("%Y-%m-%dT%H:%M")
        base_form = {
            "measurement_scheduled_at": dt_str,
            "measurement_site_address": "Vesu, Surat",
            "measurement_remarks": "Ground + 1st floor",
        }
        headers = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}

        # 1. Timeout produces initial FAILED log, then simulate worker crash leaving expired RETRY_IN_PROGRESS
        mock_post.side_effect = requests.exceptions.Timeout("read timed out")
        r_init = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": str(self.emp_tech1_id)},
            headers=headers,
        ).get_json()
        abandoned_id = r_init["workflow"]["whatsapp_log"]["id"]
        abandoned = db.session.get(WhatsAppNotificationLog, abandoned_id)
        abandoned.status = "RETRY_IN_PROGRESS"
        abandoned.retry_claimed_at = datetime.utcnow() - timedelta(minutes=2)
        abandoned.retry_lease_expires_at = datetime.utcnow() - timedelta(seconds=15)
        abandoned.retry_claim_token = "dead-worker-token"
        db.session.commit()

        wf_html_stale = admin_client.get(f"/leads/{lead.id}/workflow").get_data(as_text=True)
        self.assertIn("Recovery Required", wf_html_stale)
        self.assertIn("Recover &amp; Retry WhatsApp", wf_html_stale)

        # Recover expired claim cleanly -> HTTP succeeds -> SENT
        ok_resp = MagicMock(status_code=200, text='{"success": true}', headers={"Content-Type": "application/json"})
        ok_resp.json.return_value = {"success": True}
        mock_post.side_effect = None
        mock_post.return_value = ok_resp

        rec_res = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(abandoned_id)},
            headers=headers,
        ).get_json()
        self.assertTrue(rec_res["success"])
        self.assertEqual(rec_res["workflow"]["whatsapp_log"]["status"], "SENT")

        # 2. A -> B (while WhatsMarketing DISABLED) -> A (re-enabled) MUST NOT be suppressed!
        admin_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": "", "is_enabled": "0"},
        )
        r_b_disabled = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": str(self.emp_tech2_id)},
            headers=headers,
        ).get_json()
        # Tech B has no stale Tech A banner
        self.assertIsNone(r_b_disabled["workflow"]["whatsapp_log"])

        admin_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": "", "is_enabled": "1"},
        )
        calls_before_aba = mock_post.call_count
        r_a_again = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": str(self.emp_tech1_id)},
            headers=headers,
        ).get_json()
        self.assertEqual(mock_post.call_count, calls_before_aba + 1)
        self.assertEqual(r_a_again["workflow"]["whatsapp_log"]["status"], "SENT")
        self.assertEqual(r_a_again["workflow"]["whatsapp_log"]["event_type"], "REASSIGNMENT")

        # 3. External HTTP 200 succeeded, followed by DB commit failure -> UNKNOWN (no automatic resend!)
        lead2 = Lead(
            name="Unknown State Lead",
            phone_number="9844332211",
            city="Vadodara",
            organization_id=self.org1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(lead2)
        db.session.commit()

        mock_post.side_effect = requests.exceptions.ConnectionError("initial offline")
        r_fail2 = admin_client.post(
            f"/leads/{lead2.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": str(self.emp_tech1_id)},
            headers=headers,
        ).get_json()
        unk_log_id = r_fail2["workflow"]["whatsapp_log"]["id"]

        mock_post.side_effect = None
        mock_post.return_value = ok_resp
        real_commit = db.session.commit
        commit_counter = {"n": 0}

        def fail_second_commit():
            commit_counter["n"] += 1
            if commit_counter["n"] == 2:
                raise SAOperationalError("UPDATE", {}, Exception("simulated commit failure after HTTP 200"))
            return real_commit()

        with patch.object(db.session, "commit", side_effect=fail_second_commit):
            unk_res = admin_client.post(
                f"/leads/{lead2.id}/workflow/measurement/whatsapp-retry",
                data={"log_id": str(unk_log_id)},
                headers=headers,
            )
        self.assertEqual(unk_res.status_code, 200)
        unk_json = unk_res.get_json()
        self.assertFalse(unk_json["success"])
        self.assertEqual(unk_json["tone"], "warning")
        self.assertEqual(unk_json["workflow"]["whatsapp_log"]["status"], "UNKNOWN")
        self.assertIn("Delivery Unconfirmed (UNKNOWN)", unk_json["html"])
        self.assertIn("Confirm Sent", unk_json["html"])
        self.assertIn("Mark Not Received", unk_json["html"])

        # Attempting automatic/manual /whatsapp-retry while UNKNOWN MUST NOT fire HTTP call!
        calls_unknown = mock_post.call_count
        blocked_retry = admin_client.post(
            f"/leads/{lead2.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(unk_log_id)},
            headers=headers,
        )
        self.assertEqual(blocked_retry.status_code, 400)
        self.assertIn("UNKNOWN", blocked_retry.get_json()["message"])
        self.assertEqual(mock_post.call_count, calls_unknown)

        # Manual reconciliation CONFIRM_FAILED unlocks Retry WhatsApp cleanly, then CONFIRM_SENT completes
        rec_fail = admin_client.post(
            f"/leads/{lead2.id}/workflow/measurement/whatsapp-reconcile",
            data={"log_id": str(unk_log_id), "resolution": "CONFIRM_FAILED", "note": "Checked panel: not delivered"},
            headers=headers,
        ).get_json()
        self.assertTrue(rec_fail["success"])
        self.assertEqual(rec_fail["workflow"]["whatsapp_log"]["status"], "FAILED")
        self.assertIn("Retry WhatsApp", rec_fail["html"])

        # Retry now succeeds
        final_ok = admin_client.post(
            f"/leads/{lead2.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(unk_log_id)},
            headers=headers,
        ).get_json()
        self.assertTrue(final_ok["success"])
        self.assertEqual(final_ok["workflow"]["whatsapp_log"]["status"], "SENT")

        # Also test CONFIRM_SENT reconciliation path directly
        unk_row2 = WhatsAppNotificationLog(
            organization_id=self.org1_id,
            lead_id=lead2.id,
            employee_id=self.emp_tech1_id,
            recipient_phone="919822200001",
            event_type="MANUAL_RETRY",
            status="UNKNOWN",
            http_status=200,
            assignment_generation=1,
            retry_count=1,
        )
        db.session.add(unk_row2)
        db.session.commit()
        rec_sent = admin_client.post(
            f"/leads/{lead2.id}/workflow/measurement/whatsapp-reconcile",
            data={"log_id": str(unk_row2.id), "resolution": "CONFIRM_SENT", "note": "Confirmed on WhatsMarketing"},
            headers=headers,
        ).get_json()
        self.assertTrue(rec_sent["success"])
        self.assertEqual(rec_sent["workflow"]["whatsapp_log"]["status"], "SENT")
        self.assertEqual(WhatsMarketingService.get_retry_lease_seconds(), 45)

    @patch("services.whatsmarketing_service.requests.post")
    def test_06_lease_validation_reconcile_rbac_note_confirmation_and_superseded_audit(self, mock_post):
        from model import LeadSystemLog
        from services.whatsmarketing_service import WhatsMarketingService

        # 1. Lease validation clamps unsafe low values to min_safe_retry_lease_seconds (27s)
        self.assertEqual(WhatsMarketingService.min_safe_retry_lease_seconds(), 27)
        self.flask_app.config["WHATSMARKETING_RETRY_LEASE_SECONDS"] = 5
        try:
            self.assertEqual(WhatsMarketingService.get_retry_lease_seconds(), 27)
            self.flask_app.config["WHATSMARKETING_RETRY_LEASE_SECONDS"] = 60
            self.assertEqual(WhatsMarketingService.get_retry_lease_seconds(), 60)
        finally:
            self.flask_app.config.pop("WHATSMARKETING_RETRY_LEASE_SECONDS", None)

        # Create lead with UNKNOWN notification + prior error detail
        lead = Lead(
            name="Reconcile RBAC Lead",
            phone_number="9833221100",
            city="Rajkot",
            organization_id=self.org1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(lead)
        db.session.flush()
        wf = LeadWorkflow(
            organization_id=self.org1_id,
            lead_id=lead.id,
            workflow_stage="MEASUREMENT_SCHEDULED",
            sizes_available="NO",
            requirement_uploaded=True,
            measurement_status="SCHEDULED",
            measurement_assigned_to_id=self.emp_tech1_id,
            measurement_scheduled_at=datetime.utcnow() + timedelta(days=2),
            measurement_assignment_version=1,
        )
        unk = WhatsAppNotificationLog(
            organization_id=self.org1_id,
            lead_id=lead.id,
            employee_id=self.emp_tech1_id,
            recipient_phone="919822200001",
            event_type="MANUAL_RETRY",
            status="UNKNOWN",
            http_status=200,
            error_message="Initial Gateway Timeout before DB commit fail",
            assignment_generation=1,
            retry_count=1,
        )
        db.session.add_all([wf, unk])
        db.session.commit()

        headers = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}

        # 2. Employee role blocked (403) and UI hides reconcile controls
        emp_client = self._login(self.u_tech1_id)
        emp_html = emp_client.get(f"/leads/{lead.id}/workflow").get_data(as_text=True)
        self.assertIn("Admin / Manager reconciliation required", emp_html)
        self.assertNotIn("CONFIRM_FAILED", emp_html)
        emp_post = emp_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-reconcile",
            data={"log_id": str(unk.id), "resolution": "CONFIRM_FAILED", "note": "Trying override"},
            headers=headers,
        )
        self.assertEqual(emp_post.status_code, 403)

        # 3. Admin view renders required note + data-confirm on CONFIRM_FAILED; blank note rejected (400)
        admin_client = self._login(self.u_admin1_id)
        admin_html = admin_client.get(f"/leads/{lead.id}/workflow").get_data(as_text=True)
        self.assertIn('name="note"', admin_html)
        self.assertIn("data-confirm=", admin_html)
        self.assertIn('value="CONFIRM_FAILED"', admin_html)

        missing_note = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-reconcile",
            data={"log_id": str(unk.id), "resolution": "CONFIRM_FAILED", "note": "   "},
            headers=headers,
        )
        self.assertEqual(missing_note.status_code, 400)
        self.assertIn("audit note is required", missing_note.get_json()["message"])

        # Valid reconciliation records operator ID, timestamp, note, AND preserves prior error
        ok_rec = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-reconcile",
            data={
                "log_id": str(unk.id),
                "resolution": "CONFIRM_FAILED",
                "note": "Checked WhatsMarketing dashboard: not sent",
            },
            headers=headers,
        )
        self.assertEqual(ok_rec.status_code, 200)
        db.session.refresh(unk)
        self.assertEqual(unk.status, "FAILED")
        self.assertIn(f"Emp#{self.emp_admin1_id}", unk.error_message)
        self.assertIn("Checked WhatsMarketing dashboard: not sent", unk.error_message)
        self.assertIn("Prior: Initial Gateway Timeout before DB commit fail", unk.error_message)

        # 4. Superseded late worker loses retry_claim_token cleanly and logs informational LeadSystemLog
        admin_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": "https://hooks.whatsmarketing.example/superseded-hook", "is_enabled": "1"},
        )

        def hijack_claim_during_http(*args, **kwargs):
            row = db.session.get(WhatsAppNotificationLog, unk.id)
            row.retry_claim_token = "hijacked-by-newer-worker"
            row.status = "RETRIED"
            db.session.commit()
            resp = MagicMock(status_code=200, text="Accepted", headers={"Content-Type": "text/plain"})
            resp.json.side_effect = ValueError("plain")
            return resp

        mock_post.side_effect = hijack_claim_during_http
        late_res = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(unk.id)},
            headers=headers,
        )
        self.assertEqual(late_res.status_code, 400)
        self.assertIn("claim ownership lost", late_res.get_json()["message"])

        db.session.refresh(unk)
        self.assertEqual(unk.status, "RETRIED")
        superseded_log = LeadSystemLog.query.filter_by(
            lead_id=lead.id, event_type="whatsapp_retry_superseded"
        ).first()
        self.assertIsNotNone(superseded_log)
        self.assertNotIn("superseded-hook", superseded_log.message)


if __name__ == "__main__":
    unittest.main()
