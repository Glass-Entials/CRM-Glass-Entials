# GlassEntials Accounts — Phase 3 Implementation Report (Authentication, HMAC OTP, Email 2FA & PKCE OAuth)

**Date:** 2026-12-16

**Branch:** `feat/accounts-phase3-authentication` (branched from `feat/accounts-phase2-security-rbac` @ `14d660ede8ed374e4262f9668de26ccd6ea432fc`)

**Scope:** Implementation of Accounts Phase 3 (`docs/accounts/IMPLEMENTATION_PLAN.md`, `SECURITY_MODEL.md`, `ARCHITECTURE.md`). Phase 4 organization creation/invitations/switcher and Phase 5 CRM activation were **NOT** started.

---

## 1. Files Created & Modified

### Created Files
1. [`accounts/auth/__init__.py`](../../accounts/auth/__init__.py) — `acc_auth` Flask blueprint (`url_prefix="/auth"`).
2. [`accounts/auth/forms.py`](../../accounts/auth/forms.py) — Input normalization and validation (`normalize_email`, `normalize_phone_e164` for Indian 10/12-digit and E.164 phones, `validate_full_name`, `validate_password_strength`, `normalize_otp_code`, `is_safe_next_url`).
3. [`accounts/auth/services.py`](../../accounts/auth/services.py) — Argon2id hashing/rehash-on-login (`time_cost=2`, `memory_cost=65536`, `parallelism=1`), keyed HMAC-SHA256 Email OTP issuance & verification (`10 min` TTL, `60s` cooldown, `5` attempt lockout, prior active invalidation), registration with non-enumerating duplicates, email/E.164 mobile login, optional & configurable mandatory Email 2FA (`ACCOUNTS_REQUIRE_MANDATORY_2FA`), and atomic password recovery + `revoke_all_user_sessions(..., commit=False)` global session revocation.
4. [`accounts/auth/oauth.py`](../../accounts/auth/oauth.py) — Google & Microsoft (`common` tenant) OAuth 2.0 Authorization Code + PKCE (`S256`), single-use `state` and `nonce` replay protection, cryptographic Microsoft OIDC `id_token` validation via Microsoft JWKS (`RS256`/`RS384`/`RS512`, `aud`, `tid`/`iss`, `exp`, `iat`, `nonce` — never decoding unverified JWT claims or trusting Graph `/me` `email_verified`), `#EXT#` external guest rejection, safe Email OTP verification flow for unverified Microsoft users before setting `email_verified_at`, explicit password/OTP confirmation before linking an existing `AccUser`, and `409 Conflict` blocking for conflicting same-provider links.
5. [`accounts/auth/routes.py`](../../accounts/auth/routes.py) — Web routes: `/auth/register`, `/auth/verify-email`, `/auth/verify-email/resend`, `/auth/login`, `/auth/2fa`, `/auth/2fa/resend`, `/auth/2fa/toggle`, `/auth/forgot-password`, `/auth/reset-password`, `/auth/logout`, `/auth/<provider>/login`, `/auth/<provider>/callback`, `/auth/oauth/link-confirm`, `/auth/oauth/link-send-otp`, `/auth/account`.
6. [`accounts/utils/__init__.py`](../../accounts/utils/__init__.py) & [`accounts/utils/email.py`](../../accounts/utils/email.py) — Transactional SMTP + pluggable `acc_mail_sender` email delivery without logging OTP codes, passwords, or raw tokens.
7. [`accounts/static/css/accounts_auth.css`](../../accounts/static/css/accounts_auth.css) — Standalone CSP-compliant stylesheet matching CRM Lead visual language (`Inter`, `Playfair Display`, `#f8fafc` background, `#0f172a` text, `#64748b` muted text, `#1d4ed8` primary actions, `#e2e8f0` card borders).
8. `accounts/templates/auth/*` (`base_auth.html`, `login.html`, `signup.html`, `verify_email.html`, `forgot_password.html`, `reset_password.html`, `two_factor.html`, `oauth_link_confirm.html`, `account.html`).
9. `accounts/templates/emails/*` (`verify_email.{html,txt}`, `password_reset.{html,txt}`, `login_2fa.{html,txt}`, `security_notice.{html,txt}`).
10. [`accounts/tests/test_auth_and_otp.py`](../../accounts/tests/test_auth_and_otp.py) & [`accounts/tests/test_oauth_pkce_linking.py`](../../accounts/tests/test_oauth_pkce_linking.py) — End-to-end Phase 3 test suites using isolated SQLite DBs and mocked email/OAuth HTTP transports.
11. [`docs/accounts/PHASE_3_IMPLEMENTATION_REPORT.md`](./PHASE_3_IMPLEMENTATION_REPORT.md) — This report.

### Modified Files
12. [`accounts/config.py`](../../accounts/config.py) — Added Phase 3 defaults (`ACCOUNTS_PUBLIC_BASE_URL`, `ACCOUNTS_REQUIRE_MANDATORY_2FA`, OTP TTL/cooldown/max-attempt settings, `ACCOUNTS_MAIL_SUPPRESS_SEND`, Google/Microsoft OAuth config lookup).
13. [`accounts/app.py`](../../accounts/app.py) — Registered `acc_auth_bp`, added `/` index redirect, and permitted `https://fonts.googleapis.com` / `https://fonts.gstatic.com` under Talisman CSP while keeping strict `'self'` (zero `'unsafe-inline'`).
14. [`docs/accounts/IMPLEMENTATION_PLAN.md`](./IMPLEMENTATION_PLAN.md) — Updated Phase 3 implementation status.
15. [`requirements.txt`](../../requirements.txt) — Added pinned `PyJWT[crypto]==2.8.0` dependency required for Microsoft OIDC JWKS RSA signature verification in `accounts/auth/oauth.py`.

*(Root `model.py`, existing CRM routes, CRM templates, CRM CSS, and migrations were NOT modified; all required Phase 3 schema fields and enums already existed from Phase 1/1.2.)*

---

## 2. Security & Architecture Highlights

1. **Identity Isolation (`ADR-002`):** Accounts authentication operates exclusively against `AccUser` and `accounts_session`. CRM `User` credentials cannot log into Accounts, and CRM templates/auth are untouched.
2. **Argon2id + Keyed HMAC-SHA256 OTP (`ADR-009`):** Passwords use Argon2id (`time_cost=2, memory_cost=65536, parallelism=1`) with constant-time dummy verification on missing accounts. Email verification, password recovery, and 2FA OTPs use CSPRNG 6-digit codes hashed with `ACCOUNTS_OTP_HMAC_SECRET` (`{purpose}:{acc_user_id}:{email}:{otp_nonce}:{otp_code}`), 10-minute TTL, 60-second resend cooldown, 5-attempt lockout, and single-use invalidation.
3. **Global Session Revocation:** `confirm_password_reset()` updates `password_hash`, marks the reset OTP used, and invokes Phase 2 `revoke_all_user_sessions(..., commit=False)` in one atomic transaction so every active session token version fails `@acc_login_required` immediately.
4. **OAuth PKCE `S256`, Cryptographic Microsoft OIDC & Linking Safeguards (`ADR-008`):** Every Google and Microsoft flow generates a fresh `state`, `nonce`, and `code_verifier` (`S256` challenge) popped immediately on callback for replay resistance. Microsoft flows cryptographically validate `id_token` signature against Microsoft's JWKS (`RS256`/`RS384`/`RS512`), `aud`, tenant `iss` (`https://login.microsoftonline.com/{tid}/v2.0`), `exp`, `iat`, and `nonce`, without assuming Graph `/me` supplies `email_verified`; unverified Microsoft accounts remain unauthenticated (`email_verified_at=None`) until completing keyed HMAC Email OTP verification. Rejects Microsoft `#EXT#` B2B guest identities, requires explicit password or Email OTP confirmation before merging with an existing `AccUser`, and blocks same-provider subject conflicts with `409 Conflict`.
5. **Configurable Email 2FA (`OQ-PO-006`):** Users can opt into/out of Email 2FA at `/auth/2fa/toggle` with password confirmation; setting `ACCOUNTS_REQUIRE_MANDATORY_2FA=True` mandates 2FA across all password and OAuth logins and blocks disabling it.
6. **CSP, CSRF & Rate Limits:** All forms include Flask-WTF CSRF tokens, Talisman enforces strict `'self'` `script-src` with zero inline `<script>` or `<style>` tags in auth templates, and Flask-Limiter guards login/signup/OTP endpoints via `@limit_by_account`, `@limit_by_ip`, and `@limit_by_user`.

---

## 3. Verification Commands & Observed Results

| Check | Command | Outcome | Scope / Notes |
|---|---|---|---|
| **Clean Virtualenv Dependency Verification** | Fresh `venv`: `pip install -r requirements.txt`, `pip check`, `import jwt, cryptography, accounts.app, accounts.auth.oauth` + `accounts.app.create_app(...)` | **Passed (`exit 0`)** | Verified `PyJWT[crypto]==2.8.0` (`PyJWT 2.8.0`, `cryptography 51.0.1`, `PyJWK: True`), `No broken requirements found.`, and clean `accounts` app startup in an isolated virtual environment (temporary scratch venv removed after check). |
| **Syntax Compilation** | `python -m py_compile accounts/security/db_guard.py accounts/migrations/env.py accounts/auth/oauth.py accounts/auth/routes.py accounts/auth/services.py accounts/tests/test_business_switcher_rbac.py accounts/tests/test_migrations_isolation.py accounts/tests/test_oauth_pkce_linking.py` | **Passed (`exit 0`)** | All Phase 3 + targeted OIDC/DDL fix modules & test suites compile cleanly. |
| **Phase 3 Auth, OTP, OIDC OAuth + Full Accounts & CRM Regressions** | `python -m pytest -v -p no:cacheprovider accounts/tests/ tests/test_saas_csrf_security.py tests/test_oms_phase1_models.py` | **71 passed, 1 skipped** (`313.38s`) | Breakdown: **58 passed** across `accounts/tests/` (`test_app_factory.py` [4], `test_auth_and_otp.py` [6], `test_business_switcher_rbac.py` [7], `test_config.py` [13], `test_crm_readonly_guard.py` [7], `test_migrations_isolation.py` [4], `test_models.py` [11], `test_oauth_pkce_linking.py` [6]); **5 passed** in `tests/test_saas_csrf_security.py`; **8 passed** in `tests/test_oms_phase1_models.py`. **1 skipped:** `accounts/tests/test_mysql_validation.py` (requires `ACCOUNTS_TEST_MYSQL_URL` & `ACCOUNTS_ALLOW_DESTRUCTIVE_MYSQL_TEST=1`; no DB schema changes added in Phase 3). |

---

## 4. Remaining Work & Open Blockers

- **Subsequent Phases Not Started:** Phase 4 (Standalone Business Creation, Team Invitations, Rejoin Lifecycle & Business Switcher) and Phase 5 (CRM Organization Activation Path A & Path B) remain next.
- **External / Product Owner Blockers for UAT & Production:**
  - `OQ-PO-005`: Register live `https://accounts.glassentials.in/auth/google/callback` and `https://accounts.glassentials.in/auth/microsoft/callback` redirect URIs in Google Cloud & Azure AD consoles and provision production client credentials.
  - `OQ-PO-006`: Product Owner decision on setting `ACCOUNTS_REQUIRE_MANDATORY_2FA=True` globally in production.
  - `OQ-PO-007`: Provision live transactional SMTP credentials (`MAIL_SERVER`, `MAIL_PORT`, `MAIL_USERNAME`, `MAIL_PASSWORD`) for Accounts OTP emails.
  - `OQ-INF-003` / `OQ-INF-004`: Redis backend for production rate limiting and live `crm_db` preflight prior to Phase 9 rollout.
