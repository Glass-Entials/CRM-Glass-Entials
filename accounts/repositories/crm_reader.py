"""Read-only CRM access boundary returning immutable DTOs (never mutable ORM entities)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import select

from model import (
    Customer,
    Invoice,
    OrderMaster,
    Organization,
    OrganizationMember,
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
        rows = db.session.execute(
            select(
                Invoice.id,
                Invoice.organization_id,
                Invoice.invoice_number,
                Invoice.customer_id,
                Invoice.status,
                Invoice.total_amount,
                Invoice.issue_date,
            )
            .where(Invoice.organization_id == crm_organization_id)
            .order_by(Invoice.id.desc())
            .limit(safe_limit)
        ).all()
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
