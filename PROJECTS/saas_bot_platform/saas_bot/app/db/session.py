"""Database session management."""
from typing import AsyncGenerator

from sqlalchemy.engine.url import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config.settings import settings

# SQLAlchemy 2.x re-encodes special chars like '!' in the URL string before
# passing to asyncpg, which doesn't URL-decode passwords. Fix: pass the
# decoded password directly via connect_args so it's never re-encoded.
_url = make_url(settings.database_url)

engine = create_async_engine(
    _url,
    echo=False,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
    connect_args={"password": _url.password},
)

AsyncSessionFactory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionFactory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """Create all tables (dev only). Use Alembic in production."""
    from app.db.models import Base
    from sqlalchemy import text
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Migrations for new columns (idempotent)
        for stmt in [
            "ALTER TABLE \"user\" ADD COLUMN IF NOT EXISTS language VARCHAR(5) DEFAULT 'ru'",
            "ALTER TABLE \"user\" ADD COLUMN IF NOT EXISTS groq_api_key VARCHAR(200)",
            "ALTER TABLE project ADD COLUMN IF NOT EXISTS schedule_utc_offset INTEGER DEFAULT 3",
            "ALTER TABLE project ADD COLUMN IF NOT EXISTS min_post_interval INTEGER DEFAULT 30",
            "ALTER TABLE \"user\" ADD COLUMN IF NOT EXISTS userbot_session TEXT",
            "ALTER TABLE \"user\" ADD COLUMN IF NOT EXISTS userbot_phone VARCHAR(20)",
            "ALTER TABLE \"user\" ADD COLUMN IF NOT EXISTS userbot_enabled BOOLEAN DEFAULT FALSE",
            "ALTER TABLE post_draft ADD COLUMN IF NOT EXISTS scheduled_for VARCHAR(10)",
            "ALTER TABLE project ADD COLUMN IF NOT EXISTS timezone_name VARCHAR(50) DEFAULT 'Europe/Moscow'",
            "ALTER TABLE project ADD COLUMN IF NOT EXISTS auto_square_photos BOOLEAN DEFAULT FALSE",
        ]:
            await conn.execute(text(stmt))

# Alias for scheduler
async_session_factory = AsyncSessionFactory