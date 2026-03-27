"""phase 8 docs sprint 1

Revision ID: 0008_phase8
Revises: 0007_phase7
Create Date: 2026-03-16 00:40:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0008_phase8'
down_revision = '0007_phase7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('docs_files', sa.Column('project_id', sa.Integer(), sa.ForeignKey('projects.id'), nullable=True))
    op.add_column('docs_files', sa.Column('family', sa.String(length=60), nullable=True))
    op.add_column('docs_files', sa.Column('doc_type', sa.String(length=80), nullable=True))
    op.add_column('docs_files', sa.Column('status', sa.String(length=30), nullable=True))
    op.add_column('docs_files', sa.Column('file_format', sa.String(length=10), nullable=True))
    op.add_column('docs_files', sa.Column('usage', sa.String(length=30), nullable=True))
    op.add_column('docs_files', sa.Column('visible_in_workshop', sa.Boolean(), nullable=False, server_default=sa.false()))

    op.execute("UPDATE docs_files SET family = 'soporte_respaldo' WHERE family IS NULL")
    op.execute("UPDATE docs_files SET doc_type = 'otro' WHERE doc_type IS NULL")
    op.execute("UPDATE docs_files SET status = 'draft' WHERE status IS NULL")
    op.execute("UPDATE docs_files SET file_format = CASE WHEN lower(original_filename) LIKE '%.dwg' THEN 'dwg' ELSE 'pdf' END WHERE file_format IS NULL")
    op.execute("UPDATE docs_files SET usage = 'internal' WHERE usage IS NULL")

    op.alter_column('docs_files', 'family', existing_type=sa.String(length=60), nullable=False)
    op.alter_column('docs_files', 'doc_type', existing_type=sa.String(length=80), nullable=False)
    op.alter_column('docs_files', 'status', existing_type=sa.String(length=30), nullable=False)
    op.alter_column('docs_files', 'file_format', existing_type=sa.String(length=10), nullable=False)
    op.alter_column('docs_files', 'usage', existing_type=sa.String(length=30), nullable=False)
    op.alter_column('docs_files', 'visible_in_workshop', existing_type=sa.Boolean(), server_default=None)


def downgrade() -> None:
    op.drop_column('docs_files', 'visible_in_workshop')
    op.drop_column('docs_files', 'usage')
    op.drop_column('docs_files', 'file_format')
    op.drop_column('docs_files', 'status')
    op.drop_column('docs_files', 'doc_type')
    op.drop_column('docs_files', 'family')
    op.drop_column('docs_files', 'project_id')
