"""Content-бот: Ежедневный дайджест: включение, время, тип, каналы, футер.

Выделено из монолитного content.py (4000+ строк) без изменения логики.
Порядок регистрации хендлеров сохранён порядком импорта в __init__.py.
"""
from .base import *  # noqa: F401,F403 — общий router, состояния, хелперы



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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
