"""Content-бот: Аналитика по проекту.

Выделено из монолитного content.py (4000+ строк) без изменения логики.
Порядок регистрации хендлеров сохранён порядком импорта в __init__.py.
"""
from .base import *  # noqa: F401,F403 — общий router, состояния, хелперы



# ──────────────────────────────────────────────────────────────────────────────
# АНАЛИТИКА
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text.in_({"📊 Аналитика", "📊 Analytics"}))
async def show_analytics(message: Message, session: AsyncSession, user: User, project: Project):
    lang = get_lang(user)
    if not _has_access(user):
        await message.answer(_no_access_msg(lang))
        return

    import json
    from datetime import timedelta
    channels = []
    if project.telegram_channel_id:
        try:
            channels = json.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    total_sources = await session.scalar(
        select(func.count(Source.id)).where(Source.project_id == project.id)
    ) or 0
    active_sources = await session.scalar(
        select(func.count(Source.id)).where(
            Source.project_id == project.id, Source.status == SourceStatus.ACTIVE
        )
    ) or 0
    pending = await session.scalar(
        select(func.count(PostDraft.id)).where(
            PostDraft.project_id == project.id, PostDraft.status == PostStatus.PENDING_APPROVAL
        )
    ) or 0

    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)
    published_total = await session.scalar(
        select(func.count(PostDraft.id)).where(
            PostDraft.project_id == project.id, PostDraft.status == PostStatus.PUBLISHED
        )
    ) or 0
    published_week = await session.scalar(
        select(func.count(PostDraft.id)).where(
            PostDraft.project_id == project.id,
            PostDraft.status == PostStatus.PUBLISHED,
            PostDraft.published_at >= week_ago,
        )
    ) or 0

    # Топ источники по количеству опубликованных постов
    sources_result = await session.execute(
        select(Source).where(Source.project_id == project.id).order_by(Source.total_collected.desc()).limit(5)
    )
    top_sources = sources_result.scalars().all()

    limits = PLAN_LIMITS[user.subscription_plan]
    from app.db.models import SubscriptionPlan as _SP
    max_p = limits['max_posts_per_month']
    max_src = limits['max_sources']
    posts_str = "∞" if max_p >= 9999 else str(max_p)
    src_str = "∞" if max_src >= 9999 else str(max_src)
    channels_text = ", ".join(channels) if channels else "не настроены"

    if user.subscription_plan == _SP.LIFETIME:
        exp_str = "♾️ Навсегда"
    elif user.subscription_expires_at:
        exp_str = user.subscription_expires_at.strftime('%d.%m.%Y')
    else:
        exp_str = "—"

    sources_block = ""
    if top_sources:
        sources_block = "\n\n📡 <b>Топ источники (собрано):</b>\n"
        for src in top_sources:
            sources_block += f"  • {src.name}: {src.total_collected or 0} постов\n"

    # Расписание
    schedule_text = ""
    if project.post_schedule:
        try:
            slots = json.loads(project.post_schedule)
            schedule_text = f"\n⏰ <b>Расписание:</b> {', '.join(slots)}"
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

    await message.answer(
        f"📊 <b>Аналитика</b>\n\n"
        f"📢 <b>Каналы:</b> {channels_text}\n\n"
        f"📡 <b>Источники:</b> {total_sources}/{src_str} (активных: {active_sources})\n\n"
        f"📝 <b>Посты:</b>\n"
        f"  На проверке: {pending}\n"
        f"  Опубликовано за неделю: {published_week}\n"
        f"  Всего опубликовано: {published_total}\n"
        f"  В этом месяце: {user.posts_used_this_month}/{posts_str}\n\n"
        f"💳 <b>План:</b> {limits['name']}\n"
        f"📅 <b>До:</b> {exp_str}"
        f"{schedule_text}"
        f"{sources_block}"
    )
