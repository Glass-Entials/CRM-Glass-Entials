"""add driver & vehicle management module and oms integration

Revision ID: c4d5e6f7a8b9
Revises: b2c3d4e5f6a8
Create Date: 2026-12-04 12:38:00.000000

Adds:
  - vehicle_type_master
  - driver_master
  - order_driver_assignment_history
  - driver_id, vehicle_type_id, vehicle_type_name on order_consignment
"""
from alembic import op
import sqlalchemy as sa


revision = 'c4d5e6f7a8b9'
down_revision = 'b2c3d4e5f6a8'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    # 1. vehicle_type_master
    if 'vehicle_type_master' not in existing_tables:
        op.create_table(
            'vehicle_type_master',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('organization_id', sa.Integer(), nullable=False),
            sa.Column('display_name', sa.String(length=100), nullable=False),
            sa.Column('normalized_name', sa.String(length=100), nullable=False),
            sa.Column('description', sa.String(length=255), nullable=True),
            sa.Column('status', sa.String(length=20), nullable=False, server_default='ACTIVE'),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False),
            sa.Column('created_by', sa.Integer(), nullable=True),
            sa.Column('updated_by', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], ondelete='RESTRICT'),
            sa.ForeignKeyConstraint(['created_by'], ['employee.id'], ondelete='RESTRICT'),
            sa.ForeignKeyConstraint(['updated_by'], ['employee.id'], ondelete='RESTRICT'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('organization_id', 'normalized_name', name='uq_vehicle_type_org_norm'),
            sa.UniqueConstraint('id', 'organization_id', name='uq_vehicle_type_id_org'),
        )
        op.create_index('ix_vehicle_type_master_organization_id', 'vehicle_type_master', ['organization_id'])
        op.create_index('ix_vehicle_type_master_status', 'vehicle_type_master', ['status'])
        op.create_index('ix_vehicle_type_org_status', 'vehicle_type_master', ['organization_id', 'status'])

    # 2. driver_master
    if 'driver_master' not in existing_tables:
        op.create_table(
            'driver_master',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('driver_code', sa.String(length=30), nullable=False),
            sa.Column('organization_id', sa.Integer(), nullable=False),
            sa.Column('driver_name', sa.String(length=120), nullable=False),
            sa.Column('phone_number', sa.String(length=20), nullable=False),
            sa.Column('normalized_phone', sa.String(length=20), nullable=False),
            sa.Column('vehicle_type_id', sa.Integer(), nullable=False),
            sa.Column('vehicle_number', sa.String(length=50), nullable=True),
            sa.Column('status', sa.String(length=20), nullable=False, server_default='ACTIVE'),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False),
            sa.Column('created_by', sa.Integer(), nullable=True),
            sa.Column('updated_by', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], ondelete='RESTRICT'),
            sa.ForeignKeyConstraint(
                ['vehicle_type_id', 'organization_id'],
                ['vehicle_type_master.id', 'vehicle_type_master.organization_id'],
                name='fk_driver_vehicle_type_org',
                ondelete='RESTRICT',
            ),
            sa.ForeignKeyConstraint(['created_by'], ['employee.id'], ondelete='RESTRICT'),
            sa.ForeignKeyConstraint(['updated_by'], ['employee.id'], ondelete='RESTRICT'),
            sa.PrimaryKeyConstraint('id'),
            sa.UniqueConstraint('organization_id', 'driver_code', name='uq_driver_org_code'),
            sa.UniqueConstraint('id', 'organization_id', name='uq_driver_id_org'),
        )
        op.create_index('ix_driver_master_organization_id', 'driver_master', ['organization_id'])
        op.create_index('ix_driver_master_driver_name', 'driver_master', ['driver_name'])
        op.create_index('ix_driver_master_phone_number', 'driver_master', ['phone_number'])
        op.create_index('ix_driver_master_normalized_phone', 'driver_master', ['normalized_phone'])
        op.create_index('ix_driver_master_vehicle_type_id', 'driver_master', ['vehicle_type_id'])
        op.create_index('ix_driver_master_vehicle_number', 'driver_master', ['vehicle_number'])
        op.create_index('ix_driver_master_status', 'driver_master', ['status'])
        op.create_index('ix_driver_org_status', 'driver_master', ['organization_id', 'status'])
        op.create_index('ix_driver_org_phone_status', 'driver_master', ['organization_id', 'normalized_phone', 'status'])

    # 3. Extend order_consignment with nullable FK references to driver_master & vehicle_type_master
    if 'order_consignment' in existing_tables:
        cons_cols = {c['name'] for c in inspector.get_columns('order_consignment')}
        if 'driver_id' not in cons_cols:
            op.add_column('order_consignment', sa.Column('driver_id', sa.Integer(), nullable=True))
            op.create_index('ix_order_consignment_driver_id', 'order_consignment', ['driver_id'])
            op.create_foreign_key(
                'fk_consignment_driver_org',
                'order_consignment', 'driver_master',
                ['driver_id', 'organization_id'], ['id', 'organization_id'],
                ondelete='RESTRICT',
            )
        if 'vehicle_type_id' not in cons_cols:
            op.add_column('order_consignment', sa.Column('vehicle_type_id', sa.Integer(), nullable=True))
            op.create_index('ix_order_consignment_vehicle_type_id', 'order_consignment', ['vehicle_type_id'])
            op.create_foreign_key(
                'fk_consignment_vtype_org',
                'order_consignment', 'vehicle_type_master',
                ['vehicle_type_id', 'organization_id'], ['id', 'organization_id'],
                ondelete='RESTRICT',
            )
        if 'vehicle_type_name' not in cons_cols:
            op.add_column('order_consignment', sa.Column('vehicle_type_name', sa.String(length=100), nullable=True))

    # 4. order_driver_assignment_history
    if 'order_driver_assignment_history' not in existing_tables:
        op.create_table(
            'order_driver_assignment_history',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('organization_id', sa.Integer(), nullable=False),
            sa.Column('order_id', sa.Integer(), nullable=False),
            sa.Column('consignment_id', sa.Integer(), nullable=True),
            sa.Column('driver_id', sa.Integer(), nullable=False),
            sa.Column('previous_driver_id', sa.Integer(), nullable=True),
            sa.Column('driver_code', sa.String(length=30), nullable=True),
            sa.Column('driver_name', sa.String(length=120), nullable=False),
            sa.Column('driver_phone', sa.String(length=20), nullable=False),
            sa.Column('vehicle_type_name', sa.String(length=100), nullable=False),
            sa.Column('vehicle_number', sa.String(length=50), nullable=True),
            sa.Column('assignment_action', sa.String(length=30), nullable=False, server_default='ASSIGNED'),
            sa.Column('remarks', sa.Text(), nullable=True),
            sa.Column('assigned_by_id', sa.Integer(), nullable=True),
            sa.Column('assigned_at', sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], ondelete='RESTRICT'),
            sa.ForeignKeyConstraint(
                ['order_id', 'organization_id'],
                ['order_master.id', 'order_master.organization_id'],
                name='fk_driver_hist_order_org',
                ondelete='RESTRICT',
            ),
            sa.ForeignKeyConstraint(
                ['driver_id', 'organization_id'],
                ['driver_master.id', 'driver_master.organization_id'],
                name='fk_driver_hist_driver_org',
                ondelete='RESTRICT',
            ),
            sa.ForeignKeyConstraint(
                ['previous_driver_id', 'organization_id'],
                ['driver_master.id', 'driver_master.organization_id'],
                name='fk_driver_hist_prev_driver_org',
                ondelete='RESTRICT',
            ),
            sa.ForeignKeyConstraint(['assigned_by_id'], ['employee.id'], ondelete='RESTRICT'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_order_driver_assignment_history_organization_id', 'order_driver_assignment_history', ['organization_id'])
        op.create_index('ix_order_driver_assignment_history_order_id', 'order_driver_assignment_history', ['order_id'])
        op.create_index('ix_order_driver_assignment_history_consignment_id', 'order_driver_assignment_history', ['consignment_id'])
        op.create_index('ix_order_driver_assignment_history_driver_id', 'order_driver_assignment_history', ['driver_id'])
        op.create_index('ix_order_driver_assignment_history_previous_driver_id', 'order_driver_assignment_history', ['previous_driver_id'])
        op.create_index('ix_order_driver_assignment_history_assigned_at', 'order_driver_assignment_history', ['assigned_at'])
        op.create_index('ix_driver_hist_order_org', 'order_driver_assignment_history', ['organization_id', 'order_id', 'assigned_at'])


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    if 'order_driver_assignment_history' in existing_tables:
        op.drop_table('order_driver_assignment_history')

    if 'order_consignment' in existing_tables:
        cons_cols = {c['name'] for c in inspector.get_columns('order_consignment')}
        cons_fks = {fk['name'] for fk in inspector.get_foreign_keys('order_consignment') if fk.get('name')}
        if 'fk_consignment_vtype_org' in cons_fks:
            op.drop_constraint('fk_consignment_vtype_org', 'order_consignment', type_='foreignkey')
        if 'fk_consignment_driver_org' in cons_fks:
            op.drop_constraint('fk_consignment_driver_org', 'order_consignment', type_='foreignkey')
        if 'vehicle_type_name' in cons_cols:
            op.drop_column('order_consignment', 'vehicle_type_name')
        if 'vehicle_type_id' in cons_cols:
            op.drop_index('ix_order_consignment_vehicle_type_id', table_name='order_consignment')
            op.drop_column('order_consignment', 'vehicle_type_id')
        if 'driver_id' in cons_cols:
            op.drop_index('ix_order_consignment_driver_id', table_name='order_consignment')
            op.drop_column('order_consignment', 'driver_id')

    if 'driver_master' in existing_tables:
        op.drop_table('driver_master')

    if 'vehicle_type_master' in existing_tables:
        op.drop_table('vehicle_type_master')
