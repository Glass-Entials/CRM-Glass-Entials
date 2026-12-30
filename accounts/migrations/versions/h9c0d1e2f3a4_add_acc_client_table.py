"""Add acc_client table for Accounts-owned clients created from Quotations/Finance.

Revision ID: h9c0d1e2f3a4
Revises: g8b9c0d1e2f3
Create Date: 2026-12-30 15:20:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "h9c0d1e2f3a4"
down_revision = "g8b9c0d1e2f3"
branch_labels = None
depends_on = None


def _existing_tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    if "acc_client" not in existing:
        op.create_table(
            "acc_client",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("acc_organization_id", sa.Integer(), nullable=False),
            sa.Column("crm_organization_id", sa.Integer(), nullable=True),
            sa.Column("company_name", sa.String(length=200), nullable=True),
            sa.Column("contact_name", sa.String(length=150), nullable=False),
            sa.Column("phone", sa.String(length=30), nullable=True),
            sa.Column("email", sa.String(length=120), nullable=True),
            sa.Column("gstin", sa.String(length=20), nullable=True),
            sa.Column("pan", sa.String(length=15), nullable=True),
            sa.Column("address", sa.String(length=500), nullable=True),
            sa.Column("city", sa.String(length=100), nullable=True),
            sa.Column("state", sa.String(length=100), nullable=True),
            sa.Column("pincode", sa.String(length=20), nullable=True),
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
            "ix_acc_client_org_active",
            "acc_client",
            ["acc_organization_id", "is_active"],
            unique=False,
        )


def downgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    if "acc_client" in existing:
        op.drop_index("ix_acc_client_org_active", table_name="acc_client")
        op.drop_table("acc_client")
