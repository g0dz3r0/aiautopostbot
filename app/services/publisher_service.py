"""Publisher Service — публикация одобренных постов в Telegram каналы."""
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import aiohttp
from aiogram import Bot
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, LinkPreviewOptions
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import PostDraft, PostStatus, Project, SubscriptionPlan
from app.services.image_service import apply_watermark_to_video, process_gif, process_image

logger = logging.getLogger(__name__)


# Valid Telegram HTML tags — only these are kept as real tags; everything else is escaped
_VALID_TAG_RE = re.compile(
    r'</?(?:b|i|u|s|code|pre|em|strong|strike|del|ins|a|br|tg-spoiler|tg-emoji|blockquote)(?:\s[^>]*)?>',
    re.IGNORECASE,
)

_TG_TAGS = {'b', 'i', 'u', 's', 'code', 'pre', 'em', 'strong', 'strike', 'del', 'ins', 'a', 'tg-spoiler', 'blockquote'}


def _fix_telegram_html(text: str) -> str:
    """Исправляет типичные HTML-ошибки от AI перед отправкой в Telegram:
    - <a> без href или с невалидным href → убирает тег, оставляет текст
    - несовпадающие/незакрытые теги → выравнивает через стек
    """
    # Шаг 1: убираем <a> с невалидным href
    def _fix_a(m: re.Match) -> str:
        attrs, inner = m.group(1), m.group(2)
        href_m = re.search(r'href=["\']([^"\']*)["\']', attrs)
        if href_m and href_m.group(1).startswith(('http://', 'https://', 'tg://')):
            return m.group(0)
        return inner  # убираем <a>, оставляем текст ссылки
    text = re.sub(r'<a(\s[^>]*)>(.*?)</a>', _fix_a, text, flags=re.DOTALL | re.IGNORECASE)

    # Шаг 2: исправляем несовпадающие/незакрытые теги через стек
    tag_pattern = re.compile(
        r'(<(/)?' + r'(?:' + '|'.join(re.escape(t) for t in _TG_TAGS) + r')' + r'(\s[^>]*)?>)',
        re.IGNORECASE,
    )
    stack: list[str] = []
    result: list[str] = []
    pos = 0
    for m in tag_pattern.finditer(text):
        result.append(text[pos:m.start()])
        pos = m.end()
        full_tag = m.group(1)
        is_close = bool(m.group(2))
        # извлекаем имя тега
        tag_name = re.match(r'</?([a-z][a-z0-9-]*)', full_tag, re.IGNORECASE).group(1).lower()  # type: ignore[union-attr]
        if is_close:
            if stack and stack[-1] == tag_name:
                stack.pop()
                result.append(full_tag)
            elif tag_name in stack:
                # закрываем промежуточные теги в правильном порядке
                while stack and stack[-1] != tag_name:
                    result.append(f'</{stack.pop()}>')
                stack.pop()
                result.append(full_tag)
            # иначе — лишний закрывающий тег без открывающего, пропускаем
        else:
            stack.append(tag_name)
            result.append(full_tag)
    result.append(text[pos:])
    # закрываем незакрытые теги
    for tag in reversed(stack):
        result.append(f'</{tag}>')
    return ''.join(result)


def sanitize_html(text: str) -> str:
    """Escape bare &, < and > in text for Telegram HTML parse_mode,
    while preserving valid Telegram HTML tags (<b>, <i>, <a href=...>, etc.)."""
    # Step 0: fix malformed HTML (mismatched tags, invalid <a> href) before escaping
    text = _fix_telegram_html(text)
    # Step 0b: normalize smart/curly quotes to straight quotes (keyboards auto-correct these)
    text = text.replace('\u201c', '"').replace('\u201d', '"')
    text = text.replace('\u2018', "'").replace('\u2019', "'")
    # Step 1: escape bare & (not already a valid HTML entity)
    text = re.sub(r'&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)', '&amp;', text)
    # Step 2: escape < and > that are NOT part of valid Telegram HTML tags
    parts: list[str] = []
    pos = 0
    for m in _VALID_TAG_RE.finditer(text):
        chunk = text[pos:m.start()]
        parts.append(chunk.replace('<', '&lt;').replace('>', '&gt;'))
        parts.append(m.group())
        pos = m.end()
    tail = text[pos:]
    parts.append(tail.replace('<', '&lt;').replace('>', '&gt;'))
    return ''.join(parts)


def _project_local_now(utc_offset: int = 3, tz_name: Optional[str] = None) -> datetime:
    """Возвращает текущее локальное время: pytz.timezone(tz_name) если задан, иначе UTC+offset."""
    if tz_name:
        try:
            import pytz as _pytz
            return datetime.now(_pytz.timezone(tz_name))
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
    return datetime.now(timezone.utc) + timedelta(hours=utc_offset)


def _should_publish_now(
    schedule_json: Optional[str],
    utc_offset: int = 3,
    tz_name: Optional[str] = None,
) -> bool:
    """Возвращает True если сейчас подходящее время для публикации по расписанию.
    utc_offset/tz_name — часовой пояс проекта (pytz имеет приоритет).
    """
    if not schedule_json:
        return True  # нет расписания — публикуем всегда
    try:
        slots = json.loads(schedule_json)
        if not slots:
            return True
        local_now = _project_local_now(utc_offset, tz_name)
        now_minutes = local_now.hour * 60 + local_now.minute
        for slot in slots:
            h, m = map(int, slot.split(":"))
            slot_minutes = h * 60 + m
            # Окно 7 минут — чуть больше интервала планировщика (5 мин)
            diff = (now_minutes - slot_minutes) % (24 * 60)
            if diff < 7:
                return True
        return False
    except Exception:
        return True  # при ошибке парсинга — публикуем как обычно


def _get_channels(project: Project) -> list[str]:
    if not project.telegram_channel_id:
        return []
    try:
        channels = json.loads(project.telegram_channel_id)
        if isinstance(channels, str):
            return [channels]
        return channels if isinstance(channels, list) else []
    except Exception:
        return [project.telegram_channel_id]


async def _download_media(url: str) -> bytes | None:
    """Скачивает медиа по URL. Возвращает bytes или None."""
    try:
        async with aiohttp.ClientSession() as http:
            async with http.get(
                url,
                timeout=aiohttp.ClientTimeout(total=20),
                headers={"User-Agent": "Mozilla/5.0"},
            ) as resp:
                if resp.status == 200:
                    return await resp.read()
                logger.warning(f"Media download {resp.status}: {url[:80]}")
    except Exception as e:
        logger.error(f"Media download failed: {e}")
    return None


async def publish_post(bot: Bot, session: AsyncSession, draft: PostDraft) -> bool:
    """Публикует один пост во все каналы проекта (или в target_channel источника)."""
    result = await session.execute(
        select(Project).where(Project.id == draft.project_id)
    )
    project = result.scalar_one_or_none()
    if not project:
        return False

    # Если у источника заданы target_channels — публикуем только туда
    # Иначе — во все каналы проекта
    if draft.source_id:
        from app.db.models import Source
        import json as _j
        source = await session.get(Source, draft.source_id)
        if source and source.target_channels:
            try:
                tch = _j.loads(source.target_channels)
                channels = tch if isinstance(tch, list) and tch else _get_channels(project)
            except Exception:
                channels = _get_channels(project)
        else:
            channels = _get_channels(project)
    else:
        channels = _get_channels(project)

    if not channels:
        logger.warning(f"No channels for project {project.id}")
        return False

    text = draft.rewritten_text or draft.original_text or ""
    if not text:
        return False

    # Загружаем футеры каналов проекта
    import json as _j
    footers = {}
    if project.channel_footers:
        try:
            footers = _j.loads(project.channel_footers)
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

    # Определяем источник медиа
    media_source = draft.custom_media or draft.media_url
    media_type = draft.media_type or "photo"

    # Скачиваем медиа один раз; watermark применяем per-channel внутри цикла
    raw_media_bytes = None
    media_file_id = None
    if media_source:
        if media_source.startswith("http"):
            raw_media_bytes = await _download_media(media_source)
            if not raw_media_bytes:
                logger.warning(f"Could not download media, sending text only")
        else:
            # file_id — скачиваем через Telegram API чтобы применить watermark (photo/video/gif)
            if media_type in ("photo", "video", "animation", "gif"):
                try:
                    tg_file = await bot.get_file(media_source)
                    if tg_file.file_path:
                        buf = await bot.download_file(tg_file.file_path)
                        if buf is not None:
                            raw_media_bytes = buf.read()  # type: ignore[union-attr]
                except Exception as e:
                    logger.warning(f"Could not download file_id for watermark: {e}")
            if not raw_media_bytes:
                media_file_id = media_source  # fallback — отправляем как file_id без watermark

    # Загружаем watermarks каналов
    import json as _wj
    channel_watermarks = {}
    if project.channel_watermarks:
        try:
            channel_watermarks = _wj.loads(project.channel_watermarks)
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

    # Загружаем inline-кнопки каналов
    channel_buttons: dict = {}
    if project.channel_buttons:
        try:
            channel_buttons = _wj.loads(project.channel_buttons)
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

    success = False
    for channel in channels:
        try:
            # Проверяем дневной лимит на канал
            from app.db.models import User as _User
            from app.services.subscription_service import PLAN_LIMITS
            from datetime import date
            user_result = await session.execute(
                select(_User).where(_User.id == project.user_id)
            )
            proj_user = user_result.scalar_one_or_none()
            if proj_user:
                daily_limit = PLAN_LIMITS.get(proj_user.subscription_plan, PLAN_LIMITS[SubscriptionPlan.FREE]).get("max_posts_per_day_per_channel", 9999)
                if daily_limit < 9999:
                    today_start = datetime.combine(date.today(), datetime.min.time()).replace(tzinfo=timezone.utc)
                    from app.db.models import PostDraft as _PD, PostStatus as _PS
                    count_result = await session.execute(
                        select(func.count()).where(
                            _PD.project_id == project.id,
                            _PD.status == _PS.PUBLISHED,
                            _PD.published_to_channel == channel,
                            _PD.created_at >= today_start,
                        )
                    )
                    published_today = count_result.scalar() or 0
                    if published_today >= daily_limit:
                        logger.info(f"Daily limit {daily_limit} reached for channel {channel}, skipping")
                        continue
            # Применяем футер канала если есть
            if footers.get(channel):
                from app.services.parser_service import clean_post
                source_name = ""
                if draft.source_id:
                    from app.db.models import Source as _Src
                    src = await session.get(_Src, draft.source_id)
                    source_name = src.name if src else ""
                base = (draft.rewritten_text or draft.original_text or "").strip()
                import re as _re
                base_clean = _re.sub(r'\n\n[⭐📌💬].+$', '', base, flags=_re.DOTALL).strip()
                if base_clean == base.strip():
                    parts = base_clean.split('\n\n')
                    if len(parts) > 1:
                        base_clean = '\n\n'.join(parts[:-1]).strip()
                channel_footer = footers[channel].replace("{source}", source_name)
                channel_text = sanitize_html(f"{base_clean}\n\n{channel_footer}")
            else:
                channel_text = sanitize_html(text)

            # Строим inline-кнопки под пост
            post_reply_markup: Optional[InlineKeyboardMarkup] = None
            channel_btns = channel_buttons.get(channel, [])
            post_btns: list = []
            if draft.custom_buttons:
                try:
                    import json as _pbj
                    post_btns = _pbj.loads(draft.custom_buttons)
                except Exception as _e:
                    logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
            all_btns = (channel_btns if isinstance(channel_btns, list) else []) + post_btns
            if all_btns:
                rows = []
                row: list[InlineKeyboardButton] = []
                for btn in all_btns:
                    if isinstance(btn, dict) and btn.get("text") and btn.get("url"):
                        row.append(InlineKeyboardButton(text=btn["text"], url=btn["url"]))
                        if len(row) == 2:
                            rows.append(row)
                            row = []
                if row:
                    rows.append(row)
                if rows:
                    post_reply_markup = InlineKeyboardMarkup(inline_keyboard=rows)

            # Готовим медиа с per-channel watermark
            media_input: BufferedInputFile | str | None = None
            if raw_media_bytes:
                wm = channel_watermarks.get(channel)
                if media_type == "photo":
                    processed = process_image(
                        raw_media_bytes,
                        watermark_text=wm,
                        crop_bottom_percent=getattr(project, "photo_crop_bottom", 0) or 0,
                        auto_square=bool(getattr(project, "auto_square_photos", False)),
                    )
                    media_input = BufferedInputFile(processed, filename="media.jpg")
                elif media_type in ("animation", "gif"):
                    try:
                        processed_gif = process_gif(raw_media_bytes, watermark_text=wm)
                    except Exception as gif_err:
                        logger.error(f"GIF watermark error: {gif_err}")
                        processed_gif = raw_media_bytes
                    media_input = BufferedInputFile(processed_gif, filename="media.gif")
                elif media_type == "video":
                    try:
                        processed_vid = apply_watermark_to_video(raw_media_bytes, wm or "")
                    except Exception as vid_err:
                        logger.error(f"Video watermark error: {vid_err}")
                        processed_vid = raw_media_bytes
                    media_input = BufferedInputFile(processed_vid, filename="media.mp4")
                else:
                    media_input = BufferedInputFile(raw_media_bytes, filename="media.mp4")
            elif media_file_id:
                media_input = media_file_id

            # Try userbot publisher if user has it enabled
            sent_msg = None
            userbot_used = False
            if proj_user and getattr(proj_user, "userbot_enabled", False) and getattr(proj_user, "userbot_session", None):
                try:
                    from app.services import userbot_service as _ub
                    photo_bytes_for_ub = raw_media_bytes if (raw_media_bytes and media_type == "photo") else None
                    ub_msg_id = await _ub.send_via_userbot(
                        session_string=proj_user.userbot_session,
                        channel=channel,
                        text=channel_text,
                        photo_bytes=photo_bytes_for_ub,
                        media_type=media_type,
                    )
                    if ub_msg_id:
                        logger.info(f"Published draft {draft.id} to {channel} via userbot (msg_id={ub_msg_id})")
                        if not success:
                            draft.published_to_channel = channel
                            draft.published_message_id = ub_msg_id
                            draft.published_at = datetime.now(timezone.utc)
                        success = True
                        userbot_used = True
                    else:
                        logger.warning(f"Userbot send returned None for {channel}, falling back to bot")
                except Exception as ub_err:
                    logger.warning(f"Userbot send failed for {channel}: {ub_err}, falling back to bot")

            if not userbot_used:
                if media_input:
                    try:
                        if media_type == "video":
                            sent_msg = await bot.send_video(
                                chat_id=channel, video=media_input,
                                caption=channel_text, parse_mode="HTML",
                                reply_markup=post_reply_markup,
                            )
                        elif media_type == "animation":
                            sent_msg = await bot.send_animation(
                                chat_id=channel, animation=media_input,
                                caption=channel_text, parse_mode="HTML",
                                reply_markup=post_reply_markup,
                            )
                        else:
                            sent_msg = await bot.send_photo(
                                chat_id=channel, photo=media_input,
                                caption=channel_text, parse_mode="HTML",
                                reply_markup=post_reply_markup,
                            )
                    except Exception as media_err:
                        logger.error(f"Media send failed ({channel}): {media_err}, fallback to text")
                        sent_msg = await bot.send_message(
                            chat_id=channel, text=channel_text,
                            parse_mode="HTML",
                            link_preview_options=LinkPreviewOptions(is_disabled=True),
                            reply_markup=post_reply_markup,
                        )
                else:
                    sent_msg = await bot.send_message(
                        chat_id=channel, text=channel_text,
                        parse_mode="HTML",
                        link_preview_options=LinkPreviewOptions(is_disabled=True),
                        reply_markup=post_reply_markup,
                    )
            if not userbot_used:
                logger.info(f"Published draft {draft.id} to {channel}")
                if not success:
                    draft.published_to_channel = channel  # сохраняем первый канал
                    if sent_msg:
                        draft.published_message_id = sent_msg.message_id
                        draft.published_at = datetime.now(timezone.utc)
                success = True
        except Exception as e:
            if "can't parse entities" in str(e).lower():
                # HTML сломан несмотря на _fix_telegram_html — отправляем без разметки
                try:
                    from bs4 import BeautifulSoup as _BS
                    plain_text = _BS(channel_text, 'html.parser').get_text()
                    sent_msg = await bot.send_message(
                        chat_id=channel, text=plain_text,
                        link_preview_options=LinkPreviewOptions(is_disabled=True),
                        reply_markup=post_reply_markup,
                    )
                    logger.warning(f"Published draft {draft.id} to {channel} as plain text (HTML was broken)")
                    if not success:
                        draft.published_to_channel = channel
                        if sent_msg:
                            draft.published_message_id = sent_msg.message_id
                            draft.published_at = datetime.now(timezone.utc)
                    success = True
                except Exception as plain_err:
                    logger.error(f"Failed to publish to {channel} even as plain text: {plain_err}")
            else:
                logger.error(f"Failed to publish to {channel}: {e}")

    if success:
        draft.status = PostStatus.PUBLISHED
        await session.commit()

    return success


async def publish_pending(bot: Bot, session_factory: async_sessionmaker) -> int:
    """Публикует все одобренные посты, с учётом расписания и интервала проекта."""
    from datetime import timedelta
    from app.db.models import User as _User

    async with session_factory() as session:
        result = await session.execute(
            select(PostDraft).where(PostDraft.status == PostStatus.APPROVED)
        )
        drafts = list(result.scalars().all())

    published = 0
    # Собираем статистику по проектам для батчевого уведомления
    published_by_project: dict[int, dict] = {}  # project_id -> {count, channel, user_tg_id}

    for draft in drafts:
        async with session_factory() as session:
            result = await session.execute(
                select(PostDraft).where(PostDraft.id == draft.id)
            )
            fresh = result.scalar_one_or_none()
            if not fresh or fresh.status != PostStatus.APPROVED:
                continue

            proj_result = await session.execute(
                select(Project).where(Project.id == fresh.project_id)
            )
            project = proj_result.scalar_one_or_none()
            if not project:
                continue

            # Пропускаем посты которые висят APPROVED слишком долго (>48ч) — скорее всего тестовые/случайные
            approved_at = getattr(fresh, "approved_at", None)
            if approved_at:
                age = datetime.now(timezone.utc) - approved_at
                if age > timedelta(hours=48):
                    logger.warning(f"Draft {fresh.id}: skipped — approved {int(age.total_seconds()//3600)}h ago, too stale")
                    continue

            # Проверяем расписание
            utc_offset = getattr(project, "schedule_utc_offset", 3)
            tz_name = getattr(project, "timezone_name", None)
            scheduled_for = getattr(fresh, "scheduled_for", None)
            if scheduled_for:
                # Пост привязан к конкретному слоту — проверяем только его
                if not _should_publish_now(f'["{scheduled_for}"]', utc_offset, tz_name):
                    logger.debug(f"Draft {fresh.id}: skipped — waiting for slot {scheduled_for}")
                    continue
            elif not _should_publish_now(project.post_schedule, utc_offset, tz_name):
                logger.debug(f"Draft {fresh.id}: skipped — not in schedule window")
                continue

            # Проверяем минимальный интервал между постами
            min_interval = getattr(project, "min_post_interval", 30)
            if min_interval > 0:
                last_result = await session.execute(
                    select(PostDraft.published_at)
                    .where(
                        PostDraft.project_id == project.id,
                        PostDraft.status == PostStatus.PUBLISHED,
                        PostDraft.published_at.isnot(None),
                    )
                    .order_by(PostDraft.published_at.desc())
                    .limit(1)
                )
                last_published_at = last_result.scalar_one_or_none()
                if last_published_at:
                    since = datetime.now(timezone.utc) - last_published_at
                    if since < timedelta(minutes=min_interval):
                        logger.debug(f"Draft {fresh.id}: skipped — interval {min_interval}m not passed ({int(since.total_seconds()//60)}m ago)")
                        continue

            ok = await publish_post(bot, session, fresh)
            if ok:
                published += 1
                # Собираем для уведомления
                if project.id not in published_by_project:
                    # Получаем telegram_id пользователя
                    user_res = await session.execute(
                        select(_User).where(_User.id == project.user_id)
                    )
                    pub_user = user_res.scalar_one_or_none()
                    published_by_project[project.id] = {
                        "count": 0,
                        "channel": fresh.published_to_channel or "",
                        "user_tg_id": pub_user.telegram_id if pub_user else None,
                    }
                published_by_project[project.id]["count"] += 1

    # Отправляем ежедневные дайджесты (если подошло время)
    try:
        from app.services.digest_service import send_daily_digests
        await send_daily_digests(bot, session_factory)
    except Exception as digest_err:
        logger.error(f"Daily digest run failed: {digest_err}")

    # Отправляем батчевые уведомления пользователям
    for proj_id, info in published_by_project.items():
        if not info["user_tg_id"] or not info["count"]:
            continue
        count = info["count"]
        channel = info["channel"] or "канал"
        try:
            await bot.send_message(
                info["user_tg_id"],
                f"✅ Опубликовано <b>{count}</b> {'пост' if count == 1 else 'поста' if count < 5 else 'постов'} "
                f"в <code>{channel}</code>",
                parse_mode="HTML",
            )
        except Exception as e:
            logger.debug(f"Publish notify failed for user {info['user_tg_id']}: {e}")

    return published