"""Content-бот: Управление существующими источниками: пауза, удаление, AI-настройки, переназначение каналов.

Выделено из монолитного content.py (4000+ строк) без изменения логики.
Порядок регистрации хендлеров сохранён порядком импорта в __init__.py.
"""
from .base import *  # noqa: F401,F403 — общий router, состояния, хелперы
from .sources_add import _build_channel_kb, _get_project_channels, _get_source_channels  # noqa: F401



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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
