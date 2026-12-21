"""Add fulfilled_at tracking column to acc_activation_request.

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-12-21 11:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "d5e6f7a8b9c0"
down_revision = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None


def _col_names(bind, table_name: str) -> set[str]:
    insp = sa.inspect(bind)
    if table_name not in set(insp.get_table_names()):
        return set()
    return {col["name"] for col in insp.get_columns(table_name)}


def upgrade():
    bind = op.get_bind()
    cols = _col_names(bind, "acc_activation_request")
    if "fulfilled_at" not in cols:
        op.add_column(
            "acc_activation_request",
            sa.Column("fulfilled_at", sa.DateTime(), nullable=True),
        )


def downgrade():
    bind = op.get_bind()
    cols = _col_names(bind, "acc_activation_request")
    if "fulfilled_at" in cols:
        op.drop_column("acc_activation_request", "fulfilled_at")
