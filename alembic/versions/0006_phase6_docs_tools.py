"""phase 6 docs tools

Revision ID: 0006_phase6
Revises: 0005_phase5
Create Date: 2026-03-10 00:25:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0006_phase6'
down_revision = '0005_phase5'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('docs_models', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('name', sa.String(length=255), nullable=False, unique=True), sa.Column('description', sa.Text()), sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('docs_files', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('model_id', sa.Integer(), sa.ForeignKey('docs_models.id')), sa.Column('title', sa.String(length=255), nullable=False), sa.Column('description', sa.Text()), sa.Column('original_filename', sa.String(length=255), nullable=False), sa.Column('storage_filename', sa.String(length=255), nullable=False), sa.Column('content_type', sa.String(length=100), nullable=False), sa.Column('size_bytes', sa.Integer(), nullable=False), sa.Column('uploaded_by_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('tools', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('key', sa.String(length=120), nullable=False, unique=True), sa.Column('name', sa.String(length=255), nullable=False), sa.Column('description', sa.Text()), sa.Column('category', sa.String(length=120)), sa.Column('is_enabled', sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column('required_permission_key', sa.String(length=120)), sa.Column('n8n_webhook_path', sa.String(length=255), nullable=False), sa.Column('input_schema_json', sa.JSON()), sa.Column('output_render_mode', sa.String(length=30), nullable=False), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('tool_executions', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('tool_id', sa.Integer(), sa.ForeignKey('tools.id'), nullable=False), sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('status', sa.String(length=30), nullable=False), sa.Column('input_json', sa.JSON()), sa.Column('output_json', sa.JSON()), sa.Column('error_message', sa.Text()), sa.Column('duration_ms', sa.Integer()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))


def downgrade() -> None:
    op.drop_table('tool_executions')
    op.drop_table('tools')
    op.drop_table('docs_files')
    op.drop_table('docs_models')
