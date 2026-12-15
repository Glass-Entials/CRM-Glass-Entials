"""Read-only repositories for canonical CRM tables."""

from accounts.repositories.crm_reader import (
    CRMCustomerDTO,
    CRMInvoiceSummaryDTO,
    CRMMemberDTO,
    CRMOrderSummaryDTO,
    CRMOrganizationDTO,
    CRMReaderRepository,
    CRMUserDTO,
    CRMVendorDTO,
)

__all__ = [
    "CRMCustomerDTO",
    "CRMInvoiceSummaryDTO",
    "CRMMemberDTO",
    "CRMOrderSummaryDTO",
    "CRMOrganizationDTO",
    "CRMReaderRepository",
    "CRMUserDTO",
    "CRMVendorDTO",
]
