import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from flask import g
from werkzeug.security import generate_password_hash

import app as app_module
from model import (
    db,
    CRMDocument,
    Employee,
    Lead,
    LeadWorkflow,
    MeasurementPortalToken,
    MeasurementSubmission,
    Organization,
    OrganizationMember,
    OrganizationStatus,
    OrgMemberRole,
    User,
    UserRole,
    WhatsMarketingWebhookConfig,
)
from services.measurement_portal_service import MeasurementPortalService

# Valid minimal binary headers / images for upload verification
_PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef\x00\x00\x00\x00IEND\xaeB`\x82"
_JPG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
_WEBP_BYTES = b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x00\x10\x00\x00\x00\x9d\x01\x2a\x01\x00\x01\x00\x00"


class TechnicianMeasurementPortalTestCase(unittest.TestCase):
    """Comprehensive tests for Technician Mobile Measurement Portal security, uploads, and CRM integration."""

    @classmethod
    def setUpClass(cls):
        cls.tmp_upload_dir = tempfile.mkdtemp(prefix="wm_portal_uploads_")
        cls.flask_app = app_module.app
        cls.flask_app.config.update(
            TESTING=True,
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            WTF_CSRF_ENABLED=False,
            SESSION_COOKIE_SECURE=False,
            PRIVATE_UPLOAD_FOLDER=cls.tmp_upload_dir,
            UPLOAD_FOLDER=cls.tmp_upload_dir,
        )
        cls.ctx = cls.flask_app.app_context()
        cls.ctx.push()
        db.create_all()

        org1 = Organization(name="Portal Glass Alpha", unique_code="PM001")
        org2 = Organization(name="Portal Glass Beta", unique_code="PM002")
        db.session.add_all([org1, org2])
        db.session.flush()
        cls.org1_id = org1.id
        cls.org2_id = org2.id

        u_admin1 = User(
            username="mp_admin1",
            email="mp_admin1@glass.test",
            phone_number="9811000001",
            password=generate_password_hash("Pass123!"),
            role=UserRole.ADMIN,
            organization_id=org1.id,
        )
        u_tech1 = User(
            username="mp_tech1",
            email="mp_tech1@glass.test",
            phone_number="9822000001",
            password=generate_password_hash("Pass123!"),
            role=UserRole.EMPLOYEE,
            organization_id=org1.id,
        )
        u_tech2 = User(
            username="mp_tech2",
            email="mp_tech2@glass.test",
            phone_number="9833000002",
            password=generate_password_hash("Pass123!"),
            role=UserRole.EMPLOYEE,
            organization_id=org1.id,
        )
        u_admin2 = User(
            username="mp_admin2",
            email="mp_admin2@glass.test",
            phone_number="9844000003",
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

        emp_admin1 = Employee(user_id=u_admin1.id, name="Kiran Coordinator", phone_number="9811000001", organization_id=org1.id)
        emp_tech1 = Employee(user_id=u_tech1.id, name="Ramesh Field", phone_number="9822000001", position="Technician", organization_id=org1.id)
        emp_tech2 = Employee(user_id=u_tech2.id, name="Suresh Field", phone_number="9833000002", position="Technician", organization_id=org1.id)
        emp_admin2 = Employee(user_id=u_admin2.id, name="Beta Admin", phone_number="9844000003", organization_id=org2.id)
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
        shutil.rmtree(cls.tmp_upload_dir, ignore_errors=True)

    def _anon_client(self):
        g.pop("_login_user", None)
        g.pop("csrf_token", None)
        return self.flask_app.test_client()

    def _login(self, user_id):
        g.pop("_login_user", None)
        g.pop("csrf_token", None)
        client = self.flask_app.test_client()
        with client.session_transaction() as sess:
            sess["_user_id"] = str(user_id)
            sess["_fresh"] = True
            sess["active_org_id"] = db.session.get(User, user_id).organization_id
        return client

    _lead_counter = 0

    def _create_scheduled_lead(self, name="Hiranandani Villa", phone=None):
        from services.lead_workflow_service import LeadWorkflowService

        type(self)._lead_counter += 1
        phone_val = phone or f"98765{10000 + self._lead_counter:05d}"
        lead = Lead(
            name=name,
            phone_number=phone_val,
            city="Mumbai",
            address="Powai Lakeside",
            notes="12mm Toughened Clear Balcony Glass",
            organization_id=self.org1_id,
            assigned_to=self.emp_admin1_id,
            created_by=self.emp_admin1_id,
        )
        db.session.add(lead)
        db.session.flush()
        LeadWorkflowService.save_requirements(
            self.org1_id, lead, "Balcony railing + 2 shower enclosures", [], self.emp_admin1_id
        )
        sched_str = (datetime.utcnow() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")
        wf = LeadWorkflowService.schedule_measurement(
            org_id=self.org1_id,
            lead=lead,
            assignee_id=self.emp_tech1_id,
            scheduled_at_str=sched_str,
            site_address="Wing A, Flat 1102, Powai",
            remarks="Call Mr. Mehta on arrival",
            actor_id=self.emp_admin1_id,
        )
        raw_token = getattr(wf, "_portal_raw_token", None)
        db.session.commit()
        return lead, wf, raw_token

    def test_01_valid_portal_access_no_completion_on_open_and_token_secrecy(self):
        lead, wf, raw_token = self._create_scheduled_lead("Skyview Penthouse")
        self.assertIsNotNone(raw_token)
        tok_row = MeasurementPortalToken.query.filter_by(lead_id=lead.id).first()
        self.assertIsNotNone(tok_row)
        # Only hash is stored, never plaintext
        self.assertEqual(tok_row.token_hash, MeasurementPortalService.hash_token(raw_token))
        self.assertNotIn(raw_token, tok_row.token_hash)

        anon_client = self.flask_app.test_client()
        resp = anon_client.get(f"/measurement-portal/{raw_token}")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("no-store", resp.headers.get("Cache-Control", ""))

        html = resp.get_data(as_text=True)
        year = lead.created_at.year if lead.created_at else datetime.utcnow().year
        lead_code = f"GLS-LEAD-{year}-{lead.id:05d}"
        for expected in (
            'meta name="referrer" content="no-referrer"',
            "Skyview Penthouse",
            lead.phone_number,
            "Wing A, Flat 1102, Powai",
            lead_code,
            "Ramesh Field",
            "Call Mr. Mehta on arrival",
            "Balcony railing + 2 shower enclosures",
            'capture="environment"',
            "Upload from Gallery",
            "Submit Measurement",
            "max 20 MB per photo, up to 12 photos",
        ):
            self.assertIn(expected, html)

        # Opening link records access timestamp WITHOUT marking measurement completed
        db.session.refresh(tok_row)
        db.session.refresh(wf)
        self.assertIsNotNone(tok_row.first_opened_at)
        self.assertEqual(wf.measurement_status, "SCHEDULED")
        self.assertIsNone(tok_row.submitted_at)

        # CRM workflow HTML, JSON state, and Lead Profile must NEVER expose raw token or hash
        admin_client = self._login(self.u_admin1_id)
        crm_html = admin_client.get(f"/leads/{lead.id}/workflow").get_data(as_text=True)
        self.assertIn("Opened by Technician", crm_html)
        self.assertNotIn(raw_token, crm_html)
        self.assertNotIn(tok_row.token_hash, crm_html)

        from services.lead_workflow_service import LeadWorkflowService
        state_json = json.dumps(LeadWorkflowService.build_workflow_state(lead))
        self.assertNotIn(raw_token, state_json)
        self.assertNotIn(tok_row.token_hash, state_json)

    def test_02_invalid_expired_revoked_and_ownership_rejection(self):
        from services.lead_workflow_service import LeadWorkflowService

        anon_client = self.flask_app.test_client()

        # 1. Invalid / malformed / short tokens rejected
        for bad_tok in ("short", "invalid-token-" + "a" * 30, "../../../etc/passwd"):
            res = anon_client.get(f"/measurement-portal/{bad_tok}")
            self.assertIn(res.status_code, (400, 404))

        # 2. Expired token returns 410 and blocks both GET & POST
        lead, wf, tok1 = self._create_scheduled_lead("Expired Link Lead")
        row = MeasurementPortalToken.query.filter_by(token_hash=MeasurementPortalService.hash_token(tok1)).first()
        row.expires_at = datetime.utcnow() - timedelta(minutes=5)
        db.session.commit()

        exp_get = anon_client.get(f"/measurement-portal/{tok1}")
        self.assertEqual(exp_get.status_code, 410)
        self.assertIn("Expired", exp_get.get_data(as_text=True))

        exp_post = anon_client.post(
            f"/measurement-portal/{tok1}",
            data={"remarks": "Late try", "photos": (io.BytesIO(_PNG_BYTES), "a.png")},
            content_type="multipart/form-data",
        )
        self.assertEqual(exp_post.status_code, 410)

        # 3. Reassignment revokes Tech 1 token & issues fresh valid token for Tech 2
        row.expires_at = datetime.utcnow() + timedelta(days=2)
        db.session.commit()
        wf = LeadWorkflowService.schedule_measurement(
            org_id=self.org1_id,
            lead=lead,
            assignee_id=self.emp_tech2_id,
            scheduled_at_str=(datetime.utcnow() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
            site_address="Updated Site",
            remarks="Reassigned",
            actor_id=self.emp_admin1_id,
        )
        tok2 = getattr(wf, "_portal_raw_token", None)
        db.session.commit()
        self.assertIsNotNone(tok2)
        self.assertNotEqual(tok1, tok2)

        old_tech_res = anon_client.get(f"/measurement-portal/{tok1}")
        self.assertIn(old_tech_res.status_code, (403, 410))
        new_tech_res = anon_client.get(f"/measurement-portal/{tok2}")
        self.assertEqual(new_tech_res.status_code, 200)
        self.assertIn("Suresh Field", new_tech_res.get_data(as_text=True))

        # 4. Cancellation revokes Tech 2 active token cleanly
        LeadWorkflowService.cancel_measurement(self.org1_id, lead, "Cancelled visit", self.emp_admin1_id)
        db.session.commit()
        cancel_res = anon_client.get(f"/measurement-portal/{tok2}")
        self.assertEqual(cancel_res.status_code, 410)

        # 5. Suspended organization blocks portal access even with unrevoked token
        lead2, _wf2, tok_susp = self._create_scheduled_lead("Suspended Org Lead")
        org1 = db.session.get(Organization, self.org1_id)
        org1.status = OrganizationStatus.SUSPENDED
        db.session.commit()
        try:
            susp_res = anon_client.get(f"/measurement-portal/{tok_susp}")
            self.assertEqual(susp_res.status_code, 403)
        finally:
            org1.status = OrganizationStatus.ACTIVE
            db.session.commit()

    def test_03_invalid_file_rejection_and_mime_magic_byte_checks(self):
        lead, wf, raw_token = self._create_scheduled_lead("Upload Validation Lead")
        anon_client = self.flask_app.test_client()

        # 1. Missing photos rejected (400), workflow stays SCHEDULED
        no_file = anon_client.post(
            f"/measurement-portal/{raw_token}",
            data={"remarks": "Forgot photo"},
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(no_file.status_code, 400)
        self.assertFalse(no_file.get_json()["success"])
        db.session.refresh(wf)
        self.assertEqual(wf.measurement_status, "SCHEDULED")

        # 2. Disallowed extensions (.php / .svg / .html / .exe), spoofed MIME/magic bytes & traversal names
        for fname, content, mtype in (
            ("shell.php", b"<?php echo 1; ?>", "application/x-php"),
            ("xss.svg", b"<svg onload=alert(1)></svg>", "image/svg+xml"),
            ("bad.exe", b"MZ\x90\x00\x03\x00\x00\x00", "application/octet-stream"),
            ("spoofed.jpg", b"<html><script>alert(1)</script></html>", "image/jpeg"),
            ("empty.png", b"", "image/png"),
            ("../../secret/site_angle.jpg", _JPG_BYTES, "image/jpeg"),
        ):
            r = anon_client.post(
                f"/measurement-portal/{raw_token}",
                data={"remarks": "Bad file", "photos": (io.BytesIO(content), fname, mtype)},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r.status_code, 400, f"Expected 400 for {fname}, got {r.status_code}")

        # 3. Oversized (> 20 MB) file rejected cleanly
        too_big = b"\xff\xd8\xff\xe0" + (b"0" * (20 * 1024 * 1024 + 50))
        r_big = anon_client.post(
            f"/measurement-portal/{raw_token}",
            data={"remarks": "Too large", "photos": (io.BytesIO(too_big), "huge.jpg", "image/jpeg")},
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(r_big.status_code, 400)
        self.assertIn("20 MB", r_big.get_json()["message"])
        db.session.refresh(wf)
        self.assertEqual(wf.measurement_status, "SCHEDULED")
        self.assertEqual(MeasurementSubmission.query.filter_by(lead_id=lead.id).count(), 0)

    @patch("services.whatsmarketing_service.requests.post")
    def test_04_multi_image_submit_duplicate_block_crm_visibility_and_tenant_isolation(self, mock_post):
        # Configure completion webhook to confirm portal submission triggers measurement_completed cleanly
        comp_hook = "https://hooks.whatsmarketing.example/portal-complete-D"
        cfg = WhatsMarketingWebhookConfig(
            organization_id=self.org1_id,
            name="Portal Completion Webhook",
            event_type="measurement_completed",
            webhook_url=comp_hook,
            is_enabled=True,
        )
        db.session.add(cfg)
        db.session.commit()

        mock_resp = MagicMock(status_code=200, text='{"ok": true}', headers={"Content-Type": "application/json"})
        mock_resp.json.return_value = {"ok": True}
        mock_post.return_value = mock_resp

        lead, wf, raw_token = self._create_scheduled_lead("Multi Photo Villa")
        anon_client = self.flask_app.test_client()

        # Submit 3 valid images (including browser Windows-fakepath style name that gets stripped to UUID)
        res = anon_client.post(
            f"/measurement-portal/{raw_token}",
            data={
                "remarks": "Living room 4200mm x 2100mm; bathroom door 900mm x 2100mm.",
                "photos": [
                    (io.BytesIO(_PNG_BYTES), "window_front.png", "image/png"),
                    (io.BytesIO(_JPG_BYTES), r"C:\fakepath\site_angle.jpg", "image/jpeg"),
                    (io.BytesIO(_WEBP_BYTES), "balcony.webp", "image/webp"),
                ],
            },
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        res_json = res.get_json()
        self.assertTrue(res_json["success"])
        self.assertEqual(res_json["photo_count"], 3)

        # Workflow updated to COMPLETED + completion notification fired once
        db.session.refresh(wf)
        self.assertEqual(wf.measurement_status, "COMPLETED")
        self.assertEqual(wf.workflow_stage, "MEASUREMENT_COMPLETED")
        self.assertIsNotNone(wf.measurement_completed_at)
        self.assertEqual(mock_post.call_count, 1)
        self.assertEqual(mock_post.call_args.args[0], comp_hook)

        # Stored privately on disk with UUID filenames outside static/
        sub = MeasurementSubmission.query.filter_by(lead_id=lead.id).first()
        self.assertIsNotNone(sub)
        self.assertEqual(sub.photo_count, 3)
        self.assertEqual(sub.employee_id, self.emp_tech1_id)
        docs = CRMDocument.query.filter_by(measurement_submission_id=sub.id).all()
        self.assertEqual(len(docs), 3)
        for d in docs:
            self.assertNotIn("..", d.filename)
            self.assertNotIn("/", d.filename)
            self.assertRegex(d.filename, r"^[0-9a-f]{32}\.(png|jpg|webp)$")
            stored_file = os.path.join(self.tmp_upload_dir, "crm_docs", d.filename)
            self.assertTrue(os.path.isfile(stored_file))

        # Re-opening GET shows confirmation screen; duplicate POST blocked (409) & NO duplicate WhatsApp!
        conf_get = anon_client.get(f"/measurement-portal/{raw_token}")
        self.assertEqual(conf_get.status_code, 200)
        self.assertIn("Measurement Submitted", conf_get.get_data(as_text=True))
        self.assertIn("Living room 4200mm x 2100mm", conf_get.get_data(as_text=True))

        dup_post = anon_client.post(
            f"/measurement-portal/{raw_token}",
            data={
                "remarks": "Duplicate attempt",
                "photos": (io.BytesIO(_PNG_BYTES), "dup.png", "image/png"),
            },
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(dup_post.status_code, 409)
        self.assertEqual(mock_post.call_count, 1)
        self.assertEqual(MeasurementSubmission.query.filter_by(lead_id=lead.id).count(), 1)

        # Unauthenticated users CANNOT access uploaded private document preview/download URLs
        first_doc = docs[0]
        unauth_view = self._anon_client().get(f"/view-document/{first_doc.id}/{first_doc.original_name}")
        self.assertIn(unauth_view.status_code, (302, 401))

        # Foreign organization Admin CANNOT access uploaded photos (denied & no image bytes leaked)
        foreign_client = self._login(self.u_admin2_id)
        for_view = foreign_client.get(f"/view-document/{first_doc.id}/{first_doc.original_name}")
        self.assertIn(for_view.status_code, (302, 403, 404, 500))
        self.assertNotIn(_PNG_BYTES[:4], for_view.data)
        for_dl = foreign_client.get(f"/download-document/{first_doc.id}")
        self.assertIn(for_dl.status_code, (302, 403, 404))

        # Authorized Org 1 CRM users CAN view photos, previews, remarks & unlocked Upload Size box!
        admin_client = self._login(self.u_admin1_id)
        wf_html = admin_client.get(f"/leads/{lead.id}/workflow").get_data(as_text=True)
        self.assertIn("Technician Measurement Submission", wf_html)
        self.assertIn("Living room 4200mm x 2100mm", wf_html)
        self.assertIn(f"/view-document/{first_doc.id}/", wf_html)
        self.assertIn('id="box-size-upload"', wf_html)
        self.assertNotIn(raw_token, wf_html)

        profile_html = admin_client.get(f"/view-lead/{lead.id}").get_data(as_text=True)
        self.assertIn("Technician Measurement Submissions", profile_html)
        self.assertIn("Living room 4200mm x 2100mm", profile_html)
        self.assertNotIn(raw_token, profile_html)

        img_resp = admin_client.get(f"/view-document/{first_doc.id}/{first_doc.original_name}")
        self.assertEqual(img_resp.status_code, 200)
        self.assertTrue(img_resp.data.startswith((_PNG_BYTES[:4], _JPG_BYTES[:3], b"RIFF")))

    def test_05_portal_post_requires_csrf_when_csrf_enabled(self):
        lead, _wf, raw_token = self._create_scheduled_lead("CSRF Enforce Lead")
        prev_csrf = self.flask_app.config.get("WTF_CSRF_ENABLED")
        self.flask_app.config["WTF_CSRF_ENABLED"] = True
        try:
            client = self._anon_client()
            # POST without CSRF token -> rejected with 400 by Flask-WTF
            bad_post = client.post(
                f"/measurement-portal/{raw_token}",
                data={"remarks": "No CSRF", "photos": (io.BytesIO(_PNG_BYTES), "p.png", "image/png")},
                content_type="multipart/form-data",
            )
            self.assertEqual(bad_post.status_code, 400)

            # GET populates CSRF token cleanly; POST with CSRF token succeeds
            get_page = client.get(f"/measurement-portal/{raw_token}")
            self.assertEqual(get_page.status_code, 200)
            m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', get_page.get_data(as_text=True))
            self.assertIsNotNone(m)
            csrf_tok = m.group(1)

            ok_post = client.post(
                f"/measurement-portal/{raw_token}",
                data={
                    "csrf_token": csrf_tok,
                    "remarks": "Valid CSRF submit",
                    "photos": (io.BytesIO(_PNG_BYTES), "ok.png", "image/png"),
                },
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(ok_post.status_code, 200, ok_post.get_data(as_text=True))
            self.assertTrue(ok_post.get_json()["success"])
        finally:
            self.flask_app.config["WTF_CSRF_ENABLED"] = prev_csrf

    def test_06_20mb_photo_upload_multi_photo_and_global_crm_limit_isolation(self):
        # Verify updated portal limit constants (20 MB/photo, 12 photos, 242 MB request ceiling)
        self.assertEqual(MeasurementPortalService.MAX_UPLOAD_PHOTOS, 12)
        self.assertEqual(MeasurementPortalService.MAX_PHOTO_BYTES, 20 * 1024 * 1024)
        self.assertEqual(MeasurementPortalService.MAX_PORTAL_REQUEST_BYTES, 242 * 1024 * 1024)

        lead, wf, raw_token = self._create_scheduled_lead("20MB Portal Capacity Lead")
        prev_global = self.flask_app.config.get("MAX_CONTENT_LENGTH")
        prev_portal = self.flask_app.config.get("PORTAL_MAX_CONTENT_LENGTH")
        self.flask_app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
        self.flask_app.config["PORTAL_MAX_CONTENT_LENGTH"] = MeasurementPortalService.MAX_PORTAL_REQUEST_BYTES

        try:
            anon_client = self._anon_client()

            # 1. Above 20 MB per photo is rejected cleanly
            over_20mb = b"\xff\xd8\xff\xe0" + (b"\x00" * (20 * 1024 * 1024 + 1024))
            r_over = anon_client.post(
                f"/measurement-portal/{raw_token}",
                data={"remarks": "Too big", "photos": (io.BytesIO(over_20mb), "over20.jpg", "image/jpeg")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r_over.status_code, 400)
            self.assertIn("20 MB", r_over.get_json()["message"])
            db.session.refresh(wf)
            self.assertEqual(wf.measurement_status, "SCHEDULED")

            # 2. Unrelated CRM route stays constrained to global 5 MB MAX_CONTENT_LENGTH (HTTP 413)
            admin_client = self._login(self.u_admin1_id)
            crm_over_5mb = b"%PDF-1.4\n" + (b"0" * (5 * 1024 * 1024 + 2048))
            crm_r = admin_client.post(
                f"/leads/{lead.id}/workflow/requirements",
                data={"requirement_summary": "Too big for CRM route", "requirement_files": (io.BytesIO(crm_over_5mb), "big.pdf", "application/pdf")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(crm_r.status_code, 413)
            self.assertFalse(crm_r.get_json()["success"])

            # 3. Multiple photos including one just under 20 MB (19.5 MB + 2 MB + PNG = >21 MB total) succeed!
            anon_client = self._anon_client()
            near_20mb = b"\xff\xd8\xff\xe0" + (b"\x00" * (19 * 1024 * 1024 + 512 * 1024))
            extra_2mb = b"\xff\xd8\xff\xe0" + (b"\x00" * (2 * 1024 * 1024))
            ok_r = anon_client.post(
                f"/measurement-portal/{raw_token}",
                data={
                    "remarks": "High-res camera site measurement photos",
                    "photos": [
                        (io.BytesIO(near_20mb), "highres_main.jpg", "image/jpeg"),
                        (io.BytesIO(extra_2mb), "side_detail.jpg", "image/jpeg"),
                        (io.BytesIO(_PNG_BYTES), "corner_sketch.png", "image/png"),
                    ],
                },
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(ok_r.status_code, 200, ok_r.get_data(as_text=True))
            ok_json = ok_r.get_json()
            self.assertTrue(ok_json["success"])
            self.assertEqual(ok_json["photo_count"], 3)

            db.session.refresh(wf)
            self.assertEqual(wf.measurement_status, "COMPLETED")
            sub = MeasurementSubmission.query.filter_by(lead_id=lead.id).first()
            self.assertIsNotNone(sub)
            self.assertEqual(CRMDocument.query.filter_by(measurement_submission_id=sub.id).count(), 3)
        finally:
            self.flask_app.config["MAX_CONTENT_LENGTH"] = prev_global
            self.flask_app.config["PORTAL_MAX_CONTENT_LENGTH"] = prev_portal


if __name__ == "__main__":
    unittest.main()
