"""Add source_post_id to post_draft and last_parsed_at to source

Revision ID: 0002_add_post_dedup_fields
Revises: 0001_initial
Create Date: 2026-03-08
"""
from alembic import op
import sqlalchemy as sa

revision = '0002_add_post_dedup_fields'
down_revision = '0001_initial'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # source_post_id — уникальный ID поста из источника (напр. "channelname/12345")
    # Используется для надёжной дедупликации: одни и те же посты не появятся дважды
    op.add_column('post_draft',
        sa.Column('source_post_id', sa.String(255), nullable=True)
    )
    op.create_index('ix_post_draft_source_post_id', 'post_draft', ['source_post_id'])

    # last_parsed_at — когда источник последний раз успешно парсился
    op.add_column('source',
        sa.Column('last_parsed_at', sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_index('ix_post_draft_source_post_id', table_name='post_draft')
    op.drop_column('post_draft', 'source_post_id')
    op.drop_column('source', 'last_parsed_at')
