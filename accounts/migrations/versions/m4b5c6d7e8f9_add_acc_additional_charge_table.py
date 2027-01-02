"""Add acc_additional_charge table for reusable taxable additional charge services.

Revision ID: m4b5c6d7e8f9
Revises: l3a4b5c6d7e8
Create Date: 2027-01-02 14:30:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "m4b5c6d7e8f9"
down_revision = "l3a4b5c6d7e8"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "acc_additional_charge" not in inspector.get_table_names():
        op.create_table(
            "acc_additional_charge",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("acc_organization_id", sa.Integer(), nullable=False),
            sa.Column("crm_organization_id", sa.Integer(), nullable=True),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.Column("default_amount", sa.Float(), nullable=False, server_default="0"),
            sa.Column(
                "unit_type", sa.String(length=20), nullable=False, server_default="flat"
            ),
            sa.Column("sac_hsn_code", sa.String(length=30), nullable=True),
            sa.Column("gst_rate", sa.Float(), nullable=False, server_default="18"),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default="1"),
            sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default="0"),
            sa.Column("deleted_at", sa.DateTime(), nullable=True),
            sa.Column("deleted_by_acc_user_id", sa.Integer(), nullable=True),
            sa.Column("created_by_acc_user_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(
                ["acc_organization_id"],
                ["acc_organization.id"],
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["deleted_by_acc_user_id"],
                ["acc_user.id"],
                ondelete="SET NULL",
            ),
            sa.ForeignKeyConstraint(
                ["created_by_acc_user_id"],
                ["acc_user.id"],
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_acc_additional_charge_acc_organization_id",
            "acc_additional_charge",
            ["acc_organization_id"],
        )
        op.create_index(
            "ix_acc_additional_charge_crm_organization_id",
            "acc_additional_charge",
            ["crm_organization_id"],
        )
        op.create_index(
            "ix_acc_additional_charge_is_deleted",
            "acc_additional_charge",
            ["is_deleted"],
        )
        op.create_index(
            "ix_acc_add_chg_org_active",
            "acc_additional_charge",
            ["acc_organization_id", "is_active"],
        )


def downgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "acc_additional_charge" in inspector.get_table_names():
        op.drop_index("ix_acc_add_chg_org_active", table_name="acc_additional_charge")
        op.drop_index(
            "ix_acc_additional_charge_is_deleted", table_name="acc_additional_charge"
        )
        op.drop_index(
            "ix_acc_additional_charge_crm_organization_id",
            table_name="acc_additional_charge",
        )
        op.drop_index(
            "ix_acc_additional_charge_acc_organization_id",
            table_name="acc_additional_charge",
        )
        op.drop_table("acc_additional_charge")
