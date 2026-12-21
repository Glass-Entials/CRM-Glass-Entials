# GlassEntials Accounts Portal — Phased Implementation Plan (Phases 0–10)

- **Target System:** GlassEntials Accounts (`https://accounts.glassentials.in`)
- **Repository Placement:** `accounts/` inside `e:\projects\CRM GlassEntials`
- **Document Type:** Execution Roadmap (Phases 1–6 Implemented; Phases 7–10 Pending)
- **Companion Documents:** [ARCHITECTURE.md](./ARCHITECTURE.md) · [SECURITY_MODEL.md](./SECURITY_MODEL.md) · [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) · [RBAC_MATRIX.md](./RBAC_MATRIX.md) · [SRS.md](./SRS.md) · [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md)

---

## 1. Execution Independence & Prerequisite Separation

Safe local development **does NOT wait** for live VPS root access or external OAuth consoles:

| Track | Work Permitted / Required | Governing Prerequisites |
| :--- | :--- | :--- |
| **Track A: Safe Local Development & Testing (Ready Now)** | Local `accounts/` scaffold, `create_app()`, unit/integration tests (`Auth`, `HMAC OTP`, `Argon2id`, `PKCE mock`, `25-perm RBAC`, `Membership rejoin`, `Owner transfer`, `before_flush/before_execute` CRM write guard, `include_object` Alembic isolation) against isolated local dev/test DB. | Stage 2.1 baseline documentation (`docs/accounts/*` complete). |
| **Track B: Staging / Prod Shared-DB DDL (`crm_db`)** | Executing `acc_*` Alembic migrations on shared staging or production `crm_db`. | **`OQ-INF-004`** live `crm_db` engine/signed-`INT`/collation/MySQL-version check + `mysqldump` snapshot. |
| **Track C: Product Owner Policy Locks** | Phase 2/7 final RBAC `[PO]` matrix freeze (`OQ-PO-004`), Phase 3 mandatory 2FA (`OQ-PO-006`), Phase 5 Path B CRM hook & CRM suspension rule (`OQ-PO-001`, `002`, `008`), Phase 7 billing schema (`OQ-PO-003` / `Proposed ADR-013`). | Explicit Product Owner sign-offs on respective `OQ-PO-*` IDs before shipping those phase milestones. |
| **Track D: External Infra & Live VPS Go-Live** | Phase 3 OAuth/SMTP UAT (`OQ-PO-005`, `007`, `OQ-INF-003`), Phase 10 VPS systemd/Nginx/TLS provisioning (`OQ-INF-001`, `002`, `005`). | VPS `ss -tlnp`, Google/Azure callback registration, transactional SMTP, Redis, secrets setup. |

---

## 2. Detailed Phase Specifications (Phases 0–10)

### Phase 0 — Architecture Sign-Off & Technical Preflight
- **Objective:** Lock authoritative Stage 2.1 security/DB specs and execute live read-only infrastructure/PO preflight checks blocking shared-DB DDL or production provisioning.
- **Scope:** Review & sign-off `docs/accounts/*`; run read-only MySQL `crm_db` inspection (`OQ-INF-004`) and VPS listener check (`OQ-INF-001`, `002`); assign owners/dates to `OQ-PO-001..008`.
- **Dependencies:** Stage 2.1 documentation complete.
- **Files / Changes:** Documentation only (`docs/accounts/*`); zero application files created.
- **Security & Testing:** Verify ADR preservation (`ADR-001`..`ADR-012`) and `Proposed ADR-013` non-approval status.
- **Acceptance Criteria & Exit Gate:** `OQ-INF-004` completed before any staging/prod DDL; PO sign-off schedule confirmed; zero unresolved technical contradictions in `docs/accounts/`.
- **Rollback:** N/A (read-only phase).

### Phase 1 — Package Skeleton, Config Validation, Core Models, Isolated Migrations & 5-Layer Read Guard
- **Objective:** Build the standalone `accounts/` application skeleton, Phase 1–5 `acc_*` models in root `model.py` (`ADR-005-A1`), isolated `acc_alembic_version` migrations + CRM `migrations/env.py` exclusion filter, and scoped 5-layer CRM read-only guard without disrupting CRM.
- **Scope:** Flask `create_app()`, `accounts/wsgi.py`, `accounts/config.py` fail-closed validator (`ACCOUNTS_SECRET_KEY`, `ACCOUNTS_OTP_HMAC_SECRET`, `CRM_ACCOUNTS_HANDOFF_SECRET`), all 10 Phase 1–5 `acc_*` models added to root `model.py` (`phone_e164`, `otp_nonce`, `active_slot_key`, `pending_slot_key`, `pending_req_key`), `CRMReaderRepository`, `db_guard.py` (scoped `before_flush`, `do_orm_execute`, `before_execute` AST, `before_cursor_execute`), `accounts/migrations/` (`env.py` `include_object`), and minimal `acc_*` exclusion in CRM `migrations/env.py`.
- **Dependencies:** Local dev ready immediately; running `upgrade` on shared `crm_db` gated by **`OQ-INF-004`**.
- **Files Created / Modified (Strictly Scoped):**
  - Root: `model.py` (append-only `acc_*` models), `migrations/env.py` (narrow `include_object` excluding `acc_*`).
  - Inside `accounts/`: `__init__.py`, `app.py`, `wsgi.py`, `config.py`, `extensions.py`, `repositories/crm_reader.py`, `security/db_guard.py`, `migrations/alembic.ini`, `migrations/env.py`, initial migration script, and `tests/*.py`.
- **Database Changes:** Initial `acc_*` Phase 1–5 tables tracked strictly in `acc_alembic_version`. Zero changes to CRM tables or CRM `alembic_version`.
- **Security Requirements:** Fail-closed secret validator, scoped 5-layer CRM write prohibition (`SECURITY_MODEL.md` Section 3 — verifying CRM app writes remain unblocked), host-only cookie defaults (`accounts_session`).
- **Automated Tests:** `accounts/tests/test_app_factory.py`, `test_config.py`, `test_models.py`, `test_migrations_isolation.py` (both Accounts & CRM `env.py` `include_object` assertions), and `test_crm_readonly_guard.py` (ORM, Core AST, bulk ORM, raw `text()`, and coexisting CRM app write baseline).
- **Acceptance Criteria & Exit Gate:** Local Flask app boots cleanly, CRM test suite remains unaffected, and both `test_migrations_isolation.py` and `test_crm_readonly_guard.py` pass cleanly.
- **Rollback:** `alembic -c accounts/migrations/alembic.ini downgrade base` (touches `acc_*` only); delete unreferenced `accounts/` files.

### Phase 2 — Security Core, `token_version` & 25-Permission RBAC Engine *(Implemented on `feat/accounts-phase2-security-rbac` — See [PHASE_2_IMPLEMENTATION_REPORT.md](./PHASE_2_IMPLEMENTATION_REPORT.md))*
- **Objective:** Implement centralized RBAC, `@acc_login_required`, `@require_active_org`, `@require_acc_permissions`, rate-limiting helpers, and append-only `acc_audit_log` recording.
- **Scope:** `permissions.py` implementing all 25 permissions ([RBAC_MATRIX.md](./RBAC_MATRIX.md)) using documented safe defaults while awaiting **`OQ-PO-004`** sign-off, `pending_owner` `403` workspace locks, `tokens.py` (`_acc_token_version` & `revoke_all_user_sessions`), `rate_limits.py` (hashed identifier keys, runtime-configurable limits, production Redis requirement), and `audit.py` (redacted append-only writer with standalone/transactional modes + ORM immutability guards).
- **Dependencies:** Phase 1 complete; `OQ-PO-004` required before RBAC policy freeze.
- **Files Created / Updated:** `accounts/security/permissions.py`, `decorators.py`, `tokens.py`, `rate_limits.py`, `audit.py`, `__init__.py`, `accounts/app.py`, and `accounts/tests/test_business_switcher_rbac.py`.
- **Database Changes:** None beyond Phase 1 tables.
- **Security Requirements:** Never cache org role/status in cookies; query active `acc_org_member` + `acc_organization` + `token_version` on every request; fail closed `403` and audit failed checks.
- **Automated Tests:** `accounts/tests/test_business_switcher_rbac.py` (all 25 permissions x 5 roles, `pending_owner` `403` enforcement, cross-tenant IDOR verification).
- **Acceptance Criteria & Exit Gate:** 100% pass across 5-role matrix & IDOR boundary tests.
- **Rollback:** Revert `accounts/security/` module commits cleanly.

### Phase 3 — Identity, Public Registration, Logins, PKCE OAuth & Keyed-HMAC Email OTP *(Implemented on `feat/accounts-phase3-authentication` — See [PHASE_3_IMPLEMENTATION_REPORT.md](./PHASE_3_IMPLEMENTATION_REPORT.md))*
- **Objective:** Deliver full independent user authentication (`ADR-002`, `ADR-007`, `ADR-008`, `ADR-009`).
- **Scope:** Public registration (`0` orgs) + Email verification OTP; Email+Password & E.164 `phone_e164`+Password logins; Argon2id hashing; keyed HMAC-SHA256 Email OTP password recovery (`10m` TTL, `60s` cooldown, `5` attempts cap, `token_version` bump); optional & configurable mandatory Email 2FA (`ACCOUNTS_REQUIRE_MANDATORY_2FA`); Google & Microsoft PKCE (`S256`) + `state` + `#EXT#` rejection + explicit linking confirmation.
- **Dependencies:** Phase 2 complete. Staging/UAT external delivery gated by **`OQ-INF-003`** (Redis), **`OQ-PO-005`** (OAuth Console callbacks), **`OQ-PO-007`** (SMTP), **`OQ-PO-006`** (mandatory 2FA rule). Local dev/mocked suites unblocked.
- **Files Created / Updated:** `accounts/auth/__init__.py`, `accounts/auth/forms.py`, `accounts/auth/services.py`, `accounts/auth/oauth.py`, `accounts/auth/routes.py`, `accounts/utils/email.py`, `accounts/app.py`, `accounts/config.py`, `accounts/static/css/accounts_auth.css`, `accounts/templates/auth/*`, `accounts/templates/emails/*`, `accounts/tests/test_auth_and_otp.py`, `accounts/tests/test_oauth_pkce_linking.py`.
- **Database Changes:** Uses `acc_user`, `acc_oauth_identity`, `acc_password_reset_otp`, `acc_audit_log`.
- **Security Requirements:** Generic non-enumerating errors, CSRF everywhere, Redis-backed rate limits in production, PKCE `S256`, no plain SHA-256 on OTPs, no raw tokens logged.
- **Automated Tests:** `accounts/tests/test_auth_and_otp.py` + `accounts/tests/test_oauth_pkce_linking.py`.
- **Acceptance Criteria & Exit Gate:** All 4 login methods, OTP lockout/cooldown, `token_version` global revocation, and PKCE/OAuth conflict tests pass.
- **Rollback:** Disable `acc_auth` routes or stop Accounts service; zero CRM auth impact.

### Phase 4 — Standalone Business Creation, Invitations, Rejoin Lifecycle & Business Switcher *(Merged on `main` @ `be8fdec`, hardened in Phase 4.1 — See [PHASE_4_IMPLEMENTATION_REPORT.md](./PHASE_4_IMPLEMENTATION_REPORT.md))*
- **Objective:** Implement `accounts_only` organization creation (`ADR-011`, `ADR-012`), full team invitation/rejoin/last-owner workflows (`ADR-003`, `ADR-007`), Phase 4.1 Designated Owner recovery & delivery tracking, and the interactive Business Switcher (`ADR-010`).
- **Scope:** Standalone org + `acc_org_workspace` creation (Self Owner vs Designated Owner `pending_owner`), invitation lifecycle (`SHA-256`, `pending_slot_sentinel`, single-use `FOR UPDATE` accept, revoke, reissue/retry on delivery failure or expiry, Admin email-swap block, rejoin preserving history via `active_slot_sentinel`, suspended member rejection), last-owner `FOR UPDATE` lock & Owner promotion before leave, session-only Business Switcher (`POST` + CSRF).
- **Dependencies:** Phase 3 complete.
- **Files Created / Updated:** `model.py` (`AccInvitation` delivery columns), `accounts/migrations/versions/c4d5e6f7a8b9_add_acc_invitation_delivery_tracking.py`, `accounts/security/db_guard.py`, `accounts/organizations/*`, `accounts/memberships/*`, `accounts/dashboard/*`, `accounts/app.py`, `accounts/config.py`, `accounts/utils/email.py`, `accounts/static/css/accounts_portal.css`, `accounts/templates/base.html`, `accounts/templates/organizations/*`, `accounts/templates/memberships/*`, `accounts/templates/dashboard/*`, `accounts/templates/emails/team_invitation.*`, `accounts/tests/test_membership_lifecycle.py`.
- **Database Changes:** Uses Phase 1/1.2 schema plus Phase 4.1 Accounts-only revision `c4d5e6f7a8b9` (`acc_invitation.delivery_status`, `last_delivery_attempt_at`, `delivery_error` on `acc_alembic_version`). Zero CRM schema changes; zero CRM DB inserts.
- **Security Requirements:** Zero CRM DB inserts on `accounts_only` flow; `admin` blocked from `owner` role; `accounts_session` switch only.
- **Automated Tests:** `accounts/tests/test_membership_lifecycle.py` + existing Phase 1–3, migration isolation & CRM suites.
- **Acceptance Criteria & Exit Gate:** Multi-org concurrent tab switch test passes with zero CRM DB writes; duplicate active/suspended invites blocked; removed users rejoin with preserved history.
- **Rollback:** Disable blueprint routes cleanly without touching CRM.

### Phase 5 — CRM Organization Activation Integration (Path A & Path B) *(Pushed on `main` @ `a10223c` + targeted lifecycle/policy hardening — See [PHASE_5_IMPLEMENTATION_REPORT.md](./PHASE_5_IMPLEMENTATION_REPORT.md))*
- **Objective:** Connect CRM Organizations safely into Accounts (`ADR-004`, `ADR-006`) without `unique_code` hijacking.
- **Scope:**
  - *CRM side (minimal additive hook):* Signed Path A handoff redirect + Path B approval/rejection queue in [routes/org.py](file:///e:/projects/CRM%20GlassEntials/routes/org.py) (`config.py`: `CRM_ACCOUNTS_HANDOFF_SECRET`, `ACCOUNTS_PUBLIC_BASE_URL`, `templates/org/settings.html`). Admin-initiation authorization uses CRM `OrganizationMember(role in {owner, admin}, status='active')` (`OQ-PO-001` remains open/configurable for final PO sign-off).
  - *Accounts side:* Path A verifier (`CRM_ACCOUNTS_HANDOFF_SECRET` + `CRM_ACCOUNTS_HANDOFF_SECRET_PREVIOUS` dual-key rotation, `exp <= 120s`, atomic `acc_handoff_nonce` `jti` single-use consumption, live CRM Admin/Org check, all 5 identity resolution cases, idempotent Admin re-entry, `409` duplicate block); Path B exact `unique_code` request (`/activation/request`, anti-enumeration, rate-limited) + Admin approval handoff (`/activation/approve-handoff`) + self/designated Owner designation + `fulfilled_at` non-owner activation upon Owner acceptance; CRM identity unlink (`crm_user_id` self w/ re-auth & Admin RBAC); pre-suspension `crm_sync_enabled` snapshot preservation across CRM suspend/restore cycles (`crm_sync_pre_suspend_enabled`); authenticated-request-boundary enforcement of configurable `OQ-PO-008` (`ACCOUNTS_CRM_USER_DEACTIVATION_POLICY="alert_only"` default / `"suspend_crm_memberships"` with bounded `ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS=30` active-only cache, `0..300s`, fail-closed lookup) and `OQ-PO-002` (`ACCOUNTS_CRM_ORG_SUSPENSION_POLICY="pause_sync_allow_readonly"` default / `"pause_sync_lock_non_owners"`, zero deletion of `acc_*` records, Owners retain recovery access).
- **Dependencies:** Phase 4.1 complete; **`OQ-PO-001`**, **`OQ-PO-002`**, **`OQ-PO-008`** remain unapproved (implemented via safe fail-closed configurable defaults awaiting Product Owner sign-off).
- **Files Created / Touched:** `accounts/activation/*`, `accounts/templates/activation/*`, `accounts/templates/emails/activation_notice.*`, updates to `accounts/repositories/crm_reader.py`, `accounts/memberships/services.py`, `accounts/memberships/routes.py`, `accounts/auth/routes.py`, `accounts/dashboard/routes.py`, `accounts/security/decorators.py`, `accounts/security/permissions.py`, `accounts/config.py`, `accounts/app.py`, `accounts/utils/email.py`, and minimal CRM hooks in `config.py`, `utils/accounts_handoff.py`, `routes/org.py`, `templates/org/settings.html`.
- **Database Changes:** Additive isolated Accounts migrations `d5e6f7a8b9c0_add_acc_activation_request_fulfilled_at.py` (`acc_activation_request.fulfilled_at`) and `e6f7a8b9c0d1_add_acc_ws_pre_suspend_sync.py` (`acc_org_workspace.crm_sync_pre_suspend_enabled`) on `acc_alembic_version`. Zero CRM schema changes!
- **Security Requirements:** Replay rejected (`403`), cross-link conflict rejected (`409`), unlinked email requires explicit confirmation, exact code lookup rate-limited, concurrent Path A/B activations serialized cleanly via unique constraints and conditional `UPDATE ... WHERE` guards, unsupported suspension/deactivation policies fail closed.
- **Automated Tests:** `accounts/tests/test_org_activation.py` + `accounts/tests/test_config.py` + `accounts/tests/test_migrations_isolation.py` + MySQL 8.0.42 validation in `accounts/tests/test_mysql_validation.py` + existing CRM org/settings tests (`tests/test_whatsmarketing_integration.py`).
- **Acceptance Criteria & Exit Gate:** All Path A 5 identity cases, replay protection, Path B anti-hijack, sync manual-disable preservation, authorization-boundary policy enforcement, MySQL 8.0.42 concurrency validation, and CRM regression tests pass.
- **Rollback:** Remove `CRM_ACCOUNTS_HANDOFF_SECRET` / CRM org button; downgrade `e6f7a8b9c0d1` -> `c4d5e6f7a8b9` on `acc_alembic_version`; existing CRM org settings work identically.

### Phase 6 — Organization & Team Management Completion *(Implemented on `main` — See [PHASE_6_IMPLEMENTATION_REPORT.md](./PHASE_6_IMPLEMENTATION_REPORT.md))*
- **Objective:** Complete and harden Organization & Team Management across standalone (`accounts_only`) and CRM-linked (`crm_linked`) workspaces, delivering explicit Owner transfer, organization profile/address completeness, explicit confirmation controls, and full invitation lifecycle visibility while keeping unresolved Product Owner policies (`Proposed ADR-013`, `OQ-PO-004`) strictly non-approved.
- **Scope:**
  - *Organization Profile & Settings:* Added nullable `address` column on `acc_organization` via isolated migration `f7a8b9c0d1e2`, validated `state_code` and `address` metadata in business creation and Settings, displayed read-only workspace/CRM summary metrics, and enforced `SELECT ... FOR UPDATE` row locking + active-workspace status guard on settings updates.
  - *Owner Governance & Safe Archival:* Implemented atomic `transfer_ownership()` (`POST /organizations/transfer-ownership`) strictly restricted to active Owners (`403` + `rbac.denied` for Admins/non-Owners), requiring explicit confirmation (`confirm_ack` + workspace `acc_code`), canonical lock ordering (`acc_organization` -> `acc_org_member` `id ASC`), active/verified recipient validation, mandatory `>= 1` active Owner invariant check prior to commit, immutable `org.owner_transferred` audit logging, and security notice emails to both parties. Hardened `archive_organization()` with Owner-only lock validation, explicit `acc_code` + checkbox confirmation, and automatic revocation of open pending invitations on archive.
  - *Team & Invitation Lifecycle:* Extended `list_organization_team_view()` and `team.html` to track Pending, Accepted, Expired, and Revoked invitations, hardened `revoke_invitation()` with canonical `FOR UPDATE` locking and actor revalidation, and added CSP-safe (`script-src 'self'`) progressive confirmation prompts (`accounts/static/js/accounts_portal.js`) + responsive styling (`accounts_portal.css`).
- **Dependencies:** Phases 4, 4.1, and 5 complete; unresolved PO items (`OQ-PO-003` / `Proposed ADR-013`, `OQ-PO-004`) remain explicitly unapproved.
- **Files Created / Updated:** `model.py`, `accounts/migrations/versions/f7a8b9c0d1e2_add_acc_org_address.py`, `accounts/organizations/services.py`, `accounts/organizations/routes.py`, `accounts/memberships/services.py`, `accounts/templates/base.html`, `accounts/templates/organizations/create.html`, `accounts/templates/organizations/settings.html`, `accounts/templates/memberships/team.html`, `accounts/templates/dashboard/index.html`, `accounts/static/css/accounts_portal.css`, `accounts/static/js/accounts_portal.js`, `accounts/tests/test_migrations_isolation.py`, `accounts/tests/test_org_team_phase6.py`, `accounts/tests/test_mysql_validation.py`.
- **Database Changes:** Additive isolated Accounts migration `f7a8b9c0d1e2_add_acc_org_address.py` (`acc_organization.address VARCHAR(500) NULL` on `acc_alembic_version`). Zero CRM schema changes.
- **Security Requirements:** Server-side Owner-only checks + fail-closed `403`, canonical `FOR UPDATE` lock order, zero privilege escalation for Admins/self, CSP `script-src 'self'` compliance, zero raw token/secret logging, and immutable audit entries (`org.owner_transferred`, `org.archived`, `org.settings_updated`, `rbac.denied`).
- **Automated Tests:** `accounts/tests/test_org_team_phase6.py` + `test_membership_lifecycle.py` + `test_business_switcher_rbac.py` + `test_migrations_isolation.py` + `test_mysql_validation.py`.
- **Acceptance Criteria & Exit Gate:** Owner transfer (sole/co-owner handover, confirmation, Admin/self blocks, MySQL/concurrent races), archive confirmation, address validation, full invitation tracking, and all prior Accounts + CRM regression suites pass.
- **Rollback:** Downgrade `f7a8b9c0d1e2` -> `e6f7a8b9c0d1` on `acc_alembic_version`; revert `/organizations/transfer-ownership` and confirmation UI changes cleanly without affecting CRM.

### Phase 7 — Commercial Subscriptions (`Proposed ADR-013`), Fiscal Years & Chart of Accounts
- **Objective:** Implement approved subscription schema (`OQ-PO-003`) and core fiscal/COA setup.
- **Scope:** Add `acc_plan`, `acc_subscription`, `acc_fiscal_year`, `acc_accounting_period` (`open`/`closed`/`locked`), `acc_account_group`, `acc_ledger_account`, Indian SME COA template, and RBAC period controls (`fiscal_year.manage`, `period.view`/`close`/`lock`/`unlock`/`reopen`). **`Proposed ADR-013` and `OQ-PO-003`/`OQ-PO-004` remain unapproved until explicit Product Owner sign-off.**
- **Dependencies:** Phase 6 complete + **`OQ-PO-003`** & **`OQ-PO-004`** sign-off.
- **Database Changes:** Additive `accounts/migrations/` revision (`acc_plan`, `acc_subscription`, `acc_fiscal_year`, `acc_accounting_period`, `acc_account_group`, `acc_ledger_account`).
- **Automated Tests:** Period overlap rejection, period transition state-machine, COA tenant isolation, and subscription entitlement checks.
- **Exit Gate:** Alembic migration + period/COA/subscription tests green.
- **Rollback:** Downgrade Phase 7 `acc_alembic_version` revision cleanly.

### Phase 8 — Double-Entry Vouchers, Immutable Journals & Financial Reporting
- **Objective:** Implement high-integrity voucher posting (`DECIMAL(14,2)`), immutable journals, counter-reversals, and statutory financial statements (`Section 5.D`).
- **Scope:** `acc_voucher_sequence`, `acc_voucher`, `acc_journal_entry`, `acc_journal_line`; Trial Balance, P&L, Balance Sheet, Party Ledgers.
- **Dependencies:** Phase 7 complete.
- **Database Changes:** Additive `accounts/migrations/` revision for voucher/journal tables with `DECIMAL(14,2)` and `CHECK` constraints.
- **Security & Integrity Requirements:** `SELECT ... FOR UPDATE` on voucher + sequence + period; strict `SUM(debit) == SUM(credit) > 0`; zero edits/deletes on posted entries; idempotency keys; `acc_audit_log` tracking.
- **Automated Tests:** `test_accounting_integrity.py` (concurrent posting, decimal rounding precision, locked period block, reversal balance check, idempotent retry).
- **Exit Gate:** Zero ledger imbalance across concurrent/precision suites.
- **Rollback:** Feature flag / downgrade Phase 8 `acc_` revision prior to go-live.

### Phase 9 — Read-Only CRM Financial Views & One-Way Sync (`acc_crm_sync_ledger`)
- **Objective:** Surface CRM customer/vendor/order/invoice/payment/expense records safely inside Accounts and import them idempotently into `acc_journal_entry` without mutating CRM.
- **Scope:** `accounts/accounting/crm_sync.py`, `acc_crm_sync_ledger`, normalized `DECIMAL(14,2)` conversion from legacy CRM `Float` amounts, CRM suspension/archival pause integration (`OQ-PO-002`).
- **Dependencies:** Phases 5, 6 & 8 complete + **`OQ-PO-002`** finalized.
- **Database Changes:** Additive `acc_crm_sync_ledger` table.
- **Security & Integrity Requirements:** `CRMReaderRepository` only; 5-layer write guard verifies 0 CRM mutations; atomic rollback on failed sync; sync stops immediately when CRM tenant is `SUSPENDED`/`ARCHIVED`.
- **Automated Tests:** `test_crm_sync_and_accounting.py` (idempotent repeat sync, partial failure rollback & retry, CRM suspension pause without deleting ledgers).
- **Exit Gate:** Sync idempotency & CRM suspension preservation tests pass.
- **Rollback:** Disable `crm_sync_enabled` per workspace; existing synced entries remain balanced/auditable.

### Phase 10 — End-to-End Staging MySQL Validation, Security Audit & Production Rollout
- **Objective:** Validate full multi-service deployment (`crm.service` `:8000` + `accounts.service` `:8002`) against a disposable MySQL 8.0 clone, complete security penetration checks, and deploy safely to production.
- **Scope:** Full VPS preflight (`OQ-INF-001..005`), OAuth/SMTP/Redis verification (`OQ-PO-005`, `007`), load/concurrency validation, systemd + Nginx + TLS rollout (`accounts.glassentials.in`).
- **Dependencies:** Phases 1–9 + **all Critical/High `OQ-INF-*` and `OQ-PO-*` closed**.
- **Automated Tests & Security Sign-Off:** Re-run entire Accounts suite + entire CRM regression suite on MySQL 8.0 staging DB + migration `upgrade`/`downgrade`/`upgrade` smoke test.
- **Production Rollout Sequence:**
  1. Re-run read-only VPS `ss -tlnp` (`8002` free) & MySQL `crm_db` backup (`mysqldump`).
  2. Provision `ACCOUNTS_UPLOAD_FOLDER` & production secrets (`ACCOUNTS_SECRET_KEY`, `ACCOUNTS_OTP_HMAC_SECRET`, `CRM_ACCOUNTS_HANDOFF_SECRET`).
  3. Run `alembic -c accounts/migrations/alembic.ini upgrade head`; verify `acc_alembic_version` and intact CRM `alembic_version`.
  4. Start `accounts.service` (`127.0.0.1:8002`) -> probe `http://127.0.0.1:8002/health` -> enable `accounts.glassentials.in` Nginx vhost + TLS (`nginx -t` -> reload).
  5. Enable minimal CRM Path A/B config/hooks (`CRM_ACCOUNTS_HANDOFF_SECRET`) and run post-deploy smoke tests across `glassentials.in` and `accounts.glassentials.in`.
- **Rollback:** `systemctl stop accounts.service` + remove `accounts` Nginx vhost + `nginx -t` + reload; downgrade only `acc_alembic_version` revisions if pre-launch schema rollback needed. Production CRM on port `8000` remains completely untouched.
