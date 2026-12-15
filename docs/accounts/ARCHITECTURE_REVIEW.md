# GlassEntials Accounts Portal — Stage 2.1 Architecture Remediation & Readiness Review

- **Scope:** Independent Principal Software Architect, Database Architect, and Application Security Review of all `docs/accounts/` deliverables against the existing GlassEntials CRM codebase (`e:\projects\CRM GlassEntials`).
- **Repository Baseline Recorded Pre-Edit:** Branch `main`, HEAD `b35af73deeaafd6622855a89049f6508457fdd31`, clean working tree prior to Stage 2.1 edits.
- **Execution Constraint:** Documentation-only remediation. Zero Python files, migrations, DB changes, Nginx configs, or systemd units were altered.

---

## 1. Stage 2 -> Stage 2.1 Technical Inconsistencies & Weaknesses Remediated

| ID | Finding / Defect Uncovered | Severity | Remediation Applied Across `docs/accounts/` |
| :--- | :--- | :---: | :--- |
| **R-09** | **ORM `before_flush` Alone Cannot Block Raw/Core/Bulk DB Writes:** Stage 2 claimed read-only protection via `CRMReaderRepository` + `before_flush`, which is bypassed by SQLAlchemy Core DML (`insert`/`update`/`delete`), 2.0 `do_orm_execute` bulk queries, `text()` SQL, and raw DBAPI connections under shared DB credentials (`ADR-005`). | **Critical** | Created [SECURITY_MODEL.md](./SECURITY_MODEL.md) defining a **5-layer read-only guard** (`CRMReaderRepository` DTOs + `before_flush` + `do_orm_execute` + `before_cursor_execute` DML check + CI static/test guards across all 5 write vectors) AND explicitly documented what shared MySQL credentials cannot enforce at the MySQL server grant layer (`OQ-FE-001`). |
| **R-10** | **Phone Column Naming Conflict:** `DATABASE_DESIGN.md` defined `acc_user.phone_number` while `ARCHITECTURE.md`, `SRS.md`, and normalized lookup contracts referenced `phone_e164`. | **High** | Unified every schema table, index (`uq_acc_user_phone_e164`), Mermaid ERD, API rule, and E.164 normalization contract (`NULL` on empty, default `+91` for 10 digits) strictly to **`phone_e164`**. |
| **R-11** | **Ambiguous OTP Cryptography:** Stage 2 left OTP hashing ambiguous (`Argon2id or keyed HMAC-SHA256`), without separating domain keys or per-row salts/nonces. | **High** | Standardized distinct cryptographic schemes in [SECURITY_MODEL.md](./SECURITY_MODEL.md) and [DATABASE_DESIGN.md](./DATABASE_DESIGN.md): **Argon2id** exclusively for passwords; **Keyed HMAC-SHA256** (`ACCOUNTS_OTP_HMAC_SECRET` + `otp_nonce` + `hmac.compare_digest`) for 6-digit OTPs (never plain SHA-256); **SHA-256** for `token_urlsafe(32)` invites; **HMAC-SHA256** (`CRM_ACCOUNTS_HANDOFF_SECRET`, `<=120s`, `acc_handoff_nonce`) for CRM handoffs; **PKCE `S256`** + session `state` for OAuth. |
| **R-12** | **Period-Management Bundling & Policy Ambiguity:** `RBAC_MATRIX.md` bundled period operations into one `periods.manage` key and lacked clear defaults vs open PO confirmations. | **High** | Split into 6 distinct actions (`fiscal_year.manage`, `period.view`, `period.close`, `period.lock`, `period.unlock`, `period.reopen` -> 25 total permissions), preserving `owner`-only `period.reopen`, `admin` blocked from `owner` assignment, `pending_owner` `403` locks, and providing explicit Recommended Safe Defaults for all 9 `[PO]` cells while marking them unapproved (`OQ-PO-004`). |
| **R-13** | **Membership Rejoin History Broken by Static Unique Constraint:** `UNIQUE(acc_organization_id, acc_user_id)` on `acc_org_member` prevented preserving removal history upon user rejoin or risked overwriting past audit rows. | **High** | Redesigned `acc_org_member` in [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) with MySQL generated column `active_slot_key` (`UNIQUE` across `'active'` and `'suspended'` rows; `NULL` on `'removed'`), preserving removal history, blocking suspended-user invite bypass, enforcing `pending_slot_key` for duplicate invites, and mandating `SELECT ... FOR UPDATE` transactions. |
| **R-14** | **Phase 0 Gate & Blocker Mismatches:** `ARCHITECTURE_REVIEW.md`, `IMPLEMENTATION_PLAN.md`, `OPEN_QUESTIONS.md`, and `SRS.md` disagreed on which OQs block local coding vs staging DDL vs UAT vs Phase 9 VPS deploy, and skipped `OQ-INF-002`. | **High** | Reconciled all IDs (`OQ-INF-001..005`, `OQ-PO-001..009`, `OQ-FE-001`) into phase-gated tracks in [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md) and [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md), added complete Phase 0–9 exit criteria/rollbacks, and created [REQUIREMENT_TRACEABILITY.md](./REQUIREMENT_TRACEABILITY.md). |
| **A-01** | **Path B Post-Approval Requester Role & CRM Suspension Gap:** Requester post-approval role and full CRM suspension/restoration behavior were under-specified. | **Medium** | Specified Path B `requested_role` (default `'accountant'`, activated post-Owner-acceptance, subject to `OQ-PO-001`) and defined the full CRM suspension/archival/user-deactivation/restore matrix (`ARCHITECTURE.md` Section 8, non-deletion of ledgers, `OQ-PO-002`). |
| **A-02** | **Repo Path Precision (`alembic.ini` & `requirements.txt` verification):** Stage 1/2 docs cited `alembic.ini` without explicitly verifying path `migrations/alembic.ini`, and `argon2-cffi` / `Flask-Limiter` / `Model` details needed direct confirmation. | **Low** | Verified directly in `migrations/alembic.ini`, `migrations/env.py`, `utils/extensions.py`, `utils/tenant.py`, `services/oauth_service.py`, `routes/org.py`, `routes/accounts.py`, `nginx.conf`, `gunicorn.conf.py`, `glassentials.service`, `config.py`, `app.py`, `model.py`, and `requirements.txt`. |

---

## 2. Preserved ADRs & Unapproved Proposals

- **Approved Baseline Preserved Intact (`ADR-001` through `ADR-012` + `ADR-005-A1` Option A):** Zero approved ADRs were weakened or replaced ([ADR.md](./ADR.md)). Authorized **`ADR-005-A1`** unifies ORM models inside root `model.py` (shared `model.db`) with bidirectional Alembic `include_object` isolation (`accounts/migrations/env.py` + CRM `migrations/env.py`) and engine/context-scoped `db_guard.py`.
- **Explicitly Unapproved Draft Proposal:** **`Proposed ADR-013` (`acc_plan` & `acc_subscription`)** remains strictly marked **Draft / Unapproved** until the Product Owner resolves `OQ-PO-003` ahead of Phase 6.

---

## 3. Updated Architecture & Security Risk Register

| Risk ID | Category | Risk Summary | Severity | Mitigation Status in Stage 2.1 | Residual Classification |
| :--- | :--- | :--- | :---: | :--- | :--- |
| **RISK-01** | **Infra / Ports** | Tracked repo shows `admin.glassentials.in` on `8000`; live VPS port `8001` / `8002` status cannot be proven from local repo files. | **Critical** | Gated systemd/Nginx provisioning on VPS `ss -tlnp` check (`OQ-INF-001`, `OQ-INF-002`). | External Dependency (`Phase 9` Deploy Blocker) |
| **RISK-02** | **Database DDL** | Live `crm_db` table engines, signedness, `utf8mb4` collation, and MySQL generated-column support (`5.7.6+` / `8.0`) not yet queried live. | **Critical** | Gated shared-DB DDL on read-only `information_schema` inspection (`OQ-INF-004`). | Implementation Blocker (`Phase 1` Staging/Prod DDL) |
| **RISK-03** | **CRM Read-Only Boundary** | Shared MySQL DB credentials allow raw SQL/pymysql writes outside SQLAlchemy controls unless separate DB user exists. | **High** | 5-layer `CRMReaderRepository` + ORM/Core/engine DML guards + CI tests + documented limitation + optional `OQ-FE-001`. | Mitigated in Runtime; DB-grant hardening deferred (`OQ-FE-001`) |
| **RISK-04** | **Migration Safety** | Alembic `autogenerate` could inspect/drop CRM tables if misconfigured. | **High** | Strict `include_object` (`acc_*` only), separate `acc_alembic_version`, mandatory `test_migrations_isolation.py` CI gate. | Mitigated in Design |
| **RISK-05** | **Path B & CRM Lifecycle** | CRM Admin approval UX (`OQ-PO-001`), CRM suspension behavior (`OQ-PO-002`), and CRM employee deactivation policy (`OQ-PO-008`) need PO policy approval. | **Critical** | Safe defaults & `pending_owner` `403` locks specified; CRM sync pauses safely without deleting ledgers. | Product Owner Approval (`Phase 5` Blocker) |
| **RISK-06** | **RBAC & Billing** | `[PO]` RBAC defaults (`OQ-PO-004`) and `Proposed ADR-013` subscription model (`OQ-PO-003`) require Product Owner sign-off. | **High** | Explicit defaults + non-approved draft markers documented. | Product Owner Approval (`Phase 2 Freeze` / `Phase 6` Blocker) |
| **RISK-07** | **External Auth & Mail** | Multi-worker rate limiting needs Redis (`OQ-INF-003`), OAuth needs Console callback URIs (`OQ-PO-005`), OTPs need reliable SMTP (`OQ-PO-007`). | **High** | Nginx zones + Redis requirement + safe dev mock fallbacks documented. | External Dependency (`Phase 3 UAT` / `Phase 9` Blocker) |

---

## 4. Definitive Implementation Readiness Verdict

### Can Local Phase 1 Implementation Begin Safely Today?
- **YES — Safe Local Development (`Phase 1`–`Phase 4` Track A) Is READY TO START.**
  Creating the isolated `accounts/` package locally, writing Phase 1–5 `acc_*` models, implementing the 5-layer CRM read-only guard, running `test_migrations_isolation.py`, and building auth/RBAC/switcher unit & integration suites against a local isolated dev/test database **does NOT disturb production CRM** and is **NOT blocked** by live VPS port checks or external OAuth/SMTP consoles.

### Exact Prerequisites Required Before Downstream Gates
1. **Before Staging/Production `crm_db` Migration (Phase 1 Shared-DB Gate):** Execute `OQ-INF-004` read-only MySQL `crm_db` verification (`InnoDB`, signed `INT`, `utf8mb4`, MySQL version).
2. **Before Freezing Phase 2/3/5/6 Policies:** Obtain Product Owner sign-offs on `OQ-PO-004` (`[PO]` RBAC matrix), `OQ-PO-006` (mandatory 2FA), `OQ-PO-001`/`002`/`008` (CRM Path B & suspension/unlink policy), and `OQ-PO-003` (`Proposed ADR-013`).
3. **Before Phase 3 External UAT & Phase 9 Production Launch:** Close `OQ-INF-001`, `OQ-INF-002`, `OQ-INF-003`, `OQ-INF-005`, `OQ-PO-005`, and `OQ-PO-007`.

**Overall Stage 2.1 Verdict:** **ARCHITECTURE FINALIZED & DEFENSIBLE — READY FOR CONTROLLED PHASE 1 LOCAL IMPLEMENTATION**, with strict Phase 0 external/PO gates cleanly isolated and enforced before shared-DB migration, CRM integration, billing, and production launch.
