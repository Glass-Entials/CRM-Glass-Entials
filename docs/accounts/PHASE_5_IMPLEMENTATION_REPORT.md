# GlassEntials Accounts — Phase 5 Implementation Report (CRM Organization Activation: Path A + Path B)

**Date:** 2026-12-21
**Branch:** `main` (Phase 5 initial implementation pushed at commit `a10223ce75c136151b3ef65145cf687e045fbe19`, followed by targeted lifecycle & access-policy hardening fixes below)
**Scope:** Complete Phase 5 CRM <-> Accounts Organization Activation (Path A direct Admin activation, Path B exact-code request + CRM Admin approval queue, CRM identity linking/unlinking, CRM sync preservation, authorization-boundary suspension/deactivation policy enforcement, isolated migrations `d5e6f7a8b9c0` & `e6f7a8b9c0d1`, unit/security/CRM/MySQL validation, and documentation updates). Zero production deployment or production migration run.

---

## 1. Files Created & Modified

### Created Files
1. [`utils/accounts_handoff.py`](../../utils/accounts_handoff.py) — Pure-stdlib HMAC-SHA256 signed handoff generator `sign_crm_accounts_handoff()` (`iss="glassentials-crm"`, `aud="glassentials-accounts"`, `handoff_type in {path_a_activate, path_b_approve}`, `ttl_seconds <= 120`, minimum 32-byte `CRM_ACCOUNTS_HANDOFF_SECRET`).
2. `accounts/activation/`:
   - [`__init__.py`](../../accounts/activation/__init__.py) — `acc_activation_bp` blueprint.
   - [`handoff.py`](../../accounts/activation/handoff.py) — `verify_and_consume_handoff()` enforcing signature verification (primary secret + `CRM_ACCOUNTS_HANDOFF_SECRET_PREVIOUS` rotation fallback), strict `120s` TTL (`exp <= iat + 120`), and atomic single-use `jti` insertion into `acc_handoff_nonce` (`uq_acc_handoff_jti`).
   - [`services.py`](../../accounts/activation/services.py) — Path A handoff orchestrator (`process_path_a_handoff`), all 5 identity resolution cases (`_resolve_crm_identity`), re-auth linking (`complete_pending_activation_link`), Path B request submission/listing/cancellation (`submit_activation_request`, `list_user_activation_requests`, `cancel_activation_request`), Path B CRM Admin approval orchestrator (`process_path_b_approval_handoff`), self/Admin CRM unlink (`unlink_own_crm_identity`, `admin_unlink_member_crm_identity`), and policy evaluators (`evaluate_crm_user_deactivation`, `sync_crm_org_lifecycle_state`).
   - [`routes.py`](../../accounts/activation/routes.py) — Blueprint routes `/activation/handoff`, `/activation/approve-handoff`, `/activation/link-confirm`, `/activation/link-send-otp`, `/activation/request`, and `/activation/requests/<int:req_id>/cancel` with CSRF protection and rate limiting (`ACCOUNTS_RL_LOGIN`, `ACCOUNTS_RL_OTP_REQUEST`, `ACCOUNTS_RL_ORG_CODE_LOOKUP`, `ACCOUNTS_RL_API_DEFAULT`).
3. Accounts CSP-Clean Templates (`script-src 'self'`, zero inline JS/styles):
   - [`accounts/templates/activation/request.html`](../../accounts/templates/activation/request.html)
   - [`accounts/templates/activation/link_confirm.html`](../../accounts/templates/activation/link_confirm.html)
   - [`accounts/templates/activation/status_error.html`](../../accounts/templates/activation/status_error.html)
   - [`accounts/templates/emails/activation_notice.html`](../../accounts/templates/emails/activation_notice.html) & [`.txt`](../../accounts/templates/emails/activation_notice.txt)
4. [`accounts/migrations/versions/d5e6f7a8b9c0_add_acc_activation_request_fulfilled_at.py`](../../accounts/migrations/versions/d5e6f7a8b9c0_add_acc_activation_request_fulfilled_at.py) — Reversible Accounts-only migration (`c4d5e6f7a8b9` → `d5e6f7a8b9c0` on `acc_alembic_version`) adding nullable `fulfilled_at` to `acc_activation_request`.
5. [`accounts/tests/test_org_activation.py`](../../accounts/tests/test_org_activation.py) — 6 end-to-end Phase 5 tests covering Path A (Cases 1–5, replay, tamper, race), Path B (submission, anti-enumeration, rate-limit, cross-tenant block, Admin approve/reject, Designated Owner fulfillment, concurrent approval race), unlink, deactivation policy, and CRM suspension preservation.
6. [`docs/accounts/PHASE_5_IMPLEMENTATION_REPORT.md`](./PHASE_5_IMPLEMENTATION_REPORT.md) — This report.

### Modified Files
1. [`model.py`](../../model.py) — Added `fulfilled_at = db.Column(db.DateTime, nullable=True)` on `AccActivationRequest` (zero CRM schema changes).
2. [`config.py`](../../config.py) & [`accounts/config.py`](../../accounts/config.py) — Added `CRM_ACCOUNTS_HANDOFF_SECRET`, `ACCOUNTS_PUBLIC_BASE_URL`, `CRM_ACCOUNTS_HANDOFF_SECRET_PREVIOUS`, `ACCOUNTS_ACTIVATION_REQUEST_TTL_HOURS=168`, `ACCOUNTS_CRM_ORG_SUSPENSION_POLICY="pause_sync_allow_readonly"`, and `ACCOUNTS_CRM_USER_DEACTIVATION_POLICY="alert_only"`.
3. [`routes/org.py`](../../routes/org.py) & [`templates/org/settings.html`](../../templates/org/settings.html) — Minimal additive CRM Admin activation CTA + Path B pending approval/rejection queue guarded by `OrganizationMember.role in {OWNER, ADMIN}` (`status='active'`) and live `has_crm_access`.
4. [`accounts/repositories/crm_reader.py`](../../accounts/repositories/crm_reader.py) — Added `CRMAdminContactDTO` & `list_active_org_admin_contacts()`.
5. [`accounts/app.py`](../../accounts/app.py), [`accounts/utils/email.py`](../../accounts/utils/email.py), [`accounts/memberships/services.py`](../../accounts/memberships/services.py), [`accounts/memberships/routes.py`](../../accounts/memberships/routes.py), [`accounts/auth/routes.py`](../../accounts/auth/routes.py), [`accounts/dashboard/routes.py`](../../accounts/dashboard/routes.py) — Registered `acc_activation_bp`, added `send_activation_notice_email()`, hooked Path B requester activation into Designated Owner acceptance, added self/Admin CRM unlink endpoints, and integrated live CRM sync-pause status into dashboard.
6. Accounts Templates: `accounts/templates/auth/account.html`, `dashboard/index.html`, `memberships/team.html`, `organizations/onboarding.html`, `organizations/select.html`.
7. Tests & Docs: `accounts/tests/test_migrations_isolation.py`, `accounts/tests/test_mysql_validation.py`, `docs/accounts/IMPLEMENTATION_PLAN.md`, `OPEN_QUESTIONS.md`, `REQUIREMENT_TRACEABILITY.md`, `SECURITY_MODEL.md`.

---

## 2. Schema & Migration Summary

- **Accounts Revision:** `c4d5e6f7a8b9` → `d5e6f7a8b9c0` (`acc_alembic_version`).
- **CRM Schema Changes:** None (`0` changes to CRM tables or CRM `alembic_version`).
- **Column Added:** `acc_activation_request.fulfilled_at` (`DATETIME NULL`) tracks when a `PENDING_OWNER` Path B approval is fulfilled and grants the requester's non-owner role upon Designated Owner acceptance.

---

## 3. Handoff Token & Security Design

1. **Compact Signed Handoff (`b64url(json).b64url(hmac_sha256)`):**
   - Claims: `iss="glassentials-crm"`, `aud="glassentials-accounts"`, `handoff_type` (`path_a_activate` or `path_b_approve`), `crm_org_id`, `crm_user_id`, `jti` (32-hex random nonce), `iat`, `exp` (`<= iat + 120s`), and optional Path B claims (`req_id`, `owner_mode`, `owner_email`).
   - Verified with constant-time `hmac.compare_digest()` against primary + previous secrets; re-checked against live CRM tables via `CRMReaderRepository` before consuming/activating; `jti` atomically inserted into `acc_handoff_nonce` (`uq_acc_handoff_jti`) so replays return `403`.
2. **All 5 Path A Identity Cases (`ARCHITECTURE.md §5.1`):**
   - **Case 1:** No `AccUser` by `crm_user_id` or email → auto-creates verified `AccUser(crm_user_id=...)` and creates linked `AccOrganization(crm_linked)` + `OWNER` membership.
   - **Case 2:** `AccUser` linked with matching `crm_user_id` and email → activates/enters organization seamlessly (idempotent re-entry for active org Admins/Owners; blocks suspended `403`).
   - **Case 3:** `AccUser` matches email with `crm_user_id IS NULL` → pauses for explicit re-authentication via password or Email OTP (`/activation/link-confirm`) before binding `crm_user_id` and activating.
   - **Case 4:** `crm_user_id` / email mismatch → fails closed `409 Conflict` + `activation.identity_conflict` audit log.
   - **Case 5:** CRM organization already linked to `AccOrganization` and actor lacks active membership → blocks auto-join (`409 Conflict`) without creating orphan `AccUser`.
3. **Path B Anti-Hijack & Designated Owner Flow:**
   - Exact-match `unique_code`, anti-enumeration generic responses, rate limiting via `ACCOUNTS_RL_ORG_CODE_LOOKUP`, single pending request per `(crm_organization_id, requester_acc_user_id)` via `pending_req_sentinel` + `uq_acc_act_req_pending`.
   - CRM `/org/settings` displays pending requests only to active org-scoped `OWNER`/`ADMIN` members; approval signs a `path_b_approve` handoff supporting `owner_mode="self"` or `owner_mode="designated"` (`PENDING_OWNER` + `DESIGNATED_OWNER` invitation); Designated Owner acceptance atomically activates org, enables `crm_sync_enabled`, grants requester's `requested_role`, and stamps `fulfilled_at`.
4. **CRM Unlink, User Deactivation & Org Suspension Policies:**
   - Self unlink (`POST /auth/account/crm/unlink`) requires current password or Email OTP re-authentication; Admin unlink (`POST /memberships/<id>/unlink-crm`) enforces `team.manage` RBAC and `can_manage_member_target`.
   - `ACCOUNTS_CRM_USER_DEACTIVATION_POLICY` (`alert_only` default, `OQ-PO-008` unapproved) and `ACCOUNTS_CRM_ORG_SUSPENSION_POLICY` (`pause_sync_allow_readonly` default, `OQ-PO-002` unapproved) preserve Accounts records with zero deletion cascades.

---

## 4. Verification Commands & Observed Results

| Check | Command | Outcome | Notes |
|---|---|---|---|
| **Syntax & Static Checks** | `python -m py_compile ...` + `python -m flake8 --select=E9,F63,F7,F82,F401 utils/accounts_handoff.py accounts/activation/` | **Passed (`exit 0`)** | All Phase 5 Python modules, migration, and tests compile cleanly with zero `F`/`E9` lint errors. |
| **Isolated MySQL 8.0.42 Validation** | `python "...\scratch\run_mysql80_validation.py"` (`pytest -v -s -p no:cacheprovider accounts/tests/test_mysql_validation.py`) | **3 passed (`21.59s`)** | Ephemeral MySQL `8.0.42` (`InnoDB`, `utf8mb4`, `utf8mb4_0900_ai_ci`): verified `c4d5e6f7a8b9 -> d5e6f7a8b9c0` upgrade/downgrade/upgrade, live 2-thread Path A & Path B InnoDB concurrency races (`1` winner / `1` loser `409`), `uq_acc_handoff_jti` replay `403`, Designated Owner fulfillment (`fulfilled_at`), and `CRMWriteForbiddenError`. |
| **CRM `/org/settings` & WhatsMarketing Suite** | `python -m pytest -v -p no:cacheprovider tests/test_whatsmarketing_integration.py` | **13 passed (`17.48s`)** | Verified existing CRM `/org/settings` webhooks, RBAC, portal URL, and photo submission flows unaffected. |
| **CRM Expenses Security Suite** | `python -m pytest -v -p no:cacheprovider tests/test_expenses_module.py` | **4 passed (`15.79s`)** | Run in isolated process; verified tenant isolation & private storage intact. |
| **Full Accounts + CRM Safe Regression Suite** | `python -m pytest -v -p no:cacheprovider accounts/tests/ tests/test_saas_csrf_security.py tests/test_oms_phase1_models.py` | **86 passed, 3 skipped (`548.01s`)** | **73 passed** across Accounts unit/SQLite suites (`test_app_factory.py` [4], `test_auth_and_otp.py` [6], `test_business_switcher_rbac.py` [7], `test_config.py` [13], `test_crm_readonly_guard.py` [7], `test_membership_lifecycle.py` [9], `test_migrations_isolation.py` [4], `test_models.py` [11], `test_oauth_pkce_linking.py` [6], `test_org_activation.py` [6]) + CRM `test_saas_csrf_security.py` (**5 passed**) + `test_oms_phase1_models.py` (**8 passed**). The **3 skipped** cases are the gated `test_mysql_validation.py` tests when `ACCOUNTS_TEST_MYSQL_URL` is unset (which passed **3/3** in the live MySQL `8.0.42` run above). |

---

## 5. Open Prerequisites (Explicitly Preserved Unapproved)

- `OQ-PO-001`, `OQ-PO-002`, and `OQ-PO-008` remain open for explicit Product Owner sign-off (`pause_sync_allow_readonly`, `alert_only`, and org-scoped `OWNER`/`ADMIN` CRM gating active as fail-closed configurable defaults).
- `OQ-INF-001`..`005` (`CRM_ACCOUNTS_HANDOFF_SECRET` provisioning, `crm_db` preflight snapshot/collation verification, Redis, SMTP, Nginx) remain Phase 9 deployment prerequisites.
- Local untracked review artifacts (`phase-4.1-review.patch`, `phase-5-final-review.patch`) remain excluded from version control and untouched.

---

## 6. Final Consolidated Code Review Findings (2026-12-21)

### 6.1 Files Inspected
- **Core / Config / Models / Migration:** [`model.py`](../../model.py), [`config.py`](../../config.py), [`accounts/config.py`](../../accounts/config.py), [`accounts/app.py`](../../accounts/app.py), [`accounts/migrations/versions/d5e6f7a8b9c0_add_acc_activation_request_fulfilled_at.py`](../../accounts/migrations/versions/d5e6f7a8b9c0_add_acc_activation_request_fulfilled_at.py), [`accounts/tests/test_migrations_isolation.py`](../../accounts/tests/test_migrations_isolation.py).
- **CRM Handoff & Organization Settings Hooks:** [`utils/accounts_handoff.py`](../../utils/accounts_handoff.py), [`routes/org.py`](../../routes/org.py), [`templates/org/settings.html`](../../templates/org/settings.html).
- **Accounts Activation, Membership, Auth, Dashboard & Email:** [`accounts/activation/handoff.py`](../../accounts/activation/handoff.py), [`accounts/activation/services.py`](../../accounts/activation/services.py), [`accounts/activation/routes.py`](../../accounts/activation/routes.py), [`accounts/repositories/crm_reader.py`](../../accounts/repositories/crm_reader.py), [`accounts/memberships/services.py`](../../accounts/memberships/services.py), [`accounts/memberships/routes.py`](../../accounts/memberships/routes.py), [`accounts/auth/routes.py`](../../accounts/auth/routes.py), [`accounts/dashboard/routes.py`](../../accounts/dashboard/routes.py), [`accounts/utils/email.py`](../../accounts/utils/email.py), [`accounts/templates/activation/*`](../../accounts/templates/activation/request.html), [`accounts/templates/auth/account.html`](../../accounts/templates/auth/account.html), [`accounts/templates/dashboard/index.html`](../../accounts/templates/dashboard/index.html), [`accounts/templates/memberships/team.html`](../../accounts/templates/memberships/team.html), [`accounts/templates/emails/activation_notice.*`](../../accounts/templates/emails/activation_notice.html).
- **Tests & Documentation:** [`accounts/tests/test_org_activation.py`](../../accounts/tests/test_org_activation.py), [`accounts/tests/test_mysql_validation.py`](../../accounts/tests/test_mysql_validation.py), `docs/accounts/{IMPLEMENTATION_PLAN,OPEN_QUESTIONS,SECURITY_MODEL,REQUIREMENT_TRACEABILITY}.md`.

### 6.2 Security Findings Verified Against Source
- **Path A:** Constant-time HMAC-SHA256 verification (`hmac.compare_digest`), strict `iss`/`aud`/`handoff_type` validation, bounded `1 <= exp - iat <= 120s`, primary + `CRM_ACCOUNTS_HANDOFF_SECRET_PREVIOUS` rotation fallback, atomic single-use `acc_handoff_nonce` (`uq_acc_handoff_jti`), live `CRMReaderRepository` Owner/Admin verification, all 5 identity resolution cases, idempotent Admin re-entry, and cross-link/duplicate conflict rejection (`409`).
- **Path B:** Exact-match `unique_code`, anti-enumeration uniform `400` responses + `ACCOUNTS_RL_ORG_CODE_LOOKUP` rate limiting, strict CRM org-scoped `OWNER`/`ADMIN` approval/rejection authorization (`403` for non-admin members; `404` cross-tenant), approval handoff signature + replay protection, `self` vs `designated` (`PENDING_OWNER` lock until Owner acceptance) flows, requested non-owner role activation + atomic `fulfilled_at` stamping upon Owner acceptance, and InnoDB concurrency locking.
- **Identity & Lifecycle:** Self-unlink re-auth (password or HMAC Email OTP), `members.change_role` + `can_manage_member_target` RBAC on Admin unlink, fail-closed policy defaults (`OQ-PO-002` `pause_sync_allow_readonly`, `OQ-PO-008` `alert_only`), zero deletion/revocation of standalone Accounts data.

### 6.3 Issues Discovered & Fixes Applied During Final Review
1. **Unverified Case 3 Password-Confirm Email-Verification Bypass Hardening (`accounts/activation/services.py`, `accounts/activation/routes.py`):** Prevented an unverified `AccUser` (`email_verified_at IS NULL` with `password_hash` set) from using password confirmation during Case 3 linking to bypass email ownership verification (`403` returned unless confirmed via 6-digit Email OTP; `email_verified_at` is stamped only on `otp` confirmation). Added explicit regression coverage in `test_02_path_a_case3_reauth_case4_conflict_and_handoff_tamper_guards`.
2. **Additional Regression Coverage (`accounts/tests/test_org_activation.py`):** Added direct assertions covering `CRM_ACCOUNTS_HANDOFF_SECRET_PREVIOUS` secret rotation acceptance and `OrganizationStatus.SUSPENDED` Path A rejection (`403`).
3. **Unused Imports Removed (`accounts/activation/services.py`):** Removed 4 unused imports (`has_request_context`, `session`, `VerifiedHandoffClaims`, `SESSION_ACTIVE_ORG_ID_KEY`) so `flake8 --select=E9,F63,F7,F82,F401` passes cleanly on `utils/accounts_handoff.py` and `accounts/activation/`.

### 6.4 Initial Phase 5 Review Verdict & Push
- Commit [`a10223c`](https://github.com/Glass-Entials/CRM-Glass-Entials/commit/a10223ce75c136151b3ef65145cf687e045fbe19) pushed initial Phase 5 implementation directly to `origin/main`.

---

## 7. Targeted Lifecycle & Access-Policy Hardening (Post-`a10223c`)

1. **Preserve Manually Disabled CRM Sync Across CRM Restoration (`accounts/activation/services.py`, `model.py`, `e6f7a8b9c0d1`):**
   - Added nullable `crm_sync_pre_suspend_enabled` (`BOOLEAN`) on `AccOrgWorkspace` (`acc_org_workspace`) via isolated Accounts migration `e6f7a8b9c0d1_add_acc_ws_pre_suspend_sync.py` (`d5e6f7a8b9c0 -> e6f7a8b9c0d1`, guarded against synthetic legacy schemas).
   - `sync_crm_org_lifecycle_state()` locks `AccOrgWorkspace` (`FOR UPDATE`), captures `crm_sync_pre_suspend_enabled = bool(ws.crm_sync_enabled)` strictly on initial entry into a `crm_org_*` pause (never overwriting on repeated hits or `suspended -> archived` transitions), and restores `crm_sync_enabled = True` only when the pre-suspension snapshot was `True`; manual disables remain `False` with `crm_sync_paused_reason="manual_disabled"` and audit event `org.crm_sync_restored_disabled`. Added `set_crm_sync_enabled()` for explicit Owner sync toggling (including mid-suspension).
2. **Authorization-Boundary CRM Org Suspension Policy Enforcement (`accounts/security/decorators.py`, `accounts/security/permissions.py`, `accounts/activation/services.py`, `accounts/config.py`):**
   - `require_active_org` and `require_acc_permissions` invoke `sync_crm_org_lifecycle_state()` and `enforce_crm_org_suspension_policy()` directly at the request/RBAC boundary on every `CRM_LINKED` workspace route (`accounts_only` organizations untouched).
   - `pause_sync_allow_readonly` allows read-only permissions (`READ_ONLY_PERMISSIONS` + `GET` on `org.settings.manage`) and Owner recovery actions (`OWNER_RECOVERY_PERMISSIONS`: `org.archive`, `subscription.manage`) while denying writes/mutations (`403`, `crm_org_readonly_paused`).
   - `pause_sync_lock_non_owners` blocks all non-owner members across both read and write workspace routes (`403`, `crm_org_suspended_locked_non_owner`) while Owners retain administrative/recovery access (`crm_sync.import` stays blocked).
   - Unsupported values in `ACCOUNTS_CRM_ORG_SUSPENSION_POLICY` fail closed at startup (`validate_accounts_config`) and at request time (`403`).
3. **Authenticated-Request CRM User Deactivation Boundary & Bounded Cache (`accounts/security/decorators.py`, `accounts/activation/services.py`, `accounts/config.py`):**
   - `enforce_crm_user_boundary()` runs inside `@acc_login_required` (`_run_crm_user_boundary_check`) without requiring visits to `/auth/account`.
   - Uses a per-app bounded active-only cache (`ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS`, default `30s`, allowed `0..300s`) so active CRM users do not trigger repeated CRM queries on every request, while inactive states and lookup failures are never cached and unlink paths immediately invalidate the cache.
   - Under `alert_only`, memberships stay active with non-destructive evaluation alerts. Under `suspend_crm_memberships`, deactivated CRM users immediately have non-sole-owner `CRM_LINKED` memberships suspended (`403`, `membership_suspended`) while preserving the last active Owner and all `accounts_only` memberships; CRM lookup failures fail closed (`403`, `crm_identity_unverifiable`) on `CRM_LINKED` workspace routes while recovery/exit routes (`/auth/account`, `/organizations/select`, `/organizations/switch`, `/onboarding`) remain reachable with zero redirect loops.

### 7.1 Post-Hardening Verification Commands & Exact Results

| Check | Command | Outcome | Notes |
|---|---|---|---|
| **Compile & Lint** | `python -m compileall -q accounts` + `python -m flake8 --select=E9,F63,F7,F82,F401 ...` | **Passed (`exit 0`)** | Zero syntax or `F`/`E9` lint issues across modified modules. |
| **Isolated MySQL `8.0.42` Validation** | `python "...\scratch\run_mysql80_validation.py"` (`pytest -v -s -p no:cacheprovider accounts/tests/test_mysql_validation.py`) | **3 passed (`17.61s`)** | Verified `a1b2c3d4e5f6 -> ... -> e6f7a8b9c0d1` full upgrade/downgrade/upgrade, `acc_org_workspace.crm_sync_pre_suspend_enabled` (`d5e6f7a8b9c0 <-> e6f7a8b9c0d1`), and live Phase 4.1 + Phase 5 InnoDB concurrency races. |
| **Full Accounts + CRM Safe Suite** | `python -m pytest -v -p no:cacheprovider accounts/tests/ tests/test_saas_csrf_security.py tests/test_oms_phase1_models.py` | **90 passed, 3 skipped (`572.05s`)** | **77 passed** across Accounts unit/SQLite suites (`test_app_factory.py` [4], `test_auth_and_otp.py` [6], `test_business_switcher_rbac.py` [7], `test_config.py` [14], `test_crm_readonly_guard.py` [7], `test_membership_lifecycle.py` [9], `test_migrations_isolation.py` [4], `test_models.py` [11], `test_oauth_pkce_linking.py` [6], `test_org_activation.py` [9]) + `test_saas_csrf_security.py` (**5 passed**) + `test_oms_phase1_models.py` (**8 passed**). The **3 skipped** are the gated `test_mysql_validation.py` tests when `ACCOUNTS_TEST_MYSQL_URL` is unset (passed **3/3** above). |
| **CRM `/org/settings` & WhatsMarketing** | `python -m pytest -v -p no:cacheprovider tests/test_whatsmarketing_integration.py` | **13 passed (`17.36s`)** | Zero CRM `/org/settings` regressions. |
| **CRM Expenses Security** | `python -m pytest -v -p no:cacheprovider tests/test_expenses_module.py` | **4 passed (`11.69s`)** | Run in isolated process; tenant & private storage intact. |

