"""Тесты шифрования чувствительных полей (app/utils/crypto.py)."""
from app.utils.crypto import _PREFIX, decrypt_str, encrypt_str


def test_roundtrip():
    plain = "1BVtsOI...pyrogram-session-string...xyz"
    enc = encrypt_str(plain)
    assert enc != plain
    assert enc.startswith(_PREFIX)
    assert decrypt_str(enc) == plain


def test_legacy_plaintext_passthrough():
    # Старые незашифрованные значения читаются как есть
    assert decrypt_str("gsk_legacy_groq_key") == "gsk_legacy_groq_key"


def test_unicode():
    plain = "ключ-с-юникодом-🔐"
    assert decrypt_str(encrypt_str(plain)) == plain


def test_encrypt_is_salted():
    # Fernet использует случайный IV — два шифрования дают разные токены
    assert encrypt_str("same") != encrypt_str("same")
