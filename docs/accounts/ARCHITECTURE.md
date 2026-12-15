# GlassEntials Accounts Portal — System & Repository Architecture

**Target Domain:** `https://accounts.glassentials.in`  
**Repository Placement:** `accounts/` inside existing GlassEntials CRM repository (`e:\projects\CRM GlassEntials`)  
**Database:** Existing MySQL schema `crm_db` (ADR-005)  
**Document Type:** Architecture Blueprint (Investigation & Planning Only — Zero Code Implemented)

---

## 1. Existing CRM Architecture Discovered (Baseline)

Verified directly in [app.py](file:///e:/projects/CRM%20GlassEntials/app.py), [config.py](file:///e:/projects/CRM%20GlassEntials/config.py), [model.py](file:///e:/projects/CRM%20GlassEntials/model.py), [gunicorn.conf.py](file:///e:/projects/CRM%20GlassEntials/gunicorn.conf.py), and [nginx.conf](file:///e:/projects/CRM%20GlassEntials/nginx.conf):

1. **Monolithic Single-Process Flask App:** [wsgi.py](file:///e:/projects/CRM%20GlassEntials/wsgi.py) loads `.env` and exports `app` from `app.py` (module-level initialization rather than `create_app()` factory).
2. **31 Blueprints Including Embedded Super Admin:** All user CRM routes plus `super_admin_bp` (`url_prefix="/admin"`, [super_admin/routes.py](file:///e:/projects/CRM%20GlassEntials/super_admin/routes.py#L46-L53)) and legacy `accounts` invoice routes ([routes/accounts.py](file:///e:/projects/CRM%20GlassEntials/routes/accounts.py#L31)) run in the same Flask app.
3. **Deployment & Port Facts Verified in Repo:**
   - [gunicorn.conf.py](file:///e:/projects/CRM%20GlassEntials/gunicorn.conf.py#L8-L23) binds `0.0.0.0:8000` with **`workers = 1`** and **`worker_class = "eventlet"`** (forced single worker whenever `SOCKETIO_MESSAGE_QUEUE` Redis is unset).
   - Tracked [nginx.conf](file:///e:/projects/CRM%20GlassEntials/nginx.conf#L21-L284) defines one upstream (`glassentials_app` → `127.0.0.1:8000`) serving **both** `glassentials.in` and `admin.glassentials.in`.
   - Port `8001` does **not** appear anywhere in tracked repository files (`nginx.conf`, `gunicorn.conf.py`, `glassentials.service`, Python files). However, [glassentials.service](file:///e:/projects/CRM%20GlassEntials/glassentials.service#L4-L9) notes it is only an illustrative template and live production runs `crm.service` on Hostinger VPS, where live Nginx/systemd configs may bind additional services not reflected in Git (tracked in `OQ-INF-001`).
4. **Why CRM Auth/Tenancy Cannot Be Reused Directly:**
   - `Employee.user_id` is `unique=True` (`1:1`), `User.role` is global (`admin`/`manager`/`employee`) rather than org-scoped, and [switch_org()](file:///e:/projects/CRM%20GlassEntials/utils/tenant.py#L51-L75) mutates `user.organization_id` and `employee.organization_id` in MySQL.
   - CRM financial endpoints (`routes/accounts.py`, `routes/payments.py`, `routes/gst_reports.py`) lack `@require_roles`.

---

## 2. High-Level System Architecture (CRM + Accounts)

```mermaid
flowchart TB
    subgraph Clients["Clients"]
        CRMWeb["CRM Users\nglassentials.in"]
        AdminWeb["Super Admin\nadmin.glassentials.in"]
        AccWeb["Accounts Users / CAs\naccounts.glassentials.in"]
    end

    subgraph Edge["Nginx Reverse Proxy"]
        VHostCRM["glassentials.in\n443 HTTPS"]
        VHostAdmin["admin.glassentials.in\n443 HTTPS (/admin only)"]
        VHostAcc["accounts.glassentials.in\n443 HTTPS"]
    end

    subgraph Runtime["Independent Gunicorn Services"]
        CRMProc["CRM Gunicorn Process (crm.service)\n127.0.0.1:8000 · eventlet (1 worker)\nSECRET_KEY (CRM) · Flask Session"]
        AccProc["Accounts Gunicorn Process (accounts.service)\n127.0.0.1:8002 · gthread (2-4 workers)\nACCOUNTS_SECRET_KEY · accounts_session"]
    end

    subgraph Storage["Shared DB & Isolated Files"]
        MySQL[("MySQL: crm_db (InnoDB)\n• CRM tables + alembic_version\n• acc_* tables + acc_alembic_version")]
        CRMFiles["CRM Uploads:\n/var/www/CRM-Glass-Entials/var/uploads"]
        AccFiles["Accounts Uploads:\n/var/www/Accounts-Glass-Entials-Data/uploads"]
    end

    CRMWeb --> VHostCRM --> CRMProc
    AdminWeb --> VHostAdmin --> CRMProc
    AccWeb --> VHostAcc --> AccProc

    CRMProc -->|"RW: CRM tables"| MySQL
    AccProc -->|"RW: acc_* tables\nRO: customer, vendor, order_master, invoice"| MySQL
    CRMProc --> CRMFiles
    AccProc --> AccFiles
```

---

## 3. Component Architecture & Refined Repository Structure

### Evaluation of the Initial Proposed Folder Structure
The initially proposed `accounts/` layout is strong in domain modularity (`auth`, `organizations`, `memberships`, `activation`, `dashboard`, `accounting`, `models`, `security`), with **five architectural refinements** needed to fit the existing CRM repository cleanly without runtime hazards:

1. **Add `wsgi.py`, `gunicorn.conf.py`, and `extensions.py` inside `accounts/`:**
   - CRM root uses `wsgi.py` + `gunicorn.conf.py`. Having `accounts/wsgi.py` (`application = create_app()`) and `accounts/gunicorn.conf.py` (`bind = 127.0.0.1:8002`, `worker_class = "gthread"`) lets systemd run Accounts directly with zero entanglement with CRM's `app.py` or `eventlet`.
   - Adding `accounts/extensions.py` (`db`, `login_manager`, `csrf`, `limiter`, `migrate`) avoids circular imports in a factory-pattern Flask app (`create_app()`).
2. **Namespace Collision Prevention with `routes/accounts.py`:**
   - CRM already has `routes/accounts.py` (`Blueprint("accounts", __name__)`). Within `accounts/`, use explicit blueprint names (`acc_auth`, `acc_org`, `acc_member`, `acc_activation`, `acc_dash`, `acc_ledger`, etc.) and run `PYTHONPATH=/var/www/CRM-Glass-Entials` so `from accounts.app import create_app` is unambiguous. Document clearly that `routes/accounts.py` is CRM's legacy invoice module and `accounts/` is the new Accounts Portal package.
3. **Separate SQLAlchemy `MetaData` (`acc_db`) vs Shared `model.db`:**
   - **Critical Design Choice:** Do **not** import CRM's monolithic 5,681-line `model.py` wholesale into `accounts/app.py` if it pulls CRM event listeners, SocketIO assumptions, or risks Alembic `autogenerate` drift. Instead:
     - Define an independent `db = SQLAlchemy()` in `accounts/extensions.py` for all `acc_*` models (`accounts/models/`).
     - Expose read-only CRM mirror models (or lightweight SQLAlchemy Core `Table(..., autoload_with=engine)` / explicit read-only declarative models under `accounts/models/crm_readonly.py` defining only needed read columns on `organization`, `organization_member`, `user`, `customer`, `vendor`, `order_master`, `invoice`, `expense`, `payment`, `quotation_settings`).
     - Benefits: Zero circular imports with CRM `app.py`; zero accidental CRM state listeners firing inside Accounts; foreign keys from `acc_*` tables to `organization.id` / `user.id` still work cleanly via `ForeignKey("organization.id")` if stub `Table` definitions exist in `accounts`'s `metadata`, OR via explicit DDL foreign keys paired with `env.py` `include_object` filtering strictly on `name.startswith("acc_")`.
4. **Separate `accounts/tests/` + Shared Stateless Utilities:**
   - Put Accounts pytest/unittest suites under `accounts/tests/` so CI/CD can run CRM tests and Accounts tests independently (`Billing-disabled` PR check unaffected).
   - Reuse pure stateless CRM helpers only where safe (e.g., email SMTP transport pattern, GSTIN state maps, city normalization), or copy/wrap into `accounts/utils/` so CRM edits cannot accidentally break Accounts imports.
5. **Independent Alembic Directory (`accounts/migrations/`):**
   - Contains its own `alembic.ini` and `env.py` configured with `version_table="acc_alembic_version"` and strict `include_object` filtering for `acc_*` tables only (ADR-005).

### Final Refined Folder Structure

```text
CRM GlassEntials/
├── app.py                          # Existing CRM app (untouched)
├── model.py                        # Existing CRM models (untouched)
├── routes/                         # Existing CRM blueprints (includes routes/accounts.py CRM invoices)
├── services/                       # Existing CRM services
├── migrations/                     # Existing CRM Alembic (alembic_version)
├── docs/
│   └── accounts/                   # SRS, ARCHITECTURE, ADR, OPEN_QUESTIONS
└── accounts/                       # NEW: Independent Accounts Portal Flask Application
    ├── __init__.py
    ├── app.py                      # create_app() Flask factory, hooks, error handlers, Talisman, ProxyFix
    ├── wsgi.py                     # Exposes `application = create_app()` for Gunicorn
    ├── config.py                   # AccountsConfig (ACCOUNTS_SECRET_KEY, DB, OAuth, Handoff secret, cookies)
    ├── extensions.py               # acc_db = SQLAlchemy(), acc_login_manager, acc_csrf, acc_limiter, acc_migrate
    ├── gunicorn.conf.py            # Bind 127.0.0.1:8002, worker_class=gthread, proc_name=glassentials_accounts
    ├── accounts.service.example    # Reference systemd unit for accounts.service
    ├── nginx.accounts.conf.example # Reference Nginx vhost for accounts.glassentials.in
    │
    ├── models/
    │   ├── __init__.py             # Exports all acc_* models
    │   ├── user.py                 # acc_user, acc_oauth_identity, acc_password_reset_otp
    │   ├── organization.py         # acc_organization, acc_org_workspace
    │   ├── membership.py           # acc_org_member
    │   ├── invitation.py           # acc_invitation
    │   ├── activation.py           # acc_activation_request, acc_handoff_nonce
    │   ├── audit.py                # acc_audit_log
    │   └── crm_readonly.py         # Read-only Table/Model bindings for CRM organization, user, customer, vendor, order_master, invoice
    │
    ├── security/
    │   ├── __init__.py
    │   ├── permissions.py          # Canonical role -> permission matrix (Owner, Admin, Accountant, Finance Exec, Viewer)
    │   ├── decorators.py           # @acc_login_required, @require_active_org, @require_acc_permissions(...)
    │   ├── tokens.py               # SHA-256 token hashing, HMAC handoff sign/verify, constant-time compare
    │   └── rate_limits.py          # OTP & login brute-force helpers
    │
    ├── auth/
    │   ├── __init__.py
    │   ├── routes.py               # /login, /register, /logout, /verify-email, /forgot-password (Email OTP), /profile
    │   ├── services.py             # Account creation, Argon2/Werkzeug password hashing, mobile normalization, OTP verify
    │   ├── forms.py                # Server-side input validation helpers / WTForms
    │   └── oauth.py                # Google & Microsoft OAuth2 routes + account linking (reusing client IDs, Accounts callbacks)
    │
    ├── organizations/
    │   ├── __init__.py
    │   ├── routes.py               # Business switcher API/view, Create New Business (CRM-linked or standalone), Settings
    │   └── services.py             # Atomic org creation, subscription view, owner designation, logo handling
    │
    ├── memberships/
    │   ├── __init__.py
    │   ├── routes.py               # Team members list, invite user, accept invite, change role, suspend/remove
    │   └── services.py             # Single-use expiring invitation lifecycle, last-owner protection
    │
    ├── activation/
    │   ├── __init__.py
    │   ├── routes.py               # Path A signed handoff landing + Path B staff request + CRM Admin approval verification
    │   ├── services.py             # CRM admin DB authorization check, duplicate activation lock, owner invite creation
    │   └── handoff.py              # Signed payload validation, expiry, nonce replay protection
    │
    ├── dashboard/
    │   ├── __init__.py
    │   └── routes.py               # Active org financial overview + read-only CRM metrics summary
    │
    ├── accounting/                 # Phase 2+ modules
    │   ├── __init__.py
    │   ├── routes.py
    │   ├── services.py
    │   └── crm_sync.py             # Read-only CRM -> Accounts ledger import helpers
    │
    ├── utils/
    │   ├── __init__.py
    │   └── email.py                # Accounts-branded transactional email sender (OTP, invites, activation alerts)
    │
    ├── templates/
    │   ├── base.html               # Includes Business Switcher dropdown matching GlassEntials UI
    │   ├── auth/
    │   ├── dashboard/
    │   ├── organizations/
    │   ├── activation/
    │   ├── errors/                 # 403, 404, 429, 500
    │   └── emails/                 # OTP, invitation, activation approval HTML templates
    │
    ├── static/
    │   ├── css/
    │   ├── js/
    │   └── img/
    │
    ├── migrations/                 # Isolated Alembic history (`acc_alembic_version`)
    │   ├── alembic.ini
    │   ├── env.py                  # include_object filter: ONLY acc_* tables
    │   └── versions/
    │
    └── tests/
        ├── conftest.py
        ├── test_auth_and_otp.py
        ├── test_oauth_linking.py
        ├── test_org_activation.py
        ├── test_business_switcher_rbac.py
        └── test_migrations_isolation.py
```

---

## 4. Database Architecture & Ownership Matrix

### Core Schema Strategy (`crm_db`, MySQL InnoDB)
- **Naming Convention:** Every Accounts table MUST begin with **`acc_`**.
- **Ownership Rule:**
  - **CRM owns** ~60 existing tables (`organization`, `user`, `employee`, `customer`, `vendor`, `order_master`, `invoice`, `payment`, `expense`, etc.). Accounts has **read-only** access to CRM customer/vendor/order/invoice/expense tables, and **never** alters CRM schemas or triggers CRM business workflows.
  - **Accounts owns** all `acc_*` tables exclusively.
  - **Exception (Canonical CRM Org Lookup / Path B Audit):** Accounts reads `organization`, `organization_member`, and `user` to verify CRM Admin authority during Scenario B / ADR-004 activation. For Accounts-only organizations (ADR-001 / ADR-012 Path B), Accounts inserts ONLY into `acc_organization` (with `crm_organization_id = NULL`), **not** into CRM's `organization` table.

### Proposed Initial `acc_` Entities & Consolidation Analysis

Reviewing the entities proposed in the prompt (`acc_user`, `acc_organization`, `acc_org_member`, `acc_invitation`, `acc_activation_request`, `acc_oauth_identity`, `acc_password_reset_otp`, `acc_audit_log`, `acc_org_workspace`), here is how they relate cleanly without overlap, plus one security-critical addition (`acc_handoff_nonce`):

1. **`acc_organization`** *(Tenant Master)*
   - **PK:** `id` (`INT AUTO_INCREMENT`)
   - **Columns:** `crm_organization_id` (`INT NULL`, `FK -> organization.id ON DELETE RESTRICT`), `name` (`VARCHAR(150)`), `legal_name` (`VARCHAR(200) NULL`), `slug` (`VARCHAR(140) UNIQUE`), `acc_code` (`VARCHAR(16) UNIQUE` — Accounts-only org code), `origin` (`ENUM('crm_linked', 'accounts_only')`), `status` (`ENUM('pending_owner', 'active', 'suspended', 'archived')`), `gstin` (`VARCHAR(15) NULL`), `pan` (`VARCHAR(10) NULL`), `state_code` (`VARCHAR(5) NULL`), `logo_filename` (`VARCHAR(255) NULL`), `created_by_acc_user_id` (`INT NOT NULL FK -> acc_user.id`), `created_at`, `updated_at`.
   - **Unique Constraints & Indexes:** `UNIQUE(crm_organization_id)` (guarantees 1:1 CRM-to-Accounts link; MySQL allows multiple `NULL`s for `accounts_only` orgs!), `INDEX(status)`.
2. **`acc_org_workspace`** *(Accounting & Subscription Settings — 1:1 Extension)*
   - **Purpose:** Keeps fiscal/accounting settings & Accounts subscription status separate from core tenant identity (`acc_organization`), avoiding bloated `acc_organization` columns.
   - **PK:** `id` | **FK:** `acc_organization_id` (`UNIQUE FK -> acc_organization.id ON DELETE CASCADE`)
   - **Columns:** `fiscal_year_start_month` (`TINYINT DEFAULT 4` for April-March India FY), `base_currency` (`VARCHAR(3) DEFAULT 'INR'`), `accounting_method` (`ENUM('accrual', 'cash') DEFAULT 'accrual'`), `subscription_tier` (`VARCHAR(50)`), `subscription_status` (`ENUM('trial', 'active', 'grace', 'expired')`), `trial_ends_at`, `activated_at`, `activated_by_acc_user_id`, `settings_json` (`JSON NULL`).
3. **`acc_user`** *(Independent Identity Master)*
   - **PK:** `id`
   - **Columns:** `crm_user_id` (`INT NULL UNIQUE FK -> user.id ON DELETE SET NULL`), `full_name` (`VARCHAR(120)`), `email` (`VARCHAR(150) NOT NULL UNIQUE`), `phone_number` (`VARCHAR(20) NULL UNIQUE` — normalized E.164/10-digit), `password_hash` (`VARCHAR(255) NULL` — nullable only for OAuth-first users until password set), `email_verified_at` (`DATETIME NULL`), `is_active` (`BOOLEAN DEFAULT TRUE`), `two_fa_enabled` (`BOOLEAN DEFAULT FALSE`), `last_login_at`, `created_at`, `updated_at`.
   - **Indexes:** `UNIQUE(email)`, `UNIQUE(phone_number)`, `UNIQUE(crm_user_id)`.
4. **`acc_oauth_identity`** *(Google & Microsoft SSO Links — ADR-008)*
   - **PK:** `id` | **FK:** `acc_user_id` (`FK -> acc_user.id ON DELETE CASCADE`)
   - **Columns:** `provider` (`ENUM('google', 'microsoft')`), `provider_subject_id` (`VARCHAR(255)`), `provider_email` (`VARCHAR(150)`), `email_verified` (`BOOLEAN`), `linked_at`.
   - **Constraints:** `UNIQUE(provider, provider_subject_id)`, `UNIQUE(acc_user_id, provider)`.
5. **`acc_org_member`** *(Many-to-Many Tenant Membership & RBAC — ADR-003)*
   - **PK:** `id`
   - **FKs:** `acc_organization_id` (`FK -> acc_organization.id ON DELETE CASCADE`), `acc_user_id` (`FK -> acc_user.id ON DELETE CASCADE`), `invited_by_acc_user_id` (`NULL FK -> acc_user.id ON DELETE SET NULL`).
   - **Columns:** `role` (`ENUM('owner', 'admin', 'accountant', 'finance_executive', 'viewer')`), `status` (`ENUM('active', 'suspended', 'removed')`), `joined_at`, `updated_at`.
   - **Constraints:** `UNIQUE(acc_organization_id, acc_user_id)`, `INDEX(acc_user_id, status)`.
6. **`acc_invitation`** *(Single-Use Expiring Invites — ADR-006, ADR-007, ADR-011)*
   - **PK:** `id`
   - **FKs:** `acc_organization_id` (`FK -> acc_organization.id ON DELETE CASCADE`), `invited_by_acc_user_id` (`NULL FK -> acc_user.id ON DELETE SET NULL`), `accepted_by_acc_user_id` (`NULL FK -> acc_user.id ON DELETE SET NULL`).
   - **Columns:** `email` (`VARCHAR(150)`), `role` (`ENUM(...)`), `invitation_purpose` (`ENUM('member_join', 'designated_owner')`), `token_hash` (`VARCHAR(64) UNIQUE`), `expires_at` (`DATETIME NOT NULL`), `accepted_at` (`DATETIME NULL`), `revoked_at` (`DATETIME NULL`), `created_at`.
   - **Indexes:** `INDEX(acc_organization_id, email)`, `INDEX(expires_at)`.
7. **`acc_activation_request`** *(Path B CRM Organization Activation Requests — ADR-004, ADR-006)*
   - **PK:** `id`
   - **Columns:** `crm_organization_id` (`INT NOT NULL FK -> organization.id ON DELETE RESTRICT`), `requester_acc_user_id` (`INT NOT NULL FK -> acc_user.id ON DELETE CASCADE`), `requester_note` (`TEXT NULL`), `status` (`ENUM('pending', 'approved', 'rejected', 'expired', 'cancelled')`), `reviewed_by_crm_user_id` (`INT NULL FK -> user.id ON DELETE SET NULL`), `designated_owner_email` (`VARCHAR(150) NULL`), `review_note` (`TEXT NULL`), `reviewed_at` (`DATETIME NULL`), `expires_at` (`DATETIME NOT NULL`), `created_at`.
   - **Constraints / Partial Guard:** Service layer + `SELECT ... FOR UPDATE` enforces at most one active `pending` request per `(crm_organization_id, requester_acc_user_id)` and rejects if `acc_organization` already exists for `crm_organization_id`.
8. **`acc_password_reset_otp`** *(Email OTP Recovery & Email Verification — ADR-009)*
   - **PK:** `id` | **FK:** `acc_user_id` (`FK -> acc_user.id ON DELETE CASCADE`)
   - **Columns:** `purpose` (`ENUM('password_reset', 'email_verify', 'login_2fa')`), `email` (`VARCHAR(150)`), `otp_hash` (`VARCHAR(255)`), `attempt_count` (`INT DEFAULT 0`), `max_attempts` (`INT DEFAULT 5`), `expires_at`, `used_at`, `created_ip` (`VARCHAR(45)`), `created_at`.
   - **Indexes:** `INDEX(acc_user_id, purpose, used_at)`, `INDEX(email, created_at)`.
9. **`acc_handoff_nonce`** *(Signed Handoff Replay Protection — ADR-004)*
   - **PK:** `id`
   - **Columns:** `jti` (`VARCHAR(64) UNIQUE NOT NULL`), `crm_organization_id` (`INT NOT NULL`), `crm_user_id` (`INT NOT NULL`), `expires_at` (`DATETIME NOT NULL`), `consumed_at` (`DATETIME NOT NULL`).
   - **Purpose:** Guarantees single-use consumption even if Redis is restarted or unavailable.
10. **`acc_audit_log`** *(Immutable Compliance & Security Log)*
    - **PK:** `id`
    - **Columns:** `acc_organization_id` (`INT NULL`), `actor_acc_user_id` (`INT NULL`), `actor_crm_user_id` (`INT NULL`), `event_type` (`VARCHAR(80)`), `entity_type` (`VARCHAR(80)`), `entity_id` (`VARCHAR(64)`), `summary` (`VARCHAR(255)`), `meta_json` (`JSON NULL`), `ip_address` (`VARCHAR(45)`), `user_agent` (`VARCHAR(255)`), `created_at` (`DATETIME NOT NULL`).

### Entity Relationship Diagram

```mermaid
erDiagram
    CRM_ORGANIZATION["organization (CRM Owned)"] {
        int id PK
        string unique_code UK
        enum status
    }
    CRM_USER["user (CRM Owned)"] {
        int id PK
        string email UK
        enum role
    }
    ACC_ORGANIZATION["acc_organization"] {
        int id PK
        int crm_organization_id FK,UK
        string name
        enum origin
        enum status
    }
    ACC_ORG_WORKSPACE["acc_org_workspace"] {
        int id PK
        int acc_organization_id FK,UK
        int fiscal_year_start_month
        string subscription_tier
    }
    ACC_USER["acc_user"] {
        int id PK
        int crm_user_id FK,UK
        string email UK
        string phone_number UK
    }
    ACC_ORG_MEMBER["acc_org_member"] {
        int id PK
        int acc_organization_id FK
        int acc_user_id FK
        enum role
        enum status
    }
    ACC_OAUTH_IDENTITY["acc_oauth_identity"] {
        int id PK
        int acc_user_id FK
        enum provider
        string provider_subject_id
    }
    ACC_INVITATION["acc_invitation"] {
        int id PK
        int acc_organization_id FK
        string email
        enum role
        string token_hash UK
    }
    ACC_ACTIVATION_REQUEST["acc_activation_request"] {
        int id PK
        int crm_organization_id FK
        int requester_acc_user_id FK
        int reviewed_by_crm_user_id FK
        enum status
    }

    CRM_ORGANIZATION |o--o| ACC_ORGANIZATION : "maps canonically (1:0..1)"
    CRM_USER |o--o| ACC_USER : "optional verified link"
    ACC_ORGANIZATION ||--|| ACC_ORG_WORKSPACE : "1:1 workspace config"
    ACC_ORGANIZATION ||--o{ ACC_ORG_MEMBER : "has members"
    ACC_USER ||--o{ ACC_ORG_MEMBER : "belongs to many orgs"
    ACC_USER ||--o{ ACC_OAUTH_IDENTITY : "links Google/MS"
    ACC_ORGANIZATION ||--o{ ACC_INVITATION : "issues invites"
    CRM_ORGANIZATION ||--o{ ACC_ACTIVATION_REQUEST : "Path B activation"
```

---

## 5. Migration Isolation Strategy (ADR-005)

To guarantee Accounts migrations in `accounts/migrations/` **never** inspect, alter, or drop CRM tables inside `crm_db`:

1. **Separate Version Table:** In `accounts/migrations/env.py`, pass `version_table="acc_alembic_version"` inside both `context.configure(...)` calls (`run_migrations_offline` and `run_migrations_online`). CRM continues using `alembic_version`.
2. **Strict `include_object` Guard:**
   ```python
   def include_object(object, name, type_, reflected, compare_to):
       if type_ == "table":
           return name.startswith("acc_")
       if type_ in ("index", "column", "unique_constraint", "foreign_key_constraint"):
           table_name = getattr(getattr(object, "table", None), "name", "")
           return table_name.startswith("acc_")
       return True
   ```
3. **Limitations & Safeguards:**
   - **Limitation 1 (FK Creation Order & Collations):** MySQL InnoDB requires matching column types/signedness when `acc_*` tables declare `FOREIGN KEY` constraints referencing CRM's `organization.id` or `user.id`. All FK migrations must be manually reviewed (never blindly run `autogenerate` without diff inspection).
   - **Limitation 2 (Manual CRM Table Changes):** Because `include_object` ignores CRM tables, if CRM ever renames/drops `customer` or `organization` columns read by Accounts, Accounts migrations will not detect it automatically — mitigate via CI integration tests against a migrated `crm_db` schema.

---

## 6. Authentication & CRM Activation Flows

### Path A vs Path B CRM Organization Activation (ADR-004 & ADR-006)

```mermaid
sequenceDiagram
    autonumber
    participant Admin as CRM Owner/Admin
    participant CRM as CRM App (glassentials.in:8000)
    participant Acc as Accounts App (accounts.glassentials.in:8002)
    participant DB as MySQL (crm_db)

    Note over Admin,DB: PATH A: Direct Signed Admin Activation
    Admin->>CRM: Click "Activate GlassEntials Accounts" in Org Settings
    CRM->>DB: Verify active CRM Admin/Owner for org_id
    CRM->>Admin: Redirect with short-lived HMAC-signed token (org_id, user_id, jti, exp=120s)
    Admin->>Acc: GET /activation/handoff?token=...
    Acc->>Acc: Verify HMAC signature + exp
    Acc->>DB: INSERT acc_handoff_nonce (replay check) + verify live CRM Admin status
    Acc->>DB: TX: Create acc_organization (crm_org_id) + acc_org_workspace + acc_org_member (OWNER)
    Acc-->>Admin: Active Accounts Owner Dashboard

    Note over Admin,DB: PATH B: Staff/Accountant Request -> CRM Admin Approval
    Staff->>Acc: Login -> Enter exact CRM unique_code -> Submit Activation Request
    Acc->>DB: Verify CRM org active & no existing acc_organization -> INSERT acc_activation_request (pending)
    Acc->>Admin: Notify CRM Owner/Admin emails
    Admin->>CRM: Authenticate in CRM -> Review Request -> Select Initial Owner & Approve
    CRM->>Acc: Signed Approval Handoff (request_id, designated_owner_email, jti)
    Acc->>DB: TX: Create acc_organization (pending_owner or active) + acc_invitation (role=owner)
    Acc-->>Owner: Email Single-Use Owner Invitation -> Verify & Accept -> OWNER Active
```

---

## 7. Deployment & Port Allocation Plan

### Port Allocation Verification Matrix
| Service | Hostname | Verified Repo Config | Live VPS Status | Recommended Port |
| :--- | :--- | :--- | :--- | :--- |
| **CRM App (+ Super Admin `/admin`)** | `glassentials.in`, `admin.glassentials.in` | [nginx.conf](file:///e:/projects/CRM%20GlassEntials/nginx.conf#L21-L284), [gunicorn.conf.py](file:///e:/projects/CRM%20GlassEntials/gunicorn.conf.py#L8) → **`127.0.0.1:8000`** (`workers=1`, `eventlet`) | Presumed `8000` (`crm.service`) | **Keep `8000`** |
| **Super Admin Panel** | `admin.glassentials.in` | Embedded in CRM app (`super_admin_bp` in `app.py`); repo proxies to `8000`; **`8001` NOT present in repo** | **UNVERIFIED on live VPS** (`ss -tlnp` needed; prompt notes belief it uses `8001`) | Reserve/Do not assume `8001` free without live `ss -tlnp` |
| **Accounts Portal (Proposed)** | `accounts.glassentials.in` | Not yet deployed | N/A | **Proposed: `127.0.0.1:8002`** (confirm free with `ss -tlnp` prior to provisioning) |

### Accounts Runtime & Security Boundary Specifications
- **Systemd Service (`accounts.service`):** Dedicated unit running `gunicorn --config accounts/gunicorn.conf.py accounts.wsgi:application` from `/var/www/CRM-Glass-Entials` (or separate checkout directory), `ProtectSystem=strict`, separate log journal identifier `glassentials_accounts`, separate upload path `ACCOUNTS_UPLOAD_FOLDER`.
- **Gunicorn Concurrency:** `worker_class = "gthread"`, `workers = 2..4`, `threads = 4`, `bind = "127.0.0.1:8002"`. Requires `REDIS_URL` for shared `Flask-Limiter` state across workers (`OQ-INF-003`).
- **Nginx Virtual Host (`/etc/nginx/sites-available/accounts`):** Dedicated TLS certificate for `accounts.glassentials.in`, strict security headers (`HSTS`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`), dedicated login/OTP rate-limit zone (`5r/m`), and `client_max_body_size 10M` (or configured limit).
- **Cookie & Secret Isolation:**
  - Dedicated `ACCOUNTS_SECRET_KEY` (must differ from CRM `SECRET_KEY`).
  - `SESSION_COOKIE_NAME = "accounts_session"`, `SESSION_COOKIE_HTTPONLY = True`, `SESSION_COOKIE_SAMESITE = "Lax"`, `SESSION_COOKIE_SECURE = True`, **host-only** (no `.glassentials.in` wildcard cookie domain).
  - Separate `CRM_ACCOUNTS_HANDOFF_SECRET` used strictly for CRM↔Accounts activation handoffs.
