# GlassEntials Accounts Portal — Architecture Decision Records (ADRs)

- **Status Note:** All 12 core ADRs below (`ADR-001` through `ADR-012`) are **Approved** architectural decisions governing **GlassEntials Accounts** (`https://accounts.glassentials.in`). They are preserved unchanged in intent and scope, with Stage 2.1 security/implementation clarifications reconciled against [SECURITY_MODEL.md](./SECURITY_MODEL.md), [DATABASE_DESIGN.md](./DATABASE_DESIGN.md), and [RBAC_MATRIX.md](./RBAC_MATRIX.md).
- **Draft Proposal Policy:** `Proposed ADR-013` remains strictly **Unapproved (Pending Product Owner Confirmation)** (`OQ-PO-003`).
- **Scope Guardrail:** Unresolved VPS checks and Product Owner business decisions are tracked in [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md).

---

## ADR Summary Index

| ID | Title | Status | Primary Impact |
| :--- | :--- | :--- | :--- |
| [ADR-001](#adr-001-organization--tenant-architecture) | Organization & Tenant Architecture | Approved | `acc_organization` master + canonical `crm_organization_id` |
| [ADR-002](#adr-002-user-identity--authentication) | User Identity & Authentication | Approved | Independent `acc_user`, `accounts_session`, secret key + optional `crm_user_id` |
| [ADR-003](#adr-003-organization-membership--rbac) | Organization Membership & RBAC | Approved | M:N `acc_org_member` (`active_slot_key`) + 5 org-scoped roles |
| [ADR-004](#adr-004-crm-organization-activation) | CRM Organization Activation | Approved | Signed CRM handoff (Path A) & CRM Admin approval (Path B) |
| [ADR-005](#adr-005-database-credentials--migration-isolation) | Database Credentials & Migration Isolation | Approved | Shared MySQL `crm_db`, `acc_` prefix, `acc_alembic_version`, 5-layer RO guard |
| [ADR-005-A1](#adr-005-a1-unified-root-modelpy-and-shared-modeldb-registry) | Unified Root `model.py` & Shared `model.db` Registry | **Approved (Option A)** | Accounts `acc_*` models in root `model.py` on shared `db`; bidirectional `env.py` isolation |
| [ADR-006](#adr-006-initial-owner-creation) | Initial Owner Creation | Approved | Activating Admin (Path A) or Invited Designated Owner (Path B) |
| [ADR-007](#adr-007-user-registration) | User Registration | Approved | Public self-registration & single-use SHA-256 expiring invitations |
| [ADR-008](#adr-008-login-methods) | Login Methods | Approved | Email+Password, `phone_e164`+Password, Google OAuth, Microsoft OAuth (PKCE) |
| [ADR-009](#adr-009-password-recovery) | Password Recovery | Approved | Keyed HMAC-SHA256 Email OTP recovery (excludes SMS OTP) |
| [ADR-010](#adr-010-organization-switcher) | Organization Switcher | Approved | Business switcher UI backed by active `acc_org_member` checks |
| [ADR-011](#adr-011-new-business-owner-assignment) | New Business Owner Assignment | Approved | Creator as Owner or Invited Designated Owner (`pending_owner` lock) |
| [ADR-012](#adr-012-business-creation--crm-integration) | Business Creation & CRM Integration | Approved | CRM-linked workspace or independent Accounts-only org |
| [ADR-013](#proposed-adr-013-independent-accounts-subscription--plan-model) | Independent Accounts Subscription & Plan Model | **Draft Proposal (Unapproved)** | `acc_plan` / `acc_subscription` for standalone & linked billing |

---

## ADR-001: Organization & Tenant Architecture

- **Status:** Approved
- **Context:** In GlassEntials CRM ([model.py](file:///e:/projects/CRM%20GlassEntials/model.py)), tenants live in `organization` coupled to CRM SaaS billing states (`OrganizationStatus.PENDING` checkout redirects in [utils/tenant.py](file:///e:/projects/CRM%20GlassEntials/utils/tenant.py)) and `saas_mode`. Creating standalone accounting businesses directly in `organization` would expose them to CRM SaaS assumptions or duplicate CRM tenants.
- **Decision:**
  - Accounts will maintain its own `acc_organization` master table.
  - CRM-linked organizations map to canonical CRM `organization.id` via a unique nullable foreign key `crm_organization_id` (`acc_organization.crm_organization_id -> organization.id`), preventing duplicate CRM organizations or duplicate Accounts workspaces for the same CRM tenant.
  - Accounts-only organizations exist in `acc_organization` with `crm_organization_id = NULL` without creating rows in CRM's `organization` table.
  - Accounts will maintain its own organization memberships (`acc_org_member`) independent of CRM's `organization_member`.
- **Stage 2.1 Implementation Constraints:** Lifecycle `status` (`pending_owner`, `active`, `suspended`, `archived`) and `origin` reside strictly on `acc_organization`; accounting/sync defaults reside in 1:1 `acc_org_workspace`.

---

## ADR-002: User Identity & Authentication

- **Status:** Approved
- **Context:** CRM `User` is coupled 1:1 to `Employee` (`employee.user_id` unique) and a single global `User.role`, while [switch_org()](file:///e:/projects/CRM%20GlassEntials/utils/tenant.py#L51-L75) mutates `user.organization_id` and `employee.organization_id` directly in MySQL.
- **Decision:**
  - Accounts will maintain an independent `acc_user` identity table.
  - Existing CRM users may optionally link their verified CRM identity via nullable unique `crm_user_id` (`acc_user.crm_user_id -> user.id`).
  - Accounts-only users will never require CRM `user` or `employee` rows.
  - Accounts will run independent Flask-Login authentication, host-only `accounts_session` cookies, and dedicated `ACCOUNTS_SECRET_KEY`. CRM sessions/cookies must not be reused directly by Accounts.
- **Stage 2.1 Security Baseline:** `acc_user.password_hash` exclusively uses **Argon2id** (`argon2-cffi`), canonical phone lookups use E.164 `phone_e164`, and session validity enforces server-side `token_version` ([SECURITY_MODEL.md](./SECURITY_MODEL.md)).

---

## ADR-003: Organization Membership & RBAC

- **Status:** Approved
- **Context:** CRM `@require_roles` inspects global `User.role` rather than org-scoped membership roles, and CRM financial routes ([routes/accounts.py](file:///e:/projects/CRM%20GlassEntials/routes/accounts.py), `routes/payments.py`, `routes/gst_reports.py`) lack role decorators.
- **Decision:**
  - Accounts enforces M:N organization memberships through `acc_org_member` (`acc_user_id`, `acc_organization_id`, `role`, `status`).
  - One `acc_user` may belong to multiple `acc_organization` records with distinct roles per business.
  - Supported organization-scoped roles: `owner`, `admin`, `accountant`, `finance_executive`, `viewer`.
  - Every Accounts endpoint and state mutation enforces organization-scoped server-side authorization derived from session `active_acc_org_id` and active `acc_org_member`.
- **Stage 2.1 Constraints:** Enforces the 25-permission matrix in [RBAC_MATRIX.md](./RBAC_MATRIX.md) (splitting fiscal-year/period close, lock, unlock, reopen), `active_slot_key` generated uniqueness to preserve rejoin history while blocking suspended bypasses, and `pending_owner` `403` workspace locks.

---

## ADR-004: CRM Organization Activation

- **Status:** Approved
- **Context:** Relying solely on CRM `Organization.unique_code` would allow unauthorized staff or anyone possessing a leaked code to hijack a tenant's accounting portal.
- **Decision:**
  - Both CRM activation paths must be supported:
    - **Path A (Direct Admin Activation):** An authenticated CRM Owner/Admin inside CRM triggers a short-lived (`<= 120s`) cryptographically signed handoff (`HMAC-SHA256` with `CRM_ACCOUNTS_HANDOFF_SECRET` and single-use `jti` stored in `acc_handoff_nonce`). Accounts verifies signature, expiry, nonce replay, canonical `organization.id`, and live CRM DB Admin/Owner authorization.
    - **Path B (Staff/Accountant Activation Request):** A verified Accounts user submits an activation request targeting an exact CRM `unique_code`. An authenticated CRM Owner/Admin must explicitly review and approve the request before activation.
  - Submitting an organization code alone must **never** activate a workspace or grant membership.
- **Stage 2.1 Constraints:** Enforces the 5-case Path A identity resolution & conflict rules, idempotent Admin re-entry, exact-code anti-enumeration lookup, and recommended non-owner `requested_role` activation upon Path B Owner acceptance (`OQ-PO-001`).

---

## ADR-005: Database Credentials & Migration Isolation

- **Status:** Approved
- **Context:** CRM uses `mysql+pymysql` on `crm_db` with Alembic tracked in `alembic_version`. Unisolated second migrations on the same schema would collide on `alembic_version` and try to drop CRM's tables.
- **Decision:**
  - CRM and Accounts will share the same MySQL database (`crm_db`) and database credentials initially.
  - Every Accounts-owned table uses the `acc_` prefix.
  - CRM tables remain exclusively CRM-owned; Accounts treats CRM tables as read-only.
  - Accounts maintains an independent Alembic directory (`accounts/migrations/`) and version table (`acc_alembic_version`), filtering schema comparison via `include_object` for `acc_*` tables only.
- **Stage 2.1 Security Boundary & Honest Limitation:** Shared MySQL credentials cannot stop raw out-of-band DBAPI writes at the MySQL `GRANT` layer. Therefore Accounts enforces CRM read-only guarantees across 5 Python/CI layers (`CRMReaderRepository` DTOs, `before_flush`, `do_orm_execute`, `before_execute` AST + `before_cursor_execute` DML inspection, and `test_crm_readonly_guard.py`) and recommends optional future separation of DB credentials as an additive non-breaking enhancement ([SECURITY_MODEL.md](./SECURITY_MODEL.md)).

---

## ADR-005-A1: Unified Root `model.py` and Shared `model.db` Registry

- **Status:** **Approved (Authorized Option A — Supersedes Prior Separate `acc_db` Extension Requirement)**
- **Context:**
  GlassEntials CRM defines its single global `db = SQLAlchemy()` instance and all CRM ORM models in root [model.py](file:///e:/projects/CRM%20GlassEntials/model.py) (note: no `models.py` exists at project root; `model.py` is the canonical root file). Maintaining a separate `acc_db = SQLAlchemy()` and separate `accounts/models/` package while placing `acc_*` models in root `model.py` creates a dual-registry conflict because models inheriting from `model.db.Model` belong exclusively to `model.db.metadata`.
- **Decision (Authorized Option A):**
  - All CRM and Accounts (`acc_*`) ORM model definitions reside in the single project-root [model.py](file:///e:/projects/CRM%20GlassEntials/model.py) using its shared `model.db` extension — eliminating any separate `acc_db` extension, `accounts/models/` package, or duplicate model registry.
  - Accounts retains its own completely independent Flask application factory (`accounts/app.py`), configuration, `ACCOUNTS_SECRET_KEY`, `accounts_session` host-only cookie, authentication/login manager (`acc_login_manager`), CSRF/limiter extensions, WSGI entrypoint, and independent Alembic migration history (`accounts/migrations/` -> `acc_alembic_version`).
  - Migration isolation is preserved despite shared `model.db.metadata` via **bidirectional `include_object` filtering**:
    1. `accounts/migrations/env.py` inspects ONLY `acc_*` objects (`version_table="acc_alembic_version"`).
    2. CRM's root [migrations/env.py](file:///e:/projects/CRM%20GlassEntials/migrations/env.py) adds a narrowly scoped `include_object` exclusion filter ignoring all `acc_*` objects (`version_table="alembic_version"`).
- **Consequences & Trade-Offs:**
  - *Why `model.db` is used / Why `acc_db` was removed:* Single authoritative ORM registry prevents duplicate table definitions, stale FK stubs, and cross-registry session bugs.
  - *Operational / Security Trade-Off:* Because CRM and Accounts ORM classes share `model.db.metadata`, `db_guard.py` MUST scope SQLAlchemy write-guard listeners strictly to Accounts engine instances (`_GUARDED_ENGINES`) and active `ACCOUNTS_READONLY_CRM_GUARD` app contexts so legitimate CRM operations are never blocked — even when both apps initialize inside the same test process. Shared DB credentials still mean out-of-band raw DBAPI access cannot be blocked at MySQL `GRANT` level ([SECURITY_MODEL.md](./SECURITY_MODEL.md)).

---

## ADR-006: Initial Owner Creation

- **Status:** Approved
- **Context:** Every active Accounts workspace requires an accountable verified Owner.
- **Decision:**
  - **Path A (Direct CRM Admin Activation):** The CRM Owner/Admin completing signed activation automatically becomes initial `owner` in `acc_org_member`.
  - **Path B (Staff/Accountant Activation Request):** Approving CRM Admin designates the initial Owner (self or another email). If another email is designated, a single-use `acc_invitation(role='owner')` is sent and Owner privileges activate **only after** invite acceptance and identity verification (`status='pending_owner'` lock until accepted).

---

## ADR-007: User Registration

- **Status:** Approved
- **Context:** Accounts needs organic public signup alongside controlled staff/CA invitation onboarding without CRM's tight user-to-employee coupling.
- **Decision:**
  - Support both **Public Self-Registration** and **Invitation-Based Registration**.
  - Public self-registration creates an `acc_user` with **zero** automatic organization memberships (and requires Email OTP verification before workspace actions).
  - Invitations (`acc_invitation`) store a `SHA-256` `token_hash`, expiration timestamp, target `acc_organization_id`, target `role`, and single-use `accepted_at`/`revoked_at` timestamps.

---

## ADR-008: Login Methods

- **Status:** Approved
- **Context:** CRM implements Google and Microsoft Entra ID OAuth (`services/oauth_service.py`) and Email+Password. Accounts also requires Mobile+Password login.
- **Decision:**
  - Accounts supports four login methods: (1) Email + Password, (2) Mobile Number (`phone_e164`) + Password, (3) Google OAuth 2.0, (4) Microsoft Entra ID OAuth 2.0.
  - Accounts may reuse existing Google/Microsoft OAuth client credentials if `https://accounts.glassentials.in/auth/{google,microsoft}/callback` URIs are approved (`OQ-PO-005`).
  - OAuth subjects (`sub`/`oid`) live in `acc_oauth_identity` linked to `acc_user`.
- **Stage 2.1 Constraints:** Mandates PKCE (`S256`) + `state`, Microsoft `#EXT#` rejection, explicit re-auth before linking an unlinked OAuth login to an existing email, and canonical `phone_e164` normalization.

---

## ADR-009: Password Recovery

- **Status:** Approved
- **Context:** Accounts requires an Email OTP password recovery workflow without SMS/mobile OTP dependency.
- **Decision:**
  - Accounts password recovery uses **Email OTP**.
  - OTPs are CSPRNG 6-digit codes stored only as hashes (`acc_password_reset_otp`), expiring in `10 minutes`, single-use, rate-limited by IP and account (`60s` cooldown, `5/hour`), capped at `5` wrong attempts, returning generic non-enumerating responses, and incrementing `token_version` on reset.
  - Mobile/SMS OTP password recovery is explicitly **out of scope**.
- **Stage 2.1 Cryptographic Standard:** Specifically mandates **Keyed HMAC-SHA256** (`ACCOUNTS_OTP_HMAC_SECRET` + per-row `otp_nonce`) + `hmac.compare_digest` rather than plain SHA-256 or variable Argon2id (`SECURITY_MODEL.md`).

---

## ADR-010: Organization Switcher

- **Status:** Approved
- **Context:** Unlike CRM's DB-mutating `switch_org()`, multi-org Accounts users and external CAs need concurrent business switching without mutating user or CRM rows.
- **Decision:**
  - Provide an Organization / Business Switcher UI in the Accounts navigation showing business details, logo, subscription info, role-gated quick links (*Add/Remove Users*, *Business Settings*, *Manage Subscription*), other active businesses, active marker, and *Create New Business*.
  - Store `active_acc_org_id` strictly in the signed `accounts_session` cookie after server-side active membership and workspace verification.

---

## ADR-011: New Business Owner Assignment

- **Status:** Approved
- **Context:** CAs or consultants often onboard a workspace on behalf of a business owner.
- **Decision:**
  - Creating a new business permits either: (1) creator automatically becomes `owner`, OR (2) creator designates another email as initial `owner` via expiring single-use `acc_invitation`.
  - Designated Owners gain Owner privileges **only after** accepting and verifying identity; operational endpoints remain locked (`status='pending_owner'`, `403`) until acceptance.

---

## ADR-012: Business Creation & CRM Integration

- **Status:** Approved
- **Context:** Businesses onboarding into Accounts comprise existing CRM customers linking CRM operations and standalone accounting customers.
- **Decision:**
  - Supports both **Path A (Link Existing CRM Org)** -> 1:1 `crm_organization_id` gated by `ADR-004`, and **Path B (Independent `accounts_only` Org)** -> `crm_organization_id = NULL` with zero writes to CRM tables.

---

## Draft ADR Proposals (Unapproved — Pending User Confirmation)

> **Important:** `Proposed ADR-013` is surfaced due to a verified conflict between CRM's `saas_subscription` schema (`organization_id NOT NULL UNIQUE` in [model.py](file:///e:/projects/CRM%20GlassEntials/model.py#L3068-L3070)) and `ADR-001` / `ADR-012` (`accounts_only` orgs without CRM `organization` rows). It remains **Unapproved** (`OQ-PO-003`) until explicit Product Owner sign-off.

### Proposed ADR-013: Independent Accounts Subscription & Plan Model

- **Status:** **Draft Proposal (Unapproved — Pending Product Owner Confirmation)**
- **Options Evaluated:**
  - **Option A (Recommended Simplest Unified Model):** Introduce `acc_plan` and `acc_subscription` (`acc_organization_id UNIQUE`) in Phase 6 supporting both `source='accounts_direct'` (standalone billing) and `source='crm_bundled'` (entitlement synced/linked from CRM tier), behind one Switcher `SubscriptionSummaryDTO`.
  - **Option B (CRM `saas_subscription` Only):** Rejected — structurally incapable of representing `accounts_only` businesses.
  - **Option C (Hybrid Resolver):** CRM-linked orgs read CRM `saas_subscription` (redirecting upgrades to `glassentials.in`); `accounts_only` orgs use `acc_subscription`. Adds dual billing UX complexity.
- **Required Decision (`OQ-PO-003`):** Product Owner must select **Option A** vs **Option C** and define trial duration, grace period, and billing permissions before Phase 6 implementation.
