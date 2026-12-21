"""Add nullable business address column to acc_organization.

Revision ID: f7a8b9c0d1e2
Revises: e6f7a8b9c0d1
Create Date: 2026-12-21 13:35:00.000000
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "f7a8b9c0d1e2"
down_revision = "e6f7a8b9c0d1"
branch_labels = None
depends_on = None


def _col_names(bind, table_name: str) -> set[str]:
    insp = sa.inspect(bind)
    if table_name not in set(insp.get_table_names()):
        return set()
    return {col["name"] for col in insp.get_columns(table_name)}


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "acc_organization" not in set(insp.get_table_names()):
        return
    cols = _col_names(bind, "acc_organization")
    if "address" not in cols:
        op.add_column(
            "acc_organization",
            sa.Column("address", sa.String(length=500), nullable=True),
        )


def downgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "acc_organization" not in set(insp.get_table_names()):
        return
    cols = _col_names(bind, "acc_organization")
    if "address" in cols:
        op.drop_column("acc_organization", "address")
