# GlassEntials Accounts — Phase 1.2 Implementation Report (Option A: Nullable Integer Sentinels)

**Date:** 2026-12-16  
**Repository:** `Glass-Entials/CRM-Glass-Entials` (`main` base commit `81f8253653a05bfacd2723a4f172fb4c2337f147`, uncommitted working tree awaiting review)  
**Scope:** Implementation of Option A from [`docs/accounts/BLOCKER_01_REMEDIATION_DESIGN.md`](./BLOCKER_01_REMEDIATION_DESIGN.md) to eliminate `BLOCKER-01` (MySQL `ERROR 3104` / `ERROR 1215` caused by `STORED` generated columns on `ON DELETE CASCADE` base foreign keys) and address `HIGH-02` / MySQL table options.  
**Phase 2 Status:** **HOLD** (Live isolated MySQL 8.0+ validation & `OQ-INF-004` production collation confirmation still required before opening Phase 2).

---

## 1. Exact Files Changed / Added

### Modified Tracked Files (Uncommitted, Awaiting Review)
1. [`model.py`](../../model.py) — Updated only Accounts-owned models `AccOrgMember`, `AccInvitation`, and `AccActivationRequest` (lines 5688–6386), removed unused `_AccConcatColon`, `_SaComputed`, `_sa_and`, `_sa_case`, and `_sa_column` generated-key helpers. Left all CRM models and unrelated `Acc*` models untouched.
2. [`accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py`](../../accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py) — Remediated initial table DDL for MySQL compatibility (replaced generated `*_slot_key` / `pending_req_key` columns with nullable sentinel columns, composite `UNIQUE` indexes, `CHECK` constraints, and `mysql_engine="InnoDB"`, `mysql_charset="utf8mb4"`, `mysql_row_format="DYNAMIC"` on affected tables + `acc_oauth_identity`; removed `_AccConcatColon` import).
3. [`accounts/tests/test_models.py`](../../accounts/tests/test_models.py) — Expanded unit, ORM flush/reload, DB `CHECK` constraint, `ON DELETE CASCADE`, and multi-threaded concurrent duplicate insertion tests for sentinels.
4. [`accounts/tests/test_migrations_isolation.py`](../../accounts/tests/test_migrations_isolation.py) — Updated head revision assertion (`b2c3d4e5f6a7`), added `version_table="acc_alembic_version"` + strict empty autogenerate diff assertion (`acc_ops == []`), verified sentinel columns/constraints, and added legacy `0e811e5` SQLite schema upgrade convergence test.
5. [`docs/accounts/BLOCKER_01_REMEDIATION_DESIGN.md`](./BLOCKER_01_REMEDIATION_DESIGN.md) — Updated header status, Phase 2 gate decision, and added Section 7 summarizing implementation results.

### Newly Created Files (Untracked, Awaiting Review)
6. [`accounts/migrations/versions/b2c3d4e5f6a7_remediate_acc_blocker_01_sentinels.py`](../../accounts/migrations/versions/b2c3d4e5f6a7_remediate_acc_blocker_01_sentinels.py) — Corrective / convergence Alembic revision (`down_revision = "a1b2c3d4e5f6"`) for Phase 1.2 Option A.
7. [`accounts/tests/test_mysql_validation.py`](../../accounts/tests/test_mysql_validation.py) — Isolated disposable MySQL 8.0+ validation test suite (gated behind `ACCOUNTS_TEST_MYSQL_URL` + `ACCOUNTS_ALLOW_DESTRUCTIVE_MYSQL_TEST=1`).
8. [`docs/accounts/PHASE_1_2_IMPLEMENTATION_REPORT.md`](./PHASE_1_2_IMPLEMENTATION_REPORT.md) — This implementation report.

*(Pre-existing unrelated files left untouched: untracked `docs/accounts/MYSQL_COMPATIBILITY_REVIEW.md` from Phase 1.1 and modified `routes/__pycache__/leads.cpython-313.pyc`.)*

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

| Check | Command | Outcome | Notes |
|---|---|---|---|
| **Accounts Full Suite** | `python -m pytest -v -p no:cacheprovider accounts/tests/` | **38 passed, 1 skipped** (`202.09s`) | Executed after final code/test edits. Covers app factory, config/dotenv/Redis isolation, 5-layer CRM read-only guard, migration isolation + zero autogenerate drift + legacy `0e811e5` upgrade, active/suspended/removed memberships, invitation pending/accepted/expired/revoked transitions, activation request pending/approved/rejected/expired/cancelled transitions, ORM flush/reload, DB `CHECK` enforcement, `ON DELETE CASCADE`, and 2-thread concurrent duplicate insertion on SQLite. The 1 skipped test is `accounts/tests/test_mysql_validation.py`. |
| **Syntax Compilation** | `python -m py_compile model.py accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py accounts/migrations/versions/b2c3d4e5f6a7_remediate_acc_blocker_01_sentinels.py accounts/tests/test_models.py accounts/tests/test_migrations_isolation.py accounts/tests/test_mysql_validation.py` | **Passed (`exit 0`)** | Executed after final code/migration/test edits. |
| **CRM Regression (`SaaS CSRF`)** | `python -m pytest -v -p no:cacheprovider tests/test_saas_csrf_security.py` | **5 passed** (`14.53s`) | Confirms shared `model.py` imports and CRM CSRF app tests remain unaffected. |
| **CRM Dynamic Lead Tests** | `python -m pytest -q -p no:cacheprovider tests/test_lead_dynamic_workflow.py` | **4 setup errors (`OperationalError 2003`)** | Skipped execution at setup because `test_lead_dynamic_workflow.py` attempts to connect to `mysql+pymysql://root:***@localhost/crm_db` and no MySQL server is running locally (`127.0.0.1:3306` / `3307` `CLOSED`). |
| **Git Whitespace / Diff Check** | `git diff --check` | **Passed (`exit 0`)** | No whitespace/conflict-marker errors. |
| **Isolated MySQL 8.0+ Validation** | `accounts/tests/test_mysql_validation.py` (localhost port check `127.0.0.1:3306` / `3307`) | **NOT EXECUTED (Skipped — No Local MySQL Server)** | Both localhost MySQL ports `3306` and `3307` returned `CLOSED (10035)`. Production DB was strictly NOT touched. **Server-side MySQL validation is NOT claimed.** |

---

## 5. Remaining Blockers & Phase 2 Readiness

1. **OPEN GATE — Live Isolated MySQL 8.0+ Validation (`test_mysql_validation.py`):**
   Before closing Phase 1.2 or starting Phase 2, provision an isolated disposable MySQL 8.0+ database and execute:
   ```powershell
   $env:ACCOUNTS_ALLOW_DESTRUCTIVE_MYSQL_TEST = "1"
   $env:ACCOUNTS_TEST_MYSQL_URL = "mysql+pymysql://<user>:<pass>@<disposable_host>:<port>/<disposable_schema>?charset=utf8mb4"
   python -m pytest -v -p no:cacheprovider accounts/tests/test_mysql_validation.py
   ```
   Confirm zero skips/failures across all 8 steps (`upgrade head`, `SHOW CREATE TABLE` inspection, constraint validation, concurrent duplicate rejection, sentinel transitions + `CHECK` error `3819`, `ON DELETE CASCADE`, `downgrade base`, and re-`upgrade head`).
2. **OPEN PREREQUISITE (`OQ-INF-004`) — Production MySQL Version & `crm_db` Collation:**
   Verify production MySQL server version (`>= 8.0.16` vs `5.7.x`) and `crm_db` character set/collation before production rollout, then align `mysql_collate` uniformly across `acc_*` tables if needed.
3. **Phase 2 Readiness Decision:** **HOLD** — Phase 2 (Authentication, OAuth, Session, and Route implementation) must wait until live isolated MySQL 8.0+ validation passes and changes are reviewed/approved for commit.
