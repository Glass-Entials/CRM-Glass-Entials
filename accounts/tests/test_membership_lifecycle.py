"""Comprehensive Phase 4 tests: Business Creation, Designated Owner, Invites, Lifecycle, & Switcher."""

from __future__ import annotations

import datetime
import re
import tempfile
import unittest
import uuid
from pathlib import Path

from flask import Flask

from accounts.auth.services import hash_password
from accounts.memberships.services import hash_invitation_token
from accounts.tests.conftest import make_test_accounts_app
from model import (
    AccAuditLog,
    AccInvitation,
    AccInvitationPurpose,
    AccMemberStatus,
    AccOrgMember,
    AccOrgRole,
    AccOrgWorkspace,
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccUser,
    Organization,
    db,
)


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


class AccountsPhase4BusinessMembershipTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "phase4_test.db"
        self.db_uri = f"sqlite:///{self.db_path.as_posix()}"

        setup_app = Flask("phase4_setup")
        setup_app.config.update(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": self.db_uri,
                "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            }
        )
        db.init_app(setup_app)
        with setup_app.app_context():
            try:
                db.create_all()
                # Existing CRM org proves standalone Accounts orgs never touch CRM
                crm_org = Organization(
                    id=101,
                    name="Existing CRM Org",
                    slug="existing-crm-org",
                    unique_code="CRM101",
                )
                db.session.add(crm_org)
                db.session.commit()
            finally:
                db.session.remove()
                db.engine.dispose()
        self.setup_app = setup_app

        self.sent_emails: list[dict] = []
        self.app = make_test_accounts_app(
            self.db_uri,
            extra_config={
                "ACCOUNTS_RL_LOGIN": "100 per minute",
                "ACCOUNTS_RL_SWITCH_ORG": "50 per minute",
                "ACCOUNTS_RL_API_DEFAULT": "200 per minute",
                "RATELIMIT_KEY_PREFIX": f"accounts_rl_p4_{uuid.uuid4().hex[:8]}",
            },
        )
        self.app.extensions["acc_mail_sender"] = lambda **kw: (
            self.sent_emails.append(kw) or True
        )
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        with self.setup_app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmpdir.cleanup()

    def _seed_verified_user(self, *, email: str, full_name: str = "User", password: str = "StrongPass!9") -> int:
        with self.app.app_context():
            u = AccUser(
                full_name=full_name,
                email=email,
                password_hash=hash_password(password),
                email_verified_at=datetime.datetime.utcnow(),
                is_active=True,
                token_version=1,
            )
            db.session.add(u)
            db.session.commit()
            return u.id

    def _login(self, client, email: str, password: str = "StrongPass!9") -> None:
        resp = client.get("/auth/login")
        csrf = _extract_csrf(resp.get_data(as_text=True))
        res = client.post(
            "/auth/login",
            data={"csrf_token": csrf, "identifier": email, "password": password},
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)

    def _csrf(self, client, path: str) -> str:
        return _extract_csrf(client.get(path).get_data(as_text=True))

    def test_01_onboarding_business_creation_atomic_owner_and_slug_collisions(self):
        uid = self._seed_verified_user(email="founder@example.com", full_name="Founder One")
        self._login(self.client, "founder@example.com")

        # User with 0 businesses hitting /dashboard lands on /onboarding cleanly
        dash_redir = self.client.get("/dashboard", follow_redirects=False)
        self.assertEqual(dash_redir.status_code, 302)
        self.assertIn("/onboarding", dash_redir.headers["Location"])

        onboard = self.client.get("/onboarding")
        self.assertEqual(onboard.status_code, 200)
        self.assertIn("Founder One", onboard.get_data(as_text=True))

        # Create standalone business -> atomic Owner membership + workspace + 0 CRM DB changes
        csrf = self._csrf(self.client, "/organizations/create")
        create_resp = self.client.post(
            "/organizations/create",
            data={
                "csrf_token": csrf,
                "name": "Alpha Glass Works",
                "legal_name": "Alpha Glass Works Pvt Ltd",
                "slug": "alpha-glass",
                "gstin": "27ABCDE1234F1Z5",
                "pan": "ABCDE1234F",
                "fiscal_year_start_month": "4",
                "base_currency": "INR",
                "accounting_method": "accrual",
                "owner_mode": "self",
            },
            follow_redirects=False,
        )
        self.assertEqual(create_resp.status_code, 302)
        self.assertIn("/dashboard", create_resp.headers["Location"])

        dash = self.client.get("/dashboard")
        self.assertEqual(dash.status_code, 200)
        self.assertIn("Alpha Glass Works", dash.get_data(as_text=True))

        with self.app.app_context():
            org = AccOrganization.query.filter_by(slug="alpha-glass").one()
            self.assertEqual(org.origin, AccOrganizationOrigin.ACCOUNTS_ONLY)
            self.assertIsNone(org.crm_organization_id)
            self.assertEqual(org.status, AccOrganizationStatus.ACTIVE)
            ws = AccOrgWorkspace.query.filter_by(acc_organization_id=org.id).one()
            self.assertEqual(ws.fiscal_year_start_month, 4)
            self.assertEqual(ws.base_currency, "INR")
            mem = AccOrgMember.query.filter_by(acc_organization_id=org.id, acc_user_id=uid).one()
            self.assertEqual(mem.role, AccOrgRole.OWNER)
            self.assertEqual(mem.status, AccMemberStatus.ACTIVE)
            # CRM org count untouched
            self.assertEqual(Organization.query.count(), 1)
            self.assertGreaterEqual(AccAuditLog.query.filter_by(event_type="org.created").count(), 1)

        # Duplicate explicit slug is rejected (409); automatic slug allocates non-colliding slug
        csrf2 = self._csrf(self.client, "/organizations/create")
        dup_slug = self.client.post(
            "/organizations/create",
            data={
                "csrf_token": csrf2,
                "name": "Alpha Glass Duplicate",
                "slug": "alpha-glass",
                "owner_mode": "self",
            },
        )
        self.assertEqual(dup_slug.status_code, 409)

        csrf3 = self._csrf(self.client, "/organizations/create")
        auto_ok = self.client.post(
            "/organizations/create",
            data={
                "csrf_token": csrf3,
                "name": "Alpha Glass",
                "slug": "",
                "owner_mode": "self",
            },
            follow_redirects=False,
        )
        self.assertEqual(auto_ok.status_code, 302)
        with self.app.app_context():
            self.assertEqual(AccOrganization.query.filter(AccOrganization.slug.like("alpha-glass%")).count(), 2)

    def test_02_designated_owner_pending_lock_and_activation(self):
        self._seed_verified_user(email="creator@example.com", full_name="Setup Admin")
        self._seed_verified_user(email="real-owner@example.com", full_name="Real Owner")
        self._login(self.client, "creator@example.com")

        csrf = self._csrf(self.client, "/organizations/create")
        res = self.client.post(
            "/organizations/create",
            data={
                "csrf_token": csrf,
                "name": "Pending Co",
                "owner_mode": "designated",
                "designated_owner_email": "real-owner@example.com",
            },
            follow_redirects=False,
        )
        self.assertEqual(res.status_code, 302)
        self.assertIn("/organizations/select", res.headers["Location"])

        # Sole membership in PENDING_OWNER workspace MUST stay locked (403)
        locked = self.client.get("/dashboard")
        self.assertEqual(locked.status_code, 403)
        self.assertEqual(locked.get_json()["reason"], "workspace_pending_owner")

        owner_token = _extract_invite_token(self.sent_emails[-1]["text_body"])
        with self.app.app_context():
            inv = AccInvitation.query.filter_by(email="real-owner@example.com").one()
            self.assertEqual(inv.invitation_purpose, AccInvitationPurpose.DESIGNATED_OWNER)
            self.assertEqual(inv.token_hash, hash_invitation_token(owner_token))
            self.assertNotIn(owner_token, inv.token_hash)

        # Designated Owner signs in and accepts -> workspace activates immediately
        c_owner = self.app.test_client()
        self._login(c_owner, "real-owner@example.com")
        inv_html = c_owner.get(f"/invitations/{owner_token}").get_data(as_text=True)
        inv_csrf = _extract_csrf(inv_html)
        acc_res = c_owner.post(
            f"/invitations/{owner_token}",
            data={"csrf_token": inv_csrf},
            follow_redirects=False,
        )
        self.assertEqual(acc_res.status_code, 302)
        self.assertEqual(c_owner.get("/dashboard").status_code, 200)
        # Creator Admin can now access /dashboard as well
        self.assertEqual(self.client.get("/dashboard").status_code, 200)

    def test_03_invitation_security_expiry_replay_new_and_existing_users(self):
        self._seed_verified_user(email="owner3@example.com", full_name="Owner Three")
        self._seed_verified_user(email="existing3@example.com", full_name="Existing Accountant")
        self._seed_verified_user(email="stranger3@example.com", full_name="Stranger")
        self._login(self.client, "owner3@example.com")

        csrf = self._csrf(self.client, "/organizations/create")
        self.client.post(
            "/organizations/create",
            data={"csrf_token": csrf, "name": "Invite Org", "owner_mode": "self"},
        )

        # 1. Invite brand-new user as Accountant -> duplicate pending blocked (409)
        t_csrf = self._csrf(self.client, "/memberships/")
        inv1 = self.client.post(
            "/memberships/invite",
            data={"csrf_token": t_csrf, "email": "newjoiner@example.com", "role": "accountant"},
            follow_redirects=False,
        )
        self.assertEqual(inv1.status_code, 302)
        raw_tok1 = _extract_invite_token(self.sent_emails[-1]["text_body"])

        t_csrf2 = self._csrf(self.client, "/memberships/")
        dup_inv = self.client.post(
            "/memberships/invite",
            data={"csrf_token": t_csrf2, "email": "newjoiner@example.com", "role": "viewer"},
        )
        self.assertEqual(dup_inv.status_code, 409)

        # Ensure raw_tok1 never appears in audit log or DB
        with self.app.app_context():
            for log in AccAuditLog.query.all():
                self.assertNotIn(raw_tok1, f"{log.summary} {log.meta_json}")

        # 2. Wrong signed-in user CANNOT accept someone else's token (403)
        c_stranger = self.app.test_client()
        self._login(c_stranger, "stranger3@example.com")
        s_csrf = self._csrf(c_stranger, f"/invitations/{raw_tok1}")
        mismatch = c_stranger.post(f"/invitations/{raw_tok1}", data={"csrf_token": s_csrf})
        self.assertEqual(mismatch.status_code, 403)

        # 3. Brand-new user sets password & accepts -> logs in cleanly & replay blocked (410)
        c_new = self.app.test_client()
        n_csrf = self._csrf(c_new, f"/invitations/{raw_tok1}")
        new_acc = c_new.post(
            f"/invitations/{raw_tok1}",
            data={
                "csrf_token": n_csrf,
                "full_name": "New Accountant",
                "phone": "9812345678",
                "password": "NewUserPass!9",
                "confirm_password": "NewUserPass!9",
            },
            follow_redirects=False,
        )
        self.assertEqual(new_acc.status_code, 302)
        self.assertEqual(c_new.get("/dashboard").status_code, 200)

        replay = c_new.get(f"/invitations/{raw_tok1}")
        self.assertEqual(replay.status_code, 410)

        # 4. Expired invite rejected (410) & re-invite auto-clears stale expired slot cleanly
        t_csrf3 = self._csrf(self.client, "/memberships/")
        self.client.post(
            "/memberships/invite",
            data={"csrf_token": t_csrf3, "email": "existing3@example.com", "role": "viewer"},
        )
        exp_tok = _extract_invite_token(self.sent_emails[-1]["text_body"])
        with self.app.app_context():
            row = AccInvitation.query.filter_by(token_hash=hash_invitation_token(exp_tok)).one()
            row.expires_at = datetime.datetime.utcnow() - datetime.timedelta(minutes=5)
            db.session.commit()

        c_exist = self.app.test_client()
        self.assertEqual(c_exist.get(f"/invitations/{exp_tok}").status_code, 410)

        # Re-invite same email now that prior invite expired -> succeeds (201/302)!
        t_csrf4 = self._csrf(self.client, "/memberships/")
        reinv = self.client.post(
            "/memberships/invite",
            data={"csrf_token": t_csrf4, "email": "existing3@example.com", "role": "finance_executive"},
            follow_redirects=False,
        )
        self.assertEqual(reinv.status_code, 302)
        fresh_tok = _extract_invite_token(self.sent_emails[-1]["text_body"])

        # Existing user must log in before accepting (GET prompts sign-in; unauthenticated POST blocked 401)
        inv_prompt = c_exist.get(f"/invitations/{fresh_tok}")
        self.assertEqual(inv_prompt.status_code, 200)
        self.assertIn("Sign In as existing3@example.com", inv_prompt.get_data(as_text=True))
        unauth_csrf = self._csrf(c_exist, "/auth/login")
        self.assertEqual(c_exist.post(f"/invitations/{fresh_tok}", data={"csrf_token": unauth_csrf}).status_code, 401)
        self._login(c_exist, "existing3@example.com")
        a_csrf = self._csrf(c_exist, f"/invitations/{fresh_tok}")
        self.assertEqual(c_exist.post(f"/invitations/{fresh_tok}", data={"csrf_token": a_csrf}, follow_redirects=False).status_code, 302)
        self.assertEqual(c_exist.get("/dashboard").status_code, 200)

    def test_04_rbac_idor_suspension_leave_rejoin_history_and_last_owner_guard(self):
        self._seed_verified_user(email="owner4@example.com", full_name="Owner Four")
        self._seed_verified_user(email="admin4@example.com", full_name="Admin Four")
        self._seed_verified_user(email="staff4@example.com", full_name="Staff Four")
        self._seed_verified_user(email="other-owner@example.com", full_name="Other Owner")

        # Seed Org A + Org B cleanly
        self._login(self.client, "owner4@example.com")
        self.client.post(
            "/organizations/create",
            data={"csrf_token": self._csrf(self.client, "/organizations/create"), "name": "Org A", "owner_mode": "self"},
        )
        c_other = self.app.test_client()
        self._login(c_other, "other-owner@example.com")
        c_other.post(
            "/organizations/create",
            data={"csrf_token": self._csrf(c_other, "/organizations/create"), "name": "Org B", "owner_mode": "self"},
        )

        # Add Admin + Staff into Org A
        for em, role in (("admin4@example.com", "admin"), ("staff4@example.com", "viewer")):
            self.client.post(
                "/memberships/invite",
                data={"csrf_token": self._csrf(self.client, "/memberships/"), "email": em, "role": role},
            )
            tok = _extract_invite_token(self.sent_emails[-1]["text_body"])
            cl = self.app.test_client()
            self._login(cl, em)
            cl.post(f"/invitations/{tok}", data={"csrf_token": self._csrf(cl, f"/invitations/{tok}")})

        with self.app.app_context():
            org_a = AccOrganization.query.filter_by(name="Org A").one()
            org_b = AccOrganization.query.filter_by(name="Org B").one()
            owner_a_mem = AccOrgMember.query.filter_by(acc_organization_id=org_a.id, role=AccOrgRole.OWNER).one()
            staff_mem = AccOrgMember.query.filter_by(acc_organization_id=org_a.id, role=AccOrgRole.VIEWER).one()
            other_mem = AccOrgMember.query.filter_by(acc_organization_id=org_b.id).one()
            owner_a_id, staff_id, other_mem_id = owner_a_mem.id, staff_mem.id, other_mem.id

        # Admin CANNOT invite Owner (403), demote/suspend Owner (403), or modify Org B member (IDOR -> 404)
        c_admin = self.app.test_client()
        self._login(c_admin, "admin4@example.com")
        self.assertEqual(
            c_admin.post(
                "/memberships/invite",
                data={"csrf_token": self._csrf(c_admin, "/memberships/"), "email": "x@example.com", "role": "owner"},
            ).status_code,
            403,
        )
        self.assertEqual(
            c_admin.post(
                f"/memberships/{owner_a_id}/role",
                data={"csrf_token": self._csrf(c_admin, "/memberships/"), "role": "viewer"},
            ).status_code,
            403,
        )
        self.assertEqual(
            c_admin.post(
                f"/memberships/{other_mem_id}/suspend",
                data={"csrf_token": self._csrf(c_admin, "/memberships/")},
            ).status_code,
            404,
        )

        # Admin upgrades Staff -> Accountant, then suspends Staff -> Staff blocked from /dashboard AND cannot be re-invited!
        c_staff = self.app.test_client()
        self._login(c_staff, "staff4@example.com")
        self.assertEqual(c_staff.get("/memberships/").status_code, 403)  # Viewer lacks members.view

        c_admin.post(
            f"/memberships/{staff_id}/role",
            data={"csrf_token": self._csrf(c_admin, "/memberships/"), "role": "accountant"},
        )
        c_admin.post(
            f"/memberships/{staff_id}/suspend",
            data={"csrf_token": self._csrf(c_admin, "/memberships/"), "reason": "Audit review"},
        )
        self.assertEqual(c_staff.get("/dashboard").status_code, 403)
        self.assertEqual(
            c_admin.post(
                "/memberships/invite",
                data={"csrf_token": self._csrf(c_admin, "/memberships/"), "email": "staff4@example.com", "role": "viewer"},
            ).status_code,
            409,
        )

        # Reactivate restores access; then Staff leaves voluntarily; then re-invited & rejoins preserving history!
        c_admin.post(
            f"/memberships/{staff_id}/reactivate",
            data={"csrf_token": self._csrf(c_admin, "/memberships/")},
        )
        self.assertEqual(c_staff.get("/dashboard").status_code, 200)

        leave_res = c_staff.post(
            "/memberships/leave",
            data={"csrf_token": self._csrf(c_staff, "/dashboard")},
            follow_redirects=False,
        )
        self.assertEqual(leave_res.status_code, 302)
        self.assertEqual(c_staff.get("/dashboard").headers["Location"].endswith("/onboarding"), True)

        self.client.post(
            "/memberships/invite",
            data={"csrf_token": self._csrf(self.client, "/memberships/"), "email": "staff4@example.com", "role": "finance_executive"},
        )
        rejoin_tok = _extract_invite_token(self.sent_emails[-1]["text_body"])
        c_staff.post(
            f"/invitations/{rejoin_tok}",
            data={"csrf_token": self._csrf(c_staff, f"/invitations/{rejoin_tok}")},
        )
        self.assertEqual(c_staff.get("/dashboard").status_code, 200)
        with self.app.app_context():
            staff_user = AccUser.query.filter_by(email="staff4@example.com").one()
            rows = (
                AccOrgMember.query.filter_by(acc_organization_id=org_a.id, acc_user_id=staff_user.id)
                .order_by(AccOrgMember.id.asc())
                .all()
            )
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0].status, AccMemberStatus.REMOVED)
            self.assertIsNone(rows[0].active_slot_sentinel)
            self.assertEqual(rows[1].status, AccMemberStatus.ACTIVE)
            self.assertEqual(rows[1].role, AccOrgRole.FINANCE_EXECUTIVE)
            self.assertEqual(rows[1].active_slot_sentinel, 1)

        # Last-Owner Guard: sole Owner CANNOT leave Org A until another Owner is promoted
        sole_leave = self.client.post(
            "/memberships/leave",
            data={"csrf_token": self._csrf(self.client, "/dashboard")},
        )
        self.assertEqual(sole_leave.status_code, 400)
        with self.app.app_context():
            self.assertEqual(AccAuditLog.query.filter_by(event_type="member.last_owner_blocked").count(), 1)

        # Ordinary role-change endpoint must reject promoting Admin4 to Owner (403); use dedicated Owner Transfer
        with self.app.app_context():
            admin_mem = AccOrgMember.query.filter_by(acc_organization_id=org_a.id, role=AccOrgRole.ADMIN).one()
            admin_mem_id = admin_mem.id
            org_a_code = db.session.get(AccOrganization, org_a.id).acc_code
        blocked_prom = self.client.post(
            f"/memberships/{admin_mem_id}/role",
            data={"csrf_token": self._csrf(self.client, "/memberships/"), "role": "owner"},
            follow_redirects=False,
        )
        self.assertEqual(blocked_prom.status_code, 403)
        self.client.post(
            "/organizations/transfer-ownership",
            data={
                "csrf_token": self._csrf(self.client, "/organizations/settings"),
                "target_member_id": str(admin_mem_id),
                "keep_actor_as": "owner",
                "confirm_code": org_a_code,
                "confirm_ack": "1",
            },
            follow_redirects=False,
        )
        ok_leave = self.client.post(
            "/memberships/leave",
            data={"csrf_token": self._csrf(self.client, "/dashboard")},
            follow_redirects=False,
        )
        self.assertEqual(ok_leave.status_code, 302)

    def test_05_multi_business_switcher_session_isolation_and_settings(self):
        uid = self._seed_verified_user(email="ca@example.com", full_name="Chartered Accountant")
        self._seed_verified_user(email="client-owner@example.com", full_name="Client Owner")

        # Client owns Biz B and invites CA as Viewer; CA owns Biz A
        c_client = self.app.test_client()
        self._login(c_client, "client-owner@example.com")
        c_client.post(
            "/organizations/create",
            data={"csrf_token": self._csrf(c_client, "/organizations/create"), "name": "Client Biz B", "owner_mode": "self"},
        )
        c_client.post(
            "/memberships/invite",
            data={"csrf_token": self._csrf(c_client, "/memberships/"), "email": "ca@example.com", "role": "viewer"},
        )
        tok_b = _extract_invite_token(self.sent_emails[-1]["text_body"])

        # Unauthorized Org C for negative switcher check
        self._seed_verified_user(email="stranger5@example.com", full_name="Outsider")
        c_stranger = self.app.test_client()
        self._login(c_stranger, "stranger5@example.com")
        c_stranger.post(
            "/organizations/create",
            data={"csrf_token": self._csrf(c_stranger, "/organizations/create"), "name": "Forbidden Org C", "owner_mode": "self"},
        )

        # CA creates Biz A + accepts Biz B invite
        self._login(self.client, "ca@example.com")
        self.client.post(
            "/organizations/create",
            data={"csrf_token": self._csrf(self.client, "/organizations/create"), "name": "CA Practice A", "owner_mode": "self"},
        )
        self.client.post(f"/invitations/{tok_b}", data={"csrf_token": self._csrf(self.client, f"/invitations/{tok_b}")})

        with self.app.app_context():
            org_a = AccOrganization.query.filter_by(name="CA Practice A").one()
            org_b = AccOrganization.query.filter_by(name="Client Biz B").one()
            org_c = AccOrganization.query.filter_by(name="Forbidden Org C").one()
            oid_a, oid_b, oid_c = org_a.id, org_b.id, org_c.id

        # Fresh client with 2 active memberships & unset session redirects to /organizations/select
        c_multi = self.app.test_client()
        self._login(c_multi, "ca@example.com")
        with self.app.app_context():
            user_updated_before = db.session.get(AccUser, uid).updated_at
        pick_redir = c_multi.get("/dashboard", follow_redirects=False)
        self.assertEqual(pick_redir.status_code, 302)
        self.assertIn("/organizations/select", pick_redir.headers["Location"])

        # Switch to Biz A (Owner): has settings & team management access
        s_csrf = self._csrf(c_multi, "/organizations/select")
        sw_a = c_multi.post(
            "/organizations/switch",
            data={"csrf_token": s_csrf, "target_org_id": str(oid_a)},
            follow_redirects=False,
        )
        self.assertEqual(sw_a.status_code, 302)
        self.assertEqual(c_multi.get("/organizations/settings").status_code, 200)
        set_csrf = self._csrf(c_multi, "/organizations/settings")
        self.assertEqual(
            c_multi.post(
                "/organizations/settings",
                data={
                    "csrf_token": set_csrf,
                    "name": "CA Practice A Renamed",
                    "fiscal_year_start_month": "4",
                    "base_currency": "INR",
                    "accounting_method": "cash",
                },
                follow_redirects=False,
            ).status_code,
            302,
        )

        # Switch to Biz B (Viewer): team/settings access revoked immediately without touching User DB row
        sw_b_csrf = self._csrf(c_multi, "/organizations/select")
        sw_b = c_multi.post(
            "/organizations/switch",
            data={"csrf_token": sw_b_csrf, "target_org_id": str(oid_b)},
            follow_redirects=False,
        )
        self.assertEqual(sw_b.status_code, 302)
        self.assertIn("Client Biz B", c_multi.get("/dashboard").get_data(as_text=True))
        self.assertEqual(c_multi.get("/memberships/").status_code, 403)
        self.assertEqual(c_multi.get("/organizations/settings").status_code, 403)

        # Attempt unauthorized switch to Org C fails closed (403)
        sw_c_csrf = self._csrf(c_multi, "/organizations/select")
        self.assertEqual(
            c_multi.post(
                "/organizations/switch",
                data={"csrf_token": sw_c_csrf, "target_org_id": str(oid_c)},
            ).status_code,
            403,
        )

        with self.app.app_context():
            self.assertEqual(db.session.get(AccUser, uid).updated_at, user_updated_before)
            self.assertEqual(AccOrganization.query.get(oid_a).name, "CA Practice A Renamed")
            self.assertGreaterEqual(AccAuditLog.query.filter_by(event_type="org.switched").count(), 2)

    def test_06_designated_owner_recovery_delivery_failure_and_security(self):
        """Phase 4.1: Designated Owner inspection, failed-delivery recovery, expiry reissue, & security guards."""
        self._seed_verified_user(email="admin6@example.com", full_name="Creator Admin")
        self._seed_verified_user(email="owner6@example.com", full_name="Designated Owner")
        self._seed_verified_user(email="wrong6@example.com", full_name="Wrong User")
        self._seed_verified_user(email="outsider6@example.com", full_name="Outsider User")
        self._seed_verified_user(email="viewer6@example.com", full_name="Viewer Member")

        # Simulate mail delivery failure when creating Pending Owner business
        failed_attempts: list[dict] = []
        self.app.extensions["acc_mail_sender"] = lambda **kw: (
            failed_attempts.append(kw) and False
        )

        self._login(self.client, "admin6@example.com")
        csrf_create = self._csrf(self.client, "/organizations/create")
        res_create = self.client.post(
            "/organizations/create",
            data={
                "csrf_token": csrf_create,
                "name": "Recovery Corp",
                "owner_mode": "designated",
                "designated_owner_email": "owner6@example.com",
            },
            follow_redirects=True,
        )
        self.assertEqual(res_create.status_code, 200)
        body_create = res_create.get_data(as_text=True)
        self.assertIn("email delivery to owner6@example.com failed", body_create)
        self.assertNotIn("Invitation sent", body_create)
        self.assertEqual(len(failed_attempts), 1)
        first_tok = _extract_invite_token(failed_attempts[0]["text_body"])

        with self.app.app_context():
            org = AccOrganization.query.filter_by(name="Recovery Corp").one()
            org_id = org.id
            inv1 = AccInvitation.query.filter_by(acc_organization_id=org_id).one()
            inv1_id = inv1.id
            inv1_hash = inv1.token_hash
            self.assertEqual(org.status, AccOrganizationStatus.PENDING_OWNER)
            self.assertEqual(inv1.delivery_status, "failed")
            self.assertIsNotNone(inv1.last_delivery_attempt_at)
            self.assertIsNotNone(inv1.delivery_error)
            self.assertNotIn(first_tok, str(inv1.delivery_error))
            fail_audits = AccAuditLog.query.filter_by(
                acc_organization_id=org_id, event_type="member.invite_delivery_failed"
            ).all()
            self.assertEqual(len(fail_audits), 1)
            self.assertNotIn(first_tok, str(fail_audits[0].meta_json or ""))
            self.assertNotIn(first_tok, fail_audits[0].summary)

        # Authorized Admin can inspect status (JSON endpoint & select UI), with zero token exposure
        inspect_res = self.client.get(f"/organizations/{org_id}/owner-invitation")
        self.assertEqual(inspect_res.status_code, 200)
        inspect_json = inspect_res.get_json()
        self.assertTrue(inspect_json["ok"])
        self.assertEqual(inspect_json["invitation"]["email"], "owner6@example.com")
        self.assertEqual(inspect_json["invitation"]["delivery_status"], "failed")
        self.assertTrue(inspect_json["invitation"]["delivery_failed"])
        self.assertNotIn(first_tok, str(inspect_json))
        self.assertNotIn(inv1_hash, str(inspect_json))

        select_html = self.client.get("/organizations/select").get_data(as_text=True)
        self.assertIn("Pending Owner Recovery", select_html)
        self.assertIn("Delivery Failed", select_html)
        self.assertIn("Resend / Reissue Owner Invite", select_html)

        # Outsider (cross-tenant) cannot inspect or reissue -> 403
        c_out = self.app.test_client()
        self._login(c_out, "outsider6@example.com")
        self.assertEqual(c_out.get(f"/organizations/{org_id}/owner-invitation").status_code, 403)
        out_csrf = self._csrf(c_out, "/organizations/select")
        self.assertEqual(
            c_out.post(
                f"/organizations/{org_id}/recover-owner-invite",
                data={"csrf_token": out_csrf},
            ).status_code,
            403,
        )

        # Admin CANNOT swap/replace designated Owner email -> 403 + RBAC denied audit
        csrf_sel = self._csrf(self.client, "/organizations/select")
        swap_res = self.client.post(
            f"/organizations/{org_id}/recover-owner-invite",
            data={"csrf_token": csrf_sel, "designated_owner_email": "attacker6@example.com"},
        )
        self.assertEqual(swap_res.status_code, 403)
        with self.app.app_context():
            self.assertGreaterEqual(
                AccAuditLog.query.filter_by(acc_organization_id=org_id, event_type="rbac.denied").count(),
                2,
            )

        # Non-admin (viewer) member of same org cannot reissue -> 403
        with self.app.app_context():
            viewer_u = AccUser.query.filter_by(email="viewer6@example.com").one()
            db.session.add(
                AccOrgMember(
                    acc_organization_id=org_id,
                    acc_user_id=viewer_u.id,
                    role=AccOrgRole.VIEWER,
                    status=AccMemberStatus.ACTIVE,
                    active_slot_sentinel=1,
                )
            )
            db.session.commit()
        c_view = self.app.test_client()
        self._login(c_view, "viewer6@example.com")
        view_csrf = self._csrf(c_view, "/organizations/select")
        self.assertEqual(
            c_view.post(
                f"/organizations/{org_id}/recover-owner-invite",
                data={"csrf_token": view_csrf},
            ).status_code,
            403,
        )

        # Restore mail transport and reissue -> revokes old invite, issues new token to exact email
        self.app.extensions["acc_mail_sender"] = lambda **kw: (
            self.sent_emails.append(kw) or True
        )
        reissue_res = self.client.post(
            f"/organizations/{org_id}/recover-owner-invite",
            data={"csrf_token": self._csrf(self.client, "/organizations/select")},
            follow_redirects=True,
        )
        self.assertEqual(reissue_res.status_code, 200)
        self.assertIn("Replacement designated Owner invitation sent to owner6@example.com.", reissue_res.get_data(as_text=True))
        self.assertEqual(self.sent_emails[-1]["to_email"], "owner6@example.com")
        second_tok = _extract_invite_token(self.sent_emails[-1]["text_body"])
        self.assertNotEqual(second_tok, first_tok)

        # Old token must be rejected as revoked (410)
        c_owner = self.app.test_client()
        self._login(c_owner, "owner6@example.com")
        self.assertEqual(c_owner.get(f"/invitations/{first_tok}").status_code, 410)

        # Expire second invite and verify expired-invite recovery creates third token and revokes second
        with self.app.app_context():
            old_row = db.session.get(AccInvitation, inv1_id)
            self.assertIsNotNone(old_row.revoked_at)
            self.assertIsNone(old_row.pending_slot_sentinel)
            inv2 = (
                AccInvitation.query.filter(
                    AccInvitation.acc_organization_id == org_id,
                    AccInvitation.revoked_at.is_(None),
                )
                .one()
            )
            inv2_id = inv2.id
            self.assertEqual(inv2.delivery_status, "sent")
            self.assertEqual(inv2.email, "owner6@example.com")
            self.assertNotEqual(inv2.token_hash, inv1_hash)
            inv2.expires_at = datetime.datetime.utcnow() - datetime.timedelta(hours=1)
            db.session.commit()

        exp_inspect = self.client.get(f"/organizations/{org_id}/owner-invitation").get_json()
        self.assertTrue(exp_inspect["invitation"]["is_expired"])
        self.assertEqual(c_owner.get(f"/invitations/{second_tok}").status_code, 410)

        self.client.post(
            f"/organizations/{org_id}/recover-owner-invite",
            data={"csrf_token": self._csrf(self.client, "/organizations/select")},
        )
        third_tok = _extract_invite_token(self.sent_emails[-1]["text_body"])
        self.assertNotEqual(third_tok, second_tok)
        self.assertEqual(c_owner.get(f"/invitations/{second_tok}").status_code, 410)

        with self.app.app_context():
            self.assertIsNotNone(db.session.get(AccInvitation, inv2_id).revoked_at)
            reissue_audits = AccAuditLog.query.filter_by(
                acc_organization_id=org_id, event_type="member.owner_invite_reissued"
            ).all()
            self.assertEqual(len(reissue_audits), 2)
            for a in reissue_audits:
                self.assertNotIn(second_tok, str(a.meta_json or ""))
                self.assertNotIn(third_tok, str(a.meta_json or ""))

        # Mismatched email cannot accept -> 403 and org stays PENDING_OWNER
        c_wrong = self.app.test_client()
        self._login(c_wrong, "wrong6@example.com")
        w_csrf = self._csrf(c_wrong, f"/invitations/{third_tok}")
        self.assertEqual(
            c_wrong.post(f"/invitations/{third_tok}", data={"csrf_token": w_csrf}).status_code,
            403,
        )
        with self.app.app_context():
            self.assertEqual(db.session.get(AccOrganization, org_id).status, AccOrganizationStatus.PENDING_OWNER)

        # Designated Owner accepts fresh token -> org + workspace activate atomically & replay blocked
        o_csrf = self._csrf(c_owner, f"/invitations/{third_tok}")
        ok_accept = c_owner.post(
            f"/invitations/{third_tok}",
            data={"csrf_token": o_csrf},
            follow_redirects=False,
        )
        self.assertEqual(ok_accept.status_code, 302)
        self.assertEqual(c_owner.get("/dashboard").status_code, 200)
        self.assertEqual(c_owner.get(f"/invitations/{third_tok}").status_code, 410)
        # Reissue attempt once org is ACTIVE fails closed (409)
        self.assertEqual(
            self.client.post(
                f"/organizations/{org_id}/recover-owner-invite",
                data={"csrf_token": self._csrf(self.client, "/organizations/select")},
            ).status_code,
            409,
        )

        with self.app.app_context():
            org_after = db.session.get(AccOrganization, org_id)
            self.assertEqual(org_after.status, AccOrganizationStatus.ACTIVE)
            self.assertIsNotNone(org_after.workspace.activated_at)
            owners = AccOrgMember.query.filter_by(
                acc_organization_id=org_id, role=AccOrgRole.OWNER, status=AccMemberStatus.ACTIVE
            ).all()
            self.assertEqual(len(owners), 1)
            self.assertEqual(Organization.query.get(101).name, "Existing CRM Org")

    def test_07_team_invitation_delivery_failure_reissue_and_concurrent_guards(self):
        """Phase 4.1: Team invite delivery failure tracking, retry/reissue, & duplicate Owner guard."""
        from accounts.memberships.services import accept_invitation_existing_user

        self._seed_verified_user(email="owner7@example.com", full_name="Owner Seven")
        admin7_id = self._seed_verified_user(email="admin7@example.com", full_name="Admin Seven")
        staff7_id = self._seed_verified_user(email="staff7@example.com", full_name="Staff Seven")

        self._login(self.client, "owner7@example.com")
        self.client.post(
            "/organizations/create",
            data={"csrf_token": self._csrf(self.client, "/organizations/create"), "name": "Team Rec Co", "owner_mode": "self"},
        )
        with self.app.app_context():
            org_id = AccOrganization.query.filter_by(name="Team Rec Co").one().id

        # Fail SMTP during member invite creation
        failed_mails: list[dict] = []
        self.app.extensions["acc_mail_sender"] = lambda **kw: (
            failed_mails.append(kw) and False
        )
        res_fail = self.client.post(
            "/memberships/invite",
            data={"csrf_token": self._csrf(self.client, "/memberships/"), "email": "staff7@example.com", "role": "accountant"},
            follow_redirects=True,
        )
        self.assertEqual(res_fail.status_code, 200)
        html_fail = res_fail.get_data(as_text=True)
        self.assertIn("email delivery failed", html_fail)
        self.assertIn("Delivery Failed", html_fail)
        self.assertNotIn("Invitation sent to", html_fail)
        old_tok = _extract_invite_token(failed_mails[0]["text_body"])

        with self.app.app_context():
            inv1 = AccInvitation.query.filter_by(acc_organization_id=org_id, email="staff7@example.com").one()
            inv1_id = inv1.id
            self.assertEqual(inv1.delivery_status, "failed")
            self.assertIsNotNone(inv1.delivery_error)
            self.assertEqual(
                AccAuditLog.query.filter_by(acc_organization_id=org_id, event_type="member.invite_delivery_failed").count(),
                1,
            )

        # Retry/reissue with working mail sender
        self.app.extensions["acc_mail_sender"] = lambda **kw: (
            self.sent_emails.append(kw) or True
        )
        res_retry = self.client.post(
            f"/memberships/invitations/{inv1_id}/reissue",
            data={"csrf_token": self._csrf(self.client, "/memberships/")},
            follow_redirects=True,
        )
        self.assertEqual(res_retry.status_code, 200)
        self.assertIn("Replacement invitation sent to staff7@example.com.", res_retry.get_data(as_text=True))
        new_tok = _extract_invite_token(self.sent_emails[-1]["text_body"])
        self.assertNotEqual(new_tok, old_tok)

        # Old token revoked (410)
        c_staff = self.app.test_client()
        self._login(c_staff, "staff7@example.com")
        self.assertEqual(c_staff.get(f"/invitations/{old_tok}").status_code, 410)

        # Add Admin7 & verify Admin cannot reissue an Owner invite (403 escalation guard)
        self.client.post(
            "/memberships/invite",
            data={"csrf_token": self._csrf(self.client, "/memberships/"), "email": "admin7@example.com", "role": "admin"},
        )
        adm_tok = _extract_invite_token(self.sent_emails[-1]["text_body"])
        c_adm = self.app.test_client()
        self._login(c_adm, "admin7@example.com")
        c_adm.post(f"/invitations/{adm_tok}", data={"csrf_token": self._csrf(c_adm, f"/invitations/{adm_tok}")})

        self.client.post(
            "/memberships/invite",
            data={"csrf_token": self._csrf(self.client, "/memberships/"), "email": "owner2@example.com", "role": "owner"},
        )
        with self.app.app_context():
            owner2_inv_id = AccInvitation.query.filter_by(acc_organization_id=org_id, email="owner2@example.com").one().id
        self.assertEqual(
            c_adm.post(
                f"/memberships/invitations/{owner2_inv_id}/reissue",
                data={"csrf_token": self._csrf(c_adm, "/memberships/")},
            ).status_code,
            403,
        )

        # Expire active staff7 invite -> verify Expired Invitations section & reissue works
        with self.app.app_context():
            inv2 = (
                AccInvitation.query.filter(
                    AccInvitation.acc_organization_id == org_id,
                    AccInvitation.email == "staff7@example.com",
                    AccInvitation.revoked_at.is_(None),
                )
                .one()
            )
            inv2_id = inv2.id
            inv2.expires_at = datetime.datetime.utcnow() - datetime.timedelta(minutes=5)
            db.session.commit()

        team_html = self.client.get("/memberships/").get_data(as_text=True)
        self.assertIn("Expired Invitations", team_html)
        self.assertIn("Reissue Invitation", team_html)

        self.client.post(
            f"/memberships/invitations/{inv2_id}/reissue",
            data={"csrf_token": self._csrf(self.client, "/memberships/")},
        )
        final_tok = _extract_invite_token(self.sent_emails[-1]["text_body"])
        self.assertEqual(
            c_staff.post(
                f"/invitations/{final_tok}",
                data={"csrf_token": self._csrf(c_staff, f"/invitations/{final_tok}")},
                follow_redirects=False,
            ).status_code,
            302,
        )

        # Direct service guard: DESIGNATED_OWNER invite cannot create a duplicate active OWNER if one exists
        with self.app.app_context():
            dup_inv = AccInvitation(
                acc_organization_id=org_id,
                email="extra-owner7@example.com",
                role=AccOrgRole.OWNER,
                invitation_purpose=AccInvitationPurpose.DESIGNATED_OWNER,
                token_hash=hash_invitation_token("extra-tok-7"),
                pending_slot_sentinel=1,
                expires_at=datetime.datetime.utcnow() + datetime.timedelta(hours=24),
            )
            extra_u = AccUser(
                full_name="Extra Owner",
                email="extra-owner7@example.com",
                password_hash=hash_password("StrongPass!9"),
                email_verified_at=datetime.datetime.utcnow(),
                is_active=True,
                token_version=1,
            )
            db.session.add_all([dup_inv, extra_u])
            db.session.commit()
            res_dup = accept_invitation_existing_user(invitation_id=dup_inv.id, user=extra_u)
            self.assertFalse(res_dup.ok)
            self.assertEqual(res_dup.status_code, 409)
            owners = AccOrgMember.query.filter_by(
                acc_organization_id=org_id, role=AccOrgRole.OWNER, status=AccMemberStatus.ACTIVE
            ).all()
            self.assertEqual(len(owners), 1)
            self.assertEqual(
                AccOrgMember.query.filter_by(acc_organization_id=org_id, acc_user_id=staff7_id, status=AccMemberStatus.ACTIVE).count(),
                1,
            )
            self.assertIsNotNone(db.session.get(AccUser, admin7_id))

    def test_08_lock_ordering_deadlock_409_and_single_use_race(self):
        """Phase 4.1 concurrency: canonical org->member->invite lock order, deadlock 409, & single-use race."""
        import threading
        from unittest.mock import patch

        from sqlalchemy import event, create_engine, text as sa_text
        from sqlalchemy.exc import OperationalError

        from accounts.memberships.services import accept_invitation_existing_user
        from accounts.organizations.services import (
            create_standalone_business,
            reissue_designated_owner_invitation,
        )

        admin_id = self._seed_verified_user(email="admin8@example.com", full_name="Admin Eight")
        owner_id = self._seed_verified_user(email="owner8@example.com", full_name="Owner Eight")

        with self.app.app_context():
            admin_u = db.session.get(AccUser, admin_id)
            created = create_standalone_business(
                creator=admin_u,
                name="Lock Order Co",
                owner_mode="designated",
                designated_owner_email="owner8@example.com",
            )
            self.assertTrue(created.ok)
            org_id = int(created.organization.id)
            inv1_id = int(created.owner_invitation.id)

        # 1. Verify canonical FOR UPDATE lock order (acc_organization -> acc_org_member -> acc_invitation)
        reissue_locks: list[str] = []
        accept_locks: list[str] = []

        def _make_listener(bucket: list[str]):
            def _listener(orm_execute_state):
                stmt = orm_execute_state.statement
                if getattr(stmt, "_for_update_arg", None) is not None:
                    mapper = orm_execute_state.bind_mapper
                    if mapper is not None:
                        bucket.append(mapper.local_table.name)
            return _listener

        listener_reissue = _make_listener(reissue_locks)
        event.listen(db.session, "do_orm_execute", listener_reissue)
        try:
            with self.app.app_context():
                admin_u = db.session.get(AccUser, admin_id)
                res_re = reissue_designated_owner_invitation(org_id=org_id, actor=admin_u)
                self.assertTrue(res_re.ok)
                inv2_id = int(res_re.invitation.id)
        finally:
            event.remove(db.session, "do_orm_execute", listener_reissue)

        self.assertGreaterEqual(len(reissue_locks), 3)
        self.assertEqual(reissue_locks[0], "acc_organization")
        self.assertEqual(reissue_locks[1], "acc_org_member")
        self.assertTrue(all(t == "acc_invitation" for t in reissue_locks[2:]))

        # 2. Verify MySQL deadlock (1213) returns controlled 409 with clean rollback in BOTH paths
        class _FakeDeadlockOrig(Exception):
            args = (1213, "Deadlock found when trying to get lock; try restarting transaction")

        deadlock_exc = OperationalError("COMMIT", {}, _FakeDeadlockOrig())

        with self.app.app_context():
            admin_u = db.session.get(AccUser, admin_id)
            with patch.object(db.session, "commit", side_effect=deadlock_exc):
                res_dl_reissue = reissue_designated_owner_invitation(org_id=org_id, actor=admin_u)
            self.assertFalse(res_dl_reissue.ok)
            self.assertEqual(res_dl_reissue.status_code, 409)
            self.assertIsNone(db.session.get(AccInvitation, inv2_id).revoked_at)

            owner_u = db.session.get(AccUser, owner_id)
            with patch.object(db.session, "commit", side_effect=deadlock_exc):
                res_dl_accept = accept_invitation_existing_user(invitation_id=inv2_id, user=owner_u)
            self.assertFalse(res_dl_accept.ok)
            self.assertEqual(res_dl_accept.status_code, 409)
            self.assertIsNone(db.session.get(AccInvitation, inv2_id).accepted_at)
            self.assertEqual(db.session.get(AccOrganization, org_id).status, AccOrganizationStatus.PENDING_OWNER)

        # 3. Verify canonical lock order on accept_invitation_existing_user()
        listener_accept = _make_listener(accept_locks)
        event.listen(db.session, "do_orm_execute", listener_accept)
        try:
            with self.app.app_context():
                # First confirm revoked inv1 stays 410 and cannot become valid again
                owner_u = db.session.get(AccUser, owner_id)
                rev_res = accept_invitation_existing_user(invitation_id=inv1_id, user=owner_u)
                self.assertFalse(rev_res.ok)
                self.assertEqual(rev_res.status_code, 410)

                accept_locks.clear()
                ok_res = accept_invitation_existing_user(invitation_id=inv2_id, user=owner_u)
                self.assertTrue(ok_res.ok)
                self.assertEqual(ok_res.status_code, 200)
        finally:
            event.remove(db.session, "do_orm_execute", listener_accept)

        self.assertEqual(accept_locks, ["acc_organization", "acc_org_member", "acc_invitation"])

        # Replaying inv1 or inv2 still fails cleanly (410)
        with self.app.app_context():
            owner_u = db.session.get(AccUser, owner_id)
            self.assertEqual(accept_invitation_existing_user(invitation_id=inv1_id, user=owner_u).status_code, 410)
            self.assertEqual(accept_invitation_existing_user(invitation_id=inv2_id, user=owner_u).status_code, 410)

        # 4. Concurrent threads racing reissue vs accept on a fresh Pending Owner org
        admin_b = self._seed_verified_user(email="admin8b@example.com", full_name="Admin 8B")
        owner_b = self._seed_verified_user(email="owner8b@example.com", full_name="Owner 8B")
        with self.app.app_context():
            created_b = create_standalone_business(
                creator=db.session.get(AccUser, admin_b),
                name="Concurrent Race Co",
                owner_mode="designated",
                designated_owner_email="owner8b@example.com",
            )
            org_b_id = int(created_b.organization.id)
            inv_b_id = int(created_b.owner_invitation.id)

        # Ensure SQLite WAL for cleaner concurrent thread reads/writes
        wal_eng = create_engine(self.db_uri)
        try:
            with wal_eng.begin() as conn:
                conn.execute(sa_text("PRAGMA journal_mode=WAL"))
        finally:
            wal_eng.dispose()

        barrier = threading.Barrier(2)
        outcomes: dict[str, tuple[bool, int]] = {}

        def _run_reissue():
            with self.app.app_context():
                try:
                    u = db.session.get(AccUser, admin_b)
                    barrier.wait(timeout=5)
                    r = reissue_designated_owner_invitation(org_id=org_b_id, actor=u)
                    outcomes["reissue"] = (r.ok, r.status_code)
                finally:
                    db.session.remove()

        def _run_accept():
            with self.app.app_context():
                try:
                    u = db.session.get(AccUser, owner_b)
                    barrier.wait(timeout=5)
                    r = accept_invitation_existing_user(invitation_id=inv_b_id, user=u)
                    outcomes["accept"] = (r.ok, r.status_code)
                finally:
                    db.session.remove()

        t1 = threading.Thread(target=_run_reissue)
        t2 = threading.Thread(target=_run_accept)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

        self.assertEqual(set(outcomes.keys()), {"reissue", "accept"})
        reissue_ok, reissue_code = outcomes["reissue"]
        accept_ok, accept_code = outcomes["accept"]
        # Strictly one or neither (if lock contention 409) wins; NEVER both accept & reissue old inv
        self.assertFalse(reissue_ok and accept_ok)
        self.assertTrue(reissue_ok or accept_ok)
        if accept_ok:
            self.assertIn(reissue_code, (409,))
        if reissue_ok:
            self.assertIn(accept_code, (409, 410))

        with self.app.app_context():
            owners_b = AccOrgMember.query.filter_by(
                acc_organization_id=org_b_id, role=AccOrgRole.OWNER, status=AccMemberStatus.ACTIVE
            ).all()
            self.assertLessEqual(len(owners_b), 1)
            if reissue_ok:
                self.assertIsNotNone(db.session.get(AccInvitation, inv_b_id).revoked_at)

    def test_09_recovery_authorization_race_demotion_suspension_and_removal(self):
        """Phase 4.1 auth race: recovery re-locks and rejects concurrently demoted/suspended/removed actors."""
        from sqlalchemy import create_engine, text as sa_text

        from accounts.organizations.services import (
            create_standalone_business,
            reissue_designated_owner_invitation,
        )

        admin_id = self._seed_verified_user(email="admin9@example.com", full_name="Admin Nine")
        self._seed_verified_user(email="owner9@example.com", full_name="Owner Nine")

        with self.app.app_context():
            admin_u = db.session.get(AccUser, admin_id)
            created = create_standalone_business(
                creator=admin_u,
                name="Auth Race Co",
                owner_mode="designated",
                designated_owner_email="owner9@example.com",
            )
            org_id = int(created.organization.id)
            inv_id = int(created.owner_invitation.id)

        ext_engine = create_engine(self.db_uri)
        try:
            with self.app.app_context():
                # Prime stale ORM identity map in current session with ADMIN / ACTIVE membership
                actor = db.session.get(AccUser, admin_id)
                stale_mem = AccOrgMember.query.filter_by(
                    acc_organization_id=org_id, acc_user_id=admin_id
                ).one()
                self.assertEqual(stale_mem.role, AccOrgRole.ADMIN)
                self.assertEqual(stale_mem.status, AccMemberStatus.ACTIVE)

                # 1. Concurrent role demotion (ADMIN -> VIEWER) committed by external writer
                with ext_engine.begin() as conn:
                    conn.execute(
                        sa_text(
                            "UPDATE acc_org_member SET role = 'viewer' WHERE id = :mid"
                        ),
                        {"mid": stale_mem.id},
                    )
                res_demoted = reissue_designated_owner_invitation(org_id=org_id, actor=actor)
                self.assertFalse(res_demoted.ok)
                self.assertEqual(res_demoted.status_code, 403)
                inv_row = db.session.get(AccInvitation, inv_id)
                self.assertIsNone(inv_row.revoked_at)

                # 2. Restore role to ADMIN, then concurrent suspension (ACTIVE -> SUSPENDED)
                with ext_engine.begin() as conn:
                    conn.execute(
                        sa_text(
                            "UPDATE acc_org_member SET role = 'admin', status = 'suspended' WHERE id = :mid"
                        ),
                        {"mid": stale_mem.id},
                    )
                res_suspended = reissue_designated_owner_invitation(org_id=org_id, actor=actor)
                self.assertFalse(res_suspended.ok)
                self.assertEqual(res_suspended.status_code, 403)
                self.assertIsNone(db.session.get(AccInvitation, inv_id).revoked_at)

                # 3. Concurrent removal (status -> REMOVED, active_slot_sentinel -> NULL)
                with ext_engine.begin() as conn:
                    conn.execute(
                        sa_text(
                            "UPDATE acc_org_member SET status = 'removed', active_slot_sentinel = NULL WHERE id = :mid"
                        ),
                        {"mid": stale_mem.id},
                    )
                res_removed = reissue_designated_owner_invitation(org_id=org_id, actor=actor)
                self.assertFalse(res_removed.ok)
                self.assertEqual(res_removed.status_code, 403)
                self.assertIsNone(db.session.get(AccInvitation, inv_id).revoked_at)

                # 4. Restore ADMIN ACTIVE -> recovery succeeds again (with original email preserved)
                with ext_engine.begin() as conn:
                    conn.execute(
                        sa_text(
                            "UPDATE acc_org_member SET role = 'admin', status = 'active', active_slot_sentinel = 1 WHERE id = :mid"
                        ),
                        {"mid": stale_mem.id},
                    )
                res_ok = reissue_designated_owner_invitation(org_id=org_id, actor=actor)
                self.assertTrue(res_ok.ok)
                self.assertEqual(res_ok.invitation.email, "owner9@example.com")
                # Admin still cannot swap email even when active
                res_swap = reissue_designated_owner_invitation(
                    org_id=org_id, actor=actor, requested_owner_email="evil9@example.com"
                )
                self.assertFalse(res_swap.ok)
                self.assertEqual(res_swap.status_code, 403)

                self.assertGreaterEqual(
                    AccAuditLog.query.filter_by(acc_organization_id=org_id, event_type="rbac.denied").count(),
                    4,
                )
        finally:
            ext_engine.dispose()


if __name__ == "__main__":
    unittest.main()
