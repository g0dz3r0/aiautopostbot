"""
Tenant Middleware — автоматически создаёт/инжектирует User и Project.
Расширена поддержкой ролей: super_admin, reseller, customer.
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.settings import settings
from app.db.models import Project, SubscriptionPlan, User, UserRole


class TenantMiddleware(BaseMiddleware):

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        session: AsyncSession | None = data.get("session")
        if not session:
            return await handler(event, data)

        telegram_id = self._extract_telegram_id(event)
        if not telegram_id:
            return await handler(event, data)

        try:
            user = await self._get_or_create_user(session, telegram_id, event)
            self._apply_role_from_config(user)
            self._check_subscription_expiry(user)

            # Заблокированный пользователь — не пускаем дальше
            if not user.is_active and user.role != UserRole.SUPER_ADMIN:
                # event здесь — это aiogram Update объект
                _msg = getattr(event, "message", None)
                _cbq = getattr(event, "callback_query", None)
                if _msg:
                    await _msg.answer("🚫 Ваш аккаунт заблокирован. Обратитесь к администратору.")
                elif _cbq:
                    await _cbq.answer("🚫 Ваш аккаунт заблокирован.", show_alert=True)
                return

            project = await self._get_or_create_project(session, user)

            data["user"] = user
            data["project"] = project
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger(__name__).error("TenantMiddleware error: %s", exc, exc_info=True)

        return await handler(event, data)

    # ──────────────────────────────────────────────────────────────────────────

    def _extract_telegram_id(self, event: TelegramObject) -> int | None:
        for attr in ("from_user", "message", "callback_query"):
            obj = getattr(event, attr, None)
            if obj:
                user = getattr(obj, "from_user", obj) if attr != "from_user" else obj
                tid = getattr(user, "id", None)
                if tid:
                    return tid
        return None

    def _apply_role_from_config(self, user: User) -> None:
        """Если telegram_id в списке super_admin_ids — повышаем роль."""
        if user.telegram_id in settings.super_admin_list:
            if user.role != UserRole.SUPER_ADMIN:
                user.role = UserRole.SUPER_ADMIN

    def _check_subscription_expiry(self, user: User) -> None:
        from datetime import datetime, timezone
        if (
            user.subscription_plan != SubscriptionPlan.FREE
            and user.subscription_expires_at
            and user.subscription_expires_at < datetime.now(timezone.utc)
        ):
            user.subscription_plan = SubscriptionPlan.FREE
            user.subscription_expires_at = None

    async def _get_or_create_user(
        self, session: AsyncSession, telegram_id: int, event: TelegramObject
    ) -> User:
        result = await session.execute(select(User).where(User.telegram_id == telegram_id))
        user = result.scalar_one_or_none()

        if user:
            # Обновляем имя/username если изменились
            from_user = self._extract_from_user(event)
            if from_user:
                if from_user.username != user.username:
                    user.username = from_user.username
                if from_user.full_name != user.full_name:
                    user.full_name = from_user.full_name
            return user

        from datetime import datetime, timedelta, timezone
        from_user = self._extract_from_user(event)
        trial_expires = datetime.now(timezone.utc) + timedelta(days=3)
        user = User(
            telegram_id=telegram_id,
            username=from_user.username if from_user else None,
            full_name=from_user.full_name if from_user else None,
            role=UserRole.CUSTOMER,
            subscription_plan=SubscriptionPlan.STARTER,
            subscription_expires_at=trial_expires,
            is_trial=True,
        )
        session.add(user)
        await session.flush()
        return user

    def _extract_from_user(self, event: TelegramObject):
        for attr in ("from_user", "message", "callback_query"):
            obj = getattr(event, attr, None)
            if obj:
                fu = getattr(obj, "from_user", obj) if attr != "from_user" else obj
                if hasattr(fu, "full_name"):
                    return fu
        return None

    async def _get_or_create_project(self, session: AsyncSession, user: User) -> Project:
        result = await session.execute(select(Project).where(Project.user_id == user.id))
        project = result.scalar_one_or_none()
        if project:
            return project

        project = Project(user_id=user.id)
        session.add(project)
        await session.flush()
        return project