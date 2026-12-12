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
    WhatsMarketingWebhookConfig,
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

    def _configure_event_webhook(self, org_id, event_type, url, name=None, is_enabled=True, actor_id=None):
        from services.whatsmarketing_service import WhatsMarketingService

        existing = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=org_id, event_type=event_type
        ).first()
        if existing:
            WhatsMarketingService.update_webhook_config(
                org_id=org_id,
                config_id=existing.id,
                name=name or existing.name,
                event_type=event_type,
                webhook_url_input=url,
                is_enabled=is_enabled,
                actor_id=actor_id,
            )
        else:
            WhatsMarketingService.create_webhook_config(
                org_id=org_id,
                name=name or f"{event_type} Hook",
                event_type=event_type,
                webhook_url=url,
                is_enabled=is_enabled,
                actor_id=actor_id,
            )
        db.session.commit()

    def test_01_org_settings_rbac_and_secret_non_exposure(self):
        secret_hook = "https://hooks.whatsmarketing.example/secret-token-xyz987"
        emp_client = self._login(self.u_tech1_id)
        res_forbidden = emp_client.post(
            "/org/settings/whatsmarketing/webhooks",
            data={
                "name": "Assignment Flow",
                "event_type": "measurement_assignment",
                "webhook_url": secret_hook,
                "is_enabled": "1",
            },
        )
        self.assertEqual(res_forbidden.status_code, 403)

        admin_client = self._login(self.u_admin1_id)
        # Reject invalid URL
        bad_res = admin_client.post(
            "/org/settings/whatsmarketing/webhooks",
            data={
                "name": "Bad Hook",
                "event_type": "measurement_assignment",
                "webhook_url": "not-a-url",
                "is_enabled": "1",
            },
            follow_redirects=True,
        )
        self.assertIn("valid http:// or https://", bad_res.get_data(as_text=True))

        # Legacy endpoint without explicit event_type must NOT silently assign URL
        no_ev_res = admin_client.post(
            "/org/settings/whatsmarketing",
            data={"webhook_url": secret_hook, "is_enabled": "1"},
            follow_redirects=True,
        )
        self.assertIn("select an explicit CRM event type", no_ev_res.get_data(as_text=True))

        # Valid save stores webhook server-side without exposing raw URL in rendered HTML
        ok_res = admin_client.post(
            "/org/settings/whatsmarketing/webhooks",
            data={
                "name": "Assignment Primary Webhook",
                "event_type": "measurement_assignment",
                "webhook_url": secret_hook,
                "is_enabled": "1",
            },
            follow_redirects=True,
        )
        self.assertEqual(ok_res.status_code, 200)
        html = ok_res.get_data(as_text=True)
        self.assertNotIn(secret_hook, html)
        self.assertIn("WhatsMarketing Webhook Management", html)
        self.assertIn("Assignment Primary Webhook", html)
        self.assertIn("Enabled", html)

        # Editing with blank URL & disabling preserves stored URL
        cfg = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=self.org1_id, event_type="measurement_assignment"
        ).first()
        self.assertIsNotNone(cfg)
        edit_res = admin_client.post(
            f"/org/settings/whatsmarketing/webhooks/{cfg.id}/edit",
            data={
                "name": "Assignment Primary Webhook v2",
                "event_type": "measurement_assignment",
                "webhook_url": "",
                "is_enabled": "0",
            },
            follow_redirects=True,
        )
        self.assertEqual(edit_res.status_code, 200)
        db.session.refresh(cfg)
        self.assertEqual(cfg.webhook_url, secret_hook)
        self.assertEqual(cfg.name, "Assignment Primary Webhook v2")
        self.assertFalse(cfg.is_enabled)

    @patch("services.whatsmarketing_service.requests.post")
    def test_02_initial_assignment_reassignment_reschedule_and_duplicate_prevention(self, mock_post):
        admin_client = self._login(self.u_admin1_id)
        assign_hook = "https://hooks.whatsmarketing.example/org1-assign-a1b2"
        resched_hook = "https://hooks.whatsmarketing.example/org1-resched-c3d4"
        self._configure_event_webhook(
            self.org1_id, "measurement_assignment", assign_hook, "Assign Hook", True, self.emp_admin1_id
        )
        self._configure_event_webhook(
            self.org1_id, "measurement_rescheduled", resched_hook, "Reschedule Hook", True, self.emp_admin1_id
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

        # 1. Initial assignment -> 1 POST to assign_hook with exact flat payload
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
        self.assertEqual(mock_post.call_args.args[0], assign_hook)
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
                "portalurl",
            },
        )
        self.assertRegex(payload["portalurl"], r"^[A-Za-z0-9_-]{24,128}$")
        self.assertNotIn("http", payload["portalurl"])
        self.assertNotIn("/measurement-portal/", payload["portalurl"])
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
        self.assertNotIn(assign_hook, j1["html"])
        self.assertNotIn(resched_hook, j1["html"])
        self.assertNotIn(assign_hook, json.dumps(j1))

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

        # 3. Reschedule same technician (time changed) -> measurement_rescheduled fires ONLY to resched_hook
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
        self.assertEqual(mock_post.call_args.args[0], resched_hook)
        self.assertNotIn("portalurl", mock_post.call_args.kwargs["json"])
        latest_resched = (
            WhatsAppNotificationLog.query.filter_by(lead_id=lead.id)
            .order_by(WhatsAppNotificationLog.id.desc())
            .first()
        )
        self.assertEqual(latest_resched.event_type, "measurement_rescheduled")

        # 4. Reassign to Technician 2 -> measurement_assignment fires ONLY to assign_hook with new phone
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
        self.assertEqual(mock_post.call_args.args[0], assign_hook)
        self.assertEqual(mock_post.call_args.kwargs["json"]["technicianphone"], "919833300002")
        latest_reassign = (
            WhatsAppNotificationLog.query.filter_by(lead_id=lead.id)
            .order_by(WhatsAppNotificationLog.id.desc())
            .first()
        )
        self.assertEqual(latest_reassign.event_type, "measurement_assignment")

    @patch("services.whatsmarketing_service.requests.post")
    def test_03_timeout_http_failure_no_rollback_and_manual_retry_plus_tenant_isolation(self, mock_post):
        admin_client = self._login(self.u_admin1_id)
        self._configure_event_webhook(
            self.org1_id,
            "measurement_assignment",
            "https://hooks.whatsmarketing.example/retry-test",
            "Retry Assignment Hook",
            True,
            self.emp_admin1_id,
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
        self._configure_event_webhook(
            self.org1_id,
            "measurement_assignment",
            "https://hooks.whatsmarketing.example/hardening",
            "Hardening Hook",
            True,
            self.emp_admin1_id,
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
        self._configure_event_webhook(
            self.org1_id,
            "measurement_assignment",
            "https://hooks.whatsmarketing.example/reliability",
            "Reliability Hook",
            True,
            self.emp_admin1_id,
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
        cfg_a = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=self.org1_id, event_type="measurement_assignment"
        ).first()
        admin_client.post(
            f"/org/settings/whatsmarketing/webhooks/{cfg_a.id}/toggle",
            data={"is_enabled": "0"},
        )
        r_b_disabled = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": str(self.emp_tech2_id)},
            headers=headers,
        ).get_json()
        # Tech B has no stale Tech A banner
        self.assertIsNone(r_b_disabled["workflow"]["whatsapp_log"])

        admin_client.post(
            f"/org/settings/whatsmarketing/webhooks/{cfg_a.id}/toggle",
            data={"is_enabled": "1"},
        )
        calls_before_aba = mock_post.call_count
        r_a_again = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={**base_form, "measurement_assigned_to_id": str(self.emp_tech1_id)},
            headers=headers,
        ).get_json()
        self.assertEqual(mock_post.call_count, calls_before_aba + 1)
        self.assertEqual(r_a_again["workflow"]["whatsapp_log"]["status"], "SENT")
        self.assertEqual(r_a_again["workflow"]["whatsapp_log"]["event_type"], "measurement_assignment")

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
        self._configure_event_webhook(
            self.org1_id,
            "measurement_assignment",
            "https://hooks.whatsmarketing.example/superseded-hook",
            "Superseded Hook",
            True,
            self.emp_admin1_id,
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

    def test_07_multi_webhook_crud_isolation_verify_and_history_preservation(self):
        admin_client = self._login(self.u_admin1_id)

        # Clear existing configs for org1 first so CRUD assertions start clean
        WhatsMarketingWebhookConfig.query.filter_by(organization_id=self.org1_id).delete()
        db.session.commit()

        urls = {
            "measurement_assignment": "https://hooks.whatsmarketing.example/crud-assign-secret-111",
            "measurement_rescheduled": "https://hooks.whatsmarketing.example/crud-resched-secret-222",
            "measurement_cancelled": "https://hooks.whatsmarketing.example/crud-cancel-secret-333",
            "measurement_completed": "https://hooks.whatsmarketing.example/crud-done-secret-444",
        }
        names = {
            "measurement_assignment": "Flow A: Technician Assign",
            "measurement_rescheduled": "Flow B: Visit Reschedule",
            "measurement_cancelled": "Flow C: Visit Cancelled",
            "measurement_completed": "Flow D: Visit Completed",
        }

        for ev, url in urls.items():
            res = admin_client.post(
                "/org/settings/whatsmarketing/webhooks",
                data={"name": names[ev], "event_type": ev, "webhook_url": url, "is_enabled": "1"},
                follow_redirects=True,
            )
            self.assertEqual(res.status_code, 200)
            html = res.get_data(as_text=True)
            self.assertIn(names[ev], html)
            self.assertNotIn(url, html)

        # Duplicate event config rejected cleanly
        dup_res = admin_client.post(
            "/org/settings/whatsmarketing/webhooks",
            data={
                "name": "Duplicate Assign",
                "event_type": "measurement_assignment",
                "webhook_url": "https://hooks.whatsmarketing.example/another-url",
                "is_enabled": "1",
            },
            follow_redirects=True,
        )
        self.assertIn("already exists", dup_res.get_data(as_text=True))

        # Org 1 has 4 configs; Org 2 admin cannot see or mutate Org 1 configs
        cfgs = WhatsMarketingWebhookConfig.query.filter_by(organization_id=self.org1_id).all()
        self.assertEqual(len(cfgs), 4)
        cfg_cancel = next(c for c in cfgs if c.event_type == "measurement_cancelled")

        # Foreign admin gets rejected on edit / toggle / verify / delete and never sees Org 1 names
        foreign_client = self._login(self.u_admin2_id)
        foreign_settings_html = foreign_client.get("/org/settings").get_data(as_text=True)
        self.assertNotIn("Flow A: Technician Assign", foreign_settings_html)
        for endpoint in (
            f"/org/settings/whatsmarketing/webhooks/{cfg_cancel.id}/toggle",
            f"/org/settings/whatsmarketing/webhooks/{cfg_cancel.id}/verify",
            f"/org/settings/whatsmarketing/webhooks/{cfg_cancel.id}/delete",
        ):
            r = foreign_client.post(endpoint, follow_redirects=True)
            self.assertIn("not found", r.get_data(as_text=True).lower())

        # Employee gets 403 on management routes
        emp_client = self._login(self.u_tech1_id)
        for endpoint in (
            f"/org/settings/whatsmarketing/webhooks/{cfg_cancel.id}/toggle",
            f"/org/settings/whatsmarketing/webhooks/{cfg_cancel.id}/verify",
            f"/org/settings/whatsmarketing/webhooks/{cfg_cancel.id}/delete",
        ):
            self.assertEqual(emp_client.post(endpoint).status_code, 403)

        # Independent toggle disables ONLY measurement_cancelled
        admin_client = self._login(self.u_admin1_id)
        admin_client.post(
            f"/org/settings/whatsmarketing/webhooks/{cfg_cancel.id}/toggle",
            data={"is_enabled": "0"},
        )
        db.session.refresh(cfg_cancel)
        self.assertFalse(cfg_cancel.is_enabled)
        cfg_assign = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=self.org1_id, event_type="measurement_assignment"
        ).first()
        self.assertTrue(cfg_assign.is_enabled)

        # Safe verify passes without firing HTTP
        with patch("services.whatsmarketing_service.requests.post") as mock_http:
            ver = admin_client.post(
                f"/org/settings/whatsmarketing/webhooks/{cfg_assign.id}/verify",
                follow_redirects=True,
            )
            self.assertEqual(mock_http.call_count, 0)
            ver_html = ver.get_data(as_text=True)
            self.assertIn("Safe check passed", ver_html)
            self.assertNotIn(urls["measurement_assignment"], ver_html)

        # Deleting a webhook preserves linked historical logs cleanly (sets webhook_config_id = None)
        hist_lead = Lead(
            name="History Preservation Lead",
            phone_number="9812345678",
            organization_id=self.org1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(hist_lead)
        db.session.flush()
        hist_log = WhatsAppNotificationLog(
            organization_id=self.org1_id,
            lead_id=hist_lead.id,
            employee_id=self.emp_tech1_id,
            webhook_config_id=cfg_cancel.id,
            recipient_phone="919822200001",
            event_type="measurement_cancelled",
            status="SENT",
            sent_at=datetime.utcnow(),
        )
        db.session.add(hist_log)
        db.session.commit()
        hist_log_id = hist_log.id

        del_res = admin_client.post(
            f"/org/settings/whatsmarketing/webhooks/{cfg_cancel.id}/delete",
            follow_redirects=True,
        )
        self.assertIn("removed", del_res.get_data(as_text=True))
        self.assertIsNone(db.session.get(WhatsMarketingWebhookConfig, cfg_cancel.id))
        preserved = db.session.get(WhatsAppNotificationLog, hist_log_id)
        self.assertIsNotNone(preserved)
        self.assertIsNone(preserved.webhook_config_id)
        self.assertEqual(preserved.status, "SENT")

    @patch("services.whatsmarketing_service.requests.post")
    def test_08_event_specific_dispatch_cancellation_completion_and_no_fallback(self, mock_post):
        admin_client = self._login(self.u_admin1_id)
        hook_a = "https://hooks.whatsmarketing.example/evt-assign-A"
        hook_b = "https://hooks.whatsmarketing.example/evt-resched-B"
        hook_c = "https://hooks.whatsmarketing.example/evt-cancel-C"
        hook_d = "https://hooks.whatsmarketing.example/evt-complete-D"

        self._configure_event_webhook(self.org1_id, "measurement_assignment", hook_a, "Hook A", True, self.emp_admin1_id)
        self._configure_event_webhook(self.org1_id, "measurement_rescheduled", hook_b, "Hook B", True, self.emp_admin1_id)
        self._configure_event_webhook(self.org1_id, "measurement_cancelled", hook_c, "Hook C", True, self.emp_admin1_id)
        self._configure_event_webhook(self.org1_id, "measurement_completed", hook_d, "Hook D", True, self.emp_admin1_id)

        ok_resp = MagicMock(status_code=200, text='{"ok": true}', headers={"Content-Type": "application/json"})
        ok_resp.json.return_value = {"ok": True}
        mock_post.return_value = ok_resp

        lead = Lead(
            name="All Events Multi-Hook Lead",
            phone_number="9890011223",
            city="Surat",
            address="Adajan",
            organization_id=self.org1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(lead)
        db.session.commit()

        headers = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}

        # Unrelated lead updates must NEVER fire WhatsMarketing webhooks
        admin_client.post(f"/leads/{lead.id}/workflow/requirements", data={"requirement_summary": "10mm clear"})
        admin_client.post(
            f"/edit-lead/{lead.id}",
            data={
                "name": lead.name,
                "phone": lead.phone_number,
                "city": "Surat",
                "source": "Other",
                "status": "Active",
                "assigned_to": str(self.emp_admin1_id),
            },
        )
        self.assertEqual(mock_post.call_count, 0)

        # 1. Assign Tech 1 -> dispatches ONLY to Hook A
        dt1 = (datetime.utcnow() + timedelta(days=2)).replace(second=0, microsecond=0)
        res_a = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech1_id),
                "measurement_scheduled_at": dt1.strftime("%Y-%m-%dT%H:%M"),
                "measurement_site_address": "Adajan Cross Road",
                "measurement_remarks": "Morning slot",
            },
            headers=headers,
        ).get_json()
        self.assertEqual(mock_post.call_count, 1)
        self.assertEqual(mock_post.call_args.args[0], hook_a)
        self.assertEqual(res_a["workflow"]["whatsapp_log"]["canonical_event_type"], "measurement_assignment")

        # 2. Reschedule same tech -> dispatches ONLY to Hook B
        dt2 = dt1 + timedelta(hours=2)
        res_b = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech1_id),
                "measurement_scheduled_at": dt2.strftime("%Y-%m-%dT%H:%M"),
                "measurement_site_address": "Adajan Cross Road",
                "measurement_remarks": "Afternoon slot",
            },
            headers=headers,
        ).get_json()
        self.assertEqual(mock_post.call_count, 2)
        self.assertEqual(mock_post.call_args.args[0], hook_b)
        self.assertEqual(res_b["workflow"]["whatsapp_log"]["canonical_event_type"], "measurement_rescheduled")

        # 3. Cancel scheduled measurement (simulate timeout on Hook C -> CRM still cancels cleanly, then Retry hits Hook C ONLY!)
        mock_post.side_effect = requests.exceptions.Timeout("gateway timeout")
        res_c = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/cancel",
            data={"cancellation_reason": "Client postponed measurement visit"},
            headers=headers,
        ).get_json()
        self.assertTrue(res_c["success"])
        self.assertEqual(res_c["tone"], "warning")
        self.assertEqual(res_c["workflow"]["measurement_status"], "CANCELLED")
        self.assertEqual(res_c["workflow"]["whatsapp_log"]["canonical_event_type"], "measurement_cancelled")
        self.assertEqual(mock_post.call_count, 3)
        self.assertEqual(mock_post.call_args.args[0], hook_c)

        # Retrying failed cancellation log MUST route strictly to Hook C!
        mock_post.side_effect = None
        mock_post.return_value = ok_resp
        cancel_log_id = res_c["workflow"]["whatsapp_log"]["id"]
        res_c_retry = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(cancel_log_id)},
            headers=headers,
        ).get_json()
        self.assertTrue(res_c_retry["success"])
        self.assertEqual(mock_post.call_count, 4)
        self.assertEqual(mock_post.call_args.args[0], hook_c)

        # 4. Re-schedule same tech after cancellation -> increments generation & fires Hook A (NOT Hook B or C)
        dt3 = dt2 + timedelta(days=1)
        res_re = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech1_id),
                "measurement_scheduled_at": dt3.strftime("%Y-%m-%dT%H:%M"),
                "measurement_site_address": "Adajan Cross Road",
                "measurement_remarks": "Confirmed slot",
            },
            headers=headers,
        ).get_json()
        self.assertEqual(mock_post.call_count, 5)
        self.assertEqual(mock_post.call_args.args[0], hook_a)
        self.assertEqual(res_re["workflow"]["whatsapp_log"]["canonical_event_type"], "measurement_assignment")

        # 5. Complete measurement -> dispatches ONLY to Hook D & unlocks Size Upload
        res_d = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/complete",
            data={"measurement_remarks": "All openings measured"},
            headers=headers,
        ).get_json()
        self.assertTrue(res_d["success"])
        self.assertIn('id="box-size-upload"', res_d["html"])
        self.assertEqual(mock_post.call_count, 6)
        self.assertEqual(mock_post.call_args.args[0], hook_d)
        self.assertEqual(res_d["workflow"]["whatsapp_log"]["canonical_event_type"], "measurement_completed")

        # Re-submitting completion while already COMPLETED must NOT send a duplicate completion alert
        admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/complete",
            data={"measurement_remarks": "Duplicate click"},
            headers=headers,
        )
        self.assertEqual(mock_post.call_count, 6)

        # 6. Disabled or missing webhook MUST skip cleanly with NO fallback to Hook A/B/D
        cfg_c = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=self.org1_id, event_type="measurement_cancelled"
        ).first()
        cfg_c.is_enabled = False
        db.session.commit()

        lead2 = Lead(
            name="Sizes Flip Cancel Test",
            phone_number="9890011999",
            organization_id=self.org1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(lead2)
        db.session.commit()
        admin_client.post(
            f"/leads/{lead2.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech1_id),
                "measurement_scheduled_at": dt3.strftime("%Y-%m-%dT%H:%M"),
            },
            headers=headers,
        )
        self.assertEqual(mock_post.call_count, 7)  # Hook A fired on assignment

        # Flipping Sizes Available = YES triggers measurement_cancelled -> skipped since Hook C is disabled!
        res_flip_disabled = admin_client.post(
            f"/leads/{lead2.id}/workflow/sizes-available",
            data={"sizes_available": "YES"},
            headers=headers,
        ).get_json()
        self.assertTrue(res_flip_disabled["success"])
        self.assertEqual(mock_post.call_count, 7)

        # Re-enable Hook C and verify Sizes Available NO -> schedule -> YES triggers Hook C cleanly!
        cfg_c.is_enabled = True
        db.session.commit()
        admin_client.post(f"/leads/{lead2.id}/workflow/sizes-available", data={"sizes_available": "NO"}, headers=headers)
        admin_client.post(
            f"/leads/{lead2.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech1_id),
                "measurement_scheduled_at": dt3.strftime("%Y-%m-%dT%H:%M"),
            },
            headers=headers,
        )
        self.assertEqual(mock_post.call_count, 8)  # Hook A on new assignment after NOT_REQUIRED

        res_flip_enabled = admin_client.post(
            f"/leads/{lead2.id}/workflow/sizes-available",
            data={"sizes_available": "YES"},
            headers=headers,
        ).get_json()
        self.assertTrue(res_flip_enabled["success"])
        self.assertEqual(mock_post.call_count, 9)
        self.assertEqual(mock_post.call_args.args[0], hook_c)

        # Verify Organization Settings table renders delivery telemetry without exposing any raw URLs
        settings_html = admin_client.get("/org/settings").get_data(as_text=True)
        for u in (hook_a, hook_b, hook_c, hook_d):
            self.assertNotIn(u, settings_html)
        self.assertIn("SENT", settings_html)

    def test_09_ssrf_dns_rebinding_redirects_and_zero_url_leakage(self):
        from services.whatsmarketing_service import WhatsMarketingService

        admin_client = self._login(self.u_admin1_id)

        blocked_urls = [
            "http://localhost/webhook",
            "http://127.0.0.1:8080/hook",
            "http://10.0.0.12/internal",
            "http://172.16.5.4/internal",
            "http://192.168.1.50/admin",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/loopback",
            "http://2130706433/decimal-loopback",
            "http://0x7f000001/hex-loopback",
            "http://service.internal/webhook",
            "http://printer.local/webhook",
            "https://user:pass@hooks.whatsmarketing.example/creds",
            "https://hooks.whatsmarketing.example:3306/mysql-port",
            "file:///etc/passwd",
            "javascript:alert(1)",
        ]
        for bad_url in blocked_urls:
            with self.assertRaises(ValueError) as ctx:
                WhatsMarketingService.validate_webhook_url(bad_url)
            self.assertNotIn(bad_url, str(ctx.exception))

        # Test DNS resolution SSRF blocking at save time AND DNS-rebinding at dispatch time
        with patch("services.whatsmarketing_service.socket.getaddrinfo") as mock_dns:
            mock_dns.return_value = [
                (2, 1, 6, "", ("127.0.0.1", 443)),
            ]
            with self.assertRaises(ValueError):
                WhatsMarketingService.validate_webhook_url("https://rebind.whatsmarketing.example/hook")

        # Save a valid public config, then simulate DNS rebinding to private IP at dispatch time
        secret_rebind_url = "https://rebind-test.whatsmarketing.example/secret-path-999"
        self._configure_event_webhook(
            self.org1_id,
            "measurement_completed",
            secret_rebind_url,
            "Rebind Test Hook",
            True,
            self.emp_admin1_id,
        )
        with patch("services.whatsmarketing_service.socket.getaddrinfo") as mock_dns, patch(
            "services.whatsmarketing_service.requests.post"
        ) as mock_http:
            mock_dns.return_value = [(2, 1, 6, "", ("169.254.169.254", 443))]
            res = WhatsMarketingService._post_webhook(secret_rebind_url, {"test": "1"})
            self.assertFalse(res["ok"])
            self.assertIn("private", res["error_message"].lower())
            self.assertNotIn(secret_rebind_url, res["error_message"])
            self.assertEqual(mock_http.call_count, 0)

        # Redirect blocking (302 Location -> internal IP) must be blocked and URL sanitized from body
        with patch("services.whatsmarketing_service.socket.getaddrinfo") as mock_dns, patch(
            "services.whatsmarketing_service.requests.post"
        ) as mock_http:
            mock_dns.return_value = [(2, 1, 6, "", ("93.184.216.34", 443))]
            redir_resp = MagicMock(
                status_code=302,
                text=f"Redirecting from {secret_rebind_url} to http://127.0.0.1/",
                headers={"Content-Type": "text/plain"},
            )
            mock_http.return_value = redir_resp
            res_redir = WhatsMarketingService._post_webhook(secret_rebind_url, {"test": "1"})
            self.assertFalse(res_redir["ok"])
            self.assertIn("redirects are blocked", res_redir["error_message"].lower())
            self.assertTrue(mock_http.call_args.kwargs.get("allow_redirects") is False)
            self.assertNotIn(secret_rebind_url, res_redir["response_body"])

        # Repr must never leak URL
        cfg = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=self.org1_id, event_type="measurement_completed"
        ).first()
        self.assertNotIn(secret_rebind_url, repr(cfg))

        # Log messages must never contain raw URL on dispatch failure
        lead = Lead(
            name="No URL In Logs Lead",
            phone_number="9800011223",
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
            measurement_assignment_version=1,
        )
        db.session.add(wf)
        db.session.commit()

        ok_resp = MagicMock(status_code=200, text="OK", headers={"Content-Type": "text/plain"})
        ok_resp.json.side_effect = ValueError("plain")
        with patch("services.whatsmarketing_service.socket.getaddrinfo") as mock_dns, patch(
            "services.whatsmarketing_service.requests.post", return_value=ok_resp
        ), self.assertLogs("services.whatsmarketing_service", level="DEBUG") as cm:
            mock_dns.return_value = [(2, 1, 6, "", ("93.184.216.34", 443))]
            WhatsMarketingService.send_measurement_notification(
                self.org1_id, lead, wf, "measurement_completed", actor_id=self.emp_admin1_id
            )
            WhatsMarketingService.send_measurement_notification(
                self.org1_id, lead, wf, "measurement_completed", actor_id=self.emp_admin1_id
            )
            for log_line in cm.output:
                self.assertNotIn(secret_rebind_url, log_line)

        # Settings HTML never leaks raw URL
        html = admin_client.get("/org/settings").get_data(as_text=True)
        self.assertNotIn(secret_rebind_url, html)

    def test_10_legacy_migration_safety_and_alembic_upgrade_downgrade(self):
        import importlib.util
        import sqlite3
        from sqlalchemy import create_engine, text
        from alembic.migration import MigrationContext
        from alembic.operations import Operations

        # 1. Test Admin confirmation UI for ambiguous legacy settings
        admin_client = self._login(self.u_admin2_id)
        legacy_secret = "https://hooks.whatsmarketing.example/legacy-org2-ambiguous-777"
        legacy_row = WhatsMarketingSettings(
            organization_id=self.org2_id,
            webhook_url=legacy_secret,
            is_enabled=True,
            migration_status="PENDING_CONFIRMATION",
            updated_by_id=self.emp_admin2_id,
        )
        db.session.add(legacy_row)
        db.session.commit()

        page = admin_client.get("/org/settings").get_data(as_text=True)
        self.assertIn("Legacy Single Webhook Detected", page)
        self.assertNotIn(legacy_secret, page)

        # Confirm mapping to measurement_rescheduled cleanly without overwriting
        mig_res = admin_client.post(
            "/org/settings/whatsmarketing/migrate-legacy",
            data={"action": "MIGRATE", "target_event_type": "measurement_rescheduled"},
            follow_redirects=True,
        )
        mig_html = mig_res.get_data(as_text=True)
        self.assertEqual(mig_res.status_code, 200)
        self.assertNotIn(legacy_secret, mig_html)
        self.assertNotIn("Legacy Single Webhook Detected", mig_html)
        migrated_cfg = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=self.org2_id, event_type="measurement_rescheduled"
        ).first()
        self.assertIsNotNone(migrated_cfg)
        self.assertEqual(migrated_cfg.webhook_url, legacy_secret)
        self.assertIsNone(
            WhatsMarketingWebhookConfig.query.filter_by(
                organization_id=self.org2_id, event_type="measurement_assignment"
            ).first()
        )

        # 2. Test k6a7b8c9d0e1 upgrade() and downgrade() data-safety logic directly against temp SQLite DB
        mig_path = os.path.abspath(
            os.path.join(
                os.path.dirname(__file__),
                "..",
                "migrations",
                "versions",
                "k6a7b8c9d0e1_add_multi_event_whatsmarketing_webhook_config.py",
            )
        )
        spec = importlib.util.spec_from_file_location("k6_mig", mig_path)
        k6_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(k6_mod)

        eng = create_engine("sqlite:///:memory:")
        with eng.begin() as conn:
            conn.execute(text("CREATE TABLE organization (id INTEGER PRIMARY KEY)"))
            conn.execute(text("CREATE TABLE employee (id INTEGER PRIMARY KEY)"))
            conn.execute(text("CREATE TABLE lead (id INTEGER PRIMARY KEY)"))
            conn.execute(
                text(
                    "CREATE TABLE whatsmarketing_settings ("
                    "id INTEGER PRIMARY KEY, organization_id INTEGER NOT NULL UNIQUE, "
                    "webhook_url TEXT, is_enabled BOOLEAN NOT NULL, updated_by_id INTEGER, "
                    "created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL)"
                )
            )
            conn.execute(
                text(
                    "CREATE TABLE whatsapp_notification_log ("
                    "id INTEGER PRIMARY KEY, organization_id INTEGER NOT NULL, lead_id INTEGER NOT NULL, "
                    "employee_id INTEGER, recipient_phone VARCHAR(30) NOT NULL, "
                    "event_type VARCHAR(50) NOT NULL, payload_json TEXT, status VARCHAR(30) NOT NULL, "
                    "http_status INTEGER, response_body TEXT, error_message TEXT, "
                    "assignment_generation INTEGER NOT NULL, retry_count INTEGER NOT NULL, "
                    "retry_claimed_at DATETIME, retry_lease_expires_at DATETIME, "
                    "retry_claim_token VARCHAR(64), retried_from_id INTEGER, created_by_id INTEGER, "
                    "created_at DATETIME NOT NULL, updated_at DATETIME, sent_at DATETIME)"
                )
            )
            # Org 10: unambiguous assignment-only logs
            conn.execute(text("INSERT INTO organization (id) VALUES (10), (20)"))
            conn.execute(
                text(
                    "INSERT INTO whatsmarketing_settings VALUES "
                    "(1, 10, 'https://hooks.whatsmarketing.example/org10-assign', 1, NULL, '2026-12-01 00:00:00', '2026-12-01 00:00:00'),"
                    "(2, 20, 'https://hooks.whatsmarketing.example/org20-mixed', 1, NULL, '2026-12-01 00:00:00', '2026-12-01 00:00:00')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO whatsapp_notification_log (id, organization_id, lead_id, recipient_phone, event_type, status, assignment_generation, retry_count, created_at) VALUES "
                    "(101, 10, 1, '919800000001', 'INITIAL_ASSIGNMENT', 'SENT', 1, 0, '2026-12-02 00:00:00'),"
                    "(201, 20, 2, '919800000002', 'INITIAL_ASSIGNMENT', 'SENT', 1, 0, '2026-12-02 00:00:00'),"
                    "(202, 20, 2, '919800000002', 'RESCHEDULED', 'SENT', 1, 0, '2026-12-03 00:00:00')"
                )
            )

            ctx = MigrationContext.configure(conn)
            with Operations.context(ctx):
                k6_mod.upgrade()

            org10_cfgs = conn.execute(
                text("SELECT event_type, webhook_url FROM whatsmarketing_webhook_config WHERE organization_id = 10")
            ).fetchall()
            self.assertEqual(len(org10_cfgs), 1)
            self.assertEqual(org10_cfgs[0][0], "measurement_assignment")

            org20_cfgs = conn.execute(
                text("SELECT event_type FROM whatsmarketing_webhook_config WHERE organization_id = 20")
            ).fetchall()
            self.assertEqual(len(org20_cfgs), 0)

            ws20_status = conn.execute(
                text("SELECT migration_status FROM whatsmarketing_settings WHERE organization_id = 20")
            ).scalar()
            self.assertEqual(ws20_status, "PENDING_CONFIRMATION")

            log101_cfg = conn.execute(
                text("SELECT webhook_config_id FROM whatsapp_notification_log WHERE id = 101")
            ).scalar()
            self.assertIsNotNone(log101_cfg)

            # Verify rollback downgrade() removes new schema cleanly while preserving logs & legacy settings
            ctx_down = MigrationContext.configure(conn)
            with Operations.context(ctx_down):
                k6_mod.downgrade()

            remaining_logs = conn.execute(text("SELECT COUNT(*) FROM whatsapp_notification_log")).scalar()
            self.assertEqual(remaining_logs, 3)
            remaining_legacy = conn.execute(text("SELECT COUNT(*) FROM whatsmarketing_settings")).scalar()
            self.assertEqual(remaining_legacy, 2)

    @patch("services.whatsmarketing_service.requests.post")
    def test_11_portal_url_assignment_payload_redaction_retry_and_non_assignment_events(self, mock_post):
        from model import MeasurementPortalToken
        from services.measurement_portal_service import MeasurementPortalService
        from services.whatsmarketing_service import WhatsMarketingService

        admin_client = self._login(self.u_admin1_id)
        for ev, url in (
            ("measurement_assignment", "https://hooks.whatsmarketing.example/p11-assign"),
            ("measurement_rescheduled", "https://hooks.whatsmarketing.example/p11-resched"),
            ("measurement_cancelled", "https://hooks.whatsmarketing.example/p11-cancel"),
            ("measurement_completed", "https://hooks.whatsmarketing.example/p11-done"),
        ):
            self._configure_event_webhook(
                self.org1_id, ev, url, f"P11 {ev}", True, self.emp_admin1_id
            )

        lead = Lead(
            name="Portal Webhook Bridge Lead",
            phone_number="9812345670",
            city="Mumbai",
            address="Juhu Tara Road",
            organization_id=self.org1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(lead)
        db.session.commit()

        headers = {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}
        dt1 = datetime.utcnow() + timedelta(days=2)
        dt1_str = dt1.strftime("%Y-%m-%dT%H:%M")

        # 1. Initial assignment timeout -> sends real portalurl in HTTP call, redacts log payload
        mock_post.side_effect = requests.exceptions.Timeout("connect timed out")
        r_fail = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech1_id),
                "measurement_scheduled_at": dt1_str,
                "measurement_site_address": "Suite 402, Juhu Tara Road",
                "measurement_remarks": "Carry laser distance meter",
            },
            headers=headers,
        ).get_json()
        self.assertTrue(r_fail["success"])
        self.assertEqual(mock_post.call_count, 1)

        sent_payload_1 = mock_post.call_args.kwargs["json"]
        raw_tok_1 = sent_payload_1.get("portalurl", "")
        self.assertRegex(raw_tok_1, r"^[A-Za-z0-9_-]{24,128}$")
        self.assertNotIn("http", raw_tok_1)
        self.assertNotIn("glassentials.in", raw_tok_1)
        self.assertNotIn("/measurement-portal/", raw_tok_1)
        tok_row_1 = MeasurementPortalToken.query.filter_by(
            token_hash=MeasurementPortalService.hash_token(raw_tok_1)
        ).first()
        self.assertIsNotNone(tok_row_1)
        self.assertEqual(tok_row_1.lead_id, lead.id)
        self.assertEqual(tok_row_1.employee_id, self.emp_tech1_id)

        # Persisted notification log MUST NOT contain raw token or complete URL
        failed_log_id = r_fail["workflow"]["whatsapp_log"]["id"]
        failed_log = db.session.get(WhatsAppNotificationLog, failed_log_id)
        self.assertNotIn(raw_tok_1, failed_log.payload_json)
        stored_json_1 = json.loads(failed_log.payload_json)
        self.assertEqual(stored_json_1["portalurl"], WhatsMarketingService.REDACTED_PORTAL_URL)

        # Workflow JSON/HTML must also never leak raw token
        self.assertNotIn(raw_tok_1, r_fail["html"])
        self.assertNotIn(raw_tok_1, json.dumps(r_fail["workflow"]))

        # 2. Retry failed assignment -> rotates fresh token WITHOUT reading logs; sends token-only portalurl
        ok_resp = MagicMock(
            status_code=200,
            text=json.dumps({"ok": True, "echo": f"https://glassentials.in/measurement-portal/{raw_tok_1}"}),
            headers={"Content-Type": "application/json"},
        )
        ok_resp.json.return_value = {"ok": True}
        mock_post.side_effect = None
        mock_post.return_value = ok_resp

        r_retry = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(failed_log_id)},
            headers=headers,
        )
        self.assertEqual(r_retry.status_code, 200)
        self.assertEqual(mock_post.call_count, 2)
        sent_payload_retry = mock_post.call_args.kwargs["json"]
        raw_tok_2 = sent_payload_retry.get("portalurl", "")
        self.assertRegex(raw_tok_2, r"^[A-Za-z0-9_-]{24,128}$")
        self.assertNotIn("http", raw_tok_2)
        self.assertNotIn("glassentials.in", raw_tok_2)
        self.assertNotIn("/measurement-portal/", raw_tok_2)
        self.assertNotEqual(raw_tok_1, raw_tok_2)

        # Old token tok_1 is revoked (410), new token tok_2 opens portal cleanly (200)
        self.assertEqual(self._login_and_get_portal(raw_tok_1).status_code, 410)
        ok_portal = self._login_and_get_portal(raw_tok_2)
        self.assertEqual(ok_portal.status_code, 200)
        self.assertIn("Portal Webhook Bridge Lead", ok_portal.get_data(as_text=True))

        # Retry log payload AND sanitized response body never store raw tokens or full portal URLs
        retry_log = db.session.get(WhatsAppNotificationLog, r_retry.get_json()["workflow"]["whatsapp_log"]["id"])
        self.assertNotIn(raw_tok_2, retry_log.payload_json)
        self.assertNotIn(raw_tok_1, retry_log.response_body or "")
        self.assertEqual(json.loads(retry_log.payload_json)["portalurl"], WhatsMarketingService.REDACTED_PORTAL_URL)

        # 3. Direct duplicate dispatch call for same assignment is still suppressed with redacted payload
        wf = LeadWorkflow.query.filter_by(lead_id=lead.id).first()
        dup_log = WhatsMarketingService.send_measurement_notification(
            org_id=self.org1_id,
            lead=lead,
            wf=wf,
            event_type="measurement_assignment",
            actor_id=self.emp_admin1_id,
        )
        self.assertIsNone(dup_log)
        self.assertEqual(mock_post.call_count, 2)

        # 4. Reassignment dispatch issues fresh token-only portalurl via send_measurement_notification (and even direct uncached fallback)
        admin_client = self._login(self.u_admin1_id)
        admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech2_id),
                "measurement_scheduled_at": dt1_str,
                "measurement_site_address": "Suite 402, Juhu Tara Road",
                "measurement_remarks": "Carry laser distance meter",
            },
            headers=headers,
        )
        self.assertEqual(mock_post.call_count, 3)
        reassigned_tok = mock_post.call_args.kwargs["json"].get("portalurl", "")
        self.assertRegex(reassigned_tok, r"^[A-Za-z0-9_-]{24,128}$")
        self.assertNotIn("http", reassigned_tok)
        self.assertNotIn("/measurement-portal/", reassigned_tok)
        self.assertNotEqual(reassigned_tok, raw_tok_2)
        self.assertEqual(self._login_and_get_portal(reassigned_tok).status_code, 200)

        # 4b. Direct WhatsMarketingService.send_measurement_notification() WITHOUT pre-attached _portal_raw_token
        wf_fresh = LeadWorkflow.query.filter_by(lead_id=lead.id).first()
        wf_fresh.measurement_assignment_version = (wf_fresh.measurement_assignment_version or 1) + 1
        db.session.commit()
        wf_fresh._portal_raw_token = None
        direct_log = WhatsMarketingService.send_measurement_notification(
            org_id=self.org1_id,
            lead=lead,
            wf=wf_fresh,
            event_type="measurement_assignment",
            actor_id=self.emp_admin1_id,
        )
        self.assertIsNotNone(direct_log)
        self.assertEqual(direct_log.status, "SENT")
        self.assertEqual(mock_post.call_count, 4)
        direct_tok = mock_post.call_args.kwargs["json"].get("portalurl", "")
        self.assertRegex(direct_tok, r"^[A-Za-z0-9_-]{24,128}$")
        self.assertNotIn("http", direct_tok)
        self.assertNotIn("/measurement-portal/", direct_tok)
        self.assertNotEqual(direct_tok, reassigned_tok)
        self.assertNotIn(direct_tok, direct_log.payload_json)
        self.assertEqual(json.loads(direct_log.payload_json)["portalurl"], WhatsMarketingService.REDACTED_PORTAL_URL)

        # 5. Reschedule, cancellation & completion payloads MUST NOT contain portalurl
        admin_client = self._login(self.u_admin1_id)
        dt2 = dt1 + timedelta(hours=3)
        r_resched = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech2_id),
                "measurement_scheduled_at": dt2.strftime("%Y-%m-%dT%H:%M"),
                "measurement_site_address": "Suite 402, Juhu Tara Road",
                "measurement_remarks": "Updated time",
            },
            headers=headers,
        )
        self.assertEqual(r_resched.status_code, 200)
        self.assertEqual(mock_post.call_count, 5)
        self.assertNotIn("portalurl", mock_post.call_args.kwargs["json"])

        r_comp = admin_client.post(
            f"/leads/{lead.id}/workflow/measurement/complete",
            data={"measurement_remarks": "Measured completely"},
            headers=headers,
        )
        self.assertEqual(r_comp.status_code, 200)
        self.assertEqual(mock_post.call_count, 6)
        self.assertNotIn("portalurl", mock_post.call_args.kwargs["json"])

        # Lead 2: Cancellation payload has no portalurl, and retrying failed assignment after cancellation is blocked!
        lead2 = Lead(
            name="Stale Assignment Retry Block Lead",
            phone_number="9812345999",
            organization_id=self.org1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(lead2)
        db.session.commit()
        mock_post.side_effect = requests.exceptions.Timeout("assign fail")
        r_l2 = admin_client.post(
            f"/leads/{lead2.id}/workflow/measurement/schedule",
            data={
                "measurement_assigned_to_id": str(self.emp_tech1_id),
                "measurement_scheduled_at": dt1_str,
                "measurement_site_address": "Plot 9",
            },
            headers=headers,
        ).get_json()
        stale_assign_log_id = r_l2["workflow"]["whatsapp_log"]["id"]

        # Simulate failed cancel delivery so NO superseding SENT log exists; verify no portalurl AND stale assignment retry is blocked!
        err_cancel = MagicMock(status_code=500, text="Gateway error", headers={"Content-Type": "text/plain"})
        mock_post.side_effect = None
        mock_post.return_value = err_cancel
        admin_client.post(
            f"/leads/{lead2.id}/workflow/measurement/cancel",
            data={"cancellation_reason": "Client postponed"},
            headers=headers,
        )
        self.assertNotIn("portalurl", mock_post.call_args.kwargs["json"])

        # Attempting to retry stale FAILED assignment log after cancellation MUST fail safely (400) without sending HTTP
        calls_before_stale = mock_post.call_count
        stale_retry = admin_client.post(
            f"/leads/{lead2.id}/workflow/measurement/whatsapp-retry",
            data={"log_id": str(stale_assign_log_id)},
            headers=headers,
        )
        self.assertEqual(stale_retry.status_code, 400)
        self.assertIn("no longer active", stale_retry.get_json()["message"])
        self.assertEqual(mock_post.call_count, calls_before_stale)

    def test_12_measurement_photos_submitted_org_settings_and_isolation(self):
        admin_client = self._login(self.u_admin1_id)

        # Configure assignment webhook separately first
        assign_url = "https://hooks.whatsmarketing.example/assign-keep-separate"
        self._configure_event_webhook(
            self.org1_id,
            "measurement_assignment",
            assign_url,
            "Assign Hook Keep",
            True,
            self.emp_admin1_id,
        )

        # Remove any pre-existing photo submission webhook config
        WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=self.org1_id,
            event_type="measurement_photos_submitted",
        ).delete()
        db.session.commit()

        settings_html = admin_client.get("/org/settings").get_data(as_text=True)
        self.assertIn("Measurement Photo Submission Notification", settings_html)
        self.assertIn("Measurement Photo Submission Webhook URL", settings_html)
        self.assertIn("Enable Measurement Photo Submission Notifications", settings_html)

        # Save dedicated measurement_photos_submitted webhook URL via Org Settings
        photo_hook_url = "https://hooks.whatsmarketing.example/photo-submit-secret-9988"
        save_res = admin_client.post(
            "/org/settings/whatsmarketing",
            data={
                "event_type": "measurement_photos_submitted",
                "webhook_url": photo_hook_url,
                "is_enabled": "1",
            },
            follow_redirects=True,
        )
        self.assertEqual(save_res.status_code, 200)
        saved_html = save_res.get_data(as_text=True)
        self.assertNotIn(photo_hook_url, saved_html)
        self.assertIn("https://••••••••/9988", saved_html)

        # Disabling photo submission webhook does NOT modify measurement_assignment webhook
        toggle_off = admin_client.post(
            "/org/settings/whatsmarketing",
            data={
                "event_type": "measurement_photos_submitted",
                "webhook_url": "",
            },
            follow_redirects=True,
        )
        self.assertEqual(toggle_off.status_code, 200)
        photo_cfg = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=self.org1_id, event_type="measurement_photos_submitted"
        ).first()
        assign_cfg = WhatsMarketingWebhookConfig.query.filter_by(
            organization_id=self.org1_id, event_type="measurement_assignment"
        ).first()
        self.assertIsNotNone(photo_cfg)
        self.assertFalse(photo_cfg.is_enabled)
        self.assertEqual(photo_cfg.webhook_url, photo_hook_url)
        self.assertTrue(assign_cfg.is_enabled)
        self.assertEqual(assign_cfg.webhook_url, assign_url)

        # Non-admin employee cannot change photo submission settings (403)
        emp_client = self._login(self.u_tech1_id)
        self.assertEqual(
            emp_client.post(
                "/org/settings/whatsmarketing",
                data={
                    "event_type": "measurement_photos_submitted",
                    "webhook_url": "https://hooks.whatsmarketing.example/unauth",
                    "is_enabled": "1",
                },
            ).status_code,
            403,
        )

        # Tenant isolation: Org 2 admin never sees Org 1 photo webhook masked hint
        org2_html = self._login(self.u_admin2_id).get("/org/settings").get_data(as_text=True)
        self.assertNotIn("9988", org2_html)
        self.assertNotIn(photo_hook_url, org2_html)

    @patch("services.whatsmarketing_service.requests.post")
    def test_13_measurement_photos_submitted_assigner_dispatch_failures_and_dedup(self, mock_post):
        import io
        import shutil
        import tempfile
        from PIL import Image
        from model import MeasurementPortalToken, MeasurementSubmission
        from services.lead_workflow_service import LeadWorkflowService
        from services.whatsmarketing_service import WhatsMarketingService

        def _png_bytes():
            buf = io.BytesIO()
            Image.new("RGB", (6, 6), (25, 110, 190)).save(buf, format="PNG")
            return buf.getvalue()

        png_data = _png_bytes()
        tmp_dir = tempfile.mkdtemp(prefix="wm_photo_notify_")
        prev_priv = self.flask_app.config.get("PRIVATE_UPLOAD_FOLDER")
        prev_up = self.flask_app.config.get("UPLOAD_FOLDER")
        self.flask_app.config["PRIVATE_UPLOAD_FOLDER"] = tmp_dir
        self.flask_app.config["UPLOAD_FOLDER"] = tmp_dir

        try:
            # Create a Coordinator CRM user distinct from both emp_admin1 (lead.assigned_to) and emp_tech1
            u_coord = User(
                username="wm_coord_assigner",
                email="wm_coord@glass.test",
                phone_number="9855500009",
                password=generate_password_hash("Pass123!"),
                role=UserRole.EMPLOYEE,
                organization_id=self.org1_id,
            )
            db.session.add(u_coord)
            db.session.flush()
            db.session.add(
                OrganizationMember(
                    organization_id=self.org1_id,
                    user_id=u_coord.id,
                    role=OrgMemberRole.MEMBER,
                    status="active",
                )
            )
            emp_coord = Employee(
                user_id=u_coord.id,
                name="Priya Scheduler",
                phone_number="9855500009",
                position="Coordinator",
                organization_id=self.org1_id,
            )
            db.session.add(emp_coord)
            db.session.commit()

            # Reset webhooks for Org 1
            WhatsMarketingWebhookConfig.query.filter_by(organization_id=self.org1_id).delete()
            db.session.commit()

            assign_hook = "https://hooks.whatsmarketing.example/assign-A"
            photo_hook = "https://hooks.whatsmarketing.example/photos-submitted-E"
            self._configure_event_webhook(
                self.org1_id, "measurement_assignment", assign_hook, "Assign Hook", True, self.emp_admin1_id
            )
            self._configure_event_webhook(
                self.org1_id, "measurement_photos_submitted", photo_hook, "Photo Alert Hook", True, self.emp_admin1_id
            )

            mock_ok = MagicMock(status_code=200, text='{"ok": true}', headers={"Content-Type": "application/json"})
            mock_ok.json.return_value = {"ok": True}
            mock_post.return_value = mock_ok

            lead_seq = {"n": 0}

            def _new_scheduled_lead(title, *, assigner_emp_id, lead_owner_id=None, tech_id=None):
                lead_seq["n"] += 1
                lead = Lead(
                    name=title,
                    phone_number=f"98777{10000 + lead_seq['n']:05d}",
                    city="Mumbai",
                    address="Bandra West",
                    organization_id=self.org1_id,
                    assigned_to=lead_owner_id if lead_owner_id is not None else self.emp_admin1_id,
                    created_by=self.emp_admin1_id,
                )
                db.session.add(lead)
                db.session.flush()
                LeadWorkflowService.save_requirements(self.org1_id, lead, "Toughened glass", [], assigner_emp_id)
                sched_str = (datetime.utcnow() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
                wf = LeadWorkflowService.schedule_measurement(
                    org_id=self.org1_id,
                    lead=lead,
                    assignee_id=tech_id or self.emp_tech1_id,
                    scheduled_at_str=sched_str,
                    site_address="Bandra Site",
                    remarks="Measure balcony",
                    actor_id=assigner_emp_id,
                )
                raw_tok = getattr(wf, "_portal_raw_token", None)
                db.session.commit()
                return lead, wf, raw_tok

            # 1. Assigner = emp_coord (NOT emp_admin1 who owns lead, NOT emp_tech1 technician);
            #    failed portal upload must NOT trigger photo alert; valid submission dispatches once!
            lead1, wf1, tok1 = _new_scheduled_lead(
                "Assigner Alert Lead",
                assigner_emp_id=emp_coord.id,
                lead_owner_id=self.emp_admin1_id,
                tech_id=self.emp_tech1_id,
            )

            bad_upload = self._anon_client().post(
                f"/measurement-portal/{tok1}",
                data={"remarks": "Bad extension", "photos": (io.BytesIO(b"<?php echo 1;"), "bad.php", "application/x-php")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(bad_upload.status_code, 400)
            self.assertEqual(mock_post.call_count, 0)

            good_upload = self._anon_client().post(
                f"/measurement-portal/{tok1}",
                data={
                    "remarks": "All 4 panels measured cleanly",
                    "photos": [
                        (io.BytesIO(png_data), "panel1.png", "image/png"),
                        (io.BytesIO(png_data), "panel2.png", "image/png"),
                    ],
                },
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(good_upload.status_code, 200, good_upload.get_data(as_text=True))
            self.assertEqual(mock_post.call_count, 1)
            self.assertEqual(mock_post.call_args.args[0], photo_hook)

            sent_payload = mock_post.call_args.kwargs["json"]
            year = lead1.created_at.year if lead1.created_at else datetime.utcnow().year
            expected_ref = f"GLS-LEAD-{year}-{lead1.id:05d}"
            self.assertEqual(sent_payload["event"], "measurement_photos_submitted")
            self.assertEqual(sent_payload["assignerphone"], "919855500009")
            self.assertNotEqual(sent_payload["assignerphone"], "919822200001")  # Not technician
            self.assertNotEqual(sent_payload["assignerphone"], "919811100001")  # Original scheduler, not lead.assigned_to
            self.assertEqual(sent_payload["assignername"], "Priya Scheduler")
            self.assertEqual(sent_payload["technicianname"], "Ramesh Tech")
            self.assertEqual(sent_payload["customername"], "Assigner Alert Lead")
            self.assertEqual(sent_payload["referencenumber"], expected_ref)
            self.assertEqual(sent_payload["leadid"], expected_ref)
            self.assertEqual(sent_payload["photocount"], "2")
            self.assertIn(f"/leads/{lead1.id}/workflow", sent_payload["leadurl"])
            self.assertNotIn(tok1, sent_payload["leadurl"])

            # 2. Duplicate POST (409) AND repeated direct service call do NOT trigger another WhatsApp send!
            dup_upload = self._anon_client().post(
                f"/measurement-portal/{tok1}",
                data={"remarks": "Retry", "photos": (io.BytesIO(png_data), "dup.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(dup_upload.status_code, 409)
            sub1 = MeasurementSubmission.query.filter_by(lead_id=lead1.id).first()
            dup_res = WhatsMarketingService.send_measurement_photos_submitted_notification(
                self.org1_id, lead1, wf1, sub1
            )
            self.assertIsNone(dup_res)
            self.assertEqual(mock_post.call_count, 1)

            # 3. Disabled notification setting skips dispatch safely while portal submission still succeeds
            self._configure_event_webhook(
                self.org1_id, "measurement_photos_submitted", photo_hook, "Photo Alert Hook", False, self.emp_admin1_id
            )
            lead2, _wf2, tok2 = _new_scheduled_lead("Disabled Hook Lead", assigner_emp_id=emp_coord.id)
            r2 = self._anon_client().post(
                f"/measurement-portal/{tok2}",
                data={"remarks": "Done", "photos": (io.BytesIO(png_data), "p2.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(mock_post.call_count, 1)

            # 4. Missing webhook URL / deleted config handles submission cleanly
            WhatsMarketingWebhookConfig.query.filter_by(
                organization_id=self.org1_id, event_type="measurement_photos_submitted"
            ).delete()
            db.session.commit()
            lead3, _wf3, tok3 = _new_scheduled_lead("Missing Hook Lead", assigner_emp_id=emp_coord.id)
            r3 = self._anon_client().post(
                f"/measurement-portal/{tok3}",
                data={"remarks": "Done", "photos": (io.BytesIO(png_data), "p3.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r3.status_code, 200)
            self.assertEqual(mock_post.call_count, 1)

            # Re-enable webhook for remaining edge cases
            self._configure_event_webhook(
                self.org1_id, "measurement_photos_submitted", photo_hook, "Photo Alert Hook", True, self.emp_admin1_id
            )

            # 5. Missing/invalid assigner phone number -> NO HTTP call, logs FAILED cleanly, submission still 200,
            #    and retry after updating assigner's mobile number succeeds cleanly!
            prev_phone = emp_coord.phone_number
            prev_u_phone = u_coord.phone_number
            try:
                emp_coord.phone_number = "123"
                u_coord.phone_number = None
                db.session.commit()

                lead4, _wf4, tok4 = _new_scheduled_lead("Bad Assigner Phone Lead", assigner_emp_id=emp_coord.id)
                r4 = self._anon_client().post(
                    f"/measurement-portal/{tok4}",
                    data={"remarks": "No phone test", "photos": (io.BytesIO(png_data), "p4.png", "image/png")},
                    content_type="multipart/form-data",
                    headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
                )
                self.assertEqual(r4.status_code, 200)
                self.assertEqual(mock_post.call_count, 1)  # No HTTP call sent
                fail_log = WhatsAppNotificationLog.query.filter_by(
                    lead_id=lead4.id, event_type="measurement_photos_submitted"
                ).first()
                self.assertIsNotNone(fail_log)
                self.assertEqual(fail_log.status, "FAILED")
                self.assertIn("no valid registered mobile number", fail_log.error_message.lower())

                emp_coord.phone_number = "9855500009"
                db.session.commit()
                retried = WhatsMarketingService.retry_notification(
                    self.org1_id, fail_log.id, actor_id=self.emp_admin1_id
                )
                self.assertEqual(retried.status, "SENT")
                self.assertEqual(retried.recipient_phone, "919855500009")
                self.assertEqual(mock_post.call_count, 2)
                self.assertEqual(mock_post.call_args.kwargs["json"]["technicianname"], "Ramesh Tech")
            finally:
                emp_coord.phone_number = prev_phone
                u_coord.phone_number = prev_u_phone
                db.session.commit()

            # 6. Technician must NEVER receive the assigner notification (even if scheduled by technician / matching phone)
            lead5, _wf5, tok5 = _new_scheduled_lead(
                "Self Scheduled Tech Lead",
                assigner_emp_id=self.emp_tech1_id,
                lead_owner_id=self.emp_tech1_id,
                tech_id=self.emp_tech1_id,
            )
            lead5.created_by = self.emp_tech1_id
            db.session.commit()
            r5 = self._anon_client().post(
                f"/measurement-portal/{tok5}",
                data={"remarks": "Tech self scheduled", "photos": (io.BytesIO(png_data), "p5.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r5.status_code, 200)
            self.assertEqual(mock_post.call_count, 2)  # No HTTP request to technician!
            tech_skip_log = WhatsAppNotificationLog.query.filter_by(
                lead_id=lead5.id, event_type="measurement_photos_submitted"
            ).first()
            self.assertIsNotNone(tech_skip_log)
            self.assertEqual(tech_skip_log.status, "FAILED")

            # 7. WhatsMarketing timeout / API failure must NEVER roll back or fail measurement submission
            mock_post.side_effect = requests.exceptions.Timeout("Gateway timeout")
            lead6, wf6, tok6 = _new_scheduled_lead("Timeout Resilient Lead", assigner_emp_id=emp_coord.id)
            r6 = self._anon_client().post(
                f"/measurement-portal/{tok6}",
                data={"remarks": "Timeout check", "photos": (io.BytesIO(png_data), "p6.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r6.status_code, 200)
            self.assertTrue(r6.get_json()["success"])
            db.session.refresh(wf6)
            self.assertEqual(wf6.measurement_status, "COMPLETED")
            self.assertEqual(MeasurementSubmission.query.filter_by(lead_id=lead6.id).count(), 1)
            timeout_log = WhatsAppNotificationLog.query.filter_by(
                lead_id=lead6.id, event_type="measurement_photos_submitted"
            ).first()
            self.assertIsNotNone(timeout_log)
            self.assertEqual(timeout_log.status, "FAILED")
        finally:
            self.flask_app.config["PRIVATE_UPLOAD_FOLDER"] = prev_priv
            self.flask_app.config["UPLOAD_FOLDER"] = prev_up
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def _anon_client(self):
        from flask import g
        g.pop("_login_user", None)
        g.pop("csrf_token", None)
        return self.flask_app.test_client()

    def _login_and_get_portal(self, raw_token):
        from flask import g
        g.pop("_login_user", None)
        g.pop("csrf_token", None)
        return self.flask_app.test_client().get(f"/measurement-portal/{raw_token}")


if __name__ == "__main__":
    unittest.main()
