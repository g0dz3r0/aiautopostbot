"""Content bot handlers — каналы, источники, очередь, аналитика."""
import asyncio
import html as _html
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.filters import StateFilter
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import kb_moderation, kb_ai_styles, kb_approve_timing
from app.db.models import (
    PostDraft, PostStatus, Project, Source,
    SourceStatus, SourceType, User, UserRole, SubscriptionPlan,
)
from app.services.subscription_service import PLAN_LIMITS, subscription_service
from app.i18n import get_lang, t

router = Router()

import json
from datetime import datetime, timezone


def _project_local_now(project) -> datetime:
    """Возвращает текущее локальное время проекта с учётом timezone_name (pytz) или utc offset."""
    tz_name = getattr(project, "timezone_name", None) if project is not None else None
    if tz_name:
        try:
            import pytz as _pytz
            return datetime.now(_pytz.timezone(tz_name))
        except Exception:
            pass
    from datetime import timedelta as _td
    offset = getattr(project, "schedule_utc_offset", 3) if project is not None else 3
    return datetime.now(timezone.utc) + _td(hours=offset)


def _next_slot(schedule_json: str, utc_offset: int = 3, project=None) -> str | None:
    """Returns the next scheduled time slot (HH:MM) after local time + 2-minute buffer.
    Same-day if possible, else wraps to first slot of next day."""
    try:
        slots = json.loads(schedule_json)
        if not slots:
            return None
        if project is not None:
            local_now = _project_local_now(project)
        else:
            from datetime import timedelta as _td
            local_now = datetime.now(timezone.utc) + _td(hours=utc_offset)
        now_minutes = local_now.hour * 60 + local_now.minute + 2  # 2-минутный буфер
        parsed = sorted(slots, key=lambda s: int(s.split(":")[0]) * 60 + int(s.split(":")[1]))
        for slot in parsed:
            h, m = map(int, slot.split(":"))
            if h * 60 + m >= now_minutes:
                return slot
        return parsed[0]  # wrap around: first slot of next day
    except Exception:
        return None


# Все кнопки главного меню (RU + EN)
_MENU_BUTTONS = frozenset([
    "📝 Очередь постов", "📝 Post Queue",
    "📢 Мои каналы", "📢 My Channels",
    "📊 Аналитика", "📊 Analytics",
    "👤 Профиль", "👤 Profile",
    "ℹ️ Помощь", "ℹ️ Help",
    "📡 Мои источники", "📡 My Sources",
    "➕ Добавить источник", "➕ Add Source",
    "💰 Доход", "💰 Revenue",
    "📣 Рассылка", "📣 Broadcast",
    "👥 Пользователи", "👥 Users",
    "🔓 Купить доступ", "🔓 Buy Access",
    "⚙️ Настройки", "⚙️ Settings",
    "🔗 Рефералка", "🔗 Referral",
    "🔧 Тех. работы", "🔧 Выкл. тех. работы",
    "🔧 Maintenance", "🔧 Disable maintenance",
])

_QUEUE_BTNS = {"📝 Очередь постов", "📝 Post Queue"}
_SOURCES_BTNS = {"📡 Мои источники", "📡 My Sources"}
_ADD_SOURCE_BTNS = {"➕ Добавить источник", "➕ Add Source"}
_CHANNELS_BTNS = {"📢 Мои каналы", "📢 My Channels"}
_ANALYTICS_BTNS = {"📊 Аналитика", "📊 Analytics"}
_PROFILE_BTNS = {"👤 Профиль", "👤 Profile"}
_HELP_BTNS = {"ℹ️ Помощь", "ℹ️ Help"}
_BUY_BTNS = {"🔓 Купить доступ", "🔓 Buy Access"}
_REVENUE_BTNS = {"💰 Доход", "💰 Revenue"}
_BROADCAST_BTNS = {"📣 Рассылка", "📣 Broadcast"}
_USERS_BTNS = {"👥 Пользователи", "👥 Users"}
_SETTINGS_BTNS = {"⚙️ Настройки", "⚙️ Settings"}
_REFERRAL_BTNS = {"🔗 Рефералка", "🔗 Referral"}
_MAINT_BTNS = {"🔧 Тех. работы", "🔧 Выкл. тех. работы", "🔧 Maintenance", "🔧 Disable maintenance"}


@router.message(StateFilter("*"), F.text.in_(_MENU_BUTTONS))
async def cancel_any_fsm_on_menu(
    message: Message, state: FSMContext,
    session: AsyncSession, user: User, project: Project
):
    """Сбрасывает любое FSM-состояние при нажатии кнопки меню, затем выполняет нужный хендлер."""
    current = await state.get_state()
    if current is not None:
        await state.clear()

    txt = message.text
    if txt in _QUEUE_BTNS:
        await show_queue(message, session, user, project)
    elif txt in _SOURCES_BTNS:
        await show_my_sources(message, session, user, project)
    elif txt in _ADD_SOURCE_BTNS:
        await add_source_start(message, state, session, user, project)
    elif txt in _CHANNELS_BTNS:
        await show_channels(message, session, user, project)
    elif txt in _ANALYTICS_BTNS:
        await show_analytics(message, session, user, project)
    elif txt in _PROFILE_BTNS:
        from app.bot.handlers.subscription import show_profile
        await show_profile(message, user)
    elif txt in _HELP_BTNS:
        from app.bot.handlers.common import cmd_help
        await cmd_help(message, user)
    elif txt in _BUY_BTNS:
        from app.bot.handlers.common import show_buy_access
        await show_buy_access(message, user, session)
    elif txt in _REVENUE_BTNS:
        from app.bot.handlers.admin import show_revenue
        await show_revenue(message, session, user)
    elif txt in _BROADCAST_BTNS:
        from app.bot.handlers.admin import broadcast_start
        await broadcast_start(message, user, state)
    elif txt in _USERS_BTNS:
        from app.bot.handlers.admin import show_all_users
        await show_all_users(message, session, user)
    elif txt in _SETTINGS_BTNS:
        await show_settings(message, session, user, project)
    elif txt in _REFERRAL_BTNS:
        await show_referral(message, session, user)
    elif txt in _MAINT_BTNS:
        from app.bot.handlers.admin import toggle_maintenance
        await toggle_maintenance(message, user)

def _get_target_channels(source) -> list:
    """Получает список целевых каналов источника."""
    if not source.target_channels:
        return []
    try:
        result = json.loads(source.target_channels)
        return result if isinstance(result, list) else []
    except Exception:
        return []


def _set_target_channels(source, channels: list):
    """Сохраняет список целевых каналов в источник."""
    source.target_channels = json.dumps(channels) if channels else None


def _kb_channel_checkboxes(source_id: int, all_channels: list, selected: list, callback_prefix: str) -> "InlineKeyboardMarkup":
    """Клавиатура с чекбоксами для выбора каналов."""
    rows = []
    for ch in all_channels:
        is_selected = ch in selected
        mark = "✅" if is_selected else "☑️"
        rows.append([InlineKeyboardButton(
            text=f"{mark} {ch}",
            callback_data=f"{callback_prefix}:{source_id}:{ch}"
        )])
    # Кнопки подтверждения
    rows.append([
        InlineKeyboardButton(text="✅ Все каналы", callback_data=f"{callback_prefix}_all:{source_id}"),
        InlineKeyboardButton(text="💾 Сохранить", callback_data=f"{callback_prefix}_save:{source_id}"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


class AddSourceState(StatesGroup):
    waiting_link = State()
    waiting_target_channel = State()

class EditFooterState(StatesGroup):
    waiting_footer = State()  # ждём текст нового футера

class EditButtonsState(StatesGroup):
    waiting_button = State()  # ждём "Текст | URL" для новой кнопки

class SettingsState(StatesGroup):
    waiting_schedule = State()
    waiting_blacklist = State()
    waiting_timezone = State()


class DigestState(StatesGroup):
    waiting_time = State()
    waiting_footer = State()
    waiting_custom = State()


class AddChannelState(StatesGroup):
    waiting_channel = State()


class AddPhotoState(StatesGroup):
    waiting_photo = State()


class EditPostState(StatesGroup):
    waiting_text = State()


class AddPostButtonState(StatesGroup):
    waiting_text = State()
    waiting_url = State()


class SourceAIState(StatesGroup):
    waiting_prompt = State()   # ждём кастомный промпт


class WatermarkState(StatesGroup):
    waiting_text = State()     # ждём текст водяного знака


class PreviewState(StatesGroup):
    pass


def _has_access(user: User) -> bool:
    return user.role == UserRole.SUPER_ADMIN or user.subscription_plan != SubscriptionPlan.FREE


def _no_access_msg(lang: str = "ru") -> str:
    return t("no_access_msg", lang)


async def _safe_edit(message: Message, text: str, reply_markup=None) -> None:
    """Редактирует сообщение — работает и для текстовых, и для фото/видео сообщений."""
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except Exception:
        try:
            await message.edit_caption(caption=text, reply_markup=reply_markup)
        except Exception:
            await message.answer(text, reply_markup=reply_markup)


# ──────────────────────────────────────────────────────────────────────────────
# МОИ КАНАЛЫ
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text.in_({"📢 Мои каналы", "📢 My Channels"}))
async def show_channels(message: Message, session: AsyncSession, user: User, project: Project):
    lang = get_lang(user)
    if not _has_access(user):
        await message.answer(_no_access_msg(lang))
        return

    if user.role == UserRole.SUPER_ADMIN:
        limits = PLAN_LIMITS[SubscriptionPlan.BUSINESS]
    else:
        limits = PLAN_LIMITS[user.subscription_plan]
    max_ch = limits["max_channels"]

    import json
    channels = []
    if project.telegram_channel_id:
        try:
            channels = json.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    # Загружаем сохранённые футеры
    footers = {}
    if project.channel_footers:
        try:
            footers = json.loads(project.channel_footers)
        except Exception:
            pass

    if lang == "ru":
        text = f"📢 <b>Мои каналы</b> ({len(channels)}/{max_ch})\n\n"
        if channels:
            for i, ch in enumerate(channels, 1):
                has_footer = "✏️" if footers.get(ch) else "➕"
                text += f"{i}. <code>{ch}</code> {has_footer}\n"
            text += "\n⚠️ Бот должен быть администратором в каждом канале!"
        else:
            text += "Каналов пока нет.\n\nДобавь первый канал — бот будет публиковать туда посты."
    else:
        text = f"📢 <b>My Channels</b> ({len(channels)}/{max_ch})\n\n"
        if channels:
            for i, ch in enumerate(channels, 1):
                has_footer = "✏️" if footers.get(ch) else "➕"
                text += f"{i}. <code>{ch}</code> {has_footer}\n"
            text += "\n⚠️ The bot must be an administrator in each channel!"
        else:
            text += "No channels yet.\n\nAdd your first channel — the bot will post there."

    buttons = []
    if len(channels) < max_ch:
        buttons.append([InlineKeyboardButton(text=t("btn_add_channel", lang), callback_data="channel:add")])
    if channels:
        buttons.append([InlineKeyboardButton(text=t("btn_delete_channel", lang), callback_data="channel:delete")])
        buttons.append([InlineKeyboardButton(text=t("btn_configure_footers", lang), callback_data="channel:footers")])
        buttons.append([InlineKeyboardButton(text=t("btn_watermarks", lang), callback_data="channel:watermarks")])
        buttons.append([InlineKeyboardButton(text="🔘 Кнопки под постом", callback_data="channel:buttons")])

    kb = InlineKeyboardMarkup(inline_keyboard=buttons) if buttons else None
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "channel:add")
async def cb_add_channel(callback: CallbackQuery, state: FSMContext):
    assert isinstance(callback.message, Message)
    await callback.message.edit_text(
        "➕ <b>Добавить канал</b>\n\n"
        "Порядок действий:\n"
        "1️⃣ Сначала добавь бота как администратора в канал\n"
        "2️⃣ Дай ему право публикации сообщений\n"
        "3️⃣ Затем отправь username канала сюда\n\n"
        "Введи username канала:\n"
        "<code>@mychannel</code>\n\n"
        "/cancel для отмены."
    )
    await state.set_state(AddChannelState.waiting_channel)
    await callback.answer()


@router.message(AddChannelState.waiting_channel)
async def process_channel(message: Message, state: FSMContext, session: AsyncSession, user: User, project: Project):
    assert message.bot
    channel = message.text.strip() if message.text else ""

    # Отмена при нажатии на любую кнопку меню
    if channel == "/cancel" or channel in _MENU_BUTTONS:
        await state.clear()
        await message.answer("❌ Добавление канала отменено.")
        return

    import re as _re
    is_username = bool(_re.match(r"^@[A-Za-z0-9_]+$", channel))
    is_chat_id = bool(_re.match(r"^-100\d+$", channel))

    if not is_username and not is_chat_id:
        await message.answer(
            "❌ Неверный формат.\n\n"
            "Введи <code>@username</code> или числовой chat_id канала:\n"
            "/cancel для отмены."
        )
        return

    import json
    channels = []
    if project.telegram_channel_id:
        try:
            channels = json.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    if user.role == UserRole.SUPER_ADMIN:
        limits = PLAN_LIMITS[SubscriptionPlan.BUSINESS]
    else:
        limits = PLAN_LIMITS[user.subscription_plan]
    if len(channels) >= limits["max_channels"]:
        await message.answer(f"❌ Лимит каналов: {limits['max_channels']} для плана {limits['name']}.")
        await state.clear()
        return

    if channel in channels:
        await message.answer("⚠️ Этот канал уже добавлен.")
        await state.clear()
        return

    # Проверяем что бот является администратором канала
    try:
        bot_member = await message.bot.get_chat_member(chat_id=channel, user_id=(await message.bot.get_me()).id)
        is_admin = bot_member.status in ("administrator", "creator")
    except Exception as e:
        err = str(e).lower()
        if "chat not found" in err or "username not found" in err:
            await message.answer(
                f"❌ Канал <code>{channel}</code> не найден.\n\n"
                f"Проверь username — он должен быть публичным."
            )
        else:
            await message.answer(
                f"❌ Не могу проверить канал <code>{channel}</code>.\n\n"
                f"Убедись что:\n"
                f"1️⃣ Сначала добавь бота @{(await message.bot.get_me()).username} в канал\n"
                f"2️⃣ Назначь его администратором с правом публикации\n"
                f"3️⃣ Затем добавь канал сюда"
            )
        return

    if not is_admin:
        bot_info = await message.bot.get_me()
        await message.answer(
            f"❌ Бот не является администратором в <code>{channel}</code>.\n\n"
            f"Порядок действий:\n"
            f"1️⃣ Открой канал <code>{channel}</code>\n"
            f"2️⃣ Зайди в Управление каналом → Администраторы\n"
            f"3️⃣ Добавь @{bot_info.username} с правом публикации сообщений\n"
            f"4️⃣ Вернись и добавь канал снова"
        )
        return

    channels.append(channel)
    project.telegram_channel_id = json.dumps(channels)
    await session.commit()

    await message.answer(
        f"✅ Канал <b>{channel}</b> добавлен!\n\n"
        f"Теперь добавь источники — нажми ➕ <b>Добавить источник</b>"
    )
    await state.clear()


@router.callback_query(F.data == "channel:delete")
async def cb_delete_channel(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert isinstance(callback.message, Message)
    import json
    channels = []
    if project.telegram_channel_id:
        try:
            channels = json.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    if not channels:
        await callback.answer("Нет каналов для удаления", show_alert=True)
        return

    buttons = [
        [InlineKeyboardButton(text=f"🗑 {ch}", callback_data=f"del_ch:{i}")]
        for i, ch in enumerate(channels)
    ]
    await callback.message.edit_text(
        "Выбери канал для удаления:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons)
    )
    await callback.answer()


@router.callback_query(F.data.startswith("del_ch:"))
async def cb_confirm_delete_channel(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    import json
    idx = int(callback.data.split(":")[1])
    channels = []
    if project.telegram_channel_id:
        try:
            channels = json.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    if idx >= len(channels):
        await callback.answer("Канал не найден", show_alert=True)
        return

    removed = channels.pop(idx)
    project.telegram_channel_id = json.dumps(channels) if channels else None
    await session.commit()

    await callback.message.edit_text(f"✅ Канал <b>{removed}</b> удалён.")
    await callback.answer()


# ──────────────────────────────────────────────────────────────────────────────
# ФУТЕРЫ КАНАЛОВ
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data == "channel:footers")
async def cb_channel_footers(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert isinstance(callback.message, Message)
    import json
    channels = []
    if project.telegram_channel_id:
        try:
            channels = json.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    footers = {}
    if project.channel_footers:
        try:
            footers = json.loads(project.channel_footers)
        except Exception:
            pass

    if not channels:
        await callback.answer("Нет каналов", show_alert=True)
        return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"{'✏️' if footers.get(ch) else '➕'} {ch}",
            callback_data=f"edit_footer:{i}"
        )]
        for i, ch in enumerate(channels)
    ])
    await callback.answer()
    await callback.message.answer(
        "📝 <b>Футеры каналов</b>\n\n"
        "Выбери канал чтобы задать свой футер.\n\n"
        "<b>Переменные:</b>\n"
        "• <code>{source}</code> — название источника\n\n"
        "<b>Пример:</b>\n"
        "<code>⭐️ <a href=\"https://t.me/mychannel\">Мой канал</a> | 📌 Источник: {source}</code>",
        reply_markup=kb,
    )


@router.callback_query(F.data == "channel:watermarks")
async def cb_channel_watermarks(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert isinstance(callback.message, Message)
    import json as _j
    channels = []
    if project.telegram_channel_id:
        try:
            channels = _j.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    watermarks = {}
    if project.channel_watermarks:
        try:
            watermarks = _j.loads(project.channel_watermarks)
        except Exception:
            pass

    if not channels:
        await callback.answer("Нет каналов", show_alert=True)
        return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"{'🖼 ' if watermarks.get(ch) else '➕ '}{ch}: {watermarks.get(ch, 'нет')}",
            callback_data=f"edit_watermark:{i}"
        )]
        for i, ch in enumerate(channels)
    ])
    await callback.answer()
    await callback.message.answer(
        "🖼 <b>Водяные знаки на фото</b>\n\n"
        "Выбери канал чтобы задать текст водяного знака.\n"
        "Текст добавляется в правый нижний угол каждого фото.\n\n"
        "<i>Пример: @mychannel</i>",
        reply_markup=kb
    )


@router.callback_query(F.data.startswith("edit_watermark:"))
async def cb_edit_watermark(callback: CallbackQuery, state: FSMContext, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    import json as _j
    idx = int(callback.data.split(":")[1])
    channels = []
    if project.telegram_channel_id:
        try:
            channels = _j.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    if idx >= len(channels):
        await callback.answer("Канал не найден", show_alert=True)
        return

    ch = channels[idx]
    watermarks = {}
    if project.channel_watermarks:
        try:
            watermarks = _j.loads(project.channel_watermarks)
        except Exception:
            pass

    current_wm = watermarks.get(ch, "")
    current_text = f"\n<i>Текущий: <b>{current_wm}</b></i>" if current_wm else "\n<i>Сейчас не задан</i>"

    await state.update_data(watermark_channel=ch)
    await state.set_state(WatermarkState.waiting_text)
    await callback.answer()
    await callback.message.answer(
        f"🖼 <b>Водяной знак для {ch}</b>{current_text}\n\n"
        f"Введи текст (например <code>@mychannel</code>)\n"
        f"или <code>-</code> чтобы убрать.\n\n"
        f"/cancel для отмены."
    )


@router.message(WatermarkState.waiting_text, F.text)
async def process_watermark_text(message: Message, state: FSMContext, session: AsyncSession, project: Project):
    import json as _j
    text = message.text.strip() if message.text else ""
    if text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.")
        return
    if len(text) > 50:
        await message.answer("⚠️ Максимум 50 символов. Сократи или /cancel.")
        return

    data = await state.get_data()
    ch = data.get("watermark_channel", "")

    watermarks = {}
    if project.channel_watermarks:
        try:
            watermarks = _j.loads(project.channel_watermarks)
        except Exception:
            pass

    if text == "-":
        watermarks.pop(ch, None)
        project.channel_watermarks = _j.dumps(watermarks, ensure_ascii=False) if watermarks else None
        await session.commit()
        await state.clear()
        await message.answer(f"🗑 Водяной знак для <b>{ch}</b> убран.")
    else:
        watermarks[ch] = text
        project.channel_watermarks = _j.dumps(watermarks, ensure_ascii=False)
        await session.commit()
        await state.clear()
        await message.answer(
            f"✅ Водяной знак для <b>{ch}</b>: <b>{text}</b>\n\n"
            f"Будет добавляться на все фото при публикации в этот канал."
        )


@router.callback_query(F.data == "channel:buttons")
async def cb_channel_buttons(callback: CallbackQuery, project: Project):
    assert isinstance(callback.message, Message)
    import json as _j
    channels = []
    if project.telegram_channel_id:
        try:
            channels = _j.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    if not channels:
        await callback.answer("Нет каналов", show_alert=True)
        return

    buttons_map: dict = {}
    if project.channel_buttons:
        try:
            buttons_map = _j.loads(project.channel_buttons)
        except Exception:
            pass

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=f"{'🔘' if buttons_map.get(ch) else '➕'} {ch} ({len(buttons_map.get(ch, []))} кн.)",
            callback_data=f"edit_buttons:{i}"
        )]
        for i, ch in enumerate(channels)
    ])
    await callback.answer()
    await callback.message.answer(
        "🔘 <b>Кнопки под постом</b>\n\n"
        "Выбери канал чтобы настроить кнопки.\n"
        "Кнопки отображаются под каждым постом в канале.\n\n"
        "<b>Примеры кнопок:</b> Чат, Купить ⭐, Сайт, Реклама",
        reply_markup=kb,
    )


def _buttons_manage_kb(ch_idx: int, btns: list) -> InlineKeyboardMarkup:
    """Клавиатура управления кнопками канала."""
    rows = []
    for i, btn in enumerate(btns):
        label = f"❌ {btn.get('text', '?')}"
        rows.append([InlineKeyboardButton(text=label, callback_data=f"del_btn:{ch_idx}:{i}")])
    rows.append([InlineKeyboardButton(text="➕ Добавить кнопку", callback_data=f"add_btn:{ch_idx}")])
    if btns:
        rows.append([InlineKeyboardButton(text="🗑 Удалить все", callback_data=f"clear_btns:{ch_idx}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("edit_buttons:"))
async def cb_edit_buttons(callback: CallbackQuery, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    import json as _j
    idx = int(callback.data.split(":")[1])
    channels = []
    if project.telegram_channel_id:
        try:
            channels = _j.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    if idx >= len(channels):
        await callback.answer("Канал не найден", show_alert=True)
        return

    ch = channels[idx]
    buttons_map: dict = {}
    if project.channel_buttons:
        try:
            buttons_map = _j.loads(project.channel_buttons)
        except Exception:
            pass

    btns = buttons_map.get(ch, [])
    btns_text = ""
    if btns:
        btns_text = "\n\n<b>Текущие кнопки:</b>\n" + "\n".join(
            f"• {b.get('text','?')} → {b.get('url','?')}" for b in btns
        )
    else:
        btns_text = "\n\n<i>Кнопок пока нет</i>"

    await callback.answer()
    await callback.message.answer(
        f"🔘 <b>Кнопки для {_html.escape(ch)}</b>{btns_text}\n\n"
        f"Нажми ❌ на кнопку чтобы удалить её.\n"
        f"Нажми <b>➕ Добавить кнопку</b> чтобы добавить новую.",
        reply_markup=_buttons_manage_kb(idx, btns),
    )


@router.callback_query(F.data.startswith("add_btn:"))
async def cb_add_btn(callback: CallbackQuery, state: FSMContext, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    import json as _j
    idx = int(callback.data.split(":")[1])
    channels = []
    if project.telegram_channel_id:
        try:
            channels = _j.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    if idx >= len(channels):
        await callback.answer("Канал не найден", show_alert=True)
        return

    ch = channels[idx]
    await state.update_data(buttons_channel=ch, buttons_ch_idx=idx)
    await state.set_state(EditButtonsState.waiting_button)
    await callback.answer()
    await callback.message.answer(
        f"➕ <b>Новая кнопка для {_html.escape(ch)}</b>\n\n"
        f"Отправь в формате:\n"
        f"<code>Текст кнопки | https://ссылка</code>\n\n"
        f"<b>Примеры:</b>\n"
        f"<code>💬 Чат | https://t.me/mychat</code>\n"
        f"<code>⭐ Купить звёзды | https://t.me/stars</code>\n"
        f"<code>🌐 Наш сайт | https://example.com</code>\n\n"
        f"/cancel — отмена."
    )


@router.message(EditButtonsState.waiting_button, F.text)
async def process_button_text(message: Message, state: FSMContext, session: AsyncSession, project: Project):
    import json as _j
    text = (message.text or "").strip()
    if text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.")
        return

    if "|" not in text:
        await message.answer(
            "⚠️ Неверный формат. Используй:\n"
            "<code>Текст кнопки | https://ссылка</code>"
        )
        return

    parts = text.split("|", 1)
    btn_text = parts[0].strip()
    btn_url = parts[1].strip()

    if not btn_text:
        await message.answer("⚠️ Текст кнопки не может быть пустым.")
        return
    if not btn_url.startswith("http"):
        await message.answer("⚠️ Ссылка должна начинаться с http:// или https://")
        return
    if len(btn_text) > 64:
        await message.answer("⚠️ Текст кнопки слишком длинный (макс. 64 символа).")
        return

    data = await state.get_data()
    ch = data.get("buttons_channel", "")
    ch_idx = data.get("buttons_ch_idx", 0)

    buttons_map: dict = {}
    if project.channel_buttons:
        try:
            buttons_map = _j.loads(project.channel_buttons)
        except Exception:
            pass

    btns = buttons_map.get(ch, [])
    if len(btns) >= 8:
        await message.answer("⚠️ Максимум 8 кнопок на канал.")
        await state.clear()
        return

    btns.append({"text": btn_text, "url": btn_url})
    buttons_map[ch] = btns
    project.channel_buttons = _j.dumps(buttons_map, ensure_ascii=False)
    await session.commit()
    await state.clear()

    await message.answer(
        f"✅ Кнопка добавлена!\n\n"
        f"<b>{_html.escape(btn_text)}</b> → {_html.escape(btn_url)}\n\n"
        f"Теперь она будет появляться под каждым постом в <b>{_html.escape(ch)}</b>.",
        reply_markup=_buttons_manage_kb(ch_idx, btns),
    )


@router.callback_query(F.data.startswith("del_btn:"))
async def cb_del_btn(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    import json as _j
    parts = callback.data.split(":")
    ch_idx = int(parts[1])
    btn_idx = int(parts[2])

    channels = []
    if project.telegram_channel_id:
        try:
            channels = _j.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    if ch_idx >= len(channels):
        await callback.answer("Канал не найден", show_alert=True)
        return

    ch = channels[ch_idx]
    buttons_map: dict = {}
    if project.channel_buttons:
        try:
            buttons_map = _j.loads(project.channel_buttons)
        except Exception:
            pass

    btns = buttons_map.get(ch, [])
    if btn_idx < len(btns):
        removed = btns.pop(btn_idx)
        buttons_map[ch] = btns
        project.channel_buttons = _j.dumps(buttons_map, ensure_ascii=False) if any(buttons_map.values()) else None
        await session.commit()
        await callback.answer(f"❌ Кнопка '{removed.get('text','')}' удалена")
    else:
        await callback.answer("Кнопка не найдена", show_alert=True)
        return

    try:
        await callback.message.edit_reply_markup(reply_markup=_buttons_manage_kb(ch_idx, btns))
    except Exception:
        pass


@router.callback_query(F.data.startswith("clear_btns:"))
async def cb_clear_btns(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    import json as _j
    ch_idx = int(callback.data.split(":")[1])

    channels = []
    if project.telegram_channel_id:
        try:
            channels = _j.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    if ch_idx >= len(channels):
        await callback.answer("Канал не найден", show_alert=True)
        return

    ch = channels[ch_idx]
    buttons_map: dict = {}
    if project.channel_buttons:
        try:
            buttons_map = _j.loads(project.channel_buttons)
        except Exception:
            pass

    buttons_map.pop(ch, None)
    project.channel_buttons = _j.dumps(buttons_map, ensure_ascii=False) if buttons_map else None
    await session.commit()
    await callback.answer("🗑 Все кнопки удалены")
    try:
        await callback.message.edit_reply_markup(reply_markup=_buttons_manage_kb(ch_idx, []))
    except Exception:
        pass


@router.callback_query(F.data.startswith("edit_footer:"))
async def cb_edit_footer(callback: CallbackQuery, state: FSMContext, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    import json
    idx = int(callback.data.split(":")[1])
    channels = []
    if project.telegram_channel_id:
        try:
            channels = json.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    if idx >= len(channels):
        await callback.answer("Канал не найден", show_alert=True)
        return

    ch = channels[idx]
    footers = {}
    if project.channel_footers:
        try:
            footers = json.loads(project.channel_footers)
        except Exception:
            pass

    current = footers.get(ch, "")
    await state.update_data(footer_channel=ch)
    await state.set_state(EditFooterState.waiting_footer)
    await callback.answer()

    current_text = f"\n\n<b>Текущий футер:</b>\n{_html.escape(current)}" if current else ""
    await callback.message.answer(
        f"✏️ <b>Футер для {_html.escape(ch)}</b>{current_text}\n\n"
        f"Напиши любой текст — он будет добавляться в конце каждого поста.\n\n"
        f"<b>Переменная</b> <code>{{source}}</code> — заменяется на название источника.\n\n"
        f"Отправь <code>сброс</code> — вернёт стандартный футер.\n"
        f"/cancel — отмена.",
        parse_mode="HTML",
    )


@router.message(EditFooterState.waiting_footer)
async def process_footer_text(message: Message, state: FSMContext, session: AsyncSession, project: Project):
    import json
    text = (message.html_text or message.text or "").strip()
    text = text.replace('\u201c', '"').replace('\u201d', '"').replace('\u2018', "'").replace('\u2019', "'")

    if text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.")
        return

    data = await state.get_data()
    ch = data.get("footer_channel", "")

    footers = {}
    if project.channel_footers:
        try:
            footers = json.loads(project.channel_footers)
        except Exception:
            pass

    if text.lower() == "сброс":
        footers.pop(ch, None)
        project.channel_footers = json.dumps(footers) if footers else None
        await session.commit()
        await state.clear()
        await message.answer(f"✅ Футер для <b>{_html.escape(ch)}</b> сброшен на дефолтный.")
        return

    # Сохраняем новый футер
    footers[ch] = text
    project.channel_footers = json.dumps(footers)
    await session.commit()
    await state.clear()

    import re as _re2
    from app.services.publisher_service import sanitize_html
    preview = sanitize_html(text.replace('{source}', 'ИмяИсточника'))
    try:
        await message.answer(
            f"✅ Футер для <b>{_html.escape(ch)}</b> сохранён!\n\n"
            f"<b>Предпросмотр:</b>\n{preview}",
            parse_mode="HTML",
        )
    except Exception:
        plain_preview = _re2.sub(r'<[^>]+>', '', preview)
        await message.answer(
            f"✅ Футер для {ch} сохранён!\n\nПредпросмотр:\n{plain_preview}",
        )

@router.message(F.text.in_({"➕ Добавить источник", "➕ Add Source"}))
async def add_source_start(message: Message, state: FSMContext, session: AsyncSession, user: User, project: Project):
    lang = get_lang(user)
    if not _has_access(user):
        await message.answer(_no_access_msg(lang))
        return

    if not getattr(user, "groq_api_key", None) and user.role != UserRole.SUPER_ADMIN:
        await message.answer(
            "🔑 <b>Groq API ключ не привязан</b>\n\n"
            "Для добавления источников необходим Groq API ключ.\n"
            "Получи бесплатный ключ на <b>console.groq.com</b> и добавь его в 👤 Профиль → Groq API Key."
            if lang == "ru" else
            "🔑 <b>Groq API key not connected</b>\n\n"
            "A Groq API key is required to add sources.\n"
            "Get a free key at <b>console.groq.com</b> and add it in 👤 Profile → Groq API Key."
        )
        return

    can, msg = await subscription_service.check_source_limit(session, user, project.id)
    if not can:
        await message.answer(msg)
        return

    result = await session.execute(
        select(Source).where(Source.project_id == project.id).order_by(Source.created_at.desc())
    )
    sources = list(result.scalars().all())
    limits = PLAN_LIMITS[user.subscription_plan]

    text = f"➕ <b>Добавить источник</b>\n\nИсточников: {len(sources)}/{limits['max_sources']}\n"
    if sources:
        text += "\n<b>Текущие источники:</b>\n"
        emojis = {SourceStatus.ACTIVE: "✅", SourceStatus.PAUSED: "⏸", SourceStatus.ERROR: "❌"}
        for s in sources:
            text += f"{emojis.get(s.status, '•')} {s.name}\n"

    text += "\n\nОтправь ссылку на источник:\n• <code>@channel</code>\n• <code>https://t.me/channel</code>\n• <code>https://example.com/rss.xml</code>"

    await message.answer(text)
    await state.set_state(AddSourceState.waiting_link)


@router.message(AddSourceState.waiting_link)
async def process_source_link(message: Message, state: FSMContext, session: AsyncSession, user: User, project: Project):
    raw = message.text.strip() if message.text else ""

    # Отмена
    if raw == "/cancel" or raw in ["📝 Очередь постов", "📢 Мои каналы", "📊 Аналитика",
                                      "👤 Профиль", "ℹ️ Помощь", "📡 Мои источники",
                                      "➕ Добавить источник", "💰 Доход", "📣 Рассылка",
                                      "👥 Пользователи", "🔓 Купить доступ"]:
        await state.clear()
        await message.answer("❌ Добавление источника отменено.")
        return

    import re as _re

    def _classify(link: str):
        """Возвращает (stype, name) или None если невалидно."""
        link = link.strip()
        if not link:
            return None
        if _re.match(r"^(@[A-Za-z0-9_]+|https?://t\.me/[A-Za-z0-9_]+|t\.me/[A-Za-z0-9_]+)$", link):
            name = link.replace("https://t.me/", "").replace("http://t.me/", "").replace("t.me/", "").replace("@", "").split("/")[0]
            return (SourceType.TELEGRAM, name, link if link.startswith("http") else f"@{name}" if link.startswith("@") else link)
        if _re.match(r"^https?://\S+", link) and "t.me" not in link:
            return (SourceType.RSS, link[:50], link)
        return None

    # Разбиваем на отдельные строки/слова
    raw_items = [l.strip() for l in raw.replace(",", "\n").split("\n") if l.strip()]

    # Если одна строка — возможно несколько через пробел (все начинаются с @)
    if len(raw_items) == 1 and " " in raw_items[0]:
        parts = raw_items[0].split()
        if all(p.startswith("@") for p in parts):
            raw_items = parts

    # Классифицируем каждый
    valid = []
    invalid = []
    for item in raw_items:
        result = _classify(item)
        if result:
            valid.append(result)
        else:
            invalid.append(item)

    if not valid:
        await message.answer(
            "⚠️ Не похоже на ссылку.\n\n"
            "Отправь:\n• <code>@channel</code>\n• <code>https://t.me/channel</code>\n"
            "• <code>https://example.com/rss.xml</code>\n\n"
            "Можно несколько через перенос строки:\n"
            "<code>@channel1\n@channel2\n@channel3</code>\n\n"
            "Или /cancel для отмены."
        )
        return

    # Если один источник и multi-channel — показываем выбор канала
    import json as _json
    channels = []
    if project.telegram_channel_id:
        try:
            channels = _json.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]

    has_multi_channel = len(channels) > 1
    can_assign = user.subscription_plan in (SubscriptionPlan.PRO, SubscriptionPlan.BUSINESS)

    if len(valid) == 1 and has_multi_channel and can_assign:
        stype, name, link = valid[0]
        await state.update_data(source_link=link, source_name=name, source_type=stype.value, sel_channels=[])
        await state.set_state(AddSourceState.waiting_target_channel)
        kb = _build_channel_kb(channels, selected=[], source_id=0, prefix="new_src_ch")
        await message.answer(
            f"📡 Источник <b>{name}</b>\n\nВ какие каналы публиковать?\n"
            f"<i>Нажимай на каналы чтобы выбрать, потом 💾 Сохранить</i>",
            reply_markup=kb,
        )
        return

    # Проверяем лимиты
    limits = PLAN_LIMITS[SubscriptionPlan.BUSINESS if user.role == UserRole.SUPER_ADMIN else user.subscription_plan]
    max_s = limits["max_sources"]
    existing_count_result = await session.execute(
        select(func.count()).where(Source.project_id == project.id)
    )
    existing_count = existing_count_result.scalar() or 0
    available = max_s - existing_count if max_s < 9999 else len(valid)

    if available <= 0:
        await message.answer(f"⛔ Достигнут лимит источников ({max_s}). Удалите лишние или улучшите план.")
        await state.clear()
        return

    if len(valid) > available:
        await message.answer(f"⚠️ Можно добавить ещё {available} из {len(valid)}. Добавляю первые {available}.")
        valid = valid[:available]

    # Добавляем все источники
    added, skipped = 0, 0
    added_names = []
    source_ids_to_parse: list[int] = []
    from app.db.session import async_session_factory
    from app.services.parser_service import initial_parse_source

    for stype, name, link in valid:
        ex = await session.execute(
            select(Source).where(Source.project_id == project.id, Source.source_url == link)
        )
        if ex.scalar_one_or_none():
            skipped += 1
            continue

        target_ch = channels if len(channels) == 1 else []
        source = Source(
            project_id=project.id,
            name=name,
            source_url=link,
            source_type=stype,
            status=SourceStatus.ACTIVE,
            total_collected=0,
            target_channels=_json.dumps(target_ch) if target_ch else None,
        )
        session.add(source)
        await session.flush()
        added_names.append(name)
        source_ids_to_parse.append(source.id)
        added += 1

    await session.commit()
    await state.clear()

    # Запускаем парсинг после коммита — источники уже видны в БД
    for sid in source_ids_to_parse:
        async def _parse(s=sid):
            await initial_parse_source(s, async_session_factory)
        asyncio.create_task(_parse())

    skip_text = f", {skipped} уже были" if skipped else ""
    invalid_text = f"\n⚠️ Не распознаны: {', '.join(invalid)}" if invalid else ""
    names_text = "\n".join(f"✅ {n}" for n in added_names)

    await message.answer(
        f"{'✅ Добавлено' if added else '⚠️ Ничего не добавлено'}: <b>{added}</b> источников{skip_text}\n\n"
        f"{names_text}{invalid_text}\n\n"
        f"⏳ Парсинг запустится автоматически."
    )



# ──────────────────────────────────────────────────────────────────────────────
# ХЕЛПЕРЫ: КАНАЛЫ ИСТОЧНИКА
# ──────────────────────────────────────────────────────────────────────────────

async def _create_source_and_parse(message_or_cb, session, project, state, *, link, name, stype, target_channels):
    """Создаёт источник и запускает первичный парсинг."""
    from app.db.session import async_session_factory
    from app.services.parser_service import initial_parse_source

    channels_json = json.dumps(target_channels) if target_channels else None
    source = Source(
        project_id=project.id,
        name=name,
        source_url=link,
        source_type=stype,
        status=SourceStatus.ACTIVE,
        total_collected=0,
        target_channels=channels_json,
    )
    session.add(source)
    await session.flush()
    source_id = source.id
    await session.commit()
    await state.clear()

    ch_text = ", ".join(target_channels) if target_channels else "все каналы"
    send = message_or_cb.answer if hasattr(message_or_cb, 'answer') else message_or_cb.message.answer
    await send(
        f"✅ Источник <b>{name}</b> добавлен!\n"
        f"📢 Публикация: {ch_text}\n"
        f"⏳ Загружаю последние посты..."
    )

    try:
        count = await initial_parse_source(source_id, async_session_factory)
        if count:
            await send(f"📥 Загружено <b>{count}</b> постов → проверь 📝 Очередь постов")
        else:
            await send("ℹ️ Новых постов не найдено. Возможно канал закрытый или пустой.")
    except Exception as e:
        await send(f"⚠️ Не удалось загрузить посты: {e}")


def _build_channel_kb(all_channels: list, selected: list, source_id: int, prefix: str) -> InlineKeyboardMarkup:
    """Чекбоксы выбора каналов."""
    rows = []
    for ch in all_channels:
        mark = "✅" if ch in selected else "☑️"
        rows.append([InlineKeyboardButton(
            text=f"{mark} {ch}",
            callback_data=f"{prefix}:toggle:{source_id}:{ch}"
        )])
    rows.append([
        InlineKeyboardButton(text="📡 Все каналы", callback_data=f"{prefix}:all:{source_id}"),
        InlineKeyboardButton(text="💾 Сохранить", callback_data=f"{prefix}:save:{source_id}"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _get_project_channels(project) -> list:
    try:
        ch = json.loads(project.telegram_channel_id)
        if isinstance(ch, str):
            return [ch]
        return ch if isinstance(ch, list) else []
    except Exception:
        return [project.telegram_channel_id] if project.telegram_channel_id else []


def _get_source_channels(source) -> list:
    try:
        return json.loads(source.target_channels) if source.target_channels else []
    except Exception:
        return []


# ── Тоггл чекбокса при добавлении нового источника ──
@router.callback_query(F.data.startswith("new_src_ch:toggle:"))
async def cb_new_src_toggle(callback: CallbackQuery, state: FSMContext, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    _, _, _, ch = callback.data.split(":", 3)
    data = await state.get_data()
    sel = list(data.get("sel_channels", []))
    if ch in sel:
        sel.remove(ch)
    else:
        sel.append(ch)
    await state.update_data(sel_channels=sel)
    all_ch = _get_project_channels(project)
    await callback.message.edit_reply_markup(
        reply_markup=_build_channel_kb(all_ch, sel, source_id=0, prefix="new_src_ch")
    )
    await callback.answer()


# ── Выбрать все каналы ──
@router.callback_query(F.data.startswith("new_src_ch:all:"))
async def cb_new_src_all(callback: CallbackQuery, state: FSMContext, project: Project):
    assert isinstance(callback.message, Message)
    all_ch = _get_project_channels(project)
    await state.update_data(sel_channels=all_ch)
    await callback.message.edit_reply_markup(
        reply_markup=_build_channel_kb(all_ch, all_ch, source_id=0, prefix="new_src_ch")
    )
    await callback.answer("✅ Выбраны все каналы")


# ── Сохранить выбор и создать источник ──
@router.callback_query(F.data.startswith("new_src_ch:save:"))
async def cb_new_src_save(
    callback: CallbackQuery, state: FSMContext,
    session: AsyncSession, project: Project
):
    assert isinstance(callback.message, Message)
    data = await state.get_data()
    link = data.get("source_link", "")
    name = data.get("source_name", "")
    stype_str = data.get("source_type", "telegram")
    sel = data.get("sel_channels", [])

    if not link:
        await callback.answer("❌ Ошибка — повтори добавление", show_alert=True)
        await state.clear()
        return

    if not sel:
        await callback.answer("⚠️ Выбери хотя бы один канал", show_alert=True)
        return

    stype = SourceType(stype_str)
    await callback.message.edit_reply_markup(reply_markup=None)
    await _create_source_and_parse(
        callback, session, project, state,
        link=link, name=name, stype=stype, target_channels=sel,
    )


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
        except Exception:
            pass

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


# ──────────────────────────────────────────────────────────────────────────────
# ОЧЕРЕДЬ ПОСТОВ
# ──────────────────────────────────────────────────────────────────────────────

_QUEUE_PAGE_SIZE = 5


def _strip_footer_text(text: str) -> str:
    """Убирает футер из текста для отображения в очереди."""
    import re as _re
    clean = _re.sub(r'\n\n[⭐📌💬🔀].+$', '', text, flags=_re.DOTALL).strip()
    if clean != text.strip():
        return clean
    parts = text.strip().split('\n\n')
    if len(parts) > 1:
        return '\n\n'.join(parts[:-1]).strip()
    return text.strip()


def _normalize_display_text(text: str) -> str:
    """Нормализует текст для отображения: убирает vote-блоки и лишние переносы."""
    import re as _re2
    # Remove multi-line vote blocks: emoji-only line + "- option" line
    t = _re2.sub(
        r'(?m)^[ \t]*(?:[\U0001F000-\U0001FFFF\U0001F900-\U0001F9FF\U0001FA00-\U0001FAFF\u2600-\u27BF\u2300-\u23FF]|\u2764\uFE0F?)[ \t]*\n[ \t]*[-\u2013\u2014]\s*[^\n]*\n?',
        '', text
    )
    # Remove same-line vote options: emoji - option
    t = _re2.sub(
        r'(?m)^(?:[\U0001F000-\U0001FFFF]|[\u2600-\u27BF]|[\u2300-\u23FF]|\u2764\uFE0F?)\s*[-\u2013\u2014]\s*.{1,80}$\n?',
        '', t
    )
    # Word-by-word reveal: если большинство строк короткие — склеить в нормальный текст
    lines = [l for l in t.split("\n") if l.strip()]
    if len(lines) >= 5:
        short = sum(1 for l in lines if len(l.strip()) <= 20)
        if short / len(lines) >= 0.60:
            t = " ".join(l.strip() for l in t.split("\n") if l.strip())
    # Normalize single \n → space (preserve \n\n paragraph breaks)
    t = _re2.sub(r"(?<!\n)\n(?!\n)", " ", t)
    return _re2.sub(r" {2,}", " ", t).strip()


def _build_post_display(draft: "PostDraft", sources_map: dict) -> str:  # type: ignore[name-defined]
    """Формирует текст поста для отображения в очереди."""
    ai_text = draft.rewritten_text or ""
    orig_text = draft.original_text or ""

    header_parts = []
    src = sources_map.get(draft.source_id) if draft.source_id else None
    if src:
        header_parts.append(f"📡 Источник: <b>{_html.escape(src.name)}</b>")
        tch = _get_source_channels(src)
        if tch:
            header_parts.append(f"➡️ {', '.join(tch)}")
        else:
            header_parts.append("➡️ все каналы")
    header = "  ".join(header_parts) + "\n\n" if header_parts else ""

    ai_clean = _normalize_display_text(_strip_footer_text(ai_text)) if ai_text else ""
    orig_clean = _normalize_display_text(_strip_footer_text(orig_text)) if orig_text else ""

    if ai_clean and orig_clean and ai_clean != orig_clean:
        orig_preview = orig_clean[:400] + ("..." if len(orig_clean) > 400 else "")
        ai_preview = ai_clean[:1500] + ("..." if len(ai_clean) > 1500 else "")
        display_text = (
            f"{header}"
            f"📄 <b>Оригинал:</b>\n{orig_preview}\n\n"
            f"🤖 <b>AI версия:</b>\n{ai_preview}"
        )
    else:
        display_text = header + (ai_clean or orig_clean)[:3000]

    # Бейдж: только для видео/GIF (фото показывается как прикреплённая картинка).
    if draft.media_url and not draft.custom_media and draft.media_type in ("video", "animation", "gif"):
        display_text += "\n\n🎬 <i>Есть видео/GIF из источника</i>"

    # Strip malformed <a> tags (no href) — Telegram rejects them with parse error
    import re as _re_fix
    display_text = _re_fix.sub(r'<a(?!\s+href=)[^>]*>(.*?)</a>', r'\1', display_text, flags=_re_fix.DOTALL)

    return display_text


def _first_channel_watermark(project: Project) -> "str | None":
    """Возвращает watermark для первого канала проекта (если задан)."""
    if not project.channel_watermarks:
        return None
    try:
        data = json.loads(project.channel_watermarks)
    except Exception:
        return None
    channels: list = []
    if project.telegram_channel_id:
        try:
            parsed = json.loads(project.telegram_channel_id)
            if isinstance(parsed, str):
                channels = [parsed]
            elif isinstance(parsed, list):
                channels = parsed
        except Exception:
            channels = [project.telegram_channel_id]
    for ch in channels:
        wm = data.get(ch)
        if wm:
            return wm
    for v in data.values():
        if v:
            return v
    return None


async def _preview_photo_bytes(bot, media_src: str) -> "bytes | None":
    """Скачивает photo bytes: если это URL — через aiohttp, если file_id — через bot.get_file."""
    if not media_src:
        return None
    try:
        if media_src.startswith("http"):
            import aiohttp as _aiohttp
            async with _aiohttp.ClientSession() as http:
                async with http.get(
                    media_src, timeout=_aiohttp.ClientTimeout(total=15),
                    headers={"User-Agent": "Mozilla/5.0"},
                ) as resp:
                    if resp.status == 200:
                        return await resp.read()
            return None
        tg_file = await bot.get_file(media_src)
        if not tg_file.file_path:
            return None
        buf = await bot.download_file(tg_file.file_path)
        if buf is None:
            return None
        return buf.read()
    except Exception:
        return None


@router.message(F.text.in_({"📝 Очередь постов", "📝 Post Queue"}))
async def show_queue(message: Message, session: AsyncSession, user: User, project: Project):
    await _show_queue_page(message, session, user, project, page=0)


async def _show_queue_page(
    message: Message, session: AsyncSession, user: User, project: Project, page: int = 0
) -> None:
    if not _has_access(user):
        await message.answer(_no_access_msg(get_lang(user)))
        return

    # Общее количество постов в очереди
    total = await session.scalar(
        select(func.count(PostDraft.id)).where(
            PostDraft.project_id == project.id, PostDraft.status == PostStatus.PENDING_APPROVAL
        )
    ) or 0

    if total == 0:
        await message.answer(
            "📝 <b>Очередь пуста</b>\n\n"
            "Новые посты появятся здесь после того как бот спарсит их из источников."
        )
        return

    offset = page * _QUEUE_PAGE_SIZE
    result = await session.execute(
        select(PostDraft)
        .where(PostDraft.project_id == project.id, PostDraft.status == PostStatus.PENDING_APPROVAL)
        .order_by(PostDraft.created_at.asc())
        .offset(offset)
        .limit(_QUEUE_PAGE_SIZE)
    )
    drafts = list(result.scalars().all())

    if not drafts:
        await message.answer("📝 <b>Очередь пуста</b>\n\nВсе посты проверены.")
        return

    # Загружаем источники для всех постов одним запросом
    source_ids = [d.source_id for d in drafts if d.source_id]
    sources_map: dict = {}
    if source_ids:
        src_result = await session.execute(
            select(Source).where(Source.id.in_(source_ids))
        )
        for s in src_result.scalars().all():
            sources_map[s.id] = s

    start = offset + 1
    end = offset + len(drafts)
    if total > _QUEUE_PAGE_SIZE:
        header_msg = f"📝 Показано <b>{start}–{end}</b> из <b>{total}</b> постов на проверке"
    else:
        header_msg = f"📝 Постов на проверке: <b>{total}</b>"
    header_kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🗑 Удалить все посты", callback_data="queue_delete_all:confirm")
    ]])
    await message.answer(header_msg, reply_markup=header_kb)

    lang = get_lang(user)
    from app.services.publisher_service import sanitize_html as _sanitize_html
    preview_wm = _first_channel_watermark(project)
    for draft in drafts:
        display_text = _sanitize_html(_build_post_display(draft, sources_map))
        has_media = bool(draft.media_url or draft.custom_media)
        has_post_buttons = bool(draft.custom_buttons)
        kb = kb_moderation(draft.id, has_media=has_media, has_post_buttons=has_post_buttons, lang=lang)

        media_src = draft.custom_media or draft.media_url
        mtype = draft.media_type or "photo"
        if media_src:
            sent_ok = False
            try:
                if mtype == "photo":
                    from aiogram.types import BufferedInputFile
                    photo_bytes = await _preview_photo_bytes(message.bot, media_src)
                    if photo_bytes:
                        from app.services.image_service import process_image as _pi
                        processed = _pi(
                            photo_bytes,
                            watermark_text=preview_wm,
                            crop_bottom_percent=getattr(project, "photo_crop_bottom", 0) or 0,
                            auto_square=bool(getattr(project, "auto_square_photos", False)),
                        )
                        await message.answer_photo(
                            photo=BufferedInputFile(processed, filename="preview.jpg"),
                            caption=display_text[:1024], reply_markup=kb,
                        )
                        sent_ok = True
                    else:
                        await message.answer_photo(
                            photo=media_src, caption=display_text[:1024], reply_markup=kb,
                        )
                        sent_ok = True
                elif mtype == "video":
                    await message.answer_video(
                        video=media_src, caption=display_text[:1024], reply_markup=kb
                    )
                    sent_ok = True
                elif mtype in ("animation", "gif"):
                    await message.answer_animation(
                        animation=media_src, caption=display_text[:1024], reply_markup=kb
                    )
                    sent_ok = True
                else:
                    await message.answer_photo(
                        photo=media_src, caption=display_text[:1024], reply_markup=kb
                    )
                    sent_ok = True
            except Exception:
                pass
            if not sent_ok:
                try:
                    badge = "🎬 <i>Есть видео/GIF</i>" if mtype in ("video", "animation", "gif") else "🖼 <i>Есть фото</i>"
                    await message.answer(f"{display_text}\n\n{badge}", reply_markup=kb)
                except Exception:
                    from bs4 import BeautifulSoup as _BS2
                    plain = _BS2(display_text, "html.parser").get_text("\n", strip=True)
                    await message.answer(plain[:4096], reply_markup=kb, parse_mode=None)
        else:
            try:
                await message.answer(display_text, reply_markup=kb)
            except Exception:
                # HTML malformed — fallback to plain text
                from bs4 import BeautifulSoup as _BS
                plain = _BS(display_text, "html.parser").get_text("\n", strip=True)
                await message.answer(plain[:4096], reply_markup=kb, parse_mode=None)

    # Пагинация — кнопка «Ещё» после последнего поста если есть больше
    if end < total:
        remaining = total - end
        next_count = min(_QUEUE_PAGE_SIZE, remaining)
        next_kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(
                text=f"➡️ Ещё {next_count} (осталось {remaining})",
                callback_data=f"queue_page:{page + 1}",
            )
        ]])
        await message.answer(
            f"<i>Показано {start}–{end} из {total} постов.</i>",
            reply_markup=next_kb,
        )


@router.callback_query(F.data == "queue_delete_all:confirm")
async def cb_queue_delete_all_confirm(
    callback: CallbackQuery, session: AsyncSession, project: Project
):
    await callback.answer()
    total = await session.scalar(
        select(func.count(PostDraft.id)).where(
            PostDraft.project_id == project.id, PostDraft.status == PostStatus.PENDING_APPROVAL
        )
    ) or 0
    if total == 0:
        await callback.message.answer("📝 Очередь уже пуста.")
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=f"✅ Да, удалить все {total} постов", callback_data="queue_delete_all:do"),
        InlineKeyboardButton(text="❌ Отмена", callback_data="queue_delete_all:cancel"),
    ]])
    try:
        await callback.message.edit_text(
            f"⚠️ Удалить все <b>{total}</b> постов из очереди?\n\nЭто действие нельзя отменить.",
            reply_markup=kb,
            parse_mode="HTML",
        )
    except Exception:
        await callback.message.answer(
            f"⚠️ Удалить все <b>{total}</b> постов из очереди?\n\nЭто действие нельзя отменить.",
            reply_markup=kb,
            parse_mode="HTML",
        )


@router.callback_query(F.data == "queue_delete_all:do")
async def cb_queue_delete_all_do(
    callback: CallbackQuery, session: AsyncSession, project: Project, user: User
):
    await callback.answer()
    from sqlalchemy import update as _update
    result = await session.execute(
        _update(PostDraft)
        .where(PostDraft.project_id == project.id, PostDraft.status == PostStatus.PENDING_APPROVAL)
        .values(status=PostStatus.REJECTED)
    )
    await session.commit()
    deleted = result.rowcount
    from app.bot.handlers.common import get_menu_for_user
    menu_kb = get_menu_for_user(user)
    try:
        await callback.message.edit_text(
            f"🗑 Удалено <b>{deleted}</b> постов из очереди.",
            parse_mode="HTML",
        )
    except Exception:
        pass
    await callback.message.answer(
        "📝 Очередь очищена. Возвращаю в меню.",
        parse_mode="HTML",
        reply_markup=menu_kb,
    )


@router.callback_query(F.data == "queue_delete_all:cancel")
async def cb_queue_delete_all_cancel(callback: CallbackQuery):
    await callback.answer()
    try:
        await callback.message.edit_text("❌ Отмена. Посты не удалены.")
    except Exception:
        await callback.message.answer("❌ Отмена. Посты не удалены.")


@router.callback_query(F.data.startswith("queue_page:"))
async def cb_queue_page(
    callback: CallbackQuery, session: AsyncSession, user: User, project: Project
):
    assert callback.data
    assert isinstance(callback.message, Message)
    page = int(callback.data.split(":")[1])
    await callback.answer()
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await _show_queue_page(callback.message, session, user, project, page=page)


# ──────────────────────────────────────────────────────────────────────────────
# МОДЕРАЦИЯ
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("approve:"))
async def cb_approve(callback: CallbackQuery, session: AsyncSession, user: User, project: Project):
    assert callback.data
    assert callback.bot
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    can, msg = await subscription_service.check_post_limit(user)
    if not can:
        await callback.answer(msg, show_alert=True)
        return
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer(t("post_not_found", get_lang(user)), show_alert=True)
        return

    # If project has a schedule — ask the user which slot to use
    if project.post_schedule:
        try:
            slots = json.loads(project.post_schedule)
        except Exception:
            slots = []
        lang = get_lang(user)
        await callback.answer()
        await callback.message.answer(
            t("approve_choose_time", lang),
            reply_markup=kb_approve_timing(draft_id, slots, lang),
        )
        return

    # No schedule — publish immediately (original behaviour)
    draft.status = PostStatus.APPROVED
    draft.approved_by = user.telegram_id
    draft.approved_at = datetime.now(timezone.utc)
    await subscription_service.increment_post_usage(user)
    await session.commit()

    from app.services.publisher_service import publish_post
    ok = await publish_post(callback.bot, session, draft)
    lang = get_lang(user)
    if ok:
        channel = draft.published_to_channel or "канал"
        await _safe_edit(callback.message, t("approve_published_now", lang, channel=channel))
    else:
        await _safe_edit(callback.message, t("approve_no_channel", lang))
    await callback.answer(t("approve_answer", lang))


@router.callback_query(F.data.startswith("approve_now:"))
async def cb_approve_now(callback: CallbackQuery, session: AsyncSession, user: User, project: Project):
    """User chose to publish the post right now (ignoring schedule)."""
    assert callback.data
    assert callback.bot
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    can, msg = await subscription_service.check_post_limit(user)
    if not can:
        await callback.answer(msg, show_alert=True)
        return
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer(t("post_not_found", get_lang(user)), show_alert=True)
        return

    draft.status = PostStatus.APPROVED
    draft.approved_by = user.telegram_id
    draft.approved_at = datetime.now(timezone.utc)
    await subscription_service.increment_post_usage(user)
    await session.commit()

    from app.services.publisher_service import publish_post
    ok = await publish_post(callback.bot, session, draft)
    lang = get_lang(user)
    if ok:
        channel = draft.published_to_channel or "канал"
        await _safe_edit(callback.message, t("approve_published_now", lang, channel=channel))
    else:
        await _safe_edit(callback.message, t("approve_no_channel", lang))
    await callback.answer(t("approve_answer", lang))


@router.callback_query(F.data.startswith("approve_sched:"))
async def cb_approve_scheduled(callback: CallbackQuery, session: AsyncSession, user: User, project: Project):
    """User chose to publish the post at the next scheduled time slot."""
    assert callback.data
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    can, msg = await subscription_service.check_post_limit(user)
    if not can:
        await callback.answer(msg, show_alert=True)
        return
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer(t("post_not_found", get_lang(user)), show_alert=True)
        return

    draft.status = PostStatus.APPROVED
    draft.approved_by = user.telegram_id
    draft.approved_at = datetime.now(timezone.utc)
    await subscription_service.increment_post_usage(user)
    await session.commit()

    lang = get_lang(user)
    next_slot = _next_slot(project.post_schedule, getattr(project, "schedule_utc_offset", 3), project=project) if project.post_schedule else None
    slot_str = next_slot or "—"
    await _safe_edit(callback.message, t("approve_queued", lang, slot=slot_str))
    await callback.answer(t("approve_queued_answer", lang))


@router.callback_query(F.data.startswith("approve_slot:"))
async def cb_approve_slot(callback: CallbackQuery, session: AsyncSession, user: User, project: Project):
    """User chose a specific time slot to publish the post."""
    assert callback.data
    assert isinstance(callback.message, Message)
    parts = callback.data.split(":", 2)  # ["approve_slot", "42", "10:00"]
    draft_id = int(parts[1])
    slot = parts[2]  # "HH:MM"
    can, msg = await subscription_service.check_post_limit(user)
    if not can:
        await callback.answer(msg, show_alert=True)
        return
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer(t("post_not_found", get_lang(user)), show_alert=True)
        return

    draft.status = PostStatus.APPROVED
    draft.approved_by = user.telegram_id
    draft.approved_at = datetime.now(timezone.utc)
    draft.scheduled_for = slot
    await subscription_service.increment_post_usage(user)
    await session.commit()

    lang = get_lang(user)
    await _safe_edit(callback.message, t("approve_queued", lang, slot=slot))
    await callback.answer(t("approve_queued_answer", lang))


@router.callback_query(F.data.startswith("reject:"))
async def cb_reject(callback: CallbackQuery, session: AsyncSession, user: User, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer("Пост не найден", show_alert=True)
        return
    draft.status = PostStatus.REJECTED
    await session.commit()
    # Если сообщение содержит медиа — удаляем и отправляем новое текстовое
    if callback.message.photo or callback.message.video or callback.message.animation or callback.message.document:
        try:
            await callback.message.delete()
        except Exception:
            pass
        await callback.message.answer("❌ Пост отклонён")
    else:
        await _safe_edit(callback.message, "❌ Пост отклонён")
    await callback.answer()


@router.callback_query(F.data.startswith("add_photo:"))
async def cb_add_photo(callback: CallbackQuery, state: FSMContext, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    can, msg = await subscription_service.check_post_limit(user)
    if not can:
        await callback.answer(msg, show_alert=True)
        return
    draft_id = int(callback.data.split(":")[1])
    await state.update_data(draft_id=draft_id)
    await state.set_state(AddPhotoState.waiting_photo)
    await callback.message.answer("🖼 Отправь фото, GIF или видео для поста:")
    await callback.answer()


async def _save_media_and_reply(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    project: Project,
    file_id: str,
    media_type: str,
    user: "User | None" = None,
) -> None:
    """Общая логика сохранения медиа (фото/видео/GIF) после выбора пользователя."""
    data = await state.get_data()
    draft_id = data.get("draft_id")
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await message.answer("❌ Пост не найден")
        await state.clear()
        return

    draft.custom_media = file_id
    draft.media_type = media_type
    await session.commit()
    await state.clear()

    assert draft_id is not None
    _lang = get_lang(user) if user else "ru"
    kb = kb_moderation(draft_id, has_media=True, lang=_lang)
    ai_text = draft.rewritten_text or draft.original_text or ""
    caption = f"✅ Медиа обновлено!\n\n{ai_text}"[:1024]
    try:
        if media_type == "video":
            await message.answer_video(video=file_id, caption=caption, reply_markup=kb)
        elif media_type == "animation":
            await message.answer_animation(animation=file_id, caption=caption, reply_markup=kb)
        else:
            await message.answer_photo(photo=file_id, caption=caption, reply_markup=kb)
    except Exception:
        await message.answer(f"✅ Медиа сохранено для поста #{draft_id}", reply_markup=kb)


@router.message(AddPhotoState.waiting_photo, F.photo)
async def process_photo(message: Message, state: FSMContext, session: AsyncSession, user: User, project: Project):
    assert message.photo
    await _save_media_and_reply(
        message, state, session, project,
        file_id=message.photo[-1].file_id,
        media_type="photo",
        user=user,
    )


@router.message(AddPhotoState.waiting_photo, F.video)
async def process_video(message: Message, state: FSMContext, session: AsyncSession, user: User, project: Project):
    assert message.video
    await _save_media_and_reply(
        message, state, session, project,
        file_id=message.video.file_id,
        media_type="video",
        user=user,
    )


@router.message(AddPhotoState.waiting_photo, F.animation)
async def process_animation(message: Message, state: FSMContext, session: AsyncSession, user: User, project: Project):
    assert message.animation
    await _save_media_and_reply(
        message, state, session, project,
        file_id=message.animation.file_id,
        media_type="animation",
        user=user,
    )


@router.message(AddPhotoState.waiting_photo)
async def process_photo_wrong(message: Message, state: FSMContext):
    """Пользователь прислал не фото/видео/GIF."""
    if message.text and (message.text in _MENU_BUTTONS or message.text == "/cancel"):
        await state.clear()
        await message.answer("❌ Добавление медиа отменено.")
        return
    await message.answer("⚠️ Отправь фото, GIF или видео. Или /cancel для отмены.")


# ──────────────────────────────────────────────────────────────────────────────
# МЕДИА — ОРИГИНАЛ / УДАЛИТЬ
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("use_original_media:"))
async def cb_use_original_media(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft or not draft.media_url:
        await callback.answer("Медиа не найдено", show_alert=True)
        return

    await callback.answer("⏳ Загружаю медиа...")

    # Скачиваем медиа и отправляем боту чтобы получить постоянный file_id
    try:
        import aiohttp as _aiohttp
        from aiogram.types import BufferedInputFile
        async with _aiohttp.ClientSession() as http:
            async with http.get(draft.media_url, timeout=_aiohttp.ClientTimeout(total=20),
                                headers={"User-Agent": "Mozilla/5.0"}) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    mtype = draft.media_type or "photo"
                    kb = kb_moderation(draft_id, has_media=True)
                    sent = None
                    wm = _first_channel_watermark(project)
                    if mtype == "video":
                        from app.services.image_service import apply_watermark_to_video as _awv
                        try:
                            data = _awv(data, wm or "") if wm else data
                        except Exception:
                            pass
                        input_file = BufferedInputFile(data, filename="media.mp4")
                        sent = await callback.message.answer_video(
                            video=input_file,
                            caption="✅ Видео из источника (с водяным знаком)",
                            reply_markup=kb,
                        )
                        file_id = sent.video.file_id if sent and sent.video else None
                    elif mtype in ("animation", "gif"):
                        from app.services.image_service import process_gif as _pg
                        try:
                            data = _pg(data, watermark_text=wm) if wm else data
                        except Exception:
                            pass
                        input_file = BufferedInputFile(data, filename="media.gif")
                        sent = await callback.message.answer_animation(
                            animation=input_file,
                            caption="✅ GIF из источника (с водяным знаком)",
                            reply_markup=kb,
                        )
                        file_id = sent.animation.file_id if sent and sent.animation else None
                    else:
                        from app.services.image_service import process_image as _pi
                        try:
                            data = _pi(
                                data, watermark_text=wm,
                                crop_bottom_percent=getattr(project, "photo_crop_bottom", 0) or 0,
                                auto_square=bool(getattr(project, "auto_square_photos", False)),
                            )
                        except Exception:
                            pass
                        input_file = BufferedInputFile(data, filename="media.jpg")
                        sent = await callback.message.answer_photo(
                            photo=input_file,
                            caption="✅ Фото из источника (с водяным знаком)",
                            reply_markup=kb,
                        )
                        file_id = sent.photo[-1].file_id if sent and sent.photo else None
                    if file_id:
                        draft.custom_media = file_id
                        await session.commit()
                    try:
                        await callback.message.edit_reply_markup(reply_markup=None)
                    except Exception:
                        pass
                    return
    except Exception:
        pass

    # Если не удалось скачать — сохраняем URL как есть
    draft.custom_media = draft.media_url
    await session.commit()
    await callback.message.answer("✅ Оригинальное медиа будет добавлено к посту")
    try:
        await callback.message.edit_reply_markup(
            reply_markup=kb_moderation(draft_id, has_media=True)
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("remove_media:"))
async def cb_remove_media(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer("Пост не найден", show_alert=True)
        return
    draft.custom_media = None
    await session.commit()
    await callback.answer("🗑 Медиа удалено")
    try:
        await callback.message.edit_reply_markup(
            reply_markup=kb_moderation(draft_id, has_media=bool(draft.media_url))
        )
    except Exception:
        pass


# ──────────────────────────────────────────────────────────────────────────────
# РЕДАКТИРОВАНИЕ ПОСТА
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("edit:"))
async def cb_edit_post(callback: CallbackQuery, state: FSMContext):
    assert callback.data
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    await state.update_data(draft_id=draft_id)
    await state.set_state(EditPostState.waiting_text)
    await callback.message.answer(
        "✏️ Отправь новый текст поста\n\n"
        "<i>Футер с ссылками и источником добавится автоматически.</i>"
    )
    await callback.answer()


@router.message(EditPostState.waiting_text, F.text)
async def process_edit_text(message: Message, state: FSMContext, session: AsyncSession, project: Project, user: User):
    data = await state.get_data()
    draft_id = data.get("draft_id")

    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await message.answer("❌ Пост не найден")
        await state.clear()
        return

    # Добавляем футер к отредактированному тексту
    from app.services.parser_service import clean_post
    from app.db.models import Source
    source_name = ""
    if draft.source_id:
        src = await session.get(Source, draft.source_id)
        source_name = src.name if src else ""
    raw_text = message.html_text or message.text or ""
    draft.rewritten_text = clean_post(raw_text, source_name)
    await session.commit()

    assert draft_id is not None
    has_media = bool(draft.media_url or draft.custom_media)
    _lang = get_lang(user)
    await message.answer(
        "✅ Текст обновлён!\n\nПост ждёт в очереди — одобри его когда будет готов." if _lang == "ru" else "✅ Text updated!\n\nThe post is in the queue — approve it when ready.",
        reply_markup=kb_moderation(draft_id, has_media=has_media, lang=_lang)
    )
    await state.clear()


# ──────────────────────────────────────────────────────────────────────────────
# ПРЕДПРОСМОТР ПОСТА
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("preview:"))
async def cb_preview(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert callback.bot
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer("Пост не найден", show_alert=True)
        return

    await callback.answer()

    import json as _j
    import re as _re
    from aiogram.types import BufferedInputFile, LinkPreviewOptions
    from app.services.publisher_service import _download_media, sanitize_html
    from app.services.image_service import process_image

    # Определяем первый канал проекта (для footer и watermark)
    channels: list[str] = []
    if project.telegram_channel_id:
        try:
            channels = _j.loads(project.telegram_channel_id)
            if isinstance(channels, str):
                channels = [channels]
        except Exception:
            channels = [project.telegram_channel_id]
    first_channel = channels[0] if channels else None

    # Строим текст с footer (как в publisher)
    text = draft.rewritten_text or draft.original_text or ""
    footers: dict = {}
    if project.channel_footers:
        try:
            footers = _j.loads(project.channel_footers)
        except Exception:
            pass
    if first_channel and footers.get(first_channel):
        source_name = ""
        if draft.source_id:
            src = await session.get(Source, draft.source_id)
            source_name = src.name if src else ""
        base = text.strip()
        base_clean = _re.sub(r'\n\n[⭐📌💬].+$', '', base, flags=_re.DOTALL).strip()
        if base_clean == base.strip():
            parts_t = base_clean.split('\n\n')
            if len(parts_t) > 1:
                base_clean = '\n\n'.join(parts_t[:-1]).strip()
        channel_footer = footers[first_channel].replace("{source}", source_name)
        text = sanitize_html(f"{base_clean}\n\n{channel_footer}")
    else:
        # Strip old/leaked footer (source channel remnants + our stored footer),
        # then rebuild a clean HTML footer with clickable links
        base = _strip_footer_text(text).strip()
        _footer = (
            '\u2b50\ufe0f <a href="https://t.me/example_bot">Купить звёзды</a> | '
            '\U0001f4ac <a href="https://t.me/+XX3DnodYZp85YzEy">Чат</a>'
        )
        if draft.source_id:
            _fsrc = await session.get(Source, draft.source_id)
            _fsrc_name = _fsrc.name if _fsrc else ""
            if _fsrc_name:
                _footer += f"\n\U0001f4cc Источник: {_fsrc_name}"
        text = sanitize_html(f"{base}\n\n{_footer}")

    # Watermark канала
    channel_watermarks: dict = {}
    if project.channel_watermarks:
        try:
            channel_watermarks = _j.loads(project.channel_watermarks)
        except Exception:
            pass
    wm = channel_watermarks.get(first_channel) if first_channel else None

    # Загружаем и обрабатываем медиа (как в publisher)
    media_source = draft.custom_media or draft.media_url
    media_type = draft.media_type or "photo"
    media_input = None
    if media_source:
        if not media_source.startswith("http"):
            # file_id — для фото применяем watermark, для видео/анимации используем напрямую
            if media_type == "photo":
                raw_bytes = None
                try:
                    tg_file = await callback.bot.get_file(media_source)
                    if tg_file.file_path:
                        buf = await callback.bot.download_file(tg_file.file_path)
                        if buf is not None:
                            raw_bytes = buf.read()  # type: ignore[union-attr]
                except Exception:
                    pass
                if raw_bytes:
                    processed = process_image(
                        raw_bytes,
                        watermark_text=wm,
                        crop_bottom_percent=getattr(project, "photo_crop_bottom", 0) or 0,
                    )
                    media_input = BufferedInputFile(processed, filename="preview.jpg")
                else:
                    media_input = media_source  # fallback: без watermark
            else:
                # video/animation file_id — отправляем напрямую
                media_input = media_source
        else:
            # URL из источника — для фото скачиваем (watermark), для видео/анимации по URL напрямую
            if media_type == "photo":
                raw_bytes = await _download_media(media_source)
                if raw_bytes:
                    processed = process_image(
                        raw_bytes,
                        watermark_text=wm,
                        crop_bottom_percent=getattr(project, "photo_crop_bottom", 0) or 0,
                    )
                    media_input = BufferedInputFile(processed, filename="preview.jpg")
                else:
                    media_input = media_source  # fallback: по URL напрямую
            else:
                # video/animation по URL — не скачиваем (большой файл), Telegram сам подтянет
                media_input = media_source

    # Telegram лимит caption = 1024 символа; overflow шлём отдельным сообщением
    caption = text[:1024]
    overflow = text[1024:] if len(text) > 1024 else None

    # Кнопки поста (channel_buttons + custom_buttons)
    import json as _pbj
    from aiogram.types import InlineKeyboardButton as _IKB, InlineKeyboardMarkup as _IKM
    _preview_btns: list = []
    if project.channel_buttons:
        try:
            _ch_btns_map = _pbj.loads(project.channel_buttons)
            _preview_btns += _ch_btns_map.get(first_channel, []) if first_channel else []
        except Exception:
            pass
    if draft.custom_buttons:
        try:
            _preview_btns += _pbj.loads(draft.custom_buttons)
        except Exception:
            pass
    preview_markup = None
    if _preview_btns:
        _rows, _row = [], []
        for _b in _preview_btns:
            if isinstance(_b, dict) and _b.get("text") and _b.get("url"):
                _row.append(_IKB(text=_b["text"], url=_b["url"]))
                if len(_row) == 2:
                    _rows.append(_row); _row = []
        if _row:
            _rows.append(_row)
        if _rows:
            preview_markup = _IKM(inline_keyboard=_rows)

    if media_input:
        try:
            if media_type == "video":
                await callback.message.answer_video(
                    video=media_input, caption=caption, parse_mode="HTML", reply_markup=preview_markup
                )
            elif media_type == "animation":
                await callback.message.answer_animation(
                    animation=media_input, caption=caption, parse_mode="HTML", reply_markup=preview_markup
                )
            else:
                await callback.message.answer_photo(
                    photo=media_input, caption=caption, parse_mode="HTML", reply_markup=preview_markup
                )
            if overflow:
                await callback.message.answer(
                    overflow, parse_mode="HTML",
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
        except Exception:
            # Media failed — notify user and send text-only
            await callback.message.answer("⚠️ <i>Медиа не удалось загрузить, показан только текст.</i>", parse_mode="HTML")
            try:
                await callback.message.answer(
                    text, parse_mode="HTML",
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
            except Exception:
                import re as _re2
                plain = _re2.sub(r'<[^>]+>', '', text)
                await callback.message.answer(
                    plain,
                    link_preview_options=LinkPreviewOptions(is_disabled=True),
                )
    else:
        await callback.message.answer(
            text, parse_mode="HTML",
            link_preview_options=LinkPreviewOptions(is_disabled=True),
            reply_markup=preview_markup,
        )


# ──────────────────────────────────────────────────────────────────────────────
# ПЕРЕКЛЮЧЕНИЕ ОРИГИНАЛ / AI
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("toggle_original:"))
async def cb_toggle_original(callback: CallbackQuery, session: AsyncSession, project: Project, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    parts = callback.data.split(":")
    draft_id = int(parts[1])
    # state: '1' = сейчас показан оригинал, '0' = показана AI версия
    currently_showing_original = len(parts) > 2 and parts[2] == "1"

    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer("Пост не найден", show_alert=True)
        return

    orig = draft.original_text or ""
    ai = draft.rewritten_text or ""
    has_media = bool(draft.media_url or draft.custom_media)

    await callback.answer()

    _lang = get_lang(user)
    from app.services.publisher_service import sanitize_html as _sh
    if currently_showing_original:
        # Сейчас показан оригинал → переключаем на AI версию
        text = _sh(ai or orig)
        kb = kb_moderation(draft_id, has_media=has_media, show_original=False, lang=_lang)
    else:
        # Сейчас показана AI версия → переключаем на оригинал
        orig_label = "📄 <b>Оригинал:</b>" if _lang == "ru" else "📄 <b>Original:</b>"
        text = f"{orig_label}\n{_sh(orig[:3500])}"
        kb = kb_moderation(draft_id, has_media=has_media, show_original=True, lang=_lang)

    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except Exception:
        await callback.message.answer(text, reply_markup=kb)


# ──────────────────────────────────────────────────────────────────────────────
# AI СТИЛИ
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("ai_style:"))
async def cb_ai_style(callback: CallbackQuery, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    await callback.answer()
    try:
        await callback.message.edit_reply_markup(reply_markup=kb_ai_styles(draft_id, lang=get_lang(user)))
    except Exception:
        pass


@router.callback_query(F.data.startswith("style_back:"))
async def cb_style_back(callback: CallbackQuery, session: AsyncSession, project: Project, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    has_media = bool(draft.media_url or draft.custom_media) if draft else False
    await callback.answer()
    try:
        await callback.message.edit_reply_markup(reply_markup=kb_moderation(draft_id, has_media=has_media, lang=get_lang(user)))
    except Exception:
        pass


@router.callback_query(F.data.startswith("ai_regen:"))
async def cb_ai_regen(callback: CallbackQuery, session: AsyncSession, project: Project, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    parts = callback.data.split(":")
    draft_id = int(parts[1])
    style = parts[2] if len(parts) > 2 else "neutral"

    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer("Пост не найден", show_alert=True)
        return

    from app.services.ai_service import rewrite_post, STYLES
    from app.services.parser_service import clean_post

    style_name = STYLES.get(style, "Нейтральный")
    await callback.answer(f"⏳ Генерирую в стиле «{style_name}»...")

    orig = draft.original_text or ""
    new_text = await rewrite_post(orig, style=style, user_groq_key=user.groq_api_key if hasattr(user, "groq_api_key") else None)

    if not new_text:
        await callback.message.answer("❌ AI недоступен. Добавь Groq API ключ в Профиле или обратись к поддержке.")
        return

    # Добавляем футер
    source_name = None
    if draft.source_id:
        from sqlalchemy import func, select as sa_select
        src = await session.get(Source, draft.source_id)
        source_name = src.name if src else None

    final = clean_post(new_text, source_name or "")
    draft.rewritten_text = final
    await session.commit()

    has_media = bool(draft.media_url or draft.custom_media)
    orig_preview = orig[:400] + ("..." if len(orig) > 400 else "")
    ai_preview = final[:2000] + ("..." if len(final) > 2000 else "")

    new_msg = (
        f"🎨 <b>Стиль: {style_name}</b>\n\n"
        f"📄 <b>Оригинал:</b>\n<i>{orig_preview}</i>\n\n"
        f"🤖 <b>AI версия:</b>\n{ai_preview}"
    )

    _lang = get_lang(user)
    try:
        await callback.message.edit_text(new_msg, reply_markup=kb_moderation(draft_id, has_media=has_media, lang=_lang))
    except Exception:
        await callback.message.answer(new_msg, reply_markup=kb_moderation(draft_id, has_media=has_media, lang=_lang))


# ──────────────────────────────────────────────────────────────────────────────
# 📡 МОИ ИСТОЧНИКИ
# ──────────────────────────────────────────────────────────────────────────────

_SOURCES_PAGE_SIZE = 5


@router.message(F.text.in_({"📡 Мои источники", "📡 My Sources"}))
async def show_my_sources(message: Message, session: AsyncSession, user: User, project: Project):
    await _show_sources_page(message, session, user, project, page=0)


async def _show_sources_page(
    message: Message, session: AsyncSession, user: User, project: Project, page: int = 0
) -> None:
    lang = get_lang(user)
    if not _has_access(user):
        await message.answer(_no_access_msg(lang))
        return

    result = await session.execute(
        select(Source).where(Source.project_id == project.id).order_by(Source.created_at.desc())
    )
    sources = list(result.scalars().all())

    if not sources:
        await message.answer(
            "📡 <b>Источники не добавлены</b>\n\n"
            "Нажми ➕ <b>Добавить источник</b> чтобы начать парсинг."
        )
        return

    total = len(sources)
    limits = PLAN_LIMITS[user.subscription_plan]
    status_emoji = {SourceStatus.ACTIVE: "✅", SourceStatus.PAUSED: "⏸", SourceStatus.ERROR: "❌"}
    can_assign = user.subscription_plan in (SubscriptionPlan.PRO, SubscriptionPlan.BUSINESS)

    offset = page * _SOURCES_PAGE_SIZE
    page_sources = sources[offset: offset + _SOURCES_PAGE_SIZE]
    end = offset + len(page_sources)

    await message.answer(f"📡 <b>Источники ({total}/{limits['max_sources']}):</b>")

    for source in page_sources:
        emoji = status_emoji.get(source.status, "•")
        collected = source.total_collected or 0
        tch = _get_source_channels(source)
        channel_text = ", ".join(tch) if tch else "📡 все каналы"

        # Count pending posts from this source
        pending_count = await session.scalar(
            select(func.count(PostDraft.id)).where(
                PostDraft.source_id == source.id,
                PostDraft.status == PostStatus.PENDING_APPROVAL,
            )
        ) or 0

        buttons = []
        if can_assign:
            buttons.append([InlineKeyboardButton(
                text="🔀 Настроить каналы",
                callback_data=f"reassign_source:{source.id}"
            )])
        # Кнопка AI стиля — показываем текущий стиль/промпт
        ai_label = "🤖 AI стиль"
        if source.custom_prompt:
            ai_label = "🤖 AI: свой промпт ✏️"
        elif source.default_style:
            from app.services.ai_service import STYLES
            ai_label = f"🤖 AI: {STYLES.get(source.default_style, source.default_style)}"
        buttons.append([InlineKeyboardButton(
            text=ai_label,
            callback_data=f"source_ai:{source.id}"
        )])
        # Пауза / возобновление
        if source.status == SourceStatus.PAUSED:
            buttons.append([InlineKeyboardButton(
                text="▶️ Возобновить",
                callback_data=f"toggle_source:{source.id}",
            )])
        elif source.status == SourceStatus.ACTIVE:
            buttons.append([InlineKeyboardButton(
                text="⏸ Приостановить",
                callback_data=f"toggle_source:{source.id}",
            )])
        # Кнопка очистки очереди источника
        buttons.append([InlineKeyboardButton(
            text=f"🗑 Очередь ({pending_count})",
            callback_data=f"clear_src_queue:{source.id}"
        )])
        buttons.append([InlineKeyboardButton(
            text="🗑 Удалить источник",
            callback_data=f"del_source:{source.id}"
        )])

        import html as _html
        await message.answer(
            f"{emoji} <b>{_html.escape(source.name)}</b>\n"
            f"🔗 <code>{_html.escape(source.source_url)}</code>\n"
            f"📥 Собрано: {collected} постов\n"
            f"➡️ Публикация: {_html.escape(channel_text)}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )

    # Pagination buttons
    if total > _SOURCES_PAGE_SIZE:
        nav_buttons = []
        if page > 0:
            nav_buttons.append(InlineKeyboardButton(
                text="◀️ Назад", callback_data=f"sources_page:{page - 1}"
            ))
        if end < total:
            nav_buttons.append(InlineKeyboardButton(
                text=f"Вперёд ▶️ ({total - end} ещё)", callback_data=f"sources_page:{page + 1}"
            ))
        if nav_buttons:
            await message.answer(
                f"<i>Страница {page + 1} / {((total - 1) // _SOURCES_PAGE_SIZE) + 1}</i>",
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[nav_buttons]),
            )


@router.callback_query(F.data.startswith("sources_page:"))
async def cb_sources_page(
    callback: CallbackQuery, session: AsyncSession, user: User, project: Project
):
    await callback.answer()
    assert callback.data
    page = int(callback.data.split(":")[1])
    assert isinstance(callback.message, Message)
    await _show_sources_page(callback.message, session, user, project, page=page)


@router.callback_query(F.data.startswith("del_source:"))
async def cb_delete_source(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    source_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await callback.answer("Источник не найден", show_alert=True)
        return
    name = source.name
    await session.execute(delete(PostDraft).where(PostDraft.source_id == source_id))
    await session.delete(source)
    await session.commit()
    await callback.answer("🗑 Источник удалён", show_alert=True)
    try:
        await callback.message.edit_text(f"🗑 <b>{name}</b> — удалён")
    except Exception:
        pass


@router.callback_query(F.data.startswith("clear_src_queue:"))
async def cb_clear_src_queue(callback: CallbackQuery, session: AsyncSession, project: Project):
    await callback.answer()
    assert callback.data
    assert isinstance(callback.message, Message)
    source_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await callback.answer("Источник не найден", show_alert=True)
        return
    from sqlalchemy import update as _upd
    upd_result = await session.execute(
        _upd(PostDraft)
        .where(PostDraft.source_id == source_id, PostDraft.status == PostStatus.PENDING_APPROVAL)
        .values(status=PostStatus.REJECTED)
    )
    await session.commit()
    deleted = upd_result.rowcount
    await callback.answer(f"🗑 Удалено {deleted} постов из очереди", show_alert=True)
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass


@router.callback_query(F.data.startswith("toggle_source:"))
async def cb_toggle_source(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    source_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await callback.answer("Источник не найден", show_alert=True)
        return
    if source.status == SourceStatus.ACTIVE:
        source.status = SourceStatus.PAUSED
        action_msg = "⏸ Приостановлен"
    elif source.status == SourceStatus.PAUSED:
        source.status = SourceStatus.ACTIVE
        action_msg = "▶️ Возобновлён"
    else:
        await callback.answer("Нельзя изменить статус — источник в состоянии ошибки", show_alert=True)
        return
    await session.commit()
    import html as _html
    await callback.answer(f"{action_msg}: {source.name}", show_alert=True)
    try:
        await callback.message.edit_text(f"{action_msg}: <b>{_html.escape(source.name)}</b>")
    except Exception:
        pass


# ── AI стиль источника ──
@router.callback_query(F.data.startswith("source_ai:"))
async def cb_source_ai(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    source_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await callback.answer("Источник не найден", show_alert=True)
        return

    from app.services.ai_service import STYLES
    current = ""
    if source.custom_prompt:
        current = f"\n\n<i>Сейчас: свой промпт</i>\n<code>{source.custom_prompt[:100]}...</code>" if len(source.custom_prompt) > 100 else f"\n\n<i>Сейчас: свой промпт</i>\n<code>{source.custom_prompt}</code>"
    elif source.default_style:
        current = f"\n\n<i>Сейчас: {STYLES.get(source.default_style, source.default_style)}</i>"
    else:
        current = "\n\n<i>Сейчас: автоматически (новостной / перевод)</i>"

    # Клавиатура выбора стиля
    style_buttons = [
        [InlineKeyboardButton(text=f"{'✅ ' if source.default_style == k and not source.custom_prompt else ''}{v}",
                              callback_data=f"src_set_style:{source_id}:{k}")]
        for k, v in STYLES.items()
    ]
    style_buttons.append([InlineKeyboardButton(text="✏️ Свой промпт", callback_data=f"src_custom_prompt:{source_id}")])
    if source.custom_prompt or source.default_style:
        style_buttons.append([InlineKeyboardButton(text="🔄 Сбросить (авто)", callback_data=f"src_reset_ai:{source_id}")])

    import html as _html
    await callback.answer()
    await callback.message.answer(
        f"🤖 <b>AI стиль для {_html.escape(source.name)}</b>{current}\n\n"
        f"Выбери стандартный стиль или задай свой промпт:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=style_buttons)
    )


@router.callback_query(F.data.startswith("src_set_style:"))
async def cb_src_set_style(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    _, source_id, style = callback.data.split(":")
    result = await session.execute(
        select(Source).where(Source.id == int(source_id), Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await callback.answer("Источник не найден", show_alert=True)
        return
    from app.services.ai_service import STYLES
    source.default_style = style
    source.custom_prompt = None  # сбрасываем кастомный промпт
    await session.commit()
    await callback.answer(f"✅ Стиль: {STYLES.get(style, style)}", show_alert=True)
    try:
        await callback.message.edit_text(f"✅ <b>{source.name}</b> — стиль AI: <b>{STYLES.get(style, style)}</b>")
    except Exception:
        pass


@router.callback_query(F.data.startswith("src_custom_prompt:"))
async def cb_src_custom_prompt(callback: CallbackQuery, state: FSMContext, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    source_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await callback.answer("Источник не найден", show_alert=True)
        return
    await state.update_data(source_id=source_id)
    await state.set_state(SourceAIState.waiting_prompt)
    await callback.answer()
    current = f"\n\n<i>Текущий промпт:</i>\n<code>{source.custom_prompt}</code>" if source.custom_prompt else ""
    await callback.message.answer(
        f"✏️ <b>Свой промпт для {source.name}</b>{current}\n\n"
        f"Напиши инструкцию для AI — как обрабатывать посты из этого источника.\n\n"
        f"<i>Пример: «Перепиши в стиле крипто-аналитика. Используй технические термины. "
        f"Добавляй прогнозы цен. Структура: заголовок → анализ → вывод.»</i>\n\n"
        f"Или /cancel для отмены."
    )


@router.message(SourceAIState.waiting_prompt, F.text)
async def process_source_prompt(message: Message, state: FSMContext, session: AsyncSession, project: Project):
    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.")
        return
    # Проверяем что это не кнопка меню
    menu_buttons = ["📝 Очередь постов", "📢 Мои каналы", "📊 Аналитика",
                    "👤 Профиль", "ℹ️ Помощь", "📡 Мои источники", "➕ Добавить источник"]
    if message.text in menu_buttons:
        await state.clear()
        await message.answer("❌ Ввод промпта отменён.")
        return

    prompt = (message.text or "").strip()
    if len(prompt) < 10:
        await message.answer("⚠️ Промпт слишком короткий. Напиши подробнее или /cancel для отмены.")
        return
    if len(prompt) > 1000:
        await message.answer("⚠️ Промпт слишком длинный (максимум 1000 символов). Сократи или /cancel.")
        return

    data = await state.get_data()
    source_id = data.get("source_id")
    result = await session.execute(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await state.clear()
        await message.answer("❌ Источник не найден.")
        return

    source.custom_prompt = prompt
    source.default_style = None  # кастомный промпт перекрывает стиль
    await session.commit()
    await state.clear()
    await message.answer(
        f"✅ <b>Промпт сохранён для {source.name}</b>\n\n"
        f"<code>{prompt[:300]}</code>\n\n"
        f"AI будет использовать этот промпт при обработке новых постов."
    )


@router.callback_query(F.data.startswith("src_reset_ai:"))
async def cb_src_reset_ai(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    source_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await callback.answer("Источник не найден", show_alert=True)
        return
    source.custom_prompt = None
    source.default_style = None
    await session.commit()
    await callback.answer("🔄 AI стиль сброшен (авто)", show_alert=True)
    try:
        await callback.message.edit_text(f"🔄 <b>{source.name}</b> — AI стиль сброшен, будет определяться автоматически.")
    except Exception:
        pass


# ── Открыть чекбоксы для смены каналов существующего источника ──
@router.callback_query(F.data.startswith("reassign_source:"))
async def cb_reassign_source(
    callback: CallbackQuery, session: AsyncSession, project: Project, user: User
):
    assert callback.data
    assert isinstance(callback.message, Message)
    source_id = int(callback.data.split(":")[1])

    if user.subscription_plan not in (SubscriptionPlan.PRO, SubscriptionPlan.BUSINESS):
        await callback.answer("⛔ Доступно только на плане Про и Безлимит", show_alert=True)
        return

    result = await session.execute(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await callback.answer("Источник не найден", show_alert=True)
        return

    all_ch = _get_project_channels(project)
    if len(all_ch) <= 1:
        await callback.answer("У вас только один канал", show_alert=True)
        return

    sel = _get_source_channels(source)
    kb = _build_channel_kb(all_ch, sel, source_id, prefix="edit_src_ch")
    await callback.answer()
    await callback.message.answer(
        f"🔀 <b>{source.name}</b> — выбери каналы для публикации:\n"
        f"<i>Нажимай на каналы, потом 💾 Сохранить</i>",
        reply_markup=kb,
    )


# ── Тоггл чекбокса для существующего источника ──
@router.callback_query(F.data.startswith("edit_src_ch:toggle:"))
async def cb_edit_src_toggle(
    callback: CallbackQuery, session: AsyncSession, project: Project
):
    assert callback.data
    assert isinstance(callback.message, Message)
    parts = callback.data.split(":", 3)
    source_id = int(parts[2])
    ch = parts[3]

    result = await session.execute(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await callback.answer("Источник не найден", show_alert=True)
        return

    sel = _get_source_channels(source)
    if ch in sel:
        sel.remove(ch)
    else:
        sel.append(ch)

    source.target_channels = json.dumps(sel) if sel else None
    await session.commit()

    all_ch = _get_project_channels(project)
    await callback.message.edit_reply_markup(
        reply_markup=_build_channel_kb(all_ch, sel, source_id, prefix="edit_src_ch")
    )
    await callback.answer()


# ── Выбрать все каналы для существующего источника ──
@router.callback_query(F.data.startswith("edit_src_ch:all:"))
async def cb_edit_src_all(
    callback: CallbackQuery, session: AsyncSession, project: Project
):
    assert callback.data
    assert isinstance(callback.message, Message)
    source_id = int(callback.data.split(":")[2])
    result = await session.execute(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await callback.answer("Источник не найден", show_alert=True)
        return

    all_ch = _get_project_channels(project)
    source.target_channels = json.dumps(all_ch)
    await session.commit()

    await callback.message.edit_reply_markup(
        reply_markup=_build_channel_kb(all_ch, all_ch, source_id, prefix="edit_src_ch")
    )
    await callback.answer("✅ Выбраны все каналы")


# ── Сохранить выбор каналов для существующего источника ──
@router.callback_query(F.data.startswith("edit_src_ch:save:"))
async def cb_edit_src_save(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    source_id = int(callback.data.split(":")[2])
    result = await session.execute(
        select(Source).where(Source.id == source_id, Source.project_id == project.id)
    )
    source = result.scalar_one_or_none()
    if not source:
        await callback.answer("Источник не найден", show_alert=True)
        return

    sel = _get_source_channels(source)
    if not sel:
        await callback.answer("⚠️ Выбери хотя бы один канал", show_alert=True)
        return

    channel_text = ", ".join(sel)
    await callback.answer(f"✅ Сохранено", show_alert=True)
    try:
        await callback.message.edit_text(
            f"✅ <b>{source.name}</b> теперь публикует в:\n{channel_text}"
        )
    except Exception:
        pass

# ──────────────────────────────────────────────────────────────────────────────
# ⚙️ НАСТРОЙКИ (расписание + черный список)
# ──────────────────────────────────────────────────────────────────────────────

def _settings_kb(lang: str = "ru", auto_square: bool = False, digest_enabled: bool = False) -> InlineKeyboardMarkup:
    sq_icon = "✅" if auto_square else "⬜"
    dg_icon = "✅" if digest_enabled else "⬜"
    if lang == "ru":
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="⏰ Расписание публикаций", callback_data="settings:schedule")],
            [InlineKeyboardButton(text="🌍 Часовой пояс",          callback_data="settings:timezone")],
            [InlineKeyboardButton(text="🚫 Черный список слов",    callback_data="settings:blacklist")],
            [InlineKeyboardButton(text=f"📐 Квадратные фото {sq_icon}", callback_data="settings:square")],
            [InlineKeyboardButton(text=f"📊 Дайджест {dg_icon}", callback_data="settings:digest")],
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⏰ Publication schedule",  callback_data="settings:schedule")],
        [InlineKeyboardButton(text="🌍 Timezone",              callback_data="settings:timezone")],
        [InlineKeyboardButton(text="🚫 Keyword blacklist",     callback_data="settings:blacklist")],
        [InlineKeyboardButton(text=f"📐 Square photos {sq_icon}", callback_data="settings:square")],
        [InlineKeyboardButton(text=f"📊 Digest {dg_icon}", callback_data="settings:digest")],
    ])


@router.message(F.text.in_({"⚙️ Настройки", "⚙️ Settings"}))
async def show_settings(message: Message, session: AsyncSession, user: User, project: Project):
    lang = get_lang(user)
    if not _has_access(user):
        await message.answer(_no_access_msg(lang))
        return

    if lang == "ru":
        schedule_text = "выкл — публикую сразу"
        blacklist_text = "не задан"
    else:
        schedule_text = "off — publish immediately"
        blacklist_text = "not set"

    if project.post_schedule:
        try:
            slots = json.loads(project.post_schedule)
            utc_offset = getattr(project, "schedule_utc_offset", 3)
            tz_str = f"UTC+{utc_offset}" if utc_offset >= 0 else f"UTC{utc_offset}"
            schedule_text = ", ".join(slots) + f" ({tz_str})" if slots else schedule_text
        except Exception:
            pass
    if project.keyword_blacklist:
        try:
            words = json.loads(project.keyword_blacklist)
            if lang == "ru":
                blacklist_text = f"{len(words)} слов(а)" if words else blacklist_text
            else:
                blacklist_text = f"{len(words)} word(s)" if words else blacklist_text
        except Exception:
            pass

    utc_offset = getattr(project, "schedule_utc_offset", 3)
    tz_display = f"UTC+{utc_offset}" if utc_offset >= 0 else f"UTC{utc_offset}"

    if lang == "ru":
        await message.answer(
            "⚙️ <b>Настройки проекта</b>\n\n"
            "━━━━━━━━━━━━━━━\n"
            "⏰ <b>РАСПИСАНИЕ ПУБЛИКАЦИЙ</b>\n"
            "━━━━━━━━━━━━━━━\n"
            f"Сейчас: <b>{schedule_text}</b>\n"
            "Без расписания — посты публикуются сразу после одобрения.\n\n"
            "━━━━━━━━━━━━━━━\n"
            "🌍 <b>ЧАСОВОЙ ПОЯС</b>\n"
            "━━━━━━━━━━━━━━━\n"
            f"Сейчас: <b>{tz_display}</b>\n"
            "Расписание задаётся в этом часовом поясе.\n\n"
            "━━━━━━━━━━━━━━━\n"
            "🚫 <b>ЧЕРНЫЙ СПИСОК СЛОВ</b>\n"
            "━━━━━━━━━━━━━━━\n"
            f"Сейчас: <b>{blacklist_text}</b>\n"
            "Эти слова автоматически убираются из текста поста.\n\n"
            "Нажми кнопку для изменения:",
            reply_markup=_settings_kb(lang, auto_square=bool(getattr(project, "auto_square_photos", False)), digest_enabled=await _is_digest_enabled(session, project.id)),
        )
    else:
        await message.answer(
            "⚙️ <b>Project Settings</b>\n\n"
            "━━━━━━━━━━━━━━━\n"
            "⏰ <b>PUBLICATION SCHEDULE</b>\n"
            "━━━━━━━━━━━━━━━\n"
            f"Current: <b>{schedule_text}</b>\n"
            "Without schedule — posts are published immediately after approval.\n\n"
            "━━━━━━━━━━━━━━━\n"
            "🌍 <b>TIMEZONE</b>\n"
            "━━━━━━━━━━━━━━━\n"
            f"Current: <b>{tz_display}</b>\n"
            "Schedule times are set in this timezone.\n\n"
            "━━━━━━━━━━━━━━━\n"
            "🚫 <b>KEYWORD BLACKLIST</b>\n"
            "━━━━━━━━━━━━━━━\n"
            f"Current: <b>{blacklist_text}</b>\n"
            "These words are automatically removed from post text.\n\n"
            "Press a button to change:",
            reply_markup=_settings_kb(lang, auto_square=bool(getattr(project, "auto_square_photos", False)), digest_enabled=await _is_digest_enabled(session, project.id)),
        )


@router.callback_query(F.data == "settings:schedule")
async def cb_settings_schedule(callback: CallbackQuery, state: FSMContext, project: Project):
    assert isinstance(callback.message, Message)
    current = ""
    if project.post_schedule:
        try:
            slots = json.loads(project.post_schedule)
            current = ", ".join(slots)
        except Exception:
            pass

    await state.set_state(SettingsState.waiting_schedule)
    await callback.answer()
    await callback.message.answer(
        f"⏰ <b>Расписание публикаций</b>\n\n"
        f"Текущее: <b>{current or 'не задано (публикую всегда)'}</b>\n\n"
        f"Введи время публикаций через запятую (UTC):\n"
        f"<code>09:00, 14:00, 19:00</code>\n\n"
        f"Или напиши <b>off</b> чтобы отключить расписание.\n"
        f"/cancel для отмены."
    )


@router.message(SettingsState.waiting_schedule, F.text)
async def process_schedule(message: Message, state: FSMContext, session: AsyncSession, project: Project):
    text = (message.text or "").strip()
    if text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.")
        return
    if text.lower() == "off":
        project.post_schedule = None
        await session.commit()
        await state.clear()
        await message.answer("✅ Расписание отключено. Посты публикуются сразу после одобрения.")
        return

    import re as _re
    raw_slots = [s.strip() for s in text.replace(";", ",").split(",") if s.strip()]
    valid_slots = []
    for slot in raw_slots:
        if _re.match(r"^\d{1,2}:\d{2}$", slot):
            h, m = map(int, slot.split(":"))
            if 0 <= h <= 23 and 0 <= m <= 59:
                valid_slots.append(f"{h:02d}:{m:02d}")

    if not valid_slots:
        await message.answer("⚠️ Неверный формат. Пример: <code>09:00, 14:00, 19:00</code>")
        return

    project.post_schedule = json.dumps(valid_slots)
    await session.commit()
    await state.clear()
    await message.answer(
        f"✅ <b>Расписание сохранено:</b>\n"
        f"{', '.join(valid_slots)} UTC\n\n"
        f"Посты будут публиковаться только в эти временные слоты."
    )


@router.callback_query(F.data == "settings:blacklist")
async def cb_settings_blacklist(callback: CallbackQuery, state: FSMContext, project: Project):
    assert isinstance(callback.message, Message)
    current_words = []
    if project.keyword_blacklist:
        try:
            current_words = json.loads(project.keyword_blacklist)
        except Exception:
            pass

    current_text = ", ".join(current_words) if current_words else "не задан"
    await state.set_state(SettingsState.waiting_blacklist)
    await callback.answer()
    await callback.message.answer(
        f"🚫 <b>Черный список слов</b>\n\n"
        f"Текущий: <b>{current_text}</b>\n\n"
        f"Введи слова через запятую:\n"
        f"<code>казино, ставки, реклама</code>\n\n"
        f"Эти слова будут автоматически убираться из текста постов.\n"
        f"Напиши <b>off</b> чтобы очистить список.\n"
        f"/cancel для отмены."
    )


@router.message(SettingsState.waiting_blacklist, F.text)
async def process_blacklist(message: Message, state: FSMContext, session: AsyncSession, project: Project):
    text = (message.text or "").strip()
    if text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.")
        return
    if text.lower() == "off":
        project.keyword_blacklist = None
        await session.commit()
        await state.clear()
        await message.answer("✅ Черный список очищен.")
        return

    words = [w.strip().lower() for w in text.replace(";", ",").split(",") if w.strip()]
    if not words:
        await message.answer("⚠️ Введи хотя бы одно слово.")
        return
    if len(words) > 100:
        await message.answer("⚠️ Максимум 100 слов в черном списке.")
        return

    project.keyword_blacklist = json.dumps(words)
    await session.commit()
    await state.clear()
    await message.answer(
        f"✅ <b>Черный список сохранён:</b> {len(words)} слов(а)\n"
        f"<code>{', '.join(words[:20])}{'...' if len(words) > 20 else ''}</code>"
    )



@router.message(SettingsState.waiting_timezone, F.text)
async def process_timezone(message: Message, state: FSMContext, session: AsyncSession, project: Project):
    text = (message.text or "").strip().lstrip("+")
    if text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.")
        return
    try:
        offset = int(text)
        if offset < -12 or offset > 14:
            raise ValueError
    except ValueError:
        await message.answer("⚠️ Введи число от -12 до 14.")
        return
    project.schedule_utc_offset = offset
    project.timezone_name = None  # отключаем IANA если задан явный offset
    await session.commit()
    await state.clear()
    tz_str = f"UTC+{offset}" if offset >= 0 else f"UTC{offset}"
    await message.answer(f"✅ Часовой пояс сохранён: <b>{tz_str}</b>")


_TZ_NAMES = [
    "Europe/Moscow", "Europe/Kiev", "Europe/London", "Europe/Berlin",
    "America/New_York", "America/Los_Angeles",
    "Asia/Dubai", "Asia/Tashkent", "Asia/Almaty",
]


@router.callback_query(F.data == "settings:timezone")
async def cb_settings_timezone_menu(callback: CallbackQuery, project: Project):
    assert isinstance(callback.message, Message)
    await callback.answer()
    rows = []
    current = getattr(project, "timezone_name", None) or "—"
    for tz in _TZ_NAMES:
        mark = "✅ " if tz == current else ""
        rows.append([InlineKeyboardButton(text=f"{mark}{tz}", callback_data=f"tz_pick:{tz}")])
    rows.append([InlineKeyboardButton(text="🔢 Ввести UTC offset вручную", callback_data="tz_manual")])
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    await callback.message.answer(
        f"🌍 <b>Часовой пояс</b>\n\nСейчас: <b>{current}</b>\n\nВыбери из списка или задай UTC offset вручную:",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("tz_pick:"))
async def cb_tz_pick(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    tz = callback.data.split(":", 1)[1]
    try:
        import pytz
        pytz.timezone(tz)
    except Exception:
        await callback.answer("⚠️ Неизвестный часовой пояс", show_alert=True)
        return
    project.timezone_name = tz
    await session.commit()
    await callback.answer(f"✅ {tz}", show_alert=False)
    try:
        await callback.message.edit_text(f"✅ Часовой пояс сохранён: <b>{tz}</b>")
    except Exception:
        await callback.message.answer(f"✅ Часовой пояс сохранён: <b>{tz}</b>")


@router.callback_query(F.data == "tz_manual")
async def cb_tz_manual(callback: CallbackQuery, state: FSMContext, project: Project):
    assert isinstance(callback.message, Message)
    current = getattr(project, "schedule_utc_offset", 3)
    tz_str = f"UTC+{current}" if current >= 0 else f"UTC{current}"
    await state.set_state(SettingsState.waiting_timezone)
    await callback.answer()
    await callback.message.answer(
        f"🌍 <b>Часовой пояс (вручную)</b>\n\n"
        f"Сейчас: <b>{tz_str}</b>\n\n"
        f"Введи смещение от UTC:\n"
        f"<code>3</code> — Москва (UTC+3)\n"
        f"<code>2</code> — Киев (UTC+2)\n"
        f"<code>5</code> — Екатеринбург (UTC+5)\n"
        f"<code>0</code> — UTC\n\n"
        f"/cancel для отмены."
    )


@router.callback_query(F.data == "settings:square")
async def cb_settings_square(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert isinstance(callback.message, Message)
    project.auto_square_photos = not bool(getattr(project, "auto_square_photos", False))
    await session.commit()
    state_txt = "включена ✅" if project.auto_square_photos else "выключена ⬜"
    await callback.answer(f"Обрезка в квадрат {state_txt}", show_alert=False)
    try:
        await callback.message.edit_text(
            f"📐 <b>Квадратные фото</b>: {state_txt}\n\n"
            "При включении фото будет автоматически обрезано в квадрат 1080×1080 "
            "с тёмным баром и водяным знаком снизу."
        )
    except Exception:
        pass


async def _is_digest_enabled(session: AsyncSession, project_id: int) -> bool:
    from app.db.models import DailyDigest
    r = await session.execute(
        select(DailyDigest).where(DailyDigest.project_id == project_id, DailyDigest.is_enabled == True)
    )
    return r.scalar_one_or_none() is not None


# ──────────────────────────────────────────────────────────────────────────────
# 📊 ДАЙДЖЕСТ
# ──────────────────────────────────────────────────────────────────────────────

async def _get_or_create_digest(session: AsyncSession, project_id: int):
    from app.db.models import DailyDigest
    r = await session.execute(
        select(DailyDigest).where(DailyDigest.project_id == project_id)
    )
    d = r.scalar_one_or_none()
    if d is None:
        d = DailyDigest(project_id=project_id)
        session.add(d)
        await session.commit()
        await session.refresh(d)
    return d


def _digest_type_ru(t: str) -> str:
    return {"crypto": "📈 Крипто", "news": "📰 Новости", "custom": "✏️ Кастомный"}.get(t, t)


def _digest_targets_preview(raw, project: Project) -> str:
    try:
        if raw:
            v = json.loads(raw)
            if isinstance(v, list) and v:
                return ", ".join(v[:3]) + (f" +{len(v)-3}" if len(v) > 3 else "")
    except Exception:
        pass
    return "каналы проекта (по умолчанию)"


def _digest_menu_kb(digest) -> InlineKeyboardMarkup:
    toggle_icon = "✅" if digest.is_enabled else "⬜"
    rows = [
        [InlineKeyboardButton(text=f"{toggle_icon} Включено", callback_data="digest:toggle")],
        [InlineKeyboardButton(text=f"⏰ Время: {digest.post_time}", callback_data="digest:time")],
        [InlineKeyboardButton(text=f"🎨 Тип: {_digest_type_ru(digest.digest_type)}", callback_data="digest:type")],
        [InlineKeyboardButton(text="📣 Каналы для дайджеста", callback_data="digest:channels")],
        [InlineKeyboardButton(text="📝 Футер", callback_data="digest:footer")],
    ]
    if digest.digest_type == "custom":
        rows.append([InlineKeyboardButton(text="✏️ Кастомный шаблон", callback_data="digest:custom")])
    rows.append([InlineKeyboardButton(text="« Назад к настройкам", callback_data="digest:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _render_digest_menu(message: Message, project: Project, digest) -> None:
    targets = _digest_targets_preview(digest.target_channels, project)
    footer = digest.footer_text or "—"
    status = "✅ включён" if digest.is_enabled else "⬜ выключен"
    body = (
        f"📊 <b>Ежедневный дайджест</b>\n\n"
        f"Статус: <b>{status}</b>\n"
        f"Время (местное): <b>{digest.post_time}</b>\n"
        f"Тип: <b>{_digest_type_ru(digest.digest_type)}</b>\n"
        f"Каналы: <b>{targets}</b>\n"
        f"Футер: <b>{footer[:100]}</b>\n\n"
        f"Дайджест публикуется раз в сутки в заданное время по часовому поясу проекта."
    )
    kb = _digest_menu_kb(digest)
    try:
        await message.edit_text(body, reply_markup=kb)
    except Exception:
        await message.answer(body, reply_markup=kb)


@router.callback_query(F.data == "settings:digest")
async def cb_settings_digest(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert isinstance(callback.message, Message)
    digest = await _get_or_create_digest(session, project.id)
    await callback.answer()
    await _render_digest_menu(callback.message, project, digest)


@router.callback_query(F.data == "digest:toggle")
async def cb_digest_toggle(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert isinstance(callback.message, Message)
    digest = await _get_or_create_digest(session, project.id)
    digest.is_enabled = not digest.is_enabled
    await session.commit()
    await callback.answer("✅ Включено" if digest.is_enabled else "⬜ Выключено")
    await _render_digest_menu(callback.message, project, digest)


@router.callback_query(F.data == "digest:time")
async def cb_digest_time(callback: CallbackQuery, state: FSMContext, session: AsyncSession, project: Project):
    assert isinstance(callback.message, Message)
    digest = await _get_or_create_digest(session, project.id)
    await state.set_state(DigestState.waiting_time)
    await callback.answer()
    await callback.message.answer(
        f"⏰ <b>Время публикации дайджеста</b>\n\n"
        f"Сейчас: <b>{digest.post_time}</b>\n\n"
        f"Введи время в формате <code>HH:MM</code> (24h, по часовому поясу проекта):\n"
        f"<code>09:00</code>\n\n"
        f"/cancel для отмены."
    )


@router.message(DigestState.waiting_time, F.text)
async def process_digest_time(message: Message, state: FSMContext, session: AsyncSession, project: Project):
    text = (message.text or "").strip()
    if text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.")
        return
    import re as _re
    m = _re.match(r"^(\d{1,2}):(\d{2})$", text)
    if not m:
        await message.answer("⚠️ Неверный формат. Пример: <code>09:00</code>")
        return
    h, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= h <= 23 and 0 <= mm <= 59):
        await message.answer("⚠️ Неверное время.")
        return
    digest = await _get_or_create_digest(session, project.id)
    digest.post_time = f"{h:02d}:{mm:02d}"
    await session.commit()
    await state.clear()
    await message.answer(f"✅ Время сохранено: <b>{digest.post_time}</b>")


@router.callback_query(F.data == "digest:type")
async def cb_digest_type(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert isinstance(callback.message, Message)
    digest = await _get_or_create_digest(session, project.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"{'✅ ' if digest.digest_type=='crypto' else ''}📈 Крипто", callback_data="digest:type_set:crypto")],
        [InlineKeyboardButton(text=f"{'✅ ' if digest.digest_type=='news' else ''}📰 Новости (скоро)", callback_data="digest:type_set:news")],
        [InlineKeyboardButton(text=f"{'✅ ' if digest.digest_type=='custom' else ''}✏️ Кастомный", callback_data="digest:type_set:custom")],
        [InlineKeyboardButton(text="« Назад", callback_data="settings:digest")],
    ])
    await callback.answer()
    try:
        await callback.message.edit_text("🎨 <b>Выбери тип дайджеста:</b>", reply_markup=kb)
    except Exception:
        await callback.message.answer("🎨 <b>Выбери тип дайджеста:</b>", reply_markup=kb)


@router.callback_query(F.data.startswith("digest:type_set:"))
async def cb_digest_type_set(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data and isinstance(callback.message, Message)
    new_type = callback.data.split(":", 2)[2]
    if new_type not in ("crypto", "news", "custom"):
        await callback.answer("⚠️ Неизвестный тип", show_alert=True)
        return
    digest = await _get_or_create_digest(session, project.id)
    digest.digest_type = new_type
    await session.commit()
    await callback.answer(f"✅ {_digest_type_ru(new_type)}")
    await _render_digest_menu(callback.message, project, digest)


@router.callback_query(F.data == "digest:channels")
async def cb_digest_channels(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert isinstance(callback.message, Message)
    digest = await _get_or_create_digest(session, project.id)
    project_channels: list[str] = []
    if project.telegram_channel_id:
        try:
            v = json.loads(project.telegram_channel_id)
            project_channels = v if isinstance(v, list) else [v]
        except Exception:
            project_channels = [project.telegram_channel_id]
    selected: list[str] = []
    if digest.target_channels:
        try:
            v = json.loads(digest.target_channels)
            if isinstance(v, list):
                selected = [str(x) for x in v]
        except Exception:
            pass
    if not project_channels:
        await callback.answer("Сначала добавь каналы в проект", show_alert=True)
        return
    rows = []
    for ch in project_channels:
        mark = "✅ " if ch in selected else "⬜ "
        rows.append([InlineKeyboardButton(text=f"{mark}{ch}", callback_data=f"digest:ch_tog:{ch}")])
    rows.append([InlineKeyboardButton(text="🧹 Очистить (все каналы проекта)", callback_data="digest:ch_clear")])
    rows.append([InlineKeyboardButton(text="« Назад", callback_data="settings:digest")])
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    await callback.answer()
    try:
        await callback.message.edit_text(
            "📣 <b>Каналы для дайджеста</b>\n\nЕсли ничего не выбрано — дайджест пойдёт во все каналы проекта.",
            reply_markup=kb,
        )
    except Exception:
        await callback.message.answer(
            "📣 <b>Каналы для дайджеста</b>\n\nЕсли ничего не выбрано — дайджест пойдёт во все каналы проекта.",
            reply_markup=kb,
        )


@router.callback_query(F.data.startswith("digest:ch_tog:"))
async def cb_digest_ch_toggle(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data and isinstance(callback.message, Message)
    ch = callback.data.split(":", 2)[2]
    digest = await _get_or_create_digest(session, project.id)
    selected: list[str] = []
    if digest.target_channels:
        try:
            v = json.loads(digest.target_channels)
            if isinstance(v, list):
                selected = [str(x) for x in v]
        except Exception:
            pass
    if ch in selected:
        selected.remove(ch)
    else:
        selected.append(ch)
    digest.target_channels = json.dumps(selected) if selected else None
    await session.commit()
    await callback.answer("✅")
    # re-render channels picker
    await cb_digest_channels(callback, session, project)


@router.callback_query(F.data == "digest:ch_clear")
async def cb_digest_ch_clear(callback: CallbackQuery, session: AsyncSession, project: Project):
    digest = await _get_or_create_digest(session, project.id)
    digest.target_channels = None
    await session.commit()
    await callback.answer("🧹 Сброшено")
    await cb_digest_channels(callback, session, project)


@router.callback_query(F.data == "digest:footer")
async def cb_digest_footer(callback: CallbackQuery, state: FSMContext, session: AsyncSession, project: Project):
    assert isinstance(callback.message, Message)
    digest = await _get_or_create_digest(session, project.id)
    await state.set_state(DigestState.waiting_footer)
    await callback.answer()
    current = digest.footer_text or "—"
    await callback.message.answer(
        f"📝 <b>Футер дайджеста</b>\n\n"
        f"Сейчас: <b>{current[:200]}</b>\n\n"
        f"Введи текст футера (можно с HTML: <code>&lt;b&gt;</code>, <code>&lt;a href&gt;</code>).\n"
        f"Напиши <b>off</b> чтобы убрать.\n"
        f"/cancel для отмены."
    )


@router.message(DigestState.waiting_footer, F.text)
async def process_digest_footer(message: Message, state: FSMContext, session: AsyncSession, project: Project):
    text = (message.text or "").strip()
    if text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.")
        return
    digest = await _get_or_create_digest(session, project.id)
    if text.lower() == "off":
        digest.footer_text = None
        await session.commit()
        await state.clear()
        await message.answer("✅ Футер убран.")
        return
    digest.footer_text = text[:500]
    await session.commit()
    await state.clear()
    await message.answer("✅ Футер сохранён.")


@router.callback_query(F.data == "digest:custom")
async def cb_digest_custom(callback: CallbackQuery, state: FSMContext, session: AsyncSession, project: Project):
    assert isinstance(callback.message, Message)
    digest = await _get_or_create_digest(session, project.id)
    await state.set_state(DigestState.waiting_custom)
    await callback.answer()
    current = digest.custom_template or "—"
    await callback.message.answer(
        f"✏️ <b>Кастомный шаблон дайджеста</b>\n\n"
        f"Сейчас:\n<code>{current[:500]}</code>\n\n"
        f"Введи полный текст (HTML разрешён). Этот текст будет отправляться каждый день.\n"
        f"/cancel для отмены."
    )


@router.message(DigestState.waiting_custom, F.text)
async def process_digest_custom(message: Message, state: FSMContext, session: AsyncSession, project: Project):
    text = (message.text or "").strip()
    if text == "/cancel":
        await state.clear()
        await message.answer("❌ Отменено.")
        return
    if len(text) < 5:
        await message.answer("⚠️ Слишком короткий шаблон.")
        return
    digest = await _get_or_create_digest(session, project.id)
    digest.custom_template = text[:4000]
    await session.commit()
    await state.clear()
    await message.answer("✅ Шаблон сохранён.")


@router.callback_query(F.data == "digest:back")
async def cb_digest_back(callback: CallbackQuery):
    assert isinstance(callback.message, Message)
    await callback.answer()
    try:
        await callback.message.edit_text("⚙️ Вернись в меню настроек через «⚙️ Настройки».")
    except Exception:
        pass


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


# ──────────────────────────────────────────────────────────────────────────────
# КНОПКИ ПОСТА (per-post inline buttons)
# ──────────────────────────────────────────────────────────────────────────────

def _post_buttons_kb(draft_id: int, buttons: list) -> InlineKeyboardMarkup:
    """Клавиатура управления кнопками конкретного поста."""
    rows = []
    for i, btn in enumerate(buttons):
        rows.append([
            InlineKeyboardButton(
                text=f"❌ {btn.get('text', '?')} → {btn.get('url', '')[:30]}",
                callback_data=f"del_post_btn:{draft_id}:{i}",
            )
        ])
    rows.append([
        InlineKeyboardButton(text="➕ Добавить кнопку", callback_data=f"add_post_btn:{draft_id}"),
    ])
    if buttons:
        rows.append([
            InlineKeyboardButton(text="🗑 Очистить все", callback_data=f"clear_post_btns:{draft_id}"),
        ])
    rows.append([
        InlineKeyboardButton(text="◀️ Назад к посту", callback_data=f"back_to_post:{draft_id}"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("post_buttons:"))
async def cb_post_buttons(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer("Пост не найден", show_alert=True)
        return
    await callback.answer()

    import json as _j
    buttons: list = []
    if draft.custom_buttons:
        try:
            buttons = _j.loads(draft.custom_buttons)
        except Exception:
            pass

    if buttons:
        btns_text = "\n".join(f"  {i+1}. <b>{b.get('text','?')}</b> → {b.get('url','')}" for i, b in enumerate(buttons))
        msg = f"🔘 <b>Кнопки этого поста:</b>\n{btns_text}\n\nНажми ❌ на кнопку чтобы удалить её."
    else:
        msg = "🔘 <b>Кнопки этого поста</b>\n\nПока нет кнопок. Добавь первую!"

    try:
        await callback.message.edit_text(msg, reply_markup=_post_buttons_kb(draft_id, buttons), parse_mode="HTML")
    except Exception:
        await callback.message.answer(msg, reply_markup=_post_buttons_kb(draft_id, buttons), parse_mode="HTML")


@router.callback_query(F.data.startswith("back_to_post:"))
async def cb_back_to_post(callback: CallbackQuery, session: AsyncSession, project: Project, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer("Пост не найден", show_alert=True)
        return
    await callback.answer()
    has_media = bool(draft.media_url or draft.custom_media)
    has_post_buttons = bool(draft.custom_buttons)
    lang = get_lang(user)
    kb = kb_moderation(draft.id, has_media=has_media, has_post_buttons=has_post_buttons, lang=lang)
    try:
        await callback.message.edit_reply_markup(reply_markup=kb)
    except Exception:
        pass


@router.callback_query(F.data.startswith("del_post_btn:"))
async def cb_del_post_btn(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    parts = callback.data.split(":")
    draft_id = int(parts[1])
    btn_idx = int(parts[2])

    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer("Пост не найден", show_alert=True)
        return

    import json as _j
    buttons: list = []
    if draft.custom_buttons:
        try:
            buttons = _j.loads(draft.custom_buttons)
        except Exception:
            pass

    if 0 <= btn_idx < len(buttons):
        removed = buttons.pop(btn_idx)
        draft.custom_buttons = _j.dumps(buttons, ensure_ascii=False) if buttons else None
        await session.commit()
        await callback.answer(f"Кнопка «{removed.get('text','')}» удалена")
    else:
        await callback.answer("Кнопка не найдена")
        return

    if buttons:
        btns_text = "\n".join(f"  {i+1}. <b>{b.get('text','?')}</b> → {b.get('url','')}" for i, b in enumerate(buttons))
        msg = f"🔘 <b>Кнопки этого поста:</b>\n{btns_text}\n\nНажми ❌ на кнопку чтобы удалить её."
    else:
        msg = "🔘 <b>Кнопки этого поста</b>\n\nПока нет кнопок. Добавь первую!"

    assert isinstance(callback.message, Message)
    try:
        await callback.message.edit_text(msg, reply_markup=_post_buttons_kb(draft_id, buttons), parse_mode="HTML")
    except Exception:
        pass


@router.callback_query(F.data.startswith("clear_post_btns:"))
async def cb_clear_post_btns(callback: CallbackQuery, session: AsyncSession, project: Project):
    assert callback.data
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await callback.answer("Пост не найден", show_alert=True)
        return
    draft.custom_buttons = None
    await session.commit()
    await callback.answer("Все кнопки удалены")
    msg = "🔘 <b>Кнопки этого поста</b>\n\nПока нет кнопок. Добавь первую!"
    try:
        await callback.message.edit_text(msg, reply_markup=_post_buttons_kb(draft_id, []), parse_mode="HTML")
    except Exception:
        pass


@router.callback_query(F.data.startswith("add_post_btn:"))
async def cb_add_post_btn_start(callback: CallbackQuery, state: FSMContext):
    assert callback.data
    assert isinstance(callback.message, Message)
    draft_id = int(callback.data.split(":")[1])
    await callback.answer()
    await state.set_state(AddPostButtonState.waiting_text)
    await state.update_data(draft_id=draft_id)
    await callback.message.answer(
        "Введи <b>текст кнопки</b>:\n\n<i>Например: Купить, Подробнее, Отзывы</i>\n\n/cancel — отмена",
        parse_mode="HTML",
    )


@router.message(AddPostButtonState.waiting_text)
async def process_post_btn_text(message: Message, state: FSMContext):
    assert message.text
    if message.text.strip() == "/cancel":
        await state.clear()
        await message.answer("Отменено.")
        return
    text = message.text.strip()[:64]
    await state.update_data(btn_text=text)
    await state.set_state(AddPostButtonState.waiting_url)
    await message.answer(
        f"Текст: <b>{text}</b>\n\nТеперь введи <b>URL</b> для этой кнопки:\n\n<i>Например: https://t.me/yourchannel</i>\n\n/cancel — отмена",
        parse_mode="HTML",
    )


@router.message(AddPostButtonState.waiting_url)
async def process_post_btn_url(message: Message, state: FSMContext, session: AsyncSession, project: Project):
    assert message.text
    if message.text.strip() == "/cancel":
        await state.clear()
        await message.answer("Отменено.")
        return

    url = message.text.strip()
    if not url.startswith(("http://", "https://", "tg://")):
        await message.answer("URL должен начинаться с https:// или http:// или tg://\n\nПопробуй ещё раз или /cancel:")
        return

    data = await state.get_data()
    draft_id: int = data["draft_id"]
    btn_text: str = data["btn_text"]
    await state.clear()

    import json as _j
    result = await session.execute(
        select(PostDraft).where(PostDraft.id == draft_id, PostDraft.project_id == project.id)
    )
    draft = result.scalar_one_or_none()
    if not draft:
        await message.answer("Пост не найден.")
        return

    buttons: list = []
    if draft.custom_buttons:
        try:
            buttons = _j.loads(draft.custom_buttons)
        except Exception:
            pass

    if len(buttons) >= 8:
        await message.answer("Максимум 8 кнопок на пост.")
        return

    buttons.append({"text": btn_text, "url": url})
    draft.custom_buttons = _j.dumps(buttons, ensure_ascii=False)
    await session.commit()

    btns_text = "\n".join(f"  {i+1}. <b>{b.get('text','?')}</b> → {b.get('url','')}" for i, b in enumerate(buttons))
    await message.answer(
        f"✅ Кнопка добавлена!\n\n🔘 <b>Кнопки этого поста:</b>\n{btns_text}",
        reply_markup=_post_buttons_kb(draft_id, buttons),
        parse_mode="HTML",
    )
