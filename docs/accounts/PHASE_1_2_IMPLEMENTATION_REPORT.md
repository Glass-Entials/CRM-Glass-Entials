# GlassEntials Accounts — Phase 1.2 Implementation Report (Option A: Nullable Integer Sentinels)

**Date:** 2026-12-16  
**Repository:** `Glass-Entials/CRM-Glass-Entials` (`main` base commit `7b782c7`, uncommitted cleanup/MySQL validation updates awaiting review)
**Scope:** Implementation of Option A from [`docs/accounts/BLOCKER_01_REMEDIATION_DESIGN.md`](./BLOCKER_01_REMEDIATION_DESIGN.md) plus Git bytecode cleanup and live isolated **MySQL 8.0.42** verification.
**Phase 1.2 Decision:** **READY FOR COMMIT REVIEW & CLOSURE** (all Phase 1.2 Option A & isolated MySQL 8.0.42 gates passed).
**Phase 2 Status:** **HOLD** (awaiting review/commit approval and `OQ-INF-004` production collation verification before Phase 2 starts).

---

## 1. Exact Files Changed / Added

### Phase 1.2 Implementation Files (Committed in `7b782c7` + Follow-Up Fixes in Working Tree)
1. [`model.py`](../../model.py) — Updated only Accounts-owned models `AccOrgMember`, `AccInvitation`, and `AccActivationRequest` (lines 5688–6386), removed unused `_AccConcatColon`, `_SaComputed`, `_sa_and`, `_sa_case`, and `_sa_column` generated-key helpers. Left all CRM models and unrelated `Acc*` models untouched.
2. [`accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py`](../../accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py) — Remediated initial table DDL for MySQL compatibility (replaced generated `*_slot_key` / `pending_req_key` columns with nullable sentinel columns, composite `UNIQUE` indexes, `CHECK` constraints, and `mysql_engine="InnoDB"`, `mysql_charset="utf8mb4"`, `mysql_row_format="DYNAMIC"` on affected tables + `acc_oauth_identity`; removed `_AccConcatColon` import). **Follow-up uncommitted fix:** updated `downgrade()` to drop `acc_*` tables directly in reverse FK order because dropping FK-backing indexes prior to `DROP TABLE` failed on MySQL 8.0.42 with `ERROR 1553`.
3. [`accounts/migrations/versions/b2c3d4e5f6a7_remediate_acc_blocker_01_sentinels.py`](../../accounts/migrations/versions/b2c3d4e5f6a7_remediate_acc_blocker_01_sentinels.py) — Corrective / convergence Alembic revision (`down_revision = "a1b2c3d4e5f6"`) for Phase 1.2 Option A.
4. [`accounts/tests/test_models.py`](../../accounts/tests/test_models.py) — Expanded unit, ORM flush/reload, DB `CHECK` constraint, `ON DELETE CASCADE`, and multi-threaded concurrent duplicate insertion tests for sentinels.
5. [`accounts/tests/test_migrations_isolation.py`](../../accounts/tests/test_migrations_isolation.py) — Updated head revision assertion (`b2c3d4e5f6a7`), added `version_table="acc_alembic_version"` + strict empty autogenerate diff assertion (`acc_ops == []`), verified sentinel columns/constraints, and added legacy `0e811e5` SQLite schema upgrade convergence test.
6. [`accounts/tests/test_mysql_validation.py`](../../accounts/tests/test_mysql_validation.py) — Isolated disposable MySQL 8.0+ validation suite (gated behind `ACCOUNTS_TEST_MYSQL_URL` + `ACCOUNTS_ALLOW_DESTRUCTIVE_MYSQL_TEST=1`). **Follow-up uncommitted expansion:** added explicit composite-`UNIQUE` & `CHECK` constraint assertions on all three tables, case-insensitive invitation duplicate rejection, activation-request duplicate rejection/transition + `CHECK` checks, and `ON DELETE RESTRICT` check on CRM `organization`.
7. [`docs/accounts/BLOCKER_01_REMEDIATION_DESIGN.md`](./BLOCKER_01_REMEDIATION_DESIGN.md) — Updated header status, Phase 2 gate decision, and added Section 7 summarizing implementation results.
8. [`docs/accounts/PHASE_1_2_IMPLEMENTATION_REPORT.md`](./PHASE_1_2_IMPLEMENTATION_REPORT.md) — Updated with Git cleanup and live isolated MySQL 8.0.42 validation results.
9. **Staged Git index deletion (`git rm --cached`):** Removed accidentally committed `routes/__pycache__/leads.cpython-313.pyc` from Git index while keeping the local file on disk (`.gitignore` already contained `__pycache__/` and `*.py[cod]`). *(Note: 17 other legacy `.pyc` files in `routes/__pycache__/` and `utils/__pycache__/` remain tracked from earlier commits outside Phase 1.2 scope.)*

---

## 2. Schema, Sentinel Sync, `CHECK`, & Table Option Details

### 2.1 Nullable Integer Sentinel Replacement (`model.py`)

| Model / Table | Removed Column | Replacement Sentinel Column | Active/Pending Rule (`1`) | Inactive Rule (`NULL`) | Composite `UNIQUE` Constraint |
|---|---|---|---|---|---|
| `AccOrgMember` (`acc_org_member`) | `active_slot_key` (`STORED`) | `active_slot_sentinel` (`SmallInteger`, `nullable=True`) | `status IN ('active', 'suspended')` -> `1` | `status = 'removed'` -> `NULL` | `uq_acc_member_active_slot (acc_organization_id, acc_user_id, active_slot_sentinel)` |
| `AccInvitation` (`acc_invitation`) | `pending_slot_key` (`STORED`) | `pending_slot_sentinel` (`SmallInteger`, `nullable=True`) | `accepted_at IS NULL AND revoked_at IS NULL` -> `1` | `accepted_at IS NOT NULL OR revoked_at IS NOT NULL` -> `NULL` | `uq_acc_invite_pending_slot (acc_organization_id, email, pending_slot_sentinel)` |
| `AccActivationRequest` (`acc_activation_request`) | `pending_req_key` (`STORED`) | `pending_req_sentinel` (`SmallInteger`, `nullable=True`) | `status = 'pending'` -> `1` | `status <> 'pending'` -> `NULL` | `uq_acc_act_req_pending (crm_organization_id, requester_acc_user_id, pending_req_sentinel)` |

All original `ON DELETE CASCADE` foreign keys on `acc_org_member` (`acc_organization_id`, `acc_user_id`), `acc_invitation` (`acc_organization_id`), and `acc_activation_request` (`requester_acc_user_id`) remain unchanged, as does `ON DELETE RESTRICT` on `acc_activation_request.crm_organization_id`.

### 2.2 ORM Synchronization & Critical SQLAlchemy Fix

- Attached `compute_*_sentinel` static helpers, `sync_*_sentinel` instance methods, `@validates` interceptors (`status` on `AccOrgMember`/`AccActivationRequest`; incoming-value-aware `accepted_at`/`revoked_at` on `AccInvitation`), plus `@_sa_event.listens_for(..., "init")`, `"before_insert"`, and `"before_update"` listeners so sentinels synchronize at construction time, on in-place attribute assignment, and immediately before any ORM `INSERT` or `UPDATE`.
- **Important SQLAlchemy subtlety caught during testing:** Static `default=1` and `server_default=db.text("1")` were intentionally omitted from the sentinel column definitions. In SQLAlchemy 2.0, setting a Python attribute to `None` when `default=1` / `server_default='1'` is present causes SQLAlchemy to either replace `None` with `1` or omit the column from `INSERT` (triggering DB `DEFAULT 1`), causing inactive/revoked constructor inserts (`status=REMOVED` or `revoked_at=now`) to fail the `CHECK` constraint. Omitting static defaults ensures ORM `INSERT` always emits explicit `1` or `NULL`.

### 2.3 Database `CHECK` Constraints & MySQL Version Caveat

Exact DB-level consistency constraints added to both `model.py` and the migrations:
- `ck_acc_member_active_sentinel`: `(status IN ('active', 'suspended') AND active_slot_sentinel = 1) OR (status = 'removed' AND active_slot_sentinel IS NULL)`
- `ck_acc_invite_pending_sentinel`: `(accepted_at IS NULL AND revoked_at IS NULL AND pending_slot_sentinel = 1) OR ((accepted_at IS NOT NULL OR revoked_at IS NOT NULL) AND pending_slot_sentinel IS NULL)`
- `ck_acc_act_req_pending_sentinel`: `(status = 'pending' AND pending_req_sentinel = 1) OR (status <> 'pending' AND pending_req_sentinel IS NULL)`

**Minimum MySQL Version Note:**
- Composite `UNIQUE` + `NULL` behavior works on **all** supported MySQL versions (`5.6`, `5.7`, `8.0+`, `8.4+`) and SQLite `3.x`.
- Native enforcement of `CHECK` constraints (`ERROR 3819`) requires **MySQL `>= 8.0.16`** (and SQLite `3.x`). **MySQL `5.7.x` parses and ignores `CHECK` constraints**; therefore, DB-side `CHECK` rejection of inconsistent Core/raw SQL writes must **not** be claimed if production runs MySQL `5.7.x` (confirm via `OQ-INF-004`).

### 2.4 MySQL Table Options & Production Collation Prerequisite

- Applied `"mysql_engine": "InnoDB"`, `"mysql_charset": "utf8mb4"`, and `"mysql_row_format": "DYNAMIC"` in `__table_args__` for `AccOrgMember`, `AccInvitation`, and `AccActivationRequest`, and in `a1b2c3d4e5f6` for `acc_org_member`, `acc_invitation`, `acc_activation_request`, and `acc_oauth_identity` (`uq_acc_oauth_provider_sub` spans up to `1021 B` under `utf8mb4`, requiring `DYNAMIC` row format on `>= 5.7.7` / `8.0+`; under Option A, `acc_invitation.uq_acc_invite_pending_slot` shrinks from `768 B` to `~605 B`).
- Did **not** invent `"mysql_collate"`: target production `crm_db` collation (`utf8mb4_unicode_ci` vs `utf8mb4_0900_ai_ci`) remains unverified (`OQ-INF-004`). Locking matching `mysql_collate` across all `acc_*` tables before first production migration remains a mandatory prerequisite to avoid cross-table join collation errors (`ERROR 1267`).

---

## 3. Migration History & Corrective Strategy

1. **Inspection Findings:**
   - Initial Accounts migration `a1b2c3d4e5f6` was committed & pushed to `origin/main` in `0e811e5` (`Tue Dec 15 13:50:59 2026 +0530`), meaning it is **shared in Git history**, though **never deployed to production** (no local `var/accounts_dev.db` existed either) and **cannot execute on MySQL** because MySQL rejects `STORED` generated columns over `ON DELETE CASCADE` FKs (`ERROR 3104`).
   - Adding a follow-up migration alone without remediating `a1b2c3d4e5f6` would leave fresh MySQL `base -> head` upgrades permanently broken on `a1b2c3d4e5f6`.
2. **Chosen Dual-Safe Strategy:**
   - Kept revision ID `a1b2c3d4e5f6` in place and replaced its `STORED` generated-column DDL with the MySQL-safe Option A sentinel schema so fresh MySQL/SQLite `base -> head`, `downgrade base`, and re-`upgrade head` succeed cleanly.
   - Added corrective convergence revision [`b2c3d4e5f6a7_remediate_acc_blocker_01_sentinels.py`](../../accounts/migrations/versions/b2c3d4e5f6a7_remediate_acc_blocker_01_sentinels.py) (`down_revision = "a1b2c3d4e5f6"`): on fresh schemas it detects sentinels already exist (no-op); on any already-migrated `0e811e5` SQLite dev DB still at `a1b2c3d4e5f6` with `active_slot_key`/`pending_slot_key`/`pending_req_key`, it inspects live columns, adds sentinel columns, backfills `1`/`NULL` from existing row states, swaps constraints via `batch_alter_table`, and adds `CHECK` constraints. Its `downgrade()` is intentionally a no-op so `downgrade` never re-emits MySQL `ERROR 3104` DDL while `downgrade base` drops all `acc_*` tables cleanly in `a1b2c3d4e5f6`.
   - Preserved `crm_include_object` (`migrations/env.py`) and `acc_include_object` (`accounts/migrations/env.py`) boundaries (`acc_alembic_version` vs `alembic_version`).

---

## 4. Verification Commands & Observed Results

### 4.1 Isolated Ephemeral MySQL 8.0.42 Environment Details
- **Binary:** Local `C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqld.exe` (`Ver 8.0.42 for Win64 on x86_64`, Community Server - GPL); `SELECT VERSION()` returned `8.0.42`.
- **Isolation Guarantees:** Launched on loopback `127.0.0.1:33079` with `--no-defaults`, `--mysqlx=0`, and a dedicated temporary `--datadir` initialized via `--initialize-insecure` inside the conversation scratch directory. Created dedicated schema `acc_phase1_test` (`utf8mb4` / `utf8mb4_0900_ai_ci`) and test-only user `acc_test_user@127.0.0.1`, executed validation, shut down cleanly via `SHUTDOWN`, and deleted the temporary datadir. Zero production or shared `C:\ProgramData\MySQL` databases were touched.

### 4.2 MySQL Bug Discovered & Fixed During Live Validation
- First run against MySQL 8.0.42 passed upgrade, `SHOW CREATE TABLE`, concurrency, sentinel transitions, `CHECK` constraints, and `ON DELETE CASCADE`, then failed `command.downgrade(cfg, "base")` with `pymysql.err.OperationalError: (1553, "Cannot drop index 'ix_acc_act_req_requester': needed in a foreign key constraint")` because InnoDB reuses explicit secondary indexes to back FKs.
- Fixed `a1b2c3d4e5f6.downgrade()` to drop all 10 `acc_*` tables directly in reverse FK dependency order so MySQL drops FK constraints and indexes atomically with each table.

### 4.3 Test & Check Matrix (Latest Observed Runs)

| Check | Command | Outcome | Notes |
|---|---|---|---|
| **Isolated MySQL 8.0.42 Validation** | `python "...\scratch\run_mysql80_validation.py"` (runs `pytest -v -s -p no:cacheprovider accounts/tests/test_mysql_validation.py` with `ACCOUNTS_ALLOW_DESTRUCTIVE_MYSQL_TEST=1`) | **1 passed** (`7.59s`) | Verified on **MySQL `8.0.42`** (`InnoDB`, `utf8mb4`, `ROW_FORMAT=DYNAMIC`): (1) clean `upgrade` `-> a1b2c3d4e5f6 -> b2c3d4e5f6a7`, (2) `SHOW CREATE TABLE` inspection confirming zero `GENERATED ALWAYS AS`, `ENGINE=InnoDB`, `CHARSET=utf8mb4`, `ROW_FORMAT=DYNAMIC`, (3) `uq_*` & `ck_*` constraint inspection on all 3 tables + `acc_oauth_identity`, (4) concurrent 2-thread InnoDB duplicate insert (`['integrity_error', 'ok']`), (5) sequential case-insensitive invitation & activation request duplicate rejections, (6) sentinel transitions + DB `CHECK` constraint rejection when omitting sentinel updates, (7) `ON DELETE CASCADE` (`acc_organization` -> `acc_org_member`/`acc_invitation`, `acc_user` -> `acc_activation_request`) & `ON DELETE RESTRICT` (`organization` -> `acc_activation_request`), (8) full `downgrade -> a1b2c3d4e5f6 -> base`, and (9) full re-`upgrade -> head` (`acc_alembic_version = 'b2c3d4e5f6a7'`). |
| **Accounts + CRM Combined Regression Run** | `python -m pytest -v -p no:cacheprovider accounts/tests/ tests/test_saas_csrf_security.py tests/test_oms_phase1_models.py` | **51 passed, 1 skipped** (`152.63s`) | Executed **after** the `a1b2c3d4e5f6.downgrade()` fix: 38 passed in `accounts/tests/` (`test_app_factory.py`, `test_config.py`, `test_crm_readonly_guard.py`, `test_migrations_isolation.py`, `test_models.py`), 5 passed in `tests/test_saas_csrf_security.py`, 8 passed in `tests/test_oms_phase1_models.py`. Only `test_mysql_validation.py` skipped in the unconfigured combined run (covered with 1 passed in the dedicated MySQL 8.0.42 run above). |
| **Git Cleanup & Whitespace Check** | `git rm --cached routes/__pycache__/leads.cpython-313.pyc` ; `git diff --check` ; `git status -sb` | **Passed (`exit 0`)** | Removed `routes/__pycache__/leads.cpython-313.pyc` from Git index while keeping the local file; zero diff whitespace errors. |
| **Syntax Compilation** | `python -m py_compile accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py accounts/tests/test_mysql_validation.py` | **Passed (`exit 0`)** | Compiled cleanly after final `.py` edits. |

---

## 5. Remaining Technical Risks & Readiness Decisions

1. **OPEN PREREQUISITE (`OQ-INF-004`) — Production MySQL Server Version & `crm_db` Collation:**
   - Ephemeral testing used MySQL `8.0.42` with default `utf8mb4_0900_ai_ci`. Before first production migration, confirm production MySQL version (`>= 8.0.16` required for DB `CHECK` enforcement; `5.7.x` silently ignores `CHECK` constraints) and confirm `crm_db` exact character set/collation (`utf8mb4_unicode_ci` vs `utf8mb4_0900_ai_ci`) to align `mysql_collate` if needed.
2. **Legacy Tracked Bytecode Cleanup (Outside Phase 1.2 Scope):**
   - `routes/__pycache__/leads.cpython-313.pyc` is staged for removal from Git index (`git rm --cached`). 17 other legacy `.pyc` files remain tracked in `routes/__pycache__/` and `utils/__pycache__/` from prior commits; consider removing them in a separate housekeeping commit.
3. **Core / Bulk SQL Discipline (`MySQL 5.7.x` fallback risk):**
   - ORM paths (`init`, `@validates`, `before_insert`, `before_update`) synchronize sentinels automatically. Bulk `session.query(...).update(...)` or Core `sa.update(...)` paths must update the sentinel alongside `status`/`accepted_at`/`revoked_at`; DB `CHECK` constraints catch mistakes automatically on MySQL `>= 8.0.16` and SQLite `3.x`, though not on MySQL `5.7.x`.
4. **Readiness Decisions:**
   - **Phase 1.2:** **READY FOR COMMIT REVIEW & CLOSURE** (all code, safe migration strategy, Git cleanup, CRM regressions, and isolated MySQL 8.0.42 validation complete).
   - **Phase 2:** **HOLD** — Do not implement Phase 2 or commit/push until the user reviews and approves the staged/working-tree changes.
