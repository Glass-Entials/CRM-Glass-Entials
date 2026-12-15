# Software Requirements Specification (SRS): GlassEntials Accounts Portal

**Project:** GlassEntials Accounts (`https://accounts.glassentials.in`)  
**Companion System:** GlassEntials CRM (`https://glassentials.in`)  
**Version:** 1.0 (Pre-Implementation Architecture Baseline)  
**Document Companions:** [ARCHITECTURE.md](./ARCHITECTURE.md) · [ADR.md](./ADR.md) · [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md)

---

## 1. Introduction

This Software Requirements Specification (SRS) defines the functional, non-functional, security, database, integration, and deployment requirements for **GlassEntials Accounts**, a dedicated financial and accounting portal hosted at `https://accounts.glassentials.in`. The system is designed to operate as an independent Flask application sharing the existing `crm_db` MySQL instance through strict table ownership (`acc_` prefix), independent migrations (`acc_alembic_version`), and isolated authentication/session boundaries.

---

## 2. Purpose and Scope

### In Scope (Phase 1 Core + CRM Integration Baseline)
- Independent Accounts Portal identity (`acc_user`), multi-method login (Email+Password, Mobile+Password, Google OAuth, Microsoft OAuth), Email OTP verification & password recovery.
- Multi-organization architecture (`acc_organization`, `acc_org_workspace`, `acc_org_member`) with 5 org-scoped RBAC roles (`Owner`, `Admin`, `Accountant`, `Finance Executive`, `Viewer`).
- Dual CRM Organization Activation workflows (Path A signed Admin handoff & Path B staff request + CRM Admin approval), plus independent Accounts-only business creation and designated-owner invitations.
- Interactive Business Switcher header component and team membership/invitation management.
- Read-only consumption of canonical CRM tables (`organization`, `customer`, `vendor`, `order_master`, `invoice`, `expense`) to support subsequent accounting/ledger phases.

### Out of Scope (Explicitly Excluded)
- Modifying existing CRM operational logic, CRM UI modules, CRM `alembic_version`, or CRM user sessions.
- Mobile/SMS OTP password recovery (`ADR-009`).
- Rewriting or automatically merging legacy CRM `routes/accounts.py` invoices into `acc_*` without an explicit Phase 2 sync contract (`OQ-INT-005`).

---

## 3. Business Objectives

1. **Decouple Accounting Scale & Security:** Run Accounts in its own Gunicorn/Nginx runtime (`127.0.0.1:8002`) so multi-worker reporting and financial workflows do not contend with CRM's single `eventlet` Socket.IO worker (`127.0.0.1:8000`).
2. **Support External Bookkeepers & Multi-Business Owners:** Allow a single user or Chartered Accountant (CA) to belong to multiple businesses concurrently with distinct per-organization permissions (`ADR-003`, `ADR-010`).
3. **Eliminate Single-Tenant CRM Constraints:** Avoid CRM's `Employee` 1:1 `user_id` uniqueness and `switch_org()` DB mutation (`utils/tenant.py`), enabling both CRM-linked and standalone Accounts-only organizations (`ADR-001`, `ADR-002`, `ADR-012`).
4. **Zero-Friction Verified Onboarding:** Enable verified CRM Admins to activate an Accounts workspace securely without risking `unique_code` spoofing (`ADR-004`).

---

## 4. Existing System Overview

Verified findings from `e:\projects\CRM GlassEntials`:
- **Application:** Monolithic Flask 3.0.3 (`app.py`, `wsgi.py`), SQLAlchemy 2.0.31 (`model.py`), 31 blueprints including `super_admin_bp` (`/admin`) and legacy CRM invoicing (`routes/accounts.py`).
- **Database:** MySQL (`crm_db` via PyMySQL), managed by Flask-Migrate (`alembic_version`, head `l7b8c9d0e1f2`).
- **Auth & Sessions:** `Flask-Login`, Werkzeug password hashes, email OTP 2FA, Google & Microsoft OAuth (`services/oauth_service.py`), host-only cookies.
- **Deployment (Repo Config):** `gunicorn.conf.py` (`0.0.0.0:8000`, `eventlet`, `workers=1`), `nginx.conf` (`glassentials.in` and `admin.glassentials.in` → `127.0.0.1:8000`). Live VPS `crm.service` and port `8001` status remain unverified in runtime (`OQ-INF-001`).

---

## 5. Proposed System Overview

GlassEntials Accounts (`accounts/`) resides cleanly as a self-contained application package using Flask Application Factory (`create_app()`), its own `acc_db` SQLAlchemy instance, isolated Alembic history (`acc_alembic_version` filtering exclusively `acc_*` tables), independent `ACCOUNTS_SECRET_KEY`, and independent Gunicorn service on proposed port `8002` behind Nginx for `accounts.glassentials.in`.

---

## 6. User Types and Organization Roles

### System Identity Categories
1. **Unlinked Public User:** Self-registered `acc_user` with zero active `acc_org_member` memberships until creating a business, activating a CRM org, or accepting an invitation.
2. **CRM-Linked User:** `acc_user` linked via verified `crm_user_id -> user.id` (e.g., CRM Owner/Admin or staff).
3. **Accounts-Only User:** `acc_user` (`crm_user_id IS NULL`) who never requires CRM `user` or `employee` rows (`ADR-002`).

### Organization-Scoped Roles (`acc_org_member.role`, per `ADR-003`)
| Role | Intended Persona | Core Authority Scope |
| :--- | :--- | :--- |
| **Owner** | Business Proprietor / Managing Director | Full tenant control, transfer/manage Owners, delete/archive org, subscription & billing, all financial & user permissions. At least one active Owner must exist per active org. |
| **Admin** | Finance Head / Operations Lead | Manage users & invitations (non-Owner), org settings, accounting periods, all vouchers, reports, and CRM sync settings. Cannot remove/demote last Owner. |
| **Accountant** | Internal Senior Accountant / External CA | Create/edit/post journals, invoices, bills, GST returns, reconciliations, view reports & CRM read data. No billing/org deletion rights. |
| **Finance Executive** | Data Entry / Accounts Receivable & Payable Clerk | Draft/record invoices, bills, receipts, payments, expenses; view limited ledgers. Cannot unlock closed periods, alter tax settings, or manage team roles. |
| **Viewer** | Auditor / Stakeholder | Strict read-only access to dashboards, ledgers, invoices, and financial reports. |

*(Exact granular permission toggles across all modules are tracked in `OQ-BIZ-003`.)*

---

## 7. Functional Requirements

### Authentication & Registration (`FR-AUTH`)
- **FR-AUTH-001:** System shall allow public self-registration with Full Name, Email, optional normalized Mobile Number, and Password (`ADR-007`). Public signup must assign **zero** organization memberships.
- **FR-AUTH-002:** System shall verify the user's email ownership via single-use expiring Email OTP before permitting workspace creation, invitation acceptance, or CRM activation (`OQ-AUTH-001`).
- **FR-AUTH-003:** System shall support login via Email + Password (`ADR-008`).
- **FR-AUTH-004:** System shall support login via normalized Mobile Number + Password (`ADR-008`, `OQ-AUTH-002`).
- **FR-AUTH-005:** System shall support Google OAuth 2.0 and Microsoft Entra ID OAuth 2.0 login and identity linking into `acc_oauth_identity` (`ADR-008`).
- **FR-AUTH-006:** System shall support Email OTP password recovery (`ADR-009`) with single-use, time-bounded OTPs, per-IP and per-account rate limiting, and failed-attempt lockout.
- **FR-AUTH-007:** System shall NOT provide Mobile/SMS OTP password recovery (`ADR-009`).
- **FR-AUTH-008:** System shall allow `acc_user` to enable/disable email-based 2FA on login and change password with current password verification.

### Invitations & Memberships (`FR-MEM`)
- **FR-MEM-001:** Authorized org roles (`Owner`, `Admin`) shall be able to invite users by email and target role (`acc_invitation`).
- **FR-MEM-002:** Invitation tokens shall be single-use, time-limited, stored hashed (`SHA-256`), and revocable before acceptance (`ADR-007`).
- **FR-MEM-003:** Accepting an invitation must verify authenticated email match (or allow invitation-based registration for that invited email) before inserting/updating `acc_org_member`.
- **FR-MEM-004:** `acc_org_member` shall support one `acc_user` belonging to multiple `acc_organization` records with distinct roles (`ADR-003`).
- **FR-MEM-005:** System shall prevent removing, suspending, or demoting the last remaining active `Owner` of an active organization.

### Organization Creation & Switching (`FR-ORG`, `FR-SW`)
- **FR-ORG-001:** System shall allow creating an independent Accounts-only organization (`acc_organization` with `crm_organization_id = NULL`, `origin='accounts_only'`) without creating CRM `organization`, `user`, or `employee` rows (`ADR-001`, `ADR-012`).
- **FR-ORG-002:** System shall allow creating a CRM-linked Accounts workspace mapped 1:1 to a canonical `organization.id` (`crm_organization_id`) without duplicating CRM `organization` rows (`ADR-001`, `ADR-012`).
- **FR-ORG-003:** On new business creation, creator shall choose either *"Make me Owner"* or *"Designate another person as Owner"* (via expiring single-use `acc_invitation`) (`ADR-011`).
- **FR-ORG-004:** Designated Owners gain `owner` role **only after** accepting the invitation and verifying identity (`ADR-006`, `ADR-011`).
- **FR-SW-001:** Business Switcher UI shall display current business name/details/logo, subscription summary, quick links (*Add/Remove Users*, *Business Settings*, *Manage Subscription*), list of other active businesses, active business indicator, and *Create New Business* action (`ADR-010`).
- **FR-SW-002:** Switching businesses shall update session `active_acc_org_id` only after server-side verification of an `active` `acc_org_member` record and non-suspended `acc_organization` status (`ADR-010`).

### CRM Activation & Integration (`FR-ACT`, `FR-CRM`)
- **FR-ACT-001:** Entering a CRM `unique_code` alone must **never** activate an Accounts workspace or grant membership (`ADR-004`).
- **FR-ACT-002 (Path A):** Authenticated CRM Owners/Admins shall be able to initiate activation from CRM via a short-lived signed handoff URL to Accounts; Accounts verifies signature, expiry, nonce replay, canonical org status, and live CRM Admin/Owner authorization before creating `acc_organization` + `acc_org_workspace` and assigning the activating CRM Admin as initial `Owner` (`ADR-004`, `ADR-006`).
- **FR-ACT-003 (Path B):** A staff member or accountant logged into Accounts may submit an activation request referencing an exact CRM `unique_code` (`acc_activation_request`), provided no `acc_organization` already exists for that `crm_organization_id` (`ADR-004`).
- **FR-ACT-004 (Path B Approval):** Only an authenticated CRM Owner/Admin of that canonical `organization` may approve/reject a pending `acc_activation_request`. Upon approval, CRM Admin designates the initial `Owner` (`ADR-006`), issuing a single-use `acc_invitation` if another email is designated.
- **FR-ACT-005:** If `acc_organization` already exists for `crm_organization_id`, duplicate activation must be blocked cleanly; additional users must join via `acc_invitation` (`ADR-004`, `ADR-012`).
- **FR-CRM-001:** CRM-linked Accounts workspaces shall read canonical `customer`, `vendor`, `order_master`, `invoice`, `payment`, `expense`, and `quotation_settings` filtered strictly by `crm_organization_id` without mutating CRM records.

---

## 8. Non-Functional Requirements

- **NFR-PERF-001:** Standard auth, switcher, and dashboard views shall render in `< 300ms` P95 under normal load using `gthread` Gunicorn workers (`2–4` workers).
- **NFR-REL-001:** Monetary columns in `acc_*` tables shall use fixed-point `DECIMAL(14, 2)` (never `FLOAT`).
- **NFR-MNT-001:** Accounts codebase shall follow Flask Application Factory pattern (`create_app()`), cleanly isolated from CRM's module-level `app.py`.
- **NFR-TST-001:** All auth, RBAC, tenant isolation, activation replay, and Alembic migration isolation paths shall have automated tests runnable without touching production DB.

---

## 9. Authentication and Authorization Requirements

- Passwords hashed with `Argon2id` (via `argon2-cffi`, already present in `requirements.txt`) or Werkzeug `scrypt` (`generate_password_hash` / `check_password_hash`), minimum 8 chars + complexity enforcement (upper, lower, digit, special char matching CRM `password_reset.py`).
- Every protected route requires `@acc_login_required`.
- Every tenant-scoped route requires `@require_active_org` (resolves `active_acc_org_id` from session, validates active `acc_org_member` + non-suspended `acc_organization`) and `@require_acc_permissions(...)` checking `acc_org_member.role` against `accounts/security/permissions.py`.
- CRM sessions (`glassentials.in`) and Accounts sessions (`accounts.glassentials.in`) are strictly non-interchangeable (`ADR-002`).

---

## 10. Organization and Tenant Management

- Canonical org mapping stored in `acc_organization.crm_organization_id` (`UNIQUE NULLABLE FK -> organization.id`).
- Accounts-only orgs receive a unique `acc_code` and `slug` while `crm_organization_id = NULL`.
- Soft-archival (`status='archived'`) preferred over hard `DELETE` on `acc_organization` to protect financial audit integrity and `ON DELETE RESTRICT` CRM links.

---

## 11. CRM Integration

- **Read/Link Boundary:** Accounts reads CRM tables via `accounts/models/crm_readonly.py` scoped by `acc_organization.crm_organization_id`.
- **Minimal CRM Touchpoint (Future Implementation Phase):** Only two small additive endpoints/UI hooks are needed inside CRM (`routes/org.py` / `org/settings.html`):
  1. Generate signed Path A handoff redirect to `https://accounts.glassentials.in/activation/handoff` for active CRM Owners/Admins.
  2. View & approve/reject pending Path B `acc_activation_request` items for the active CRM org.
- **No Duplicate Writes:** Accounts does not insert into `organization`, `user`, `employee`, `lead`, or `order_master`.

---

## 12. Registration and Invitation Workflows

1. **Public Registration Flow:** `GET/POST /auth/register` → validate fields + password strength + normalized phone uniqueness → create `acc_user(email_verified_at=None)` → send 6-digit Email OTP (`acc_password_reset_otp`, `purpose='email_verify'`) → verify OTP → land on **Onboarding Hub** (*Create Business*, *Activate Existing CRM Org*, or *Pending Invitations*).
2. **Invitation Acceptance Flow:** `GET /invitations/<raw_token>` → hash with SHA-256 → validate unconsumed (`accepted_at IS NULL`, `revoked_at IS NULL`, `expires_at > NOW()`) → if user exists, require login as matching verified email (`acc_user.email`) → if new user, register & verify email inline → atomically mark `accepted_at`, create active `acc_org_member`, and if `invitation_purpose == 'designated_owner'`, promote `acc_organization.status` from `pending_owner` to `active`.

---

## 13. OAuth Workflows (Google & Microsoft)

- Reuses `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` and `MICROSOFT_CLIENT_ID`/`MICROSOFT_CLIENT_SECRET` (`services/oauth_service.py` pattern) (`ADR-008`).
- Registers dedicated Accounts callbacks:
  - `https://accounts.glassentials.in/auth/google/callback`
  - `https://accounts.glassentials.in/auth/microsoft/callback`
- Enforces cryptographically random per-session `state` verification (`secrets.compare_digest`), rejects unverified emails and Microsoft `#EXT#` guest accounts, matches `acc_oauth_identity` first, then verified email match on `acc_user`, or creates a new unattached `acc_user` (`email_verified_at = now`). Never shares CRM sessions.

---

## 14. Activation Workflows (Summary)

- **Path A:** CRM Admin → CRM `/org/accounts/activate-handoff` → HMAC-SHA256 signed payload (`crm_org_id`, `crm_user_id`, `jti`, `iat`, `exp`) → Accounts `/activation/handoff` → verify sig/TTL/nonce (`acc_handoff_nonce`) + live CRM DB check (`Organization.status` in `active`/`grace`, active CRM Admin/Owner) + lock `acc_organization` → create workspace & Owner membership.
- **Path B:** Staff/Accountant → Accounts enters exact CRM `unique_code` → `acc_activation_request` (`pending`) → email CRM Org Owners/Admins → CRM Admin logs into CRM, selects initial Owner (`self` or `designated_owner_email`), signs approval handoff → Accounts activates workspace and assigns Owner or dispatches single-use Owner invitation.

---

## 15. Business Switcher Requirements

Rendered in Accounts top navigation/drawer (`ADR-010`):
- **Active Business Card:** Business name, optional logo, GSTIN/origin badge (`CRM-Linked` vs `Accounts-Only`), subscription plan/status pill (`OQ-BIZ-001`), active checkmark.
- **Quick Business Actions (Role-Gated):** *Add/Remove Users* (`Owner`/`Admin`), *Business Settings* (`Owner`/`Admin`), *Manage Subscription* (`Owner`/`Admin`).
- **Other Businesses List:** Query all `acc_org_member` rows where `acc_user_id = current_user.id` AND `status = 'active'` AND `acc_organization.status != 'archived'`. Clicking switches via `POST` + CSRF token.
- **Create New Business CTA:** Links to Business Creation wizard (`ADR-011`, `ADR-012`).

---

## 16. Business Creation Workflows

1. **Independent Accounts-Only Business (`ADR-012` Path B):** Form collects Business Name, optional Legal Name, GSTIN, State, Fiscal Year start, and Owner choice (*"I am the Owner"* or *"Designate Owner email"*). Creates `acc_organization(crm_organization_id=NULL)` + `acc_org_workspace` + Owner `acc_org_member` or Owner `acc_invitation` (`ADR-011`).
2. **CRM-Linked Business (`ADR-012` Path A):** Routes directly into Path A or Path B Activation (`FR-ACT-002`..`004`), enforcing `UNIQUE(crm_organization_id)` so no duplicate CRM or Accounts org is created.

---

## 17. Database Requirements

- **NFR-DB-001:** All Accounts tables reside in MySQL `crm_db` using `InnoDB`, `utf8mb4`, `acc_` prefix, and primary keys `INT AUTO_INCREMENT` (`ADR-005`).
- **NFR-DB-002:** Accounts Alembic migrations reside in `accounts/migrations/`, tracked in `acc_alembic_version`, with `include_object` restricted to `acc_*` tables (`ADR-005`).
- **NFR-DB-003:** Required core entities: `acc_organization`, `acc_org_workspace`, `acc_user`, `acc_oauth_identity`, `acc_org_member`, `acc_invitation`, `acc_activation_request`, `acc_password_reset_otp`, `acc_handoff_nonce`, `acc_audit_log`.
- **NFR-DB-004:** Multi-org isolation enforced by deriving `organization_id` exclusively from server session + verified `acc_org_member`, backed by composite indexes on `(acc_organization_id, ...)`.

---

## 18. Security Requirements (`NFR-SEC`)

- **NFR-SEC-001 (Hashing):** Passwords, OTPs, and invitation/handoff tokens (if persisted) must use strong one-way hashing (`Argon2id` or Werkzeug `scrypt` for passwords/OTPs; `SHA-256` for high-entropy `token_urlsafe(32+)` tokens). Never store plaintext secrets.
- **NFR-SEC-002 (OTP Controls):** Password-reset & verification OTPs expire within 10 minutes, are single-use, capped at 5 wrong attempts before invalidation, and rate-limited by IP + email (`Flask-Limiter` backed by Redis in production).
- **NFR-SEC-003 (OAuth Security):** Validate per-session CSRF `state` with `hmac.compare_digest` / `secrets.compare_digest`; reject unverified provider emails; bind callbacks strictly to `accounts.glassentials.in`.
- **NFR-SEC-004 (Session & Cookie Isolation):** Distinct `ACCOUNTS_SECRET_KEY`, cookie name `accounts_session`, `HttpOnly=True`, `SameSite=Lax`, `Secure=True` in production, no wildcard `.glassentials.in` cookie domain.
- **NFR-SEC-005 (CSRF & Headers):** Flask-WTF CSRF active on all state-changing routes (matching 8h `WTF_CSRF_TIME_LIMIT`); `Flask-Talisman` CSP, HSTS, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`.
- **NFR-SEC-006 (Handoff & Replay Protection):** Signed handoffs must use dedicated `CRM_ACCOUNTS_HANDOFF_SECRET` (distinct from app `SECRET_KEY`s), TTL ≤ 120s, and atomic single-use `jti` persistence in `acc_handoff_nonce`.
- **NFR-SEC-007 (Anti-Enumeration):** Forgot-password, public login, and CRM `unique_code` checks must return generic errors and rate-limit lookups.
- **NFR-SEC-008 (Secret Hygiene):** Never log passwords, OTPs, raw invitation tokens, handoff tokens, or DB credentials.

---

## 19. Deployment Requirements (`NFR-DEP`)

- **NFR-DEP-001:** Independent Gunicorn systemd unit (`accounts.service`), `worker_class = "gthread"`, bound to `127.0.0.1:8002` (pending final `ss -tlnp` verification of VPS ports per `OQ-INF-001`/`002`).
- **NFR-DEP-002:** Dedicated Nginx server block for `accounts.glassentials.in` with Let's Encrypt TLS, separate access/error logs, and login/OTP rate-limit zones.
- **NFR-DEP-003:** Separate private uploads folder (`ACCOUNTS_UPLOAD_FOLDER`) outside public `static/` webroot.
- **NFR-DEP-004:** Startup config validator (mirroring CRM `validate_production_config`) failing closed in production if `ACCOUNTS_SECRET_KEY`, `DATABASE_URL`, or `CRM_ACCOUNTS_HANDOFF_SECRET` are missing/weak.

---

## 20. Error Handling and Audit Requirements

- **NFR-ERR-001:** Never expose stack traces, SQL errors, or raw exception messages in HTTP responses (`utils/errors.py` pattern); return clean HTTP 400/403/404/429/500 templates/JSON.
- **NFR-AUD-001:** Record immutable `acc_audit_log` rows for: registrations, logins (method + failures), password resets, OAuth link/unlink, workspace activations (Path A/B), invitations sent/accepted/revoked, role changes, business switches/creations, and CRM data imports.

---

## 21. Acceptance Criteria (Phase 1 Readiness)

1. A new public user registers with Email+Password, verifies Email OTP, has 0 businesses, and cannot access any existing org.
2. User can log in via Email+Password, normalized Mobile+Password, Google OAuth, and Microsoft OAuth into `acc_user` without creating CRM `user`/`employee` rows.
3. Password recovery sends Email OTP, locks after 5 wrong guesses, rejects expired/reused OTPs, and succeeds once.
4. Scenario A creates an `accounts_only` business (`crm_organization_id = NULL`) with zero rows inserted in CRM `organization`/`user`/`employee`.
5. Scenario B Path A signed handoff creates 1:1 `acc_organization` (`crm_organization_id = org.id`), blocks replay of the same `jti`, and blocks non-admin CRM users.
6. Scenario B Path B requires explicit CRM Admin approval and designated Owner invite acceptance before Owner permissions activate; entering only `unique_code` never grants access; duplicate activation on an already-active CRM org is rejected (`409`).
7. Business Switcher switches active workspaces safely across concurrent tabs without mutating CRM `user.organization_id`.
8. Running `flask db upgrade` inside `accounts/` creates only `acc_*` tables tracked in `acc_alembic_version`, leaving CRM `alembic_version` and CRM tables completely untouched.

---

## 22. Assumptions and Constraints

- **Assumptions:** Live production `crm_db` runs InnoDB on all parent tables referenced by FKs (`organization`, `user`); production SMTP relay is available for Email OTP volume (`OQ-BIZ-004`); Redis is available or provisionable for multi-worker rate limiting (`OQ-INF-003`).
- **Constraints:** All 12 ADRs (`ADR-001`..`ADR-012`) are fixed; zero CRM regressions permitted; shared `crm_db` credentials (`ADR-005`).

---

## 23. Risks and Technical Dependencies

1. **Live Port `8001` Uncertainty (`OQ-INF-001`):** Tracked repo routes Super Admin through CRM port `8000`, yet user believes `8001` may be occupied on VPS. Reserving `8002` avoids guessing `8001`, but live `ss -tlnp` + `/etc/nginx/sites-enabled/` check is mandatory before Nginx/systemd setup.
2. **Legacy CRM Table Column/Type Mismatches:** CRM `invoice.total_amount` and `expense.amount` use `Float`, and `invoice.invoice_number` lacks per-org unique index. Accounts must use `DECIMAL(14,2)` internally and avoid direct writes to CRM `invoice`.
3. **OAuth Console Registration Delay (`OQ-AUTH-003`):** Adding `https://accounts.glassentials.in/auth/{google,microsoft}/callback` requires Google Cloud & Azure AD admin access.
4. **Alembic `autogenerate` Human Error:** Running Alembic without `include_object` filtering would attempt to drop all CRM tables; automated `test_migrations_isolation.py` test must block any non-`acc_` DDL.

---

## 24. Open Questions Reference

All unresolved infrastructure, integration, OAuth, subscription, and RBAC details are cataloged with owners and recommended defaults in [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md).

---

## 25. Approved ADR Traceability Matrix

| ADR | Requirement IDs Governed | Companion Reference |
| :--- | :--- | :--- |
| ADR-001 | `FR-ORG-001`, `FR-ORG-002`, `NFR-DB-001` | [ADR.md#adr-001](./ADR.md#adr-001-organization--tenant-architecture) |
| ADR-002 | `FR-AUTH-001..008`, `NFR-SEC-004` | [ADR.md#adr-002](./ADR.md#adr-002-user-identity--authentication) |
| ADR-003 | `FR-MEM-001..005`, `Section 6`, `Section 9` | [ADR.md#adr-003](./ADR.md#adr-003-organization-membership--rbac) |
| ADR-004 | `FR-ACT-001..005`, `NFR-SEC-006` | [ADR.md#adr-004](./ADR.md#adr-004-crm-organization-activation) |
| ADR-005 | `NFR-DB-001..004`, `FR-CRM-001` | [ADR.md#adr-005](./ADR.md#adr-005-database-credentials--migration-isolation) |
| ADR-006 | `FR-ACT-002`, `FR-ACT-004`, `FR-ORG-004` | [ADR.md#adr-006](./ADR.md#adr-006-initial-owner-creation) |
| ADR-007 | `FR-AUTH-001`, `FR-MEM-001..003` | [ADR.md#adr-007](./ADR.md#adr-007-user-registration) |
| ADR-008 | `FR-AUTH-003..005`, `Section 13`, `NFR-SEC-003` | [ADR.md#adr-008](./ADR.md#adr-008-login-methods) |
| ADR-009 | `FR-AUTH-006`, `FR-AUTH-007`, `NFR-SEC-002` | [ADR.md#adr-009](./ADR.md#adr-009-password-recovery) |
| ADR-010 | `FR-SW-001`, `FR-SW-002`, `Section 15` | [ADR.md#adr-010](./ADR.md#adr-010-organization-switcher) |
| ADR-011 | `FR-ORG-003`, `FR-ORG-004` | [ADR.md#adr-011](./ADR.md#adr-011-new-business-owner-assignment) |
| ADR-012 | `FR-ORG-001`, `FR-ORG-002`, `Section 16` | [ADR.md#adr-012](./ADR.md#adr-012-business-creation--crm-integration) |
