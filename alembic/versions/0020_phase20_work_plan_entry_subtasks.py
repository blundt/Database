"""phase 20 work plan entry subtasks

Revision ID: 0020_phase20
Revises: 0019_phase19
Create Date: 2026-03-24 18:10:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0020_phase20'
down_revision = '0019_phase19'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'work_plan_entry_subtasks',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('work_plan_entry_id', sa.Integer(), sa.ForeignKey('work_plan_entries.id'), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('category', sa.String(length=80), nullable=False),
        sa.Column('planned_hours', sa.Numeric(10, 2), nullable=False, server_default='0.00'),
        sa.Column('notes', sa.Text(), nullable=True),
        sa.Column('sequence_order', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.alter_column('work_plan_entry_subtasks', 'planned_hours', existing_type=sa.Numeric(10, 2), server_default=None)
    op.alter_column('work_plan_entry_subtasks', 'sequence_order', existing_type=sa.Integer(), server_default=None)
    op.create_index('ix_work_plan_entry_subtasks_entry', 'work_plan_entry_subtasks', ['work_plan_entry_id'])
    op.create_index('ix_work_plan_entry_subtasks_entry_order', 'work_plan_entry_subtasks', ['work_plan_entry_id', 'sequence_order'])


def downgrade() -> None:
    op.drop_index('ix_work_plan_entry_subtasks_entry_order', table_name='work_plan_entry_subtasks')
    op.drop_index('ix_work_plan_entry_subtasks_entry', table_name='work_plan_entry_subtasks')
    op.drop_table('work_plan_entry_subtasks')
