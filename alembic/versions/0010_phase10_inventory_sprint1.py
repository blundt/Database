"""phase 10 inventory sprint 1

Revision ID: 0010_phase10
Revises: 0009_phase9
Create Date: 2026-03-17 11:30:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0010_phase10'
down_revision = '0009_phase9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('materials', sa.Column('is_stock_item', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column('materials', sa.Column('min_stock', sa.Numeric(12, 2), nullable=False, server_default='0.00'))
    op.add_column('materials', sa.Column('reorder_point', sa.Numeric(12, 2), nullable=False, server_default='0.00'))
    op.alter_column('materials', 'is_stock_item', existing_type=sa.Boolean(), server_default=None)
    op.alter_column('materials', 'min_stock', existing_type=sa.Numeric(12, 2), server_default=None)
    op.alter_column('materials', 'reorder_point', existing_type=sa.Numeric(12, 2), server_default=None)

    op.create_table(
        'inventory_movements',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('material_id', sa.Integer(), sa.ForeignKey('materials.id'), nullable=False),
        sa.Column('movement_type', sa.String(length=40), nullable=False),
        sa.Column('qty', sa.Numeric(12, 2), nullable=False),
        sa.Column('occurred_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('reference_note', sa.Text()),
        sa.Column('created_by_user_id', sa.Integer(), sa.ForeignKey('users.id')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_inventory_movements_material_occurred', 'inventory_movements', ['material_id', 'occurred_at'])


def downgrade() -> None:
    op.drop_index('ix_inventory_movements_material_occurred', table_name='inventory_movements')
    op.drop_table('inventory_movements')
    op.drop_column('materials', 'reorder_point')
    op.drop_column('materials', 'min_stock')
    op.drop_column('materials', 'is_stock_item')
