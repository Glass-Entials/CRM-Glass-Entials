"""Accounts Portal isolated Alembic migration environment (ADR-005 & ADR-005-A1)."""

from __future__ import annotations

import logging
import os
import sys
from logging.config import fileConfig

from alembic import context
from flask import current_app, has_app_context
from sqlalchemy import engine_from_config, pool

_PROJECT_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "..")
)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from accounts.config import resolve_accounts_database_uri  # noqa: E402
from accounts.security.db_guard import accounts_migration_ddl_context  # noqa: E402
from model import db as root_db  # noqa: E402

config = getattr(context, "config", None)
if config is not None and config.config_file_name:
    fileConfig(config.config_file_name, disable_existing_loggers=False)
logger = logging.getLogger("alembic.env")


def acc_include_object(object_, name, type_, reflected, compare_to):
    """Strictly scope Accounts Alembic inspection/DDL to `acc_*` objects only."""
    if type_ == "table":
        return bool(name and name.startswith("acc_"))
    table = getattr(object_, "table", None)
    table_name = getattr(table, "name", "")
    return table_name.startswith("acc_")


def _get_metadata():
    if has_app_context() and "migrate" in current_app.extensions:
        target_db = current_app.extensions["migrate"].db
        if hasattr(target_db, "metadatas"):
            return target_db.metadatas[None]
        return target_db.metadata
    return root_db.metadata


def _get_engine():
    if has_app_context() and "migrate" in current_app.extensions:
        migrate_db = current_app.extensions["migrate"].db
        return migrate_db.engine

    configured_url = (config.get_main_option("sqlalchemy.url") or "").strip()
    if not configured_url:
        configured_url = resolve_accounts_database_uri()
        config.set_main_option("sqlalchemy.url", configured_url.replace("%", "%%"))
    return engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )


def run_migrations_offline():
    """Run Accounts migrations in 'offline' mode using `acc_alembic_version`."""
    url = config.get_main_option("sqlalchemy.url") or resolve_accounts_database_uri()
    context.configure(
        url=url,
        target_metadata=_get_metadata(),
        literal_binds=True,
        version_table="acc_alembic_version",
        include_object=acc_include_object,
        compare_type=True,
    )

    with context.begin_transaction():
        with accounts_migration_ddl_context():
            context.run_migrations()


def run_migrations_online():
    """Run Accounts migrations in 'online' mode using `acc_alembic_version`."""
    def process_revision_directives(ctx, revision, directives):
        if getattr(config.cmd_opts, "autogenerate", False):
            script = directives[0]
            if script.upgrade_ops.is_empty():
                directives[:] = []
                logger.info("No Accounts schema changes detected.")

    conf_args = {}
    if has_app_context() and "migrate" in current_app.extensions:
        conf_args = dict(current_app.extensions["migrate"].configure_args or {})
    conf_args.setdefault("process_revision_directives", process_revision_directives)
    conf_args.setdefault("compare_type", True)

    connectable = _get_engine()
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=_get_metadata(),
            version_table="acc_alembic_version",
            include_object=acc_include_object,
            **conf_args,
        )

        with context.begin_transaction():
            with accounts_migration_ddl_context():
                context.run_migrations()


def _run_from_alembic_cli():
    if config is None:
        return
    if context.is_offline_mode():
        run_migrations_offline()
    else:
        run_migrations_online()


_run_from_alembic_cli()
