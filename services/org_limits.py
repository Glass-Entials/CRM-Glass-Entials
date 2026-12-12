"""
services/org_limits.py
Centralized, server-side enforcement of organization member and storage limits.
Never trust client-supplied limit values.
"""
from model import db, Organization, OrgAuditLog, Plan


def check_member_limit(org: Organization) -> tuple[bool, str]:
    """
    Returns (allowed: bool, reason: str).
    Call before adding any new member to an organization.
    """
    limit = org.effective_member_limit
    current = org.member_count
    if current >= limit:
        return False, (
            f"Member limit reached ({current}/{limit}). "
            "Please contact your administrator or upgrade your plan."
        )
    return True, ""


def _storage_limit_error_message(org: Organization, limit_bytes: int) -> str:
    current = org.storage_used_bytes or 0
    limit_gb = round(limit_bytes / (1024 ** 3), 2)
    used_gb = round(current / (1024 ** 3), 3)
    return (
        f"Storage limit reached ({used_gb} GB / {limit_gb} GB). "
        "Please upgrade your plan or contact your administrator."
    )


def check_storage_limit(org: Organization, file_size_bytes: int) -> tuple[bool, str]:
    """
    Read-only pre-check for organization storage limit.
    Prefer reserve_storage_usage() inside write transactions for atomic enforcement.
    """
    limit = org.effective_storage_limit_bytes
    current = org.storage_used_bytes or 0
    if current + file_size_bytes > limit:
        return False, _storage_limit_error_message(org, limit)
    return True, ""


def reserve_storage_usage(
    org_or_id, file_size_bytes: int, commit: bool = False
) -> tuple[bool, str]:
    """
    Atomically verify storage quota and reserve file_size_bytes inside the active DB transaction.
    Uses populate_existing() + row-level lock (FOR UPDATE on InnoDB), refreshes linked Plan
    quota state, and executes a conditional SQL UPDATE so concurrent or stale-session uploads
    cannot race past effective_storage_limit_bytes.
    """
    org_id = org_or_id.id if isinstance(org_or_id, Organization) else int(org_or_id)
    delta = int(file_size_bytes or 0)
    if delta < 0:
        raise ValueError("Storage reservation size cannot be negative.")

    org = (
        db.session.query(Organization)
        .populate_existing()
        .filter_by(id=org_id)
        .with_for_update()
        .first()
    )
    if not org:
        return False, "Organization account not found."

    if org.plan_id is not None:
        db.session.query(Plan).populate_existing().filter_by(id=org.plan_id).first()
    db.session.expire(org, ["plan"])
    if isinstance(org_or_id, Organization) and org_or_id is not org:
        db.session.expire(org_or_id, ["plan"])

    limit = org.effective_storage_limit_bytes
    if delta == 0:
        return True, ""

    used_col = db.func.coalesce(Organization.storage_used_bytes, 0)
    res = db.session.execute(
        db.update(Organization)
        .where(
            Organization.id == org_id,
            (used_col + delta) <= limit,
        )
        .values(storage_used_bytes=used_col + delta)
    )
    db.session.expire(org, ["storage_used_bytes"])
    if isinstance(org_or_id, Organization) and org_or_id is not org:
        db.session.expire(org_or_id, ["storage_used_bytes"])

    if not res.rowcount:
        return False, _storage_limit_error_message(org, limit)

    if commit:
        db.session.commit()
    return True, ""


def add_storage_usage(org: Organization, file_size_bytes: int, commit: bool = True):
    """Atomically increment storage usage at the SQL layer."""
    delta = int(file_size_bytes or 0)
    if delta == 0:
        return
    used_col = db.func.coalesce(Organization.storage_used_bytes, 0)
    db.session.execute(
        db.update(Organization)
        .where(Organization.id == org.id)
        .values(storage_used_bytes=used_col + delta)
    )
    db.session.expire(org, ["storage_used_bytes"])
    if commit:
        db.session.commit()


def subtract_storage_usage(org: Organization, file_size_bytes: int, commit: bool = True):
    """Atomically decrement storage usage at the SQL layer. Never goes below 0."""
    delta = int(file_size_bytes or 0)
    if delta <= 0:
        return
    used_col = db.func.coalesce(Organization.storage_used_bytes, 0)
    db.session.execute(
        db.update(Organization)
        .where(Organization.id == org.id)
        .values(
            storage_used_bytes=db.case(
                (used_col > delta, used_col - delta),
                else_=0,
            )
        )
    )
    db.session.expire(org, ["storage_used_bytes"])
    if commit:
        db.session.commit()


def log_audit(org_id: int, action: str, performed_by: str, details: str = None, meta: dict = None):
    """Record a Super Admin action in the audit log."""
    entry = OrgAuditLog(
        organization_id=org_id,
        action=action,
        performed_by=performed_by,
        details=details,
        meta=meta,
    )
    db.session.add(entry)
    # Note: caller is responsible for committing
