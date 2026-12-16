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

        # Promote Admin4 to Owner -> now Owner4 CAN leave cleanly!
        with self.app.app_context():
            admin_mem = AccOrgMember.query.filter_by(acc_organization_id=org_a.id, role=AccOrgRole.ADMIN).one()
            admin_mem_id = admin_mem.id
        self.client.post(
            f"/memberships/{admin_mem_id}/role",
            data={"csrf_token": self._csrf(self.client, "/memberships/"), "role": "owner"},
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


if __name__ == "__main__":
    unittest.main()
