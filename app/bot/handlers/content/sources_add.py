"""Content-бот: Добавление источников контента (Telegram/RSS/Twitter) и выбор целевых каналов.

Выделено из монолитного content.py (4000+ строк) без изменения логики.
Порядок регистрации хендлеров сохранён порядком импорта в __init__.py.
"""
from .base import *  # noqa: F401,F403 — общий router, состояния, хелперы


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
