# GlassEntials Accounts — Phase 1.2 BLOCKER-01 Schema Remediation Design

**Document Status:** Option A Implemented & Verified (SQLite + Isolated MySQL 8.0.42 Passed; Phase 2 HOLD)
**Repository:** `Glass-Entials/CRM-Glass-Entials` (`main` @ `81f8253653a05bfacd2723a4f172fb4c2337f147`)  
**Scope:** Design remediation for `BLOCKER-01` (MySQL `ERROR 3104` / `ERROR 1215` — `STORED` generated columns whose base columns participate in `ON DELETE CASCADE` foreign keys) and `HIGH-02` (`utf8mb4` index key byte width & explicit `InnoDB` / `utf8mb4` table options) identified in [`docs/accounts/MYSQL_COMPATIBILITY_REVIEW.md`](./MYSQL_COMPATIBILITY_REVIEW.md).  
**Safety Compliance:** Zero files in application code, ORM models (`model.py`), migrations, `.env`, or databases were modified or executed.

---

## 1. Exact Inspected Definitions & Constraints

Source inspected: [`model.py`](../../model.py) (Accounts models block, lines 5680–6316) and [`accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py`](../../accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py) (lines 1–335).

### 1.1 `AccOrgMember` (`acc_org_member`)

- **Base FK Columns participating in generated column:**
  - `acc_organization_id`: `INTEGER NOT NULL`, `FOREIGN KEY (acc_organization_id) REFERENCES acc_organization(id) ON DELETE CASCADE`
  - `acc_user_id`: `INTEGER NOT NULL`, `FOREIGN KEY (acc_user_id) REFERENCES acc_user(id) ON DELETE CASCADE`
- **Other FKs on table:**
  - `invited_by_acc_user_id` -> `acc_user.id` (`ON DELETE SET NULL`)
  - `removed_by_acc_user_id` -> `acc_user.id` (`ON DELETE SET NULL`)
- **Generated Column (`active_slot_key`):**
  ```sql
  active_slot_key VARCHAR(64) GENERATED ALWAYS AS (
    CASE
      WHEN (status IN ('active', 'suspended'))
      THEN CONCAT(acc_organization_id, ':', acc_user_id)
    END
  ) STORED NULL
  ```
- **Unique Constraints & Indexes:**
  - `uq_acc_member_active_slot` on `(active_slot_key)`
  - `ix_acc_member_user_status`, `ix_acc_member_org_user`, `ix_acc_member_org_role_status`
- **Conflict Root Cause:** Both base columns (`acc_organization_id`, `acc_user_id`) have `ON DELETE CASCADE` foreign keys, which MySQL rejects when a `STORED` generated column references them (`ER_WRONG_FK_OPTION_FOR_GENERATED_COLUMN` / `ERROR 3104` or `ERROR 1215`).

### 1.2 `AccInvitation` (`acc_invitation`)

- **Base FK Column participating in generated column:**
  - `acc_organization_id`: `INTEGER NOT NULL`, `FOREIGN KEY (acc_organization_id) REFERENCES acc_organization(id) ON DELETE CASCADE`
- **Other Non-FK Columns in generated column:** `email`, `accepted_at`, `revoked_at`
- **Other FKs on table:**
  - `invited_by_acc_user_id` -> `acc_user.id` (`ON DELETE SET NULL`)
  - `invited_by_crm_user_id` -> `user.id` (`ON DELETE SET NULL`)
  - `accepted_by_acc_user_id` -> `acc_user.id` (`ON DELETE SET NULL`)
- **Generated Column (`pending_slot_key`):**
  ```sql
  pending_slot_key VARCHAR(192) GENERATED ALWAYS AS (
    CASE
      WHEN (accepted_at IS NULL AND revoked_at IS NULL)
      THEN CONCAT(acc_organization_id, ':', email)
    END
  ) STORED NULL
  ```
- **Unique Constraints & Indexes:**
  - `uq_acc_invite_token_hash` on `(token_hash VARCHAR(64))`
  - `uq_acc_invite_pending_slot` on `(pending_slot_key VARCHAR(192))` (`768 bytes` under `utf8mb4` -> also triggers `HIGH-02` warning against legacy `767 B` `innodb_large_prefix=OFF` limits)
  - `ix_acc_invite_org_email`, `ix_acc_invite_expires`
- **Conflict Root Cause:** `acc_organization_id` is a base column of the `STORED` generated column `pending_slot_key` and has `ON DELETE CASCADE`.

### 1.3 `AccActivationRequest` (`acc_activation_request`)

- **Base FK Columns participating in generated column:**
  - `crm_organization_id`: `INTEGER NOT NULL`, `FOREIGN KEY (crm_organization_id) REFERENCES organization(id) ON DELETE RESTRICT`
  - `requester_acc_user_id`: `INTEGER NOT NULL`, `FOREIGN KEY (requester_acc_user_id) REFERENCES acc_user(id) ON DELETE CASCADE`
- **Other FKs on table:**
  - `reviewed_by_crm_user_id` -> `user.id` (`ON DELETE SET NULL`)
- **Generated Column (`pending_req_key`):**
  ```sql
  pending_req_key VARCHAR(64) GENERATED ALWAYS AS (
    CASE
      WHEN (status = 'pending')
      THEN CONCAT(crm_organization_id, ':', requester_acc_user_id)
    END
  ) STORED NULL
  ```
- **Unique Constraints & Indexes:**
  - `uq_acc_act_req_pending` on `(pending_req_key)`
  - `ix_acc_act_req_crm_org_status`, `ix_acc_act_req_requester`
- **Conflict Root Cause:** `requester_acc_user_id` is a base column of the `STORED` generated column `pending_req_key` and uses `ON DELETE CASCADE`. (`crm_organization_id` already uses `ON DELETE RESTRICT`.)

### 1.4 `AccOAuthIdentity` (`acc_oauth_identity`) — Scope for `HIGH-02`

- **Relevant Columns & Constraints:**
  - `provider` (`ENUM('google', 'microsoft')`), `provider_subject_id` (`VARCHAR(255)`), `acc_user_id` (`INTEGER NOT NULL`, FK `acc_user.id`)
  - `uq_acc_oauth_provider_sub` on `(provider, provider_subject_id)` -> worst-case `utf8mb4` key length `1 + (255 * 4) = 1021 bytes` (exceeds legacy `767 B`, fits comfortably within `3072 B` under `ROW_FORMAT=DYNAMIC` / MySQL `5.7.7+` / `8.0+`).
  - `uq_acc_oauth_user_provider` on `(acc_user_id, provider)`.

---

## 2. Official MySQL Generated-Column & Foreign-Key Rules

Per the official **MySQL 8.0 / 5.7 Reference Manual** (*13.1.20.5 FOREIGN KEY Constraints* / *Generated Columns*):

1. *"A foreign key constraint on a stored generated column cannot use `CASCADE`, `SET NULL`, or `SET DEFAULT` as `ON UPDATE` referential actions, nor can it use `SET NULL` or `SET DEFAULT` as `ON DELETE` referential actions."*
2. *"A foreign key constraint on the base column of a stored generated column cannot use `CASCADE`, `SET NULL`, or `SET DEFAULT` as `ON UPDATE` or `ON DELETE` referential actions."* -> Violating this produces **`ERROR 3104` (`ER_WRONG_FK_OPTION_FOR_GENERATED_COLUMN`)** or **`ERROR 1215` (`ER_CANNOT_ADD_FOREIGN`)**.
3. *"A foreign key constraint cannot reference a virtual generated column."*
4. For `VIRTUAL` generated columns with secondary/`UNIQUE` indexes (MySQL `5.7.8+` / `8.0+`): InnoDB materializes index values inside the secondary index (`MVCC`-logged). However, because `ON DELETE CASCADE` on a parent updates/deletes child rows automatically inside InnoDB foreign-key cascade handling, real-world `ON DELETE CASCADE` + `UNIQUE`-indexed `VIRTUAL` column behavior must not be assumed error-free without executing a live MySQL 8.0 integration test.

---

## 3. Evaluation of Remediation Strategies

### Option A — Nullable Integer Sentinel Columns (Standard Composite `UNIQUE`)

Replace computed string keys (`active_slot_key`, `pending_slot_key`, `pending_req_key`) with nullable `TINYINT` sentinel columns (`1` when slot is active/pending, `NULL` when inactive/removed/accepted/revoked/resolved) paired with composite `UNIQUE` constraints on the natural key columns + sentinel.

#### Proposed Columns & Constraints

1. **`acc_org_member`:**
   - Replace `active_slot_key` with `active_slot_sentinel TINYINT NULL DEFAULT 1`.
   - Active rule: `active_slot_sentinel = 1` when `status IN ('active', 'suspended')`; `active_slot_sentinel IS NULL` when `status = 'removed'`.
   - Composite unique constraint: `UNIQUE KEY uq_acc_member_active_slot (acc_organization_id, acc_user_id, active_slot_sentinel)`.
   - Defense-in-depth invariant (MySQL `8.0.16+` / SQLite `3.x`):
     ```sql
     CONSTRAINT ck_acc_member_active_sentinel CHECK (
       (status IN ('active', 'suspended') AND active_slot_sentinel = 1)
       OR (status = 'removed' AND active_slot_sentinel IS NULL)
     )
     ```
2. **`acc_invitation`:**
   - Replace `pending_slot_key` (`VARCHAR(192)`) with `pending_slot_sentinel TINYINT NULL DEFAULT 1`.
   - Active rule: `pending_slot_sentinel = 1` when `accepted_at IS NULL AND revoked_at IS NULL`; `pending_slot_sentinel IS NULL` when `accepted_at IS NOT NULL OR revoked_at IS NOT NULL`.
   - Composite unique constraint: `UNIQUE KEY uq_acc_invite_pending_slot (acc_organization_id, email, pending_slot_sentinel)`.
   - Index byte-width improvement: `(acc_organization_id [4 B], email VARCHAR(150)*4 [600 B], pending_slot_sentinel [1 B])` = `~605 B` (down from `768 B`), fitting even legacy `767 B` limits! (Note: inspect exact `email` column width in `AccInvitation` when writing the remediation PR to confirm `<= 190` chars; under `email VARCHAR(190)` max is `~765 B`).
   - Defense-in-depth invariant (MySQL `8.0.16+` / SQLite `3.x`):
     ```sql
     CONSTRAINT ck_acc_invite_pending_sentinel CHECK (
       (accepted_at IS NULL AND revoked_at IS NULL AND pending_slot_sentinel = 1)
       OR ((accepted_at IS NOT NULL OR revoked_at IS NOT NULL) AND pending_slot_sentinel IS NULL)
     )
     ```
3. **`acc_activation_request`:**
   - Replace `pending_req_key` with `pending_req_sentinel TINYINT NULL DEFAULT 1`.
   - Active rule: `pending_req_sentinel = 1` when `status = 'pending'`; `pending_req_sentinel IS NULL` when `status IN ('approved', 'rejected', 'expired', 'cancelled')`.
   - Composite unique constraint: `UNIQUE KEY uq_acc_act_req_pending (crm_organization_id, requester_acc_user_id, pending_req_sentinel)`.
   - Defense-in-depth invariant (MySQL `8.0.16+` / SQLite `3.x`):
     ```sql
     CONSTRAINT ck_acc_act_req_pending_sentinel CHECK (
       (status = 'pending' AND pending_req_sentinel = 1)
       OR (status <> 'pending' AND pending_req_sentinel IS NULL)
     )
     ```

#### Proposed MySQL DDL (Option A)

```sql
-- 1. acc_org_member (Option A)
ALTER TABLE acc_org_member
  DROP INDEX uq_acc_member_active_slot,
  DROP COLUMN active_slot_key,
  ADD COLUMN active_slot_sentinel TINYINT NULL DEFAULT 1 AFTER status,
  ADD UNIQUE KEY uq_acc_member_active_slot (acc_organization_id, acc_user_id, active_slot_sentinel),
  ADD CONSTRAINT ck_acc_member_active_sentinel CHECK (
    (status IN ('active', 'suspended') AND active_slot_sentinel = 1)
    OR (status = 'removed' AND active_slot_sentinel IS NULL)
  );

-- 2. acc_invitation (Option A)
ALTER TABLE acc_invitation
  DROP INDEX uq_acc_invite_pending_slot,
  DROP COLUMN pending_slot_key,
  ADD COLUMN pending_slot_sentinel TINYINT NULL DEFAULT 1 AFTER revoked_at,
  ADD UNIQUE KEY uq_acc_invite_pending_slot (acc_organization_id, email, pending_slot_sentinel),
  ADD CONSTRAINT ck_acc_invite_pending_sentinel CHECK (
    (accepted_at IS NULL AND revoked_at IS NULL AND pending_slot_sentinel = 1)
    OR ((accepted_at IS NOT NULL OR revoked_at IS NOT NULL) AND pending_slot_sentinel IS NULL)
  );

-- 3. acc_activation_request (Option A)
ALTER TABLE acc_activation_request
  DROP INDEX uq_acc_act_req_pending,
  DROP COLUMN pending_req_key,
  ADD COLUMN pending_req_sentinel TINYINT NULL DEFAULT 1 AFTER status,
  ADD UNIQUE KEY uq_acc_act_req_pending (crm_organization_id, requester_acc_user_id, pending_req_sentinel),
  ADD CONSTRAINT ck_acc_act_req_pending_sentinel CHECK (
    (status = 'pending' AND pending_req_sentinel = 1)
    OR (status <> 'pending' AND pending_req_sentinel IS NULL)
  );
```
*(Note: Because `a1b2c3d4e5f6_create_acc_phase1_tables.py` has NOT yet been applied to MySQL and is currently blocked on `CREATE TABLE`, Option A should be folded directly into clean `CREATE TABLE` DDL or an amended unapplied Phase 1 migration before first MySQL `upgrade`.)*

#### Behavioral Analysis (Option A)

- **Active vs. Inactive Rows:**
  - Two active memberships `(org=1, user=7, sentinel=1)` and `(org=1, user=7, sentinel=1)` match identically and trigger InnoDB duplicate-key error (`1062 ER_DUP_ENTRY`).
  - Historical removed rows `(org=1, user=7, sentinel=NULL)` and `(org=1, user=7, sentinel=NULL)` contain `NULL` in the indexed tuple.
- **NULL Uniqueness Behavior (MySQL & SQLite):**
  - Standard SQL, InnoDB (`NULLS DISTINCT`), and SQLite treat `NULL != NULL` in composite `UNIQUE` indexes. Therefore, **unlimited inactive/removed/revoked/expired rows** for the same `(org_id, user_id)` or `(org_id, email)` coexist peacefully while strictly permitting **at most one** active/pending row (`sentinel = 1`).
- **Concurrent Insert Behavior:**
  - Two concurrent `INSERT`s for the same `(org_id, user_id, 1)` acquire InnoDB next-key/gap locks and serialize on `uq_acc_member_active_slot`: the first commits, the second fails deterministically with `IntegrityError` (`1062`), even under `READ COMMITTED` or `REPEATABLE READ`.
  - **Caveat on `email` collation / case:** `pending_slot_key` previously hashed/concatenated `email`; under Option A, `(acc_organization_id, email, pending_slot_sentinel)` enforces case-insensitivity under MySQL `utf8mb4_*_ci` collations automatically, whereas SQLite requires lowercase normalization at the application/ORM layer (already needed for `email`).
- **ORM Insert/Update Behavior & Sentinel Synchronization Risk:**
  - Because regular columns are not DB-computed on `UPDATE`, if application code updates `member.status = 'removed'` without setting `active_slot_sentinel = None`, the constraint would remain occupied (or `CHECK` would fail if enforced).
  - **Mitigation:** Enforce automatic synchronization cleanly in `model.py` via SQLAlchemy `@validates('status', 'accepted_at', 'revoked_at')` + `event.listen(Session, 'before_flush', ...)` (or hybrid setter properties) **plus** the MySQL `8.0.16+` / SQLite `CHECK` constraints above so out-of-sync writes fail loudly at the DB boundary too!
- **Original `ON DELETE CASCADE` Preservation:**
  - **100% preserved.** None of `acc_org_member`, `acc_invitation`, or `acc_activation_request` use any generated column under Option A, so all original `ON DELETE CASCADE` and `ON DELETE SET NULL` foreign keys remain valid across all MySQL versions (`5.5`–`8.4`) and SQLite.

---

### Option B — Change Affected Foreign Keys to `ON DELETE RESTRICT`

Retain `STORED` generated columns (`active_slot_key`, `pending_slot_key`, `pending_req_key`) and change all participating base FKs from `ON DELETE CASCADE` to `ON DELETE RESTRICT` (explicitly matching `AccActivationRequest.crm_organization_id` which already uses `ON DELETE RESTRICT`).

#### Affected Foreign Keys

1. `acc_org_member.acc_organization_id` -> `acc_organization.id`: change `ON DELETE CASCADE` -> `ON DELETE RESTRICT`
2. `acc_org_member.acc_user_id` -> `acc_user.id`: change `ON DELETE CASCADE` -> `ON DELETE RESTRICT`
3. `acc_invitation.acc_organization_id` -> `acc_organization.id`: change `ON DELETE CASCADE` -> `ON DELETE RESTRICT`
4. `acc_activation_request.requester_acc_user_id` -> `acc_user.id`: change `ON DELETE CASCADE` -> `ON DELETE RESTRICT`

#### Proposed MySQL DDL Diff (Option B)

```sql
-- Keeps STORED generated columns exactly as currently defined in a1b2c3d4e5f6,
-- changing only the 4 FK clauses below:

-- acc_org_member:
FOREIGN KEY (acc_organization_id) REFERENCES acc_organization (id) ON DELETE RESTRICT,
FOREIGN KEY (acc_user_id) REFERENCES acc_user (id) ON DELETE RESTRICT

-- acc_invitation:
FOREIGN KEY (acc_organization_id) REFERENCES acc_organization (id) ON DELETE RESTRICT

-- acc_activation_request:
FOREIGN KEY (requester_acc_user_id) REFERENCES acc_user (id) ON DELETE RESTRICT
```

#### Behavioral & Workflow Impact (Option B)

- **Deletion Workflows Changed:** Any `DELETE FROM acc_organization WHERE id = ?` or `DELETE FROM acc_user WHERE id = ?` will fail with `IntegrityError` (`1451 ER_ROW_IS_REFERENCED_2`) whenever at least one row exists in `acc_org_member`, `acc_invitation`, or `acc_activation_request`. Note: `acc_org_workspace` and `acc_oauth_identity` would still cascade unless aligned consistently.
- **Application-Level Cleanup Required:** Unactivated test organizations, draft cleanups, GDPR/test user teardown, or failed onboarding rollbacks that relied on parent deletion cascading into `acc_org_member` / `acc_invitation` / `acc_activation_request` must explicitly delete child records first in dependency order (and SQLAlchemy `relationship(..., cascade=...)` must not assume DB-side cascades on bulk SQL deletes).
- **Orphaned Records Risk:** Low if `RESTRICT` prevents parent deletion, **except** if partial manual/application child cleanup leaves sibling children behind (`acc_audit_log`, `acc_org_workspace`) or breaks test fixtures using `session.delete(org)`. Conversely, for **accounting/financial audit compliance**, preventing accidental `DELETE CASCADE` of organization membership/audit history is often desirable!
- **Remaining Limitations of Option B:**
  - Does **not** eliminate `STORED` generated columns -> retains hard dependency on MySQL `>= 5.7.6`.
  - Leaves `acc_invitation.pending_slot_key VARCHAR(192)` (`768 B` under `utf8mb4`), so `HIGH-02` still requires `ROW_FORMAT=DYNAMIC` (`innodb_large_prefix=ON`, MySQL `>= 5.7.7`).
  - Changes Phase 1 approved cascade semantics (`ON DELETE CASCADE` in `model.py` / `a1b2c3d4e5f6`).

---

### Option C — `VIRTUAL` Generated Columns (`persisted=False`)

Change `persisted=True` (`STORED`) to `persisted=False` (`VIRTUAL`) in `_SaComputed(...)` across `AccOrgMember`, `AccInvitation`, and `AccActivationRequest`, keeping `active_slot_key`, `pending_slot_key`, `pending_req_key` and keeping `ON DELETE CASCADE`.

#### Proposed MySQL DDL Diff (Option C)

```sql
-- acc_org_member
active_slot_key VARCHAR(64) GENERATED ALWAYS AS (
  CASE WHEN (status IN ('active', 'suspended')) THEN CONCAT(acc_organization_id, ':', acc_user_id) END
) VIRTUAL NULL

-- acc_invitation
pending_slot_key VARCHAR(192) GENERATED ALWAYS AS (
  CASE WHEN (accepted_at IS NULL AND revoked_at IS NULL) THEN CONCAT(acc_organization_id, ':', email) END
) VIRTUAL NULL

-- acc_activation_request
pending_req_key VARCHAR(64) GENERATED ALWAYS AS (
  CASE WHEN (status = 'pending') THEN CONCAT(crm_organization_id, ':', requester_acc_user_id) END
) VIRTUAL NULL
```

#### MySQL Documentation & Behavioral Analysis (Option C)

- **Secondary Indexes on `VIRTUAL` Columns:** Supported in MySQL `5.7.8+` and `8.0+` InnoDB (MySQL materializes virtual column values inside the secondary `UNIQUE` index record itself while avoiding clustered-row storage). SQLite `3.31.0+` also supports `VIRTUAL` generated columns with `UNIQUE` constraints (verified locally on SQLite `3.45.3` during Phase 1.1).
- **Foreign Keys vs. `VIRTUAL` Columns:**
  - MySQL explicitly states: *"A foreign key constraint cannot reference a virtual generated column"* and explicitly attaches the `ON DELETE CASCADE` prohibition to *"the base column of a stored generated column"*.
  - **CRITICAL CAVEAT / RISK:** Because InnoDB *does* maintain secondary `UNIQUE` index entries computed from `ON DELETE CASCADE` base columns whenever a parent `DELETE` cascades to a child row, subtle InnoDB engine restrictions or version-specific bugs around cascading FKs updating secondary indexes on `VIRTUAL` columns cannot be ruled out by documentation reading alone. **Option C must NOT be accepted without executing actual `CREATE TABLE`, `INSERT`, and parent `ON DELETE CASCADE` tests on the target MySQL version (8.0 / 5.7).**
- **Remaining Limitations of Option C:**
  - Still requires MySQL `>= 5.7.8` (secondary indexes on `VIRTUAL` columns) and SQLite `>= 3.31.0`.
  - Still keeps `pending_slot_key VARCHAR(192)` (`768 B`), leaving `HIGH-02` dependent on `ROW_FORMAT=DYNAMIC` (`innodb_large_prefix=ON`).
  - Older MySQL client/backup/schema-diff tools sometimes misparse `GENERATED ALWAYS AS (...) VIRTUAL` expressions or `CONCAT` precedence differences across SQLAlchemy versions.

---

## 4. Eight-Criteria Comparison Matrix

| Criterion | Option A: Nullable Sentinel Columns (`TINYINT NULL DEFAULT 1`) | Option B: `ON DELETE RESTRICT` on Base FKs (`STORED` retained) | Option C: `VIRTUAL` Generated Columns (`persisted=False`) |
|---|---|---|---|
| **1. MySQL Compatibility** | **Highest.** Works identically on MySQL 5.5, 5.6, 5.7, 8.0, 8.4, MariaDB, and all SQLite 3.x versions. Zero generated-column FK restrictions. | **High (MySQL >= 5.7.6).** Eliminates `ERROR 3104` cleanly by removing `CASCADE` on base FKs. Fails on MySQL < 5.7.6. | **Unverified / Conditional (>= 5.7.8).** Doc forbids `STORED` base FK cascades, not `VIRTUAL`, but secondary-index `ON DELETE CASCADE` requires live MySQL testing. |
| **2. Business Semantics Preservation** | **Exact (with `CHECK` + ORM sync).** Enforces max-1 active/pending row & unlimited historical rows while preserving all `ON DELETE CASCADE` rules. | **Partial.** Preserves uniqueness semantics, **but alters** deletion semantics from `CASCADE` to `RESTRICT`. | **Exact** uniqueness and cascade semantics (if live MySQL allows `ON DELETE CASCADE` over indexed `VIRTUAL` columns). |
| **3. Data Integrity** | **Very High** when paired with `CHECK` constraint (`MySQL 8.0.16+`) + ORM `@validates`/`before_flush`; raw SQL bypassing `CHECK` could drift only on MySQL < 8.0.16. | **Highest DB-only integrity.** DB derives key automatically; `RESTRICT` blocks accidental historical data deletion. | **Highest DB-only integrity** (DB computes key automatically on every insert/update). |
| **4. ORM Complexity** | **Low-Medium.** Requires small sentinel sync helper / `@validates` / `before_flush` hook in `model.py` + `CHECK` constraints (removing `_AccConcatColon` & `_SaComputed`). | **Low in `model.py`, Medium in services/tests.** Must inspect & adapt deletion helpers/test cleanup for `RESTRICT`. | **Lowest** (`persisted=False` one-line arg change per column), **only if** MySQL confirms compatibility. |
| **5. Migration Complexity** | **Low** (clean replacement in unapplied `a1b2c3d4e5f6` before production `upgrade`). If applied later on populated DB: backfill sentinel (`1` / `NULL`). | **Lowest** (`ondelete="RESTRICT"` on 4 FKs). Zero extra columns. | **Lowest** (`persisted=False` on 3 columns). Zero extra columns. |
| **6. Performance** | **High.** Tiny 1-byte `TINYINT` sentinel; avoids string `CONCAT` runtime evaluation; shrinks `uq_acc_invite_pending_slot` from `768 B` to `~605 B`. | **Medium-High.** Extra stored string column per row + runtime `CONCAT` on write; `pending_slot_key` stays `768 B`. | **High.** Zero clustered row storage overhead; computes key on index maintenance (`CONCAT` runs on write/index lookup). |
| **7. Concurrency Safety** | **Exact / Deterministic.** InnoDB locks tuple `(org_id, user_id, 1)` on `uq_*` identically to a single-column `UNIQUE` index. | **Exact / Deterministic.** InnoDB locks `uq_*` string key atomically; `RESTRICT` adds shared FK checks on delete. | **Deterministic in theory**, subject to live MySQL 8.0 verification of InnoDB `VIRTUAL` secondary-index locking during FK cascades. |
| **8. Operational Risk** | **Lowest.** No generated-column edge cases, no cascading-delete surprises, resolves `HIGH-02` key width on invitations, safe across MySQL versions/tools. | **Medium.** Can cause unexpected `IntegrityError (1451)` during org/user cleanup if any workflow expects `CASCADE`. | **Medium-High until tested.** Tooling/DDL friction + unverified InnoDB `CASCADE` interaction on `VIRTUAL` secondary indexes. |

---

## 5. `HIGH-02` (`utf8mb4` Index Limits) & Explicit MySQL Table Options

Verified index widths in `a1b2c3d4e5f6_create_acc_phase1_tables.py` under `utf8mb4` (`4 bytes/char`):

1. **`acc_invitation.uq_acc_invite_pending_slot`:**
   - Current: `(pending_slot_key VARCHAR(192))` -> `192 * 4 = 768 bytes` (exceeds legacy `767 B` limit if `innodb_large_prefix=OFF` / `ROW_FORMAT=COMPACT`).
   - **Under Option A:** Replaced by `(acc_organization_id, email, pending_slot_sentinel)`. For `email VARCHAR(150)`: `4 + (150 * 4) + 1 = 605 bytes` — fits even under legacy `767 B` limits (`HIGH-02` eliminated for `acc_invitation`). *(If `email` were > `190` chars, `ROW_FORMAT=DYNAMIC` handles up to `3072 B`.)*
2. **`acc_oauth_identity.uq_acc_oauth_provider_sub`:**
   - Definition: `(provider ENUM('google','microsoft'), provider_subject_id VARCHAR(255))` -> `1 + (255 * 4) = 1021 bytes`.
   - Exceeds legacy `767 B` limit (`< 3072 B` limit in MySQL `5.7.7+` / `8.0+` with `ROW_FORMAT=DYNAMIC`).
   - **Requirement:** Confirm target production MySQL is `>= 5.7.7` / `8.0+` with `innodb_file_per_table=ON`, `innodb_large_prefix=ON` (default/removed-as-always-on in 8.0), and `ROW_FORMAT=DYNAMIC` (default in MySQL `5.7.9+` / `8.0+`). Keeping `provider_subject_id VARCHAR(255)` preserves compliance with OpenID Connect `sub` spec limits (Google `sub` is up to 255 ASCII chars; Microsoft `oid`/`sub` fits comfortably within 255).
3. **Explicit `ENGINE=InnoDB` & `utf8mb4` Collation Alignment:**
   - Phase 1 models/migrations currently omit explicit `mysql_engine`, `mysql_charset`, `mysql_collate`, and `mysql_row_format`.
   - Because `acc_activation_request.crm_organization_id` -> `organization.id`, `acc_invitation.invited_by_crm_user_id` -> `user.id`, and future joins compare string/enum columns across CRM and `acc_*` tables, **explicit table options MUST be added** once `OQ-INF-004` confirms the exact server default engine and `crm_db` collation (e.g., `utf8mb4_unicode_ci` vs `utf8mb4_0900_ai_ci`):
     ```python
     __table_args__ = (
         ...,
         {
             "mysql_engine": "InnoDB",
             "mysql_charset": "utf8mb4",
             "mysql_collate": "<MATCH_CRM_DB_COLLATION>",  # e.g., utf8mb4_unicode_ci or utf8mb4_0900_ai_ci per OQ-INF-004
             "mysql_row_format": "DYNAMIC",
         },
     )
     ```
   - Matching `crm_db`'s exact collation avoids `Illegal mix of collations (ERROR 1267)` on cross-module joins (e.g., matching user/org emails between CRM and Accounts).

---

## 6. Recommended Strategy, Remaining Uncertainties & Phase 2 Gate

### Recommended Choice: **Option A (Nullable Integer Sentinel Columns) + MySQL `8.0.16+` `CHECK` Constraints + Explicit `InnoDB` / `utf8mb4` / `ROW_FORMAT=DYNAMIC`**

1. **Why Option A is recommended:**
   - Completely removes generated columns (`_AccConcatColon` / `_SaComputed`) from all 3 blocked tables, eliminating `ERROR 3104` / `ERROR 1215` across **every** MySQL and SQLite version without changing any approved `ON DELETE CASCADE` foreign keys.
   - Eliminates `HIGH-02` index width (`768 B` -> `~605 B`) on `acc_invitation`.
   - Keeps concurrent duplicate prevention atomic at the InnoDB `UNIQUE` index level.
   - Prevents sentinel drift using **both** ORM synchronization (`@validates` / `before_flush` / service methods) **and** database `CHECK` constraints (`MySQL 8.0.16+` & SQLite).
2. **Acceptable Alternative if `CHECK` constraints are unavailable (MySQL < `8.0.16`) or zero ORM sync code is mandatory:**
   - **Option B (`ON DELETE RESTRICT`)** is the safest fallback **provided** product/architecture explicitly approves replacing `ON DELETE CASCADE` on `acc_org_member`, `acc_invitation`, and `acc_activation_request.requester_acc_user_id` with explicit application-ordered deletion (which also strengthens financial/audit history retention).
   - **Option C (`VIRTUAL`)** should **not** be selected blindly; only consider it if an isolated MySQL test against the exact target MySQL version proves `ON DELETE CASCADE` parent deletes succeed cleanly with `UNIQUE`-indexed `VIRTUAL` columns.

### Remaining Uncertainties Requiring Verification Before Implementation

1. **Production/Target MySQL Version (`OQ-INF-004`):** Needed to confirm whether native `CHECK` constraints (`MySQL >= 8.0.16`) are enforced rather than silently parsed-and-ignored (MySQL `5.7.x` ignores `CHECK` clauses).
2. **`crm_db` Exact Character Set & Collation (`OQ-INF-004`):** Needed before locking `mysql_collate` on `acc_*` tables so joins against `organization` and `user` never hit collation mismatches.
3. **Strict `UNIQUE` Email Case-Sensitivity in `acc_invitation`:** Verify whether SQLite tests also need lowercase normalization enforced on `AccInvitation.email` alongside `@validates`, because MySQL `utf8mb4_*_ci` compares `(org_id, email, 1)` case-insensitively whereas SQLite `BINARY` comparison is case-sensitive unless `COLLATE NOCASE` or lowercase canonicalization is applied (and `AccUser.email` uses lowercase canonicalization).
4. **Whether `AccOrganization` / `AccUser` Should Actually Permit `ON DELETE CASCADE` Long-Term:** While Phase 1 currently defines `CASCADE` on `acc_org_member`, `acc_invitation`, and `acc_activation_request`, Phase 3+ financial ledger tables must never silently cascade-delete. Keeping `CASCADE` for Phase 1 preserves backward-compatible Phase 1 behavior, while financial entities added later should use `RESTRICT`.

### Required Isolated MySQL Validation Tests (Before Removing Phase 2 HOLD)

After implementing the approved option in an implementation PR (NOT in this design step), run an isolated disposable MySQL test suite verifying:
1. Clean `flask --app accounts.wsgi:application db upgrade` from empty/CRM-only schema through Phase 1 `acc_*` revision (`SHOW CREATE TABLE` confirming `ENGINE=InnoDB`, `utf8mb4`, `ROW_FORMAT=DYNAMIC`, and expected constraints).
2. `acc_org_member`: concurrent insert of two `active` memberships for same `(org_id, user_id)` raises `IntegrityError`; transitioning first row to `removed` (`sentinel=NULL`) allows inserting a second `active` membership; `DELETE` of parent `acc_organization` / `acc_user` cascades cleanly without MySQL error.
3. `acc_invitation`: duplicate pending `(org_id, email)` rejected; accepting/revoking (`sentinel=NULL`) allows re-inviting the same email repeatedly; `DELETE` of `acc_organization` cascades cleanly.
4. `acc_activation_request`: duplicate `pending` `(crm_org_id, requester_acc_user_id)` rejected; resolving (`approved`/`rejected`/`expired`/`cancelled`, `sentinel=NULL`) allows re-requesting; `DELETE` of `acc_user` cascades cleanly while `DELETE` of CRM `organization` respects `ON DELETE RESTRICT`.
5. Negative `CHECK` constraint test (on MySQL `8.0.16+`): raw SQL attempting `status='removed'` with `active_slot_sentinel=1` fails with constraint violation (`3819 ER_CHECK_CONSTRAINT_VIOLATED`).
6. Cross-application CRM `models` + `migrations/env.py` autogenerate check (`acc_*` remains strictly isolated from CRM Alembic history).

### Phase 2 Readiness Decision

**PHASE 2 STATUS: HOLD (Phase 1.2 Option A & isolated MySQL 8.0.42 validation complete; awaiting review/commit approval and `OQ-INF-004` production collation verification).**
Do not start Phase 2 (Authentication, OAuth, Session, or Route implementation) until the Phase 1.2 changes are reviewed and approved. Before first production migration, resolve `OQ-INF-004` (confirm production MySQL version `>= 8.0.16` vs `5.7.x` and `crm_db` collation).

---

## 7. Implementation Results (Phase 1.2 Option A)

Implementation details are recorded in [`docs/accounts/PHASE_1_2_IMPLEMENTATION_REPORT.md`](./PHASE_1_2_IMPLEMENTATION_REPORT.md). Summary of implemented changes:

- **`model.py`:** Removed `_AccConcatColon`, `_SaComputed`, `active_slot_key`, `pending_slot_key`, and `pending_req_key`. Replaced them on `AccOrgMember`, `AccInvitation`, and `AccActivationRequest` with nullable `SmallInteger` sentinel columns (`active_slot_sentinel`, `pending_slot_sentinel`, `pending_req_sentinel`), composite `UNIQUE` constraints (`uq_acc_member_active_slot`, `uq_acc_invite_pending_slot`, `uq_acc_act_req_pending`), `CHECK` constraints (`ck_acc_member_active_sentinel`, `ck_acc_invite_pending_sentinel`, `ck_acc_act_req_pending_sentinel`), MySQL table options (`InnoDB`, `utf8mb4`, `DYNAMIC` without inventing `mysql_collate`), and ORM synchronization hooks (`init`, `@validates`, `before_insert`, `before_update`). Notably, static `default=1` / `server_default='1'` were omitted on sentinel columns because SQLAlchemy overwrites or omits `None` on `INSERT` when those defaults are present, which caused inactive/revoked constructor inserts to violate `CHECK`.
- **Migrations:** Remediated [`accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py`](../../accounts/migrations/versions/a1b2c3d4e5f6_create_acc_phase1_tables.py) (fixed both initial `ERROR 3104` on `CREATE TABLE` and `ERROR 1553` on `downgrade()` discovered during live MySQL 8.0.42 validation) and added corrective convergence revision [`accounts/migrations/versions/b2c3d4e5f6a7_remediate_acc_blocker_01_sentinels.py`](../../accounts/migrations/versions/b2c3d4e5f6a7_remediate_acc_blocker_01_sentinels.py) so both fresh MySQL `base -> head` installs and any already-applied `0e811e5` SQLite dev DB upgrade cleanly.
- **Verification:** Ephemeral isolated **MySQL 8.0.42** (`accounts/tests/test_mysql_validation.py`): **1 passed** (`upgrade head`, `SHOW CREATE TABLE`, concurrent InnoDB inserts, sentinel transitions, `CHECK` enforcement, `ON DELETE CASCADE`/`RESTRICT`, `downgrade base`, re-`upgrade head`). Combined SQLite Accounts + CRM regressions (`accounts/tests/`, `tests/test_saas_csrf_security.py`, `tests/test_oms_phase1_models.py`): **51 passed, 1 skipped** (`test_mysql_validation.py` skipped when env vars unset).
