"""phase 16 production task scheduling base

Revision ID: 0016_phase16
Revises: 0015_phase15
Create Date: 2026-03-20 12:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0016_phase16'
down_revision = '0015_phase15'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('project_tasks', sa.Column('start_date', sa.Date(), nullable=True))
    op.add_column('project_tasks', sa.Column('end_date', sa.Date(), nullable=True))

    op.create_table(
        'project_task_operatives',
        sa.Column('project_task_id', sa.Integer(), sa.ForeignKey('project_tasks.id'), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), primary_key=True),
        sa.UniqueConstraint('project_task_id', 'user_id', name='uq_project_task_operatives'),
    )
    op.create_index('ix_project_task_operatives_task', 'project_task_operatives', ['project_task_id'])
    op.create_index('ix_project_task_operatives_user', 'project_task_operatives', ['user_id'])


def downgrade() -> None:
    op.drop_index('ix_project_task_operatives_user', table_name='project_task_operatives')
    op.drop_index('ix_project_task_operatives_task', table_name='project_task_operatives')
    op.drop_table('project_task_operatives')
    op.drop_column('project_tasks', 'end_date')
    op.drop_column('project_tasks', 'start_date')
