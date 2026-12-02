"""Content-бот: Инлайн-кнопки под постами.

Выделено из монолитного content.py (4000+ строк) без изменения логики.
Порядок регистрации хендлеров сохранён порядком импорта в __init__.py.
"""
from .base import *  # noqa: F401,F403 — общий router, состояния, хелперы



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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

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
