"""add order feedback and compliance table

Revision ID: e7f8a9b0c1d2
Revises: d6e7f8a9b0c1
Create Date: 2026-12-05 11:30:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'e7f8a9b0c1d2'
down_revision = 'd6e7f8a9b0c1'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if 'order_feedback_compliance' in set(inspector.get_table_names()):
        return

    op.create_table(
        'order_feedback_compliance',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('organization_id', sa.Integer(), nullable=False),
        sa.Column('order_id', sa.Integer(), nullable=False),
        sa.Column('entry_type', sa.String(length=40), nullable=False),
        sa.Column('category', sa.String(length=50), nullable=False),
        sa.Column('rating', sa.Integer(), nullable=True),
        sa.Column('severity', sa.String(length=20), nullable=False),
        sa.Column('compliance_status', sa.String(length=30), nullable=False),
        sa.Column('subject', sa.String(length=200), nullable=False),
        sa.Column('details', sa.Text(), nullable=False),
        sa.Column('resolution_notes', sa.Text(), nullable=True),
        sa.Column('reported_by_name', sa.String(length=120), nullable=True),
        sa.Column('created_by_id', sa.Integer(), nullable=True),
        sa.Column('resolved_by_id', sa.Integer(), nullable=True),
        sa.Column('resolved_at', sa.DateTime(), nullable=True),
        sa.Column('is_deleted', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(
            ['order_id', 'organization_id'],
            ['order_master.id', 'order_master.organization_id'],
            name='fk_feedback_comp_order_org',
            ondelete='RESTRICT',
        ),
        sa.ForeignKeyConstraint(['created_by_id'], ['employee.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['resolved_by_id'], ['employee.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_order_feedback_compliance_organization_id', 'order_feedback_compliance', ['organization_id'])
    op.create_index('ix_order_feedback_compliance_order_id', 'order_feedback_compliance', ['order_id'])
    op.create_index('ix_order_feedback_compliance_entry_type', 'order_feedback_compliance', ['entry_type'])
    op.create_index('ix_order_feedback_compliance_category', 'order_feedback_compliance', ['category'])
    op.create_index('ix_order_feedback_compliance_severity', 'order_feedback_compliance', ['severity'])
    op.create_index('ix_order_feedback_compliance_compliance_status', 'order_feedback_compliance', ['compliance_status'])
    op.create_index('ix_order_feedback_compliance_created_at', 'order_feedback_compliance', ['created_at'])
    op.create_index('ix_feedback_comp_org_order_status', 'order_feedback_compliance', ['organization_id', 'order_id', 'compliance_status'])


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if 'order_feedback_compliance' not in set(inspector.get_table_names()):
        return
    op.drop_index('ix_feedback_comp_org_order_status', table_name='order_feedback_compliance')
    op.drop_index('ix_order_feedback_compliance_created_at', table_name='order_feedback_compliance')
    op.drop_index('ix_order_feedback_compliance_compliance_status', table_name='order_feedback_compliance')
    op.drop_index('ix_order_feedback_compliance_severity', table_name='order_feedback_compliance')
    op.drop_index('ix_order_feedback_compliance_category', table_name='order_feedback_compliance')
    op.drop_index('ix_order_feedback_compliance_entry_type', table_name='order_feedback_compliance')
    op.drop_index('ix_order_feedback_compliance_order_id', table_name='order_feedback_compliance')
    op.drop_index('ix_order_feedback_compliance_organization_id', table_name='order_feedback_compliance')
    op.drop_table('order_feedback_compliance')
