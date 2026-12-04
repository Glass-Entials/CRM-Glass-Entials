"""make driver vehicle_number nullable

Revision ID: d6e7f8a9b0c1
Revises: c4d5e6f7a8b9
Create Date: 2026-12-04 12:58:00.000000

Alters driver_master.vehicle_number and order_driver_assignment_history.vehicle_number
to nullable=True for databases that already applied c4d5e6f7a8b9.
"""
from alembic import op
import sqlalchemy as sa


revision = 'd6e7f8a9b0c1'
down_revision = 'c4d5e6f7a8b9'
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    if 'driver_master' in existing_tables:
        op.alter_column(
            'driver_master',
            'vehicle_number',
            existing_type=sa.String(length=50),
            nullable=True,
        )

    if 'order_driver_assignment_history' in existing_tables:
        op.alter_column(
            'order_driver_assignment_history',
            'vehicle_number',
            existing_type=sa.String(length=50),
            nullable=True,
        )


def downgrade():
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    existing_tables = set(inspector.get_table_names())

    if 'order_driver_assignment_history' in existing_tables:
        op.execute("UPDATE order_driver_assignment_history SET vehicle_number = '' WHERE vehicle_number IS NULL")
        op.alter_column(
            'order_driver_assignment_history',
            'vehicle_number',
            existing_type=sa.String(length=50),
            nullable=False,
        )

    if 'driver_master' in existing_tables:
        op.execute("UPDATE driver_master SET vehicle_number = '' WHERE vehicle_number IS NULL")
        op.alter_column(
            'driver_master',
            'vehicle_number',
            existing_type=sa.String(length=50),
            nullable=False,
        )
