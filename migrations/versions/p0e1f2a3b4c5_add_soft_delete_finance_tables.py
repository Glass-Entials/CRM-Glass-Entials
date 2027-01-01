"""Add soft-delete columns across Finance tables (invoices, items, attachments, settings, payments).

Revision ID: p0e1f2a3b4c5
Revises: n9d0e1f2a3b4
Create Date: 2027-01-01 10:50:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "p0e1f2a3b4c5"
down_revision = "n9d0e1f2a3b4"
branch_labels = None
depends_on = None

# (table_name, include_is_deleted, include_deleted_by)
_FINANCE_SOFT_DELETE_SPECS = (
    ("invoice", True, True),
    ("invoice_item", True, False),
    ("quotation", False, True),
    ("quotation_item", True, False),
    ("quotation_settings", True, False),
    ("quotation_custom_field", True, False),
    ("quotation_custom_field_value", True, False),
    ("quotation_term_group", True, False),
    ("quotation_term", True, False),
    ("quotation_term_link", True, False),
    ("quotation_attachment", True, False),
    ("quotation_signature", True, False),
    ("quotation_tax_summary", True, False),
    ("expense", False, True),
    ("payment", False, True),
    ("payment_remark", True, False),
    ("payment_document", True, False),
)


def _existing_columns(bind, table_name: str) -> set[str]:
    insp = sa.inspect(bind)
    if table_name not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table_name)}


def upgrade():
    bind = op.get_bind()
    for table_name, add_is_deleted, add_deleted_by in _FINANCE_SOFT_DELETE_SPECS:
        cols = _existing_columns(bind, table_name)
        if not cols:
            continue
        with op.batch_alter_table(table_name) as batch_op:
            if add_is_deleted and "is_deleted" not in cols:
                batch_op.add_column(
                    sa.Column(
                        "is_deleted",
                        sa.Boolean(),
                        server_default=sa.text("0"),
                        nullable=False,
                    )
                )
            if "deleted_at" not in cols:
                batch_op.add_column(sa.Column("deleted_at", sa.DateTime(), nullable=True))
            if add_deleted_by and "deleted_by" not in cols:
                batch_op.add_column(sa.Column("deleted_by", sa.Integer(), nullable=True))


def downgrade():
    bind = op.get_bind()
    for table_name, add_is_deleted, add_deleted_by in reversed(_FINANCE_SOFT_DELETE_SPECS):
        cols = _existing_columns(bind, table_name)
        if not cols:
            continue
        with op.batch_alter_table(table_name) as batch_op:
            if add_deleted_by and "deleted_by" in cols:
                batch_op.drop_column("deleted_by")
            if "deleted_at" in cols:
                batch_op.drop_column("deleted_at")
            if add_is_deleted and "is_deleted" in cols:
                batch_op.drop_column("is_deleted")
