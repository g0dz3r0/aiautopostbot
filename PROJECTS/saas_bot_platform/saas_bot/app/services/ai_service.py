"""
AI Service — переписывание постов через OpenAI GPT.
Стили заточены под новостные Telegram каналы (NFT, крипта, подарки).
"""
import logging
from typing import Optional

import aiohttp

from app.config.settings import settings

logger = logging.getLogger(__name__)

STYLES = {
    "copy":      "Копировать",
    "news":      "Новостной",
    "short":     "Кратко",
    "viral":     "Виральный",
    "translate": "Перевод",
    "summarize": "Суммаризация",
}


def _count_words(text: str) -> int:
    return len(text.split())


def _build_prompt(text: str, style: str = "news", custom_prompt: Optional[str] = None) -> str:
    style_instructions = {
        "copy": (
            "Оставь текст почти без изменений — замени максимум 2-3 слова на синонимы "
            "чтобы пост выглядел оригинально. Не меняй структуру, факты, цифры и смысл. "
            "Сохрани все эмодзи и форматирование. "
            "Убери любую рекламу, хэштеги #AD/#реклама и ссылки на сторонние сайты."
        ),
        "news": (
            "Перепиши в стиле новостного Telegram канала. "
            "Структура: первая строка — <b>жирный заголовок</b> (суть новости одним предложением). "
            "Затем 2-4 строки с ключевыми фактами и цифрами. "
            "Добавь 1-2 релевантных эмодзи. Не добавляй лишних слов. "
            "Сохрани все цифры и названия проектов. "
            "ВАЖНО: убери любую рекламу, спонсоров, хэштеги #AD/#реклама, "
            "ссылки на сторонние сайты, призывы подписаться — оставь только новость."
        ),
        "short": (
            "Сократи текст до самой сути — только ключевые факты и цифры. "
            "Структура: <b>жирный заголовок</b> первой строкой, затем 2-3 предложения. "
            "Стиль сухой и информативный. "
            "Убери всю рекламу, хэштеги-спонсоры и ссылки на сторонние сайты."
        ),
        "viral": (
            "Перепиши чтобы зацепить читателя. "
            "Первая строка — <b>жирный интригующий заголовок</b>. "
            "Затем раскрой суть с деталями и цифрами. Используй эмодзи умеренно. "
            "Читатель должен получить реальную информацию. "
            "Убери всю рекламу, упоминания спонсоров и ссылки на сторонние сайты."
        ),
        "translate": (
            "Переведи текст на русский язык. "
            "Сохрани структуру, все цифры, названия проектов и эмодзи. "
            "Первая строка — <b>жирный заголовок</b> на русском. "
            "Пиши естественно, как для русскоязычного Telegram канала. "
            "Убери любую рекламу, хэштеги #AD и ссылки на сторонние сайты."
        ),
        "summarize": (
            "Сожми текст до краткой выжимки — максимум 3-5 предложений. "
            "Сохрани только самые важные факты, цифры и имена. "
            "Первая строка — <b>жирный заголовок</b> одним предложением. "
            "Убери всё лишнее: детали, примеры, повторения, рекламу."
        ),
    }

    # Если задан кастомный промпт — используем его вместо стандартного стиля
    if custom_prompt and custom_prompt.strip():
        instruction = custom_prompt.strip()
    else:
        instruction = style_instructions.get(style, style_instructions["news"])

    return (
        f"Ты редактор Telegram канала. {instruction}\n\n"
        f"ВСЕГДА убирай из текста: голосовалки, опросы, варианты ответов вида "
        f"'❤️ - да / 👎 - нет', '✅ - согласен / ❌ - нет', реакции как выборы, "
        f"строки начинающиеся с эмодзи + тире + текст ответа. Оставь только саму новость.\n\n"
        f"Текст:\n{text}\n\n"
        f"Верни ТОЛЬКО переработанный текст без пояснений и кавычек."
    )


async def rewrite_post(text: str, style: str = "news", custom_prompt: Optional[str] = None) -> Optional[str]:
    """Переписывает текст через OpenAI. Возвращает None если нет ключа или ошибка."""
    if not settings.openai_api_key:
        return None

    payload = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": _build_prompt(text, style, custom_prompt)}],
        "max_tokens": 1000,
        "temperature": 0.3 if style in ("copy", "news") else 0.5,
    }

    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "Content-Type": "application/json",
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                "https://api.openai.com/v1/chat/completions",
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status != 200:
                    err = await resp.text()
                    logger.error(f"OpenAI error {resp.status}: {err[:200]}")
                    return None
                data = await resp.json()
                result = data["choices"][0]["message"]["content"].strip()
                logger.info(f"AI [{style}]: {_count_words(text)}w -> {_count_words(result)}w")
                return result
    except Exception as e:
        logger.error(f"AI rewrite failed: {e}")
        return None


async def summarize_post(text: str) -> Optional[str]:
    """Сжимает длинный пост до краткой выжимки через OpenAI."""
    if not settings.openai_api_key:
        return None

    prompt = (
        "Сожми текст до краткой выжимки — максимум 3-5 предложений. "
        "Сохрани только самые важные факты, цифры и имена. "
        "Первая строка — <b>жирный заголовок</b> одним предложением. "
        "Убери всё лишнее: детали, примеры, повторения, рекламу.\n\n"
        f"Текст:\n{text}\n\n"
        "Верни ТОЛЬКО сжатый текст без пояснений и кавычек."
    )

    payload = {
        "model": "gpt-4o-mini",
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 400,
        "temperature": 0.3,
    }

    headers = {
        "Authorization": f"Bearer {settings.openai_api_key}",
        "Content-Type": "application/json",
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                "https://api.openai.com/v1/chat/completions",
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status != 200:
                    err = await resp.text()
                    logger.error(f"OpenAI summarize error {resp.status}: {err[:200]}")
                    return None
                data = await resp.json()
                result = data["choices"][0]["message"]["content"].strip()
                logger.info(f"AI [summarize]: {_count_words(text)}w -> {_count_words(result)}w")
                return result
    except Exception as e:
        logger.error(f"AI summarize failed: {e}")
        return None