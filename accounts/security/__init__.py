"""Security primitives and database write guards for GlassEntials Accounts."""

from accounts.security.db_guard import (
    CRMWriteForbiddenError,
    install_crm_read_guard,
    is_accounts_table_name,
)

__all__ = [
    "CRMWriteForbiddenError",
    "install_crm_read_guard",
    "is_accounts_table_name",
]
