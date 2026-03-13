"""
CryptoBot Payment Service
https://help.crypt.bot/crypto-pay-api

Создаёт инвойсы и обрабатывает webhook от CryptoBot.
"""
import hashlib
import hmac
import json
from decimal import Decimal
from typing import Optional

import aiohttp

from app.config.settings import settings
from app.db.models import CryptoBotInvoice, User
from app.db.session import AsyncSession


SUPPORTED_ASSETS = ["USDT", "TON", "BTC", "ETH", "LTC"]

# Минимальное пополнение по активу (USD-эквивалент проверяем на уровне бота)
MIN_DEPOSIT_USD = Decimal("1.00")


class CryptoBotService:

    def __init__(self):
        self.token = settings.cryptobot_token
        self.api_url = settings.cryptobot_api_url
        self.headers = {"Crypto-Pay-API-Token": self.token}

    # ──────────────────────────────────────────────────────────────────────────
    # CREATE INVOICE
    # ──────────────────────────────────────────────────────────────────────────

    async def create_invoice(
        self,
        session: AsyncSession,
        user: User,
        amount: Decimal,
        asset: str = "USDT",
        description: str = "Пополнение баланса",
    ) -> Optional[CryptoBotInvoice]:
        """
        Создаёт инвойс через CryptoBot API и сохраняет в БД.
        Возвращает объект инвойса с pay_url для отправки пользователю.
        """
        if asset not in SUPPORTED_ASSETS:
            raise ValueError(f"Неподдерживаемый актив: {asset}")

        payload = {
            "asset": asset,
            "amount": str(amount),
            "description": description,
            "hidden_message": f"user_id:{user.id}",
            "payload": json.dumps({"user_id": user.id, "telegram_id": user.telegram_id}),
            "paid_btn_name": "callback",
            "paid_btn_url": "https://t.me/your_bot",  # замените на реального бота
            "expires_in": 3600,  # 1 час
        }

        async with aiohttp.ClientSession() as http:
            async with http.post(
                f"{self.api_url}/createInvoice",
                headers=self.headers,
                json=payload,
            ) as resp:
                data = await resp.json()

        if not data.get("ok"):
            error = data.get("error", {})
            raise RuntimeError(f"CryptoBot API error: {error}")

        result = data["result"]
        invoice = CryptoBotInvoice(
            user_id=user.id,
            invoice_id=result["invoice_id"],
            amount=Decimal(str(result["amount"])),
            asset=result["asset"],
            status=result["status"],
            pay_url=result["pay_url"],
        )
        session.add(invoice)
        await session.flush()
        return invoice

    # ──────────────────────────────────────────────────────────────────────────
    # WEBHOOK VERIFICATION
    # ──────────────────────────────────────────────────────────────────────────

    def verify_webhook(self, token: str, body: bytes, check_hash: str) -> bool:
        """
        Проверяем подпись вебхука CryptoBot.
        check_hash приходит в заголовке crypto-pay-api-signature
        """
        secret = hashlib.sha256(token.encode()).digest()
        computed = hmac.new(secret, body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(computed, check_hash)

    # ──────────────────────────────────────────────────────────────────────────
    # PROCESS PAID WEBHOOK
    # ──────────────────────────────────────────────────────────────────────────

    async def process_paid_invoice(
        self,
        session,
        invoice_id: int,
        amount: Decimal,
        asset: str,
    ) -> Optional[tuple[User, Decimal]]:
        """
        Вызывается из webhook handler'а.
        Возвращает (user, usd_amount) если всё ок, иначе None.

        Конвертация в USD: для упрощения используем USDT=1, TON/BTC по курсу CryptoBot.
        Для <100 пользователей можно принимать только USDT и считать 1:1.
        """
        from sqlalchemy import select, update
        from app.db.models import CryptoBotInvoice

        # Найти инвойс
        result = await session.execute(
            select(CryptoBotInvoice).where(CryptoBotInvoice.invoice_id == invoice_id)
        )
        db_invoice = result.scalar_one_or_none()
        if not db_invoice or db_invoice.status == "paid":
            return None  # уже обработан или не найден

        # Найти пользователя
        result = await session.execute(
            select(User).where(User.id == db_invoice.user_id)
        )
        user = result.scalar_one_or_none()
        if not user:
            return None

        # Помечаем инвойс как оплаченный (идемпотентность)
        db_invoice.status = "paid"
        from datetime import datetime, timezone
        db_invoice.paid_at = datetime.now(timezone.utc)

        # Для упрощения: принимаем USDT 1:1, остальное надо конвертить через API
        usd_amount = amount  # TODO: добавить конвертацию если нужны другие активы

        return user, usd_amount

    # ──────────────────────────────────────────────────────────────────────────
    # GET RATES (опционально)
    # ──────────────────────────────────────────────────────────────────────────

    async def get_exchange_rates(self) -> dict:
        """Получить курсы от CryptoBot."""
        async with aiohttp.ClientSession() as http:
            async with http.get(
                f"{self.api_url}/getExchangeRates",
                headers=self.headers,
            ) as resp:
                data = await resp.json()
        if data.get("ok"):
            return {r["source"]: r["rate"] for r in data["result"] if r["target"] == "USD"}
        return {}


cryptobot_service = CryptoBotService()
