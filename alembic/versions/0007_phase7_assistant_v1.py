"""phase 7 assistant v1

Revision ID: 0007_phase7
Revises: 0006_phase6
Create Date: 2026-03-12 16:20:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0007_phase7'
down_revision = '0006_phase6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'assistant_conversations',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('title', sa.String(length=255), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        'assistant_messages',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('conversation_id', sa.Integer(), sa.ForeignKey('assistant_conversations.id'), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id')),
        sa.Column('role', sa.String(length=20), nullable=False),
        sa.Column('kind', sa.String(length=30), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('meta_json', sa.JSON()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        'assistant_action_runs',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('conversation_id', sa.Integer(), sa.ForeignKey('assistant_conversations.id'), nullable=False),
        sa.Column('requested_by_user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False),
        sa.Column('confirmed_by_user_id', sa.Integer(), sa.ForeignKey('users.id')),
        sa.Column('action_key', sa.String(length=120), nullable=False),
        sa.Column('action_mode', sa.String(length=30), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('input_json', sa.JSON()),
        sa.Column('preview_json', sa.JSON()),
        sa.Column('result_json', sa.JSON()),
        sa.Column('target_entity', sa.String(length=120)),
        sa.Column('target_entity_id', sa.Integer()),
        sa.Column('error_message', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('confirmed_at', sa.DateTime(timezone=True)),
        sa.Column('executed_at', sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    op.drop_table('assistant_action_runs')
    op.drop_table('assistant_messages')
    op.drop_table('assistant_conversations')
