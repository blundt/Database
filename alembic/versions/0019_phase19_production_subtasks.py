"""phase 19 production subtasks

Revision ID: 0019_phase19
Revises: 0018_phase18
Create Date: 2026-03-24 16:30:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0019_phase19'
down_revision = '0018_phase18'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'project_subtasks',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('project_task_id', sa.Integer(), sa.ForeignKey('project_tasks.id'), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('sequence_order', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('status', sa.String(length=30), nullable=False, server_default='planned'),
        sa.Column('planned_hours', sa.Numeric(12, 2), nullable=True),
        sa.Column('area_or_zone', sa.String(length=255), nullable=True),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.alter_column('project_subtasks', 'sequence_order', existing_type=sa.Integer(), server_default=None)
    op.alter_column('project_subtasks', 'status', existing_type=sa.String(length=30), server_default=None)
    op.alter_column('project_subtasks', 'is_active', existing_type=sa.Boolean(), server_default=None)
    op.create_index('ix_project_subtasks_task', 'project_subtasks', ['project_task_id'])
    op.create_index('ix_project_subtasks_task_status', 'project_subtasks', ['project_task_id', 'status'])

    op.add_column('work_plan_entries', sa.Column('project_subtask_id', sa.Integer(), nullable=True))
    op.create_index('ix_work_plan_entries_project_subtask_id', 'work_plan_entries', ['project_subtask_id'])
    op.create_foreign_key(
        'fk_work_plan_entries_project_subtask_id',
        'work_plan_entries',
        'project_subtasks',
        ['project_subtask_id'],
        ['id'],
    )


def downgrade() -> None:
    op.drop_constraint('fk_work_plan_entries_project_subtask_id', 'work_plan_entries', type_='foreignkey')
    op.drop_index('ix_work_plan_entries_project_subtask_id', table_name='work_plan_entries')
    op.drop_column('work_plan_entries', 'project_subtask_id')

    op.drop_index('ix_project_subtasks_task_status', table_name='project_subtasks')
    op.drop_index('ix_project_subtasks_task', table_name='project_subtasks')
    op.drop_table('project_subtasks')
