"""Consolidate ad-hoc startup ALTER TABLEs into Alembic + widen groq_api_key.

Ранее эти колонки добавлялись сырыми ALTER TABLE в app/db/session.py при
старте бота. Теперь Alembic — единственный источник схемы.

Все операции идемпотентны (IF NOT EXISTS), чтобы существующие БД, где
колонки уже созданы стартовым кодом, мигрировали без ошибок.

Revision ID: 0008
Revises: 0007
Create Date: 2026-07-13
"""
from alembic import op


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    for stmt in [
        # user
        "ALTER TABLE \"user\" ADD COLUMN IF NOT EXISTS language VARCHAR(5) DEFAULT 'ru'",
        "ALTER TABLE \"user\" ADD COLUMN IF NOT EXISTS groq_api_key VARCHAR(200)",
        "ALTER TABLE \"user\" ADD COLUMN IF NOT EXISTS userbot_session TEXT",
        "ALTER TABLE \"user\" ADD COLUMN IF NOT EXISTS userbot_phone VARCHAR(20)",
        "ALTER TABLE \"user\" ADD COLUMN IF NOT EXISTS userbot_enabled BOOLEAN DEFAULT FALSE",
        # groq_api_key теперь шифруется (Fernet) — зашифрованное значение
        # длиннее 200 символов, расширяем до TEXT
        "ALTER TABLE \"user\" ALTER COLUMN groq_api_key TYPE TEXT",
        # project
        "ALTER TABLE project ADD COLUMN IF NOT EXISTS schedule_utc_offset INTEGER DEFAULT 3",
        "ALTER TABLE project ADD COLUMN IF NOT EXISTS min_post_interval INTEGER DEFAULT 30",
        "ALTER TABLE project ADD COLUMN IF NOT EXISTS timezone_name VARCHAR(50) DEFAULT 'Europe/Moscow'",
        "ALTER TABLE project ADD COLUMN IF NOT EXISTS auto_square_photos BOOLEAN DEFAULT FALSE",
        # post_draft
        "ALTER TABLE post_draft ADD COLUMN IF NOT EXISTS scheduled_for VARCHAR(10)",
    ]:
        op.execute(stmt)


def downgrade():
    # Колонки могли существовать до этой ревизии — downgrade не удаляет их.
    pass
