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


_CLEANUP_RULE = (
    "ОЧИСТКА — ПРИМЕНЯТЬ ВСЕГДА КО ВСЕМ СТИЛЯМ:\n"
    "• Убирай ВСЮ рекламу: спонсорские упоминания, промокоды, 'подписывайся на канал', "
    "'вступай к нам', партнёрские/аффилиатные ссылки, призывы к действию, 'жми', 'кликай'.\n"
    "• Убирай ВСЮ воду и мусор: 'По слухам', 'Как известно', 'Многие знают, что', "
    "'Эксперты говорят', повторяющиеся дисклеймеры ('не является финансовым советом'), "
    "расплывчатые вступления, воду в начале абзацев.\n"
    "• Убирай все ссылки t.me/..., все @упоминания, все хэштеги #..., "
    "все внешние URL кроме прямых новостных (никаких sponsored/partner ссылок).\n"
    "• Убирай строки-голосовалки: '❤️ — да, 👎 — нет', '✅ — согласен, ❌ — нет' и т.п.\n"
    "• Если после очистки осталось меньше 40% от оригинала "
    "(то есть 60%+ текста было рекламой/водой) — верни ПУСТУЮ строку \"\".\n"
)

_FORMATTING_RULE = (
    "ФОРМАТИРОВАНИЕ — ОБЯЗАТЕЛЬНАЯ СТРУКТУРА ДЛЯ ВСЕХ СТИЛЕЙ:\n"
    "• Строка 1: ЖИРНЫЙ заголовок — одно предложение с сутью новости/факта. "
    "Пример: '⚡️ <b>Биткоин достиг $90 000</b>' или "
    "'🎁 <b>Telegram подарки теперь можно купить за USDT</b>'. "
    "ОДИН релевантный эмодзи ставится ПЕРЕД <b>жирным</b> текстом.\n"
    "• Строка 2: ПУСТАЯ строка (разделитель).\n"
    "• Строки 3+: Тело поста — 2-5 предложений с самыми важными фактами. "
    "Каждый абзац максимум 2-3 предложения. Между абзацами — пустая строка.\n"
    "• НЕ добавляй футер, @канал, ссылки на источник — их добавит бот автоматически.\n"
    "• НИКОГДА не пиши пословно (по одному слову на строку). Всегда полные предложения на одной строке.\n"
    "• Используй ТОЛЬКО Telegram HTML: <b>, <i>, <u>, <s>, <code>, <pre>, <a href=\"...\">, <blockquote>. "
    "НИКАКОГО markdown (никаких **, *, _, ###).\n"
    "• Сохраняй осмысленные эмодзи из оригинала. Удаляй эмодзи-спам (5+ эмодзи подряд).\n"
    "• Максимум 800 токенов на выход.\n"
)


def _build_prompt(text: str, style: str = "news", custom_prompt: Optional[str] = None) -> str:
    style_instructions = {
        "copy": (
            "Сохрани 95% слов оригинала, замени только 2-3 слова на точные синонимы "
            "чтобы пост выглядел оригинальным. Структуру, факты, цифры, смысл — не трогай. "
            "ВАЖНО: всё равно применяй правила ОЧИСТКИ и ФОРМАТИРОВАНИЯ ниже — "
            "первая строка должна быть жирным заголовком с эмодзи, пустая строка, затем тело."
        ),
        "news": (
            "Перепиши текст как нейтральный новостной отчёт. Сохрани 80-90% слов оригинала. "
            "Меняй минимум — только явную рекламность, воду, неестественные формулировки. "
            "Все факты, цифры, названия — сохрани точно. "
            "ОБЯЗАТЕЛЬНО применяй формат: жирный заголовок с эмодзи → пустая строка → тело 2-5 предложений."
        ),
        "short": (
            "Сожми текст до жирного заголовка + максимум 3 коротких предложений. "
            "Оставляй только самое важное — ключевую новость, главные цифры, имена. "
            "Применяй формат: заголовок с эмодзи → пустая строка → 1-3 предложения."
        ),
        "viral": (
            "Перепиши заголовок в более цепляющем/кликбейтном стиле, но без жёлтого пиара — "
            "используй интригу, неожиданность, конкретику. Тело оставь близко к оригиналу. "
            "Применяй формат: цепляющий жирный заголовок с эмодзи → пустая строка → тело."
        ),
        "translate": (
            "Переведи текст на русский язык. ВСЕ числа, имена, названия проектов/компаний/монет "
            "сохрани точно как в оригинале (BTC, ETH, Binance, $90 000 и т.п.). "
            "Применяй формат: жирный заголовок с эмодзи → пустая строка → тело 2-5 предложений."
        ),
        "summarize": (
            "Сожми текст до жирного заголовка + 2-3 ключевых факта. "
            "Только самая важная информация, никакой воды. "
            "Применяй формат: заголовок с эмодзи → пустая строка → 2-3 предложения с фактами."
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
        "max_tokens": 800,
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