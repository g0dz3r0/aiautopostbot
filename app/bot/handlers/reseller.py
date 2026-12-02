"""Reseller handlers — управление магазином, клиентами, планом."""
from decimal import Decimal, InvalidOperation

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import (
    kb_plans_upgrade, kb_product_manage, kb_shop_manage,
)
from app.db.models import (
    Commission, DeliveryType, Order, Product,
    ProductType, ResellerShop, SubscriptionPlan, User, UserRole,
)
from app.middleware.rbac import require_role
from app.services.subscription_service import PLAN_LIMITS, subscription_service
from app.services.wallet_service import wallet_service

router = Router()


# ──────────────────────────────────────────────────────────────────────────────
# FSM
# ──────────────────────────────────────────────────────────────────────────────

class CreateShopState(StatesGroup):
    name = State()
    description = State()
    commission = State()


class AddProductState(StatesGroup):
    name = State()
    description = State()
    price = State()
    stock_data = State()  # текстовые данные для стока


class AddStockState(StatesGroup):
    data = State()


# ──────────────────────────────────────────────────────────────────────────────
# MY SHOP
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text == "🛍 Мой магазин")
async def show_my_shop(message: Message, session: AsyncSession, user: User):
    if user.role not in (UserRole.RESELLER, UserRole.SUPER_ADMIN):
        await message.answer("❌ Магазин доступен только реселлерам.")
        return

    result = await session.execute(
        select(ResellerShop).where(ResellerShop.reseller_id == user.id)
    )
    shop = result.scalar_one_or_none()

    if not shop:
        await message.answer(
            "🏪 У вас ещё нет магазина.\n\nСоздадим? Введите название магазина:"
        )
        # Можно здесь начать FSM
        return

    # Статистика магазина
    product_count = await session.scalar(
        select(func.count(Product.id)).where(Product.shop_id == shop.id)
    )
    order_count = await session.scalar(
        select(func.count(Order.id))
        .join(Product, Order.product_id == Product.id)
        .where(Product.shop_id == shop.id)
    )

    text = (
        f"🏪 <b>{shop.shop_name}</b>\n\n"
        f"📝 {shop.description or 'Нет описания'}\n\n"
        f"📦 Товаров: {product_count or 0}\n"
        f"🛒 Заказов: {order_count or 0}\n"
        f"💸 Комиссия: {shop.commission_rate}%\n"
        f"{'✅ Активен' if shop.is_active else '❌ Неактивен'}"
    )

    await message.answer(text, parse_mode="HTML", reply_markup=kb_shop_manage(shop.id))


@router.callback_query(F.data.startswith("shop_products:"))
async def cb_shop_products(callback: CallbackQuery, session: AsyncSession, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    shop_id = int(callback.data.split(":")[1])

    result = await session.execute(
        select(Product).where(Product.shop_id == shop_id).order_by(Product.created_at.desc())
    )
    products = list(result.scalars().all())

    if not products:
        await callback.answer("Товаров нет. Добавьте первый!", show_alert=True)
        return

    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    rows = [
        [InlineKeyboardButton(
            text=f"{'✅' if p.is_active else '❌'} {p.name} — ${p.retail_price:.2f} (склад: {p.stock_count})",
            callback_data=f"manage_product:{p.id}",
        )]
        for p in products
    ]
    await callback.message.edit_text(
        "📦 <b>Ваши товары:</b>",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("manage_product:"))
async def cb_manage_product(callback: CallbackQuery, session: AsyncSession):
    assert callback.data
    assert isinstance(callback.message, Message)
    product_id = int(callback.data.split(":")[1])
    result = await session.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()

    if not product:
        await callback.answer("Товар не найден", show_alert=True)
        return

    text = (
        f"📦 <b>{product.name}</b>\n"
        f"Цена: ${product.retail_price:.2f}\n"
        f"Сток: {product.stock_count} шт.\n"
        f"{'✅ Активен' if product.is_active else '❌ Неактивен'}"
    )
    await callback.message.edit_text(
        text, parse_mode="HTML", reply_markup=kb_product_manage(product.id)
    )
    await callback.answer()


# ──────────────────────────────────────────────────────────────────────────────
# ADD PRODUCT
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("shop_add_product:"))
async def cb_add_product_start(callback: CallbackQuery, state: FSMContext):
    assert callback.data
    assert isinstance(callback.message, Message)
    shop_id = int(callback.data.split(":")[1])
    await state.update_data(shop_id=shop_id)
    await callback.message.edit_text(
        "➕ <b>Добавление товара</b>\n\nВведите название товара:"
    , parse_mode="HTML")
    await state.set_state(AddProductState.name)
    await callback.answer()


@router.message(AddProductState.name)
async def process_product_name(message: Message, state: FSMContext):
    if not message.text:
        return
    await state.update_data(name=message.text.strip())
    await message.answer("📝 Введите описание товара (или /skip для пропуска):")
    await state.set_state(AddProductState.description)


@router.message(AddProductState.description)
async def process_product_desc(message: Message, state: FSMContext):
    if not message.text:
        return
    desc = None if message.text == "/skip" else message.text.strip()
    await state.update_data(description=desc)
    await message.answer("💵 Введите цену в USD (например: 5.99):")
    await state.set_state(AddProductState.price)


@router.message(AddProductState.price)
async def process_product_price(message: Message, state: FSMContext):
    if not message.text:
        return
    try:
        price = Decimal(message.text.strip().replace(",", "."))
        if price <= 0:
            raise ValueError
    except (InvalidOperation, ValueError):
        await message.answer("❌ Неверная цена. Введите число > 0, например: 5.99")
        return

    await state.update_data(price=str(price))
    await message.answer(
        "📦 Введите данные товара для авто-доставки.\n"
        "Каждый товар с новой строки (login:pass или ключ):\n\n"
        "Или /skip для ручной доставки."
    )
    await state.set_state(AddProductState.stock_data)


@router.message(AddProductState.stock_data)
async def process_product_stock(
    message: Message, state: FSMContext, session: AsyncSession, user: User
):
    data = await state.get_data()

    result = await session.execute(
        select(ResellerShop).where(ResellerShop.reseller_id == user.id)
    )
    shop = result.scalar_one_or_none()
    if not shop:
        await message.answer("❌ Магазин не найден.")
        await state.clear()
        return

    retail_price = Decimal(data["price"])
    # cost_price = 80% от розницы (можно настроить)
    cost_price = (retail_price * Decimal("0.8")).quantize(Decimal("0.0001"))

    delivery_type = DeliveryType.MANUAL
    stock_lines = []

    if message.text and message.text != "/skip":
        stock_lines = [l.strip() for l in message.text.strip().splitlines() if l.strip()]
        delivery_type = DeliveryType.AUTO

    product = Product(
        shop_id=shop.id,
        name=data["name"],
        description=data.get("description"),
        product_type=ProductType.ACCOUNT,
        delivery_type=delivery_type,
        cost_price=cost_price,
        retail_price=retail_price,
        stock_count=len(stock_lines),
        is_active=True,
    )
    session.add(product)
    await session.flush()

    if stock_lines:
        from app.db.models import StockItem
        for line in stock_lines:
            session.add(StockItem(product_id=product.id, data=line))

    await session.commit()

    await message.answer(
        f"✅ Товар <b>{product.name}</b> добавлен!\n"
        f"💵 Цена: ${retail_price:.2f}\n"
        f"📦 Сток: {len(stock_lines)} шт.\n"
        f"🚚 Доставка: {'авто' if delivery_type == DeliveryType.AUTO else 'ручная'}",
        parse_mode="HTML",
    )
    await state.clear()


# ──────────────────────────────────────────────────────────────────────────────
# ADD STOCK
# ──────────────────────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("add_stock:"))
async def cb_add_stock_start(callback: CallbackQuery, state: FSMContext):
    assert callback.data
    assert isinstance(callback.message, Message)
    product_id = int(callback.data.split(":")[1])
    await state.update_data(product_id=product_id)
    await callback.message.edit_text(
        "📦 Введите данные для добавления в сток.\n"
        "Каждая единица с новой строки:"
    )
    await state.set_state(AddStockState.data)
    await callback.answer()


@router.message(AddStockState.data)
async def process_add_stock(message: Message, state: FSMContext, session: AsyncSession):
    data = await state.get_data()
    product_id = data["product_id"]

    if not message.text:
        await message.answer("❌ Нет данных для добавления.")
        await state.clear()
        return
    lines = [l.strip() for l in message.text.strip().splitlines() if l.strip()]
    if not lines:
        await message.answer("❌ Нет данных для добавления.")
        await state.clear()
        return

    result = await session.execute(select(Product).where(Product.id == product_id))
    product = result.scalar_one_or_none()
    if not product:
        await message.answer("❌ Товар не найден.")
        await state.clear()
        return

    from app.db.models import StockItem
    for line in lines:
        session.add(StockItem(product_id=product.id, data=line))

    product.stock_count += len(lines)
    await session.commit()

    await message.answer(f"✅ Добавлено {len(lines)} единиц. Всего в стоке: {product.stock_count}")
    await state.clear()


# ──────────────────────────────────────────────────────────────────────────────
# CLIENTS
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text == "👥 Клиенты")
async def show_clients(message: Message, session: AsyncSession, user: User):
    if user.role not in (UserRole.RESELLER, UserRole.SUPER_ADMIN):
        return

    result = await session.execute(
        select(User).where(User.reseller_id == user.id).order_by(User.created_at.desc())
    )
    clients = list(result.scalars().all())

    if not clients:
        await message.answer(
            "👥 Клиентов пока нет.\n\n"
            "Поделитесь ссылкой на магазин, чтобы они зарегистрировались."
        )
        return

    lines = [f"👥 <b>Ваши клиенты ({len(clients)}):</b>\n"]
    for c in clients[:20]:
        name = c.full_name or c.username or f"ID:{c.telegram_id}"
        date = c.created_at.strftime("%d.%m.%Y")
        lines.append(f"• {name} — с {date}")

    await message.answer("\n".join(lines), parse_mode="HTML")


# ──────────────────────────────────────────────────────────────────────────────
# PLAN
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text == "💳 Мой план")
async def show_my_plan(message: Message, user: User):
    text = subscription_service.format_plan_card(user)

    if user.subscription_plan != SubscriptionPlan.BUSINESS:
        text += "\n\n💎 <b>Обновите план для большего:</b>"
        await message.answer(text, parse_mode="HTML", reply_markup=kb_plans_upgrade())
    else:
        await message.answer(text, parse_mode="HTML")


@router.callback_query(F.data.startswith("upgrade:"))
async def cb_upgrade_plan(callback: CallbackQuery, session: AsyncSession, user: User):
    assert callback.data
    assert isinstance(callback.message, Message)
    plan_name = callback.data.split(":")[1].upper()
    try:
        plan = SubscriptionPlan(plan_name.lower())
    except ValueError:
        await callback.answer("Неизвестный план", show_alert=True)
        return

    limits = PLAN_LIMITS[plan]
    price = limits["price_monthly"]
    balance = await wallet_service.get_balance(session, user)

    if balance < price:
        await callback.answer(
            f"❌ Недостаточно средств!\n"
            f"Нужно: ${price:.2f}\n"
            f"Баланс: ${balance:.2f}\n"
            f"Пополните кошелёк.",
            show_alert=True,
        )
        return

    # Списываем оплату
    from app.services.wallet_service import wallet_service as ws
    from decimal import Decimal
    await ws.deposit(session, user, -price, f"plan_{plan.value}", f"Подписка {limits['name']}")

    subscription_service.activate_plan(user, plan, months=1)
    await session.commit()

    await callback.message.edit_text(
        f"✅ <b>План {limits['name']} активирован!</b>\n\n"
        f"Действует 30 дней.\n"
        f"Списано: ${price:.2f}",
        parse_mode="HTML",
    )
    await callback.answer("✅ Готово!")
