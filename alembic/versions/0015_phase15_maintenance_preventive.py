"""phase 15 maintenance preventive basics

Revision ID: 0015_phase15
Revises: 0014_phase14
Create Date: 2026-03-18 18:40:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0015_phase15'
down_revision = '0014_phase14'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('maintenance_equipment', sa.Column('asset_type', sa.String(length=30), nullable=False, server_default='equipment'))
    op.add_column('maintenance_equipment', sa.Column('maintenance_strategy', sa.String(length=30), nullable=False, server_default='date'))
    op.add_column('maintenance_equipment', sa.Column('uses_hourmeter', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('maintenance_equipment', sa.Column('current_hourmeter', sa.Numeric(12, 2), nullable=True))
    op.alter_column('maintenance_equipment', 'asset_type', existing_type=sa.String(length=30), server_default=None)
    op.alter_column('maintenance_equipment', 'maintenance_strategy', existing_type=sa.String(length=30), server_default=None)
    op.alter_column('maintenance_equipment', 'uses_hourmeter', existing_type=sa.Boolean(), server_default=None)
    op.create_index('ix_maintenance_equipment_asset_type', 'maintenance_equipment', ['asset_type'])
    op.create_index('ix_maintenance_equipment_strategy', 'maintenance_equipment', ['maintenance_strategy'])

    op.create_table(
        'maintenance_hourmeter_readings',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('equipment_id', sa.Integer(), sa.ForeignKey('maintenance_equipment.id'), nullable=False),
        sa.Column('reading_value', sa.Numeric(12, 2), nullable=False),
        sa.Column('note', sa.Text(), nullable=True),
        sa.Column('recorded_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index('ix_maintenance_hourmeter_equipment', 'maintenance_hourmeter_readings', ['equipment_id'])
    op.create_index('ix_maintenance_hourmeter_recorded_at', 'maintenance_hourmeter_readings', ['recorded_at'])

    op.create_table(
        'maintenance_plans',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('equipment_id', sa.Integer(), sa.ForeignKey('maintenance_equipment.id'), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('plan_type', sa.String(length=30), nullable=False),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('interval_days', sa.Integer(), nullable=True),
        sa.Column('interval_hours', sa.Numeric(12, 2), nullable=True),
        sa.Column('last_service_date', sa.Date(), nullable=True),
        sa.Column('last_service_hourmeter', sa.Numeric(12, 2), nullable=True),
        sa.Column('next_due_date', sa.Date(), nullable=True),
        sa.Column('next_due_hourmeter', sa.Numeric(12, 2), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.alter_column('maintenance_plans', 'is_active', existing_type=sa.Boolean(), server_default=None)
    op.create_index('ix_maintenance_plans_equipment', 'maintenance_plans', ['equipment_id'])
    op.create_index('ix_maintenance_plans_type', 'maintenance_plans', ['plan_type'])
    op.create_index('ix_maintenance_plans_next_due_date', 'maintenance_plans', ['next_due_date'])


def downgrade() -> None:
    op.drop_index('ix_maintenance_plans_next_due_date', table_name='maintenance_plans')
    op.drop_index('ix_maintenance_plans_type', table_name='maintenance_plans')
    op.drop_index('ix_maintenance_plans_equipment', table_name='maintenance_plans')
    op.drop_table('maintenance_plans')

    op.drop_index('ix_maintenance_hourmeter_recorded_at', table_name='maintenance_hourmeter_readings')
    op.drop_index('ix_maintenance_hourmeter_equipment', table_name='maintenance_hourmeter_readings')
    op.drop_table('maintenance_hourmeter_readings')

    op.drop_index('ix_maintenance_equipment_strategy', table_name='maintenance_equipment')
    op.drop_index('ix_maintenance_equipment_asset_type', table_name='maintenance_equipment')
    op.drop_column('maintenance_equipment', 'current_hourmeter')
    op.drop_column('maintenance_equipment', 'uses_hourmeter')
    op.drop_column('maintenance_equipment', 'maintenance_strategy')
    op.drop_column('maintenance_equipment', 'asset_type')
