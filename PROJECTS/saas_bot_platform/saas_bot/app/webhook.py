"""
CryptoBot Webhook Handler
Запускается как отдельный FastAPI сервер на порту 8080.
Получает уведомления об оплате и зачисляет баланс.
"""
import hashlib
import hmac
import json
import logging
from decimal import Decimal

from fastapi import FastAPI, Header, HTTPException, Request

from app.config.settings import settings
from app.db.session import AsyncSessionFactory
from app.services.payment.cryptobot import cryptobot_service
from app.services.wallet_service import wallet_service

log = logging.getLogger(__name__)
app = FastAPI(title="CryptoBot Webhook", docs_url=None, redoc_url=None)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline' https://telegram.org; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; connect-src 'self'"
    )
    return response


@app.post("/webhook/cryptobot")
async def cryptobot_webhook(
    request: Request,
    crypto_pay_api_signature: str = Header(None),
):
    """
    CryptoBot отправляет POST с JSON и подписью в заголовке.
    """
    body = await request.body()

    # Проверка подписи
    if not _verify_signature(body, crypto_pay_api_signature):
        log.warning("Invalid CryptoBot webhook signature")
        raise HTTPException(status_code=401, detail="Invalid signature")

    payload = json.loads(body)
    log.info("CryptoBot webhook: %s", payload.get("update_type"))

    if payload.get("update_type") != "invoice_paid":
        return {"ok": True}

    invoice_data = payload.get("payload", {})
    invoice_id = invoice_data.get("invoice_id")
    amount = Decimal(str(invoice_data.get("amount", "0")))
    asset = invoice_data.get("asset", "USDT")
    status = invoice_data.get("status")

    if status != "paid" or not invoice_id:
        return {"ok": True}

    async with AsyncSessionFactory() as session:
        try:
            result = await cryptobot_service.process_paid_invoice(
                session, invoice_id, amount, asset
            )
            if result:
                user, usd_amount = result
                await wallet_service.deposit(
                    session=session,
                    user=user,
                    amount=usd_amount,
                    reference=str(invoice_id),
                    description=f"Пополнение {asset} {amount:.4f}",
                )
                await session.commit()
                log.info(
                    "Deposited $%s for user %s (invoice %s)",
                    usd_amount, user.telegram_id, invoice_id,
                )

                # Уведомить пользователя через бот
                await _notify_user(user.telegram_id, usd_amount)

        except Exception as e:
            log.error("Webhook processing error: %s", e, exc_info=True)
            await session.rollback()
            raise HTTPException(status_code=500, detail="Processing error")

    return {"ok": True}


def _verify_signature(body: bytes, signature: str | None) -> bool:
    if not signature or not settings.cryptobot_token:
        return False
    secret = hashlib.sha256(settings.cryptobot_token.encode()).digest()
    computed = hmac.new(secret, body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(computed, signature)


async def _notify_user(telegram_id: int, amount: Decimal):
    """Отправить уведомление пользователю об успешном пополнении."""
    try:
        from aiogram import Bot
        bot = Bot(token=settings.bot_token)
        await bot.send_message(
            chat_id=telegram_id,
            text=f"✅ <b>Кошелёк пополнен!</b>\n\n💵 Зачислено: <b>${amount:.2f}</b>",
            parse_mode="HTML",
        )
        await bot.session.close()
    except Exception as e:
        log.warning("Could not notify user %s: %s", telegram_id, e)


# ──────────────────────────────────────────────────────────────────────────────
# DASHBOARD
# ──────────────────────────────────────────────────────────────────────────────
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
import os

from app.web.api import router as dashboard_router, health_router
from app.config.settings import settings as _settings

# Подключаем API роутер
app.include_router(health_router)
app.include_router(dashboard_router)

# Отдаём HTML дашборд
STATIC_DIR = Path(__file__).parent / "web" / "static"

@app.get("/")
async def serve_dashboard():
    html_path = STATIC_DIR / "dashboard.html"
    content = html_path.read_text()
    # Вставляем имя бота из настроек
    bot_username = _settings.bot_token.split(":")[0]  # fallback
    content = content.replace("window.BOT_NAME || 'AIautopostsbot'", f"'{_settings.bot_token}'")
    # Лучше — просто хардкодим через переменную
    return FileResponse(html_path, media_type="text/html")

@app.get("/dashboard")
async def serve_dashboard_alias():
    return FileResponse(STATIC_DIR / "dashboard.html", media_type="text/html")