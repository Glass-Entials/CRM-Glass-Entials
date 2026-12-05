"""add driver city and multiple vehicles support

Revision ID: f1b2c3d4e5f6
Revises: e7f8a9b0c1d2
Create Date: 2026-12-05 14:55:00.000000
"""
from alembic import op
import sqlalchemy as sa


revision = 'f1b2c3d4e5f6'
down_revision = 'e7f8a9b0c1d2'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    driver_cols = {c['name'] for c in inspector.get_columns('driver_master')}
    if 'city' not in driver_cols:
        op.add_column('driver_master', sa.Column('city', sa.String(length=100), nullable=True))
        op.create_index('ix_driver_master_city', 'driver_master', ['city'])
        op.create_index('ix_driver_org_city', 'driver_master', ['organization_id', 'city'])

    existing_tables = set(inspector.get_table_names())
    if 'driver_vehicle' not in existing_tables:
        op.create_table(
            'driver_vehicle',
            sa.Column('id', sa.Integer(), nullable=False),
            sa.Column('organization_id', sa.Integer(), nullable=False),
            sa.Column('driver_id', sa.Integer(), nullable=False),
            sa.Column('vehicle_type_id', sa.Integer(), nullable=False),
            sa.Column('vehicle_number', sa.String(length=50), nullable=True),
            sa.Column('is_primary', sa.Boolean(), nullable=False, server_default=sa.text('0')),
            sa.Column('status', sa.String(length=20), nullable=False, server_default='ACTIVE'),
            sa.Column('created_at', sa.DateTime(), nullable=False),
            sa.Column('updated_at', sa.DateTime(), nullable=False),
            sa.Column('created_by', sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(['organization_id'], ['organization.id'], ondelete='RESTRICT'),
            sa.ForeignKeyConstraint(
                ['driver_id', 'organization_id'],
                ['driver_master.id', 'driver_master.organization_id'],
                name='fk_driver_vehicle_driver_org',
                ondelete='RESTRICT',
            ),
            sa.ForeignKeyConstraint(
                ['vehicle_type_id', 'organization_id'],
                ['vehicle_type_master.id', 'vehicle_type_master.organization_id'],
                name='fk_driver_vehicle_vtype_org',
                ondelete='RESTRICT',
            ),
            sa.ForeignKeyConstraint(['created_by'], ['employee.id'], ondelete='RESTRICT'),
            sa.PrimaryKeyConstraint('id'),
        )
        op.create_index('ix_driver_vehicle_organization_id', 'driver_vehicle', ['organization_id'])
        op.create_index('ix_driver_vehicle_driver_id', 'driver_vehicle', ['driver_id'])
        op.create_index('ix_driver_vehicle_vehicle_type_id', 'driver_vehicle', ['vehicle_type_id'])
        op.create_index('ix_driver_vehicle_vehicle_number', 'driver_vehicle', ['vehicle_number'])
        op.create_index('ix_driver_vehicle_status', 'driver_vehicle', ['status'])
        op.create_index('ix_driver_vehicle_org_driver', 'driver_vehicle', ['organization_id', 'driver_id'])
        op.create_index('ix_driver_vehicle_org_vtype', 'driver_vehicle', ['organization_id', 'vehicle_type_id'])

    # Backfill primary vehicle record for existing drivers that have none in driver_vehicle
    op.execute(
        sa.text(
            """
            INSERT INTO driver_vehicle (
                organization_id, driver_id, vehicle_type_id, vehicle_number,
                is_primary, status, created_at, updated_at, created_by
            )
            SELECT
                d.organization_id, d.id, d.vehicle_type_id, d.vehicle_number,
                1, d.status, d.created_at, d.updated_at, d.created_by
            FROM driver_master d
            WHERE NOT EXISTS (
                SELECT 1 FROM driver_vehicle dv
                WHERE dv.driver_id = d.id AND dv.organization_id = d.organization_id
            )
            """
        )
    )


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)

    if 'driver_vehicle' in set(inspector.get_table_names()):
        op.drop_table('driver_vehicle')

    driver_cols = {c['name'] for c in inspector.get_columns('driver_master')}
    if 'city' in driver_cols:
        try:
            op.drop_index('ix_driver_org_city', table_name='driver_master')
        except Exception:
            pass
        try:
            op.drop_index('ix_driver_master_city', table_name='driver_master')
        except Exception:
            pass
        op.drop_column('driver_master', 'city')
