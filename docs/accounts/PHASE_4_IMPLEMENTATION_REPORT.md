# GlassEntials Accounts — Phase 4 Implementation Report (Business Creation, Invitations, Membership Lifecycle & Switcher)

**Date:** 2026-12-16

**Branch:** `feat/accounts-phase4-business-memberships` (branched cleanly from `main` @ `19d139cc813a86e26668e63240a4611cbb8c869f`, committed locally awaiting review; not pushed or merged)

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
12. [`docs/accounts/IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md) — Updated Phase 4 implementation status.

---

## 2. Schema & Migration Report

- **New Migrations Required:** **None.** Root [model.py](../../model.py) and existing Accounts Alembic revisions (`a1b2c3d4e5f6` → `b2c3d4e5f6a7` on `acc_alembic_version`) already provision `acc_organization`, `acc_org_workspace`, `acc_org_member` (`active_slot_sentinel`), `acc_invitation` (`pending_slot_sentinel`), and `acc_audit_log`.
- **Migration Isolation Verified:** `accounts/tests/test_migrations_isolation.py` verified zero bidirectional schema drift between root `model.py` and Accounts/CRM Alembic environments, clean `upgrade`/`downgrade`/`upgrade` under `accounts_migration_ddl_context()`, and zero CRM table mutations.

---

## 3. Security & Architecture Invariants Implemented

1. **Atomic Business Creation & Pending-Owner Lock:** `create_standalone_business()` sets `origin = accounts_only` and `crm_organization_id = NULL` (zero CRM DB inserts), generates unique `acc_code` and collision-safe `slug` (returning `409` on explicit duplicate slug), and commits `AccOrganization` + `AccOrgWorkspace` + `AccOrgMember` (plus `AccInvitation(DESIGNATED_OWNER)` if designating another Owner) atomically. Designated-owner workspaces remain `PENDING_OWNER` (`403` blocked) until the invited Owner accepts.
2. **Cryptographic Single-Use Invitations:** Tokens are `secrets.token_urlsafe(32)`, stored strictly as SHA-256 `token_hash` (never plaintext in DB or audit logs), enforced single-use and unexpired under `with_for_update()` locking, reject email mismatches (`403`), block replay (`410`), reject suspended members from using invites to reinstate access (`403`), and auto-revoke expired pending rows cleanly before re-inviting.
3. **RBAC, Cross-Tenant IDOR, History Rejoin & Last-Owner Guard:** All team actions check Phase 2 RBAC permissions + `can_manage_member_target()` (blocking Admins from Owner invitations/modifications and blocking self-modifications), scope queries strictly by `acc_organization_id == g.active_acc_org.id`, insert fresh active rows on rejoin preserving historical `removed` rows via `active_slot_sentinel`, and lock active Owner rows (`_count_locked_active_owners`) to prevent the sole Owner from leaving, suspending, or demoting themselves.
4. **Session-Only Switcher:** `POST /organizations/switch` requires CSRF + server-side verification of `ACTIVE` membership and `ACTIVE` organization + `org.switch` permission, updating strictly `session["active_acc_org_id"]` with zero DB updates to `AccUser` or CRM.

---

## 4. Verification Commands & Observed Results

| Check | Command | Outcome | Scope / Notes |
|---|---|---|---|
| **Syntax Compilation** | `python -m py_compile accounts/app.py accounts/config.py accounts/utils/email.py accounts/organizations/*.py accounts/memberships/*.py accounts/dashboard/*.py accounts/tests/test_membership_lifecycle.py` | **Passed (`exit 0`)** | All Phase 4 modules & test suite compile cleanly. |
| **Complete Accounts + CRM Safe Regressions** | `python -m pytest -v -p no:cacheprovider accounts/tests/ tests/test_saas_csrf_security.py tests/test_oms_phase1_models.py` | **76 passed, 1 skipped** (`394.31s`) | Breakdown: **63 passed** across `accounts/tests/` (`test_app_factory.py` [4], `test_auth_and_otp.py` [6], `test_business_switcher_rbac.py` [7], `test_config.py` [13], `test_crm_readonly_guard.py` [7], `test_membership_lifecycle.py` [5], `test_migrations_isolation.py` [4], `test_models.py` [11], `test_oauth_pkce_linking.py` [6]); **5 passed** in `tests/test_saas_csrf_security.py`; **8 passed** in `tests/test_oms_phase1_models.py`. **1 skipped:** `accounts/tests/test_mysql_validation.py` (requires `ACCOUNTS_TEST_MYSQL_URL` & `ACCOUNTS_ALLOW_DESTRUCTIVE_MYSQL_TEST=1`). |

---

## 5. Remaining Scope & Next Steps

- **Deferred / Not Part of Phase 4 Minimum Scope:** Business logo file upload/serving (`OQ-PO-009` optional future enhancement) and Phase 5 CRM Organization Activation (Path A & Path B).
- **Approval Gate:** Branch `feat/accounts-phase4-business-memberships` is committed locally and **NOT pushed or merged** pending review.
