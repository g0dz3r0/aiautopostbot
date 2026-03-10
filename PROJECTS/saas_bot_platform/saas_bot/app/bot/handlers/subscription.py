"""
Subscription handler — покупка подписки напрямую через CryptoBot.
Без кошелька: пользователь выбирает план → выбирает валюту → оплачивает → подписка активируется.
"""
from decimal import Decimal

from aiogram import F, Router
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CryptoBotInvoice, TronInvoice, SubscriptionPlan, User, UserRole
from app.services.payment.cryptobot import cryptobot_service
from app.services.subscription_service import PLAN_LIMITS, subscription_service


async def _notify_admins_payment(bot, user: User, plan_name: str, amount: str, method: str):
    """Уведомляем всех супер-админов о новом платеже."""
    import html as _html
    from app.config.settings import settings
    name = _html.escape(user.full_name or user.username or f"ID:{user.telegram_id}")
    username = _html.escape(user.username or "—")
    text = (
        f"💰 <b>Новый платёж!</b>\n\n"
        f"👤 Пользователь: {name} (@{username})"
        f" [<code>{user.telegram_id}</code>]\n"
        f"📦 План: <b>{_html.escape(plan_name)}</b>\n"
        f"💵 Сумма: <b>{_html.escape(amount)}</b>\n"
        f"💳 Метод: {_html.escape(method)}"
    )
    for admin_id in settings.super_admin_list:
        try:
            await bot.send_message(admin_id, text)
        except Exception:
            pass


router = Router()

PLAN_ASSETS = ["USDT"]


def kb_plans(current_plan: SubscriptionPlan) -> InlineKeyboardMarkup:
    rows = []
    for plan, limits in PLAN_LIMITS.items():
        if plan == SubscriptionPlan.FREE:
            continue
        price = limits["price_monthly"]
        name = limits["name"]
        mark = " ✅" if plan == current_plan else ""
        rows.append([InlineKeyboardButton(
            text=f"{name} — ${price}/мес{mark}",
            callback_data=f"sub_buy:{plan.value}",
        )])
    rows.append([InlineKeyboardButton(text="◀️ Назад", callback_data="sub_back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_assets(plan_value: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💵 Оплатить USDT (TRC20)", callback_data=f"sub_asset:{plan_value}:USDT")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="sub_back")],
    ])


def profile_text(user: User) -> str:
    limits = PLAN_LIMITS[user.subscription_plan]
    exp = user.subscription_expires_at.strftime("%d.%m.%Y") if user.subscription_expires_at else "—"
    return (
        f"👤 <b>Профиль</b>\n\n"
        f"🆔 Telegram ID: <code>{user.telegram_id}</code>\n"
        f"💳 План: <b>{limits['name']}</b>\n"
        f"📅 Активен до: {exp}\n\n"
        f"<b>Лимиты плана:</b>\n"
        f"  📢 Каналов: {limits['max_channels']}\n"
        f"  📡 Источников: {limits['max_sources']}\n"
        f"  📝 Постов/мес: {limits['max_posts_per_month']}\n"
        f"  Использовано: {user.posts_used_this_month}/{limits['max_posts_per_month']}"
    )


def kb_profile(user: User) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="💳 Купить / сменить план", callback_data="sub_plans")]]
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ──────────────────────────────────────────────────────────────────────────────
# ПРОФИЛЬ
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text == "👤 Профиль")
async def show_profile(message: Message, user: User):
    await message.answer(profile_text(user), reply_markup=kb_profile(user))


@router.callback_query(F.data == "sub_back")
async def cb_sub_back(callback: CallbackQuery, user: User):
    assert isinstance(callback.message, Message)
    await callback.message.edit_text(profile_text(user), reply_markup=kb_profile(user))
    await callback.answer()


# ──────────────────────────────────────────────────────────────────────────────
# ВЫБОР ПЛАНА
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data == "sub_plans")
async def cb_sub_plans(callback: CallbackQuery, user: User):
    assert isinstance(callback.message, Message)
    await callback.message.edit_text(
        "💳 <b>Выбери план подписки:</b>\n\n"
        "⭐️ <b>Базовый — $5/мес</b>\n"
        "  1 канал, 5 источников, 100 постов\n\n"
        "🚀 <b>Про — $15/мес</b>\n"
        "  5 каналов, 20 источников, 500 постов\n\n"
        "♾ <b>Безлимит — $40/мес</b>\n"
        "  Всё без ограничений",
        reply_markup=kb_plans(user.subscription_plan),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("sub_buy:"))
async def cb_sub_buy(callback: CallbackQuery, session: AsyncSession, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    plan_value = callback.data.split(":")[1]
    try:
        plan = SubscriptionPlan(plan_value)
    except ValueError:
        await callback.answer("❌ Неверный план", show_alert=True)
        return

    limits = PLAN_LIMITS[plan]
    price = limits["price_monthly"]

    # Сразу создаём инвойс USDT без промежуточного экрана выбора валюты
    await callback.message.edit_text("⏳ Создаю инвойс...")
    from app.services.payment.cryptobot import cryptobot_service
    try:
        invoice = await cryptobot_service.create_invoice(
            session=session,
            user=user,
            amount=price,
            asset="USDT",
            description=f"Подписка {limits['name']} на 1 месяц",
        )
        assert invoice is not None
        invoice.description = f"sub:{plan_value}"  # type: ignore[attr-defined]
        await session.commit()

        pay_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💵 Оплатить USDT", url=invoice.pay_url)],
            [InlineKeyboardButton(
                text="✅ Проверить оплату",
                callback_data=f"sub_check:{invoice.invoice_id}:{plan_value}",
            )],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="sub_plans")],
        ])

        await callback.message.edit_text(
            f"📄 <b>Инвойс создан</b>\n\n"
            f"📦 План: <b>{limits['name']}</b>\n"
            f"💵 Сумма: <b>${price} USDT</b>\n"
            f"⏱ Действует 1 час\n\n"
            f"После оплаты нажми <b>«Проверить оплату»</b>:",
            reply_markup=pay_kb,
        )
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка: {e}")
    await callback.answer()


# ──────────────────────────────────────────────────────────────────────────────
# СОЗДАНИЕ ИНВОЙСА
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("sub_asset:"))
async def cb_sub_asset(callback: CallbackQuery, session: AsyncSession, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    _, plan_value, asset = callback.data.split(":")
    try:
        plan = SubscriptionPlan(plan_value)
    except ValueError:
        await callback.answer("❌ Неверный план", show_alert=True)
        return

    limits = PLAN_LIMITS[plan]
    price = limits["price_monthly"]

    await callback.message.edit_text("⏳ Создаю инвойс...")

    try:
        invoice = await cryptobot_service.create_invoice(
            session=session,
            user=user,
            amount=price,
            asset=asset,
            description=f"Подписка {limits['name']} на 1 месяц",
        )
        assert invoice is not None
        # Сохраняем план в payload инвойса
        invoice.description = f"sub:{plan_value}"  # type: ignore[attr-defined]
        await session.commit()

        pay_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"💳 Оплатить {asset}", url=invoice.pay_url)],
            [InlineKeyboardButton(
                text="✅ Проверить оплату",
                callback_data=f"sub_check:{invoice.invoice_id}:{plan_value}",
            )],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="sub_plans")],
        ])

        await callback.message.edit_text(
            f"📄 <b>Инвойс создан</b>\n\n"
            f"📦 План: <b>{limits['name']}</b>\n"
            f"💵 Сумма: <b>${price}</b> в {asset}\n"
            f"⏱ Действует 1 час\n\n"
            f"После оплаты нажми <b>«Проверить оплату»</b>:",
            reply_markup=pay_kb,
        )
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка: {e}")

    await callback.answer()


# ──────────────────────────────────────────────────────────────────────────────
# ПРОВЕРКА ОПЛАТЫ И АКТИВАЦИЯ
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("sub_check:"))
async def cb_sub_check(callback: CallbackQuery, session: AsyncSession, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    parts = callback.data.split(":")
    invoice_id = int(parts[1])
    plan_value = parts[2]

    result = await session.execute(
        select(CryptoBotInvoice).where(CryptoBotInvoice.invoice_id == invoice_id)
    )
    invoice = result.scalar_one_or_none()

    if not invoice:
        await callback.answer("❌ Инвойс не найден", show_alert=True)
        return

    if invoice.status == "paid":
        await callback.answer("✅ Подписка уже активирована!", show_alert=True)
        return

    await callback.answer("⏳ Проверяю...")

    # Запрашиваем статус у CryptoBot
    try:
        import aiohttp as _aiohttp
        async with _aiohttp.ClientSession() as http:
            async with http.get(
                f"{cryptobot_service.api_url}/getInvoices",
                headers=cryptobot_service.headers,
                params={"invoice_ids": str(invoice_id)},
            ) as resp:
                data = await resp.json()

        if not data.get("ok") or not data["result"]["items"]:
            await callback.message.answer("⏳ Платёж ещё не поступил. Попробуйте через минуту.")
            return

        item = data["result"]["items"][0]
        if item["status"] != "paid":
            await callback.message.answer("⏳ Платёж ещё не поступил. Попробуйте через минуту.")
            return

        # Активируем подписку
        plan = SubscriptionPlan(plan_value)
        invoice.status = "paid"
        subscription_service.activate_plan(user, plan, months=1)
        await session.commit()

        # Уведомляем админов
        limits = PLAN_LIMITS[plan]
        await _notify_admins_payment(
            callback.bot, user,
            plan_name=limits["name"],
            amount=f"${limits['price_monthly']} USDT",
            method="CryptoBot",
        )

        limits = PLAN_LIMITS[plan]
        await callback.message.edit_text(
            f"🎉 <b>Подписка активирована!</b>\n\n"
            f"📦 План: <b>{limits['name']}</b>\n"
            f"📅 Активен до: {user.subscription_expires_at.strftime('%d.%m.%Y') if user.subscription_expires_at else '—'}\n\n"
            f"Теперь тебе доступно:\n"
            f"  📢 Каналов: {limits['max_channels']}\n"
            f"  📡 Источников: {limits['max_sources']}\n"
            f"  📝 Постов/мес: {limits['max_posts_per_month']}",
        )

    except Exception as e:
        await callback.message.answer(f"❌ Ошибка проверки: {e}")


# ──────────────────────────────────────────────────────────────────────────────
# TRON ОПЛАТА
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("sub_tron:"))
async def cb_sub_tron(callback: CallbackQuery, session: AsyncSession, user: User):
    """Создаём TRON инвойс и показываем адрес для оплаты."""
    assert callback.data
    assert isinstance(callback.message, Message)
    plan_value = callback.data.split(":")[1]
    try:
        plan = SubscriptionPlan(plan_value)
    except ValueError:
        await callback.answer("❌ Неверный план", show_alert=True)
        return

    limits = PLAN_LIMITS[plan]
    usd = limits["price_monthly"]

    await callback.answer("⏳ Генерирую адрес...")
    await callback.message.edit_text("⏳ Получаю курс TRX...")

    from app.services.payment.tron import (
        get_trx_usd_rate, usd_to_trx, get_invoice_address,
        get_payment_url, INVOICE_EXPIRE_MINUTES, trx_to_sun
    )
    from datetime import datetime, timezone, timedelta

    rate = await get_trx_usd_rate()
    trx_amount = usd_to_trx(usd, rate=rate)

    # Создаём запись инвойса сначала — нужен id для адреса
    invoice = TronInvoice(
        user_id=user.id,
        plan=plan_value,
        amount_usd=usd,
        amount_trx=trx_amount,
        trx_usd_rate=rate,
        address="pending",
        status="pending",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=INVOICE_EXPIRE_MINUTES),
    )
    session.add(invoice)
    await session.flush()  # получаем invoice.id

    # Генерируем детерминированный адрес
    address, _ = get_invoice_address(invoice.id)
    invoice.address = address
    await session.commit()

    explorer_url = get_payment_url(address)

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Я оплатил — проверить", callback_data=f"tron_check:{invoice.id}")],
        [InlineKeyboardButton(text="🔗 Открыть в эксплорере", url=explorer_url)],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="sub_plans")],
    ])

    await callback.message.edit_text(
        f"🔷 <b>Оплата через TRON (Testnet)</b>\n\n"
        f"📦 План: <b>{limits['name']}</b>\n"
        f"💵 Сумма: <b>${usd}</b> = <b>{trx_amount} TRX</b>\n"
        f"💱 Курс зафиксирован: $1 = {1/rate:.1f} TRX\n\n"
        f"📬 <b>Отправь TRX на адрес:</b>\n"
        f"<code>{address}</code>\n\n"
        f"⏱ Инвойс действует <b>{INVOICE_EXPIRE_MINUTES} минут</b>\n\n"
        f"🧪 Получить тестовые TRX: nileex.io\n\n"
        f"После отправки нажми <b>«Я оплатил»</b>:",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("tron_check:"))
async def cb_tron_check(callback: CallbackQuery, session: AsyncSession, user: User):
    """Проверяем поступление TRX на адрес инвойса."""
    assert callback.data
    assert isinstance(callback.message, Message)
    invoice_id = int(callback.data.split(":")[1])

    result = await session.execute(
        select(TronInvoice).where(TronInvoice.id == invoice_id, TronInvoice.user_id == user.id)
    )
    invoice = result.scalar_one_or_none()

    if not invoice:
        await callback.answer("❌ Инвойс не найден", show_alert=True)
        return

    if invoice.status == "paid":
        await callback.answer("✅ Уже оплачено!", show_alert=True)
        return

    from datetime import datetime, timezone
    if invoice.expires_at and invoice.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        invoice.status = "expired"
        await session.commit()
        await callback.answer("❌ Инвойс истёк. Создай новый.", show_alert=True)
        return

    await callback.answer("⏳ Проверяю блокчейн...")

    from app.services.payment.tron import check_payment, trx_to_sun
    created_ts = int(invoice.created_at.timestamp()) if invoice.created_at else 0
    expected_sun = trx_to_sun(invoice.amount_trx)

    tx = await check_payment(invoice.address, expected_sun, since_timestamp=created_ts)

    if not tx:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Проверить ещё раз", callback_data=f"tron_check:{invoice.id}")],
            [InlineKeyboardButton(text="◀️ Назад к планам", callback_data="sub_plans")],
        ])
        await callback.message.edit_text(
            f"⏳ <b>Платёж не найден</b>\n\n"
            f"Адрес: <code>{invoice.address}</code>\n"
            f"Ожидаю: <b>{invoice.amount_trx} TRX</b>\n\n"
            f"Транзакции в Nile Testnet появляются через 1-3 минуты.\n"
            f"Попробуй ещё раз через минуту.",
            reply_markup=kb,
        )
        return

    # Оплачено — активируем подписку
    invoice.status = "paid"
    invoice.txid = tx["txid"]
    invoice.paid_at = datetime.now(timezone.utc)

    plan = SubscriptionPlan(invoice.plan)
    subscription_service.activate_plan(user, plan, months=1)
    await session.commit()

    # Уведомляем админов
    limits_tron = PLAN_LIMITS[plan]
    await _notify_admins_payment(
        callback.bot, user,
        plan_name=limits_tron["name"],
        amount=f"${invoice.amount_usd} (TRX)",
        method="TRON",
    )

    limits = PLAN_LIMITS[plan]
    await callback.message.edit_text(
        f"🎉 <b>Оплата подтверждена!</b>\n\n"
        f"✅ TXID: <code>{tx['txid'][:20]}...</code>\n"
        f"💰 Получено: <b>{tx['amount_trx']:.2f} TRX</b>\n\n"
        f"📦 План <b>{limits['name']}</b> активирован!\n"
        f"📅 Действует до: {user.subscription_expires_at.strftime('%d.%m.%Y') if user.subscription_expires_at else '—'}"
    )