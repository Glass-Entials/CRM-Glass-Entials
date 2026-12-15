# GlassEntials Accounts Portal — System & Repository Architecture

- **Target Domain:** `https://accounts.glassentials.in`
- **Repository Placement:** `accounts/` inside existing GlassEntials CRM repository (`e:\projects\CRM GlassEntials`)
- **Database:** Existing MySQL schema `crm_db` (`ADR-005`)
- **Document Type:** Stage 2.1 Finalized Architecture Blueprint (Documentation & Design Only — Zero Code Implemented)
- **Companion Specifications:** [SECURITY_MODEL.md](./SECURITY_MODEL.md) · [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) · [RBAC_MATRIX.md](./RBAC_MATRIX.md) · [SRS.md](./SRS.md) · [ADR.md](./ADR.md) · [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md) · [REQUIREMENT_TRACEABILITY.md](./REQUIREMENT_TRACEABILITY.md)

---

## 1. Existing CRM Architecture Baseline (Verified in Repo)

Verified directly in [app.py](file:///e:/projects/CRM%20GlassEntials/app.py), [config.py](file:///e:/projects/CRM%20GlassEntials/config.py), [model.py](file:///e:/projects/CRM%20GlassEntials/model.py), [routes/org.py](file:///e:/projects/CRM%20GlassEntials/routes/org.py), [routes/accounts.py](file:///e:/projects/CRM%20GlassEntials/routes/accounts.py), [services/oauth_service.py](file:///e:/projects/CRM%20GlassEntials/services/oauth_service.py), [utils/tenant.py](file:///e:/projects/CRM%20GlassEntials/utils/tenant.py), [utils/extensions.py](file:///e:/projects/CRM%20GlassEntials/utils/extensions.py), [migrations/env.py](file:///e:/projects/CRM%20GlassEntials/migrations/env.py), [migrations/alembic.ini](file:///e:/projects/CRM%20GlassEntials/migrations/alembic.ini), [gunicorn.conf.py](file:///e:/projects/CRM%20GlassEntials/gunicorn.conf.py), [nginx.conf](file:///e:/projects/CRM%20GlassEntials/nginx.conf), [glassentials.service](file:///e:/projects/CRM%20GlassEntials/glassentials.service), and [requirements.txt](file:///e:/projects/CRM%20GlassEntials/requirements.txt):

1. **Monolithic Single-Process Flask App:** [wsgi.py](file:///e:/projects/CRM%20GlassEntials/wsgi.py) loads `.env` and exposes module-level `app` from [app.py](file:///e:/projects/CRM%20GlassEntials/app.py) (`LoginManager`, `Migrate`, `CSRFProtect`, `SocketIO`, `Talisman`, `Limiter`, 31 blueprints).
2. **Legacy CRM Modules:** `super_admin_bp` (`/admin`) and `accounts` (`Blueprint("accounts")` for CRM invoices in [routes/accounts.py](file:///e:/projects/CRM%20GlassEntials/routes/accounts.py)) share the CRM Flask process.
3. **Deployment & Port Facts Verified in Repo:**
   - [gunicorn.conf.py](file:///e:/projects/CRM%20GlassEntials/gunicorn.conf.py) binds `0.0.0.0:8000`, `worker_class = "eventlet"`, and forces **`workers = 1`** when `SOCKETIO_MESSAGE_QUEUE` is unset.
   - Tracked [nginx.conf](file:///e:/projects/CRM%20GlassEntials/nginx.conf) configures upstream `glassentials_app` (`127.0.0.1:8000`) for **both** `glassentials.in` and `admin.glassentials.in` (`/admin`). Ports `8001` and `8002` do not exist in tracked repository files.
   - [glassentials.service](file:///e:/projects/CRM%20GlassEntials/glassentials.service) states it is an illustrative template and live production runs `crm.service` at `/var/www/CRM-Glass-Entials`. Live VPS listeners and Nginx files remain unverified until `ss -tlnp` check (`OQ-INF-001`).
4. **CRM Multi-Tenancy, Auth & Data Constraints:**
   - `Employee.user_id` is `unique=True` (`1:1`), `User.role` is global (`admin`/`manager`/`employee`), and [switch_org()](file:///e:/projects/CRM%20GlassEntials/utils/tenant.py#L51-L75) mutates `user.organization_id` and `employee.organization_id` in MySQL.
   - `services/oauth_service.py` uses session `state` only (no PKCE).
   - `SaaSSubscription` (`saas_subscription`) enforces `organization_id FK -> organization.id NOT NULL UNIQUE`, preventing standalone billing for `accounts_only` businesses.
   - Legacy CRM `Invoice` and `Expense` store amounts in `db.Float` (`Invoice.invoice_number` has global `unique=True`, `created_by -> employee.id NOT NULL`).

---

## 2. High-Level System & Component Architecture Diagrams

### 2.1 System Context Diagram (Diagram 1 of 10)

```mermaid
flowchart TB
    subgraph Clients["External Actors and Browsers"]
        CRMWeb["CRM Users\nglassentials.in"]
        AdminWeb["Super Admin\nadmin.glassentials.in"]
        AccWeb["Accounts Users and External CAs\naccounts.glassentials.in"]
    end

    subgraph Edge["Nginx Reverse Proxy (443 HTTPS)"]
        VHostCRM["glassentials.in"]
        VHostAdmin["admin.glassentials.in (/admin)"]
        VHostAcc["accounts.glassentials.in"]
    end

    subgraph Runtimes["Independent Gunicorn Services"]
        CRMProc["CRM Process (crm.service)\n127.0.0.1:8000 · eventlet (1 worker)\nCRM SECRET_KEY · CRM Session"]
        AccProc["Accounts Process (accounts.service)\n127.0.0.1:8002 (proposed) · gthread (2-4w)\nACCOUNTS_SECRET_KEY · accounts_session"]
    end

    subgraph ExtServices["External Identity and Mail"]
        OAuth["Google OAuth 2.0 and Microsoft Entra ID\n(PKCE S256 + state)"]
        SMTP["Transactional SMTP\n(OTP and Invitation Delivery)"]
    end

    subgraph Data["Shared MySQL and Isolated Storage"]
        MySQL[("MySQL 8.0: crm_db (InnoDB)\n• CRM tables + alembic_version\n• acc_* tables + acc_alembic_version")]
        Redis[("Redis (REDIS_URL)\nShared Rate-Limit Counters")]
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
    AccProc -->|"RW: acc_* tables\nRO via Guard: CRM tables"| MySQL
    CRMProc --> CRMFiles
    AccProc --> AccFiles
```

### 2.2 Component Architecture & 5-Layer CRM Read-Only Guard (Diagram 2 of 10)

```mermaid
flowchart LR
    Req["HTTPS Request\naccounts.glassentials.in"] --> AppFactory["accounts/app.py\ncreate_app() + ProxyFix + Talisman + CSRF"]

    AppFactory --> GuardChain["Auth and Tenant Guard\n@acc_login_required (token_version)\n-> @require_active_org\n-> @require_acc_permissions"]

    GuardChain --> AuthMod["auth/\nArgon2id · E.164 phone_e164\nKeyed HMAC OTP · PKCE OAuth"]
    GuardChain --> OrgMod["organizations/\nSwitcher · Business Creation\nSettings · Logo"]
    GuardChain --> MemMod["memberships/\nInvites · Rejoin History\nLast-Owner Lock"]
    GuardChain --> ActMod["activation/\nPath A Handoff Verify\nPath B Approval Flow"]
    GuardChain --> AccMod["accounting/\nPhase 6-8 COA · Journals\nPeriods · One-Way CRM Sync"]

    AuthMod & OrgMod & MemMod & ActMod & AccMod --> SecCore["security/\npermissions.py · tokens.py · rate_limits.py"]
    SecCore --> AccModels["models/ (acc_* ORM)\nSQLAlchemy acc_db"]
    ActMod & AccMod --> CRMRepo["repositories/crm_reader.py\nStrict Read-Only DTO Queries"]

    AccModels --> FlushGuard["db_guard.py Layer 2-3\nbefore_flush + do_orm_execute\n+ before_cursor_execute DML Guard"]
    CRMRepo --> FlushGuard
    FlushGuard --> DB[("MySQL crm_db\n(acc_* RW / CRM RO)")]
```

---

## 3. Repository Package Layout (`accounts/`)

Accounts runs as a self-contained Flask factory package (`accounts/`) alongside CRM without touching [app.py](file:///e:/projects/CRM%20GlassEntials/app.py), [model.py](file:///e:/projects/CRM%20GlassEntials/model.py), or CRM's legacy [routes/accounts.py](file:///e:/projects/CRM%20GlassEntials/routes/accounts.py) (`Blueprint("accounts")`). Accounts blueprints use explicit `acc_*` names (`acc_auth`, `acc_org`, `acc_member`, `acc_activation`, `acc_dash`, `acc_ledger`).

```text
CRM GlassEntials/
├── app.py                                # Existing CRM app (untouched)
├── model.py                              # Existing CRM models (untouched)
├── routes/                               # Existing CRM blueprints (routes/accounts.py = legacy CRM Invoices)
├── migrations/                           # Existing CRM Alembic (alembic_version)
├── docs/accounts/                        # Stage 2.1 Authoritative Architecture & Security Suite
└── accounts/                             # NEW: Independent Accounts Portal Flask Package
    ├── __init__.py
    ├── app.py                            # create_app(), ProxyFix, Talisman, CSRFProtect, error handlers, db_guard init
    ├── wsgi.py                           # Exports `application = create_app()` for Gunicorn
    ├── config.py                         # AccountsConfig (ACCOUNTS_SECRET_KEY, ACCOUNTS_OTP_HMAC_SECRET, CRM_ACCOUNTS_HANDOFF_SECRET)
    ├── extensions.py                     # acc_db = SQLAlchemy(), acc_login_manager, acc_csrf, acc_limiter, acc_migrate
    ├── gunicorn.conf.py                  # Bind 127.0.0.1:8002 (proposed), worker_class="gthread", workers=2..4, threads=4
    ├── accounts.service.example          # Reference systemd unit
    ├── nginx.accounts.conf.example       # Reference Nginx vhost for accounts.glassentials.in
    │
    ├── models/                           # Phase 1-5 acc_* models + Phase 6-8 future accounting models
    │   ├── user.py                       # acc_user (phone_e164), acc_oauth_identity, acc_password_reset_otp (otp_nonce)
    │   ├── organization.py               # acc_organization, acc_org_workspace
    │   ├── membership.py                 # acc_org_member (active_slot_key partial unique history guard)
    │   ├── invitation.py                 # acc_invitation (pending_slot_key)
    │   ├── activation.py                 # acc_activation_request (pending_req_key), acc_handoff_nonce
    │   ├── audit.py                      # acc_audit_log
    │   └── crm_readonly.py               # Lightweight CRM Table stubs solely for FK target resolution & read queries
    │
    ├── repositories/
    │   └── crm_reader.py                 # Read-only repository returning immutable frozen DTOs scoped by crm_organization_id
    │
    ├── security/
    │   ├── permissions.py                # Canonical 25-permission 5-role matrix (RBAC_MATRIX.md)
    │   ├── decorators.py                 # @acc_login_required (token_version), @require_active_org, @require_acc_permissions
    │   ├── db_guard.py                   # before_flush + do_orm_execute + before_cursor_execute CRM write guard
    │   ├── tokens.py                     # Argon2id passwords, keyed HMAC-SHA256 OTP, SHA-256 invites, HMAC handoffs
    │   └── rate_limits.py                # Login, OTP, and unique_code lookup throttling
    │
    ├── auth/                             # routes.py, services.py (E.164 normalization), forms.py, oauth.py (PKCE S256)
    ├── organizations/                    # Switcher routes/services, business creation, settings, logo handling
    ├── memberships/                      # Invite lifecycle, rejoin preserving history, last-owner FOR UPDATE guard
    ├── activation/                       # Path A 5-case identity resolution, Path B exact-code request & approval handoff
    ├── dashboard/                        # Active org KPIs + read-only CRM overview DTOs
    ├── accounting/                       # Phase 6-8: plans/subs, COA, fiscal periods, double-entry journals, crm_sync.py
    ├── utils/                            # Transactional email delivery + validation helpers
    ├── templates/ & static/              # Isolated Accounts UI (no static mixing with CRM uploads)
    ├── migrations/                       # Independent Alembic (`acc_alembic_version`, include_object -> acc_* only)
    └── tests/                            # Auth/OTP, PKCE OAuth, Switcher/RBAC, Activation, Membership, CRM Guard, Migration Isolation
```

---

## 4. Database Architecture, Migrations & Membership Lifecycle

Full DDL details, `phone_e164` normalization, cryptographic OTP specs (`otp_nonce` + HMAC-SHA256), and Phase 6–8 accounting entities are defined in [DATABASE_DESIGN.md](./DATABASE_DESIGN.md).

### 4.1 Database ERD (Diagram 3 of 10)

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
        enum origin
        enum status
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
        string token_hash UK
        string pending_slot_key UK
    }
    ACC_ACT_REQ["acc_activation_request"] {
        int id PK
        int crm_organization_id FK
        int requester_acc_user_id FK
        enum status
        string pending_req_key UK
    }
    ACC_NONCE["acc_handoff_nonce"] {
        int id PK
        string jti UK
        datetime consumed_at
    }
    ACC_AUDIT["acc_audit_log"] {
        int id PK
        int acc_organization_id
        int actor_acc_user_id
        string event_type
    }

    CRM_ORG |o--o| ACC_ORG : "1:0..1 canonical link"
    CRM_USER |o--o| ACC_USER : "optional verified link"
    ACC_ORG ||--|| ACC_WS : "1:1 workspace config"
    ACC_USER ||--o{ ACC_OAUTH : "SSO links"
    ACC_USER ||--o{ ACC_OTP : "HMAC OTPs"
    ACC_ORG ||--o{ ACC_MEMBER : "active + historical members"
    ACC_USER ||--o{ ACC_MEMBER : "M:N memberships"
    ACC_ORG ||--o{ ACC_INVITE : "invitations"
    ACC_USER ||--o{ ACC_ACT_REQ : "Path B request"
    CRM_ORG ||--o{ ACC_ACT_REQ : "target CRM org"
    ACC_ORG |o--o{ ACC_AUDIT : "immutable audit"
```

### 4.2 Alembic Migration Isolation (`ADR-005`)
- `accounts/migrations/env.py` configures `version_table="acc_alembic_version"` across both online and offline runs.
- `crm_readonly.py` declares lightweight read-only metadata `Table` stubs (`organization`, `user`, `customer`, `vendor`, `order_master`) solely for SQLAlchemy FK target resolution.
- `include_object` rejects every non-`acc_` object (`table`, `column`, `index`, `unique_constraint`, `foreign_key_constraint`) so Alembic **never** inspects or emits DDL for CRM tables:
  ```python
  def include_object(obj, name, type_, reflected, compare_to):
      if type_ == "table":
          return bool(name and name.startswith("acc_"))
      table = getattr(obj, "table", None)
      return getattr(table, "name", "").startswith("acc_")
  ```
- **Automated CI Gate (`test_migrations_isolation.py`):** Pre-populates an ephemeral schema with CRM tables + `alembic_version`, invokes `alembic.autogenerate.produce_migrations`, and asserts **zero** ops on non-`acc_` tables.

### 4.3 Membership Lifecycle & Rejoin Guarantees (R-13 Remediation)
- **Active + Suspended Uniqueness with Full Removal History:** `acc_org_member.active_slot_key` (`GENERATED ALWAYS AS (IF(status IN ('active', 'suspended'), CONCAT(acc_organization_id, ':', acc_user_id), NULL)) STORED`, `UNIQUE`) guarantees:
  1. At most **one** non-removed membership row (`active` or `suspended`) per `(acc_organization_id, acc_user_id)`.
  2. Removed memberships (`status = 'removed'`, `removed_at`, `removed_by_acc_user_id`, `removal_reason`) set `active_slot_key = NULL`, preserving historical records when a user leaves and later **rejoins** via a new `acc_invitation` creating a fresh active row.
  3. Suspended users (`status = 'suspended'`) hold a non-null `active_slot_key`, blocking new invite acceptance (`403`) until explicitly unsuspended by an `owner`/`admin`.
- **Concurrent Invitation & Last-Owner Safety:** Both invite acceptance and role/removal mutations acquire `SELECT ... FOR UPDATE` on `(acc_organization_id, acc_user_id)` and active `owner` rows inside a single ACID transaction, preventing duplicate active members, race-condition invitation double-spend, and last-owner deletion.

---

## 5. Identity, Onboarding & Switching Sequences (Diagrams 4–10 of 10)

### 5.1 Path A: Direct CRM Admin Activation & 5-Case Identity Resolution (Diagram 4 of 10)

All 5 identity & retry cases are deterministic:
1. **CRM User with NO matching `acc_user`:** Auto-create `acc_user` (`crm_user_id = crm_user.id`, normalized CRM email, `email_verified_at = now`) + `acc_organization(crm_linked, active)` + `acc_org_member(owner, active)`.
2. **`acc_user` already linked to matching `crm_user_id`:** Reuse `acc_user`, create workspace (if first time) + `acc_org_member(owner, active)`.
3. **`acc_user` exists with matching email and `crm_user_id IS NULL`:** Pause on explicit **Re-Auth Link Confirmation** step (require existing `acc_user` password or Email OTP) before writing `crm_user_id` — prevents unverified email takeover.
4. **Cross-Link Conflict (`409 Conflict`):** CRM email matches an `acc_user` bound to a *different* `crm_user_id` (or `crm_user_id` matches a different email) -> fail closed `409` + `acc_audit_log`.
5. **Handoff Replay vs Idempotent Re-Click:** Reusing an old token (`jti`) fails immediately (`403` via `uq_acc_handoff_jti`). Clicking "Open Accounts" again in CRM issues a fresh `jti`; if `acc_organization` already exists for `crm_organization_id`, active `owner`/`admin` members open it idempotently, whereas non-members receive `409 Conflict` instructing them to request an invitation.

```mermaid
sequenceDiagram
    autonumber
    participant Admin as CRM Owner/Admin
    participant CRM as CRM App (:8000)
    participant Acc as Accounts App (:8002)
    participant DB as MySQL crm_db

    Admin->>CRM: Click "Activate / Open Accounts" (CRM Settings)
    CRM->>DB: Verify active CRM User + CRM Org (active/grace) + Admin/Owner role
    CRM-->>Admin: Redirect with HMAC-SHA256 token (jti, exp<=120s, crm_org_id, crm_user_id)
    Admin->>Acc: GET /activation/handoff?token=...
    Acc->>Acc: Verify HMAC signature (CRM_ACCOUNTS_HANDOFF_SECRET) and exp <= 120s
    Acc->>DB: INSERT acc_handoff_nonce (jti) + re-verify live CRM User/Org authorization
    alt acc_organization NOT yet linked to crm_org_id
        Acc->>Acc: Execute 5-Case Identity Resolution (link / re-auth confirm / 409 conflict)
        Acc->>DB: TX: Create acc_organization (active) + acc_org_workspace + acc_org_member (owner)
    else acc_organization ALREADY exists
        Acc->>DB: Check caller active acc_org_member -> Idempotent open OR 409 Non-Member
    end
    Acc-->>Admin: Issue host-only accounts_session (active_acc_org_id) -> Dashboard
```

### 5.2 Path B: Staff Activation Request & CRM Admin Approval (Diagram 5 of 10)

- **Exact Org Lookup:** Accounts queries `organization.unique_code` strictly by exact uppercase equality (rate-limited, generic response).
- **Post-Approval Requester Role (`OQ-PO-001`):**
  - **Recommended Safe Default:** Requester specifies `requested_role` among non-owner operational roles (`accountant` default, `admin`, `finance_executive`, `viewer`), reviewed visibly by the CRM Admin during approval. Upon Owner acceptance (`acc_organization.status -> active`), the requester's `acc_org_member` row is activated automatically with that approved non-owner role.
  - **Business Policy Gate (`OQ-PO-001`):** Product Owner must confirm CRM-side approval UI placement (`routes/org.py` `/org/settings` card + email link) and final requester interim/post-approval role rule.

```mermaid
sequenceDiagram
    autonumber
    participant Staff as Staff / Accountant (Accounts)
    participant Acc as Accounts App (:8002)
    participant DB as MySQL crm_db
    participant Admin as CRM Owner/Admin (CRM)
    participant Owner as Designated Owner

    Staff->>Acc: Login (verified email) -> Submit exact CRM unique_code + requested_role
    Acc->>DB: Exact lookup organization.unique_code -> Ensure unlinked -> INSERT acc_activation_request (pending)
    Acc-->>Admin: Alert CRM Org Owners/Admins to review in CRM
    Admin->>CRM: Authenticate in CRM -> Approve Request + Designate Initial Owner (Self or Email)
    CRM-->>Acc: Signed Approval Handoff (request_id, crm_org_id, crm_user_id, owner_email, jti)
    Acc->>DB: Consume nonce + Verify CRM Admin + Mark request approved
    alt Designated Owner == Approving Admin
        Acc->>DB: TX: acc_organization(active) + Admin as Owner + Requester active (requested_role)
    else Designated Owner == Another Person
        Acc->>DB: TX: acc_organization(pending_owner) + acc_invitation(role=owner)
        Note over Acc,DB: All operational/financial routes return 403 while pending_owner
        Acc-->>Owner: Email single-use Owner Invitation
        Owner->>Acc: Accept Invite (email match + verified) -> TX: Owner active + status=active + Requester active
    end
```

### 5.3 Public Registration + Keyed HMAC Email OTP (Diagram 6 of 10)

```mermaid
flowchart TD
    A["POST /auth/register\n(Full Name, Email, Optional E.164 phone_e164, Password)"] --> B["Validate CSRF + Password Complexity\nNormalize email + phone_e164"]
    B --> C["Hash password with Argon2id\nCreate acc_user (email_verified_at = NULL, 0 memberships)"]
    C --> D["Generate 6-digit CSPRNG OTP + otp_nonce\nStore Keyed HMAC-SHA256 otp_hash (ttl=10m)"]
    D --> E["Send Email OTP via SMTP (60s resend cooldown)"]
    E --> F["POST /auth/verify-email\nConstant-time hmac.compare_digest (max 5 tries, IP/email rate limit)"]
    F -->|Valid| G["TX: Mark OTP used_at + set email_verified_at = NOW + acc_audit_log"]
    G --> H["Authenticated Session -> Onboarding Hub (0 Businesses)"]
    F -->|Invalid / >=5 tries| I["Invalidate OTP -> Return generic error / cooldown resend"]
```

### 5.4 Invitation Registration & History-Safe Rejoin (Diagram 7 of 10)

```mermaid
sequenceDiagram
    autonumber
    participant Inviter as Org Owner / Admin
    participant Acc as Accounts App
    participant DB as MySQL crm_db
    participant Invitee as Invited User / Designated Owner

    Inviter->>Acc: POST /memberships/invite (email, role) [admin blocked from owner role]
    Acc->>DB: TX (FOR UPDATE): Verify not suspended + no duplicate pending_slot_key -> SHA-256 token_hash (72h)
    Acc-->>Invitee: Email https://accounts.glassentials.in/invitations/<raw_token>
    Invitee->>Acc: GET /invitations/<raw_token>
    Acc->>DB: Verify SHA-256 hash unrevoked, unaccepted, unexpired
    alt Brand-new email (no acc_user)
        Invitee->>Acc: Set Password (Argon2id) + optional phone_e164 -> Create verified acc_user
    else Existing acc_user
        Invitee->>Acc: Authenticate as matching verified acc_user.email
    end
    Acc->>DB: TX (FOR UPDATE): Confirm not suspended -> Mark accepted_at -> INSERT active acc_org_member
    Note right of DB: Preserves prior status='removed' history rows via active_slot_key!
    Acc-->>Invitee: Redirect to Active Organization Dashboard
```

### 5.5 OAuth 2.0 Login + PKCE (`S256`) & Identity Linking (Diagram 8 of 10)

```mermaid
sequenceDiagram
    autonumber
    participant User as User Browser
    participant Acc as Accounts App
    participant IdP as Google / Microsoft Entra ID
    participant DB as MySQL crm_db

    User->>Acc: GET /auth/oauth/{provider}/login
    Acc->>Acc: Store state + PKCE code_verifier in accounts_session; send challenge (S256)
    Acc-->>User: Redirect to Provider Authorize URL (Accounts callback)
    User->>IdP: Authenticate and Consent
    IdP-->>User: Callback ?code=...&state=...
    User->>Acc: GET /auth/{provider}/callback
    Acc->>Acc: Compare state (compare_digest) + Token Exchange with code_verifier
    Acc->>Acc: Reject unverified email and Microsoft #EXT# guests
    Acc->>DB: Lookup acc_oauth_identity(provider, subject_id)
    alt Subject Linked
        Acc->>Acc: Authenticate linked acc_user -> Sign accounts_session
    else Matching Verified acc_user.email Exists (Subject Unlinked)
        Acc-->>User: Explicit Link Confirmation (Password or Email OTP) -> INSERT acc_oauth_identity
    else Brand New Verified Email
        Acc->>DB: Create acc_user (crm_user_id=NULL, password_hash=NULL) + acc_oauth_identity
        Acc-->>User: Redirect to Onboarding Hub
    end
```

### 5.6 Organization / Business Switcher (Diagram 9 of 10)

```mermaid
flowchart LR
    Header["Business Switcher Panel (ADR-010)\nActive Business Card · Subscription Pill · Role-Gated Quick Links · Other Businesses · Create CTA"] --> Click["User picks Business B\nPOST /organizations/switch (CSRF + target_org_id)"]
    Click --> Verify{"Server verifies DB state:\n1. acc_org_member status = active?\n2. acc_organization status = active?"}
    Verify -->|No| Reject["403 Forbidden + acc_audit_log"]
    Verify -->|Yes| SessionUpdate["Update Flask session:\nsession['active_acc_org_id'] = B\n(ZERO DB writes to acc_user or CRM!)"]
    SessionUpdate --> Redirect["Redirect /dashboard (scoped to Business B)"]
```

### 5.7 Business Creation & Owner Designation (Diagram 10 of 10)

```mermaid
flowchart TD
    Start["User clicks 'Create New Business' (ADR-011 and ADR-012)"] --> Mode{"Business Origin?"}
    Mode -->|Independent Accounts-Only| AO["Create acc_organization\ncrm_organization_id = NULL\norigin = accounts_only\n(Zero CRM DB inserts)"]
    Mode -->|Link Existing CRM Org| CL{"Verified CRM Owner/Admin?"}
    CL -->|Yes| PathA["CRM Signed Handoff -> Path A\n(1:1 crm_organization_id)"]
    CL -->|No / Staff| PathB["Exact unique_code -> Path B\nActivation Request"]

    AO --> OwnerChoice{"Initial Owner (ADR-011)?"}
    OwnerChoice -->|Creator is Owner| Self["acc_organization.status = active\nacc_org_member(creator, owner, active)"]
    OwnerChoice -->|Designate Another Email| Other["acc_organization.status = pending_owner\nacc_invitation(role=owner)\nAll operations blocked (403) until Owner accepts"]
```

---

## 6. Accounting Domain Integrity & CRM Synchronization (Section 5.D)

Detailed entity definitions reside in [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) Section 3. All Phases 6–8 ledger workflows obey these strict invariants:

1. **Double-Entry & Debit-Credit Balancing:** Every posted `acc_journal_entry` MUST satisfy `SUM(acc_journal_line.debit_amount) == SUM(acc_journal_line.credit_amount) > 0` inside an atomic database transaction, checked both in service validation and DB `CHECK` constraints.
2. **Fixed-Point Monetary Precision:** All ledger/voucher/line amounts strictly use `DECIMAL(14, 2)` (never `FLOAT`), eliminating floating-point rounding drift observed in legacy CRM `Invoice`/`Expense`.
3. **Atomic Voucher Numbering:** `acc_voucher_sequence` assigns sequential numbers per `(acc_organization_id, acc_fiscal_year_id, voucher_type)` strictly at posting transition under `SELECT ... FOR UPDATE`.
4. **Draft -> Posted -> Reversed Lifecycle & Immutability:**
   - `draft` vouchers are editable per `RBAC_MATRIX.md` without creating GL impact.
   - `posted` vouchers generate an **immutable** `acc_journal_entry`; neither `acc_journal_entry` nor `acc_journal_line` rows may ever be `UPDATE`d or `DELETE`d after posting.
   - Errors in posted vouchers are corrected exclusively via a linked counter-entry **reversal** (`reverses_journal_entry_id`) updating voucher `status = 'reversed'` and keeping a complete trail in `acc_audit_log`.
5. **Fiscal Years & Period Controls:** Posting requires an active `acc_fiscal_year` (`open`) and matching `acc_accounting_period` whose `status == 'open'` (or `'closed'` only if explicit period-override policy allows; `'locked'` blocks 100% of writes until Owner `period.reopen`).
6. **Concurrency & Idempotent Posting:** Posting acquires `SELECT ... FOR UPDATE` on `(acc_voucher.id, acc_accounting_period.id)` and honors `(acc_organization_id, idempotency_key)` so duplicate network retries return the existing posted entry rather than double-posting.
7. **One-Way CRM Sync & Recovery (`acc_crm_sync_ledger`):**
   - `crm_sync.py` reads CRM `invoice`, `payment`, `expense`, `vendor_bill`, `vendor_payment` via `CRMReaderRepository` DTOs, converts amounts cleanly to `DECIMAL(14,2)`, and records `UNIQUE(acc_organization_id, source_table, source_record_id)`.
   - Failed imports roll back cleanly, store diagnostics on `sync_status = 'failed'`, and retry idempotently without creating duplicate vouchers.

---

## 7. Subscription Architecture Evaluation (`Proposed ADR-013` — Unapproved)

CRM's `saas_subscription` mandates `organization_id FK -> organization.id NOT NULL UNIQUE`, so it cannot represent `accounts_only` businesses. Three options were evaluated cleanly against `ADR-001`, `ADR-010`, and `ADR-012`:

| Model | Summary | Pros | Cons | Verdict |
| :--- | :--- | :--- | :--- | :--- |
| **Option A: Independent Accounts Subscription (`acc_plan` + `acc_subscription`)** | Dedicated `acc_plan` and `acc_subscription` (`acc_organization_id UNIQUE`) serving both `accounts_only` and `crm_linked` orgs via `source = 'accounts_direct' \| 'crm_bundled'`. | Single clean schema and Business Switcher DTO (`SubscriptionSummaryDTO`); decouples CRM billing cycles from Accounts billing; clean upgrade/downgrade paths. | Requires new payment/webhook integration or CRM bundle sync later (Phase 6). | **Recommended Baseline (Pending `OQ-PO-003`)** |
| **Option B: CRM `saas_subscription` Only** | Reuse CRM `saas_subscription` for all orgs. | Zero new tables. | **Infeasible:** Breaks `ADR-001` & `ADR-012` because `accounts_only` orgs lack `organization.id`. | **Rejected** |
| **Option C: Hybrid Resolver** | Read CRM `saas_subscription` for `crm_linked` orgs (redirecting "Manage Subscription" to CRM); create `acc_subscription` solely for `accounts_only` orgs. | Minimal duplication if CRM+Accounts are always sold as one CRM SKU for linked tenants. | Split billing UX & trial logic across two apps (`glassentials.in` vs `accounts.glassentials.in`). | Viable Alternative (`OQ-PO-003`) |

- **Lifecycle States:** `trial` -> `active` -> `grace` -> `past_due` -> `suspended` -> `cancelled`.
- **Entitlement & Upgrade Permissions:** Controlled strictly by `subscription.view` and `subscription.manage` (`owner` default; `OQ-PO-004`). `Proposed ADR-013` stays explicitly **Draft / Unapproved** until `OQ-PO-003` is confirmed.

---

## 8. CRM Suspension, Archival & Restoration Handling (Section 5.F)

Because accounting ledgers are statutory business records, **Accounts NEVER automatically deletes or purges `acc_*` accounting records when a CRM organization or user changes status.**

| CRM Event | CRM Sync (`acc_crm_sync_ledger`) | Accounts Workspace Operational Writes | Statutory Read / Financial Export | Org Archival / Restore Behavior |
| :--- | :--- | :--- | :--- | :--- |
| **CRM `organization` -> `SUSPENDED` or CRM subscription expired** | **Paused immediately** (`crm_sync_paused_reason`) | **Policy Pending (`OQ-PO-002`):** Rec Default: Read-only export allowed for active members while sync paused (or Owner-gated lock if bundled billing suspension applies). | **Preserved & Readable** (recommended default pending `OQ-PO-002`) | Zero deletion of `acc_*` records; audit logged. |
| **CRM `organization` -> `ARCHIVED` / `CANCELLED`** | **Stopped permanently** (`crm_sync_enabled = 0`) | Recommend transitioning workspace to read-only export / Owner confirmation to archive (`OQ-PO-002`). | **Preserved** (`ON DELETE RESTRICT` FK prevents CRM hard delete). | `acc_organization` archived only via explicit Owner action (`org.archive`). |
| **CRM `user` deactivated (`is_active=False`)** | Unchanged for org | Does **not** delete `acc_user` unless `OQ-PO-008` policy mandates automatic suspension of CRM-linked workspaces; standalone/CA org memberships remain intact. | Unchanged per active Accounts RBAC | Auditable unlink/suspend path (`OQ-PO-008`). |
| **CRM Owner role removed in CRM** | Unchanged for org | Existing `acc_org_member` (`owner`) in Accounts stays intact until explicitly updated inside Accounts (`ADR-003` independence); last-owner rule enforced. | Unchanged | Optional security alert emitted to Accounts Owners. |
| **CRM `organization` restored -> `ACTIVE`** | **Resumes** (`crm_sync_paused_reason = NULL`, sync watermark re-evaluated) | Workspace returns to normal `active` operational mode automatically if previously paused due to CRM status. | Normal access restored | Logged in `acc_audit_log`. |

---

## 9. Deployment, Port Allocation & Runtime Isolation (Section 5.G)

| Service | Hostname | Verified Repo Config | Live VPS Status | Recommended Port / Action |
| :--- | :--- | :--- | :--- | :--- |
| **CRM App (+ `/admin` Super Admin)** | `glassentials.in`, `admin.glassentials.in` | [nginx.conf](file:///e:/projects/CRM%20GlassEntials/nginx.conf), [gunicorn.conf.py](file:///e:/projects/CRM%20GlassEntials/gunicorn.conf.py) -> `127.0.0.1:8000` (`workers=1`, `eventlet`) | **UNVERIFIED locally** (runs `crm.service` per `glassentials.service`) | Keep `8000` |
| **Super Admin Panel** | `admin.glassentials.in` | Routed in repo via `super_admin_bp` on `8000`; **`8001` NOT present in repo** | **UNVERIFIED on live VPS** (`ss -tlnp` required) | Never assume `8001` free without live `ss -tlnp` |
| **Accounts Portal** | `accounts.glassentials.in` | Standalone `create_app()` + `accounts/wsgi.py` + `accounts/gunicorn.conf.py` (`gthread`, `workers=2..4`, `threads=4`) | **UNVERIFIED on live VPS** (`OQ-INF-001`) | Proposed **`127.0.0.1:8002`** after VPS check |

- **Secrets & Environment Isolation:** Separate `ACCOUNTS_SECRET_KEY`, dedicated `ACCOUNTS_OTP_HMAC_SECRET`, shared `CRM_ACCOUNTS_HANDOFF_SECRET`, `SESSION_COOKIE_NAME="accounts_session"` (host-only), `REDIS_URL`, `ACCOUNTS_UPLOAD_FOLDER`.
- **Health Check & Zero-CRM-Impact Rollback:** `/health` verifies process + DB connectivity (read-only `SELECT 1`); rollback stops `accounts.service`, removes the `accounts` Nginx vhost, and leaves CRM on port `8000` untouched.
