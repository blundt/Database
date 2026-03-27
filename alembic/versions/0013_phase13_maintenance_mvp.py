"""phase 13 maintenance mvp

Revision ID: 0013_phase13
Revises: 0012_phase12
Create Date: 2026-03-18 10:30:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0013_phase13'
down_revision = '0012_phase12'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'maintenance_equipment',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('code', sa.String(length=80), nullable=True, unique=True),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('category', sa.String(length=120), nullable=True),
        sa.Column('location', sa.String(length=255), nullable=True),
        sa.Column('brand', sa.String(length=120), nullable=True),
        sa.Column('model', sa.String(length=120), nullable=True),
        sa.Column('serial_no', sa.String(length=120), nullable=True),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.alter_column('maintenance_equipment', 'is_active', existing_type=sa.Boolean(), server_default=None)
    op.create_index('ix_maintenance_equipment_name', 'maintenance_equipment', ['name'])

    op.create_table(
        'maintenance_requests',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('equipment_id', sa.Integer(), sa.ForeignKey('maintenance_equipment.id'), nullable=False),
        sa.Column('created_by_user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('problem_description', sa.Text(), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('service_mode', sa.String(length=30), nullable=False),
        sa.Column('reported_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('resolution_summary', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_maintenance_requests_equipment_reported', 'maintenance_requests', ['equipment_id', 'reported_at'])
    op.create_index('ix_maintenance_requests_status', 'maintenance_requests', ['status'])

    op.create_table(
        'maintenance_events',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('equipment_id', sa.Integer(), sa.ForeignKey('maintenance_equipment.id'), nullable=False),
        sa.Column('request_id', sa.Integer(), sa.ForeignKey('maintenance_requests.id'), nullable=True),
        sa.Column('event_type', sa.String(length=50), nullable=False),
        sa.Column('detail', sa.Text(), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_maintenance_events_equipment_occurred', 'maintenance_events', ['equipment_id', 'occurred_at'])


def downgrade() -> None:
    op.drop_index('ix_maintenance_events_equipment_occurred', table_name='maintenance_events')
    op.drop_table('maintenance_events')
    op.drop_index('ix_maintenance_requests_status', table_name='maintenance_requests')
    op.drop_index('ix_maintenance_requests_equipment_reported', table_name='maintenance_requests')
    op.drop_table('maintenance_requests')
    op.drop_index('ix_maintenance_equipment_name', table_name='maintenance_equipment')
    op.drop_table('maintenance_equipment')
