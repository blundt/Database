"""phase 9 docs trash

Revision ID: 0009_phase9
Revises: 0008_phase8
Create Date: 2026-03-17 01:40:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0009_phase9'
down_revision = '0008_phase8'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('docs_files', sa.Column('deleted_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column('docs_files', 'deleted_at')
