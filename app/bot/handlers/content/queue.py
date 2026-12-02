"""Content-бот: Очередь постов: модерация, approve/reject, медиа, предпросмотр, AI-рерайт.

Выделено из монолитного content.py (4000+ строк) без изменения логики.
Порядок регистрации хендлеров сохранён порядком импорта в __init__.py.
"""
from .base import *  # noqa: F401,F403 — общий router, состояния, хелперы
from .sources_add import _get_source_channels  # noqa: F401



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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
            except Exception as _e:
                logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
                        except Exception as _e:
                            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
                        except Exception as _e:
                            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
                        except Exception as _e:
                            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
                    except Exception as _e:
                        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
                    return
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

    # Если не удалось скачать — сохраняем URL как есть
    draft.custom_media = draft.media_url
    await session.commit()
    await callback.message.answer("✅ Оригинальное медиа будет добавлено к посту")
    try:
        await callback.message.edit_reply_markup(
            reply_markup=kb_moderation(draft_id, has_media=True)
        )
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
                except Exception as _e:
                    logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
    if draft.custom_buttons:
        try:
            _preview_btns += _pbj.loads(draft.custom_buttons)
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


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
