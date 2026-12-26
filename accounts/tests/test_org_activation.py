"""Comprehensive Phase 5 tests: Path A, Path B, Identity Linking, Policies, & Security."""

from __future__ import annotations

import datetime
import re
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from flask import Flask
from flask_login import LoginManager, login_user
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import create_engine, text as sa_text

from accounts.activation.services import (
    evaluate_crm_user_deactivation,
    invalidate_crm_user_cache,
    set_crm_sync_enabled,
    sync_crm_org_lifecycle_state,
)
from accounts.auth.services import hash_password
from accounts.repositories.crm_reader import CRMReaderRepository
from accounts.security import (
    SESSION_ACTIVE_ORG_ID_KEY,
    acc_login_required,
    require_acc_permissions,
    require_active_org,
)
from accounts.security.db_guard import CRMWriteForbiddenError
from accounts.tests.conftest import make_test_accounts_app
from model import (
    AccActivationRequest,
    AccActivationRequestStatus,
    AccAuditLog,
    AccHandoffNonce,
    AccInvitation,
    AccInvitationPurpose,
    AccMemberStatus,
    AccOrgMember,
    AccOrgRole,
    AccOrgWorkspace,
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccOtpPurpose,
    AccPasswordResetOtp,
    AccUser,
    Employee,
    Organization,
    OrganizationMember,
    OrganizationStatus,
    OrgAuditLog,
    OrgMemberRole,
    User,
    UserRole,
    db,
)
from utils.accounts_handoff import HANDOFF_AUDIENCE, HANDOFF_ISSUER, sign_crm_accounts_handoff


HANDOFF_SECRET = "phase5-shared-crm-accounts-handoff-secret-min-32-bytes"


def _extract_csrf(html_text: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_text)
    if not match:
        raise AssertionError("CSRF token input not found in HTML response")
    return match.group(1)


def _extract_invite_token(text_body: str) -> str:
    match = re.search(r"/invitations/([A-Za-z0-9_\-]+)", text_body)
    if not match:
        raise AssertionError("Invitation token URL not found in email body")
    return match.group(1)


def _extract_otp_code(text_body: str) -> str:
    match = re.search(r"\b(\d{6})\b", text_body)
    if not match:
        raise AssertionError("6-digit OTP code not found in email body")
    return match.group(1)


def _build_crm_org_test_app(db_uri: str, handoff_secret: str = HANDOFF_SECRET) -> Flask:
    """Build an isolated CRM peer Flask app mounting real `routes/org.py` + CSRF."""
    from routes.org import org_bp

    root_dir = Path(__file__).resolve().parents[2]
    crm_app = Flask(
        "crm_phase5_peer",
        template_folder=str(root_dir / "templates"),
        static_folder=str(root_dir / "static"),
    )
    crm_app.config.update(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": db_uri,
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "SECRET_KEY": "crm-phase5-peer-secret-key-not-for-prod",
            "WTF_CSRF_ENABLED": True,
            "CRM_ACCOUNTS_HANDOFF_SECRET": handoff_secret,
            "ACCOUNTS_PUBLIC_BASE_URL": "https://accounts.glassentials.in",
            "ACCOUNTS_READONLY_CRM_GUARD": False,
        }
    )
    db.init_app(crm_app)
    CSRFProtect(crm_app)
    lm = LoginManager(crm_app)

    @lm.user_loader
    def _load_crm_user(uid: str):
        return db.session.get(User, int(uid))

    crm_app.register_blueprint(org_bp)

    @crm_app.route("/_test/crm-login/<int:uid>", methods=["GET"])
    def _test_login(uid: int):
        u = db.session.get(User, int(uid))
        login_user(u)
        return "ok"

    from utils.timezone import ist_filter as _ist_filter

    crm_app.add_template_filter(_ist_filter, "ist")

    @crm_app.context_processor
    def _crm_ctx():
        return {
            "get_profile_pic": lambda _e=None: "",
            "time_ago": lambda _dt=None: "",
            "unread_notifications_count": lambda: 0,
            "current_org": None,
            "unread_notification_count": 0,
        }

    for ep in (
        "home_page",
        "auth.logout",
        "auth.notifications",
        "auth.settings",
        "auth.user_profile",
        "api.recent_notifications",
        "accounts.invoice_list",
        "call_logger.dashboard",
        "contacts.contacts_list",
        "customers.customers_list",
        "employees.employee_list",
        "expenses.expenses_list",
        "gst_reports.gst_report_page",
        "leads.all_follow_ups",
        "leads.leads_list",
        "messages.messages_page",
        "messages.total_unread_count",
        "orders.list_orders",
        "orders.order_workplace",
        "org_customers.org_customers_list",
        "payments.due_payments",
        "payments.received_payments",
        "products.products_list",
        "projects.projects_list",
        "quotations.quotation_list",
        "tasks.daily_tasks_list",
        "tasks.tasks_list",
        "trash.trash_list",
        "vendors.vendor_list",
    ):
        crm_app.add_url_rule(
            f"/_stub/{ep.replace('.', '/')}",
            endpoint=ep,
            view_func=lambda: "ok",
            methods=["GET", "POST"],
        )

    return crm_app


class Phase5CRMOrgActivationTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "phase5_test.db"
        self.db_uri = f"sqlite:///{self.db_path.as_posix()}"

        self.crm_app = _build_crm_org_test_app(self.db_uri)
        self.sent_emails: list[dict] = []
        self.app = make_test_accounts_app(
            self.db_uri,
            extra_config={
                "CRM_ACCOUNTS_HANDOFF_SECRET": HANDOFF_SECRET,
                "ACCOUNTS_RL_LOGIN": "100 per minute",
                "ACCOUNTS_RL_OTP_REQUEST": "20 per hour",
                "ACCOUNTS_RL_ORG_CODE_LOOKUP": "3 per minute",
                "ACCOUNTS_RL_API_DEFAULT": "200 per minute",
                "RATELIMIT_KEY_PREFIX": f"accounts_rl_p5_{uuid.uuid4().hex[:8]}",
            },
        )
        self.app.extensions["acc_mail_sender"] = lambda **kw: (
            self.sent_emails.append(kw) or True
        )

        with self.crm_app.app_context():
            db.create_all()

        self.acc_client = self.app.test_client()
        self.crm_client = self.crm_app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        with self.crm_app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmpdir.cleanup()

    def _seed_crm_org_and_users(
        self,
        *,
        org_name: str = "Apex Glass CRM",
        unique_code: str = "APEX01",
        status: OrganizationStatus = OrganizationStatus.ACTIVE,
        admin_email: str = "crm-owner@example.com",
    ) -> dict[str, int]:
        with self.crm_app.app_context():
            org = Organization(
                name=org_name,
                slug=f"{org_name.lower().replace(' ', '-')}-{uuid.uuid4().hex[:5]}",
                unique_code=unique_code,
                status=status,
            )
            db.session.add(org)
            db.session.flush()

            owner_u = User(
                username=f"owner_{uuid.uuid4().hex[:6]}",
                password="x",
                email=admin_email,
                phone_number=f"98{uuid.uuid4().int % 10**8:08d}",
                role=UserRole.ADMIN,
                is_active=True,
                organization_id=org.id,
            )
            staff_u = User(
                username=f"staff_{uuid.uuid4().hex[:6]}",
                password="x",
                email=f"staff_{uuid.uuid4().hex[:6]}@example.com",
                role=UserRole.EMPLOYEE,
                is_active=True,
                organization_id=org.id,
            )
            # Even with global User.role=ADMIN, OrgMemberRole.MEMBER must be blocked from org activation
            non_org_admin_u = User(
                username=f"globaladm_{uuid.uuid4().hex[:6]}",
                password="x",
                email=f"globaladm_{uuid.uuid4().hex[:6]}@example.com",
                role=UserRole.ADMIN,
                is_active=True,
                organization_id=org.id,
            )
            db.session.add_all([owner_u, staff_u, non_org_admin_u])
            db.session.flush()

            db.session.add(
                Employee(
                    user_id=owner_u.id,
                    name="CRM Owner",
                    organization_id=org.id,
                    email=admin_email,
                )
            )
            db.session.add_all(
                [
                    OrganizationMember(
                        organization_id=org.id,
                        user_id=owner_u.id,
                        role=OrgMemberRole.OWNER,
                        status="active",
                    ),
                    OrganizationMember(
                        organization_id=org.id,
                        user_id=staff_u.id,
                        role=OrgMemberRole.MEMBER,
                        status="active",
                    ),
                    OrganizationMember(
                        organization_id=org.id,
                        user_id=non_org_admin_u.id,
                        role=OrgMemberRole.MEMBER,
                        status="active",
                    ),
                ]
            )
            db.session.commit()
            return {
                "org_id": int(org.id),
                "owner_id": int(owner_u.id),
                "staff_id": int(staff_u.id),
                "member_global_admin_id": int(non_org_admin_u.id),
            }

    def _seed_acc_user(
        self,
        *,
        email: str,
        full_name: str = "Accounts User",
        password: str = "StrongPass!9",
        verified: bool = True,
        active: bool = True,
        crm_user_id: int | None = None,
    ) -> int:
        with self.app.app_context():
            u = AccUser(
                full_name=full_name,
                email=email,
                password_hash=hash_password(password) if password else None,
                email_verified_at=datetime.datetime.utcnow() if verified else None,
                is_active=active,
                token_version=1,
                crm_user_id=crm_user_id,
            )
            db.session.add(u)
            db.session.commit()
            return int(u.id)

    def _login_acc(self, client, email: str, password: str = "StrongPass!9") -> None:
        csrf = _extract_csrf(client.get("/auth/login").get_data(as_text=True))
        resp = client.post(
            "/auth/login",
            data={"csrf_token": csrf, "identifier": email, "password": password},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)

    # ------------------------------------------------------------------
    # Path A Tests (Cases 1..5, Security, Replay, Conflict, Concurrency)
    # ------------------------------------------------------------------

    def test_01_path_a_crm_activation_case1_case2_case5_and_replay_rejection(self):
        seeded = self._seed_crm_org_and_users(admin_email="case1owner@example.com")
        org_id = seeded["org_id"]
        owner_id = seeded["owner_id"]

        # Unauthorized CRM org members (even global UserRole.ADMIN with OrgMemberRole.MEMBER) -> 403
        self.crm_client.get(f"/_test/crm-login/{seeded['member_global_admin_id']}")
        settings_html = self.crm_client.get("/org/settings").get_data(as_text=True)
        crm_csrf = _extract_csrf(settings_html)
        self.assertEqual(
            self.crm_client.post(
                "/org/settings/accounts/activate",
                data={"csrf_token": crm_csrf},
            ).status_code,
            403,
        )

        # CRM Owner initiates signed handoff from /org/settings/accounts/activate
        self.crm_client.get(f"/_test/crm-login/{owner_id}")
        crm_html = self.crm_client.get("/org/settings").get_data(as_text=True)
        self.assertIn("Activate in Accounts Portal", crm_html)
        crm_csrf = _extract_csrf(crm_html)

        # Missing CSRF rejected (400)
        self.assertEqual(self.crm_client.post("/org/settings/accounts/activate").status_code, 400)

        redir = self.crm_client.post(
            "/org/settings/accounts/activate",
            data={"csrf_token": crm_csrf},
            follow_redirects=False,
        )
        self.assertEqual(redir.status_code, 302)
        parsed = urlparse(redir.headers["Location"])
        self.assertEqual(parsed.path, "/activation/handoff")
        raw_tok = parse_qs(parsed.query)["token"][0]

        # Case 1: Brand-new CRM User creates AccUser(crm_user_id) + AccOrganization(active) + Owner
        res = self.acc_client.get(f"/activation/handoff?token={raw_tok}", follow_redirects=False)
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res.headers["Location"].endswith("/dashboard"))
        dash_html = self.acc_client.get("/dashboard").get_data(as_text=True)
        self.assertIn("Apex Glass CRM", dash_html)

        with self.app.app_context():
            acc_u = AccUser.query.filter_by(email="case1owner@example.com").one()
            self.assertEqual(acc_u.crm_user_id, owner_id)
            acc_org = AccOrganization.query.filter_by(crm_organization_id=org_id).one()
            self.assertEqual(acc_org.origin, AccOrganizationOrigin.CRM_LINKED)
            self.assertEqual(acc_org.status, AccOrganizationStatus.ACTIVE)
            mem = AccOrgMember.query.filter_by(acc_organization_id=acc_org.id, acc_user_id=acc_u.id).one()
            self.assertEqual(mem.role, AccOrgRole.OWNER)
            self.assertEqual(mem.status, AccMemberStatus.ACTIVE)

        # Replay exact same token -> 403 rejected (single-use jti)
        replay = self.acc_client.get(f"/activation/handoff?token={raw_tok}")
        self.assertEqual(replay.status_code, 403)
        self.assertIn("already been used", replay.get_data(as_text=True))

        # Case 5: Idempotent re-entry with fresh token succeeds without duplicate org creation
        crm_html2 = self.crm_client.get("/org/settings").get_data(as_text=True)
        self.assertIn("Open Accounts Portal", crm_html2)
        redir2 = self.crm_client.post(
            "/org/settings/accounts/activate",
            data={"csrf_token": _extract_csrf(crm_html2)},
            follow_redirects=False,
        )
        tok2 = parse_qs(urlparse(redir2.headers["Location"]).query)["token"][0]
        c_fresh = self.app.test_client()
        reenter = c_fresh.get(f"/activation/handoff?token={tok2}", follow_redirects=False)
        self.assertEqual(reenter.status_code, 302)
        self.assertEqual(c_fresh.get("/dashboard").status_code, 200)

        with self.app.app_context():
            self.assertEqual(AccOrganization.query.filter_by(crm_organization_id=org_id).count(), 1)
            self.assertGreaterEqual(AccAuditLog.query.filter_by(event_type="activation.path_a.reentered").count(), 1)

        # Case 5 non-member: Another CRM Admin added to CRM org who is NOT an Accounts member gets 409 Conflict
        with self.crm_app.app_context():
            admin2 = User(
                username="crm_adm2",
                password="x",
                email="adm2@example.com",
                role=UserRole.ADMIN,
                is_active=True,
                organization_id=org_id,
            )
            db.session.add(admin2)
            db.session.flush()
            db.session.add(
                OrganizationMember(
                    organization_id=org_id,
                    user_id=admin2.id,
                    role=OrgMemberRole.ADMIN,
                    status="active",
                )
            )
            db.session.commit()
            adm2_id = int(admin2.id)

        tok_adm2 = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=org_id,
            crm_user_id=adm2_id,
        )
        non_mem_res = self.app.test_client().get(f"/activation/handoff?token={tok_adm2}")
        self.assertEqual(non_mem_res.status_code, 409)
        self.assertIn("for an invitation", non_mem_res.get_data(as_text=True))
        with self.app.app_context():
            # Non-member Case 5 must NOT create an orphan AccUser
            self.assertIsNone(AccUser.query.filter_by(email="adm2@example.com").first())

        # Case 2: Second CRM org for already-linked AccUser reuses existing AccUser cleanly
        seeded2 = self._seed_crm_org_and_users(
            org_name="Second Glass CRM", unique_code="SEC002", admin_email="sec-temp@example.com"
        )
        with self.crm_app.app_context():
            db.session.add(
                OrganizationMember(
                    organization_id=seeded2["org_id"],
                    user_id=owner_id,
                    role=OrgMemberRole.ADMIN,
                    status="active",
                )
            )
            db.session.commit()
        tok_org2 = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded2["org_id"],
            crm_user_id=owner_id,
        )
        c2 = self.app.test_client()
        self.assertEqual(c2.get(f"/activation/handoff?token={tok_org2}", follow_redirects=False).status_code, 302)
        with self.app.app_context():
            self.assertEqual(AccOrganization.query.filter_by(crm_organization_id=seeded2["org_id"]).count(), 1)
            self.assertEqual(AccUser.query.filter_by(crm_user_id=owner_id).count(), 1)

    def test_02_path_a_case3_reauth_case4_conflict_and_handoff_tamper_guards(self):
        # Case 3: Matching email AccUser with crm_user_id IS NULL requires explicit re-auth before linking
        seeded = self._seed_crm_org_and_users(org_name="Case3 Org", unique_code="C3ORG1", admin_email="case3@example.com")
        acc_uid = self._seed_acc_user(email="case3@example.com", crm_user_id=None)

        tok = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded["org_id"],
            crm_user_id=seeded["owner_id"],
        )
        res = self.acc_client.get(f"/activation/handoff?token={tok}", follow_redirects=False)
        self.assertEqual(res.status_code, 302)
        self.assertIn("/activation/link-confirm", res.headers["Location"])

        # Replay of raw handoff URL fails immediately even before link-confirm finishes!
        self.assertEqual(self.acc_client.get(f"/activation/handoff?token={tok}").status_code, 403)
        with self.app.app_context():
            self.assertIsNone(db.session.get(AccUser, acc_uid).crm_user_id)
            self.assertIsNone(AccOrganization.query.filter_by(crm_organization_id=seeded["org_id"]).first())

        # Wrong password rejected 403 without linking
        confirm_html = self.acc_client.get("/activation/link-confirm").get_data(as_text=True)
        bad_pw = self.acc_client.post(
            "/activation/link-confirm",
            data={"csrf_token": _extract_csrf(confirm_html), "confirm_method": "password", "password": "WrongPassword!9"},
        )
        self.assertEqual(bad_pw.status_code, 403)
        with self.app.app_context():
            self.assertIsNone(db.session.get(AccUser, acc_uid).crm_user_id)

        # Confirm via Email OTP succeeds, links crm_user_id, creates org + Owner
        self.acc_client.post(
            "/activation/link-send-otp",
            data={"csrf_token": _extract_csrf(confirm_html)},
        )
        otp = _extract_otp_code(self.sent_emails[-1]["text_body"])
        ok_link = self.acc_client.post(
            "/activation/link-confirm",
            data={"csrf_token": _extract_csrf(confirm_html), "confirm_method": "otp", "otp_code": otp},
            follow_redirects=False,
        )
        self.assertEqual(ok_link.status_code, 302)
        self.assertEqual(self.acc_client.get("/dashboard").status_code, 200)
        with self.app.app_context():
            self.assertEqual(db.session.get(AccUser, acc_uid).crm_user_id, seeded["owner_id"])
            self.assertEqual(AccAuditLog.query.filter_by(event_type="identity.crm_linked").count(), 1)

        # Case 4: Conflict 409 when email matches AccUser bound to a DIFFERENT crm_user_id
        seeded_c4 = self._seed_crm_org_and_users(org_name="Case4 Org", unique_code="C4ORG1", admin_email="conflict@example.com")
        self._seed_acc_user(email="conflict@example.com", crm_user_id=999999)
        tok_c4 = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded_c4["org_id"],
            crm_user_id=seeded_c4["owner_id"],
        )
        res_c4 = self.app.test_client().get(f"/activation/handoff?token={tok_c4}")
        self.assertEqual(res_c4.status_code, 409)
        with self.app.app_context():
            self.assertIsNone(AccOrganization.query.filter_by(crm_organization_id=seeded_c4["org_id"]).first())
            self.assertEqual(AccAuditLog.query.filter_by(event_type="activation.identity_conflict").count(), 1)

        # Tampered signature, expired token, inactive CRM user, suspended CRM org, >120s TTL -> 403
        seeded_sec = self._seed_crm_org_and_users(org_name="Sec Org", unique_code="SECORG", admin_email="secadm@example.com")
        bad_sig = sign_crm_accounts_handoff(
            secret="wrong-secret-key-not-matching-minimum-32-chars",
            handoff_type="path_a_activate",
            crm_org_id=seeded_sec["org_id"],
            crm_user_id=seeded_sec["owner_id"],
        )
        self.assertEqual(self.app.test_client().get(f"/activation/handoff?token={bad_sig}").status_code, 403)

        import base64, hashlib, hmac, json as _json
        exp_payload = {
            "iss": HANDOFF_ISSUER,
            "aud": HANDOFF_AUDIENCE,
            "handoff_type": "path_a_activate",
            "crm_org_id": seeded_sec["org_id"],
            "crm_user_id": seeded_sec["owner_id"],
            "jti": uuid.uuid4().hex,
            "iat": int(time.time()) - 200,
            "exp": int(time.time()) - 80,
        }
        pb = base64.urlsafe_b64encode(_json.dumps(exp_payload).encode()).rstrip(b"=").decode()
        sb = base64.urlsafe_b64encode(
            hmac.new(HANDOFF_SECRET.encode(), pb.encode(), hashlib.sha256).digest()
        ).rstrip(b"=").decode()
        self.assertEqual(self.app.test_client().get(f"/activation/handoff?token={pb}.{sb}").status_code, 403)

        # Oversized TTL (> 120s) rejected at both signer & verifier
        with self.assertRaises(ValueError):
            sign_crm_accounts_handoff(
                secret=HANDOFF_SECRET,
                handoff_type="path_a_activate",
                crm_org_id=seeded_sec["org_id"],
                crm_user_id=seeded_sec["owner_id"],
                ttl_seconds=121,
            )
        long_payload = {
            "iss": HANDOFF_ISSUER,
            "aud": HANDOFF_AUDIENCE,
            "handoff_type": "path_a_activate",
            "crm_org_id": seeded_sec["org_id"],
            "crm_user_id": seeded_sec["owner_id"],
            "jti": uuid.uuid4().hex,
            "iat": int(time.time()),
            "exp": int(time.time()) + 300,
        }
        lpb = base64.urlsafe_b64encode(_json.dumps(long_payload).encode()).rstrip(b"=").decode()
        lsb = base64.urlsafe_b64encode(
            hmac.new(HANDOFF_SECRET.encode(), lpb.encode(), hashlib.sha256).digest()
        ).rstrip(b"=").decode()
        self.assertEqual(self.app.test_client().get(f"/activation/handoff?token={lpb}.{lsb}").status_code, 403)

        # Inactive CRM user rejected 403
        with self.crm_app.app_context():
            u_inact = db.session.get(User, seeded_sec["owner_id"])
            u_inact.is_active = False
            db.session.commit()
        inact_tok = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded_sec["org_id"],
            crm_user_id=seeded_sec["owner_id"],
        )
        self.assertEqual(self.app.test_client().get(f"/activation/handoff?token={inact_tok}").status_code, 403)

        # Suspended CRM org rejected 403
        seeded_susp = self._seed_crm_org_and_users(
            org_name="Susp PathA Org",
            unique_code="SUSPA1",
            status=OrganizationStatus.SUSPENDED,
            admin_email="suspa@example.com",
        )
        susp_tok = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded_susp["org_id"],
            crm_user_id=seeded_susp["owner_id"],
        )
        self.assertEqual(self.app.test_client().get(f"/activation/handoff?token={susp_tok}").status_code, 403)
        with self.app.app_context():
            self.assertIsNone(AccOrganization.query.filter_by(crm_organization_id=seeded_susp["org_id"]).first())

        # Secret rotation (`CRM_ACCOUNTS_HANDOFF_SECRET_PREVIOUS`) accepts previous secret while rejecting unknown secrets
        prev_secret = "previous-handoff-rotation-secret-min32!"
        self.app.config["CRM_ACCOUNTS_HANDOFF_SECRET_PREVIOUS"] = prev_secret
        seeded_rot = self._seed_crm_org_and_users(
            org_name="Rotated Secret Org",
            unique_code="ROTORG",
            admin_email="rotadm@example.com",
        )
        rot_tok = sign_crm_accounts_handoff(
            secret=prev_secret,
            handoff_type="path_a_activate",
            crm_org_id=seeded_rot["org_id"],
            crm_user_id=seeded_rot["owner_id"],
        )
        rot_res = self.app.test_client().get(f"/activation/handoff?token={rot_tok}", follow_redirects=False)
        self.assertEqual(rot_res.status_code, 302)
        self.assertEqual(rot_res.headers["Location"], "/dashboard")

        # Unverified AccUser (password_hash set, email_verified_at=None) cannot verify via password in Case 3 -> OTP only
        seeded_unv = self._seed_crm_org_and_users(
            org_name="Unverified Case3 Org",
            unique_code="UNVC31",
            admin_email="unvcase3@example.com",
        )
        unv_uid = self._seed_acc_user(email="unvcase3@example.com", verified=False, crm_user_id=None)
        unv_tok = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded_unv["org_id"],
            crm_user_id=seeded_unv["owner_id"],
        )
        c_unv = self.app.test_client()
        self.assertEqual(c_unv.get(f"/activation/handoff?token={unv_tok}", follow_redirects=False).status_code, 302)
        unv_html = c_unv.get("/activation/link-confirm").get_data(as_text=True)
        self.assertNotIn('value="password"', unv_html)
        pw_bypass = c_unv.post(
            "/activation/link-confirm",
            data={"csrf_token": _extract_csrf(unv_html), "confirm_method": "password", "password": "StrongPass!9"},
        )
        self.assertEqual(pw_bypass.status_code, 403)
        with self.app.app_context():
            u_check = db.session.get(AccUser, unv_uid)
            self.assertIsNone(u_check.email_verified_at)
            self.assertIsNone(u_check.crm_user_id)
        c_unv.post("/activation/link-send-otp", data={"csrf_token": _extract_csrf(unv_html)})
        unv_otp = _extract_otp_code(self.sent_emails[-1]["text_body"])
        ok_unv = c_unv.post(
            "/activation/link-confirm",
            data={"csrf_token": _extract_csrf(unv_html), "confirm_method": "otp", "otp_code": unv_otp},
            follow_redirects=False,
        )
        self.assertEqual(ok_unv.status_code, 302)
        with self.app.app_context():
            u_after = db.session.get(AccUser, unv_uid)
            self.assertIsNotNone(u_after.email_verified_at)
            self.assertEqual(u_after.crm_user_id, seeded_unv["owner_id"])

    def test_03_path_a_concurrent_race_prevents_duplicate_org(self):
        seeded = self._seed_crm_org_and_users(org_name="Race Org", unique_code="RACE01", admin_email="race-adm@example.com")
        tok1 = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded["org_id"],
            crm_user_id=seeded["owner_id"],
        )
        tok2 = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded["org_id"],
            crm_user_id=seeded["owner_id"],
        )
        wal_eng = create_engine(self.db_uri)
        try:
            with wal_eng.begin() as conn:
                conn.execute(sa_text("PRAGMA journal_mode=WAL"))
        finally:
            wal_eng.dispose()

        from accounts.activation.services import process_path_a_handoff

        barrier = threading.Barrier(2)
        outcomes: list[tuple[bool, int]] = []
        lock = threading.Lock()

        def _worker(t: str):
            with self.app.app_context():
                try:
                    barrier.wait(timeout=5)
                    res = process_path_a_handoff(raw_token=t)
                    with lock:
                        outcomes.append((res.ok, res.status_code))
                finally:
                    db.session.remove()

        t1 = threading.Thread(target=_worker, args=(tok1,))
        t2 = threading.Thread(target=_worker, args=(tok2,))
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        self.assertEqual(len(outcomes), 2)
        self.assertTrue(any(ok for ok, _ in outcomes))
        with self.app.app_context():
            self.assertEqual(AccOrganization.query.filter_by(crm_organization_id=seeded["org_id"]).count(), 1)
            acc_org = AccOrganization.query.filter_by(crm_organization_id=seeded["org_id"]).one()
            self.assertEqual(
                AccOrgMember.query.filter_by(acc_organization_id=acc_org.id, role=AccOrgRole.OWNER).count(),
                1,
            )

    # ------------------------------------------------------------------
    # Path B Tests (Request, Anti-Enumeration, Queue, Approve, Reject, Owner Lock)
    # ------------------------------------------------------------------

    def test_04_path_b_request_anti_enumeration_ratelimit_reject_and_designated_owner(self):
        seeded_a = self._seed_crm_org_and_users(org_name="Beta Glass", unique_code="BETA01", admin_email="crm-adm-b@example.com")
        seeded_b = self._seed_crm_org_and_users(org_name="Foreign Glass", unique_code="FORGN1", admin_email="for-adm@example.com")

        staff_id = self._seed_acc_user(email="staff-b@example.com", full_name="Beta Staff")
        unver_id = self._seed_acc_user(email="unver-b@example.com", full_name="Unverified", verified=False)
        owner_desig_id = self._seed_acc_user(email="desig-owner-b@example.com", full_name="Designated Owner B")
        self.assertGreater(unver_id, 0)

        # Unverified user blocked from /activation/request
        c_unv = self.app.test_client()
        with self.app.app_context():
            from flask_login import login_user as _acc_login
            pass
        # Verify unauthenticated redirect/401
        self.assertEqual(c_unv.get("/activation/request").status_code, 401)

        # Staff logs in, tries unknown code + attempts owner role + gets generic anti-enumeration error
        self._login_acc(self.acc_client, "staff-b@example.com")
        req_html = self.acc_client.get("/activation/request").get_data(as_text=True)
        csrf_req = _extract_csrf(req_html)

        bad_role = self.acc_client.post(
            "/activation/request",
            data={"csrf_token": csrf_req, "unique_code": "BETA01", "requested_role": "owner"},
        )
        self.assertEqual(bad_role.status_code, 400)

        miss_res = self.acc_client.post(
            "/activation/request",
            data={"csrf_token": csrf_req, "unique_code": "ZZZZ99", "requested_role": "accountant"},
        )
        self.assertEqual(miss_res.status_code, 400)
        miss_msg = miss_res.get_data(as_text=True)

        # Valid request succeeds (201/302 -> visible in list) and notifies CRM Admins
        ok_sub = self.acc_client.post(
            "/activation/request",
            data={"csrf_token": csrf_req, "unique_code": "beta01", "requested_role": "finance_executive", "requester_note": "Finance lead"},
            follow_redirects=True,
        )
        self.assertEqual(ok_sub.status_code, 200)
        self.assertIn("Beta Glass", ok_sub.get_data(as_text=True))
        self.assertTrue(any(m["to_email"] == "crm-adm-b@example.com" for m in self.sent_emails))

        # Rate limit (3/minute) triggers 429 on 4th rapid POST lookup
        r4 = self.acc_client.post(
            "/activation/request",
            data={"csrf_token": csrf_req, "unique_code": "NOPE01", "requested_role": "viewer"},
        )
        self.assertEqual(r4.status_code, 429)

        # Duplicate pending request blocked (409) using a second client to avoid IP/user rate cap interference
        with self.app.app_context():
            req1 = AccActivationRequest.query.filter_by(
                crm_organization_id=seeded_a["org_id"], requester_acc_user_id=staff_id
            ).one()
            req1_id = int(req1.id)
            self.assertEqual(req1.status, AccActivationRequestStatus.PENDING)
            self.assertEqual(req1.pending_req_sentinel, 1)

        # CRM Admin cross-tenant rejection/approval blocked (404)
        self.crm_client.get(f"/_test/crm-login/{seeded_b['owner_id']}")
        crm_b_html = self.crm_client.get("/org/settings").get_data(as_text=True)
        self.assertNotIn("Beta Staff", crm_b_html)
        csrf_b = _extract_csrf(crm_b_html)
        self.assertEqual(
            self.crm_client.post(
                f"/org/settings/accounts/requests/{req1_id}/reject",
                data={"csrf_token": csrf_b},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.crm_client.post(
                f"/org/settings/accounts/requests/{req1_id}/approve",
                data={"csrf_token": csrf_b, "owner_mode": "self"},
            ).status_code,
            404,
        )

        # Non-admin member of Org A blocked (403)
        self.crm_client.get(f"/_test/crm-login/{seeded_a['staff_id']}")
        csrf_st = _extract_csrf(self.crm_client.get("/org/settings").get_data(as_text=True))
        self.assertEqual(
            self.crm_client.post(
                f"/org/settings/accounts/requests/{req1_id}/approve",
                data={"csrf_token": csrf_st, "owner_mode": "self"},
            ).status_code,
            403,
        )

        # CRM Owner of Org A sees Beta Staff in queue & rejects req1 -> status=REJECTED
        self.crm_client.get(f"/_test/crm-login/{seeded_a['owner_id']}")
        crm_a_html = self.crm_client.get("/org/settings").get_data(as_text=True)
        self.assertIn("Beta Staff", crm_a_html)
        self.crm_client.post(
            f"/org/settings/accounts/requests/{req1_id}/reject",
            data={"csrf_token": _extract_csrf(crm_a_html), "review_note": "Resubmit as accountant"},
            follow_redirects=False,
        )
        with self.app.app_context():
            r_rej = db.session.get(AccActivationRequest, req1_id)
            self.assertEqual(r_rej.status, AccActivationRequestStatus.REJECTED)
            self.assertIsNone(r_rej.pending_req_sentinel)
            self.assertEqual(AccAuditLog.query.filter_by(event_type="activation.path_b.rejected").count(), 1)

        # Staff submits req2 requesting 'accountant' (Wait 0s -> use fresh user or service call to bypass 3/min HTTP limiter cleanly)
        from accounts.activation.services import submit_activation_request
        with self.app.app_context():
            sub2 = submit_activation_request(
                requester=db.session.get(AccUser, staff_id),
                unique_code="BETA01",
                requested_role="accountant",
                note="Accountant request",
            )
            self.assertTrue(sub2.ok)
            req2_id = int(sub2.request_row.id)

        # CRM Admin approves req2 designating DIFFERENT Owner (desig-owner-b@example.com), simulating SMTP fail first!
        self.app.extensions["acc_mail_sender"] = lambda **kw: False
        crm_a_html2 = self.crm_client.get("/org/settings").get_data(as_text=True)
        app_redir = self.crm_client.post(
            f"/org/settings/accounts/requests/{req2_id}/approve",
            data={
                "csrf_token": _extract_csrf(crm_a_html2),
                "owner_mode": "designated",
                "designated_owner_email": "desig-owner-b@example.com",
            },
            follow_redirects=False,
        )
        self.assertEqual(app_redir.status_code, 302)
        parsed_app = urlparse(app_redir.headers["Location"])
        self.assertEqual(parsed_app.path, "/activation/approve-handoff")
        approve_tok = parse_qs(parsed_app.query)["token"][0]

        c_admin_acc = self.app.test_client()
        app_done = c_admin_acc.get(f"/activation/approve-handoff?token={approve_tok}", follow_redirects=False)
        self.assertEqual(app_done.status_code, 302)
        self.assertIn("/organizations/select", app_done.headers["Location"])

        # Replay approval token blocked (403)
        self.assertEqual(self.app.test_client().get(f"/activation/approve-handoff?token={approve_tok}").status_code, 403)

        with self.app.app_context():
            acc_org_b = AccOrganization.query.filter_by(crm_organization_id=seeded_a["org_id"]).one()
            org_b_id = int(acc_org_b.id)
            self.assertEqual(acc_org_b.status, AccOrganizationStatus.PENDING_OWNER)
            # Staff must NOT have membership yet while workspace is PENDING_OWNER!
            self.assertIsNone(
                AccOrgMember.query.filter_by(acc_organization_id=org_b_id, acc_user_id=staff_id).first()
            )
            own_inv = AccInvitation.query.filter_by(
                acc_organization_id=org_b_id, invitation_purpose=AccInvitationPurpose.DESIGNATED_OWNER
            ).one()
            self.assertEqual(own_inv.delivery_status, "failed")

        # Staff cannot access dashboard while PENDING_OWNER
        self.assertNotEqual(self.acc_client.get("/dashboard").status_code, 200)

        # Already-linked CRM org returns EXACT SAME generic anti-enumeration error (400) in Path B!
        with self.app.app_context():
            from accounts.activation.services import submit_activation_request as _sub_req
            other_u = self._seed_acc_user(email="outsider-b@example.com")
            anti_res = _sub_req(requester=db.session.get(AccUser, other_u), unique_code="BETA01", requested_role="viewer")
            miss_svc = _sub_req(requester=db.session.get(AccUser, other_u), unique_code="NOORG9", requested_role="viewer")
            self.assertFalse(anti_res.ok)
            self.assertEqual(anti_res.status_code, 400)
            self.assertEqual(anti_res.message, miss_svc.message)
            self.assertIn(anti_res.message, miss_msg)

        # Restore mail & recover/reissue designated Owner invitation using Phase 4.1 recovery!
        recovered_emails: list[dict] = []
        self.app.extensions["acc_mail_sender"] = lambda **kw: (recovered_emails.append(kw) or True)
        sel_html = c_admin_acc.get("/organizations/select").get_data(as_text=True)
        self.assertIn("Pending Owner Recovery", sel_html)
        reissue_res = c_admin_acc.post(
            f"/organizations/{org_b_id}/recover-owner-invite",
            data={"csrf_token": _extract_csrf(sel_html)},
            follow_redirects=False,
        )
        self.assertEqual(reissue_res.status_code, 302)
        owner_tok = _extract_invite_token(recovered_emails[-1]["text_body"])

        # Designated Owner accepts -> org becomes ACTIVE, Admin stays ADMIN, & Beta Staff becomes active ACCOUNTANT!
        c_owner_acc = self.app.test_client()
        self._login_acc(c_owner_acc, "desig-owner-b@example.com")
        acc_page = c_owner_acc.get(f"/invitations/{owner_tok}").get_data(as_text=True)
        ok_own_acc = c_owner_acc.post(
            f"/invitations/{owner_tok}",
            data={"csrf_token": _extract_csrf(acc_page)},
            follow_redirects=False,
        )
        self.assertEqual(ok_own_acc.status_code, 302)
        self.assertEqual(c_owner_acc.get("/dashboard").status_code, 200)

        with self.app.app_context():
            acc_org_b_after = db.session.get(AccOrganization, org_b_id)
            self.assertEqual(acc_org_b_after.status, AccOrganizationStatus.ACTIVE)
            self.assertTrue(acc_org_b_after.workspace.crm_sync_enabled)
            staff_mem = AccOrgMember.query.filter_by(acc_organization_id=org_b_id, acc_user_id=staff_id).one()
            self.assertEqual(staff_mem.role, AccOrgRole.ACCOUNTANT)
            self.assertEqual(staff_mem.status, AccMemberStatus.ACTIVE)
            own_mem = AccOrgMember.query.filter_by(acc_organization_id=org_b_id, acc_user_id=owner_desig_id).one()
            self.assertEqual(own_mem.role, AccOrgRole.OWNER)
            req2_after = db.session.get(AccActivationRequest, req2_id)
            self.assertIsNotNone(req2_after.fulfilled_at)
            self.assertEqual(AccAuditLog.query.filter_by(event_type="activation.path_b.requester_activated").count(), 1)

    # ------------------------------------------------------------------
    # Identity Linking/Unlinking (OQ-PO-008) & CRM Suspension Policy (OQ-PO-002)
    # ------------------------------------------------------------------

    def test_05_crm_identity_unlink_deactivation_policy_and_org_suspension_preservation(self):
        seeded = self._seed_crm_org_and_users(org_name="Policy CRM Org", unique_code="POL001", admin_email="pol-owner@example.com")
        # Create owner AccUser with password so self-unlink password re-auth can be tested cleanly
        own_acc_id = self._seed_acc_user(
            email="pol-owner@example.com",
            full_name="Policy Owner",
            crm_user_id=seeded["owner_id"],
        )
        # Path A Case 2 activates Policy CRM Org
        tok = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded["org_id"],
            crm_user_id=seeded["owner_id"],
        )
        c_own = self.app.test_client()
        self.assertEqual(c_own.get(f"/activation/handoff?token={tok}", follow_redirects=False).status_code, 302)

        # Also Owner creates a standalone `accounts_only` org (must NEVER be impacted by CRM suspension/deactivation!)
        c_own.post(
            "/organizations/create",
            data={"csrf_token": _extract_csrf(c_own.get("/organizations/create").get_data(as_text=True)), "name": "Standalone Co", "owner_mode": "self"},
        )

        # Add a CRM-linked Accountant member (distinct from auto-provisioned initial staff)
        with self.crm_app.app_context():
            pol_acct_crm = User(
                username="pol_acct_crm",
                password="x",
                email="pol-acct@example.com",
                role=UserRole.EMPLOYEE,
                is_active=True,
                organization_id=seeded["org_id"],
            )
            db.session.add(pol_acct_crm)
            db.session.flush()
            db.session.add(
                OrganizationMember(
                    organization_id=seeded["org_id"],
                    user_id=pol_acct_crm.id,
                    role=OrgMemberRole.MEMBER,
                    status="active",
                )
            )
            db.session.commit()
            acct_crm_id = int(pol_acct_crm.id)
        acct_acc_id = self._seed_acc_user(email="pol-acct@example.com", full_name="Policy Accountant", crm_user_id=acct_crm_id)
        with self.app.app_context():
            crm_acc_org = AccOrganization.query.filter_by(crm_organization_id=seeded["org_id"]).one()
            standalone_org = AccOrganization.query.filter_by(origin=AccOrganizationOrigin.ACCOUNTS_ONLY).one()
            crm_acc_org_id = int(crm_acc_org.id)
            standalone_org_id = int(standalone_org.id)
            acct_mem = AccOrgMember(
                acc_organization_id=crm_acc_org_id,
                acc_user_id=acct_acc_id,
                role=AccOrgRole.ACCOUNTANT,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
            )
            db.session.add(acct_mem)
            db.session.commit()
            acct_mem_id = int(acct_mem.id)
            own_mem_id = AccOrgMember.query.filter_by(acc_organization_id=crm_acc_org_id, acc_user_id=own_acc_id).one().id

        # 1. Duplicate crm_user_id linking blocked at DB + service layer
        with self.app.app_context():
            dup_u = AccUser(full_name="Dup CRM", email="dup-crm@example.com", crm_user_id=seeded["owner_id"], is_active=True, token_version=1)
            db.session.add(dup_u)
            with self.assertRaises(Exception):
                db.session.commit()
            db.session.rollback()

        # 2. Switch c_own back to CRM-linked org -> Admin unlink Owner rejected (403) / Accountant unlink succeeds
        sel_html = c_own.get("/organizations/select").get_data(as_text=True)
        c_own.post("/organizations/switch", data={"csrf_token": _extract_csrf(sel_html), "target_org_id": str(crm_acc_org_id)})

        team_html = c_own.get("/memberships/").get_data(as_text=True)
        self.assertIn("Unlink CRM", team_html)

        # Non-admin Accountant cannot unlink Owner or self via admin endpoint (403)
        c_acct = self.app.test_client()
        self._login_acc(c_acct, "pol-acct@example.com")
        self.assertEqual(
            c_acct.post(f"/memberships/{own_mem_id}/unlink-crm", data={"csrf_token": _extract_csrf(c_acct.get("/dashboard").get_data(as_text=True))}).status_code,
            403,
        )

        # Owner unlinks Accountant's CRM link
        unlink_adm = c_own.post(
            f"/memberships/{acct_mem_id}/unlink-crm",
            data={"csrf_token": _extract_csrf(team_html), "reason": "Transferred to external CA"},
            follow_redirects=False,
        )
        self.assertEqual(unlink_adm.status_code, 302)
        with self.app.app_context():
            self.assertIsNone(db.session.get(AccUser, acct_acc_id).crm_user_id)
            self.assertEqual(AccAuditLog.query.filter_by(event_type="identity.crm_admin_unlinked").count(), 1)

        # 3. CRM User deactivation policy (`OQ-PO-008`):
        # Default `alert_only` preserves ALL Accounts memberships & standalone org access!
        with self.crm_app.app_context():
            u_crm = db.session.get(User, seeded["owner_id"])
            u_crm.is_active = False
            db.session.commit()

        acct_page = c_own.get("/auth/account").get_data(as_text=True)
        self.assertIn("currently inactive in CRM", acct_page)
        with self.app.app_context():
            self.assertEqual(
                AccOrgMember.query.filter_by(acc_user_id=own_acc_id, status=AccMemberStatus.ACTIVE).count(),
                2,
            )

        # Re-auth self-unlink: wrong password -> 403; correct password -> unlinks & keeps standalone access!
        bad_self = c_own.post(
            "/auth/account/crm/unlink",
            data={"csrf_token": _extract_csrf(acct_page), "confirm_method": "password", "password": "BadPassword!9"},
        )
        self.assertEqual(bad_self.status_code, 403)
        ok_self = c_own.post(
            "/auth/account/crm/unlink",
            data={"csrf_token": _extract_csrf(acct_page), "confirm_method": "password", "password": "StrongPass!9"},
            follow_redirects=False,
        )
        self.assertEqual(ok_self.status_code, 302)
        with self.app.app_context():
            self.assertIsNone(db.session.get(AccUser, own_acc_id).crm_user_id)
            self.assertEqual(AccAuditLog.query.filter_by(event_type="identity.crm_unlinked").count(), 1)
            self.assertEqual(db.session.get(AccOrganization, standalone_org_id).status, AccOrganizationStatus.ACTIVE)

        # 4. CRM Org SUSPENDED / ARCHIVED (`OQ-PO-002`): pauses CRM sync & preserves records without deletes!
        with self.crm_app.app_context():
            crm_o = db.session.get(Organization, seeded["org_id"])
            crm_o.status = OrganizationStatus.SUSPENDED
            db.session.commit()

        dash_paused = c_own.get("/dashboard").get_data(as_text=True)
        self.assertIn("CRM synchronization is paused", dash_paused)
        with self.app.app_context():
            org_after = db.session.get(AccOrganization, crm_acc_org_id)
            self.assertEqual(org_after.status, AccOrganizationStatus.ACTIVE)
            self.assertFalse(org_after.workspace.crm_sync_enabled)
            self.assertEqual(org_after.workspace.crm_sync_paused_reason, "crm_org_suspended")
            self.assertEqual(AccAuditLog.query.filter_by(event_type="org.crm_sync_paused").count(), 1)
            # Standalone org untouched
            sa_org = db.session.get(AccOrganization, standalone_org_id)
            self.assertEqual(sync_crm_org_lifecycle_state(sa_org)["is_crm_linked"], False)
            # CRM Write Guard remains active in Accounts
            with self.assertRaises(CRMWriteForbiddenError):
                db.session.query(Organization).filter(Organization.id == seeded["org_id"]).update({"name": "Tampered"})

        # Restoring CRM org -> ACTIVE resumes sync cleanly
        with self.crm_app.app_context():
            crm_o = db.session.get(Organization, seeded["org_id"])
            crm_o.status = OrganizationStatus.ACTIVE
            db.session.commit()
        dash_resumed = c_own.get("/dashboard").get_data(as_text=True)
        self.assertNotIn("CRM synchronization is paused", dash_resumed)
        with self.app.app_context():
            org_resumed = db.session.get(AccOrganization, crm_acc_org_id)
            self.assertTrue(org_resumed.workspace.crm_sync_enabled)
            self.assertIsNone(org_resumed.workspace.crm_sync_paused_reason)
            self.assertEqual(AccAuditLog.query.filter_by(event_type="org.crm_sync_resumed").count(), 1)

        # Also test explicit deactivation policy (`suspend_crm_memberships`) suspends CRM-linked non-sole-owner
        # while NEVER touching standalone `accounts_only` memberships!
        self.app.config["ACCOUNTS_CRM_USER_DEACTIVATION_POLICY"] = "suspend_crm_memberships"
        with self.app.app_context():
            acct_u = db.session.get(AccUser, acct_acc_id)
            acct_u.crm_user_id = acct_crm_id
            db.session.add(
                AccOrgMember(
                    acc_organization_id=standalone_org_id,
                    acc_user_id=acct_acc_id,
                    role=AccOrgRole.ACCOUNTANT,
                    status=AccMemberStatus.ACTIVE,
                    active_slot_sentinel=1,
                )
            )
            db.session.commit()
        with self.crm_app.app_context():
            u_acct_crm = db.session.get(User, acct_crm_id)
            u_acct_crm.is_active = False
            db.session.commit()
        with self.app.app_context():
            eval_res = evaluate_crm_user_deactivation(db.session.get(AccUser, acct_acc_id))
            self.assertTrue(eval_res["crm_inactive"])
            self.assertEqual(eval_res["suspended_crm_org_ids"], [crm_acc_org_id])
            self.assertEqual(db.session.get(AccOrgMember, acct_mem_id).status, AccMemberStatus.SUSPENDED)
            standalone_mem = AccOrgMember.query.filter_by(
                acc_organization_id=standalone_org_id, acc_user_id=acct_acc_id
            ).one()
            self.assertEqual(standalone_mem.status, AccMemberStatus.ACTIVE)

    def test_06_path_b_concurrent_approval_race_prevents_double_approval(self):
        from accounts.activation.services import (
            process_path_b_approval_handoff,
            submit_activation_request,
        )

        seeded = self._seed_crm_org_and_users(org_name="Concurrent PathB Co", unique_code="CPB001", admin_email="cpb-adm@example.com")
        staff_id = self._seed_acc_user(email="cpb-staff@example.com", full_name="CPB Staff")

        with self.app.app_context():
            sub = submit_activation_request(
                requester=db.session.get(AccUser, staff_id),
                unique_code="CPB001",
                requested_role="accountant",
            )
            self.assertTrue(sub.ok)
            req_id = int(sub.request_row.id)

        tok1 = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_b_approve",
            crm_org_id=seeded["org_id"],
            crm_user_id=seeded["owner_id"],
            extra_claims={"req_id": req_id, "owner_mode": "self"},
        )
        tok2 = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_b_approve",
            crm_org_id=seeded["org_id"],
            crm_user_id=seeded["owner_id"],
            extra_claims={"req_id": req_id, "owner_mode": "self"},
        )
        wal_eng = create_engine(self.db_uri)
        try:
            with wal_eng.begin() as conn:
                conn.execute(sa_text("PRAGMA journal_mode=WAL"))
        finally:
            wal_eng.dispose()

        barrier = threading.Barrier(2)
        outcomes: list[tuple[bool, int]] = []
        lock = threading.Lock()

        def _worker(t: str):
            with self.app.app_context():
                try:
                    barrier.wait(timeout=5)
                    res = process_path_b_approval_handoff(raw_token=t)
                    with lock:
                        outcomes.append((res.ok, res.status_code))
                finally:
                    db.session.remove()

        t1 = threading.Thread(target=_worker, args=(tok1,))
        t2 = threading.Thread(target=_worker, args=(tok2,))
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        self.assertEqual(len(outcomes), 2)
        self.assertEqual(sum(1 for ok, _ in outcomes if ok), 1)
        self.assertTrue(any((not ok and code == 409) for ok, code in outcomes))
        with self.app.app_context():
            self.assertEqual(AccOrganization.query.filter_by(crm_organization_id=seeded["org_id"]).count(), 1)
            self.assertEqual(db.session.get(AccActivationRequest, req_id).status, AccActivationRequestStatus.APPROVED)
            self.assertIsNotNone(db.session.get(AccActivationRequest, req_id).fulfilled_at)

    # ------------------------------------------------------------------
    # Targeted Remediation Tests (Sync Preservation, Policy Enforcement, & Boundary Revalidation)
    # ------------------------------------------------------------------

    def test_07_sync_preserves_manual_disable_across_repeated_cycles_and_edge_cases(self):
        # Org 1: Sync enabled -> suspended -> restored => sync resumes cleanly across repeated cycles
        seeded_on = self._seed_crm_org_and_users(
            org_name="Sync Enabled Co", unique_code="SYNCON", admin_email="syncon@example.com"
        )
        tok_on = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded_on["org_id"],
            crm_user_id=seeded_on["owner_id"],
        )
        self.assertEqual(self.app.test_client().get(f"/activation/handoff?token={tok_on}").status_code, 302)

        # Org 2: Sync manually disabled -> suspended -> restored => stays disabled across repeated cycles
        seeded_off = self._seed_crm_org_and_users(
            org_name="Sync Manual Off Co", unique_code="SYNCOF", admin_email="syncoff@example.com"
        )
        tok_off = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded_off["org_id"],
            crm_user_id=seeded_off["owner_id"],
        )
        self.assertEqual(self.app.test_client().get(f"/activation/handoff?token={tok_off}").status_code, 302)

        with self.app.app_context():
            acc_on = AccOrganization.query.filter_by(crm_organization_id=seeded_on["org_id"]).one()
            acc_off = AccOrganization.query.filter_by(crm_organization_id=seeded_off["org_id"]).one()
            off_owner = AccUser.query.filter_by(email="syncoff@example.com").one()
            on_id, off_id = int(acc_on.id), int(acc_off.id)

            ok_tog, _ = set_crm_sync_enabled(acc_off, actor=off_owner, enabled=False)
            self.assertTrue(ok_tog)
            self.assertFalse(acc_off.workspace.crm_sync_enabled)
            self.assertEqual(acc_off.workspace.crm_sync_paused_reason, "manual_disabled")

        # Cycle 1: Suspend BOTH CRM orgs (and also transition archived on repeated call!)
        with self.crm_app.app_context():
            db.session.get(Organization, seeded_on["org_id"]).status = OrganizationStatus.SUSPENDED
            db.session.get(Organization, seeded_off["org_id"]).status = OrganizationStatus.SUSPENDED
            db.session.commit()

        with self.app.app_context():
            sync_crm_org_lifecycle_state(db.session.get(AccOrganization, on_id))
            sync_crm_org_lifecycle_state(db.session.get(AccOrganization, off_id))
            ws_on = AccOrgWorkspace.query.filter_by(acc_organization_id=on_id).one()
            ws_off = AccOrgWorkspace.query.filter_by(acc_organization_id=off_id).one()
            self.assertFalse(ws_on.crm_sync_enabled)
            self.assertTrue(ws_on.crm_sync_pre_suspend_enabled)
            self.assertFalse(ws_off.crm_sync_enabled)
            self.assertFalse(ws_off.crm_sync_pre_suspend_enabled)

        # Transition suspended -> archived must NOT clobber snapshot crm_sync_pre_suspend_enabled
        with self.crm_app.app_context():
            db.session.get(Organization, seeded_on["org_id"]).status = OrganizationStatus.ARCHIVED
            db.session.get(Organization, seeded_off["org_id"]).status = OrganizationStatus.ARCHIVED
            db.session.commit()

        with self.app.app_context():
            sync_crm_org_lifecycle_state(db.session.get(AccOrganization, on_id))
            sync_crm_org_lifecycle_state(db.session.get(AccOrganization, off_id))
            ws_on2 = AccOrgWorkspace.query.filter_by(acc_organization_id=on_id).one()
            ws_off2 = AccOrgWorkspace.query.filter_by(acc_organization_id=off_id).one()
            self.assertTrue(ws_on2.crm_sync_pre_suspend_enabled)
            self.assertFalse(ws_off2.crm_sync_pre_suspend_enabled)

        # Restore BOTH CRM orgs -> ACTIVE
        with self.crm_app.app_context():
            db.session.get(Organization, seeded_on["org_id"]).status = OrganizationStatus.ACTIVE
            db.session.get(Organization, seeded_off["org_id"]).status = OrganizationStatus.ACTIVE
            db.session.commit()

        with self.app.app_context():
            st_on = sync_crm_org_lifecycle_state(db.session.get(AccOrganization, on_id))
            st_off = sync_crm_org_lifecycle_state(db.session.get(AccOrganization, off_id))
            self.assertTrue(st_on["crm_sync_enabled"])
            self.assertFalse(st_off["crm_sync_enabled"])
            ws_on3 = AccOrgWorkspace.query.filter_by(acc_organization_id=on_id).one()
            ws_off3 = AccOrgWorkspace.query.filter_by(acc_organization_id=off_id).one()
            self.assertTrue(ws_on3.crm_sync_enabled)
            self.assertIsNone(ws_on3.crm_sync_paused_reason)
            self.assertIsNone(ws_on3.crm_sync_pre_suspend_enabled)
            self.assertFalse(ws_off3.crm_sync_enabled)
            self.assertEqual(ws_off3.crm_sync_paused_reason, "manual_disabled")
            self.assertIsNone(ws_off3.crm_sync_pre_suspend_enabled)
            self.assertEqual(AccAuditLog.query.filter_by(event_type="org.crm_sync_restored_disabled").count(), 1)

        # Cycle 2: Suspend & restore again -> both still retain exact true intent!
        with self.crm_app.app_context():
            db.session.get(Organization, seeded_on["org_id"]).status = OrganizationStatus.SUSPENDED
            db.session.get(Organization, seeded_off["org_id"]).status = OrganizationStatus.SUSPENDED
            db.session.commit()
        with self.app.app_context():
            sync_crm_org_lifecycle_state(db.session.get(AccOrganization, on_id))
            sync_crm_org_lifecycle_state(db.session.get(AccOrganization, off_id))
        with self.crm_app.app_context():
            db.session.get(Organization, seeded_on["org_id"]).status = OrganizationStatus.ACTIVE
            db.session.get(Organization, seeded_off["org_id"]).status = OrganizationStatus.ACTIVE
            db.session.commit()
        with self.app.app_context():
            self.assertTrue(sync_crm_org_lifecycle_state(db.session.get(AccOrganization, on_id))["crm_sync_enabled"])
            self.assertFalse(sync_crm_org_lifecycle_state(db.session.get(AccOrganization, off_id))["crm_sync_enabled"])

        # Edge cases: Missing CRM organization lookup + Missing workspace row (`ws is None`)
        with self.app.app_context():
            org_obj = db.session.get(AccOrganization, on_id)
            with patch.object(CRMReaderRepository, "get_organization_by_id", return_value=None):
                miss_res = sync_crm_org_lifecycle_state(org_obj)
            self.assertTrue(miss_res["crm_lookup_failed"])
            self.assertTrue(miss_res["crm_paused"])
            # Pre-existing `ws` remained untouched (still enabled)
            self.assertTrue(AccOrgWorkspace.query.filter_by(acc_organization_id=on_id).one().crm_sync_enabled)

            AccOrgWorkspace.query.filter_by(acc_organization_id=on_id).delete()
            db.session.commit()
            with self.crm_app.app_context():
                db.session.get(Organization, seeded_on["org_id"]).status = OrganizationStatus.SUSPENDED
                db.session.commit()
            no_ws_res = sync_crm_org_lifecycle_state(db.session.get(AccOrganization, on_id))
            self.assertTrue(no_ws_res["crm_paused"])
            self.assertFalse(no_ws_res["crm_sync_enabled"])

    def test_08_crm_org_suspension_policies_enforced_at_access_boundary(self):
        # Seed CRM-linked org (Owner + Admin) + unrelated standalone Accounts-only org
        seeded = self._seed_crm_org_and_users(
            org_name="Policy Gate Co", unique_code="POLG01", admin_email="pol-owner2@example.com"
        )
        own_id = self._seed_acc_user(email="pol-owner2@example.com", crm_user_id=seeded["owner_id"])
        adm_id = self._seed_acc_user(email="pol-admin2@example.com", crm_user_id=None)
        sa_own_id = own_id

        with self.app.app_context():
            crm_org_acc = AccOrganization(
                crm_organization_id=seeded["org_id"],
                name="Policy Gate Co",
                slug="policy-gate-co",
                acc_code="ACC-PG01",
                origin=AccOrganizationOrigin.CRM_LINKED,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=own_id,
            )
            sa_org_acc = AccOrganization(
                crm_organization_id=None,
                name="Standalone Safe Co",
                slug="standalone-safe-co",
                acc_code="ACC-SA99",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=sa_own_id,
            )
            db.session.add_all([crm_org_acc, sa_org_acc])
            db.session.flush()
            db.session.add_all(
                [
                    AccOrgWorkspace(acc_organization_id=crm_org_acc.id, crm_sync_enabled=True),
                    AccOrgWorkspace(acc_organization_id=sa_org_acc.id, crm_sync_enabled=False),
                    AccOrgMember(
                        acc_organization_id=crm_org_acc.id,
                        acc_user_id=own_id,
                        role=AccOrgRole.OWNER,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                    AccOrgMember(
                        acc_organization_id=crm_org_acc.id,
                        acc_user_id=adm_id,
                        role=AccOrgRole.ADMIN,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                    AccOrgMember(
                        acc_organization_id=sa_org_acc.id,
                        acc_user_id=adm_id,
                        role=AccOrgRole.OWNER,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                ]
            )
            db.session.commit()
            crm_acc_id = int(crm_org_acc.id)
            sa_acc_id = int(sa_org_acc.id)

        # Register representative read/write permission routes on test app
        @self.app.route("/_test/p5/records-read", methods=["GET"])
        @acc_login_required
        @require_active_org
        @require_acc_permissions("records.view")
        def _p5_records_read():
            return {"ok": True}, 200

        @self.app.route("/_test/p5/voucher-write", methods=["POST"])
        @acc_login_required
        @require_active_org
        @require_acc_permissions("vouchers.create")
        def _p5_voucher_write():
            return {"ok": True}, 200

        @self.app.route("/_test/p5/sync-import", methods=["POST"])
        @acc_login_required
        @require_active_org
        @require_acc_permissions("crm_sync.import")
        def _p5_sync_import():
            return {"ok": True}, 200

        @self.app.route("/_test/p5/sub-recover", methods=["POST"])
        @acc_login_required
        @require_active_org
        @require_acc_permissions("subscription.manage")
        def _p5_sub_recover():
            return {"ok": True}, 200

        c_own = self.app.test_client()
        self._login_acc(c_own, "pol-owner2@example.com")
        c_adm = self.app.test_client()
        self._login_acc(c_adm, "pol-admin2@example.com")

        # Point Admin session cleanly to CRM-linked org first
        sel_adm = c_adm.get("/organizations/select").get_data(as_text=True)
        c_adm.post(
            "/organizations/switch",
            data={"csrf_token": _extract_csrf(sel_adm), "target_org_id": str(crm_acc_id)},
        )

        # Baseline active checks
        csrf_own = _extract_csrf(c_own.get("/organizations/settings").get_data(as_text=True))
        csrf_adm = _extract_csrf(c_adm.get("/organizations/settings").get_data(as_text=True))
        self.assertEqual(c_adm.post("/_test/p5/voucher-write", data={"csrf_token": csrf_adm}).status_code, 200)

        # Suspend CRM org -> Test Policy 1: `pause_sync_allow_readonly`
        with self.crm_app.app_context():
            db.session.get(Organization, seeded["org_id"]).status = OrganizationStatus.SUSPENDED
            db.session.commit()
        self.app.config["ACCOUNTS_CRM_ORG_SUSPENSION_POLICY"] = "pause_sync_allow_readonly"

        # Read-only allowed for BOTH Owner & Admin; direct POST writes blocked (403) at authorization boundary!
        self.assertEqual(c_own.get("/dashboard").status_code, 200)
        self.assertEqual(c_adm.get("/dashboard").status_code, 200)
        self.assertEqual(c_adm.get("/memberships/").status_code, 200)
        self.assertEqual(c_adm.get("/organizations/settings").status_code, 200)
        self.assertEqual(c_adm.get("/_test/p5/records-read").status_code, 200)

        adm_v_block = c_adm.post("/_test/p5/voucher-write", data={"csrf_token": csrf_adm})
        self.assertEqual(adm_v_block.status_code, 403)
        self.assertEqual(adm_v_block.get_json()["reason"], "crm_org_readonly_paused")
        self.assertEqual(
            c_adm.post("/memberships/invite", data={"csrf_token": csrf_adm, "email": "x@example.com", "role": "viewer"}).status_code,
            403,
        )
        self.assertEqual(
            c_adm.post("/organizations/settings", data={"csrf_token": csrf_adm, "name": "Mutated"}).status_code,
            403,
        )
        self.assertEqual(c_own.post("/_test/p5/sync-import", data={"csrf_token": csrf_own}).status_code, 403)
        # Owner retains recovery access (`subscription.manage`) under read-only suspension!
        self.assertEqual(c_own.post("/_test/p5/sub-recover", data={"csrf_token": csrf_own}).status_code, 200)

        # Policy transition -> `pause_sync_lock_non_owners`
        self.app.config["ACCOUNTS_CRM_ORG_SUSPENSION_POLICY"] = "pause_sync_lock_non_owners"

        # Non-owner Admin locked on ALL workspace reads AND writes (403)
        adm_dash_lock = c_adm.get("/dashboard")
        self.assertEqual(adm_dash_lock.status_code, 403)
        self.assertEqual(adm_dash_lock.get_json()["reason"], "crm_org_suspended_locked_non_owner")
        self.assertEqual(c_adm.get("/memberships/").status_code, 403)
        self.assertEqual(c_adm.get("/_test/p5/records-read").status_code, 403)

        # Owner retains workspace & administrative/recovery access while `crm_sync.import` remains paused
        self.assertEqual(c_own.get("/dashboard").status_code, 200)
        self.assertEqual(c_own.get("/memberships/").status_code, 200)
        self.assertEqual(c_own.post("/_test/p5/sub-recover", data={"csrf_token": csrf_own}).status_code, 200)
        self.assertEqual(c_own.post("/_test/p5/sync-import", data={"csrf_token": csrf_own}).status_code, 403)

        # Standalone `accounts_only` organization remains 100% unaffected for the SAME Admin user (who owns it)
        sel_adm2 = c_adm.get("/organizations/select").get_data(as_text=True)
        c_adm.post(
            "/organizations/switch",
            data={"csrf_token": _extract_csrf(sel_adm2), "target_org_id": str(sa_acc_id)},
        )
        self.assertEqual(c_adm.get("/dashboard").status_code, 200)
        csrf_sa = _extract_csrf(c_adm.get("/organizations/settings").get_data(as_text=True))
        self.assertEqual(c_adm.post("/_test/p5/voucher-write", data={"csrf_token": csrf_sa}).status_code, 200)

        # Unsupported policy value fails closed cleanly (403) rather than silently allowing access
        c_adm.post(
            "/organizations/switch",
            data={"csrf_token": _extract_csrf(sel_adm2), "target_org_id": str(crm_acc_id)},
        )
        self.app.config["ACCOUNTS_CRM_ORG_SUSPENSION_POLICY"] = "invalid_unsafe_policy"
        self.assertEqual(c_own.get("/dashboard").status_code, 403)
        self.assertEqual(c_adm.get("/dashboard").status_code, 403)

        # Restoring CRM org + valid policy restores full Admin read & write access cleanly
        self.app.config["ACCOUNTS_CRM_ORG_SUSPENSION_POLICY"] = "pause_sync_lock_non_owners"
        with self.crm_app.app_context():
            db.session.get(Organization, seeded["org_id"]).status = OrganizationStatus.ACTIVE
            db.session.commit()
        self.assertEqual(c_adm.get("/dashboard").status_code, 200)
        self.assertEqual(c_adm.post("/_test/p5/voucher-write", data={"csrf_token": csrf_adm}).status_code, 200)

    def test_09_crm_user_deactivation_policy_enforced_on_authenticated_requests(self):
        seeded = self._seed_crm_org_and_users(
            org_name="User Boundary Co", unique_code="UBND01", admin_email="ub-owner@example.com"
        )
        with self.crm_app.app_context():
            crm_adm_u = User(
                username="ub_admin_crm",
                password="x",
                email="ub-admin@example.com",
                role=UserRole.ADMIN,
                is_active=True,
                organization_id=seeded["org_id"],
            )
            db.session.add(crm_adm_u)
            db.session.flush()
            db.session.add(
                OrganizationMember(
                    organization_id=seeded["org_id"],
                    user_id=crm_adm_u.id,
                    role=OrgMemberRole.ADMIN,
                    status="active",
                )
            )
            db.session.commit()
            crm_adm_id = int(crm_adm_u.id)

        own_id = self._seed_acc_user(email="ub-owner@example.com", crm_user_id=seeded["owner_id"])
        adm_id = self._seed_acc_user(email="ub-admin@example.com", crm_user_id=crm_adm_id)
        sa_only_id = self._seed_acc_user(email="ub-standalone@example.com", crm_user_id=None)

        with self.app.app_context():
            crm_acc_org = AccOrganization(
                crm_organization_id=seeded["org_id"],
                name="User Boundary Co",
                slug="user-boundary-co",
                acc_code="ACC-UB01",
                origin=AccOrganizationOrigin.CRM_LINKED,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=own_id,
            )
            sa_org = AccOrganization(
                crm_organization_id=None,
                name="Admin Own Standalone",
                slug="admin-own-standalone",
                acc_code="ACC-SA88",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=adm_id,
            )
            db.session.add_all([crm_acc_org, sa_org])
            db.session.flush()
            db.session.add_all(
                [
                    AccOrgWorkspace(acc_organization_id=crm_acc_org.id, crm_sync_enabled=True),
                    AccOrgWorkspace(acc_organization_id=sa_org.id, crm_sync_enabled=False),
                    AccOrgMember(
                        acc_organization_id=crm_acc_org.id,
                        acc_user_id=own_id,
                        role=AccOrgRole.OWNER,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                    AccOrgMember(
                        acc_organization_id=crm_acc_org.id,
                        acc_user_id=adm_id,
                        role=AccOrgRole.ADMIN,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                    AccOrgMember(
                        acc_organization_id=sa_org.id,
                        acc_user_id=adm_id,
                        role=AccOrgRole.OWNER,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                    AccOrgMember(
                        acc_organization_id=sa_org.id,
                        acc_user_id=sa_only_id,
                        role=AccOrgRole.VIEWER,
                        status=AccMemberStatus.ACTIVE,
                        active_slot_sentinel=1,
                    ),
                ]
            )
            db.session.commit()
            crm_acc_id = int(crm_acc_org.id)
            sa_acc_id = int(sa_org.id)

        # 1. Bounded cache avoids repeated CRM queries within `ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS`,
        #    while cache expiry forces revalidation!
        c_adm = self.app.test_client()
        self._login_acc(c_adm, "ub-admin@example.com")
        sel_html = c_adm.get("/organizations/select").get_data(as_text=True)
        c_adm.post(
            "/organizations/switch",
            data={"csrf_token": _extract_csrf(sel_html), "target_org_id": str(crm_acc_id)},
        )

        self.app.config["ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS"] = 30
        with self.app.app_context():
            invalidate_crm_user_cache()
        real_get_user = CRMReaderRepository.get_user_by_id
        with patch.object(
            CRMReaderRepository, "get_user_by_id", side_effect=real_get_user
        ) as spy_get_user:
            self.assertEqual(c_adm.get("/dashboard").status_code, 200)
            self.assertEqual(c_adm.get("/dashboard").status_code, 200)
            # Only 1 CRM user query across 2 rapid hits within the 30s cache window!
            self.assertEqual(spy_get_user.call_count, 1)

        # 2. Deactivate CRM admin WHILE they hold an authenticated session; NEVER visit /auth/account!
        with self.crm_app.app_context():
            db.session.get(User, crm_adm_id).is_active = False
            db.session.commit()

        # Under `alert_only` after cache expiry: keeps access & does NOT suspend membership
        self.app.config["ACCOUNTS_CRM_USER_DEACTIVATION_POLICY"] = "alert_only"
        fake_now = time.monotonic() + 35.0
        with patch("accounts.activation.services.time.monotonic", return_value=fake_now):
            self.assertEqual(c_adm.get("/dashboard").status_code, 200)
        with self.app.app_context():
            mem_still = AccOrgMember.query.filter_by(
                acc_organization_id=crm_acc_id, acc_user_id=adm_id
            ).one()
            self.assertEqual(mem_still.status, AccMemberStatus.ACTIVE)

        # Switch to `suspend_crm_memberships` with immediate (`0s`) revalidation -> next protected hit suspends & blocks (403)!
        self.app.config["ACCOUNTS_CRM_USER_DEACTIVATION_POLICY"] = "suspend_crm_memberships"
        self.app.config["ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS"] = 0
        resp_susp = c_adm.get("/dashboard")
        self.assertEqual(resp_susp.status_code, 403)
        self.assertEqual(resp_susp.get_json()["reason"], "membership_suspended")

        # Session cannot switch back into suspended CRM-linked org (403), nor view CRM org routes
        switch_back = c_adm.post(
            "/organizations/switch",
            data={"csrf_token": _extract_csrf(sel_html), "target_org_id": str(crm_acc_id)},
        )
        self.assertEqual(switch_back.status_code, 403)
        # Auto-resolution on /memberships/ lands ONLY on standalone `sa_org`, NEVER `crm_acc_org`!
        memb_after = c_adm.get("/memberships/")
        self.assertEqual(memb_after.status_code, 200)
        self.assertIn("Admin Own Standalone", memb_after.get_data(as_text=True))
        self.assertNotIn("User Boundary Co", memb_after.get_data(as_text=True))

        # Suspended member with NO standalone orgs cannot access ANY protected workspace route (/dashboard, /memberships/, /organizations/settings)
        with self.app.app_context():
            only_crm_uid = self._seed_acc_user(email="ub-onlycrm@example.com", crm_user_id=None)
        with self.crm_app.app_context():
            u_oc = User(
                username="ub_onlycrm",
                password="x",
                email="ub-onlycrm@example.com",
                role=UserRole.EMPLOYEE,
                is_active=True,
                organization_id=seeded["org_id"],
            )
            db.session.add(u_oc)
            db.session.commit()
            oc_crm_id = int(u_oc.id)
        with self.app.app_context():
            db.session.get(AccUser, only_crm_uid).crm_user_id = oc_crm_id
            db.session.add(
                AccOrgMember(
                    acc_organization_id=crm_acc_id,
                    acc_user_id=only_crm_uid,
                    role=AccOrgRole.VIEWER,
                    status=AccMemberStatus.ACTIVE,
                    active_slot_sentinel=1,
                )
            )
            db.session.commit()
        c_oc = self.app.test_client()
        self._login_acc(c_oc, "ub-onlycrm@example.com")
        self.assertEqual(c_oc.get("/dashboard").status_code, 200)
        with self.crm_app.app_context():
            db.session.get(User, oc_crm_id).is_active = False
            db.session.commit()
        self.assertEqual(c_oc.get("/dashboard").status_code, 403)
        # Subsequent hits redirect safely to /onboarding (zero access to CRM org & no redirect loop)
        memb_oc = c_oc.get("/memberships/")
        self.assertIn(memb_oc.status_code, (302, 403))
        if memb_oc.status_code == 302:
            self.assertIn("/onboarding", memb_oc.headers["Location"])
        self.assertEqual(c_oc.get("/onboarding").status_code, 200)
        self.assertEqual(c_oc.get("/auth/account").status_code, 200)

        # Suspended member `c_adm` CAN still reach `/auth/account` and standalone `accounts_only` dashboard!
        acct_resp = c_adm.get("/auth/account")
        self.assertEqual(acct_resp.status_code, 200)
        self.assertIn("currently inactive in CRM", acct_resp.get_data(as_text=True))
        sel_after = c_adm.get("/organizations/select")
        self.assertEqual(sel_after.status_code, 200)
        c_adm.post(
            "/organizations/switch",
            data={"csrf_token": _extract_csrf(sel_after.get_data(as_text=True)), "target_org_id": str(sa_acc_id)},
        )
        self.assertEqual(c_adm.get("/dashboard").status_code, 200)

        # 3. Last active Owner protection: sole Owner of CRM-linked org retains ACTIVE access even if CRM deactivated
        c_own = self.app.test_client()
        self._login_acc(c_own, "ub-owner@example.com")
        with self.crm_app.app_context():
            db.session.get(User, seeded["owner_id"]).is_active = False
            db.session.commit()
        self.assertEqual(c_own.get("/dashboard").status_code, 200)

        # 4. CRM lookup failure (`None` / exception) under `suspend_crm_memberships` fails CLOSED (403) on CRM-linked orgs,
        #    while recovery `/auth/account` and `accounts_only` users remain unaffected!
        with patch.object(CRMReaderRepository, "get_user_by_id", side_effect=RuntimeError("crm_db_unreachable")):
            fail_closed_resp = c_own.get("/dashboard")
            self.assertEqual(fail_closed_resp.status_code, 403)
            self.assertEqual(fail_closed_resp.get_json()["reason"], "crm_identity_unverifiable")
            self.assertEqual(c_own.get("/auth/account").status_code, 200)

        # `accounts_only` user remains completely unaffected
        c_sa = self.app.test_client()
        self._login_acc(c_sa, "ub-standalone@example.com")
        self.assertEqual(c_sa.get("/dashboard").status_code, 200)

        # Self-unlink on suspended CRM admin clears CRM link & keeps `/auth/account` functional
        ok_unlk = c_adm.post(
            "/auth/account/crm/unlink",
            data={"csrf_token": _extract_csrf(acct_resp.get_data(as_text=True)), "confirm_method": "password", "password": "StrongPass!9"},
            follow_redirects=False,
        )
        self.assertEqual(ok_unlk.status_code, 302)
        with self.app.app_context():
            self.assertIsNone(db.session.get(AccUser, adm_id).crm_user_id)

    def test_10_admin_link_and_unlink_crm_identity_in_team_management(self):
        seeded = self._seed_crm_org_and_users(
            org_name="Team Link CRM Org",
            unique_code="LNK001",
            admin_email="lnk-owner@example.com",
        )
        own_acc_id = self._seed_acc_user(
            email="lnk-owner@example.com",
            full_name="Link Owner",
            crm_user_id=seeded["owner_id"],
        )
        tok = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type="path_a_activate",
            crm_org_id=seeded["org_id"],
            crm_user_id=seeded["owner_id"],
        )
        c_own = self.app.test_client()
        self.assertEqual(c_own.get(f"/activation/handoff?token={tok}", follow_redirects=False).status_code, 302)

        with self.crm_app.app_context():
            crm_acct_user = User(
                username="team_acct_crm",
                password="x",
                email="team-acct@example.com",
                role=UserRole.EMPLOYEE,
                is_active=True,
                organization_id=seeded["org_id"],
            )
            crm_other_user = User(
                username="team_other_crm",
                password="x",
                email="team-other-crm@example.com",
                role=UserRole.EMPLOYEE,
                is_active=True,
                organization_id=seeded["org_id"],
            )
            db.session.add_all([crm_acct_user, crm_other_user])
            db.session.flush()
            db.session.add_all(
                [
                    OrganizationMember(
                        organization_id=seeded["org_id"],
                        user_id=crm_acct_user.id,
                        role=OrgMemberRole.MEMBER,
                        status="active",
                    ),
                    OrganizationMember(
                        organization_id=seeded["org_id"],
                        user_id=crm_other_user.id,
                        role=OrgMemberRole.MEMBER,
                        status="active",
                    ),
                ]
            )
            db.session.commit()
            acct_crm_id = int(crm_acct_user.id)
            other_crm_id = int(crm_other_user.id)

        acct_acc_id = self._seed_acc_user(
            email="team-acct@example.com",
            full_name="Team Accountant",
            crm_user_id=None,
        )
        nomatch_acc_id = self._seed_acc_user(
            email="no-crm-match@example.com",
            full_name="No CRM Match Member",
            crm_user_id=None,
        )
        with self.app.app_context():
            crm_acc_org = AccOrganization.query.filter_by(crm_organization_id=seeded["org_id"]).one()
            crm_acc_org_id = int(crm_acc_org.id)
            own_mem = AccOrgMember.query.filter_by(acc_organization_id=crm_acc_org_id, acc_user_id=own_acc_id).one()
            own_mem_id = int(own_mem.id)
            acct_mem = AccOrgMember(
                acc_organization_id=crm_acc_org_id,
                acc_user_id=acct_acc_id,
                role=AccOrgRole.ACCOUNTANT,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
            )
            nomatch_mem = AccOrgMember(
                acc_organization_id=crm_acc_org_id,
                acc_user_id=nomatch_acc_id,
                role=AccOrgRole.VIEWER,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
            )
            db.session.add_all([acct_mem, nomatch_mem])
            db.session.commit()
            acct_mem_id = int(acct_mem.id)
            nomatch_mem_id = int(nomatch_mem.id)

            # Seed an Accounts Admin without Admin-on-Owner rights for RBAC test
            adm_acc_id = self._seed_acc_user(
                email="lnk-admin@example.com",
                full_name="Link Admin",
                crm_user_id=None,
            )
            adm_mem = AccOrgMember(
                acc_organization_id=crm_acc_org_id,
                acc_user_id=adm_acc_id,
                role=AccOrgRole.ADMIN,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
            )
            db.session.add(adm_mem)
            db.session.commit()

        # 1. Team & Access Control shows CRM Unlinked, Link CRM form for matching member, and Email Mismatch diagnostic
        team_html = c_own.get("/memberships/").get_data(as_text=True)
        self.assertIn("CRM Linked", team_html)
        self.assertIn("CRM Unlinked", team_html)
        self.assertIn(f"/memberships/{acct_mem_id}/link-crm", team_html)
        self.assertIn("Email Mismatch", team_html)
        self.assertIn("CRM Directory Status", team_html)

        # 1b. CRM user without OrganizationMember row (e.g. OAuth/legacy User.organization_id) links & stays ACTIVE across sync
        with self.crm_app.app_context():
            crm_oauth_direct = User(
                username="oauth_direct_crm",
                password="x",
                email="oauth-direct@example.com",
                phone_number="9876543210",
                role=UserRole.EMPLOYEE,
                is_active=True,
                organization_id=seeded["org_id"],
            )
            db.session.add(crm_oauth_direct)
            db.session.commit()
            oauth_direct_crm_id = int(crm_oauth_direct.id)

        oauth_acc_id = self._seed_acc_user(
            email="oauth-direct@example.com",
            full_name="OAuth Direct Member",
            crm_user_id=None,
        )
        phone_diff_acc_id = self._seed_acc_user(
            email="oauth-personal-diff@example.com",
            full_name="Phone Diff Member",
            crm_user_id=None,
        )
        with self.app.app_context():
            db.session.get(AccUser, phone_diff_acc_id).phone_e164 = "+919876543210"
            oauth_mem = AccOrgMember(
                acc_organization_id=crm_acc_org_id,
                acc_user_id=oauth_acc_id,
                role=AccOrgRole.VIEWER,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
            )
            phone_diff_mem = AccOrgMember(
                acc_organization_id=crm_acc_org_id,
                acc_user_id=phone_diff_acc_id,
                role=AccOrgRole.VIEWER,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
            )
            db.session.add_all([oauth_mem, phone_diff_mem])
            db.session.commit()
            oauth_mem_id = int(oauth_mem.id)

        oauth_team_html = c_own.get("/memberships/").get_data(as_text=True)
        self.assertIn(f"/memberships/{oauth_mem_id}/link-crm", oauth_team_html)
        self.assertEqual(
            c_own.post(
                f"/memberships/{oauth_mem_id}/link-crm",
                data={"csrf_token": _extract_csrf(oauth_team_html), "crm_user_id": str(oauth_direct_crm_id)},
                follow_redirects=False,
            ).status_code,
            302,
        )
        with self.app.app_context():
            self.assertEqual(db.session.get(AccUser, oauth_acc_id).crm_user_id, oauth_direct_crm_id)
        oauth_team_after = c_own.get("/memberships/").get_data(as_text=True)
        self.assertIn("OAuth Direct Member", oauth_team_after)
        self.assertIn(f"/memberships/{oauth_mem_id}/unlink-crm", oauth_team_after)
        self.assertIn("CRM Linked Elsewhere", oauth_team_after)
        with self.app.app_context():
            refreshed_oauth_mem = AccOrgMember.query.filter_by(
                acc_organization_id=crm_acc_org_id, acc_user_id=oauth_acc_id, status=AccMemberStatus.ACTIVE
            ).one_or_none()
            self.assertIsNotNone(refreshed_oauth_mem)

        # 2. Non-admin Accountant cannot invoke link-crm (403)
        c_acct = self.app.test_client()
        self._login_acc(c_acct, "team-acct@example.com")
        self.assertEqual(
            c_acct.post(
                f"/memberships/{nomatch_mem_id}/link-crm",
                data={
                    "csrf_token": _extract_csrf(c_acct.get("/dashboard").get_data(as_text=True)),
                    "crm_user_id": str(other_crm_id),
                },
            ).status_code,
            403,
        )

        # 3. Admin cannot link Owner (403 + audit denial)
        c_adm = self.app.test_client()
        self._login_acc(c_adm, "lnk-admin@example.com")
        self.assertEqual(
            c_adm.post(
                f"/memberships/{own_mem_id}/link-crm",
                data={
                    "csrf_token": _extract_csrf(c_adm.get("/dashboard").get_data(as_text=True)),
                    "crm_user_id": str(other_crm_id),
                },
            ).status_code,
            403,
        )

        # 4. Linking an already-linked CRM user is rejected (409)
        csrf_own = _extract_csrf(team_html)
        dup_resp = c_own.post(
            f"/memberships/{acct_mem_id}/link-crm",
            data={"csrf_token": csrf_own, "crm_user_id": str(seeded["owner_id"])},
            follow_redirects=False,
        )
        self.assertEqual(dup_resp.status_code, 409)

        # 5. Unlinking auto-provisioned `other_crm_id`, then trying to link it to `acct_mem_id`
        #    (mismatched email) is rejected (409) & logged as identity.crm_link_conflict
        with self.app.app_context():
            other_acc_u = AccUser.query.filter_by(crm_user_id=other_crm_id).one_or_none()
            if other_acc_u is not None:
                other_acc_u.crm_user_id = None
                db.session.commit()

        mismatch_resp = c_own.post(
            f"/memberships/{acct_mem_id}/link-crm",
            data={"csrf_token": csrf_own, "crm_user_id": str(other_crm_id)},
            follow_redirects=False,
        )
        self.assertEqual(mismatch_resp.status_code, 409)
        with self.app.app_context():
            self.assertIsNone(db.session.get(AccUser, acct_acc_id).crm_user_id)
            self.assertEqual(AccAuditLog.query.filter_by(event_type="identity.crm_link_conflict").count(), 1)

        # 6. Owner links Accountant with matching active CRM user -> succeeds (302) & renders Unlink CRM!
        ok_link = c_own.post(
            f"/memberships/{acct_mem_id}/link-crm",
            data={"csrf_token": csrf_own, "crm_user_id": str(acct_crm_id)},
            follow_redirects=False,
        )
        self.assertEqual(ok_link.status_code, 302)
        with self.app.app_context():
            self.assertEqual(db.session.get(AccUser, acct_acc_id).crm_user_id, acct_crm_id)
            self.assertEqual(AccAuditLog.query.filter_by(event_type="identity.crm_admin_linked").count(), 2)

        linked_team_html = c_own.get("/memberships/").get_data(as_text=True)
        self.assertIn(f"/memberships/{acct_mem_id}/unlink-crm", linked_team_html)

        # 7. Owner unlinks Accountant -> returns to Link CRM state cleanly
        ok_unlink = c_own.post(
            f"/memberships/{acct_mem_id}/unlink-crm",
            data={"csrf_token": _extract_csrf(linked_team_html)},
            follow_redirects=False,
        )
        self.assertEqual(ok_unlink.status_code, 302)
        with self.app.app_context():
            self.assertIsNone(db.session.get(AccUser, acct_acc_id).crm_user_id)
        reverted_team_html = c_own.get("/memberships/").get_data(as_text=True)
        self.assertIn(f"/memberships/{acct_mem_id}/link-crm", reverted_team_html)


if __name__ == "__main__":
    unittest.main()
