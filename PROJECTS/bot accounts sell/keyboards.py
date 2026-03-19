from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton


def main_menu():
    """Главное меню бота"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🛍 Открыть каталог", callback_data="catalog")],
            [
                InlineKeyboardButton(text="💬 Отзывы", callback_data="reviews"),
                InlineKeyboardButton(text="📋 FAQ", callback_data="faq")
            ],
            [InlineKeyboardButton(text="🆘 Поддержка 24/7", url="https://t.me/foma901")]
        ]
    )


def catalog_menu():
    """Меню каталога с ценами"""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(
                text="👑 Verified VIP Jetton — от 100 USDT",
                callback_data="product_verified_vip"
            )],
            [InlineKeyboardButton(
                text="🔑 Верификация Jetton — 30 USDT",
                callback_data="product_verification"
            )],
            [InlineKeyboardButton(text="💸 Скупка аккаунтов", callback_data="buyback_jetton")],
            [InlineKeyboardButton(text="🛡 Гарант-сервис", callback_data="garant_service")],
            [InlineKeyboardButton(text="← Назад", callback_data="back_to_main")]
        ]
    )
