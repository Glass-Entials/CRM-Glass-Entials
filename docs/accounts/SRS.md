# Software Requirements Specification (SRS): GlassEntials Accounts Portal

- **Project:** GlassEntials Accounts (`https://accounts.glassentials.in`)
- **Companion System:** GlassEntials CRM (`https://glassentials.in`)
- **Version:** 2.1 (Stage 2.1 Finalized Architecture Baseline — Pre-Implementation Only)
- **Companion Documents:** [ARCHITECTURE.md](./ARCHITECTURE.md) · [SECURITY_MODEL.md](./SECURITY_MODEL.md) · [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) · [RBAC_MATRIX.md](./RBAC_MATRIX.md) · [ADR.md](./ADR.md) · [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md) · [REQUIREMENT_TRACEABILITY.md](./REQUIREMENT_TRACEABILITY.md)

---

## 1. Introduction

This SRS defines the functional, non-functional, security, database, RBAC, accounting domain, integration, and deployment requirements for **GlassEntials Accounts**, hosted at `https://accounts.glassentials.in`. Accounts operates as an independent Flask application inside the CRM repository (`accounts/`), sharing MySQL `crm_db` through `acc_` table ownership, independent Alembic migrations (`acc_alembic_version`), 5-layer CRM read-only guards, and isolated authentication/session boundaries.

---

## 2. Purpose and Scope

### In Scope (Phases 1–5 Foundation & Onboarding + Phases 6–8 Accounting Core)
- Independent `acc_user` authentication: Email+Password, normalized Mobile (`phone_e164`)+Password, Google OAuth 2.0 (PKCE `S256`), Microsoft Entra ID OAuth 2.0 (PKCE `S256`), Keyed HMAC-SHA256 Email OTP verification & Email OTP password recovery.
- Multi-organization governance (`acc_organization`, `acc_org_workspace`, `acc_org_member`) with 5 organization-scoped RBAC roles (`owner`, `admin`, `accountant`, `finance_executive`, `viewer`), 25 granular permissions, and history-preserving rejoin support (`active_slot_key`).
- Dual CRM Organization Activation workflows (Path A signed Admin handoff with 5 identity-resolution rules; Path B exact `unique_code` request + CRM Admin approval & initial Owner designation).
- Independent `accounts_only` business creation (`crm_organization_id = NULL`) and designated-owner invitations (`pending_owner` workspace lock until acceptance).
- Interactive Business Switcher header component and team/invitation lifecycle workflows.
- Multi-layer read-only CRM consumption (`CRMReaderRepository` + `before_flush` + `do_orm_execute` + `before_cursor_execute` + CI tests) and Phase 6–8 double-entry general ledger + one-way CRM sync (`acc_crm_sync_ledger`).

### Out of Scope (Explicitly Excluded)
- Modifying existing CRM operational workflows, CRM `alembic_version`, or CRM sessions.
- Mobile/SMS OTP password recovery (`ADR-009`).
- Rewriting or writing back directly into legacy CRM [routes/accounts.py](file:///e:/projects/CRM%20GlassEntials/routes/accounts.py) `invoice` / `expense` tables (`ADR-005`).

---

## 3. Business Objectives

1. **Decouple Accounting Workload & Security:** Isolate Accounts on its own Gunicorn/Nginx runtime (`127.0.0.1:8002` proposed, `gthread`) so reporting and ledger posting do not contend with CRM's single `eventlet` worker (`127.0.0.1:8000`).
2. **Enable External Bookkeepers & Multi-Org Owners:** Allow one `acc_user` (e.g., Chartered Accountant or business group owner) to belong to multiple organizations concurrently with organization-scoped permissions (`ADR-003`, `ADR-010`).
3. **Eliminate Single-Org CRM Mutations:** Avoid CRM's `Employee` 1:1 `user_id` uniqueness and `switch_org()` MySQL mutations ([utils/tenant.py](file:///e:/projects/CRM%20GlassEntials/utils/tenant.py)), supporting both CRM-linked and standalone `accounts_only` businesses (`ADR-001`, `ADR-002`, `ADR-012`).
4. **Prevent `unique_code` Hijacking:** Replace insecure org-code joining with cryptographically signed CRM Admin handoffs and explicit Path B approval (`ADR-004`).

---

## 4. Existing System Overview

Verified findings from `e:\projects\CRM GlassEntials`:
- **Application:** Monolithic Flask 3.0.3 ([app.py](file:///e:/projects/CRM%20GlassEntials/app.py), [wsgi.py](file:///e:/projects/CRM%20GlassEntials/wsgi.py)), SQLAlchemy 2.0.31 ([model.py](file:///e:/projects/CRM%20GlassEntials/model.py)), 31 blueprints including `super_admin_bp` (`/admin`) and legacy CRM invoicing (`routes/accounts.py`).
- **Database:** MySQL (`crm_db` via PyMySQL), CRM Alembic history (`migrations/env.py`, `alembic_version`). `SaaSSubscription` enforces `organization_id FK -> organization.id NOT NULL UNIQUE`. Legacy `Invoice` and `Expense` use `db.Float` amounts.
- **Auth & Sessions:** `Flask-Login`, `argon2-cffi==23.1.0` in [requirements.txt](file:///e:/projects/CRM%20GlassEntials/requirements.txt), email 2FA, Google & Microsoft OAuth (`services/oauth_service.py` using `state` without PKCE).
- **Deployment (Repo Config):** [gunicorn.conf.py](file:///e:/projects/CRM%20GlassEntials/gunicorn.conf.py) (`0.0.0.0:8000`, `eventlet`, `workers=1`), [nginx.conf](file:///e:/projects/CRM%20GlassEntials/nginx.conf) (`glassentials.in` and `admin.glassentials.in` -> `127.0.0.1:8000`). Live VPS `crm.service` (`glassentials.service`) and ports `8001`/`8002` remain unverified in runtime (`OQ-INF-001`, `OQ-INF-002`).

---

## 5. Proposed System Overview

GlassEntials Accounts (`accounts/`) uses Flask Application Factory (`create_app()`), reuses shared `model.db` from root [model.py](file:///e:/projects/CRM%20GlassEntials/model.py) (`ADR-005-A1` — zero duplicate ORM registry), runs bidirectional isolated Alembic migrations (`acc_alembic_version` filtering `acc_*` only; CRM [migrations/env.py](file:///e:/projects/CRM%20GlassEntials/migrations/env.py) excluding `acc_*`), enforces **Argon2id** passwords, **Keyed HMAC-SHA256** Email OTPs, independent `ACCOUNTS_SECRET_KEY`, scoped 5-layer CRM read-only guards, and an independent `accounts.service` Gunicorn process on proposed port `8002` behind Nginx for `accounts.glassentials.in`.

---

## 6. User Types and Organization Roles

### System Identity Categories (`acc_user`)
1. **Unlinked Public User:** Self-registered verified `acc_user` with zero `acc_org_member` rows until creating a business, activating a CRM org, or accepting an invitation.
2. **CRM-Linked User:** `acc_user` bound to a verified CRM user via `crm_user_id -> user.id`.
3. **Accounts-Only User:** `acc_user` (`crm_user_id IS NULL`) requiring zero CRM `user` or `employee` records (`ADR-002`).

### Organization-Scoped Roles (`acc_org_member.role`, per `ADR-003`)
| Role | Intended Persona | Core Authority Scope |
| :--- | :--- | :--- |
| **`owner`** | Business Proprietor / Managing Director | Ultimate governance (`org.archive`, `period.reopen`, `subscription.manage`, Owner transfer), all financial & team operations. At least one active Owner must exist in an active org. |
| **`admin`** | Finance Head / Operations Lead | Manage non-Owner team members & invitations, business settings, COA, journals, reports, CRM sync. Cannot grant/modify/remove `owner` or archive org. |
| **`accountant`** | Internal Senior Accountant / External CA | Full accounting operations: COA, vouchers, journal posting, reversals, period view/close (recommended default per [RBAC_MATRIX.md](./RBAC_MATRIX.md)), GST reports, CRM sync. No team governance or billing rights. |
| **`finance_executive`** | AR / AP Data Entry Clerk | Create draft vouchers/receipts/payments and edit own drafts (recommended default); blocked from final GL posting (`vouchers.post`), reversals, COA, or period actions. |
| **`viewer`** | Auditor / Stakeholder | Strict read-only access to dashboards, ledgers, period status, and reports. |

*(Complete 25-permission matrix and open `[PO]` policy cells live in [RBAC_MATRIX.md](./RBAC_MATRIX.md) and `OQ-PO-004`.)*

---

## 7. Functional Requirements

### Authentication & Registration (`FR-AUTH`)
- **FR-AUTH-001:** Public self-registration accepts Full Name, Email, optional canonical Mobile (`phone_e164`), and Password (`ADR-007`), always assigning **zero** organization memberships initially.
- **FR-AUTH-002:** Newly self-registered users must verify email ownership via single-use expiring Email OTP (`email_verified_at` populated) before workspace creation, invite acceptance, or Path B activation requests.
- **FR-AUTH-003:** System shall support Email + Password login (`ADR-008`), normalizing email to trimmed lowercase.
- **FR-AUTH-004:** System shall support Mobile Number + Password login (`ADR-008`), normalizing all numbers strictly to canonical E.164 `acc_user.phone_e164` (`+91XXXXXXXXXX` default for 10-digit Indian numbers; `NULL` when empty).
- **FR-AUTH-005:** System shall support Google OAuth 2.0 and Microsoft Entra ID OAuth 2.0 login and identity linking (`acc_oauth_identity`) using PKCE (`S256`), `state` comparison, `#EXT#` rejection, and explicit confirmation before linking an existing email (`ADR-008`).
- **FR-AUTH-006:** System shall support Email OTP password recovery (`ADR-009`): 6-digit CSPRNG OTP, keyed HMAC-SHA256 (`ACCOUNTS_OTP_HMAC_SECRET` + `otp_nonce`), `10m` TTL, `60s` cooldown, max `5` attempts, hourly/IP rate limits, generic non-enumerating errors, and `token_version` increment upon reset.
- **FR-AUTH-007:** Mobile/SMS OTP password recovery is strictly excluded (`ADR-009`).
- **FR-AUTH-008:** System shall allow `acc_user` to change password, toggle Email 2FA, and invoke "Sign out all sessions" (incrementing `token_version`).

### Invitations & Memberships (`FR-MEM`)
- **FR-MEM-001:** Authorized roles (`owner`, `admin` per [RBAC_MATRIX.md](./RBAC_MATRIX.md)) may invite users (`acc_invitation`); `admin` is strictly blocked from inviting `owner`.
- **FR-MEM-002:** Invitation tokens (`secrets.token_urlsafe(32)`) shall be single-use, expire within `72h` (`7d` optional for `designated_owner`), stored as `SHA-256` `token_hash`, duplicate-protected via `pending_slot_key`, and revocable (`revoked_at`).
- **FR-MEM-003:** Accepting an invitation executes inside `SELECT ... FOR UPDATE`, confirms normalized email match against authenticated/verified `acc_user.email`, blocks `status='suspended'` members from bypassing suspension, and allows previously `removed` members to rejoin via a new active row while preserving removal history (`active_slot_key`).
- **FR-MEM-004:** One `acc_user` may hold concurrent active `acc_org_member` rows across multiple organizations with distinct roles (`ADR-003`).
- **FR-MEM-005:** System enforces an atomic transaction lock (`SELECT ... FOR UPDATE`) preventing removal, suspension, or demotion of the last active `owner` in an active organization, and restricts Owner replacement/transfer strictly to active Owners.

### Organization Creation, Lifecycle & Switching (`FR-ORG`, `FR-SW`)
- **FR-ORG-001:** Users may create an independent `accounts_only` organization (`crm_organization_id = NULL`, unique `acc_code` & `slug`, `acc_org_workspace` defaults) with zero CRM DB writes (`ADR-001`, `ADR-012`).
- **FR-ORG-002:** Authorized flows create `crm_linked` workspaces mapped 1:1 (`UNIQUE(crm_organization_id)`) to canonical CRM `organization.id` (`ADR-001`, `ADR-012`).
- **FR-ORG-003:** On new business creation, creator picks *"Make me Owner"* (`status='active'`) or *"Designate another person as Owner"* (`status='pending_owner'` + single-use `acc_invitation(role='owner')`) (`ADR-011`).
- **FR-ORG-004:** Designated Owners gain `owner` privileges **only after** accepting the invitation; while `status='pending_owner'`, all operational/financial/team endpoints return `403`.
- **FR-SW-001:** Business Switcher UI displays active business name/details/logo, origin badge (`CRM-Linked` / `Accounts-Only`), subscription summary, role-gated quick links, list of other active businesses, active marker, and *Create New Business* CTA (`ADR-010`).
- **FR-SW-002:** Switching workspaces requires CSRF-protected `POST`, verifies active `acc_org_member` + `acc_organization.status == 'active'`, updates session `active_acc_org_id` only, and never mutates `acc_user` or CRM rows (`ADR-010`).

### CRM Activation & Integration (`FR-ACT`, `FR-CRM`)
- **FR-ACT-001:** Entering a CRM `unique_code` alone must **never** activate a workspace or grant access (`ADR-004`).
- **FR-ACT-002 (Path A):** Authenticated CRM Owners/Admins trigger a short-lived (`<=120s`) `HMAC-SHA256` handoff signed with `CRM_ACCOUNTS_HANDOFF_SECRET`. Accounts verifies signature, expiry, `acc_handoff_nonce` (`UNIQUE(jti)`), canonical `organization.id`, live CRM Admin/Owner authority, and executes the 5-case identity resolution & conflict rules (`ARCHITECTURE.md` Section 5.1).
- **FR-ACT-003 (Path B):** Verified Accounts users submit `acc_activation_request` specifying exact `unique_code` and `requested_role` (non-owner role, default `'accountant'`), returning non-enumerating errors on miss or existing linked org (`ADR-004`).
- **FR-ACT-004 (Path B Approval):** Only an authenticated CRM Owner/Admin of that canonical org may approve/reject `acc_activation_request` and designate the initial Owner (`ADR-006`). Upon Owner acceptance (`status -> active`), the requester is activated in their approved `requested_role` (`OQ-PO-001`).
- **FR-ACT-005:** Duplicate CRM activation returns `409 Conflict` for non-members or opens idempotently for an existing active `owner`/`admin` clicking Path A again.
- **FR-CRM-001:** `CRMReaderRepository` exposes read-only DTO access to canonical CRM `organization`, `customer`, `vendor`, `order_master`, `invoice`, `payment`, `expense`, and `quotation_settings` scoped strictly by `acc_organization.crm_organization_id`.
- **FR-CRM-002:** When a linked CRM `organization` transitions to `SUSPENDED` or `ARCHIVED`, CRM-to-Accounts sync (`acc_crm_sync_ledger`) pauses immediately, all `acc_*` financial records remain preserved (zero automatic deletion), and operational vs export locks follow `OQ-PO-002`.

---

## 8. Non-Functional & Accounting Domain Requirements

- **NFR-PERF-001:** Auth, switcher, and core dashboard requests render in `< 300ms` P95 under multi-worker `gthread` Gunicorn runtime (`2–4` workers).
- **NFR-REL-001 / NFR-ACC-001:** All `acc_*` monetary amounts use fixed-point `DECIMAL(14, 2)` (zero `FLOAT`). Every posted `acc_journal_entry` enforces `SUM(debit) == SUM(credit) > 0`, immutable posted lines, sequential `acc_voucher_sequence` numbering under `SELECT ... FOR UPDATE`, period-lock enforcement (`open`/`closed`/`locked`), idempotent `idempotency_key` handling, and counter-reversal corrections (`ARCHITECTURE.md` Section 6).
- **NFR-ACC-002:** One-way CRM -> Accounts import tracks deterministic `(acc_organization_id, source_table, source_record_id)` mappings in `acc_crm_sync_ledger` with atomic rollback on failure and idempotent retry.
- **NFR-MNT-001:** Accounts implements Flask Application Factory (`create_app()`) cleanly isolated from CRM `app.py` and CRM's legacy `routes/accounts.py`.
- **NFR-TST-001:** Automated tests cover Argon2id/HMAC-OTP brute force, E.164 normalization, PKCE OAuth, 25-permission RBAC, membership rejoin/last-owner locks, `pending_owner` locks, tenant IDOR, 5-layer CRM read-only guard, accounting double-entry invariants, and Alembic `include_object` isolation.

---

## 9. Authentication, Security & Cryptographic Baseline (`NFR-SEC`)

Full cryptographic and guard specifications reside in [SECURITY_MODEL.md](./SECURITY_MODEL.md):
- **Passwords:** **Argon2id** (`argon2-cffi`) exclusively (`NFR-SEC-001`).
- **6-Digit Email OTPs:** **Keyed HMAC-SHA256** (`ACCOUNTS_OTP_HMAC_SECRET` + per-row `otp_nonce`) + `hmac.compare_digest` — never plain SHA-256; `10m` TTL, `60s` cooldown, max `5` attempts, `5/hour` cap (`NFR-SEC-002`).
- **Invitations & Handoffs:** `SHA-256` over `token_urlsafe(32)` invites; `HMAC-SHA256` (`CRM_ACCOUNTS_HANDOFF_SECRET`, TTL `<=120s`, `acc_handoff_nonce`) for CRM handoffs (`NFR-SEC-006`).
- **OAuth 2.0:** PKCE (`S256`) + `state` verification + host-locked `accounts.glassentials.in` callbacks (`NFR-SEC-003`).
- **Session & Headers:** Distinct `ACCOUNTS_SECRET_KEY`, host-only `accounts_session` (`HttpOnly`, `SameSite=Lax`, `Secure`), `token_version` revocation, Flask-WTF CSRF, `Flask-Talisman` (`NFR-SEC-004`, `NFR-SEC-005`).
- **CRM Read-Only Boundary:** 5-layer isolation (`CRMReaderRepository` DTOs, `before_flush`, `do_orm_execute`, `before_cursor_execute` SQL DML guard, CI static/test guards) with explicit documentation of shared-credential DB limits (`NFR-DB-003`).

---

## 10. Database & Migration Requirements (`NFR-DB`)

- **NFR-DB-001:** MySQL 8.0+ `crm_db`, `InnoDB`, `utf8mb4_unicode_ci`, `acc_` prefix, signed `INT` PK/FK types (`ADR-005`, `OQ-INF-004`).
- **NFR-DB-002:** Independent Alembic directory `accounts/migrations/`, `version_table="acc_alembic_version"`, strict `include_object` filtering `acc_*` tables only; CRM [migrations/env.py](file:///e:/projects/CRM%20GlassEntials/migrations/env.py) excludes `acc_*` (`ADR-005`, `ADR-005-A1`).
- **NFR-DB-003:** Core Phase 1–5 tables (`acc_user`, `acc_oauth_identity`, `acc_password_reset_otp`, `acc_organization`, `acc_org_workspace`, `acc_org_member`, `acc_invitation`, `acc_activation_request`, `acc_handoff_nonce`, `acc_audit_log`) + Phase 6–8 tables in [DATABASE_DESIGN.md](./DATABASE_DESIGN.md).

---

## 11. Deployment & Governance References (`NFR-DEP`)

- **NFR-DEP-001..004:** Standalone `accounts.service` (`accounts/wsgi.py`, `worker_class="gthread"`, `127.0.0.1:8002` pending `OQ-INF-001`/`002`), dedicated Nginx vhost (`accounts.glassentials.in`), isolated `ACCOUNTS_UPLOAD_FOLDER`, startup fail-closed validator, and zero-CRM-impact rollback ([IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)).
- **Traceability:** Full requirement-to-ADR-to-architecture-to-DB-to-test matrix lives in [REQUIREMENT_TRACEABILITY.md](./REQUIREMENT_TRACEABILITY.md).
- **Phase-Gated Blockers & PO Decisions:** Tracked with owners, completion conditions, and consequences in [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md) and [ARCHITECTURE_REVIEW.md](./ARCHITECTURE_REVIEW.md).
