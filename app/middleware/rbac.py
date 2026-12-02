"""
RBAC helpers — декораторы и функции проверки ролей.
Использование:
    @require_role(UserRole.SUPER_ADMIN)
    async def handler(message: Message, user: User): ...
"""
from functools import wraps
from typing import Callable

from aiogram.types import CallbackQuery, Message

from app.db.models import User, UserRole


def require_role(*roles: UserRole):
    """Декоратор: блокирует доступ если роль не совпадает."""
    def decorator(func: Callable):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            # Ищем user в kwargs или args
            user: User | None = kwargs.get("user")
            if not user:
                # Пробуем найти в args
                for arg in args:
                    if isinstance(arg, User):
                        user = arg
                        break

            if not user or user.role not in roles:
                # Найти message/callback для ответа
                event = kwargs.get("message") or kwargs.get("callback")
                if not event:
                    for arg in args:
                        if isinstance(arg, (Message, CallbackQuery)):
                            event = arg
                            break
                if event:
                    text = "⛔ Нет доступа."
                    if isinstance(event, CallbackQuery):
                        await event.answer(text, show_alert=True)
                    else:
                        await event.answer(text)
                return
            return await func(*args, **kwargs)
        return wrapper
    return decorator


def is_super_admin(user: User) -> bool:
    return user.role == UserRole.SUPER_ADMIN


def is_reseller(user: User) -> bool:
    return user.role in (UserRole.RESELLER, UserRole.SUPER_ADMIN)


def is_customer(user: User) -> bool:
    return user.role == UserRole.CUSTOMER
