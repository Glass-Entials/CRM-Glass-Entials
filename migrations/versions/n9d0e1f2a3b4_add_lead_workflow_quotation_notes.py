"""add quotation_notes column to lead_workflow

Revision ID: n9d0e1f2a3b4
Revises: m8c9d0e1f2a3
Create Date: 2026-12-26 11:52:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "n9d0e1f2a3b4"
down_revision = "m8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())
    if "lead_workflow" not in tables:
        return

    wf_cols = {c["name"] for c in inspector.get_columns("lead_workflow")}
    if "quotation_notes" not in wf_cols:
        with op.batch_alter_table("lead_workflow") as batch_op:
            batch_op.add_column(sa.Column("quotation_notes", sa.Text(), nullable=True))


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())
    if "lead_workflow" not in tables:
        return

    wf_cols = {c["name"] for c in inspector.get_columns("lead_workflow")}
    if "quotation_notes" in wf_cols:
        with op.batch_alter_table("lead_workflow") as batch_op:
            batch_op.drop_column("quotation_notes")
