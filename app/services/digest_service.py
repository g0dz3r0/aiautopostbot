"""Daily Digest Service — ежедневные автопосты (крипта, новости, кастом)."""
from __future__ import annotations

import io
import json
import logging
from datetime import datetime, timezone
from typing import Optional

import aiohttp
from aiogram import Bot
from aiogram.types import BufferedInputFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.db.models import DailyDigest, Project


logger = logging.getLogger(__name__)


_COINS = [
    ("bitcoin", "BTC"),
    ("ethereum", "ETH"),
    ("toncoin", "TON"),
    ("solana", "SOL"),
    ("binancecoin", "BNB"),
]


async def fetch_crypto_prices() -> dict:
    """Получает цены и Fear & Greed index. Возвращает {} при ошибках сети."""
    result: dict = {"prices": {}, "fng": None}
    coin_ids = ",".join(c[0] for c in _COINS)
    url = (
        "https://api.coingecko.com/api/v3/simple/price"
        f"?ids={coin_ids}&vs_currencies=usd&include_24hr_change=true"
    )
    try:
        async with aiohttp.ClientSession() as http:
            async with http.get(url, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                if resp.status == 200:
                    result["prices"] = await resp.json()
                else:
                    logger.warning(f"CoinGecko {resp.status}")
            try:
                async with http.get(
                    "https://api.alternative.me/fng/?limit=1",
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as fng_resp:
                    if fng_resp.status == 200:
                        fdata = await fng_resp.json()
                        if fdata.get("data"):
                            result["fng"] = fdata["data"][0]
            except Exception as fng_err:
                logger.warning(f"FNG fetch error: {fng_err}")
    except Exception as e:
        logger.error(f"Crypto digest fetch error: {e}")
    return result


def _fmt_change(pct: Optional[float]) -> str:
    if pct is None:
        return ""
    arrow = "📈" if pct >= 0 else "📉"
    sign = "+" if pct >= 0 else ""
    return f" {arrow} {sign}{pct:.2f}%"


def _fmt_price(usd: Optional[float]) -> str:
    if usd is None:
        return "—"
    if usd >= 1000:
        return f"${usd:,.0f}"
    if usd >= 1:
        return f"${usd:,.2f}"
    return f"${usd:.4f}"


async def build_digest_text(data: dict, digest: DailyDigest) -> str:
    """Собирает текст дайджеста в Telegram HTML."""
    today = datetime.now(timezone.utc).strftime("%d.%m.%Y")
    if digest.digest_type == "custom" and digest.custom_template:
        text = digest.custom_template
        if digest.footer_text:
            text += f"\n\n{digest.footer_text}"
        return text

    if digest.digest_type == "news":
        header = f"📰 <b>Новостной дайджест — {today}</b>\n\n"
        body = "<i>Сегодня новостей нет (фича в разработке).</i>"
        if digest.footer_text:
            return f"{header}{body}\n\n{digest.footer_text}"
        return f"{header}{body}"

    # crypto (default)
    prices = data.get("prices") or {}
    lines = [f"⚡️ <b>Крипто дайджест — {today}</b>", "", "📊 <b>Цены:</b>"]
    for cid, sym in _COINS:
        p = prices.get(cid) or {}
        usd = p.get("usd")
        chg = p.get("usd_24h_change")
        lines.append(f"{sym}: {_fmt_price(usd)}{_fmt_change(chg)}")

    fng = data.get("fng")
    if fng:
        val = fng.get("value", "?")
        cls = fng.get("value_classification", "")
        cls_ru = {
            "Extreme Fear": "Крайний страх",
            "Fear": "Страх",
            "Neutral": "Нейтрально",
            "Greed": "Жадность",
            "Extreme Greed": "Крайняя жадность",
        }.get(cls, cls)
        lines.append("")
        lines.append(f"😱 <b>Индекс страха и жадности:</b> {val} — {cls_ru}")

    if digest.footer_text:
        lines.append("")
        lines.append(digest.footer_text)

    return "\n".join(lines)


async def build_digest_image(data: dict, title: str, footer: Optional[str]) -> Optional[bytes]:
    """Рендерит 1080x1080 карточку с ценами и FNG. Возвращает PNG bytes или None."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return None
    try:
        W, H = 1080, 1080
        img = Image.new("RGB", (W, H), (13, 17, 23))
        draw = ImageDraw.Draw(img)

        # Градиентный фон
        top = (13, 17, 23)
        bot = (26, 31, 46)
        for y in range(H):
            t = y / H
            r = int(top[0] + (bot[0] - top[0]) * t)
            g = int(top[1] + (bot[1] - top[1]) * t)
            b = int(top[2] + (bot[2] - top[2]) * t)
            draw.line([(0, y), (W, y)], fill=(r, g, b))

        from app.services.image_service import _find_system_font
        font_path = _find_system_font()

        def _font(size: int):
            if font_path:
                try:
                    return ImageFont.truetype(font_path, size)
                except Exception as _e:
                    logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
            try:
                return ImageFont.load_default(size=size)  # type: ignore[call-arg]
            except TypeError:
                return ImageFont.load_default()

        title_font = _font(54)
        price_font = _font(44)
        small_font = _font(32)

        draw.text((60, 60), title, font=title_font, fill=(255, 255, 255))

        y = 200
        prices = data.get("prices") or {}
        for cid, sym in _COINS:
            p = prices.get(cid) or {}
            usd = p.get("usd")
            chg = p.get("usd_24h_change")
            price_text = f"{sym}  {_fmt_price(usd)}"
            draw.text((60, y), price_text, font=price_font, fill=(240, 240, 245))
            if chg is not None:
                color = (80, 220, 120) if chg >= 0 else (230, 90, 90)
                sign = "+" if chg >= 0 else ""
                draw.text((600, y), f"{sign}{chg:.2f}%", font=price_font, fill=color)
            y += 90

        fng = data.get("fng")
        if fng:
            y += 60
            val = fng.get("value", "?")
            cls = fng.get("value_classification", "")
            draw.text((60, y), f"Fear & Greed: {val} — {cls}", font=small_font, fill=(200, 200, 210))

        if footer:
            draw.text((60, H - 80), footer[:80], font=small_font, fill=(160, 160, 170))

        out = io.BytesIO()
        img.save(out, format="PNG", optimize=True)
        return out.getvalue()
    except Exception as e:
        logger.error(f"Digest image render error: {e}")
        return None


def _parse_channels(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    try:
        v = json.loads(raw)
        if isinstance(v, list):
            return [str(x) for x in v]
        if isinstance(v, str):
            return [v]
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
    return []


def _window_matches(post_time: str, local_now: datetime, window_min: int = 7) -> bool:
    try:
        h, m = map(int, post_time.split(":"))
    except Exception:
        return False
    now_minutes = local_now.hour * 60 + local_now.minute
    target = h * 60 + m
    diff = (now_minutes - target) % (24 * 60)
    return diff < window_min


async def send_daily_digests(bot: Bot, session_factory: async_sessionmaker) -> int:
    """Проверяет все enabled дайджесты и отправляет те, чьё post_time попадает в текущее окно."""
    sent = 0
    async with session_factory() as session:
        result = await session.execute(select(DailyDigest).where(DailyDigest.is_enabled == True))
        digests = list(result.scalars().all())

    if not digests:
        return 0

    # Кешируем crypto data один раз на запуск
    crypto_data_cache: Optional[dict] = None

    for digest in digests:
        try:
            async with session_factory() as session:
                proj = await session.get(Project, digest.project_id)
                if not proj:
                    continue
                from app.services.publisher_service import _project_local_now as _pln
                local_now = _pln(
                    utc_offset=getattr(proj, "schedule_utc_offset", 3),
                    tz_name=getattr(proj, "timezone_name", None),
                )
                if not _window_matches(digest.post_time, local_now):
                    continue
                today_key = local_now.strftime("%Y-%m-%d")
                if digest.last_sent_date == today_key:
                    continue  # уже отправлен сегодня

                channels = _parse_channels(digest.target_channels)
                if not channels and proj.telegram_channel_id:
                    channels = _parse_channels(proj.telegram_channel_id) or [proj.telegram_channel_id]
                if not channels:
                    logger.info(f"Digest {digest.id}: no target channels")
                    continue

                if digest.digest_type == "crypto":
                    if crypto_data_cache is None:
                        crypto_data_cache = await fetch_crypto_prices()
                    data = crypto_data_cache
                else:
                    data = {}

                text = await build_digest_text(data, digest)

                image_bytes: Optional[bytes] = None
                if digest.digest_type == "crypto":
                    title = f"📊 Крипто дайджест — {local_now.strftime('%d.%m.%Y')}"
                    image_bytes = await build_digest_image(data, title, digest.footer_text)

                any_sent = False
                for ch in channels:
                    try:
                        if image_bytes:
                            await bot.send_photo(
                                chat_id=ch,
                                photo=BufferedInputFile(image_bytes, filename="digest.png"),
                                caption=text[:1024],
                                parse_mode="HTML",
                            )
                        else:
                            await bot.send_message(chat_id=ch, text=text, parse_mode="HTML")
                        any_sent = True
                    except Exception as ch_err:
                        logger.error(f"Digest {digest.id} send to {ch} failed: {ch_err}")

                if any_sent:
                    # commit last_sent_date
                    fresh = await session.get(DailyDigest, digest.id)
                    if fresh:
                        fresh.last_sent_date = today_key
                        await session.commit()
                    sent += 1
        except Exception as e:
            logger.error(f"Digest {digest.id} error: {e}")

    return sent
