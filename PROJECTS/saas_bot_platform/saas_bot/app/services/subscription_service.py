"""Subscription Service — лимиты планов."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Source, SubscriptionPlan, User


PLAN_LIMITS: dict[SubscriptionPlan, dict] = {
    SubscriptionPlan.FREE: {
        "name": "Free",
        "price_monthly": Decimal("0"),
        "max_channels": 0,
        "max_sources": 0,
        "max_posts_per_month": 0,
        "max_posts_per_day_per_channel": 9999,
    },
    SubscriptionPlan.STARTER: {
        "name": "Базовый",
        "price_monthly": Decimal("5"),
        "max_channels": 1,
        "max_sources": 5,
        "max_posts_per_month": 100,
        "max_posts_per_day_per_channel": 9999,
    },
    SubscriptionPlan.PRO: {
        "name": "Про",
        "price_monthly": Decimal("15"),
        "max_channels": 5,
        "max_sources": 20,
        "max_posts_per_month": 500,
        "max_posts_per_day_per_channel": 9999,
    },
    SubscriptionPlan.BUSINESS: {
        "name": "Безлимит",
        "price_monthly": Decimal("40"),
        "max_channels": 9999,
        "max_sources": 9999,
        "max_posts_per_month": 9999,
        "max_posts_per_day_per_channel": 9999,
    },
}


class SubscriptionService:

    def get_limits(self, plan: SubscriptionPlan) -> dict:
        return PLAN_LIMITS[plan]

    def downgrade_if_expired(self, user: User) -> bool:
        if user.subscription_plan == SubscriptionPlan.FREE:
            return False
        if not user.subscription_expires_at:
            user.subscription_plan = SubscriptionPlan.FREE
            user.is_trial = False
            return True
        if user.subscription_expires_at < datetime.now(timezone.utc):
            user.subscription_plan = SubscriptionPlan.FREE
            user.subscription_expires_at = None
            user.is_trial = False
            return True
        return False

    def check_subscription_expired(self, user: User) -> bool:
        if user.subscription_plan == SubscriptionPlan.FREE:
            return False
        if not user.subscription_expires_at:
            return True
        return user.subscription_expires_at < datetime.now(timezone.utc)

    async def check_source_limit(self, session: AsyncSession, user: User, project_id: int) -> tuple[bool, str]:
        from app.db.models import UserRole
        if user.role == UserRole.SUPER_ADMIN:
            return True, ""
        self.downgrade_if_expired(user)
        limits = self.get_limits(user.subscription_plan)
        max_s = limits["max_sources"]
        if max_s == 0:
            return False, "❌ Купи подписку чтобы добавлять источники."
        count = await session.scalar(
            select(func.count(Source.id)).where(Source.project_id == project_id)
        ) or 0
        if count >= max_s:
            return False, (
                f"❌ Лимит источников: {count}/{max_s} для плана {limits['name']}.\n"
                f"Обнови план для увеличения лимита."
            )
        return True, ""

    async def check_post_limit(self, user: User) -> tuple[bool, str]:
        from app.db.models import UserRole
        if user.role == UserRole.SUPER_ADMIN:
            return True, ""
        self.downgrade_if_expired(user)
        await self._reset_monthly_if_needed(user)
        limits = self.get_limits(user.subscription_plan)
        max_p = limits["max_posts_per_month"]
        if max_p == 0:
            return False, "❌ Купи подписку чтобы публиковать посты."
        if user.posts_used_this_month >= max_p:
            return False, (
                f"❌ Лимит постов: {user.posts_used_this_month}/{max_p} в этом месяце.\n"
                f"Обнови план или жди следующего месяца."
            )
        return True, ""

    async def increment_post_usage(self, user: User) -> None:
        await self._reset_monthly_if_needed(user)
        user.posts_used_this_month += 1

    async def _reset_monthly_if_needed(self, user: User) -> None:
        now = datetime.now(timezone.utc)
        if not user.last_reset_at or (now - user.last_reset_at) >= timedelta(days=30):
            user.posts_used_this_month = 0
            user.last_reset_at = now

    def activate_plan(self, user: User, plan: SubscriptionPlan, months: int = 1) -> None:
        now = datetime.now(timezone.utc)
        if user.subscription_expires_at and user.subscription_expires_at > now:
            user.subscription_expires_at += timedelta(days=30 * months)
        else:
            user.subscription_expires_at = now + timedelta(days=30 * months)
        user.subscription_plan = plan

    def days_left(self, user: User) -> int | None:
        """Возвращает количество дней до истечения подписки или None."""
        if not user.subscription_expires_at:
            return None
        delta = user.subscription_expires_at - datetime.now(timezone.utc)
        return max(0, delta.days)

    def format_plan_card(self, user: User) -> str:
        self.downgrade_if_expired(user)
        limits = self.get_limits(user.subscription_plan)
        if user.is_trial:
            days = self.days_left(user)
            trial_badge = f" 🎁 <b>Пробный период</b>"
            exp = f"\n⏳ Осталось: <b>{days} дн.</b>" if days is not None else ""
        else:
            trial_badge = ""
            exp = ""
            if user.subscription_expires_at and user.subscription_plan != SubscriptionPlan.FREE:
                exp = f"\n📅 До: <b>{user.subscription_expires_at.strftime('%d.%m.%Y')}</b>"
        return (
            f"💳 <b>План: {limits['name']}</b>{trial_badge}{exp}\n\n"
            f"<b>Лимиты:</b>\n"
            f"  📢 Каналов: {limits['max_channels']}\n"
            f"  📡 Источников: {limits['max_sources']}\n"
            f"  📝 Постов/мес: {limits['max_posts_per_month']}\n\n"
            f"<b>Использовано постов:</b> {user.posts_used_this_month}/{limits['max_posts_per_month']}"
        )


subscription_service = SubscriptionService()