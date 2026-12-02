"""
Content-бот — пакет хендлеров (бывший монолит content.py).

ВАЖНО: порядок импортов ниже определяет порядок регистрации хендлеров
в aiogram и не должен меняться без необходимости.
"""
from .base import router  # noqa: F401 — единый Router для всех подмодулей

from . import channels  # noqa: F401,E402
from . import sources_add  # noqa: F401,E402
from . import analytics  # noqa: F401,E402
from . import queue  # noqa: F401,E402
from . import sources_manage  # noqa: F401,E402
from . import settings_ui  # noqa: F401,E402
from . import digest  # noqa: F401,E402
from . import referral  # noqa: F401,E402
from . import post_buttons  # noqa: F401,E402

__all__ = ["router"]
