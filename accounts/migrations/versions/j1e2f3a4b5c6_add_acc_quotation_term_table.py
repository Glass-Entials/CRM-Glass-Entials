"""Add acc_quotation_term table for Accounts Quotation Terms & Conditions.

Revision ID: j1e2f3a4b5c6
Revises: i0d1e2f3a4b5
Create Date: 2026-12-31 17:50:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "j1e2f3a4b5c6"
down_revision = "i0d1e2f3a4b5"
branch_labels = None
depends_on = None


def _existing_tables(bind) -> set[str]:
    return set(sa.inspect(bind).get_table_names())


def upgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    if "acc_quotation_term" not in existing:
        op.create_table(
            "acc_quotation_term",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("acc_organization_id", sa.Integer(), nullable=False),
            sa.Column("crm_organization_id", sa.Integer(), nullable=True),
            sa.Column("quotation_id", sa.Integer(), nullable=True),
            sa.Column("group_name", sa.String(length=150), nullable=True),
            sa.Column("term_text", sa.Text(), nullable=False),
            sa.Column("sort_order", sa.Integer(), server_default=sa.text("0"), nullable=False),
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
            "ix_acc_quotation_term_org_active",
            "acc_quotation_term",
            ["acc_organization_id", "is_active"],
            unique=False,
        )
        op.create_index(
            "ix_acc_quotation_term_quotation",
            "acc_quotation_term",
            ["quotation_id", "sort_order"],
            unique=False,
        )


def downgrade():
    bind = op.get_bind()
    existing = _existing_tables(bind)

    if "acc_quotation_term" in existing:
        op.drop_index("ix_acc_quotation_term_quotation", table_name="acc_quotation_term")
        op.drop_index("ix_acc_quotation_term_org_active", table_name="acc_quotation_term")
        op.drop_table("acc_quotation_term")
