# GlassEntials Accounts Portal — Phased Implementation Plan (Phases 0–9)

**Target System:** GlassEntials Accounts (`https://accounts.glassentials.in`)  
**Repository Placement:** `accounts/` inside `e:\projects\CRM GlassEntials`  
**Document Type:** Engineering Execution Roadmap (Pre-Implementation Planning Only)  
**Companion Documents:** [ARCHITECTURE.md](./ARCHITECTURE.md) · [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) · [RBAC_MATRIX.md](./RBAC_MATRIX.md) · [SRS.md](./SRS.md) · [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md)

---

## 1. Execution Principles

1. **Sequential Gate Discipline:** Phase 0 (VPS & PO sign-offs) and Phase 1 (Core skeleton & Alembic isolation) must pass verification gates before tenant/activation/accounting modules are built.
2. **Zero CRM Regression Guarantee:** Every phase enforces CRM table preservation via `acc_*` prefixing, `acc_alembic_version`, `CRMReaderRepository`, and `before_flush` write guards.
3. **Production-First Security Baseline:** Argon2id, PKCE (`S256`), E.164 normalization, `token_version` revocation, and host-only cookies ship from Day 1 — never bolted on later.

---

## 2. Phase Roadmap (Phases 0–9)

| Phase | Name | Key Deliverables | Hard Prerequisites / Exit Gates |
| :--- | :--- | :--- | :--- |
| **Phase 0** | **Architecture, VPS Preflight & PO Sign-Off** | 1. Live VPS `ss -tlnp`, `/etc/nginx/sites-enabled/*`, `/etc/systemd/system/*` check (`OQ-INF-001`)<br>2. Live `crm_db` `information_schema.TABLES` engine/collation check (`OQ-INF-004`)<br>3. Redis (`OQ-INF-003`) & SMTP (`OQ-PO-007`) verification<br>4. PO sign-off on `OQ-PO-001..005` (`Proposed ADR-013`, `[PO]` RBAC cells, Path B CRM surface, suspension rule, OAuth callback URIs) | All Critical `OQ-INF-*` and `OQ-PO-*` resolved before DDL or auth deployment |
| **Phase 1** | **Package Skeleton, Config, Migrations & Read Guard** | 1. Create `accounts/` skeleton (`app.py` factory, `wsgi.py`, `config.py`, `extensions.py`)<br>2. Startup config fail-closed validator (`ACCOUNTS_SECRET_KEY`, `CRM_ACCOUNTS_HANDOFF_SECRET`)<br>3. Core models (`acc_user`, `acc_oauth_identity`, `acc_password_reset_otp`, `acc_organization`, `acc_org_workspace`, `acc_org_member`, `acc_invitation`, `acc_activation_request`, `acc_handoff_nonce`, `acc_audit_log`)<br>4. `accounts/migrations/` with `version_table="acc_alembic_version"` + `include_object` + initial DDL<br>5. `CRMReaderRepository` + `before_flush` `CRMWriteForbiddenError` guard | `test_migrations_isolation.py` proves 0 CRM DDL ops; `test_crm_readonly_guard.py` passes; staging MySQL `upgrade`/`downgrade`/`upgrade` clean |
| **Phase 2** | **Security Core & 5-Role RBAC Enforcement** | 1. Implement `accounts/security/permissions.py` matching [RBAC_MATRIX.md](./RBAC_MATRIX.md)<br>2. Implement `@acc_login_required` (`token_version` check), `@require_active_org` (`pending_owner`/suspended block), `@require_acc_permissions`<br>3. Rate limit helpers (`Flask-Limiter`) & audit logger (`acc_audit_log`) | Unit + integration suite verifies all 5 roles, `pending_owner` 403 locks, and cross-org IDOR protection |
| **Phase 3** | **Identity, Public Registration, Logins, PKCE OAuth & Email OTP** | 1. Public registration + Email OTP (`email_verify`) + Argon2id + E.164 mobile normalization<br>2. Email+Password & Mobile+Password login + optional Email 2FA<br>3. Google & Microsoft OAuth 2.0 with PKCE (`S256`), `state`, `#EXT#` rejection, and `acc_oauth_identity` linking<br>4. Email OTP password recovery (10m TTL, 5 tries cap, `token_version` bump, anti-enumeration) | All auth, OTP brute-force, PKCE state tampering, and OAuth linking tests pass |
| **Phase 4** | **Organizations, Switcher, Business Creation & Invitations** | 1. `accounts_only` business creation + Creator vs Designated Owner (`acc_invitation` + `pending_owner`)<br>2. Team membership UI & routes (invite, accept, role change, suspend, last-owner protection)<br>3. Organization / Business Switcher UI (active card, role-gated links, session-only switch POST)<br>4. Private org logo upload/serving (Pillow validation if enabled per `OQ-PO-009`) | Multi-tab switcher concurrency test passes with 0 CRM `user`/`employee` DB mutations |
| **Phase 5** | **CRM Activation Integration (Path A & Path B)** | 1. CRM-side minimal additive hook (`routes/org.py`): signed Path A handoff generator & Path B approval UI/endpoint (per `OQ-PO-001`)<br>2. Accounts Path A consumer: HMAC-SHA256 verify, TTL `<=120s`, `acc_handoff_nonce` replay guard, live CRM Admin verify, 5-case identity resolution, idempotency<br>3. Accounts Path B consumer: exact `unique_code` request + CRM Admin approval handoff + Owner invite flow | Full Path A (all 5 identity cases + replay) & Path B (`unique_code` anti-hijack, duplicate 409, `pending_owner`) tests pass |
| **Phase 6** | **Accounting Core Foundation (`acc_plan`, `acc_subscription`, COA, Fiscal Years)** | 1. Implement approved `Proposed ADR-013` subscription schema (`acc_plan` / `acc_subscription`) & Switcher Subscription management view<br>2. Implement `acc_fiscal_year`, `acc_accounting_period` (open/closed/locked), `acc_account_group`, `acc_ledger_account` (default Indian SME COA template) | Unbalanced period/COA constraints validated in MySQL InnoDB tests |
| **Phase 7** | **Double-Entry Journals, Vouchers & Financial Statements** | 1. `acc_voucher` & `acc_journal_entry` / `acc_journal_line` (`DECIMAL(14,2)`), strict `SUM(debit) == SUM(credit)` atomic posting inside `SELECT ... FOR UPDATE`<br>2. Closed-period protection, reversal vouchers, immutable audit trail<br>3. Trial Balance, P&L, Balance Sheet, Party Ledger views | Concurrency & precision tests prove zero rounding drift and zero posting to locked periods |
| **Phase 8** | **One-Way CRM Financial Read & Sync (`acc_crm_sync_ledger`)** | 1. Read-only CRM customer/vendor/order/invoice/payment/expense dashboards via `CRMReaderRepository`<br>2. Idempotent one-way import into `acc_voucher`/`acc_journal_entry` tracked via `acc_crm_sync_ledger`<br>3. Automatic sync pause when linked CRM org is `SUSPENDED`/`ARCHIVED` (`OQ-PO-002`) | Idempotency tests prove re-sync creates zero duplicate vouchers and CRM tables stay untouched |
| **Phase 9** | **End-to-End Security Review, Staging MySQL Validation & Go-Live** | 1. Full staging MySQL 8.0 deployment verification (`crm_db` clone + CRM & Accounts running side-by-side on ports `8000` + `8002`)<br>2. Penetration/security checklist (CSRF, IDOR, OTP rate limit, cookie isolation, OAuth callback verification, error leakage)<br>3. Production deployment & smoke verification | Zero failing security tests; live health checks `200 OK`; CRM regression suite green |

---

## 3. Comprehensive Testing Strategy

| Test Suite File | Scope & Critical Assertions |
| :--- | :--- |
| `accounts/tests/test_migrations_isolation.py` | Runs Alembic `compare_metadata` against a DB containing all CRM tables + `alembic_version`; asserts `include_object` emits **0** ops for CRM tables and `acc_alembic_version` upgrades/downgrades cleanly. |
| `accounts/tests/test_crm_readonly_guard.py` | Attempts `insert`/`update`/`delete` on CRM tables via `acc_db.session` and verifies `before_flush` raises `CRMWriteForbiddenError` before SQL reaches MySQL. |
| `accounts/tests/test_auth_and_otp.py` | Tests Argon2id hashing, E.164 phone normalization collisions, Email OTP `10m` expiry, `5`-attempt lock, `60s` cooldown, IP/email rate limiting, `token_version` session invalidation, and non-enumerating errors. |
| `accounts/tests/test_oauth_pkce_linking.py` | Tests PKCE `code_verifier`/`S256` challenge validation, `state` mismatch rejection, `#EXT#` rejection, verified-email linking prompt, and duplicate subject conflict (`409`). |
| `accounts/tests/test_business_switcher_rbac.py` | Exercises every cell of [RBAC_MATRIX.md](./RBAC_MATRIX.md) across all 5 roles, `pending_owner` `403` locks, cross-tenant IDOR access attempts (`org_A` vs `org_B`), last-owner removal block, and zero CRM DB mutation on switch. |
| `accounts/tests/test_org_activation.py` | Tests Path A signed handoff (TTL, replay via `acc_handoff_nonce`, non-admin CRM rejection, all 5 identity resolution cases, idempotency), Path B (`unique_code` alone denied, duplicate org `409`, CRM Admin approval + Owner invite acceptance). |
| **Existing CRM Regression Suite** | Re-runs existing CRM tests (`pytest` / `unittest`) to confirm CRM `routes/accounts.py`, `routes/org.py`, auth, and WhatsMarketing remain 100% unaffected. |

---

## 4. Production Deployment Sequence & Rollback Plan

### 4.1 Exact Deployment Order (After Phase 9 Sign-Off)
1. **Live Preflight & Backup:** Verify `ss -tlnp` confirms port `8002` free (`OQ-INF-001`), inspect `crm_db` engines (`OQ-INF-004`), and take a timestamped `mysqldump` snapshot of `crm_db`.
2. **Provision Secrets & Directories:** Create `ACCOUNTS_UPLOAD_FOLDER`, provision distinct `ACCOUNTS_SECRET_KEY` and shared `CRM_ACCOUNTS_HANDOFF_SECRET` in both CRM and Accounts configs, verify Google/Microsoft callback URIs (`OQ-PO-005`).
3. **Run Isolated Accounts Migrations:** Run `alembic -c accounts/migrations/alembic.ini upgrade head`; confirm `acc_alembic_version` advanced and CRM `alembic_version` + CRM tables remain untouched.
4. **Start `accounts.service`:** Install systemd unit binding `127.0.0.1:8002` (`gthread`), verify local loopback health (`curl http://127.0.0.1:8002/health`).
5. **Enable Nginx & TLS:** Add `accounts.glassentials.in` Nginx vhost, run `nginx -t`, issue Let's Encrypt TLS certificate, reload Nginx, and verify cookie isolation + security headers.
6. **Deploy Minimal CRM Hook (if not already deployed in step 2):** Update CRM config with `CRM_ACCOUNTS_HANDOFF_SECRET` and restart `crm.service` during maintenance window; run smoke tests on both `glassentials.in` and `accounts.glassentials.in`.

### 4.2 Safe Rollback Plan (Zero Data-Destructive CRM Impact)
- **Rollback Accounts Application:** `systemctl stop accounts.service` and disable the `accounts.glassentials.in` Nginx server block (`rm /etc/nginx/sites-enabled/accounts && nginx -t && systemctl reload nginx`). CRM on port `8000` continues running unaffected.
- **Rollback Accounts Schema (Only If Required):** Run `alembic -c accounts/migrations/alembic.ini downgrade <prev_rev>` strictly on `acc_alembic_version` (touching only `acc_*` tables) or restore pre-deploy `crm_db` backup if pre-launch. Never run destructive `DROP` on any CRM table.
