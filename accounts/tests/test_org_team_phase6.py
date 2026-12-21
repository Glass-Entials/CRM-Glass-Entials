"""Comprehensive Phase 6 tests: Org Settings/Address, Owner Transfer, Archive Confirmation & Invitation Tracking."""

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
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccOrgWorkspace,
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


class AccountsPhase6OrgTeamTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "phase6_test.db"
        self.db_uri = f"sqlite:///{self.db_path.as_posix()}"

        setup_app = Flask("phase6_setup")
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
                db.session.add(
                    Organization(
                        id=101,
                        name="CRM Parent Co",
                        slug="crm-parent-co",
                        unique_code="CRM101",
                    )
                )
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
                "RATELIMIT_KEY_PREFIX": f"accounts_rl_p6_{uuid.uuid4().hex[:8]}",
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

    def _seed_user(
        self,
        *,
        email: str,
        full_name: str,
        verified: bool = True,
        is_active: bool = True,
        password: str = "StrongPass#2026!",
    ) -> int:
        with self.app.app_context():
            now = datetime.datetime.utcnow()
            u = AccUser(
                full_name=full_name,
                email=email,
                password_hash=hash_password(password),
                email_verified_at=now if verified else None,
                is_active=is_active,
                created_at=now,
                updated_at=now,
            )
            db.session.add(u)
            db.session.commit()
            return int(u.id)

    def _login(self, client, identifier: str, password: str = "StrongPass#2026!"):
        csrf = _extract_csrf(client.get("/auth/login").get_data(as_text=True))
        resp = client.post(
            "/auth/login",
            data={"csrf_token": csrf, "identifier": identifier, "password": password},
            follow_redirects=False,
        )
        self.assertEqual(resp.status_code, 302)

    def _add_active_member(self, org_id: int, user_id: int, role: AccOrgRole) -> int:
        with self.app.app_context():
            m = AccOrgMember(
                acc_organization_id=org_id,
                acc_user_id=user_id,
                role=role,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
            )
            db.session.add(m)
            db.session.commit()
            return int(m.id)

    def test_01_org_profile_address_settings_validation_and_rbac(self):
        owner_id = self._seed_user(email="p6owner@example.com", full_name="Phase6 Owner")
        admin_id = self._seed_user(email="p6admin@example.com", full_name="Phase6 Admin")
        acct_id = self._seed_user(email="p6acct@example.com", full_name="Phase6 Accountant")

        self._login(self.client, "p6owner@example.com")
        csrf_create = _extract_csrf(self.client.get("/organizations/create").get_data(as_text=True))
        resp_create = self.client.post(
            "/organizations/create",
            data={
                "csrf_token": csrf_create,
                "name": "Apex Glass Works",
                "legal_name": "Apex Glass Works Pvt Ltd",
                "gstin": "27ABCDE1234F1Z5",
                "pan": "ABCDE1234F",
                "address": "Plot 42, Industrial Estate, Andheri East, Mumbai 400093",
                "state_name": "Maharashtra",
                "state_code": "27",
                "fiscal_year_start_month": "4",
                "base_currency": "INR",
                "accounting_method": "accrual",
                "owner_mode": "self",
            },
            follow_redirects=False,
        )
        self.assertEqual(resp_create.status_code, 302)

        with self.app.app_context():
            org = AccOrganization.query.filter_by(name="Apex Glass Works").one()
            org_id = int(org.id)
            acc_code = org.acc_code
            self.assertEqual(org.address, "Plot 42, Industrial Estate, Andheri East, Mumbai 400093")

        self._add_active_member(org_id, admin_id, AccOrgRole.ADMIN)
        self._add_active_member(org_id, acct_id, AccOrgRole.ACCOUNTANT)

        # Settings UI displays CSP-compliant external script & no inline JS/handlers
        settings_html = self.client.get("/organizations/settings").get_data(as_text=True)
        self.assertIn(acc_code, settings_html)
        self.assertIn("Plot 42, Industrial Estate", settings_html)
        self.assertIn("accounts_portal.js", settings_html)
        self.assertNotIn("onclick=", settings_html.lower())
        self.assertNotIn("<script>", settings_html.lower())

        # Validation: address > 500 chars and invalid state code rejected (400)
        csrf_set = _extract_csrf(settings_html)
        bad_addr = self.client.post(
            "/organizations/settings",
            data={
                "csrf_token": csrf_set,
                "name": "Apex Glass Works",
                "address": "X" * 505,
                "fiscal_year_start_month": "4",
                "base_currency": "INR",
                "accounting_method": "accrual",
            },
        )
        self.assertEqual(bad_addr.status_code, 400)
        self.assertIn("500 characters", bad_addr.get_data(as_text=True))

        bad_state = self.client.post(
            "/organizations/settings",
            data={
                "csrf_token": csrf_set,
                "name": "Apex Glass Works",
                "state_code": "27-XX!",
                "fiscal_year_start_month": "4",
                "base_currency": "INR",
                "accounting_method": "accrual",
            },
        )
        self.assertEqual(bad_state.status_code, 400)

        # Admin can update allowed org settings (address + fiscal defaults) but does not see archive form
        c_admin = self.app.test_client()
        self._login(c_admin, "p6admin@example.com")
        admin_settings = c_admin.get("/organizations/settings")
        self.assertEqual(admin_settings.status_code, 200)
        admin_html = admin_settings.get_data(as_text=True)
        self.assertIn("restricted exclusively to an active Owner", admin_html)
        self.assertNotIn("/organizations/archive", admin_html)

        upd_resp = c_admin.post(
            "/organizations/settings",
            data={
                "csrf_token": _extract_csrf(admin_html),
                "name": "Apex Glass Works LLP",
                "legal_name": "Apex Glass Works LLP",
                "gstin": "27ABCDE1234F1Z5",
                "pan": "ABCDE1234F",
                "address": "Tower B, Lower Parel, Mumbai 400013",
                "state_name": "Maharashtra",
                "state_code": "27",
                "fiscal_year_start_month": "1",
                "base_currency": "USD",
                "accounting_method": "cash",
            },
            follow_redirects=False,
        )
        self.assertEqual(upd_resp.status_code, 302)

        with self.app.app_context():
            refreshed = db.session.get(AccOrganization, org_id)
            self.assertEqual(refreshed.name, "Apex Glass Works LLP")
            self.assertEqual(refreshed.address, "Tower B, Lower Parel, Mumbai 400013")
            self.assertEqual(refreshed.workspace.fiscal_year_start_month, 1)
            self.assertEqual(refreshed.workspace.base_currency, "USD")

        # Accountant blocked from settings (403)
        c_acct = self.app.test_client()
        self._login(c_acct, "p6acct@example.com")
        self.assertEqual(c_acct.get("/organizations/settings").status_code, 403)
        self.assertEqual(owner_id, owner_id)

    def test_02_owner_transfer_confirmation_governance_security_and_crm_linked(self):
        with self.app.app_context():
            now = datetime.datetime.utcnow()
            u_owner = AccUser(
                full_name="Original Owner",
                email="orig-owner@example.com",
                password_hash=hash_password("StrongPass#2026!"),
                email_verified_at=now,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            u_admin = AccUser(
                full_name="Ops Admin",
                email="ops-admin@example.com",
                password_hash=hash_password("StrongPass#2026!"),
                email_verified_at=now,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            u_acct = AccUser(
                full_name="CA Incoming",
                email="ca-incoming@example.com",
                password_hash=hash_password("StrongPass#2026!"),
                email_verified_at=now,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            u_susp = AccUser(
                full_name="Suspended Staff",
                email="susp-staff@example.com",
                password_hash=hash_password("StrongPass#2026!"),
                email_verified_at=now,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            u_outsider = AccUser(
                full_name="Foreign Owner",
                email="foreign@example.com",
                password_hash=hash_password("StrongPass#2026!"),
                email_verified_at=now,
                is_active=True,
                created_at=now,
                updated_at=now,
            )
            db.session.add_all([u_owner, u_admin, u_acct, u_susp, u_outsider])
            db.session.flush()

            org = AccOrganization(
                crm_organization_id=101,
                name="Linked Fin Co",
                slug="linked-fin-co",
                acc_code="ACC-LNK101",
                origin=AccOrganizationOrigin.CRM_LINKED,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=u_owner.id,
            )
            other_org = AccOrganization(
                name="Other Tenant",
                slug="other-tenant",
                acc_code="ACC-OTH999",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=u_outsider.id,
            )
            db.session.add_all([org, other_org])
            db.session.flush()
            db.session.add_all(
                [
                    AccOrgWorkspace(acc_organization_id=org.id),
                    AccOrgWorkspace(acc_organization_id=other_org.id),
                ]
            )

            m_owner = AccOrgMember(
                acc_organization_id=org.id,
                acc_user_id=u_owner.id,
                role=AccOrgRole.OWNER,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
            )
            m_admin = AccOrgMember(
                acc_organization_id=org.id,
                acc_user_id=u_admin.id,
                role=AccOrgRole.ADMIN,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
            )
            m_acct = AccOrgMember(
                acc_organization_id=org.id,
                acc_user_id=u_acct.id,
                role=AccOrgRole.ACCOUNTANT,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
            )
            m_susp = AccOrgMember(
                acc_organization_id=org.id,
                acc_user_id=u_susp.id,
                role=AccOrgRole.VIEWER,
                status=AccMemberStatus.SUSPENDED,
                active_slot_sentinel=1,
            )
            m_foreign = AccOrgMember(
                acc_organization_id=other_org.id,
                acc_user_id=u_outsider.id,
                role=AccOrgRole.OWNER,
                status=AccMemberStatus.ACTIVE,
                active_slot_sentinel=1,
            )
            db.session.add_all([m_owner, m_admin, m_acct, m_susp, m_foreign])
            db.session.commit()
            ids = {
                "org": org.id,
                "owner_m": m_owner.id,
                "admin_m": m_admin.id,
                "acct_m": m_acct.id,
                "susp_m": m_susp.id,
                "foreign_m": m_foreign.id,
            }

        # Admin blocked (403) from transferring ownership even with valid confirmation code
        c_admin = self.app.test_client()
        self._login(c_admin, "ops-admin@example.com")
        admin_csrf = _extract_csrf(c_admin.get("/organizations/settings").get_data(as_text=True))
        admin_try = c_admin.post(
            "/organizations/transfer-ownership",
            data={
                "csrf_token": admin_csrf,
                "target_member_id": str(ids["admin_m"]),
                "keep_actor_as": "admin",
                "confirm_code": "ACC-LNK101",
                "confirm_ack": "1",
            },
        )
        self.assertEqual(admin_try.status_code, 403)

        # Owner checks invalid targets and missing explicit confirmations
        c_owner = self.app.test_client()
        self._login(c_owner, "orig-owner@example.com")
        settings_html = c_owner.get("/organizations/settings").get_data(as_text=True)
        self.assertIn("CRM Parent Co", settings_html)  # Read-only CRM org link display
        owner_csrf = _extract_csrf(settings_html)

        # Wrong confirmation code / unchecked box -> 400
        self.assertEqual(
            c_owner.post(
                "/organizations/transfer-ownership",
                data={
                    "csrf_token": owner_csrf,
                    "target_member_id": str(ids["acct_m"]),
                    "keep_actor_as": "admin",
                    "confirm_code": "WRONG",
                    "confirm_ack": "1",
                },
            ).status_code,
            400,
        )
        self.assertEqual(
            c_owner.post(
                "/organizations/transfer-ownership",
                data={
                    "csrf_token": owner_csrf,
                    "target_member_id": str(ids["acct_m"]),
                    "keep_actor_as": "admin",
                    "confirm_code": "ACC-LNK101",
                },
            ).status_code,
            400,
        )
        # Self transfer -> 400
        self.assertEqual(
            c_owner.post(
                "/organizations/transfer-ownership",
                data={
                    "csrf_token": owner_csrf,
                    "target_member_id": str(ids["owner_m"]),
                    "confirm_code": "ACC-LNK101",
                    "confirm_ack": "1",
                },
            ).status_code,
            400,
        )
        # Suspended target -> 409
        self.assertEqual(
            c_owner.post(
                "/organizations/transfer-ownership",
                data={
                    "csrf_token": owner_csrf,
                    "target_member_id": str(ids["susp_m"]),
                    "confirm_code": "ACC-LNK101",
                    "confirm_ack": "1",
                },
            ).status_code,
            409,
        )
        # Cross-tenant target IDOR -> 404
        self.assertEqual(
            c_owner.post(
                "/organizations/transfer-ownership",
                data={
                    "csrf_token": owner_csrf,
                    "target_member_id": str(ids["foreign_m"]),
                    "confirm_code": "ACC-LNK101",
                    "confirm_ack": "1",
                },
            ).status_code,
            404,
        )

        # Valid ownership transfer to Accountant (previous Owner steps down to Admin)
        self.sent_emails.clear()
        ok_resp = c_owner.post(
            "/organizations/transfer-ownership",
            data={
                "csrf_token": owner_csrf,
                "target_member_id": str(ids["acct_m"]),
                "keep_actor_as": "admin",
                "confirm_code": "acc-lnk101",
                "confirm_ack": "1",
            },
            follow_redirects=False,
        )
        self.assertEqual(ok_resp.status_code, 302)

        with self.app.app_context():
            m_prev = db.session.get(AccOrgMember, ids["owner_m"])
            m_new = db.session.get(AccOrgMember, ids["acct_m"])
            self.assertEqual(m_prev.role, AccOrgRole.ADMIN)
            self.assertEqual(m_new.role, AccOrgRole.OWNER)
            self.assertEqual(db.session.get(Organization, 101).name, "CRM Parent Co")
            audit_evt = AccAuditLog.query.filter_by(
                acc_organization_id=ids["org"], event_type="org.owner_transferred"
            ).one()
            self.assertEqual(audit_evt.meta_json["actor_new_role"], "admin")
            self.assertEqual(audit_evt.meta_json["to_member_id"], ids["acct_m"])

        self.assertEqual(len(self.sent_emails), 2)

        # Previous Owner (now Admin) CANNOT transfer ownership again or archive
        next_csrf = _extract_csrf(c_owner.get("/organizations/settings").get_data(as_text=True))
        self.assertEqual(
            c_owner.post(
                "/organizations/transfer-ownership",
                data={
                    "csrf_token": next_csrf,
                    "target_member_id": str(ids["admin_m"]),
                    "confirm_code": "ACC-LNK101",
                    "confirm_ack": "1",
                },
            ).status_code,
            403,
        )

        # New Owner CAN co-transfer or transfer back cleanly
        c_new_owner = self.app.test_client()
        self._login(c_new_owner, "ca-incoming@example.com")
        co_csrf = _extract_csrf(c_new_owner.get("/organizations/settings").get_data(as_text=True))
        co_resp = c_new_owner.post(
            "/organizations/transfer-ownership",
            data={
                "csrf_token": co_csrf,
                "target_member_id": str(ids["admin_m"]),
                "keep_actor_as": "owner",
                "confirm_code": "ACC-LNK101",
                "confirm_ack": "1",
            },
            follow_redirects=False,
        )
        self.assertEqual(co_resp.status_code, 302)
        with self.app.app_context():
            self.assertEqual(db.session.get(AccOrgMember, ids["acct_m"]).role, AccOrgRole.OWNER)
            self.assertEqual(db.session.get(AccOrgMember, ids["admin_m"]).role, AccOrgRole.OWNER)

    def test_03_archive_explicit_confirmation_and_full_invitation_lifecycle_ui(self):
        self._seed_user(email="arch-owner@example.com", full_name="Archive Owner")
        self._seed_user(email="arch-admin@example.com", full_name="Archive Admin")
        self._seed_user(email="joiner@example.com", full_name="Joiner Member")

        self._login(self.client, "arch-owner@example.com")
        c_csrf = _extract_csrf(self.client.get("/organizations/create").get_data(as_text=True))
        self.client.post(
            "/organizations/create",
            data={
                "csrf_token": c_csrf,
                "name": "Lifecycle Studios",
                "address": "Suite 10, Bengaluru 560001",
                "owner_mode": "self",
            },
            follow_redirects=False,
        )
        with self.app.app_context():
            org = AccOrganization.query.filter_by(name="Lifecycle Studios").one()
            org_id = int(org.id)
            acc_code = org.acc_code
            admin_u = AccUser.query.filter_by(email="arch-admin@example.com").one()
        self._add_active_member(org_id, admin_u.id, AccOrgRole.ADMIN)

        # Invite 1: accepted invite
        t_csrf = _extract_csrf(self.client.get("/memberships/").get_data(as_text=True))
        self.client.post(
            "/memberships/invite",
            data={"csrf_token": t_csrf, "email": "joiner@example.com", "role": "accountant"},
        )
        tok_join = _extract_invite_token(self.sent_emails[-1]["text_body"])
        c_joiner = self.app.test_client()
        self._login(c_joiner, "joiner@example.com")
        j_csrf = _extract_csrf(c_joiner.get(f"/invitations/{tok_join}").get_data(as_text=True))
        c_joiner.post(f"/invitations/{tok_join}", data={"csrf_token": j_csrf})

        # Invite 2: revoked invite
        self.client.post(
            "/memberships/invite",
            data={"csrf_token": t_csrf, "email": "revoked-user@example.com", "role": "viewer"},
        )
        with self.app.app_context():
            rev_inv = AccInvitation.query.filter_by(
                acc_organization_id=org_id, email="revoked-user@example.com"
            ).one()
            rev_id = int(rev_inv.id)
        self.assertEqual(
            self.client.post(
                f"/memberships/invitations/{rev_id}/revoke",
                data={"csrf_token": t_csrf},
                follow_redirects=False,
            ).status_code,
            302,
        )

        # Invite 3: still pending when archiving
        self.client.post(
            "/memberships/invite",
            data={"csrf_token": t_csrf, "email": "still-pending@example.com", "role": "viewer"},
        )

        # Invite 4: expired invite row
        with self.app.app_context():
            now = datetime.datetime.utcnow()
            db.session.add(
                AccInvitation(
                    acc_organization_id=org_id,
                    email="expired-user@example.com",
                    role=AccOrgRole.VIEWER,
                    invitation_purpose=AccInvitationPurpose.MEMBER_JOIN,
                    token_hash=hash_invitation_token("expired-raw-token-phase6"),
                    pending_slot_sentinel=1,
                    expires_at=now - datetime.timedelta(hours=2),
                    created_at=now - datetime.timedelta(days=4),
                )
            )
            db.session.commit()

        # Verify Team UI displays Pending, Accepted, Expired, and Revoked invitation sections + confirm hooks
        team_html = self.client.get("/memberships/").get_data(as_text=True)
        self.assertIn("Pending Invitations", team_html)
        self.assertIn("Accepted Invitations", team_html)
        self.assertIn("Expired Invitations", team_html)
        self.assertIn("Revoked Invitations", team_html)
        self.assertIn("joiner@example.com", team_html)
        self.assertIn("revoked-user@example.com", team_html)
        self.assertIn("still-pending@example.com", team_html)
        self.assertIn("expired-user@example.com", team_html)
        self.assertIn("data-confirm-message=", team_html)

        # Admin blocked (403) from archive endpoint
        c_admin = self.app.test_client()
        self._login(c_admin, "arch-admin@example.com")
        a_csrf = _extract_csrf(c_admin.get("/organizations/settings").get_data(as_text=True))
        self.assertEqual(
            c_admin.post(
                "/organizations/archive",
                data={"csrf_token": a_csrf, "confirm_code": acc_code, "confirm_ack": "1"},
            ).status_code,
            403,
        )

        # Owner archival without confirmation or wrong code fails (400) and preserves ACTIVE state
        s_csrf = _extract_csrf(self.client.get("/organizations/settings").get_data(as_text=True))
        self.assertEqual(
            self.client.post("/organizations/archive", data={"csrf_token": s_csrf}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post(
                "/organizations/archive",
                data={"csrf_token": s_csrf, "confirm_code": "BADCODE", "confirm_ack": "1"},
            ).status_code,
            400,
        )
        with self.app.app_context():
            self.assertEqual(db.session.get(AccOrganization, org_id).status, AccOrganizationStatus.ACTIVE)

        # Valid confirmation archives org, revokes open pending invites, clears session, logs audit
        arch_resp = self.client.post(
            "/organizations/archive",
            data={"csrf_token": s_csrf, "confirm_code": acc_code, "confirm_ack": "1"},
            follow_redirects=False,
        )
        self.assertEqual(arch_resp.status_code, 302)
        with self.app.app_context():
            arch_org = db.session.get(AccOrganization, org_id)
            self.assertEqual(arch_org.status, AccOrganizationStatus.ARCHIVED)
            self.assertIsNotNone(arch_org.archived_at)
            pending_open = AccInvitation.query.filter_by(
                acc_organization_id=org_id, email="still-pending@example.com"
            ).one()
            self.assertIsNotNone(pending_open.revoked_at)
            self.assertIsNone(pending_open.pending_slot_sentinel)
            accepted_keep = AccInvitation.query.filter_by(
                acc_organization_id=org_id, email="joiner@example.com"
            ).one()
            self.assertIsNotNone(accepted_keep.accepted_at)
            self.assertEqual(
                AccAuditLog.query.filter_by(acc_organization_id=org_id, event_type="org.archived").count(),
                1,
            )

        # Archived workspace routes deny access fail-closed
        self.assertNotEqual(self.client.get("/dashboard", follow_redirects=False).status_code, 200)

    def test_04_owner_role_change_bypass_blocked_and_ui_excludes_owner(self):
        self._seed_user(email="rguard-owner1@example.com", full_name="Owner One")
        co_owner_uid = self._seed_user(email="rguard-owner2@example.com", full_name="Owner Two")
        admin_uid = self._seed_user(email="rguard-admin@example.com", full_name="Admin Staff")
        acct_uid = self._seed_user(email="rguard-acct@example.com", full_name="Accountant Staff")

        self._login(self.client, "rguard-owner1@example.com")
        c_csrf = _extract_csrf(self.client.get("/organizations/create").get_data(as_text=True))
        self.client.post(
            "/organizations/create",
            data={"csrf_token": c_csrf, "name": "Role Guard Co", "owner_mode": "self"},
            follow_redirects=False,
        )
        with self.app.app_context():
            org = AccOrganization.query.filter_by(name="Role Guard Co").one()
            org_id = int(org.id)
            acc_code = org.acc_code
            owner1_mid = AccOrgMember.query.filter_by(
                acc_organization_id=org_id, role=AccOrgRole.OWNER
            ).one().id

        co_owner_mid = self._add_active_member(org_id, co_owner_uid, AccOrgRole.OWNER)
        admin_mid = self._add_active_member(org_id, admin_uid, AccOrgRole.ADMIN)
        acct_mid = self._add_active_member(org_id, acct_uid, AccOrgRole.ACCOUNTANT)

        # Ordinary Update Role dropdown options must NOT include 'owner'
        team_html = self.client.get("/memberships/").get_data(as_text=True)
        update_selects = re.findall(
            r'<select class="ws-select-compact" name="role"[^>]*>(.*?)</select>',
            team_html,
            flags=re.DOTALL,
        )
        self.assertGreaterEqual(len(update_selects), 2)
        for select_body in update_selects:
            self.assertNotIn('value="owner"', select_body)
        self.assertIn("Use Transfer Ownership", team_html)

        t_csrf = _extract_csrf(team_html)

        # Direct promotion to Owner via ordinary change_member_role route is blocked (403) even for active Owner
        prom_resp = self.client.post(
            f"/memberships/{acct_mid}/role",
            data={"csrf_token": t_csrf, "role": "owner"},
            follow_redirects=False,
        )
        self.assertEqual(prom_resp.status_code, 403)

        # Direct demotion of existing co-Owner via ordinary change_member_role route is blocked (403)
        demote_resp = self.client.post(
            f"/memberships/{co_owner_mid}/role",
            data={"csrf_token": t_csrf, "role": "admin"},
            follow_redirects=False,
        )
        self.assertEqual(demote_resp.status_code, 403)

        # Admin also blocked (403) from demoting/modifying an Owner
        c_admin = self.app.test_client()
        self._login(c_admin, "rguard-admin@example.com")
        adm_csrf = _extract_csrf(c_admin.get("/memberships/").get_data(as_text=True))
        self.assertEqual(
            c_admin.post(
                f"/memberships/{owner1_mid}/role",
                data={"csrf_token": adm_csrf, "role": "viewer"},
                follow_redirects=False,
            ).status_code,
            403,
        )

        with self.app.app_context():
            self.assertEqual(db.session.get(AccOrgMember, acct_mid).role, AccOrgRole.ACCOUNTANT)
            self.assertEqual(db.session.get(AccOrgMember, co_owner_mid).role, AccOrgRole.OWNER)
            self.assertEqual(db.session.get(AccOrgMember, owner1_mid).role, AccOrgRole.OWNER)
            self.assertEqual(
                AccOrgMember.query.filter_by(
                    acc_organization_id=org_id, role=AccOrgRole.OWNER, status=AccMemberStatus.ACTIVE
                ).count(),
                2,
            )

        # Ordinary non-owner change (Accountant -> Admin) continues working normally
        self.assertEqual(
            self.client.post(
                f"/memberships/{acct_mid}/role",
                data={"csrf_token": t_csrf, "role": "admin"},
                follow_redirects=False,
            ).status_code,
            302,
        )

        # Dedicated transfer_ownership() workflow succeeds cleanly
        s_csrf = _extract_csrf(self.client.get("/organizations/settings").get_data(as_text=True))
        tr_resp = self.client.post(
            "/organizations/transfer-ownership",
            data={
                "csrf_token": s_csrf,
                "target_member_id": str(admin_mid),
                "keep_actor_as": "admin",
                "confirm_code": acc_code,
                "confirm_ack": "1",
            },
            follow_redirects=False,
        )
        self.assertEqual(tr_resp.status_code, 302)
        with self.app.app_context():
            self.assertEqual(db.session.get(AccOrgMember, admin_mid).role, AccOrgRole.OWNER)
            self.assertEqual(db.session.get(AccOrgMember, owner1_mid).role, AccOrgRole.ADMIN)
            self.assertEqual(
                AccOrgMember.query.filter_by(
                    acc_organization_id=org_id, role=AccOrgRole.OWNER, status=AccMemberStatus.ACTIVE
                ).count(),
                2,
            )

    def test_05_transfer_ownership_succeeds_when_email_delivery_fails_or_raises(self):
        from accounts.memberships.services import transfer_ownership

        self._seed_user(email="emailfail-owner@example.com", full_name="Primary Owner")
        target_uid = self._seed_user(email="emailfail-target@example.com", full_name="Target Admin")

        self._login(self.client, "emailfail-owner@example.com")
        c_csrf = _extract_csrf(self.client.get("/organizations/create").get_data(as_text=True))
        self.client.post(
            "/organizations/create",
            data={"csrf_token": c_csrf, "name": "Mail Resilience Co", "owner_mode": "self"},
            follow_redirects=False,
        )
        with self.app.app_context():
            org = AccOrganization.query.filter_by(name="Mail Resilience Co").one()
            org_id = int(org.id)
            acc_code = org.acc_code
            owner_mid = AccOrgMember.query.filter_by(
                acc_organization_id=org_id, role=AccOrgRole.OWNER
            ).one().id

        target_mid = self._add_active_member(org_id, target_uid, AccOrgRole.ADMIN)

        # Case A: Custom mail transport returns False over HTTP route
        self.app.extensions["acc_mail_sender"] = lambda **_kw: False
        s_csrf = _extract_csrf(self.client.get("/organizations/settings").get_data(as_text=True))
        with self.assertLogs("accounts.memberships.services", level="WARNING") as logs:
            resp = self.client.post(
                "/organizations/transfer-ownership",
                data={
                    "csrf_token": s_csrf,
                    "target_member_id": str(target_mid),
                    "keep_actor_as": "admin",
                    "confirm_code": acc_code,
                    "confirm_ack": "1",
                },
                follow_redirects=True,
            )
        self.assertEqual(resp.status_code, 200)
        body_text = resp.get_data(as_text=True)
        self.assertIn("Ownership transferred to Target Admin", body_text)
        self.assertIn("Notification email delivery failed", body_text)
        self.assertTrue(any("Post-commit notification delivery failed" in m for m in logs.output))

        with self.app.app_context():
            self.assertEqual(db.session.get(AccOrgMember, target_mid).role, AccOrgRole.OWNER)
            self.assertEqual(db.session.get(AccOrgMember, owner_mid).role, AccOrgRole.ADMIN)
            self.assertEqual(
                AccAuditLog.query.filter_by(
                    acc_organization_id=org_id, event_type="org.owner_transferred"
                ).count(),
                1,
            )

        # Case B: Mail transport raises inside send_accounts_email; committed transfer succeeds cleanly
        def _exploding_sender(**_kw):
            raise RuntimeError("SMTP socket dropped unexpectedly")

        self.app.extensions["acc_mail_sender"] = _exploding_sender
        with self.app.app_context():
            org_row = db.session.get(AccOrganization, org_id)
            new_owner_mem = db.session.get(AccOrgMember, target_mid)
            with self.assertLogs("accounts.memberships.services", level="WARNING") as logs2:
                res = transfer_ownership(
                    org=org_row,
                    actor_member=new_owner_mem,
                    target_member_id=owner_mid,
                    confirm_code=acc_code,
                    confirm_ack=True,
                    keep_actor_as="admin",
                )
            self.assertTrue(res.ok)
            self.assertEqual(res.status_code, 200)
            self.assertFalse(res.delivery_succeeded)
            self.assertIn("Notification email delivery failed", res.message)
            self.assertEqual(db.session.get(AccOrgMember, owner_mid).role, AccOrgRole.OWNER)
            self.assertEqual(db.session.get(AccOrgMember, target_mid).role, AccOrgRole.ADMIN)
            self.assertTrue(
                any("Post-commit notification delivery failed" in m for m in logs2.output)
            )

        # Case C: Direct exception raised out of send_security_notice_email is caught cleanly
        from unittest.mock import patch

        with self.app.app_context():
            org_row = db.session.get(AccOrganization, org_id)
            restored_owner_mem = db.session.get(AccOrgMember, owner_mid)
            with patch(
                "accounts.memberships.services.send_security_notice_email",
                side_effect=RuntimeError("Template render failure"),
            ):
                with self.assertLogs("accounts.memberships.services", level="WARNING") as logs3:
                    res2 = transfer_ownership(
                        org=org_row,
                        actor_member=restored_owner_mem,
                        target_member_id=target_mid,
                        confirm_code=acc_code,
                        confirm_ack=True,
                        keep_actor_as="admin",
                    )
            self.assertTrue(res2.ok)
            self.assertEqual(res2.status_code, 200)
            self.assertFalse(res2.delivery_succeeded)
            self.assertEqual(db.session.get(AccOrgMember, target_mid).role, AccOrgRole.OWNER)
            self.assertEqual(db.session.get(AccOrgMember, owner_mid).role, AccOrgRole.ADMIN)
            self.assertTrue(any("RuntimeError" in m for m in logs3.output))

    def test_06_refrens_concept_dashboard_in_lead_theme_renders_real_crm_and_accounts_data(self):
        self._seed_user(email="dash-owner@example.com", full_name="Dash Owner")
        self._login(self.client, "dash-owner@example.com")
        c_csrf = _extract_csrf(self.client.get("/organizations/create").get_data(as_text=True))
        self.client.post(
            "/organizations/create",
            data={"csrf_token": c_csrf, "name": "GlassEntials Studio", "owner_mode": "self"},
            follow_redirects=False,
        )
        dash_resp = self.client.get("/dashboard")
        self.assertEqual(dash_resp.status_code, 200)
        dash_html = dash_resp.get_data(as_text=True)
        self.assertIn("Your Business Health", dash_html)
        self.assertIn("Getting Started", dash_html)
        self.assertIn("Welcome to GlassEntials Studio!", dash_html)
        self.assertIn("ws-sidebar", dash_html)
        self.assertIn("ws-health-grid", dash_html)
        self.assertIn("data-privacy-toggle", dash_html)
        self.assertNotIn("<script>", dash_html.lower())
        self.assertNotIn("style=", dash_html.lower())

        css_resp = self.client.get("/static/css/accounts_portal.css")
        self.assertEqual(css_resp.status_code, 200)
        css_text = css_resp.get_data(as_text=True)
        self.assertIn("#1d4ed8", css_text)
        self.assertIn("#f8fafc", css_text)
        self.assertIn("#0f172a", css_text)


if __name__ == "__main__":
    unittest.main()
