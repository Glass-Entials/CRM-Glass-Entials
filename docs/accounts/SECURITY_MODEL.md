# GlassEntials Accounts Portal — Security Model & CRM Read-Only Enforcement

**Target Application:** GlassEntials Accounts (`https://accounts.glassentials.in`)  
**Scope:** Stage 2.1 authoritative security specification governing cryptography, authentication, session isolation, OAuth PKCE, signed CRM handoffs, CSRF/headers, rate limiting, and the multi-layer CRM read-only boundary (`ADR-002`, `ADR-004`, `ADR-005`, `ADR-007`, `ADR-008`, `ADR-009`).  
**Document Type:** Security Architecture & Engineering Contract (Zero Application Code Implemented)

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
- **Session Revocation (`token_version`):**
  - On login, `session["_acc_token_version"] = acc_user.token_version` is written to session.
  - Every `@acc_login_required` request loads `acc_user` and asserts `acc_user.is_active == True`, `acc_user.email_verified_at is not None`, and `session["_acc_token_version"] == acc_user.token_version`.
  - Password change, password reset via Email OTP, account suspension, and "Sign Out All Sessions" atomically increment `acc_user.token_version = acc_user.token_version + 1`.

### 2.2 Registration, Mobile Login & Enumeration Prevention
- **Email Normalization:** `email.strip().lower()`. Generic non-enumerating responses returned on forgot-password, resend-verification, and failed logins (`"Invalid credentials"` / `"If an account exists for that email, a code has been sent."`).
- **Canonical Phone Normalization (`phone_e164`):**
  - Strip whitespace, hyphens, parentheses, and dots.
  - If 10 digits matching `^[6-9]\d{9}$`, normalize to `+91<10-digits>`.
  - If 12 digits matching `^91[6-9]\d{9}$`, normalize to `+<12-digits>`.
  - Otherwise require explicit valid E.164 (`^\+[1-9]\d{6,14}$`). Empty values are normalized to Python `None` (`SQL NULL`) so `UNIQUE(phone_e164)` enforces uniqueness across non-null phones only.
- **Throttling (`Flask-Limiter` + Nginx):**
  - Production requires `REDIS_URL` (`OQ-INF-003`) so multi-worker `gthread` Gunicorn enforces shared limits across workers:
    - Login (`POST /auth/login`): `10 / minute` per IP + per identifier (Email or `phone_e164`) account lockout escalation after consecutive failures.
    - OTP Request (`POST /auth/forgot-password`, `POST /auth/verify-email/resend`): `60s` per-account DB cooldown + max `5 / hour` per account + `10 / hour` per IP.
    - Path B Org Code Lookup (`POST /activation/request`): `5 / minute` per IP and user; exact `unique_code` lookup only, generic failure message (`"Organization unavailable for activation request"`) so active org codes cannot be enumerated.

### 2.3 OAuth 2.0 PKCE (`S256`) & Verified Linking Rules (`ADR-008`)
- Mirrors CRM [services/oauth_service.py](file:///e:/projects/CRM%20GlassEntials/services/oauth_service.py) provider endpoints (`_MS_TENANT = "common"`, `#EXT#` external-guest rejection) while adding **mandatory PKCE (`code_challenge_method="S256"`)**:
  1. Generate `state` and `code_verifier`; compute `code_challenge = base64url_nopad(sha256(code_verifier))`.
  2. Redirect to Google/Microsoft authorize endpoint with Accounts-exclusive redirect URI (`https://accounts.glassentials.in/auth/{google,microsoft}/callback`).
  3. On callback: validate `state` via `secrets.compare_digest`, send `code_verifier` during code exchange, verify `email_verified is True` and non-empty subject ID (`sub` / Graph `id`).
  4. Resolution rules:
     - **Match in `acc_oauth_identity(provider, subject_id)`:** Authenticate linked `acc_user`.
     - **Unlinked `subject_id`, matching `acc_user.email`:** Do **not** blindly merge unless email is verified *and* user completes an explicit **Link Identity Confirmation** step (password verification or Email OTP) while logged in / staged cleanly in session.
     - **Email mismatch / already linked to another `acc_oauth_identity` of same provider (`uq_acc_oauth_user_provider`):** Reject with `409 Conflict` and record `oauth.link.conflict` in `acc_audit_log`.
     - **No matching `acc_user`:** Provision new `acc_user(email_verified_at=now, password_hash=NULL)` + `acc_oauth_identity` and route to Onboarding Hub (`0` memberships).

---

## 3. Strengthened Multi-Layer CRM Read-Only Security Boundary (`ADR-005` — R-09 Remediation)

Because `ADR-005` requires CRM and Accounts to share the `crm_db` database and credentials initially, MySQL user privileges (`GRANT`) alone do **not** isolate writes. Furthermore, SQLAlchemy ORM `before_flush` listeners **only** inspect Unit-of-Work ORM model flushes and do **not** catch Core SQL (`insert()`, `update()`, `delete()`), bulk ORM queries (`Query.update()`, `Query.delete()`), `text("UPDATE ...")`, or raw DBAPI connections.

Accounts therefore enforces a **5-layer architectural + runtime + CI boundary** and explicitly documents the remaining shared-credential limits:

### Layer 1: Dedicated Read-Only Repository Interface (`accounts/repositories/crm_reader.py`)
- Business services (`activation`, `dashboard`, `accounting/crm_sync`) are **architecturally prohibited** from querying CRM models directly.
- All CRM reads flow exclusively through `CRMReaderRepository`, which:
  - Always requires and injects `crm_organization_id` (`acc_organization.crm_organization_id`).
  - Returns **immutable frozen dataclasses (DTOs)** (e.g., `CRMCustomerDTO`, `CRMInvoiceDTO`, `CRMOrganizationDTO`) detached from any SQLAlchemy Session — never returning live ORM mapped instances.

### Layer 2: ORM Flush Protection (`before_flush` Event Guard)
- `accounts/security/db_guard.py` attaches `@event.listens_for(acc_db.session, "before_flush")`.
- Any object in `session.new | session.dirty | session.deleted` whose mapped table name does **not** begin with `"acc_"` immediately aborts flush and raises `CRMWriteForbiddenError`.

### Layer 3: SQLAlchemy Execution & Core/Bulk DML Guard (`before_cursor_execute` + `do_orm_execute`)
- Attach an engine-level listener `@event.listens_for(engine, "before_cursor_execute")` inside `accounts/security/db_guard.py` (bypassed *only* when explicitly running Alembic CLI against `acc_alembic_version` / `acc_*` DDL, OR validated cleanly even during runtime):
  - Inspect `statement.lstrip()` for mutating SQL statements (`INSERT`, `UPDATE`, `DELETE`, `REPLACE`, `ALTER`, `DROP`, `TRUNCATE`, `CREATE`, `RENAME`, `CALL`).
  - Extract target table identifier(s) and **reject (`CRMWriteForbiddenError`)** any write/DDL statement whose target is not prefixed with `acc_` (specifically permitting `acc_*` and `acc_alembic_version`, rejecting `alembic_version`, `organization`, `user`, `invoice`, `payment`, `expense`, `order_master`, etc.).
- Attach `@event.listens_for(acc_db.session, "do_orm_execute")` to intercept `execute_state.is_update` or `execute_state.is_delete` (SQLAlchemy 2.0 `update(Model)` / `delete(Model)` bulk ORM statements that bypass `before_flush`), aborting with `CRMWriteForbiddenError` whenever any non-`acc_` mapper is targeted.

### Layer 4: Static & Runtime Architectural Boundaries
- Forbid importing root `model.py` (`CRM` models) anywhere in `accounts/`. CRM table metadata stubs live solely in `accounts/models/crm_readonly.py` (never added to writable `acc_` business packages).
- Prohibit `db.engine.raw_connection()` or standalone `pymysql.connect()` calls inside `accounts/` (enforced via code review & automated CI AST/regex check).
- MySQL triggers are **not** used because triggers cannot easily distinguish `crm.service` vs `accounts.service` connections sharing the same DB user without adding CRM schema changes or connection-session variables in CRM code (violating zero-CRM-modification rules).

### Layer 5: Automated CRM Write-Guard Test Suite (`accounts/tests/test_crm_readonly_guard.py`)
Must explicitly verify that `CRMWriteForbiddenError` is raised on **all five vectors**:
1. **ORM `insert`/`update`/`delete` attempts** (`before_flush` triggers on CRM read stub).
2. **SQLAlchemy Core DML** (`sa.insert(crm_tbl)`, `sa.update(crm_tbl)`, `sa.delete(crm_tbl)` caught by `before_cursor_execute`).
3. **Bulk ORM / Core 2.0 operations** (`session.execute(update(CRMEntity)...)`, `session.query(CRMEntity).delete()` caught by `do_orm_execute` + `before_cursor_execute`).
4. **Raw `text()` SQL writes via SQLAlchemy session/engine** (`session.execute(text("UPDATE customer SET ..."))`, `text("DROP TABLE organization")` caught by `before_cursor_execute`).
5. **End-to-end negative regression during normal Accounts workflows** (public register, OAuth login, `accounts_only` org creation, org switching, Path A/B activation, and CRM read queries emit **0** write statements against CRM tables).

### Explicit Shared-Credential Architectural Limitation (Honest Disclosure)
Under `ADR-005` ("CRM and Accounts use the same MySQL database and same DB credentials initially"):
- **What IS guaranteed:** Any code executing through Accounts' SQLAlchemy `acc_db.session` or `acc_db.engine` (ORM, bulk, Core, and `text()`) cannot mutate CRM tables cleanly due to `before_flush`, `do_orm_execute`, and `before_cursor_execute`.
- **What CANNOT be guaranteed at the MySQL server level while credentials are shared:** A bug or compromise in Python that bypasses SQLAlchemy completely (e.g., direct `pymysql.connect()` or shelling out to `mysql`) or calls a write-capable MySQL stored procedure would hold the same MySQL `GRANT` privileges as CRM.
- **Recommended Non-Breaking Hardening Path (Future Optional Enhancement):** Once Accounts stabilizes, provision a dedicated MySQL user `crm_accounts_app` with `GRANT SELECT, INSERT, UPDATE, DELETE ON crm_db.acc_*` (plus DDL only via migration role) and `GRANT SELECT ON crm_db.<crm_tables>`. Zero code redesign is needed when switching credentials later.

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
