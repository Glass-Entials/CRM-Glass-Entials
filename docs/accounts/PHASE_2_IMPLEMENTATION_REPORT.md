# GlassEntials Accounts — Phase 2 Implementation Report (Security Core & 25-Permission RBAC Engine)

**Date:** 2026-12-16

**Branch:** `feat/accounts-phase2-security-rbac` (branched cleanly from `origin/main` @ `097123c69a521c8d74c22c0bc27bacd8f77eb0c1`)

**Scope:** Implementation of Accounts Phase 2 (`docs/accounts/IMPLEMENTATION_PLAN.md`, `RBAC_MATRIX.md`, `SECURITY_MODEL.md`). Phase 3 authentication/OTP/OAuth/UI routes were **NOT** started.

---

## 1. Files Created & Modified

### Created Files
1. [`accounts/security/permissions.py`](../../accounts/security/permissions.py) — Immutable 25-permission / 5-role RBAC engine (`ALL_PERMISSIONS`, `ROLE_PERMISSIONS`, `PROVISIONAL_PO_DEFAULTS`, fail-closed lookup/multi-permission helpers, `can_edit_draft_voucher`, `can_manage_member_target`).
2. [`accounts/security/decorators.py`](../../accounts/security/decorators.py) — Server-side composition decorators (`@acc_login_required`, `@require_active_org`, `@require_acc_permissions`).
3. [`accounts/security/tokens.py`](../../accounts/security/tokens.py) — Session `_acc_token_version` strict parsing/validation, binding, atomic DB increment (`increment_user_token_version`), and global revocation (`revoke_all_user_sessions`).
4. [`accounts/security/rate_limits.py`](../../accounts/security/rate_limits.py) — Centralized rate-limit decorators wrapping single `acc_limiter` (`accounts_rl` prefix, keyed HMAC-hashed identifiers, configurable Flask keys, production Redis validation).
5. [`accounts/security/audit.py`](../../accounts/security/audit.py) — Append-only `AccAuditLog` writer (`record_audit_event`, `record_rbac_denied`, `record_auth_security_event`), deep secret/OTP/token/cookie redaction, dual transaction strategy (`standalone=True` isolated session vs. `standalone=False` caller txn), and ORM/bulk immutability guards (`AuditLogImmutableError`).
6. [`accounts/tests/test_business_switcher_rbac.py`](../../accounts/tests/test_business_switcher_rbac.py) — End-to-end Phase 2 test suite covering the full 125-cell permission matrix, all 9 provisional `[PO]` defaults, session/token-version rejection & revocation transaction semantics (`commit=True`/`commit=False`), org resolution & workspace locks, IDOR/live DB updates, audit redaction/rollback/ORM+Core+raw-SQL+separate-session immutability, per-user & account rate limiting, and CRM coexistence.
7. [`docs/accounts/PHASE_2_IMPLEMENTATION_REPORT.md`](./PHASE_2_IMPLEMENTATION_REPORT.md) — This report.

### Modified Files
8. [`accounts/security/__init__.py`](../../accounts/security/__init__.py) — Exported Phase 2 security API cleanly.
9. [`accounts/security/db_guard.py`](../../accounts/security/db_guard.py) — Extended engine-level Layers 3 & 4 (`before_execute` Core AST + `before_cursor_execute` raw SQL) to enforce `AuditLogImmutableError` immutability on `acc_audit_log` across Core DML, raw SQL, and separate sessions while permitting normal `INSERT`s and Alembic `DROP TABLE acc_audit_log`.
10. [`accounts/app.py`](../../accounts/app.py) — Wired `validate_rate_limit_config(app.config, require_persistent_storage_in_prod=True)` at app startup and `install_audit_immutability_guards()`.
11. [`docs/accounts/IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md) — Updated Phase 2 status and implemented module list.
12. [`docs/accounts/SECURITY_MODEL.md`](./SECURITY_MODEL.md) — Documented implemented Phase 2 `token_version` transaction contract, per-user throttling (`before_request` resolution), and engine-level append-only audit contract + shared-credential boundary.

*(CRM files including `model.py`, `templates/leads/Lead.html`, `static/css/home.css`, `static/css/dashboard.css`, routes, and deployment configs were NOT modified.)*

---

## 2. Implemented Architecture & Security Design

### 2.1 Centralized 25-Permission RBAC Engine (`accounts/security/permissions.py`)
- Defines exact immutable `ALL_PERMISSIONS` (`25` keys) and `ROLE_PERMISSIONS` mapped exclusively to the `5` canonical `AccOrgRole` roles (`owner`, `admin`, `accountant`, `finance_executive`, `viewer`).
- Import-time invariant validation (`_validate_matrix_integrity()`) ensures all 25 keys, 5 roles, and 9 `[PO]` cells stay internally consistent.
- **Fail-closed defaults:** `normalize_role()`, `get_role_permissions()`, `has_permission()`, `has_all_permissions()`, and `check_member_permissions()` deny unknown roles, unknown permissions, empty permission lists, and non-`active` memberships (`suspended`/`removed`).
- **Provisional `OQ-PO-004` Policy Note:** The 9 `⚠️ [PO]` cells remain awaiting Product Owner sign-off (`PROVISIONAL_PO_DEFAULTS`): `finance_executive` `vouchers.edit_draft` (own drafts only via `can_edit_draft_voucher`), `admin` `fiscal_year.manage` (`False`), `accountant` `period.close` (`True`), `admin` `period.lock` (`True`), `admin` `period.unlock` (`True`), `accountant` `members.view` (`False`), `accountant` `subscription.view` (`False`), `admin` `subscription.manage` (`False`), `accountant` `audit_log.view` (`False`). Non-owner escalation & self-modification protections are enforced via `can_manage_member_target()`.

### 2.2 Decorator Enforcement Chain (`accounts/security/decorators.py`)
1. `@acc_login_required`:
   - Re-queries fresh `AccUser` (`populate_existing()`) and requires `isinstance(user, AccUser)` (never CRM `User`).
   - Enforces `is_active == True` (including detecting freshly deactivated users downgraded to anonymous by Flask-Login, stripping session keys, auditing `auth.inactive_user_blocked`, and returning `403`), `email_verified_at is not None` (`403`), and exact `validate_session_token_version(fresh_user)` (`401` + session clear + `auth.session_rejected` audit).
   - Binds `g.current_acc_user`.
2. `@require_active_org`:
   - Reads strictly `session['active_acc_org_id']` (ignoring query params, headers, forms, cookies, and JSON bodies). Rejects malformed non-positive/non-int session values (`403`).
   - If unset: auto-selects when the user has exactly one `active` membership in an `active` organization; locks with `403` if their sole membership belongs to a non-active org (`pending_owner`/`suspended`/`archived`); redirects (`302`) to `/onboarding` (`0` usable memberships) or `/organizations/select` (`>1` usable memberships).
   - Re-queries `AccOrgMember` and `AccOrganization` (`populate_existing()`) on **every request** so role changes and suspensions take effect on the very next request without re-login. Rejects `removed` / foreign org (`403`), `suspended` membership (`403`), `pending_owner` workspace (`403`, `"Workspace awaiting designated Owner acceptance"`), `suspended` org (`403`), and `archived` org (`403`), auditing each denial.
   - Binds `g.active_acc_org`, `g.active_acc_member`, and `g.active_crm_org_id`.
3. `@require_acc_permissions(*perm_keys)`:
   - Verifies tenant globals and checks every requested permission against `g.active_acc_member` (`ACTIVE` + `ROLE_PERMISSIONS`). Returns `403` and persists `rbac.denied` in `acc_audit_log` on failure. Preserves `@functools.wraps` endpoint metadata across all stacked decorators.

### 2.3 Token Version Management (`accounts/security/tokens.py`)
- Reuses `acc_user.token_version` (`SESSION_TOKEN_VERSION_KEY = "_acc_token_version"`).
- `parse_token_version()` strictly accepts integers `>= 1` and rejects booleans, `None`, `0`, negatives, strings, and containers.
- `increment_user_token_version()` updates `acc_user.token_version` via SQLAlchemy Core `update(AccUser)` (compliant with Layer 3 CRM guard), and `revoke_all_user_sessions()` supports both `commit=True` (commits the `token_version` increment before persisting `auth.sessions_revoked` via standalone transaction, avoiding SQLite write locks) and `commit=False` (defers both `token_version` increment and `standalone=False` audit logging into the caller's `db.session` transaction so both commit or roll back atomically).

### 2.4 Append-Only Audit Strategy (`accounts/security/audit.py` & `accounts/security/db_guard.py`)
- **Dual Transaction Contract:**
  - `standalone=True` (default for `rbac.denied` and `auth.*` events): commits via a short-lived independent `Session(bind=db.engine)` so audit entries survive request `abort(401/403)` and `db.session.rollback()` **without** ever committing unrelated dirty business objects sitting in Flask's `db.session`.
  - `standalone=False`: attaches to caller `db.session` without committing, rolling back atomically if the business transaction fails.
- **Redaction:** `sanitize_audit_metadata()` & `redact_audit_text()` recursively replace sensitive keys (`password`, `passwd`, `secret`, `token`, `otp`, `cookie`, `authorization`, `api_key`, `credential`, `session_id`, `accounts_session`, `code_verifier`, `signature`, `hash` — while allowlisting integer `token_version`) and inline `Bearer`/key-value secrets with `[REDACTED]`.
- **Append-Only Enforcement (ORM + Engine Layers):** Scoped ORM `before_update`, `before_delete`, and `do_orm_execute` guards (`audit.py`) plus Accounts engine Layer 3 `before_execute` AST inspection and Layer 4 `before_cursor_execute` raw SQL inspection (`db_guard.py`) raise `AuditLogImmutableError` on ORM flushes, bulk ORM mutations, Core `AccAuditLog.__table__` updates/deletes, separate `Session(bind=db.engine)` instances, destructive SQLAlchemy DDL AST (`DropTable`, `DropIndex`, `DDL(...)`), and raw SQL `UPDATE`/`DELETE`/`REPLACE`/`TRUNCATE`/`DROP`/`ALTER`/`RENAME`/`CREATE TRIGGER` statements targeting `acc_audit_log`. Schema migrations run exclusively inside the `ContextVar`-scoped `accounts_migration_ddl_context()` in `accounts/migrations/env.py` (`acc_audit_log` upgrades/downgrades stay functional while CRM protections and `acc_audit_log` row DML/truncation remain strictly blocked). Direct DB connections outside `acc_app`'s guarded SQLAlchemy engine remain outside application-level enforcement under shared `crm_db` credentials (`OQ-FE-001`).

### 2.5 Rate Limiting (`accounts/security/rate_limits.py`)
- Wraps the single shared `acc_limiter` (`RATELIMIT_KEY_PREFIX = "accounts_rl"`) without duplicate `init_app()` calls.
- `account_rate_limit_key()` and `user_rate_limit_key()` hash email/phone/identifier/org-code and verified active `AccUser.id` (`usr:<hash>`) values with HMAC-SHA256 so plaintext PII/secrets never enter Redis or memory storage keys.
- `user_rate_limit_key()` / `limit_by_user()` resolves `g.current_acc_user` or `flask_login.current_user` (for `Flask-Limiter` `before_request` compatibility prior to `@acc_login_required`), falling back to `ip_rate_limit_key()` for unauthenticated, inactive, unverified, or non-`AccUser` requests and never trusting spoofable headers.
- Runtime-configurable via `ACCOUNTS_RL_LOGIN`, `ACCOUNTS_RL_OTP_REQUEST`, `ACCOUNTS_RL_ORG_CODE_LOOKUP`, `ACCOUNTS_RL_SWITCH_ORG`, `ACCOUNTS_RL_API_DEFAULT`.
- `validate_rate_limit_config()` (wired into `accounts/app.py`) fails closed at startup if production mode lacks Redis (`memory://`) or uses a non-`accounts_*` key prefix.

### 2.6 UI Design Reference Inspection
- Inspected `templates/leads/Lead.html`, `static/css/home.css`, and `static/css/dashboard.css` (Inter + Playfair Display typography, `#f8fafc` background, `#0f172a`/`#64748b` text, `#1d4ed8` primary action, white card surfaces, `#e2e8f0` borders, ~12px card radius). Per Phase 2 boundaries, zero CRM templates/CSS were changed and zero Phase 3 auth UI templates were added.

---

## 3. Subtleties Caught & Resolved During Testing

1. **Flask-Login inactive-user downgrade (`AccUser.is_active = False`):** Flask-Login's user loader converts deactivated users to `AnonymousUserMixin` before the view decorator runs, which initially bypassed `auth.inactive_user_blocked` auditing and returned `401`. Added a fallback check on persisted `session.get("_user_id")` strictly for deactivated `AccUser` accounts to wipe residual keys cleanly, record `auth.inactive_user_blocked`, and return `403 account_inactive`.
2. **Flask-Limiter test isolation:** Registering `@acc_rate_limit(...)` inside `unittest` `setUp()` stacks duplicate limit rules onto the module-level `acc_limiter` singleton across tests. Isolated route registration inside `test_06` with an isolated `RATELIMIT_KEY_PREFIX` confirmed clean `(200, 200, 429)` throttling.

---

## 4. Verification Commands & Observed Results

| Check | Command | Outcome | Scope / Notes |
|---|---|---|---|
| **Syntax Compilation** | `python -m py_compile accounts/security/db_guard.py accounts/migrations/env.py accounts/auth/oauth.py accounts/auth/routes.py accounts/auth/services.py accounts/tests/test_business_switcher_rbac.py accounts/tests/test_migrations_isolation.py accounts/tests/test_oauth_pkce_linking.py` | **Passed (`exit 0`)** | All Phase 2/3 security, migration, and test modules compile cleanly. |
| **Phase 2 Security & RBAC Suite** | `python -m pytest -v -p no:cacheprovider accounts/tests/test_business_switcher_rbac.py` | **7 passed** (`81.33s`) | Covers all 125 matrix cells, 9 `[PO]` defaults, BLOCKER-01/02/03 + DDL immutability (`DropTable`, `DropIndex`, `DDL`, raw `DROP`/`ALTER`/`RENAME`/`TRUNCATE`/`CREATE TRIGGER`) (`test_05`, `test_06`, `test_07`). |
| **Full Accounts + CRM Safe Regressions** | `python -m pytest -v -p no:cacheprovider accounts/tests/ tests/test_saas_csrf_security.py tests/test_oms_phase1_models.py` | **71 passed, 1 skipped** (`297.83s`) | Breakdown: **58 passed** across `accounts/tests/` (`test_app_factory.py` [4], `test_auth_and_otp.py` [6], `test_business_switcher_rbac.py` [7], `test_config.py` [13], `test_crm_readonly_guard.py` [7], `test_migrations_isolation.py` [4], `test_models.py` [11], `test_oauth_pkce_linking.py` [6]); **5 passed** in `tests/test_saas_csrf_security.py`; **8 passed** in `tests/test_oms_phase1_models.py`. **1 skipped:** `accounts/tests/test_mysql_validation.py` (requires `ACCOUNTS_TEST_MYSQL_URL` & `ACCOUNTS_ALLOW_DESTRUCTIVE_MYSQL_TEST=1`). |

---

## 5. Remaining Blockers & Readiness

- **Unresolved Product Owner Decisions:** `OQ-PO-004` (sign-off on the 9 provisional `[PO]` permission cells) remains open and explicitly isolated via `PROVISIONAL_PO_DEFAULTS`.
- **Production Rollout Prerequisites (Unchanged from Phase 1.2):** `OQ-INF-003` (dedicated Redis `REDIS_URL` / `ACCOUNTS_REDIS_URL` in production — enforced fail-closed by `validate_rate_limit_config`), `OQ-INF-004` (production MySQL version & `crm_db` collation check prior to first production migration).
- **Phase 2 Readiness:** **COMPLETE & READY FOR REVIEW** on branch `feat/accounts-phase2-security-rbac`.
- **Phase 3 Status:** **NOT STARTED** (awaiting review/merge approval before starting Phase 3 authentication/OTP/OAuth/UI implementation).
