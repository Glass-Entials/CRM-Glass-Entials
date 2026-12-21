# GlassEntials Accounts Portal — Security Model & CRM Read-Only Enforcement

**Target Application:** GlassEntials Accounts (`https://accounts.glassentials.in`)  
**Scope:** Stage 2.1 authoritative security specification governing cryptography, authentication, session isolation, OAuth PKCE, signed CRM handoffs, CSRF/headers, rate limiting, and the multi-layer CRM read-only boundary (`ADR-002`, `ADR-004`, `ADR-005`, `ADR-007`, `ADR-008`, `ADR-009`).  
**Document Type:** Security Architecture & Engineering Contract (Phases 1 & 2 Implemented; Phase 3+ Pending)

---

## 1. Cryptographic Standards (R-11 Remediation)

Every credential, OTP, and token class uses a distinct cryptographic primitive tailored to its entropy and verification requirements. **Never reuse a hashing scheme across mismatched entropy classes** (e.g., never hash low-entropy 6-digit OTPs with plain unkeyed `SHA-256`).

| Secret / Token Class | Entropy Source | Storage / Wire Protection | Verification Method | Secret Key / Salt | TTL & Single-Use / Rotation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **User Password** (`acc_user.password_hash`) | User-chosen (>= 8 chars + upper, lower, digit, special) | **Argon2id** (`argon2-cffi`, `time_cost>=2`, `memory_cost>=65536 KiB`, `parallelism>=1`) | `PasswordHasher.verify()` | Per-password CSPRNG salt (Argon2id built-in) | Rehash on login if params upgrade; increment `token_version` on change/reset. |
| **Email OTP** (`acc_password_reset_otp.otp_hash`: `email_verify`, `password_reset`, `login_2fa`) | 6-digit CSPRNG (`f"{secrets.randbelow(1_000_000):06d}"`) | **Keyed HMAC-SHA256** (`hmac.new(key, msg, hashlib.sha256).hexdigest()`) over canonical domain string `f"{purpose}:{acc_user_id}:{email}:{otp_nonce}:{otp_code}"` | `hmac.compare_digest` | Dedicated `ACCOUNTS_OTP_HMAC_SECRET` (`>=32` bytes random, independent from `ACCOUNTS_SECRET_KEY`; never plain SHA-256) + per-row `otp_nonce` (`16` hex bytes) | `10 min` TTL; single-use (`used_at`); `60s` resend cooldown (invalidating prior active OTP via `invalidated_at`); max `5` wrong attempts; rotatable key via active invalidation window. |
| **Invitation Token** (`acc_invitation.token_hash`) | `secrets.token_urlsafe(32)` (256-bit) | Hex **SHA-256** (`hashlib.sha256(raw.encode()).hexdigest()`) | Indexed lookup on SHA-256 hash inside `FOR UPDATE` | High-entropy CSPRNG (256-bit) | `72 hours` (`7 days` configurable for `designated_owner` — `OQ-PO-009`); single-use (`accepted_at`); revocable (`revoked_at`). |
| **CRM Handoff Token** (`ADR-004` Path A / Path B approval) | Structured JSON payload (`iss`, `aud`, `handoff_type`, `crm_org_id`, `crm_user_id`, `jti`, `iat`, `exp`, plus Path B `req_id` / `owner_email`) | URL-safe base64 payload + **HMAC-SHA256** signature (JWS-style `b64(payload).b64(sig)`) | `hmac.compare_digest` + TTL check + `acc_handoff_nonce` DB `UNIQUE(jti)` insert | Dedicated `CRM_ACCOUNTS_HANDOFF_SECRET` (`>=32` bytes random, shared strictly between CRM & Accounts, distinct from both `SECRET_KEY`s) | `exp - iat <= 120 seconds`; single-use `jti` stored in `acc_handoff_nonce`; supports dual-key overlap rotation during maintenance windows. |
| **OAuth `state` & PKCE** (`ADR-008`) | `state = secrets.token_urlsafe(32)`; `code_verifier = secrets.token_urlsafe(64)` | Stored strictly inside server-signed Flask session (`accounts_session`), never persisted in DB or exposed in logs | `secrets.compare_digest(session_state, req_state)` + IdP token endpoint validates `code_verifier` against `S256` challenge | `ACCOUNTS_SECRET_KEY` signs session cookie | Single auth roundtrip (~10 min session flow); popped immediately from session upon callback execution. |

---

## 2. Independent Authentication & Session Isolation (`ADR-002`, `ADR-008`, `ADR-009`)

### 2.1 Session & Cookie Contract
- **Separate Flask Secret:** Accounts requires `ACCOUNTS_SECRET_KEY` (must fail closed on startup if empty, default, `<32` chars, or equal to CRM `SECRET_KEY` if both exist in env).
- **Host-Only Cookie:**
  - `SESSION_COOKIE_NAME = "accounts_session"`
  - `SESSION_COOKIE_DOMAIN = None` (**strictly host-only** on `accounts.glassentials.in`; never `.glassentials.in`)
  - `SESSION_COOKIE_HTTPONLY = True`
  - `SESSION_COOKIE_SAMESITE = "Lax"`
  - `SESSION_COOKIE_SECURE = True` in production
  - `PERMANENT_SESSION_LIFETIME = 28800` (8 hours, matching CRM operational baseline)
- **Session Revocation (`token_version` — `accounts/security/tokens.py` & `accounts/security/decorators.py`):**
  - On login, `bind_session_token_version(acc_user)` writes `session["_acc_token_version"] = acc_user.token_version` (strict positive integer `>= 1`; booleans, non-integers, and `<= 0` fail closed).
  - Every `@acc_login_required` request re-queries fresh `AccUser` (`populate_existing()`) and asserts `isinstance(user, AccUser)`, `acc_user.is_active == True`, `acc_user.email_verified_at is not None`, and `session["_acc_token_version"] == acc_user.token_version` (never consulting CRM `User` or CRM session state). Deactivated users whose cookie still carries `_user_id` are audited (`auth.inactive_user_blocked`), stripped of session keys, and rejected (`403`); stale/missing/malformed `_acc_token_version` sessions are cleared, audited (`auth.session_rejected`), and rejected (`401`).
  - `increment_user_token_version()` updates `acc_user.token_version` atomically via SQLAlchemy Core `UPDATE`. `revoke_all_user_sessions()` supports both standalone (`commit=True`: commits the `token_version` bump before persisting `auth.sessions_revoked` in an isolated transaction) and transactional (`commit=False`: defers both the `token_version` bump and `auth.sessions_revoked` audit insert to the caller's `db.session` transaction so both commit or roll back together), invalidating all active cookie sessions globally after password reset or compromise.

### 2.2 Registration, Mobile Login & Enumeration Prevention
- **Email Normalization:** `email.strip().lower()`. Generic non-enumerating responses returned on forgot-password, resend-verification, and failed logins (`"Invalid credentials"` / `"If an account exists for that email, a code has been sent."`).
- **Canonical Phone Normalization (`phone_e164`):**
  - Strip whitespace, hyphens, parentheses, and dots.
  - If 10 digits matching `^[6-9]\d{9}$`, normalize to `+91<10-digits>`.
  - If 12 digits matching `^91[6-9]\d{9}$`, normalize to `+<12-digits>`.
  - Otherwise require explicit valid E.164 (`^\+[1-9]\d{6,14}$`). Empty values are normalized to Python `None` (`SQL NULL`) so `UNIQUE(phone_e164)` enforces uniqueness across non-null phones only.
- **Throttling (`Flask-Limiter` + `accounts/security/rate_limits.py` + Nginx):**
  - Centralized helpers wrap the single `acc_limiter` extension (`accounts_rl` key prefix) with runtime-configurable Flask keys (`ACCOUNTS_RL_LOGIN`, `ACCOUNTS_RL_OTP_REQUEST`, `ACCOUNTS_RL_ORG_CODE_LOOKUP`, `ACCOUNTS_RL_SWITCH_ORG`, `ACCOUNTS_RL_API_DEFAULT`) and keyed HMAC-SHA256 identifier keys (`account_rate_limit_key`, `user_rate_limit_key`) so plaintext emails, phones, user IDs, and org codes never enter Redis keys.
  - `user_rate_limit_key()` / `limit_by_user()` resolves verified active `AccUser` identity either from `g.current_acc_user` or from `flask_login.current_user` during `Flask-Limiter`'s `before_request` hook (preventing shared-IP collisions across distinct authenticated users without trusting spoofable headers), falling back to `ip_rate_limit_key()` for unauthenticated, inactive, unverified, or non-`AccUser` requests.
  - `create_app()` invokes `validate_rate_limit_config(app.config, require_persistent_storage_in_prod=True)`, failing closed at startup if `ACCOUNTS_ENV=production` lacks persistent Redis storage (`REDIS_URL` / `ACCOUNTS_REDIS_URL` — `OQ-INF-003`) or uses a non-`accounts_*` key prefix so multi-worker `gthread` Gunicorn enforces shared limits across workers:
    - Login (`POST /auth/login`): `10 / minute` per IP + hashed identifier (`ACCOUNTS_RL_LOGIN`) with account lockout escalation after consecutive failures.
    - OTP Request (`POST /auth/forgot-password`, `POST /auth/verify-email/resend`): `60s` per-account DB cooldown + max `5 / hour` (`ACCOUNTS_RL_OTP_REQUEST`) + `10 / hour` per IP.
    - Path B Org Code Lookup (`POST /activation/request`): `5 / minute` (`ACCOUNTS_RL_ORG_CODE_LOOKUP`); exact `unique_code` lookup only, generic failure message (`"Organization unavailable for activation request"`) so active org codes cannot be enumerated.

- **Append-Only Audit Logging (`accounts/security/audit.py`):**
  - `record_audit_event()`, `record_rbac_denied()`, and `record_auth_security_event()` persist to `acc_audit_log` (`AccAuditLog`), recursively redacting sensitive keys (`password`, `otp`, `secret`, `token`, `cookie`, `authorization`, `code_verifier`, `signature`, `hash` — while allowlisting integer `token_version`) and inline `Bearer` / secret assignments.
  - Security denial/auth logs use `standalone=True` (short-lived isolated `Session(bind=db.engine)`) so audit entries survive request `abort(401/403)` / `db.session.rollback()` without committing unrelated dirty business objects in `db.session`; transactional business audits use `standalone=False` to commit/roll back atomically with the caller transaction.
  - Append-only enforcement operates at both ORM and Accounts-engine SQL layers: scoped ORM `before_update`, `before_delete`, and `do_orm_execute` guards (`audit.py`) plus `acc_engine` Layer 3 `before_execute` AST inspection and Layer 4 `before_cursor_execute` SQL inspection (`db_guard.py`) raise `AuditLogImmutableError` on ORM flushes, Core `AccAuditLog.__table__` updates/deletes, separate `Session(bind=db.engine)` instances, destructive SQLAlchemy DDL AST (`DropTable`, `DropIndex`, `DDL(...)`), and raw SQL `UPDATE`/`DELETE`/`REPLACE`/`TRUNCATE`/`DROP`/`ALTER`/`RENAME`/`CREATE TRIGGER` targeting `acc_audit_log`. Schema migrations run exclusively through the `ContextVar`-scoped `accounts_migration_ddl_context()` inside `accounts/migrations/env.py` (which preserves Alembic `acc_audit_log` creation/downgrade while still blocking CRM mutations and `acc_audit_log` row DML/truncation). Direct database connections outside `acc_app`'s guarded SQLAlchemy engine remain outside application-level listeners under shared `crm_db` credentials (`OQ-FE-001`).

### 2.3 OAuth 2.0 PKCE (`S256`) & Verified Linking Rules (`ADR-008`)
- Mirrors CRM [services/oauth_service.py](file:///e:/projects/CRM%20GlassEntials/services/oauth_service.py) provider endpoints (`_MS_TENANT = "common"`, `#EXT#` external-guest rejection) while adding **mandatory PKCE (`code_challenge_method="S256"`) and cryptographic Microsoft OIDC verification**:
  1. Generate `state`, `nonce`, and `code_verifier`; compute `code_challenge = base64url_nopad(sha256(code_verifier))`.
  2. Redirect to Google/Microsoft authorize endpoint with Accounts-exclusive redirect URI (`https://accounts.glassentials.in/auth/{google,microsoft}/callback`).
  3. On callback: consume `SESSION_OAUTH_TX_KEY` once and validate `state` via `secrets.compare_digest` (replay protection), send `code_verifier` during code exchange, verify non-empty subject ID, and check verified email:
     - **Google:** Validate `email_verified is True` from `userinfo` and non-empty `sub`.
     - **Microsoft (`/common/v2.0`):** Cryptographically verify `id_token` RSA signature against Microsoft's trusted JWKS (`discovery/v2.0/keys`), strict `alg` allowlist (`RS256`/`RS384`/`RS512`), `aud == client_id`, valid UUID `tid` with matching `iss == https://login.microsoftonline.com/{tid}/v2.0`, `exp`, `iat`, and `secrets.compare_digest` `nonce` validation (never decoding/trusting unverified JWT claims or assuming Graph `/me` supplies `email_verified`). Cross-check `#EXT#` B2B guest markers across both verified OIDC claims and Graph `/v1.0/me`. When Microsoft verified OIDC claims cannot establish verified email (`email_verified is True` or verified `xms_edov`), new Microsoft users are provisioned with `email_verified_at = NULL`, remain unauthenticated, and must prove email ownership via keyed HMAC-SHA256 Email OTP before session login.
  4. Resolution rules:
     - **Match in `acc_oauth_identity(provider, subject_id)`:** Enforce `is_active` and verified `email_verified_at` (routing unverified Microsoft identities to Email OTP verification instead of logging in) before signing in.
     - **Unlinked `subject_id`, matching `acc_user.email`:** Do **not** blindly merge; require explicit **Link Identity Confirmation** (`POST /auth/oauth/link-confirm` with password or Email OTP), preserving `email_verified_at = NULL` if email ownership remains unverified.
     - **Email mismatch / already linked to another `acc_oauth_identity` of same provider (`uq_acc_oauth_user_provider`):** Reject with `409 Conflict` and record `oauth.link.conflict` in `acc_audit_log`.
     - **No matching `acc_user`:** Provision new `acc_user` (`email_verified_at=now` only when email verification is proven, `password_hash=NULL`) + `acc_oauth_identity`, or route unverified Microsoft accounts to Email OTP verification.

---

## 3. Strengthened Multi-Layer CRM Read-Only Security Boundary (`ADR-005` — R-09 Remediation)

Because `ADR-005` requires CRM and Accounts to share the `crm_db` database and credentials initially, MySQL user privileges (`GRANT`) alone do **not** isolate writes. Furthermore, SQLAlchemy ORM `before_flush` listeners **only** inspect Unit-of-Work ORM model flushes and do **not** catch Core SQL (`insert()`, `update()`, `delete()`), bulk ORM queries (`Query.update()`, `Query.delete()`), `text("UPDATE ...")`, or raw DBAPI connections.

Accounts therefore enforces a **5-layer architectural + runtime + CI boundary** and explicitly documents the remaining shared-credential limits:

### Layer 1: Dedicated Read-Only Repository Interface (`accounts/repositories/crm_reader.py`)
- Business services (`activation`, `dashboard`, `accounting/crm_sync`) are **architecturally prohibited** from querying or mutating CRM ORM classes directly.
- All CRM reads flow exclusively through `CRMReaderRepository`, which:
  - Always requires and injects `crm_organization_id` (`acc_organization.crm_organization_id`), returning `None` / empty / `PermissionError` if unlinked.
  - Returns **immutable frozen dataclasses (DTOs)** (e.g., `CRMOrganizationDTO`, `CRMCustomerDTO`, `CRMInvoiceDTO`) detached from `model.db.session` — never returning live mutable CRM ORM entities.

### Layer 2: Scoped ORM Flush Protection (`before_flush` Event Guard)
- Because `ADR-005-A1` uses shared `model.db` from root [model.py](file:///e:/projects/CRM%20GlassEntials/model.py), `before_flush` MUST be scoped strictly to active Accounts contexts/engines (`has_app_context() and current_app.config.get("ACCOUNTS_READONLY_CRM_GUARD", False)` OR `session.get_bind() in _GUARDED_ENGINES`) so CRM operations are **never** blocked even when both apps run in one process.
- When active, any object in `session.new | session.dirty | session.deleted` whose mapped table name does **not** begin with `"acc_"` immediately aborts flush and raises `CRMWriteForbiddenError`.

### Layer 3: Scoped ORM Bulk & Core/Engine AST Protection (`do_orm_execute` + `before_execute`)
- Attach `@event.listens_for(db.session, "do_orm_execute")` (scoped by `_is_accounts_guard_active(execute_state.session)`):
  - Rejects (`CRMWriteForbiddenError`) ORM `insert`, `update`, `delete` statements (`is_update`, `is_delete`, `is_insert`) targeting any non-`acc_` mapper or table.
- Attach `@event.listens_for(acc_engine, "before_execute")` specifically onto Accounts' own Flask-SQLAlchemy engine instance (`with acc_app.app_context(): acc_engine = db.engine`), leaving CRM's engine untouched:
  - Inspects SQLAlchemy `ClauseElement` ASTs (`Insert`, `Update`, `Delete`, `CreateTable`, `DropTable`, `CreateIndex`, `DropIndex`) directly via `isinstance(...)` and `clauseelement.table.name` — zero fragile regex needed for Core/ORM constructs — and rejects any write/DDL on non-`acc_` tables (and rejects `DropTable` / `Alter` against CRM tables deterministically).

### Layer 4: Engine `before_cursor_execute` Fail-Closed SQL Guard & Architectural Boundaries
- Attached specifically onto `acc_engine` (`before_cursor_execute`) for raw `text()`, `exec_driver_sql()`, CTE writes (`WITH ... UPDATE`), multi-statement `;` strings, or stored procedure calls (`CALL`):
  - Strips SQL comments and string literals safely, rejects multi-statement SQL (`;`) by default, allows single clean read-only statements (`SELECT` without `INTO OUTFILE`/`INTO DUMPFILE`, `SHOW`, `EXPLAIN`, `PRAGMA`, transaction control `BEGIN`/`COMMIT`/`ROLLBACK`/`SAVEPOINT`/`RELEASE`), and for any mutating DML/DDL checks the target table strictly starts with `acc_` (specifically permitting `acc_*` and `acc_alembic_version`; blocking `alembic_version`, `organization`, `user`, etc. — plus rejecting ambiguous/unrecognized mutating SQL paths fail-closed).
- Note on Alembic migrations: `accounts/migrations/env.py` connects using an isolated migration engine (or explicitly validates `acc_*` DDL only), while runtime `before_execute` / `before_cursor_execute` strictly protect `acc_app`'s engine even outside `app_context`.
- Root CRM models remain untouched in [model.py](file:///e:/projects/CRM%20GlassEntials/model.py); `accounts/` services never call `db.engine.raw_connection()` or direct `pymysql.connect()` (verified via CI static AST checks).

### Layer 5: Automated CRM Write-Guard Test Suite (`accounts/tests/test_crm_readonly_guard.py`)
Must explicitly verify that `CRMWriteForbiddenError` is raised on **all vectors**:
1. **ORM `insert`/`update`/`delete` attempts** (`before_flush` triggers on CRM models).
2. **SQLAlchemy Core DML** (`sa.insert(User.__table__)`, `sa.update(Organization.__table__)`, `sa.delete(...)` caught by `before_execute` AST guard).
3. **Bulk ORM / Core 2.0 operations** (`db.session.execute(update(Organization)...)`, `db.session.query(Customer).delete()` caught by `do_orm_execute` + `before_execute`).
4. **Raw `text()` & driver SQL writes** (`db.session.execute(text("UPDATE user SET ..."))`, CTE `WITH x AS (...) DELETE FROM organization`, multi-statement `"SELECT 1; DELETE FROM user;"`, `"CALL proc()"` caught fail-closed by `before_cursor_execute`).
5. **Coexistence & Positive Reads:** `CRMReaderRepository` reads succeed cleanly inside `acc_app`, AND legitimate ORM/Core writes to CRM models inside `crm_app` in the **same test process** succeed unimpeded!

### Explicit Shared-Credential Architectural Limitation (Honest Disclosure)
Under `ADR-005` & `ADR-005-A1` (shared `crm_db` credentials + shared root `model.py`):
- **What IS guaranteed:** Supported SQLAlchemy execution paths on Accounts' engine/session (ORM, bulk, Core AST, and raw SQL executed through `acc_app`'s SQLAlchemy engine) block mutations to CRM-owned tables.
- **What CANNOT be guaranteed:** Any code calling raw `pymysql.connect()` or `engine.raw_connection().cursor().execute(...)` outside SQLAlchemy engine events, or executing mutating MySQL stored procedures, inherits the shared MySQL user's full privileges. Shared MySQL credentials cannot provide MySQL server-level read-only enforcement (`OQ-FE-001` recommends a future least-privilege MySQL user `crm_accounts_app`).

---

## 4. Network, Transport & Perimeter Controls

- **Flask-WTF CSRFProtect:** Active globally on all non-read (`POST`/`PUT`/`PATCH`/`DELETE`) forms and AJAX JSON endpoints (`X-CSRFToken`). Zero CSRF exemptions are permitted for browser-facing Accounts routes (`ADR-004` Path A handoff landing uses `GET` signed token redirect -> session CSRF-protected confirmation/POST if linking confirmation is needed, never mutating via unsigned GET!).
- **Flask-Talisman Security Headers:**
  - Strict `Content-Security-Policy` (`default-src 'self'`, disallow inline un-nonced script execution).
  - `Strict-Transport-Security: max-age=63072000; includeSubDomains; preload`
  - `X-Frame-Options: DENY`
  - `X-Content-Type-Options: nosniff`
  - `Referrer-Policy: strict-origin-when-cross-origin`
- **ProxyFix (`werkzeug.middleware.proxy_fix.ProxyFix`):** `x_for=1, x_proto=1, x_host=1, x_port=1` behind localhost Nginx (`127.0.0.1:8002`) so `url_for(..., _external=True)` generates `https://accounts.glassentials.in/...` OAuth callback URLs accurately.

---

## 7. Phase 5 CRM ↔ Accounts Handoff & Unlink Controls (Implemented)

- **Signed CRM Handoff (`utils/accounts_handoff.py` + `accounts/activation/handoff.py`):** HMAC-SHA256 compact tokens (`iss="glassentials-crm"`, `aud="glassentials-accounts"`, `handoff_type in {path_a_activate, path_b_approve}`, `jti`, `iat`, `exp`, `crm_org_id`, `crm_user_id`), strictly bounded `ttl_seconds <= 120`, verified in constant time against `CRM_ACCOUNTS_HANDOFF_SECRET` + optional rotation fallback `CRM_ACCOUNTS_HANDOFF_SECRET_PREVIOUS`, and atomically single-use consumed in `acc_handoff_nonce` (`uq_acc_handoff_jti`) before activation or approval.
- **Anti-Hijack & Identity Resolution:**
  - Case 3 (`AccUser` exists with verified matching email and `crm_user_id IS NULL`) pauses for explicit signed confirmation + fresh password/HMAC-OTP re-authentication (`/activation/link-confirm`) before binding `crm_user_id`.
  - Case 4 (`crm_user_id` vs email cross-link mismatch) fails closed (`409` + `activation.identity_conflict` audit).
  - Case 5 (`crm_linked` org already exists and actor lacks active Accounts membership) blocks auto-join (`409`) without creating orphan `AccUser` accounts.
  - Path B (`POST /activation/request`) uses exact-match `unique_code`, generic non-enumerating errors, and dedicated `ACCOUNTS_RL_ORG_CODE_LOOKUP` rate limiting.
- **CRM Unlink, Lifecycle & Boundary Enforcement (`OQ-PO-002` / `OQ-PO-008` Provisional Defaults — PO Approval Pending):**
  - Self CRM unlink (`POST /auth/account/crm/unlink`) requires current password or HMAC OTP re-authentication (and invalidates the CRM status cache); Admin unlink (`POST /memberships/<id>/unlink-crm`) requires `members.change_role` RBAC and target hierarchy checks (`can_manage_member_target`).
  - **Authenticated-Request Deactivation Boundary (`@acc_login_required` + `@require_active_org`):** Enforces `ACCOUNTS_CRM_USER_DEACTIVATION_POLICY` (`alert_only` default or `suspend_crm_memberships`; unsupported values fail closed `403`). Active CRM status lookups use a bounded active-only cache (`ACCOUNTS_CRM_STATUS_REVALIDATE_SECONDS`, default `30s`, max `300s`, `0` for per-request); inactive CRM statuses and lookup failures are never cached. Under `suspend_crm_memberships`, non-sole-owner `CRM_LINKED` memberships are suspended automatically while the last active Owner and `accounts_only` memberships are preserved; CRM lookup failures fail closed (`403`, `crm_identity_unverifiable`) on `CRM_LINKED` workspace routes while recovery/exit routes (`/auth/account`, `/organizations/select`, `/organizations/switch`) remain accessible with zero redirect loops.
  - **Workspace Suspension Boundary (`@require_active_org` + `@require_acc_permissions`):** `sync_crm_org_lifecycle_state()` snapshots `crm_sync_enabled` into `acc_org_workspace.crm_sync_pre_suspend_enabled` before pausing so manually disabled sync never re-enables on CRM restoration. `pause_sync_allow_readonly` allows read-only permissions (and Owner recovery `org.archive` / `subscription.manage`) while blocking mutating operations (`403`); `pause_sync_lock_non_owners` locks all non-owner members (`403`) while Owners retain administrative/recovery access (`crm_sync.import` blocked). Standalone `accounts_only` workspaces remain unaffected and unsupported policy values fail closed.
