"""phase 3 production

Revision ID: 0003_phase3
Revises: 0002_phase2
Create Date: 2026-03-10 00:10:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0003_phase3'
down_revision = '0002_phase2'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('task_templates', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('name', sa.String(length=255), nullable=False), sa.Column('description', sa.Text()), sa.Column('default_unit', sa.String(length=50)), sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('project_tasks', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id'), nullable=False), sa.Column('task_template_id', sa.Integer(), sa.ForeignKey('task_templates.id')), sa.Column('title', sa.String(length=255), nullable=False), sa.Column('description', sa.Text()), sa.Column('planned_hours', sa.Numeric(12, 2)), sa.Column('due_date', sa.Date()), sa.Column('created_by_user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False), sa.Column('assigned_to_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('budget_chapter_id', sa.Integer(), sa.ForeignKey('budget_chapters.id')), sa.Column('status', sa.String(length=30), nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('time_entries', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id'), nullable=False), sa.Column('project_task_id', sa.Integer(), sa.ForeignKey('project_tasks.id')), sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False), sa.Column('date', sa.Date(), nullable=False), sa.Column('hours', sa.Numeric(10, 2), nullable=False), sa.Column('notes', sa.Text()), sa.Column('status', sa.String(length=30), nullable=False), sa.Column('submitted_at', sa.DateTime(timezone=True)), sa.Column('approved_at', sa.DateTime(timezone=True)), sa.Column('rejected_at', sa.DateTime(timezone=True)), sa.Column('approved_by_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('rejected_by_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('decision_note', sa.Text()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('work_plan_entries', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id'), nullable=False), sa.Column('project_task_id', sa.Integer(), sa.ForeignKey('project_tasks.id')), sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('date', sa.Date(), nullable=False), sa.Column('planned_hours', sa.Numeric(10, 2), nullable=False), sa.Column('notes', sa.Text()), sa.Column('created_by_user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('production_week_plans', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id'), nullable=False), sa.Column('week_start', sa.Date(), nullable=False), sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('project_task_id', sa.Integer(), sa.ForeignKey('project_tasks.id')), sa.Column('day_date', sa.Date(), nullable=False), sa.Column('planned_hours', sa.Numeric(10, 2), nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('production_week_closures', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id'), nullable=False), sa.Column('week_start', sa.Date(), nullable=False), sa.Column('week_end', sa.Date(), nullable=False), sa.Column('closed_at', sa.DateTime(timezone=True), nullable=False), sa.Column('closed_by_user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False), sa.Column('note', sa.Text()), sa.Column('reopened_at', sa.DateTime(timezone=True)), sa.Column('reopened_by_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('reopened_note', sa.Text()), sa.UniqueConstraint('project_id', 'week_start', name='uq_project_week_closure'))
    op.create_table('production_week_deviation_causes', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id'), nullable=False), sa.Column('week_start', sa.Date(), nullable=False), sa.Column('cause_code', sa.String(length=50), nullable=False), sa.Column('note', sa.Text()), sa.Column('plan_hours', sa.Numeric(10, 2), nullable=False), sa.Column('real_hours', sa.Numeric(10, 2), nullable=False), sa.Column('diff_hours', sa.Numeric(10, 2), nullable=False), sa.Column('percent', sa.Numeric(10, 2), nullable=False), sa.Column('hh_rate', sa.Numeric(12, 2), nullable=False), sa.Column('plan_cost', sa.Numeric(12, 2), nullable=False), sa.Column('real_cost', sa.Numeric(12, 2), nullable=False), sa.Column('diff_cost', sa.Numeric(12, 2), nullable=False), sa.Column('currency', sa.String(length=10), nullable=False), sa.Column('created_by_user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))


def downgrade() -> None:
    op.drop_table('production_week_deviation_causes')
    op.drop_table('production_week_closures')
    op.drop_table('production_week_plans')
    op.drop_table('work_plan_entries')
    op.drop_table('time_entries')
    op.drop_table('project_tasks')
    op.drop_table('task_templates')
