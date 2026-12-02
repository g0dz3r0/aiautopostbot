"""Content-бот: Реферальная программа.

Выделено из монолитного content.py (4000+ строк) без изменения логики.
Порядок регистрации хендлеров сохранён порядком импорта в __init__.py.
"""
from .base import *  # noqa: F401,F403 — общий router, состояния, хелперы



# ──────────────────────────────────────────────────────────────────────────────
# 🔗 РЕФЕРАЛКА
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text.in_({"🔗 Рефералка", "🔗 Referral"}))
async def show_referral(message: Message, session: AsyncSession, user: User):
    import secrets as _secrets, string as _string
    from sqlalchemy import func as _func

    # Генерируем код если нет
    if not user.referral_code:
        alphabet = _string.ascii_letters + _string.digits
        code = "".join(_secrets.choice(alphabet) for _ in range(8))
        user.referral_code = code
        await session.commit()

    # Считаем рефералов
    from app.db.models import User as _User
    refs_count = await session.scalar(
        select(_func.count(_User.id)).where(_User.referred_by_id == user.id)
    ) or 0
    rewarded = await session.scalar(
        select(_func.count(_User.id)).where(
            _User.referred_by_id == user.id,
            _User.referral_rewarded == True,
        )
    ) or 0

    me = await message.bot.get_me()
    ref_link = f"https://t.me/{me.username}?start=ref_{user.referral_code}"

    await message.answer(
        f"🔗 <b>Реферальная программа</b>\n\n"
        f"Пригласи друга — получи <b>+7 дней</b> к подписке!\n\n"
        f"Когда твой реферал оплатит первую подписку — тебе автоматически\n"
        f"начислится 7 дней бонуса.\n\n"
        f"👥 Приглашено: <b>{refs_count}</b> чел.\n"
        f"🎁 Награды получено: <b>{rewarded}</b>\n\n"
        f"🔗 <b>Твоя реферальная ссылка:</b>\n"
        f"<code>{ref_link}</code>",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text="📤 Поделиться ссылкой",
                url=f"https://t.me/share/url?url={ref_link}&text=Попробуй+этот+бот+для+автопостинга!"
            )],
        ]),
    )
