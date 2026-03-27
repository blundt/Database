"""phase 17 production operational comments

Revision ID: 0017_phase17
Revises: 0016_phase16
Create Date: 2026-03-20 16:20:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0017_phase17'
down_revision = '0016_phase16'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'production_operational_comments',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('project_task_id', sa.Integer(), sa.ForeignKey('project_tasks.id'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('work_date', sa.Date(), nullable=False),
        sa.Column('comment', sa.Text(), nullable=False),
        sa.Column('requires_review', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_by_user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint('project_task_id', 'user_id', 'work_date', name='uq_production_operational_comment_scope'),
    )
    op.alter_column('production_operational_comments', 'requires_review', existing_type=sa.Boolean(), server_default=None)
    op.create_index('ix_production_operational_comments_task', 'production_operational_comments', ['project_task_id'])
    op.create_index('ix_production_operational_comments_scope', 'production_operational_comments', ['work_date', 'user_id'])


def downgrade() -> None:
    op.drop_index('ix_production_operational_comments_scope', table_name='production_operational_comments')
    op.drop_index('ix_production_operational_comments_task', table_name='production_operational_comments')
    op.drop_table('production_operational_comments')
