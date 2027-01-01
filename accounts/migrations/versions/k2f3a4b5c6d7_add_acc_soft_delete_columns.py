"""Add soft-delete columns to acc_client, acc_bank_account, acc_upi_account, and acc_quotation_term.

Revision ID: k2f3a4b5c6d7
Revises: j1e2f3a4b5c6
Create Date: 2026-12-31 18:25:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "k2f3a4b5c6d7"
down_revision = "j1e2f3a4b5c6"
branch_labels = None
depends_on = None

_TARGET_TABLES = (
    ("acc_client", "fk_acc_client_deleted_by_user"),
    ("acc_bank_account", "fk_acc_bank_acc_deleted_by_user"),
    ("acc_upi_account", "fk_acc_upi_acc_deleted_by_user"),
    ("acc_quotation_term", "fk_acc_qt_term_deleted_by_user"),
)


def _existing_columns(bind, table_name: str) -> set[str]:
    insp = sa.inspect(bind)
    if table_name not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table_name)}


def upgrade():
    bind = op.get_bind()
    for table_name, fk_name in _TARGET_TABLES:
        cols = _existing_columns(bind, table_name)
        if not cols:
            continue
        with op.batch_alter_table(table_name) as batch_op:
            if "is_deleted" not in cols:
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
            if "deleted_by_acc_user_id" not in cols:
                batch_op.add_column(
                    sa.Column("deleted_by_acc_user_id", sa.Integer(), nullable=True)
                )
                batch_op.create_foreign_key(
                    fk_name,
                    "acc_user",
                    ["deleted_by_acc_user_id"],
                    ["id"],
                    ondelete="SET NULL",
                )


def downgrade():
    bind = op.get_bind()
    for table_name, fk_name in reversed(_TARGET_TABLES):
        cols = _existing_columns(bind, table_name)
        if not cols:
            continue
        with op.batch_alter_table(table_name) as batch_op:
            if "deleted_by_acc_user_id" in cols:
                try:
                    batch_op.drop_constraint(fk_name, type_="foreignkey")
                except Exception:
                    pass
                batch_op.drop_column("deleted_by_acc_user_id")
            if "deleted_at" in cols:
                batch_op.drop_column("deleted_at")
            if "is_deleted" in cols:
                batch_op.drop_column("is_deleted")
