"""phase 5 attendance

Revision ID: 0005_phase5
Revises: 0004_phase4
Create Date: 2026-03-10 00:20:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0005_phase5'
down_revision = '0004_phase4'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('attendance_events', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False), sa.Column('ts', sa.DateTime(timezone=True), nullable=False), sa.Column('event_type', sa.String(length=20), nullable=False), sa.Column('source', sa.String(length=50), nullable=False), sa.Column('device_label', sa.String(length=100)), sa.Column('note', sa.Text()), sa.Column('is_voided', sa.Boolean(), nullable=False, server_default=sa.false()), sa.Column('voided_at', sa.DateTime(timezone=True)), sa.Column('voided_by_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('void_reason', sa.Text()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('attendance_kiosk_log', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('ts', sa.DateTime(timezone=True), nullable=False), sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('action', sa.String(length=30), nullable=False), sa.Column('reason_code', sa.String(length=50)), sa.Column('details_json', sa.JSON()), sa.Column('ip', sa.String(length=100)), sa.Column('user_agent', sa.String(length=255)), sa.Column('device_label', sa.String(length=100)))
    op.create_table('attendance_month_closures', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('year', sa.Integer(), nullable=False), sa.Column('month', sa.Integer(), nullable=False), sa.Column('is_locked', sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column('closed_by_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('closed_at', sa.DateTime(timezone=True)), sa.Column('notes', sa.Text()), sa.UniqueConstraint('year', 'month', name='uq_attendance_year_month'))


def downgrade() -> None:
    op.drop_table('attendance_month_closures')
    op.drop_table('attendance_kiosk_log')
    op.drop_table('attendance_events')
