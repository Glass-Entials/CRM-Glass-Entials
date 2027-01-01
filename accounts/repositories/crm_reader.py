"""Read-only CRM access boundary returning immutable DTOs (never mutable ORM entities)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, inspect as sa_inspect, select
from sqlalchemy.exc import SQLAlchemyError

from model import (
    Customer,
    Employee,
    Expense,
    Invoice,
    InvoiceStatus,
    OrderMaster,
    Organization,
    OrganizationMember,
    Payment,
    PaymentStatus,
    User,
    Vendor,
    db,
)


def _enum_str(value) -> str:
    if value is None:
        return ""
    return value.value if hasattr(value, "value") else str(value)


def _to_decimal(value) -> Decimal:
    if value is None:
        return Decimal("0.00")
    if isinstance(value, Decimal):
        return value.quantize(Decimal("0.01"))
    return Decimal(str(value)).quantize(Decimal("0.01"))


@dataclass(frozen=True)
class CRMOrganizationDTO:
    id: int
    name: str
    slug: Optional[str]
    unique_code: str
    status: str
    is_active: bool
    has_crm_access: bool


@dataclass(frozen=True)
class CRMUserDTO:
    id: int
    username: str
    email: str
    phone_number: Optional[str]
    role: str
    is_active: bool
    organization_id: Optional[int]


@dataclass(frozen=True)
class CRMMemberDTO:
    id: int
    organization_id: int
    user_id: int
    role: str
    status: str


@dataclass(frozen=True)
class CRMAdminContactDTO:
    user_id: int
    username: str
    email: str
    role: str


@dataclass(frozen=True)
class CRMOrgMemberStateDTO:
    member_id: int
    organization_id: int
    user_id: int
    username: str
    email: str
    phone_number: Optional[str]
    user_role: str
    user_is_active: bool
    member_role: str
    member_status: str
    employee_deleted: bool

    @property
    def is_eligible(self) -> bool:
        return bool(self.user_is_active) and self.member_status == "active" and not bool(self.employee_deleted)


@dataclass(frozen=True)
class CRMOrgUserCandidateDTO:
    organization_id: int
    user_id: int
    username: str
    email: str
    employee_email: Optional[str]
    phone_number: Optional[str]
    employee_phone_number: Optional[str]
    user_role: str
    user_is_active: bool
    member_role: str
    member_status: str
    employee_deleted: bool
    has_org_member_row: bool

    @property
    def is_eligible(self) -> bool:
        return bool(self.user_is_active) and self.member_status == "active" and not bool(self.employee_deleted)


@dataclass(frozen=True)
class CRMCustomerDTO:
    id: int
    organization_id: int
    name: str
    company: Optional[str]
    email: Optional[str]
    phone: Optional[str]
    gst_number: Optional[str]


@dataclass(frozen=True)
class CRMVendorDTO:
    id: int
    organization_id: int
    name: str
    phone: Optional[str]
    email: Optional[str]
    gst_number: Optional[str]


@dataclass(frozen=True)
class CRMOrderSummaryDTO:
    id: int
    organization_id: int
    order_number: str
    status: str
    total_amount: Decimal
    order_date: Optional[datetime]


@dataclass(frozen=True)
class CRMInvoiceSummaryDTO:
    id: int
    organization_id: int
    invoice_number: str
    customer_id: int
    status: str
    total_amount: Decimal
    issue_date: Optional[datetime]


@dataclass(frozen=True)
class CRMDashboardHealthDTO:
    customer_count: int = 0
    vendor_count: int = 0
    order_count: int = 0
    orders_total: Decimal = Decimal("0.00")
    invoice_count: int = 0
    paid_invoice_count: int = 0
    invoiced_total: Decimal = Decimal("0.00")
    unpaid_overdue_receivables: Decimal = Decimal("0.00")
    payment_received_total: Decimal = Decimal("0.00")
    payment_pending_total: Decimal = Decimal("0.00")
    expense_count: int = 0
    expenses_total: Decimal = Decimal("0.00")


class CRMReaderRepository:
    """Strictly read-only query boundary for CRM-owned tables scoped by crm_organization_id."""

    @staticmethod
    def get_organization_by_id(crm_organization_id: int | None) -> Optional[CRMOrganizationDTO]:
        if not crm_organization_id or crm_organization_id <= 0:
            return None
        row = db.session.execute(
            select(
                Organization.id,
                Organization.name,
                Organization.slug,
                Organization.unique_code,
                Organization.status,
                Organization.is_active,
            ).where(Organization.id == crm_organization_id)
        ).first()
        if not row:
            return None
        status_str = _enum_str(row.status)
        return CRMOrganizationDTO(
            id=row.id,
            name=row.name,
            slug=row.slug,
            unique_code=row.unique_code,
            status=status_str,
            is_active=bool(row.is_active),
            has_crm_access=status_str in ("active", "grace"),
        )

    @staticmethod
    def get_organization_by_exact_code(unique_code: str | None) -> Optional[CRMOrganizationDTO]:
        """Exact uppercase lookup only (never wildcard) to prevent org enumeration."""
        code = str(unique_code or "").strip().upper()
        if not code:
            return None
        row = db.session.execute(
            select(
                Organization.id,
                Organization.name,
                Organization.slug,
                Organization.unique_code,
                Organization.status,
                Organization.is_active,
            ).where(Organization.unique_code == code)
        ).first()
        if not row:
            return None
        status_str = _enum_str(row.status)
        return CRMOrganizationDTO(
            id=row.id,
            name=row.name,
            slug=row.slug,
            unique_code=row.unique_code,
            status=status_str,
            is_active=bool(row.is_active),
            has_crm_access=status_str in ("active", "grace"),
        )

    @staticmethod
    def get_user_by_id(crm_user_id: int | None) -> Optional[CRMUserDTO]:
        if not crm_user_id or crm_user_id <= 0:
            return None
        row = db.session.execute(
            select(
                User.id,
                User.username,
                User.email,
                User.phone_number,
                User.role,
                User.is_active,
                User.organization_id,
            ).where(User.id == crm_user_id)
        ).first()
        if not row:
            return None
        return CRMUserDTO(
            id=row.id,
            username=row.username,
            email=row.email,
            phone_number=row.phone_number,
            role=_enum_str(row.role),
            is_active=bool(row.is_active),
            organization_id=row.organization_id,
        )

    @staticmethod
    def get_active_org_member(
        crm_organization_id: int | None, crm_user_id: int | None
    ) -> Optional[CRMMemberDTO]:
        if not crm_organization_id or not crm_user_id:
            return None
        row = db.session.execute(
            select(
                OrganizationMember.id,
                OrganizationMember.organization_id,
                OrganizationMember.user_id,
                OrganizationMember.role,
                OrganizationMember.status,
            ).where(
                OrganizationMember.organization_id == crm_organization_id,
                OrganizationMember.user_id == crm_user_id,
                OrganizationMember.status == "active",
            )
        ).first()
        if not row:
            return None
        return CRMMemberDTO(
            id=row.id,
            organization_id=row.organization_id,
            user_id=row.user_id,
            role=_enum_str(row.role),
            status=row.status,
        )

    @staticmethod
    def list_active_org_admin_contacts(
        crm_organization_id: int | None,
    ) -> list[CRMAdminContactDTO]:
        """Return read-only contact info for active CRM Owners/Admins of an org."""
        if not crm_organization_id or crm_organization_id <= 0:
            return []
        rows = db.session.execute(
            select(
                OrganizationMember.user_id,
                OrganizationMember.role,
                User.username,
                User.email,
                User.is_active,
            )
            .join(User, OrganizationMember.user_id == User.id)
            .where(
                OrganizationMember.organization_id == crm_organization_id,
                OrganizationMember.status == "active",
                User.is_active.is_(True),
            )
        ).all()
        contacts: list[CRMAdminContactDTO] = []
        for row in rows:
            role_str = _enum_str(row.role).lower()
            email_val = str(row.email or "").strip().lower()
            if role_str in ("owner", "admin") and email_val:
                contacts.append(
                    CRMAdminContactDTO(
                        user_id=int(row.user_id),
                        username=row.username,
                        email=email_val,
                        role=role_str,
                    )
                )
        return contacts

    @staticmethod
    def get_org_member_state(
        crm_organization_id: int | None, crm_user_id: int | None
    ) -> Optional[CRMOrgMemberStateDTO]:
        """Return live CRM user, org membership, and employee deletion state for one user."""
        if not crm_organization_id or not crm_user_id:
            return None
        has_emp_table = "employee" in sa_inspect(db.engine).get_table_names()
        stmt = (
            select(
                OrganizationMember.id.label("member_id"),
                OrganizationMember.organization_id,
                OrganizationMember.user_id,
                OrganizationMember.role.label("member_role"),
                OrganizationMember.status.label("member_status"),
                User.username,
                User.email,
                User.phone_number,
                User.role.label("user_role"),
                User.is_active.label("user_is_active"),
                *(
                    [func.coalesce(Employee.is_deleted, False).label("employee_deleted")]
                    if has_emp_table
                    else []
                ),
            )
            .join(User, OrganizationMember.user_id == User.id)
        )
        if has_emp_table:
            stmt = stmt.outerjoin(Employee, Employee.user_id == User.id)
        row = db.session.execute(
            stmt.where(
                OrganizationMember.organization_id == int(crm_organization_id),
                OrganizationMember.user_id == int(crm_user_id),
            )
        ).first()
        if row:
            return CRMOrgMemberStateDTO(
                member_id=int(row.member_id),
                organization_id=int(row.organization_id),
                user_id=int(row.user_id),
                username=str(row.username or ""),
                email=str(row.email or ""),
                phone_number=row.phone_number,
                user_role=_enum_str(row.user_role),
                user_is_active=bool(row.user_is_active),
                member_role=_enum_str(row.member_role),
                member_status=str(row.member_status or "").strip().lower(),
                employee_deleted=bool(getattr(row, "employee_deleted", False)),
            )

        # Fallback: OAuth / legacy CRM users attached directly via User.organization_id (or Employee.organization_id) without OrganizationMember row
        org_id_int = int(crm_organization_id)
        uid_int = int(crm_user_id)
        fallback_stmt = select(
            User.id.label("user_id"),
            User.organization_id,
            User.username,
            User.email,
            User.phone_number,
            User.role.label("user_role"),
            User.is_active.label("user_is_active"),
            *(
                [func.coalesce(Employee.is_deleted, False).label("employee_deleted")]
                if has_emp_table
                else []
            ),
        )
        if has_emp_table:
            fallback_stmt = fallback_stmt.outerjoin(Employee, Employee.user_id == User.id).where(
                User.id == uid_int,
                (User.organization_id == org_id_int) | (Employee.organization_id == org_id_int),
            )
        else:
            fallback_stmt = fallback_stmt.where(
                User.id == uid_int,
                User.organization_id == org_id_int,
            )
        fallback_row = db.session.execute(fallback_stmt).first()
        if not fallback_row:
            return None
        role_val = _enum_str(fallback_row.user_role).lower()
        return CRMOrgMemberStateDTO(
            member_id=0,
            organization_id=org_id_int,
            user_id=int(fallback_row.user_id),
            username=str(fallback_row.username or ""),
            email=str(fallback_row.email or ""),
            phone_number=fallback_row.phone_number,
            user_role=role_val,
            user_is_active=bool(fallback_row.user_is_active),
            member_role="admin" if role_val == "admin" else "member",
            member_status="active" if bool(fallback_row.user_is_active) else "pending",
            employee_deleted=bool(getattr(fallback_row, "employee_deleted", False)),
        )

    @staticmethod
    def list_org_member_states(
        crm_organization_id: int | None,
    ) -> list[CRMOrgMemberStateDTO]:
        """Return live CRM membership + user activation states for all members of an org."""
        if not crm_organization_id or crm_organization_id <= 0:
            return []
        org_id_int = int(crm_organization_id)
        has_emp_table = "employee" in sa_inspect(db.engine).get_table_names()
        stmt = (
            select(
                OrganizationMember.id.label("member_id"),
                OrganizationMember.organization_id,
                OrganizationMember.user_id,
                OrganizationMember.role.label("member_role"),
                OrganizationMember.status.label("member_status"),
                User.username,
                User.email,
                User.phone_number,
                User.role.label("user_role"),
                User.is_active.label("user_is_active"),
                *(
                    [func.coalesce(Employee.is_deleted, False).label("employee_deleted")]
                    if has_emp_table
                    else []
                ),
            )
            .join(User, OrganizationMember.user_id == User.id)
        )
        if has_emp_table:
            stmt = stmt.outerjoin(Employee, Employee.user_id == User.id)
        rows = db.session.execute(
            stmt.where(OrganizationMember.organization_id == org_id_int)
            .order_by(OrganizationMember.id.asc())
        ).all()

        results: list[CRMOrgMemberStateDTO] = []
        seen_user_ids: set[int] = set()
        for row in rows:
            uid = int(row.user_id)
            seen_user_ids.add(uid)
            results.append(
                CRMOrgMemberStateDTO(
                    member_id=int(row.member_id),
                    organization_id=int(row.organization_id),
                    user_id=uid,
                    username=str(row.username or ""),
                    email=str(row.email or ""),
                    phone_number=row.phone_number,
                    user_role=_enum_str(row.user_role),
                    user_is_active=bool(row.user_is_active),
                    member_role=_enum_str(row.member_role),
                    member_status=str(row.member_status or "").strip().lower(),
                    employee_deleted=bool(getattr(row, "employee_deleted", False)),
                )
            )

        # Include OAuth/legacy CRM users directly assigned to org without an explicit OrganizationMember row
        fallback_stmt = select(
            User.id.label("user_id"),
            User.username,
            User.email,
            User.phone_number,
            User.role.label("user_role"),
            User.is_active.label("user_is_active"),
            *(
                [func.coalesce(Employee.is_deleted, False).label("employee_deleted")]
                if has_emp_table
                else []
            ),
        )
        if has_emp_table:
            fallback_stmt = fallback_stmt.outerjoin(Employee, Employee.user_id == User.id).where(
                (User.organization_id == org_id_int) | (Employee.organization_id == org_id_int)
            )
        else:
            fallback_stmt = fallback_stmt.where(User.organization_id == org_id_int)
        for fb in db.session.execute(fallback_stmt.order_by(User.id.asc())).all():
            uid = int(fb.user_id)
            if uid in seen_user_ids:
                continue
            seen_user_ids.add(uid)
            role_val = _enum_str(fb.user_role).lower()
            results.append(
                CRMOrgMemberStateDTO(
                    member_id=0,
                    organization_id=org_id_int,
                    user_id=uid,
                    username=str(fb.username or ""),
                    email=str(fb.email or ""),
                    phone_number=fb.phone_number,
                    user_role=role_val,
                    user_is_active=bool(fb.user_is_active),
                    member_role="admin" if role_val == "admin" else "member",
                    member_status="active" if bool(fb.user_is_active) else "pending",
                    employee_deleted=bool(getattr(fb, "employee_deleted", False)),
                )
            )
        return results

    @staticmethod
    def list_org_user_candidates(
        crm_organization_id: int | None,
    ) -> list[CRMOrgUserCandidateDTO]:
        """Return all CRM users belonging to `crm_organization_id`, including OAuth/legacy users without an OrganizationMember row."""
        if not crm_organization_id or crm_organization_id <= 0:
            return []
        org_id = int(crm_organization_id)
        has_emp_table = "employee" in sa_inspect(db.engine).get_table_names()

        # 1. Explicit OrganizationMember rows
        mem_stmt = (
            select(
                OrganizationMember.organization_id,
                OrganizationMember.user_id,
                OrganizationMember.role.label("member_role"),
                OrganizationMember.status.label("member_status"),
                User.username,
                User.email,
                User.phone_number,
                User.role.label("user_role"),
                User.is_active.label("user_is_active"),
                *(
                    [
                        Employee.email.label("employee_email"),
                        Employee.phone_number.label("employee_phone_number"),
                        func.coalesce(Employee.is_deleted, False).label("employee_deleted"),
                    ]
                    if has_emp_table
                    else []
                ),
            )
            .join(User, OrganizationMember.user_id == User.id)
        )
        if has_emp_table:
            mem_stmt = mem_stmt.outerjoin(Employee, Employee.user_id == User.id)
        mem_rows = db.session.execute(
            mem_stmt.where(OrganizationMember.organization_id == org_id)
            .order_by(OrganizationMember.id.asc())
        ).all()

        results: list[CRMOrgUserCandidateDTO] = []
        seen_user_ids: set[int] = set()
        for row in mem_rows:
            uid = int(row.user_id)
            seen_user_ids.add(uid)
            results.append(
                CRMOrgUserCandidateDTO(
                    organization_id=int(row.organization_id),
                    user_id=uid,
                    username=str(row.username or ""),
                    email=str(row.email or ""),
                    employee_email=getattr(row, "employee_email", None),
                    phone_number=row.phone_number,
                    employee_phone_number=getattr(row, "employee_phone_number", None),
                    user_role=_enum_str(row.user_role),
                    user_is_active=bool(row.user_is_active),
                    member_role=_enum_str(row.member_role),
                    member_status=str(row.member_status or "").strip().lower(),
                    employee_deleted=bool(getattr(row, "employee_deleted", False)),
                    has_org_member_row=True,
                )
            )

        # 2. Fallback: CRM users assigned directly via User.organization_id (or Employee.organization_id) without an OrganizationMember row
        user_stmt = select(
            User.id.label("user_id"),
            User.organization_id,
            User.username,
            User.email,
            User.phone_number,
            User.role.label("user_role"),
            User.is_active.label("user_is_active"),
            *(
                [
                    Employee.email.label("employee_email"),
                    Employee.phone_number.label("employee_phone_number"),
                    Employee.organization_id.label("employee_org_id"),
                    func.coalesce(Employee.is_deleted, False).label("employee_deleted"),
                ]
                if has_emp_table
                else []
            ),
        )
        if has_emp_table:
            user_stmt = user_stmt.outerjoin(Employee, Employee.user_id == User.id)
            user_stmt = user_stmt.where(
                (User.organization_id == org_id) | (Employee.organization_id == org_id)
            )
        else:
            user_stmt = user_stmt.where(User.organization_id == org_id)

        direct_rows = db.session.execute(user_stmt.order_by(User.id.asc())).all()
        for row in direct_rows:
            uid = int(row.user_id)
            if uid in seen_user_ids:
                continue
            seen_user_ids.add(uid)
            role_val = _enum_str(row.user_role).lower()
            mapped_member_role = "admin" if role_val == "admin" else "member"
            results.append(
                CRMOrgUserCandidateDTO(
                    organization_id=org_id,
                    user_id=uid,
                    username=str(row.username or ""),
                    email=str(row.email or ""),
                    employee_email=getattr(row, "employee_email", None),
                    phone_number=row.phone_number,
                    employee_phone_number=getattr(row, "employee_phone_number", None),
                    user_role=role_val,
                    user_is_active=bool(row.user_is_active),
                    member_role=mapped_member_role,
                    member_status="active" if bool(row.user_is_active) else "pending",
                    employee_deleted=bool(getattr(row, "employee_deleted", False)),
                    has_org_member_row=False,
                )
            )
        return results

    @staticmethod
    def get_org_user_candidate(
        crm_organization_id: int | None,
        crm_user_id: int | None,
    ) -> Optional[CRMOrgUserCandidateDTO]:
        if not crm_organization_id or not crm_user_id:
            return None
        target_uid = int(crm_user_id)
        for cand in CRMReaderRepository.list_org_user_candidates(crm_organization_id):
            if int(cand.user_id) == target_uid:
                return cand
        return None

    @staticmethod
    def list_active_org_ids_for_user(crm_user_id: int | None) -> list[int]:
        """Return active CRM organization IDs for a CRM user (read-only)."""
        if not crm_user_id or crm_user_id <= 0:
            return []
        uid_int = int(crm_user_id)
        org_rows = db.session.execute(
            select(OrganizationMember.organization_id, OrganizationMember.status).where(
                OrganizationMember.user_id == uid_int,
            )
        ).all()
        all_member_org_ids = {int(r[0]) for r in org_rows}
        active_org_ids = [
            int(r[0]) for r in org_rows if str(r[1] or "").strip().lower() == "active"
        ]
        u_row = db.session.execute(
            select(User.organization_id, User.is_active).where(User.id == uid_int)
        ).first()
        if u_row and u_row[0] is not None and bool(u_row[1]):
            fallback_oid = int(u_row[0])
            if fallback_oid not in all_member_org_ids:
                active_org_ids.append(fallback_oid)
        return active_org_ids

    @staticmethod
    def list_customers(crm_organization_id: int | None, limit: int = 100) -> list[CRMCustomerDTO]:
        if not crm_organization_id or crm_organization_id <= 0:
            return []
        safe_limit = max(1, min(int(limit), 500))
        rows = db.session.execute(
            select(
                Customer.id,
                Customer.organization_id,
                Customer.name,
                Customer.company,
                Customer.email,
                Customer.phone_number,
                Customer.gst_number,
            )
            .where(
                Customer.organization_id == crm_organization_id,
                Customer.is_deleted.is_(False),
            )
            .order_by(Customer.id.desc())
            .limit(safe_limit)
        ).all()
        return [
            CRMCustomerDTO(
                id=r.id,
                organization_id=r.organization_id,
                name=r.name,
                company=r.company,
                email=r.email,
                phone=r.phone_number,
                gst_number=r.gst_number,
            )
            for r in rows
        ]

    @staticmethod
    def list_vendors(crm_organization_id: int | None, limit: int = 100) -> list[CRMVendorDTO]:
        if not crm_organization_id or crm_organization_id <= 0:
            return []
        safe_limit = max(1, min(int(limit), 500))
        rows = db.session.execute(
            select(
                Vendor.id,
                Vendor.organization_id,
                Vendor.company_name,
                Vendor.phone,
                Vendor.email,
                Vendor.gstin,
            )
            .where(
                Vendor.organization_id == crm_organization_id,
                Vendor.is_deleted.is_(False),
            )
            .order_by(Vendor.id.desc())
            .limit(safe_limit)
        ).all()
        return [
            CRMVendorDTO(
                id=r.id,
                organization_id=r.organization_id,
                name=r.company_name,
                phone=r.phone,
                email=r.email,
                gst_number=r.gstin,
            )
            for r in rows
        ]

    @staticmethod
    def list_orders(crm_organization_id: int | None, limit: int = 100) -> list[CRMOrderSummaryDTO]:
        if not crm_organization_id or crm_organization_id <= 0:
            return []
        safe_limit = max(1, min(int(limit), 500))
        rows = db.session.execute(
            select(
                OrderMaster.id,
                OrderMaster.organization_id,
                OrderMaster.master_order_number,
                OrderMaster.status,
                OrderMaster.net_order_amount,
                OrderMaster.order_date,
            )
            .where(
                OrderMaster.organization_id == crm_organization_id,
                OrderMaster.is_deleted.is_(False),
            )
            .order_by(OrderMaster.id.desc())
            .limit(safe_limit)
        ).all()
        return [
            CRMOrderSummaryDTO(
                id=r.id,
                organization_id=r.organization_id,
                order_number=r.master_order_number,
                status=_enum_str(r.status),
                total_amount=_to_decimal(r.net_order_amount),
                order_date=r.order_date,
            )
            for r in rows
        ]

    @staticmethod
    def list_invoices(
        crm_organization_id: int | None, limit: int = 100
    ) -> list[CRMInvoiceSummaryDTO]:
        if not crm_organization_id or crm_organization_id <= 0:
            return []
        safe_limit = max(1, min(int(limit), 500))
        insp = sa_inspect(db.engine)
        inv_cols = {c["name"] for c in insp.get_columns("invoice")} if "invoice" in insp.get_table_names() else set()
        stmt = select(
            Invoice.id,
            Invoice.organization_id,
            Invoice.invoice_number,
            Invoice.customer_id,
            Invoice.status,
            Invoice.total_amount,
            Invoice.issue_date,
        ).where(Invoice.organization_id == crm_organization_id)
        if "is_deleted" in inv_cols:
            stmt = stmt.where(Invoice.is_deleted.isnot(True))
        rows = db.session.execute(stmt.order_by(Invoice.id.desc()).limit(safe_limit)).all()
        return [
            CRMInvoiceSummaryDTO(
                id=r.id,
                organization_id=r.organization_id,
                invoice_number=r.invoice_number,
                customer_id=r.customer_id,
                status=_enum_str(r.status),
                total_amount=_to_decimal(r.total_amount),
                issue_date=r.issue_date,
            )
            for r in rows
        ]

    @staticmethod
    def get_dashboard_health_summary(
        crm_organization_id: int | None,
    ) -> CRMDashboardHealthDTO:
        """Read-only aggregate financial snapshot for a CRM-linked organization."""
        if not crm_organization_id or crm_organization_id <= 0:
            return CRMDashboardHealthDTO()

        try:
            existing_tables = set(sa_inspect(db.engine).get_table_names())
        except Exception:
            return CRMDashboardHealthDTO()

        def _safe_scalar(stmt, default=0):
            try:
                val = db.session.execute(stmt).scalar()
                return default if val is None else val
            except SQLAlchemyError:
                return default

        customer_count = (
            int(
                _safe_scalar(
                    select(func.count(Customer.id)).where(
                        Customer.organization_id == crm_organization_id,
                        Customer.is_deleted.is_(False),
                    ),
                    0,
                )
            )
            if "customer" in existing_tables
            else 0
        )
        vendor_count = (
            int(
                _safe_scalar(
                    select(func.count(Vendor.id)).where(
                        Vendor.organization_id == crm_organization_id,
                        Vendor.is_deleted.is_(False),
                    ),
                    0,
                )
            )
            if "vendor" in existing_tables
            else 0
        )

        order_count, orders_total = 0, Decimal("0.00")
        if "order_master" in existing_tables:
            try:
                ord_row = db.session.execute(
                    select(
                        func.count(OrderMaster.id),
                        func.coalesce(func.sum(OrderMaster.net_order_amount), 0),
                    ).where(
                        OrderMaster.organization_id == crm_organization_id,
                        OrderMaster.is_deleted.is_(False),
                    )
                ).first()
                if ord_row:
                    order_count = int(ord_row[0] or 0)
                    orders_total = _to_decimal(ord_row[1])
            except SQLAlchemyError:
                pass

        invoice_count, paid_invoice_count = 0, 0
        invoiced_total, unpaid_overdue = Decimal("0.00"), Decimal("0.00")
        if "invoice" in existing_tables:
            try:
                inv_cols = {c["name"] for c in sa_inspect(db.engine).get_columns("invoice")}
                inv_filters = [Invoice.organization_id == crm_organization_id]
                if "is_deleted" in inv_cols:
                    inv_filters.append(Invoice.is_deleted.isnot(True))
                inv_row = db.session.execute(
                    select(
                        func.count(Invoice.id),
                        func.coalesce(func.sum(Invoice.total_amount), 0),
                    ).where(*inv_filters)
                ).first()
                if inv_row:
                    invoice_count = int(inv_row[0] or 0)
                    invoiced_total = _to_decimal(inv_row[1])

                paid_invoice_count = int(
                    _safe_scalar(
                        select(func.count(Invoice.id)).where(
                            *inv_filters,
                            Invoice.status == InvoiceStatus.PAID,
                        ),
                        0,
                    )
                )
                unpaid_overdue = _to_decimal(
                    _safe_scalar(
                        select(func.coalesce(func.sum(Invoice.total_amount), 0)).where(
                            *inv_filters,
                            Invoice.status.in_(
                                (
                                    InvoiceStatus.UNPAID,
                                    InvoiceStatus.PARTIALLY_PAID,
                                    InvoiceStatus.OVERDUE,
                                )
                            ),
                        ),
                        0,
                    )
                )
            except SQLAlchemyError:
                pass

        payment_received_total, payment_pending_total = Decimal("0.00"), Decimal("0.00")
        if "payment" in existing_tables:
            pay_cols = {c["name"] for c in sa_inspect(db.engine).get_columns("payment")}
            pay_active = [Payment.is_deleted.isnot(True)] if "is_deleted" in pay_cols else []
            payment_received_total = _to_decimal(
                _safe_scalar(
                    select(func.coalesce(func.sum(Payment.amount), 0)).where(
                        Payment.organization_id == crm_organization_id,
                        Payment.status == PaymentStatus.RECEIVED,
                        *pay_active,
                    ),
                    0,
                )
            )
            payment_pending_total = _to_decimal(
                _safe_scalar(
                    select(func.coalesce(func.sum(Payment.amount), 0)).where(
                        Payment.organization_id == crm_organization_id,
                        Payment.status == PaymentStatus.PENDING,
                        *pay_active,
                    ),
                    0,
                )
            )

        expense_count, expenses_total = 0, Decimal("0.00")
        if "expense" in existing_tables:
            try:
                exp_row = db.session.execute(
                    select(
                        func.count(Expense.id),
                        func.coalesce(func.sum(Expense.amount), 0),
                    ).where(
                        Expense.organization_id == crm_organization_id,
                        Expense.is_deleted.is_(False),
                    )
                ).first()
                if exp_row:
                    expense_count = int(exp_row[0] or 0)
                    expenses_total = _to_decimal(exp_row[1])
            except SQLAlchemyError:
                pass

        return CRMDashboardHealthDTO(
            customer_count=customer_count,
            vendor_count=vendor_count,
            order_count=order_count,
            orders_total=orders_total,
            invoice_count=invoice_count,
            paid_invoice_count=paid_invoice_count,
            invoiced_total=invoiced_total,
            unpaid_overdue_receivables=unpaid_overdue,
            payment_received_total=payment_received_total,
            payment_pending_total=payment_pending_total,
            expense_count=expense_count,
            expenses_total=expenses_total,
        )
