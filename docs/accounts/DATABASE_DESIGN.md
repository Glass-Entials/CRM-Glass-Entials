# GlassEntials Accounts Portal — Database Design & Schema Specification

- **Database:** Shared MySQL 8.0+ (`crm_db`, `InnoDB`, `utf8mb4_unicode_ci`) per `ADR-005`
- **Model Registry (Option A — `ADR-005-A1`):** Accounts ORM models reside in project-root [model.py](file:///e:/projects/CRM%20GlassEntials/model.py) on shared `model.db` (`acc_*` table prefix), with zero `accounts/models/` duplicate registry.
- **Migration History:** Independent `accounts/migrations/` tracked in `acc_alembic_version` (bidirectional `include_object`: Accounts manages `acc_*` only; CRM [migrations/env.py](file:///e:/projects/CRM%20GlassEntials/migrations/env.py) excludes `acc_*`).
- **Ownership Boundary:** Accounts owns all `acc_*` tables exclusively. CRM tables remain CRM-owned (read-only from Accounts; see [SECURITY_MODEL.md](./SECURITY_MODEL.md)).
- **Document Scope:** Phase 1–5 concrete tables implemented in Phase 1 + Phase 6–8 future accounting & subscription design.

---

## 1. Design Principles & Global Conventions

1. **Strict Table Prefix (`acc_`):** Every Accounts-managed table uses the `acc_` prefix so Alembic `include_object` isolates Accounts DDL from CRM's existing tables (`ADR-005`).
2. **Canonical Tenant Mapping (`ADR-001`):** `acc_organization` is the Accounts tenant master. CRM-linked organizations store `crm_organization_id -> organization.id` with a `UNIQUE` constraint (1:1 mapping for linked orgs; multiple `NULL`s permitted for `accounts_only` orgs in MySQL).
3. **Single Lifecycle Source of Truth:** `acc_organization.status` holds workspace lifecycle (`pending_owner`, `active`, `suspended`, `archived`). `acc_org_workspace` stores accounting/fiscal/sync settings cleanly decoupled from commercial billing (`Proposed ADR-013`).
4. **Canonical Identity & Normalization (`ADR-002`, `ADR-008` — R-10 Remediation):**
   - `acc_user.email`: trimmed and lowercased (`email.strip().lower()`).
   - **`acc_user.phone_e164`:** Canonical field name across all schemas, models, APIs, and docs (replaces legacy `phone_number`). Normalized on write and lookup:
     - Strip spaces, hyphens, dots, parentheses.
     - 10 digits matching `^[6-9]\d{9}$` -> `+91<digits>`.
     - 12 digits matching `^91[6-9]\d{9}$` -> `+<digits>`.
     - All others must match strict E.164 `^\+[1-9]\d{6,14}$`.
     - Blank/empty strings normalize to SQL `NULL` so `uq_acc_user_phone_e164` permits multiple OAuth/email users without phone numbers.
5. **Fixed-Point Financials (Section 5.D):** All monetary columns in `acc_*` tables MUST use fixed-point `DECIMAL(14, 2)` (never `FLOAT`).
6. **Cross-Dialect `InnoDB` & Generated Column Compatibility (`OQ-INF-004`):** Parent/child integer keys use signed `INT` matching CRM's `organization.id` and `user.id`. Generated slot columns (`active_slot_key`, `pending_slot_key`, `pending_req_key`) use a cross-dialect SQLAlchemy `Computed(..., persisted=True)` expression compiling to `CONCAT(...)` on MySQL (`>= 5.7.6` / `8.0+`) and `CAST(... AS TEXT) || ...` on SQLite (`>= 3.31`), enabling both local SQLite tests and production MySQL `STORED` constraints.

---

## 2. Phase 1–5 Core Table Definitions (`acc_` Schema)

### 2.1 `acc_user`
- **Purpose:** Independent identity master for GlassEntials Accounts (`ADR-002`).
- **Primary Key:** `id` (`INT AUTO_INCREMENT`)
- **Columns:**
  - `crm_user_id` (`INT NULL`) — Verified optional link to CRM `user.id`
  - `full_name` (`VARCHAR(120) NOT NULL`)
  - `email` (`VARCHAR(150) NOT NULL`) — Lowercased canonical email
  - `phone_e164` (`VARCHAR(20) NULL`) — Canonical E.164 mobile (`+91XXXXXXXXXX`)
  - `password_hash` (`VARCHAR(255) NULL`) — **Argon2id** hash (`NULL` only for OAuth-only users without password yet)
  - `email_verified_at` (`DATETIME NULL`)
  - `phone_verified_at` (`DATETIME NULL`) — Informational metadata only; SMS OTP recovery excluded per `ADR-009`
  - `is_active` (`BOOLEAN NOT NULL DEFAULT 1`)
  - `two_fa_enabled` (`BOOLEAN NOT NULL DEFAULT 0`)
  - `token_version` (`INT NOT NULL DEFAULT 1`) — Incremented on password reset/change or security revocation
  - `last_login_at` (`DATETIME NULL`)
  - `created_at` (`DATETIME NOT NULL`), `updated_at` (`DATETIME NOT NULL`)
- **Foreign Keys:** `FK (crm_user_id) REFERENCES user(id) ON DELETE SET NULL`
- **Unique Constraints:** `uq_acc_user_email (email)`, `uq_acc_user_phone_e164 (phone_e164)`, `uq_acc_user_crm_user_id (crm_user_id)`
- **Indexes:** `ix_acc_user_active (is_active)`
- **Behavior if CRM `user` Deactivated / Archived:** CRM deactivation does **not** cascade-delete `acc_user`; Accounts sessions/memberships remain intact unless explicitly deactivated/unlinked under `OQ-PO-008` policy.

### 2.2 `acc_oauth_identity`
- **Purpose:** Links verified external OAuth providers (Google, Microsoft Entra ID) to `acc_user` (`ADR-008`).
- **Primary Key:** `id` (`INT AUTO_INCREMENT`)
- **Columns:** `acc_user_id` (`INT NOT NULL`), `provider` (`ENUM('google', 'microsoft') NOT NULL`), `provider_subject_id` (`VARCHAR(255) NOT NULL`), `provider_email` (`VARCHAR(150) NOT NULL`), `email_verified` (`BOOLEAN NOT NULL DEFAULT 0`), `linked_at` (`DATETIME NOT NULL`), `last_used_at` (`DATETIME NULL`)
- **Foreign Keys:** `FK (acc_user_id) REFERENCES acc_user(id) ON DELETE CASCADE`
- **Unique Constraints:** `uq_acc_oauth_provider_sub (provider, provider_subject_id)`, `uq_acc_oauth_user_provider (acc_user_id, provider)`
- **Indexes:** `ix_acc_oauth_user (acc_user_id)`
- **Unlink Rule:** Application forbids unlinking the last remaining login method if `acc_user.password_hash IS NULL`.

### 2.3 `acc_password_reset_otp` (R-11 Cryptographic Remediation)
- **Purpose:** Stores single-use, expiring, attempt-limited Email OTP hashes for Email Verification (`email_verify`), Password Reset (`password_reset`, `ADR-009`), and Login 2FA (`login_2fa`).
- **Primary Key:** `id` (`INT AUTO_INCREMENT`)
- **Columns:**
  - `acc_user_id` (`INT NOT NULL`)
  - `purpose` (`ENUM('password_reset', 'email_verify', 'login_2fa') NOT NULL`)
  - `email` (`VARCHAR(150) NOT NULL`)
  - `otp_nonce` (`VARCHAR(32) NOT NULL`) — Per-row CSPRNG hex salt bound into HMAC input
  - `otp_hash` (`VARCHAR(64) NOT NULL`) — **Keyed HMAC-SHA256** hex digest using dedicated `ACCOUNTS_OTP_HMAC_SECRET` (`HMAC(key, f"{purpose}:{acc_user_id}:{email}:{otp_nonce}:{otp_code}")`); never plain SHA-256
  - `attempt_count` (`INT NOT NULL DEFAULT 0`)
  - `max_attempts` (`INT NOT NULL DEFAULT 5`)
  - `expires_at` (`DATETIME NOT NULL`) — `10 minutes` from issuance
  - `used_at` (`DATETIME NULL`)
  - `invalidated_at` (`DATETIME NULL`) — Set on resend supersession or attempt cap lock
  - `created_ip` (`VARCHAR(45) NULL`)
  - `created_at` (`DATETIME NOT NULL`)
- **Foreign Keys:** `FK (acc_user_id) REFERENCES acc_user(id) ON DELETE CASCADE`
- **Indexes:** `ix_acc_otp_lookup (acc_user_id, purpose, used_at, invalidated_at)`, `ix_acc_otp_email_created (email, created_at)`

### 2.4 `acc_organization`
- **Purpose:** Accounts tenant master (`ADR-001`, `ADR-012`).
- **Primary Key:** `id` (`INT AUTO_INCREMENT`)
- **Columns:**
  - `crm_organization_id` (`INT NULL`) — Canonical CRM `organization.id` (`NULL` for `accounts_only`)
  - `name` (`VARCHAR(150) NOT NULL`), `legal_name` (`VARCHAR(200) NULL`), `slug` (`VARCHAR(140) NOT NULL`)
  - `acc_code` (`VARCHAR(16) NOT NULL`) — Unique Accounts identifier (e.g., `ACC-XXXXXXXX`)
  - `origin` (`ENUM('crm_linked', 'accounts_only') NOT NULL`)
  - `status` (`ENUM('pending_owner', 'active', 'suspended', 'archived') NOT NULL DEFAULT 'pending_owner'`)
  - `gstin` (`VARCHAR(15) NULL`), `pan` (`VARCHAR(10) NULL`), `address` (`VARCHAR(500) NULL`), `state_name` (`VARCHAR(100) NULL`), `state_code` (`VARCHAR(5) NULL`)
  - `logo_filename` (`VARCHAR(255) NULL`)
  - `created_by_acc_user_id` (`INT NOT NULL`)
  - `created_at` (`DATETIME NOT NULL`), `updated_at` (`DATETIME NOT NULL`), `archived_at` (`DATETIME NULL`)
- **Foreign Keys:**
  - `FK (crm_organization_id) REFERENCES organization(id) ON DELETE RESTRICT` *(protects linked financial records from CRM hard delete)*
  - `FK (created_by_acc_user_id) REFERENCES acc_user(id) ON DELETE RESTRICT`
- **Unique Constraints:** `uq_acc_org_crm_org_id (crm_organization_id)`, `uq_acc_org_slug (slug)`, `uq_acc_org_code (acc_code)`
- **Indexes:** `ix_acc_org_status (status)`, `ix_acc_org_origin (origin)`
- **Deletion Policy:** Soft-archive only (`status = 'archived'`, `archived_at = utcnow()`); hard `DELETE` forbidden.

### 2.5 `acc_org_workspace`
- **Purpose:** 1:1 accounting configuration, fiscal defaults, and CRM sync state per organization (decoupled from commercial billing under `Proposed ADR-013`).
- **Primary Key:** `id` (`INT AUTO_INCREMENT`)
- **Columns:**
  - `acc_organization_id` (`INT NOT NULL`)
  - `fiscal_year_start_month` (`TINYINT NOT NULL DEFAULT 4`) — `4` = April-March Indian FY
  - `base_currency` (`VARCHAR(3) NOT NULL DEFAULT 'INR'`)
  - `accounting_method` (`ENUM('accrual', 'cash') NOT NULL DEFAULT 'accrual'`)
  - `crm_sync_enabled` (`BOOLEAN NOT NULL DEFAULT 0`)
  - `crm_sync_paused_reason` (`VARCHAR(100) NULL`) — e.g., `'crm_org_suspended'` when linked CRM tenant is inactive
  - `last_crm_sync_at` (`DATETIME NULL`)
  - `activated_at` (`DATETIME NULL`), `activated_by_acc_user_id` (`INT NULL`)
  - `settings_json` (`JSON NULL`)
  - `created_at` (`DATETIME NOT NULL`), `updated_at` (`DATETIME NOT NULL`)
- **Foreign Keys:**
  - `FK (acc_organization_id) REFERENCES acc_organization(id) ON DELETE CASCADE`
  - `FK (activated_by_acc_user_id) REFERENCES acc_user(id) ON DELETE SET NULL`
- **Unique Constraints:** `uq_acc_ws_org (acc_organization_id)`

### 2.6 `acc_org_member` (R-13 History-Preserving Membership & Rejoin Design)
- **Purpose:** M:N tenant membership and organization-scoped RBAC role (`ADR-003`), preserving historical memberships when users leave and later rejoin.
- **Primary Key:** `id` (`INT AUTO_INCREMENT`)
- **Columns:**
  - `acc_organization_id` (`INT NOT NULL`)
  - `acc_user_id` (`INT NOT NULL`)
  - `role` (`ENUM('owner', 'admin', 'accountant', 'finance_executive', 'viewer') NOT NULL`)
  - `status` (`ENUM('active', 'suspended', 'removed') NOT NULL DEFAULT 'active'`)
  - `active_slot_key` (`VARCHAR(64) GENERATED ALWAYS AS (IF(status IN ('active', 'suspended'), CONCAT(acc_organization_id, ':', acc_user_id), NULL)) STORED`) — Enforces DB-level uniqueness for non-removed rows (`active` or `suspended`) while allowing multiple historical `removed` rows (`NULL`) so a user can cleanly rejoin later!
  - `invited_by_acc_user_id` (`INT NULL`)
  - `removed_by_acc_user_id` (`INT NULL`)
  - `removal_reason` (`VARCHAR(255) NULL`)
  - `joined_at` (`DATETIME NOT NULL`), `updated_at` (`DATETIME NOT NULL`), `removed_at` (`DATETIME NULL`)
- **Foreign Keys:**
  - `FK (acc_organization_id) REFERENCES acc_organization(id) ON DELETE CASCADE`
  - `FK (acc_user_id) REFERENCES acc_user(id) ON DELETE CASCADE`
  - `FK (invited_by_acc_user_id) REFERENCES acc_user(id) ON DELETE SET NULL`
  - `FK (removed_by_acc_user_id) REFERENCES acc_user(id) ON DELETE SET NULL`
- **Unique Constraints:** `uq_acc_member_active_slot (active_slot_key)` *(prevents duplicate active memberships AND prevents a `suspended` user from bypassing suspension via invite acceptance; permits historical rejoin)*
- **Indexes:** `ix_acc_member_user_status (acc_user_id, status)`, `ix_acc_member_org_user (acc_organization_id, acc_user_id)`, `ix_acc_member_org_role_status (acc_organization_id, role, status)`

### 2.7 `acc_invitation`
- **Purpose:** Single-use expiring invitations for team onboarding (`ADR-007`) and Designated Owner assignment (`ADR-006`, `ADR-011`).
- **Primary Key:** `id` (`INT AUTO_INCREMENT`)
- **Columns:**
  - `acc_organization_id` (`INT NOT NULL`), `email` (`VARCHAR(150) NOT NULL`), `role` (`ENUM('owner', 'admin', 'accountant', 'finance_executive', 'viewer') NOT NULL`), `invitation_purpose` (`ENUM('member_join', 'designated_owner') NOT NULL DEFAULT 'member_join'`), `token_hash` (`VARCHAR(64) NOT NULL`) — Hex `SHA-256` of `secrets.token_urlsafe(32)`, `pending_slot_key` (`VARCHAR(192) GENERATED ALWAYS AS (IF(accepted_at IS NULL AND revoked_at IS NULL, CONCAT(acc_organization_id, ':', email), NULL)) STORED`) — Prevents duplicate unaccepted active invites per org+email while retaining history of accepted/revoked invites, `invited_by_acc_user_id` (`INT NULL`), `invited_by_crm_user_id` (`INT NULL`), `accepted_by_acc_user_id` (`INT NULL`), `expires_at` (`DATETIME NOT NULL`), `accepted_at` (`DATETIME NULL`), `revoked_at` (`DATETIME NULL`), `created_at` (`DATETIME NOT NULL`)
- **Foreign Keys:**
  - `FK (acc_organization_id) REFERENCES acc_organization(id) ON DELETE CASCADE`
  - `FK (invited_by_acc_user_id) REFERENCES acc_user(id) ON DELETE SET NULL`
  - `FK (invited_by_crm_user_id) REFERENCES user(id) ON DELETE SET NULL`
  - `FK (accepted_by_acc_user_id) REFERENCES acc_user(id) ON DELETE SET NULL`
- **Unique Constraints:** `uq_acc_invite_token_hash (token_hash)`, `uq_acc_invite_pending_slot (pending_slot_key)`
- **Indexes:** `ix_acc_invite_org_email (acc_organization_id, email)`, `ix_acc_invite_expires (expires_at)`

### 2.8 `acc_activation_request`
- **Purpose:** Path B activation requests targeting an existing CRM organization (`ADR-004`, `ADR-006`).
- **Primary Key:** `id` (`INT AUTO_INCREMENT`)
- **Columns:** `crm_organization_id` (`INT NOT NULL`), `requester_acc_user_id` (`INT NOT NULL`), `requested_role` (`ENUM('admin', 'accountant', 'finance_executive', 'viewer') NOT NULL DEFAULT 'accountant'`), `requester_note` (`TEXT NULL`), `status` (`ENUM('pending', 'approved', 'rejected', 'expired', 'cancelled') NOT NULL DEFAULT 'pending'`), `pending_req_key` (`VARCHAR(64) GENERATED ALWAYS AS (IF(status = 'pending', CONCAT(crm_organization_id, ':', requester_acc_user_id), NULL)) STORED`), `reviewed_by_crm_user_id` (`INT NULL`), `designated_owner_email` (`VARCHAR(150) NULL`), `review_note` (`TEXT NULL`), `reviewed_at` (`DATETIME NULL`), `expires_at` (`DATETIME NOT NULL`), `created_at` (`DATETIME NOT NULL`), `updated_at` (`DATETIME NOT NULL`)
- **Foreign Keys:**
  - `FK (crm_organization_id) REFERENCES organization(id) ON DELETE RESTRICT`
  - `FK (requester_acc_user_id) REFERENCES acc_user(id) ON DELETE CASCADE`
  - `FK (reviewed_by_crm_user_id) REFERENCES user(id) ON DELETE SET NULL`
- **Unique Constraints:** `uq_acc_act_req_pending (pending_req_key)`
- **Indexes:** `ix_acc_act_req_crm_org_status (crm_organization_id, status)`, `ix_acc_act_req_requester (requester_acc_user_id, status)`

### 2.9 `acc_handoff_nonce`
- **Purpose:** Atomic single-use replay guard for HMAC-SHA256 signed CRM-to-Accounts handoffs (`ADR-004`).
- **Primary Key:** `id` (`INT AUTO_INCREMENT`)
- **Columns:** `jti` (`VARCHAR(64) NOT NULL`), `handoff_type` (`ENUM('path_a_activate', 'path_b_approve', 'sso_launch') NOT NULL`), `crm_organization_id` (`INT NOT NULL`), `crm_user_id` (`INT NOT NULL`), `expires_at` (`DATETIME NOT NULL`), `consumed_at` (`DATETIME NOT NULL`)
- **Unique Constraints:** `uq_acc_handoff_jti (jti)`
- **Indexes:** `ix_acc_handoff_expires (expires_at)`

### 2.10 `acc_audit_log`
- **Purpose:** Append-only, immutable security, membership, and accounting audit log.
- **Primary Key:** `id` (`INT AUTO_INCREMENT`)
- **Columns:** `acc_organization_id` (`INT NULL`), `actor_acc_user_id` (`INT NULL`), `actor_crm_user_id` (`INT NULL`), `event_type` (`VARCHAR(80) NOT NULL`), `entity_type` (`VARCHAR(80) NULL`), `entity_id` (`VARCHAR(64) NULL`), `summary` (`VARCHAR(255) NOT NULL`), `meta_json` (`JSON NULL`), `ip_address` (`VARCHAR(45) NULL`), `user_agent` (`VARCHAR(255) NULL`), `created_at` (`DATETIME NOT NULL`)
- **Foreign Keys:** None with `CASCADE` delete so audit logs survive soft archival/member removal.
- **Indexes:** `ix_acc_audit_org_created (acc_organization_id, created_at)`, `ix_acc_audit_event (event_type, created_at)`

---

## 3. Phase 7–9 Subscription & Accounting Domain Schema Specification (Section 5.D & 5.E)

These tables are introduced strictly in Phases 7–9 migrations (separate from Phase 1–6 tables above). Every monetary amount uses fixed-point **`DECIMAL(14, 2)`** — zero `FLOAT` columns permitted.

### 3.1 Commercial Subscription Entities (`Proposed ADR-013` — Unapproved Draft Pending `OQ-PO-003`)
- **`acc_plan`**: `id` (`INT PK`), `code` (`VARCHAR(40) UNIQUE`), `name` (`VARCHAR(100) NOT NULL`), `monthly_price_paise` (`BIGINT NOT NULL DEFAULT 0`), `yearly_price_paise` (`BIGINT NOT NULL DEFAULT 0`), `max_users` (`INT NOT NULL DEFAULT 5`), `crm_sync_included` (`BOOLEAN NOT NULL DEFAULT 1`), `features_json` (`JSON NULL`), `is_active` (`BOOLEAN NOT NULL DEFAULT 1`), `created_at`.
- **`acc_subscription`**: `id` (`INT PK`), `acc_organization_id` (`INT NOT NULL UNIQUE FK -> acc_organization.id ON DELETE RESTRICT`), `acc_plan_id` (`INT NOT NULL FK -> acc_plan.id ON DELETE RESTRICT`), `source` (`ENUM('accounts_direct', 'crm_bundled') NOT NULL`), `status` (`ENUM('trial', 'active', 'grace', 'past_due', 'suspended', 'cancelled') NOT NULL`), `billing_cycle` (`ENUM('monthly', 'yearly') NOT NULL`), `trial_ends_at` (`DATETIME NULL`), `current_period_start` (`DATETIME NULL`), `current_period_end` (`DATETIME NULL`), `grace_ends_at` (`DATETIME NULL`), `cancelled_at` (`DATETIME NULL`), `provider_ref` (`VARCHAR(100) NULL`), `created_at`, `updated_at`.

### 3.2 Double-Entry Accounting & Period Control Entities (Phase 7–8)
- **`acc_fiscal_year`**: `id` (`INT PK`), `acc_organization_id` (`INT NOT NULL FK -> acc_organization.id ON DELETE RESTRICT`), `code` (`VARCHAR(16) NOT NULL` e.g. `FY2026-27`), `start_date` (`DATE NOT NULL`), `end_date` (`DATE NOT NULL`), `status` (`ENUM('open', 'closed') NOT NULL DEFAULT 'open'`), `created_at`, `closed_at` (`DATETIME NULL`), `closed_by_acc_user_id` (`INT NULL`).
  - *Constraints:* `uq_acc_fy_org_code (acc_organization_id, code)`, `CHECK (start_date < end_date)`. Service-layer `FOR UPDATE` check guarantees non-overlapping FY dates within `acc_organization_id`.
- **`acc_accounting_period`**: `id` (`INT PK`), `acc_organization_id` (`INT NOT NULL FK -> acc_organization.id ON DELETE RESTRICT`), `acc_fiscal_year_id` (`INT NOT NULL FK -> acc_fiscal_year.id ON DELETE RESTRICT`), `period_number` (`TINYINT NOT NULL`, `1..12`), `name` (`VARCHAR(30) NOT NULL`), `start_date` (`DATE NOT NULL`), `end_date` (`DATE NOT NULL`), `status` (`ENUM('open', 'closed', 'locked') NOT NULL DEFAULT 'open'`), `closed_by_acc_user_id`, `locked_by_acc_user_id`, `reopen_reason` (`VARCHAR(255) NULL`).
  - *Constraints:* `uq_acc_period_fy_num (acc_fiscal_year_id, period_number)`, `ix_acc_period_org_dates (acc_organization_id, start_date, end_date)`.
- **`acc_account_group`**: `id` (`INT PK`), `acc_organization_id` (`INT NOT NULL FK -> acc_organization.id ON DELETE RESTRICT`), `parent_group_id` (`INT NULL FK -> acc_account_group.id ON DELETE RESTRICT`), `name` (`VARCHAR(100) NOT NULL`), `primary_category` (`ENUM('asset', 'liability', 'equity', 'income', 'expense') NOT NULL`), `is_system` (`BOOLEAN NOT NULL DEFAULT 0`), `uq_acc_grp_org_name (acc_organization_id, name)`.
- **`acc_ledger_account`**: `id` (`INT PK`), `acc_organization_id` (`INT NOT NULL FK -> acc_organization.id ON DELETE RESTRICT`), `acc_account_group_id` (`INT NOT NULL FK -> acc_account_group.id ON DELETE RESTRICT`), `code` (`VARCHAR(32) NOT NULL`), `name` (`VARCHAR(150) NOT NULL`), `normal_balance` (`ENUM('debit', 'credit') NOT NULL`), `is_control_account` (`BOOLEAN NOT NULL DEFAULT 0`), `is_active` (`BOOLEAN NOT NULL DEFAULT 1`), `created_at`.
  - *Constraints:* `uq_acc_ledger_org_code (acc_organization_id, code)`, `ix_acc_ledger_org_group (acc_organization_id, acc_account_group_id)`.
- **`acc_voucher_sequence`** *(Internal Concurrency Lock Helper)*: `(id, acc_organization_id, acc_fiscal_year_id, voucher_type, prefix, next_number BIGINT)` with `UNIQUE(acc_organization_id, acc_fiscal_year_id, voucher_type)` locked via `SELECT ... FOR UPDATE` inside posting transaction to guarantee gap-safe sequential voucher numbers.
- **`acc_voucher`**: `id` (`INT PK`), `acc_organization_id` (`INT NOT NULL FK -> acc_organization.id ON DELETE RESTRICT`), `acc_fiscal_year_id` (`INT NOT NULL FK`), `acc_accounting_period_id` (`INT NOT NULL FK`), `voucher_type` (`ENUM('journal', 'sales', 'purchase', 'receipt', 'payment', 'contra', 'credit_note', 'debit_note') NOT NULL`), `voucher_number` (`VARCHAR(40) NULL` — assigned strictly at `POSTED` transition, or temporary `DRAFT-...`), `voucher_date` (`DATE NOT NULL`), `status` (`ENUM('draft', 'posted', 'reversed', 'cancelled') NOT NULL DEFAULT 'draft'`), `total_amount` (`DECIMAL(14,2) NOT NULL`), `narration` (`TEXT NULL`), `idempotency_key` (`VARCHAR(64) NULL`), `posted_journal_entry_id` (`INT NULL`), `reversed_by_voucher_id` (`INT NULL`), `created_by_acc_user_id` (`INT NOT NULL`), `posted_by_acc_user_id` (`INT NULL`), `posted_at` (`DATETIME NULL`), `created_at`, `updated_at`.
  - *Constraints:* `uq_acc_voucher_num (acc_organization_id, acc_fiscal_year_id, voucher_type, voucher_number)`, `uq_acc_voucher_idemp (acc_organization_id, idempotency_key)`.
- **`acc_journal_entry`**: `id` (`INT PK`), `acc_organization_id` (`INT NOT NULL FK -> acc_organization.id ON DELETE RESTRICT`), `acc_fiscal_year_id` (`INT NOT NULL FK`), `acc_accounting_period_id` (`INT NOT NULL FK`), `acc_voucher_id` (`INT NOT NULL UNIQUE FK -> acc_voucher.id ON DELETE RESTRICT`), `entry_date` (`DATE NOT NULL`), `total_debit` (`DECIMAL(14,2) NOT NULL`), `total_credit` (`DECIMAL(14,2) NOT NULL`), `status` (`ENUM('posted', 'reversed') NOT NULL DEFAULT 'posted'`), `reverses_journal_entry_id` (`INT NULL FK -> acc_journal_entry.id ON DELETE RESTRICT`), `created_by_acc_user_id` (`INT NOT NULL`), `created_at` (`DATETIME NOT NULL`).
  - *Invariants:* Created strictly in `posted` state; `CHECK (total_debit > 0 AND total_debit = total_credit)`. Application layer enforces immutability — posted `acc_journal_entry` and `acc_journal_line` rows are **never updated or deleted** (corrections happen solely via a counter-reversal journal entry).
- **`acc_journal_line`**: `id` (`INT PK`), `acc_organization_id` (`INT NOT NULL`), `acc_journal_entry_id` (`INT NOT NULL FK -> acc_journal_entry.id ON DELETE RESTRICT`), `acc_ledger_account_id` (`INT NOT NULL FK -> acc_ledger_account.id ON DELETE RESTRICT`), `line_number` (`SMALLINT NOT NULL`), `debit_amount` (`DECIMAL(14,2) NOT NULL DEFAULT 0.00`), `credit_amount` (`DECIMAL(14,2) NOT NULL DEFAULT 0.00`), `description` (`VARCHAR(255) NULL`), `crm_party_type` (`ENUM('customer', 'vendor') NULL`), `crm_party_id` (`INT NULL`).
  - *Invariants:* `CHECK ((debit_amount > 0 AND credit_amount = 0) OR (credit_amount > 0 AND debit_amount = 0))`, `ix_acc_jline_org_acct (acc_organization_id, acc_ledger_account_id)`.

### 3.3 One-Way CRM Sync & Failure Recovery Ledger (Phase 9)
- **`acc_crm_sync_ledger`**:
  - `id` (`INT PK`), `acc_organization_id` (`INT NOT NULL FK -> acc_organization.id ON DELETE RESTRICT`), `crm_organization_id` (`INT NOT NULL`), `source_table` (`ENUM('invoice', 'payment', 'expense', 'vendor_bill', 'vendor_payment') NOT NULL`), `source_record_id` (`INT NOT NULL`), `source_payload_hash` (`VARCHAR(64) NOT NULL`), `acc_voucher_id` (`INT NULL FK -> acc_voucher.id ON DELETE RESTRICT`), `acc_journal_entry_id` (`INT NULL FK -> acc_journal_entry.id ON DELETE RESTRICT`), `sync_status` (`ENUM('synced', 'failed', 'skipped_zero') NOT NULL`), `error_message` (`VARCHAR(500) NULL`), `synced_at` (`DATETIME NOT NULL`), `retried_count` (`INT NOT NULL DEFAULT 0`).
  - *Constraints:* `uq_acc_crm_sync_source (acc_organization_id, source_table, source_record_id)`.
  - *Recovery & Idempotency:* Sync reads CRM record -> computes deterministic normalized `DECIMAL(14,2)` voucher payload -> checks `uq_acc_crm_sync_source` inside DB transaction: `synced` records are skipped idempotently (or flagged for adjustment voucher if CRM source hash changed after sync); `failed` records retain diagnostic error without creating partial journal lines (`ROLLBACK` atomic transaction) and can be retried cleanly without duplicate vouchers.

---

## 4. Finalized Entity Relationship Diagram (`acc_` Phase 1–5 Core)

```mermaid
erDiagram
    CRM_ORG["organization (CRM)"] {
        int id PK
        string unique_code UK
        enum status
    }
    CRM_USER["user (CRM)"] {
        int id PK
        string email UK
        enum role
    }
    ACC_ORG["acc_organization"] {
        int id PK
        int crm_organization_id FK,UK
        string acc_code UK
        string slug UK
        enum origin
        enum status
        int created_by_acc_user_id FK
    }
    ACC_WS["acc_org_workspace"] {
        int id PK
        int acc_organization_id FK,UK
        tinyint fiscal_year_start_month
        enum accounting_method
        bool crm_sync_enabled
    }
    ACC_USER["acc_user"] {
        int id PK
        int crm_user_id FK,UK
        string email UK
        string phone_e164 UK
        datetime email_verified_at
        int token_version
    }
    ACC_OAUTH["acc_oauth_identity"] {
        int id PK
        int acc_user_id FK
        enum provider
        string provider_subject_id
    }
    ACC_OTP["acc_password_reset_otp"] {
        int id PK
        int acc_user_id FK
        enum purpose
        string otp_nonce
        string otp_hash
        int attempt_count
        datetime expires_at
    }
    ACC_MEMBER["acc_org_member"] {
        int id PK
        int acc_organization_id FK
        int acc_user_id FK
        enum role
        enum status
        string active_slot_key UK
    }
    ACC_INVITE["acc_invitation"] {
        int id PK
        int acc_organization_id FK
        string email
        enum role
        enum invitation_purpose
        string token_hash UK
        string pending_slot_key UK
    }
    ACC_ACT_REQ["acc_activation_request"] {
        int id PK
        int crm_organization_id FK
        int requester_acc_user_id FK
        enum requested_role
        enum status
        string pending_req_key UK
    }
    ACC_NONCE["acc_handoff_nonce"] {
        int id PK
        string jti UK
        enum handoff_type
        int crm_organization_id
        datetime consumed_at
    }
    ACC_AUDIT["acc_audit_log"] {
        int id PK
        int acc_organization_id
        int actor_acc_user_id
        string event_type
        datetime created_at
    }

    CRM_ORG |o--o| ACC_ORG : "canonical 1:0..1 link"
    CRM_USER |o--o| ACC_USER : "optional verified link"
    ACC_ORG ||--|| ACC_WS : "1:1 workspace config"
    ACC_USER ||--o{ ACC_OAUTH : "has OAuth identities"
    ACC_USER ||--o{ ACC_OTP : "receives HMAC OTPs"
    ACC_ORG ||--o{ ACC_MEMBER : "active + historical members"
    ACC_USER ||--o{ ACC_MEMBER : "belongs to orgs (M:N)"
    ACC_ORG ||--o{ ACC_INVITE : "sends invitations"
    ACC_USER ||--o{ ACC_ACT_REQ : "requests Path B"
    CRM_ORG ||--o{ ACC_ACT_REQ : "target CRM org"
    CRM_USER |o--o{ ACC_ACT_REQ : "approves/rejects"
    ACC_ORG |o--o{ ACC_AUDIT : "logged events"
```
