"""
AI Service — переписывание постов через Groq (пользовательский ключ) или OpenAI (платформенный).
Groq API совместим с OpenAI — меняется только URL и модель.
"""
import logging
from typing import Optional

import aiohttp

from app.config.settings import settings

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "llama-3.3-70b-versatile"
OPENAI_API_URL = "https://api.openai.com/v1/chat/completions"
OPENAI_MODEL = "gpt-4o-mini"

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


_FORMATTING_RULE = (
    "ФОРМАТИРОВАНИЕ — СТРОГИЕ ПРАВИЛА:\n"
    "• Сохраняй ВСЕ HTML-теги Telegram оригинала в тех же местах: "
    "<b>жирный</b>, <i>курсив</i>, <u>подчёркнутый</u>, <s>зачёркнутый</s>, "
    "<code>код</code>, <blockquote>цитата</blockquote>, <a href=...>ссылка</a>.\n"
    "• Если в оригинале слово жирное — делай его жирным. "
    "Если в оригинале есть blockquote — сохрани blockquote на том же месте.\n"
    "• Сохраняй все эмодзи оригинала точно на тех же позициях.\n"
    "• ЧИТАЕМОСТЬ — ОБЯЗАТЕЛЬНО: Разбивай текст на короткие логические абзацы, "
    "разделённые пустой строкой (\\n\\n). Каждая самостоятельная мысль, факт или блок "
    "должен быть отдельным абзацем. Если исходный текст — сплошная стена без переносов, "
    "обязательно добавь разбивку по смыслу. Идеальный абзац — 1-3 предложения.\n"
    "• Если в тексте есть список, перечисление или несколько пунктов — каждый пункт "
    "с новой строки, можно добавить эмодзи-маркер (• или ➤ или ▪️) если их не было.\n"
    "• НЕ добавляй теги которых не было в оригинале (за исключением случаев когда это явно требует стиль).\n"
    "• НЕ ПЕРЕФРАЗИРУЙ — меняй минимум слов. Оригинальные слова и фразы лучше чем синонимы.\n"
)

_CLEANUP_RULE = (
    "ОЧИСТКА — ВСЕГДА:\n"
    "• Убери голосовалки, опросы, варианты ответов вида '❤️ - да / 👎 - нет', "
    "'✅ - согласен / ❌ - нет', строки с эмодзи + тире + вариант ответа.\n"
    "• Убери рекламу, спонсорские блоки, хэштеги #AD/#реклама/#спонсор, "
    "ссылки на сторонние сайты, все ссылки вида t.me/... и https://t.me/..., "
    "призывы 'подписаться', 'поставь лайк', 'перейди по ссылке'.\n"
    "• НЕ добавляй ссылки которых не было в оригинале.\n"
)


def _build_prompt(text: str, style: str = "news", custom_prompt: Optional[str] = None) -> str:
    style_instructions = {
        "copy": (
            "Скопируй пост почти дословно — замени максимум 2-3 слова на точные синонимы "
            "чтобы пост выглядел оригинальным. Структуру, факты, цифры, смысл и порядок "
            "предложений не меняй вообще. Результат должен быть практически идентичен оригиналу."
        ),
        "news": (
            "Минимально отредактируй текст под стиль новостного Telegram канала. "
            "ВАЖНО: оставляй 80-90% слов и предложений оригинала нетронутыми. "
            "Меняй только отдельные слова/фразы где есть явная рекламность или неестественность. "
            "Структуру, порядок предложений, все факты и цифры — не трогай вообще."
        ),
        "short": (
            "Сократи текст, убирая только явную воду и повторения. "
            "Остальные слова и предложения оставляй дословно — не перефразируй. "
            "Итог — укороченный оригинал, а не новый текст."
        ),
        "viral": (
            "Измени ТОЛЬКО первое предложение — сделай его более цепляющим. "
            "Весь остальной текст оставь дословно без изменений. "
            "Сохрани все факты, цифры и структуру."
        ),
        "translate": (
            "Переведи текст на русский язык максимально точно. "
            "Сохрани всю структуру, форматирование, цифры и названия проектов оригинала. "
            "Пиши естественно, как для русскоязычного Telegram канала."
        ),
        "summarize": (
            "Сожми текст до краткой выжимки — максимум 3-5 предложений. "
            "Сохрани ключевые факты, цифры, имена и форматирование из оригинала. "
            "Убери только детали и повторения."
        ),
    }

    # Если задан кастомный промпт — используем его вместо стандартного стиля
    if custom_prompt and custom_prompt.strip():
        instruction = custom_prompt.strip()
    else:
        instruction = style_instructions.get(style, style_instructions["news"])

    return (
        f"Ты редактор Telegram канала.\n\n"
        f"ЗАДАЧА: {instruction}\n\n"
        f"{_FORMATTING_RULE}\n"
        f"{_CLEANUP_RULE}\n"
        f"Текст оригинала:\n{text}\n\n"
        f"Верни ТОЛЬКО переработанный текст без пояснений и кавычек."
    )


def _resolve_api(user_groq_key: Optional[str]) -> tuple[str, str, str]:
    """Возвращает (url, model, api_key) для запроса.
    Приоритет: пользовательский Groq key → платформенный OpenAI key.
    """
    if user_groq_key:
        return GROQ_API_URL, GROQ_MODEL, user_groq_key
    if settings.openai_api_key:
        return OPENAI_API_URL, OPENAI_MODEL, settings.openai_api_key
    return "", "", ""


async def rewrite_post(
    text: str,
    style: str = "news",
    custom_prompt: Optional[str] = None,
    user_groq_key: Optional[str] = None,
) -> Optional[str]:
    """Переписывает текст через Groq (user key) или OpenAI (platform key).
    Возвращает None если нет ключа или ошибка.
    """
    api_url, model, api_key = _resolve_api(user_groq_key)
    if not api_key:
        return None

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": _build_prompt(text, style, custom_prompt)}],
        "max_tokens": 1000,
        "temperature": 0.1 if style in ("copy", "news") else 0.3,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    import asyncio as _asyncio
    last_error: Optional[Exception] = None
    for attempt in range(3):
        if attempt > 0:
            await _asyncio.sleep(1)
        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    api_url,
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status != 200:
                        err = await resp.text()
                        logger.error(f"AI error {resp.status} (attempt {attempt+1}/3): {err[:200]}")
                        last_error = Exception(f"status {resp.status}")
                        continue
                    data = await resp.json()
                    result = data["choices"][0]["message"]["content"].strip()
                    provider = "Groq" if user_groq_key else "OpenAI"
                    logger.info(f"AI [{style}] via {provider}: {_count_words(text)}w -> {_count_words(result)}w")
                    return result
        except Exception as e:
            logger.error(f"AI rewrite failed (attempt {attempt+1}/3): {e}")
            last_error = e
    logger.error(f"AI rewrite gave up after 3 attempts. Last error: {last_error}")
    return None


async def summarize_post(text: str, user_groq_key: Optional[str] = None) -> Optional[str]:
    """Сжимает длинный пост до краткой выжимки."""
    api_url, model, api_key = _resolve_api(user_groq_key)
    if not api_key:
        return None

    prompt = (
        "Ты редактор Telegram канала.\n\n"
        "ЗАДАЧА: Сожми текст до краткой выжимки — максимум 3-5 предложений. "
        "Сохрани ключевые факты, цифры, имена и HTML-форматирование из оригинала. "
        "Разбей на абзацы если предложений больше двух.\n\n"
        f"{_FORMATTING_RULE}\n"
        f"{_CLEANUP_RULE}\n"
        f"Текст оригинала:\n{text}\n\n"
        "Верни ТОЛЬКО сжатый текст без пояснений и кавычек."
    )

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 400,
        "temperature": 0.3,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                api_url,
                json=payload,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=30),
            ) as resp:
                if resp.status != 200:
                    err = await resp.text()
                    logger.error(f"AI summarize error {resp.status}: {err[:200]}")
                    return None
                data = await resp.json()
                result = data["choices"][0]["message"]["content"].strip()
                logger.info(f"AI [summarize]: {_count_words(text)}w -> {_count_words(result)}w")
                return result
    except Exception as e:
        logger.error(f"AI summarize failed: {e}")
        return None


async def validate_groq_key(api_key: str) -> bool:
    """Проверяет что Groq API key рабочий (отправляет минимальный запрос)."""
    payload = {
        "model": GROQ_MODEL,
        "messages": [{"role": "user", "content": "1"}],
        "max_tokens": 1,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(
                GROQ_API_URL, json=payload, headers=headers,
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                return resp.status == 200
    except Exception:
        return False