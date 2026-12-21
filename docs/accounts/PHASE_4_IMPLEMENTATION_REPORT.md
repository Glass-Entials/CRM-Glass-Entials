# GlassEntials Accounts — Phase 4 Implementation Report (Business Creation, Invitations, Membership Lifecycle & Switcher)

**Date:** 2026-12-16

**Branch:** `main` (Phase 4 merged at `be8fdec`, followed by Phase 4.1 Designated Owner Recovery & Invitation Delivery Hardening uncommitted locally for review)

**Scope:** Implementation of Accounts Phase 4 (`docs/accounts/IMPLEMENTATION_PLAN.md`, `ARCHITECTURE.md`, `RBAC_MATRIX.md`). Phase 5 CRM activation (Path A/B) and CRM modules were **NOT** modified.

---

## 1. Files Created & Modified

### Created Files
1. [`accounts/organizations/__init__.py`](../../accounts/organizations/__init__.py), [`services.py`](../../accounts/organizations/services.py), & [`routes.py`](../../accounts/organizations/routes.py) — Onboarding Hub (`/onboarding`), standalone `accounts_only` business creation (`/organizations/create`) supporting Self-Owner (`active`) and Designated-Owner (`pending_owner`), Business Picker (`/organizations/select`), session-only Business Switcher (`POST /organizations/switch`), Workspace Settings (`/organizations/settings`), and Owner-only Org Archive (`POST /organizations/archive`).
2. [`accounts/memberships/__init__.py`](../../accounts/memberships/__init__.py), [`services.py`](../../accounts/memberships/services.py), & [`routes.py`](../../accounts/memberships/routes.py) — Team management (`/memberships/`), single-use SHA-256 expiring invitations (`POST /memberships/invite`, `POST /memberships/invitations/<id>/revoke`), new-user & authenticated-user invitation acceptance (`/invitations/<token>`, `POST /memberships/invitations/<id>/accept-direct`), role transitions (`/memberships/<id>/role`), suspend/reactivate/remove (`/suspend`, `/reactivate`, `/remove`), voluntary self-leave (`/memberships/leave`), and `SELECT ... FOR UPDATE` Last-Owner + history-preserving rejoin protection.
3. [`accounts/dashboard/__init__.py`](../../accounts/dashboard/__init__.py) & [`routes.py`](../../accounts/dashboard/routes.py) — Tenant-scoped `/dashboard` view (`@acc_login_required`, `@require_active_org`, `@require_acc_permissions("dashboard.view")`).
4. [`accounts/static/css/accounts_portal.css`](../../accounts/static/css/accounts_portal.css) — Enterprise SaaS workspace & Switcher styling matching CRM Lead / Phase 3 Accounts design language (`Inter`, `Playfair Display`, `#f8fafc` background, `#0f172a` text, `#64748b` muted text, `#1d4ed8` primary actions, `#e2e8f0` card borders, zero inline styles/scripts).
5. Workspace & Team UI Templates:
   - [`accounts/templates/base.html`](../../accounts/templates/base.html) (shared header + Business Switcher panel)
   - `accounts/templates/organizations/` (`onboarding.html`, `create.html`, `select.html`, `settings.html`)
   - `accounts/templates/memberships/` (`team.html`, `accept_invitation.html`)
   - `accounts/templates/dashboard/index.html`
   - `accounts/templates/emails/team_invitation.{html,txt}`
6. [`accounts/tests/test_membership_lifecycle.py`](../../accounts/tests/test_membership_lifecycle.py) — End-to-end Phase 4 integration test suite.
7. [`docs/accounts/PHASE_4_IMPLEMENTATION_REPORT.md`](./PHASE_4_IMPLEMENTATION_REPORT.md) — This report.

### Modified Files
8. [`accounts/app.py`](../../accounts/app.py) — Registered `acc_org_bp`, `acc_member_bp`, `acc_dash_bp`, injected Switcher & RBAC template context, and updated `/` authenticated index redirect to `acc_dash.home`.
9. [`accounts/config.py`](../../accounts/config.py) — Added `ACCOUNTS_INVITE_TTL_HOURS` (`72`) and `ACCOUNTS_OWNER_INVITE_TTL_HOURS` (`168`).
10. [`accounts/utils/email.py`](../../accounts/utils/email.py) — Added `send_invitation_email()`.
11. [`accounts/static/css/accounts_auth.css`](../../accounts/static/css/accounts_auth.css) & [`accounts/templates/auth/account.html`](../../accounts/templates/auth/account.html) — Added workspace navigation links without inline CSS.
12. [`docs/accounts/IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md) — Updated Phase 4 and Phase 4.1 implementation status.

### Phase 4.1 Additions & Modifications (`be8fdec` → local working tree)
13. [`model.py`](../../model.py) (`AccInvitation`) & [`accounts/migrations/versions/c4d5e6f7a8b9_add_acc_invitation_delivery_tracking.py`](../../accounts/migrations/versions/c4d5e6f7a8b9_add_acc_invitation_delivery_tracking.py) — Added `delivery_status`, `last_delivery_attempt_at`, and `delivery_error` to `acc_invitation` (`acc_alembic_version` `b2c3d4e5f6a7` → `c4d5e6f7a8b9`, zero CRM impact).
14. [`accounts/security/db_guard.py`](../../accounts/security/db_guard.py) — Included `AlterTable.table_name` in DDL object resolution so additive `op.add_column`/`op.drop_column` migrations on `acc_*` pass while non-`acc_*` CRM DDL and runtime `acc_audit_log` DDL remain blocked; added `is_concurrent_db_conflict()` covering `IntegrityError`, MySQL deadlocks/lock-wait timeouts (`1213`/`1205`/`1020`), and SQLite lock conflicts.
15. [`accounts/organizations/services.py`](../../accounts/organizations/services.py) & [`routes.py`](../../accounts/organizations/routes.py) & [`accounts/templates/organizations/select.html`](../../accounts/templates/organizations/select.html) — Added Designated Owner invitation inspection (`GET /organizations/<org_id>/owner-invitation` + recovery card on `/organizations/select`) and recovery reissue (`POST /organizations/<org_id>/recover-owner-invite`) strictly for active `ADMIN`/`OWNER` members of `PENDING_OWNER` orgs; standardized canonical lock order (`AccOrganization` → `AccOrgMember` → `AccInvitation` in deterministic `id` order), locked & revalidated actor `AccOrgMember`/`AccUser` rows inside `_authorize_pending_owner_recovery(for_update=True)`, used atomic conditional `UPDATE ... WHERE` guards + `409` deadlock rollback handling, preserved exact original designated Owner email (blocking Admin email swap `403` + `rbac.denied`), revoked prior pending invitations, and persisted delivery status.
16. [`accounts/memberships/services.py`](../../accounts/memberships/services.py) & [`routes.py`](../../accounts/memberships/routes.py) & [`accounts/templates/memberships/team.html`](../../accounts/templates/memberships/team.html) — Persisted delivery outcomes (`sent` / `failed`), added `reissue_member_invitation()` (`POST /memberships/invitations/<invite_id>/reissue`), standardized canonical `AccOrganization` → `AccOrgMember` → `AccInvitation` (`id ASC`) lock order and atomic conditional `UPDATE ... WHERE` state guards with `409` deadlock rollback across `reissue_member_invitation()` and `accept_invitation_existing_user()`, surfaced expired & failed invitations in Team UI, guarded `accept_invitation_existing_user()` against duplicate active `OWNER` activation (`409`), and wrapped duplicate registration `IntegrityError` cleanly.
17. [`accounts/tests/test_membership_lifecycle.py`](../../accounts/tests/test_membership_lifecycle.py), [`test_migrations_isolation.py`](../../accounts/tests/test_migrations_isolation.py), & [`test_mysql_validation.py`](../../accounts/tests/test_mysql_validation.py) — Updated migration target assertions to `c4d5e6f7a8b9` and added `test_06_designated_owner_recovery_delivery_failure_and_security`, `test_07_team_invitation_delivery_failure_reissue_and_concurrent_guards`, `test_08_lock_ordering_deadlock_409_and_single_use_race`, and `test_09_recovery_authorization_race_demotion_suspension_and_removal`.

---

## 2. Schema & Migration Report

- **Phase 4 Baseline:** Zero new migrations beyond `b2c3d4e5f6a7`.
- **Phase 4.1 Migration:** Added isolated Accounts revision `c4d5e6f7a8b9_add_acc_invitation_delivery_tracking.py` (`b2c3d4e5f6a7` → `c4d5e6f7a8b9` on `acc_alembic_version`) adding `delivery_status`, `last_delivery_attempt_at`, and `delivery_error` exclusively to `acc_invitation`.
- **Migration Isolation Verified:** `accounts/tests/test_migrations_isolation.py` verified zero bidirectional schema drift between root `model.py` and Accounts/CRM Alembic environments, clean `upgrade`/`downgrade`/`upgrade` under `accounts_migration_ddl_context()`, and zero CRM table mutations.

---

## 3. Security & Architecture Invariants Implemented

1. **Atomic Business Creation & Pending-Owner Lock:** `create_standalone_business()` sets `origin = accounts_only` and `crm_organization_id = NULL` (zero CRM DB inserts), generates unique `acc_code` and collision-safe `slug` (returning `409` on explicit duplicate slug), and commits `AccOrganization` + `AccOrgWorkspace` + `AccOrgMember` (plus `AccInvitation(DESIGNATED_OWNER)` if designating another Owner) atomically. Designated-owner workspaces remain `PENDING_OWNER` (`403` blocked) until the invited Owner accepts. Delivery failures persist `delivery_status='failed'` + `member.invite_delivery_failed` audit event rather than misreporting mail as sent.
2. **Cryptographic Single-Use Invitations & Owner Recovery:** Tokens are `secrets.token_urlsafe(32)`, stored strictly as SHA-256 `token_hash` (never plaintext in DB, UI responses, errors, or audit logs), enforced single-use and unexpired under `with_for_update()` locking, reject email mismatches (`403`), block replay (`410`), reject suspended members from using invites to reinstate access (`403`), block `ADMIN` attempts to swap the designated Owner email (`403` + `rbac.denied`), revoke prior pending invitations atomically before issuing replacements, and block duplicate active `OWNER` creation (`409`).
3. **RBAC, Cross-Tenant IDOR, History Rejoin & Last-Owner Guard:** All team & recovery actions check Phase 2 RBAC permissions + `can_manage_member_target()` (blocking Admins from Owner invitations/reissues/modifications and blocking self-modifications), scope queries strictly by organization membership, insert fresh active rows on rejoin preserving historical `removed` rows via `active_slot_sentinel`, and lock active Owner rows (`_count_locked_active_owners`) to prevent the sole Owner from leaving, suspending, or demoting themselves.
4. **Session-Only Switcher:** `POST /organizations/switch` requires CSRF + server-side verification of `ACTIVE` membership and `ACTIVE` organization + `org.switch` permission, updating strictly `session["active_acc_org_id"]` with zero DB updates to `AccUser` or CRM.

---

## 4. Verification Commands & Observed Results

| Check | Command | Outcome | Scope / Notes |
|---|---|---|---|
| **Syntax Compilation** | `python -m py_compile model.py accounts/security/db_guard.py accounts/organizations/services.py accounts/organizations/routes.py accounts/memberships/services.py accounts/memberships/routes.py accounts/migrations/versions/c4d5e6f7a8b9_add_acc_invitation_delivery_tracking.py accounts/tests/test_membership_lifecycle.py accounts/tests/test_migrations_isolation.py accounts/tests/test_mysql_validation.py` | **Passed (`exit 0`)** | All modified Phase 4.1 modules, migration, & tests compile cleanly. |
| **Isolated MySQL 8.0.42 Validation** | `python "...\scratch\run_mysql80_validation.py"` (`pytest -v -s -p no:cacheprovider accounts/tests/test_mysql_validation.py`) | **2 passed** (`InnoDB`, `utf8mb4`, `ROW_FORMAT=DYNAMIC`, `50s`) | Executed against ephemeral MySQL `8.0.42` (`127.0.0.1:33079`, disposable `acc_phase1_test` schema, deleted cleanly after shutdown): verified full `a1b2c3d4e5f6 -> b2c3d4e5f6a7 -> c4d5e6f7a8b9` upgrade/downgrade/upgrade, legacy `acc_invitation` backfill default (`delivery_status='pending'`), `CRMWriteForbiddenError` protection on `organization`, concurrent Admin demotion rejection (`403`), and live 2-thread InnoDB `FOR UPDATE` race between `reissue_designated_owner_invitation()` and `accept_invitation_existing_user()`. |
| **Complete Accounts + CRM Safe Regressions** | `python -m pytest -v -p no:cacheprovider accounts/tests/ tests/test_saas_csrf_security.py tests/test_oms_phase1_models.py` | **80 passed, 1 skipped** (`269.39s`) | Breakdown: **67 passed** across `accounts/tests/` (`test_app_factory.py` [4], `test_auth_and_otp.py` [6], `test_business_switcher_rbac.py` [7], `test_config.py` [13], `test_crm_readonly_guard.py` [7], `test_membership_lifecycle.py` [9, including Phase 4.1 recovery + concurrency/auth-race suites], `test_migrations_isolation.py` [4], `test_models.py` [11], `test_oauth_pkce_linking.py` [6]); **5 passed** in `tests/test_saas_csrf_security.py`; **8 passed** in `tests/test_oms_phase1_models.py`. **1 skipped** when run without `ACCOUNTS_TEST_MYSQL_URL` (`test_mysql_validation.py`, which passed **2/2** in the dedicated MySQL 8.0.42 run above). |

---

## 5. Remaining Scope & Next Steps

- **Deferred / Not Part of Phase 4 / 4.1 Scope:** Business logo file upload/serving (`OQ-PO-009` optional future enhancement) and Phase 5 CRM Organization Activation (Path A & Path B).
- **Approval Gate:** Phase 4.1 changes are verified locally on `main` (`be8fdec`) and **NOT committed or pushed** pending user review/approval.
