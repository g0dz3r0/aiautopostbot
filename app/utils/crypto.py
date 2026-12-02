"""
Encryption-at-rest для чувствительных полей БД (Fernet / AES-128-CBC + HMAC).

Использование в моделях:
    from app.utils.crypto import EncryptedText
    userbot_session: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)

Ключ берётся из settings.encryption_key (env ENCRYPTION_KEY).
Если не задан — детерминированно выводится из bot_token (лучше задать явно!).

Обратная совместимость: старые plaintext-значения читаются как есть
и будут зашифрованы при следующей записи.
"""
import base64
import hashlib
import logging
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

log = logging.getLogger(__name__)

_PREFIX = "enc:v1:"  # маркер зашифрованного значения


def _fernet() -> Fernet:
    from app.config.settings import settings
    raw = settings.encryption_key or f"derived:{settings.bot_token}:enc:v1"
    key = base64.urlsafe_b64encode(hashlib.sha256(raw.encode()).digest())
    return Fernet(key)


def encrypt_str(value: str) -> str:
    return _PREFIX + _fernet().encrypt(value.encode()).decode()


def decrypt_str(value: str) -> str:
    """Расшифровывает значение. Plaintext (legacy) возвращается как есть."""
    if not value.startswith(_PREFIX):
        return value  # legacy plaintext
    try:
        return _fernet().decrypt(value[len(_PREFIX):].encode()).decode()
    except InvalidToken:
        log.error("Failed to decrypt value (wrong ENCRYPTION_KEY?)")
        raise


class EncryptedText(TypeDecorator):
    """Прозрачное шифрование строковой колонки (хранится как TEXT)."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: Optional[str], dialect) -> Optional[str]:
        if value is None or value == "":
            return value
        return encrypt_str(value)

    def process_result_value(self, value: Optional[str], dialect) -> Optional[str]:
        if value is None or value == "":
            return value
        return decrypt_str(value)
