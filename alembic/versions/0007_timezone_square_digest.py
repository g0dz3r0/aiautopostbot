"""add timezone_name, auto_square_photos, daily_digests

Revision ID: 0007
Revises: 0006
Create Date: 2026-04-21
"""
from alembic import op
import sqlalchemy as sa


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        'project',
        sa.Column('timezone_name', sa.String(length=50), nullable=True, server_default='Europe/Moscow'),
    )
    op.add_column(
        'project',
        sa.Column('auto_square_photos', sa.Boolean(), nullable=False, server_default=sa.text('false')),
    )

    op.create_table(
        'daily_digests',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('project.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('is_enabled', sa.Boolean(), nullable=False, server_default=sa.text('false')),
        sa.Column('post_time', sa.String(length=5), nullable=False, server_default='09:00'),
        sa.Column('target_channels', sa.Text(), nullable=True),
        sa.Column('digest_type', sa.String(length=50), nullable=False, server_default='crypto'),
        sa.Column('custom_template', sa.Text(), nullable=True),
        sa.Column('footer_text', sa.String(length=500), nullable=True),
        sa.Column('last_sent_date', sa.String(length=10), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade():
    op.drop_table('daily_digests')
    op.drop_column('project', 'auto_square_photos')
    op.drop_column('project', 'timezone_name')
