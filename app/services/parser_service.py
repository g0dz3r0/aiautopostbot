"""
Parser Service — парсинг Telegram каналов через t.me/s/channel (RSS/HTML).
Запускается по расписанию каждые 10 минут.
"""
import asyncio
import hashlib
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

import aiohttp
from bs4 import BeautifulSoup, NavigableString, Tag
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sqlalchemy import func
from app.db.models import PostDraft, PostStatus, Project, Source, SourceStatus, SourceType, User
from app.services.ai_service import rewrite_post, summarize_post
from app.services import maintenance as _maintenance


def _channel_to_url(source_url: str) -> str:
    url = source_url.strip()
    url = url.replace("https://t.me/", "").replace("http://t.me/", "").replace("@", "")
    channel = url.split("/")[0]
    return f"https://t.me/s/{channel}"


def _html_to_tg(element) -> str:
    """Convert a BeautifulSoup element to Telegram HTML string.
    Preserves <b>, <i>, <s>, <u>, <code>, <pre>, <blockquote>, <a href>.
    Converts <br> to newlines. Strips unknown tags but keeps their text.
    """
    parts = []
    for child in element.children:
        if isinstance(child, NavigableString):
            parts.append(str(child))
        elif isinstance(child, Tag):
            tag = child.name
            if tag == "br":
                parts.append("\n")
            elif tag in ("b", "strong"):
                inner = _html_to_tg(child)
                parts.append(f"<b>{inner}</b>" if inner.strip() else inner)
            elif tag in ("i", "em"):
                inner = _html_to_tg(child)
                parts.append(f"<i>{inner}</i>" if inner.strip() else inner)
            elif tag == "s":
                inner = _html_to_tg(child)
                parts.append(f"<s>{inner}</s>" if inner.strip() else inner)
            elif tag == "u":
                inner = _html_to_tg(child)
                parts.append(f"<u>{inner}</u>" if inner.strip() else inner)
            elif tag == "code":
                inner = _html_to_tg(child)
                parts.append(f"<code>{inner}</code>" if inner.strip() else inner)
            elif tag == "pre":
                inner = _html_to_tg(child)
                parts.append(f"<pre>{inner}</pre>" if inner.strip() else inner)
            elif tag == "blockquote":
                inner = _html_to_tg(child)
                parts.append(f"<blockquote>{inner}</blockquote>" if inner.strip() else inner)
            elif tag == "tg-spoiler":
                inner = _html_to_tg(child)
                parts.append(f"<tg-spoiler>{inner}</tg-spoiler>" if inner.strip() else inner)
            elif tag == "a":
                href = child.get("href", "")
                inner = _html_to_tg(child)
                if href and inner.strip():
                    parts.append(f'<a href="{href}">{inner}</a>')
                else:
                    parts.append(inner)
            else:
                parts.append(_html_to_tg(child))
    return "".join(parts)


def _is_safe_url(url: str) -> bool:
    """SSRF защита — блокирует внутренние адреса и опасные схемы."""
    import ipaddress
    from urllib.parse import urlparse
    try:
        p = urlparse(url)
        if p.scheme not in ("http", "https"):
            return False
        host = p.hostname or ""
        if not host:
            return False
        # Блокируем localhost и служебные имена
        if host in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
            return False
        # Блокируем внутренние IP-диапазоны
        try:
            addr = ipaddress.ip_address(host)
            if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved:
                return False
        except ValueError:
            pass  # не IP — продолжаем
        # Блокируем cloud metadata endpoints
        if host in ("169.254.169.254", "metadata.google.internal"):
            return False
        return True
    except Exception:
        return False




def _strip_html(text: str) -> str:
    """Strip HTML tags for hashing/comparison purposes."""
    return re.sub(r"<[^>]+>", " ", text).strip()


def _text_hash(text: str) -> str:
    return hashlib.md5(_strip_html(text).encode()).hexdigest()


def _normalized_hash(text: str) -> str:
    """Hash of normalized text for fuzzy cross-source dedup (strips punctuation, lowercases)."""
    plain = _strip_html(text)
    norm = re.sub(r"[^\w\s]", " ", plain.lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    # Use first 300 chars to avoid false positives on very long posts with shared intros
    return hashlib.md5(norm[:300].encode()).hexdigest()


# Расширенный список рекламных ключевых слов
_AD_KEYWORDS = [
    # Подписки и каналы
    "подписывайся", "подписаться", "подписывайтесь",
    "наш канал", "наши каналы", "наш чат", "наш сайт",
    "наша группа", "наш telegram", "наш телеграм",
    "мы в телеграм", "мы в telegram",
    "наш instagram", "наш инстаграм",
    "наш youtube", "наш ютуб", "наш тик-ток", "наш tiktok",
    "переходи в канал", "переходите в канал",
    "вступай", "вступайте", "присоединяйся", "присоединяйтесь",
    "читайте также", "читайте нас", "читайте больше", "читать полностью",
    "больше новостей", "больше материалов", "больше на сайте",
    "следите за нами", "следите за обновлениями",
    "подписаться на канал", "подпишись на канал", "подпишись и получи",
    # Реклама
    "реклама", "рекл.", "рекл:", "на правах рекламы",
    "партнёрский материал", "партнерский материал",
    "спонсор", "sponsored by", "при поддержке",
    "промокод", "promo code", "скидка по промокоду",
    "акция", "распродажа", "специальное предложение",
    "закажи сейчас", "заказать сейчас", "купи сейчас", "купить здесь",
    "оставь заявку", "оставить заявку",
    "зарегистрируйся", "зарегистрироваться",
    "получи бесплатно", "получить бесплатно",
    "только сегодня", "успей купить", "ограниченное предложение",
    "эксклюзивно для подписчиков",
    # Переходы и клики
    "переходи по ссылке", "переходите по ссылке",
    "жми по ссылке", "жмите по ссылке",
    "кликай", "нажми здесь", "нажмите здесь",
    # Репосты и ссылки
    "via @", "by @", "перепост", "репост",
    "продолжение по ссылке", "читать далее",
    "подробнее:", "подробности:", "ссылка в био", "ссылка в шапке",
    "подробная информация по ссылке",
    # Прочее
    "донат", "поддержи канал", "поддержать канал",
    "поставь лайк", "поделись", "сохрани себе",
    "не является финансовым советом", "не является инвестиционным советом",
    "dyor", "not financial advice", "nfa",
]

# Рекламные хэштеги
_AD_HASHTAGS = re.compile(
    r"#(ad|ads|реклама|reklama|sponsor|sponsored|партнер|partner|epicpartner|"
    r"promotion|promo|adv|advertisement)\b",
    re.IGNORECASE
)

# Сторонние домены (не t.me) в строке — признак рекламы
_EXTERNAL_DOMAIN = re.compile(r"https?://(?!t\.me)[^\s]+\.[a-z]{2,}|(?<!\w)(?!t\.me)\w[\w\-]+\.(com|io|net|org|app|bet|ru|co)\b", re.IGNORECASE)

# URL-сокращатели — всегда реклама/спам
_URL_SHORTENERS = re.compile(
    r"https?://(?:bit\.ly|tinyurl\.com|goo\.gl|ow\.ly|short\.io|rb\.gy|cutt\.ly|clck\.ru|is\.gd|t\.co)/\S+",
    re.IGNORECASE,
)

# Строки-номера телефонов (отдельная строка)
_PHONE_LINE = re.compile(
    r"^\+?(?:[78][\s\-]?)?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}$"
)

# Строки с явным ценовым предложением (цена/тариф/план + сумма)
_PRICE_OFFER = re.compile(
    r"(?:^|\b)(?:цена|стоимость|тариф|план|price|cost|от|за)\s*:?\s*\d[\d\s]*"
    r"(?:руб|rub|₽|\$|usd|usdt|usdc|ton|btc|eth|€)\b",
    re.IGNORECASE,
)

# Минимальное кол-во слов в посте после чистки
_MIN_WORDS = 5

def _is_mostly_ad(original: str, cleaned: str) -> bool:
    """Возвращает True если пост на 70%+ состоял из рекламы."""
    orig_words = len(original.split())
    clean_words = len(cleaned.split())
    if orig_words == 0:
        return True
    # Если после чистки осталось меньше 30% от оригинала — это рекламный пост
    if clean_words / orig_words < 0.30:
        return True
    # Если после чистки меньше MIN_WORDS слов — слишком короткий
    if clean_words < _MIN_WORDS:
        return True
    # Если оригинал состоит преимущественно из эмодзи (emoji-spam polls/reactions)
    chars = [c for c in original if c.isprintable() and not c.isspace()]
    if chars:
        emoji_chars = sum(
            1 for c in chars
            if ('\U0001F000' <= c <= '\U0001FFFF') or ('\u2600' <= c <= '\u27BF')
        )
        if emoji_chars / len(chars) > 0.5 and orig_words < 20:
            return True
    return False

def _detect_language(text: str) -> str:
    """Простой детектор языка по символам."""
    cyrillic = sum(1 for c in text if '\u0400' <= c <= '\u04ff')
    latin = sum(1 for c in text if 'a' <= c.lower() <= 'z')
    total = cyrillic + latin
    if total == 0:
        return 'ru'
    return 'ru' if cyrillic / total > 0.3 else 'en'



_VOTE_LINE_RE = re.compile(
    r"(?m)^[ \t]*(?:"
    r"[\U0001F000-\U0001FFFF\U0001F900-\U0001F9FF\U0001FA00-\U0001FAFF"
    r"\u2600-\u27BF\u2300-\u23FF\u2B00-\u2BFF]|\u2764\uFE0F?"
    r")[\uFE0F\u20E3]?[ \t]*[-\u2013\u2014][ \t]*.{1,100}$\n?",
)


def _strip_vote_lines(text: str) -> str:
    """Удаляет строки-голосовалки: '❤️ - да', '⭐️ - купить звёзды' и т.п."""
    result = _VOTE_LINE_RE.sub("", text)
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result.strip()


def _join_word_by_word(text: str) -> str:
    """Если пост — word-by-word reveal (большинство строк очень короткие), склеивает всё в нормальный текст.
    Короткие строки ≤ 20 символов составляют ≥ 60% — признак пословного форматирования."""
    lines = [l for l in text.split("\n") if l.strip()]
    if len(lines) < 5:
        return text
    short = sum(1 for l in lines if len(l.strip()) <= 20)
    if short / len(lines) < 0.60:
        return text
    # Склеиваем все строки через пробел (убираем и \n и \n\n)
    joined = " ".join(l.strip() for l in text.split("\n") if l.strip())
    return re.sub(r" {2,}", " ", joined).strip()


def clean_post(text: str, source_name: str = "", footer_template: str = "") -> str:
    """Убирает рекламу, @mentions, t.me ссылки. Добавляет футер и источник."""
    if not text:
        return text

    lines = text.split("\n")
    cleaned_lines = []

    for line in lines:
        stripped = line.strip()

        if not stripped:
            cleaned_lines.append("")
            continue

        # Strip HTML tags for keyword matching so tags don't interfere
        plain = re.sub(r"<[^>]+>", " ", stripped).strip()
        low = plain.lower()
        is_ad = False

        # Строка — только @mention
        if re.fullmatch(r"@\w+", stripped):
            is_ad = True
        # Строка — только ссылка
        elif re.fullmatch(r"https?://\S+", stripped):
            is_ad = True
        # Строка — только t.me ссылка
        elif re.fullmatch(r"t\.me/\S+", stripped):
            is_ad = True
        # Строка состоит только из HTML-ссылок на t.me (новый формат после _html_to_tg)
        elif re.fullmatch(r'(?:\s*<a\s[^>]*href=["\']https?://t\.me/[^"\']*["\'][^>]*>.*?</a>\s*[|•\-–—]?\s*)+', stripped, re.DOTALL):
            is_ad = True
        # Строка — «— @channel» или «• @channel»
        elif re.match(r"^[•\-–—]\s*@\w+", stripped):
            is_ad = True
        # Строка содержит только хэштеги (#AD #EpicPartner)
        elif re.fullmatch(r"(#\w+\s*)+", stripped):
            is_ad = True
        # Строка содержит рекламный хэштег (#AD, #реклама)
        elif _AD_HASHTAGS.search(stripped):
            is_ad = True
        # Строка содержит внешний домен (не t.me) — реклама сторонних сайтов
        elif _EXTERNAL_DOMAIN.search(stripped):
            is_ad = True
        # Строка содержит URL-сокращатель
        elif _URL_SHORTENERS.search(stripped):
            is_ad = True
        # Строка — номер телефона
        elif _PHONE_LINE.match(stripped):
            is_ad = True
        # Строка — ценовое предложение (цена/тариф + сумма)
        elif _PRICE_OFFER.search(stripped) and len(stripped.split()) < 10:
            is_ad = True
        # Строка содержит рекламное ключевое слово
        elif any(kw in low for kw in _AD_KEYWORDS):
            is_ad = True

        if is_ad:
            continue

        # Убираем inline t.me ссылки и @mentions внутри строки
        cleaned = re.sub(r"\s*https?://t\.me/\S+", "", line)
        cleaned = re.sub(r"\s*t\.me/\S+", "", cleaned)
        # Убираем HTML-ссылки на t.me (формат <a href="https://t.me/...">text</a>)
        cleaned = re.sub(r'\s*<a\s[^>]*href=["\']https?://t\.me/[^"\']*["\'][^>]*>.*?</a>', "", cleaned, flags=re.DOTALL)
        cleaned = re.sub(r"\s+@\w+\s*$", "", cleaned)   # @mention в конце
        cleaned = re.sub(r"^\s*@\w+\s+", "", cleaned)   # @mention в начале
        cleaned = _URL_SHORTENERS.sub("", cleaned)       # убираем URL-сокращатели
        # Если после удаления ссылок остался "мусор" (разделители/эмодзи/короткие слова) — пропускаем
        remnant = cleaned.strip()
        if remnant:
            # Убираем разделители, эмодзи и пробелы для подсчёта реального текста
            remnant_text = re.sub(r'[|•\-–—💬🤖⭐📌🎁❤️🥈🥇🥉✨🔗\s]+', '', remnant)
            if len(remnant_text) < 4:
                continue
            # Pipe-separated footer lines (e.g. "⭐ Купить | 💬 Чат | 🤖 Бот") — canal footer remnants
            if '|' in remnant:
                pipe_parts = [p.strip() for p in remnant.split('|')]
                if len(pipe_parts) >= 2 and all(
                    len(re.sub(r'[\U0001F300-\U0001FAFF\u2600-\u27BF\s]+', '', p)) < 25
                    for p in pipe_parts
                ):
                    continue

        # Sentence-level filtering: убираем рекламные предложения внутри строки
        cleaned_stripped = cleaned.strip()
        if cleaned_stripped:
            parts = re.split(r"(?<=[.!?])\s+", cleaned_stripped)
            if len(parts) > 1:
                good_parts = []
                for part in parts:
                    p_low = part.lower()
                    if any(kw in p_low for kw in _AD_KEYWORDS):
                        continue
                    if _AD_HASHTAGS.search(part):
                        continue
                    if _URL_SHORTENERS.search(part):
                        continue
                    good_parts.append(part)
                if good_parts:
                    cleaned = " ".join(good_parts)
                else:
                    continue  # все предложения рекламные — пропускаем строку

        if cleaned.strip():
            cleaned_lines.append(cleaned)

    # Убираем пустые строки в начале и конце
    while cleaned_lines and not cleaned_lines[-1].strip():
        cleaned_lines.pop()
    while cleaned_lines and not cleaned_lines[0].strip():
        cleaned_lines.pop(0)

    # Убираем тройные+ переносы строк
    result = "\n".join(cleaned_lines)
    result = re.sub(r"\n{3,}", "\n\n", result)

    # Убираем многострочные vote-блоки (emoji на одной строке, "- вариант" на следующей)
    result = re.sub(
        r'(?m)^[ \t]*(?:[\U0001F000-\U0001FFFF\U0001F900-\U0001F9FF\U0001FA00-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\u2B00-\u2BFF]|\u2764\uFE0F?)[\uFE0F\u20E3]?[ \t]*\n[ \t]*[-\u2013\u2014]\s*[^\n]*\n?',
        '', result
    )
    # Убираем строки-голосовалки на одной строке: «❤️ - да», «⭐️ - купить» и т.п.
    result = _VOTE_LINE_RE.sub("", result)
    result = re.sub(r"\n{3,}", "\n\n", result)

    # Финальная зачистка: убираем любые оставшиеся <a> ссылки на t.me и tg:// (футер канала-источника)
    result = re.sub(r'\s*<a\s[^>]*href=["\']https?://t\.me/[^"\']*["\'][^>]*>.*?</a>', '', result, flags=re.DOTALL)
    result = re.sub(r'\s*<a\s[^>]*href=["\']tg://[^"\']*["\'][^>]*>.*?</a>', '', result, flags=re.DOTALL)
    # Убираем строки, ставшие пустыми после зачистки
    result = "\n".join(line for line in result.split("\n") if line.strip())
    result = re.sub(r"\n{3,}", "\n\n", result).strip()

    # Футер
    if footer_template:
        # Кастомный футер — подставляем {source} если есть
        custom = footer_template.replace("{source}", source_name) if source_name else footer_template.replace(" | 📌 Источник: {source}", "").replace("📌 Источник: {source}", "")
        result += f"\n\n{custom}"
    else:
        # Дефолтный футер
        result += (
            "\n\n"
            '\u2b50\ufe0f <a href="https://t.me/example_bot">\u041a\u0443\u043f\u0438\u0442\u044c \u0437\u0432\u0435\u0437\u0434\u044b</a> | '
            '\U0001f4ac <a href="https://t.me/+XX3DnodYZp85YzEy">\u0427\u0430\u0442</a>'
        )
        if source_name:
            result += f"\n\U0001f4cc \u0418\u0441\u0442\u043e\u0447\u043d\u0438\u043a: {source_name}"

    return result.strip()


async def fetch_rss_posts(http_session: aiohttp.ClientSession, source_url: str, limit: int = 20) -> list[dict]:
    """Парсит RSS/Atom ленту по URL. Поддерживает RSS 2.0 и Atom."""
    import xml.etree.ElementTree as ET
    logger = logging.getLogger(__name__)

    if not _is_safe_url(source_url):
        logger.warning(f"RSS blocked unsafe URL: {source_url}")
        return []

    try:
        async with http_session.get(
            source_url,
            headers={"User-Agent": "Mozilla/5.0 (compatible; RSS reader)"},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as resp:
            if resp.status != 200:
                logger.warning(f"RSS {source_url}: HTTP {resp.status}")
                return []
            raw = await resp.read()
    except Exception as e:
        logger.error(f"RSS fetch error {source_url}: {e}")
        return []

    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        logger.warning(f"RSS XML parse error {source_url}: {e}")
        return []

    ns = {"atom": "http://www.w3.org/2005/Atom"}
    posts = []

    # Detect feed type: RSS 2.0 or Atom
    tag = root.tag.lower()
    if "feed" in tag:
        # Atom feed
        entries = root.findall("{http://www.w3.org/2005/Atom}entry")[:limit]
        for entry in entries:
            title = entry.findtext("{http://www.w3.org/2005/Atom}title", "").strip()
            summary = entry.findtext("{http://www.w3.org/2005/Atom}summary", "").strip()
            content_el = entry.find("{http://www.w3.org/2005/Atom}content")
            content = (content_el.text or "").strip() if content_el is not None else ""
            body = content or summary
            # Strip HTML tags from body
            body = BeautifulSoup(body, "html.parser").get_text(" ", strip=True) if body else ""
            text = f"{title}\n\n{body}".strip() if body else title
            published = entry.findtext("{http://www.w3.org/2005/Atom}published", "") or \
                        entry.findtext("{http://www.w3.org/2005/Atom}updated", "")
            post_date = None
            if published:
                try:
                    from email.utils import parsedate_to_datetime
                    post_date = parsedate_to_datetime(published)
                except Exception:
                    try:
                        post_date = datetime.fromisoformat(published.replace("Z", "+00:00"))
                    except Exception as _e:
                        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
            entry_id = entry.findtext("{http://www.w3.org/2005/Atom}id", text[:50])
            if text and len(text) >= 20:
                posts.append({"text": text, "hash": _text_hash(text), "post_id": entry_id, "date": post_date, "media_url": None, "media_type": None})
    else:
        # RSS 2.0
        channel = root.find("channel")
        items = (channel.findall("item") if channel is not None else root.findall(".//item"))[:limit]
        for item in items:
            title = (item.findtext("title") or "").strip()
            desc = (item.findtext("description") or "").strip()
            # Strip HTML from description
            desc = BeautifulSoup(desc, "html.parser").get_text(" ", strip=True) if desc else ""
            text = f"{title}\n\n{desc}".strip() if desc else title
            pub_date = item.findtext("pubDate", "")
            post_date = None
            if pub_date:
                try:
                    from email.utils import parsedate_to_datetime
                    post_date = parsedate_to_datetime(pub_date)
                except Exception as _e:
                    logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
            guid = item.findtext("guid", "") or item.findtext("link", text[:50])
            if text and len(text) >= 20:
                posts.append({"text": text, "hash": _text_hash(text), "post_id": guid, "date": post_date, "media_url": None, "media_type": None})

    return posts


async def fetch_channel_posts(session: aiohttp.ClientSession, source_url: str, limit: int = 20) -> list[dict]:
    url = _channel_to_url(source_url)
    if not _is_safe_url(url):
        logging.getLogger(__name__).warning(f"Telegram fetch blocked unsafe URL: {url}")
        return []
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept-Language": "ru-RU,ru;q=0.9",
    }
    try:
        async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=15)) as resp:
            if resp.status != 200:
                return []
            html = await resp.text()
    except Exception as e:
        logging.getLogger(__name__).error(f"Fetch error {url}: {e}")
        return []

    soup = BeautifulSoup(html, "html.parser")
    messages = soup.find_all("div", class_="tgme_widget_message")[-limit:]

    posts = []
    for msg in messages:
        text_div = msg.find("div", class_="tgme_widget_message_text")
        if not text_div:
            continue

        # Remove reply preview — it's the OLD post being replied to, not the new content
        for reply_el in text_div.find_all(class_="tgme_widget_message_reply"):
            reply_el.decompose()

        # Extract text preserving Telegram HTML formatting (bold, italic, blockquote, etc.)
        text = _html_to_tg(text_div)
        # Normalize whitespace while keeping intentional newlines
        text = re.sub(r" {2,}", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = text.strip()

        if not text or len(text) < 20:
            continue

        date_tag = msg.find("time")
        post_date = None
        if date_tag and date_tag.get("datetime"):
            try:
                post_date = datetime.fromisoformat(date_tag["datetime"])
            except Exception as _e:
                logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

        post_id = msg.get("data-post", "")

        media_url = None
        media_type = None

        photo_div = msg.find("a", class_="tgme_widget_message_photo_wrap")
        if photo_div:
            style = photo_div.get("style", "")
            match = re.search(r"url\(['\"]?(https?://[^'\")\s]+)['\"]?\)", style)
            if match:
                media_url = match.group(1)
                media_type = "photo"

        if not media_url:
            video_wrap = msg.find("div", class_="tgme_widget_message_video_wrap")
            video_tag = video_wrap.find("video") if video_wrap else msg.find("video")
            if video_tag and video_tag.get("src"):
                media_url = video_tag["src"]
                # GIF/анимация имеет атрибут loop; обычное видео — нет
                media_type = "animation" if video_tag.has_attr("loop") else "video"

        posts.append({
            "text": text,
            "date": post_date,
            "post_id": post_id,
            "hash": _text_hash(text),
            "media_url": media_url,
            "media_type": media_type,
        })

    return posts


async def parse_source(
    db_session: AsyncSession,
    source: Source,
    http_session: aiohttp.ClientSession,
    is_initial: bool = False,
    user_groq_key: Optional[str] = None,
) -> int:
    if source.source_type not in (SourceType.TELEGRAM, SourceType.RSS):
        return 0

    limit = 20 if is_initial else 5

    if source.source_type == SourceType.RSS:
        posts = await fetch_rss_posts(http_session, source.source_url, limit=limit)
    else:
        posts = await fetch_channel_posts(http_session, source.source_url, limit=limit)

    if not posts:
        return 0

    log = logging.getLogger(__name__)

    # ── Dedup layer 0: seen_post_ids в Source (не зависит от PostDraft — работает даже после очистки очереди) ──
    import json as _json
    seen_ids_persistent: list[str] = []
    if source.seen_post_ids:
        try:
            seen_ids_persistent = _json.loads(source.seen_post_ids)
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

    # ── Dedup layer 1: source_post_id (exact match — надёжнее всего) ──
    existing_post_ids_result = await db_session.execute(
        select(PostDraft.source_post_id).where(
            PostDraft.project_id == source.project_id,
            PostDraft.source_post_id.isnot(None),
        )
    )
    existing_post_ids: set[str] = {row[0] for row in existing_post_ids_result.fetchall() if row[0]}
    # Добавляем persistent seen IDs (из Source) — не потеряются при очистке очереди
    existing_post_ids.update(seen_ids_persistent)

    # ── Dedup layer 2: text hash (fallback для постов без post_id или старых записей) ──
    existing_result = await db_session.execute(
        select(PostDraft.original_text).where(PostDraft.project_id == source.project_id)
    )
    existing_texts = {row[0] for row in existing_result.fetchall() if row[0]}
    existing_hashes = {_text_hash(t) for t in existing_texts}
    existing_norm_hashes = {_normalized_hash(t) for t in existing_texts}

    # Загружаем проект один раз для blacklist и footer
    proj_result = await db_session.execute(select(Project).where(Project.id == source.project_id))
    project = proj_result.scalar_one_or_none()

    # Парсим черный список слов проекта
    keyword_blacklist: list[str] = []
    if project and project.keyword_blacklist:
        try:
            import json as _bj
            keyword_blacklist = [kw.lower() for kw in _bj.loads(project.keyword_blacklist) if kw]
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

    new_count = 0
    for post in posts:
        post_id = post.get("post_id") or ""

        # Проверяем по source_post_id — самый надёжный способ
        if post_id and post_id in existing_post_ids:
            log.debug(f"Source {source.name}: skipped known post_id {post_id}")
            continue

        # Фильтр по возрасту
        # На обычных запусках — принимаем только посты новее last_parsed_at (с буфером 2ч)
        # На начальном парсинге — принимаем посты до 3 дней назад
        post_date = post.get("date")
        if post_date is not None:
            if post_date.tzinfo is None:
                post_date = post_date.replace(tzinfo=timezone.utc)
            if is_initial:
                cutoff = datetime.now(timezone.utc) - timedelta(days=3)
            elif source.last_parsed_at:
                lp = source.last_parsed_at
                if lp.tzinfo is None:
                    lp = lp.replace(tzinfo=timezone.utc)
                cutoff = lp - timedelta(hours=2)  # буфер 2ч на случай задержек
            else:
                cutoff = datetime.now(timezone.utc) - timedelta(days=1)
            if post_date < cutoff:
                log.debug(f"Source {source.name}: skipped old post ({post_date})")
                continue

        # Нормализуем текст ДО проверки хешей — чтобы хеш совпадал с тем, что хранится в БД
        base_text = post["text"]
        base_text = _join_word_by_word(base_text)
        # Одиночные \n → пробел (сохраняем \n\n как разделители абзацев и строки-списки)
        base_text = re.sub(r"(?<!\n)\n(?!\n)(?![\n•\-–—✅❌⚡🔥📌⭐])", " ", base_text)
        base_text = re.sub(r" {2,}", " ", base_text).strip()

        # Проверяем по хэшу текста (для постов без post_id или старых записей)
        # Проверяем ОБА варианта: сырой хеш (post["hash"]) И нормализованный (_text_hash(base_text))
        # Это нужно потому что post["hash"] считается от сырого текста, а в БД хранится уже нормализованный
        norm_text_hash = _text_hash(base_text)
        if post["hash"] in existing_hashes or norm_text_hash in existing_hashes:
            continue
        norm_h = _normalized_hash(post["text"])
        if norm_h in existing_norm_hashes:
            log.info(f"Source {source.name}: skipped near-duplicate (cross-source)")
            continue

        # Сохраняем текст до применения blacklist для корректной проверки _is_mostly_ad
        pre_blacklist_text = base_text

        # Удаляем слова из черного списка из текста поста (не пропускаем пост — только убираем слова)
        if keyword_blacklist:
            import re as _re
            for kw in keyword_blacklist:
                base_text = _re.sub(_re.escape(kw), "", base_text, flags=_re.IGNORECASE)
            base_text = _re.sub(r"[ \t]{2,}", " ", base_text).strip()

        # Убираем строки-голосовалки/кнопки ДО отправки в AI
        base_text = _strip_vote_lines(base_text)
        if not base_text or len(base_text.split()) < _MIN_WORDS:
            log.debug(f"Source {source.name}: skipped — only poll/button lines")
            continue

        # Определяем язык оригинала
        lang = _detect_language(base_text)

        # Стиль: кастомный из источника → дефолтный из источника → авто по языку
        if source.default_style:
            default_style = source.default_style
        else:
            default_style = "translate" if lang == "en" else "news"

        # Кастомный промпт источника (если задан)
        custom_prompt = source.custom_prompt or None

        ai_text = await rewrite_post(base_text, style=default_style, custom_prompt=custom_prompt, user_groq_key=user_groq_key)

        # Auto-summarize if rewritten post is still very long (>200 words)
        if ai_text and len(ai_text.split()) > 200 and default_style not in ("short", "summarize"):
            summary = await summarize_post(ai_text, user_groq_key=user_groq_key)
            if summary and len(summary.split()) < len(ai_text.split()):
                ai_text = summary
                log.info(f"Source {source.name}: auto-summarized long post")

        # Нормализуем переносы в AI тексте
        if ai_text:
            # Word-by-word в выводе AI — склеить всё
            ai_text = _join_word_by_word(ai_text)
            # Убираем 3+ переносов → двойной
            ai_text = re.sub(r"\n{3,}", "\n\n", ai_text)
            # Убираем одиночные переносы внутри абзаца (не между абзацами)
            # Логика: одиночный \n между двумя непустыми строками → пробел
            ai_text = re.sub(r"(?<!\n)\n(?!\n)(?![\n•\-–—✅❌⚡🔥📌⭐])", " ", ai_text)
            # После замены убираем лишние пробелы
            ai_text = re.sub(r" {2,}", " ", ai_text)
            ai_text = ai_text.strip()
            # Фикс битого HTML от AI: убираем <a> теги с невалидным href.
            # Telegram принимает только href начинающийся с http://, https://, tg://.
            # Всё остальное (пустой href, href с HTML-мусором и т.д.) → оставляем только текст ссылки.
            def _fix_a_tag(m: re.Match) -> str:
                attrs, inner = m.group(1), m.group(2)
                href_m = re.search(r'href=["\']([^"\']*)["\']', attrs)
                if href_m and href_m.group(1).startswith(("http://", "https://", "tg://")):
                    return m.group(0)  # валидная ссылка — оставляем
                return inner  # битый/пустой href — оставляем только текст
            ai_text = re.sub(r'<a(\s[^>]*)>(.*?)</a>', _fix_a_tag, ai_text, flags=re.DOTALL)

        # Получаем футер канала если есть
        footer = ""
        if source.target_channels:
            try:
                import json as _j
                tch = _j.loads(source.target_channels)
                # Берём первый канал источника для футера
                first_channel = tch[0] if tch else None
            except Exception:
                first_channel = None
        else:
            first_channel = None

        if first_channel:
            # Используем уже загруженный проект
            if project and project.channel_footers:
                try:
                    import json as _j2
                    footers = _j2.loads(project.channel_footers)
                    footer = footers.get(first_channel, "")
                except Exception:
                    footer = ""

        final_text = clean_post(ai_text if ai_text else base_text, source.name, footer_template=footer)

        # Применяем blacklist к финальному тексту (после AI) — на случай если AI вставил слово заново
        if keyword_blacklist:
            import re as _re2
            for kw in keyword_blacklist:
                final_text = _re2.sub(_re2.escape(kw), "", final_text, flags=_re2.IGNORECASE)
            final_text = _re2.sub(r"[ \t]{2,}", " ", final_text).strip()

        # Детектор рекламного поста — пропускаем если пост почти весь реклама
        # Используем pre_blacklist_text чтобы blacklist-удаления не влияли на детектор
        content_only = final_text.split("\n\n")[0] if "\n\n" in final_text else final_text
        if _is_mostly_ad(pre_blacklist_text, content_only):
            log.info(f"Source {source.name}: skipped ad post ({len(base_text.split())}w -> {len(content_only.split())}w)")
            continue

        draft = PostDraft(
            project_id=source.project_id,
            source_id=source.id,
            original_text=base_text,
            rewritten_text=final_text,
            media_url=post.get("media_url"),
            media_type=post.get("media_type"),
            source_post_id=post_id or None,
            status=PostStatus.PENDING_APPROVAL,
        )
        db_session.add(draft)
        existing_hashes.add(post["hash"])
        existing_hashes.add(norm_text_hash)  # нормализованный хеш тоже — для кросс-ранового дедупа
        existing_norm_hashes.add(norm_h)
        if post_id:
            existing_post_ids.add(post_id)
        new_count += 1

    # Сохраняем seen_post_ids в Source (последние 500) — независимо от PostDraft
    all_seen = list(existing_post_ids)[-500:]
    source.seen_post_ids = _json.dumps(all_seen)

    # Обновляем время последнего парсинга всегда (даже если нет новых постов)
    source.last_parsed_at = datetime.now(timezone.utc)
    if new_count > 0:
        source.total_collected = (source.total_collected or 0) + new_count
    await db_session.commit()
    if new_count > 0:
        log.info(f"Source {source.name}: +{new_count} new posts")

    return new_count


async def _refetch_post_media(
    http_session: aiohttp.ClientSession,
    source_post_id: str,
) -> tuple[str | None, str | None]:
    """Скрапит конкретный пост через embed URL чтобы получить свежий CDN URL медиа.
    source_post_id формат: 'channelname/123'
    Возвращает (media_url, media_type) или (None, None)."""
    try:
        if not source_post_id or "/" not in source_post_id:
            return None, None
        channel, post_num = source_post_id.rsplit("/", 1)
        if not channel or not post_num.isdigit():
            return None, None
        embed_url = f"https://t.me/{channel}/{post_num}?embed=1&single=1"
        async with http_session.get(
            embed_url,
            timeout=aiohttp.ClientTimeout(total=15),
            headers={"User-Agent": "Mozilla/5.0 (compatible; TelegramBot)"},
        ) as resp:
            if resp.status != 200:
                return None, None
            html = await resp.text()
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")
        # Фото
        photo_div = soup.find("a", class_="tgme_widget_message_photo_wrap")
        if photo_div:
            style = photo_div.get("style", "")
            m = re.search(r"url\(['\"]?(https?://[^'\")\s]+)['\"]?\)", style)
            if m:
                return m.group(1), "photo"
        # Видео/анимация
        video_wrap = soup.find("div", class_="tgme_widget_message_video_wrap")
        video_tag = video_wrap.find("video") if video_wrap else soup.find("video")
        if video_tag and video_tag.get("src"):
            mtype = "animation" if video_tag.has_attr("loop") else "video"
            return video_tag["src"], mtype
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
    return None, None


async def _upload_media_to_tg(
    bot,
    user_tg_id: int,
    data: bytes,
    mtype: str,
) -> str | None:
    """Загружает байты в Telegram, возвращает file_id. Сразу удаляет сообщение из чата."""
    from aiogram.types import BufferedInputFile
    sent = None
    try:
        if mtype == "video":
            sent = await bot.send_video(
                chat_id=user_tg_id,
                video=BufferedInputFile(data, filename="media.mp4"),
                disable_notification=True,
            )
            file_id = sent.video.file_id if sent and sent.video else None
        elif mtype == "animation":
            sent = await bot.send_animation(
                chat_id=user_tg_id,
                animation=BufferedInputFile(data, filename="media.mp4"),
                disable_notification=True,
            )
            file_id = sent.animation.file_id if sent and sent.animation else None
        else:
            sent = await bot.send_photo(
                chat_id=user_tg_id,
                photo=BufferedInputFile(data, filename="media.jpg"),
                disable_notification=True,
            )
            file_id = sent.photo[-1].file_id if sent and sent.photo else None
        return file_id
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
        return None
    finally:
        if sent:
            try:
                await bot.delete_message(chat_id=user_tg_id, message_id=sent.message_id)
            except Exception as _e:
                logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


async def _cache_draft_media(
    db_session: AsyncSession,
    bot,
    project_id: int,
    user_tg_id: int,
    http_session: aiohttp.ClientSession,
    logger: logging.Logger,
) -> None:
    """Скачивает медиа для ВСЕХ ожидающих черновиков проекта без custom_media.
    Если CDN URL протух (404) — пробует повторно скрапить пост через embed URL."""
    result = await db_session.execute(
        select(PostDraft).where(
            PostDraft.project_id == project_id,
            PostDraft.media_url.isnot(None),
            PostDraft.custom_media.is_(None),
            PostDraft.status == PostStatus.PENDING_APPROVAL,
        )
    )
    drafts = list(result.scalars().all())
    if not drafts:
        return

    changed = False
    for draft in drafts:
        if not draft.media_url:
            continue
        try:
            media_url = draft.media_url
            mtype = draft.media_type or "photo"

            # Шаг 1: пробуем скачать оригинальный URL
            data: bytes | None = None
            async with http_session.get(
                media_url,
                timeout=aiohttp.ClientTimeout(total=20),
                headers={"User-Agent": "Mozilla/5.0"},
            ) as resp:
                if resp.status == 200:
                    data = await resp.read()

            # Шаг 2: если не получилось — пробуем свежий URL через embed скрапинг
            if not data and draft.source_post_id:
                fresh_url, fresh_type = await _refetch_post_media(http_session, draft.source_post_id)
                if fresh_url:
                    async with http_session.get(
                        fresh_url,
                        timeout=aiohttp.ClientTimeout(total=20),
                        headers={"User-Agent": "Mozilla/5.0"},
                    ) as resp2:
                        if resp2.status == 200:
                            data = await resp2.read()
                            media_url = fresh_url
                            if fresh_type:
                                mtype = fresh_type
                            # Обновляем media_url в базе на свежий
                            draft.media_url = fresh_url
                            draft.media_type = mtype

            if not data:
                logger.debug(f"Media unavailable for draft {draft.id}, skipping")
                continue

            file_id = await _upload_media_to_tg(bot, user_tg_id, data, mtype)
            if file_id:
                draft.custom_media = file_id
                changed = True
                logger.info(f"Media cached for draft {draft.id} ({mtype})")

        except Exception as e:
            logger.debug(f"Media cache failed for draft {draft.id}: {e}")
            continue

    if changed:
        await db_session.commit()


async def run_parser(session_factory: async_sessionmaker, bot=None, admin_ids: Optional[list[int]] = None) -> None:
    logger = logging.getLogger(__name__)
    logger.info("Parser started")
    async with session_factory() as db_session:
        result = await db_session.execute(
            select(Source).where(Source.status == SourceStatus.ACTIVE)
        )
        sources = list(result.scalars().all())

    if not sources:
        return

    total_new = 0
    # Собираем новые посты по проектам для уведомлений юзерам
    new_by_project: dict[int, int] = {}
    # Сломанные источники: project_id -> [source_name]
    failed_by_project: dict[int, list[str]] = {}

    async with aiohttp.ClientSession() as http_session:
        for source in sources:
            async with session_factory() as db_session:
                result = await db_session.execute(select(Source).where(Source.id == source.id))
                fresh_source = result.scalar_one_or_none()
                if not fresh_source:
                    continue
                try:
                    user_groq_key: Optional[str] = None
                    proj_user = None
                    proj_result = await db_session.execute(
                        select(Project).where(Project.id == fresh_source.project_id)
                    )
                    proj = proj_result.scalar_one_or_none()
                    if proj:
                        user_result = await db_session.execute(
                            select(User).where(User.id == proj.user_id)
                        )
                        proj_user = user_result.scalar_one_or_none()
                        if proj_user:
                            user_groq_key = proj_user.groq_api_key or None

                    # Пропускаем источник если у пользователя нет Groq ключа
                    if not user_groq_key:
                        logger.debug(f"Source {fresh_source.name}: skipped — no Groq API key for user")
                        continue

                    count = await parse_source(db_session, fresh_source, http_session, user_groq_key=user_groq_key)
                    if count:
                        total_new += count
                        new_by_project[fresh_source.project_id] = new_by_project.get(fresh_source.project_id, 0) + count
                    elif fresh_source.source_type == SourceType.RSS:
                        logger.info(f"RSS {fresh_source.name}: 0 new posts")
                    # Кешируем медиа всех ожидающих черновиков (новых и старых с протухшим URL)
                    if bot and proj_user and proj_user.telegram_id:
                        try:
                            await _cache_draft_media(
                                db_session, bot,
                                fresh_source.project_id,
                                proj_user.telegram_id,
                                http_session, logger,
                            )
                        except Exception as _me:
                            logger.debug(f"Media cache error for project {fresh_source.project_id}: {_me}")

                    # Проверяем не сломан ли источник (нет постов >24ч)
                    if bot and fresh_source.last_parsed_at:
                        last_ok = fresh_source.last_parsed_at
                        if last_ok.tzinfo is None:
                            last_ok = last_ok.replace(tzinfo=timezone.utc)
                        # Если источник никогда не давал постов за всё время работы — не спамим
                        if fresh_source.total_collected and fresh_source.total_collected > 0:
                            hours_silent = (datetime.now(timezone.utc) - last_ok).total_seconds() / 3600
                            # Считаем "сломанным" если нет ответа >24ч
                            if hours_silent > 24 and count == 0:
                                pid = fresh_source.project_id
                                if pid not in failed_by_project:
                                    failed_by_project[pid] = []
                                failed_by_project[pid].append(fresh_source.name)

                except Exception as e:
                    logger.error(f"Error parsing {source.name} ({source.source_type}): {e}", exc_info=True)
            await asyncio.sleep(2)

    if not bot:
        return

    # Уведомляем admin
    if total_new > 0 and admin_ids:
        for admin_id in admin_ids:
            try:
                await bot.send_message(
                    admin_id,
                    f"🔔 <b>{total_new} новых постов</b> в очереди на проверку",
                    parse_mode="HTML",
                )
            except Exception as e:
                logger.error(f"Notify admin failed: {e}")

    # Уведомляем каждого юзера о новых постах в его очереди
    if new_by_project and not _maintenance.is_active():
        async with session_factory() as db_session:
            for project_id, count in new_by_project.items():
                try:
                    proj_res = await db_session.execute(select(Project).where(Project.id == project_id))
                    proj = proj_res.scalar_one_or_none()
                    if not proj:
                        continue
                    user_res = await db_session.execute(select(User).where(User.id == proj.user_id))
                    proj_user = user_res.scalar_one_or_none()
                    if not proj_user or (admin_ids and proj_user.telegram_id in admin_ids):
                        continue  # не дублируем уведомление для admin
                    # Показываем общее кол-во постов в очереди (не только новые)
                    total_pending = await db_session.scalar(
                        select(func.count(PostDraft.id)).where(
                            PostDraft.project_id == project_id,
                            PostDraft.status == PostStatus.PENDING_APPROVAL,
                        )
                    ) or count
                    word = "пост" if total_pending == 1 else "поста" if total_pending < 5 else "постов"
                    await bot.send_message(
                        proj_user.telegram_id,
                        f"🔔 <b>{total_pending} {word}</b> ожидают проверки в очереди\n"
                        f"Нажми 📝 Очередь постов чтобы просмотреть.",
                        parse_mode="HTML",
                    )
                except Exception as e:
                    logger.debug(f"Notify user queue failed: {e}")

    # Уведомляем юзеров о сломанных источниках (не чаще 1 раза в 24ч — контролируется через hours_silent)
    if failed_by_project:
        async with session_factory() as db_session:
            for project_id, source_names in failed_by_project.items():
                try:
                    proj_res = await db_session.execute(select(Project).where(Project.id == project_id))
                    proj = proj_res.scalar_one_or_none()
                    if not proj:
                        continue
                    user_res = await db_session.execute(select(User).where(User.id == proj.user_id))
                    proj_user = user_res.scalar_one_or_none()
                    if not proj_user:
                        continue
                    names = ", ".join(f"<b>{n}</b>" for n in source_names[:3])
                    await bot.send_message(
                        proj_user.telegram_id,
                        f"⚠️ Источник {names} не даёт новых постов уже 24 часа.\n"
                        f"Проверь что канал/RSS активен и доступен.",
                        parse_mode="HTML",
                    )
                except Exception as e:
                    logger.debug(f"Notify source fail failed: {e}")


async def initial_parse_source(source_id: int, session_factory: async_sessionmaker) -> int:
    async with session_factory() as db_session:
        result = await db_session.execute(select(Source).where(Source.id == source_id))
        source = result.scalar_one_or_none()
        if not source:
            return 0

        # Load user's Groq API key so AI rewriting works during initial parse
        user_groq_key: Optional[str] = None
        proj_result = await db_session.execute(select(Project).where(Project.id == source.project_id))
        proj = proj_result.scalar_one_or_none()
        if proj:
            user_result = await db_session.execute(select(User).where(User.id == proj.user_id))
            proj_user = user_result.scalar_one_or_none()
            if proj_user:
                user_groq_key = proj_user.groq_api_key or None

        async with aiohttp.ClientSession() as http_session:
            return await parse_source(db_session, source, http_session, is_initial=True, user_groq_key=user_groq_key)