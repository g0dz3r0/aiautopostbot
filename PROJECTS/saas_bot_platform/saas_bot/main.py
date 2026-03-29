"""
Main — точка входа бота.
Запускает polling + планировщик парсинга каждые 10 минут.
"""
import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.bot.handlers import admin, common, content, reseller, shop, wallet, subscription
from app.config.settings import settings
from app.db.session import AsyncSessionFactory, get_db, init_db, async_session_factory
from app.middleware.tenant_middleware import TenantMiddleware
from app.services.parser_service import run_parser
from app.services.publisher_service import publish_pending

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger(__name__)

PARSE_INTERVAL = 5 * 60  # 5 минут


async def notify_expiring_subscriptions(bot: Bot):
    """Раз в день (в 9:00 UTC) шлёт напоминание пользователям у кого осталось <3 дней."""
    from datetime import datetime, timezone, timedelta
    from sqlalchemy import select
    from app.db.models import User, SubscriptionPlan
    from app.services.subscription_service import PLAN_LIMITS

    now = datetime.now(timezone.utc)

    # Отправляем только один раз в сутки — между 9:00 и 10:00 UTC
    if now.hour != 9:
        return

    soon = now + timedelta(days=3)

    async with async_session_factory() as session:
        result = await session.execute(
            select(User).where(
                User.subscription_expires_at.isnot(None),
                User.subscription_plan != SubscriptionPlan.FREE,
                User.subscription_expires_at > now,
                User.subscription_expires_at <= soon,
            )
        )
        users = result.scalars().all()

    for user in users:
        if not user.subscription_expires_at:
            continue
        expires = user.subscription_expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        days_left = (expires - now).days
        hours_left = int((expires - now).total_seconds() // 3600)

        plan_name = PLAN_LIMITS[user.subscription_plan]["name"]

        if days_left == 0:
            time_str = f"менее {hours_left} ч." if hours_left > 0 else "менее часа"
            urgency = "🔴"
        elif days_left == 1:
            time_str = "1 день"
            urgency = "🟠"
        else:
            time_str = f"{days_left} дня"
            urgency = "🟡"

        try:
            await bot.send_message(
                user.telegram_id,
                f"{urgency} <b>Подписка заканчивается через {time_str}!</b>\n\n"
                f"Твой план <b>{plan_name}</b> истекает <b>{expires.strftime('%d.%m.%Y')}</b>.\n\n"
                f"Продли подписку чтобы не потерять доступ к каналам и автопостингу.\n"
                f"👤 Профиль → 💳 Мой план",
                parse_mode="HTML",
            )
            log.info(f"Notified user {user.telegram_id} — {days_left}d left")
        except Exception as e:
            log.error(f"Notify expiry failed for {user.telegram_id}: {e}")


async def scheduler_loop(bot: Bot):
    """Парсит новые посты и публикует одобренные каждые 10 минут."""
    log.info("⏰ Scheduler started, interval=%ds", PARSE_INTERVAL)
    admin_ids = settings.super_admin_list
    iteration = 0
    while True:
        try:
            await run_parser(async_session_factory, bot=bot, admin_ids=admin_ids)
        except Exception as e:
            log.error("Parser error: %s", e)
        try:
            published = await publish_pending(bot, async_session_factory)
            if published:
                log.info("📢 Published %d posts", published)
        except Exception as e:
            log.error("Publisher error: %s", e)
        # Проверяем истекающие подписки раз в час (каждые 6 итераций по 10 мин)
        iteration += 1
        if iteration % 6 == 0:
            try:
                await notify_expiring_subscriptions(bot)
            except Exception as e:
                log.error("Expiry notify error: %s", e)
        await asyncio.sleep(PARSE_INTERVAL)


async def main():
    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()

    # ── DB ────────────────────────────────────────────────────────────────────
    await init_db()

    # ── MIDDLEWARES ───────────────────────────────────────────────────────────
    @dp.update.middleware()
    async def db_session_middleware(handler, event, data):
        async with AsyncSessionFactory() as session:
            data["session"] = session
            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise

    dp.update.middleware()(TenantMiddleware())

    # ── ROUTERS ───────────────────────────────────────────────────────────────
    dp.include_router(common.router)
    dp.include_router(wallet.router)
    dp.include_router(subscription.router)
    dp.include_router(shop.router)
    dp.include_router(reseller.router)
    dp.include_router(content.router)
    dp.include_router(admin.router)

    # ── START ─────────────────────────────────────────────────────────────────
    log.info("🤖 SaaS Bot starting...")
    me = await bot.get_me()
    log.info("Bot: @%s", me.username)

    asyncio.create_task(scheduler_loop(bot))

    try:
        # Include my_chat_member so the middleware can detect and leave groups
        allowed = list(set(dp.resolve_used_update_types()) | {"my_chat_member", "chat_member"})
        await dp.start_polling(bot, allowed_updates=allowed)
    finally:
        await bot.session.close()
        log.info("Bot stopped.")


if __name__ == "__main__":
    asyncio.run(main())