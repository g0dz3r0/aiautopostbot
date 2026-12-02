"""Content-бот: Управление каналами: добавление/удаление, подписи, вотермарки, кнопки каналов.

Выделено из монолитного content.py (4000+ строк) без изменения логики.
Порядок регистрации хендлеров сохранён порядком импорта в __init__.py.
"""
from .base import *  # noqa: F401,F403 — общий router, состояния, хелперы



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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

    buttons_map.pop(ch, None)
    project.channel_buttons = _j.dumps(buttons_map, ensure_ascii=False) if buttons_map else None
    await session.commit()
    await callback.answer("🗑 Все кнопки удалены")
    try:
        await callback.message.edit_reply_markup(reply_markup=_buttons_manage_kb(ch_idx, []))
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
