"""
JWT-based auth через Telegram Login Widget.
Пользователь логинится через Telegram → получает JWT токен → используется в API.
"""
import hashlib
import hmac
import time
from typing import Optional

import jwt  # PyJWT
from fastapi import Cookie, HTTPException, Request

from app.config.settings import settings

ALGORITHM = "HS256"
TOKEN_EXPIRE = 60 * 60 * 24  # 24 часа


def _secret_key() -> str:
    return settings.jwt_secret_key


def verify_telegram_auth(data: dict) -> bool:
    """Проверяет подпись от Telegram Login Widget."""
    check_hash = data.pop("hash", None)
    if not check_hash:
        return False
    # Проверяем что не устарело (1 час)
    if abs(time.time() - int(data.get("auth_date", 0))) > 3600:
        return False
    data_check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hashlib.sha256(settings.bot_token.encode()).digest()
    computed = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(computed, check_hash)


def create_token(telegram_id: int) -> str:
    payload = {"sub": str(telegram_id), "exp": int(time.time()) + TOKEN_EXPIRE}
    return jwt.encode(payload, _secret_key(), algorithm=ALGORITHM)


def decode_token(token: str) -> Optional[int]:
    try:
        payload = jwt.decode(token, _secret_key(), algorithms=[ALGORITHM])
        return int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        return None


async def get_current_telegram_id(request: Request) -> int:
    # Support both cookie and Authorization: Bearer <token>
    token = request.cookies.get("auth_token")
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")
    telegram_id = decode_token(token)
    if not telegram_id:
        raise HTTPException(status_code=401, detail="Invalid token")
    return telegram_id