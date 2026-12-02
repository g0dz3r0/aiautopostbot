"""Content bot handlers — каналы, источники, очередь, аналитика."""
import logging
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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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


# Re-export всё (включая _подчёркнутые имена) для подмодулей: from .base import *
__all__ = [
    "logging",
    "asyncio",
    "_html",
    "F",
    "Router",
    "FSMContext",
    "State",
    "StatesGroup",
    "StateFilter",
    "CallbackQuery",
    "InlineKeyboardButton",
    "InlineKeyboardMarkup",
    "Message",
    "delete",
    "func",
    "select",
    "AsyncSession",
    "kb_moderation",
    "kb_ai_styles",
    "kb_approve_timing",
    "PostDraft",
    "PostStatus",
    "Project",
    "Source",
    "SourceStatus",
    "SourceType",
    "User",
    "UserRole",
    "SubscriptionPlan",
    "PLAN_LIMITS",
    "subscription_service",
    "get_lang",
    "t",
    "router",
    "json",
    "datetime",
    "timezone",
    "_project_local_now",
    "_next_slot",
    "_MENU_BUTTONS",
    "_QUEUE_BTNS",
    "_SOURCES_BTNS",
    "_ADD_SOURCE_BTNS",
    "_CHANNELS_BTNS",
    "_ANALYTICS_BTNS",
    "_PROFILE_BTNS",
    "_HELP_BTNS",
    "_BUY_BTNS",
    "_REVENUE_BTNS",
    "_BROADCAST_BTNS",
    "_USERS_BTNS",
    "_SETTINGS_BTNS",
    "_REFERRAL_BTNS",
    "_MAINT_BTNS",
    "cancel_any_fsm_on_menu",
    "_get_target_channels",
    "_set_target_channels",
    "_kb_channel_checkboxes",
    "AddSourceState",
    "EditFooterState",
    "EditButtonsState",
    "SettingsState",
    "DigestState",
    "AddChannelState",
    "AddPhotoState",
    "EditPostState",
    "AddPostButtonState",
    "SourceAIState",
    "WatermarkState",
    "PreviewState",
    "_has_access",
    "_no_access_msg",
    "_safe_edit",
]
