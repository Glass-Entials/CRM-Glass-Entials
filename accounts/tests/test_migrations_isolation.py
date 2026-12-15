import ast
import tempfile
import unittest
from pathlib import Path

from alembic import command
from alembic.autogenerate import produce_migrations
from alembic.config import Config as AlembicConfig
from alembic.migration import MigrationContext
from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine, inspect

from accounts.migrations.env import acc_include_object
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
        }
        self.assertTrue(expected_acc.issubset(tables))

        with self.engine.connect() as conn:
            acc_ver = conn.exec_driver_sql("SELECT version_num FROM acc_alembic_version").scalar()
            crm_ver = conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()
        self.assertEqual(acc_ver, "a1b2c3d4e5f6")
        self.assertEqual(crm_ver, "crm_head_rev")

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
                },
            )
            acc_script = produce_migrations(acc_ctx, db.metadata)
            acc_ops = acc_script.upgrade_ops.ops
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


if __name__ == "__main__":
    unittest.main()
