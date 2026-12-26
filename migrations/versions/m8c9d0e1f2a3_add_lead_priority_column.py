"""add manual priority column on lead

Revision ID: m8c9d0e1f2a3
Revises: l7b8c9d0e1f2
Create Date: 2026-12-26 11:25:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "m8c9d0e1f2a3"
down_revision = "l7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())
    if "lead" not in tables:
        return

    lead_cols = {c["name"] for c in inspector.get_columns("lead")}
    lead_idxs = {idx["name"] for idx in inspector.get_indexes("lead") if idx.get("name")}
    idx_name = op.f("ix_lead_priority")

    with op.batch_alter_table("lead") as batch_op:
        if "priority" not in lead_cols:
            batch_op.add_column(sa.Column("priority", sa.String(length=20), nullable=True))
        if idx_name not in lead_idxs:
            batch_op.create_index(idx_name, ["priority"], unique=False)


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())
    if "lead" not in tables:
        return

    lead_cols = {c["name"] for c in inspector.get_columns("lead")}
    lead_idxs = {idx["name"] for idx in inspector.get_indexes("lead") if idx.get("name")}
    idx_name = op.f("ix_lead_priority")

    with op.batch_alter_table("lead") as batch_op:
        if idx_name in lead_idxs:
            batch_op.drop_index(idx_name)
        if "priority" in lead_cols:
            batch_op.drop_column("priority")
