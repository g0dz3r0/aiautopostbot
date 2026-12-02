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
    """
    Create all tables for a fresh database (dev bootstrap).

    Изменения схемы теперь ТОЛЬКО через Alembic (alembic/versions/).
    Прежние ad-hoc стартовые ALTER TABLE перенесены в ревизию 0008.
    Для существующих БД выполните: alembic upgrade head
    """
    from app.db.models import Base
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

# Alias for scheduler
async_session_factory = AsyncSessionFactory
