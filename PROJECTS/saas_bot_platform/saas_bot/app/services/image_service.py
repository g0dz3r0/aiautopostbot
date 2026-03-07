"""
Image Service — обработка фото перед публикацией.
- Автоматическое обнаружение и обрезка однотонных полос (водяные знаки снизу/сверху)
- Принудительная обрезка снизу на заданный %
- Добавление собственного текстового водяного знака
"""
import io
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# Порог однотонности полосы (0-255): чем ниже — тем строже
_UNIFORMITY_THRESHOLD = 30
# Максимальная высота полосы для автодетекта (% от высоты фото)
_MAX_STRIP_PERCENT = 20
# Минимальная ширина полосы для обнаружения (% от ширины)
_MIN_STRIP_WIDTH_PERCENT = 70


def _is_uniform_strip(pixels, width: int, start_y: int, end_y: int) -> bool:
    """Проверяет, является ли горизонтальная полоса однотонной (логотип/фон)."""
    sample_x = [int(width * i / 8) for i in range(1, 8)]
    colors = []
    for y in range(start_y, end_y):
        for x in sample_x:
            try:
                px = pixels[x, y]
                if isinstance(px, (list, tuple)):
                    colors.append(px[:3])
                else:
                    colors.append((px, px, px))
            except Exception:
                pass

    if not colors:
        return False

    # Проверяем разброс цветов — если небольшой, полоса однотонная
    for channel in range(3):
        vals = [c[channel] for c in colors if len(c) > channel]
        if not vals:
            continue
        if max(vals) - min(vals) > _UNIFORMITY_THRESHOLD:
            return False
    return True


def process_image(
    image_bytes: bytes,
    watermark_text: Optional[str] = None,
    crop_bottom_percent: int = 0,
) -> bytes:
    """
    Обрабатывает изображение:
    1. Автодетект и обрезка однотонных полос снизу (логотипы источников)
    2. Принудительная обрезка снизу на crop_bottom_percent %
    3. Добавление текстового водяного знака
    """
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        logger.warning("Pillow not installed — image processing skipped")
        return image_bytes

    try:
        img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
        w, h = img.size

        # ── 1. Автодетект однотонной полосы снизу ──
        pixels = img.load()
        strip_height = 0
        max_strip = int(h * _MAX_STRIP_PERCENT / 100)

        # Проверяем полосы снизу вверх (по 2px за раз)
        for strip_end in range(h, h - max_strip, -2):
            strip_start = strip_end - 2
            if strip_start < 0:
                break
            if _is_uniform_strip(pixels, w, strip_start, strip_end):
                strip_height = h - strip_start
            else:
                break

        # ── 2. Принудительная обрезка снизу ──
        forced_crop = int(h * crop_bottom_percent / 100)
        total_crop = max(strip_height, forced_crop)

        if total_crop > 0:
            img = img.crop((0, 0, w, h - total_crop))
            w, h = img.size
            logger.info(f"Image cropped: {total_crop}px from bottom (auto={strip_height}, forced={forced_crop})")

        # ── 3. Водяной знак — pill badge внизу по центру ──
        if watermark_text and watermark_text.strip():
            img = img.convert("RGBA")
            overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(overlay)

            # Размер шрифта — ~3.5% высоты
            font_size = max(16, int(h * 0.038))
            font = None
            font_paths = [
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
                "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
            ]
            for fp in font_paths:
                try:
                    font = ImageFont.truetype(fp, font_size)
                    break
                except Exception:
                    pass
            if font is None:
                font = ImageFont.load_default()  # type: ignore[assignment]

            text = watermark_text.strip()
            bbox = draw.textbbox((0, 0), text, font=font)
            text_w = bbox[2] - bbox[0]
            text_h = bbox[3] - bbox[1]

            # Отступы внутри pill
            pad_x = int(font_size * 1.1)
            pad_y = int(font_size * 0.55)
            pill_w = text_w + pad_x * 2
            pill_h = text_h + pad_y * 2

            # Позиция — по центру, отступ снизу 3%
            bottom_margin = max(12, int(h * 0.03))
            pill_x = (w - pill_w) // 2
            pill_y = h - pill_h - bottom_margin

            # Радиус скругления — половина высоты pill (полная капсула)
            radius = pill_h // 2

            # Рисуем полупрозрачный тёмный фон (pill)
            def _draw_pill(drw: ImageDraw.ImageDraw, x0: int, y0: int, x1: int, y1: int, r: int, fill: tuple) -> None:  # type: ignore[type-arg]
                drw.ellipse((x0, y0, x0 + 2 * r, y1), fill=fill)
                drw.ellipse((x1 - 2 * r, y0, x1, y1), fill=fill)
                drw.rectangle((x0 + r, y0, x1 - r, y1), fill=fill)

            _draw_pill(draw, int(pill_x), int(pill_y), int(pill_x + pill_w), int(pill_y + pill_h), int(radius), (0, 0, 0, 160))

            # Текст по центру pill
            text_x = pill_x + (pill_w - text_w) // 2
            text_y = pill_y + (pill_h - text_h) // 2

            # Лёгкая тень
            draw.text((text_x + 1, text_y + 1), text, font=font, fill=(0, 0, 0, 120))
            # Белый текст
            draw.text((text_x, text_y), text, font=font, fill=(255, 255, 255, 235))

            img = Image.alpha_composite(img, overlay)

        # ── Конвертируем в JPEG для Telegram ──
        output = io.BytesIO()
        img.convert("RGB").save(output, format="JPEG", quality=92)
        return output.getvalue()

    except Exception as e:
        logger.error(f"Image processing error: {e}")
        return image_bytes  # возвращаем оригинал если что-то пошло не так