# GlassEntials Accounts Portal — RBAC Matrix & Tenant Isolation Specification

**Scope:** Governs all organization-scoped permissions in `accounts/security/permissions.py` and decorators in `accounts/security/decorators.py` (`ADR-003`).

---

## 1. Organization-Scoped Roles

Accounts roles are strictly scoped **per `(acc_organization_id, acc_user_id)`** in `acc_org_member` — never stored as a single global column on `acc_user`.

1. **`owner`** — Legal business owner / top governance authority. At least one `active` Owner must always exist per active organization.
2. **`admin`** — Trusted finance manager / operations administrator. Full operational & team control except Owner transfer, last-Owner protection, and destructive org deletion/archival.
3. **`accountant`** — Qualified accountant / external CA. Full accounting, Chart of Accounts, posting/reversing journals, tax/GST, and financial reporting authority.
4. **`finance_executive`** — Day-to-day AP/AR clerk. Creates drafts and records receipts/payments/vouchers, without authority to post/reverse final period-sensitive journals, alter Chart of Accounts, or manage users.
5. **`viewer`** — Stakeholder / auditor / read-only observer. Read-only access to approved dashboards, ledgers, and reports; zero write or governance capability.

---

## 2. Role–Permission Matrix

**Legend:** `✅` Allowed · `❌` Denied (HTTP 403) · `⚠️ [PO]` Proposed baseline requiring Product Owner confirmation (`OQ-PO-004`).

| Permission Key | Action Description | Owner | Admin | Accountant | Finance Executive | Viewer |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| `dashboard.view` | View Accounts dashboard & KPIs | ✅ | ✅ | ✅ | ✅ | ✅ |
| `records.view` | View financial records, invoices, bills, ledgers, reports | ✅ | ✅ | ✅ | ✅ | ✅ |
| `vouchers.create` | Create draft vouchers / invoices / bills / receipts / payments | ✅ | ✅ | ✅ | ✅ | ❌ |
| `vouchers.edit_draft` | Edit unposted (`DRAFT`) vouchers & entries | ✅ | ✅ | ✅ | ✅ *(own/draft)* `⚠️ [PO]` | ❌ |
| `vouchers.post` | Post / finalize vouchers to General Ledger | ✅ | ✅ | ✅ | `⚠️ [PO]` *(Default: ❌)* | ❌ |
| `vouchers.reverse` | Create reversing / contra entries for posted vouchers | ✅ | ✅ | ✅ | ❌ | ❌ |
| `coa.manage` | Create/edit/deactivate Chart of Accounts (`acc_ledger_account`) | ✅ | ✅ | ✅ | ❌ | ❌ |
| `periods.manage` | Lock/unlock fiscal years & accounting periods | ✅ | ✅ `⚠️ [PO]` | `⚠️ [PO]` *(Default: ❌)* | ❌ | ❌ |
| `crm_sync.view` | View read-only CRM synced customers, vendors, orders, invoices | ✅ | ✅ | ✅ | ✅ | ✅ |
| `crm_sync.import` | Trigger CRM → Accounts ledger sync/import | ✅ | ✅ | ✅ | ❌ | ❌ |
| `members.view` | View organization member list & pending invitations | ✅ | ✅ | `⚠️ [PO]` *(Default: ❌)* | ❌ | ❌ |
| `members.invite` | Invite new members (`admin`, `accountant`, `finance_executive`, `viewer`) | ✅ | ✅ *(cannot invite `owner`)* | ❌ | ❌ | ❌ |
| `members.remove` | Suspend or remove members (excluding `owner` unless transferring) | ✅ | ✅ *(non-owners only)* | ❌ | ❌ | ❌ |
| `members.change_role` | Change member role (Owner promotion restricted to existing Owner) | ✅ | ✅ *(non-owner roles only)* | ❌ | ❌ | ❌ |
| `org.settings.manage` | Edit business name, GSTIN, PAN, logo, fiscal settings | ✅ | ✅ | ❌ | ❌ | ❌ |
| `org.archive` | Archive / deactivate organization workspace | ✅ | ❌ | ❌ | ❌ | ❌ |
| `subscription.view` | View subscription tier & billing status in Switcher | ✅ | ✅ | ✅ `⚠️ [PO]` | ❌ | ❌ |
| `subscription.manage` | Upgrade/manage Accounts subscription & billing | ✅ | `⚠️ [PO]` *(Default: ❌)* | ❌ | ❌ | ❌ |
| `audit_log.view` | View security & financial `acc_audit_log` | ✅ | ✅ | `⚠️ [PO]` *(Auditor read)* | ❌ | ❌ |
| `org.switch` | Switch session to another org where user holds `active` membership | ✅ | ✅ | ✅ | ✅ | ✅ |

> **Special Rule on `pending_owner` Workspaces (`ADR-006`, `ADR-011`):** While `acc_organization.status == 'pending_owner'`, **all** operational accounting permissions (`vouchers.*`, `coa.*`, `crm_sync.*`, `members.invite`) are locked (HTTP 403: *"Workspace awaiting Owner acceptance"*). Only designated Owner acceptance/verification unlocks the workspace.

---

## 3. Server-Side Enforcement Chain

Every tenant-scoped Accounts endpoint must stack three server-side checks — **never** trusting form fields, query params, or JSON `org_id`:

```python
@acc_login_required
@require_active_org          # Resolves g.active_acc_org & g.active_acc_member from session['active_acc_org_id']
@require_acc_permissions("vouchers.post")
def post_voucher(voucher_id):
    ...
```

### Decorator Contract (`accounts/security/decorators.py`)
1. `@acc_login_required`: Verifies `current_user.is_authenticated`, `current_user.is_active`, `current_user.email_verified_at is not None`, and validates `session["_acc_token_version"] == current_user.token_version` (forcing re-login immediately after password reset or security revocation).
2. `@require_active_org`:
   - Reads `org_id = session.get("active_acc_org_id")`. If missing, automatically selects the user's sole active `acc_org_member` org (or redirects to Workspace Picker if `0` or `>1` active orgs).
   - Queries `acc_org_member` joined with `acc_organization` requiring:
     - `acc_org_member.acc_user_id == current_user.id`
     - `acc_org_member.acc_organization_id == org_id`
     - `acc_org_member.status == 'active'`
     - `acc_organization.status == 'active'` (blocks `suspended`, `archived`, and `pending_owner` workspaces appropriately).
   - Binds `g.active_acc_org`, `g.active_acc_member`, and `g.active_crm_org_id = g.active_acc_org.crm_organization_id`.
3. `@require_acc_permissions(*perm_keys)`: Looks up `ROLE_PERMISSIONS[g.active_acc_member.role]` in `accounts/security/permissions.py` and aborts `403` + logs denied event if any required permission is missing.

---

## 4. Security Safeguards Against Tenant & Privilege Attacks

| Threat Vector | Mandatory Mitigation Control |
| :--- | :--- |
| **Cross-Tenant IDOR** (`/vouchers/<id>`, `/crm/customers/<id>`) | All ORM queries MUST filter by `acc_organization_id = g.active_acc_org.id` (for `acc_*` tables) or `organization_id = g.active_crm_org_id` (for CRM read-only queries, returning `404` if `g.active_crm_org_id is None` or record belongs to another org). |
| **Unauthorized Org Switching** | `POST /organizations/switch` requires CSRF token + checks `acc_org_member` (`status='active'`) + `acc_organization` (`status='active'`). On failure, keeps session unchanged, returns `403`, and logs `acc_audit_log`. |
| **Privilege Escalation via Role Change / Invite** | Non-Owners (`admin`) CANNOT grant, promote, demote, or revoke `owner` role (`403`). A user CANNOT modify their own `acc_org_member.role`. |
| **Last Owner Removal / Demotion** | Before updating `role` away from `owner` or changing `status` away from `active`, service acquires row lock (`SELECT ... FOR UPDATE`) on `acc_org_member` rows for that `acc_organization_id` and rejects if active owner count would drop below `1`. |
| **Unauthorized Invitation Acceptance** | Accepting `acc_invitation` requires `current_user.email_verified_at IS NOT NULL` AND constant-time lowercase match `current_user.email == invitation.email` (`403` otherwise — signed-in User B cannot consume User A's invite link even if leaked). |
| **Stale Session Organization Access** | `@require_active_org` queries `acc_org_member.status` and `acc_organization.status` on **every request** (never caches role/membership inside cookie session). Removing a user takes effect immediately on their very next request. |
| **CSRF on Switcher & Mutations** | All switches, invites, role changes, and logout actions use `POST` protected by `Flask-WTF` CSRF (`accounts/extensions.py`). |
