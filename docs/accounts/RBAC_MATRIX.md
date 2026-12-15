# GlassEntials Accounts Portal — RBAC Matrix & Tenant Isolation Specification

- **Scope:** Governs all organization-scoped permissions in `accounts/security/permissions.py` and decorators in `accounts/security/decorators.py` (`ADR-003`).
- **Policy Governance Note (R-12 Remediation):** Items marked `⚠️ [PO]` specify a **Recommended Safe Engineering Default** alongside the open Product Owner policy confirmation (`OQ-PO-004`). Recommended defaults MUST NOT be treated as final approved business policy until `OQ-PO-004` is signed off.

---

## 1. Organization-Scoped Roles

Accounts roles are scoped strictly per `(acc_organization_id, acc_user_id)` on the active `acc_org_member` row — never stored as a global role on `acc_user`.

1. **`owner`** — Legal business proprietor / top tenant governance authority. Retains ultimate organization control (`org.archive`, `period.reopen`, `subscription.manage`, Owner transfer). At least one `active` Owner must exist in every `active` organization.
2. **`admin`** — Finance operations head / trusted administrator. Manages non-Owner team members, org settings, and accounting workflows; strictly blocked from assigning/promoting/removing `owner` or archiving the organization.
3. **`accountant`** — Qualified internal accountant or external CA. Owns Chart of Accounts, journal/voucher posting, reversals, GST/tax reporting, CRM accounting import, and period closing (`period.close`), without billing or org governance authority.
4. **`finance_executive`** — Day-to-day AR/AP data-entry staff. Creates draft vouchers, records operational receipts/payments, and edits own unposted drafts; strictly blocked from final ledger posting (`vouchers.post`), reversals, COA edits, or period controls.
5. **`viewer`** — Auditor / stakeholder / observer. Strict read-only access across dashboards, ledgers, period status, and permitted reports.

---

## 2. Granular Role–Permission Matrix (25 Permissions — R-12 Split Applied)

**Legend:**
- `✅` Approved Baseline Allowed
- `❌` Approved Baseline Denied (`HTTP 403`)
- `⚠️ [PO]` Policy decision requiring Product Owner sign-off (`OQ-PO-004`), shown with its **Recommended Safe Default**.

| Permission Key | Action Description | Owner | Admin | Accountant | Finance Executive | Viewer |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `dashboard.view` | View Accounts dashboard & KPIs | ✅ | ✅ | ✅ | ✅ | ✅ |
| `records.view` | View financial vouchers, ledgers, trial balance, P&L, balance sheet | ✅ | ✅ | ✅ | ✅ | ✅ |
| `vouchers.create` | Create draft vouchers (`DRAFT`) / invoices / bills / receipts / payments | ✅ | ✅ | ✅ | ✅ | ❌ |
| `vouchers.edit_draft` | Edit unposted (`DRAFT`) vouchers | ✅ | ✅ | ✅ | `⚠️ [PO]` *(Rec: Own drafts only ✅; others ❌)* | ❌ |
| `vouchers.post` | Finalize & post voucher into immutable `acc_journal_entry` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `vouchers.reverse` | Issue counter-reversal entry for posted voucher | ✅ | ✅ | ✅ | ❌ | ❌ |
| `coa.manage` | Create/edit/deactivate `acc_account_group` & `acc_ledger_account` | ✅ | ✅ | ✅ | ❌ | ❌ |
| `fiscal_year.manage` | Create/configure/close `acc_fiscal_year` (`open`/`closed`) | ✅ | `⚠️ [PO]` *(Rec: ❌ Owner only)* | ❌ | ❌ | ❌ |
| `period.view` | View `acc_accounting_period` schedule & `open`/`closed`/`locked` state | ✅ | ✅ | ✅ | ✅ | ✅ |
| `period.close` | Soft-close accounting period after trial checks (blocks Executive drafts) | ✅ | ✅ | `⚠️ [PO]` *(Rec: ✅ Accountant)* | ❌ | ❌ |
| `period.lock` | Hard-lock closed period for statutory filing/audit (immutable) | ✅ | `⚠️ [PO]` *(Rec: ✅ Admin & Owner)* | ❌ | ❌ | ❌ |
| `period.unlock` | Unlock a soft-closed (`closed`, not `locked`) period | ✅ | `⚠️ [PO]` *(Rec: ✅ Admin & Owner)* | ❌ | ❌ | ❌ |
| `period.reopen` | Exceptional reopen of a hard-`locked` period (mandatory audit note) | ✅ | ❌ | ❌ | ❌ | ❌ |
| `crm_sync.view` | View read-only CRM synced customers, vendors, orders, invoices | ✅ | ✅ | ✅ | ✅ | ✅ |
| `crm_sync.import` | Trigger CRM -> Accounts ledger import (`acc_crm_sync_ledger`) | ✅ | ✅ | ✅ | ❌ | ❌ |
| `members.view` | View organization member list, roles & pending invitations | ✅ | ✅ | `⚠️ [PO]` *(Rec: ❌ Admin/Owner only)* | ❌ | ❌ |
| `members.invite` | Invite new members (`admin`, `accountant`, `finance_executive`, `viewer`) | ✅ | ✅ *(cannot invite `owner`)* | ❌ | ❌ | ❌ |
| `members.remove` | Suspend or soft-remove non-Owner members | ✅ | ✅ *(non-owners only)* | ❌ | ❌ | ❌ |
| `members.change_role` | Change non-Owner member role (`owner` transfer restricted to `owner`) | ✅ | ✅ *(non-owners only)* | ❌ | ❌ | ❌ |
| `org.settings.manage` | Edit business profile, GSTIN, PAN, logo, workspace fiscal defaults | ✅ | ✅ | ❌ | ❌ | ❌ |
| `org.archive` | Archive organization (`status = 'archived'`) | ✅ | ❌ | ❌ | ❌ | ❌ |
| `subscription.view` | View subscription plan & billing status in Switcher | ✅ | ✅ | `⚠️ [PO]` *(Rec: ❌ Admin/Owner only)* | ❌ | ❌ |
| `subscription.manage` | Upgrade/manage Accounts subscription & billing (`Proposed ADR-013`) | ✅ | `⚠️ [PO]` *(Rec: ❌ Owner only)* | ❌ | ❌ | ❌ |
| `audit_log.view` | View immutable security & financial `acc_audit_log` | ✅ | ✅ | `⚠️ [PO]` *(Rec: ❌ Admin/Owner only)* | ❌ | ❌ |
| `org.switch` | Switch session `active_acc_org_id` to another org with `active` membership | ✅ | ✅ | ✅ | ✅ | ✅ |

> **Mandatory Lock Rule for `pending_owner` Workspaces (`ADR-006`, `ADR-011`):**
> While `acc_organization.status == 'pending_owner'`, **all** operational endpoints (accounting, COA, vouchers, period management, CRM sync, member management, org settings) return `HTTP 403` (*"Workspace awaiting designated Owner acceptance"*). Only designated Owner invitation acceptance (by matching verified email) and public/auth/switcher-status display remain permitted until activation completes.

---

## 3. Server-Side Enforcement Chain (`accounts/security/decorators.py`)

Every tenant-scoped endpoint stacks three mandatory server-side decorators — **never** accepting `organization_id` from query parameters, form inputs, or JSON request bodies:

```python
@acc_login_required          # Validates active acc_user, email_verified_at, and session token_version
@require_active_org          # Resolves g.active_acc_org & g.active_acc_member from session['active_acc_org_id']
@require_acc_permissions("vouchers.post")
def post_voucher(voucher_id):
    ...
```

### Decorator Rules
1. **`@acc_login_required`:** Confirms `current_user.is_authenticated`, `current_user.is_active`, `current_user.email_verified_at is not None`, and `session.get("_acc_token_version") == current_user.token_version`.
2. **`@require_active_org`:**
   - Reads `org_id = session.get("active_acc_org_id")`. If unset and the user has exactly one `active` org membership whose `acc_organization.status == 'active'`, selects it; if `0` or `>1`, redirects to Onboarding Hub / Workspace Picker.
   - Queries fresh `acc_org_member` + `acc_organization` on **every request** (roles/status are never trusted from client cookies):
     - `acc_org_member.acc_user_id == current_user.id`
     - `acc_org_member.acc_organization_id == org_id`
     - `acc_org_member.status == 'active'`
     - `acc_organization.status == 'active'` (returns `403` cleanly with status-specific message for `pending_owner`, `suspended`, or `archived` — subject to `OQ-PO-002` export override if approved for CRM-suspended read-only view).
   - Binds `g.active_acc_org`, `g.active_acc_member`, and `g.active_crm_org_id = g.active_acc_org.crm_organization_id`.
3. **`@require_acc_permissions(*perm_keys)`:** Checks `ROLE_PERMISSIONS[g.active_acc_member.role]` from `accounts/security/permissions.py`; aborts `403` and logs `rbac.denied` in `acc_audit_log` on failure.

---

## 4. Tenant Isolation & Privilege Escalation Safeguards

| Threat Vector | Mandatory Enforcement Control |
| :--- | :--- |
| **Cross-Tenant IDOR** | Every query scopes strictly by `acc_organization_id = g.active_acc_org.id` (`acc_*` tables) or `organization_id = g.active_crm_org_id` (`CRMReaderRepository`, returning `404` when `g.active_crm_org_id is None` or foreign org). |
| **Suspended Member Rejoin Bypass** | Accepting an invite checks if user has a `status = 'suspended'` row (`uq_acc_member_active_slot`); suspended users are blocked (`403`) unless explicitly unsuspended by `owner`/`admin`. |
| **Self-Escalation & Admin -> Owner Escalation** | Users cannot modify their own `acc_org_member.role` or status. `admin` role is blocked (`403`) from inviting, promoting, demoting, or removing any `owner`. |
| **Last Active Owner Protection** | Any Owner removal, suspension, or demotion executes `SELECT ... FOR UPDATE` across all active `owner` rows of that `acc_organization_id` and rejects (`409` / `400`) if remaining active owners would drop to `0`. |
| **Owner Replacement / Transfer** | Only an active `owner` may promote an `active` member to `owner` or issue a `designated_owner` transfer invite, logged to `acc_audit_log`. |
| **Stale Sessions / Password Reset** | Removing/suspending a member takes effect immediately on the very next request (`@require_active_org` DB query); password reset / compromise increments `acc_user.token_version` to revoke every active cookie session immediately. |
