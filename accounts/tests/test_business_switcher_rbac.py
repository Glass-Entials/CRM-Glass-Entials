"""Comprehensive Phase 2 tests: 25-permission RBAC, decorators, tokens, rate limits, & audit."""

from __future__ import annotations

import datetime
import tempfile
import unittest
from pathlib import Path

from flask import Flask, g, jsonify
from flask_login import login_user
from sqlalchemy import DDL, create_engine, delete as sa_delete, text, update as sa_update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import DropIndex, DropTable

from accounts.security.db_guard import (
    CRMWriteForbiddenError,
    accounts_migration_ddl_context,
)

from accounts.security import (
    ALL_PERMISSIONS,
    ALL_ROLES,
    PROVISIONAL_PO_DEFAULTS,
    ROLE_PERMISSIONS,
    SESSION_ACTIVE_ORG_ID_KEY,
    SESSION_TOKEN_VERSION_KEY,
    AuditLogImmutableError,
    acc_login_required,
    acc_rate_limit,
    account_rate_limit_key,
    bind_session_token_version,
    can_edit_draft_voucher,
    can_manage_member_target,
    get_role_permissions,
    has_all_permissions,
    has_permission,
    increment_user_token_version,
    ip_rate_limit_key,
    limit_by_user,
    normalize_role,
    parse_token_version,
    record_audit_event,
    require_acc_permissions,
    require_active_org,
    revoke_all_user_sessions,
    user_rate_limit_key,
    validate_rate_limit_config,
    validate_session_token_version,
)
from accounts.tests.conftest import make_test_accounts_app
from model import (
    AccAuditLog,
    AccMemberStatus,
    AccOrgMember,
    AccOrgRole,
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccUser,
    Organization,
    User,
    db,
)

# Exact ground-truth expected 25x5 permission matrix from `docs/accounts/RBAC_MATRIX.md`
# (applying documented Recommended Safe Engineering Defaults for the 9 `[PO]` cells).
EXPECTED_MATRIX: dict[str, dict[str, bool]] = {
    "dashboard.view": {"owner": True, "admin": True, "accountant": True, "finance_executive": True, "viewer": True},
    "records.view": {"owner": True, "admin": True, "accountant": True, "finance_executive": True, "viewer": True},
    "vouchers.create": {"owner": True, "admin": True, "accountant": True, "finance_executive": True, "viewer": False},
    "vouchers.edit_draft": {"owner": True, "admin": True, "accountant": True, "finance_executive": True, "viewer": False},
    "vouchers.post": {"owner": True, "admin": True, "accountant": True, "finance_executive": False, "viewer": False},
    "vouchers.reverse": {"owner": True, "admin": True, "accountant": True, "finance_executive": False, "viewer": False},
    "coa.manage": {"owner": True, "admin": True, "accountant": True, "finance_executive": False, "viewer": False},
    "fiscal_year.manage": {"owner": True, "admin": False, "accountant": False, "finance_executive": False, "viewer": False},
    "period.view": {"owner": True, "admin": True, "accountant": True, "finance_executive": True, "viewer": True},
    "period.close": {"owner": True, "admin": True, "accountant": True, "finance_executive": False, "viewer": False},
    "period.lock": {"owner": True, "admin": True, "accountant": False, "finance_executive": False, "viewer": False},
    "period.unlock": {"owner": True, "admin": True, "accountant": False, "finance_executive": False, "viewer": False},
    "period.reopen": {"owner": True, "admin": False, "accountant": False, "finance_executive": False, "viewer": False},
    "crm_sync.view": {"owner": True, "admin": True, "accountant": True, "finance_executive": True, "viewer": True},
    "crm_sync.import": {"owner": True, "admin": True, "accountant": True, "finance_executive": False, "viewer": False},
    "members.view": {"owner": True, "admin": True, "accountant": False, "finance_executive": False, "viewer": False},
    "members.invite": {"owner": True, "admin": True, "accountant": False, "finance_executive": False, "viewer": False},
    "members.remove": {"owner": True, "admin": True, "accountant": False, "finance_executive": False, "viewer": False},
    "members.change_role": {"owner": True, "admin": True, "accountant": False, "finance_executive": False, "viewer": False},
    "org.settings.manage": {"owner": True, "admin": True, "accountant": False, "finance_executive": False, "viewer": False},
    "org.archive": {"owner": True, "admin": False, "accountant": False, "finance_executive": False, "viewer": False},
    "subscription.view": {"owner": True, "admin": True, "accountant": False, "finance_executive": False, "viewer": False},
    "subscription.manage": {"owner": True, "admin": False, "accountant": False, "finance_executive": False, "viewer": False},
    "audit_log.view": {"owner": True, "admin": True, "accountant": False, "finance_executive": False, "viewer": False},
    "org.switch": {"owner": True, "admin": True, "accountant": True, "finance_executive": True, "viewer": True},
}


class AccountsPhase2SecurityRBACTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "phase2_security_test.db"
        self.db_uri = f"sqlite:///{self.db_path.as_posix()}"

        setup_app = Flask("phase2_setup_peer")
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
                        name="Linked CRM Business",
                        slug="linked-crm-business",
                        unique_code="CRM101",
                    )
                )
                db.session.add(
                    User(
                        id=501,
                        username="crm_admin",
                        email="crm-admin@example.com",
                        password="crm-password-hash",
                        role="admin",
                        organization_id=101,
                    )
                )
                db.session.commit()
            finally:
                db.session.remove()
                db.engine.dispose()
        self.setup_app = setup_app

        self.app = make_test_accounts_app(
            self.db_uri,
            extra_config={
                "ACCOUNTS_RL_LOGIN": "2 per minute",
            },
        )
        self._register_test_endpoints(self.app)
        self.client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        with self.setup_app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmpdir.cleanup()

    def _register_test_endpoints(self, app: Flask) -> None:
        @app.route("/_test/login/<int:user_id>", methods=["POST"])
        def _test_login(user_id):
            u = db.session.get(AccUser, user_id)
            login_user(u)
            bind_session_token_version(u)
            return jsonify({"logged_in": u.id}), 200

        @app.route("/_test/set-session", methods=["POST"])
        def _test_set_session():
            from flask import request as req, session as sess

            body = req.get_json() or {}
            if SESSION_ACTIVE_ORG_ID_KEY in body:
                sess[SESSION_ACTIVE_ORG_ID_KEY] = body[SESSION_ACTIVE_ORG_ID_KEY]
            if SESSION_TOKEN_VERSION_KEY in body:
                sess[SESSION_TOKEN_VERSION_KEY] = body[SESSION_TOKEN_VERSION_KEY]
            return jsonify({"ok": True}), 200

        @app.route("/_test/protected-auth")
        @acc_login_required
        def _test_protected_auth():
            """Endpoint auth metadata."""
            return jsonify({"user_id": g.current_acc_user.id}), 200

        @app.route("/_test/org-only")
        @acc_login_required
        @require_active_org
        def _test_org_only():
            return (
                jsonify(
                    {
                        "acc_org_id": g.active_acc_org.id,
                        "member_id": g.active_acc_member.id,
                        "role": normalize_role(g.active_acc_member.role),
                        "crm_org_id": g.active_crm_org_id,
                    }
                ),
                200,
            )

        @app.route("/_test/perm/<perm_key>")
        @acc_login_required
        @require_active_org
        def _test_single_perm(perm_key):
            # Build dynamic permission check via decorator at runtime
            @require_acc_permissions(perm_key)
            def _inner():
                return jsonify({"allowed": True, "perm": perm_key}), 200

            return _inner()

        @app.route("/_test/perm-multi")
        @acc_login_required
        @require_active_org
        @require_acc_permissions("vouchers.create", "vouchers.post")
        def _test_multi_perm():
            """Multi-permission endpoint."""
            return jsonify({"allowed": True}), 200

        @app.route("/_test/perm-unknown")
        @acc_login_required
        @require_active_org
        @require_acc_permissions("unknown.fabricated.perm")
        def _test_unknown_perm():
            return jsonify({"allowed": True}), 200

        app.config["WTF_CSRF_ENABLED"] = False

    def _seed_user(
        self,
        *,
        email: str,
        verified: bool = True,
        active: bool = True,
        token_version: int = 1,
    ) -> int:
        with self.app.app_context():
            u = AccUser(
                full_name=email.split("@")[0],
                email=email,
                is_active=active,
                email_verified_at=datetime.datetime.utcnow() if verified else None,
                token_version=token_version,
            )
            db.session.add(u)
            db.session.commit()
            return u.id

    def _seed_org(
        self,
        *,
        owner_user_id: int,
        name: str,
        slug: str,
        acc_code: str,
        origin: AccOrganizationOrigin = AccOrganizationOrigin.ACCOUNTS_ONLY,
        status: AccOrganizationStatus = AccOrganizationStatus.ACTIVE,
        crm_organization_id: int | None = None,
    ) -> int:
        with self.app.app_context():
            org = AccOrganization(
                name=name,
                slug=slug,
                acc_code=acc_code,
                origin=origin,
                status=status,
                crm_organization_id=crm_organization_id,
                created_by_acc_user_id=owner_user_id,
            )
            db.session.add(org)
            db.session.commit()
            return org.id

    def _seed_member(
        self,
        *,
        org_id: int,
        user_id: int,
        role: AccOrgRole,
        status: AccMemberStatus = AccMemberStatus.ACTIVE,
    ) -> int:
        with self.app.app_context():
            m = AccOrgMember(
                acc_organization_id=org_id,
                acc_user_id=user_id,
                role=role,
                status=status,
            )
            db.session.add(m)
            db.session.commit()
            return m.id

    # ------------------------------------------------------------------
    # 1–4. Full 25-Permission x 5-Role Matrix + Safe Defaults + Denials
    # ------------------------------------------------------------------
    def test_01_complete_25_permission_5_role_matrix_and_po_defaults(self):
        self.assertEqual(len(ALL_PERMISSIONS), 25)
        self.assertEqual(set(ALL_PERMISSIONS), set(EXPECTED_MATRIX.keys()))
        self.assertEqual(ALL_ROLES, {"owner", "admin", "accountant", "finance_executive", "viewer"})
        self.assertEqual(len(PROVISIONAL_PO_DEFAULTS), 9)

        # Verify every single one of the 125 role-permission cells programmatically
        for perm_key, role_map in EXPECTED_MATRIX.items():
            for role_name, expected in role_map.items():
                with self.subTest(perm=perm_key, role=role_name):
                    self.assertEqual(has_permission(role_name, perm_key), expected)
                    enum_role = AccOrgRole(role_name)
                    self.assertEqual(has_permission(enum_role, perm_key), expected)

        # Verify exact `[PO]` Safe Engineering Defaults
        self.assertTrue(can_edit_draft_voucher("finance_executive", actor_acc_user_id=10, draft_created_by_acc_user_id=10))
        self.assertFalse(can_edit_draft_voucher("finance_executive", actor_acc_user_id=10, draft_created_by_acc_user_id=20))
        self.assertTrue(can_edit_draft_voucher("accountant", actor_acc_user_id=10, draft_created_by_acc_user_id=20))
        self.assertFalse(has_permission("admin", "fiscal_year.manage"))
        self.assertTrue(has_permission("accountant", "period.close"))
        self.assertTrue(has_permission("admin", "period.lock"))
        self.assertTrue(has_permission("admin", "period.unlock"))
        self.assertFalse(has_permission("accountant", "members.view"))
        self.assertFalse(has_permission("accountant", "subscription.view"))
        self.assertFalse(has_permission("admin", "subscription.manage"))
        self.assertFalse(has_permission("accountant", "audit_log.view"))

        # Verify non-owner/self member escalation guards
        self.assertFalse(can_manage_member_target("admin", target_current_role="owner"))
        self.assertFalse(can_manage_member_target("admin", target_new_role="owner"))
        self.assertTrue(can_manage_member_target("admin", target_current_role="viewer", target_new_role="accountant"))
        self.assertFalse(can_manage_member_target("owner", is_self=True))

        # Unknown permission / role fail closed
        self.assertEqual(get_role_permissions("superadmin"), frozenset())
        self.assertIsNone(normalize_role("crm_admin"))
        self.assertFalse(has_all_permissions("owner"))
        self.assertFalse(has_permission("owner", "nonexistent.perm"))
        self.assertFalse(has_permission("unknown_role", "dashboard.view"))
        self.assertEqual(isinstance(ROLE_PERMISSIONS["owner"], frozenset), True)

    def test_02_decorator_http_enforcement_across_all_25_permissions_and_5_roles(self):
        creator_id = self._seed_user(email="matrix-creator@example.com")
        org_id = self._seed_org(owner_user_id=creator_id, name="Matrix Org", slug="matrix-org", acc_code="ACC-M001")

        # Decorator preserves wrapped endpoint metadata
        self.assertEqual(
            self.app.view_functions["_test_multi_perm"].__doc__,
            "Multi-permission endpoint.",
        )

        for role_enum in AccOrgRole:
            uid = creator_id if role_enum == AccOrgRole.OWNER else self._seed_user(email=f"u-{role_enum.value}@example.com")
            self._seed_member(org_id=org_id, user_id=uid, role=role_enum)
            c = self.app.test_client()
            c.post(f"/_test/login/{uid}")
            c.post("/_test/set-session", json={SESSION_ACTIVE_ORG_ID_KEY: org_id})

            for perm_key, role_map in EXPECTED_MATRIX.items():
                resp = c.get(f"/_test/perm/{perm_key}")
                expected_status = 200 if role_map[role_enum.value] else 403
                self.assertEqual(
                    resp.status_code,
                    expected_status,
                    f"Mismatch for role={role_enum.value}, perm={perm_key}: {resp.get_json()}",
                )

            # Unknown permission must fail closed even for owner
            unknown_resp = c.get("/_test/perm-unknown")
            self.assertEqual(unknown_resp.status_code, 403)

            # Multi-permission endpoint (requires both vouchers.create AND vouchers.post)
            multi_resp = c.get("/_test/perm-multi")
            expected_multi = 200 if role_enum in (AccOrgRole.OWNER, AccOrgRole.ADMIN, AccOrgRole.ACCOUNTANT) else 403
            self.assertEqual(multi_resp.status_code, expected_multi)

    # ------------------------------------------------------------------
    # 5–9. Auth, Active User, Verified Email, Token Version & Revocation
    # ------------------------------------------------------------------
    def test_03_auth_user_state_and_token_version_validation(self):
        # Unauthenticated request rejected (401)
        self.assertEqual(self.client.get("/_test/protected-auth").status_code, 401)

        # Active user logs in -> succeeds -> deactivated in DB -> rejected (403) immediately
        inactive_id = self._seed_user(email="inactive@example.com", active=True, verified=True)
        c_inact = self.app.test_client()
        c_inact.post(f"/_test/login/{inactive_id}")
        self.assertEqual(c_inact.get("/_test/protected-auth").status_code, 200)
        with self.app.app_context():
            u_inact = db.session.get(AccUser, inactive_id)
            u_inact.is_active = False
            db.session.commit()
        r_inact = c_inact.get("/_test/protected-auth")
        self.assertEqual(r_inact.status_code, 403)
        self.assertEqual(r_inact.get_json()["error"], "account_inactive")
        # Subsequent request after session clear fails as unauthenticated (401)
        self.assertEqual(c_inact.get("/_test/protected-auth").status_code, 401)

        # Unverified email rejected (403)
        unver_id = self._seed_user(email="unverified@example.com", active=True, verified=False)
        c_unver = self.app.test_client()
        c_unver.post(f"/_test/login/{unver_id}")
        r_unver = c_unver.get("/_test/protected-auth")
        self.assertEqual(r_unver.status_code, 403)
        self.assertEqual(r_unver.get_json()["error"], "email_unverified")

        # Malformed / missing token_version values parsed strictly fail-closed
        for bad_tv in (None, True, False, 0, -3, "1", "invalid", [], {}):
            self.assertIsNone(parse_token_version(bad_tv))

        # Valid user session passes, then fails immediately after global revocation
        uid = self._seed_user(email="valid@example.com", active=True, verified=True, token_version=1)
        c1 = self.app.test_client()
        c2 = self.app.test_client()
        c1.post(f"/_test/login/{uid}")
        c2.post(f"/_test/login/{uid}")
        self.assertEqual(c1.get("/_test/protected-auth").status_code, 200)
        self.assertEqual(c2.get("/_test/protected-auth").status_code, 200)

        # Malformed token version inside session cookie rejected (401)
        c_bad = self.app.test_client()
        c_bad.post(f"/_test/login/{uid}")
        c_bad.post("/_test/set-session", json={SESSION_TOKEN_VERSION_KEY: "tampered"})
        r_bad = c_bad.get("/_test/protected-auth")
        self.assertEqual(r_bad.status_code, 401)
        self.assertEqual(r_bad.get_json()["reason"], "missing_or_malformed_session_token_version")

        # Global revocation bumps token_version -> all active clients rejected immediately
        with self.app.app_context():
            new_ver = revoke_all_user_sessions(uid, reason="password_reset")
            self.assertEqual(new_ver, 2)
            revoked_logs = AccAuditLog.query.filter_by(
                event_type="auth.sessions_revoked", actor_acc_user_id=uid
            ).all()
            self.assertEqual(len(revoked_logs), 1)
            self.assertEqual(revoked_logs[0].meta_json.get("token_version"), 2)

        self.assertEqual(c1.get("/_test/protected-auth").status_code, 401)
        r_c2 = c2.get("/_test/protected-auth")
        self.assertEqual(r_c2.status_code, 401)
        self.assertEqual(r_c2.get_json()["reason"], "stale_session_token_version")

        # Token version helper validates directly too
        with self.app.app_context():
            u = db.session.get(AccUser, uid)
            self.assertEqual(validate_session_token_version(u, {SESSION_TOKEN_VERSION_KEY: 2}), (True, None))
            self.assertEqual(validate_session_token_version(u, {SESSION_TOKEN_VERSION_KEY: 1}), (False, "stale_session_token_version"))

    # ------------------------------------------------------------------
    # 10–17. Active Org Resolution, Status Locks, IDOR & Live DB Re-query
    # ------------------------------------------------------------------
    def test_04_org_resolution_states_idor_and_next_request_role_suspension(self):
        # 0 memberships -> redirects to /onboarding
        u_empty = self._seed_user(email="empty@example.com")
        c_empty = self.app.test_client()
        c_empty.post(f"/_test/login/{u_empty}")
        r_empty = c_empty.get("/_test/org-only")
        self.assertEqual(r_empty.status_code, 302)
        self.assertTrue(r_empty.headers["Location"].endswith("/onboarding"))

        # Exactly 1 active CRM-linked membership auto-selects when session org unset
        u_multi = self._seed_user(email="multi@example.com")
        org1_id = self._seed_org(
            owner_user_id=u_multi,
            name="Org Linked",
            slug="org-linked",
            acc_code="ACC-O1",
            origin=AccOrganizationOrigin.CRM_LINKED,
            crm_organization_id=101,
        )
        self._seed_member(org_id=org1_id, user_id=u_multi, role=AccOrgRole.OWNER)

        c_multi = self.app.test_client()
        c_multi.post(f"/_test/login/{u_multi}")
        r_single = c_multi.get("/_test/org-only")
        self.assertEqual(r_single.status_code, 200)
        self.assertEqual(
            r_single.get_json(),
            {
                "acc_org_id": org1_id,
                "member_id": 1,
                "role": "owner",
                "crm_org_id": 101,
            },
        )

        # Adding 2nd active org + clearing session org forces workspace picker redirect
        org2_id = self._seed_org(
            owner_user_id=u_multi,
            name="Org Standalone",
            slug="org-standalone",
            acc_code="ACC-O2",
        )
        self._seed_member(org_id=org2_id, user_id=u_multi, role=AccOrgRole.ACCOUNTANT)
        c_multi.post("/_test/set-session", json={SESSION_ACTIVE_ORG_ID_KEY: None})
        r_pick = c_multi.get("/_test/org-only")
        self.assertEqual(r_pick.status_code, 302)
        self.assertTrue(r_pick.headers["Location"].endswith("/organizations/select"))

        # Workspace states: pending_owner, suspended, archived must all abort 403
        u_owner2 = self._seed_user(email="other-owner@example.com")
        pending_org = self._seed_org(
            owner_user_id=u_owner2,
            name="Pending Owner Org",
            slug="pending-org",
            acc_code="ACC-P1",
            status=AccOrganizationStatus.PENDING_OWNER,
        )
        susp_org = self._seed_org(
            owner_user_id=u_owner2,
            name="Suspended Org",
            slug="susp-org",
            acc_code="ACC-S1",
            status=AccOrganizationStatus.SUSPENDED,
        )
        arch_org = self._seed_org(
            owner_user_id=u_owner2,
            name="Archived Org",
            slug="arch-org",
            acc_code="ACC-A1",
            status=AccOrganizationStatus.ARCHIVED,
        )

        # Single membership in pending_owner org -> operationally locked 403 even before picking
        u_pend = self._seed_user(email="pend-staff@example.com")
        self._seed_member(org_id=pending_org, user_id=u_pend, role=AccOrgRole.ACCOUNTANT)
        c_pend = self.app.test_client()
        c_pend.post(f"/_test/login/{u_pend}")
        r_pend = c_pend.get("/_test/org-only")
        self.assertEqual(r_pend.status_code, 403)
        self.assertEqual(r_pend.get_json()["reason"], "workspace_pending_owner")
        self.assertIn("designated Owner acceptance", r_pend.get_json()["message"])

        self._seed_member(org_id=susp_org, user_id=u_multi, role=AccOrgRole.OWNER)
        self._seed_member(org_id=arch_org, user_id=u_multi, role=AccOrgRole.OWNER)
        c_multi.post("/_test/set-session", json={SESSION_ACTIVE_ORG_ID_KEY: pending_org})
        self.assertEqual(c_multi.get("/_test/org-only").status_code, 403)  # non-member cross-tenant IDOR

        c_multi.post("/_test/set-session", json={SESSION_ACTIVE_ORG_ID_KEY: susp_org})
        self.assertEqual(c_multi.get("/_test/org-only").get_json()["reason"], "org_suspended")
        c_multi.post("/_test/set-session", json={SESSION_ACTIVE_ORG_ID_KEY: arch_org})
        self.assertEqual(c_multi.get("/_test/org-only").get_json()["reason"], "org_archived")

        # Client-supplied organization_id / role parameters are completely ignored (session org1 stays enforced)
        c_multi.post("/_test/set-session", json={SESSION_ACTIVE_ORG_ID_KEY: org2_id})
        r_tamper = c_multi.get(
            f"/_test/perm/org.archive?organization_id={org1_id}&acc_organization_id={org1_id}&role=owner",
            headers={"X-Organization-Id": str(org1_id), "X-Acc-Role": "owner"},
        )
        # User is accountant in org2 (does not have org.archive) -> 403 despite headers/params pointing to org1/owner
        self.assertEqual(r_tamper.status_code, 403)

        # Role change in another DB connection takes effect on the VERY NEXT request
        ext_engine = create_engine(self.db_uri)
        ExtSession = sessionmaker(bind=ext_engine)
        sess = ExtSession()
        try:
            sess.execute(
                text(
                    "UPDATE acc_org_member SET role = 'viewer' "
                    "WHERE acc_organization_id = :oid AND acc_user_id = :uid"
                ),
                {"oid": org2_id, "uid": u_multi},
            )
            sess.commit()
        finally:
            sess.close()
        self.assertEqual(c_multi.get("/_test/perm/vouchers.create").status_code, 403)

        # Membership suspension in another DB connection takes effect on the VERY NEXT request
        sess2 = ExtSession()
        try:
            sess2.execute(
                text(
                    "UPDATE acc_org_member SET status = 'suspended' "
                    "WHERE acc_organization_id = :oid AND acc_user_id = :uid"
                ),
                {"oid": org2_id, "uid": u_multi},
            )
            sess2.commit()
        finally:
            sess2.close()
            ext_engine.dispose()

        r_susp_mem = c_multi.get("/_test/org-only")
        self.assertEqual(r_susp_mem.status_code, 403)
        self.assertEqual(r_susp_mem.get_json()["reason"], "membership_suspended")

    # ------------------------------------------------------------------
    # 18–20. Audit Logging: Denial Recording, Redaction, Rollback, Append-Only
    # ------------------------------------------------------------------
    def test_05_audit_denial_redaction_rollback_and_append_only(self):
        uid = self._seed_user(email="audit-u@example.com")
        org_id = self._seed_org(owner_user_id=uid, name="Audit Org", slug="audit-org", acc_code="ACC-AU1")
        self._seed_member(org_id=org_id, user_id=uid, role=AccOrgRole.VIEWER)

        c = self.app.test_client()
        c.post(f"/_test/login/{uid}")
        c.post("/_test/set-session", json={SESSION_ACTIVE_ORG_ID_KEY: org_id})
        resp = c.get("/_test/perm/vouchers.post")
        self.assertEqual(resp.status_code, 403)

        with self.app.app_context():
            denied = AccAuditLog.query.filter_by(
                acc_organization_id=org_id, actor_acc_user_id=uid, event_type="rbac.denied"
            ).all()
            self.assertGreaterEqual(len(denied), 1)
            last = denied[-1]
            self.assertEqual(last.meta_json["role"], "viewer")
            self.assertEqual(last.meta_json["missing_permissions"], ["vouchers.post"])

            # Redaction of secrets, OTPs, raw tokens, bearer auth & cookies
            redacted = record_audit_event(
                event_type="security.secret_check",
                summary="Attempt with Authorization: Bearer abc.def.ghi and otp=123456 password=MySecret!",
                acc_organization_id=org_id,
                actor_acc_user_id=uid,
                meta={
                    "password": "MyPassword123",
                    "otp_code": "654321",
                    "raw_token": "tok_live_secret",
                    "session_cookie": "accounts_session=xyz",
                    "client_secret": "sec_123",
                    "nested": {"authorization": "Bearer secret_jwt", "token_version": 4},
                },
                standalone=True,
            )
            self.assertNotIn("abc.def.ghi", redacted.summary)
            self.assertNotIn("123456", redacted.summary)
            self.assertNotIn("MySecret", redacted.summary)
            self.assertEqual(redacted.meta_json["password"], "[REDACTED]")
            self.assertEqual(redacted.meta_json["otp_code"], "[REDACTED]")
            self.assertEqual(redacted.meta_json["raw_token"], "[REDACTED]")
            self.assertEqual(redacted.meta_json["session_cookie"], "[REDACTED]")
            self.assertEqual(redacted.meta_json["client_secret"], "[REDACTED]")
            self.assertEqual(redacted.meta_json["nested"]["authorization"], "[REDACTED]")
            self.assertEqual(redacted.meta_json["nested"]["token_version"], 4)

            # Standalone audit does NOT commit unrelated dirty business objects in db.session
            dirty_org = AccOrganization(
                name="Dirty Uncommitted Org",
                slug="dirty-uncommitted",
                acc_code="ACC-DIRTY",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=uid,
            )
            db.session.add(dirty_org)
            standalone_entry = record_audit_event(
                event_type="security.isolated",
                summary="Isolated audit log while business txn pending",
                acc_organization_id=org_id,
                actor_acc_user_id=uid,
                standalone=True,
            )
            db.session.rollback()
            self.assertIsNone(AccOrganization.query.filter_by(slug="dirty-uncommitted").first())
            self.assertIsNotNone(db.session.get(AccAuditLog, standalone_entry.id))

            # Transactional audit (standalone=False) rolls back cleanly when business txn fails
            record_audit_event(
                event_type="business.tx_failed",
                summary="Should roll back on business failure",
                acc_organization_id=org_id,
                actor_acc_user_id=uid,
                standalone=False,
            )
            db.session.rollback()
            self.assertIsNone(
                AccAuditLog.query.filter_by(event_type="business.tx_failed").first()
            )

            # Append-only guard blocks ORM update, delete, and bulk mutations on AccAuditLog
            persisted = db.session.get(AccAuditLog, standalone_entry.id)
            persisted.summary = "Tampered summary"
            with self.assertRaises(AuditLogImmutableError):
                db.session.commit()
            db.session.rollback()

            persisted = db.session.get(AccAuditLog, standalone_entry.id)
            db.session.delete(persisted)
            with self.assertRaises(AuditLogImmutableError):
                db.session.commit()
            db.session.rollback()

            with self.assertRaises(AuditLogImmutableError):
                db.session.execute(
                    sa_update(AccAuditLog)
                    .where(AccAuditLog.id == standalone_entry.id)
                    .values(summary="Bulk tampered")
                )
            db.session.rollback()

            with self.assertRaises(AuditLogImmutableError):
                db.session.execute(
                    sa_delete(AccAuditLog).where(AccAuditLog.id == standalone_entry.id)
                )
            db.session.rollback()

            # Core table DML (AccAuditLog.__table__) must also be blocked
            with self.assertRaises(AuditLogImmutableError):
                db.session.execute(
                    sa_update(AccAuditLog.__table__)
                    .where(AccAuditLog.__table__.c.id == standalone_entry.id)
                    .values(summary="Core table tampered")
                )
            db.session.rollback()

            with self.assertRaises(AuditLogImmutableError):
                db.session.execute(
                    sa_delete(AccAuditLog.__table__).where(
                        AccAuditLog.__table__.c.id == standalone_entry.id
                    )
                )
            db.session.rollback()

            # Raw SQL UPDATE / DELETE / REPLACE / TRUNCATE must also be blocked
            with self.assertRaises(AuditLogImmutableError):
                db.session.execute(
                    text("UPDATE acc_audit_log SET summary = :s WHERE id = :id"),
                    {"s": "Raw tampered", "id": standalone_entry.id},
                )
            db.session.rollback()

            with self.assertRaises(AuditLogImmutableError):
                db.session.execute(
                    text("DELETE FROM acc_audit_log WHERE id = :id"),
                    {"id": standalone_entry.id},
                )
            db.session.rollback()

            # Separate SQLAlchemy Session bound to Accounts engine must still enforce immutability
            SeparateSession = sessionmaker(bind=db.engine)
            sep_sess = SeparateSession()
            try:
                sep_entry = sep_sess.get(AccAuditLog, standalone_entry.id)
                self.assertIsNotNone(sep_entry)
                sep_entry.summary = "Separate session tampered"
                with self.assertRaises(AuditLogImmutableError):
                    sep_sess.flush()
                sep_sess.rollback()

                with self.assertRaises(AuditLogImmutableError):
                    sep_sess.execute(
                        sa_update(AccAuditLog.__table__)
                        .where(AccAuditLog.__table__.c.id == standalone_entry.id)
                        .values(summary="Separate Core tampered")
                    )
                sep_sess.rollback()

                with self.assertRaises(AuditLogImmutableError):
                    sep_sess.execute(
                        text("DELETE FROM acc_audit_log WHERE id = :id"),
                        {"id": standalone_entry.id},
                    )
                sep_sess.rollback()
            finally:
                sep_sess.close()

            # Destructive SQLAlchemy DDL AST operations targeting acc_audit_log must be blocked
            for bad_ast in (
                DropTable(AccAuditLog.__table__),
                DropIndex(next(iter(AccAuditLog.__table__.indexes))),
                DDL("ALTER TABLE acc_audit_log ADD COLUMN tampered TEXT"),
                DDL("DROP TABLE acc_audit_log"),
                DDL("TRUNCATE TABLE acc_audit_log"),
                DDL("RENAME TABLE acc_audit_log TO acc_audit_bak"),
            ):
                with self.assertRaises(AuditLogImmutableError):
                    db.session.execute(bad_ast)
                db.session.rollback()

            # Destructive raw SQL DDL / TRUNCATE / RENAME / TRIGGER paths must be blocked
            for bad_sql in (
                "DROP TABLE acc_audit_log",
                "DROP TABLE IF EXISTS acc_audit_log",
                "ALTER TABLE acc_audit_log ADD COLUMN tampered TEXT",
                "ALTER TABLE acc_audit_log RENAME TO acc_audit_bak",
                "ALTER TABLE acc_user RENAME TO acc_audit_log",
                "TRUNCATE TABLE acc_audit_log",
                "RENAME TABLE acc_audit_log TO acc_audit_bak",
                "RENAME TABLE acc_user TO acc_audit_log",
                "DROP INDEX ix_acc_audit_org_time ON acc_audit_log",
                "CREATE TRIGGER tr_acc_audit_tamper BEFORE DELETE ON acc_audit_log BEGIN SELECT 1; END",
            ):
                with self.assertRaises(AuditLogImmutableError):
                    db.session.execute(text(bad_sql))
                db.session.rollback()

            # CRM DDL/rename protections remain intact even when audit DDL immutability is enforced
            with self.assertRaises(CRMWriteForbiddenError):
                db.session.execute(DropTable(Organization.__table__))
            db.session.rollback()
            with self.assertRaises(CRMWriteForbiddenError):
                db.session.execute(text("ALTER TABLE acc_user RENAME TO user"))
            db.session.rollback()
            with self.assertRaises(CRMWriteForbiddenError):
                db.session.execute(text("RENAME TABLE acc_user TO organization"))
            db.session.rollback()

            # Scoped migration context STILL rejects CRM writes/DDL and row DML/TRUNCATE on acc_audit_log
            with accounts_migration_ddl_context():
                with self.assertRaises(CRMWriteForbiddenError):
                    db.session.execute(DropTable(Organization.__table__))
                db.session.rollback()
                with self.assertRaises(AuditLogImmutableError):
                    db.session.execute(text("DELETE FROM acc_audit_log WHERE id = :id"), {"id": standalone_entry.id})
                db.session.rollback()
                with self.assertRaises(AuditLogImmutableError):
                    db.session.execute(text("TRUNCATE TABLE acc_audit_log"))
                db.session.rollback()

            # Normal audit INSERT & non-audit writes remain unaffected
            after_entry = record_audit_event(
                event_type="auth.immutability_verified",
                entity_type="acc_user",
                entity_id=uid,
                actor_acc_user_id=uid,
                summary="Audit insert still works after blocks",
                standalone=True,
            )
            self.assertIsNotNone(after_entry.id)
            reloaded_standalone = db.session.get(AccAuditLog, standalone_entry.id)
            self.assertEqual(
                reloaded_standalone.summary,
                "Isolated audit log while business txn pending",
            )

    # ------------------------------------------------------------------
    # 21–22. Rate Limiting Configuration + Behavior + CRM Coexistence
    # ------------------------------------------------------------------
    def test_06_rate_limiting_and_crm_write_coexistence(self):
        # Single limiter instance, isolated `accounts_rl` namespace, no PII in key
        self.assertIn("limiter", self.app.extensions)
        rl_app = make_test_accounts_app(
            self.db_uri,
            extra_config={
                "WTF_CSRF_ENABLED": False,
                "ACCOUNTS_RL_LOGIN": "2 per minute",
                "RATELIMIT_KEY_PREFIX": "accounts_rl_isolated_test06",
            },
        )

        @rl_app.route("/_test/rl-login-isolated", methods=["POST"])
        @acc_rate_limit("ACCOUNTS_RL_LOGIN", scope="account", methods=("POST",))
        def _test_rl_login_isolated():
            return jsonify({"ok": True}), 200

        with rl_app.test_request_context(
            "/_test/rl-login-isolated",
            method="POST",
            json={"email": "Sensitive.User@Example.COM"},
            environ_base={"REMOTE_ADDR": "10.1.2.3"},
        ):
            rl_key = account_rate_limit_key()
            self.assertNotIn("sensitive.user", rl_key.lower())
            self.assertNotIn("example.com", rl_key.lower())
            self.assertTrue(rl_key.startswith("acct:"))

        rl_client = rl_app.test_client()
        # Configured limit (2 per minute) enforces 429 cleanly on 3rd attempt
        r1 = rl_client.post("/_test/rl-login-isolated", json={"email": "rl-victim@example.com"})
        r2 = rl_client.post("/_test/rl-login-isolated", json={"email": "rl-victim@example.com"})
        r3 = rl_client.post("/_test/rl-login-isolated", json={"email": "rl-victim@example.com"})
        self.assertEqual((r1.status_code, r2.status_code, r3.status_code), (200, 200, 429))

        with rl_app.app_context():
            db.session.remove()
            db.engine.dispose()

        # BLOCKER-02 regression: per-user rate limit works in Flask-Limiter before_request
        # and cannot share buckets across distinct logged-in users on the same IP or be spoofed.
        rl_u1 = self._seed_user(email="rl-user1@example.com")
        rl_u2 = self._seed_user(email="rl-user2@example.com")
        rl_inactive = self._seed_user(email="rl-inactive@example.com", active=False)

        rl_user_app = make_test_accounts_app(
            self.db_uri,
            extra_config={
                "WTF_CSRF_ENABLED": False,
                "ACCOUNTS_RL_API_DEFAULT": "2 per minute",
                "RATELIMIT_KEY_PREFIX": "accounts_rl_user_isolated_test06",
            },
        )

        @rl_user_app.route("/_test/rl-login/<int:user_id>", methods=["POST"])
        def _test_rl_user_login(user_id):
            u = db.session.get(AccUser, user_id)
            login_user(u)
            bind_session_token_version(u)
            return jsonify({"logged_in": u.id}), 200

        @rl_user_app.route("/_test/rl-user-protected")
        @limit_by_user("ACCOUNTS_RL_API_DEFAULT")
        @acc_login_required
        def _test_rl_user_protected():
            return jsonify({"uid": g.current_acc_user.id}), 200

        @rl_user_app.route("/_test/rl-user-open")
        @limit_by_user("ACCOUNTS_RL_API_DEFAULT")
        def _test_rl_user_open():
            return jsonify({"ok": True}), 200

        with rl_user_app.test_request_context(
            "/_test/rl-user-open",
            headers={"X-User-Id": str(rl_u1)},
            environ_base={"REMOTE_ADDR": "10.20.30.40"},
        ):
            expected_ip = ip_rate_limit_key()
            self.assertTrue(expected_ip.startswith("ip:"))
            self.assertEqual(user_rate_limit_key(), expected_ip)

        with rl_user_app.app_context():
            inactive_obj = db.session.get(AccUser, rl_inactive)
            active_obj = db.session.get(AccUser, rl_u1)
            with rl_user_app.test_request_context(
                "/_test/rl-user-protected",
                environ_base={"REMOTE_ADDR": "10.20.30.41"},
            ):
                login_user(inactive_obj, force=True)
                self.assertEqual(user_rate_limit_key(), ip_rate_limit_key())

            with rl_user_app.test_request_context(
                "/_test/rl-user-protected",
                environ_base={"REMOTE_ADDR": "10.20.30.41"},
            ):
                login_user(active_obj, force=True)
                u_key = user_rate_limit_key()
                self.assertTrue(u_key.startswith("usr:"))
                self.assertNotIn(str(rl_u1), u_key)

        c1 = rl_user_app.test_client()
        c2 = rl_user_app.test_client()
        c_anon = rl_user_app.test_client()

        self.assertEqual(c1.post(f"/_test/rl-login/{rl_u1}").status_code, 200)
        self.assertEqual(c2.post(f"/_test/rl-login/{rl_u2}").status_code, 200)

        # User 1 consumes its own 2-request bucket from 127.0.0.1
        self.assertEqual(c1.get("/_test/rl-user-protected").status_code, 200)
        self.assertEqual(c1.get("/_test/rl-user-protected").status_code, 200)
        self.assertEqual(c1.get("/_test/rl-user-protected").status_code, 429)
        # Spoofed header cannot escape User 1's rate limit bucket
        self.assertEqual(
            c1.get("/_test/rl-user-protected", headers={"X-User-Id": "99999"}).status_code,
            429,
        )

        # User 2 on the exact same IP still has its own independent per-user quota
        self.assertEqual(c2.get("/_test/rl-user-protected").status_code, 200)
        self.assertEqual(c2.get("/_test/rl-user-protected").status_code, 200)
        self.assertEqual(c2.get("/_test/rl-user-protected").status_code, 429)

        # Unauthenticated route using limit_by_user falls back cleanly to IP limit
        self.assertEqual(c_anon.get("/_test/rl-user-open").status_code, 200)
        self.assertEqual(c_anon.get("/_test/rl-user-open").status_code, 200)
        self.assertEqual(c_anon.get("/_test/rl-user-open").status_code, 429)

        with rl_user_app.app_context():
            db.session.remove()
            db.engine.dispose()

        # Production config without Redis fails closed in rate limit validator & create_app()
        with self.assertRaises(RuntimeError):
            make_test_accounts_app(
                "mysql+pymysql://u:p@127.0.0.1:3306/crm_db",
                extra_config={
                    "ACCOUNTS_ENV": "production",
                    "TESTING": False,
                    "SESSION_COOKIE_SECURE": True,
                    "RATELIMIT_STORAGE_URI": "memory://",
                },
            )
        with self.assertRaises(RuntimeError):
            validate_rate_limit_config(
                {
                    "ACCOUNTS_ENV": "production",
                    "RATELIMIT_KEY_PREFIX": "accounts_rl",
                    "RATELIMIT_STORAGE_URI": "memory://",
                },
                require_persistent_storage_in_prod=True,
            )
        with self.assertRaises(RuntimeError):
            validate_rate_limit_config(
                {
                    "ACCOUNTS_ENV": "production",
                    "RATELIMIT_KEY_PREFIX": "shared_global",
                    "RATELIMIT_STORAGE_URI": "redis://127.0.0.1:6379/7",
                }
            )
        validate_rate_limit_config(
            {
                "ACCOUNTS_ENV": "production",
                "RATELIMIT_KEY_PREFIX": "accounts_rl",
                "RATELIMIT_STORAGE_URI": "redis://127.0.0.1:6379/7",
            }
        )

        # Coexisting CRM app remains completely unblocked for CRM writes
        crm_peer = Flask("crm_coexist_phase2")
        crm_peer.config.update(
            {
                "TESTING": True,
                "SQLALCHEMY_DATABASE_URI": self.db_uri,
                "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            }
        )
        db.init_app(crm_peer)
        with crm_peer.app_context():
            try:
                crm_peer_org = Organization(
                    name="CRM Coexist Org",
                    slug="crm-coexist-org",
                    unique_code="CRMCX",
                )
                db.session.add(crm_peer_org)
                db.session.commit()
                self.assertIsNotNone(crm_peer_org.id)
            finally:
                db.session.remove()
                db.engine.dispose()

    # ------------------------------------------------------------------
    def test_07_token_revocation_transaction_semantics(self):
        uid = self._seed_user(email="revoke-tx@example.com")

        # 1. commit=True commits token_version bump & audit entry cleanly without SQLite lock
        with self.app.app_context():
            new_ver = revoke_all_user_sessions(
                uid,
                reason="security_reset",
                actor_acc_user_id=uid,
                commit=True,
            )
            self.assertEqual(new_ver, 2)

        with self.app.app_context():
            u = db.session.get(AccUser, uid)
            self.assertEqual(u.token_version, 2)
            ev1 = (
                db.session.query(AccAuditLog)
                .filter_by(event_type="auth.sessions_revoked", actor_acc_user_id=uid)
                .all()
            )
            self.assertEqual(len(ev1), 1)
            self.assertEqual((ev1[0].meta_json or {}).get("reason"), "security_reset")

        # 2. commit=False participates atomically when caller commits
        with self.app.app_context():
            u = db.session.get(AccUser, uid)
            u.full_name = "Committed With Revoke"
            new_ver2 = revoke_all_user_sessions(
                uid,
                reason="caller_tx_commit",
                actor_acc_user_id=uid,
                commit=False,
            )
            self.assertEqual(new_ver2, 3)
            db.session.commit()

        with self.app.app_context():
            u = db.session.get(AccUser, uid)
            self.assertEqual(u.full_name, "Committed With Revoke")
            self.assertEqual(u.token_version, 3)
            ev2 = (
                db.session.query(AccAuditLog)
                .filter_by(event_type="auth.sessions_revoked", actor_acc_user_id=uid)
                .all()
            )
            self.assertEqual(len(ev2), 2)

        # 3. commit=False rolls back BOTH token_version and audit log when caller rolls back
        with self.app.app_context():
            u = db.session.get(AccUser, uid)
            u.full_name = "Should Rollback"
            new_ver3 = revoke_all_user_sessions(
                uid,
                reason="caller_tx_rollback",
                actor_acc_user_id=uid,
                commit=False,
            )
            self.assertEqual(new_ver3, 4)
            db.session.rollback()

        with self.app.app_context():
            u = db.session.get(AccUser, uid)
            self.assertEqual(u.full_name, "Committed With Revoke")
            self.assertEqual(u.token_version, 3)
            ev3 = (
                db.session.query(AccAuditLog)
                .filter_by(event_type="auth.sessions_revoked", actor_acc_user_id=uid)
                .all()
            )
            self.assertEqual(len(ev3), 2)
            self.assertFalse(
                any(
                    (row.meta_json or {}).get("reason") == "caller_tx_rollback"
                    for row in ev3
                )
            )


if __name__ == "__main__":
    unittest.main()
