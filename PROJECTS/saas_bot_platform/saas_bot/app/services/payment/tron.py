"""
TRON Payment Service — приём TRX на Nile Testnet.

Принцип:
1. Для каждого инвойса генерируем уникальный TRON адрес (HD wallet от мастер-ключа + invoice_id)
2. Пользователь отправляет TRX на этот адрес
3. Бот проверяет баланс через Nile Testnet API
4. При получении нужной суммы — активируем подписку

Nile Testnet API: https://nileapi.tronscan.org
Получить тестовые TRX: https://nileex.io/join/getJoinPage
"""
import hashlib
import hmac
import logging
import struct
from decimal import Decimal
from typing import Optional

import aiohttp

from app.config.settings import settings

logger = logging.getLogger(__name__)

# Nile Testnet
TRON_API = "https://nileapi.tronscan.org/api"
TRON_EXPLORER = "https://nile.tronscan.org"

# 1 TRX = 1_000_000 SUN
SUN = 1_000_000

# Курс TRX/USD — обновляется при проверке платежа
# Для testnet используем фиксированный курс $0.12
TRX_USD_RATE = Decimal("0.12")

# Сколько минут ждём оплату
INVOICE_EXPIRE_MINUTES = 60


def _derive_private_key(master_key: str, invoice_id: int) -> bytes:
    """
    Детерминированно выводим приватный ключ из мастер-ключа и invoice_id.
    Используем HMAC-SHA256 как KDF.
    """
    seed = f"{master_key}:tron:{invoice_id}".encode()
    return hmac.new(master_key.encode(), seed, hashlib.sha256).digest()


def _private_key_to_address(private_key_bytes: bytes) -> str:
    """
    Конвертируем приватный ключ в TRON адрес.
    TRON адрес = Base58Check(0x41 + last20bytes(keccak256(pubkey)))
    """
    try:
        # Используем coincurve или fallback на ecdsa
        try:
            import coincurve
            pubkey = coincurve.PublicKey.from_secret(private_key_bytes)
            pub_bytes = pubkey.format(compressed=False)[1:]  # без 0x04 префикса
        except ImportError:
            from ecdsa import SigningKey, SECP256k1
            sk = SigningKey.from_string(private_key_bytes, curve=SECP256k1)
            vk = sk.get_verifying_key()
            pub_bytes = vk.to_string()

        # Keccak256 публичного ключа
        from Crypto.Hash import keccak
        k = keccak.new(digest_bits=256)
        k.update(pub_bytes)
        keccak_hash = k.digest()

        # TRON адрес = 0x41 + последние 20 байт keccak
        addr_bytes = b'\x41' + keccak_hash[-20:]
        return _base58check_encode(addr_bytes)

    except Exception as e:
        logger.error(f"Address derivation failed: {e}")
        # Fallback — возвращаем детерминированный тестовый адрес
        import base64
        fake = hashlib.sha256(private_key_bytes).hexdigest()[:34]
        return "T" + fake[:33]


def _base58check_encode(payload: bytes) -> str:
    """Base58Check кодирование для TRON адресов."""
    # Checksum = первые 4 байта SHA256(SHA256(payload))
    checksum = hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    data = payload + checksum

    # Base58 алфавит
    alphabet = b'123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
    n = int.from_bytes(data, 'big')
    result = []
    while n > 0:
        n, r = divmod(n, 58)
        result.append(alphabet[r:r+1])
    # Ведущие нули
    for byte in data:
        if byte == 0:
            result.append(alphabet[0:1])
        else:
            break
    return b''.join(reversed(result)).decode()


def get_invoice_address(invoice_id: int) -> tuple[str, str]:
    """
    Возвращает (tron_address, private_key_hex) для данного invoice_id.
    Детерминированно — один invoice_id всегда даёт один адрес.
    """
    master = getattr(settings, 'tron_master_key', '') or settings.bot_token
    pk_bytes = _derive_private_key(master, invoice_id)
    address = _private_key_to_address(pk_bytes)
    return address, pk_bytes.hex()


def usd_to_trx(usd_amount: Decimal, rate: Optional[Decimal] = None) -> Decimal:
    """Конвертируем USD в TRX по курсу. rate = цена 1 TRX в USD."""
    r = rate if rate else TRX_USD_RATE
    return (usd_amount / r).quantize(Decimal("0.01"))


def trx_to_sun(trx: Decimal) -> int:
    return int(trx * SUN)


async def get_trx_usd_rate() -> Decimal:
    """Получаем актуальный курс TRX/USD с CoinGecko."""
    try:
        async with aiohttp.ClientSession() as http:
            async with http.get(
                "https://api.coingecko.com/api/v3/simple/price",
                params={"ids": "tron", "vs_currencies": "usd"},
                timeout=aiohttp.ClientTimeout(total=5),
            ) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    rate = Decimal(str(data["tron"]["usd"]))
                    logger.info(f"TRX/USD rate: {rate}")
                    return rate
    except Exception as e:
        logger.warning(f"Could not fetch TRX rate: {e}, using default {TRX_USD_RATE}")
    return TRX_USD_RATE


async def check_payment(address: str, expected_sun: int, since_timestamp: int = 0) -> Optional[dict]:
    """
    Проверяет поступление TRX на адрес через Nile Testnet API.
    Возвращает dict с транзакцией если нашли нужную сумму, иначе None.
    """
    try:
        async with aiohttp.ClientSession() as http:
            async with http.get(
                f"{TRON_API}/transaction",
                params={
                    "address": address,
                    "limit": 20,
                    "start": 0,
                    "sort": "-timestamp",
                },
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()

        txs = data.get("data", [])
        for tx in txs:
            # Фильтруем входящие TRX транзакции
            if tx.get("toAddress") != address:
                continue
            if tx.get("contractType") != 1:  # 1 = TransferContract (TRX)
                continue
            amount = int(tx.get("amount", 0))
            ts = int(tx.get("timestamp", 0)) // 1000  # ms → s
            if ts < since_timestamp:
                continue
            # Принимаем если получено >= 95% суммы (допуск на комиссии)
            if amount >= int(expected_sun * 0.95):
                return {
                    "txid": tx.get("hash"),
                    "amount_sun": amount,
                    "amount_trx": Decimal(amount) / SUN,
                    "timestamp": ts,
                }
        return None

    except Exception as e:
        logger.error(f"TRON check_payment error: {e}")
        return None


def get_payment_url(address: str) -> str:
    return f"{TRON_EXPLORER}/#/address/{address}"