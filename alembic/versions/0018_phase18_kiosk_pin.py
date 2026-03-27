"""phase 18 kiosk pin

Revision ID: 0018_phase18
Revises: 0017_phase17
Create Date: 2026-03-23 11:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "0018_phase18"
down_revision = "0017_phase17"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("kiosk_pin_hash", sa.String(length=255), nullable=True))
    op.add_column(
        "users",
        sa.Column("kiosk_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.alter_column("users", "kiosk_enabled", existing_type=sa.Boolean(), server_default=None)


def downgrade() -> None:
    op.drop_column("users", "kiosk_enabled")
    op.drop_column("users", "kiosk_pin_hash")
