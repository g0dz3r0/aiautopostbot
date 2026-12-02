"""Super Admin handlers — управление платформой."""
import logging

from aiogram import F, Router

logger = logging.getLogger(__name__)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import kb_user_manage
from app.db.models import (
    Commission, Order, ResellerShop, SubscriptionPlan, Transaction,
    TransactionType, User, UserRole,
)
from app.middleware.rbac import require_role
from app.services.subscription_service import subscription_service
from app.services.wallet_service import wallet_service

router = Router()


# ──────────────────────────────────────────────────────────────────────────────
# ANALYTICS
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text.in_({"📊 Аналитика", "📊 Analytics"}))
async def show_analytics(message: Message, session: AsyncSession, user: User):
    if not user.is_super_admin:
        return

    # Общая статистика
    total_users = await session.scalar(select(func.count(User.id)))
    resellers = await session.scalar(select(func.count(User.id)).where(User.role == UserRole.RESELLER))
    customers = await session.scalar(select(func.count(User.id)).where(User.role == UserRole.CUSTOMER))
    total_orders = await session.scalar(select(func.count(Order.id)))

    # GMV
    gmv = await session.scalar(
        select(func.sum(Order.total_amount)).where(Order.status.in_(["delivered", "paid"]))
    ) or 0

    # Платформенный доход
    platform_income = await session.scalar(
        select(func.sum(Transaction.amount)).where(Transaction.type == TransactionType.FEE)
    ) or 0

    # Комиссии реселлерам
    reseller_commissions = await session.scalar(
        select(func.sum(Transaction.amount)).where(Transaction.type == TransactionType.COMMISSION)
    ) or 0

    text = (
        "📊 <b>Аналитика платформы</b>\n\n"
        f"👥 <b>Пользователи:</b>\n"
        f"  Всего: {total_users}\n"
        f"  Реселлеров: {resellers}\n"
        f"  Клиентов: {customers}\n\n"
        f"💰 <b>Финансы:</b>\n"
        f"  GMV: ${gmv:,.2f}\n"
        f"  Доход платформы: ${platform_income:,.2f}\n"
        f"  Комиссии реселлерам: ${reseller_commissions:,.2f}\n\n"
        f"🛒 Заказов: {total_orders}"
    )
    await message.answer(text, parse_mode="HTML")


@router.message(F.text == "💰 Финансы")
async def show_finances(message: Message, session: AsyncSession, user: User):
    if not user.is_super_admin:
        return

    balance = await wallet_service.get_balance(session, user)
    history = await wallet_service.get_history(session, user, limit=10)

    text = f"💰 <b>Кошелёк платформы</b>\n\n💵 Баланс: <b>${balance:,.2f}</b>\n\n"

    import html as _html
    if history:
        text += "📋 <b>Последние поступления:</b>\n"
        for tx in history:
            if tx.amount > 0:
                date = tx.created_at.strftime("%d.%m %H:%M")
                desc = _html.escape(tx.description or tx.type.value)
                text += f"  ➕ +${tx.amount:.2f} — {desc} {date}\n"

    await message.answer(text, parse_mode="HTML")


# ──────────────────────────────────────────────────────────────────────────────
# USER MANAGEMENT
# ──────────────────────────────────────────────────────────────────────────────

_USERS_PAGE_SIZE = 15


async def _users_page_text(session: AsyncSession, page: int) -> tuple[str, int, int]:
    """Возвращает (текст, текущая_страница, всего_страниц)."""
    import html as _html
    total = await session.scalar(select(func.count(User.id))) or 0
    total_pages = max(1, (total + _USERS_PAGE_SIZE - 1) // _USERS_PAGE_SIZE)
    page = max(0, min(page, total_pages - 1))

    result = await session.execute(
        select(User)
        .order_by(User.created_at.desc())
        .offset(page * _USERS_PAGE_SIZE)
        .limit(_USERS_PAGE_SIZE)
    )
    users = list(result.scalars().all())

    role_emoji = {UserRole.SUPER_ADMIN: "👑", UserRole.RESELLER: "🏪", UserRole.CUSTOMER: "👤"}
    plan_badge = {"free": "", "starter": " ⭐", "pro": " 🚀", "business": " ♾"}
    lines = [f"👥 <b>Пользователи</b> — всего {total} (стр. {page+1}/{total_pages})\n"]
    for u in users:
        emoji = role_emoji.get(u.role, "•")
        name = _html.escape(u.full_name or u.username or f"ID:{u.telegram_id}")
        badge = plan_badge.get(u.subscription_plan.value, "")
        status = "" if u.is_active else " 🚫"
        date = u.created_at.strftime("%d.%m.%y")
        lines.append(f"{emoji} <b>{name}</b>{badge}{status}\n   └ {u.telegram_id} · {date} · /user_{u.id}")
    return "\n".join(lines), page, total_pages


def _kb_users_pager(page: int, total_pages: int) -> "InlineKeyboardMarkup":
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️ Назад", callback_data=f"users_page:{page-1}"))
    if page < total_pages - 1:
        nav.append(InlineKeyboardButton(text="Вперёд ▶️", callback_data=f"users_page:{page+1}"))
    rows = [nav] if nav else []
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(F.text.in_({"👥 Все пользователи", "👥 Users", "👥 Пользователи"}))
async def show_all_users(message: Message, session: AsyncSession, user: User):
    if not user.is_super_admin:
        return
    text, page, total_pages = await _users_page_text(session, 0)
    await message.answer(text, parse_mode="HTML", reply_markup=_kb_users_pager(page, total_pages))


@router.callback_query(F.data.startswith("users_page:"))
async def cb_users_page(callback: CallbackQuery, session: AsyncSession, user: User):
    if not user.is_super_admin:
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return
    assert callback.data
    assert isinstance(callback.message, Message)
    page = int(callback.data.split(":")[1])
    text, page, total_pages = await _users_page_text(session, page)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=_kb_users_pager(page, total_pages))
    await callback.answer()


@router.message(F.text.regexp(r"^/user_\d+$"))
async def show_user_detail(message: Message, session: AsyncSession, user: User):
    if not user.is_super_admin:
        return

    if not message.text:
        return
    user_id = int(message.text.split("_")[1])
    result = await session.execute(select(User).where(User.id == user_id))
    target = result.scalar_one_or_none()

    if not target:
        await message.answer("❌ Пользователь не найден.")
        return

    import html as _html
    balance = await wallet_service.get_balance(session, target)
    name = _html.escape(target.full_name or target.username or f"ID:{target.telegram_id}")

    text = (
        f"👤 <b>{name}</b>\n"
        f"🆔 TG: {target.telegram_id}\n"
        f"🎭 Роль: {target.role.value}\n"
        f"💳 План: {target.subscription_plan.value}\n"
        f"💰 Баланс: ${balance:.2f}\n"
        f"📅 Регистрация: {target.created_at.strftime('%d.%m.%Y')}\n"
        f"{'✅ Активен' if target.is_active else '❌ Заблокирован'}"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=kb_user_manage(target.id, target.role.value, is_active=target.is_active))


@router.callback_query(F.data.startswith("set_role:"))
async def cb_set_role(callback: CallbackQuery, session: AsyncSession, user: User):
    if not user.is_super_admin:
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    assert callback.data
    assert isinstance(callback.message, Message)
    _, user_id_str, role_str = callback.data.split(":")
    user_id = int(user_id_str)

    result = await session.execute(select(User).where(User.id == user_id))
    target = result.scalar_one_or_none()

    if not target:
        await callback.answer("Пользователь не найден", show_alert=True)
        return

    new_role = UserRole(role_str)
    logger.info(f"ADMIN ACTION: user #{user.id} set role {new_role.value} for user #{user_id}")
    target.role = new_role

    # Если стал реселлером — создаём магазин если нет
    if new_role == UserRole.RESELLER:
        existing_shop = await session.execute(
            select(ResellerShop).where(ResellerShop.reseller_id == target.id)
        )
        if not existing_shop.scalar_one_or_none():
            name = target.full_name or target.username or f"Shop_{target.id}"
            shop = ResellerShop(
                reseller_id=target.id,
                shop_name=f"Магазин {name}",
                commission_rate=15,
                is_active=True,
            )
            session.add(shop)

    await session.commit()
    await callback.answer(f"✅ Роль изменена на {new_role.value}", show_alert=True)
    await callback.message.edit_text(f"✅ Роль пользователя #{user_id} → <b>{new_role.value}</b>", parse_mode="HTML")


@router.callback_query(F.data.startswith("ban_user:"))
async def cb_ban_user(callback: CallbackQuery, session: AsyncSession, user: User):
    if not user.is_super_admin:
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    assert callback.data
    assert isinstance(callback.message, Message)
    user_id = int(callback.data.split(":")[1])
    result = await session.execute(select(User).where(User.id == user_id))
    target = result.scalar_one_or_none()

    if not target:
        await callback.answer("Пользователь не найден", show_alert=True)
        return

    target.is_active = not target.is_active
    await session.commit()

    status = "разблокирован" if target.is_active else "заблокирован"
    logger.info(f"ADMIN ACTION: user #{user.id} {status} user #{user_id}")
    await callback.answer(f"✅ Пользователь {status}", show_alert=True)
    try:
        await callback.message.edit_reply_markup(
            reply_markup=kb_user_manage(target.id, target.role.value, is_active=target.is_active)
        )
    except Exception as _e:
        logging.getLogger(__name__).debug("Suppressed exception: %s", _e)


# ──────────────────────────────────────────────────────────────────────────────
# SHOPS OVERVIEW
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text == "🏪 Магазины")
async def show_all_shops(message: Message, session: AsyncSession, user: User):
    if not user.is_super_admin:
        return

    result = await session.execute(
        select(ResellerShop).order_by(ResellerShop.created_at.desc()).limit(20)
    )
    shops = list(result.scalars().all())

    if not shops:
        await message.answer("Магазинов нет.")
        return

    lines = [f"🏪 <b>Магазины ({len(shops)}):</b>\n"]
    for s in shops:
        status = "✅" if s.is_active else "❌"
        lines.append(f"{status} {s.shop_name} (комиссия: {s.commission_rate}%)")

    await message.answer("\n".join(lines), parse_mode="HTML")


@router.callback_query(F.data.startswith("extend_trial:"))
async def cb_extend_trial(callback: CallbackQuery, session: AsyncSession, user: User):
    if not user.is_super_admin:
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    assert callback.data
    user_id = int(callback.data.split(":")[1])
    result = await session.execute(select(User).where(User.id == user_id))
    target = result.scalar_one_or_none()
    if not target:
        await callback.answer("Пользователь не найден", show_alert=True)
        return

    from datetime import datetime, timezone, timedelta
    now = datetime.now(timezone.utc)

    # Если подписка уже есть — продлеваем от текущего конца, иначе от сейчас
    if target.subscription_expires_at and target.subscription_expires_at > now:
        target.subscription_expires_at += timedelta(days=3)
    else:
        # Если на Free — даём Pro на 3 дня как триал
        if target.subscription_plan == SubscriptionPlan.FREE:
            target.subscription_plan = SubscriptionPlan.PRO
        target.subscription_expires_at = now + timedelta(days=3)

    target.is_trial = True
    await session.commit()

    exp = target.subscription_expires_at.strftime("%d.%m.%Y %H:%M")
    await callback.answer(f"✅ Триал продлён до {exp}", show_alert=True)


@router.callback_query(F.data.startswith("admin_plan:"))
async def cb_admin_plan(callback: CallbackQuery, session: AsyncSession, user: User):
    if not user.is_super_admin:
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    assert callback.data
    _, user_id_str, plan_str = callback.data.split(":")
    user_id = int(user_id_str)

    result = await session.execute(select(User).where(User.id == user_id))
    target = result.scalar_one_or_none()
    if not target:
        await callback.answer("Пользователь не найден", show_alert=True)
        return

    from app.db.models import SubscriptionPlan
    from app.services.subscription_service import subscription_service, PLAN_LIMITS

    if plan_str == "free":
        target.subscription_plan = SubscriptionPlan.FREE
        target.subscription_expires_at = None
        await session.commit()
        await callback.answer("✅ Сброшен на Free", show_alert=True)
    else:
        try:
            plan = SubscriptionPlan(plan_str)
            subscription_service.activate_plan(target, plan, months=1)
            await session.commit()
            plan_name = PLAN_LIMITS[plan]["name"]
            await callback.answer(f"✅ План {plan_name} активирован на 1 месяц", show_alert=True)
        except ValueError:
            await callback.answer("❌ Неверный план", show_alert=True)


# ──────────────────────────────────────────────────────────────────────────────
# 💰 ДОХОД
# ──────────────────────────────────────────────────────────────────────────────

@router.message(F.text.in_({"💰 Доход", "💰 Revenue"}))
async def show_revenue(message: Message, session: AsyncSession, user: User):
    if not user.is_super_admin:
        return

    from app.db.models import CryptoBotInvoice, TronInvoice
    from sqlalchemy import func

    # CryptoBot доход
    cb_total = await session.scalar(
        select(func.sum(CryptoBotInvoice.amount)).where(CryptoBotInvoice.status == "paid")
    ) or 0

    cb_month = await session.scalar(
        select(func.sum(CryptoBotInvoice.amount)).where(
            CryptoBotInvoice.status == "paid",
            CryptoBotInvoice.paid_at >= func.date_trunc("month", func.now()),
        )
    ) or 0

    cb_count = await session.scalar(
        select(func.count(CryptoBotInvoice.id)).where(CryptoBotInvoice.status == "paid")
    ) or 0

    # TRON доход (в USD)
    tron_total = await session.scalar(
        select(func.sum(TronInvoice.amount_usd)).where(TronInvoice.status == "paid")
    ) or 0

    tron_month = await session.scalar(
        select(func.sum(TronInvoice.amount_usd)).where(
            TronInvoice.status == "paid",
            TronInvoice.paid_at >= func.date_trunc("month", func.now()),
        )
    ) or 0

    tron_count = await session.scalar(
        select(func.count(TronInvoice.id)).where(TronInvoice.status == "paid")
    ) or 0

    # Статистика по планам
    plan_stats = []
    for plan in ["starter", "pro", "business"]:
        count = await session.scalar(
            select(func.count(User.id)).where(User.subscription_plan == plan)
        ) or 0
        plan_stats.append((plan, count))

    total_revenue = float(cb_total) + float(tron_total)
    month_revenue = float(cb_month) + float(tron_month)
    total_payments = cb_count + tron_count

    plan_emoji = {"starter": "⭐️", "pro": "🚀", "business": "♾"}
    plan_names = {"starter": "Базовый", "pro": "Про", "business": "Безлимит"}

    plans_text = "\n".join(
        f"  {plan_emoji[p]} {plan_names[p]}: {c} чел."
        for p, c in plan_stats
    )

    await message.answer(
        f"💰 <b>Финансы платформы</b>\n\n"
        f"📅 <b>Этот месяц:</b> ${month_revenue:.2f}\n"
        f"📈 <b>За всё время:</b> ${total_revenue:.2f}\n"
        f"🧾 <b>Платежей всего:</b> {total_payments}\n\n"
        f"📊 <b>По источникам:</b>\n"
        f"  💳 CryptoBot: ${float(cb_total):.2f} ({cb_count} платежей)\n"
        f"  🔷 TRON: ${float(tron_total):.2f} ({tron_count} платежей)\n\n"
        f"👥 <b>Активные подписчики:</b>\n{plans_text}",
    )


# ──────────────────────────────────────────────────────────────────────────────
# 📣 РАССЫЛКА
# ──────────────────────────────────────────────────────────────────────────────

class BroadcastState(StatesGroup):
    waiting_message = State()
    confirm = State()


@router.message(F.text.in_({"📣 Рассылка", "📣 Broadcast"}))
async def broadcast_start(message: Message, user: User, state: FSMContext):
    if not user.is_super_admin:
        return

    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    await state.set_state(BroadcastState.waiting_message)
    await message.answer(
        "📣 <b>Рассылка всем пользователям</b>\n\n"
        "Напиши сообщение которое получат все пользователи бота.\n"
        "Поддерживается HTML форматирование.\n\n"
        "Отправь /cancel для отмены.",
    )


@router.message(BroadcastState.waiting_message)
async def broadcast_preview(message: Message, session: AsyncSession, user: User, state: FSMContext):
    if not user.is_super_admin:
        return

    if message.text == "/cancel":
        await state.clear()
        await message.answer("❌ Рассылка отменена.")
        return

    total_users = await session.scalar(
        select(func.count(User.id)).where(User.is_active == True)
    ) or 0

    await state.update_data(broadcast_text=message.text)
    await state.set_state(BroadcastState.confirm)

    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"📣 Отправить {total_users} пользователям", callback_data="broadcast_confirm")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast_cancel")],
    ])

    await message.answer(
        f"👁 <b>Предпросмотр:</b>\n\n{message.text}\n\n"
        f"Будет отправлено <b>{total_users}</b> пользователям.",
        reply_markup=kb,
    )


@router.callback_query(F.data == "broadcast_cancel")
async def broadcast_cancel(callback: CallbackQuery, state: FSMContext):
    assert isinstance(callback.message, Message)
    await state.clear()
    await callback.message.edit_text("❌ Рассылка отменена.")


@router.callback_query(F.data == "broadcast_confirm")
async def broadcast_send(callback: CallbackQuery, session: AsyncSession, user: User, state: FSMContext):
    if not user.is_super_admin:
        await callback.answer("⛔ Нет доступа", show_alert=True)
        return

    assert isinstance(callback.message, Message)
    assert callback.bot

    data = await state.get_data()
    text = data.get("broadcast_text", "")
    await state.clear()

    if not text:
        await callback.answer("❌ Сообщение пустое", show_alert=True)
        return

    await callback.message.edit_text("⏳ Запускаю рассылку...")

    result = await session.execute(
        select(User.telegram_id).where(User.is_active == True)
    )
    telegram_ids = [row[0] for row in result.fetchall()]

    sent = 0
    failed = 0
    bot = callback.bot

    for tid in telegram_ids:
        try:
            await bot.send_message(tid, text)
            sent += 1
        except Exception:
            failed += 1

        # Небольшая задержка чтобы не попасть под rate limit
        import asyncio
        if sent % 25 == 0:
            await asyncio.sleep(1)

    await callback.message.edit_text(
        f"✅ <b>Рассылка завершена</b>\n\n"
        f"📨 Отправлено: <b>{sent}</b>\n"
        f"❌ Не доставлено: <b>{failed}</b>",
    )


# ──────────────────────────────────────────────────────────────────────────────
# 🔧 ТЕХНИЧЕСКИЕ РАБОТЫ
# ──────────────────────────────────────────────────────────────────────────────

_MAINT_BTNS = frozenset([
    "🔧 Тех. работы", "🔧 Выкл. тех. работы",
    "🔧 Maintenance", "🔧 Disable maintenance",
])


@router.message(F.text.in_(_MAINT_BTNS))
async def toggle_maintenance(message: Message, user: User):
    if not user.is_super_admin:
        return

    from app.services import maintenance as _maintenance
    from app.i18n import get_lang
    from app.bot.handlers.common import kb_admin

    active = _maintenance.toggle()
    lang = get_lang(user)

    if active:
        status_text = (
            "🔧 <b>Технические работы включены</b>\n\n"
            "Все пользователи получат сообщение о техработах.\n"
            "Нажми кнопку снова чтобы выключить."
        )
    else:
        status_text = (
            "✅ <b>Технические работы выключены</b>\n\n"
            "Бот снова доступен всем пользователям."
        )

    await message.answer(status_text, reply_markup=kb_admin(lang))