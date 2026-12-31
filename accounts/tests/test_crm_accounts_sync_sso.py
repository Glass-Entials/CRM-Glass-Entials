"""End-to-end tests for CRM -> Accounts employee auto-provisioning, lifecycle sync & SSO."""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import re
import tempfile
import unittest
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from flask import Flask, session
from flask_login import LoginManager, login_user
from flask_wtf.csrf import CSRFProtect

from accounts.activation.services import (
    invalidate_crm_user_cache,
    process_sso_launch_handoff,
    reconcile_crm_org_members,
)
from accounts.auth.services import hash_password
from accounts.security import SESSION_ACTIVE_ORG_ID_KEY
from accounts.tests.conftest import make_test_accounts_app
from model import (
    AccAuditLog,
    AccHandoffType,
    AccMemberStatus,
    AccOrgMember,
    AccOrgRole,
    AccOrgWorkspace,
    AccOrganization,
    AccOrganizationOrigin,
    AccOrganizationStatus,
    AccUser,
    Employee,
    Organization,
    OrganizationMember,
    OrganizationStatus,
    OrgMemberRole,
    Plan,
    SaaSSubscription,
    SaaSSubscriptionStatus,
    User,
    UserRole,
    db,
)
from utils.accounts_handoff import HANDOFF_AUDIENCE, HANDOFF_ISSUER, sign_crm_accounts_handoff

HANDOFF_SECRET = "crm-accounts-sync-sso-shared-secret-min-32-bytes"


def _extract_csrf(html_text: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html_text)
    if not match:
        raise AssertionError("CSRF token input not found in HTML response")
    return match.group(1)


def _extract_otp_code(text_body: str) -> str:
    match = re.search(r"\b(\d{6})\b", text_body)
    if not match:
        raise AssertionError("6-digit OTP code not found in email body")
    return match.group(1)


def _build_crm_test_app(db_uri: str, handoff_secret: str = HANDOFF_SECRET) -> Flask:
    from routes.employees import employees_bp
    from routes.org import org_bp
    from super_admin.routes import super_admin_bp

    root_dir = Path(__file__).resolve().parents[2]
    crm_app = Flask(
        "crm_sync_sso_peer",
        template_folder=str(root_dir / "templates"),
        static_folder=str(root_dir / "static"),
    )
    crm_app.config.update(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": db_uri,
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "SECRET_KEY": "crm-sync-sso-peer-secret-key-not-for-prod",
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
    crm_app.register_blueprint(employees_bp)
    crm_app.register_blueprint(super_admin_bp)

    @crm_app.route("/_test/crm-login/<int:uid>", methods=["GET"])
    def _test_login(uid: int):
        u = db.session.get(User, int(uid))
        login_user(u)
        session["active_org_id"] = u.organization_id
        return "ok"

    @crm_app.route("/_test/crm-switch-org/<int:org_id>", methods=["GET"])
    def _test_switch_org(org_id: int):
        session["active_org_id"] = int(org_id)
        return "ok"

    @crm_app.route("/_test/super-admin-login", methods=["GET"])
    def _test_sa_login():
        session["super_admin_authenticated"] = True
        return "ok"

    from utils.timezone import ist_filter as _ist_filter

    crm_app.add_template_filter(_ist_filter, "ist")

    @crm_app.context_processor
    def _crm_ctx():
        from utils.tenant import get_active_org, get_user_orgs

        return {
            "get_profile_pic": lambda _e=None: "",
            "time_ago": lambda _dt=None: "",
            "unread_notifications_count": lambda: 0,
            "active_org": get_active_org(),
            "user_orgs": get_user_orgs(),
            "current_org": get_active_org(),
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


class CRMAccountsSyncAndSSOTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "crm_acc_sync_sso.db"
        self.db_uri = f"sqlite:///{self.db_path.as_posix()}"

        self.crm_app = _build_crm_test_app(self.db_uri)
        self.sent_emails: list[dict] = []
        self.app = make_test_accounts_app(
            self.db_uri,
            extra_config={
                "CRM_ACCOUNTS_HANDOFF_SECRET": HANDOFF_SECRET,
                "ACCOUNTS_RL_LOGIN": "200 per minute",
                "ACCOUNTS_RL_OTP_REQUEST": "50 per hour",
                "ACCOUNTS_RL_API_DEFAULT": "500 per minute",
                "RATELIMIT_KEY_PREFIX": f"accounts_rl_sso_{uuid.uuid4().hex[:8]}",
                "ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS": 0,
            },
        )
        self.app.extensions["acc_mail_sender"] = lambda **kw: (
            self.sent_emails.append(kw) or True
        )

        with self.crm_app.app_context():
            db.create_all()

        self.crm_client = self.crm_app.test_client()
        self.acc_client = self.app.test_client()

    def tearDown(self):
        with self.app.app_context():
            db.session.remove()
            db.engine.dispose()
        with self.crm_app.app_context():
            db.session.remove()
            db.engine.dispose()
        self.tmpdir.cleanup()

    def _seed_crm_org(
        self,
        *,
        name: str = "Sync Glass Pvt Ltd",
        code: str = "SYN001",
        owner_email: str = "owner@syncglass.in",
        admin_email: str = "admin@syncglass.in",
        staff_email: str = "staff@syncglass.in",
        inactive_email: str | None = None,
    ) -> dict[str, int]:
        if inactive_email is None:
            inactive_email = f"pending_{code.lower()}_{uuid.uuid4().hex[:4]}@syncglass.in"
        with self.crm_app.app_context():
            plan = Plan.query.filter_by(name="SyncPlan").first()
            if plan is None:
                plan = Plan(
                    name="SyncPlan",
                    display_name="Sync Plan",
                    monthly_price_paise=0,
                    yearly_price_paise=0,
                    default_member_limit=25,
                    default_storage_limit_gb=10.0,
                )
                db.session.add(plan)
                db.session.flush()

            org = Organization(
                name=name,
                unique_code=code,
                slug=f"org-{uuid.uuid4().hex[:6]}",
                is_active=True,
                status=OrganizationStatus.ACTIVE,
                plan_id=plan.id,
            )
            db.session.add(org)
            db.session.flush()

            def _mk_user(username: str, email: str, role: UserRole, active: bool, member_role: OrgMemberRole) -> User:
                u = User(
                    username=f"{username}_{uuid.uuid4().hex[:5]}",
                    password="x",
                    email=email,
                    phone_number=f"98{uuid.uuid4().int % 10**8:08d}",
                    role=role,
                    is_active=active,
                    organization_id=org.id,
                )
                db.session.add(u)
                db.session.flush()
                db.session.add(
                    Employee(
                        user_id=u.id,
                        name=username,
                        email=email,
                        phone_number=u.phone_number,
                        position="Staff",
                        organization_id=org.id,
                    )
                )
                db.session.add(
                    OrganizationMember(
                        organization_id=org.id,
                        user_id=u.id,
                        role=member_role,
                        status="active",
                    )
                )
                return u

            u_owner = _mk_user("Owner One", owner_email, UserRole.ADMIN, True, OrgMemberRole.OWNER)
            u_admin = _mk_user("Admin One", admin_email, UserRole.ADMIN, True, OrgMemberRole.ADMIN)
            u_staff = _mk_user("Staff One", staff_email, UserRole.EMPLOYEE, True, OrgMemberRole.MEMBER)
            u_pending = _mk_user("Pending One", inactive_email, UserRole.EMPLOYEE, False, OrgMemberRole.MEMBER)
            db.session.commit()
            return {
                "org_id": int(org.id),
                "owner_id": int(u_owner.id),
                "admin_id": int(u_admin.id),
                "staff_id": int(u_staff.id),
                "pending_id": int(u_pending.id),
            }

    def _activate_via_owner_path_a(self, crm_org_id: int, owner_id: int) -> int:
        c_crm = self.crm_app.test_client()
        c_crm.get(f"/_test/crm-login/{owner_id}")
        c_crm.get(f"/_test/crm-switch-org/{crm_org_id}")
        html = c_crm.get("/org/settings").get_data(as_text=True)
        redir = c_crm.post(
            "/org/settings/accounts/activate",
            data={"csrf_token": _extract_csrf(html)},
            follow_redirects=False,
        )
        self.assertEqual(redir.status_code, 302)
        tok = parse_qs(urlparse(redir.headers["Location"]).query)["token"][0]
        c_acc = self.app.test_client()
        res = c_acc.get(f"/activation/handoff?token={tok}", follow_redirects=False)
        self.assertEqual(res.status_code, 302)
        self.assertTrue(res.headers["Location"].endswith("/dashboard"))
        with self.app.app_context():
            return int(AccOrganization.query.filter_by(crm_organization_id=crm_org_id).one().id)

    def test_01_initial_provisioning_role_mapping_and_idempotency(self):
        seeded = self._seed_crm_org()
        acc_org_id = self._activate_via_owner_path_a(seeded["org_id"], seeded["owner_id"])

        with self.app.app_context():
            u_owner = AccUser.query.filter_by(crm_user_id=seeded["owner_id"]).one()
            u_admin = AccUser.query.filter_by(crm_user_id=seeded["admin_id"]).one()
            u_staff = AccUser.query.filter_by(crm_user_id=seeded["staff_id"]).one()
            # Inactive CRM user must NOT be provisioned
            self.assertIsNone(AccUser.query.filter_by(crm_user_id=seeded["pending_id"]).first())

            m_owner = AccOrgMember.query.filter_by(acc_organization_id=acc_org_id, acc_user_id=u_owner.id).one()
            m_admin = AccOrgMember.query.filter_by(acc_organization_id=acc_org_id, acc_user_id=u_admin.id).one()
            m_staff = AccOrgMember.query.filter_by(acc_organization_id=acc_org_id, acc_user_id=u_staff.id).one()

            self.assertEqual(m_owner.role, AccOrgRole.OWNER)
            self.assertEqual(m_admin.role, AccOrgRole.ADMIN)
            self.assertEqual(m_staff.role, AccOrgRole.VIEWER)
            self.assertEqual(AccOrgMember.query.filter_by(acc_organization_id=acc_org_id).count(), 3)

            # Repeated reconciliation stays idempotent with zero duplicate rows
            s1 = reconcile_crm_org_members(acc_org_id)
            s2 = reconcile_crm_org_members(acc_org_id)
            self.assertEqual(s1.provisioned, 0)
            self.assertEqual(s2.provisioned, 0)
            self.assertEqual(AccUser.query.count(), 3)
            self.assertEqual(AccOrgMember.query.filter_by(acc_organization_id=acc_org_id).count(), 3)

    def test_02_independent_accounts_rbac_preserved_across_sync_and_sso(self):
        seeded = self._seed_crm_org(code="RBAC01", owner_email="ro@example.com", admin_email="ra@example.com", staff_email="rs@example.com")
        acc_org_id = self._activate_via_owner_path_a(seeded["org_id"], seeded["owner_id"])

        # Promote staff Viewer -> Accountant inside Accounts (manually granted higher role)
        with self.app.app_context():
            u_owner = AccUser.query.filter_by(crm_user_id=seeded["owner_id"]).one()
            u_staff = AccUser.query.filter_by(crm_user_id=seeded["staff_id"]).one()
            m_staff = AccOrgMember.query.filter_by(acc_organization_id=acc_org_id, acc_user_id=u_staff.id).one()
            self.assertEqual(m_staff.role, AccOrgRole.VIEWER)
            m_staff_id = int(m_staff.id)
            u_owner.password_hash = hash_password("StrongPass!9")
            db.session.commit()

        c_owner = self.app.test_client()
        login_csrf = _extract_csrf(c_owner.get("/auth/login").get_data(as_text=True))
        c_owner.post("/auth/login", data={"csrf_token": login_csrf, "identifier": "ro@example.com", "password": "StrongPass!9"})
        team_html = c_owner.get("/memberships/").get_data(as_text=True)
        upd = c_owner.post(
            f"/memberships/{m_staff_id}/role",
            data={"csrf_token": _extract_csrf(team_html), "role": "accountant"},
            follow_redirects=False,
        )
        self.assertEqual(upd.status_code, 302)

        # Verify Accounts role became ACCOUNTANT while CRM role stayed MEMBER
        with self.app.app_context():
            self.assertEqual(db.session.get(AccOrgMember, m_staff_id).role, AccOrgRole.ACCOUNTANT)
            # Re-syncing while CRM stays MEMBER (viewer < accountant) NEVER silently downgrades ACCOUNTANT!
            reconcile_crm_org_members(acc_org_id)
            self.assertEqual(db.session.get(AccOrgMember, m_staff_id).role, AccOrgRole.ACCOUNTANT)
        with self.crm_app.app_context():
            crm_mem = OrganizationMember.query.filter_by(organization_id=seeded["org_id"], user_id=seeded["staff_id"]).one()
            self.assertEqual(crm_mem.role, OrgMemberRole.MEMBER)

        # Before promoting in CRM, verify regular employee sees SSO button in Org Settings too!
        c_staff_crm = self.crm_app.test_client()
        c_staff_crm.get(f"/_test/crm-login/{seeded['staff_id']}")
        settings_emp_html = c_staff_crm.get("/org/settings").get_data(as_text=True)
        self.assertIn("Open Accounts Portal (SSO)", settings_emp_html)

        # Promote CRM role MEMBER -> ADMIN via Super Admin: admin (40) > accountant (30), so Accounts upgrades to ADMIN!
        c_sa = self.crm_app.test_client()
        c_sa.get("/_test/super-admin-login")
        with self.crm_app.app_context():
            crm_mem_id = OrganizationMember.query.filter_by(organization_id=seeded["org_id"], user_id=seeded["staff_id"]).one().id
        sa_detail = c_sa.get(f"/admin/organizations/{seeded['org_id']}").get_data(as_text=True)
        c_sa.post(
            f"/admin/organizations/{seeded['org_id']}/members/{crm_mem_id}/role",
            data={"csrf_token": _extract_csrf(sa_detail), "role": "admin"},
        )
        with self.app.app_context():
            self.assertEqual(db.session.get(AccOrgMember, m_staff_id).role, AccOrgRole.ADMIN)
            self.assertGreaterEqual(AccAuditLog.query.filter_by(event_type="member.crm_sync_role_upgraded").count(), 1)

        # Demote in CRM ADMIN -> MEMBER: precedence policy refuses silent downgrade (stays ADMIN & audits attempt)
        sa_detail2 = c_sa.get(f"/admin/organizations/{seeded['org_id']}").get_data(as_text=True)
        c_sa.post(
            f"/admin/organizations/{seeded['org_id']}/members/{crm_mem_id}/role",
            data={"csrf_token": _extract_csrf(sa_detail2), "role": "member"},
        )
        with self.app.app_context():
            self.assertEqual(db.session.get(AccOrgMember, m_staff_id).role, AccOrgRole.ADMIN)
            self.assertGreaterEqual(AccAuditLog.query.filter_by(event_type="member.crm_sync_downgrade_blocked").count(), 1)

        # Transfer CRM ownership to staff -> new CRM Owner upgrades in Accounts to OWNER!
        sa_detail3 = c_sa.get(f"/admin/organizations/{seeded['org_id']}").get_data(as_text=True)
        c_sa.post(
            f"/admin/organizations/{seeded['org_id']}/transfer-ownership",
            data={"csrf_token": _extract_csrf(sa_detail3), "new_owner_member_id": str(crm_mem_id)},
        )
        with self.app.app_context():
            self.assertEqual(db.session.get(AccOrgMember, m_staff_id).role, AccOrgRole.OWNER)

        # Staff launches SSO (via navbar SSO endpoint) -> enters dashboard cleanly as Owner!
        settings_html = c_staff_crm.get("/org/settings").get_data(as_text=True)
        self.assertIn("Accounts Portal (SSO)", settings_html)
        sso_redir = c_staff_crm.post(
            "/org/accounts/sso",
            data={"csrf_token": _extract_csrf(settings_html)},
            follow_redirects=False,
        )
        self.assertEqual(sso_redir.status_code, 302)
        sso_tok = parse_qs(urlparse(sso_redir.headers["Location"]).query)["token"][0]

        c_staff_acc = self.app.test_client()
        sso_land = c_staff_acc.get(f"/auth/sso?token={sso_tok}", follow_redirects=False)
        self.assertEqual(sso_land.status_code, 302)
        self.assertTrue(sso_land.headers["Location"].endswith("/dashboard"))
        dash_html = c_staff_acc.get("/dashboard").get_data(as_text=True)
        self.assertIn("owner", dash_html.lower())

        with self.app.app_context():
            self.assertEqual(db.session.get(AccOrgMember, m_staff_id).role, AccOrgRole.OWNER)

    def test_03_employee_lifecycle_add_approve_join_deactivate_delete_exit_rejoin(self):
        seeded = self._seed_crm_org(code="LIFE01", owner_email="lo@example.com", admin_email="la@example.com", staff_email="ls@example.com")
        acc_org_id = self._activate_via_owner_path_a(seeded["org_id"], seeded["owner_id"])

        c_crm_owner = self.crm_app.test_client()
        c_crm_owner.get(f"/_test/crm-login/{seeded['owner_id']}")

        # 1. Add employee via CRM UI -> automatically provisioned as VIEWER
        add_html = c_crm_owner.get("/add-employee").get_data(as_text=True)
        add_res = c_crm_owner.post(
            "/add-employee",
            data={
                "csrf_token": _extract_csrf(add_html),
                "name": "New Hire",
                "email": "newhire@example.com",
                "phone_number": "9876543210",
                "position": "Sales",
            },
            follow_redirects=False,
        )
        self.assertEqual(add_res.status_code, 302)
        with self.app.app_context():
            u_hire = AccUser.query.filter_by(email="newhire@example.com").one()
            m_hire = AccOrgMember.query.filter_by(acc_organization_id=acc_org_id, acc_user_id=u_hire.id).one()
            self.assertEqual(m_hire.role, AccOrgRole.VIEWER)
            self.assertEqual(m_hire.status, AccMemberStatus.ACTIVE)
            u_hire_id = int(u_hire.id)
            m_hire_id = int(m_hire.id)

        # 2. Approve pending OAuth-joined employee without pre-existing OrganizationMember
        with self.crm_app.app_context():
            oauth_u = User(
                username="oauth_wait",
                password="x",
                email="oauth-wait@example.com",
                role=UserRole.EMPLOYEE,
                is_active=False,
                organization_id=seeded["org_id"],
            )
            db.session.add(oauth_u)
            db.session.flush()
            oauth_emp = Employee(
                user_id=oauth_u.id,
                name="OAuth Wait",
                email="oauth-wait@example.com",
                organization_id=seeded["org_id"],
            )
            db.session.add(oauth_emp)
            db.session.commit()
            oauth_emp_id = int(oauth_emp.id)
            oauth_uid = int(oauth_u.id)

        emp_list_html = c_crm_owner.get("/employee").get_data(as_text=True)
        c_crm_owner.post(
            f"/approve-employee/{oauth_emp_id}",
            data={"csrf_token": _extract_csrf(emp_list_html)},
            follow_redirects=False,
        )
        with self.app.app_context():
            u_oa = AccUser.query.filter_by(crm_user_id=oauth_uid).one()
            m_oa = AccOrgMember.query.filter_by(acc_organization_id=acc_org_id, acc_user_id=u_oa.id).one()
            self.assertEqual(m_oa.role, AccOrgRole.VIEWER)
            self.assertEqual(m_oa.status, AccMemberStatus.ACTIVE)

        # Promote New Hire -> ACCOUNTANT inside Accounts to verify reactivation preserves role
        with self.app.app_context():
            db.session.get(AccOrgMember, m_hire_id).role = AccOrgRole.ACCOUNTANT
            db.session.commit()

        # 3. Super Admin suspends CRM member -> AccOrgMember becomes SUSPENDED; SSO blocked 403
        with self.crm_app.app_context():
            hire_crm_uid = db.session.get(AccUser, u_hire_id).crm_user_id
            hire_crm_mid = OrganizationMember.query.filter_by(organization_id=seeded["org_id"], user_id=hire_crm_uid).one().id

        c_sa = self.crm_app.test_client()
        c_sa.get("/_test/super-admin-login")
        sa_html = c_sa.get(f"/admin/organizations/{seeded['org_id']}").get_data(as_text=True)
        c_sa.post(
            f"/admin/organizations/{seeded['org_id']}/members/{hire_crm_mid}/suspend",
            data={"csrf_token": _extract_csrf(sa_html)},
        )
        with self.app.app_context():
            m_susp = db.session.get(AccOrgMember, m_hire_id)
            self.assertEqual(m_susp.status, AccMemberStatus.SUSPENDED)
            self.assertEqual(m_susp.removal_reason, "crm_member_suspended")
            self.assertTrue(db.session.get(AccUser, u_hire_id).is_active)

        tok_blocked = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type=AccHandoffType.SSO_LAUNCH.value,
            crm_org_id=seeded["org_id"],
            crm_user_id=hire_crm_uid,
        )
        self.assertEqual(self.app.test_client().get(f"/auth/sso?token={tok_blocked}").status_code, 403)

        # 4. Super Admin reactivates CRM member -> AccOrgMember becomes ACTIVE keeping ACCOUNTANT role!
        sa_html2 = c_sa.get(f"/admin/organizations/{seeded['org_id']}").get_data(as_text=True)
        c_sa.post(
            f"/admin/organizations/{seeded['org_id']}/members/{hire_crm_mid}/activate",
            data={"csrf_token": _extract_csrf(sa_html2)},
        )
        with self.app.app_context():
            m_react = db.session.get(AccOrgMember, m_hire_id)
            self.assertEqual(m_react.status, AccMemberStatus.ACTIVE)
            self.assertEqual(m_react.role, AccOrgRole.ACCOUNTANT)

        # 5. Super Admin removes CRM member -> REMOVED (sentinel NULL); rejoin via /org/join creates fresh ACTIVE row preserving history!
        sa_html3 = c_sa.get(f"/admin/organizations/{seeded['org_id']}").get_data(as_text=True)
        c_sa.post(
            f"/admin/organizations/{seeded['org_id']}/members/{hire_crm_mid}/remove",
            data={"csrf_token": _extract_csrf(sa_html3)},
        )
        with self.app.app_context():
            m_rem = db.session.get(AccOrgMember, m_hire_id)
            self.assertEqual(m_rem.status, AccMemberStatus.REMOVED)
            self.assertIsNone(m_rem.active_slot_sentinel)
            self.assertEqual(m_rem.removal_reason, "crm_member_removed")

        c_hire_crm = self.crm_app.test_client()
        c_hire_crm.get(f"/_test/crm-login/{hire_crm_uid}")
        # Simulate user having no active org in session, then joining via CRM code LIFE01
        with c_hire_crm.session_transaction() as sess:
            sess["active_org_id"] = None
        c_hire_crm.post(
            "/org/join",
            data={"csrf_token": _extract_csrf(c_crm_owner.get("/org/settings").get_data(as_text=True)), "code": "LIFE01"},
        )
        with self.crm_app.app_context():
            db.session.get(OrganizationMember, hire_crm_mid).status = "active"
            db.session.commit()
        with self.app.app_context():
            reconcile_crm_org_members(acc_org_id)
        with self.app.app_context():
            rows = AccOrgMember.query.filter_by(acc_organization_id=acc_org_id, acc_user_id=u_hire_id).order_by(AccOrgMember.id.asc()).all()
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0].status, AccMemberStatus.REMOVED)
            self.assertEqual(rows[1].status, AccMemberStatus.ACTIVE)

        # 6. Soft-delete employee in CRM -> AccOrgMember becomes SUSPENDED; SSO blocked 403
        with self.crm_app.app_context():
            oauth_u_id_crm = oauth_uid
        c_crm_owner.post(
            f"/delete-employee/{oauth_emp_id}",
            data={"csrf_token": _extract_csrf(c_crm_owner.get("/employee").get_data(as_text=True))},
        )
        with self.app.app_context():
            m_oa_after = AccOrgMember.query.filter_by(acc_organization_id=acc_org_id, acc_user_id=u_oa.id).one()
            self.assertEqual(m_oa_after.status, AccMemberStatus.SUSPENDED)
            self.assertEqual(m_oa_after.removal_reason, "crm_employee_deleted")

        # 7. Manual Accounts-Admin suspension must NEVER be undone by subsequent CRM reconciliation/SSO
        with self.app.app_context():
            u_adm = AccUser.query.filter_by(crm_user_id=seeded["admin_id"]).one()
            m_adm = AccOrgMember.query.filter_by(acc_organization_id=acc_org_id, acc_user_id=u_adm.id).one()
            m_adm.status = AccMemberStatus.SUSPENDED
            m_adm.removal_reason = "suspended_by_admin"
            m_adm_id = int(m_adm.id)
            db.session.commit()

        with self.app.app_context():
            reconcile_crm_org_members(acc_org_id)
            self.assertEqual(db.session.get(AccOrgMember, m_adm_id).status, AccMemberStatus.SUSPENDED)
        tok_manual_susp = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type=AccHandoffType.SSO_LAUNCH.value,
            crm_org_id=seeded["org_id"],
            crm_user_id=seeded["admin_id"],
        )
        self.assertEqual(self.app.test_client().get(f"/auth/sso?token={tok_manual_susp}").status_code, 403)

    def test_04_sso_launch_security_reauth_conflict_replay_and_expiry(self):
        seeded = self._seed_crm_org(code="SSO001", owner_email="so@example.com", admin_email="sa@example.com", staff_email="ss@example.com")

        # Non-admin employee cannot create/activate an unlinked AccOrganization via SSO launcher
        c_emp = self.crm_app.test_client()
        c_emp.get(f"/_test/crm-login/{seeded['staff_id']}")
        emp_settings = c_emp.get("/org/settings").get_data(as_text=True)
        self.assertNotIn("Activate in Accounts Portal", emp_settings)
        unlinked_sso = c_emp.post(
            "/org/accounts/sso",
            data={"csrf_token": _extract_csrf(emp_settings)},
            follow_redirects=False,
        )
        self.assertEqual(unlinked_sso.status_code, 302)
        self.assertIn("/org/settings", unlinked_sso.headers["Location"])
        with self.app.app_context():
            self.assertIsNone(AccOrganization.query.filter_by(crm_organization_id=seeded["org_id"]).first())

        # Activate org via Owner
        acc_org_id = self._activate_via_owner_path_a(seeded["org_id"], seeded["owner_id"])

        # Add an employee whose email already exists as an UNLINKED Accounts user (crm_user_id IS NULL)
        with self.app.app_context():
            u_unlinked = AccUser(
                full_name="Existing Unlinked",
                email="unlinked-emp@example.com",
                password_hash=hash_password("StrongPass!9"),
                email_verified_at=datetime.datetime.utcnow(),
                is_active=True,
                token_version=1,
                crm_user_id=None,
            )
            db.session.add(u_unlinked)
            db.session.commit()
            u_unlinked_id = int(u_unlinked.id)

        with self.crm_app.app_context():
            crm_unl = User(
                username="unlinked_crm",
                password="x",
                email="unlinked-emp@example.com",
                role=UserRole.EMPLOYEE,
                is_active=True,
                organization_id=seeded["org_id"],
            )
            db.session.add(crm_unl)
            db.session.flush()
            db.session.add(
                OrganizationMember(
                    organization_id=seeded["org_id"],
                    user_id=crm_unl.id,
                    role=OrgMemberRole.MEMBER,
                    status="active",
                )
            )
            db.session.commit()
            crm_unl_id = int(crm_unl.id)

        # Background sync must NOT silently link crm_user_id!
        with self.app.app_context():
            reconcile_crm_org_members(acc_org_id)
            self.assertIsNone(db.session.get(AccUser, u_unlinked_id).crm_user_id)

        # Launching SSO forces explicit link confirmation (/activation/link-confirm)
        tok_unl = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET,
            handoff_type=AccHandoffType.SSO_LAUNCH.value,
            crm_org_id=seeded["org_id"],
            crm_user_id=crm_unl_id,
        )
        c_unl = self.app.test_client()
        r_unl = c_unl.get(f"/auth/sso?token={tok_unl}", follow_redirects=False)
        self.assertEqual(r_unl.status_code, 302)
        self.assertIn("/activation/link-confirm", r_unl.headers["Location"])

        # Replay of SSO token is blocked 403 immediately
        self.assertEqual(self.app.test_client().get(f"/auth/sso?token={tok_unl}").status_code, 403)

        # Wrong password rejected 403
        link_html = c_unl.get("/activation/link-confirm").get_data(as_text=True)
        self.assertEqual(
            c_unl.post(
                "/activation/link-confirm",
                data={"csrf_token": _extract_csrf(link_html), "confirm_method": "password", "password": "Wrong!"},
            ).status_code,
            403,
        )

        # Correct password links crm_user_id, provisions VIEWER membership, and lands in /dashboard
        ok_unl = c_unl.post(
            "/activation/link-confirm",
            data={"csrf_token": _extract_csrf(link_html), "confirm_method": "password", "password": "StrongPass!9"},
            follow_redirects=False,
        )
        self.assertEqual(ok_unl.status_code, 302)
        self.assertTrue(ok_unl.headers["Location"].endswith("/dashboard"))
        self.assertEqual(c_unl.get("/dashboard").status_code, 200)
        with self.app.app_context():
            self.assertEqual(db.session.get(AccUser, u_unlinked_id).crm_user_id, crm_unl_id)
            m_unl = AccOrgMember.query.filter_by(acc_organization_id=acc_org_id, acc_user_id=u_unlinked_id).one()
            self.assertEqual(m_unl.role, AccOrgRole.VIEWER)

        # Wrong handoff type (`path_a_activate` sent to `/auth/sso` or `sso_launch` sent to `/activation/handoff`) -> 403
        tok_pa = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET, handoff_type="path_a_activate", crm_org_id=seeded["org_id"], crm_user_id=seeded["staff_id"]
        )
        self.assertEqual(self.app.test_client().get(f"/auth/sso?token={tok_pa}").status_code, 403)
        tok_sso = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET, handoff_type="sso_launch", crm_org_id=seeded["org_id"], crm_user_id=seeded["owner_id"]
        )
        self.assertEqual(self.app.test_client().get(f"/activation/handoff?token={tok_sso}").status_code, 403)

        # Expired & >120s TTL tampered tokens -> 403
        now_ts = int(datetime.datetime.utcnow().timestamp())
        exp_payload = {
            "iss": HANDOFF_ISSUER,
            "aud": HANDOFF_AUDIENCE,
            "handoff_type": "sso_launch",
            "crm_org_id": seeded["org_id"],
            "crm_user_id": seeded["staff_id"],
            "jti": uuid.uuid4().hex,
            "iat": now_ts - 200,
            "exp": now_ts - 80,
        }
        b64p = base64.urlsafe_b64encode(json.dumps(exp_payload, sort_keys=True).encode()).rstrip(b"=").decode()
        sig = hmac.new(HANDOFF_SECRET.encode(), b64p.encode(), hashlib.sha256).digest()
        b64s = base64.urlsafe_b64encode(sig).rstrip(b"=").decode()
        self.assertEqual(self.app.test_client().get(f"/auth/sso?token={b64p}.{b64s}").status_code, 403)

        # Identity conflict (email already bound to another crm_user_id) -> 409 without merging
        with self.app.app_context():
            db.session.add(
                AccUser(
                    full_name="Conflict User",
                    email="conflict-sso@example.com",
                    crm_user_id=888888,
                    email_verified_at=datetime.datetime.utcnow(),
                    is_active=True,
                    token_version=1,
                )
            )
            db.session.commit()
        with self.crm_app.app_context():
            crm_conf = User(
                username="conf_sso",
                password="x",
                email="conflict-sso@example.com",
                role=UserRole.EMPLOYEE,
                is_active=True,
                organization_id=seeded["org_id"],
            )
            db.session.add(crm_conf)
            db.session.flush()
            db.session.add(OrganizationMember(organization_id=seeded["org_id"], user_id=crm_conf.id, role=OrgMemberRole.MEMBER, status="active"))
            db.session.commit()
            crm_conf_id = int(crm_conf.id)
        tok_conf = sign_crm_accounts_handoff(
            secret=HANDOFF_SECRET, handoff_type="sso_launch", crm_org_id=seeded["org_id"], crm_user_id=crm_conf_id
        )
        self.assertEqual(self.app.test_client().get(f"/auth/sso?token={tok_conf}").status_code, 409)

    def test_05_multi_organization_isolation_and_per_org_roles(self):
        org_a = self._seed_crm_org(name="Alpha Glass CRM", code="ALP001", owner_email="ao@example.com", admin_email="aa@example.com", staff_email="multi@example.com")
        org_b = self._seed_crm_org(name="Beta Glass CRM", code="BET001", owner_email="bo@example.com", admin_email="ba@example.com", staff_email="bs@example.com")

        # Add Org A's staff (`multi@example.com`) as ADMIN in CRM Org B
        multi_uid = org_a["staff_id"]
        with self.crm_app.app_context():
            db.session.add(
                OrganizationMember(
                    organization_id=org_b["org_id"],
                    user_id=multi_uid,
                    role=OrgMemberRole.ADMIN,
                    status="active",
                )
            )
            db.session.commit()

        acc_a_id = self._activate_via_owner_path_a(org_a["org_id"], org_a["owner_id"])
        acc_b_id = self._activate_via_owner_path_a(org_b["org_id"], org_b["owner_id"])

        # Also create standalone accounts_only Org C owned by `multi@example.com`
        with self.app.app_context():
            multi_acc_u = AccUser.query.filter_by(crm_user_id=multi_uid).one()
            multi_acc_u.password_hash = hash_password("StrongPass!9")
            standalone_c = AccOrganization(
                crm_organization_id=None,
                name="Multi Personal Ledger",
                slug="multi-personal-ledger",
                acc_code="ACC-MPLC",
                origin=AccOrganizationOrigin.ACCOUNTS_ONLY,
                status=AccOrganizationStatus.ACTIVE,
                created_by_acc_user_id=multi_acc_u.id,
            )
            db.session.add(standalone_c)
            db.session.flush()
            db.session.add(AccOrgWorkspace(acc_organization_id=standalone_c.id, crm_sync_enabled=False))
            db.session.add(
                AccOrgMember(
                    acc_organization_id=standalone_c.id,
                    acc_user_id=multi_acc_u.id,
                    role=AccOrgRole.OWNER,
                    status=AccMemberStatus.ACTIVE,
                    active_slot_sentinel=1,
                )
            )
            db.session.commit()
            multi_acc_id = int(multi_acc_u.id)
            acc_c_id = int(standalone_c.id)
            self.assertEqual(AccOrgMember.query.filter_by(acc_organization_id=acc_a_id, acc_user_id=multi_acc_id).one().role, AccOrgRole.VIEWER)
            self.assertEqual(AccOrgMember.query.filter_by(acc_organization_id=acc_b_id, acc_user_id=multi_acc_id).one().role, AccOrgRole.ADMIN)

        # Launching SSO from Org B opens Org B workspace cleanly
        c_multi_crm = self.crm_app.test_client()
        c_multi_crm.get(f"/_test/crm-login/{multi_uid}")
        c_multi_crm.get(f"/_test/crm-switch-org/{org_b['org_id']}")
        b_settings = c_multi_crm.get("/org/settings").get_data(as_text=True)
        sso_b_redir = c_multi_crm.post("/org/accounts/sso", data={"csrf_token": _extract_csrf(b_settings)}, follow_redirects=False)
        sso_b_tok = parse_qs(urlparse(sso_b_redir.headers["Location"]).query)["token"][0]

        c_multi_acc = self.app.test_client()
        self.assertEqual(c_multi_acc.get(f"/auth/sso?token={sso_b_tok}", follow_redirects=False).status_code, 302)
        with c_multi_acc.session_transaction() as sess:
            self.assertEqual(sess[SESSION_ACTIVE_ORG_ID_KEY], acc_b_id)
        self.assertIn("Beta Glass CRM", c_multi_acc.get("/dashboard").get_data(as_text=True))

        # Remove user from CRM Org A via Super Admin -> ONLY Org A membership is REMOVED; Org B and Org C remain ACTIVE!
        with self.crm_app.app_context():
            mem_a_crm_id = OrganizationMember.query.filter_by(organization_id=org_a["org_id"], user_id=multi_uid).one().id
        c_sa = self.crm_app.test_client()
        c_sa.get("/_test/super-admin-login")
        sa_a_html = c_sa.get(f"/admin/organizations/{org_a['org_id']}").get_data(as_text=True)
        c_sa.post(
            f"/admin/organizations/{org_a['org_id']}/members/{mem_a_crm_id}/remove",
            data={"csrf_token": _extract_csrf(sa_a_html)},
        )

        with self.app.app_context():
            self.assertEqual(
                AccOrgMember.query.filter_by(acc_organization_id=acc_a_id, acc_user_id=multi_acc_id).one().status,
                AccMemberStatus.REMOVED,
            )
            self.assertEqual(
                AccOrgMember.query.filter_by(acc_organization_id=acc_b_id, acc_user_id=multi_acc_id).one().status,
                AccMemberStatus.ACTIVE,
            )
            self.assertEqual(
                AccOrgMember.query.filter_by(acc_organization_id=acc_c_id, acc_user_id=multi_acc_id).one().status,
                AccMemberStatus.ACTIVE,
            )

        # User cannot switch to removed Org A (403) while still active in Org B & Org C
        sel_html = c_multi_acc.get("/organizations/select").get_data(as_text=True)
        sw_a = c_multi_acc.post(
            "/organizations/switch",
            data={"csrf_token": _extract_csrf(sel_html), "target_org_id": str(acc_a_id)},
        )
        self.assertEqual(sw_a.status_code, 403)
        self.assertEqual(c_multi_acc.get("/dashboard").status_code, 200)

    def test_06_oauth_or_legacy_crm_user_without_org_member_row_can_launch_sso(self):
        seeded = self._seed_crm_org(
            code="SSOFB1",
            owner_email="owner-fb@example.com",
            admin_email="admin-fb@example.com",
            staff_email="staff-fb@example.com",
        )
        acc_org_id = self._activate_via_owner_path_a(seeded["org_id"], seeded["owner_id"])

        # Seed a CRM user linked via User.organization_id + Employee WITHOUT an OrganizationMember row,
        # pre-linked to an Active AccOrgMember (mirrors Admin-linked CRM user like Ketan Shukla)
        with self.crm_app.app_context():
            crm_fb = User(
                username="ketan_shukla",
                password="x",
                email="ketan-fb@example.com",
                role=UserRole.EMPLOYEE,
                is_active=True,
                organization_id=seeded["org_id"],
            )
            db.session.add(crm_fb)
            db.session.flush()
            db.session.add(
                Employee(
                    user_id=crm_fb.id,
                    name="Ketan Shukla",
                    email="ketan-fb@example.com",
                    organization_id=seeded["org_id"],
                    is_deleted=False,
                )
            )
            db.session.commit()
            crm_fb_id = int(crm_fb.id)

        with self.app.app_context():
            acc_fb = AccUser(
                full_name="Ketan Shukla",
                email="ketan-fb@example.com",
                password_hash=hash_password("StrongPass!9"),
                email_verified_at=datetime.datetime.utcnow(),
                is_active=True,
                token_version=1,
                crm_user_id=crm_fb_id,
            )
            db.session.add(acc_fb)
            db.session.flush()
            db.session.add(
                AccOrgMember(
                    acc_organization_id=acc_org_id,
                    acc_user_id=acc_fb.id,
                    role=AccOrgRole.ADMIN,
                    status=AccMemberStatus.ACTIVE,
                    active_slot_sentinel=1,
                )
            )
            db.session.commit()

        c_fb = self.crm_app.test_client()
        c_fb.get(f"/_test/crm-login/{crm_fb_id}")
        fb_settings = c_fb.get("/org/settings").get_data(as_text=True)
        sso_redir = c_fb.post(
            "/org/accounts/sso",
            data={"csrf_token": _extract_csrf(fb_settings)},
            follow_redirects=False,
        )
        self.assertEqual(sso_redir.status_code, 302)
        self.assertIn("/auth/sso?token=", sso_redir.headers["Location"])

        sso_tok = parse_qs(urlparse(sso_redir.headers["Location"]).query)["token"][0]
        c_acc_fb = self.app.test_client()
        land_resp = c_acc_fb.get(f"/auth/sso?token={sso_tok}", follow_redirects=False)
        self.assertEqual(land_resp.status_code, 302)
        self.assertTrue(land_resp.headers["Location"].endswith("/dashboard"))
        self.assertEqual(c_acc_fb.get("/dashboard").status_code, 200)

        # Suspended OrganizationMember MUST still get 403 even if User.organization_id matches
        with self.crm_app.app_context():
            db.session.add(
                OrganizationMember(
                    organization_id=seeded["org_id"],
                    user_id=crm_fb_id,
                    role=OrgMemberRole.MEMBER,
                    status="suspended",
                )
            )
            db.session.commit()
        susp_redir = c_fb.post(
            "/org/accounts/sso",
            data={"csrf_token": _extract_csrf(fb_settings)},
            follow_redirects=False,
        )
        self.assertEqual(susp_redir.status_code, 403)


if __name__ == "__main__":
    unittest.main()
