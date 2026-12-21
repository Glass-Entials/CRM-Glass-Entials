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
        self.assertEqual(ver, "c4d5e6f7a8b9")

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


if __name__ == "__main__":
    unittest.main()
