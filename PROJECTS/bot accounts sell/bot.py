import asyncio
import time
from pathlib import Path
from collections import defaultdict
from datetime import datetime

import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    Message,
)
from aiogram.filters import CommandStart, Command

from config import BOT_TOKEN, CRYPTO_PAY_TOKEN, ADMINS
from keyboards import main_menu, catalog_menu
from broadcast import BroadcastManager, send_broadcast
from promocodes import PromoCodeManager


bot = Bot(BOT_TOKEN)
dp = Dispatcher()

JETTON_IMAGE = Path("jetton.jpg")
WIN_IMAGE = Path("1win.jpg")

# ===== CryptoBot MAINNET =====
CRYPTO_API_BASE = "https://pay.crypt.bot/api"

# ===== АНТИСПАМ =====
CLICK_LIMIT_SECONDS = 2
last_click_time = defaultdict(float)

# ===== АВТОУДАЛЕНИЕ =====
LAST_MESSAGE_ID = defaultdict(int)

# ===== СТАТИСТИКА =====
stats = {
    "catalog": 0,
    "verified_vip": 0,
    "verification": 0,
    "1win": 0,
    "garant": 0,
    "buyback_jetton": 0,
    "buyback_under100": 0,
    "reviews": 0,
    "faq": 0
}

# ===== ЛОГИ =====
LOG_FILE = "payments.log"

# ===== ХРАНЕНИЕ INVOICE =====
INVOICES = {}  # invoice_id -> {product, amount, user, created_at}

# ===== КОНФИГ ТОВАРОВ (для авто-переоформления с промокодом) =====
PRODUCT_CONFIG = {
    "VERIFIED VIP ACCOUNT JETTON": {
        "photo": lambda: JETTON_IMAGE,
        "caption": (
            "👑 <b>Verified VIP Account Jetton</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "✅ VIP статус активирован\n"
            "✅ Полная верификация аккаунта\n"
            "✅ Повышенные лимиты\n"
            "✅ Личный менеджер\n"
            "✅ Бездепозитные бонусы 🎁\n"
            "✅ Фри-спины на реальный баланс 🎰\n"
            "━━━━━━━━━━━━━━━\n"
            "⚡️ Доставка: 10–60 мин  •  🔒 Гарантия возврата\n\n"
        ),
    },
    "JETTON VERIFICATION": {
        "photo": lambda: JETTON_IMAGE,
        "caption": (
            "🔑 <b>Верификация Jetton</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "✅ Полная верификация аккаунта\n"
            "✅ Снятие всех ограничений\n"
            "✅ Доступ ко всем функциям\n"
            "✅ Повышение уровня доверия\n"
            "━━━━━━━━━━━━━━━\n"
            "⚡️ Доставка: 10–60 мин  •  🔒 Гарантия возврата\n\n"
        ),
    },
    "1WIN VIP ACCOUNT": {
        "photo": lambda: WIN_IMAGE,
        "caption": (
            "🎰 <b>1Win VIP аккаунт</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "✅ VIP статус\n"
            "✅ Повышенные лимиты ставок\n"
            "✅ Эксклюзивные бонусы\n"
            "✅ Ускоренный вывод средств\n"
            "✅ Личный менеджер\n"
            "━━━━━━━━━━━━━━━\n"
            "⚡️ Доставка: 10–60 мин  •  🔒 Гарантия возврата\n\n"
        ),
    },
}

# ===== РАССЫЛКИ =====
broadcast_manager = BroadcastManager()

# ===== ПРОМОКОДЫ =====
promo_manager = PromoCodeManager()

# ===== СОСТОЯНИЯ ДЛЯ РАССЫЛКИ =====
broadcast_state = {}  # admin_id -> {"text": str, "photo": path, "step": str}

# ===== ПРОМОКОДЫ ПОЛЬЗОВАТЕЛЕЙ =====
user_promocodes = {}  # user_id -> code


def is_admin(user_id: int) -> bool:
    return user_id in ADMINS


def log_payment(status: str, user, product: str, amount: float, invoice_id: int):
    time_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    username = f"@{user.username}" if user.username else "no_username"

    line = (
        f"{time_str} | {status} | "
        f"user_id={user.id} | {username} | "
        f"{product} | {amount}$ | invoice={invoice_id}\n"
    )

    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line)


async def anti_spam(user_id: int) -> bool:
    now = time.time()
    if now - last_click_time[user_id] < CLICK_LIMIT_SECONDS:
        return False
    last_click_time[user_id] = now
    return True


async def delete_last(chat_id: int, user_id: int):
    msg_id = LAST_MESSAGE_ID[user_id]
    if msg_id:
        try:
            await bot.delete_message(chat_id, msg_id)
        except:
            pass


async def send_clean_text(call: CallbackQuery, text: str, reply_markup=None):
    uid = call.from_user.id
    cid = call.message.chat.id
    await delete_last(cid, uid)
    msg = await call.message.answer(text, reply_markup=reply_markup, parse_mode="HTML")
    LAST_MESSAGE_ID[uid] = msg.message_id


async def send_clean_photo(call: CallbackQuery, photo: Path, caption: str, reply_markup=None):
    uid = call.from_user.id
    cid = call.message.chat.id
    await delete_last(cid, uid)
    msg = await call.message.answer_photo(
        photo=FSInputFile(photo),
        caption=caption,
        reply_markup=reply_markup,
        parse_mode="HTML",
    )
    LAST_MESSAGE_ID[uid] = msg.message_id


# ===== CryptoBot API =====
async def create_invoice_usdt(amount: float, description: str):
    url = f"{CRYPTO_API_BASE}/createInvoice"
    headers = {"Crypto-Pay-API-Token": CRYPTO_PAY_TOKEN}

    payload = {
        "asset": "USDT",
        "amount": str(amount),
        "description": description[:120],
        "expires_in": 3600,
    }

    async with aiohttp.ClientSession(headers=headers) as session:
        async with session.post(url, json=payload, timeout=20) as resp:
            data = await resp.json()

    if not data.get("ok"):
        raise RuntimeError(f"CryptoBot API error: {data}")

    r = data["result"]
    return r["invoice_id"], r["pay_url"]


async def get_invoice_status(invoice_id: int) -> str | None:
    url = f"{CRYPTO_API_BASE}/getInvoices"
    headers = {"Crypto-Pay-API-Token": CRYPTO_PAY_TOKEN}
    payload = {"invoice_ids": [invoice_id]}

    async with aiohttp.ClientSession(headers=headers) as session:
        async with session.post(url, json=payload, timeout=20) as resp:
            data = await resp.json()

    if not data.get("ok"):
        return None

    items = data["result"].get("items", [])
    if not items:
        return None

    return items[0].get("status")


def pay_kb(pay_url: str, invoice_id: int):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💳 Оплатить USDT", url=pay_url)],
            [
                InlineKeyboardButton(text="✅ Проверить оплату", callback_data=f"checkpay:{invoice_id}"),
                InlineKeyboardButton(text="🎟 Промокод", callback_data=f"promo:{invoice_id}")
            ],
            [
                InlineKeyboardButton(text="🆘 Помощь", url="https://t.me/foma901"),
                InlineKeyboardButton(text="← Каталог", callback_data="back_to_catalog")
            ],
        ]
    )


# ===== START =====
@dp.message(CommandStart())
async def start(message: Message):
    # Добавляем пользователя в базу
    is_new = broadcast_manager.add_user(
        user_id=message.from_user.id,
        username=message.from_user.username,
        first_name=message.from_user.first_name
    )
    
    if is_new:
        # Уведомляем админов о новом пользователе
        for admin_id in ADMINS:
            try:
                username = f"@{message.from_user.username}" if message.from_user.username else "без username"
                await bot.send_message(
                    admin_id,
                    f"👤 <b>Новый пользователь!</b>\n\n"
                    f"Имя: {message.from_user.first_name or 'Нет имени'}\n"
                    f"Username: {username}\n"
                    f"ID: <code>{message.from_user.id}</code>",
                    parse_mode="HTML"
                )
            except:
                pass
    
    await message.answer(
        "👋 <b>Добро пожаловать!</b>\n\n"
        "Здесь вы можете купить <b>VIP аккаунты</b> с гарантией и быстрой доставкой.\n\n"
        "━━━━━━━━━━━━━━━\n"
        "👑 VIP аккаунты с верификацией\n"
        "⚡️ Доставка 10–60 минут\n"
        "💳 Оплата USDT через CryptoBot\n"
        "🔒 Полная конфиденциальность\n"
        "━━━━━━━━━━━━━━━\n\n"
        "Выберите раздел 👇",
        reply_markup=main_menu(),
        parse_mode="HTML",
    )


# ===== FAQ =====
@dp.callback_query(F.data == "faq")
async def faq(call: CallbackQuery):
    if not await anti_spam(call.from_user.id):
        await call.answer("⏳ Подождите пару секунд", show_alert=True)
        return

    stats["faq"] += 1
    await call.answer()
    await send_clean_text(
        call,
        "📋 <b>Частые вопросы</b>\n"
        "━━━━━━━━━━━━━━━\n\n"
        "💳 <b>Как оплатить?</b>\n"
        "Через CryptoBot — оплата в USDT, быстро и безопасно.\n\n"
        "⏱ <b>Сколько ждать?</b>\n"
        "Доставка занимает 10–60 минут после оплаты.\n\n"
        "🔒 <b>Это безопасно?</b>\n"
        "Да. Все транзакции защищены, данные конфиденциальны.\n\n"
        "↩️ <b>Что если что-то не так?</b>\n"
        "Гарантируем возврат средств или замену аккаунта.\n\n"
        "━━━━━━━━━━━━━━━\n"
        "📞 Поддержка: @foma901",
        reply_markup=main_menu(),
    )


# ===== ОТЗЫВЫ =====
@dp.callback_query(F.data == "reviews")
async def reviews(call: CallbackQuery):
    if not await anti_spam(call.from_user.id):
        await call.answer("⏳ Подождите пару секунд", show_alert=True)
        return

    stats["reviews"] += 1
    await call.answer()
    await send_clean_text(
        call,
        "💬 <b>Отзывы клиентов</b>\n"
        "━━━━━━━━━━━━━━━\n\n"
        "👤 <i>Atribut</i>  ⭐️⭐️⭐️⭐️⭐️\n"
        "<i>«Купил VIP аккаунт Jetton — всё пришло за 20 минут. Рекомендую!»</i>\n\n"
        "👤 <i>Mariana</i>  ⭐️⭐️⭐️⭐️⭐️\n"
        "<i>«Быстро, надёжно, без проблем. Поддержка отвечает моментально!»</i>\n\n"
        "👤 <i>Дмитрий П.</i>  ⭐️⭐️⭐️⭐️⭐️\n"
        "<i>«Взял 1Win VIP — всё работает отлично. Спасибо за качество!»</i>\n\n"
        "━━━━━━━━━━━━━━━\n"
        "✅ Возврат при проблемах  •  🔒 Конфиденциальность\n"
        "⚡️ Поддержка 24/7  •  📊 500+ довольных клиентов",
        reply_markup=main_menu(),
    )


# ===== CATALOG =====
@dp.callback_query(F.data == "catalog")
async def catalog(call: CallbackQuery):
    if not await anti_spam(call.from_user.id):
        await call.answer("⏳ Подождите пару секунд", show_alert=True)
        return

    stats["catalog"] += 1
    await call.answer()
    await send_clean_text(
        call,
        "🛍 <b>Каталог</b>\n\n"
        "Выберите товар или услугу:",
        reply_markup=catalog_menu()
    )


# ===== PROMOCODES =====
@dp.callback_query(F.data.startswith("promo:"))
async def enter_promocode(call: CallbackQuery):
    """Начало ввода промокода"""
    if not await anti_spam(call.from_user.id):
        await call.answer("⏳ Подождите пару секунд", show_alert=True)
        return
    
    invoice_id = int(call.data.split(":")[1])
    
    # Сохраняем invoice_id для пользователя
    user_promocodes[call.from_user.id] = {"invoice_id": invoice_id, "waiting": True}
    
    await call.answer()
    await call.message.answer(
        "🎟 <b>Введите промокод</b>\n\n"
        "Отправьте код одним сообщением\n"
        "Например: <code>WELCOME</code>\n\n"
        "Или отправьте /skip чтобы продолжить без промокода",
        parse_mode="HTML"
    )


@dp.message(Command("skip"))
async def skip_promocode(message: Message):
    """Пропуск ввода промокода"""
    if message.from_user.id in user_promocodes:
        if user_promocodes[message.from_user.id].get("waiting"):
            del user_promocodes[message.from_user.id]
            await message.answer("✅ Промокод пропущен. Можете продолжить оплату.")


@dp.message(F.text & ~F.text.startswith('/'))
async def handle_promocode_or_broadcast(message: Message):
    """Обработка промокода или текста рассылки"""
    user_id = message.from_user.id
    
    # Проверяем, ждет ли пользователь ввода промокода
    if user_id in user_promocodes and user_promocodes[user_id].get("waiting"):
        code = message.text.strip().upper()
        invoice_id = user_promocodes[user_id]["invoice_id"]
        
        # Проверяем промокод
        valid, msg, discount = promo_manager.check_promocode(code, user_id)
        
        if valid:
            old_data = INVOICES.get(invoice_id)
            if old_data and old_data["product"] in PRODUCT_CONFIG:
                product_name = old_data["product"]
                original_price = old_data["original_amount"]
                new_price = promo_manager.calculate_discount(original_price, code)
                saved = round(original_price - new_price, 2)

                # Создаём новый инвойс сразу с применённой скидкой
                new_invoice_id, pay_url = await create_invoice_usdt(new_price, product_name)
                INVOICES[new_invoice_id] = {
                    "product": product_name,
                    "amount": new_price,
                    "original_amount": original_price,
                    "promocode": code,
                    "user": message.from_user,
                    "created_at": time.time(),
                }
                INVOICES.pop(invoice_id, None)
                promo_manager.use_promocode(code, user_id)
                del user_promocodes[user_id]

                cfg = PRODUCT_CONFIG[product_name]
                promo_line = (
                    f"\n🎟 <b>Промокод:</b> <code>{code}</code>\n"
                    f"💰 <s>{original_price} USDT</s> → <b>{new_price} USDT</b>\n"
                    f"🎉 Экономия: {saved} USDT"
                )
                await message.answer_photo(
                    photo=FSInputFile(cfg["photo"]()),
                    caption=cfg["caption"] + f"💵 <b>Цена: <code>{new_price} USDT</code></b>" + promo_line,
                    reply_markup=pay_kb(pay_url, new_invoice_id),
                    parse_mode="HTML",
                )
            else:
                await message.answer(msg, parse_mode="HTML")
        else:
            await message.answer(msg, parse_mode="HTML")
            # Не удаляем из user_promocodes, чтобы пользователь мог попробовать еще раз
        
        return
    
    # Если не промокод, то проверяем broadcast
    if is_admin(user_id) and user_id in broadcast_state:
        await handle_broadcast_text(message)


async def handle_broadcast_text(message: Message):
    """Обработка текста рассылки"""
    if not is_admin(message.from_user.id):
        return

    if message.from_user.id not in broadcast_state:
        return

    state = broadcast_state[message.from_user.id]

    if state["step"] == "waiting_text":
        state["text"] = message.text
        state["step"] = "waiting_photo"

        await message.answer(
            "✅ <b>Текст сохранен!</b>\n\n"
            "<b>Превью:</b>\n"
            "─────────────\n"
            f"{message.text}\n"
            "─────────────\n\n"
            "📸 <b>Шаг 2:</b> Отправьте фото для рассылки (необязательно)\n\n"
            "Или отправьте команду:\n"
            "  • /send - отправить БЕЗ фото\n"
            "  • /cancel - отменить рассылку",
            parse_mode="HTML"
        )


@dp.callback_query(F.data == "back_to_main")
async def back_to_main(call: CallbackQuery):
    await call.answer()
    await send_clean_text(
        call,
        "🏠 <b>Главное меню</b>\n\nВыберите раздел:",
        reply_markup=main_menu()
    )


@dp.callback_query(F.data == "back_to_catalog")
async def back_to_catalog(call: CallbackQuery):
    await call.answer()
    await send_clean_text(
        call,
        "🛍 <b>Каталог</b>\n\n"
        "Выберите товар или услугу:",
        reply_markup=catalog_menu()
    )


# ===== PRODUCTS =====
@dp.callback_query(F.data == "product_verified_vip")
async def product_verified(call: CallbackQuery):
    if not await anti_spam(call.from_user.id):
        await call.answer("⏳ Подождите пару секунд", show_alert=True)
        return

    stats["verified_vip"] += 1
    
    # Проверяем наличие промокода
    user_id = call.from_user.id
    original_price = 100
    final_price = original_price
    promo_info = ""
    promo_code = None

    if user_id in user_promocodes and user_promocodes[user_id].get("code"):
        code = user_promocodes[user_id]["code"]
        final_price = promo_manager.calculate_discount(original_price, code)
        saved = original_price - final_price
        promo_info = f"\n\n🎟 <b>Промокод применен:</b> <code>{code}</code>\n💰 <s>{original_price} USDT</s> → <b>{final_price} USDT</b>\n🎉 Экономия: {saved} USDT"
        promo_code = code

        # Очищаем промокод после использования
        del user_promocodes[user_id]

    invoice_id, pay_url = await create_invoice_usdt(final_price, "VERIFIED VIP ACCOUNT JETTON")

    INVOICES[invoice_id] = {
        "product": "VERIFIED VIP ACCOUNT JETTON",
        "amount": final_price,
        "original_amount": original_price,
        "promocode": promo_code,
        "user": call.from_user,
        "created_at": time.time(),
    }

    log_payment("CREATED", call.from_user, "VERIFIED VIP ACCOUNT JETTON", final_price, invoice_id)

    await call.answer()
    await send_clean_photo(
        call,
        JETTON_IMAGE,
        "👑 <b>Verified VIP Account Jetton</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "✅ VIP статус активирован\n"
        "✅ Полная верификация аккаунта\n"
        "✅ Повышенные лимиты\n"
        "✅ Личный менеджер\n"
        "✅ Бездепозитные бонусы 🎁\n"
        "✅ Фри-спины на реальный баланс 🎰\n"
        "━━━━━━━━━━━━━━━\n"
        "⚡️ Доставка: 10–60 мин  •  🔒 Гарантия возврата\n\n"
        f"💵 <b>Цена: <code>{final_price} USDT</code></b>" + promo_info,
        reply_markup=pay_kb(pay_url, invoice_id),
    )


@dp.callback_query(F.data == "product_verification")

async def product_verification(call: CallbackQuery):
    if not await anti_spam(call.from_user.id):
        await call.answer("⏳ Подождите пару секунд", show_alert=True)
        return

    stats["verification"] += 1
    
    # Проверяем наличие промокода
    user_id = call.from_user.id
    original_price = 30
    final_price = original_price
    promo_info = ""
    promo_code = None
    
    if user_id in user_promocodes and user_promocodes[user_id].get("code"):
        code = user_promocodes[user_id]["code"]
        final_price = promo_manager.calculate_discount(original_price, code)
        saved = original_price - final_price
        promo_info = f"\n\n🎟 <b>Промокод применен:</b> <code>{code}</code>\n💰 <s>{original_price} USDT</s> → <b>{final_price} USDT</b>\n🎉 Экономия: {saved} USDT"
        promo_code = code
        
        # Очищаем промокод после использования
        del user_promocodes[user_id]

    invoice_id, pay_url = await create_invoice_usdt(final_price, "JETTON VERIFICATION")

    INVOICES[invoice_id] = {
        "product": "JETTON VERIFICATION",
        "amount": final_price,
        "original_amount": original_price,
        "promocode": promo_code,
        "user": call.from_user,
        "created_at": time.time(),
    }

    log_payment("CREATED", call.from_user, "JETTON VERIFICATION", final_price, invoice_id)

    await call.answer()
    await send_clean_photo(
        call,
        JETTON_IMAGE,
        "🔑 <b>Верификация Jetton</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "✅ Полная верификация аккаунта\n"
        "✅ Снятие всех ограничений\n"
        "✅ Доступ ко всем функциям\n"
        "✅ Повышение уровня доверия\n"
        "━━━━━━━━━━━━━━━\n"
        "⚡️ Доставка: 10–60 мин  •  🔒 Гарантия возврата\n\n"
        f"💵 <b>Цена: <code>{final_price} USDT</code></b>" + promo_info,
        reply_markup=pay_kb(pay_url, invoice_id),
    )


@dp.callback_query(F.data == "product_1win_vip")
async def product_1win(call: CallbackQuery):
    if not await anti_spam(call.from_user.id):
        await call.answer("⏳ Подождите пару секунд", show_alert=True)
        return

    stats["1win"] += 1
    
    # Проверяем наличие промокода
    user_id = call.from_user.id
    original_price = 100
    final_price = original_price
    promo_info = ""
    promo_code = None
    
    if user_id in user_promocodes and user_promocodes[user_id].get("code"):
        code = user_promocodes[user_id]["code"]
        final_price = promo_manager.calculate_discount(original_price, code)
        saved = original_price - final_price
        promo_info = f"\n\n🎟 <b>Промокод применен:</b> <code>{code}</code>\n💰 <s>{original_price} USDT</s> → <b>{final_price} USDT</b>\n🎉 Экономия: {saved} USDT"
        promo_code = code
        
        # Очищаем промокод после использования
        del user_promocodes[user_id]

    invoice_id, pay_url = await create_invoice_usdt(final_price, "1WIN VIP ACCOUNT")

    INVOICES[invoice_id] = {
        "product": "1WIN VIP ACCOUNT",
        "amount": final_price,
        "original_amount": original_price,
        "promocode": promo_code,
        "user": call.from_user,
        "created_at": time.time(),
    }

    log_payment("CREATED", call.from_user, "1WIN VIP ACCOUNT", final_price, invoice_id)

    await call.answer()
    await send_clean_photo(
        call,
        WIN_IMAGE,
        "🎰 <b>1Win VIP аккаунт</b>\n"
        "━━━━━━━━━━━━━━━\n"
        "✅ VIP статус\n"
        "✅ Повышенные лимиты ставок\n"
        "✅ Эксклюзивные бонусы\n"
        "✅ Ускоренный вывод средств\n"
        "✅ Личный менеджер\n"
        "━━━━━━━━━━━━━━━\n"
        "⚡️ Доставка: 10–60 мин  •  🔒 Гарантия возврата\n\n"
        f"💵 <b>Цена: <code>{final_price} USDT</code></b>" + promo_info,
        reply_markup=pay_kb(pay_url, invoice_id),
    )


# ===== GARANT SERVICE =====
@dp.callback_query(F.data == "garant_service")
async def garant_service(call: CallbackQuery):
    if not await anti_spam(call.from_user.id):
        await call.answer("⏳ Подождите пару секунд", show_alert=True)
        return

    stats["garant"] += 1

    # Клавиатура для связи с гарантом
    garant_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🛡 Связаться с гарантом", url="https://t.me/foma901")],
            [InlineKeyboardButton(text="⬅️ Назад в каталог", callback_data="back_to_catalog")]
        ]
    )

    await call.answer()
    await send_clean_text(
        call,
        "🛡 <b>Гарант-сервис</b>\n"
        "━━━━━━━━━━━━━━━\n\n"
        "Станем вашим гарантом на любой сделке.\n\n"
        "✅ Проверка продавца и покупателя\n"
        "✅ Защита от мошенников\n"
        "✅ Возврат средств при проблемах\n"
        "✅ Полная конфиденциальность\n\n"
        "━━━━━━━━━━━━━━━\n"
        "💰 Комиссия: <b>4%</b> от суммы сделки\n\n"
        "📋 <b>Как это работает:</b>\n"
        "1. Связываетесь с гарантом\n"
        "2. Обсуждаете условия\n"
        "3. Передаёте средства гаранту\n"
        "4. Гарант проверяет товар\n"
        "5. Средства перечисляются продавцу\n\n"
        "💬 Напишите нам 👇",
        reply_markup=garant_kb
    )


# ===== BUYBACK SERVICES =====
@dp.callback_query(F.data == "buyback_jetton")
async def buyback_jetton(call: CallbackQuery):
    if not await anti_spam(call.from_user.id):
        await call.answer("⏳ Подождите пару секунд", show_alert=True)
        return

    stats["buyback_jetton"] += 1

    # Клавиатура для связи с поддержкой
    contact_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💬 Продать аккаунт", url="https://t.me/foma901")],
            [InlineKeyboardButton(text="⬅️ Назад в каталог", callback_data="back_to_catalog")]
        ]
    )

    await call.answer()
    await send_clean_text(
        call,
        "💸 <b>Скупка аккаунтов Jetton</b>\n"
        "━━━━━━━━━━━━━━━\n\n"
        "💎 Покупаем:\n"
        "  👑 VIP аккаунты Jetton\n"
        "  ✅ Верифицированные аккаунты\n"
        "  📊 Аккаунты с историей игр\n"
        "  🔓 Аккаунты любого уровня\n\n"
        "💵 Условия:\n"
        "  ⚡️ Оценка за 30 минут\n"
        "  📈 Честная рыночная цена\n"
        "  💳 Моментальная выплата в USDT\n"
        "  🔒 Полная конфиденциальность\n\n"
        "━━━━━━━━━━━━━━━\n"
        "📋 Для оценки подготовьте скриншоты и информацию об уровне/VIP статусе.\n\n"
        "💬 Напишите нам 👇",
        reply_markup=contact_kb
    )


@dp.callback_query(F.data == "buyback_under100")
async def buyback_under100(call: CallbackQuery):
    if not await anti_spam(call.from_user.id):
        await call.answer("⏳ Подождите пару секунд", show_alert=True)
        return

    stats["buyback_under100"] += 1

    # Клавиатура для связи с поддержкой
    contact_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💬 Продать аккаунт", url="https://t.me/foma901")],
            [InlineKeyboardButton(text="⬅️ Назад в каталог", callback_data="back_to_catalog")]
        ]
    )

    await call.answer()
    await send_clean_text(
        call,
        "💎 <b>Скупка аккаунтов до 100 USDT</b>\n"
        "━━━━━━━━━━━━━━━\n\n"
        "🎮 Покупаем:\n"
        "  🕹 Steam, Epic, Origin\n"
        "  📱 Instagram, TikTok, YouTube\n"
        "  💱 Криптобиржи\n"
        "  🎰 Букмекеры\n"
        "  💳 Платёжные системы\n\n"
        "✅ Требования:\n"
        "  • Действующий аккаунт без блокировок\n"
        "  • Полный доступ\n"
        "  • Желательно с историей\n\n"
        "━━━━━━━━━━━━━━━\n"
        "⚡️ Оценка 15–30 мин  •  💳 Оплата сразу\n\n"
        "💬 Напишите нам 👇",
        reply_markup=contact_kb
    )


# Удаляем старый обработчик product_buyback (он больше не нужен)


@dp.callback_query(F.data.startswith("checkpay:"))
async def check_payment(call: CallbackQuery):
    if not await anti_spam(call.from_user.id):
        await call.answer("⏳ Подождите пару секунд", show_alert=True)
        return

    invoice_id = int(call.data.split(":")[1])
    status = await get_invoice_status(invoice_id)

    if status == "paid":
        data = INVOICES.get(invoice_id)
        if data:
            log_payment("PAID", data["user"], data["product"], data["amount"], invoice_id)

            # Уведомление пользователю
            await call.message.answer(
                "✅ <b>Оплата получена!</b>\n"
                "━━━━━━━━━━━━━━━\n"
                "📦 " + data["product"] + "\n"
                "💵 " + str(data["amount"]) + " USDT\n"
                "━━━━━━━━━━━━━━━\n\n"
                "⚡️ Доставка в течение 10–60 минут.\n"
                "Ожидайте сообщение от @foma901 👋",
                parse_mode="HTML"
            )

            # Уведомление всем админам
            for admin_id in ADMINS:
                try:
                    username = f"@{data['user'].username}" if data['user'].username else "без username"
                    first_name = data['user'].first_name or "Нет имени"
                    
                    await bot.send_message(
                        admin_id,
                        f"💰 <b>НОВАЯ ОПЛАТА!</b>\n\n"
                        f"👤 <b>Клиент:</b>\n"
                        f"   • Имя: {first_name}\n"
                        f"   • Username: {username}\n"
                        f"   • ID: <code>{data['user'].id}</code>\n\n"
                        f"📦 <b>Товар:</b> {data['product']}\n"
                        f"💵 <b>Сумма:</b> {data['amount']} USDT\n"
                        f"🔑 <b>Invoice ID:</b> <code>{invoice_id}</code>\n\n"
                        f"⏰ <b>Время:</b> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
                        f"🔔 <b>Свяжитесь с клиентом для доставки!</b>",
                        parse_mode="HTML"
                    )
                except Exception as e:
                    print(f"Ошибка отправки админу {admin_id}: {e}")

        INVOICES.pop(invoice_id, None)
        await call.answer("✅ Оплата подтверждена!", show_alert=True)

    elif status == "active":
        await call.answer("⏳ Оплата ещё не поступила. Проверьте позже.", show_alert=True)
    elif status == "expired":
        INVOICES.pop(invoice_id, None)
        await call.answer("⌛️ Срок действия счёта истёк. Создайте новый заказ.", show_alert=True)
    else:
        await call.answer("❌ Не удалось проверить статус оплаты. Попробуйте позже.", show_alert=True)


# ===== ADMIN =====
@dp.message(Command("stats"))
async def admin_stats(message: Message):
    if not is_admin(message.from_user.id):
        return

    # Подсчет оплат из лога
    paid_count = 0
    total_amount = 0.0
    created_count = 0

    try:
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            for line in f:
                if "| PAID |" in line:
                    paid_count += 1
                    parts = line.split(" | ")
                    if len(parts) >= 5:
                        amount_str = parts[4].replace("$", "").strip()
                        try:
                            total_amount += float(amount_str)
                        except:
                            pass
                elif "| CREATED |" in line:
                    created_count += 1
    except:
        pass

    conversion_rate = (paid_count / created_count * 100) if created_count > 0 else 0

    await message.answer(
        "📊 <b>Статистика бота</b>\n\n"
        "📈 <b>Активность:</b>\n"
        f"  • Просмотров каталога: {stats['catalog']}\n"
        f"  • Просмотров отзывов: {stats['reviews']}\n"
        f"  • Просмотров FAQ: {stats['faq']}\n\n"
        "🛒 <b>Товары:</b>\n"
        f"  • Verified VIP: {stats['verified_vip']} просмотров\n"
        f"  • Верификация: {stats['verification']} просмотров\n"
        f"  • 1Win VIP: {stats['1win']} просмотров\n\n"
        "🔧 <b>Услуги:</b>\n"
        f"  • Гарант-сервис: {stats['garant']} просмотров\n"
        f"  • Скупка Jetton: {stats['buyback_jetton']} просмотров\n"
        f"  • Скупка до 100$: {stats['buyback_under100']} просмотров\n\n"
        "💰 <b>Платежи:</b>\n"
        f"  • Создано счетов: {created_count}\n"
        f"  • Оплачено: {paid_count}\n"
        f"  • Конверсия: {conversion_rate:.1f}%\n"
        f"  • Общая сумма: {total_amount:.2f} USDT\n\n"
        f"📅 <b>Время:</b> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        parse_mode="HTML",
    )


@dp.message(Command("logs"))
async def admin_logs(message: Message):
    if not is_admin(message.from_user.id):
        return

    try:
        # Отправка файла логов
        await message.answer_document(
            document=FSInputFile(LOG_FILE),
            caption="📋 <b>Файл логов платежей</b>",
            parse_mode="HTML"
        )
    except:
        await message.answer("❌ Файл логов не найден или пуст")


# ===== BROADCAST COMMANDS =====
@dp.message(Command("users"))
async def users_stats(message: Message):
    """Статистика пользователей"""
    if not is_admin(message.from_user.id):
        return
    
    stats = broadcast_manager.get_stats()
    
    await message.answer(
        "👥 <b>Статистика пользователей</b>\n\n"
        f"📊 Всего пользователей: {stats['total']}\n"
        f"✅ Активных: {stats['active']}\n"
        f"❌ Заблокировали бота: {stats['blocked']}\n\n"
        f"📈 Активность: {(stats['active']/stats['total']*100) if stats['total'] > 0 else 0:.1f}%",
        parse_mode="HTML"
    )


@dp.message(Command("broadcast"))
async def start_broadcast(message: Message):
    """Начало создания рассылки"""
    if not is_admin(message.from_user.id):
        return
    
    stats = broadcast_manager.get_stats()
    
    # Инициализация состояния
    broadcast_state[message.from_user.id] = {
        "step": "waiting_text",
        "text": None,
        "photo": None
    }
    
    await message.answer(
        "📢 <b>Создание рассылки</b>\n\n"
        f"👥 Получателей: {stats['active']} активных пользователей\n\n"
        "📝 <b>Шаг 1:</b> Отправьте текст сообщения для рассылки\n\n"
        "💡 Можно использовать HTML разметку:\n"
        "  • <code>&lt;b&gt;жирный&lt;/b&gt;</code>\n"
        "  • <code>&lt;i&gt;курсив&lt;/i&gt;</code>\n"
        "  • <code>&lt;code&gt;код&lt;/code&gt;</code>\n\n"
        "Отправьте /cancel для отмены",
        parse_mode="HTML"
    )


@dp.message(Command("cancel"))
async def cancel_broadcast(message: Message):
    """Отмена рассылки"""
    if not is_admin(message.from_user.id):
        return
    
    if message.from_user.id in broadcast_state:
        del broadcast_state[message.from_user.id]
        await message.answer("❌ Создание рассылки отменено")
    else:
        await message.answer("ℹ️ Нет активной рассылки для отмены")


@dp.message(F.photo)
async def handle_broadcast_photo(message: Message):
    """Обработка фото для рассылки"""
    if not is_admin(message.from_user.id):
        return
    
    if message.from_user.id not in broadcast_state:
        return
    
    state = broadcast_state[message.from_user.id]
    
    if state["step"] == "waiting_photo":
        # Сохраняем фото
        photo = message.photo[-1]  # Берем самое большое фото
        state["photo"] = photo.file_id
        state["step"] = "ready"
        
        await message.answer(
            "✅ <b>Фото добавлено!</b>\n\n"
            "📋 <b>Готово к отправке:</b>\n"
            f"  • Текст: {'✅' if state['text'] else '❌'}\n"
            f"  • Фото: {'✅' if state['photo'] else '❌'}\n\n"
            "Отправьте команду:\n"
            "  • /send - начать рассылку\n"
            "  • /cancel - отменить",
            parse_mode="HTML"
        )


@dp.message(Command("send"))
async def confirm_broadcast(message: Message):
    """Подтверждение и отправка рассылки"""
    if not is_admin(message.from_user.id):
        return
    
    if message.from_user.id not in broadcast_state:
        await message.answer("❌ Нет активной рассылки. Используйте /broadcast")
        return
    
    state = broadcast_state[message.from_user.id]
    
    if not state.get("text"):
        await message.answer("❌ Текст рассылки не задан!")
        return
    
    # Получаем активных пользователей
    users = broadcast_manager.get_active_users()
    
    # Подтверждение
    confirmation = await message.answer(
        f"🚀 <b>Начинаю рассылку...</b>\n\n"
        f"👥 Получателей: {len(users)}\n"
        f"📝 С текстом: {'✅' if state['text'] else '❌'}\n"
        f"📸 С фото: {'✅' if state['photo'] else '❌'}\n\n"
        f"⏳ Пожалуйста, подождите...",
        parse_mode="HTML"
    )
    
    # Отправка рассылки
    result = await send_broadcast(
        bot=bot,
        users=users,
        text=state["text"],
        photo=state["photo"] if state.get("photo") else None,
        parse_mode="HTML",
        disable_notification=False
    )
    
    # Обновляем статус заблокированных
    for user_id in result["blocked"]:
        broadcast_manager.block_user(user_id)
    
    # Результат
    await confirmation.edit_text(
        f"✅ <b>Рассылка завершена!</b>\n\n"
        f"📊 <b>Статистика:</b>\n"
        f"  • Всего пользователей: {result['total']}\n"
        f"  • Доставлено: {result['success']} ✅\n"
        f"  • Не доставлено: {result['failed']} ❌\n"
        f"  • Заблокировали бота: {len(result['blocked'])}\n\n"
        f"📈 Успешность: {(result['success']/result['total']*100) if result['total'] > 0 else 0:.1f}%",
        parse_mode="HTML"
    )
    
    # Очищаем состояние
    del broadcast_state[message.from_user.id]


# ===== PROMOCODE COMMANDS =====
@dp.message(Command("promo"))
async def promo_list(message: Message):
    """Список всех промокодов"""
    if not is_admin(message.from_user.id):
        return
    
    promos = promo_manager.list_all_promocodes()
    
    if not promos:
        await message.answer("📋 Промокодов пока нет. Создайте первый с помощью /addpromo")
        return
    
    text = "🎟 <b>Список промокодов</b>\n\n"
    
    for promo in promos:
        status = "✅ Активен" if promo['active'] else "❌ Неактивен"
        discount_text = f"{promo['discount']}%" if promo['type'] == 'percent' else f"{promo['discount']} USDT"
        
        text += (
            f"<b>{promo['code']}</b> - {status}\n"
            f"  └ Скидка: {discount_text}\n"
            f"  └ Использований: {promo['uses']}"
        )
        
        if promo['max_uses']:
            text += f" / {promo['max_uses']}"
        
        text += f"\n  └ {promo['description']}\n\n"
    
    text += (
        "📝 <b>Команды:</b>\n"
        "/addpromo - Создать промокод\n"
        "/delpromo - Удалить промокод\n"
        "/togglepromo - Вкл/выкл промокод"
    )
    
    await message.answer(text, parse_mode="HTML")


@dp.message(Command("addpromo"))
async def add_promo_command(message: Message):
    """Добавить новый промокод"""
    if not is_admin(message.from_user.id):
        return
    
    # Парсим команду: /addpromo КОД СКИДКА ТИП МАКС_ИСПОЛЬЗОВАНИЙ ОПИСАНИЕ
    parts = message.text.split(maxsplit=5)
    
    if len(parts) < 3:
        await message.answer(
            "❌ <b>Неверный формат!</b>\n\n"
            "<b>Использование:</b>\n"
            "<code>/addpromo КОД СКИДКА [процент/фикс] [макс_исп] [описание]</code>\n\n"
            "<b>Примеры:</b>\n"
            "• <code>/addpromo SALE20 20</code>\n"
            "  (скидка 20%, без ограничений)\n\n"
            "• <code>/addpromo WELCOME 15 процент 100 Приветственная скидка</code>\n"
            "  (скидка 15%, макс 100 использований)\n\n"
            "• <code>/addpromo FIXED10 10 фикс Скидка 10 USDT</code>\n"
            "  (фиксированная скидка 10 USDT)",
            parse_mode="HTML"
        )
        return
    
    code = parts[1].upper()
    
    try:
        discount = float(parts[2])
    except:
        await message.answer("❌ Скидка должна быть числом!")
        return
    
    # Тип скидки
    promo_type = "percent"
    if len(parts) >= 4:
        if parts[3].lower() in ["фикс", "fixed", "фиксированная"]:
            promo_type = "fixed"
    
    # Максимум использований
    max_uses = None
    if len(parts) >= 5:
        try:
            max_uses = int(parts[4])
        except:
            pass
    
    # Описание
    description = ""
    if len(parts) >= 6:
        description = parts[5]
    
    # Добавляем промокод
    success = promo_manager.add_promocode(
        code=code,
        discount=discount,
        type=promo_type,
        description=description,
        max_uses=max_uses,
        one_per_user=True
    )
    
    if success:
        discount_text = f"{discount}%" if promo_type == "percent" else f"{discount} USDT"
        await message.answer(
            f"✅ <b>Промокод создан!</b>\n\n"
            f"🎟 Код: <code>{code}</code>\n"
            f"💰 Скидка: {discount_text}\n"
            f"📊 Макс. использований: {max_uses if max_uses else '∞'}\n"
            f"📝 Описание: {description if description else 'Нет'}",
            parse_mode="HTML"
        )
    else:
        await message.answer(f"❌ Промокод <code>{code}</code> уже существует!", parse_mode="HTML")


@dp.message(Command("delpromo"))
async def del_promo_command(message: Message):
    """Удалить промокод"""
    if not is_admin(message.from_user.id):
        return
    
    parts = message.text.split(maxsplit=1)
    
    if len(parts) < 2:
        await message.answer(
            "❌ <b>Неверный формат!</b>\n\n"
            "<b>Использование:</b>\n"
            "<code>/delpromo КОД</code>\n\n"
            "<b>Пример:</b>\n"
            "<code>/delpromo SALE20</code>",
            parse_mode="HTML"
        )
        return
    
    code = parts[1].upper()
    
    success = promo_manager.delete_promocode(code)
    
    if success:
        await message.answer(f"✅ Промокод <code>{code}</code> удален", parse_mode="HTML")
    else:
        await message.answer(f"❌ Промокод <code>{code}</code> не найден", parse_mode="HTML")


@dp.message(Command("togglepromo"))
async def toggle_promo_command(message: Message):
    """Включить/выключить промокод"""
    if not is_admin(message.from_user.id):
        return
    
    parts = message.text.split(maxsplit=1)
    
    if len(parts) < 2:
        await message.answer(
            "❌ <b>Неверный формат!</b>\n\n"
            "<b>Использование:</b>\n"
            "<code>/togglepromo КОД</code>\n\n"
            "<b>Пример:</b>\n"
            "<code>/togglepromo SALE20</code>",
            parse_mode="HTML"
        )
        return
    
    code = parts[1].upper()
    
    new_state = promo_manager.toggle_promocode(code)
    
    if new_state is not None:
        status = "активирован ✅" if new_state else "деактивирован ❌"
        await message.answer(f"Промокод <code>{code}</code> {status}", parse_mode="HTML")
    else:
        await message.answer(f"❌ Промокод <code>{code}</code> не найден", parse_mode="HTML")


async def cleanup_invoices():
    """Раз в час удаляет инвойсы старше 2 часов."""
    while True:
        await asyncio.sleep(3600)
        cutoff = time.time() - 7200
        expired = [iid for iid, d in list(INVOICES.items()) if d.get("created_at", 0) < cutoff]
        for iid in expired:
            INVOICES.pop(iid, None)
        if expired:
            print(f"[cleanup] Удалено {len(expired)} старых инвойсов")


# ===== RUN =====
async def main():
    print("=" * 50)
    print("🚀 BOT STARTED (MAINNET)")
    print("=" * 50)
    print(f"📅 Время запуска: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"🤖 Админы: {ADMINS}")
    print("=" * 50)
    asyncio.create_task(cleanup_invoices())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
