# GlassEntials Accounts Portal — Stage 2 Architecture & Security Review Report

**Scope:** Second-stage Principal Software Architect, Database Architect, and Application Security Review of `docs/accounts/` against the existing GlassEntials CRM repository (`e:\projects\CRM GlassEntials`).  
**Status:** Documentation & Architecture Review Only — Zero Application Code Implemented.  
**Reviewed Baseline:** Stage 1 (`SRS.md`, `ARCHITECTURE.md`, `ADR.md`, `OPEN_QUESTIONS.md`) + Stage 2 Authoritative Deliverables ([DATABASE_DESIGN.md](./DATABASE_DESIGN.md), [RBAC_MATRIX.md](./RBAC_MATRIX.md), [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md)).

---

## 1. Stage 1 Inconsistencies Discovered & Resolved

| # | Stage 1 Gap / Ambiguity | Verified Impact | Stage 2 Resolution | Updated Deliverable |
| :--- | :--- | :--- | :--- | :--- |
| **1** | **Subscription vs Workspace Collation (`ARCHITECTURE.md` vs CRM `model.py`)** | Stage 1 stored `subscription_tier` / `subscription_status` inside `acc_org_workspace`, while CRM `saas_subscription` mandates `organization_id FK -> organization.id NOT NULL`, which cannot represent `accounts_only` orgs. | Decoupled lifecycle `status` (`acc_organization`) from accounting config (`acc_org_workspace`), removed billing columns from `acc_org_workspace`, and drafted unapproved `Proposed ADR-013` (`acc_plan` / `acc_subscription`) + `OQ-PO-003`. | [ADR.md](./ADR.md), [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) |
| **2** | **Ambiguous Password Hashing (`SRS.md`)** | Stage 1 allowed either `Argon2id` or Werkzeug `scrypt` without locking one standard. | Locked **Argon2id** (`argon2-cffi`, already in `requirements.txt`) as the single canonical hash for `acc_user.password_hash` and OTPs. | [SRS.md](./SRS.md), [DATABASE_DESIGN.md](./DATABASE_DESIGN.md) |
| **3** | **Incomplete Path A Identity Resolution & Conflict Handling** | Did not explicitly address unlinked verified-email collisions, mismatched `crm_user_id` links, or idempotent Admin re-clicks. | Added strict 5-case identity resolution rules (auto-create when safe, explicit re-auth before linking existing `acc_user`, `409 Conflict` on mismatch, idempotent re-entry with fresh `jti`). | [ARCHITECTURE.md](./ARCHITECTURE.md), [SRS.md](./SRS.md) |
| **4** | **Underspecified Path B `pending_owner` Lock** | Left requester/admin interim privileges ambiguous while waiting for Designated Owner acceptance (`OQ-INT-003`). | Enforced `acc_organization.status = 'pending_owner'` locking all financial, master-data, and team operations (`403 Forbidden`) until Owner accepts and verifies identity. | [RBAC_MATRIX.md](./RBAC_MATRIX.md), [ARCHITECTURE.md](./ARCHITECTURE.md) |
| **5** | **Shared DB Credential Read-Only Enforcement Missing App Guard (`ADR-005`)** | Same MySQL credentials allow SQL writes to CRM tables unless guarded in code. | Added 3-layer defense: `CRMReaderRepository` DTO isolation + SQLAlchemy `before_flush` `CRMWriteForbiddenError` session guard + `test_crm_readonly_guard.py`. | [ARCHITECTURE.md](./ARCHITECTURE.md), [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md) |
| **6** | **OAuth PKCE & Mobile E.164 Consistency** | CRM `services/oauth_service.py` lacks PKCE (`S256`); mobile format varied across routes. | Mandated PKCE (`S256`) + `state` + verified email linking confirmation + strict canonical E.164 (`acc_user.phone_e164`). | [DATABASE_DESIGN.md](./DATABASE_DESIGN.md), [ARCHITECTURE.md](./ARCHITECTURE.md) |
| **7** | **Missing Authoritative DDL Schema, RBAC Matrix, 10 Diagrams & Execution Roadmap** | Stage 1 lacked exact columns/indexes, 5-role table, full 10-diagram set, and Phase 0–9 verification gates. | Created [DATABASE_DESIGN.md](./DATABASE_DESIGN.md), [RBAC_MATRIX.md](./RBAC_MATRIX.md), [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md), and expanded [ARCHITECTURE.md](./ARCHITECTURE.md) to all 10 Mermaid diagrams. | All `docs/accounts/*` |

---

## 2. Preserved Architectural Decisions (`ADR-001` – `ADR-012`)

All 12 approved ADRs in [ADR.md](./ADR.md) were preserved without silent alteration:
- Independent `acc_user`, `acc_organization`, M:N `acc_org_member`, 5-role RBAC, independent sessions & secret keys, and independent `acc_alembic_version` migrations (`ADR-001`..`ADR-005`).
- Both CRM activation paths (Path A & Path B), anti-`unique_code` abuse, initial Owner rules (`ADR-004`, `ADR-006`).
- Public & invitation registration, 4 login methods, Email OTP password recovery, Business Switcher, Owner designation, and CRM-linked vs Accounts-only business creation (`ADR-007`..`ADR-012`).
- The newly identified commercial subscription gap is isolated explicitly as **`Proposed ADR-013 (Draft Proposal — Unapproved)`** in [ADR.md](./ADR.md).

---

## 3. Architecture & Security Risk Register

| ID | Category | Finding / Risk | Severity | Mitigating Control in Stage 2 Design | Residual Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **R-01** | **Infrastructure / Runtime** | Tracked repo routes `/admin` to `8000`; live VPS port `8001` (believed to host Super Admin) and `8002` are unverified locally. | **Critical** | Prohibit blind port allocation; gate systemd/Nginx setup on VPS `ss -tlnp` & `/etc/nginx/sites-enabled/*` check (`OQ-INF-001`). | Open (`OQ-INF-001`) |
| **R-02** | **Database / FK DDL** | Creating `acc_*` FKs to legacy CRM tables (`organization.id`, `user.id`, `customer.id`, etc.) could fail if live tables have mismatched engines or `INT` signedness. | **Critical** | Run `information_schema.TABLES` & `SHOW CREATE TABLE` check on live `crm_db` before writing Phase 1 migrations (`OQ-INF-004`). | Open (`OQ-INF-004`) |
| **R-03** | **Migration Safety** | Alembic `autogenerate` without strict filtering would try to drop CRM's ~60 tables inside `crm_db`. | **High** | Strict `include_object` (`acc_*` only), separate `acc_alembic_version`, plus mandatory `test_migrations_isolation.py` CI gate. | Mitigated in Design |
| **R-04** | **Shared DB Write Hazard** | Shared MySQL DB credentials (`ADR-005`) mean MySQL permissions alone do not block accidental writes to CRM tables. | **High** | Dual-layer `CRMReaderRepository` + SQLAlchemy `before_flush` `CRMWriteForbiddenError` guard + automated test suite. | Mitigated in Design |
| **R-05** | **Authentication / Linking** | Auto-linking OAuth or CRM handoffs by unverified or mismatched email risks account takeover. | **High** | Require verified emails, PKCE + `state`, 5-case Path A resolution requiring explicit re-auth on unlinked matching email, and `409` on cross-link conflict. | Mitigated in Design |
| **R-06** | **Authorization / Lifecycle** | Stale session cookies or Path B pre-acceptance races could grant privilege escalation or last-owner lockouts. | **High** | `token_version` session validation, `pending_owner` `403` workspace gate, `SELECT ... FOR UPDATE` last-owner check, and [RBAC_MATRIX.md](./RBAC_MATRIX.md). | Pending PO `[PO]` sign-off (`OQ-PO-004`) |
| **R-07** | **Multi-Worker Rate Limits** | Multi-worker Gunicorn (`gthread`) without Redis degrades OTP rate limits to per-worker `memory://`. | **High** | Verify Redis provisioning (`OQ-INF-003`) + pair with Nginx IP rate-limit zones + DB-backed `attempt_count` cap. | Open (`OQ-INF-003`) |
| **R-08** | **CRM Suspension Impact** | Unspecified behavior if linked CRM tenant goes `SUSPENDED` / `ARCHIVED`. | **High** | Never auto-delete `acc_*` ledgers; pause CRM sync immediately; PO decision on read-only export vs owner-only access (`OQ-PO-002`). | Open (`OQ-PO-002`) |

---

## 4. Blocking Items Before Coding Starts (Phase 0 Gate)

Implementation MUST NOT begin Phase 1 migrations or auth until the following blockers in [OPEN_QUESTIONS.md](./OPEN_QUESTIONS.md) are resolved:
1. **Infra Preflight:** `OQ-INF-001` (live VPS `ss -tlnp` ports `8001`/`8002`) and `OQ-INF-004` (live `crm_db` engine/collation check).
2. **Product Owner Sign-Offs:** `OQ-PO-001` (Path B CRM approval UI & interim requester role), `OQ-PO-002` (CRM suspension handling), `OQ-PO-003` (`Proposed ADR-013` subscription model), and `OQ-PO-004` (finalizing `[PO]` RBAC matrix cells).

---

## 5. Final Readiness Verdict

**Verdict: READY FOR PHASE 0 SIGN-OFF (APPROVED ARCHITECTURE BASELINE — NOT YET READY FOR PRODUCTION CODING UNTIL BLOCKERS CLOSE)**

All Stage 1 ambiguities across schema ownership, password/OAuth/OTP security, RBAC boundaries, CRM read-only isolation, Alembic safety, identity conflict resolution, and onboarding diagrams are cleanly resolved across the Stage 2 `docs/accounts/` suite. Once Phase 0 live-VPS checks (`OQ-INF-001`, `OQ-INF-004`) and the 4 critical/high Product Owner decisions (`OQ-PO-001`..`004`) are signed off, engineering can proceed directly into Phase 1 (`accounts/` scaffold & isolated migrations) with high confidence and zero architectural guesswork.
