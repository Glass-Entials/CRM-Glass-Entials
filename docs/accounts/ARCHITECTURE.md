# GlassEntials Accounts Portal — System & Repository Architecture

- **Target Domain:** `https://accounts.glassentials.in`
- **Repository Placement:** `accounts/` inside existing GlassEntials CRM repository (`e:\projects\CRM GlassEntials`)
- **Database:** Existing MySQL schema `crm_db` (`ADR-005`)
- **Document Type:** Stage 2 Finalized Architecture Blueprint (Documentation & Design Only — Zero Code Implemented)
- **Companion Specifications:** [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) · [RBAC_MATRIX.md](./RBAC_MATRIX.md) · [SRS.md](./SRS.md) · [ADR.md](./ADR.md) · [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md)

---

## 1. Existing CRM Architecture Baseline (Verified in Repo)

Verified directly in [app.py](file:///e:/projects/CRM%20GlassEntials/app.py), [config.py](file:///e:/projects/CRM%20GlassEntials/config.py), [model.py](file:///e:/projects/CRM%20GlassEntials/model.py), [gunicorn.conf.py](file:///e:/projects/CRM%20GlassEntials/gunicorn.conf.py), [nginx.conf](file:///e:/projects/CRM%20GlassEntials/nginx.conf), and [glassentials.service](file:///e:/projects/CRM%20GlassEntials/glassentials.service):

1. **Monolithic Single-Process Flask App:** [wsgi.py](file:///e:/projects/CRM%20GlassEntials/wsgi.py) loads `.env` and exports `app` from [app.py](file:///e:/projects/CRM%20GlassEntials/app.py) (module-level initialization rather than `create_app()` factory).
2. **31 Blueprints Including Embedded Super Admin & Legacy CRM Invoices:** All CRM workflows, `super_admin_bp` (`url_prefix="/admin"` in [super_admin/routes.py](file:///e:/projects/CRM%20GlassEntials/super_admin/routes.py)), and legacy CRM invoicing (`Blueprint("accounts")` in [routes/accounts.py](file:///e:/projects/CRM%20GlassEntials/routes/accounts.py)) share the same Flask process.
3. **Deployment & Port Facts Verified in Repo:**
   - [gunicorn.conf.py](file:///e:/projects/CRM%20GlassEntials/gunicorn.conf.py) binds `0.0.0.0:8000` with **`workers = 1`** and **`worker_class = "eventlet"`** (forced single worker when `SOCKETIO_MESSAGE_QUEUE` is unset).
   - Tracked [nginx.conf](file:///e:/projects/CRM%20GlassEntials/nginx.conf) defines one upstream (`glassentials_app` -> `127.0.0.1:8000`) serving **both** `glassentials.in` and `admin.glassentials.in`.
   - Port `8001` and port `8002` do **not** exist in tracked repository files. Because [glassentials.service](file:///e:/projects/CRM%20GlassEntials/glassentials.service) notes it is a template and live production runs `crm.service`, live VPS ports must be verified via `ss -tlnp` and `/etc/nginx/sites-enabled/*` (`OQ-INF-001`).
4. **CRM Multi-Tenancy, Auth & Data Constraints:**
   - `Employee.user_id` is `unique=True` (`1:1`), `User.role` is global (`admin`/`manager`/`employee`), and [switch_org()](file:///e:/projects/CRM%20GlassEntials/utils/tenant.py#L51-L75) mutates `user.organization_id` and `employee.organization_id` in MySQL.
   - CRM `SaaSSubscription` (`saas_subscription`) enforces `organization_id FK -> organization.id NOT NULL UNIQUE`, so it cannot represent `accounts_only` businesses.
   - CRM financial endpoints (`routes/accounts.py`, `routes/payments.py`, `routes/gst_reports.py`) lack role decorators, and legacy `Invoice` / `Expense` store amounts in `Float` with global `invoice_number` uniqueness and mandatory `created_by -> employee.id`.

---

## 2. System & Component Architecture Diagrams

### 2.1 System Context Diagram (Diagram 1 of 10)

```mermaid
flowchart TB
    subgraph Clients["External Actors & Browsers"]
        CRMWeb["CRM Users\nglassentials.in"]
        AdminWeb["Super Admin\nadmin.glassentials.in"]
        AccWeb["Accounts Users / External CAs\naccounts.glassentials.in"]
    end

    subgraph Edge["Nginx Reverse Proxy (443 HTTPS)"]
        VHostCRM["glassentials.in"]
        VHostAdmin["admin.glassentials.in (/admin)"]
        VHostAcc["accounts.glassentials.in"]
    end

    subgraph Runtimes["Isolated Gunicorn Services"]
        CRMProc["CRM Process (crm.service)\n127.0.0.1:8000 · eventlet (1 worker)\nCRM SECRET_KEY · CRM Session"]
        AccProc["Accounts Process (accounts.service)\n127.0.0.1:8002 (proposed) · gthread (2-4w)\nACCOUNTS_SECRET_KEY · accounts_session"]
    end

    subgraph ExtServices["External Identity & Mail"]
        OAuth["Google OAuth 2.0 & Microsoft Entra ID\n(PKCE + S256 + state)"]
        SMTP["Transactional SMTP\n(OTP & Invitation Delivery)"]
    end

    subgraph Data["Shared MySQL & Isolated Storage"]
        MySQL[("MySQL 8.0: crm_db (InnoDB)\n• CRM tables + alembic_version\n• acc_* tables + acc_alembic_version")]
        Redis[("Redis (if provisioned)\nShared Rate-Limit Counters")]
        CRMFiles["CRM Private Uploads:\nvar/uploads"]
        AccFiles["Accounts Private Uploads:\nACCOUNTS_UPLOAD_FOLDER"]
    end

    CRMWeb --> VHostCRM --> CRMProc
    AdminWeb --> VHostAdmin --> CRMProc
    AccWeb --> VHostAcc --> AccProc

    CRMProc -. "Signed Path A / Path B Handoff\n(CRM_ACCOUNTS_HANDOFF_SECRET)" .-> AccProc
    AccProc --> OAuth
    AccProc --> SMTP
    AccProc --> Redis

    CRMProc -->|"RW: CRM tables"| MySQL
    AccProc -->|"RW: acc_* tables\nRO: organization, user, customer, vendor, order_master, invoice"| MySQL
    CRMProc --> CRMFiles
    AccProc --> AccFiles
```

### 2.2 Component Architecture Inside `accounts/` (Diagram 2 of 10)

```mermaid
flowchart LR
    Req["HTTPS Request\naccounts.glassentials.in"] --> AppFactory["accounts/app.py\ncreate_app() + ProxyFix + Talisman + CSRF"]

    AppFactory --> GuardChain["Security Pipeline\n@acc_login_required -> token_version check\n-> @require_active_org -> @require_acc_permissions"]

    GuardChain --> AuthMod["auth/\nLogin, Argon2id, E.164 Phone,\nEmail OTP, PKCE OAuth"]
    GuardChain --> OrgMod["organizations/\nSwitcher, Accounts-Only & CRM-Linked Creation,\nSettings, Logo"]
    GuardChain --> MemMod["memberships/\nInvites, Role Updates,\nLast-Owner Guard"]
    GuardChain --> ActMod["activation/\nPath A Handoff Verify,\nPath B Requests"]
    GuardChain --> AccMod["accounting/\nPhase 6-8 COA, Journals,\nVouchers, Periods, CRM Sync"]

    AuthMod --> SecCore["security/\npermissions.py · tokens.py · rate_limits.py"]
    OrgMod --> SecCore
    MemMod --> SecCore
    ActMod --> SecCore
    AccMod --> SecCore

    AuthMod & OrgMod & MemMod & ActMod & AccMod --> AccModels["models/ (acc_* ORM)\nSQLAlchemy acc_db"]
    ActMod & AccMod --> CRMRepo["repositories/crm_reader.py\nStrict Read-Only DTO Queries"]

    AccModels --> FlushGuard["SQLAlchemy before_flush Guard\nRejects any write to non-acc_ table"]
    CRMRepo --> FlushGuard
    FlushGuard --> DB[("MySQL crm_db\n(acc_* RW / CRM RO)")]
```

---

## 3. Finalized Repository Structure (`accounts/`)

The root CRM codebase (`app.py`, `model.py`, `routes/accounts.py`) stays untouched for Accounts core, while `accounts/` houses a self-contained Flask factory package. Note that CRM's existing [routes/accounts.py](file:///e:/projects/CRM%20GlassEntials/routes/accounts.py) (`Blueprint("accounts")`, prefix `/invoices`) is legacy CRM invoicing; Accounts blueprints explicitly use `acc_*` names (`acc_auth`, `acc_org`, `acc_member`, `acc_activation`, `acc_dash`, `acc_ledger`).

```text
CRM GlassEntials/
├── app.py                                # Existing CRM app (legacy routes/accounts.py untouched)
├── model.py                              # Existing CRM models (untouched)
├── routes/                               # Existing CRM blueprints (small future Path A/B hook in routes/org.py only)
├── migrations/                           # Existing CRM Alembic (alembic_version)
├── docs/
│   └── accounts/                         # Stage 1 & 2 Architecture, SRS, DB, RBAC, Plan & Review docs
└── accounts/                             # Independent Accounts Portal Flask Package
    ├── __init__.py
    ├── app.py                            # create_app(), ProxyFix, Talisman, CSRFProtect, error handlers, before_flush guard
    ├── wsgi.py                           # Exports `application = create_app()` for Gunicorn
    ├── config.py                         # AccountsConfig (ACCOUNTS_SECRET_KEY, CRM_ACCOUNTS_HANDOFF_SECRET, DB, OAuth, Cookies)
    ├── extensions.py                     # acc_db = SQLAlchemy(), acc_login_manager, acc_csrf, acc_limiter, acc_migrate
    ├── gunicorn.conf.py                  # Bind 127.0.0.1:8002, worker_class="gthread", workers=2..4, threads=4
    ├── accounts.service.example          # Reference systemd unit for accounts.service
    ├── nginx.accounts.conf.example       # Reference Nginx vhost for accounts.glassentials.in
    │
    ├── models/
    │   ├── __init__.py                   # Exports all acc_* models
    │   ├── user.py                       # acc_user, acc_oauth_identity, acc_password_reset_otp
    │   ├── organization.py               # acc_organization, acc_org_workspace
    │   ├── membership.py                 # acc_org_member
    │   ├── invitation.py                 # acc_invitation
    │   ├── activation.py                 # acc_activation_request, acc_handoff_nonce
    │   ├── audit.py                      # acc_audit_log
    │   └── crm_readonly.py               # Lightweight CRM Table/Read-Only stubs (FK target resolution + read queries)
    │
    ├── repositories/
    │   ├── __init__.py
    │   └── crm_reader.py                 # Read-only repository returning immutable DTOs; scoped strictly by crm_organization_id
    │
    ├── security/
    │   ├── __init__.py
    │   ├── permissions.py                # Canonical 5-role -> permission matrix (synced with RBAC_MATRIX.md)
    │   ├── decorators.py                 # @acc_login_required, @require_active_org, @require_acc_permissions(...)
    │   ├── db_guard.py                   # SQLAlchemy before_flush CRMWriteForbiddenError guard
    │   ├── tokens.py                     # SHA-256 token hashing, Argon2id OTP/pw helpers, HMAC handoff verify
    │   └── rate_limits.py                # Login, OTP & org_code lookup throttling
    │
    ├── auth/
    │   ├── __init__.py
    │   ├── routes.py                     # /login, /register, /logout, /verify-email, /forgot-password, /profile
    │   ├── services.py                   # Registration, Argon2id hash/verify, E.164 phone normalize, OTP lifecycle
    │   ├── forms.py                      # Server-side payload validation
    │   └── oauth.py                      # Google & Microsoft OAuth2 + PKCE S256 + state + acc_oauth_identity linking
    │
    ├── organizations/
    │   ├── __init__.py
    │   ├── routes.py                     # Switcher list/switch POST, Create Business (CRM-linked or standalone), Settings, Logo
    │   └── services.py                   # Atomic org+workspace+member creation, pending_owner lock, subscription summary DTO
    │
    ├── memberships/
    │   ├── __init__.py
    │   ├── routes.py                     # Team list, invite user, accept invite, change role, suspend/remove
    │   └── services.py                   # Single-use expiring invite lifecycle, last-owner protection, token_version bump
    │
    ├── activation/
    │   ├── __init__.py
    │   ├── routes.py                     # Path A signed handoff + Path B staff request + CRM approval handoff
    │   ├── services.py                   # Path A 5-case identity resolution, duplicate lock, pending_owner handling
    │   └── handoff.py                    # HMAC-SHA256 verification, 120s TTL, acc_handoff_nonce single-use replay guard
    │
    ├── dashboard/
    │   ├── __init__.py
    │   └── routes.py                     # Active org summary + read-only CRM metrics overview
    │
    ├── accounting/                       # Phase 6-8 Accounting Domain
    │   ├── __init__.py
    │   ├── routes.py                     # COA, Vouchers, Journals, Fiscal Periods, Financial Reports
    │   ├── services.py                   # Double-entry invariant checks (Debits == Credits, Period lock enforcement)
    │   └── crm_sync.py                   # One-way CRM -> Accounts ingestion tracked by acc_crm_sync_ledger
    │
    ├── utils/
    │   ├── __init__.py
    │   └── email.py                      # Accounts-branded transactional email sender (OTP, invites, Path B alerts)
    │
    ├── templates/                        # Jinja2 UI (Switcher header, Auth, Activation, Org Settings, Errors, Emails)
    ├── static/                           # Isolated Accounts CSS/JS/images
    ├── migrations/                       # Independent Alembic directory
    │   ├── alembic.ini
    │   ├── env.py                        # version_table="acc_alembic_version", include_object -> acc_* only
    │   └── versions/
    └── tests/
        ├── conftest.py
        ├── test_auth_and_otp.py
        ├── test_oauth_pkce_linking.py
        ├── test_org_activation.py
        ├── test_business_switcher_rbac.py
        ├── test_crm_readonly_guard.py
        └── test_migrations_isolation.py
```

---

## 4. Database Architecture & Schema Summary (Diagram 3 of 10)

The complete column-level schema, constraints, indexes, data normalization, and deletion rules are documented in [DATABASE_DESIGN.md](./DATABASE_DESIGN.md). Key Stage 2 reconciliations:
- **`acc_organization` vs `acc_org_workspace`:** Lifecycle `status` (`pending_owner`, `active`, `suspended`, `archived`) and `origin` (`crm_linked`, `accounts_only`) reside strictly on `acc_organization`. Accounting/sync configuration (`fiscal_year_start_month`, `base_currency`, `accounting_method`, `crm_sync_enabled`) resides on 1:1 `acc_org_workspace`. Commercial subscription (`acc_plan`, `acc_subscription`) is intentionally decoupled from `acc_org_workspace` under Draft Proposal `ADR-013` ([ADR.md](./ADR.md)).
- **Shared DB Read-Only Guard (`ADR-005`):** Because MySQL credentials are shared with CRM, `accounts/security/db_guard.py` attaches an `@event.listens_for(acc_db.session, "before_flush")` listener that inspects `session.new | session.dirty | session.deleted` and raises `CRMWriteForbiddenError` if any model or table lacking the `acc_` prefix is modified.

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
        string acc_code UK
        enum origin
        enum status
    }
    ACC_ORG_WORKSPACE["acc_org_workspace"] {
        int id PK
        int acc_organization_id FK,UK
        int fiscal_year_start_month
        string base_currency
        bool crm_sync_enabled
    }
    ACC_USER["acc_user"] {
        int id PK
        int crm_user_id FK,UK
        string email UK
        string phone_e164 UK
        int token_version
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
        enum invitation_purpose
        string token_hash UK
    }
    ACC_ACTIVATION_REQUEST["acc_activation_request"] {
        int id PK
        int crm_organization_id FK
        int requester_acc_user_id FK
        string designated_owner_email
        enum status
    }
    ACC_PASSWORD_RESET_OTP["acc_password_reset_otp"] {
        int id PK
        int acc_user_id FK
        enum purpose
        string otp_hash
    }
    ACC_HANDOFF_NONCE["acc_handoff_nonce"] {
        int id PK
        string jti UK
        datetime consumed_at
    }
    ACC_AUDIT_LOG["acc_audit_log"] {
        int id PK
        int acc_organization_id
        int actor_acc_user_id
        string event_type
    }

    CRM_ORGANIZATION |o--o| ACC_ORGANIZATION : "canonical 1:0..1"
    CRM_USER |o--o| ACC_USER : "optional verified link"
    ACC_ORGANIZATION ||--|| ACC_ORG_WORKSPACE : "1:1 accounting settings"
    ACC_ORGANIZATION ||--o{ ACC_ORG_MEMBER : "memberships"
    ACC_USER ||--o{ ACC_ORG_MEMBER : "M:N user orgs"
    ACC_USER ||--o{ ACC_OAUTH_IDENTITY : "Google / MS SSO"
    ACC_USER ||--o{ ACC_PASSWORD_RESET_OTP : "OTP verify / reset / 2FA"
    ACC_ORGANIZATION ||--o{ ACC_INVITATION : "member & owner invites"
    CRM_ORGANIZATION ||--o{ ACC_ACTIVATION_REQUEST : "Path B approval"
    ACC_ORGANIZATION |o--o{ ACC_AUDIT_LOG : "immutable audit"
```

---

## 5. Alembic Migration Isolation (`ADR-005`)

Accounts runs `accounts/migrations/` independently with `version_table="acc_alembic_version"`.

### Handling Foreign Keys to CRM Parent Tables Safely
In `accounts/models/crm_readonly.py`, minimal read-only `Table` metadata stubs (`organization`, `user`, `customer`, `vendor`, `order_master`) are registered solely so SQLAlchemy resolves `ForeignKey("organization.id")` and `ForeignKey("user.id")`. To guarantee Alembic **never** emits `CREATE`, `ALTER`, or `DROP` DDL against those CRM stub tables during `autogenerate`, `accounts/migrations/env.py` configures:

```python
def include_object(obj, name, type_, reflected, compare_to):
    if type_ == "table":
        return bool(name and name.startswith("acc_"))
    table = getattr(obj, "table", None)
    table_name = getattr(table, "name", "")
    return table_name.startswith("acc_")
```

And every `context.configure(...)` call passes:
- `version_table="acc_alembic_version"`
- `include_object=include_object`
- `compare_type=True`

### Automated Migration Isolation Verification (`test_migrations_isolation.py`)
Every CI run executes an automated isolation test that:
1. Boots a database pre-populated with CRM tables (`organization`, `user`, `customer`, `invoice`, `alembic_version`).
2. Runs `alembic.autogenerate.produce_migrations(mc, acc_db.metadata)` using `env.py`'s exact `include_object` function.
3. Asserts **zero** `DropTableOp`, `ModifyTableOps`, `AddColumnOp`, `DropColumnOp`, or `CreateTableOp` targeting any non-`acc_` table, and verifies `alembic_version` remains untouched after `upgrade`/`downgrade`.

---

## 6. Identity & Onboarding Sequence Workflows (Diagrams 4–10 of 10)

### 6.1 Path A: Direct CRM Admin Activation & Identity Resolution (Diagram 4 of 10)

All 5 identity resolution/retry cases are handled explicitly in `accounts/activation/services.py`:
1. **CRM user has no `acc_user` (`crm_user_id` not found, CRM email unused):** Auto-provision `acc_user` (`crm_user_id = crm_user.id`, `email_verified_at = now` because CRM email is verified by authenticated CRM session) and create `acc_org_member(role='owner')`.
2. **`acc_user` already linked to matching `crm_user_id`:** Reuse that `acc_user` cleanly.
3. **`acc_user` exists with matching email and `crm_user_id IS NULL`:** Require explicit password/re-authentication or OTP confirmation screen before binding `crm_user_id` — never silently merge unlinked accounts!
4. **Conflict (`409`):** CRM email matches an `acc_user` already bound to a *different* `crm_user_id`, OR `crm_user_id` matches a different email -> fail closed with `409 Conflict` and log `HANDOFF_IDENTITY_CONFLICT` in `acc_audit_log`.
5. **Handoff Retries / Idempotency:** Each handoff generates a unique `jti`; `acc_handoff_nonce` blocks replay of any previously used `jti` (`403 Replay Rejected`). If the Admin clicks "Open / Activate Accounts" again in CRM, CRM issues a fresh `jti`: Accounts sees `acc_organization` already exists for `crm_organization_id`, verifies the caller is an active `owner`/`admin` in `acc_org_member`, sets `active_acc_org_id`, and opens the existing workspace cleanly without creating duplicates.

```mermaid
sequenceDiagram
    autonumber
    participant Admin as CRM Owner/Admin
    participant CRM as CRM App (:8000)
    participant Acc as Accounts App (:8002)
    participant DB as MySQL crm_db

    Admin->>CRM: Click "Activate / Open Accounts" (CRM Settings)
    CRM->>DB: Verify User active + CRM Org active/grace + Admin/Owner role
    CRM-->>Admin: Redirect GET /activation/handoff?token=HMAC(crm_org_id, crm_user_id, jti, exp=120s)
    Admin->>Acc: GET /activation/handoff?token=...
    Acc->>Acc: Verify HMAC-SHA256 & exp <= 120s
    Acc->>DB: INSERT acc_handoff_nonce (jti) [Replay guard]
    Acc->>DB: Re-verify live CRM User & Org Admin/Owner eligibility
    alt acc_organization NOT created yet for crm_org_id
        Acc->>Acc: Resolve 5-case Identity Rules (crm_user_id / email / confirm / 409 conflict)
        Acc->>DB: TX: Create acc_organization (crm_linked, active) + acc_org_workspace + acc_org_member(owner)
    else acc_organization ALREADY exists
        Acc->>DB: Check caller has active acc_org_member
        Note right of Acc: If active member -> idempotent open.<br/>If not member -> 409 Ask Owner to invite.
    end
    Acc-->>Admin: Sign Accounts session (active_acc_org_id) -> Dashboard
```

### 6.2 Path B: Staff/Accountant Request & CRM Admin Approval (Diagram 5 of 10)

```mermaid
sequenceDiagram
    autonumber
    participant Staff as Staff / Accountant (Accounts)
    participant Acc as Accounts App (:8002)
    participant DB as MySQL crm_db
    participant Admin as CRM Owner/Admin (CRM)
    participant Owner as Designated Owner

    Staff->>Acc: Login -> Enter exact CRM unique_code
    Acc->>DB: Exact lookup organization.unique_code (no wildcard search)
    Acc->>DB: Ensure no acc_organization exists -> INSERT acc_activation_request (pending, exp=7d)
    Acc-->>Admin: Email alert to CRM Owners/Admins (CRM login review URL)
    Admin->>CRM: Authenticate in CRM -> Review Request -> Choose Initial Owner (Self or Other Email) & Approve
    CRM-->>Acc: Signed Approval Handoff (request_id, crm_org_id, crm_user_id, owner_email, jti)
    Acc->>DB: Verify nonce + Admin + Mark request approved
    alt Designated Owner == Approving Admin
        Acc->>DB: TX: acc_organization(active) + Admin as Owner + Requester active role
    else Designated Owner == Another Person
        Acc->>DB: TX: acc_organization(pending_owner) + acc_invitation(role=owner)
        Note over Acc,DB: All financial/team endpoints return 403 while status = pending_owner
        Acc-->>Owner: Dispatch single-use Owner Invitation email
        Owner->>Acc: Accept Invite + Verify Identity -> TX: acc_org_member(owner), status = active
    end
```

### 6.3 Public Self-Registration + Email OTP Verification (Diagram 6 of 10)

```mermaid
flowchart TD
    A["POST /auth/register\n(Full Name, Email, Optional E.164 Phone, Password)"] --> B["Validate CSRF + Complexity\nCheck normalized email & phone_e164 uniqueness"]
    B --> C["Hash password with Argon2id\nCreate acc_user (email_verified_at = NULL)"]
    C --> D["Generate 6-digit OTP (secrets.randbelow)\nStore Argon2id/HMAC otp_hash (purpose='email_verify', ttl=10m)"]
    D --> E["Send OTP Email via SMTP"]
    E --> F["POST /auth/verify-email\nEnforce max 5 attempts & IP/user rate limit"]
    F -->|Valid| G["TX: Mark OTP used_at + set email_verified_at = NOW\nWrite acc_audit_log"]
    G --> H["Session Login -> Onboarding Hub\n(0 Orgs: Create Business / Request CRM Activation / Pending Invites)"]
    F -->|Invalid / >=5 tries| I["Reject & lock OTP -> Prompt resend after cooldown"]
```

### 6.4 Invitation-Based Registration & Acceptance (Diagram 7 of 10)

```mermaid
sequenceDiagram
    autonumber
    participant Inviter as Org Owner / Admin
    participant Acc as Accounts App
    participant DB as MySQL crm_db
    participant Invitee as Invited User / Designated Owner

    Inviter->>Acc: POST /memberships/invite (email, role)
    Acc->>Acc: Enforce @require_acc_permissions + anti-privilege-escalation
    Acc->>DB: Generate token_urlsafe(32) -> Store SHA-256 token_hash in acc_invitation (ttl=72h)
    Acc-->>Invitee: Email https://accounts.glassentials.in/invitations/<raw_token>
    Invitee->>Acc: GET /invitations/<raw_token>
    Acc->>DB: Lookup SHA-256 hash; check unrevoked, unaccepted, unexpired
    alt Not Logged In & Email Has No acc_user
        Invitee->>Acc: Complete quick Signup form (Password -> Argon2id)
        Acc->>DB: Create acc_user (email_verified_at = NOW via invite token proof)
    else Existing acc_user
        Invitee->>Acc: Login as matching verified acc_user.email
    end
    Acc->>DB: TX (FOR UPDATE): Verify invite email == user email -> Set accepted_at
    Acc->>DB: Upsert acc_org_member(role, active) + if designated_owner -> acc_organization.status = active
    Acc-->>Invitee: Redirect to Active Workspace Dashboard
```

### 6.5 OAuth 2.0 Login + PKCE (`S256`) & Provider Linking (Diagram 8 of 10)

```mermaid
sequenceDiagram
    autonumber
    participant User as User Browser
    participant Acc as Accounts App
    participant IdP as Google / Microsoft Entra ID
    participant DB as MySQL crm_db

    User->>Acc: GET /auth/oauth/{provider}/login
    Acc->>Acc: Generate random state + PKCE code_verifier / code_challenge (S256)
    Acc-->>User: Redirect to Provider Authorize URL (Accounts callback URI)
    User->>IdP: Authenticate & Consent
    IdP-->>User: Callback ?code=...&state=...
    User->>Acc: GET /auth/{provider}/callback
    Acc->>Acc: Constant-time verify state + Exchange code + code_verifier
    Acc->>Acc: Reject unverified email & Microsoft #EXT# guests
    Acc->>DB: Lookup acc_oauth_identity(provider, subject_id)
    alt Provider Subject Linked
        Acc->>Acc: Authenticate linked acc_user -> Sign accounts_session
    else Not Linked Yet, Matching Verified acc_user.email Exists
        Acc-->>User: Prompt Password/OTP Re-Auth Confirmation -> Link acc_oauth_identity
    else Brand New Email
        Acc->>DB: Create acc_user(crm_user_id=NULL, password_hash=NULL, email_verified_at=NOW) + acc_oauth_identity
        Acc-->>User: Redirect to Onboarding Hub
    end
```

### 6.6 Organization / Business Switcher (Diagram 9 of 10)

```mermaid
flowchart LR
    Header["Business Switcher Dropdown (ADR-010)\nShows Active Business + Role-Gated Quick Actions +\nOther Active Businesses + Create New Business"] --> Click["User clicks Business B\nPOST /organizations/switch (CSRF + target_org_id)"]
    Click --> Verify{"Server verifies:\n1. acc_org_member active?\n2. acc_organization status == active?\n(pending_owner/suspended blocked)"}
    Verify -->|No| Reject["403 Forbidden + Audit Log"]
    Verify -->|Yes| SessionUpdate["Update Flask session:\nsession['active_acc_org_id'] = B\n(ZERO DB mutations to acc_user or CRM!)"]
    SessionUpdate --> Redirect["Redirect /dashboard (now scoped to Business B)"]
```

### 6.7 Business Creation & Owner Assignment Decision Tree (Diagram 10 of 10)

```mermaid
flowchart TD
    Start["User clicks 'Create New Business' (ADR-011 & ADR-012)"] --> Mode{"Business Integration Type?"}

    Mode -->|Independent Accounts-Only| AO["Create acc_organization\ncrm_organization_id = NULL\norigin = accounts_only\n(Zero CRM table inserts!)"]
    Mode -->|Link Existing CRM Org| CL{"Is User a Verified CRM Owner/Admin?"}

    CL -->|Yes| PathA["Redirect through CRM Signed Handoff\n(Path A -> 1:1 crm_organization_id)"]
    CL -->|No / Staff| PathB["Submit exact unique_code ->\nPath B Approval Request (acc_activation_request)"]

    AO --> OwnerChoice{"Initial Owner Assignment (ADR-011)?"}
    OwnerChoice -->|Creator is Owner| Self["acc_organization.status = active\nacc_org_member(creator, owner, active)"]
    OwnerChoice -->|Designate Another Person| Other["acc_organization.status = pending_owner\nacc_invitation(role=owner)\nFinancials locked (403) until Owner accepts"]
```

---

## 7. Accounting Domain Boundaries & CRM Integration Safety (`ADR-005`)

### Domain Boundary Table (CRM Operational vs Accounts Financial)
| Domain | CRM (`crm_db` non-`acc_` tables) | Accounts (`crm_db` `acc_*` tables) |
| :--- | :--- | :--- |
| **Operational Masters** | `organization`, `user`, `employee`, `customer`, `vendor`, `lead`, `order_master` | `acc_organization`, `acc_org_workspace`, `acc_user`, `acc_org_member` |
| **Operational Docs** | CRM `invoice` (`Float`, global unique `invoice_number`, `employee.id` FK), `payment`, `vendor_bill`, `vendor_payment`, `expense` (`Float`) | **Future Phase 6–8 GL:** `acc_fiscal_year`, `acc_accounting_period`, `acc_account_group`, `acc_ledger_account`, `acc_voucher`, `acc_journal_entry`, `acc_journal_line` (`DECIMAL(14,2)`) |
| **Sync Boundary** | **Read-Only** from Accounts via `CRMReaderRepository` scoped by `crm_organization_id` | **One-Way Sync Ledger:** `acc_crm_sync_ledger` records deterministic `(crm_source_table, crm_source_id, crm_updated_at)` imports into `acc_voucher`/`acc_journal_entry` idempotently. Accounts **never** writes back into CRM tables. |

### CRM Tenant Suspension / Archival Policy (Safe Default + `OQ-PO-002`)
- **Explicit Prohibition:** When a linked CRM `organization` transitions to `SUSPENDED`, `ARCHIVED`, or `CANCELLED`, Accounts **MUST NEVER** hard-delete or truncate `acc_organization` or any `acc_*` financial ledger rows (preserving statutory tax/audit retention).
- **Safe Baseline Behavior:** CRM-to-Accounts sync (`acc_crm_sync_ledger`) pauses immediately whenever `CRMReaderRepository` sees `organization.status` not in `('active', 'grace')`. Whether non-Owners retain read-only export access (`archived`/`read_only`) or are blocked for non-Owners is pending final Product Owner choice in `OQ-PO-002`.

---

## 8. Business Switcher & Subscription Architecture

- **Switcher Data Contract (`accounts/organizations/services.py`):** Queries active memberships (`acc_org_member.status = 'active'` AND `acc_organization.status IN ('active', 'pending_owner')`) returning active business details, logo path, origin badge (`CRM-Linked` vs `Accounts-Only`), role badge, and role-gated quick links (*Add/Remove Users*, *Business Settings*, *Manage Subscription* per [RBAC_MATRIX.md](./RBAC_MATRIX.md)).
- **Subscription Boundary (`Proposed ADR-013` / `OQ-PO-003`):** Because CRM `saas_subscription` mandates `organization_id NOT NULL` (`model.py`), it cannot store subscriptions for `accounts_only` businesses. Pending `OQ-PO-003` approval, the Switcher reads a unified `SubscriptionSummaryDTO` backed either by independent `acc_plan` / `acc_subscription` tables (`Option A`) or a hybrid CRM/Accounts resolver (`Option B`).

---

## 9. Deployment, Port Verification & Runtime Isolation

| Service | Hostname | Verified Repo Configuration | Live VPS Status | Recommended Port |
| :--- | :--- | :--- | :--- | :--- |
| **CRM App (+ Embedded Super Admin `/admin`)** | `glassentials.in`, `admin.glassentials.in` | [nginx.conf](file:///e:/projects/CRM%20GlassEntials/nginx.conf), [gunicorn.conf.py](file:///e:/projects/CRM%20GlassEntials/gunicorn.conf.py) -> **`127.0.0.1:8000`** (`workers=1`, `eventlet`) | Presumed `8000` (`crm.service`) | **Keep `8000`** |
| **Super Admin Panel** | `admin.glassentials.in` | Routed in repo via `super_admin_bp` on `8000`; **`8001` NOT present in repo** | **UNVERIFIED on live VPS** (`OQ-INF-001` `ss -tlnp` required) | **Do not assume `8001` free** |
| **Accounts Portal** | `accounts.glassentials.in` | New standalone Gunicorn (`worker_class="gthread"`, `workers=2..4`, `threads=4`) | **UNVERIFIED on live VPS** (`OQ-INF-001` `ss -tlnp` required) | **Proposed `127.0.0.1:8002`** |

### Security & Process Boundaries
- **Secrets:** Separate `ACCOUNTS_SECRET_KEY` (must not match CRM `SECRET_KEY`) and shared `CRM_ACCOUNTS_HANDOFF_SECRET` (`>= 32` random bytes, never reused as Flask `SECRET_KEY`).
- **Cookies:** `SESSION_COOKIE_NAME = "accounts_session"`, `HttpOnly = True`, `SameSite = "Lax"`, `Secure = True`, **host-only** (never set `.glassentials.in`).
- **Nginx & Uploads:** Dedicated TLS vhost for `accounts.glassentials.in`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, Nginx rate-limit zones on `/auth/login` and `/auth/forgot-password`, and isolated private upload root `ACCOUNTS_UPLOAD_FOLDER` outside static webroots.
