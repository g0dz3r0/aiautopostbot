"""Тесты JWT-аутентификации веб-дашборда (app/web/auth.py, PyJWT)."""
import hashlib
import hmac
import time

import jwt as pyjwt

from app.config.settings import settings
from app.web.auth import ALGORITHM, create_token, decode_token, verify_telegram_auth


def test_token_roundtrip():
    token = create_token(42)
    assert decode_token(token) == 42


def test_invalid_token():
    assert decode_token("garbage.token.here") is None


def test_expired_token():
    expired = pyjwt.encode(
        {"sub": "42", "exp": int(time.time()) - 10},
        settings.jwt_secret_key,
        algorithm=ALGORITHM,
    )
    assert decode_token(expired) is None


def test_wrong_signature():
    forged = pyjwt.encode(
        {"sub": "42", "exp": int(time.time()) + 3600},
        "attacker-secret",
        algorithm=ALGORITHM,
    )
    assert decode_token(forged) is None


def _sign_telegram(data: dict) -> str:
    check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hashlib.sha256(settings.bot_token.encode()).digest()
    return hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()


def test_telegram_auth_valid():
    data = {"id": "42", "first_name": "Test", "auth_date": str(int(time.time()))}
    data["hash"] = _sign_telegram(dict(data))
    assert verify_telegram_auth(data) is True


def test_telegram_auth_bad_hash():
    data = {"id": "42", "auth_date": str(int(time.time())), "hash": "0" * 64}
    assert verify_telegram_auth(data) is False


def test_telegram_auth_stale():
    data = {"id": "42", "auth_date": str(int(time.time()) - 7200)}
    data["hash"] = _sign_telegram(dict(data))
    assert verify_telegram_auth(data) is False
