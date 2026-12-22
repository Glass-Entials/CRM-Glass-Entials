"""Add acc_quotation_invoice_link, acc_invoice_payment_allocation, and acc_payment_detail tables.

Revision ID: g8b9c0d1e2f3
Revises: f7a8b9c0d1e2
Create Date: 2026-12-22 16:15:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "g8b9c0d1e2f3"
down_revision = "f7a8b9c0d1e2"
branch_labels = None
depends_on = None


def _existing_tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    if "acc_quotation_invoice_link" not in existing:
        op.create_table(
            "acc_quotation_invoice_link",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("acc_organization_id", sa.Integer(), nullable=False),
            sa.Column("crm_organization_id", sa.Integer(), nullable=False),
            sa.Column("quotation_id", sa.Integer(), nullable=False),
            sa.Column("invoice_id", sa.Integer(), nullable=False),
            sa.Column("converted_by_acc_user_id", sa.Integer(), nullable=True),
            sa.Column("notes", sa.String(length=500), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(
                ["acc_organization_id"], ["acc_organization.id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(
                ["converted_by_acc_user_id"], ["acc_user.id"], ondelete="SET NULL"
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("invoice_id", name="uq_acc_qi_link_invoice"),
        )
        op.create_index(
            "ix_acc_qi_link_org_quote",
            "acc_quotation_invoice_link",
            ["acc_organization_id", "quotation_id"],
            unique=False,
        )

    if "acc_invoice_payment_allocation" not in existing:
        op.create_table(
            "acc_invoice_payment_allocation",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("acc_organization_id", sa.Integer(), nullable=False),
            sa.Column("crm_organization_id", sa.Integer(), nullable=False),
            sa.Column("payment_id", sa.Integer(), nullable=False),
            sa.Column("invoice_id", sa.Integer(), nullable=True),
            sa.Column("allocated_amount", sa.Numeric(precision=12, scale=2), nullable=False),
            sa.Column("payment_method", sa.String(length=24), nullable=True),
            sa.Column("reference_number", sa.String(length=100), nullable=True),
            sa.Column("is_advance", sa.Boolean(), server_default=sa.text("0"), nullable=False),
            sa.Column("notes", sa.String(length=500), nullable=True),
            sa.Column("created_by_acc_user_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(
                ["acc_organization_id"], ["acc_organization.id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(
                ["created_by_acc_user_id"], ["acc_user.id"], ondelete="SET NULL"
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_acc_ipa_org_inv",
            "acc_invoice_payment_allocation",
            ["acc_organization_id", "invoice_id"],
            unique=False,
        )
        op.create_index(
            "ix_acc_ipa_org_pay",
            "acc_invoice_payment_allocation",
            ["acc_organization_id", "payment_id"],
            unique=False,
        )

    if "acc_payment_detail" not in existing:
        op.create_table(
            "acc_payment_detail",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("acc_organization_id", sa.Integer(), nullable=False),
            sa.Column("crm_organization_id", sa.Integer(), nullable=False),
            sa.Column("payment_id", sa.Integer(), nullable=False),
            sa.Column("customer_id", sa.Integer(), nullable=True),
            sa.Column("payment_method", sa.String(length=24), nullable=True),
            sa.Column("is_advance", sa.Boolean(), server_default=sa.text("0"), nullable=False),
            sa.Column("created_by_acc_user_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(
                ["acc_organization_id"], ["acc_organization.id"], ondelete="CASCADE"
            ),
            sa.ForeignKeyConstraint(
                ["created_by_acc_user_id"], ["acc_user.id"], ondelete="SET NULL"
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("payment_id", name="uq_acc_pay_detail_payment"),
        )
        op.create_index(
            "ix_acc_pay_detail_org",
            "acc_payment_detail",
            ["acc_organization_id", "crm_organization_id"],
            unique=False,
        )


def downgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    if "acc_payment_detail" in existing:
        op.drop_index("ix_acc_pay_detail_org", table_name="acc_payment_detail")
        op.drop_table("acc_payment_detail")

    if "acc_invoice_payment_allocation" in existing:
        op.drop_index("ix_acc_ipa_org_pay", table_name="acc_invoice_payment_allocation")
        op.drop_index("ix_acc_ipa_org_inv", table_name="acc_invoice_payment_allocation")
        op.drop_table("acc_invoice_payment_allocation")

    if "acc_quotation_invoice_link" in existing:
        op.drop_index("ix_acc_qi_link_org_quote", table_name="acc_quotation_invoice_link")
        op.drop_table("acc_quotation_invoice_link")
