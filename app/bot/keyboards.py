"""All bot keyboards in one place."""
from decimal import Decimal
from typing import Optional

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from app.db.models import Product, UserRole
from app.i18n import t


# ──────────────────────────────────────────────────────────────────────────────
# MAIN MENUS
# ──────────────────────────────────────────────────────────────────────────────

def kb_customer_main() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🛍 Магазин"),     KeyboardButton(text="💰 Кошелёк")],
            [KeyboardButton(text="📦 Мои заказы"),  KeyboardButton(text="ℹ️ Помощь")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Выберите действие…",
    )


def kb_reseller_main() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📊 Статистика"),  KeyboardButton(text="📝 Очередь постов")],
            [KeyboardButton(text="🛍 Мой магазин"), KeyboardButton(text="💰 Кошелёк")],
            [KeyboardButton(text="👥 Клиенты"),     KeyboardButton(text="💳 Мой план")],
            [KeyboardButton(text="➕ Добавить источник"), KeyboardButton(text="ℹ️ Помощь")],
        ],
        resize_keyboard=True,
        input_field_placeholder="Выберите действие…",
    )


def kb_admin_main() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="👥 Все пользователи"), KeyboardButton(text="💰 Финансы")],
            [KeyboardButton(text="🏪 Магазины"),         KeyboardButton(text="📊 Аналитика")],
            [KeyboardButton(text="📝 Очередь постов"),   KeyboardButton(text="⚙️ Настройки")],
        ],
        resize_keyboard=True,
    )


def kb_for_role(role: UserRole) -> ReplyKeyboardMarkup:
    if role == UserRole.SUPER_ADMIN:
        return kb_admin_main()
    if role == UserRole.RESELLER:
        return kb_reseller_main()
    return kb_customer_main()


# ──────────────────────────────────────────────────────────────────────────────
# WALLET
# ──────────────────────────────────────────────────────────────────────────────

def kb_deposit_amounts(lang: str = "ru") -> InlineKeyboardMarkup:
    amounts = [5, 10, 25, 50, 100]
    buttons = [
        InlineKeyboardButton(text=f"${a}", callback_data=f"deposit:{a}")
        for a in amounts
    ]
    # 3 в ряд
    rows = [buttons[i:i+3] for i in range(0, len(buttons), 3)]
    custom_label = "✏️ Другая сумма" if lang == "ru" else "✏️ Custom amount"
    rows.append([InlineKeyboardButton(text=custom_label, callback_data="deposit:custom")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_asset_select(amount: Decimal) -> InlineKeyboardMarkup:
    assets = ["USDT", "TON", "BTC"]
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=asset, callback_data=f"pay_asset:{amount}:{asset}")]
        for asset in assets
    ])


def kb_wallet_main(lang: str = "ru") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ " + ("Пополнить" if lang == "ru" else "Top up"), callback_data="wallet:deposit"),
         InlineKeyboardButton(text="📋 " + ("История" if lang == "ru" else "History"), callback_data="wallet:history")],
    ])


# ──────────────────────────────────────────────────────────────────────────────
# SHOP / PRODUCTS
# ──────────────────────────────────────────────────────────────────────────────

def kb_product_list(products: list[Product]) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(
            text=f"{p.name} — ${p.retail_price:.2f}",
            callback_data=f"product:{p.id}",
        )]
        for p in products
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_product_detail(product: Product) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"🛒 Купить — ${product.retail_price:.2f}", callback_data=f"buy:{product.id}")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="shop:back")],
    ])


def kb_confirm_buy(product_id: int, amount: Decimal) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f"✅ Подтвердить ${amount:.2f}", callback_data=f"confirm_buy:{product_id}"),
            InlineKeyboardButton(text="❌ Отмена", callback_data="buy:cancel"),
        ]
    ])


# ──────────────────────────────────────────────────────────────────────────────
# RESELLER SHOP MANAGEMENT
# ──────────────────────────────────────────────────────────────────────────────

def kb_shop_manage(shop_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Добавить товар", callback_data=f"shop_add_product:{shop_id}")],
        [InlineKeyboardButton(text="📦 Мои товары", callback_data=f"shop_products:{shop_id}")],
        [InlineKeyboardButton(text="⚙️ Настройки магазина", callback_data=f"shop_settings:{shop_id}")],
    ])


def kb_product_manage(product_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📦 Добавить сток", callback_data=f"add_stock:{product_id}")],
        [InlineKeyboardButton(text="✏️ Изменить цену", callback_data=f"edit_price:{product_id}")],
        [InlineKeyboardButton(text="🗑 Удалить", callback_data=f"del_product:{product_id}")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data="shop:manage")],
    ])


# ──────────────────────────────────────────────────────────────────────────────
# MODERATION (existing content bot)
# ──────────────────────────────────────────────────────────────────────────────

def kb_moderation(draft_id: int, has_media: bool = False, show_original: bool = False, lang: str = "ru", has_post_buttons: bool = False) -> InlineKeyboardMarkup:
    if has_media:
        media_buttons = [
            InlineKeyboardButton(text=t("btn_original_media", lang), callback_data=f"use_original_media:{draft_id}"),
            InlineKeyboardButton(text=t("btn_replace_photo", lang), callback_data=f"add_photo:{draft_id}"),
            InlineKeyboardButton(text=t("btn_remove_media", lang), callback_data=f"remove_media:{draft_id}"),
        ]
    else:
        media_buttons = [
            InlineKeyboardButton(text=t("btn_add_photo", lang), callback_data=f"add_photo:{draft_id}"),
        ]

    toggle_btn = InlineKeyboardButton(
        text=t("btn_original", lang) if not show_original else t("btn_show_ai", lang),
        callback_data=f"toggle_original:{draft_id}:{'1' if show_original else '0'}",
    )

    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=t("btn_approve", lang), callback_data=f"approve:{draft_id}"),
            InlineKeyboardButton(text=t("btn_reject", lang), callback_data=f"reject:{draft_id}"),
        ],
        [
            InlineKeyboardButton(text=t("btn_edit", lang), callback_data=f"edit:{draft_id}"),
            InlineKeyboardButton(text=t("btn_preview", lang), callback_data=f"preview:{draft_id}"),
        ],
        [toggle_btn],
        [
            InlineKeyboardButton(text=t("btn_ai_style", lang), callback_data=f"ai_style:{draft_id}"),
            InlineKeyboardButton(text=t("btn_regen", lang), callback_data=f"ai_regen:{draft_id}:news"),
        ],
        [
            InlineKeyboardButton(
                text="🔘 Кнопки поста ✅" if has_post_buttons else "🔘 Кнопки поста",
                callback_data=f"post_buttons:{draft_id}",
            ),
        ],
        media_buttons,
    ])


def kb_approve_timing(draft_id: int, slots: list, lang: str = "ru") -> InlineKeyboardMarkup:
    """Keyboard shown when user approves a post with a schedule configured.
    Shows each scheduled slot as a separate button + 'right now' button.
    """
    from app.i18n import t
    rows = [[InlineKeyboardButton(text=t("approve_btn_now", lang), callback_data=f"approve_now:{draft_id}")]]
    for slot in slots:
        rows.append([InlineKeyboardButton(text=f"⏰ {slot}", callback_data=f"approve_slot:{draft_id}:{slot}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def kb_ai_styles(draft_id: int, lang: str = "ru") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=t("style_copy", lang), callback_data=f"ai_regen:{draft_id}:copy"),
            InlineKeyboardButton(text=t("style_news", lang), callback_data=f"ai_regen:{draft_id}:news"),
        ],
        [
            InlineKeyboardButton(text=t("style_short", lang), callback_data=f"ai_regen:{draft_id}:short"),
            InlineKeyboardButton(text=t("style_viral", lang), callback_data=f"ai_regen:{draft_id}:viral"),
        ],
        [InlineKeyboardButton(text=t("btn_back", lang), callback_data=f"style_back:{draft_id}")],
    ])


# ──────────────────────────────────────────────────────────────────────────────
# ADMIN
# ──────────────────────────────────────────────────────────────────────────────

def kb_user_manage(user_id: int, current_role: str, is_active: bool = True) -> InlineKeyboardMarkup:
    buttons = [
        [InlineKeyboardButton(text="⭐️ Базовый", callback_data=f"admin_plan:{user_id}:starter")],
        [InlineKeyboardButton(text="🚀 Про", callback_data=f"admin_plan:{user_id}:pro")],
        [InlineKeyboardButton(text="♾ Безлимит", callback_data=f"admin_plan:{user_id}:business")],
        [InlineKeyboardButton(text="🆓 Сбросить на Free", callback_data=f"admin_plan:{user_id}:free")],
        [InlineKeyboardButton(text="🎁 +3 дня триала", callback_data=f"extend_trial:{user_id}")],
        [InlineKeyboardButton(
            text="✅ Разблокировать" if not is_active else "🚫 Заблокировать",
            callback_data=f"ban_user:{user_id}"
        )],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def kb_plans_upgrade() -> InlineKeyboardMarkup:
    plans = [
        ("Starter — $29/мес", "upgrade:starter"),
        ("Pro — $99/мес", "upgrade:pro"),
        ("Business — $299/мес", "upgrade:business"),
    ]
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=name, callback_data=cb)]
        for name, cb in plans
    ])