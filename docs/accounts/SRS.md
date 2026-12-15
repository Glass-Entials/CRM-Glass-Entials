# Software Requirements Specification (SRS): GlassEntials Accounts Portal

- **Project:** GlassEntials Accounts (`https://accounts.glassentials.in`)
- **Companion System:** GlassEntials CRM (`https://glassentials.in`)
- **Version:** 2.0 (Stage 2 Reconciled Architecture Baseline — Pre-Implementation Only)
- **Companion Documents:** [ARCHITECTURE.md](./ARCHITECTURE.md) · [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) · [RBAC_MATRIX.md](./RBAC_MATRIX.md) · [ADR.md](./ADR.md) · [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md)

---

## 1. Introduction

This Software Requirements Specification (SRS) defines the functional, non-functional, security, database, RBAC, integration, and deployment requirements for **GlassEntials Accounts**, a dedicated accounting portal hosted at `https://accounts.glassentials.in`. Accounts operates as an independent Flask application inside the CRM repository (`accounts/`), sharing MySQL database `crm_db` through `acc_` table ownership, independent migrations (`acc_alembic_version`), and isolated session/authentication boundaries.

---

## 2. Purpose and Scope

### In Scope (Phase 1 Core + CRM Onboarding Baseline, Followed by Phases 6–8 Ledger Modules)
- Independent `acc_user` authentication: Email+Password, normalized Mobile+Password (`phone_e164`), Google OAuth 2.0 (PKCE), Microsoft Entra ID OAuth 2.0 (PKCE), Email OTP verification & Email OTP password recovery.
- Multi-organization governance (`acc_organization`, `acc_org_workspace`, `acc_org_member`) with 5 organization-scoped RBAC roles (`owner`, `admin`, `accountant`, `finance_executive`, `viewer`).
- Dual CRM Organization Activation workflows (Path A signed Admin handoff with 5 identity-resolution rules; Path B exact-code activation request + explicit CRM Admin approval & initial Owner designation).
- Independent Accounts-only business creation (`crm_organization_id = NULL`) and designated-owner invitations (`pending_owner` workspace lock until acceptance).
- Interactive Business Switcher header component and team/invitation workflows.
- Read-only CRM repository (`CRMReaderRepository`) + SQLAlchemy `before_flush` write-guard protecting CRM tables (`customer`, `vendor`, `order_master`, `invoice`, `expense`, `payment`).

### Out of Scope (Explicitly Excluded)
- Altering existing CRM operational workflows, CRM `alembic_version`, or CRM sessions.
- Mobile/SMS OTP password recovery (`ADR-009`).
- Rewriting or writing back directly into legacy CRM `routes/accounts.py` `invoice` / `expense` tables (`ADR-005`).

---

## 3. Business Objectives

1. **Decouple Accounting Workload & Security:** Isolate Accounts on its own Gunicorn/Nginx runtime (`127.0.0.1:8002`, `gthread`) so reporting and ledger posting do not contend with CRM's single `eventlet` worker (`127.0.0.1:8000`).
2. **Enable External Bookkeepers & Multi-Org Owners:** Allow one `acc_user` (e.g., Chartered Accountant or business group owner) to work across multiple organizations concurrently with organization-scoped roles (`ADR-003`, `ADR-010`).
3. **Eliminate Single-Org CRM Mutations:** Avoid CRM's `Employee` 1:1 `user_id` lock and `switch_org()` MySQL mutations ([utils/tenant.py](file:///e:/projects/CRM%20GlassEntials/utils/tenant.py)), supporting both CRM-linked and standalone Accounts-only organizations (`ADR-001`, `ADR-002`, `ADR-012`).
4. **Prevent `unique_code` Hijacking:** Replace insecure org-code joining with cryptographically signed CRM Admin handoffs and explicit Path B approval (`ADR-004`).

---

## 4. Existing System Overview

Verified findings from `e:\projects\CRM GlassEntials`:
- **Application:** Monolithic Flask 3.0.3 ([app.py](file:///e:/projects/CRM%20GlassEntials/app.py), [wsgi.py](file:///e:/projects/CRM%20GlassEntials/wsgi.py)), SQLAlchemy 2.0.31 ([model.py](file:///e:/projects/CRM%20GlassEntials/model.py)), 31 blueprints including `super_admin_bp` (`/admin`) and legacy CRM invoicing (`routes/accounts.py`).
- **Database:** MySQL (`crm_db` via PyMySQL), CRM Alembic history (`alembic_version`, head `l7b8c9d0e1f2`). `SaaSSubscription` enforces `organization_id NOT NULL UNIQUE`.
- **Auth & Sessions:** `Flask-Login`, Werkzeug password hashes, email OTP 2FA, Google & Microsoft OAuth (`services/oauth_service.py` without PKCE), host-only cookies.
- **Deployment (Repo Config):** `gunicorn.conf.py` (`0.0.0.0:8000`, `eventlet`, `workers=1`), `nginx.conf` (`glassentials.in` and `admin.glassentials.in` -> `127.0.0.1:8000`). Live VPS `crm.service` and ports `8001`/`8002` remain unverified in runtime (`OQ-INF-001`).

---

## 5. Proposed System Overview

GlassEntials Accounts (`accounts/`) uses Flask Application Factory (`create_app()`), its own `acc_db` SQLAlchemy instance, isolated Alembic history (`acc_alembic_version` filtering exclusively `acc_*` tables), independent `Argon2id` password security, independent `ACCOUNTS_SECRET_KEY`, `CRMReaderRepository` + `before_flush` CRM write guard, and a standalone `accounts.service` Gunicorn process on proposed port `8002` behind Nginx for `accounts.glassentials.in`.

---

## 6. User Types and Organization Roles

### System Identity Categories (`acc_user`)
1. **Unlinked Public User:** Self-registered verified `acc_user` with zero `acc_org_member` rows until creating a business, activating a CRM org, or accepting an invitation.
2. **CRM-Linked User:** `acc_user` bound to a verified CRM user via `crm_user_id -> user.id`.
3. **Accounts-Only User:** `acc_user` (`crm_user_id IS NULL`) requiring zero CRM `user` or `employee` records (`ADR-002`).

### Organization-Scoped Roles (`acc_org_member.role`, per `ADR-003`)
| Role | Intended Persona | Core Authority Scope |
| :--- | :--- | :--- |
| **`owner`** | Business Proprietor / Managing Director | Full tenant control, transfer/manage Owners, archive org, billing/subscription, lock/reopen periods, all financial & team actions. At least one active Owner must exist in an active org. |
| **`admin`** | Finance Head / Operations Lead | Manage non-Owner team members & invitations, edit business/fiscal settings, manage vouchers/journals/reports and CRM sync. Cannot remove/demote Owners or delete/archive org. |
| **`accountant`** | Internal Senior Accountant / External CA | Full accounting operations: COA, vouchers, journal posting, GST/tax reports, reconciliation, CRM data sync, period close (per [RBAC_MATRIX.md](./RBAC_MATRIX.md)). No billing or team-management rights. |
| **`finance_executive`** | AR / AP Data Entry Executive | Create and submit draft vouchers/receipts/payments and read operational summaries. Cannot manage COA, post closing entries, unlock periods, or view audit logs. |
| **`viewer`** | Auditor / Director / External Observer | Strict read-only access to dashboards, approved reports, and permitted voucher details. |

*(Full 20-permission matrix and remaining `[PO]` sign-off toggles are defined in [RBAC_MATRIX.md](./RBAC_MATRIX.md) and `OQ-PO-004`.)*

---

## 7. Functional Requirements

### Authentication & Registration (`FR-AUTH`)
- **FR-AUTH-001:** Public self-registration accepts Full Name, Email, optional Mobile Number, and Password (`ADR-007`), always assigning **zero** organization memberships initially.
- **FR-AUTH-002:** Newly self-registered users must verify email ownership via single-use expiring Email OTP (`email_verified_at` populated) before login/workspace creation or Path B activation requests.
- **FR-AUTH-003:** System shall support Email + Password login (`ADR-008`), normalizing email to lowercase trimmed UTF-8.
- **FR-AUTH-004:** System shall support Mobile Number + Password login (`ADR-008`), normalizing all stored and queried numbers strictly to E.164 (`acc_user.phone_e164`, default `+91` when 10 digits provided).
- **FR-AUTH-005:** System shall support Google OAuth 2.0 and Microsoft Entra ID OAuth 2.0 login and identity linking (`acc_oauth_identity`) using PKCE (`S256`) and `state` validation (`ADR-008`).
- **FR-AUTH-006:** System shall support Email OTP password recovery (`ADR-009`): 6-digit `secrets.randbelow` OTP, hashed at rest, `10m` TTL, `60s` resend cooldown, max `5` attempts, hourly/IP rate limits, and `token_version` increment on password reset.
- **FR-AUTH-007:** Mobile/SMS OTP password recovery is strictly excluded (`ADR-009`).
- **FR-AUTH-008:** System shall allow `acc_user` to manage password change, optional Email 2FA, and authenticated "Sign out all sessions" (incrementing `token_version`).

### Invitations & Memberships (`FR-MEM`)
- **FR-MEM-001:** Authorized roles (`owner`, `admin` per [RBAC_MATRIX.md](./RBAC_MATRIX.md)) may dispatch invitations (`acc_invitation`); `admin` cannot invite or assign `owner` role.
- **FR-MEM-002:** Invitation tokens (`secrets.token_urlsafe(32)`) shall be single-use, time-bounded (`72h`), stored strictly as `SHA-256` `token_hash`, and revocable (`revoked_at`) before use (`ADR-007`).
- **FR-MEM-003:** Accepting an invitation requires matching normalized email against authenticated/verified `acc_user.email` inside a locked transaction (`SELECT ... FOR UPDATE`).
- **FR-MEM-004:** One `acc_user` may hold concurrent active `acc_org_member` records across multiple organizations with independent roles (`ADR-003`).
- **FR-MEM-005:** System shall enforce an atomic transaction lock preventing removal, suspension, or demotion of the last remaining active `owner` in an active organization.

### Organization Creation, Lifecycle & Switching (`FR-ORG`, `FR-SW`)
- **FR-ORG-001:** Users may create an independent `accounts_only` organization (`crm_organization_id = NULL`, unique `acc_code` & `slug`, `acc_org_workspace` defaults) with zero CRM database writes (`ADR-001`, `ADR-012`).
- **FR-ORG-002:** Users/Admins may create/activate a `crm_linked` workspace mapped 1:1 (`UNIQUE(crm_organization_id)`) to a canonical CRM `organization.id` (`ADR-001`, `ADR-012`).
- **FR-ORG-003:** When creating a business, the creator picks either *"Make me Owner"* (`status='active'`) or *"Designate another person as Owner"* (`status='pending_owner'` + single-use `acc_invitation(role='owner')`) (`ADR-011`).
- **FR-ORG-004:** Designated Owners receive active `owner` privileges **only after** accepting the invitation; while `status='pending_owner'`, all financial, master-data, and team operations return `403`.
- **FR-SW-001:** The Business Switcher header component displays active business identity, optional logo, origin pill (`CRM-Linked` / `Accounts-Only`), subscription summary, role-gated links (*Add/Remove Users*, *Business Settings*, *Manage Subscription*), list of other active businesses, active marker, and *Create New Business* CTA (`ADR-010`).
- **FR-SW-002:** Switching workspaces requires CSRF-protected `POST`, verifies active `acc_org_member` + non-archived/non-suspended `acc_organization`, updates session `active_acc_org_id` only, and never mutates `acc_user` or CRM rows (`ADR-010`).

### CRM Activation & Integration (`FR-ACT`, `FR-CRM`)
- **FR-ACT-001:** Entering a CRM `unique_code` alone must **never** activate a workspace or grant access (`ADR-004`).
- **FR-ACT-002 (Path A):** Authenticated CRM Owners/Admins trigger a short-lived (`<=120s`) `HMAC-SHA256` handoff signed with `CRM_ACCOUNTS_HANDOFF_SECRET`. Accounts verifies signature, expiry, `acc_handoff_nonce` (`UNIQUE(jti)`), canonical `organization.id`, live CRM Admin/Owner authority, and applies the 5-case identity resolution & conflict protocol (`ARCHITECTURE.md` Section 6.1).
- **FR-ACT-003 (Path B):** Verified Accounts users submit `acc_activation_request` using an exact `unique_code` lookup (non-enumerating generic error on miss/existing workspace) (`ADR-004`).
- **FR-ACT-004 (Path B Approval):** Only an authenticated CRM Owner/Admin of that canonical org may approve/reject `acc_activation_request` and designate the initial Owner (`ADR-006`).
- **FR-ACT-005:** Duplicate CRM activation returns `409 Conflict` for non-members (instructing them to request an invite) or opens the workspace idempotently for an existing active Owner/Admin clicking Path A again.
- **FR-CRM-001:** `CRMReaderRepository` exposes strictly read-only DTO access to canonical CRM `organization`, `customer`, `vendor`, `order_master`, `invoice`, `payment`, `expense`, and `quotation_settings` filtered exclusively by `acc_organization.crm_organization_id`.
- **FR-CRM-002:** When a linked CRM `organization` transitions to `SUSPENDED` or `ARCHIVED`, CRM-to-Accounts ledger sync (`acc_crm_sync_ledger`) pauses immediately and existing `acc_*` financial records are preserved (never auto-deleted; operational lock vs export access governed by `OQ-PO-002`).

---

## 8. Non-Functional Requirements

- **NFR-PERF-001:** Auth, switcher, and core dashboard requests render in `< 300ms` P95 under multi-worker `gthread` Gunicorn runtime (`2–4` workers).
- **NFR-REL-001:** Every monetary column in `acc_*` accounting tables uses fixed-point `DECIMAL(14, 2)` (never `FLOAT`), with DB-checked balanced journal invariants (`SUM(debit) == SUM(credit)`).
- **NFR-MNT-001:** Accounts implements Flask Application Factory (`create_app()`) cleanly separated from CRM's module-level `app.py` and CRM's legacy `routes/accounts.py`.
- **NFR-TST-001:** Automated tests cover auth, Argon2id/OTP brute-force, PKCE OAuth, RBAC, tenant IDOR, `pending_owner` locks, `before_flush` CRM read-only protection, and Alembic `include_object` isolation.

---

## 9. Authentication and Authorization Requirements

- **Password Standard:** `Argon2id` (`argon2-cffi`, already present in repository dependencies) is used exclusively for `acc_user.password_hash`. Minimum length 8 with upper, lower, digit, and special character complexity validation.
- **Route Decorators:**
  1. `@acc_login_required`: Verifies active `acc_user` and matching `session['acc_token_version'] == acc_user.token_version`.
  2. `@require_active_org`: Resolves `session['active_acc_org_id']`, loads `acc_organization` and `acc_org_member(status='active')`, and blocks non-`active` workspaces (e.g., `pending_owner`, `suspended`, `archived`) on operational routes.
  3. `@require_acc_permissions(*perms)`: Checks `acc_org_member.role` against `accounts/security/permissions.py`.
- **Session & Cookie Boundary (`ADR-002`):** Accounts and CRM sessions are non-interchangeable (`ACCOUNTS_SECRET_KEY`, host-only `accounts_session`).

---

## 10. Organization and Tenant Management

- `acc_organization` owns tenant identity, `origin` (`crm_linked` / `accounts_only`), `status` (`pending_owner`, `active`, `suspended`, `archived`), GSTIN/PAN/state metadata, and optional `crm_organization_id UNIQUE`.
- `acc_org_workspace` owns 1:1 accounting defaults (`base_currency`, `fiscal_year_start_month`, `accounting_method`, `crm_sync_enabled`).
- Soft archival (`status='archived'`) preserves statutory financial audit trails and satisfies `ON DELETE RESTRICT` integrity with CRM `organization.id`.

---

## 11. CRM Integration Boundary

- **Strict Read-Only Enforcement:** Accounts accesses CRM tables solely through `accounts/repositories/crm_reader.py`. A SQLAlchemy `before_flush` guard (`accounts/security/db_guard.py`) fails fast (`CRMWriteForbiddenError`) if any code attempts to insert, update, or delete any non-`acc_` table inside Accounts.
- **Minimal Future CRM Hook (Out of Scope of Docs Phase):** Two bounded hooks inside CRM ([routes/org.py](file:///e:/projects/CRM%20GlassEntials/routes/org.py)): (1) signed Path A handoff redirect for verified CRM Admin/Owner, (2) Path B approval queue UI/endpoint.

---

## 12. Registration and Invitation Workflows

1. **Public Registration:** Validate normalized email & `phone_e164` -> `Argon2id` hash -> create `acc_user(email_verified_at=NULL)` -> 6-digit Email OTP (`ttl=10m`, max `5` attempts) -> verify -> Onboarding Hub (`0` orgs).
2. **Invitation Acceptance:** Verify `SHA-256(raw_token)` -> enforce unexpired/unrevoked/unaccepted -> match verified `acc_user.email` (or complete inline registration if new email) -> atomically mark `accepted_at`, create active `acc_org_member`, and promote `pending_owner` org to `active` on `designated_owner` acceptance.

---

## 13. OAuth 2.0 Workflows (`ADR-008`)

- Reuses Google/Microsoft OAuth apps (subject to `OQ-PO-005` callback registration for `https://accounts.glassentials.in/auth/{google,microsoft}/callback`) OR dedicated OAuth credentials if PO prefers brand separation.
- Enforces **PKCE (`S256`)** + `state` verification + Microsoft `#EXT#` external-guest rejection + unverified-email rejection.
- Links verified provider subjects in `acc_oauth_identity`; matching an existing unlinked `acc_user.email` requires explicit re-authentication/password confirmation before writing `acc_oauth_identity`; mismatched `provider_subject_id` fails closed (`409`).

---

## 14. Activation Workflows Summary

- **Path A (Admin Direct):** Signed CRM handoff -> replay check (`acc_handoff_nonce`) -> live CRM Admin verification -> 5-case identity resolution -> 1:1 `acc_organization(active)` + Owner `acc_org_member` (or idempotent open if already active member).
- **Path B (Staff Request):** Verified Accounts user enters exact CRM `unique_code` -> `acc_activation_request(pending)` -> CRM Owner/Admin approves inside CRM and designates Owner -> single-use `acc_invitation(role='owner')` -> workspace remains `pending_owner` until Owner accepts.

---

## 15. Business Switcher Requirements

- Accessible from top navigation (`ADR-010`), rendered strictly from verified active `acc_org_member` rows.
- Quick action visibility follows [RBAC_MATRIX.md](./RBAC_MATRIX.md) (e.g., *Add/Remove Users* & *Business Settings* for `owner`/`admin`; *Manage Subscription* gated per `OQ-PO-004`).
- Subscription badge & upgrade entry contract governed by `Proposed ADR-013` / `OQ-PO-003`.

---

## 16. Business Creation Workflows

- **Independent (`accounts_only`):** Creates `acc_organization(crm_organization_id=NULL)` + `acc_org_workspace` + Owner or `pending_owner` invitation (`ADR-011`, `ADR-012`).
- **CRM-Linked (`crm_linked`):** Delegates exclusively through Path A or Path B Activation (`ADR-004`), never bypassing authorization or creating duplicate CRM organizations.

---

## 17. Database Requirements

- **NFR-DB-001:** All Accounts tables reside in MySQL `crm_db` (`InnoDB`, `utf8mb4_unicode_ci`, `acc_` prefix, `INT` PKs).
- **NFR-DB-002:** Independent Alembic directory `accounts/migrations/` tracked in `acc_alembic_version`, enforcing strict `include_object` filtering for `acc_*` tables only.
- **NFR-DB-003:** Core Phase 1–5 tables: `acc_organization`, `acc_org_workspace`, `acc_user`, `acc_oauth_identity`, `acc_org_member`, `acc_invitation`, `acc_activation_request`, `acc_password_reset_otp`, `acc_handoff_nonce`, `acc_audit_log`. Future Phase 6–8 tables detailed in [DATABASE_DESIGN.md](./DATABASE_DESIGN.md).

---

## 18. Security Requirements (`NFR-SEC`)

- **NFR-SEC-001 (Hashing):** `Argon2id` exclusively for passwords and OTPs; `SHA-256` for high-entropy `token_urlsafe(32+)` invitation and handoff nonces.
- **NFR-SEC-002 (Brute-Force & OTP Controls):** `10m` OTP TTL, `60s` resend cooldown, max `5` failed OTP attempts, `5/hour` email cap, Redis-backed IP + account throttling (`Flask-Limiter` + Nginx zones).
- **NFR-SEC-003 (OAuth PKCE & State):** Mandatory PKCE (`S256`) + constant-time `state` verification + host-locked callbacks.
- **NFR-SEC-004 (Session Isolation):** Distinct `ACCOUNTS_SECRET_KEY`, host-only `accounts_session` (`HttpOnly`, `SameSite=Lax`, `Secure`), server-side `token_version` revocation.
- **NFR-SEC-005 (CSRF & Headers):** Flask-WTF CSRF across all mutating endpoints; `Flask-Talisman` CSP, HSTS, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`.
- **NFR-SEC-006 (Handoff Integrity):** Dedicated `CRM_ACCOUNTS_HANDOFF_SECRET`, TTL `<= 120s`, atomic `acc_handoff_nonce` replay prevention.
- **NFR-SEC-007 (Anti-Enumeration & Anti-IDOR):** Generic non-enumerating errors on login/OTP/exact-`unique_code` lookup; every tenant object verified against `active_acc_org_id` server-side.
- **NFR-SEC-008 (Secret Hygiene):** Never log plaintext passwords, OTPs, raw invite/handoff tokens, OAuth secrets, or DB URIs.

---

## 19. Deployment Requirements (`NFR-DEP`)

- **NFR-DEP-001:** Dedicated `accounts.service` Gunicorn unit (`worker_class="gthread"`, `workers=2..4`, `threads=4`), bound to `127.0.0.1:8002` (contingent on `OQ-INF-001` VPS `ss -tlnp` check).
- **NFR-DEP-002:** Dedicated Nginx vhost for `accounts.glassentials.in` with Let's Encrypt TLS and auth rate-limit zones.
- **NFR-DEP-003:** Separate private uploads root (`ACCOUNTS_UPLOAD_FOLDER`) outside static webroot.
- **NFR-DEP-004:** Startup config validator failing closed in production when `ACCOUNTS_SECRET_KEY`, `CRM_ACCOUNTS_HANDOFF_SECRET`, `DATABASE_URL`, or Redis/SMTP settings are missing or weak.

---

## 20. Error Handling and Audit Requirements

- **NFR-ERR-001:** Clean HTTP 400/403/404/409/429/500 responses with zero SQL/stacktrace exposure.
- **NFR-AUD-001:** Append-only `acc_audit_log` capturing auth events, password/2FA changes, OAuth links, Path A/B activations, identity conflicts, invites, role updates, org switches/archives, CRM sync runs, and voucher/period lifecycle events.

---

## 21. Acceptance Criteria (Phase 1 Core + Foundation Verification)

1. Public registration creates `acc_user` with `email_verified_at=NULL`, verifies Email OTP before access, assigns `0` memberships, and passes `Argon2id` hash verification.
2. All 4 login methods (Email+Password, E.164 Mobile+Password, Google PKCE OAuth, Microsoft PKCE OAuth) succeed cleanly into `acc_user` without creating CRM `user`/`employee` rows.
3. Forgot-password Email OTP enforces `10m` expiry, `5`-attempt lockout, generic error messages, and increments `token_version` on reset.
4. `accounts_only` business creation creates zero CRM rows; designating another Owner puts workspace in `pending_owner` (`403` on financial/team actions) until accepted.
5. Path A signed handoff handles all 5 identity cases, blocks replay (`acc_handoff_nonce`), allows idempotent re-opening by active Owner, and blocks non-admin CRM users.
6. Path B exact-code request + CRM Admin approval prevents `unique_code` hijacking and blocks duplicate activation (`409`).
7. Business Switcher swaps session `active_acc_org_id` cleanly across concurrent tabs with zero CRM DB mutations.
8. `CRMWriteForbiddenError` triggers deterministically on any attempt to flush a CRM model inside Accounts.
9. `accounts/migrations/` upgrades cleanly into `acc_alembic_version`, and `test_migrations_isolation.py` proves zero autogenerate operations touch CRM tables.

---

## 22. Assumptions, Constraints & Open Questions Governance

- **Approved Architectural Decisions (`ADR-001`..`ADR-012`):** Binding baseline in [ADR.md](./ADR.md).
- **Draft Unapproved Proposal:** `Proposed ADR-013` (Subscription & Plan Model) awaits Product Owner approval (`OQ-PO-003`).
- **Unresolved Decisions & VPS Checks:** All remaining infra verifications (`OQ-INF-*`) and PO sign-offs (`OQ-PO-*`) are cataloged with priority and consequences in [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md).

---

## 23. Risks and Technical Dependencies

Summary of verified risks (detailed risk register in [ARCHITECTURE_REVIEW.md](./ARCHITECTURE_REVIEW.md)):
1. Live VPS port collision (`8001` vs `8002`) before `ss -tlnp` inspection (`OQ-INF-001`).
2. Legacy MySQL table engine/signedness compatibility for CRM FK targets (`OQ-INF-004`).
3. Path B `pending_owner` interim governance and CRM Admin approval placement (`OQ-PO-001`).
4. Accounts commercial subscription vs CRM `saas_subscription` schema mismatch (`Proposed ADR-013` / `OQ-PO-003`).

---

## 24. Companion Documents Index

- [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) — Authoritative DDL-level schema, normalization, indexes, and Mermaid ERD.
- [RBAC_MATRIX.md](./RBAC_MATRIX.md) — Authoritative 5-role permission matrix, decorator contract, and `[PO]` toggles.
- [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md) — Phased roadmap (Phases 0–9), testing matrix, deployment sequence, and rollback plan.
- [ARCHITECTURE_REVIEW.md](./ARCHITECTURE_REVIEW.md) — Stage 2 Principal Architect & Security Review findings, risk register, and readiness verdict.

---

## 25. Approved ADR Traceability Matrix

| ADR | Status | Requirement IDs Governed | Reference |
| :--- | :--- | :--- | :--- |
| ADR-001 | Approved | `FR-ORG-001`, `FR-ORG-002`, `NFR-DB-001` | [ADR.md#adr-001](./ADR.md#adr-001-organization--tenant-architecture) |
| ADR-002 | Approved | `FR-AUTH-001..008`, `NFR-SEC-004` | [ADR.md#adr-002](./ADR.md#adr-002-user-identity--authentication) |
| ADR-003 | Approved | `FR-MEM-001..005`, `Section 6`, `Section 9` | [ADR.md#adr-003](./ADR.md#adr-003-organization-membership--rbac) |
| ADR-004 | Approved | `FR-ACT-001..005`, `NFR-SEC-006` | [ADR.md#adr-004](./ADR.md#adr-004-crm-organization-activation) |
| ADR-005 | Approved | `NFR-DB-001..004`, `FR-CRM-001`, `FR-CRM-002` | [ADR.md#adr-005](./ADR.md#adr-005-database-credentials--migration-isolation) |
| ADR-006 | Approved | `FR-ACT-002`, `FR-ACT-004`, `FR-ORG-004` | [ADR.md#adr-006](./ADR.md#adr-006-initial-owner-creation) |
| ADR-007 | Approved | `FR-AUTH-001`, `FR-MEM-001..003` | [ADR.md#adr-007](./ADR.md#adr-007-user-registration) |
| ADR-008 | Approved | `FR-AUTH-003..005`, `Section 13`, `NFR-SEC-003` | [ADR.md#adr-008](./ADR.md#adr-008-login-methods) |
| ADR-009 | Approved | `FR-AUTH-006`, `FR-AUTH-007`, `NFR-SEC-002` | [ADR.md#adr-009](./ADR.md#adr-009-password-recovery) |
| ADR-010 | Approved | `FR-SW-001`, `FR-SW-002`, `Section 15` | [ADR.md#adr-010](./ADR.md#adr-010-organization-switcher) |
| ADR-011 | Approved | `FR-ORG-003`, `FR-ORG-004` | [ADR.md#adr-011](./ADR.md#adr-011-new-business-owner-assignment) |
| ADR-012 | Approved | `FR-ORG-001`, `FR-ORG-002`, `Section 16` | [ADR.md#adr-012](./ADR.md#adr-012-business-creation--crm-integration) |
| *ADR-013* | *Draft (Unapproved)* | *Switcher Subscription & `acc_plan`/`acc_subscription`* | [ADR.md#proposed-adr-013](./ADR.md#proposed-adr-013-independent-accounts-subscription--plan-model) |
