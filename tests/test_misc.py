"""Тесты чистых функций: settings, TRON-утилиты."""
from decimal import Decimal

from app.config.settings import settings
from app.services.payment.tron import (
    _base58check_encode, trx_to_sun, usd_to_trx,
)


def test_super_admin_list_parsing():
    assert settings.super_admin_list == [111, 222]


def test_usd_to_trx():
    assert usd_to_trx(Decimal("1.20"), rate=Decimal("0.12")) == Decimal("10.00")


def test_trx_to_sun():
    assert trx_to_sun(Decimal("1")) == 1_000_000
    assert trx_to_sun(Decimal("0.5")) == 500_000


def test_base58check_known_prefix():
    # TRON-адреса (payload 0x41 + 20 байт) всегда начинаются с 'T'
    addr = _base58check_encode(b"\x41" + b"\x00" * 20)
    assert addr.startswith("T")
    assert 30 <= len(addr) <= 36
