# GlassEntials Accounts Portal — Architecture Decision Records (ADRs)

> **Status Note:** All 12 ADRs below (`ADR-001` through `ADR-012`) are **Approved** architectural decisions governing the design and implementation of **GlassEntials Accounts** (`https://accounts.glassentials.in`).
> **Scope Guardrail:** These records reflect approved architectural boundaries discovered after inspecting the existing GlassEntials CRM codebase (`e:\projects\CRM GlassEntials`). Unresolved implementation details and production host verifications are tracked separately in [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md).

---

## ADR Summary Index

| ID | Title | Status | Primary Impact |
| :--- | :--- | :--- | :--- |
| [ADR-001](#adr-001-organization--tenant-architecture) | Organization & Tenant Architecture | Approved | `acc_organization` master + canonical `crm_organization_id` |
| [ADR-002](#adr-002-user-identity--authentication) | User Identity & Authentication | Approved | Independent `acc_user`, session, secret key + optional `crm_user_id` |
| [ADR-003](#adr-003-organization-membership--rbac) | Organization Membership & RBAC | Approved | M:N `acc_org_member` + 5 org-scoped roles |
| [ADR-004](#adr-004-crm-organization-activation) | CRM Organization Activation | Approved | Signed CRM handoff (Path A) & CRM Admin approval (Path B) |
| [ADR-005](#adr-005-database-credentials--migration-isolation) | Database Credentials & Migration Isolation | Approved | Shared MySQL `crm_db`, `acc_` prefix, separate `acc_alembic_version` |
| [ADR-006](#adr-006-initial-owner-creation) | Initial Owner Creation | Approved | Activating Admin (Path A) or Invited Designated Owner (Path B) |
| [ADR-007](#adr-007-user-registration) | User Registration | Approved | Public self-registration & single-use expiring invitation flow |
| [ADR-008](#adr-008-login-methods) | Login Methods | Approved | Email+Password, Mobile+Password, Google OAuth, Microsoft OAuth |
| [ADR-009](#adr-009-password-recovery) | Password Recovery | Approved | Email OTP recovery with expiry, rate limit & attempt cap |
| [ADR-010](#adr-010-organization-switcher) | Organization Switcher | Approved | Business switcher UI backed by active `acc_org_member` checks |
| [ADR-011](#adr-011-new-business-owner-assignment) | New Business Owner Assignment | Approved | Creator as Owner or Invited Designated Owner |
| [ADR-012](#adr-012-business-creation--crm-integration) | Business Creation & CRM Integration | Approved | CRM-linked workspace or independent Accounts-only org |

---

## ADR-001: Organization & Tenant Architecture

- **Status:** Approved
- **Context:**
  In GlassEntials CRM (`model.py`), tenants live in `organization` with `status` (`OrganizationStatus`), `saas_mode`, `plan_id`, and `created_by` (`FK -> user.id`). Creating an Accounts-only business directly inside `organization` as a CRM-style org would expose it to CRM SaaS billing states (`OrganizationStatus.PENDING` checkout redirects in `utils/tenant.py`), Super Admin CRM assumptions, and duplicate `organization` rows when linking existing CRM companies. Conversely, Accounts also needs to support standalone accounting businesses that do not use CRM.
- **Decision:**
  - Accounts will maintain its own `acc_organization` master table.
  - CRM-linked organizations will link to their canonical CRM `organization.id` via a unique nullable foreign key `crm_organization_id` (`acc_organization.crm_organization_id -> organization.id`), preventing duplicate CRM organizations or duplicate Accounts workspaces for the same CRM tenant.
  - Accounts-only organizations will exist in `acc_organization` with `crm_organization_id = NULL` without creating rows in CRM's `organization` table.
  - Accounts will maintain its own organization memberships (`acc_org_member`) independent of CRM's `organization_member`.
- **Consequences:**
  - *Positive:* Complete decoupling from CRM SaaS subscription locks (`OrganizationStatus.PENDING`/`SUSPENDED`); zero duplicate CRM organizations; one-to-one canonical mapping (`UNIQUE(crm_organization_id)`) when linked to CRM.
  - *Trade-off / Consideration:* When reading CRM tables (`customer`, `vendor`, `order_master`, `invoice`, `expense`), Accounts must translate the active `acc_organization.crm_organization_id` into the CRM `organization_id` filter. Accounts-only organizations (`crm_organization_id IS NULL`) will have no CRM records to read unless/until linked.

---

## ADR-002: User Identity & Authentication

- **Status:** Approved
- **Context:**
  In CRM (`model.py`, `utils/tenant.py`), `User` is tightly coupled 1:1 to `Employee` (`employee.user_id` is `unique=True`), carries a single global `User.role` enum (`admin`, `manager`, `employee`), and `switch_org()` mutates `user.organization_id` and `employee.organization_id` directly in MySQL. Sharing CRM's `user` table or Flask-Login session directly for Accounts would break multi-organization Accounts access, corrupt CRM `employee` ownership/audit columns, and mix secret keys/cookies across subdomains.
- **Decision:**
  - Accounts will maintain an independent `acc_user` identity table.
  - Existing CRM users may optionally link their verified CRM identity via a nullable unique `crm_user_id` (`acc_user.crm_user_id -> user.id`).
  - Accounts-only users will never require CRM `user` or `employee` rows.
  - Accounts will run independent Flask-Login authentication, independent Flask sessions/cookies, and its own `SECRET_KEY`. CRM sessions/cookies must not be reused directly by Accounts.
- **Consequences:**
  - *Positive:* Eliminates `switch_org()` DB mutation hazards and `Employee` 1:1 constraints; allows independent password policies, OAuth links, and security controls.
  - *Trade-off / Consideration:* Users who use both CRM and Accounts will have an `acc_user` record (optionally linked to `crm_user_id`) and separate login sessions, smoothed via signed CRM-to-Accounts handoff (ADR-004).

---

## ADR-003: Organization Membership & RBAC

- **Status:** Approved
- **Context:**
  In CRM (`utils/security.py`), `@require_roles` inspects global `User.role` rather than org-scoped `OrganizationMember.role`, and financial endpoints (`routes/accounts.py`, `routes/payments.py`, `routes/gst_reports.py`) lack role decorators altogether. Financial accounting requires strict per-organization role isolation (e.g., an external CA may be `Accountant` in Business A and `Owner` in Business B).
- **Decision:**
  - Accounts will enforce many-to-many organization memberships through `acc_org_member` (`acc_user_id`, `acc_organization_id`, `role`, `status`).
  - One `acc_user` may belong to multiple `acc_organization` records with different roles per business.
  - Supported organization-scoped roles: `owner`, `admin`, `accountant`, `finance_executive`, `viewer`.
  - Every Accounts endpoint and state mutation will enforce organization-scoped server-side authorization derived from the active session's `acc_org_id` and verified active `acc_org_member` row.
- **Consequences:**
  - *Positive:* Clean RBAC per organization; zero role bleed across tenants; supports external accountants/bookkeepers safely.
  - *Trade-off / Consideration:* A strict permission matrix mapping every financial action to the 5 roles must be maintained centrally (`accounts/security/permissions.py`).

---

## ADR-004: CRM Organization Activation

- **Status:** Approved
- **Context:**
  CRM organizations carry a 6–10 character `Organization.unique_code`. In CRM `routes/org.py`, `/org/join` previously activated membership solely using `unique_code` without approval. For financial accounting data, relying on `unique_code` alone would permit unauthorized employees or anyone possessing a leaked org code to hijack the organization's Accounts workspace.
- **Decision:**
  - Both CRM activation paths must be supported:
    - **Path A (Direct Admin Activation):** An authenticated CRM Owner/Admin inside CRM triggers a short-lived cryptographically signed handoff token (`HMAC-SHA256` or EdDSA/JWT with nonce/JTI) from CRM to Accounts. Accounts verifies signature, expiry, single-use nonce (replay protection), canonical `organization.id`, and live CRM DB authorization (`Organization` active/grace + active CRM `User` who is CRM `ADMIN` / active `OrganizationMember` `OWNER` or `ADMIN`).
    - **Path B (Staff/Accountant Activation Request):** A staff member or accountant submits an activation request targeting an existing CRM organization. An authenticated CRM Owner/Admin must explicitly review and approve the request (via CRM Admin portal/handoff verification) before the `acc_organization` workspace activates.
  - Submitting an organization code alone must **never** activate a workspace or grant membership.
- **Consequences:**
  - *Positive:* Eliminates org-hijacking via `unique_code` leaks; establishes an explicit, auditable chain of custody for CRM-linked accounting workspaces.
  - *Trade-off / Consideration:* Requires a small, read-safe CRM integration hook/endpoint (or Admin review screen in `routes/org.py`) to issue signed handoffs and approve Path B requests.

---

## ADR-005: Database Credentials & Migration Isolation

- **Status:** Approved
- **Context:**
  CRM connects via `mysql+pymysql` to `crm_db` using `Flask-Migrate` / Alembic and tracks migrations in `alembic_version`. Running a second Alembic project against `crm_db` without isolation would collide on `alembic_version` and cause `flask db migrate --autogenerate` to emit `DROP TABLE` operations for CRM's ~60 tables.
- **Decision:**
  - CRM and Accounts will share the same MySQL database (`crm_db`) and database credentials initially.
  - Every Accounts-owned table will use the `acc_` prefix.
  - CRM tables remain owned exclusively by CRM; Accounts treats CRM tables as read-only (except minimal non-destructive handoff/audit hooks only if explicitly approved inside CRM code).
  - Accounts will maintain an independent Alembic migration directory (`accounts/migrations/`) and a dedicated version table (`acc_alembic_version`).
  - Accounts Alembic `env.py` must filter schema comparison via `include_object` so only `acc_*` tables are ever inspected, created, altered, or dropped by Accounts migrations.
- **Consequences:**
  - *Positive:* Zero-latency joins across `customer`, `vendor`, `order_master`, `invoice`, and `acc_*` tables with MySQL InnoDB ACID guarantees; zero interference with CRM's `alembic_version`.
  - *Trade-off / Consideration:* Accounts migrations referencing CRM FKs (`organization.id`, `customer.id`, etc.) must match CRM MySQL InnoDB types/signedness (`INT`) and never alter parent CRM tables. `DROP` / structural changes in CRM could impact Accounts reads unless coordinated.

---

## ADR-006: Initial Owner Creation

- **Status:** Approved
- **Context:**
  Every active Accounts organization must have an accountable Owner, even when a CRM activation request was initiated by a non-owner accountant or staff member.
- **Decision:**
  - **Path A (Direct CRM Admin Activation):** The CRM Owner/Admin completing the signed activation automatically becomes the initial `owner` in `acc_org_member`.
  - **Path B (Staff/Accountant Activation Request):** The approving CRM Admin explicitly designates the initial Accounts `owner` (either themselves or another email). If a different person is designated, an expiring single-use `acc_invitation` with `role='owner'` is dispatched; Owner privileges become active **only after** the invitee accepts the invitation and completes identity verification.
- **Consequences:**
  - *Positive:* Guarantees no orphaned or unverified Owners exist on newly activated CRM-linked workspaces.
  - *Trade-off / Consideration:* Path B requires handling a "workspace approved, awaiting owner acceptance" / pending-owner state cleanly until acceptance.

---

## ADR-007: User Registration

- **Status:** Approved
- **Context:**
  Accounts needs both organic business signups and controlled staff/CA onboarding into existing organizations without CRM's anti-pattern where `register` coupled user creation directly to single-org `UserRole` and `Employee`.
- **Decision:**
  - Support both **Public Self-Registration** and **Invitation-Based Registration**.
  - Public self-registration creates an `acc_user` account with **zero** automatic organization memberships (user subsequently creates a new business, requests CRM activation, or accepts a pending invite).
  - Invitations (`acc_invitation`) must store a cryptographically hashed token (`SHA-256`), expiration timestamp, target `acc_organization_id`, target `role`, and single-use consumption timestamp (`accepted_at` / `revoked_at`).
- **Consequences:**
  - *Positive:* Decouples user identity lifecycle from tenant onboarding; supports inviting external accountants and multi-org staff safely.

---

## ADR-008: Login Methods

- **Status:** Approved
- **Context:**
  CRM (`services/oauth_service.py`, `routes/google_auth.py`, `routes/microsoft_auth.py`) already implements Google OAuth 2.0 and Microsoft Entra ID OAuth 2.0 via `GOOGLE_CLIENT_ID`/`GOOGLE_CLIENT_SECRET` and `MICROSOFT_CLIENT_ID`/`MICROSOFT_CLIENT_SECRET`, plus Email+Password in `routes/auth.py`. Accounts users also expect Mobile+Password login alongside Email+Password and OAuth.
- **Decision:**
  - Accounts will support four login methods:
    1. Email + Password
    2. Mobile Number + Password
    3. Google OAuth 2.0
    4. Microsoft Entra ID OAuth 2.0
  - Accounts may reuse the existing Google/Microsoft OAuth client credentials if Accounts-specific redirect URIs (`https://accounts.glassentials.in/auth/google/callback` and `https://accounts.glassentials.in/auth/microsoft/callback`) are registered in Google Cloud Console and Azure App Registration.
  - OAuth provider subject IDs (`sub`/`oid`) will be stored in `acc_oauth_identity` linked to `acc_user` (never sharing CRM's `User.oauth_provider*` columns or CRM sessions).
- **Consequences:**
  - *Positive:* Avoids managing duplicate OAuth apps unless tenant/branding isolation is desired later; clean multi-provider linking per `acc_user` via `acc_oauth_identity`.
  - *Trade-off / Consideration:* Requires adding `accounts.glassentials.in` callback URIs in external Google/Microsoft OAuth consoles prior to enabling OAuth in production; mobile numbers must be normalized consistently (e.g., E.164 or canonical 10-digit Indian normalization) to prevent duplicate/ambiguous lookups.

---

## ADR-009: Password Recovery

- **Status:** Approved
- **Context:**
  CRM (`routes/password_reset.py`) uses URL reset tokens (`PasswordResetToken`). For Accounts, product requirements specify an Email OTP password recovery workflow without SMS/mobile OTP dependency.
- **Decision:**
  - Accounts password recovery will use **Email OTP**.
  - OTPs must be cryptographically random (`secrets.randbelow` / `SystemRandom`), stored only as hashes in `acc_password_reset_otp`, time-limited (e.g., 10 minutes), single-use, rate-limited per IP and account, and protected with a failed-attempt cap (lock/invalidate OTP after N wrong tries).
  - Generic non-enumerating responses must be returned when requesting OTPs.
  - Mobile/SMS OTP password recovery is explicitly **out of scope**.
- **Consequences:**
  - *Positive:* No SMS gateway dependency or cost for recovery; brute-force resistant.

---

## ADR-010: Organization Switcher

- **Status:** Approved
- **Context:**
  Unlike CRM where `switch_org()` mutates `user.organization_id` in MySQL, Accounts supports users belonging to multiple businesses concurrently (`acc_org_member`). Users need a business switcher panel displaying business details, logo, subscription info, team user actions, business settings, subscription management, other businesses, active indicator, and "Create New Business".
- **Decision:**
  - Provide an Organization / Business Switcher UI in the Accounts shell.
  - Store `active_acc_org_id` strictly in the server-signed Accounts session (never mutating `acc_user` or CRM DB rows on switch).
  - Every request and switch action must verify `acc_org_member` (`status='active'`) and active/non-suspended `acc_organization` status server-side.
- **Consequences:**
  - *Positive:* Safe concurrent multi-tab / multi-org session handling without DB write contention or cross-session corruption.

---

## ADR-011: New Business Owner Assignment

- **Status:** Approved
- **Context:**
  Chartered Accountants, consultants, or operations managers frequently register a new business workspace on behalf of a business owner or director.
- **Decision:**
  - When creating a new business in Accounts, the creator can either:
    1. Automatically become the `owner` (`acc_org_member.role = 'owner'`), OR
    2. Designate another person by email as the initial `owner`, generating an expiring single-use owner invitation (`acc_invitation`).
  - If another person is designated, that person receives Owner permissions **only after** accepting the invitation and verifying identity.
- **Consequences:**
  - *Positive:* Supports CA-assisted onboarding cleanly while preventing unauthorized impersonation or unverified owner claims.
  - *Trade-off / Consideration:* While the designated Owner's invitation is pending, creator interim access rules must be bounded (tracked in [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md)).

---

## ADR-012: Business Creation & CRM Integration

- **Status:** Approved
- **Context:**
  Businesses onboarding into Accounts fall into two groups: existing GlassEntials CRM subscribers linking their CRM operations, and standalone accounting customers who do not use CRM.
- **Decision:**
  - Business creation supports two paths:
    - **Path A — Link Existing CRM Organization:** Creates an `acc_organization` linked to the canonical CRM `organization.id` (`crm_organization_id`), gated by ADR-004 authorization checks and preventing duplicate CRM organizations or duplicate linked Accounts workspaces.
    - **Path B — Create Independent Accounts-Only Organization:** Creates an `acc_organization` with `crm_organization_id = NULL` without creating CRM `organization`, `user`, or `employee` rows.
  - Both paths enforce ADR-006 / ADR-011 initial Owner assignment.
- **Consequences:**
  - *Positive:* Enables both unified CRM+Accounts adoption and standalone Accounts SaaS acquisition on one unified `acc_` schema.
