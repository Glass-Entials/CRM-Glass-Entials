"""Add crm_sync_pre_suspend_enabled snapshot column to acc_org_workspace.

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
Create Date: 2026-12-21 12:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "e6f7a8b9c0d1"
down_revision = "d5e6f7a8b9c0"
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
    if "acc_org_workspace" not in set(insp.get_table_names()):
        return
    cols = _col_names(bind, "acc_org_workspace")
    if "crm_sync_pre_suspend_enabled" not in cols:
        op.add_column(
            "acc_org_workspace",
            sa.Column("crm_sync_pre_suspend_enabled", sa.Boolean(), nullable=True),
        )


def downgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if "acc_org_workspace" not in set(insp.get_table_names()):
        return
    cols = _col_names(bind, "acc_org_workspace")
    if "crm_sync_pre_suspend_enabled" in cols:
        op.drop_column("acc_org_workspace", "crm_sync_pre_suspend_enabled")
