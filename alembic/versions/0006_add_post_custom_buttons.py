"""add custom_buttons to post_draft

Revision ID: 0006
Revises: 0005
Create Date: 2026-04-13
"""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('post_draft', sa.Column('custom_buttons', sa.Text(), nullable=True))


def downgrade():
    op.drop_column('post_draft', 'custom_buttons')
