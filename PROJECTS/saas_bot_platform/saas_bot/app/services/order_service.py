"""Order Service — обработка покупок."""
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    DeliveryType, Order, OrderStatus, Product, StockItem, User,
)
from app.services.wallet_service import InsufficientFundsError, wallet_service


class OutOfStockError(Exception):
    pass


class OrderService:

    async def create_order(
        self,
        session: AsyncSession,
        buyer: User,
        product: Product,
        quantity: int = 1,
    ) -> Order:
        """
        Создаёт заказ, списывает баланс, начисляет комиссии, доставляет товар.
        Атомарно (всё в одной транзакции БД).
        """
        # Проверяем наличие
        if product.delivery_type == DeliveryType.AUTO:
            available = await self._count_available_stock(session, product.id)
            if available < quantity:
                raise OutOfStockError(
                    f"Недостаточно товара на складе. Доступно: {available}"
                )

        total = product.retail_price * quantity

        # Получаем реселлера (владелец магазина)
        reseller = await self._get_reseller(session, product)

        # Создаём заказ
        order = Order(
            buyer_id=buyer.id,
            product_id=product.id,
            quantity=quantity,
            unit_price=product.retail_price,
            total_amount=total,
            status=OrderStatus.PENDING,
        )
        session.add(order)
        await session.flush()  # получаем order.id

        # Финансовая операция (может бросить InsufficientFundsError)
        # Прокидываем product внутрь order вручную (т.к. lazy load)
        order.product = product
        await wallet_service.process_purchase(session, buyer, order, reseller)

        # Доставка
        if product.delivery_type == DeliveryType.AUTO:
            delivery_data = await self._deliver_auto(session, product.id, quantity, order.id)
            order.delivery_data = delivery_data
            order.status = OrderStatus.DELIVERED
        else:
            order.status = OrderStatus.PAID  # оператор доставит вручную

        from datetime import datetime, timezone
        order.delivered_at = datetime.now(timezone.utc) if order.status == OrderStatus.DELIVERED else None

        await session.flush()
        return order

    # ──────────────────────────────────────────────────────────────────────────

    async def _count_available_stock(self, session: AsyncSession, product_id: int) -> int:
        from sqlalchemy import func, select
        count = await session.scalar(
            select(func.count(StockItem.id)).where(
                StockItem.product_id == product_id,
                StockItem.is_sold == False,
            )
        )
        return count or 0

    async def _deliver_auto(
        self, session: AsyncSession, product_id: int, quantity: int, order_id: int
    ) -> str:
        """Берёт товары из стока, помечает как проданные, возвращает строку для клиента."""
        result = await session.execute(
            select(StockItem)
            .where(StockItem.product_id == product_id, StockItem.is_sold == False)
            .limit(quantity)
            .with_for_update()  # блокировка от гонки
        )
        items = list(result.scalars().all())

        if len(items) < quantity:
            raise OutOfStockError("Товар закончился в процессе покупки")

        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)
        delivered = []
        for item in items:
            item.is_sold = True
            item.sold_at = now
            item.order_id = order_id
            delivered.append(item.data)

        return "\n".join(delivered)

    async def _get_reseller(
        self, session: AsyncSession, product: Product
    ) -> Optional[User]:
        """Получает реселлера — владельца магазина."""
        from app.db.models import ResellerShop
        shop_result = await session.execute(
            select(ResellerShop).where(ResellerShop.id == product.shop_id)
        )
        shop = shop_result.scalar_one_or_none()
        if not shop:
            return None

        user_result = await session.execute(select(User).where(User.id == shop.reseller_id))
        return user_result.scalar_one_or_none()


order_service = OrderService()
