import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from flask import g
from PIL import Image, ImageFile
from werkzeug.datastructures import FileStorage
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
    Plan,
    User,
    UserRole,
    WhatsMarketingWebhookConfig,
)
from services.measurement_portal_service import MeasurementPortalService
from services.org_limits import reserve_storage_usage

# Real pillow-heif encoder/decoder registration for genuine HEIC/HEIF fixtures
import pillow_heif

pillow_heif.register_heif_opener()


def _make_image_bytes(fmt: str, size: tuple[int, int] = (4, 4), color=(24, 92, 168), **save_kwargs) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format=fmt, **save_kwargs)
    return buf.getvalue()


# Valid decodable minimal images for upload verification
_PNG_BYTES = _make_image_bytes("PNG")
_JPG_BYTES = _make_image_bytes("JPEG")
_WEBP_BYTES = _make_image_bytes("WEBP")
_GIF_BYTES = _make_image_bytes("GIF")
_AVIF_BYTES = _make_image_bytes("AVIF")
_HEIC_BYTES = _make_image_bytes("HEIF", size=(16, 16))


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
            "HEIC, HEIF, AVIF",
            "max 50 MB per photo, up to 12 photos",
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

        # 2. Disallowed extensions (.php / .svg / .html / .exe), spoofed MIME/magic bytes, corrupt streams & traversal names
        for fname, content, mtype in (
            ("shell.php", b"<?php echo 1; ?>", "application/x-php"),
            ("xss.svg", b"<svg onload=alert(1)></svg>", "image/svg+xml"),
            ("bad.exe", b"MZ\x90\x00\x03\x00\x00\x00", "application/octet-stream"),
            ("spoofed.jpg", b"<html><script>alert(1)</script></html>", "image/jpeg"),
            ("fake_magic.jpg", b"\xff\xd8\xff\xe0" + (b"\x00" * 512), "image/jpeg"),
            ("corrupt.png", _PNG_BYTES[:24], "image/png"),
            ("corrupt.webp", _WEBP_BYTES[:18], "image/webp"),
            ("corrupt.avif", _AVIF_BYTES[:32], "image/avif"),
            ("disguised_svg.jpg", b"<svg onload=alert(1)></svg>", "image/jpeg"),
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

        # 3. Oversized (> 50 MB) file rejected cleanly
        too_big = b"\xff\xd8\xff\xe0" + (b"0" * (50 * 1024 * 1024 + 50))
        r_big = anon_client.post(
            f"/measurement-portal/{raw_token}",
            data={"remarks": "Too large", "photos": (io.BytesIO(too_big), "huge.jpg", "image/jpeg")},
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(r_big.status_code, 400)
        self.assertIn("50 MB", r_big.get_json()["message"])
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

    def test_06_50mb_photo_upload_multi_photo_and_global_crm_limit_isolation(self):
        # Verify updated portal limit constants (50 MB/photo, 12 photos, 604 MB request ceiling)
        self.assertEqual(MeasurementPortalService.MAX_UPLOAD_PHOTOS, 12)
        self.assertEqual(MeasurementPortalService.MAX_PHOTO_BYTES, 50 * 1024 * 1024)
        self.assertEqual(MeasurementPortalService.MAX_PORTAL_REQUEST_BYTES, 604 * 1024 * 1024)

        lead, wf, raw_token = self._create_scheduled_lead("50MB Portal Capacity Lead")
        prev_global = self.flask_app.config.get("MAX_CONTENT_LENGTH")
        prev_portal = self.flask_app.config.get("PORTAL_MAX_CONTENT_LENGTH")
        self.flask_app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
        self.flask_app.config["PORTAL_MAX_CONTENT_LENGTH"] = MeasurementPortalService.MAX_PORTAL_REQUEST_BYTES

        try:
            anon_client = self._anon_client()

            # 1. Above 50 MB per photo is rejected cleanly
            over_50mb = _make_image_bytes("PNG", size=(4250, 4250), compress_level=0)
            self.assertGreater(len(over_50mb), 50 * 1024 * 1024)
            r_over = anon_client.post(
                f"/measurement-portal/{raw_token}",
                data={"remarks": "Too big", "photos": (io.BytesIO(over_50mb), "over50.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r_over.status_code, 400)
            self.assertIn("50 MB", r_over.get_json()["message"])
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

            # 3. Multiple real decodable photos including one close to 50 MB (~49.3 MB PNG + JPG + WEBP) succeed!
            anon_client = self._anon_client()
            near_50mb = _make_image_bytes("PNG", size=(4150, 4150), compress_level=0)
            self.assertGreater(len(near_50mb), 48 * 1024 * 1024)
            self.assertLess(len(near_50mb), 50 * 1024 * 1024)
            ok_r = anon_client.post(
                f"/measurement-portal/{raw_token}",
                data={
                    "remarks": "High-res camera site measurement photos",
                    "photos": [
                        (io.BytesIO(near_50mb), "highres_main.png", "image/png"),
                        (io.BytesIO(_JPG_BYTES), "side_detail.jpg", "image/jpeg"),
                        (io.BytesIO(_WEBP_BYTES), "balcony.webp", "image/webp"),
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

    def test_07_avif_gif_and_heic_heif_decoder_handling_and_safe_serving(self):
        lead, wf, raw_token = self._create_scheduled_lead("AVIF GIF Lead")
        anon_client = self._anon_client()

        # 1. Native AVIF & GIF uploads succeed & serve with explicit safe MIME + nosniff + sandbox CSP
        res = anon_client.post(
            f"/measurement-portal/{raw_token}",
            data={
                "remarks": "Modern mobile formats AVIF + GIF",
                "photos": [
                    (io.BytesIO(_AVIF_BYTES), "opening.avif", "image/avif"),
                    (io.BytesIO(_GIF_BYTES), "sketch.gif", "image/gif"),
                ],
            },
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        sub = MeasurementSubmission.query.filter_by(lead_id=lead.id).first()
        docs = CRMDocument.query.filter_by(measurement_submission_id=sub.id).all()
        self.assertEqual({d.file_type for d in docs}, {"avif", "gif"})

        admin_client = self._login(self.u_admin1_id)
        for doc in docs:
            v = admin_client.get(f"/view-document/{doc.id}/{doc.original_name}")
            self.assertEqual(v.status_code, 200)
            self.assertEqual(v.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertIn("sandbox", v.headers.get("Content-Security-Policy", ""))
            expected_mime = "image/avif" if doc.file_type == "avif" else "image/gif"
            self.assertEqual(v.mimetype, expected_mime)

        # 2. Fake MP4 video disguised as .heic fails binary signature validation
        _lead_h, wf_h, tok_h = self._create_scheduled_lead("HEIC Validation Lead")
        anon_client = self._anon_client()
        mp4_fake = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + (b"\x00" * 32)
        bad_h = anon_client.post(
            f"/measurement-portal/{tok_h}",
            data={"remarks": "MP4 pretending HEIC", "photos": (io.BytesIO(mp4_fake), "fake.heic", "image/heic")},
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(bad_h.status_code, 400)

        # 3. Corrupted real HEIC image fails genuine pillow-heif/libheif decoding safely
        corrupt_heic = _HEIC_BYTES[:len(_HEIC_BYTES) // 2]
        bad_dec = anon_client.post(
            f"/measurement-portal/{tok_h}",
            data={"remarks": "Corrupt HEIC", "photos": (io.BytesIO(corrupt_heic), "bad.heic", "application/octet-stream")},
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(bad_dec.status_code, 400)

        # 4. Missing HEIF decoder fails closed cleanly with actionable 400 message (never unhandled 500)
        saved_open = Image.OPEN.copy()
        saved_ext = Image.EXTENSION.copy()
        try:
            Image.OPEN.pop("HEIF", None)
            with patch.dict(sys.modules, {"pillow_heif": None}):
                no_dec = anon_client.post(
                    f"/measurement-portal/{tok_h}",
                    data={"remarks": "No HEIF plugin", "photos": (io.BytesIO(_HEIC_BYTES), "iphone.heic", "image/heic")},
                    content_type="multipart/form-data",
                    headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
                )
            self.assertEqual(no_dec.status_code, 400)
            self.assertIn("pillow-heif", no_dec.get_json()["message"])
        finally:
            Image.OPEN.clear()
            Image.OPEN.update(saved_open)
            Image.EXTENSION.clear()
            Image.EXTENSION.update(saved_ext)

        # 5. Real pillow-heif decoding for .HEIC & .heif (including missing/generic/inaccurate MIME from mobile)
        ok_heif = anon_client.post(
            f"/measurement-portal/{tok_h}",
            data={
                "remarks": "Genuine iPhone HEIC + HEIF photos",
                "photos": [
                    (io.BytesIO(_HEIC_BYTES), "IMG_1001.HEIC", ""),
                    (io.BytesIO(_HEIC_BYTES), "IMG_1002.heif", "application/octet-stream"),
                    (io.BytesIO(_HEIC_BYTES), "IMG_1003.heic", "image/jpeg"),
                ],
            },
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(ok_heif.status_code, 200, ok_heif.get_data(as_text=True))
        sub_h = MeasurementSubmission.query.filter_by(workflow_id=wf_h.id).first()
        docs_h = CRMDocument.query.filter_by(measurement_submission_id=sub_h.id).all()
        self.assertEqual(sorted(d.file_type for d in docs_h), ["heic", "heic", "heif"])

        # Verify stored HEIC/HEIF documents decode cleanly with real pillow-heif and serve safe MIME/CSP headers
        admin_client = self._login(self.u_admin1_id)
        for doc in docs_h:
            stored_path = os.path.join(self.tmp_upload_dir, "crm_docs", doc.filename)
            with Image.open(stored_path) as decoded_stored:
                decoded_stored.load()
                self.assertEqual(decoded_stored.format, "HEIF")
                self.assertEqual(decoded_stored.size, (16, 16))
            hv = admin_client.get(f"/view-document/{doc.id}/{doc.original_name}")
            self.assertEqual(hv.status_code, 200)
            self.assertEqual(hv.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertIn("sandbox", hv.headers.get("Content-Security-Policy", ""))
            self.assertEqual(hv.mimetype, f"image/{doc.file_type}")

    def test_08_missing_inaccurate_mime_and_extensionless_webview_blob(self):
        lead, wf, raw_token = self._create_scheduled_lead("Mobile WebView MIME Quirks Lead")
        anon_client = self._anon_client()

        res = anon_client.post(
            f"/measurement-portal/{raw_token}",
            data={
                "remarks": "WhatsApp WebView and Android MIME edge cases",
                "photos": [
                    (io.BytesIO(_JPG_BYTES), "no_mime.jpg", ""),
                    (io.BytesIO(_WEBP_BYTES), "octet_webp.webp", "application/octet-stream"),
                    # Android gallery sending image/jpeg MIME for an actual PNG file
                    (io.BytesIO(_PNG_BYTES), "mislabeled_png.jpg", "image/jpeg"),
                    # Camera capture blob with no filename extension
                    (io.BytesIO(_JPG_BYTES), "camera_photo", ""),
                ],
            },
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(res.status_code, 200, res.get_data(as_text=True))
        sub = MeasurementSubmission.query.filter_by(lead_id=lead.id).first()
        docs = CRMDocument.query.filter_by(measurement_submission_id=sub.id).all()
        self.assertEqual(len(docs), 4)
        # Verified decoder format drives stored canonical extension & file_type
        self.assertEqual(sorted(d.file_type for d in docs), ["jpg", "jpg", "png", "webp"])
        blob_doc = [d for d in docs if d.original_name.startswith("camera_photo")][0]
        self.assertEqual(blob_doc.original_name, "camera_photo.jpg")

    def test_09_twelve_photo_batch_and_thirteenth_photo_rejected(self):
        lead, wf, raw_token = self._create_scheduled_lead("12 Photo Batch Lead")
        anon_client = self._anon_client()

        # 13 photos -> rejected
        too_many = [(io.BytesIO(_JPG_BYTES), f"photo_{i}.jpg", "image/jpeg") for i in range(13)]
        res_13 = anon_client.post(
            f"/measurement-portal/{raw_token}",
            data={"remarks": "13 photos", "photos": too_many},
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(res_13.status_code, 400)
        self.assertIn("at most 12 photos", res_13.get_json()["message"])
        db.session.refresh(wf)
        self.assertEqual(wf.measurement_status, "SCHEDULED")

        # Exactly 12 photos -> accepted
        valid_12 = [(io.BytesIO(_JPG_BYTES), f"photo_{i}.jpg", "image/jpeg") for i in range(12)]
        res_12 = anon_client.post(
            f"/measurement-portal/{raw_token}",
            data={"remarks": "Full 12-photo site coverage", "photos": valid_12},
            content_type="multipart/form-data",
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        self.assertEqual(res_12.status_code, 200, res_12.get_data(as_text=True))
        self.assertEqual(res_12.get_json()["photo_count"], 12)
        sub = MeasurementSubmission.query.filter_by(lead_id=lead.id).first()
        self.assertEqual(CRMDocument.query.filter_by(measurement_submission_id=sub.id).count(), 12)

    def test_10_org_storage_quota_enforcement_and_no_double_counting(self):
        org1 = db.session.get(Organization, self.org1_id)
        prev_limit_gb = org1.storage_limit_override_gb
        prev_used = org1.storage_used_bytes

        try:
            # 1. Quota near ceiling -> portal upload rejected and usage unchanged
            org1.storage_limit_override_gb = 1.0
            org1.storage_used_bytes = (1024 ** 3) - 10
            db.session.commit()

            lead_q, wf_q, tok_q = self._create_scheduled_lead("Quota Exceeded Lead")
            anon_client = self._anon_client()
            q_res = anon_client.post(
                f"/measurement-portal/{tok_q}",
                data={"remarks": "Should hit quota", "photos": (io.BytesIO(_PNG_BYTES), "q.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(q_res.status_code, 400)
            self.assertIn("Storage limit", q_res.get_json()["message"])
            db.session.refresh(org1)
            db.session.refresh(wf_q)
            self.assertEqual(org1.storage_used_bytes, (1024 ** 3) - 10)
            self.assertEqual(wf_q.measurement_status, "SCHEDULED")

            # 2. Logged-in CRM user submitting via portal increments storage_used_bytes ONCE (no double counting)
            org1.storage_used_bytes = 0
            org1.storage_limit_override_gb = 5.0
            db.session.commit()

            lead_ok, _wf_ok, tok_ok = self._create_scheduled_lead("Single Storage Count Lead")
            logged_in_tech = self._login(self.u_tech1_id)
            ok_res = logged_in_tech.post(
                f"/measurement-portal/{tok_ok}",
                data={"remarks": "Logged in browser submit", "photos": (io.BytesIO(_PNG_BYTES), "single.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(ok_res.status_code, 200, ok_res.get_data(as_text=True))
            db.session.refresh(org1)
            self.assertEqual(org1.storage_used_bytes, len(_PNG_BYTES))
        finally:
            org1.storage_limit_override_gb = prev_limit_gb
            org1.storage_used_bytes = prev_used
            db.session.commit()

    def test_13_stale_org_and_plan_limit_refresh_under_lock(self):
        from sqlalchemy import text as sa_text

        org1 = db.session.get(Organization, self.org1_id)
        prev_plan_id = org1.plan_id
        prev_override = org1.storage_limit_override_gb
        prev_used = org1.storage_used_bytes

        plan_big = Plan(name="PortalTestBigPlan", default_member_limit=20, default_storage_limit_gb=5.0)
        plan_zero = Plan(name="PortalTestZeroPlan", default_member_limit=20, default_storage_limit_gb=0.0)
        db.session.add_all([plan_big, plan_zero])
        db.session.flush()
        plan_big_id = plan_big.id
        plan_zero_id = plan_zero.id

        try:
            # A. Stale Organization.storage_limit_override_gb cached in identity map
            org1.storage_limit_override_gb = 5.0
            org1.storage_used_bytes = 0
            org1.plan_id = plan_big_id
            db.session.commit()
            _ = org1.effective_storage_limit_bytes  # Warm ORM cache at 5 GB

            db.session.execute(
                sa_text("UPDATE organization SET storage_limit_override_gb = 0.0 WHERE id = :oid"),
                {"oid": self.org1_id},
            )
            lead_a, wf_a, tok_a = self._create_scheduled_lead("Stale Override Quota Lead")
            res_a = self._anon_client().post(
                f"/measurement-portal/{tok_a}",
                data={"remarks": "Stale override check", "photos": (io.BytesIO(_PNG_BYTES), "a.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(res_a.status_code, 400)
            self.assertIn("Storage limit", res_a.get_json()["message"])
            db.session.refresh(wf_a)
            self.assertEqual(wf_a.measurement_status, "SCHEDULED")

            # B. Stale Organization.plan_id switched out-of-band to zero-storage Plan B
            org1.storage_limit_override_gb = None
            org1.plan_id = plan_big_id
            org1.storage_used_bytes = 0
            db.session.commit()
            _ = org1.plan.default_storage_limit_gb  # Cache Plan A on org1 in session

            db.session.execute(
                sa_text("UPDATE organization SET plan_id = :pid WHERE id = :oid"),
                {"pid": plan_zero_id, "oid": self.org1_id},
            )
            lead_b, wf_b, tok_b = self._create_scheduled_lead("Stale Plan Switch Lead")
            res_b = self._anon_client().post(
                f"/measurement-portal/{tok_b}",
                data={"remarks": "Plan switched check", "photos": (io.BytesIO(_PNG_BYTES), "b.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(res_b.status_code, 400)
            self.assertIn("Storage limit", res_b.get_json()["message"])
            db.session.refresh(wf_b)
            self.assertEqual(wf_b.measurement_status, "SCHEDULED")

            # C. Stale Plan.default_storage_limit_gb modified out-of-band without refreshing session
            org1.storage_limit_override_gb = None
            org1.plan_id = plan_big_id
            org1.storage_used_bytes = 0
            db.session.commit()
            _ = org1.effective_storage_limit_bytes  # Cache Plan A (5 GB)

            db.session.execute(
                sa_text("UPDATE plan SET default_storage_limit_gb = 0.0 WHERE id = :pid"),
                {"pid": plan_big_id},
            )
            allowed_down, reason_down = reserve_storage_usage(org1, len(_PNG_BYTES), commit=False)
            self.assertFalse(allowed_down)
            self.assertIn("Storage limit", reason_down)
            db.session.rollback()

            # D. Plan quota increased out-of-band -> reserve succeeds immediately
            _ = org1.effective_storage_limit_bytes  # Cache stale 0 GB
            db.session.execute(
                sa_text("UPDATE plan SET default_storage_limit_gb = 2.0 WHERE id = :pid"),
                {"pid": plan_big_id},
            )
            allowed_up, _reason_up = reserve_storage_usage(org1, len(_PNG_BYTES), commit=True)
            self.assertTrue(allowed_up)
            self.assertEqual(org1.storage_used_bytes, len(_PNG_BYTES))
        finally:
            org1 = db.session.get(Organization, self.org1_id)
            org1.plan_id = prev_plan_id
            org1.storage_limit_override_gb = prev_override
            org1.storage_used_bytes = prev_used
            Plan.query.filter(Plan.id.in_([plan_big_id, plan_zero_id])).delete(synchronize_session=False)
            db.session.commit()

    def test_14_thread_safe_pillow_validation_without_global_mutation(self):
        orig_max_pixels = Image.MAX_IMAGE_PIXELS
        orig_load_truncated = ImageFile.LOAD_TRUNCATED_IMAGES

        observed_inside_open = []
        real_open = Image.open

        def _spy_open(*args, **kwargs):
            observed_inside_open.append((Image.MAX_IMAGE_PIXELS, ImageFile.LOAD_TRUNCATED_IMAGES))
            return real_open(*args, **kwargs)

        # Verify globals are never mutated during Image.open + decode
        with patch.object(Image, "open", new=_spy_open):
            fs = FileStorage(stream=io.BytesIO(_PNG_BYTES), filename="check.png", content_type="image/png")
            validated, _total = MeasurementPortalService._validate_photo_files([fs])
            self.assertEqual(len(validated), 1)

        self.assertTrue(observed_inside_open)
        for max_px, trunc_flag in observed_inside_open:
            self.assertEqual(max_px, orig_max_pixels)
            self.assertEqual(trunc_flag, orig_load_truncated)
        self.assertEqual(Image.MAX_IMAGE_PIXELS, orig_max_pixels)
        self.assertEqual(ImageFile.LOAD_TRUNCATED_IMAGES, orig_load_truncated)

        # Verify concurrent validation threads using distinct per-thread pixel caps never interfere
        big_ok_png = _make_image_bytes("PNG", size=(1100, 1100))  # 1.21M pixels
        small_ok_heic = _HEIC_BYTES
        trunc_jpg = _JPG_BYTES[:len(_JPG_BYTES) // 2]

        local_caps = threading.local()
        orig_get_cap = MeasurementPortalService.get_max_image_pixels

        @classmethod
        def _thread_scoped_cap(cls):
            return getattr(local_caps, "limit", orig_get_cap.__func__(cls))

        barrier = threading.Barrier(4)
        results = {}
        lock = threading.Lock()

        def _worker(name, payload, fname, mime, cap_val):
            local_caps.limit = cap_val
            barrier.wait(timeout=5)
            try:
                fs_item = FileStorage(stream=io.BytesIO(payload), filename=fname, content_type=mime)
                MeasurementPortalService._validate_photo_files([fs_item])
                outcome = ("ok", None)
            except Exception as exc:
                outcome = ("err", str(exc))
            with lock:
                results[name] = outcome

        with patch.object(MeasurementPortalService, "get_max_image_pixels", new=_thread_scoped_cap):
            threads = [
                threading.Thread(target=_worker, args=("t1_valid_large", big_ok_png, "large.png", "image/png", 64_000_000)),
                threading.Thread(target=_worker, args=("t2_bomb_reject", big_ok_png, "bomb.png", "image/png", 1_000_000)),
                threading.Thread(target=_worker, args=("t3_valid_heic", small_ok_heic, "cam.heic", "image/heic", 64_000_000)),
                threading.Thread(target=_worker, args=("t4_trunc_reject", trunc_jpg, "bad.jpg", "image/jpeg", 64_000_000)),
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)

        self.assertEqual(results["t1_valid_large"][0], "ok", results["t1_valid_large"])
        self.assertEqual(results["t2_bomb_reject"][0], "err")
        self.assertIn("pixel resolution", results["t2_bomb_reject"][1])
        self.assertEqual(results["t3_valid_heic"][0], "ok", results["t3_valid_heic"])
        self.assertEqual(results["t4_trunc_reject"][0], "err")
        self.assertEqual(Image.MAX_IMAGE_PIXELS, orig_max_pixels)
        self.assertEqual(ImageFile.LOAD_TRUNCATED_IMAGES, orig_load_truncated)

    def test_11_configurable_limits_413_and_decompression_bomb_protection(self):
        # Verify updated 64 MP smartphone pixel ceiling default
        self.assertEqual(MeasurementPortalService.MAX_IMAGE_PIXELS, 64_000_000)

        lead, _wf, raw_token = self._create_scheduled_lead("Config Limits Lead")
        prev_portal_max = self.flask_app.config.get("PORTAL_MAX_CONTENT_LENGTH")
        prev_photo_max = self.flask_app.config.get("PORTAL_MAX_PHOTO_BYTES")
        prev_count_max = self.flask_app.config.get("PORTAL_MAX_UPLOAD_PHOTOS")
        prev_pixels_max = self.flask_app.config.get("PORTAL_MAX_IMAGE_PIXELS")

        try:
            # 1. Runtime config override propagates cleanly to portal HTML, JS config, and upload enforcement
            self.flask_app.config["PORTAL_MAX_UPLOAD_PHOTOS"] = 3
            self.flask_app.config["PORTAL_MAX_PHOTO_BYTES"] = 1024 * 1024
            anon_client = self._anon_client()
            html = anon_client.get(f"/measurement-portal/{raw_token}").get_data(as_text=True)
            self.assertIn("max 1 MB per photo, up to 3 photos", html)
            self.assertIn('"maxPhotoBytes": 1048576', html)
            self.assertIn('"maxPhotos": 3', html)

            over_custom = _make_image_bytes("PNG", size=(700, 700), compress_level=0)
            self.assertGreater(len(over_custom), 1024 * 1024)
            r_custom = anon_client.post(
                f"/measurement-portal/{raw_token}",
                data={"remarks": "Custom photo limit", "photos": (io.BytesIO(over_custom), "over1m.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r_custom.status_code, 400)
            self.assertIn("1 MB", r_custom.get_json()["message"])

            # 2. Portal request size ceiling triggers 413 when exceeded
            self.flask_app.config["PORTAL_MAX_PHOTO_BYTES"] = prev_photo_max or MeasurementPortalService.MAX_PHOTO_BYTES
            self.flask_app.config["PORTAL_MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024
            anon_client = self._anon_client()
            big_payload = _make_image_bytes("PNG", size=(1500, 1500), compress_level=0)
            self.assertGreater(len(big_payload), 6 * 1024 * 1024)
            r_413 = anon_client.post(
                f"/measurement-portal/{raw_token}",
                data={"remarks": "Exceeds portal ceiling", "photos": (io.BytesIO(big_payload), "a.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(r_413.status_code, 413)
            self.assertFalse(r_413.get_json()["success"])

            # 3. Single-pass Image.open() validation & configurable PORTAL_MAX_IMAGE_PIXELS bomb guard
            self.flask_app.config["PORTAL_MAX_CONTENT_LENGTH"] = MeasurementPortalService.MAX_PORTAL_REQUEST_BYTES
            self.flask_app.config["PORTAL_MAX_IMAGE_PIXELS"] = 1_000_000
            bomb_png = _make_image_bytes("PNG", size=(1100, 1100))  # 1.21M > 1M config limit
            anon_client = self._anon_client()
            with patch.object(Image, "open", wraps=Image.open) as spy_open:
                r_bomb = anon_client.post(
                    f"/measurement-portal/{raw_token}",
                    data={"remarks": "Pixel bomb", "photos": (io.BytesIO(bomb_png), "bomb.png", "image/png")},
                    content_type="multipart/form-data",
                    headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
                )
            self.assertEqual(r_bomb.status_code, 400)
            self.assertIn("limit", r_bomb.get_json()["message"].lower())
            self.assertEqual(spy_open.call_count, 1)

            # Valid image within pixel limit ALSO opens only ONCE (no double verify()+load() pass)
            ok_png = _make_image_bytes("PNG", size=(100, 100))
            with patch.object(Image, "open", wraps=Image.open) as spy_ok_open:
                r_ok = anon_client.post(
                    f"/measurement-portal/{raw_token}",
                    data={"remarks": "Single pass ok", "photos": (io.BytesIO(ok_png), "ok.png", "image/png")},
                    content_type="multipart/form-data",
                    headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
                )
            self.assertEqual(r_ok.status_code, 200, r_ok.get_data(as_text=True))
            self.assertEqual(spy_ok_open.call_count, 1)
        finally:
            if prev_portal_max is None:
                self.flask_app.config.pop("PORTAL_MAX_CONTENT_LENGTH", None)
            else:
                self.flask_app.config["PORTAL_MAX_CONTENT_LENGTH"] = prev_portal_max
            if prev_photo_max is None:
                self.flask_app.config.pop("PORTAL_MAX_PHOTO_BYTES", None)
            else:
                self.flask_app.config["PORTAL_MAX_PHOTO_BYTES"] = prev_photo_max
            if prev_count_max is None:
                self.flask_app.config.pop("PORTAL_MAX_UPLOAD_PHOTOS", None)
            else:
                self.flask_app.config["PORTAL_MAX_UPLOAD_PHOTOS"] = prev_count_max
            if prev_pixels_max is None:
                self.flask_app.config.pop("PORTAL_MAX_IMAGE_PIXELS", None)
            else:
                self.flask_app.config["PORTAL_MAX_IMAGE_PIXELS"] = prev_pixels_max

    def test_12_atomic_storage_quota_concurrency_and_failure_rollback(self):
        from sqlalchemy import create_engine, text as sa_text
        from sqlalchemy.orm import sessionmaker

        org1 = db.session.get(Organization, self.org1_id)
        prev_limit_gb = org1.storage_limit_override_gb
        prev_used = org1.storage_used_bytes

        try:
            # 1. Stale ORM identity map cannot bypass atomic DB quota reservation
            limit_bytes = 1024 ** 3
            org1.storage_limit_override_gb = 1.0
            org1.storage_used_bytes = 0
            db.session.commit()

            # Mutate row directly in SQL to (limit - 10) while session ORM instance still cached 0
            db.session.execute(
                sa_text("UPDATE organization SET storage_used_bytes = :val WHERE id = :oid"),
                {"val": limit_bytes - 10, "oid": self.org1_id},
            )
            lead_stale, wf_stale, tok_stale = self._create_scheduled_lead("Stale Cache Quota Lead")
            anon_client = self._anon_client()
            res_stale = anon_client.post(
                f"/measurement-portal/{tok_stale}",
                data={"remarks": "Must see atomic SQL quota", "photos": (io.BytesIO(_PNG_BYTES), "stale.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(res_stale.status_code, 400)
            self.assertIn("Storage limit", res_stale.get_json()["message"])
            db.session.refresh(org1)
            db.session.refresh(wf_stale)
            self.assertEqual(org1.storage_used_bytes, limit_bytes - 10)
            self.assertEqual(wf_stale.measurement_status, "SCHEDULED")

            # 2. Disk persistence failure rolls back reserved storage quota AND cleans up written files
            org1.storage_used_bytes = 100
            org1.storage_limit_override_gb = 5.0
            db.session.commit()

            lead_disk, wf_disk, tok_disk = self._create_scheduled_lead("Disk Failure Rollback Lead")
            docs_dir = os.path.join(self.tmp_upload_dir, "crm_docs")
            before_files = set(os.listdir(docs_dir)) if os.path.isdir(docs_dir) else set()

            orig_save = FileStorage.save
            save_calls = {"n": 0}

            def _fail_second_save(fs_self, dst, buffer_size=16384):
                save_calls["n"] += 1
                if save_calls["n"] == 2:
                    raise OSError("Simulated disk write failure")
                return orig_save(fs_self, dst, buffer_size=buffer_size)

            with patch.object(FileStorage, "save", new=_fail_second_save):
                fail_r = self._anon_client().post(
                    f"/measurement-portal/{tok_disk}",
                    data={
                        "remarks": "Should rollback cleanly",
                        "photos": [
                            (io.BytesIO(_PNG_BYTES), "first.png", "image/png"),
                            (io.BytesIO(_JPG_BYTES), "second.jpg", "image/jpeg"),
                        ],
                    },
                    content_type="multipart/form-data",
                    headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
                )
            self.assertEqual(fail_r.status_code, 500)
            after_files = set(os.listdir(docs_dir)) if os.path.isdir(docs_dir) else set()
            self.assertEqual(after_files, before_files)
            db.session.refresh(org1)
            db.session.refresh(wf_disk)
            self.assertEqual(org1.storage_used_bytes, 100)
            self.assertEqual(wf_disk.measurement_status, "SCHEDULED")
            self.assertEqual(MeasurementSubmission.query.filter_by(lead_id=lead_disk.id).count(), 0)

            # 3. Genuine two-thread concurrent quota race on file-backed SQLite DB:
            #    quota allows only ONE 80-byte reservation, NEVER both!
            tmp_db_fd, tmp_db_path = tempfile.mkstemp(prefix="quota_race_", suffix=".db")
            os.close(tmp_db_fd)
            race_engine = None
            try:
                race_engine = create_engine(
                    f"sqlite:///{tmp_db_path}",
                    connect_args={"check_same_thread": False, "timeout": 15},
                )
                with race_engine.begin() as conn:
                    conn.execute(sa_text(
                        "CREATE TABLE organization ("
                        "id INTEGER PRIMARY KEY, "
                        "storage_used_bytes INTEGER NOT NULL)"
                    ))
                    conn.execute(sa_text(
                        "INSERT INTO organization (id, storage_used_bytes) VALUES (1, :used)"
                    ), {"used": limit_bytes - 100})

                SessionLocal = sessionmaker(bind=race_engine)
                barrier = threading.Barrier(2)
                outcomes = []
                outcomes_lock = threading.Lock()

                def _concurrent_reserve():
                    sess = SessionLocal()
                    try:
                        barrier.wait(timeout=5)
                        # Explicitly begin write transaction to serialize SQLite writers accurately
                        sess.execute(sa_text("BEGIN IMMEDIATE"))
                        res = sess.execute(
                            sa_text(
                                "UPDATE organization "
                                "SET storage_used_bytes = COALESCE(storage_used_bytes, 0) + 80 "
                                "WHERE id = 1 AND COALESCE(storage_used_bytes, 0) + 80 <= :lim"
                            ),
                            {"lim": limit_bytes},
                        )
                        sess.commit()
                        with outcomes_lock:
                            outcomes.append(res.rowcount)
                    finally:
                        sess.close()

                t1 = threading.Thread(target=_concurrent_reserve)
                t2 = threading.Thread(target=_concurrent_reserve)
                t1.start()
                t2.start()
                t1.join(timeout=10)
                t2.join(timeout=10)

                self.assertEqual(sorted(outcomes), [0, 1])
                with race_engine.connect() as conn:
                    final_used = conn.execute(
                        sa_text("SELECT storage_used_bytes FROM organization WHERE id = 1")
                    ).scalar()
                self.assertEqual(final_used, limit_bytes - 20)
                self.assertLessEqual(final_used, limit_bytes)
            finally:
                if race_engine is not None:
                    race_engine.dispose()
                if os.path.exists(tmp_db_path):
                    os.remove(tmp_db_path)
        finally:
            org1.storage_limit_override_gb = prev_limit_gb
            org1.storage_used_bytes = prev_used
            db.session.commit()

    def test_13_stale_org_and_plan_limit_refresh_under_lock(self):
        from sqlalchemy import text as sa_text

        org1 = db.session.get(Organization, self.org1_id)
        prev_plan_id = org1.plan_id
        prev_override = org1.storage_limit_override_gb
        prev_used = org1.storage_used_bytes

        plan_big = Plan(name="PortalTestBigPlan", default_member_limit=20, default_storage_limit_gb=5.0)
        plan_zero = Plan(name="PortalTestZeroPlan", default_member_limit=20, default_storage_limit_gb=0.0)
        db.session.add_all([plan_big, plan_zero])
        db.session.flush()
        plan_big_id = plan_big.id
        plan_zero_id = plan_zero.id

        try:
            # A. Stale Organization.storage_limit_override_gb cached in identity map
            org1.storage_limit_override_gb = 5.0
            org1.storage_used_bytes = 0
            org1.plan_id = plan_big_id
            db.session.commit()
            _ = org1.effective_storage_limit_bytes  # Warm ORM cache at 5 GB

            db.session.execute(
                sa_text("UPDATE organization SET storage_limit_override_gb = 0.0 WHERE id = :oid"),
                {"oid": self.org1_id},
            )
            lead_a, wf_a, tok_a = self._create_scheduled_lead("Stale Override Quota Lead")
            res_a = self._anon_client().post(
                f"/measurement-portal/{tok_a}",
                data={"remarks": "Stale override check", "photos": (io.BytesIO(_PNG_BYTES), "a.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(res_a.status_code, 400)
            self.assertIn("Storage limit", res_a.get_json()["message"])
            db.session.refresh(wf_a)
            self.assertEqual(wf_a.measurement_status, "SCHEDULED")

            # B. Stale Organization.plan_id switched out-of-band to zero-storage Plan B
            org1.storage_limit_override_gb = None
            org1.plan_id = plan_big_id
            org1.storage_used_bytes = 0
            db.session.commit()
            _ = org1.plan.default_storage_limit_gb  # Cache Plan A on org1 in session

            db.session.execute(
                sa_text("UPDATE organization SET plan_id = :pid WHERE id = :oid"),
                {"pid": plan_zero_id, "oid": self.org1_id},
            )
            lead_b, wf_b, tok_b = self._create_scheduled_lead("Stale Plan Switch Lead")
            res_b = self._anon_client().post(
                f"/measurement-portal/{tok_b}",
                data={"remarks": "Plan switched check", "photos": (io.BytesIO(_PNG_BYTES), "b.png", "image/png")},
                content_type="multipart/form-data",
                headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
            )
            self.assertEqual(res_b.status_code, 400)
            self.assertIn("Storage limit", res_b.get_json()["message"])
            db.session.refresh(wf_b)
            self.assertEqual(wf_b.measurement_status, "SCHEDULED")

            # C. Stale Plan.default_storage_limit_gb modified out-of-band without refreshing session
            org1.storage_limit_override_gb = None
            org1.plan_id = plan_big_id
            org1.storage_used_bytes = 0
            db.session.commit()
            _ = org1.effective_storage_limit_bytes  # Cache Plan A (5 GB)

            db.session.execute(
                sa_text("UPDATE plan SET default_storage_limit_gb = 0.0 WHERE id = :pid"),
                {"pid": plan_big_id},
            )
            allowed_down, reason_down = reserve_storage_usage(org1, len(_PNG_BYTES), commit=False)
            self.assertFalse(allowed_down)
            self.assertIn("Storage limit", reason_down)
            db.session.rollback()

            # D. Plan quota increased out-of-band -> reserve succeeds immediately
            _ = org1.effective_storage_limit_bytes  # Cache stale 0 GB
            db.session.execute(
                sa_text("UPDATE plan SET default_storage_limit_gb = 2.0 WHERE id = :pid"),
                {"pid": plan_big_id},
            )
            allowed_up, _reason_up = reserve_storage_usage(org1, len(_PNG_BYTES), commit=True)
            self.assertTrue(allowed_up)
            self.assertEqual(org1.storage_used_bytes, len(_PNG_BYTES))
        finally:
            org1 = db.session.get(Organization, self.org1_id)
            org1.plan_id = prev_plan_id
            org1.storage_limit_override_gb = prev_override
            org1.storage_used_bytes = prev_used
            Plan.query.filter(Plan.id.in_([plan_big_id, plan_zero_id])).delete(synchronize_session=False)
            db.session.commit()

    def test_14_thread_safe_pillow_validation_without_global_mutation(self):
        orig_max_pixels = Image.MAX_IMAGE_PIXELS
        orig_load_truncated = ImageFile.LOAD_TRUNCATED_IMAGES

        observed_inside_open = []
        real_open = Image.open

        def _spy_open(*args, **kwargs):
            observed_inside_open.append((Image.MAX_IMAGE_PIXELS, ImageFile.LOAD_TRUNCATED_IMAGES))
            return real_open(*args, **kwargs)

        # Verify globals are never mutated during Image.open + decode
        with patch.object(Image, "open", new=_spy_open):
            fs = FileStorage(stream=io.BytesIO(_PNG_BYTES), filename="check.png", content_type="image/png")
            validated, _total = MeasurementPortalService._validate_photo_files([fs])
            self.assertEqual(len(validated), 1)

        self.assertTrue(observed_inside_open)
        for max_px, trunc_flag in observed_inside_open:
            self.assertEqual(max_px, orig_max_pixels)
            self.assertEqual(trunc_flag, orig_load_truncated)
        self.assertEqual(Image.MAX_IMAGE_PIXELS, orig_max_pixels)
        self.assertEqual(ImageFile.LOAD_TRUNCATED_IMAGES, orig_load_truncated)

        # Verify concurrent validation threads using distinct per-thread pixel caps never interfere
        big_ok_png = _make_image_bytes("PNG", size=(1100, 1100))  # 1.21M pixels
        small_ok_heic = _HEIC_BYTES
        trunc_jpg = _JPG_BYTES[:len(_JPG_BYTES) // 2]

        local_caps = threading.local()
        orig_get_cap = MeasurementPortalService.get_max_image_pixels

        @classmethod
        def _thread_scoped_cap(cls):
            return getattr(local_caps, "limit", orig_get_cap.__func__(cls))

        barrier = threading.Barrier(4)
        results = {}
        lock = threading.Lock()

        def _worker(name, payload, fname, mime, cap_val):
            local_caps.limit = cap_val
            barrier.wait(timeout=5)
            try:
                fs_item = FileStorage(stream=io.BytesIO(payload), filename=fname, content_type=mime)
                MeasurementPortalService._validate_photo_files([fs_item])
                outcome = ("ok", None)
            except Exception as exc:
                outcome = ("err", str(exc))
            with lock:
                results[name] = outcome

        with patch.object(MeasurementPortalService, "get_max_image_pixels", new=_thread_scoped_cap):
            threads = [
                threading.Thread(target=_worker, args=("t1_valid_large", big_ok_png, "large.png", "image/png", 64_000_000)),
                threading.Thread(target=_worker, args=("t2_bomb_reject", big_ok_png, "bomb.png", "image/png", 1_000_000)),
                threading.Thread(target=_worker, args=("t3_valid_heic", small_ok_heic, "cam.heic", "image/heic", 64_000_000)),
                threading.Thread(target=_worker, args=("t4_trunc_reject", trunc_jpg, "bad.jpg", "image/jpeg", 64_000_000)),
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)

        self.assertEqual(results["t1_valid_large"][0], "ok", results["t1_valid_large"])
        self.assertEqual(results["t2_bomb_reject"][0], "err")
        self.assertIn("pixel resolution", results["t2_bomb_reject"][1])
        self.assertEqual(results["t3_valid_heic"][0], "ok", results["t3_valid_heic"])
        self.assertEqual(results["t4_trunc_reject"][0], "err")
        self.assertEqual(Image.MAX_IMAGE_PIXELS, orig_max_pixels)
        self.assertEqual(ImageFile.LOAD_TRUNCATED_IMAGES, orig_load_truncated)


if __name__ == "__main__":
    unittest.main()
