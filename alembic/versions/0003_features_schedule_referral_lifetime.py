"""Add schedule, blacklist, referral, lifetime, analytics fields

Revision ID: 0003_features
Revises: 0002_add_post_dedup_fields
Create Date: 2026-03-11
"""
from alembic import op
import sqlalchemy as sa

revision = '0003_features'
down_revision = '0002_add_post_dedup_fields'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # --- SubscriptionPlan enum: add 'lifetime' ---
    op.execute("ALTER TYPE subscriptionplan ADD VALUE IF NOT EXISTS 'lifetime'")

    # --- Project: schedule + blacklist ---
    op.add_column('project', sa.Column('post_schedule', sa.Text(), nullable=True))
    op.add_column('project', sa.Column('keyword_blacklist', sa.Text(), nullable=True))

    # --- PostDraft: analytics fields ---
    op.add_column('post_draft', sa.Column('published_message_id', sa.BigInteger(), nullable=True))
    op.add_column('post_draft', sa.Column('published_at', sa.DateTime(timezone=True), nullable=True))

    # --- User: referral fields ---
    op.add_column('user', sa.Column('referral_code', sa.String(16), nullable=True))
    op.add_column('user', sa.Column('referred_by_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='SET NULL'), nullable=True))
    op.add_column('user', sa.Column('referral_rewarded', sa.Boolean(), nullable=False, server_default='false'))
    op.create_index('ix_user_referral_code', 'user', ['referral_code'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_user_referral_code', table_name='user')
    op.drop_column('user', 'referral_rewarded')
    op.drop_column('user', 'referred_by_id')
    op.drop_column('user', 'referral_code')
    op.drop_column('post_draft', 'published_at')
    op.drop_column('post_draft', 'published_message_id')
    op.drop_column('project', 'keyword_blacklist')
    op.drop_column('project', 'post_schedule')
    # Note: cannot remove enum value in PostgreSQL without recreating the type
