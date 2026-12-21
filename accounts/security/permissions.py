"""Centralized 25-permission RBAC engine for GlassEntials Accounts (ADR-003).

Governing specification: `docs/accounts/RBAC_MATRIX.md`.

IMPORTANT POLICY GOVERNANCE NOTE (`OQ-PO-004`):
Nine cells marked `⚠️ [PO]` in `docs/accounts/RBAC_MATRIX.md` remain awaiting
formal Product Owner sign-off (`OQ-PO-004`). Until `OQ-PO-004` is explicitly
approved, this module enforces the documented **Recommended Safe Engineering
Defaults**. These provisional defaults MUST NOT be treated as final approved
business policy and remain isolated in `PROVISIONAL_PO_DEFAULTS` for auditability.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import Iterable, Optional

from model import AccMemberStatus, AccOrgMember, AccOrgRole

# Canonical 25 permission keys (must stay 1:1 with docs/accounts/RBAC_MATRIX.md)
ALL_PERMISSIONS: frozenset[str] = frozenset(
    {
        "dashboard.view",
        "records.view",
        "vouchers.create",
        "vouchers.edit_draft",
        "vouchers.post",
        "vouchers.reverse",
        "coa.manage",
        "fiscal_year.manage",
        "period.view",
        "period.close",
        "period.lock",
        "period.unlock",
        "period.reopen",
        "crm_sync.view",
        "crm_sync.import",
        "members.view",
        "members.invite",
        "members.remove",
        "members.change_role",
        "org.settings.manage",
        "org.archive",
        "subscription.view",
        "subscription.manage",
        "audit_log.view",
        "org.switch",
    }
)

# Canonical 5 organization-scoped roles
ALL_ROLES: frozenset[str] = frozenset(role.value for role in AccOrgRole)

# Monotonic permission-precedence hierarchy aligned 1:1 with strict permission subsets:
# viewer < finance_executive < accountant < admin < owner
ROLE_PRECEDENCE: MappingProxyType[str, int] = MappingProxyType(
    {
        "viewer": 10,
        "finance_executive": 20,
        "accountant": 30,
        "admin": 40,
        "owner": 50,
    }
)

# Read-only permissions preserved under OQ-PO-002 `pause_sync_allow_readonly`
READ_ONLY_PERMISSIONS: frozenset[str] = frozenset(
    {
        "dashboard.view",
        "records.view",
        "period.view",
        "crm_sync.view",
        "members.view",
        "subscription.view",
        "audit_log.view",
        "org.switch",
    }
)

# Owner administrative/recovery permissions retained even while CRM sync is paused
OWNER_RECOVERY_PERMISSIONS: frozenset[str] = frozenset(
    {
        "org.archive",
        "subscription.manage",
    }
)

# Documented Recommended Safe Engineering Defaults for unresolved `OQ-PO-004`
# (`⚠️ [PO]`) cells in `docs/accounts/RBAC_MATRIX.md`. Provisional only.
PROVISIONAL_PO_DEFAULTS: MappingProxyType[tuple[str, str], MappingProxyType] = (
    MappingProxyType(
        {
            ("finance_executive", "vouchers.edit_draft"): MappingProxyType(
                {
                    "granted": True,
                    "scope": "own_drafts_only",
                    "question": "OQ-PO-004",
                    "status": "provisional_safe_default",
                }
            ),
            ("admin", "fiscal_year.manage"): MappingProxyType(
                {
                    "granted": False,
                    "scope": "owner_only",
                    "question": "OQ-PO-004",
                    "status": "provisional_safe_default",
                }
            ),
            ("accountant", "period.close"): MappingProxyType(
                {
                    "granted": True,
                    "scope": "standard",
                    "question": "OQ-PO-004",
                    "status": "provisional_safe_default",
                }
            ),
            ("admin", "period.lock"): MappingProxyType(
                {
                    "granted": True,
                    "scope": "standard",
                    "question": "OQ-PO-004",
                    "status": "provisional_safe_default",
                }
            ),
            ("admin", "period.unlock"): MappingProxyType(
                {
                    "granted": True,
                    "scope": "standard",
                    "question": "OQ-PO-004",
                    "status": "provisional_safe_default",
                }
            ),
            ("accountant", "members.view"): MappingProxyType(
                {
                    "granted": False,
                    "scope": "admin_and_owner_only",
                    "question": "OQ-PO-004",
                    "status": "provisional_safe_default",
                }
            ),
            ("accountant", "subscription.view"): MappingProxyType(
                {
                    "granted": False,
                    "scope": "admin_and_owner_only",
                    "question": "OQ-PO-004",
                    "status": "provisional_safe_default",
                }
            ),
            ("admin", "subscription.manage"): MappingProxyType(
                {
                    "granted": False,
                    "scope": "owner_only",
                    "question": "OQ-PO-004",
                    "status": "provisional_safe_default",
                }
            ),
            ("accountant", "audit_log.view"): MappingProxyType(
                {
                    "granted": False,
                    "scope": "admin_and_owner_only",
                    "question": "OQ-PO-004",
                    "status": "provisional_safe_default",
                }
            ),
        }
    )
)

# Explicit deny-by-default mapping of every role -> immutable frozenset of grants.
ROLE_PERMISSIONS: MappingProxyType[str, frozenset[str]] = MappingProxyType(
    {
        "owner": ALL_PERMISSIONS,
        "admin": frozenset(
            {
                "dashboard.view",
                "records.view",
                "vouchers.create",
                "vouchers.edit_draft",
                "vouchers.post",
                "vouchers.reverse",
                "coa.manage",
                # fiscal_year.manage: PROVISIONAL_PO_DEFAULTS -> False (Owner only)
                "period.view",
                "period.close",
                "period.lock",  # PROVISIONAL_PO_DEFAULTS -> True (Admin & Owner)
                "period.unlock",  # PROVISIONAL_PO_DEFAULTS -> True (Admin & Owner)
                "crm_sync.view",
                "crm_sync.import",
                "members.view",
                "members.invite",  # Enforced non-owner target check in service/helper
                "members.remove",  # Enforced non-owner target check in service/helper
                "members.change_role",  # Enforced non-owner target check in service/helper
                "org.settings.manage",
                "subscription.view",
                # subscription.manage: PROVISIONAL_PO_DEFAULTS -> False (Owner only)
                "audit_log.view",
                "org.switch",
            }
        ),
        "accountant": frozenset(
            {
                "dashboard.view",
                "records.view",
                "vouchers.create",
                "vouchers.edit_draft",
                "vouchers.post",
                "vouchers.reverse",
                "coa.manage",
                "period.view",
                "period.close",  # PROVISIONAL_PO_DEFAULTS -> True
                "crm_sync.view",
                "crm_sync.import",
                # members.view: PROVISIONAL_PO_DEFAULTS -> False (Admin/Owner only)
                # subscription.view: PROVISIONAL_PO_DEFAULTS -> False (Admin/Owner only)
                # audit_log.view: PROVISIONAL_PO_DEFAULTS -> False (Admin/Owner only)
                "org.switch",
            }
        ),
        "finance_executive": frozenset(
            {
                "dashboard.view",
                "records.view",
                "vouchers.create",
                "vouchers.edit_draft",  # PROVISIONAL_PO_DEFAULTS -> True (own drafts only)
                "period.view",
                "crm_sync.view",
                "org.switch",
            }
        ),
        "viewer": frozenset(
            {
                "dashboard.view",
                "records.view",
                "period.view",
                "crm_sync.view",
                "org.switch",
            }
        ),
    }
)


def _validate_matrix_integrity() -> None:
    if len(ALL_PERMISSIONS) != 25:
        raise RuntimeError(f"Expected exactly 25 RBAC permissions, got {len(ALL_PERMISSIONS)}")
    if set(ROLE_PERMISSIONS.keys()) != ALL_ROLES or set(ROLE_PRECEDENCE.keys()) != ALL_ROLES:
        raise RuntimeError("ROLE_PERMISSIONS and ROLE_PRECEDENCE roles must match AccOrgRole exactly")
    ordered_roles = sorted(ALL_ROLES, key=lambda r: ROLE_PRECEDENCE[r])
    for idx in range(len(ordered_roles) - 1):
        low_r, high_r = ordered_roles[idx], ordered_roles[idx + 1]
        if not ROLE_PERMISSIONS[low_r].issubset(ROLE_PERMISSIONS[high_r]):
            raise RuntimeError(
                f"ROLE_PRECEDENCE violation: '{low_r}' must be a permission subset of '{high_r}'"
            )
    for role_name, granted in ROLE_PERMISSIONS.items():
        unknown = granted - ALL_PERMISSIONS
        if unknown:
            raise RuntimeError(f"Role '{role_name}' defines unknown permissions: {unknown}")
    for (role_name, perm_key), policy in PROVISIONAL_PO_DEFAULTS.items():
        if role_name not in ALL_ROLES or perm_key not in ALL_PERMISSIONS:
            raise RuntimeError(f"Invalid provisional PO default cell: {(role_name, perm_key)}")
        expected = perm_key in ROLE_PERMISSIONS[role_name]
        if bool(policy["granted"]) != expected:
            raise RuntimeError(
                f"Provisional PO default mismatch for {(role_name, perm_key)}"
            )


_validate_matrix_integrity()


def normalize_role(role) -> Optional[str]:
    """Normalize an `AccOrgRole` or exact role string; reject unknown values fail-closed."""
    if isinstance(role, AccOrgRole):
        val = role.value
    elif isinstance(role, str):
        val = role.strip().lower()
    else:
        return None
    return val if val in ALL_ROLES else None


def get_role_precedence(role) -> int:
    """Return monotonic precedence rank (0 for unknown/invalid roles fail-closed)."""
    norm = normalize_role(role)
    if norm is None:
        return 0
    return int(ROLE_PRECEDENCE.get(norm, 0))


def resolve_precedence_role(current_role, incoming_role) -> tuple[AccOrgRole, str]:
    """Enforce non-downgrading precedence policy between current Accounts and CRM-mapped roles.

    Returns `(effective_role, decision)` where `decision` is one of:
    - `'upgraded'`: incoming CRM role grants strictly higher precedence than `current_role`.
    - `'preserved_higher'`: `current_role` has higher precedence; refuse silent downgrade.
    - `'unchanged'`: roles match cleanly.
    """
    cur_norm = normalize_role(current_role)
    inc_norm = normalize_role(incoming_role)
    if cur_norm is None or inc_norm is None:
        raise ValueError("Invalid Accounts role supplied for precedence comparison.")
    cur_rank = ROLE_PRECEDENCE[cur_norm]
    inc_rank = ROLE_PRECEDENCE[inc_norm]
    if inc_rank > cur_rank:
        return AccOrgRole(inc_norm), "upgraded"
    if inc_rank < cur_rank:
        return AccOrgRole(cur_norm), "preserved_higher"
    return AccOrgRole(cur_norm), "unchanged"


def get_role_permissions(role) -> frozenset[str]:
    """Return immutable granted permission set for `role` (empty frozenset if unknown)."""
    norm = normalize_role(role)
    if norm is None:
        return frozenset()
    return ROLE_PERMISSIONS.get(norm, frozenset())


def has_permission(role, permission_key: str) -> bool:
    """Return True strictly when `role` is valid and `permission_key` is known & granted."""
    if not isinstance(permission_key, str) or permission_key not in ALL_PERMISSIONS:
        return False
    return permission_key in get_role_permissions(role)


def has_all_permissions(role, *permission_keys: str) -> bool:
    """Fail-closed check requiring every requested permission key to be valid & granted."""
    if not permission_keys:
        return False
    return all(has_permission(role, perm) for perm in permission_keys)


def has_any_permission(role, *permission_keys: str) -> bool:
    """Return True if at least one valid requested permission is granted to `role`."""
    if not permission_keys:
        return False
    return any(has_permission(role, perm) for perm in permission_keys)


def missing_permissions(role, permission_keys: Iterable[str]) -> tuple[str, ...]:
    """Return ordered tuple of requested permissions denied for `role`."""
    return tuple(p for p in permission_keys if not has_permission(role, p))


def check_member_permissions(
    member: Optional[AccOrgMember],
    *permission_keys: str,
    require_active: bool = True,
) -> tuple[bool, tuple[str, ...]]:
    """Evaluate permission keys directly from an `AccOrgMember` DB row."""
    if member is None or not permission_keys:
        return False, tuple(permission_keys)
    if require_active and getattr(member, "status", None) != AccMemberStatus.ACTIVE:
        return False, tuple(str(p) for p in permission_keys)

    missing = missing_permissions(getattr(member, "role", None), permission_keys)
    return len(missing) == 0, missing


def can_edit_draft_voucher(
    role,
    *,
    actor_acc_user_id: Optional[int],
    draft_created_by_acc_user_id: Optional[int],
) -> bool:
    """Enforce `vouchers.edit_draft`, restricting `finance_executive` to own drafts (`OQ-PO-004`)."""
    norm = normalize_role(role)
    if not has_permission(norm, "vouchers.edit_draft"):
        return False
    if norm == "finance_executive":
        return (
            actor_acc_user_id is not None
            and draft_created_by_acc_user_id is not None
            and int(actor_acc_user_id) == int(draft_created_by_acc_user_id)
        )
    return True


def can_manage_member_target(
    actor_role,
    *,
    target_current_role=None,
    target_new_role=None,
    is_self: bool = False,
) -> bool:
    """Enforce non-owner & non-self privilege boundaries (`RBAC_MATRIX.md` Section 4)."""
    if is_self:
        return False
    norm_actor = normalize_role(actor_role)
    if norm_actor is None:
        return False
    if norm_actor == "owner":
        return True
    if norm_actor != "admin":
        return False

    # Admin may never invite/promote/demote/remove an Owner.
    if target_current_role is not None and normalize_role(target_current_role) in (None, "owner"):
        return False
    if target_new_role is not None and normalize_role(target_new_role) in (None, "owner"):
        return False
    return True
