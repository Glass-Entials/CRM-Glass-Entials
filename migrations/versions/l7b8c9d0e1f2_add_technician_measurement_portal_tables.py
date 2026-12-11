"""add measurement portal token and submission tables

Revision ID: l7b8c9d0e1f2
Revises: k6a7b8c9d0e1
Create Date: 2026-12-11 15:20:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = "l7b8c9d0e1f2"
down_revision = "k6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "measurement_portal_token" not in tables:
        op.create_table(
            "measurement_portal_token",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("organization_id", sa.Integer(), nullable=False),
            sa.Column("lead_id", sa.Integer(), nullable=False),
            sa.Column("workflow_id", sa.Integer(), nullable=False),
            sa.Column("employee_id", sa.Integer(), nullable=False),
            sa.Column("assignment_generation", sa.Integer(), nullable=False, server_default=sa.text("1")),
            sa.Column("token_hash", sa.String(length=128), nullable=False),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("is_revoked", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            sa.Column("revoked_at", sa.DateTime(), nullable=True),
            sa.Column("revoked_reason", sa.String(length=200), nullable=True),
            sa.Column("first_opened_at", sa.DateTime(), nullable=True),
            sa.Column("last_opened_at", sa.DateTime(), nullable=True),
            sa.Column("submitted_at", sa.DateTime(), nullable=True),
            sa.Column("created_by_id", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["lead_id"], ["lead.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["workflow_id"], ["lead_workflow.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["employee_id"], ["employee.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["created_by_id"], ["employee.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("token_hash", name="uq_measurement_portal_token_hash"),
        )
        op.create_index(op.f("ix_measurement_portal_token_organization_id"), "measurement_portal_token", ["organization_id"], unique=False)
        op.create_index(op.f("ix_measurement_portal_token_lead_id"), "measurement_portal_token", ["lead_id"], unique=False)
        op.create_index(op.f("ix_measurement_portal_token_workflow_id"), "measurement_portal_token", ["workflow_id"], unique=False)
        op.create_index(op.f("ix_measurement_portal_token_employee_id"), "measurement_portal_token", ["employee_id"], unique=False)
        op.create_index(op.f("ix_measurement_portal_token_expires_at"), "measurement_portal_token", ["expires_at"], unique=False)
        op.create_index(op.f("ix_measurement_portal_token_is_revoked"), "measurement_portal_token", ["is_revoked"], unique=False)
        op.create_index(op.f("ix_measurement_portal_token_submitted_at"), "measurement_portal_token", ["submitted_at"], unique=False)
        op.create_index("ix_meas_portal_tok_org_lead_gen", "measurement_portal_token", ["organization_id", "lead_id", "assignment_generation"], unique=False)
        op.create_index("ix_meas_portal_tok_org_emp_active", "measurement_portal_token", ["organization_id", "employee_id", "is_revoked"], unique=False)

    if "measurement_submission" not in tables:
        op.create_table(
            "measurement_submission",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("organization_id", sa.Integer(), nullable=False),
            sa.Column("lead_id", sa.Integer(), nullable=False),
            sa.Column("workflow_id", sa.Integer(), nullable=False),
            sa.Column("employee_id", sa.Integer(), nullable=True),
            sa.Column("portal_token_id", sa.Integer(), nullable=True),
            sa.Column("assignment_generation", sa.Integer(), nullable=False, server_default=sa.text("1")),
            sa.Column("remarks", sa.Text(), nullable=True),
            sa.Column("photo_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
            sa.Column("source", sa.String(length=30), nullable=False, server_default=sa.text("'MOBILE_PORTAL'")),
            sa.Column("submitted_at", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["organization_id"], ["organization.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["lead_id"], ["lead.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["workflow_id"], ["lead_workflow.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["employee_id"], ["employee.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["portal_token_id"], ["measurement_portal_token.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("portal_token_id", name="uq_measurement_sub_portal_token_id"),
        )
        op.create_index(op.f("ix_measurement_submission_organization_id"), "measurement_submission", ["organization_id"], unique=False)
        op.create_index(op.f("ix_measurement_submission_lead_id"), "measurement_submission", ["lead_id"], unique=False)
        op.create_index(op.f("ix_measurement_submission_workflow_id"), "measurement_submission", ["workflow_id"], unique=False)
        op.create_index(op.f("ix_measurement_submission_employee_id"), "measurement_submission", ["employee_id"], unique=False)
        op.create_index(op.f("ix_measurement_submission_submitted_at"), "measurement_submission", ["submitted_at"], unique=False)
        op.create_index("ix_meas_sub_org_lead", "measurement_submission", ["organization_id", "lead_id", "submitted_at"], unique=False)

    if "crm_document" in tables:
        doc_cols = {c["name"] for c in inspector.get_columns("crm_document")}
        if "measurement_submission_id" not in doc_cols:
            with op.batch_alter_table("crm_document") as batch_op:
                batch_op.add_column(sa.Column("measurement_submission_id", sa.Integer(), nullable=True))
                batch_op.create_index(
                    op.f("ix_crm_document_measurement_submission_id"),
                    ["measurement_submission_id"],
                    unique=False,
                )
                batch_op.create_foreign_key(
                    "fk_crm_doc_measurement_submission_id",
                    "measurement_submission",
                    ["measurement_submission_id"],
                    ["id"],
                    ondelete="SET NULL",
                )


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if "crm_document" in tables:
        doc_cols = {c["name"] for c in inspector.get_columns("crm_document")}
        doc_fks = {fk["name"] for fk in inspector.get_foreign_keys("crm_document") if fk.get("name")}
        doc_idxs = {idx["name"] for idx in inspector.get_indexes("crm_document") if idx.get("name")}
        with op.batch_alter_table("crm_document") as batch_op:
            if "fk_crm_doc_measurement_submission_id" in doc_fks:
                batch_op.drop_constraint("fk_crm_doc_measurement_submission_id", type_="foreignkey")
            idx_name = op.f("ix_crm_document_measurement_submission_id")
            if idx_name in doc_idxs:
                batch_op.drop_index(idx_name)
            if "measurement_submission_id" in doc_cols:
                batch_op.drop_column("measurement_submission_id")

    if "measurement_submission" in tables:
        op.drop_table("measurement_submission")
    if "measurement_portal_token" in tables:
        op.drop_table("measurement_portal_token")
