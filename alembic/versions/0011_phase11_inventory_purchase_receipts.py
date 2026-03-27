"""phase 11 inventory purchase receipts

Revision ID: 0011_phase11
Revises: 0010_phase10
Create Date: 2026-03-17 13:20:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0011_phase11'
down_revision = '0010_phase10'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'purchase_receipts',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('purchase_request_item_id', sa.Integer(), sa.ForeignKey('purchase_request_items.id'), nullable=False),
        sa.Column('inventory_movement_id', sa.Integer(), sa.ForeignKey('inventory_movements.id'), nullable=False, unique=True),
        sa.Column('qty', sa.Numeric(12, 2), nullable=False),
        sa.Column('note', sa.Text()),
        sa.Column('received_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('received_by_user_id', sa.Integer(), sa.ForeignKey('users.id')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_purchase_receipts_item_received', 'purchase_receipts', ['purchase_request_item_id', 'received_at'])


def downgrade() -> None:
    op.drop_index('ix_purchase_receipts_item_received', table_name='purchase_receipts')
    op.drop_table('purchase_receipts')
