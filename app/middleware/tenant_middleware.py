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
from app.services import maintenance as _maintenance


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

        # ── Защита от групп: бот работает только в личных чатах ──────────────
        if self._is_group_event(event):
            await self._leave_group(event, data)
            return

        telegram_id = self._extract_telegram_id(event)
        if not telegram_id:
            return await handler(event, data)

        try:
            user = await self._get_or_create_user(session, telegram_id, event)
            self._apply_role_from_config(user)
            self._check_subscription_expiry(user)

            # Технические работы — блокируем всех кроме супер-админа
            if _maintenance.is_active() and user.role != UserRole.SUPER_ADMIN:
                await self._send_maintenance_notice(event)
                return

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
            return  # не вызывать handler без user/project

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
        from sqlalchemy.exc import IntegrityError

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
        new_user = User(
            telegram_id=telegram_id,
            username=from_user.username if from_user else None,
            full_name=from_user.full_name if from_user else None,
            role=UserRole.CUSTOMER,
            subscription_plan=SubscriptionPlan.STARTER,
            subscription_expires_at=trial_expires,
            is_trial=True,
        )
        session.add(new_user)
        try:
            await session.flush()
            return new_user
        except IntegrityError:
            # Race condition: другой воркер уже создал юзера — откатываем и читаем
            await session.rollback()
            result = await session.execute(select(User).where(User.telegram_id == telegram_id))
            return result.scalar_one()

    def _extract_from_user(self, event: TelegramObject):
        for attr in ("from_user", "message", "callback_query"):
            obj = getattr(event, attr, None)
            if obj:
                fu = getattr(obj, "from_user", obj) if attr != "from_user" else obj
                if hasattr(fu, "full_name"):
                    return fu
        return None

    async def _send_maintenance_notice(self, event: TelegramObject) -> None:
        """Send maintenance message with support button to the user."""
        from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
        support = settings.support_username
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🙋 Написать в поддержку", url=f"https://t.me/{support}")],
        ])
        text = (
            "🔧 <b>Технические работы</b>\n\n"
            "Бот временно недоступен для обслуживания.\n"
            "Пожалуйста, подождите — скоро всё заработает!"
        )
        _msg = getattr(event, "message", None)
        _cbq = getattr(event, "callback_query", None)
        if _cbq:
            try:
                await _cbq.answer("🔧 Технические работы. Скоро вернёмся!", show_alert=True)
            except Exception as _e:
                logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
            try:
                cbq_msg = getattr(_cbq, "message", None)
                if cbq_msg:
                    await cbq_msg.answer(text, reply_markup=kb)
            except Exception as _e:
                logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
        elif _msg:
            try:
                await _msg.answer(text, reply_markup=kb)
            except Exception as _e:
                logging.getLogger(__name__).debug("Suppressed exception: %s", _e)

    def _is_group_event(self, event: TelegramObject) -> bool:
        """Returns True if the update originates from a group/supergroup (NOT channel)."""
        GROUP_TYPES = {"group", "supergroup"}

        # Check message chat type
        msg = getattr(event, "message", None)
        if msg:
            chat = getattr(msg, "chat", None)
            if chat and getattr(chat, "type", None) in GROUP_TYPES:
                return True
        # Check callback_query message chat type
        cbq = getattr(event, "callback_query", None)
        if cbq:
            cbq_msg = getattr(cbq, "message", None)
            if cbq_msg:
                chat = getattr(cbq_msg, "chat", None)
                if chat and getattr(chat, "type", None) in GROUP_TYPES:
                    return True
        # Check my_chat_member / chat_member updates
        for attr in ("my_chat_member", "chat_member"):
            mcm = getattr(event, attr, None)
            if mcm:
                chat = getattr(mcm, "chat", None)
                if chat and getattr(chat, "type", None) in GROUP_TYPES:
                    return True
        return False

    async def _leave_group(self, event: TelegramObject, data: Dict[str, Any]) -> None:
        """Send a notice and immediately leave the group."""
        import logging
        log = logging.getLogger(__name__)

        bot = data.get("bot")
        if not bot:
            return

        # Determine chat_id from whichever update type triggered this
        chat_id: int | None = None
        for attr in ("message", "my_chat_member", "chat_member"):
            obj = getattr(event, attr, None)
            if obj:
                chat = getattr(obj, "chat", None)
                if chat:
                    chat_id = getattr(chat, "id", None)
                    break
        cbq = getattr(event, "callback_query", None)
        if not chat_id and cbq:
            cbq_msg = getattr(cbq, "message", None)
            if cbq_msg:
                chat = getattr(cbq_msg, "chat", None)
                if chat:
                    chat_id = getattr(chat, "id", None)

        if not chat_id:
            return

        try:
            await bot.send_message(
                chat_id,
                "🚫 Этот бот работает только в личных сообщениях.\n"
                "This bot only works in private messages.",
            )
        except Exception as _e:
            logging.getLogger(__name__).debug("Suppressed exception: %s", _e)
        try:
            await bot.leave_chat(chat_id)
            log.info("Left group chat_id=%s", chat_id)
        except Exception as e:
            log.warning("Failed to leave group %s: %s", chat_id, e)

    async def _get_or_create_project(self, session: AsyncSession, user: User) -> Project:
        result = await session.execute(select(Project).where(Project.user_id == user.id))
        project = result.scalar_one_or_none()
        if project:
            return project

        project = Project(user_id=user.id)
        session.add(project)
        await session.flush()
        return project