"""Add email delivery tracking columns to acc_invitation.

Revision ID: c4d5e6f7a8b9
Revises: b2c3d4e5f6a7
Create Date: 2026-12-16 16:30:00.000000
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "c4d5e6f7a8b9"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None


def _col_names(bind, table_name: str) -> set[str]:
    insp = sa.inspect(bind)
    if table_name not in set(insp.get_table_names()):
        return set()
    return {col["name"] for col in insp.get_columns(table_name)}


def upgrade():
    bind = op.get_bind()
    cols = _col_names(bind, "acc_invitation")
    if "delivery_status" not in cols:
        op.add_column(
            "acc_invitation",
            sa.Column(
                "delivery_status",
                sa.String(length=20),
                nullable=False,
                server_default=sa.text("'pending'"),
            ),
        )
    if "last_delivery_attempt_at" not in cols:
        op.add_column(
            "acc_invitation",
            sa.Column("last_delivery_attempt_at", sa.DateTime(), nullable=True),
        )
    if "delivery_error" not in cols:
        op.add_column(
            "acc_invitation",
            sa.Column("delivery_error", sa.String(length=255), nullable=True),
        )


def downgrade():
    bind = op.get_bind()
    cols = _col_names(bind, "acc_invitation")
    if "delivery_error" in cols:
        op.drop_column("acc_invitation", "delivery_error")
    if "last_delivery_attempt_at" in cols:
        op.drop_column("acc_invitation", "last_delivery_attempt_at")
    if "delivery_status" in cols:
        op.drop_column("acc_invitation", "delivery_status")
