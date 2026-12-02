"""
Common handlers — /start, главное меню, покупка доступа.

Логика:
- FREE пользователь видит: Купить доступ, Помощь
- PAID (PRO+) видит: полный функционал бота
- SUPER_ADMIN видит всё всегда
"""
import secrets
import string

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
    KeyboardButton, Message, ReplyKeyboardMarkup,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import settings
from app.db.models import Project, SubscriptionPlan, User, UserRole
from app.services.subscription_service import PLAN_LIMITS, subscription_service
from app.services.wallet_service import wallet_service
from app.i18n import get_lang, t

router = Router()


def kb_free_user(lang: str = "ru") -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=t("btn_buy_access", lang))],
            [KeyboardButton(text=t("btn_help", lang))],
        ],
        resize_keyboard=True,
    )


def kb_paid_user(lang: str = "ru") -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=t("btn_my_channels", lang)),  KeyboardButton(text=t("btn_add_source", lang))],
            [KeyboardButton(text=t("btn_queue", lang)),         KeyboardButton(text=t("btn_analytics", lang))],
            [KeyboardButton(text=t("btn_my_sources", lang)),    KeyboardButton(text=t("btn_settings", lang))],
            [KeyboardButton(text=t("btn_referral", lang)),      KeyboardButton(text=t("btn_profile", lang))],
            [KeyboardButton(text=t("btn_help", lang))],
        ],
        resize_keyboard=True,
    )


def kb_admin(lang: str = "ru") -> ReplyKeyboardMarkup:
    from app.services import maintenance as _maintenance
    maint_label = ("🔧 Выкл. тех. работы" if _maintenance.is_active() else "🔧 Тех. работы") if lang == "ru" else ("🔧 Disable maintenance" if _maintenance.is_active() else "🔧 Maintenance")
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=t("btn_users", lang)),      KeyboardButton(text=t("btn_analytics", lang))],
            [KeyboardButton(text=t("btn_revenue", lang)),    KeyboardButton(text=t("btn_broadcast", lang))],
            [KeyboardButton(text=t("btn_queue", lang)),      KeyboardButton(text=t("btn_my_channels", lang))],
            [KeyboardButton(text=t("btn_my_sources", lang)), KeyboardButton(text=t("btn_add_source", lang))],
            [KeyboardButton(text=t("btn_profile", lang)),    KeyboardButton(text=t("btn_help", lang))],
            [KeyboardButton(text=maint_label)],
        ],
        resize_keyboard=True,
    )


def kb_buy_access(lang: str = "ru") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t("plan_starter", lang),  callback_data="sub_buy:starter")],
        [InlineKeyboardButton(text=t("plan_pro", lang),      callback_data="sub_buy:pro")],
        [InlineKeyboardButton(text=t("plan_business", lang), callback_data="sub_buy:business")],
        [InlineKeyboardButton(text=t("plan_lifetime", lang), callback_data="sub_buy:lifetime")],
    ])


def get_menu_for_user(user: User) -> ReplyKeyboardMarkup:
    lang = get_lang(user)
    if user.role == UserRole.SUPER_ADMIN:
        return kb_admin(lang)
    if has_access(user):
        return kb_paid_user(lang)
    return kb_free_user(lang)


def has_access(user: User) -> bool:
    if user.role == UserRole.SUPER_ADMIN:
        return True
    return user.subscription_plan != SubscriptionPlan.FREE


def _generate_referral_code(length: int = 8) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


@router.message(CommandStart())
async def cmd_start(message: Message, user: User, session: AsyncSession):
    subscription_service.downgrade_if_expired(user)

    # Обработка реферального deep link: /start ref_XXXXXXXX
    from aiogram.filters import CommandObject
    args = message.text.split(maxsplit=1)[1] if message.text and len(message.text.split()) > 1 else ""
    if args.startswith("ref_") and not user.referred_by_id:
        code = args[4:]
        ref_result = await session.execute(select(User).where(User.referral_code == code))
        referrer = ref_result.scalar_one_or_none()
        if referrer and referrer.id != user.id:
            user.referred_by_id = referrer.id
            await session.commit()

    import html as _html
    lang = get_lang(user)

    if user.role == UserRole.SUPER_ADMIN:
        await message.answer(
            t("welcome_admin", lang, name=_html.escape(user.full_name or "Admin")),
            reply_markup=kb_admin(lang),
        )
        return

    if has_access(user):
        limits = PLAN_LIMITS[user.subscription_plan]

        # Получаем проект чтобы проверить onboarding
        proj_result = await session.execute(select(Project).where(Project.user_id == user.id))
        project = proj_result.scalar_one_or_none()
        is_new = project and not project.telegram_channel_id

        if user.is_trial and not user.trial_welcomed:
            user.trial_welcomed = True
            await session.commit()
            days = subscription_service.days_left(user)
            days_str = t("trial_days", lang, days=days) if days is not None else "—"
            await message.answer(
                t("welcome_trial", lang, plan=limits["name"], days=days_str),
                reply_markup=kb_paid_user(lang),
            )
        elif user.is_trial:
            exp = t("expiry_prefix", lang, date=user.subscription_expires_at.strftime("%d.%m.%Y")) if user.subscription_expires_at else ""
            await message.answer(
                t("welcome_paid", lang, plan=limits["name"], exp=exp),
                reply_markup=kb_paid_user(lang),
            )

        # Показываем onboarding только новым пользователям без канала
        if is_new:
            if lang == "ru":
                onboarding = (
                    "👋 <b>С чего начать?</b>\n\n"
                    "1️⃣ <b>Добавь канал</b> — нажми <b>📢 Мои каналы</b> → добавь свой Telegram канал\n\n"
                    "2️⃣ <b>Добавь источник</b> — нажми <b>➕ Добавить источник</b> → вставь ссылку на RSS или Telegram канал\n\n"
                    "3️⃣ <b>Настрой AI</b> — в настройках источника выбери стиль переработки постов\n\n"
                    "4️⃣ <b>Модерируй</b> — в <b>📝 Очередь постов</b> одобряй или отклоняй посты перед публикацией\n\n"
                    "❓ Есть вопросы — <b>ℹ️ Помощь</b>"
                )
            else:
                onboarding = (
                    "👋 <b>How to get started?</b>\n\n"
                    "1️⃣ <b>Add a channel</b> — tap <b>📢 My Channels</b> → add your Telegram channel\n\n"
                    "2️⃣ <b>Add a source</b> — tap <b>➕ Add Source</b> → paste an RSS or Telegram channel link\n\n"
                    "3️⃣ <b>Configure AI</b> — in source settings choose the rewriting style\n\n"
                    "4️⃣ <b>Moderate</b> — in <b>📝 Post Queue</b> approve or reject posts before publishing\n\n"
                    "❓ Questions? — <b>ℹ️ Help</b>"
                )
            await message.answer(onboarding)
    else:
        balance = await wallet_service.get_balance(session, user)
        name = _html.escape(user.full_name or ("друг" if lang == "ru" else "friend"))
        await message.answer(
            t("welcome_free", lang, name=name, balance=f"{balance:.2f}"),
            reply_markup=kb_free_user(lang),
        )


@router.message(F.text.in_({"🔓 Купить доступ", "🔓 Buy Access"}))
async def show_buy_access(message: Message, user: User, session: AsyncSession):
    """Перенаправляем на страницу выбора плана через CryptoBot."""
    lang = get_lang(user)
    await message.answer(
        t("buy_access_header", lang),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=t("plan_starter", lang),  callback_data="sub_buy:starter")],
            [InlineKeyboardButton(text=t("plan_pro", lang),      callback_data="sub_buy:pro")],
            [InlineKeyboardButton(text=t("plan_business", lang), callback_data="sub_buy:business")],
            [InlineKeyboardButton(text=t("plan_lifetime", lang), callback_data="sub_buy:lifetime")],
        ]),
    )




def _build_help_text_and_kb(user: User) -> tuple[str, InlineKeyboardMarkup]:
    """Build bilingual help text and keyboard (with language toggle)."""
    lang = get_lang(user)
    support = f"🙋 @{settings.support_username}"
    features = t("help_features", lang)

    if user.role == UserRole.SUPER_ADMIN:
        text = t("help_admin", lang, features=features, support=support)
    elif has_access(user):
        text = t("help_paid", lang, features=features, support=support)
    else:
        text = t("help_free", lang, features=features, support=support)

    ru_mark = " ✓" if lang == "ru" else ""
    en_mark = " ✓" if lang == "en" else ""
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t("btn_support", lang), url=f"https://t.me/{settings.support_username}")],
        [
            InlineKeyboardButton(text=f"🇷🇺 Русский{ru_mark}", callback_data="lang:ru"),
            InlineKeyboardButton(text=f"🇬🇧 English{en_mark}", callback_data="lang:en"),
        ],
    ])
    return text, kb


@router.message(F.text.in_({"ℹ️ Помощь", "ℹ️ Help"}))
async def cmd_help(message: Message, user: User):
    from aiogram.types import LinkPreviewOptions
    text, kb = _build_help_text_and_kb(user)
    await message.answer(text, reply_markup=kb, link_preview_options=LinkPreviewOptions(is_disabled=True))


@router.callback_query(F.data.startswith("lang:"))
async def cb_set_lang(callback: CallbackQuery, session: AsyncSession, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    lang_code = callback.data.split(":")[1]
    if lang_code not in ("ru", "en"):
        await callback.answer()
        return
    user.language = lang_code
    await session.commit()

    from aiogram.types import LinkPreviewOptions
    text, kb = _build_help_text_and_kb(user)
    confirm = t("lang_set_ru" if lang_code == "ru" else "lang_set_en", lang_code)
    await callback.answer(confirm)
    # Update the help message inline keyboard
    try:
        await callback.message.edit_text(
            text, reply_markup=kb,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    except Exception:
        await callback.message.answer(
            text, reply_markup=kb,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    # Send updated reply keyboard so menu buttons switch to new language
    menu_kb = get_menu_for_user(user)
    lang = get_lang(user)
    await callback.message.answer(
        t("lang_set_ru" if lang == "ru" else "lang_set_en", lang),
        reply_markup=menu_kb,
    )