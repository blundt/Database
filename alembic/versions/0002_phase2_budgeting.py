"""phase 2 commercial budgeting

Revision ID: 0002_phase2
Revises: 0001_phase1
Create Date: 2026-03-10 00:05:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0002_phase2'
down_revision = '0001_phase1'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('clients', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('name', sa.String(length=255), nullable=False), sa.Column('rut', sa.String(length=50)), sa.Column('contact_name', sa.String(length=255)), sa.Column('email', sa.String(length=255)), sa.Column('phone', sa.String(length=100)), sa.Column('notes', sa.Text()), sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('projects', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('client_id', sa.Integer(), sa.ForeignKey('clients.id'), nullable=False), sa.Column('name', sa.String(length=255), nullable=False), sa.Column('notes', sa.Text()), sa.Column('hh_rate', sa.Numeric(12, 2)), sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column('archived_at', sa.DateTime(timezone=True)), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('budgets', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id'), nullable=False), sa.Column('title', sa.String(length=255), nullable=False), sa.Column('status', sa.String(length=30), nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('budget_snapshots', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('budget_id', sa.Integer(), sa.ForeignKey('budgets.id'), nullable=False), sa.Column('snapshot_json', sa.JSON(), nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('budget_chapters', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('budget_id', sa.Integer(), sa.ForeignKey('budgets.id'), nullable=False), sa.Column('name', sa.String(length=255), nullable=False), sa.Column('order_no', sa.Integer(), nullable=False), sa.Column('duration_days', sa.Integer()), sa.Column('crew_size', sa.Integer()), sa.Column('notes', sa.Text()), sa.Column('overhead_pct', sa.Numeric(5, 2), nullable=False), sa.Column('profit_pct', sa.Numeric(5, 2), nullable=False), sa.Column('contingency_pct', sa.Numeric(5, 2), nullable=False), sa.Column('is_deleted', sa.Boolean(), nullable=False, server_default=sa.false()), sa.Column('deleted_at', sa.DateTime(timezone=True)), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('materials', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('name', sa.String(length=255), nullable=False), sa.Column('unit', sa.String(length=50), nullable=False), sa.Column('unit_cost', sa.Numeric(12, 2), nullable=False), sa.Column('notes', sa.Text()), sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('chapter_materials', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('chapter_id', sa.Integer(), sa.ForeignKey('budget_chapters.id'), nullable=False), sa.Column('material_id', sa.Integer(), sa.ForeignKey('materials.id')), sa.Column('description', sa.String(length=255), nullable=False), sa.Column('unit', sa.String(length=50), nullable=False), sa.Column('qty', sa.Numeric(12, 2), nullable=False), sa.Column('unit_cost', sa.Numeric(12, 2), nullable=False), sa.Column('notes', sa.Text()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('chapter_labor', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('chapter_id', sa.Integer(), sa.ForeignKey('budget_chapters.id'), nullable=False), sa.Column('description', sa.String(length=255), nullable=False), sa.Column('hours', sa.Numeric(12, 2), nullable=False), sa.Column('hh_rate', sa.Numeric(12, 2)), sa.Column('factor', sa.Numeric(12, 2), nullable=False), sa.Column('notes', sa.Text()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('chapter_services', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('chapter_id', sa.Integer(), sa.ForeignKey('budget_chapters.id'), nullable=False), sa.Column('description', sa.String(length=255), nullable=False), sa.Column('unit', sa.String(length=50), nullable=False), sa.Column('qty', sa.Numeric(12, 2), nullable=False), sa.Column('unit_cost', sa.Numeric(12, 2), nullable=False), sa.Column('notes', sa.Text()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('chapter_subcontracts', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('chapter_id', sa.Integer(), sa.ForeignKey('budget_chapters.id'), nullable=False), sa.Column('description', sa.String(length=255), nullable=False), sa.Column('amount', sa.Numeric(12, 2), nullable=False), sa.Column('notes', sa.Text()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('chapter_logistics', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('chapter_id', sa.Integer(), sa.ForeignKey('budget_chapters.id'), nullable=False), sa.Column('description', sa.String(length=255), nullable=False), sa.Column('amount', sa.Numeric(12, 2), nullable=False), sa.Column('notes', sa.Text()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('chapter_other_costs', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('chapter_id', sa.Integer(), sa.ForeignKey('budget_chapters.id'), nullable=False), sa.Column('description', sa.String(length=255), nullable=False), sa.Column('amount', sa.Numeric(12, 2), nullable=False), sa.Column('notes', sa.Text()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))


def downgrade() -> None:
    op.drop_table('chapter_other_costs')
    op.drop_table('chapter_logistics')
    op.drop_table('chapter_subcontracts')
    op.drop_table('chapter_services')
    op.drop_table('chapter_labor')
    op.drop_table('chapter_materials')
    op.drop_table('materials')
    op.drop_table('budget_chapters')
    op.drop_table('budget_snapshots')
    op.drop_table('budgets')
    op.drop_table('projects')
    op.drop_table('clients')
