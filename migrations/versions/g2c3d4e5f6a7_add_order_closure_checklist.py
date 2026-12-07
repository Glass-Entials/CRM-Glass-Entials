"""add order closure checklist table

Revision ID: g2c3d4e5f6a7
Revises: f1b2c3d4e5f6
Create Date: 2026-12-07 15:25:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'g2c3d4e5f6a7'
down_revision = 'f1b2c3d4e5f6'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if 'order_closure_checklist' in set(inspector.get_table_names()):
        return

    op.create_table(
        'order_closure_checklist',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('organization_id', sa.Integer(), nullable=False),
        sa.Column('order_id', sa.Integer(), nullable=False),
        sa.Column('all_items_delivered', sa.Boolean(), nullable=False),
        sa.Column('delivery_proof_recorded', sa.Boolean(), nullable=False),
        sa.Column('unloading_complete', sa.Boolean(), nullable=False),
        sa.Column('fitting_complete', sa.Boolean(), nullable=False),
        sa.Column('payment_satisfied', sa.Boolean(), nullable=False),
        sa.Column('complaints_resolved', sa.Boolean(), nullable=False),
        sa.Column('feedback_recorded', sa.Boolean(), nullable=False),
        sa.Column('tasks_docs_complete', sa.Boolean(), nullable=False),
        sa.Column('closure_remarks', sa.Text(), nullable=True),
        sa.Column('closed_by_id', sa.Integer(), nullable=True),
        sa.Column('closed_at', sa.DateTime(), nullable=True),
        sa.Column('updated_by_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(
            ['order_id', 'organization_id'],
            ['order_master.id', 'order_master.organization_id'],
            name='fk_closure_chk_order_org',
            ondelete='RESTRICT',
        ),
        sa.ForeignKeyConstraint(['closed_by_id'], ['employee.id'], ondelete='RESTRICT'),
        sa.ForeignKeyConstraint(['updated_by_id'], ['employee.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('order_id', name='uq_closure_chk_order_id'),
    )
    op.create_index('ix_order_closure_checklist_organization_id', 'order_closure_checklist', ['organization_id'])
    op.create_index('ix_order_closure_checklist_order_id', 'order_closure_checklist', ['order_id'])
    op.create_index('ix_order_closure_checklist_closed_by_id', 'order_closure_checklist', ['closed_by_id'])
    op.create_index('ix_order_closure_checklist_updated_by_id', 'order_closure_checklist', ['updated_by_id'])
    op.create_index('ix_closure_chk_org_order', 'order_closure_checklist', ['organization_id', 'order_id'])


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if 'order_closure_checklist' not in set(inspector.get_table_names()):
        return
    op.drop_index('ix_closure_chk_org_order', table_name='order_closure_checklist')
    op.drop_index('ix_order_closure_checklist_updated_by_id', table_name='order_closure_checklist')
    op.drop_index('ix_order_closure_checklist_closed_by_id', table_name='order_closure_checklist')
    op.drop_index('ix_order_closure_checklist_order_id', table_name='order_closure_checklist')
    op.drop_index('ix_order_closure_checklist_organization_id', table_name='order_closure_checklist')
    op.drop_table('order_closure_checklist')
