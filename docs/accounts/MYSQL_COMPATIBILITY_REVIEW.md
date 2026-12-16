# Phase 1.1 — MySQL Compatibility Validation Review (Read-Only)

- **Repository:** `Glass-Entials/CRM-Glass-Entials`
- **Branch / Commit Inspected:** `main` @ `81f8253653a05bfacd2723a4f172fb4c2337f147`
- **Working Tree Pre-Report:** Clean relative to `main` except pre-existing modified binary `routes/__pycache__/leads.cpython-313.pyc`
- **Inspection Scope:** Strictly read-only review of [model.py](file:///e:/projects/CRM%20GlassEntials/model.py), [accounts/app.py](file:///e:/projects/CRM%20GlassEntials/accounts/app.py), [accounts/config.py](file:///e:/projects/CRM%20GlassEntials/accounts/config.py), [accounts/extensions.py](file:///e:/projects/CRM%20GlassEntials/accounts/extensions.py), [accounts/wsgi.py](file:///e:/projects/CRM%20GlassEntials/accounts/wsgi.py), [accounts/migrations/env.py](file:///e:/projects/CRM%20GlassEntials/accounts/migrations/env.py), [accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py](file:///e:/projects/CRM%20GlassEntials/accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py), [migrations/env.py](file:///e:/projects/CRM%20GlassEntials/migrations/env.py), and `docs/accounts/*`. Zero application/migration code modified; zero database instances mutated.

---

## 1. Executive Summary

Dialect compilation of the newly implemented Accounts Phase 1 schema (`10` `acc_*` tables inside root [model.py](file:///e:/projects/CRM%20GlassEntials/model.py)) against SQLAlchemy's `mysql` (`pymysql`) dialect and Alembic offline SQL generation succeeded structurally, and both Alembic environments (`acc_alembic_version` and CRM `alembic_version`) cleanly isolate `10` Accounts tables from `96` CRM tables.

**However, static MySQL validation uncovered ONE deployment BLOCKER:**
MySQL InnoDB (`5.7` and `8.0`) **prohibits defining `ON DELETE CASCADE` (or `SET NULL` / `SET DEFAULT`) on any foreign-key column that is a base column of a `STORED` generated column**. Three Accounts tables (`acc_org_member`, `acc_invitation`, and `acc_activation_request`) currently combine `ON DELETE CASCADE` foreign keys with `STORED` generated slot columns (`active_slot_key`, `pending_slot_key`, `pending_req_key`), which passed SQLite 3.45.3 tests but **will fail DDL creation on MySQL (`ERROR 3104` / `ERROR 1215`)**.

In addition, **no local/isolated MySQL server instance is available in this environment** (`tests/test_whatsmarketing_mysql_concurrency.py` skipped `2/2` because `DATABASE_URL` is non-MySQL), so live MySQL server execution has **not** yet occurred. **Remediation of `BLOCKER-01` and execution against a disposable MySQL 8.0+ database are required before finalizing Phase 2 / deploying Phase 1 DDL to MySQL.**

---

## 2. Repository Commit & Working-Tree Status

- **Branch:** `main` (tracking `origin/main`)
- **HEAD Commit:** `81f8253653a05bfacd2723a4f172fb4c2337f147` (`fix: use lazy package init so dotenv loads before Accounts limiter`)
- **Pre-Report `git status -sb`:** `## main...origin/main` with only pre-existing `M routes/__pycache__/leads.cpython-313.pyc`

---

## 3. Verified Dependency Versions

Queried directly from Python runtime (`importlib.metadata`):

| Package | Installed Version | Relevance |
| :--- | :--- | :--- |
| `Flask` | `3.0.3` | Web runtime & factory |
| `Flask-SQLAlchemy` | `3.1.1` | Shared root `model.db` runtime |
| `SQLAlchemy` | `2.0.36` | MySQL dialect compiler, `Computed`, AST guards |
| `Alembic` | `1.14.0` | Dual-env migration management (`acc_alembic_version` & `alembic_version`) |
| `Flask-Migrate` | `4.0.7` | Migration wrapper |
| `PyMySQL` | `1.1.0` | Target production MySQL DBAPI driver |
| `Flask-Login` | `0.6.3` | Isolated `acc_login_manager` |
| `Flask-WTF` | `1.2.1` | Isolated `acc_csrf` |
| `Flask-Limiter` | `3.7.0` | Isolated `acc_limiter` (`key_prefix="accounts_rl"`) |
| `flask-talisman` | `1.1.0` | Security headers & CSP |
| `argon2-cffi` | `23.1.0` | Password hashing dependency |

---

## 4. MySQL Version Evidence & Environment Limitations

- **Production MySQL Version:** **UNVERIFIED (Unresolved Deployment Prerequisite — `OQ-INF-004`).** Production was intentionally NOT accessed. Repository documentation (`docs/accounts/ARCHITECTURE.md`, `tests/test_oms_phase2_e2e_mysql.py`, historical WhatsMarketing concurrency validation references) targets **MySQL 8.0 (`InnoDB`, `charset=utf8mb4`)**, while live `SELECT VERSION()`, table engines, `ROW_FORMAT`, and collation in `crm_db` remain unverified.
- **Local / Isolated Test Environment:** **No live MySQL server is available locally** (`tests/test_whatsmarketing_mysql_concurrency.py` skipped `2/2` cleanly; Windows service query lacked elevated SCM permission and earlier localhost MySQL port `3306` connection attempts timed out).
- **Evidence Boundary:** All results below reflect **SQLAlchemy/Alembic MySQL dialect compilation + official MySQL 8.0 Reference Manual constraint rules + SQLite 3.45.3 local execution** — **NOT** live MySQL server validation.

---

## 5. Generated-Column Compatibility Matrix

Inspected from [model.py](file:///e:/projects/CRM%20GlassEntials/model.py#L6042-L6240) and [a1b2c3d4e5f6_create_acc_phase1_tables.py](file:///e:/projects/CRM%20GlassEntials/accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py):

| Table & Column | Exact SQLAlchemy Definition (`model.py`) | Compiled MySQL DDL Expression | Persistence | MySQL Expression Valid? | Unique Index Compatible? | FK Base-Column Conflict (`ON DELETE CASCADE`) | Status |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- | :---: |
| `acc_org_member.active_slot_key` | `db.String(64)`, `_SaComputed(_sa_case((_sa_column("status").in_(["active", "suspended"]), _AccConcatColon(_sa_column("acc_organization_id"), _sa_column("acc_user_id"))), else_=None), persisted=True)` | `VARCHAR(64) GENERATED ALWAYS AS (CASE WHEN (status IN ('active', 'suspended')) THEN CONCAT(acc_organization_id, ':', acc_user_id) END) STORED` | `STORED` | Yes (`>=5.7.6`: deterministic `CASE` + `CONCAT`) | Yes (`UNIQUE uq_acc_member_active_slot`; multiple `NULL`s allowed) | **CONFLICT:** Base columns `acc_organization_id` and `acc_user_id` both declare `FOREIGN KEY ... ON DELETE CASCADE`, which MySQL InnoDB **forbids** on base columns of `STORED` generated columns. | **BLOCKER** |
| `acc_invitation.pending_slot_key` | `db.String(192)`, `_SaComputed(_sa_case((_sa_and(_sa_column("accepted_at").is_(None), _sa_column("revoked_at").is_(None)), _AccConcatColon(_sa_column("acc_organization_id"), _sa_column("email"))), else_=None), persisted=True)` | `VARCHAR(192) GENERATED ALWAYS AS (CASE WHEN (accepted_at IS NULL AND revoked_at IS NULL) THEN CONCAT(acc_organization_id, ':', email) END) STORED` | `STORED` | Yes (`>=5.7.6`) | `UNIQUE uq_acc_invite_pending_slot` = **`768` bytes under `utf8mb4`** (requires `ROW_FORMAT=DYNAMIC` `3072B`; fails legacy `767B`) | **CONFLICT:** Base column `acc_organization_id` declares `FOREIGN KEY ... ON DELETE CASCADE`. | **BLOCKER** |
| `acc_activation_request.pending_req_key` | `db.String(64)`, `_SaComputed(_sa_case((_sa_column("status") == "pending", _AccConcatColon(_sa_column("crm_organization_id"), _sa_column("requester_acc_user_id"))), else_=None), persisted=True)` | `VARCHAR(64) GENERATED ALWAYS AS (CASE WHEN (status = 'pending') THEN CONCAT(crm_organization_id, ':', requester_acc_user_id) END) STORED` | `STORED` | Yes (`>=5.7.6`) | Yes (`UNIQUE uq_acc_act_req_pending`) | **CONFLICT:** Base column `requester_acc_user_id` declares `FOREIGN KEY ... ON DELETE CASCADE` (`crm_organization_id` uses `ON DELETE RESTRICT`, which is allowed). | **BLOCKER** |

---

## 6. Unique Constraints, Keys & Index Compatibility Matrix

| Table | Constraint / Index Name | Columns / Types | `utf8mb4` Worst-Case Key Bytes | `InnoDB DYNAMIC` (`3072B`) | Legacy `767B` Limit (`5.7 <=5.7.6` / `COMPACT`) | Notes |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| `acc_user` | `uq_acc_user_email` | `email VARCHAR(150)` | `600 B` | Pass | Pass | Lowercased via `@validates` |
| `acc_user` | `uq_acc_user_phone_e164` | `phone_e164 VARCHAR(20)` | `80 B` | Pass | Pass | Nullable; multiple `NULL`s allowed |
| `acc_user` | `uq_acc_user_crm_user_id` | `crm_user_id INTEGER` | `4 B` | Pass | Pass | Nullable FK (`ON DELETE SET NULL`) -> `user(id)` (`INTEGER` signed match) |
| `acc_oauth_identity` | `uq_acc_oauth_provider_sub` | `(provider ENUM, provider_subject_id VARCHAR(255))` | `1021 B` | **Pass** | **Exceeds 767 B** | Requires `ROW_FORMAT=DYNAMIC` (`innodb_large_prefix=ON`) |
| `acc_oauth_identity` | `uq_acc_oauth_user_provider` | `(acc_user_id INT, provider ENUM)` | `5 B` | Pass | Pass | Safe |
| `acc_organization` | `uq_acc_org_crm_org_id` | `crm_organization_id INTEGER` | `4 B` | Pass | Pass | `ON DELETE RESTRICT` -> `organization(id)` (`INTEGER` signed match) |
| `acc_organization` | `uq_acc_org_slug` | `slug VARCHAR(140)` | `560 B` | Pass | Pass | Safe |
| `acc_organization` | `uq_acc_org_code` | `acc_code VARCHAR(16)` | `64 B` | Pass | Pass | Safe |
| `acc_org_workspace` | `uq_acc_ws_org` | `acc_organization_id INTEGER` | `4 B` | Pass | Pass | `CHECK (fiscal_year_start_month BETWEEN 1 AND 12)` enforced `>=8.0.16`, ignored `<=8.0.15` |
| `acc_org_member` | `uq_acc_member_active_slot` | `active_slot_key VARCHAR(64)` | `256 B` | Pass *(bytes)* | Pass *(bytes)* | **Blocked at DDL creation by `ON DELETE CASCADE` (`BLOCKER-01`)** |
| `acc_org_member` | `ix_acc_member_org_role_status` | `(acc_organization_id, role ENUM, status ENUM)` | `6 B` | Pass | Pass | `` `role` `` backtick-quoted by SQLAlchemy MySQL compiler |
| `acc_invitation` | `uq_acc_invite_pending_slot` | `pending_slot_key VARCHAR(192)` | **`768 B`** | Pass *(bytes)* | **Exceeds 767 B by 1 B** | **Blocked at DDL creation by `ON DELETE CASCADE` (`BLOCKER-01`)** |
| `acc_invitation` | `uq_acc_invite_token_hash` | `token_hash VARCHAR(64)` | `256 B` | Pass | Pass | Safe SHA-256 hex digest |
| `acc_activation_request` | `uq_acc_act_req_pending` | `pending_req_key VARCHAR(64)` | `256 B` | Pass *(bytes)* | Pass *(bytes)* | **Blocked at DDL creation by `ON DELETE CASCADE` (`BLOCKER-01`)** |
| `acc_handoff_nonce` | `uq_acc_handoff_jti` | `jti VARCHAR(64)` | `256 B` | Pass | Pass | Safe |
| `acc_audit_log` | `ix_acc_audit_org_created` / `_event` | `(INT, DATETIME)` / `(VARCHAR(80), DATETIME)` | `12 B` / `328 B` | Pass | Pass | Append-only, zero FKs |

---

## 7. Accounts Migration Isolation Findings

- Inspected [accounts/migrations/alembic.ini](file:///e:/projects/CRM%20GlassEntials/accounts/migrations/alembic.ini) and [accounts/migrations/env.py](file:///e:/projects/CRM%20GlassEntials/accounts/migrations/env.py):
  - `version_table = acc_alembic_version` is configured in `alembic.ini`, `run_migrations_offline`, and `run_migrations_online`.
  - `_get_metadata()` resolves `root_db.metadata` from root `model.py` (`96` CRM tables + `10` `acc_*` tables).
  - `acc_include_object()` returns `bool(name and name.startswith("acc_"))` for `table` objects and `table.name.startswith("acc_")` for all column/index/unique/FK objects, completely excluding all CRM tables.
  - Note: Accounts migration `a1b2c3d4e5f6` imports `_AccConcatColon` directly from root `model.py`.

---

## 8. CRM Migration Isolation Findings

- Inspected [migrations/env.py](file:///e:/projects/CRM%20GlassEntials/migrations/env.py):
  - Keeps standard CRM `version_table` (`alembic_version`) untouched.
  - `crm_include_object()` excludes `acc_*` tables (`not (name and name.startswith("acc_"))`) AND excludes any reflected/metadata index, column, unique constraint, or FK attached to an `acc_*` table (`not table_name.startswith("acc_")`).
  - Existing CRM models (`96` tables) and migration history (`l7b8c9d0e1f2` head) remain untouched.
  - `test_migrations_isolation.py` verified via `alembic.autogenerate.produce_migrations` that CRM autogenerate emits zero ops for `acc_*` tables and Accounts autogenerate emits zero ops for CRM tables.

---

## 9. SQL Compilation Results (SQLAlchemy `mysql` Dialect + Alembic Offline `sql=True`)

- **Command 1 (SQLAlchemy `CreateTable`/`CreateIndex` with `mysql.dialect()`):** Exited `0` across all `10` `acc_*` tables; confirmed `INTEGER NOT NULL AUTO_INCREMENT`, `BOOL DEFAULT 0/1`, inline `ENUM(...)`, `JSON`, `GENERATED ALWAYS AS (...) STORED`, `CHECK`, and backticked `` `role` ``.
- **Command 2 (Alembic Offline `upgrade head --sql` & `downgrade a1b2c3d4e5f6:base --sql` targeting `mysql+pymysql://...`):** Exited `0`. Upgrade generates `acc_alembic_version` + all `10` `acc_*` `CREATE TABLE`/`CREATE INDEX` statements only; downgrade drops all `acc_*` indexes, `10` tables, and `acc_alembic_version` cleanly in reverse FK dependency order without referencing any CRM table.
- **Limitation Observed:** Generated SQL omits explicit `ENGINE=InnoDB DEFAULT CHARSET=utf8mb4` table options (`mysql_engine`/`mysql_charset`), inheriting the target MySQL schema's server defaults.

---

## 10. Actual MySQL Server Validation Results

- **Status: NOT EXECUTED (No MySQL Server Available Locally).**
- `tests/test_whatsmarketing_mysql_concurrency.py` confirmed skipping (`Ran 2 tests in 0.000s — OK (skipped=2)` with `"Requires actual MySQL/InnoDB DATABASE_URL; skipping on non-MySQL."`).
- Actual server-side `CREATE TABLE` execution of `acc_*` tables, `SHOW CREATE TABLE` inspection, `InnoDB` foreign-key validation against real `crm_db` parent tables, and downgrade execution on MySQL 8.0 **have NOT been performed yet**.

---

## 11. ORM Behavior & Transaction Risks

1. **Server-Computed Columns on Flush (`Computed`):** In MySQL/PyMySQL (no `INSERT ... RETURNING`), `active_slot_key` / `pending_slot_key` / `pending_req_key` expire/require a `SELECT` if accessed post-insert. They serve strictly as DB unique-index guards, so application code should not rely on reading those generated strings in-memory right after `flush()`.
2. **Concatenation Case-Sensitivity / Collation (`pending_slot_key`):** Model `@validates("email")` lowercases Python strings (`AccInvitation`, `AccUser`, `AccActivationRequest`), preventing mixed-case drift even if `crm_db` uses case-sensitive collation, though raw Core inserts must also lowercase emails.
3. **`DATETIME` Precision Truncation:** MySQL `DATETIME` drops microseconds (unlike SQLite ISO strings), requiring timestamp tolerance or truncation when comparing Python timestamps to committed MySQL rows.
4. **`ON DELETE CASCADE` vs Audit Preservation:** Even aside from `BLOCKER-01`, `ON DELETE CASCADE` from `acc_organization` -> `acc_org_member` / `acc_invitation` and `acc_user` -> `acc_org_member` / `acc_activation_request` conflicts slightly with auditability if hard deletes ever occurred (only soft-archive/soft-remove should be permitted at service layer).

---

## 12. CRM & Accounts Regression Test Results (Observed Runs)

| Suite / Check | Exact Command | Result |
| :--- | :--- | :--- |
| **CRM MySQL Concurrency Check** | `python -m unittest tests/test_whatsmarketing_mysql_concurrency.py -v` | `Ran 2 tests in 0.000s — OK (skipped=2)` *(confirms no MySQL `DATABASE_URL` configured locally)* |
| **CRM SQLite Regression Suites** | `python -m unittest tests/test_saas_csrf_security.py tests/test_oms_phase1_models.py -v` | **`Ran 13 tests in 8.221s — OK`** *(5 SaaS CSRF tests + 8 OMS Phase 1 model tests passed cleanly with `acc_*` in root `model.py`)* |
| **Accounts Phase 1 Suite** *(executed on identical HEAD `81f8253`)* | `python -m unittest discover -s accounts/tests -v` | **`Ran 32 tests in 111.126s — OK`** *(SQLite-backed unit, security, config, model, and Alembic isolation tests — SQLite cannot substitute for MySQL DDL validation)* |

---

## 13. Classified Compatibility Findings & Exact Remediation Recommendations

| Severity | Finding | Affected Files / Tables | Exact Remediation Recommendation |
| :--- | :--- | :--- | :--- |
| **BLOCKER** | **`BLOCKER-01`: MySQL forbids `ON DELETE CASCADE` on base columns of `STORED` generated columns.** `CREATE TABLE` will fail (`ERROR 3104` / `ERROR 1215`) on MySQL 5.7 & 8.0. | [model.py](file:///e:/projects/CRM%20GlassEntials/model.py) & [a1b2c3d4e5f6](file:///e:/projects/CRM%20GlassEntials/accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py) (`acc_org_member`, `acc_invitation`, `acc_activation_request`) | **Preferred Clean Fix (Zero Generated-Column/Version Quirks):** Replace the 3 concatenated `STORED` generated columns with small integer sentinel columns (`active_slot_sentinel` / `pending_slot_sentinel` / `pending_req_sentinel` `SMALLINT NULL` maintained transactionally/via SQL expression or `1`/`NULL` + composite `UNIQUE(acc_organization_id, acc_user_id, active_slot_sentinel)`, `UNIQUE(acc_organization_id, email, pending_slot_sentinel)`, `UNIQUE(crm_organization_id, requester_acc_user_id, pending_req_sentinel)`), **OR** keep `STORED` generated columns and change the child FKs from `ON DELETE CASCADE` to `ON DELETE RESTRICT` (aligned with financial soft-archival policy), **OR** switch generated columns to `VIRTUAL` (`persisted=False`) if verified cleanly on live MySQL 8.0 (`test_mysql_ddl`). **Must validate fix on actual MySQL 8.0!** |
| **HIGH** | **`HIGH-01`: Unverified Live `crm_db` MySQL Version, Engines (`InnoDB`), `INT` Signedness & Charset (`OQ-INF-004`), plus Zero Actual MySQL DDL Run.** | Production / Staging `crm_db`, parent tables `organization`, `user` | Run read-only `SELECT VERSION()`, `information_schema.TABLES`, and `SHOW CREATE TABLE organization/user` on staging/prod (`OQ-INF-004`), and run `alembic -c accounts/migrations/alembic.ini upgrade head` + `downgrade base` + `upgrade head` against a disposable MySQL 8.0 DB before any Phase 2 merge. |
| **HIGH** | **`HIGH-02`: `pending_slot_key VARCHAR(192)` (`768B`) & `provider_subject_id VARCHAR(255)` (`1021B`) Exceed `767B` Legacy InnoDB Key Limit.** | `acc_invitation`, `acc_oauth_identity` | Verify `ROW_FORMAT=DYNAMIC` / MySQL `>= 5.7.7` (`3072B` max key prefix). Replacing `pending_slot_key` with nullable sentinel + composite `UNIQUE(acc_organization_id, email, pending_sentinel)` also reduces its key size from `768B` to `~605B`. |
| **MEDIUM** | **`MEDIUM-01`: `acc_*` Tables Omit Explicit `InnoDB` & `utf8mb4` Defaults in DDL.** | `acc_*` tables in [model.py](file:///e:/projects/CRM%20GlassEntials/model.py) & `a1b2c3d4e5f6` | Confirm `crm_db` default engine is `InnoDB` and charset is `utf8mb4` (`utf8mb4_unicode_ci` / `utf8mb4_0900_ai_ci`), or set explicit `__table_args__` mysql charset matching `crm_db`. |
| **MEDIUM** | **`MEDIUM-02`: `CHECK` Constraint Ignored Prior to MySQL `8.0.16`.** | `acc_org_workspace.ck_acc_ws_fy_start_month` | Enforce `1 <= fiscal_year_start_month <= 12` in service/validation code too (do not rely solely on DB `CHECK`). |
| **MEDIUM** | **`MEDIUM-03`: Minimum MySQL Server Version >= `5.7.8` (`JSON` + Generated Columns).** | `acc_org_workspace`, `acc_audit_log`, slotted tables | Confirm target MySQL is `8.0+` (or at least `>= 5.7.8` if `JSON` kept; sentinel approach removes generated-column version dependency cleanly). |
| **LOW** | **`LOW-01`: `DATETIME` Microsecond Truncation & `datetime.utcnow()` Deprecations.** | All `acc_*` timestamp columns | Tolerate whole-second truncation in MySQL tests; standardize UTC-aware generation in future cleanup if desired. |
| **INFORMATIONAL** | **`INFO-01`: Backticked `` `role` `` Column, Inline MySQL `ENUM`s & Bidirectional Alembic Isolation Verified Clean.** | `acc_org_member`, `acc_invitation`, `acc_activation_request`, `env.py` pairs | No action needed; `acc_include_object` & `crm_include_object` correctly partition `10` `acc_*` tables from `96` CRM tables. |

---

## 14. Exact Required Validation Tests Once an Isolated MySQL Instance Is Available

1. Run `alembic -c accounts/migrations/alembic.ini upgrade head`, verify `acc_alembic_version` and `SHOW CREATE TABLE` for all 10 `acc_*` tables (specifically verifying `BLOCKER-01` remediation succeeds with zero `ERROR 3104` / `1215`).
2. Run `alembic -c accounts/migrations/alembic.ini downgrade base` -> `upgrade head` against MySQL with seeded CRM `organization` and `user` tables, verifying CRM tables and `alembic_version` stay untouched.
3. Run live `alembic.autogenerate.produce_migrations` against MySQL `8.0` for **both** `acc_include_object` and `crm_include_object` to confirm `compare_type=True` detects zero MySQL false-positive ENUM/BOOLEAN/INT diffs!
4. Run concurrent MySQL InnoDB unique-slot and `CRMWriteForbiddenError` execution tests against PyMySQL (`test_accounts_mysql_compatibility.py`).

---

## 15. Explicit Phase 2 Readiness Decision

**Decision: HOLD PHASE 2 IMPLEMENTATION UNTIL `BLOCKER-01` IS REMEDIATED AND VALIDATED ON REAL MYSQL 8.0.**

- **Can we safely ignore `BLOCKER-01` and proceed into Phase 2?** **No.** Phase 2 builds auth/RBAC/workspace flows directly atop `acc_org_member`, `acc_invitation`, and `acc_activation_request`. Fixing `BLOCKER-01` (`STORED` generated columns + `ON DELETE CASCADE` conflict) now—before building Phase 2 services and before any MySQL staging migration—avoids reworking core uniqueness/FK semantics mid-Phase 2 and ensures Phase 1's initial migration `a1b2c3d4e5f6` is genuinely MySQL-ready.
- **Phase 2 Unblock Gate:** (1) Apply approved remediation for `BLOCKER-01` (sentinel column + composite unique OR `ON DELETE RESTRICT` / MySQL-tested `VIRTUAL`), and (2) verify `upgrade` / `downgrade` / `upgrade` + `compare_type` autogenerate against an isolated MySQL `8.0+` database.
