"""add whatsmarketing settings and whatsapp notification log tables

Revision ID: i4e5f6a7b8c9
Revises: h3d4e5f6a7b8
Create Date: 2026-12-10 16:05:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "i4e5f6a7b8c9"
down_revision = "h3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "whatsmarketing_settings" not in tables:
        op.create_table(
            "whatsmarketing_settings",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("organization_id", sa.Integer(), nullable=False),
            sa.Column("webhook_url", sa.Text(), nullable=True),
            sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("updated_by_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["updated_by_id"], ["employee.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("organization_id", name="uq_whatsmarketing_settings_organization_id"),
        )

    if "whatsapp_notification_log" not in tables:
        op.create_table(
            "whatsapp_notification_log",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("organization_id", sa.Integer(), nullable=False),
            sa.Column("lead_id", sa.Integer(), nullable=False),
            sa.Column("employee_id", sa.Integer(), nullable=True),
            sa.Column("recipient_phone", sa.String(length=30), nullable=False),
            sa.Column("event_type", sa.String(length=50), nullable=False),
            sa.Column("payload_json", sa.Text(), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False),
            sa.Column("http_status", sa.Integer(), nullable=True),
            sa.Column("response_body", sa.Text(), nullable=True),
            sa.Column("error_message", sa.Text(), nullable=True),
            sa.Column("retry_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("retried_from_id", sa.Integer(), nullable=True),
            sa.Column("created_by_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("sent_at", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["lead_id"], ["lead.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["employee_id"], ["employee.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["retried_from_id"], ["whatsapp_notification_log.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["created_by_id"], ["employee.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            op.f("ix_whatsapp_notification_log_organization_id"),
            "whatsapp_notification_log",
            ["organization_id"],
            unique=False,
        )
        op.create_index(
            op.f("ix_whatsapp_notification_log_lead_id"),
            "whatsapp_notification_log",
            ["lead_id"],
            unique=False,
        )
        op.create_index(
            op.f("ix_whatsapp_notification_log_employee_id"),
            "whatsapp_notification_log",
            ["employee_id"],
            unique=False,
        )
        op.create_index(
            op.f("ix_whatsapp_notification_log_event_type"),
            "whatsapp_notification_log",
            ["event_type"],
            unique=False,
        )
        op.create_index(
            op.f("ix_whatsapp_notification_log_status"),
            "whatsapp_notification_log",
            ["status"],
            unique=False,
        )
        op.create_index(
            op.f("ix_whatsapp_notification_log_created_at"),
            "whatsapp_notification_log",
            ["created_at"],
            unique=False,
        )


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "whatsapp_notification_log" in tables:
        op.drop_table("whatsapp_notification_log")
    if "whatsmarketing_settings" in tables:
        op.drop_table("whatsmarketing_settings")
