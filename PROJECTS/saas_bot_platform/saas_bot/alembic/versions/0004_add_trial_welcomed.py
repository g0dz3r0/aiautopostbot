"""Add trial_welcomed field to user

Revision ID: 0004_add_trial_welcomed
Revises: 0003_features
Create Date: 2026-03-21
"""
from alembic import op
import sqlalchemy as sa

revision = '0004_add_trial_welcomed'
down_revision = '0003_features'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('user', sa.Column('trial_welcomed', sa.Boolean(), nullable=False, server_default='false'))


def downgrade() -> None:
    op.drop_column('user', 'trial_welcomed')
