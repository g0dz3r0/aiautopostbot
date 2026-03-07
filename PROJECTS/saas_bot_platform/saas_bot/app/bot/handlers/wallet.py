"""Wallet handlers — баланс, пополнение, история."""
from decimal import Decimal, InvalidOperation

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import kb_asset_select, kb_deposit_amounts, kb_wallet_main
from app.db.models import Project, User
from app.services.payment.cryptobot import cryptobot_service
from app.services.wallet_service import wallet_service

router = Router()


class DepositState(StatesGroup):
    waiting_amount = State()


# ──────────────────────────────────────────────────────────────────────────────
# WALLET BALANCE
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text == "💰 Кошелёк")
async def show_wallet(message: Message, session: AsyncSession, user: User):
    balance = await wallet_service.get_balance(session, user)
    history = await wallet_service.get_history(session, user, limit=5)

    text = (
        f"💰 <b>Ваш кошелёк</b>\n\n"
        f"💵 Баланс: <b>${balance:.2f} USD</b>\n"
    )

    if history:
        text += "\n📋 <b>Последние операции:</b>\n"
        icons = {
            "deposit": "➕", "purchase": "🛒", "commission": "💸",
            "refund": "↩️", "withdrawal": "📤", "platform_fee": "🏦",
        }
        for tx in history:
            sign = "+" if tx.amount > 0 else ""
            icon = icons.get(tx.type.value, "•")
            date = tx.created_at.strftime("%d.%m %H:%M")
            text += f"{icon} {sign}{tx.amount:.2f} $ — {tx.description or tx.type.value} <i>{date}</i>\n"

    await message.answer(text, parse_mode="HTML", reply_markup=kb_wallet_main())


# ──────────────────────────────────────────────────────────────────────────────
# DEPOSIT FLOW
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data == "wallet:deposit")
async def cb_deposit_start(callback: CallbackQuery):
    assert isinstance(callback.message, Message)
    await callback.message.edit_text(
        "💳 <b>Пополнение кошелька</b>\n\n"
        "Выберите сумму или введите свою (в USD):\n"
        "Минимум: <b>$1</b>",
        parse_mode="HTML",
        reply_markup=kb_deposit_amounts(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("deposit:"))
async def cb_deposit_amount(callback: CallbackQuery, state: FSMContext):
    assert callback.data
    assert isinstance(callback.message, Message)
    amount_str = callback.data.split(":")[1]

    if amount_str == "custom":
        await callback.message.edit_text(
            "✏️ Введите сумму пополнения в USD (например: 15.50):"
        )
        await state.set_state(DepositState.waiting_amount)
        await callback.answer()
        return

    amount = Decimal(amount_str)
    await _show_asset_choice(callback, amount)
    await callback.answer()


@router.message(DepositState.waiting_amount)
async def process_custom_amount(message: Message, state: FSMContext):
    if not message.text:
        return
    try:
        amount = Decimal(message.text.strip().replace(",", "."))
        if amount < Decimal("1"):
            await message.answer("❌ Минимальная сумма: $1")
            return
        if amount > Decimal("10000"):
            await message.answer("❌ Максимальная сумма: $10,000")
            return
    except InvalidOperation:
        await message.answer("❌ Неверный формат. Введите число, например: 25.50")
        return

    await state.clear()
    await message.answer(
        f"💵 Сумма: <b>${amount:.2f}</b>\n\nВыберите криптовалюту для оплаты:",
        parse_mode="HTML",
        reply_markup=kb_asset_select(amount),
    )


async def _show_asset_choice(callback: CallbackQuery, amount: Decimal):
    assert isinstance(callback.message, Message)
    await callback.message.edit_text(
        f"💵 Сумма: <b>${amount:.2f}</b>\n\nВыберите криптовалюту:",
        parse_mode="HTML",
        reply_markup=kb_asset_select(amount),
    )


@router.callback_query(F.data.startswith("pay_asset:"))
async def cb_pay_asset(
    callback: CallbackQuery,
    session: AsyncSession,
    user: User,
):
    assert callback.data
    assert isinstance(callback.message, Message)
    _, amount_str, asset = callback.data.split(":")
    amount = Decimal(amount_str)

    await callback.message.edit_text("⏳ Создаём инвойс...")

    try:
        invoice = await cryptobot_service.create_invoice(
            session=session,
            user=user,
            amount=amount,
            asset=asset,
            description=f"Пополнение кошелька ${amount:.2f}",
        )
        assert invoice is not None
        await session.commit()

        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
        pay_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"💳 Оплатить {asset}", url=invoice.pay_url)],
            [InlineKeyboardButton(text="✅ Проверить оплату", callback_data=f"check_invoice:{invoice.invoice_id}")],
        ])

        await callback.message.edit_text(
            f"📄 <b>Инвойс создан</b>\n\n"
            f"💵 Сумма: <b>${amount:.2f}</b> в {asset}\n"
            f"⏱ Действует 1 час\n\n"
            f"После оплаты нажмите <b>«Проверить оплату»</b>:",
            parse_mode="HTML",
            reply_markup=pay_kb,
        )
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка создания инвойса: {e}")

    await callback.answer()


@router.callback_query(F.data.startswith("check_invoice:"))
async def cb_check_invoice(callback: CallbackQuery, session: AsyncSession, user: User):
    """Ручная проверка (для случаев когда webhook не дошёл)."""
    assert callback.data
    invoice_id = int(callback.data.split(":")[1])

    from sqlalchemy import select
    from app.db.models import CryptoBotInvoice

    result = await session.execute(
        select(CryptoBotInvoice).where(CryptoBotInvoice.invoice_id == invoice_id)
    )
    invoice = result.scalar_one_or_none()

    if not invoice:
        await callback.answer("❌ Инвойс не найден", show_alert=True)
        return

    if invoice.status == "paid":
        balance = await wallet_service.get_balance(session, user)
        await callback.answer(f"✅ Уже зачислено. Баланс: ${balance:.2f}", show_alert=True)
        return

    # TODO: запросить статус у CryptoBot API и обработать если paid
    await callback.answer("⏳ Платёж ещё не поступил. Попробуйте позже.", show_alert=True)


# ──────────────────────────────────────────────────────────────────────────────
# TRANSACTION HISTORY
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data == "wallet:history")
async def cb_wallet_history(callback: CallbackQuery, session: AsyncSession, user: User):
    assert isinstance(callback.message, Message)
    history = await wallet_service.get_history(session, user, limit=15)

    if not history:
        await callback.answer("История пуста", show_alert=True)
        return

    lines = ["📋 <b>История операций:</b>\n"]
    for tx in history:
        sign = "+" if tx.amount > 0 else ""
        date = tx.created_at.strftime("%d.%m.%Y %H:%M")
        lines.append(f"<code>{date}</code>  {sign}{tx.amount:.2f}$  <i>{tx.description or tx.type.value}</i>")

    await callback.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=kb_wallet_main())
    await callback.answer()
