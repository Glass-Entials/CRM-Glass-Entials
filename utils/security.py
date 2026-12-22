import os
from functools import wraps
from urllib.parse import urlparse, urljoin

from flask import abort, current_app, request
from flask_login import current_user
from werkzeug.utils import secure_filename


MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def role_value(user):
    role = getattr(user, "role", None)
    val = getattr(role, "value", role)
    return str(val).lower() if val else None


def is_admin_or_accountant(user, org_id=None):
    """Return True for CRM Admin/Manager/Owner or active Accountant in `org_id`."""
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if not bool(getattr(user, "is_active", True)):
        return False

    r_val = role_value(user)
    if r_val in ("admin", "manager", "super_admin", "superadmin"):
        return True

    target_org_id = org_id or getattr(user, "organization_id", None)
    if not target_org_id:
        return False

    from sqlalchemy import inspect as sa_inspect
    from model import Employee, OrganizationMember, OrgMemberRole, db

    member = OrganizationMember.query.filter_by(
        user_id=user.id, organization_id=target_org_id, status="active"
    ).first()
    if member and member.role in (OrgMemberRole.OWNER, OrgMemberRole.ADMIN):
        return True

    emp = (
        Employee.query.filter_by(user_id=user.id, organization_id=target_org_id)
        .filter(Employee.is_deleted.isnot(True))
        .first()
    )
    if emp and (emp.position or "").strip().lower() == "accountant":
        return True

    try:
        tables = set(sa_inspect(db.engine).get_table_names())
        if {"acc_organization", "acc_user", "acc_org_member"}.issubset(tables):
            from model import (
                AccMemberStatus,
                AccOrgMember,
                AccOrgRole,
                AccOrganization,
                AccOrganizationStatus,
                AccUser,
            )

            acc_row = (
                db.session.query(AccOrgMember.id)
                .join(
                    AccOrganization,
                    AccOrgMember.acc_organization_id == AccOrganization.id,
                )
                .join(AccUser, AccOrgMember.acc_user_id == AccUser.id)
                .filter(
                    AccOrganization.crm_organization_id == int(target_org_id),
                    AccOrganization.status == AccOrganizationStatus.ACTIVE,
                    AccUser.crm_user_id == int(user.id),
                    AccUser.is_active.is_(True),
                    AccOrgMember.status == AccMemberStatus.ACTIVE,
                    AccOrgMember.role.in_(
                        (AccOrgRole.OWNER, AccOrgRole.ADMIN, AccOrgRole.ACCOUNTANT)
                    ),
                )
                .first()
            )
            if acc_row is not None:
                return True
    except Exception:
        pass

    return False


def require_roles(*roles):
    allowed = {str(getattr(role, "value", role)).lower() for role in roles}

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not current_user.is_authenticated:
                abort(401)
            u_role = role_value(current_user)
            if u_role not in allowed:
                current_app.logger.error(f"403 ERROR: User {current_user.username} has role '{u_role}', but allowed roles are {allowed}")
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def is_safe_redirect(target):
    if not target:
        return False
    host_url = request.host_url
    ref_url = urlparse(host_url)
    test_url = urlparse(urljoin(host_url, target))
    return test_url.scheme in ("http", "https") and ref_url.netloc == test_url.netloc


def safe_redirect_target(target, fallback):
    return target if is_safe_redirect(target) else fallback


def parse_optional_id(value):
    if value in (None, "", "none", "unassigned"):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        abort(400)


def tenant_record_id(model, raw_id, org_id, *, allow_none=True, **filters):
    record_id = parse_optional_id(raw_id)
    if record_id is None:
        if allow_none:
            return None
        abort(400)
    query = model.query.filter_by(id=record_id, organization_id=org_id, **filters)
    record = query.first()
    if not record:
        abort(404)
    return record.id


def validate_upload(file, allowed_extensions, *, max_bytes=MAX_UPLOAD_BYTES):
    if not file or not file.filename:
        return None

    filename = secure_filename(file.filename)
    if "." not in filename:
        abort(400)

    extension = filename.rsplit(".", 1)[1].lower()
    if extension not in allowed_extensions:
        abort(400)

    pos = file.stream.tell()
    file.stream.seek(0, os.SEEK_END)
    size = file.stream.tell()
    file.stream.seek(pos)
    if size > max_bytes:
        abort(413)

    return filename, extension, size


def upload_root(*parts):
    return os.path.join(current_app.config["UPLOAD_FOLDER"], *parts)
