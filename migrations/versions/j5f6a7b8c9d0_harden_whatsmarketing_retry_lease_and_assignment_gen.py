"""harden whatsmarketing retry lease and assignment generation tracking

Revision ID: j5f6a7b8c9d0
Revises: i4e5f6a7b8c9
Create Date: 2026-12-10 17:00:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "j5f6a7b8c9d0"
down_revision = "i4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "lead_workflow" in tables:
        wf_cols = {c["name"] for c in inspector.get_columns("lead_workflow")}
        if "measurement_assignment_version" not in wf_cols:
            op.add_column(
                "lead_workflow",
                sa.Column(
                    "measurement_assignment_version",
                    sa.Integer(),
                    nullable=False,
                    server_default=sa.text("0"),
                ),
            )

    if "whatsapp_notification_log" in tables:
        log_cols = {c["name"]: c for c in inspector.get_columns("whatsapp_notification_log")}

        # Ensure status column fits RETRY_IN_PROGRESS / UNKNOWN safely
        if "status" in log_cols:
            with op.batch_alter_table("whatsapp_notification_log") as batch_op:
                batch_op.alter_column(
                    "status",
                    existing_type=sa.String(length=20),
                    type_=sa.String(length=30),
                    existing_nullable=False,
                )

        if "assignment_generation" not in log_cols:
            op.add_column(
                "whatsapp_notification_log",
                sa.Column(
                    "assignment_generation",
                    sa.Integer(),
                    nullable=False,
                    server_default=sa.text("1"),
                ),
            )
        if "retry_claimed_at" not in log_cols:
            op.add_column(
                "whatsapp_notification_log",
                sa.Column("retry_claimed_at", sa.DateTime(), nullable=True),
            )
            op.create_index(
                op.f("ix_whatsapp_notification_log_retry_claimed_at"),
                "whatsapp_notification_log",
                ["retry_claimed_at"],
                unique=False,
            )
        if "retry_lease_expires_at" not in log_cols:
            op.add_column(
                "whatsapp_notification_log",
                sa.Column("retry_lease_expires_at", sa.DateTime(), nullable=True),
            )
            op.create_index(
                op.f("ix_whatsapp_notification_log_retry_lease_expires_at"),
                "whatsapp_notification_log",
                ["retry_lease_expires_at"],
                unique=False,
            )
        if "retry_claim_token" not in log_cols:
            op.add_column(
                "whatsapp_notification_log",
                sa.Column("retry_claim_token", sa.String(length=64), nullable=True),
            )
        if "updated_at" not in log_cols:
            op.add_column(
                "whatsapp_notification_log",
                sa.Column("updated_at", sa.DateTime(), nullable=True),
            )


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "whatsapp_notification_log" in tables:
        log_cols = {c["name"] for c in inspector.get_columns("whatsapp_notification_log")}
        log_idxs = {i["name"] for i in inspector.get_indexes("whatsapp_notification_log")}
        for idx_name in (
            op.f("ix_whatsapp_notification_log_retry_lease_expires_at"),
            op.f("ix_whatsapp_notification_log_retry_claimed_at"),
        ):
            if idx_name in log_idxs:
                op.drop_index(idx_name, table_name="whatsapp_notification_log")
        for col in (
            "updated_at",
            "retry_claim_token",
            "retry_lease_expires_at",
            "retry_claimed_at",
            "assignment_generation",
        ):
            if col in log_cols:
                op.drop_column("whatsapp_notification_log", col)

    if "lead_workflow" in tables:
        wf_cols = {c["name"] for c in inspector.get_columns("lead_workflow")}
        if "measurement_assignment_version" in wf_cols:
            op.drop_column("lead_workflow", "measurement_assignment_version")
