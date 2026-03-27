"""phase 12 inventory operational issues

Revision ID: 0012_phase12
Revises: 0011_phase11
Create Date: 2026-03-17 15:10:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0012_phase12'
down_revision = '0011_phase11'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('inventory_movements', sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id'), nullable=True))


def downgrade() -> None:
    op.drop_column('inventory_movements', 'project_id')
