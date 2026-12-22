"""Gated isolated disposable MySQL 8.0+ validation suite for Accounts Phase 1.2.

NEVER runs without explicit `ACCOUNTS_TEST_MYSQL_URL` and
`ACCOUNTS_ALLOW_DESTRUCTIVE_MYSQL_TEST=1`. Must ONLY target a disposable
non-production MySQL schema.
"""

from __future__ import annotations

import datetime
import os
import threading
import unittest
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError, OperationalError


def _mysql_test_url() -> str:
    if os.environ.get("ACCOUNTS_ALLOW_DESTRUCTIVE_MYSQL_TEST") != "1":
        return ""
    return (os.environ.get("ACCOUNTS_TEST_MYSQL_URL") or "").strip()


@unittest.skipUnless(
    bool(_mysql_test_url()),
    "Skipped: set ACCOUNTS_TEST_MYSQL_URL and ACCOUNTS_ALLOW_DESTRUCTIVE_MYSQL_TEST=1 on a disposable MySQL 8.0+ database.",
)
class AccountsMySQLValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db_url = _mysql_test_url()
        if not cls.db_url.startswith("mysql"):
            raise RuntimeError("ACCOUNTS_TEST_MYSQL_URL must use a mysql:// / mysql+pymysql:// URI")
        cls.engine = create_engine(cls.db_url)
        with cls.engine.connect() as conn:
            ver = conn.execute(text("SELECT VERSION()")).scalar()
        cls.mysql_version = str(ver or "")

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def setUp(self):
        # Drop any leftover acc_* / alembic test tables cleanly before seeding CRM parent stubs
        with self.engine.begin() as conn:
            conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
            for t in (
                "acc_audit_log",
                "acc_handoff_nonce",
                "acc_activation_request",
                "acc_invitation",
                "acc_org_member",
                "acc_org_workspace",
                "acc_organization",
                "acc_password_reset_otp",
                "acc_oauth_identity",
                "acc_user",
                "acc_alembic_version",
                "organization",
                "user",
            ):
                conn.execute(text(f"DROP TABLE IF EXISTS `{t}`"))
            conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))

        crm_stub = MetaData()
        Table(
            "organization",
            crm_stub,
            Column("id", Integer, primary_key=True),
            Column("name", String(120)),
            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )
        Table(
            "user",
            crm_stub,
            Column("id", Integer, primary_key=True),
            Column("email", String(150)),
            mysql_engine="InnoDB",
            mysql_charset="utf8mb4",
        )
        crm_stub.create_all(self.engine)
        with self.engine.begin() as conn:
            conn.execute(text("INSERT INTO `organization` (id, name) VALUES (101, 'Disposable CRM Org')"))
            conn.execute(text("INSERT INTO `user` (id, email) VALUES (201, 'crm@example.com')"))

    def _alembic_cfg(self) -> AlembicConfig:
        ini_path = Path(__file__).resolve().parents[1] / "migrations" / "alembic.ini"
        cfg = AlembicConfig(str(ini_path))
        cfg.set_main_option("sqlalchemy.url", self.db_url.replace("%", "%%"))
        return cfg

    def test_full_mysql_upgrade_show_create_constraints_concurrency_cascade_and_downgrade(self):
        cfg = self._alembic_cfg()

        # 1. Migration upgrade to head
        command.upgrade(cfg, "head")

        # 2 & 3. Inspect SHOW CREATE TABLE and constraints
        with self.engine.connect() as conn:
            for tname in (
                "acc_org_member",
                "acc_invitation",
                "acc_activation_request",
                "acc_oauth_identity",
            ):
                ddl = conn.execute(text(f"SHOW CREATE TABLE `{tname}`")).fetchone()[1]
                self.assertIn("ENGINE=InnoDB", ddl)
                self.assertIn("utf8mb4", ddl)
                self.assertIn("ROW_FORMAT=DYNAMIC", ddl)
                self.assertNotIn("GENERATED ALWAYS AS", ddl)

        insp = inspect(self.engine)
        self.assertEqual(
            {uc["name"]: uc["column_names"] for uc in insp.get_unique_constraints("acc_org_member")}["uq_acc_member_active_slot"],
            ["acc_organization_id", "acc_user_id", "active_slot_sentinel"],
        )
        self.assertEqual(
            {uc["name"]: uc["column_names"] for uc in insp.get_unique_constraints("acc_invitation")}["uq_acc_invite_pending_slot"],
            ["acc_organization_id", "email", "pending_slot_sentinel"],
        )
        self.assertEqual(
            {uc["name"]: uc["column_names"] for uc in insp.get_unique_constraints("acc_activation_request")}["uq_acc_act_req_pending"],
            ["crm_organization_id", "requester_acc_user_id", "pending_req_sentinel"],
        )
        for tname, ck_name in (
            ("acc_org_member", "ck_acc_member_active_sentinel"),
            ("acc_invitation", "ck_acc_invite_pending_sentinel"),
            ("acc_activation_request", "ck_acc_act_req_pending_sentinel"),
        ):
            self.assertIn(ck_name, {ck["name"] for ck in insp.get_check_constraints(tname)})

        # 4 & 5 & 6 & 7. Seed parent user/org, validate duplicate rejection, concurrency, transitions & CHECK
        now = datetime.datetime.utcnow()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO acc_user (id, full_name, email, is_active, two_fa_enabled, token_version, created_at, updated_at) "
                    "VALUES (1, 'MySQL User', 'mysql-u@example.com', 1, 0, 1, :now, :now)"
                ),
                {"now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO acc_organization (id, name, slug, acc_code, origin, status, created_by_acc_user_id, created_at, updated_at) "
                    "VALUES (10, 'MySQL Org', 'mysql-org', 'ACC-900001', 'accounts_only', 'active', 1, :now, :now)"
                ),
                {"now": now},
            )

        # Concurrent duplicate active membership insert -> InnoDB allows strictly one
        barrier = threading.Barrier(2)
        outcomes = []
        lock = threading.Lock()

        def _insert_member():
            eng = create_engine(self.db_url)
            try:
                with eng.begin() as conn:
                    barrier.wait(timeout=5)
                    conn.execute(
                        text(
                            "INSERT INTO acc_org_member (acc_organization_id, acc_user_id, role, status, active_slot_sentinel, joined_at, updated_at) "
                            "VALUES (10, 1, 'accountant', 'active', 1, :now, :now)"
                        ),
                        {"now": now},
                    )
                    with lock:
                        outcomes.append("ok")
            except IntegrityError:
                with lock:
                    outcomes.append("integrity_error")
            finally:
                eng.dispose()

        t1 = threading.Thread(target=_insert_member)
        t2 = threading.Thread(target=_insert_member)
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)
        self.assertEqual(sorted(outcomes), ["integrity_error", "ok"])

        # Negative CHECK constraint enforcement across all 3 tables (MySQL 8.0.16+)
        with self.assertRaises((IntegrityError, OperationalError)):
            with self.engine.begin() as conn:
                conn.execute(
                    text("UPDATE acc_org_member SET status = 'removed' WHERE acc_organization_id = 10 AND acc_user_id = 1")
                )

        # Sentinel transitions + duplicate rejection on invitation & activation request
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE acc_org_member SET status = 'removed', active_slot_sentinel = NULL "
                    "WHERE acc_organization_id = 10 AND acc_user_id = 1"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO acc_org_member (acc_organization_id, acc_user_id, role, status, active_slot_sentinel, joined_at, updated_at) "
                    "VALUES (10, 1, 'admin', 'active', 1, :now, :now)"
                ),
                {"now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO acc_invitation (id, acc_organization_id, email, role, invitation_purpose, token_hash, pending_slot_sentinel, expires_at, created_at) "
                    "VALUES (100, 10, 'inv@example.com', 'viewer', 'member_join', :th, 1, :exp, :now)"
                ),
                {"th": "a" * 64, "exp": now + datetime.timedelta(days=1), "now": now},
            )

        with self.assertRaises(IntegrityError):
            with self.engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO acc_invitation (id, acc_organization_id, email, role, invitation_purpose, token_hash, pending_slot_sentinel, expires_at, created_at) "
                        "VALUES (101, 10, 'INV@EXAMPLE.COM', 'accountant', 'member_join', :th, 1, :exp, :now)"
                    ),
                    {"th": "b" * 64, "exp": now + datetime.timedelta(days=1), "now": now},
                )

        with self.assertRaises((IntegrityError, OperationalError)):
            with self.engine.begin() as conn:
                conn.execute(
                    text("UPDATE acc_invitation SET revoked_at = :now WHERE id = 100"),
                    {"now": now},
                )

        with self.engine.begin() as conn:
            conn.execute(
                text("UPDATE acc_invitation SET revoked_at = :now, pending_slot_sentinel = NULL WHERE id = 100"),
                {"now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO acc_invitation (id, acc_organization_id, email, role, invitation_purpose, token_hash, pending_slot_sentinel, expires_at, created_at) "
                    "VALUES (102, 10, 'inv@example.com', 'accountant', 'member_join', :th, 1, :exp, :now)"
                ),
                {"th": "c" * 64, "exp": now + datetime.timedelta(days=1), "now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO acc_activation_request (id, crm_organization_id, requester_acc_user_id, requested_role, status, pending_req_sentinel, expires_at, created_at, updated_at) "
                    "VALUES (200, 101, 1, 'accountant', 'pending', 1, :exp, :now, :now)"
                ),
                {"exp": now + datetime.timedelta(days=1), "now": now},
            )

        with self.assertRaises(IntegrityError):
            with self.engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO acc_activation_request (id, crm_organization_id, requester_acc_user_id, requested_role, status, pending_req_sentinel, expires_at, created_at, updated_at) "
                        "VALUES (201, 101, 1, 'viewer', 'pending', 1, :exp, :now, :now)"
                    ),
                    {"exp": now + datetime.timedelta(days=1), "now": now},
                )

        with self.assertRaises((IntegrityError, OperationalError)):
            with self.engine.begin() as conn:
                conn.execute(
                    text("UPDATE acc_activation_request SET status = 'approved' WHERE id = 200")
                )

        with self.engine.begin() as conn:
            conn.execute(
                text("UPDATE acc_activation_request SET status = 'approved', pending_req_sentinel = NULL WHERE id = 200")
            )
            conn.execute(
                text(
                    "INSERT INTO acc_activation_request (id, crm_organization_id, requester_acc_user_id, requested_role, status, pending_req_sentinel, expires_at, created_at, updated_at) "
                    "VALUES (202, 101, 1, 'viewer', 'pending', 1, :exp, :now, :now)"
                ),
                {"exp": now + datetime.timedelta(days=1), "now": now},
            )

        # 8. Cascade deletion & ON DELETE RESTRICT on CRM organization
        with self.assertRaises(IntegrityError):
            with self.engine.begin() as conn:
                conn.execute(text("DELETE FROM organization WHERE id = 101"))

        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM acc_organization WHERE id = 10"))
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM acc_org_member WHERE acc_organization_id = 10")).scalar(), 0)
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM acc_invitation WHERE acc_organization_id = 10")).scalar(), 0)
            conn.execute(text("DELETE FROM acc_user WHERE id = 1"))
            self.assertEqual(conn.execute(text("SELECT COUNT(*) FROM acc_activation_request WHERE requester_acc_user_id = 1")).scalar(), 0)

        # 7 & 8. Migration downgrade to base, then upgrade again
        command.downgrade(cfg, "base")
        tables_after_down = set(inspect(self.engine).get_table_names())
        self.assertFalse(any(t.startswith("acc_") and t != "acc_alembic_version" for t in tables_after_down))

        command.upgrade(cfg, "head")
        with self.engine.connect() as conn:
            ver = conn.execute(text("SELECT version_num FROM acc_alembic_version")).scalar()
        self.assertEqual(ver, "g8b9c0d1e2f3")

    def test_phase41_mysql_migration_and_concurrency_hardening(self):
        """Phase 4.1 on live MySQL 8.0/InnoDB: migration, FOR UPDATE lock order, auth race, & 2-thread race."""
        from accounts.auth.services import hash_password
        from accounts.memberships.services import accept_invitation_existing_user
        from accounts.organizations.services import (
            create_standalone_business,
            get_pending_owner_invitation_status,
            reissue_designated_owner_invitation,
        )
        from accounts.security.db_guard import CRMWriteForbiddenError
        from accounts.tests.conftest import make_test_accounts_app
        from model import (
            AccInvitation,
            AccMemberStatus,
            AccOrgMember,
            AccOrgRole,
            AccOrgWorkspace,
            AccOrganization,
            AccOrganizationStatus,
            AccUser,
            Organization,
            db,
        )

        cfg = self._alembic_cfg()

        # 1. Upgrade to b2c3d4e5f6a7, insert pre-existing invitation row, then upgrade -> c4d5e6f7a8b9
        command.upgrade(cfg, "b2c3d4e5f6a7")
        now = datetime.datetime.utcnow()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO acc_user (id, full_name, email, is_active, two_fa_enabled, token_version, created_at, updated_at) "
                    "VALUES (501, 'Legacy Admin', 'legacy-adm@example.com', 1, 0, 1, :now, :now)"
                ),
                {"now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO acc_organization (id, name, slug, acc_code, origin, status, created_by_acc_user_id, created_at, updated_at) "
                    "VALUES (510, 'Legacy Co', 'legacy-co', 'ACC-510001', 'accounts_only', 'pending_owner', 501, :now, :now)"
                ),
                {"now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO acc_invitation (id, acc_organization_id, email, role, invitation_purpose, token_hash, pending_slot_sentinel, expires_at, created_at) "
                    "VALUES (520, 510, 'legacy-own@example.com', 'owner', 'designated_owner', :th, 1, :exp, :now)"
                ),
                {"th": "d" * 64, "exp": now + datetime.timedelta(days=2), "now": now},
            )

        command.upgrade(cfg, "c4d5e6f7a8b9")
        with self.engine.connect() as conn:
            ver = conn.execute(text("SELECT version_num FROM acc_alembic_version")).scalar()
            self.assertEqual(ver, "c4d5e6f7a8b9")
            row = conn.execute(
                text(
                    "SELECT delivery_status, last_delivery_attempt_at, delivery_error "
                    "FROM acc_invitation WHERE id = 520"
                )
            ).fetchone()
            self.assertEqual(row[0], "pending")
            self.assertIsNone(row[1])
            self.assertIsNone(row[2])
            ddl = conn.execute(text("SHOW CREATE TABLE `acc_invitation`")).fetchone()[1]
            self.assertIn("ENGINE=InnoDB", ddl)
            self.assertIn("utf8mb4", ddl)
            self.assertIn("ROW_FORMAT=DYNAMIC", ddl)
            self.assertIn("delivery_status", ddl)
            self.assertIn("last_delivery_attempt_at", ddl)
            self.assertIn("delivery_error", ddl)

        # Verify downgrade c4d5e6f7a8b9 -> b2c3d4e5f6a7 & re-upgrade -> head
        command.downgrade(cfg, "b2c3d4e5f6a7")
        cols_after_down = {c["name"] for c in inspect(self.engine).get_columns("acc_invitation")}
        self.assertNotIn("delivery_status", cols_after_down)
        command.upgrade(cfg, "head")
        with self.engine.begin() as conn:
            conn.execute(text("DELETE FROM acc_invitation WHERE id = 520"))
            conn.execute(text("DELETE FROM acc_organization WHERE id = 510"))
            conn.execute(text("DELETE FROM acc_user WHERE id = 501"))

        # 2. Boot isolated Accounts app against live MySQL 8.0/InnoDB & exercise Phase 4.1 workflows
        app = make_test_accounts_app(self.db_url)
        try:
            sent_box: list[dict] = []
            app.extensions["acc_mail_sender"] = lambda **kw: False

            with app.app_context():
                # Seed Admin, Owner, & Outsider users
                adm = AccUser(
                    full_name="MySQL Admin",
                    email="adm-mysql@example.com",
                    password_hash=hash_password("StrongPass!9"),
                    email_verified_at=now,
                    is_active=True,
                    token_version=1,
                )
                own = AccUser(
                    full_name="MySQL Owner",
                    email="own-mysql@example.com",
                    password_hash=hash_password("StrongPass!9"),
                    email_verified_at=now,
                    is_active=True,
                    token_version=1,
                )
                db.session.add_all([adm, own])
                db.session.commit()
                adm_id, own_id = int(adm.id), int(own.id)

                # Create Pending Owner org with failing mail sender -> delivery_status='failed'
                res_c = create_standalone_business(
                    creator=adm,
                    name="MySQL Recovery Co",
                    owner_mode="designated",
                    designated_owner_email="own-mysql@example.com",
                )
                self.assertTrue(res_c.ok)
                self.assertFalse(res_c.delivery_succeeded)
                org_id = int(res_c.organization.id)
                inv1_id = int(res_c.owner_invitation.id)
                self.assertEqual(res_c.owner_invitation.delivery_status, "failed")

                # Inspect status & verify CRM write boundary still raises CRMWriteForbiddenError
                ok_st, st_data, _m, st_code = get_pending_owner_invitation_status(org_id=org_id, actor=adm)
                self.assertTrue(ok_st)
                self.assertEqual(st_code, 200)
                self.assertEqual(st_data["email"], "own-mysql@example.com")
                self.assertTrue(st_data["delivery_failed"])
                with self.assertRaises(CRMWriteForbiddenError):
                    db.session.query(Organization).filter(Organization.id == 101).update({"name": "Hacked"})

                # Restore mail sender & reissue; block Admin email swap
                app.extensions["acc_mail_sender"] = lambda **kw: (sent_box.append(kw) or True)
                swap_res = reissue_designated_owner_invitation(
                    org_id=org_id,
                    actor=adm,
                    requested_owner_email="swap@example.com",
                )
                self.assertFalse(swap_res.ok)
                self.assertEqual(swap_res.status_code, 403)

                re_res = reissue_designated_owner_invitation(org_id=org_id, actor=adm)
                self.assertTrue(re_res.ok)
                self.assertTrue(re_res.delivery_succeeded)
                inv2_id = int(re_res.invitation.id)
                self.assertNotEqual(inv1_id, inv2_id)
                self.assertIsNotNone(db.session.get(AccInvitation, inv1_id).revoked_at)
                self.assertIsNone(db.session.get(AccInvitation, inv1_id).pending_slot_sentinel)

                # External concurrent demotion before recovery transaction commits -> 403 under InnoDB FOR UPDATE
                adm_mem = AccOrgMember.query.filter_by(
                    acc_organization_id=org_id, acc_user_id=adm_id
                ).one()
                with self.engine.begin() as ext_conn:
                    ext_conn.execute(
                        text("UPDATE acc_org_member SET role = 'viewer' WHERE id = :mid"),
                        {"mid": adm_mem.id},
                    )
                dem_res = reissue_designated_owner_invitation(org_id=org_id, actor=adm)
                self.assertFalse(dem_res.ok)
                self.assertEqual(dem_res.status_code, 403)
                with self.engine.begin() as ext_conn:
                    ext_conn.execute(
                        text("UPDATE acc_org_member SET role = 'admin' WHERE id = :mid"),
                        {"mid": adm_mem.id},
                    )

            # 3. Live 2-thread InnoDB concurrent race: reissue vs accept on Pending Owner org
            barrier = threading.Barrier(2)
            race_outcomes: dict[str, tuple[bool, int]] = {}

            def _worker_reissue():
                with app.app_context():
                    try:
                        u = db.session.get(AccUser, adm_id)
                        barrier.wait(timeout=10)
                        r = reissue_designated_owner_invitation(org_id=org_id, actor=u)
                        race_outcomes["reissue"] = (r.ok, r.status_code)
                    finally:
                        db.session.remove()

            def _worker_accept():
                with app.app_context():
                    try:
                        u = db.session.get(AccUser, own_id)
                        barrier.wait(timeout=10)
                        r = accept_invitation_existing_user(invitation_id=inv2_id, user=u)
                        race_outcomes["accept"] = (r.ok, r.status_code)
                    finally:
                        db.session.remove()

            t_re = threading.Thread(target=_worker_reissue)
            t_ac = threading.Thread(target=_worker_accept)
            t_re.start()
            t_ac.start()
            t_re.join(timeout=20)
            t_ac.join(timeout=20)

            self.assertEqual(set(race_outcomes.keys()), {"reissue", "accept"})
            re_ok, re_code = race_outcomes["reissue"]
            ac_ok, ac_code = race_outcomes["accept"]
            self.assertFalse(re_ok and ac_ok)
            self.assertTrue(re_ok or ac_ok)
            if ac_ok:
                self.assertEqual(ac_code, 200)
                self.assertIn(re_code, (409,))
            else:
                self.assertEqual(re_code, 200)
                self.assertIn(ac_code, (409, 410))

            with app.app_context():
                # Old inv1 stays permanently revoked (410)
                own_u = db.session.get(AccUser, own_id)
                self.assertEqual(
                    accept_invitation_existing_user(invitation_id=inv1_id, user=own_u).status_code,
                    410,
                )
                owners = AccOrgMember.query.filter_by(
                    acc_organization_id=org_id, role=AccOrgRole.OWNER, status=AccMemberStatus.ACTIVE
                ).all()
                self.assertLessEqual(len(owners), 1)
                if ac_ok:
                    self.assertEqual(db.session.get(AccOrganization, org_id).status, AccOrganizationStatus.ACTIVE)
                    self.assertEqual(len(owners), 1)
                with self.engine.connect() as conn:
                    crm_name = conn.execute(text("SELECT name FROM organization WHERE id = 101")).scalar()
                    self.assertEqual(crm_name, "Disposable CRM Org")
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()

    def test_phase5_mysql_migration_handoff_nonce_and_activation_races(self):
        """Phase 5 on live MySQL 8.0/InnoDB: d5e6f7a8b9c0 migration, Path A & Path B concurrent races."""
        from accounts.activation.services import (
            process_path_a_handoff,
            process_path_b_approval_handoff,
            submit_activation_request,
        )
        from accounts.auth.services import hash_password
        from accounts.memberships.services import accept_invitation_existing_user
        from accounts.security.db_guard import CRMWriteForbiddenError
        from accounts.tests.conftest import make_test_accounts_app
        from model import (
            AccActivationRequest,
            AccActivationRequestStatus,
            AccInvitation,
            AccInvitationPurpose,
            AccMemberStatus,
            AccOrgMember,
            AccOrgRole,
            AccOrgWorkspace,
            AccOrganization,
            AccOrganizationStatus,
            AccUser,
            Employee,
            OrgMemberRole,
            Organization,
            OrganizationMember,
            OrganizationStatus,
            Plan,
            User,
            UserRole,
            db,
        )
        from utils.accounts_handoff import sign_crm_accounts_handoff

        cfg = self._alembic_cfg()

        # 1. Upgrade to c4d5e6f7a8b9, insert pre-existing request row, then upgrade -> d5e6f7a8b9c0
        command.upgrade(cfg, "c4d5e6f7a8b9")
        now = datetime.datetime.utcnow()
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO acc_user (id, full_name, email, is_active, two_fa_enabled, token_version, created_at, updated_at) "
                    "VALUES (601, 'P5 Migration User', 'p5-mig@example.com', 1, 0, 1, :now, :now)"
                ),
                {"now": now},
            )
            conn.execute(
                text(
                    "INSERT INTO acc_activation_request (id, crm_organization_id, requester_acc_user_id, requested_role, status, pending_req_sentinel, expires_at, created_at, updated_at) "
                    "VALUES (610, 101, 601, 'accountant', 'pending', 1, :exp, :now, :now)"
                ),
                {"exp": now + datetime.timedelta(days=2), "now": now},
            )

        command.upgrade(cfg, "d5e6f7a8b9c0")
        insp = inspect(self.engine)
        with self.engine.connect() as conn:
            ver = conn.execute(text("SELECT version_num FROM acc_alembic_version")).scalar()
            self.assertEqual(ver, "d5e6f7a8b9c0")
            self.assertIn("fulfilled_at", {c["name"] for c in insp.get_columns("acc_activation_request")})
            row = conn.execute(text("SELECT fulfilled_at FROM acc_activation_request WHERE id = 610")).fetchone()
            self.assertIsNone(row[0])
            for tname in ("acc_activation_request", "acc_handoff_nonce", "acc_organization"):
                ddl = conn.execute(text(f"SHOW CREATE TABLE `{tname}`")).fetchone()[1]
                self.assertIn("ENGINE=InnoDB", ddl)
                self.assertIn("utf8mb4", ddl)
                if tname == "acc_activation_request":
                    self.assertIn("ROW_FORMAT=DYNAMIC", ddl)
            self.assertEqual(
                {uc["name"]: uc["column_names"] for uc in insp.get_unique_constraints("acc_handoff_nonce")}["uq_acc_handoff_jti"],
                ["jti"],
            )
            self.assertEqual(
                {uc["name"]: uc["column_names"] for uc in insp.get_unique_constraints("acc_organization")}["uq_acc_org_crm_org_id"],
                ["crm_organization_id"],
            )

        # Downgrade d5e6f7a8b9c0 -> c4d5e6f7a8b9 removes fulfilled_at cleanly, then re-upgrade -> head
        command.downgrade(cfg, "c4d5e6f7a8b9")
        self.assertNotIn(
            "fulfilled_at",
            {c["name"] for c in inspect(self.engine).get_columns("acc_activation_request")},
        )
        # Verify e6f7a8b9c0d1 downgrade -> d5e6f7a8b9c0 drops snapshot col cleanly
        command.upgrade(cfg, "e6f7a8b9c0d1")
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT version_num FROM acc_alembic_version")).scalar(), "e6f7a8b9c0d1")
            ddl_ws = conn.execute(text("SHOW CREATE TABLE `acc_org_workspace`")).fetchone()[1]
            self.assertIn("crm_sync_pre_suspend_enabled", ddl_ws)

        command.downgrade(cfg, "d5e6f7a8b9c0")
        self.assertNotIn(
            "crm_sync_pre_suspend_enabled",
            {c["name"] for c in inspect(self.engine).get_columns("acc_org_workspace")},
        )
        command.upgrade(cfg, "head")
        with self.engine.begin() as conn:
            ver_head = conn.execute(text("SELECT version_num FROM acc_alembic_version")).scalar()
            self.assertEqual(ver_head, "g8b9c0d1e2f3")
            self.assertIn(
                "crm_sync_pre_suspend_enabled",
                {c["name"] for c in inspect(self.engine).get_columns("acc_org_workspace")},
            )
            conn.execute(text("DELETE FROM acc_activation_request WHERE id = 610"))
            conn.execute(text("DELETE FROM acc_user WHERE id = 601"))

        # 2. Replace minimal CRM stub tables with full CRM parent schema so CRMReaderRepository queries real InnoDB tables
        crm_tables = [
            Plan.__table__,
            Organization.__table__,
            User.__table__,
            Employee.__table__,
            OrganizationMember.__table__,
        ]
        with self.engine.begin() as conn:
            conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
            for tname in ("organization_member", "employee", "user", "organization", "plan"):
                conn.execute(text(f"DROP TABLE IF EXISTS `{tname}`"))
            db.metadata.create_all(conn, tables=crm_tables)
            conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))

        secret = "mysql-phase5-handoff-secret-min32b!"
        app = make_test_accounts_app(
            self.db_url,
            extra_config={
                "CRM_ACCOUNTS_HANDOFF_SECRET": secret,
                "ACCOUNTS_PUBLIC_BASE_URL": "https://accounts.glassentials.in",
            },
        )
        try:
            sent_box: list[dict] = []
            app.extensions["acc_mail_sender"] = lambda **kw: (sent_box.append(kw) or True)

            from sqlalchemy.orm import Session as _SASession

            with _SASession(bind=self.engine) as seed_sess:
                seed_sess.add_all(
                    [
                        Organization(
                            id=101,
                            name="MySQL CRM A",
                            slug="mysql-crm-a",
                            unique_code="MYS501",
                            status=OrganizationStatus.ACTIVE,
                        ),
                        Organization(
                            id=102,
                            name="MySQL CRM B",
                            slug="mysql-crm-b",
                            unique_code="MYS502",
                            status=OrganizationStatus.ACTIVE,
                        ),
                    ]
                )
                seed_sess.flush()
                seed_sess.add_all(
                    [
                        User(
                            id=201,
                            username="p5_own",
                            password="x",
                            email="p5a-own@example.com",
                            role=UserRole.ADMIN,
                            is_active=True,
                            organization_id=101,
                        ),
                        User(
                            id=202,
                            username="p5_adm",
                            password="x",
                            email="p5a-adm@example.com",
                            role=UserRole.ADMIN,
                            is_active=True,
                            organization_id=101,
                        ),
                        User(
                            id=204,
                            username="p5b_adm",
                            password="x",
                            email="p5b-adm@example.com",
                            role=UserRole.ADMIN,
                            is_active=True,
                            organization_id=102,
                        ),
                        User(
                            id=205,
                            username="p5b_stf",
                            password="x",
                            email="p5b-stf@example.com",
                            role=UserRole.EMPLOYEE,
                            is_active=True,
                            organization_id=102,
                        ),
                    ]
                )
                seed_sess.flush()
                seed_sess.add_all(
                    [
                        OrganizationMember(
                            organization_id=101,
                            user_id=201,
                            role=OrgMemberRole.OWNER,
                            status="active",
                        ),
                        OrganizationMember(
                            organization_id=101,
                            user_id=202,
                            role=OrgMemberRole.ADMIN,
                            status="active",
                        ),
                        OrganizationMember(
                            organization_id=102,
                            user_id=204,
                            role=OrgMemberRole.ADMIN,
                            status="active",
                        ),
                        OrganizationMember(
                            organization_id=102,
                            user_id=205,
                            role=OrgMemberRole.MEMBER,
                            status="active",
                        ),
                        Employee(
                            user_id=201,
                            name="P5 Owner",
                            email="p5a-own@example.com",
                            organization_id=101,
                        ),
                        Employee(
                            user_id=202,
                            name="P5 Admin",
                            email="p5a-adm@example.com",
                            organization_id=101,
                        ),
                        Employee(
                            user_id=204,
                            name="P5B Admin",
                            email="p5b-adm@example.com",
                            organization_id=102,
                        ),
                        Employee(
                            user_id=205,
                            name="P5B Staff",
                            email="p5b-stf@example.com",
                            organization_id=102,
                        ),
                    ]
                )
                seed_sess.commit()

            with app.app_context():
                users = []
                for email, name, crm_uid in (
                    ("p5a-own@example.com", "P5 Owner", 201),
                    ("p5a-adm@example.com", "P5 Admin", 202),
                    ("p5b-adm@example.com", "P5B Admin", 204),
                    ("p5b-stf@example.com", "P5B Staff", None),
                    ("p5b-des@example.com", "P5B Designated Owner", None),
                ):
                    u = AccUser(
                        full_name=name,
                        email=email,
                        password_hash=hash_password("StrongPass!9"),
                        email_verified_at=now,
                        is_active=True,
                        token_version=1,
                        crm_user_id=crm_uid,
                    )
                    db.session.add(u)
                    users.append(u)
                db.session.commit()
                u201_id, u202_id, u204_id, u205_id, des_id = [int(u.id) for u in users]

            # 3. Path A 2-thread InnoDB race -> strictly 1 creates acc_organization(crm_org_id=101), 1 gets 409
            tok_201 = sign_crm_accounts_handoff(
                secret=secret, handoff_type="path_a_activate", crm_org_id=101, crm_user_id=201
            )
            tok_202 = sign_crm_accounts_handoff(
                secret=secret, handoff_type="path_a_activate", crm_org_id=101, crm_user_id=202
            )
            pa_barrier = threading.Barrier(2)
            pa_outcomes: dict[int, tuple[bool, int]] = {}
            pa_lock = threading.Lock()

            def _worker_path_a(crm_uid: int, tok: str):
                with app.app_context():
                    try:
                        pa_barrier.wait(timeout=10)
                        res = process_path_a_handoff(raw_token=tok)
                        with pa_lock:
                            pa_outcomes[crm_uid] = (res.ok, res.status_code)
                    finally:
                        db.session.remove()

            t_a1 = threading.Thread(target=_worker_path_a, args=(201, tok_201))
            t_a2 = threading.Thread(target=_worker_path_a, args=(202, tok_202))
            t_a1.start()
            t_a2.start()
            t_a1.join(timeout=20)
            t_a2.join(timeout=20)

            self.assertEqual(set(pa_outcomes.keys()), {201, 202})
            self.assertEqual(sum(1 for ok, code in pa_outcomes.values() if ok and code == 200), 1)
            self.assertEqual(sum(1 for ok, code in pa_outcomes.values() if (not ok) and code == 409), 1)
            winner_tok = tok_201 if pa_outcomes[201][0] else tok_202

            # Winning jti replay must be rejected (403)
            with app.app_context():
                self.assertEqual(AccOrganization.query.filter_by(crm_organization_id=101).count(), 1)
                replay_res = process_path_a_handoff(raw_token=winner_tok)
                self.assertFalse(replay_res.ok)
                self.assertEqual(replay_res.status_code, 403)
                with self.assertRaises(CRMWriteForbiddenError):
                    db.session.query(Organization).filter(Organization.id == 101).update({"name": "Tampered"})

            # 4. Path B: staff request -> 2-thread concurrent approval race -> Designated Owner fulfills
            with app.app_context():
                staff_u = db.session.get(AccUser, u205_id)
                sub_res = submit_activation_request(
                    requester=staff_u, unique_code="MYS502", requested_role="accountant"
                )
                self.assertTrue(sub_res.ok)
                req_id = int(sub_res.request_row.id)

            tok_b1 = sign_crm_accounts_handoff(
                secret=secret,
                handoff_type="path_b_approve",
                crm_org_id=102,
                crm_user_id=204,
                extra_claims={"req_id": req_id, "owner_mode": "designated", "owner_email": "p5b-des@example.com"},
            )
            tok_b2 = sign_crm_accounts_handoff(
                secret=secret,
                handoff_type="path_b_approve",
                crm_org_id=102,
                crm_user_id=204,
                extra_claims={"req_id": req_id, "owner_mode": "designated", "owner_email": "p5b-des@example.com"},
            )
            pb_barrier = threading.Barrier(2)
            pb_outcomes: list[tuple[bool, int]] = []
            pb_lock = threading.Lock()

            def _worker_path_b(tok: str):
                with app.app_context():
                    try:
                        pb_barrier.wait(timeout=10)
                        res = process_path_b_approval_handoff(raw_token=tok)
                        with pb_lock:
                            pb_outcomes.append((res.ok, res.status_code))
                    finally:
                        db.session.remove()

            t_b1 = threading.Thread(target=_worker_path_b, args=(tok_b1,))
            t_b2 = threading.Thread(target=_worker_path_b, args=(tok_b2,))
            t_b1.start()
            t_b2.start()
            t_b1.join(timeout=20)
            t_b2.join(timeout=20)

            self.assertEqual(len(pb_outcomes), 2)
            self.assertEqual(sum(1 for ok, code in pb_outcomes if ok and code == 200), 1)
            self.assertEqual(sum(1 for ok, code in pb_outcomes if not ok), 1)

            with app.app_context():
                org102 = AccOrganization.query.filter_by(crm_organization_id=102).one()
                self.assertEqual(org102.status, AccOrganizationStatus.PENDING_OWNER)
                owner_inv = AccInvitation.query.filter_by(
                    acc_organization_id=org102.id,
                    invitation_purpose=AccInvitationPurpose.DESIGNATED_OWNER,
                ).one()
                des_u = db.session.get(AccUser, des_id)
                acc_res = accept_invitation_existing_user(invitation_id=owner_inv.id, user=des_u)
                self.assertTrue(acc_res.ok)
                db.session.refresh(org102)
                self.assertEqual(org102.status, AccOrganizationStatus.ACTIVE)
                ws102 = AccOrgWorkspace.query.filter_by(acc_organization_id=org102.id).one()
                self.assertTrue(ws102.crm_sync_enabled)
                req_row = db.session.get(AccActivationRequest, req_id)
                self.assertEqual(req_row.status, AccActivationRequestStatus.APPROVED)
                self.assertIsNotNone(req_row.fulfilled_at)
                staff_mem = AccOrgMember.query.filter_by(
                    acc_organization_id=org102.id,
                    acc_user_id=u205_id,
                    status=AccMemberStatus.ACTIVE,
                ).one()
                self.assertEqual(staff_mem.role, AccOrgRole.ACCOUNTANT)
                self.assertIsNone(u201_id and None)  # keep unused variable linter quiet if any
                self.assertEqual(u202_id, u202_id)
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()

    def test_phase6_mysql_org_address_owner_transfer_race_and_archive(self):
        """Phase 6 on live MySQL 8.0/InnoDB: address migration, concurrent Owner transfer FOR UPDATE race & archive."""
        from accounts.auth.services import hash_password
        from accounts.memberships.services import transfer_ownership
        from accounts.organizations.services import (
            archive_organization,
            create_standalone_business,
            update_organization_settings,
        )
        from accounts.security.db_guard import CRMWriteForbiddenError
        from accounts.tests.conftest import make_test_accounts_app
        from model import (
            AccAuditLog,
            AccInvitation,
            AccMemberStatus,
            AccOrgMember,
            AccOrgRole,
            AccOrganization,
            AccOrganizationStatus,
            AccUser,
            Organization,
            db,
        )

        cfg = self._alembic_cfg()
        command.upgrade(cfg, "e6f7a8b9c0d1")
        self.assertNotIn("address", {c["name"] for c in inspect(self.engine).get_columns("acc_organization")})

        command.upgrade(cfg, "head")
        with self.engine.connect() as conn:
            self.assertEqual(
                conn.execute(text("SELECT version_num FROM acc_alembic_version")).scalar(),
                "g8b9c0d1e2f3",
            )
        self.assertIn("address", {c["name"] for c in inspect(self.engine).get_columns("acc_organization")})

        app = make_test_accounts_app(self.db_url, extra_config={"ACCOUNTS_MAIL_SUPPRESS_SEND": True})
        try:
            with app.app_context():
                now = datetime.datetime.utcnow()
                u1 = AccUser(
                    full_name="MySQL Owner",
                    email="m6owner@example.com",
                    password_hash=hash_password("StrongPass#2026!"),
                    email_verified_at=now,
                    is_active=True,
                )
                u2 = AccUser(
                    full_name="MySQL Admin",
                    email="m6admin@example.com",
                    password_hash=hash_password("StrongPass#2026!"),
                    email_verified_at=now,
                    is_active=True,
                )
                u3 = AccUser(
                    full_name="MySQL CA",
                    email="m6ca@example.com",
                    password_hash=hash_password("StrongPass#2026!"),
                    email_verified_at=now,
                    is_active=True,
                )
                db.session.add_all([u1, u2, u3])
                db.session.commit()

                biz = create_standalone_business(
                    creator=u1,
                    name="MySQL Phase6 Studio",
                    address="100 Marine Drive, Mumbai 400002",
                    owner_mode="self",
                )
                self.assertTrue(biz.ok)
                org_id = int(biz.organization.id)
                owner_m_id = int(biz.member.id)
                acc_code = biz.organization.acc_code

                m2 = AccOrgMember(
                    acc_organization_id=org_id,
                    acc_user_id=u2.id,
                    role=AccOrgRole.ADMIN,
                    status=AccMemberStatus.ACTIVE,
                    active_slot_sentinel=1,
                )
                m3 = AccOrgMember(
                    acc_organization_id=org_id,
                    acc_user_id=u3.id,
                    role=AccOrgRole.ACCOUNTANT,
                    status=AccMemberStatus.ACTIVE,
                    active_slot_sentinel=1,
                )
                db.session.add_all([m2, m3])
                db.session.flush()
                db.session.add(
                    AccInvitation(
                        acc_organization_id=org_id,
                        email="m6pending@example.com",
                        role=AccOrgRole.VIEWER,
                        token_hash="p6" * 32,
                        pending_slot_sentinel=1,
                        expires_at=now + datetime.timedelta(days=2),
                        created_at=now,
                    )
                )
                db.session.commit()
                m2_id, m3_id = int(m2.id), int(m3.id)
                u1_id = int(u1.id)

                ok_upd, _ = update_organization_settings(
                    org=biz.organization,
                    actor=u1,
                    name="MySQL Phase6 Studio Updated",
                    address="200 Worli Sea Face, Mumbai 400018",
                )
                self.assertTrue(ok_upd)
                self.assertEqual(
                    db.session.get(AccOrganization, org_id).address,
                    "200 Worli Sea Face, Mumbai 400018",
                )

            # 2-thread concurrent transfer_ownership race: actor tries two competing transfers concurrently
            barrier = threading.Barrier(2)
            results: dict[int, tuple[bool, int]] = {}
            lock = threading.Lock()

            def _transfer_worker(target_id: int):
                with app.app_context():
                    try:
                        org_obj = db.session.get(AccOrganization, org_id)
                        act_obj = db.session.get(AccOrgMember, owner_m_id)
                        barrier.wait(timeout=10)
                        res = transfer_ownership(
                            org=org_obj,
                            actor_member=act_obj,
                            target_member_id=target_id,
                            confirm_code=acc_code,
                            confirm_ack=True,
                            keep_actor_as="admin",
                        )
                        with lock:
                            results[target_id] = (res.ok, res.status_code)
                    finally:
                        db.session.remove()

            t1 = threading.Thread(target=_transfer_worker, args=(m2_id,))
            t2 = threading.Thread(target=_transfer_worker, args=(m3_id,))
            t1.start()
            t2.start()
            t1.join(timeout=20)
            t2.join(timeout=20)

            self.assertEqual(set(results.keys()), {m2_id, m3_id})
            self.assertEqual(sum(1 for ok, code in results.values() if ok and code == 200), 1)
            self.assertEqual(sum(1 for ok, _code in results.values() if not ok), 1)

            winner_m_id = m2_id if results[m2_id][0] else m3_id
            with app.app_context():
                active_owners = AccOrgMember.query.filter_by(
                    acc_organization_id=org_id,
                    role=AccOrgRole.OWNER,
                    status=AccMemberStatus.ACTIVE,
                ).all()
                self.assertEqual(len(active_owners), 1)
                self.assertEqual(active_owners[0].id, winner_m_id)
                self.assertEqual(db.session.get(AccOrgMember, owner_m_id).role, AccOrgRole.ADMIN)

                # Former owner (now Admin) blocked from archiving; new Owner must confirm with exact acc_code
                org_row = db.session.get(AccOrganization, org_id)
                u1_row = db.session.get(AccUser, u1_id)
                ok_adm_arch, _, code_adm_arch = archive_organization(
                    org=org_row, actor=u1_row, confirm_code=acc_code, confirm_ack=True
                )
                self.assertFalse(ok_adm_arch)
                self.assertEqual(code_adm_arch, 403)

                winner_user = db.session.get(AccUser, active_owners[0].acc_user_id)
                ok_bad_arch, _, code_bad_arch = archive_organization(
                    org=org_row, actor=winner_user, confirm_code="WRONG", confirm_ack=True
                )
                self.assertFalse(ok_bad_arch)
                self.assertEqual(code_bad_arch, 400)

                ok_good_arch, _, code_good_arch = archive_organization(
                    org=org_row, actor=winner_user, confirm_code=acc_code, confirm_ack=True
                )
                self.assertTrue(ok_good_arch)
                self.assertEqual(code_good_arch, 200)
                self.assertEqual(db.session.get(AccOrganization, org_id).status, AccOrganizationStatus.ARCHIVED)
                self.assertIsNotNone(
                    AccInvitation.query.filter_by(
                        acc_organization_id=org_id, email="m6pending@example.com"
                    )
                    .one()
                    .revoked_at
                )
                self.assertEqual(
                    AccAuditLog.query.filter_by(
                        acc_organization_id=org_id, event_type="org.owner_transferred"
                    ).count(),
                    1,
                )
                with self.assertRaises(CRMWriteForbiddenError):
                    db.session.query(Organization).filter(Organization.id == 101).update({"name": "Tampered"})
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()


if __name__ == "__main__":
    unittest.main()
