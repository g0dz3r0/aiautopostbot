"""Content-бот: Настройки проекта: расписание, блэклист, таймзона, квадратные фото.

Выделено из монолитного content.py (4000+ строк) без изменения логики.
Порядок регистрации хендлеров сохранён порядком импорта в __init__.py.
"""
from .base import *  # noqa: F401,F403 — общий router, состояния, хелперы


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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
    if project.keyword_blacklist:
        try:
            words = json.loads(project.keyword_blacklist)
            if lang == "ru":
                blacklist_text = f"{len(words)} слов(а)" if words else blacklist_text
            else:
                blacklist_text = f"{len(words)} word(s)" if words else blacklist_text
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


async def _is_digest_enabled(session: AsyncSession, project_id: int) -> bool:
    from app.db.models import DailyDigest
    r = await session.execute(
        select(DailyDigest).where(DailyDigest.project_id == project_id, DailyDigest.is_enabled == True)
    )
    return r.scalar_one_or_none() is not None
