"""phase 4 purchases finance

Revision ID: 0004_phase4
Revises: 0003_phase3
Create Date: 2026-03-10 00:15:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0004_phase4'
down_revision = '0003_phase3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('finance_categories', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('name', sa.String(length=120), nullable=False, unique=True), sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column('created_by_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('finance_transactions', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('type', sa.String(length=20), nullable=False), sa.Column('status', sa.String(length=20), nullable=False), sa.Column('date', sa.Date(), nullable=False), sa.Column('amount', sa.Numeric(12, 2), nullable=False), sa.Column('currency', sa.String(length=10), nullable=False), sa.Column('vendor_name', sa.String(length=255)), sa.Column('description', sa.Text()), sa.Column('category', sa.String(length=120)), sa.Column('payment_status', sa.String(length=20), nullable=False), sa.Column('paid_at', sa.DateTime(timezone=True)), sa.Column('payment_reference', sa.String(length=255)), sa.Column('is_reconciled', sa.Boolean(), nullable=False, server_default=sa.false()), sa.Column('reconciled_at', sa.DateTime(timezone=True)), sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id')), sa.Column('created_by_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('purchase_requests', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id')), sa.Column('requested_by_user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False), sa.Column('title', sa.String(length=255), nullable=False), sa.Column('description', sa.Text()), sa.Column('supplier_suggested', sa.String(length=255)), sa.Column('estimated_amount', sa.Numeric(12, 2), nullable=False), sa.Column('currency', sa.String(length=10), nullable=False), sa.Column('status', sa.String(length=30), nullable=False), sa.Column('approved_by_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('approved_at', sa.DateTime(timezone=True)), sa.Column('rejected_by_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('rejected_at', sa.DateTime(timezone=True)), sa.Column('decision_note', sa.Text()), sa.Column('converted_finance_txn_id', sa.Integer(), sa.ForeignKey('finance_transactions.id')), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False), sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('purchase_request_items', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('pr_id', sa.Integer(), sa.ForeignKey('purchase_requests.id'), nullable=False), sa.Column('material_id', sa.Integer(), sa.ForeignKey('materials.id')), sa.Column('item_name', sa.String(length=255), nullable=False), sa.Column('qty', sa.Numeric(12, 2), nullable=False), sa.Column('unit', sa.String(length=50), nullable=False), sa.Column('unit_price', sa.Numeric(12, 2), nullable=False), sa.Column('note', sa.Text()), sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    op.create_table('finance_attachments', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('txn_id', sa.Integer(), sa.ForeignKey('finance_transactions.id'), nullable=False), sa.Column('original_filename', sa.String(length=255), nullable=False), sa.Column('storage_filename', sa.String(length=255), nullable=False), sa.Column('content_type', sa.String(length=100), nullable=False), sa.Column('size_bytes', sa.Integer(), nullable=False), sa.Column('uploaded_by_user_id', sa.Integer(), sa.ForeignKey('users.id')), sa.Column('uploaded_at', sa.DateTime(timezone=True), nullable=False))


def downgrade() -> None:
    op.drop_table('finance_attachments')
    op.drop_table('purchase_request_items')
    op.drop_table('purchase_requests')
    op.drop_table('finance_transactions')
    op.drop_table('finance_categories')
