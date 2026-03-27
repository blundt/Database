"""phase 14 maintenance operations

Revision ID: 0014_phase14
Revises: 0013_phase13
Create Date: 2026-03-18 12:10:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0014_phase14'
down_revision = '0013_phase13'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('maintenance_requests', sa.Column('assigned_to_user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True))
    op.add_column('maintenance_requests', sa.Column('priority', sa.String(length=20), nullable=False, server_default='medium'))
    op.add_column('maintenance_requests', sa.Column('target_date', sa.Date(), nullable=True))
    op.add_column('maintenance_requests', sa.Column('external_vendor_name', sa.String(length=255), nullable=True))
    op.alter_column('maintenance_requests', 'priority', existing_type=sa.String(length=20), server_default=None)
    op.create_index('ix_maintenance_requests_priority', 'maintenance_requests', ['priority'])
    op.create_index('ix_maintenance_requests_target_date', 'maintenance_requests', ['target_date'])


def downgrade() -> None:
    op.drop_index('ix_maintenance_requests_target_date', table_name='maintenance_requests')
    op.drop_index('ix_maintenance_requests_priority', table_name='maintenance_requests')
    op.drop_column('maintenance_requests', 'external_vendor_name')
    op.drop_column('maintenance_requests', 'target_date')
    op.drop_column('maintenance_requests', 'priority')
    op.drop_column('maintenance_requests', 'assigned_to_user_id')
