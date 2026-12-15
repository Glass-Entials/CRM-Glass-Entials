# GlassEntials Accounts Portal — Database Design & Schema Specification

**Database:** Shared MySQL 8.0+ (`crm_db`, `InnoDB`, `utf8mb4`) per `ADR-005`  
**Migration History:** Independent `accounts/migrations/` tracked in `acc_alembic_version`  
**Ownership Boundary:** Accounts owns all `acc_*` tables exclusively. CRM tables remain exclusively CRM-owned (read-only from Accounts).

---

## 1. Design Principles & Global Conventions

1. **Strict Table Prefix (`acc_`):** Every Accounts-managed table uses the `acc_` prefix so Alembic `include_object` cleanly isolates Accounts DDL from CRM's ~60 tables (`ADR-005`).
2. **Canonical Tenant Mapping (`ADR-001`):** `acc_organization` is the Accounts tenant master. CRM-linked organizations store `crm_organization_id -> organization.id` with a `UNIQUE` constraint (guaranteeing 1:1 mapping for linked orgs while permitting multiple `NULL`s for `accounts_only` orgs in MySQL).
3. **Zero Lifecycle Coupling:** `acc_organization.status` holds the single source of truth for workspace lifecycle (`pending_owner`, `active`, `suspended`, `archived`). `acc_org_workspace` stores configuration and activation audit metadata (`fiscal_year_start_month`, `accounting_method`, `crm_sync_enabled`) rather than duplicating tenant status.
4. **Canonical Identity & Normalization (`ADR-002`, `ADR-008`):**
   - `acc_user.email` is trimmed and lowercased (`email.strip().lower()`) prior to persistence and lookup.
   - `acc_user.phone_number` is normalized to canonical E.164 (defaulting 10-digit Indian numbers to `+91XXXXXXXXXX`) prior to persistence and lookup so `UNIQUE(phone_number)` prevents duplicates across `+9198...`, `9198...`, and `98...` inputs.
5. **Fixed-Point Financials:** All future monetary columns (`acc_*` accounting tables) MUST use `DECIMAL(14, 2)` (never `FLOAT`).
6. **MySQL Compatibility:** Parent/child integer keys use `INT` (`Integer`) matching CRM's `organization.id`, `user.id`, `customer.id`, `vendor.id`, and `order_master.id` (`InnoDB`, `utf8mb4`).

---

## 2. Complete Table Definitions (`acc_` Core Phase 1–6 Tables)

### 2.1 `acc_user`
* **Purpose:** Independent identity master for GlassEntials Accounts (`ADR-002`). Supports email+password, mobile+password, Google/Microsoft OAuth, and optional verified CRM identity linking.
* **Primary Key:** `id` (`INT AUTO_INCREMENT`)
* **Important Columns:**
  * `crm_user_id` (`INT NULL`) — Verified optional link to CRM `user.id`
  * `full_name` (`VARCHAR(120) NOT NULL`)
  * `email` (`VARCHAR(150) NOT NULL`) — Lowercased canonical email
  * `phone_number` (`VARCHAR(20) NULL`) — Normalized E.164 mobile number
  * `password_hash` (`VARCHAR(255) NULL`) — Argon2id hash (nullable only for OAuth-registered users who have not yet set a password)
  * `email_verified_at` (`DATETIME NULL`)
  * `phone_verified_at` (`DATETIME NULL`) — Reserved for future verification; mobile OTP recovery excluded per `ADR-009`
  * `is_active` (`BOOLEAN NOT NULL DEFAULT 1`)
  * `two_fa_enabled` (`BOOLEAN NOT NULL DEFAULT 0`)
  * `token_version` (`INT NOT NULL DEFAULT 1`) — Incremented on password reset/revocation to invalidate stale sessions
  * `last_login_at` (`DATETIME NULL`)
  * `created_at` (`DATETIME NOT NULL`), `updated_at` (`DATETIME NOT NULL`)
* **Foreign Keys:** `FK (crm_user_id) REFERENCES user(id) ON DELETE SET NULL`
* **Unique Constraints:** `uq_acc_user_email (email)`, `uq_acc_user_phone (phone_number)`, `uq_acc_user_crm_user_id (crm_user_id)`
* **Indexes:** `ix_acc_user_active (is_active)`
* **Relationships:** `1:N acc_org_member`, `1:N acc_oauth_identity`, `1:N acc_password_reset_otp`
* **Deletion / Archive Policy:** Soft-disable (`is_active = 0`) only; hard deletion prohibited if linked to `acc_audit_log`, memberships, or financial vouchers.

### 2.2 `acc_oauth_identity`
* **Purpose:** Links verified external OAuth identities (Google, Microsoft Entra ID) to an `acc_user` without sharing CRM `user.oauth_provider*` columns (`ADR-008`).
* **Primary Key:** `id` (`INT AUTO_INCREMENT`)
* **Important Columns:**
  * `acc_user_id` (`INT NOT NULL`)
  * `provider` (`ENUM('google', 'microsoft') NOT NULL`)
  * `provider_subject_id` (`VARCHAR(255) NOT NULL`) — Immutable `sub` (Google) / `id` OID (Microsoft Graph)
  * `provider_email` (`VARCHAR(150) NOT NULL`)
  * `email_verified` (`BOOLEAN NOT NULL DEFAULT 0`)
  * `linked_at` (`DATETIME NOT NULL`), `last_used_at` (`DATETIME NULL`)
* **Foreign Keys:** `FK (acc_user_id) REFERENCES acc_user(id) ON DELETE CASCADE`
* **Unique Constraints:** `uq_acc_oauth_provider_sub (provider, provider_subject_id)`, `uq_acc_oauth_user_provider (acc_user_id, provider)`
* **Indexes:** `ix_acc_oauth_user (acc_user_id)`
* **Deletion / Archive Policy:** Safe to unlink/delete row only if user retains at least one alternative login method (verified password hash or another linked OAuth provider).

### 2.3 `acc_password_reset_otp`
* **Purpose:** Stores single-use, expiring, attempt-limited Email OTP hashes for Password Reset (`ADR-009`), Registration Email Verification (`FR-AUTH-002`), and Login 2FA.
* **Primary Key:** `id` (`INT AUTO_INCREMENT`)
* **Important Columns:**
  * `acc_user_id` (`INT NOT NULL`)
  * `purpose` (`ENUM('password_reset', 'email_verify', 'login_2fa') NOT NULL`)
  * `email` (`VARCHAR(150) NOT NULL`)
  * `otp_hash` (`VARCHAR(255) NOT NULL`) — Hashed 6-digit OTP (`Argon2id` or salted `HMAC-SHA256`)
  * `attempt_count` (`INT NOT NULL DEFAULT 0`)
  * `max_attempts` (`INT NOT NULL DEFAULT 5`)
  * `expires_at` (`DATETIME NOT NULL`)
  * `used_at` (`DATETIME NULL`)
  * `invalidated_at` (`DATETIME NULL`) — Set when superseded by resend or max attempts exceeded
  * `created_ip` (`VARCHAR(45) NULL`)
  * `created_at` (`DATETIME NOT NULL`)
* **Foreign Keys:** `FK (acc_user_id) REFERENCES acc_user(id) ON DELETE CASCADE`
* **Unique Constraints:** None (multiple historical attempts retained for security audit/cooldown checks)
* **Indexes:** `ix_acc_otp_lookup (acc_user_id, purpose, used_at, invalidated_at)`, `ix_acc_otp_email_created (email, created_at)`
* **Deletion / Archive Policy:** Never overwrite silently; mark `used_at` or `invalidated_at`; rows older than 90 days may be purged by maintenance job.

### 2.4 `acc_organization`
* **Purpose:** Accounts tenant master (`ADR-001`, `ADR-012`). Holds both CRM-linked workspaces and Accounts-only businesses.
* **Primary Key:** `id` (`INT AUTO_INCREMENT`)
* **Important Columns:**
  * `crm_organization_id` (`INT NULL`) — Canonical CRM `organization.id` (`NULL` for `accounts_only`)
  * `name` (`VARCHAR(150) NOT NULL`)
  * `legal_name` (`VARCHAR(200) NULL`)
  * `slug` (`VARCHAR(140) NOT NULL`)
  * `acc_code` (`VARCHAR(16) NOT NULL`) — Internal Accounts code (e.g. `ACC-XXXXXXXX`)
  * `origin` (`ENUM('crm_linked', 'accounts_only') NOT NULL`)
  * `status` (`ENUM('pending_owner', 'active', 'suspended', 'archived') NOT NULL DEFAULT 'pending_owner'`)
  * `gstin` (`VARCHAR(15) NULL`), `pan` (`VARCHAR(10) NULL`), `state_name` (`VARCHAR(100) NULL`), `state_code` (`VARCHAR(5) NULL`)
  * `logo_filename` (`VARCHAR(255) NULL`)
  * `created_by_acc_user_id` (`INT NOT NULL`)
  * `created_at` (`DATETIME NOT NULL`), `updated_at` (`DATETIME NOT NULL`)
  * `archived_at` (`DATETIME NULL`)
* **Foreign Keys:**
  * `FK (crm_organization_id) REFERENCES organization(id) ON DELETE RESTRICT`
  * `FK (created_by_acc_user_id) REFERENCES acc_user(id) ON DELETE RESTRICT`
* **Unique Constraints:** `uq_acc_org_crm_org_id (crm_organization_id)`, `uq_acc_org_slug (slug)`, `uq_acc_org_code (acc_code)`
* **Indexes:** `ix_acc_org_status (status)`, `ix_acc_org_origin (origin)`
* **Deletion / Archive Policy:** Soft-archive only (`status = 'archived'`, `archived_at = utcnow()`); hard `DELETE` forbidden to preserve statutory financial audit records.

### 2.5 `acc_org_workspace`
* **Purpose:** 1:1 accounting configuration, fiscal settings, and activation metadata for each `acc_organization`.
* **Primary Key:** `id` (`INT AUTO_INCREMENT`)
* **Important Columns:**
  * `acc_organization_id` (`INT NOT NULL`)
  * `fiscal_year_start_month` (`TINYINT NOT NULL DEFAULT 4`) — `4` = April (Indian FY)
  * `base_currency` (`VARCHAR(3) NOT NULL DEFAULT 'INR'`)
  * `accounting_method` (`ENUM('accrual', 'cash') NOT NULL DEFAULT 'accrual'`)
  * `crm_sync_enabled` (`BOOLEAN NOT NULL DEFAULT 0`)
  * `last_crm_sync_at` (`DATETIME NULL`)
  * `activated_at` (`DATETIME NULL`)
  * `activated_by_acc_user_id` (`INT NULL`)
  * `settings_json` (`JSON NULL`)
  * `created_at` (`DATETIME NOT NULL`), `updated_at` (`DATETIME NOT NULL`)
* **Foreign Keys:**
  * `FK (acc_organization_id) REFERENCES acc_organization(id) ON DELETE CASCADE`
  * `FK (activated_by_acc_user_id) REFERENCES acc_user(id) ON DELETE SET NULL`
* **Unique Constraints:** `uq_acc_ws_org (acc_organization_id)`
* **Deletion / Archive Policy:** Follows `acc_organization` soft-archival (`CASCADE` only if an unactivated/empty draft org is ever purged cleanly).

### 2.6 `acc_org_member`
* **Purpose:** Many-to-many organization membership & organization-scoped RBAC role assignment (`ADR-003`).
* **Primary Key:** `id` (`INT AUTO_INCREMENT`)
* **Important Columns:**
  * `acc_organization_id` (`INT NOT NULL`)
  * `acc_user_id` (`INT NOT NULL`)
  * `role` (`ENUM('owner', 'admin', 'accountant', 'finance_executive', 'viewer') NOT NULL`)
  * `status` (`ENUM('active', 'suspended', 'removed') NOT NULL DEFAULT 'active'`)
  * `invited_by_acc_user_id` (`INT NULL`)
  * `joined_at` (`DATETIME NOT NULL`), `updated_at` (`DATETIME NOT NULL`), `removed_at` (`DATETIME NULL`)
* **Foreign Keys:**
  * `FK (acc_organization_id) REFERENCES acc_organization(id) ON DELETE CASCADE`
  * `FK (acc_user_id) REFERENCES acc_user(id) ON DELETE CASCADE`
  * `FK (invited_by_acc_user_id) REFERENCES acc_user(id) ON DELETE SET NULL`
* **Unique Constraints:** `uq_acc_member_org_user (acc_organization_id, acc_user_id)`
* **Indexes:** `ix_acc_member_user_status (acc_user_id, status)`, `ix_acc_member_org_role_status (acc_organization_id, role, status)`
* **Deletion / Archive Policy:** Prefer soft removal (`status = 'removed'`, `removed_at`) to preserve actor history and block automatic rejoin without fresh invite. Service guard prevents removing/demoting the last active `owner`.

### 2.7 `acc_invitation`
* **Purpose:** Single-use expiring invitations for both normal team onboarding (`ADR-007`) and Designated Owner onboarding (`ADR-006`, `ADR-011`).
* **Primary Key:** `id` (`INT AUTO_INCREMENT`)
* **Important Columns:**
  * `acc_organization_id` (`INT NOT NULL`)
  * `email` (`VARCHAR(150) NOT NULL`) — Canonical lowercase target email
  * `role` (`ENUM('owner', 'admin', 'accountant', 'finance_executive', 'viewer') NOT NULL`)
  * `invitation_purpose` (`ENUM('member_join', 'designated_owner') NOT NULL DEFAULT 'member_join'`)
  * `token_hash` (`VARCHAR(64) NOT NULL`) — Hex `SHA-256` of `secrets.token_urlsafe(32)`
  * `invited_by_acc_user_id` (`INT NULL`) — `NULL` when triggered by CRM Admin approval under Path B without an existing `acc_user`
  * `invited_by_crm_user_id` (`INT NULL`) — Tracks approving CRM Admin when `invitation_purpose = 'designated_owner'`
  * `accepted_by_acc_user_id` (`INT NULL`)
  * `expires_at` (`DATETIME NOT NULL`)
  * `accepted_at` (`DATETIME NULL`)
  * `revoked_at` (`DATETIME NULL`)
  * `created_at` (`DATETIME NOT NULL`)
* **Foreign Keys:**
  * `FK (acc_organization_id) REFERENCES acc_organization(id) ON DELETE CASCADE`
  * `FK (invited_by_acc_user_id) REFERENCES acc_user(id) ON DELETE SET NULL`
  * `FK (invited_by_crm_user_id) REFERENCES user(id) ON DELETE SET NULL`
  * `FK (accepted_by_acc_user_id) REFERENCES acc_user(id) ON DELETE SET NULL`
* **Unique Constraints:** `uq_acc_invite_token_hash (token_hash)`
* **Indexes:** `ix_acc_invite_org_email (acc_organization_id, email)`, `ix_acc_invite_expires (expires_at)`
* **Deletion / Archive Policy:** Retain historical accepted/revoked invitations for audit; expire unused invitations cleanly via `expires_at`.

### 2.8 `acc_activation_request`
* **Purpose:** Lifecycle tracking for Path B Staff/Accountant activation requests targeting an existing CRM organization (`ADR-004`, `ADR-006`).
* **Primary Key:** `id` (`INT AUTO_INCREMENT`)
* **Important Columns:**
  * `crm_organization_id` (`INT NOT NULL`)
  * `requester_acc_user_id` (`INT NOT NULL`)
  * `requested_role` (`ENUM('accountant', 'admin', 'finance_executive', 'viewer') NOT NULL DEFAULT 'accountant'`) — Role requested by staff after activation
  * `requester_note` (`TEXT NULL`)
  * `status` (`ENUM('pending', 'approved', 'rejected', 'expired', 'cancelled') NOT NULL DEFAULT 'pending'`)
  * `reviewed_by_crm_user_id` (`INT NULL`)
  * `designated_owner_email` (`VARCHAR(150) NULL`)
  * `review_note` (`TEXT NULL`)
  * `reviewed_at` (`DATETIME NULL`)
  * `expires_at` (`DATETIME NOT NULL`)
  * `created_at` (`DATETIME NOT NULL`), `updated_at` (`DATETIME NOT NULL`)
* **Foreign Keys:**
  * `FK (crm_organization_id) REFERENCES organization(id) ON DELETE RESTRICT`
  * `FK (requester_acc_user_id) REFERENCES acc_user(id) ON DELETE CASCADE`
  * `FK (reviewed_by_crm_user_id) REFERENCES user(id) ON DELETE SET NULL`
* **Indexes:** `ix_acc_act_req_crm_org_status (crm_organization_id, status)`, `ix_acc_act_req_requester (requester_acc_user_id, status)`
* **Deletion / Archive Policy:** Retained permanently for governance audit (`rejected`/`approved`/`expired`).

### 2.9 `acc_handoff_nonce`
* **Purpose:** Guarantees strict single-use replay protection for HMAC-SHA256 signed CRM-to-Accounts handoffs (`ADR-004`).
* **Primary Key:** `id` (`INT AUTO_INCREMENT`)
* **Important Columns:**
  * `jti` (`VARCHAR(64) NOT NULL`) — Cryptographic nonce ID inside signed handoff token
  * `handoff_type` (`ENUM('path_a_activate', 'path_b_approve', 'sso_launch') NOT NULL`)
  * `crm_organization_id` (`INT NOT NULL`)
  * `crm_user_id` (`INT NOT NULL`)
  * `expires_at` (`DATETIME NOT NULL`)
  * `consumed_at` (`DATETIME NOT NULL`)
* **Unique Constraints:** `uq_acc_handoff_jti (jti)`
* **Indexes:** `ix_acc_handoff_expires (expires_at)`
* **Deletion / Archive Policy:** Rows with `expires_at < utcnow() - 7 days` may be periodically pruned; active/recent JTIs are immutable.

### 2.10 `acc_audit_log`
* **Purpose:** Immutable security, governance, and financial audit trail.
* **Primary Key:** `id` (`INT AUTO_INCREMENT`)
* **Important Columns:**
  * `acc_organization_id` (`INT NULL`)
  * `actor_acc_user_id` (`INT NULL`)
  * `actor_crm_user_id` (`INT NULL`)
  * `event_type` (`VARCHAR(80) NOT NULL`) — e.g., `auth.login.success`, `activation.path_a.completed`, `rbac.role.changed`
  * `entity_type` (`VARCHAR(80) NULL`), `entity_id` (`VARCHAR(64) NULL`)
  * `summary` (`VARCHAR(255) NOT NULL`)
  * `meta_json` (`JSON NULL`) — Never stores passwords, raw tokens, OTPs, or secrets
  * `ip_address` (`VARCHAR(45) NULL`), `user_agent` (`VARCHAR(255) NULL`)
  * `created_at` (`DATETIME NOT NULL`)
* **Foreign Keys:** None with `CASCADE` delete (`SET NULL` or unlinked integer refs so audit trail survives member/record archival).
* **Indexes:** `ix_acc_audit_org_created (acc_organization_id, created_at)`, `ix_acc_audit_event (event_type, created_at)`

---

## 3. Additional Tables Required / Planned (Pre-Design Assessment)

| Table Name | Timing | Justification |
| :--- | :--- | :--- |
| **`acc_handoff_nonce`** | **Phase 2 (Required Immediately)** | Essential to enforce replay protection (`ADR-004`) deterministically across multi-worker Gunicorn without trusting in-memory caches. |
| **`acc_user_session_revoke` (Optional) / `acc_user.token_version`** | **Phase 2 (`token_version` column)** | Storing `token_version` directly on `acc_user` (checked by `user_loader`) invalidates all active sessions on password reset/compromise without extra table joins. |
| **`acc_plan` & `acc_subscription`** | **Phase 6 (Pending `OQ-PO-003` / `Proposed ADR-013`)** | Needed if Accounts-only businesses subscribe/upgrade independently (`ADR-010` UI shows Subscription + Upgrade), because CRM's `saas_subscription` requires `FK -> organization.id NOT NULL` (`accounts_only` orgs lack CRM `organization.id`). |
| **Phase 7 Accounting Core (`acc_fiscal_year`, `acc_accounting_period`, `acc_account_group`, `acc_ledger_account`, `acc_voucher`, `acc_journal_entry`, `acc_journal_line`)** | **Phase 7** | Double-entry Chart of Accounts, period locks, vouchers, and balanced journals (`SUM(debit) = SUM(credit)`). |
| **Phase 8 CRM Integration (`acc_crm_sync_ledger`)** | **Phase 8** | Tracks idempotent one-way import `(acc_organization_id, source_table, source_record_id) -> acc_journal_entry_id` from CRM `invoice`, `expense`, `payment`, `vendor_bill`, `vendor_payment`. |

---

## 4. Finalized Entity Relationship Diagram (Core Accounts + CRM Links)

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
        datetime activated_at
    }
    ACC_USER["acc_user"] {
        int id PK
        int crm_user_id FK,UK
        string email UK
        string phone_number UK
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
    }
    ACC_INVITE["acc_invitation"] {
        int id PK
        int acc_organization_id FK
        string email
        enum role
        enum invitation_purpose
        string token_hash UK
    }
    ACC_ACT_REQ["acc_activation_request"] {
        int id PK
        int crm_organization_id FK
        int requester_acc_user_id FK
        int reviewed_by_crm_user_id FK
        enum status
        string designated_owner_email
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
    ACC_ORG ||--|| ACC_WS : "1:1 workspace settings"
    ACC_USER ||--o{ ACC_OAUTH : "has OAuth identities"
    ACC_USER ||--o{ ACC_OTP : "receives OTPs"
    ACC_ORG ||--o{ ACC_MEMBER : "contains members"
    ACC_USER ||--o{ ACC_MEMBER : "belongs to orgs (M:N)"
    ACC_ORG ||--o{ ACC_INVITE : "sends invitations"
    ACC_USER ||--o{ ACC_ACT_REQ : "requests Path B"
    CRM_ORG ||--o{ ACC_ACT_REQ : "target CRM org"
    CRM_USER |o--o{ ACC_ACT_REQ : "approves/rejects"
    ACC_ORG |o--o{ ACC_AUDIT : "logged events"
```
