"""Add acc_bank_account and acc_upi_account tables for Accounts Quotations/Invoices.

Revision ID: i0d1e2f3a4b5
Revises: h9c0d1e2f3a4
Create Date: 2026-12-31 15:20:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "i0d1e2f3a4b5"
down_revision = "h9c0d1e2f3a4"
branch_labels = None
depends_on = None


def _existing_tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    if "acc_bank_account" not in existing:
        op.create_table(
            "acc_bank_account",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("acc_organization_id", sa.Integer(), nullable=False),
            sa.Column("crm_organization_id", sa.Integer(), nullable=True),
            sa.Column("bank_name", sa.String(length=150), nullable=False),
            sa.Column("account_number", sa.String(length=60), nullable=False),
            sa.Column("ifsc_code", sa.String(length=30), nullable=True),
            sa.Column("branch", sa.String(length=150), nullable=True),
            sa.Column("beneficiary_name", sa.String(length=150), nullable=True),
            sa.Column("account_type", sa.String(length=40), nullable=True),
            sa.Column("is_default", sa.Boolean(), server_default=sa.text("0"), nullable=False),
            sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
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
        )
        op.create_index(
            "ix_acc_bank_account_org_active",
            "acc_bank_account",
            ["acc_organization_id", "is_active"],
            unique=False,
        )

    if "acc_upi_account" not in existing:
        op.create_table(
            "acc_upi_account",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("acc_organization_id", sa.Integer(), nullable=False),
            sa.Column("crm_organization_id", sa.Integer(), nullable=True),
            sa.Column("upi_id", sa.String(length=120), nullable=False),
            sa.Column("label", sa.String(length=120), nullable=True),
            sa.Column(
                "let_pay_any_amount", sa.Boolean(), server_default=sa.text("1"), nullable=False
            ),
            sa.Column("is_default", sa.Boolean(), server_default=sa.text("0"), nullable=False),
            sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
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
        )
        op.create_index(
            "ix_acc_upi_account_org_active",
            "acc_upi_account",
            ["acc_organization_id", "is_active"],
            unique=False,
        )


def downgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    if "acc_upi_account" in existing:
        op.drop_index("ix_acc_upi_account_org_active", table_name="acc_upi_account")
        op.drop_table("acc_upi_account")

    if "acc_bank_account" in existing:
        op.drop_index("ix_acc_bank_account_org_active", table_name="acc_bank_account")
        op.drop_table("acc_bank_account")
