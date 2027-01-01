"""Add soft-delete columns across all mutable Accounts acc_* tables.

Revision ID: l3a4b5c6d7e8
Revises: k2f3a4b5c6d7
Create Date: 2027-01-01 10:50:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "l3a4b5c6d7e8"
down_revision = "k2f3a4b5c6d7"
branch_labels = None
depends_on = None

_TARGET_TABLES = (
    ("acc_user", "fk_acc_user_deleted_by_user"),
    ("acc_oauth_identity", "fk_acc_oauth_deleted_by_user"),
    ("acc_password_reset_otp", "fk_acc_otp_deleted_by_user"),
    ("acc_organization", "fk_acc_org_deleted_by_user"),
    ("acc_org_workspace", "fk_acc_ws_deleted_by_user"),
    ("acc_org_member", "fk_acc_member_deleted_by_user"),
    ("acc_invitation", "fk_acc_invite_deleted_by_user"),
    ("acc_activation_request", "fk_acc_act_req_deleted_by_user"),
    ("acc_handoff_nonce", "fk_acc_nonce_deleted_by_user"),
    ("acc_quotation_invoice_link", "fk_acc_qi_link_deleted_by_user"),
    ("acc_invoice_payment_allocation", "fk_acc_ipa_deleted_by_user"),
    ("acc_payment_detail", "fk_acc_pay_detail_deleted_by_user"),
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
