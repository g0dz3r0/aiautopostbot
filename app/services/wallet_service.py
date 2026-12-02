"""
Wallet Service — все финансовые операции через этот сервис.
Принцип: каждая операция создаёт запись в Transaction (иммутабельный журнал).
"""
from decimal import Decimal
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Commission, Order, Transaction, TransactionStatus,
    TransactionType, User, Wallet,
)
from app.config.settings import settings


class InsufficientFundsError(Exception):
    pass


class WalletService:

    # ──────────────────────────────────────────────────────────────────────────
    # INIT
    # ──────────────────────────────────────────────────────────────────────────

    async def get_or_create_wallet(
        self, session: AsyncSession, user: User, *, for_update: bool = False
    ) -> Wallet:
        """
        Получить (или создать) кошелёк.
        for_update=True — блокирует строку (SELECT ... FOR UPDATE) для
        финансовых операций, чтобы исключить гонки/двойное списание.
        """
        stmt = select(Wallet).where(Wallet.user_id == user.id)
        if for_update:
            stmt = stmt.with_for_update()
        result = await session.execute(stmt)
        wallet = result.scalar_one_or_none()

        if not wallet:
            wallet = Wallet(user_id=user.id, balance=Decimal("0.0000"), locked=Decimal("0.0000"))
            session.add(wallet)
            await session.flush()

        return wallet

    # ──────────────────────────────────────────────────────────────────────────
    # DEPOSIT (CryptoBot webhook → зачисляем баланс)
    # ──────────────────────────────────────────────────────────────────────────

    async def deposit(
        self,
        session: AsyncSession,
        user: User,
        amount: Decimal,
        reference: str,
        description: str = "Пополнение через CryptoBot",
    ) -> Transaction:
        wallet = await self.get_or_create_wallet(session, user, for_update=True)
        balance_before = wallet.balance

        wallet.balance += amount

        tx = Transaction(
            wallet_id=wallet.id,
            type=TransactionType.DEPOSIT,
            status=TransactionStatus.COMPLETED,
            amount=amount,
            balance_before=balance_before,
            balance_after=wallet.balance,
            reference=reference,
            description=description,
        )
        session.add(tx)
        await session.flush()
        return tx

    # ──────────────────────────────────────────────────────────────────────────
    # PURCHASE (покупка товара)
    # Списываем у клиента, зачисляем платформе и реселлеру
    # ──────────────────────────────────────────────────────────────────────────

    async def process_purchase(
        self,
        session: AsyncSession,
        buyer: User,
        order: Order,
        reseller: Optional[User],
    ) -> None:
        """
        Атомарная операция:
        1. Списать total_amount у buyer
        2. Зачислить commission реселлеру
        3. Платформенный fee — в кошелёк super_admin
        """
        amount = order.total_amount
        # FOR UPDATE: блокируем кошелёк покупателя до конца транзакции,
        # иначе два параллельных заказа могут пройти проверку баланса одновременно.
        buyer_wallet = await self.get_or_create_wallet(session, buyer, for_update=True)

        if buyer_wallet.available < amount:
            raise InsufficientFundsError(
                f"Недостаточно средств. Баланс: {buyer_wallet.available:.2f} USD, "
                f"нужно: {amount:.2f} USD"
            )

        # 1. Списание у покупателя
        before = buyer_wallet.balance
        buyer_wallet.balance -= amount
        session.add(Transaction(
            wallet_id=buyer_wallet.id,
            order_id=order.id,
            type=TransactionType.PURCHASE,
            status=TransactionStatus.COMPLETED,
            amount=-amount,
            balance_before=before,
            balance_after=buyer_wallet.balance,
            description=f"Покупка: {order.product.name}",
        ))

        # 2. Комиссия реселлеру
        if reseller and order.product.shop:
            shop = order.product.shop
            commission_amount = (amount * shop.commission_rate / Decimal("100")).quantize(Decimal("0.0001"))

            reseller_wallet = await self.get_or_create_wallet(session, reseller, for_update=True)
            r_before = reseller_wallet.balance
            reseller_wallet.balance += commission_amount

            comm = Commission(
                order_id=order.id,
                beneficiary_id=reseller.id,
                rate=shop.commission_rate,
                amount=commission_amount,
            )
            session.add(comm)
            session.add(Transaction(
                wallet_id=reseller_wallet.id,
                order_id=order.id,
                type=TransactionType.COMMISSION,
                status=TransactionStatus.COMPLETED,
                amount=commission_amount,
                balance_before=r_before,
                balance_after=reseller_wallet.balance,
                description=f"Комиссия {shop.commission_rate}% за заказ #{order.id}",
            ))

        # 3. Platform fee → кошелёк первого super_admin
        platform_fee = (amount * Decimal(str(settings.platform_fee_rate)) / Decimal("100")).quantize(Decimal("0.0001"))
        await self._credit_platform_fee(session, order, platform_fee)

        await session.flush()

    async def _credit_platform_fee(
        self, session: AsyncSession, order: Order, fee: Decimal
    ) -> None:
        """Зачисляем платформенный сбор первому super_admin."""
        from app.db.models import UserRole
        result = await session.execute(
            select(User).where(User.role == UserRole.SUPER_ADMIN).limit(1)
        )
        admin = result.scalar_one_or_none()
        if not admin or fee <= 0:
            return

        admin_wallet = await self.get_or_create_wallet(session, admin, for_update=True)
        before = admin_wallet.balance
        admin_wallet.balance += fee
        session.add(Transaction(
            wallet_id=admin_wallet.id,
            order_id=order.id,
            type=TransactionType.FEE,
            status=TransactionStatus.COMPLETED,
            amount=fee,
            balance_before=before,
            balance_after=admin_wallet.balance,
            description=f"Platform fee {settings.platform_fee_rate}% за заказ #{order.id}",
        ))

    # ──────────────────────────────────────────────────────────────────────────
    # INFO
    # ──────────────────────────────────────────────────────────────────────────

    async def get_balance(self, session: AsyncSession, user: User) -> Decimal:
        wallet = await self.get_or_create_wallet(session, user)
        return wallet.available

    async def get_history(
        self, session: AsyncSession, user: User, limit: int = 10
    ) -> list[Transaction]:
        wallet = await self.get_or_create_wallet(session, user)
        result = await session.execute(
            select(Transaction)
            .where(Transaction.wallet_id == wallet.id)
            .order_by(Transaction.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


wallet_service = WalletService()
