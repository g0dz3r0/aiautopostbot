"""
Subscription handler — покупка подписки напрямую через CryptoBot.
Без кошелька: пользователь выбирает план → выбирает валюту → оплачивает → подписка активируется.
"""
import logging
from decimal import Decimal

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CryptoBotInvoice, TronInvoice, SubscriptionPlan, User, UserRole
from app.services.payment.cryptobot import cryptobot_service
from app.services.subscription_service import PLAN_LIMITS, subscription_service
from app.i18n import get_lang, t


class GroqKeyStates(StatesGroup):
    waiting_key = State()


class UserbotState(StatesGroup):
    waiting_phone = State()
    waiting_code = State()
    waiting_password = State()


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
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


router = Router()

PLAN_ASSETS = ["USDT"]


def kb_plans(current_plan: SubscriptionPlan, lang: str = "ru") -> InlineKeyboardMarkup:
    rows = []
    for plan, limits in PLAN_LIMITS.items():
        if plan == SubscriptionPlan.FREE:
            continue
        mark = " ✅" if plan == current_plan else ""
        if plan == SubscriptionPlan.LIFETIME:
            price = limits["price_lifetime"]
            rows.append([InlineKeyboardButton(
                text=t("sub_plan_lifetime_price", lang, name=limits['name'], price=price) + mark,
                callback_data=f"sub_buy:{plan.value}",
            )])
        else:
            price = limits["price_monthly"]
            rows.append([InlineKeyboardButton(
                text=t("sub_plan_monthly_price", lang, name=limits['name'], price=price) + mark,
                callback_data=f"sub_buy:{plan.value}",
            )])
    rows.append([InlineKeyboardButton(text=t("btn_back", lang), callback_data="sub_back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_assets(plan_value: str, lang: str = "ru") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t("btn_pay_usdt", lang) + " (TRC20)", callback_data=f"sub_asset:{plan_value}:USDT")],
        [InlineKeyboardButton(text=t("btn_back", lang), callback_data="sub_back")],
    ])


def profile_text(user: User) -> str:
    lang = get_lang(user)
    limits = PLAN_LIMITS[user.subscription_plan]
    if user.subscription_plan == SubscriptionPlan.LIFETIME:
        exp = t("profile_lifetime_exp", lang)
    elif user.subscription_expires_at:
        exp = user.subscription_expires_at.strftime("%d.%m.%Y")
    else:
        exp = "—"
    max_p = limits['max_posts_per_month']
    max_ch = limits['max_channels']
    max_src = limits['max_sources']
    posts_str = "∞" if max_p >= 9999 else str(max_p)
    ch_str = "∞" if max_ch >= 9999 else str(max_ch)
    src_str = "∞" if max_src >= 9999 else str(max_src)
    groq_status = "✅ подключён" if getattr(user, "groq_api_key", None) else "❌ не задан"
    return (
        f"{t('profile_title', lang)}\n\n"
        f"🆔 Telegram ID: <code>{user.telegram_id}</code>\n"
        f"{t('profile_plan', lang, plan=limits['name'])}\n"
        f"{t('profile_active_until', lang, exp=exp)}\n\n"
        f"{t('profile_limits', lang)}\n"
        f"{t('profile_channels', lang, n=ch_str)}\n"
        f"{t('profile_sources', lang, n=src_str)}\n"
        f"{t('profile_posts_month', lang, n=posts_str)}\n"
        f"{t('profile_used', lang, used=user.posts_used_this_month, total=posts_str)}\n\n"
        f"🤖 <b>Groq API ключ:</b> {groq_status}"
    )


def kb_profile(user: User) -> InlineKeyboardMarkup:
    lang = get_lang(user)
    groq_btn_text = "🔑 Удалить Groq ключ" if getattr(user, "groq_api_key", None) else "🔑 Добавить Groq ключ"
    rows = [
        [InlineKeyboardButton(text=t("btn_buy_plan", lang), callback_data="sub_plans")],
        [InlineKeyboardButton(text=groq_btn_text, callback_data="profile_groq_key")],
    ]
    if user.role == UserRole.SUPER_ADMIN:
        ub_enabled = getattr(user, "userbot_enabled", False)
        ub_session = getattr(user, "userbot_session", None)
        if ub_session and ub_enabled:
            ub_btn_text = "🤖 Юзербот ✅ (отключить)"
        elif ub_session:
            ub_btn_text = "🤖 Юзербот (включить)"
        else:
            ub_btn_text = "🤖 Юзербот (настроить)"
        rows.append([InlineKeyboardButton(text=ub_btn_text, callback_data="profile_userbot")])
    else:
        rows.append([InlineKeyboardButton(text="🤖 Юзербот — недоступно", callback_data="userbot_unavailable")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ──────────────────────────────────────────────────────────────────────────────
# ПРОФИЛЬ
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text.in_({"👤 Профиль", "👤 Profile"}))
async def show_profile(message: Message, user: User):
    await message.answer(profile_text(user), reply_markup=kb_profile(user))


# ──────────────────────────────────────────────────────────────────────────────
# GROQ API KEY
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data == "profile_groq_key")
async def cb_groq_key(callback: CallbackQuery, session: AsyncSession, user: User, state: FSMContext):
    assert isinstance(callback.message, Message)
    if user.groq_api_key:
        # Если ключ уже есть — удаляем
        user.groq_api_key = None
        await session.commit()
        await callback.message.edit_text(profile_text(user), reply_markup=kb_profile(user))
        await callback.answer("Groq API ключ удалён", show_alert=True)
    else:
        # Просим ввести ключ
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Отмена", callback_data="profile_groq_cancel")]
        ])
        await callback.message.edit_text(
            "🔑 <b>Groq API ключ</b>\n\n"
            "Введи свой Groq API ключ. Получить бесплатно: console.groq.com\n\n"
            "Ключ выглядит так: <code>gsk_...</code>",
            reply_markup=kb,
        )
        await state.set_state(GroqKeyStates.waiting_key)
        await callback.answer()


@router.callback_query(F.data == "profile_groq_cancel")
async def cb_groq_cancel(callback: CallbackQuery, user: User, state: FSMContext):
    assert isinstance(callback.message, Message)
    await state.clear()
    await callback.message.edit_text(profile_text(user), reply_markup=kb_profile(user))
    await callback.answer()


@router.message(GroqKeyStates.waiting_key)
async def msg_groq_key(message: Message, session: AsyncSession, user: User, state: FSMContext):
    from app.services.ai_service import validate_groq_key
    key = (message.text or "").strip()

    if not key.startswith("gsk_") or len(key) < 20:
        await message.answer(
            "Неверный формат. Ключ должен начинаться с <code>gsk_</code>\n\nПопробуй ещё раз или нажми Отмена."
        )
        return

    await message.answer("⏳ Проверяю ключ...")
    valid = await validate_groq_key(key)
    if not valid:
        await message.answer(
            "Ключ недействителен или превышен лимит. Проверь ключ на console.groq.com и попробуй ещё раз."
        )
        return

    user.groq_api_key = key
    await session.commit()
    await state.clear()
    await message.answer(
        "Groq API ключ сохранён. Теперь AI переписывает посты через твой ключ.",
        reply_markup=kb_profile(user),
    )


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
    lang = get_lang(user)
    assert isinstance(callback.message, Message)
    await callback.message.edit_text(
        t("sub_plans_header", lang),
        reply_markup=kb_plans(user.subscription_plan, lang),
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

    lang = get_lang(user)
    limits = PLAN_LIMITS[plan]
    # Lifetime использует разовую цену, остальные — месячную
    if plan == SubscriptionPlan.LIFETIME:
        price = limits["price_lifetime"]
        desc_suffix = t("sub_plan_lifetime_suffix", lang)
    else:
        price = limits["price_monthly"]
        desc_suffix = t("sub_plan_monthly_suffix", lang)

    await callback.message.edit_text(t("sub_creating_invoice", lang))
    from app.services.payment.cryptobot import cryptobot_service
    try:
        invoice = await cryptobot_service.create_invoice(
            session=session,
            user=user,
            amount=price,
            asset="USDT",
            description=f"Subscription {limits['name']} {desc_suffix}",
        )
        assert invoice is not None
        invoice.description = f"sub:{plan_value}"  # type: ignore[attr-defined]
        await session.commit()

        pay_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=t("btn_pay_usdt", lang), url=invoice.pay_url)],
            [InlineKeyboardButton(
                text=t("btn_check_payment", lang),
                callback_data=f"sub_check:{invoice.invoice_id}:{plan_value}",
            )],
            [InlineKeyboardButton(text=t("btn_back", lang), callback_data="sub_plans")],
        ])

        await callback.message.edit_text(
            t("sub_invoice_created", lang, plan=limits['name'], price=price),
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
        was_free = user.subscription_plan == SubscriptionPlan.FREE

        if plan == SubscriptionPlan.LIFETIME:
            subscription_service.activate_lifetime(user)
        else:
            subscription_service.activate_plan(user, plan, months=1)

        # Реферальная награда: если пользователь впервые платит и был приглашён
        if was_free and user.referred_by_id and not user.referral_rewarded:
            referrer_result = await session.execute(
                select(User).where(User.id == user.referred_by_id)
            )
            referrer = referrer_result.scalar_one_or_none()
            if referrer and referrer.subscription_plan != SubscriptionPlan.FREE:
                from datetime import timedelta
                if referrer.subscription_expires_at:
                    referrer.subscription_expires_at += timedelta(days=7)
                else:
                    from datetime import datetime, timezone
                    referrer.subscription_expires_at = datetime.now(timezone.utc) + timedelta(days=7)
                user.referral_rewarded = True
                try:
                    await callback.bot.send_message(
                        referrer.telegram_id,
                        f"🎁 <b>+7 дней к подписке!</b>\n\n"
                        f"Твой реферал активировал подписку. Тебе начислено 7 дней бонуса!",
                    )
                except Exception as _e:
                    logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

        await session.commit()

        # Уведомляем админов
        limits = PLAN_LIMITS[plan]
        price_str = f"${limits['price_lifetime']}" if plan == SubscriptionPlan.LIFETIME else f"${limits['price_monthly']}/мес"
        await _notify_admins_payment(
            callback.bot, user,
            plan_name=limits["name"],
            amount=f"{price_str} USDT",
            method="CryptoBot",
        )

        limits = PLAN_LIMITS[plan]
        max_p = limits['max_posts_per_month']
        exp_str = "♾️ Навсегда" if plan == SubscriptionPlan.LIFETIME else (
            user.subscription_expires_at.strftime('%d.%m.%Y') if user.subscription_expires_at else "—"
        )
        await callback.message.edit_text(
            f"🎉 <b>Подписка активирована!</b>\n\n"
            f"📦 План: <b>{limits['name']}</b>\n"
            f"📅 Активен до: {exp_str}\n\n"
            f"Теперь тебе доступно:\n"
            f"  📢 Каналов: {'∞' if limits['max_channels'] >= 9999 else limits['max_channels']}\n"
            f"  📡 Источников: {'∞' if limits['max_sources'] >= 9999 else limits['max_sources']}\n"
            f"  📝 Постов/мес: {'∞' if max_p >= 9999 else max_p}",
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


# ──────────────────────────────────────────────────────────────────────────────
# 🤖 ЮЗЕРБОТ — авторизация и управление
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data == "profile_userbot")
async def cb_profile_userbot(callback: CallbackQuery, session: AsyncSession, user: User, state: FSMContext):
    assert isinstance(callback.message, Message)
    from app.services import userbot_service as _ub

    ub_session = getattr(user, "userbot_session", None)
    ub_enabled = getattr(user, "userbot_enabled", False)

    if ub_session and ub_enabled:
        # Toggle off
        user.userbot_enabled = False
        await session.commit()
        await callback.message.edit_text(profile_text(user), reply_markup=kb_profile(user))
        await callback.answer("🤖 Юзербот отключён", show_alert=True)
        return

    if ub_session and not ub_enabled:
        # Re-enable
        user.userbot_enabled = True
        await session.commit()
        await callback.message.edit_text(profile_text(user), reply_markup=kb_profile(user))
        await callback.answer("🤖 Юзербот включён", show_alert=True)
        return

    if not _ub.is_available():
        await callback.answer(
            "Юзербот не настроен на сервере (нет TELEGRAM_API_ID/API_HASH)",
            show_alert=True,
        )
        return

    # Start auth flow
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="userbot_cancel")]
    ])
    await callback.message.edit_text(
        "🤖 <b>Настройка юзербота</b>\n\n"
        "Введи номер телефона в международном формате:\n"
        "<code>+79001234567</code>",
        reply_markup=kb,
    )
    await state.set_state(UserbotState.waiting_phone)
    await callback.answer()


@router.callback_query(F.data == "userbot_unavailable")
async def cb_userbot_unavailable(callback: CallbackQuery):
    await callback.answer("🤖 Юзербот доступен только администраторам", show_alert=True)


@router.callback_query(F.data == "userbot_cancel")
async def cb_userbot_cancel(callback: CallbackQuery, user: User, state: FSMContext):
    assert isinstance(callback.message, Message)
    await state.clear()
    from app.services import userbot_service as _ub
    await _ub.cancel_auth(user.telegram_id)
    await callback.message.edit_text(profile_text(user), reply_markup=kb_profile(user))
    await callback.answer()


@router.message(UserbotState.waiting_phone)
async def msg_userbot_phone(message: Message, user: User, state: FSMContext):
    phone = (message.text or "").strip()
    if not phone.startswith("+") or len(phone) < 8:
        await message.answer("Введи корректный номер телефона, например: <code>+79001234567</code>")
        return

    await message.answer("⏳ Отправляю код подтверждения...")
    from app.services import userbot_service as _ub
    result = await _ub.start_auth(user.telegram_id, phone)
    if not result:
        await message.answer(
            "❌ Не удалось отправить код. Проверь номер или попробуй позже.",
            reply_markup=kb_profile(user),
        )
        await state.clear()
        return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="userbot_cancel")]
    ])
    await message.answer(
        "📱 Код отправлен в Telegram.\n\nВведи полученный код (формат: <code>12345</code>):",
        reply_markup=kb,
    )
    await state.set_state(UserbotState.waiting_code)


@router.message(UserbotState.waiting_code)
async def msg_userbot_code(message: Message, session: AsyncSession, user: User, state: FSMContext):
    code = (message.text or "").strip()
    if not code.isdigit() or len(code) < 4:
        await message.answer("Введи числовой код из Telegram.")
        return

    from app.services import userbot_service as _ub
    session_str, needs_2fa = await _ub.confirm_code(user.telegram_id, code)

    if needs_2fa:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="❌ Отмена", callback_data="userbot_cancel")]
        ])
        await message.answer(
            "🔒 Требуется пароль двухфакторной аутентификации.\n\nВведи пароль 2FA:",
            reply_markup=kb,
        )
        await state.set_state(UserbotState.waiting_password)
        return

    if not session_str:
        await message.answer("❌ Неверный код или истёк срок. Попробуй снова.", reply_markup=kb_profile(user))
        await state.clear()
        return

    user.userbot_session = session_str
    user.userbot_enabled = True
    await session.commit()
    await state.clear()
    await message.answer(
        "✅ <b>Юзербот подключён!</b>\n\n"
        "Посты теперь будут публиковаться через твой аккаунт (поддержка Premium эмодзи).",
        reply_markup=kb_profile(user),
    )


@router.message(UserbotState.waiting_password)
async def msg_userbot_password(message: Message, session: AsyncSession, user: User, state: FSMContext):
    password = (message.text or "").strip()
    if not password:
        await message.answer("Введи пароль 2FA.")
        return

    from app.services import userbot_service as _ub
    session_str = await _ub.confirm_password(user.telegram_id, password)

    if not session_str:
        await message.answer("❌ Неверный пароль. Попробуй ещё раз.", reply_markup=kb_profile(user))
        await state.clear()
        return

    user.userbot_session = session_str
    user.userbot_enabled = True
    await session.commit()
    await state.clear()
    await message.answer(
        "✅ <b>Юзербот подключён!</b>\n\n"
        "Посты теперь будут публиковаться через твой аккаунт (поддержка Premium эмодзи).",
        reply_markup=kb_profile(user),
    )