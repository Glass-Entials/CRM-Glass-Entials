"""add lead workflow table and crm document workflow category

Revision ID: h3d4e5f6a7b8
Revises: g2c3d4e5f6a7
Create Date: 2026-12-09 12:35:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'h3d4e5f6a7b8'
down_revision = 'g2c3d4e5f6a7'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if 'lead_workflow' not in tables:
        op.create_table(
            'lead_workflow',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('organization_id', sa.Integer(), nullable=False),
            sa.Column('lead_id', sa.Integer(), nullable=False),
            sa.Column('workflow_stage', sa.String(length=50), nullable=False),
            sa.Column('requirement_summary', sa.Text(), nullable=True),
            sa.Column('requirement_uploaded', sa.Boolean(), nullable=False),
            sa.Column('sizes_available', sa.String(length=10), nullable=True),
            sa.Column('size_verified', sa.Boolean(), nullable=False),
            sa.Column('size_notes', sa.Text(), nullable=True),
            sa.Column('measurement_status', sa.String(length=30), nullable=False),
            sa.Column('measurement_assigned_to_id', sa.Integer(), nullable=True),
            sa.Column('measurement_scheduled_at', sa.DateTime(), nullable=True),
            sa.Column('measurement_site_address', sa.Text(), nullable=True),
            sa.Column('measurement_completed_at', sa.DateTime(), nullable=True),
            sa.Column('measurement_remarks', sa.Text(), nullable=True),
            sa.Column('quotation_created', sa.String(length=10), nullable=True),
            sa.Column('quotation_id', sa.Integer(), nullable=True),
            sa.Column('external_quotation_ref', sa.String(length=120), nullable=True),
            sa.Column('external_quotation_amount', sa.Float(), nullable=True),
            sa.Column('quotation_status', sa.String(length=40), nullable=False),
            sa.Column('quotation_sent_at', sa.DateTime(), nullable=True),
            sa.Column('customer_decision', sa.String(length=20), nullable=False),
            sa.Column('decision_notes', sa.Text(), nullable=True),
            sa.Column('hold_followup_date', sa.DateTime(), nullable=True),
            sa.Column('decision_at', sa.DateTime(), nullable=True),
            sa.Column('updated_by_id', sa.Integer(), nullable=True),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], ondelete='RESTRICT'),
            sa.ForeignKeyConstraint(['lead_id'], ['lead.id'], ondelete='CASCADE'),
            sa.ForeignKeyConstraint(['measurement_assigned_to_id'], ['employee.id'], ondelete='SET NULL'),
            sa.ForeignKeyConstraint(['quotation_id'], ['quotation.id'], ondelete='SET NULL'),
            sa.ForeignKeyConstraint(['updated_by_id'], ['employee.id'], ondelete='SET NULL'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('lead_id'),
        )
        op.create_index('ix_lead_workflow_organization_id', 'lead_workflow', ['organization_id'])
        op.create_index('ix_lead_workflow_lead_id', 'lead_workflow', ['lead_id'])
        op.create_index('ix_lead_workflow_workflow_stage', 'lead_workflow', ['workflow_stage'])
        op.create_index('ix_lead_workflow_measurement_status', 'lead_workflow', ['measurement_status'])
        op.create_index('ix_lead_workflow_measurement_assigned_to_id', 'lead_workflow', ['measurement_assigned_to_id'])
        op.create_index('ix_lead_workflow_quotation_id', 'lead_workflow', ['quotation_id'])
        op.create_index('ix_lead_workflow_quotation_status', 'lead_workflow', ['quotation_status'])
        op.create_index('ix_lead_workflow_customer_decision', 'lead_workflow', ['customer_decision'])

    if 'crm_document' in tables:
        cols = {c['name'] for c in inspector.get_columns('crm_document')}
        if 'workflow_category' not in cols:
            op.add_column('crm_document', sa.Column('workflow_category', sa.String(length=40), nullable=True))
            op.create_index('ix_crm_document_workflow_category', 'crm_document', ['workflow_category'])

    # Extend MySQL lead.status enum to include 'Converted to Customer' cleanly
    if conn.dialect.name == 'mysql' and 'lead' in tables:
        op.execute(
            "ALTER TABLE `lead` MODIFY COLUMN `status` "
            "ENUM('New','Active','Inactive','Prospect','Closed','Converted to Customer') "
            "DEFAULT 'New'"
        )


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    tables = set(inspector.get_table_names())

    if 'crm_document' in tables:
        cols = {c['name'] for c in inspector.get_columns('crm_document')}
        if 'workflow_category' in cols:
            op.drop_index('ix_crm_document_workflow_category', table_name='crm_document')
            op.drop_column('crm_document', 'workflow_category')

    if 'lead_workflow' in tables:
        op.drop_table('lead_workflow')
