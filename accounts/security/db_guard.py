"""Scoped multi-layer CRM read-only protection for Accounts (ADR-005 & ADR-005-A1)."""

from __future__ import annotations

import re
from contextlib import contextmanager
from contextvars import ContextVar
from weakref import WeakSet

from flask import current_app, has_app_context
from sqlalchemy import event, inspect as sa_inspect
from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError
from sqlalchemy.sql.ddl import DDL, DDLElement
from sqlalchemy.sql.dml import Delete, Insert, Update

from accounts.security.audit import AuditLogImmutableError
from model import db


class CRMWriteForbiddenError(RuntimeError):
    """Raised whenever an Accounts execution path attempts to write to a CRM table."""


_GUARDED_ENGINES: WeakSet = WeakSet()
_SESSION_GUARDS_ATTACHED = False
_GUARDED_ENGINE_EVENTS_ATTACHED: WeakSet = WeakSet()
_ACC_MIGRATION_DDL_CTX: ContextVar[bool] = ContextVar(
    "_acc_migration_ddl_context", default=False
)
_ACC_FINANCE_RECONCILE_CTX: ContextVar[bool] = ContextVar(
    "_acc_finance_reconcile_context", default=False
)

# Shared Finance tables managed natively by Accounts Portal (DML only; DDL stays strictly blocked).
ACCOUNTS_FINANCE_OWNED_TABLES: frozenset[str] = frozenset(
    {
        "quotation",
        "quotation_item",
        "quotation_settings",
        "quotation_custom_field",
        "quotation_custom_field_value",
        "quotation_term_group",
        "quotation_term",
        "quotation_term_link",
        "quotation_attachment",
        "quotation_signature",
        "quotation_tax_summary",
        "invoice",
        "invoice_item",
        "payment",
        "payment_remark",
        "payment_document",
        "expense",
        "activity_log",
        "notification",
    }
)

_ACC_OMS_RECONCILE_TABLES: frozenset[str] = frozenset(
    {
        "order_payment_allocation",
        "order_master",
        "order_status_history",
        "lead_workflow",
        "lead_system_log",
    }
)


@contextmanager
def accounts_oms_reconcile_context():
    """Narrow scoped context allowing customer payment allocation sync into OMS order ledgers."""
    token = _ACC_FINANCE_RECONCILE_CTX.set(True)
    try:
        yield
    finally:
        _ACC_FINANCE_RECONCILE_CTX.reset(token)


def is_accounts_migration_ddl_active() -> bool:
    """Return True strictly inside `accounts_migration_ddl_context()`."""
    return bool(_ACC_MIGRATION_DDL_CTX.get())


@contextmanager
def accounts_migration_ddl_context():
    """Explicit scoped migration context permitting `acc_*` schema DDL/downgrades.

    Used strictly by `accounts/migrations/env.py`. Never bypasses CRM write
    protection and never permits row-level DML (`UPDATE`/`DELETE`/`REPLACE`)
    or `TRUNCATE` against `acc_audit_log`.
    """
    token = _ACC_MIGRATION_DDL_CTX.set(True)
    try:
        yield
    finally:
        _ACC_MIGRATION_DDL_CTX.reset(token)

_ALLOWED_READONLY_SQL_VERBS = frozenset(
    {
        "SELECT",
        "SHOW",
        "EXPLAIN",
        "DESCRIBE",
        "DESC",
        "PRAGMA",
        "BEGIN",
        "COMMIT",
        "ROLLBACK",
        "SAVEPOINT",
        "RELEASE",
    }
)

_FORBIDDEN_WRITE_VERBS = frozenset(
    {
        "INSERT",
        "UPDATE",
        "DELETE",
        "REPLACE",
        "MERGE",
        "CREATE",
        "ALTER",
        "DROP",
        "TRUNCATE",
        "RENAME",
        "CALL",
        "DO",
        "LOAD",
        "GRANT",
        "REVOKE",
        "LOCK",
        "UNLOCK",
    }
)

_STRING_OR_COMMENT_RE = re.compile(
    r"/\*[\s\S]*?\*/|--[^\r\n]*|'(?:\\.|''|[^'])*'|\"(?:\\.|\"\"|[^\"])*\"",
)
_IDENT_PART = r"(?:`([^`]+)`|\"([^\"]+)\"|([A-Za-z_][A-Za-z0-9_$]*))"
_QUALIFIED_IDENT_RE = re.compile(
    rf"^(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}", re.IGNORECASE
)
_DML_TARGETS = (
    (re.compile(rf"^\s*INSERT\s+(?:IGNORE\s+)?(?:INTO\s+)?(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}", re.IGNORECASE), "INSERT"),
    (re.compile(rf"^\s*REPLACE\s+(?:INTO\s+)?(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}", re.IGNORECASE), "REPLACE"),
    (re.compile(rf"^\s*UPDATE\s+(?:LOW_PRIORITY\s+)?(?:IGNORE\s+)?(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}", re.IGNORECASE), "UPDATE"),
    (re.compile(rf"^\s*DELETE\s+(?:LOW_PRIORITY\s+)?(?:QUICK\s+)?(?:IGNORE\s+)?FROM\s+(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}", re.IGNORECASE), "DELETE"),
    (re.compile(rf"^\s*CREATE\s+(?:TEMPORARY\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}", re.IGNORECASE), "CREATE TABLE"),
    (re.compile(rf"^\s*CREATE\s+(?:UNIQUE\s+|FULLTEXT\s+|SPATIAL\s+)?INDEX\s+(?:{_IDENT_PART}\s+ON\s+)(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}", re.IGNORECASE), "CREATE INDEX"),
    (re.compile(rf"^\s*ALTER\s+TABLE\s+(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}", re.IGNORECASE), "ALTER TABLE"),
    (re.compile(rf"^\s*DROP\s+(?:TEMPORARY\s+)?TABLE\s+(?:IF\s+EXISTS\s+)?(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}", re.IGNORECASE), "DROP TABLE"),
    (re.compile(rf"^\s*DROP\s+INDEX\s+(?:IF\s+EXISTS\s+)?(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}(?:\s+ON\s+(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART})?", re.IGNORECASE), "DROP INDEX"),
    (re.compile(rf"^\s*TRUNCATE\s+(?:TABLE\s+)?(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}", re.IGNORECASE), "TRUNCATE"),
)
_ALTER_RENAME_TO_RE = re.compile(
    rf"\bRENAME\s+(?:TO|AS)\s+(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}",
    re.IGNORECASE,
)
_RENAME_TABLE_RE = re.compile(r"^\s*RENAME\s+TABLE\s+(.+)$", re.IGNORECASE)
_RENAME_PAIR_RE = re.compile(
    rf"^\s*(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}\s+TO\s+(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}\s*$",
    re.IGNORECASE,
)
_TRIGGER_ON_RE = re.compile(
    rf"^\s*(?:CREATE(?:\s+OR\s+REPLACE)?|DROP)\s+TRIGGER\b[\s\S]*?\bON\s+(?:{_IDENT_PART}\s*\.\s*)?{_IDENT_PART}",
    re.IGNORECASE,
)


def is_accounts_table_name(table_name: str | None) -> bool:
    """Return True strictly for Accounts-owned `acc_*` tables."""
    if not table_name:
        return False
    normalized = table_name.strip().strip("`\"").lower()
    if "." in normalized:
        normalized = normalized.rsplit(".", 1)[-1].strip("`\"")
    return normalized.startswith("acc_")


def _is_accounts_migration_temp_table(table_name: str | None) -> bool:
    """Return True only inside Alembic migration DDL context for SQLite `_alembic_tmp_acc_*`."""
    if not is_accounts_migration_ddl_active() or not table_name:
        return False
    return _normalize_identifier(table_name).startswith("_alembic_tmp_acc_")


def is_accounts_dml_writable_table(table_name: str | None) -> bool:
    """Return True for `acc_*` tables and Accounts-managed shared Finance tables (DML only)."""
    if is_accounts_table_name(table_name):
        return True
    normalized = _normalize_identifier(table_name)
    if normalized in ACCOUNTS_FINANCE_OWNED_TABLES:
        return True
    if bool(_ACC_FINANCE_RECONCILE_CTX.get()) and normalized in _ACC_OMS_RECONCILE_TABLES:
        return True
    return False


def _is_accounts_guard_active(session=None, engine=None) -> bool:
    """Determine cleanly whether the current call belongs to Accounts rather than CRM."""
    if engine is not None:
        if engine in _GUARDED_ENGINES:
            if has_app_context() and "ACCOUNTS_READONLY_CRM_GUARD" in current_app.config:
                return bool(current_app.config["ACCOUNTS_READONLY_CRM_GUARD"])
            return True
        return False

    if has_app_context():
        if "ACCOUNTS_READONLY_CRM_GUARD" in current_app.config:
            return bool(current_app.config["ACCOUNTS_READONLY_CRM_GUARD"])
        return False

    if session is not None:
        try:
            bind = session.get_bind()
            return getattr(bind, "engine", bind) in _GUARDED_ENGINES
        except Exception:
            return False
    return False


def _strip_comments_and_literals(sql: str) -> tuple[str, str]:
    """Return (comment_stripped_sql, placeholder_sql_with_literals_masked)."""
    def _mask(match):
        text = match.group(0)
        if text.startswith("--") or text.startswith("/*"):
            return " "
        return " '' "

    masked = _STRING_OR_COMMENT_RE.sub(_mask, sql)
    no_comments = _STRING_OR_COMMENT_RE.sub(
        lambda m: " " if (m.group(0).startswith("--") or m.group(0).startswith("/*")) else m.group(0),
        sql,
    )
    return no_comments.strip(), masked.strip()


def _extract_target_from_match(match: re.Match) -> str:
    """Extract the final identifier captured (supports optional schema prefix)."""
    groups = [g for g in match.groups() if g is not None]
    return groups[-1] if groups else ""


def _normalize_identifier(table_name: str | None) -> str:
    if not table_name:
        return ""
    normalized = table_name.strip().strip("`\"").lower()
    if "." in normalized:
        normalized = normalized.rsplit(".", 1)[-1].strip("`\"")
    return normalized


def _is_audit_log_table(table_name: str | None) -> bool:
    return _normalize_identifier(table_name) == "acc_audit_log"


def _is_audit_log_related_object(object_name: str | None) -> bool:
    normalized = _normalize_identifier(object_name)
    if not normalized:
        return False
    if normalized == "acc_audit_log":
        return True
    return normalized.startswith(
        ("ix_acc_audit_", "uq_acc_audit_", "ck_acc_audit_", "fk_acc_audit_")
    )


def _validate_ast_clause(clauseelement) -> None:
    """Layer 3: Deterministically inspect SQLAlchemy DML & DDL ASTs (no regex)."""
    migration_ddl_allowed = is_accounts_migration_ddl_active()

    if isinstance(clauseelement, (Insert, Update, Delete)):
        target_name = getattr(clauseelement.table, "name", None)
        allow_migration_tmp = isinstance(clauseelement, Insert) and _is_accounts_migration_temp_table(target_name)
        if not (is_accounts_dml_writable_table(target_name) or allow_migration_tmp):
            raise CRMWriteForbiddenError(
                f"Blocked Accounts Core/AST write to CRM-owned table '{target_name}'."
            )
        if isinstance(clauseelement, (Update, Delete)) and _is_audit_log_table(target_name):
            raise AuditLogImmutableError(
                "Core UPDATE/DELETE on acc_audit_log is forbidden (append-only audit trail)."
            )
        # Disallow multi-table DELETE / UPDATE targeting CRM tables via extra_froms
        if isinstance(clauseelement, Update):
            extra_froms = getattr(clauseelement, "_extra_froms", ()) or ()
            if extra_froms:
                for from_obj in extra_froms:
                    fname = getattr(from_obj, "name", None)
                    if fname and not is_accounts_dml_writable_table(fname):
                        # Only SELECT-joins can be ambiguous in UPDATE..JOIN; fail closed.
                        raise CRMWriteForbiddenError(
                            f"Blocked ambiguous multi-table UPDATE referencing '{fname}'."
                        )
                    if fname and _is_audit_log_table(fname):
                        raise AuditLogImmutableError(
                            "Multi-table UPDATE referencing acc_audit_log is forbidden (append-only audit trail)."
                        )
        return

    if isinstance(clauseelement, DDLElement):
        if isinstance(clauseelement, DDL):
            _validate_raw_sql_statement(
                str(getattr(clauseelement, "statement", "") or ""),
                migration_ddl_allowed=migration_ddl_allowed,
            )
            return
        target = getattr(clauseelement, "element", None)
        element_name = getattr(target, "name", None)
        target_name = (
            getattr(clauseelement, "table_name", None)
            or getattr(getattr(target, "table", None), "name", None)
            or element_name
        )
        if not (is_accounts_table_name(target_name) or _is_accounts_migration_temp_table(target_name)):
            raise CRMWriteForbiddenError(
                f"Blocked Accounts DDL operation on non-acc_ object '{target_name}'."
            )
        if _is_audit_log_table(target_name) or _is_audit_log_related_object(element_name):
            if not migration_ddl_allowed:
                raise AuditLogImmutableError(
                    f"Runtime DDL '{type(clauseelement).__name__}' targeting acc_audit_log is forbidden outside Alembic migrations."
                )


def _validate_raw_sql_statement(
    statement: str,
    *,
    migration_ddl_allowed: bool | None = None,
) -> None:
    """Layer 4: Fail-closed SQL inspection for raw text() / driver SQL statements."""
    if migration_ddl_allowed is None:
        migration_ddl_allowed = is_accounts_migration_ddl_active()

    raw_clean, masked = _strip_comments_and_literals(statement)
    if not masked:
        return

    # Catch TRIGGER DDL referencing acc_audit_log before semicolon split (triggers use `;` inside BEGIN..END)
    trig_match = _TRIGGER_ON_RE.match(raw_clean.rstrip().rstrip(";"))
    if trig_match:
        target = _extract_target_from_match(trig_match)
        if _is_audit_log_table(target):
            raise AuditLogImmutableError(
                "Trigger DDL targeting acc_audit_log is forbidden."
            )

    # Strip at most one harmless trailing semicolon, then block any remaining multi-statement batches.
    masked_no_trailing = masked.rstrip().rstrip(";").strip()
    if ";" in masked_no_trailing:
        raise CRMWriteForbiddenError(
            "Blocked multi-statement SQL execution inside Accounts."
        )

    upper = masked_no_trailing.upper()
    tokens = re.findall(r"[A-Z_][A-Z0-9_$]*", upper)
    if not tokens:
        raise CRMWriteForbiddenError("Blocked empty or unrecognized SQL statement.")

    first_verb = tokens[0]

    # CTE statements (WITH ... SELECT / WITH ... UPDATE / WITH ... DELETE)
    if first_verb == "WITH":
        for tok in tokens[1:]:
            if tok in _FORBIDDEN_WRITE_VERBS:
                raise CRMWriteForbiddenError(
                    f"Blocked mutating CTE SQL ('{tok}') inside Accounts."
                )
        # Allow pure read-only WITH ... SELECT queries unless dangerous INTO OUTFILE/DUMPFILE present
        if "SELECT" in tokens[1:] and not re.search(r"\bINTO\s+(?:OUTFILE|DUMPFILE)\b", upper):
            return
        raise CRMWriteForbiddenError("Blocked unrecognized CTE SQL inside Accounts.")

    if first_verb in _ALLOWED_READONLY_SQL_VERBS:
        if first_verb == "SELECT" and re.search(r"\bINTO\s+(?:OUTFILE|DUMPFILE)\b", upper):
            raise CRMWriteForbiddenError("Blocked SELECT INTO OUTFILE/DUMPFILE inside Accounts.")
        return

    if first_verb in _FORBIDDEN_WRITE_VERBS:
        # Handle MySQL multi-pair RENAME TABLE old TO new [, old2 TO new2]
        rename_match = _RENAME_TABLE_RE.match(raw_clean.rstrip().rstrip(";"))
        if rename_match:
            pairs = [p.strip() for p in rename_match.group(1).split(",") if p.strip()]
            if not pairs:
                raise CRMWriteForbiddenError("Blocked empty RENAME TABLE statement inside Accounts.")
            for pair in pairs:
                pm = _RENAME_PAIR_RE.match(pair)
                if not pm:
                    raise CRMWriteForbiddenError("Blocked unrecognized RENAME TABLE syntax inside Accounts.")
                captured = [g for g in pm.groups() if g is not None]
                for ident in captured:
                    if not (is_accounts_table_name(ident) or _is_accounts_migration_temp_table(ident)):
                        raise CRMWriteForbiddenError(
                            f"Blocked Accounts RENAME TABLE referencing non-acc_ table '{ident}'."
                        )
                    if _is_audit_log_table(ident) and not migration_ddl_allowed:
                        raise AuditLogImmutableError(
                            "Raw RENAME TABLE targeting acc_audit_log is forbidden (append-only audit trail)."
                        )
            return

        # Block triggers targeting acc_audit_log or CRM tables fail-closed
        if first_verb in ("CREATE", "DROP") and "TRIGGER" in tokens[:4]:
            trig_match = _TRIGGER_ON_RE.match(raw_clean.rstrip().rstrip(";"))
            target = _extract_target_from_match(trig_match) if trig_match else ""
            if _is_audit_log_table(target):
                raise AuditLogImmutableError(
                    "Trigger DDL targeting acc_audit_log is forbidden."
                )
            raise CRMWriteForbiddenError("Blocked trigger DDL execution inside Accounts.")

        for pattern, op_name in _DML_TARGETS:
            match = pattern.match(raw_clean.rstrip().rstrip(";"))
            if match:
                target_table = _extract_target_from_match(match)
                is_ddl_op = op_name in (
                    "CREATE TABLE",
                    "CREATE INDEX",
                    "ALTER TABLE",
                    "DROP TABLE",
                    "DROP INDEX",
                    "TRUNCATE",
                )
                if is_ddl_op and not (is_accounts_table_name(target_table) or _is_accounts_migration_temp_table(target_table)):
                    raise CRMWriteForbiddenError(
                        f"Blocked Accounts raw {op_name} on non-acc_ table '{target_table}'."
                    )
                allow_raw_insert_tmp = op_name == "INSERT" and _is_accounts_migration_temp_table(target_table)
                if not is_ddl_op and not (is_accounts_dml_writable_table(target_table) or allow_raw_insert_tmp):
                    raise CRMWriteForbiddenError(
                        f"Blocked Accounts raw {op_name} on non-acc_ table '{target_table}'."
                    )

                # Inspect ALTER TABLE ... RENAME TO/AS <new_target> as well
                if op_name == "ALTER TABLE":
                    alter_rename = _ALTER_RENAME_TO_RE.search(raw_clean)
                    if alter_rename:
                        new_target = _extract_target_from_match(alter_rename)
                        if not (is_accounts_table_name(new_target) or _is_accounts_migration_temp_table(new_target)):
                            raise CRMWriteForbiddenError(
                                f"Blocked ALTER TABLE RENAME TO non-acc_ table '{new_target}'."
                            )
                        if _is_audit_log_table(new_target) and not migration_ddl_allowed:
                            raise AuditLogImmutableError(
                                "Raw ALTER TABLE ... RENAME targeting acc_audit_log is forbidden."
                            )

                if _is_audit_log_table(target_table) or _is_audit_log_related_object(target_table):
                    if op_name in ("UPDATE", "DELETE", "REPLACE", "TRUNCATE"):
                        raise AuditLogImmutableError(
                            f"Raw {op_name} on acc_audit_log is forbidden (append-only audit trail)."
                        )
                    if op_name in ("DROP TABLE", "ALTER TABLE", "DROP INDEX", "CREATE INDEX", "CREATE TABLE"):
                        if not migration_ddl_allowed:
                            raise AuditLogImmutableError(
                                f"Raw {op_name} targeting acc_audit_log is forbidden outside Alembic migrations."
                            )
                if op_name in ("UPDATE", "DELETE") and re.search(r"\bJOIN\b", upper):
                    raise CRMWriteForbiddenError(
                        f"Blocked multi-table raw {op_name} with JOIN inside Accounts."
                    )
                return

        raise CRMWriteForbiddenError(
            f"Blocked unsupported or ambiguous SQL '{first_verb}' path inside Accounts."
        )

    # Reject unknown verbs fail-closed (except safe driver SET charset/isolation calls)
    if first_verb == "SET" and re.match(
        r"^SET\s+(?:NAMES\b|CHARACTER\s+SET\b|SESSION\s+TRANSACTION\b|TIME_ZONE\b)",
        upper,
    ):
        return

    raise CRMWriteForbiddenError(
        f"Blocked unrecognized SQL command '{first_verb}' inside Accounts."
    )


def _before_flush_guard(session, flush_context, instances):
    """Layer 2: ORM Unit-of-Work flush protection."""
    if not _is_accounts_guard_active(session=session):
        return

    for obj in list(session.new) + list(session.dirty) + list(session.deleted):
        mapper = sa_inspect(obj).mapper
        table_name = getattr(mapper.persist_selectable, "name", None)
        if not is_accounts_dml_writable_table(table_name):
            raise CRMWriteForbiddenError(
                f"Blocked Accounts ORM write on CRM-owned table '{table_name}'."
            )


def _do_orm_execute_guard(execute_state):
    """Layer 3 (ORM side): Bulk ORM insert/update/delete protection."""
    if not _is_accounts_guard_active(session=execute_state.session):
        return

    if execute_state.is_insert or execute_state.is_update or execute_state.is_delete:
        stmt = execute_state.statement
        mapper = execute_state.bind_mapper
        if mapper is not None:
            table_name = getattr(mapper.persist_selectable, "name", None)
            if not is_accounts_dml_writable_table(table_name):
                raise CRMWriteForbiddenError(
                    f"Blocked Accounts bulk ORM write on non-acc_ table '{table_name}'."
                )
        _validate_ast_clause(stmt)


def is_concurrent_db_conflict(exc: BaseException) -> bool:
    """Return True for IntegrityError, MySQL deadlocks/lock-timeouts (1213/1205/1020), or SQLite lock conflicts."""
    if isinstance(exc, IntegrityError):
        return True
    if not isinstance(exc, (OperationalError, DBAPIError)):
        return False
    orig = getattr(exc, "orig", None)
    args = getattr(orig, "args", ()) if orig is not None else ()
    if args and args[0] in (1213, 1205, 1020):
        return True
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "deadlock",
            "lock wait timeout",
            "database is locked",
            "database table is locked",
            "serialization failure",
            "concurrent update",
        )
    )


def _attach_engine_guards(engine) -> None:
    """Register Accounts engine to _GUARDED_ENGINES and attach engine listeners once."""
    _GUARDED_ENGINES.add(engine)
    if engine in _GUARDED_ENGINE_EVENTS_ATTACHED:
        return
    _GUARDED_ENGINE_EVENTS_ATTACHED.add(engine)

    @event.listens_for(engine, "before_execute")
    def _before_execute_ast(conn, clauseelement, multiparams, params, execution_options):
        if _is_accounts_guard_active(engine=conn.engine):
            _validate_ast_clause(clauseelement)

    @event.listens_for(engine, "before_cursor_execute")
    def _before_cursor_execute_sql(conn, cursor, statement, parameters, context, executemany):
        if not _is_accounts_guard_active(engine=conn.engine):
            return
        compiled_clause = getattr(context, "compiled", None)
        stmt_ast = getattr(compiled_clause, "statement", None) if compiled_clause else None
        if isinstance(stmt_ast, (Insert, Update, Delete, DDLElement)):
            _validate_ast_clause(stmt_ast)
            return
        _validate_raw_sql_statement(statement)


def install_crm_read_guard(app) -> None:
    """Install scoped ORM session & Accounts-engine CRM write protection."""
    global _SESSION_GUARDS_ATTACHED
    if not _SESSION_GUARDS_ATTACHED:
        event.listen(db.session, "before_flush", _before_flush_guard)
        event.listen(db.session, "do_orm_execute", _do_orm_execute_guard)
        _SESSION_GUARDS_ATTACHED = True

    with app.app_context():
        _attach_engine_guards(db.engine)
