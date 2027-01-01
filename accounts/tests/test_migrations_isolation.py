import ast
import tempfile
import unittest
from pathlib import Path

from alembic import command
from alembic.autogenerate import produce_migrations
from alembic.config import Config as AlembicConfig
from alembic.migration import MigrationContext
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, inspect, text

from accounts.migrations.env import acc_include_object
from accounts.security.audit import AuditLogImmutableError
from accounts.tests.conftest import make_test_accounts_app
from model import db


def _load_crm_include_object():
    """Extract `crm_include_object` directly from CRM migrations/env.py without running module-level current_app."""
    env_path = Path(__file__).resolve().parents[2] / "migrations" / "env.py"
    source = env_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(env_path))
    func_node = next(
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "crm_include_object"
    )
    ns = {}
    exec(compile(ast.Module(body=[func_node], type_ignores=[]), str(env_path), "exec"), ns)
    return ns["crm_include_object"]


class AccountsMigrationsIsolationTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "isolated_migration_test.db"
        self.db_url = f"sqlite:///{self.db_path.as_posix()}"
        self.engine = create_engine(self.db_url)

        # Seed parent CRM tables and CRM alembic_version cleanly inside ephemeral DB.
        crm_only_meta = MetaData()
        for tname in ("organization", "user", "customer", "vendor", "invoice"):
            Table(
                tname,
                crm_only_meta,
                Column("id", Integer, primary_key=True),
                Column("name", String(100)),
            )
        Table(
            "alembic_version",
            crm_only_meta,
            Column("version_num", String(32), primary_key=True),
        )
        crm_only_meta.create_all(self.engine)
        with self.engine.begin() as conn:
            conn.exec_driver_sql("INSERT INTO alembic_version (version_num) VALUES ('crm_head_rev')")

    def tearDown(self):
        self.engine.dispose()
        self.tmpdir.cleanup()

    def _alembic_cfg(self) -> AlembicConfig:
        ini_path = Path(__file__).resolve().parents[1] / "migrations" / "alembic.ini"
        cfg = AlembicConfig(str(ini_path))
        cfg.set_main_option("sqlalchemy.url", self.db_url)
        return cfg

    def test_accounts_upgrade_uses_acc_alembic_version_and_leaves_crm_untouched(self):
        cfg = self._alembic_cfg()
        command.upgrade(cfg, "head")

        insp = inspect(self.engine)
        tables = set(insp.get_table_names())
        self.assertIn("acc_alembic_version", tables)
        self.assertIn("alembic_version", tables)

        expected_acc = {
            "acc_user",
            "acc_oauth_identity",
            "acc_password_reset_otp",
            "acc_organization",
            "acc_org_workspace",
            "acc_org_member",
            "acc_invitation",
            "acc_activation_request",
            "acc_handoff_nonce",
            "acc_audit_log",
            "acc_quotation_invoice_link",
            "acc_invoice_payment_allocation",
            "acc_payment_detail",
            "acc_client",
            "acc_bank_account",
            "acc_upi_account",
            "acc_quotation_term",
        }
        self.assertTrue(expected_acc.issubset(tables))

        with self.engine.connect() as conn:
            acc_ver = conn.exec_driver_sql("SELECT version_num FROM acc_alembic_version").scalar()
            crm_ver = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
        self.assertEqual(acc_ver, "l3a4b5c6d7e8")
        self.assertEqual(crm_ver, "crm_head_rev")

        org_cols = {c["name"] for c in inspect(self.engine).get_columns("acc_organization")}
        self.assertIn("address", org_cols)

        inv_cols = {c["name"] for c in inspect(self.engine).get_columns("acc_invitation")}
        self.assertTrue(
            {"delivery_status", "last_delivery_attempt_at", "delivery_error"}.issubset(inv_cols)
        )
        req_cols = {c["name"] for c in inspect(self.engine).get_columns("acc_activation_request")}
        self.assertIn("fulfilled_at", req_cols)
        ws_cols = {c["name"] for c in inspect(self.engine).get_columns("acc_org_workspace")}
        self.assertIn("crm_sync_pre_suspend_enabled", ws_cols)

        # Verify sentinel columns, composite unique constraints, and check constraints exist
        for table_name, sentinel_col, uq_name, uq_cols, ck_name in (
            (
                "acc_org_member",
                "active_slot_sentinel",
                "uq_acc_member_active_slot",
                ["acc_organization_id", "acc_user_id", "active_slot_sentinel"],
                "ck_acc_member_active_sentinel",
            ),
            (
                "acc_invitation",
                "pending_slot_sentinel",
                "uq_acc_invite_pending_slot",
                ["acc_organization_id", "email", "pending_slot_sentinel"],
                "ck_acc_invite_pending_sentinel",
            ),
            (
                "acc_activation_request",
                "pending_req_sentinel",
                "uq_acc_act_req_pending",
                ["crm_organization_id", "requester_acc_user_id", "pending_req_sentinel"],
                "ck_acc_act_req_pending_sentinel",
            ),
        ):
            cols = {c["name"] for c in insp.get_columns(table_name)}
            self.assertIn(sentinel_col, cols)
            ucs = {uc["name"]: uc["column_names"] for uc in insp.get_unique_constraints(table_name)}
            self.assertEqual(ucs.get(uq_name), uq_cols)
            cks = {ck["name"] for ck in insp.get_check_constraints(table_name)}
            self.assertIn(ck_name, cks)

        # Downgrade removes only acc_* tables and preserves CRM tables + CRM version row
        command.downgrade(cfg, "base")
        tables_after = set(inspect(self.engine).get_table_names())
        self.assertFalse(any(t.startswith("acc_") and t != "acc_alembic_version" for t in tables_after))
        for crm_t in ("organization", "user", "customer", "vendor", "invoice", "alembic_version"):
            self.assertIn(crm_t, tables_after)

        # Re-upgrade passes cleanly
        command.upgrade(cfg, "head")

    def test_bidirectional_autogenerate_produces_zero_cross_ownership_ops(self):
        cfg = self._alembic_cfg()
        command.upgrade(cfg, "head")

        with self.engine.connect() as conn:
            # 1) Accounts autogenerate against shared root db.metadata must produce ZERO ops on CRM tables
            acc_ctx = MigrationContext.configure(
                conn,
                opts={
                    "include_object": acc_include_object,
                    "compare_type": True,
                    "version_table": "acc_alembic_version",
                },
            )
            acc_script = produce_migrations(acc_ctx, db.metadata)
            acc_ops = acc_script.upgrade_ops.ops
            self.assertEqual(
                acc_ops,
                [],
                f"Expected zero schema drift between model.py and migrations, got: {acc_ops}",
            )
            for op in acc_ops:
                tname = getattr(op, "table_name", None)
                if tname:
                    self.assertTrue(
                        tname.startswith("acc_"),
                        f"Accounts autogenerate emitted op for non-acc table: {op}",
                    )

            # 2) CRM autogenerate against shared root db.metadata must emit ZERO ops for any acc_* table
            crm_include_object = _load_crm_include_object()
            crm_ctx = MigrationContext.configure(
                conn,
                opts={
                    "include_object": crm_include_object,
                    "compare_type": False,
                },
            )
            crm_script = produce_migrations(crm_ctx, db.metadata)
            for op in crm_script.upgrade_ops.ops:
                tname = getattr(op, "table_name", "") or ""
                self.assertFalse(
                    tname.startswith("acc_"),
                    f"CRM autogenerate leaked Accounts table into CRM migration: {op}",
                )

    def test_legacy_0e811e5_sqlite_schema_upgrades_cleanly_to_b2c3d4e5f6a7(self):
        """Simulate a local SQLite dev DB already at `0e811e5` `a1b2c3d4e5f6` and upgrade cleanly."""
        with self.engine.begin() as conn:
            conn.exec_driver_sql(
                """
                CREATE TABLE acc_user (
                    id INTEGER NOT NULL PRIMARY KEY,
                    crm_user_id INTEGER,
                    full_name VARCHAR(120) NOT NULL,
                    email VARCHAR(150) NOT NULL,
                    phone_e164 VARCHAR(20),
                    password_hash VARCHAR(255),
                    email_verified_at DATETIME,
                    phone_verified_at DATETIME,
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    two_fa_enabled BOOLEAN NOT NULL DEFAULT 0,
                    token_version INTEGER NOT NULL DEFAULT 1,
                    last_login_at DATETIME,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL
                )
                """
            )
            conn.exec_driver_sql(
                """
                CREATE TABLE acc_organization (
                    id INTEGER NOT NULL PRIMARY KEY,
                    crm_organization_id INTEGER,
                    name VARCHAR(150) NOT NULL,
                    legal_name VARCHAR(200),
                    slug VARCHAR(140) NOT NULL,
                    acc_code VARCHAR(16) NOT NULL,
                    origin VARCHAR(13) NOT NULL,
                    status VARCHAR(13) NOT NULL DEFAULT 'pending_owner',
                    gstin VARCHAR(15),
                    pan VARCHAR(10),
                    state_name VARCHAR(100),
                    state_code VARCHAR(5),
                    logo_filename VARCHAR(255),
                    created_by_acc_user_id INTEGER NOT NULL,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL,
                    archived_at DATETIME
                )
                """
            )
            conn.exec_driver_sql(
                """
                CREATE TABLE acc_org_member (
                    id INTEGER NOT NULL PRIMARY KEY,
                    acc_organization_id INTEGER NOT NULL REFERENCES acc_organization(id) ON DELETE CASCADE,
                    acc_user_id INTEGER NOT NULL REFERENCES acc_user(id) ON DELETE CASCADE,
                    role VARCHAR(17) NOT NULL,
                    status VARCHAR(9) NOT NULL DEFAULT 'active',
                    active_slot_key VARCHAR(64) GENERATED ALWAYS AS (
                        CASE WHEN status IN ('active', 'suspended') THEN CAST(acc_organization_id AS TEXT) || ':' || CAST(acc_user_id AS TEXT) END
                    ) STORED,
                    invited_by_acc_user_id INTEGER,
                    removed_by_acc_user_id INTEGER,
                    removal_reason VARCHAR(255),
                    joined_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL,
                    removed_at DATETIME,
                    CONSTRAINT uq_acc_member_active_slot UNIQUE (active_slot_key)
                )
                """
            )
            conn.exec_driver_sql(
                """
                CREATE TABLE acc_invitation (
                    id INTEGER NOT NULL PRIMARY KEY,
                    acc_organization_id INTEGER NOT NULL REFERENCES acc_organization(id) ON DELETE CASCADE,
                    email VARCHAR(150) NOT NULL,
                    role VARCHAR(17) NOT NULL,
                    invitation_purpose VARCHAR(16) NOT NULL DEFAULT 'member_join',
                    token_hash VARCHAR(64) NOT NULL,
                    pending_slot_key VARCHAR(192) GENERATED ALWAYS AS (
                        CASE WHEN accepted_at IS NULL AND revoked_at IS NULL THEN CAST(acc_organization_id AS TEXT) || ':' || CAST(email AS TEXT) END
                    ) STORED,
                    invited_by_acc_user_id INTEGER,
                    invited_by_crm_user_id INTEGER,
                    accepted_by_acc_user_id INTEGER,
                    expires_at DATETIME NOT NULL,
                    accepted_at DATETIME,
                    revoked_at DATETIME,
                    created_at DATETIME NOT NULL,
                    CONSTRAINT uq_acc_invite_pending_slot UNIQUE (pending_slot_key),
                    CONSTRAINT uq_acc_invite_token_hash UNIQUE (token_hash)
                )
                """
            )
            conn.exec_driver_sql(
                """
                CREATE TABLE acc_activation_request (
                    id INTEGER NOT NULL PRIMARY KEY,
                    crm_organization_id INTEGER NOT NULL REFERENCES organization(id) ON DELETE RESTRICT,
                    requester_acc_user_id INTEGER NOT NULL REFERENCES acc_user(id) ON DELETE CASCADE,
                    requested_role VARCHAR(17) NOT NULL DEFAULT 'accountant',
                    requester_note TEXT,
                    status VARCHAR(9) NOT NULL DEFAULT 'pending',
                    pending_req_key VARCHAR(64) GENERATED ALWAYS AS (
                        CASE WHEN status = 'pending' THEN CAST(crm_organization_id AS TEXT) || ':' || CAST(requester_acc_user_id AS TEXT) END
                    ) STORED,
                    reviewed_by_crm_user_id INTEGER,
                    designated_owner_email VARCHAR(150),
                    review_note TEXT,
                    reviewed_at DATETIME,
                    expires_at DATETIME NOT NULL,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL,
                    CONSTRAINT uq_acc_act_req_pending UNIQUE (pending_req_key)
                )
                """
            )
            conn.exec_driver_sql("CREATE TABLE acc_alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)")
            conn.exec_driver_sql("INSERT INTO acc_alembic_version (version_num) VALUES ('a1b2c3d4e5f6')")
            conn.exec_driver_sql(
                "INSERT INTO acc_user (id, full_name, email, created_at, updated_at) "
                "VALUES (1, 'U1', 'u1@example.com', '2026-12-15 00:00:00', '2026-12-15 00:00:00')"
            )
            conn.exec_driver_sql(
                "INSERT INTO acc_organization (id, name, slug, acc_code, origin, status, created_by_acc_user_id, created_at, updated_at) "
                "VALUES (10, 'Org10', 'org10', 'ACC-000010', 'accounts_only', 'active', 1, '2026-12-15 00:00:00', '2026-12-15 00:00:00')"
            )
            conn.exec_driver_sql(
                "INSERT INTO acc_org_member (id, acc_organization_id, acc_user_id, role, status, joined_at, updated_at) VALUES "
                "(1, 10, 1, 'viewer', 'removed', '2026-12-15 00:00:00', '2026-12-15 00:00:00'), "
                "(2, 10, 1, 'admin', 'active', '2026-12-15 00:00:00', '2026-12-15 00:00:00')"
            )
            conn.exec_driver_sql(
                "INSERT INTO acc_invitation (id, acc_organization_id, email, role, token_hash, expires_at, accepted_at, revoked_at, created_at) VALUES "
                "(1, 10, 'p@example.com', 'viewer', 't1', '2026-12-16 00:00:00', NULL, '2026-12-15 01:00:00', '2026-12-15 00:00:00'), "
                "(2, 10, 'p@example.com', 'accountant', 't2', '2026-12-16 00:00:00', NULL, NULL, '2026-12-15 00:00:00')"
            )
            conn.exec_driver_sql("INSERT INTO organization (id, name) VALUES (99, 'CRM 99')")
            conn.exec_driver_sql(
                "INSERT INTO acc_activation_request (id, crm_organization_id, requester_acc_user_id, status, expires_at, created_at, updated_at) VALUES "
                "(1, 99, 1, 'rejected', '2026-12-16 00:00:00', '2026-12-15 00:00:00', '2026-12-15 00:00:00'), "
                "(2, 99, 1, 'pending', '2026-12-16 00:00:00', '2026-12-15 00:00:00', '2026-12-15 00:00:00')"
            )

        cfg = self._alembic_cfg()
        command.upgrade(cfg, "head")

        with self.engine.connect() as conn:
            ver = conn.exec_driver_sql("SELECT version_num FROM acc_alembic_version").scalar()
            self.assertEqual(ver, "l3a4b5c6d7e8")
            m_rows = conn.exec_driver_sql("SELECT id, active_slot_sentinel FROM acc_org_member ORDER BY id").fetchall()
            self.assertEqual([(r[0], r[1]) for r in m_rows], [(1, None), (2, 1)])
            i_rows = conn.exec_driver_sql("SELECT id, pending_slot_sentinel FROM acc_invitation ORDER BY id").fetchall()
            self.assertEqual([(r[0], r[1]) for r in i_rows], [(1, None), (2, 1)])
            r_rows = conn.exec_driver_sql("SELECT id, pending_req_sentinel FROM acc_activation_request ORDER BY id").fetchall()
            self.assertEqual([(r[0], r[1]) for r in r_rows], [(1, None), (2, 1)])

    def test_guarded_accounts_app_migrations_preserve_downgrade_and_runtime_blocks(self):
        """Alembic upgrade/downgrade via guarded `migrate_db.engine` works via migration context."""
        acc_app = make_test_accounts_app(self.db_url)
        cfg = self._alembic_cfg()
        try:
            with acc_app.app_context():
                command.upgrade(cfg, "head")
                self.assertIn("acc_audit_log", set(inspect(db.engine).get_table_names()))

                # Outside Alembic migration context, DROP TABLE acc_audit_log fails closed
                with self.assertRaises(AuditLogImmutableError):
                    db.session.execute(text("DROP TABLE acc_audit_log"))
                db.session.rollback()

                # Alembic downgrade runs inside accounts_migration_ddl_context() & drops acc_audit_log cleanly
                command.downgrade(cfg, "base")
                tables_after_down = set(inspect(db.engine).get_table_names())
                self.assertNotIn("acc_audit_log", tables_after_down)
                self.assertIn("organization", tables_after_down)
                self.assertIn("alembic_version", tables_after_down)

                # Re-upgrade passes cleanly
                command.upgrade(cfg, "head")
                self.assertIn("acc_audit_log", set(inspect(db.engine).get_table_names()))
        finally:
            with acc_app.app_context():
                db.session.remove()
                db.engine.dispose()


if __name__ == "__main__":
    unittest.main()
