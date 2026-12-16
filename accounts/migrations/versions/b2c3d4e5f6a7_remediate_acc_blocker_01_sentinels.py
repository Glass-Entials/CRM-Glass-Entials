"""remediate acc blocker-01 sentinel columns

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-15 17:55:00.000000

Corrective / convergence migration for Phase 1.2 Option A:
- On fresh databases (MySQL or SQLite), initial revision `a1b2c3d4e5f6`
  creates the MySQL-compatible sentinel schema directly so `base -> head`
  succeeds cleanly without hitting MySQL ERROR 3104, and this revision
  verifies convergence idempotently.
- On any local SQLite dev database previously upgraded to `a1b2c3d4e5f6`
  from commit `0e811e5` with legacy `active_slot_key`, `pending_slot_key`,
  and `pending_req_key` generated columns, this revision safely converts the
  existing tables to sentinel columns while preserving rows and enforcing
  composite unique + check constraints.
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "b2c3d4e5f6a7"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def _col_names(insp, table_name: str) -> set[str]:
    return {col["name"] for col in insp.get_columns(table_name)}


def _upgrade_legacy_org_member(bind, insp) -> None:
    cols = _col_names(insp, "acc_org_member")
    if "active_slot_key" not in cols and "active_slot_sentinel" in cols:
        return

    if "active_slot_sentinel" not in cols:
        op.add_column(
            "acc_org_member",
            sa.Column(
                "active_slot_sentinel",
                sa.SmallInteger(),
                nullable=True,
            ),
        )
    op.execute(
        sa.text(
            "UPDATE acc_org_member "
            "SET active_slot_sentinel = CASE "
            "WHEN status IN ('active', 'suspended') THEN 1 "
            "ELSE NULL END"
        )
    )
    with op.batch_alter_table("acc_org_member", schema=None) as batch_op:
        if any(
            uc.get("name") == "uq_acc_member_active_slot"
            for uc in insp.get_unique_constraints("acc_org_member")
        ):
            batch_op.drop_constraint("uq_acc_member_active_slot", type_="unique")
        if "active_slot_key" in cols:
            batch_op.drop_column("active_slot_key")
        batch_op.create_unique_constraint(
            "uq_acc_member_active_slot",
            ["acc_organization_id", "acc_user_id", "active_slot_sentinel"],
        )
        batch_op.create_check_constraint(
            "ck_acc_member_active_sentinel",
            "(status IN ('active', 'suspended') AND active_slot_sentinel = 1) "
            "OR (status = 'removed' AND active_slot_sentinel IS NULL)",
        )


def _upgrade_legacy_invitation(bind, insp) -> None:
    cols = _col_names(insp, "acc_invitation")
    if "pending_slot_key" not in cols and "pending_slot_sentinel" in cols:
        return

    if "pending_slot_sentinel" not in cols:
        op.add_column(
            "acc_invitation",
            sa.Column(
                "pending_slot_sentinel",
                sa.SmallInteger(),
                nullable=True,
            ),
        )
    op.execute(
        sa.text(
            "UPDATE acc_invitation "
            "SET pending_slot_sentinel = CASE "
            "WHEN accepted_at IS NULL AND revoked_at IS NULL THEN 1 "
            "ELSE NULL END"
        )
    )
    with op.batch_alter_table("acc_invitation", schema=None) as batch_op:
        if any(
            uc.get("name") == "uq_acc_invite_pending_slot"
            for uc in insp.get_unique_constraints("acc_invitation")
        ):
            batch_op.drop_constraint("uq_acc_invite_pending_slot", type_="unique")
        if "pending_slot_key" in cols:
            batch_op.drop_column("pending_slot_key")
        batch_op.create_unique_constraint(
            "uq_acc_invite_pending_slot",
            ["acc_organization_id", "email", "pending_slot_sentinel"],
        )
        batch_op.create_check_constraint(
            "ck_acc_invite_pending_sentinel",
            "(accepted_at IS NULL AND revoked_at IS NULL AND pending_slot_sentinel = 1) "
            "OR ((accepted_at IS NOT NULL OR revoked_at IS NOT NULL) AND pending_slot_sentinel IS NULL)",
        )


def _upgrade_legacy_activation_request(bind, insp) -> None:
    cols = _col_names(insp, "acc_activation_request")
    if "pending_req_key" not in cols and "pending_req_sentinel" in cols:
        return

    if "pending_req_sentinel" not in cols:
        op.add_column(
            "acc_activation_request",
            sa.Column(
                "pending_req_sentinel",
                sa.SmallInteger(),
                nullable=True,
            ),
        )
    op.execute(
        sa.text(
            "UPDATE acc_activation_request "
            "SET pending_req_sentinel = CASE "
            "WHEN status = 'pending' THEN 1 "
            "ELSE NULL END"
        )
    )
    with op.batch_alter_table("acc_activation_request", schema=None) as batch_op:
        if any(
            uc.get("name") == "uq_acc_act_req_pending"
            for uc in insp.get_unique_constraints("acc_activation_request")
        ):
            batch_op.drop_constraint("uq_acc_act_req_pending", type_="unique")
        if "pending_req_key" in cols:
            batch_op.drop_column("pending_req_key")
        batch_op.create_unique_constraint(
            "uq_acc_act_req_pending",
            ["crm_organization_id", "requester_acc_user_id", "pending_req_sentinel"],
        )
        batch_op.create_check_constraint(
            "ck_acc_act_req_pending_sentinel",
            "(status = 'pending' AND pending_req_sentinel = 1) "
            "OR (status <> 'pending' AND pending_req_sentinel IS NULL)",
        )


def upgrade():
    bind = op.get_bind()
    insp = sa.inspect(bind)
    _upgrade_legacy_org_member(bind, insp)
    _upgrade_legacy_invitation(bind, insp)
    _upgrade_legacy_activation_request(bind, insp)


def downgrade():
    # Intentionally a schema-preserving step: restoring STORED generated columns
    # alongside ON DELETE CASCADE FKs is rejected by MySQL (ERROR 3104), and
    # fresh `a1b2c3d4e5f6` already converges directly on sentinel columns.
    # Full teardown occurs cleanly on `downgrade base` via `a1b2c3d4e5f6`.
    pass
