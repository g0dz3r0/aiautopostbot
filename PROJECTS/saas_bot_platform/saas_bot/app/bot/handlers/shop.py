"""Shop handlers — каталог товаров и покупки."""
from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import kb_confirm_buy, kb_product_detail, kb_product_list
from app.db.models import Order, Product, Project, ResellerShop, User
from app.services.order_service import OutOfStockError, order_service
from app.services.wallet_service import InsufficientFundsError, wallet_service

router = Router()


# ──────────────────────────────────────────────────────────────────────────────
# CATALOG
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text == "🛍 Магазин")
async def show_shop(message: Message, session: AsyncSession, user: User):
    """
    Клиент видит магазин своего реселлера.
    Реселлер видит свой собственный магазин.
    """
    # Определяем магазин: у клиента — магазин его реселлера
    if user.reseller_id:
        result = await session.execute(
            select(ResellerShop).where(ResellerShop.reseller_id == user.reseller_id, ResellerShop.is_active == True)
        )
    else:
        # Нет реселлера — показываем первый активный магазин (или сообщение)
        result = await session.execute(
            select(ResellerShop).where(ResellerShop.is_active == True).limit(1)
        )
    shop = result.scalar_one_or_none()

    if not shop:
        await message.answer("🏪 Магазин временно недоступен.")
        return

    # Товары с наличием
    products_result = await session.execute(
        select(Product).where(
            Product.shop_id == shop.id,
            Product.is_active == True,
            Product.stock_count > 0,
        ).order_by(Product.retail_price)
    )
    products = list(products_result.scalars().all())

    if not products:
        await message.answer(
            f"🏪 <b>{shop.shop_name}</b>\n\nТовары скоро появятся...",
            parse_mode="HTML",
        )
        return

    await message.answer(
        f"🏪 <b>{shop.shop_name}</b>\n"
        f"{shop.description or ''}\n\n"
        f"Выберите товар:",
        parse_mode="HTML",
        reply_markup=kb_product_list(products),
    )


@router.callback_query(F.data.startswith("product:"))
async def cb_product_detail(callback: CallbackQuery, session: AsyncSession):
    assert callback.data
    assert isinstance(callback.message, Message)
    product_id = int(callback.data.split(":")[1])
    result = await session.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()

    if not product:
        await callback.answer("Товар не найден", show_alert=True)
        return

    text = (
        f"📦 <b>{product.name}</b>\n\n"
        f"{product.description or 'Нет описания'}\n\n"
        f"💵 Цена: <b>${product.retail_price:.2f}</b>\n"
        f"📊 В наличии: {product.stock_count} шт."
    )

    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=kb_product_detail(product),
    )
    await callback.answer()


# ──────────────────────────────────────────────────────────────────────────────
# PURCHASE FLOW
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("buy:"))
async def cb_buy_product(callback: CallbackQuery, session: AsyncSession, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    action = callback.data.split(":")[1]

    if action == "cancel":
        await callback.message.edit_text("❌ Покупка отменена.")
        await callback.answer()
        return

    product_id = int(action)
    result = await session.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()

    if not product or not product.is_active:
        await callback.answer("Товар недоступен", show_alert=True)
        return

    # Проверяем баланс
    balance = await wallet_service.get_balance(session, user)

    if balance < product.retail_price:
        shortage = product.retail_price - balance
        await callback.answer(
            f"❌ Недостаточно средств!\n"
            f"Нужно: ${product.retail_price:.2f}\n"
            f"Баланс: ${balance:.2f}\n"
            f"Не хватает: ${shortage:.2f}",
            show_alert=True,
        )
        return

    await callback.message.edit_text(
        f"🛒 <b>Подтвердите покупку</b>\n\n"
        f"Товар: <b>{product.name}</b>\n"
        f"Цена: <b>${product.retail_price:.2f}</b>\n"
        f"Ваш баланс: <b>${balance:.2f}</b>\n\n"
        f"После покупки товар будет доставлен автоматически.",
        parse_mode="HTML",
        reply_markup=kb_confirm_buy(product.id, product.retail_price),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("confirm_buy:"))
async def cb_confirm_buy(callback: CallbackQuery, session: AsyncSession, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    product_id = int(callback.data.split(":")[1])
    result = await session.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()

    if not product:
        await callback.answer("Товар не найден", show_alert=True)
        return

    await callback.message.edit_text("⏳ Обрабатываем заказ...")

    try:
        order = await order_service.create_order(session, user, product)
        await session.commit()

        if order.delivery_data:
            await callback.message.edit_text(
                f"✅ <b>Заказ #{order.id} выполнен!</b>\n\n"
                f"📦 Ваш товар:\n"
                f"<code>{order.delivery_data}</code>\n\n"
                f"Сохраните эти данные!",
                parse_mode="HTML",
            )
        else:
            await callback.message.edit_text(
                f"✅ <b>Заказ #{order.id} оплачен!</b>\n\n"
                f"⏳ Товар будет доставлен вручную в течение 1-24 часов.",
                parse_mode="HTML",
            )

    except InsufficientFundsError as e:
        await callback.message.edit_text(f"❌ {e}")
    except OutOfStockError as e:
        await callback.message.edit_text(f"❌ {e}")
    except Exception as e:
        await callback.message.edit_text(f"❌ Ошибка оформления заказа. Обратитесь в поддержку.")
        import logging
        logging.getLogger(__name__).error("Order error: %s", e, exc_info=True)

    await callback.answer()


@router.callback_query(F.data == "shop:back")
async def cb_shop_back(callback: CallbackQuery, session: AsyncSession, user: User):
    # Перейти обратно в каталог
    await callback.answer()
    # Редиректим в магазин через fake message
    await show_shop(callback.message, session, user)


# ──────────────────────────────────────────────────────────────────────────────
# MY ORDERS
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text == "📦 Мои заказы")
async def show_my_orders(message: Message, session: AsyncSession, user: User):
    result = await session.execute(
        select(Order)
        .where(Order.buyer_id == user.id)
        .order_by(Order.created_at.desc())
        .limit(10)
    )
    orders = list(result.scalars().all())

    if not orders:
        await message.answer("📦 У вас пока нет заказов.")
        return

    status_emoji = {
        "pending": "⏳", "paid": "💳", "delivered": "✅",
        "refunded": "↩️", "cancelled": "❌",
    }

    lines = ["📦 <b>Ваши заказы:</b>\n"]
    for o in orders:
        emoji = status_emoji.get(o.status.value, "•")
        date = o.created_at.strftime("%d.%m.%Y")
        lines.append(f"{emoji} #{o.id} — ${o.total_amount:.2f} <i>{date}</i>")

    await message.answer("\n".join(lines), parse_mode="HTML")
