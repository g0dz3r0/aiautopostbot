"""
Unified SaaS Platform — Database Models
Роли: super_admin, reseller, customer
Фичи: кошелёк, комиссии, CryptoBot, магазин, мультибот
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum as PyEnum
from typing import List, Optional

from sqlalchemy import (
    DECIMAL, BigInteger, Boolean, DateTime, ForeignKey,
    Index, Integer, String, Text, Enum as SQLEnum, JSON,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from app.utils.crypto import EncryptedText


# ──────────────────────────────────────────────────────────────────────────────
# BASE
# ──────────────────────────────────────────────────────────────────────────────

class Base(DeclarativeBase):
    pass


# ──────────────────────────────────────────────────────────────────────────────
# ENUMS
# ──────────────────────────────────────────────────────────────────────────────

class UserRole(str, PyEnum):
    SUPER_ADMIN  = "super_admin"
    RESELLER     = "reseller"
    CUSTOMER     = "customer"


class SubscriptionPlan(str, PyEnum):
    FREE       = "free"
    STARTER    = "starter"   # $5/mo
    PRO        = "pro"       # $15/mo
    BUSINESS   = "business"  # $40/mo
    LIFETIME   = "lifetime"  # $199 one-time


class TransactionType(str, PyEnum):
    DEPOSIT    = "deposit"     # пополнение через CryptoBot
    PURCHASE   = "purchase"    # покупка товара
    COMMISSION = "commission"  # зачисление комиссии реселлеру
    REFUND     = "refund"
    WITHDRAWAL = "withdrawal"
    FEE        = "platform_fee"


class TransactionStatus(str, PyEnum):
    PENDING   = "pending"
    COMPLETED = "completed"
    FAILED    = "failed"
    CANCELLED = "cancelled"


class OrderStatus(str, PyEnum):
    PENDING   = "pending"
    PAID      = "paid"
    DELIVERED = "delivered"
    REFUNDED  = "refunded"
    CANCELLED = "cancelled"


class ProductType(str, PyEnum):
    ACCOUNT    = "account"      # аккаунты (из стока)
    STARS      = "stars"        # Telegram Stars
    LICENSE    = "license"      # ключи/лицензии
    GIFT_CARD  = "gift_card"
    CUSTOM     = "custom"       # ручная доставка


class DeliveryType(str, PyEnum):
    AUTO   = "auto"    # из stock_items
    MANUAL = "manual"  # оператор доставляет вручную


class SourceType(str, PyEnum):
    TELEGRAM = "telegram"
    RSS      = "rss"
    TWITTER  = "twitter"


class SourceStatus(str, PyEnum):
    ACTIVE  = "active"
    PAUSED  = "paused"
    ERROR   = "error"


class PostStatus(str, PyEnum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED         = "approved"
    REJECTED         = "rejected"
    PUBLISHED        = "published"


# ──────────────────────────────────────────────────────────────────────────────
# USERS
# ──────────────────────────────────────────────────────────────────────────────

class User(Base):
    """
    Единая таблица пользователей для всех ролей.
    reseller_id = кто пригласил / под кем сидит клиент.
    """
    __tablename__ = "user"

    id          : Mapped[int]           = mapped_column(Integer, primary_key=True)
    telegram_id : Mapped[int]           = mapped_column(BigInteger, unique=True, index=True, nullable=False)
    username    : Mapped[Optional[str]] = mapped_column(String(255))
    full_name   : Mapped[Optional[str]] = mapped_column(String(255))

    role        : Mapped[UserRole]      = mapped_column(SQLEnum(UserRole), default=UserRole.CUSTOMER, nullable=False)

    # Иерархия: customer → reseller → super_admin
    reseller_id : Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("user.id", ondelete="SET NULL"), nullable=True)

    # Подписка (только для reseller-ов)
    subscription_plan       : Mapped[SubscriptionPlan] = mapped_column(
        SQLEnum(SubscriptionPlan), default=SubscriptionPlan.FREE, nullable=False
    )
    subscription_expires_at : Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Usage tracking
    posts_used_this_month   : Mapped[int]               = mapped_column(Integer, default=0)
    last_reset_at           : Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), server_default=func.now())

    is_trial    : Mapped[bool]          = mapped_column(Boolean, default=False)  # пробный период 3 дня
    trial_welcomed : Mapped[bool]       = mapped_column(Boolean, default=False)  # показали сообщение о триале
    is_active   : Mapped[bool]          = mapped_column(Boolean, default=True)
    referral_code   : Mapped[Optional[str]] = mapped_column(String(16), unique=True, nullable=True)
    referred_by_id  : Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("user.id", ondelete="SET NULL"), nullable=True)
    referral_rewarded : Mapped[bool]    = mapped_column(Boolean, default=False)  # уже получил награду за реферала
    language    : Mapped[Optional[str]] = mapped_column(String(5), nullable=True, server_default="ru")  # ru / en
    # Чувствительные поля — шифруются на уровне ORM (см. app/utils/crypto.py)
    groq_api_key: Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)  # пользовательский Groq API key
    userbot_session : Mapped[Optional[str]] = mapped_column(EncryptedText, nullable=True)   # Pyrogram StringSession
    userbot_phone   : Mapped[Optional[str]] = mapped_column(String(20), nullable=True)
    userbot_enabled : Mapped[bool]          = mapped_column(Boolean, default=False)
    created_at  : Mapped[datetime]      = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at  : Mapped[datetime]      = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    # Relationships
    wallet      : Mapped[Optional["Wallet"]]        = relationship("Wallet", back_populates="user", uselist=False, cascade="all, delete-orphan")
    project     : Mapped[Optional["Project"]]       = relationship("Project", back_populates="user", uselist=False, cascade="all, delete-orphan")
    orders      : Mapped[List["Order"]]             = relationship("Order", back_populates="buyer", foreign_keys="Order.buyer_id")
    commissions : Mapped[List["Commission"]]        = relationship("Commission", back_populates="beneficiary")
    reseller    : Mapped[Optional["User"]]          = relationship("User", remote_side="User.id", foreign_keys=[reseller_id])
    clients     : Mapped[List["User"]]              = relationship("User", foreign_keys=[reseller_id], back_populates="reseller")

    __table_args__ = (
        Index("ix_user_role", "role"),
        Index("ix_user_reseller", "reseller_id"),
    )

    @property
    def is_super_admin(self) -> bool:
        return self.role == UserRole.SUPER_ADMIN

    @property
    def is_reseller(self) -> bool:
        return self.role == UserRole.RESELLER

    def __repr__(self) -> str:
        return f"<User tg={self.telegram_id} role={self.role.value}>"


# ──────────────────────────────────────────────────────────────────────────────
# WALLET & TRANSACTIONS
# ──────────────────────────────────────────────────────────────────────────────

class Wallet(Base):
    """Кошелёк — один на пользователя, баланс в USD/USDT."""
    __tablename__ = "wallet"

    id          : Mapped[int]     = mapped_column(Integer, primary_key=True)
    user_id     : Mapped[int]     = mapped_column(Integer, ForeignKey("user.id", ondelete="CASCADE"), unique=True, nullable=False)
    balance     : Mapped[Decimal] = mapped_column(DECIMAL(12, 4), default=Decimal("0.0000"), nullable=False)
    locked      : Mapped[Decimal] = mapped_column(DECIMAL(12, 4), default=Decimal("0.0000"), nullable=False)  # зарезервировано
    updated_at  : Mapped[datetime]= mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user         : Mapped["User"]               = relationship("User", back_populates="wallet")
    transactions : Mapped[List["Transaction"]]  = relationship("Transaction", back_populates="wallet", order_by="Transaction.created_at.desc()")

    @property
    def available(self) -> Decimal:
        return self.balance - self.locked


class Transaction(Base):
    """
    Иммутабельный финансовый журнал.
    НИКОГДА не обновлять и не удалять строки.
    """
    __tablename__ = "transaction"

    id              : Mapped[int]               = mapped_column(Integer, primary_key=True)
    wallet_id       : Mapped[int]               = mapped_column(Integer, ForeignKey("wallet.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id        : Mapped[Optional[int]]     = mapped_column(Integer, ForeignKey("order.id", ondelete="SET NULL"))
    type            : Mapped[TransactionType]   = mapped_column(SQLEnum(TransactionType), nullable=False)
    status          : Mapped[TransactionStatus] = mapped_column(SQLEnum(TransactionStatus), default=TransactionStatus.PENDING)
    amount          : Mapped[Decimal]           = mapped_column(DECIMAL(12, 4), nullable=False)   # + кредит / - дебет
    balance_before  : Mapped[Decimal]           = mapped_column(DECIMAL(12, 4), nullable=False)
    balance_after   : Mapped[Decimal]           = mapped_column(DECIMAL(12, 4), nullable=False)
    reference       : Mapped[Optional[str]]     = mapped_column(String(255))  # CryptoBot invoice_id etc.
    description     : Mapped[Optional[str]]     = mapped_column(String(500))
    meta            : Mapped[Optional[dict]]    = mapped_column(JSON)          # любые доп. данные
    created_at      : Mapped[datetime]          = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)

    wallet  : Mapped["Wallet"]          = relationship("Wallet", back_populates="transactions")
    order   : Mapped[Optional["Order"]] = relationship("Order", back_populates="transactions")

    __table_args__ = (
        Index("ix_tx_wallet_created", "wallet_id", "created_at"),
        Index("ix_tx_reference", "reference"),
    )


# ──────────────────────────────────────────────────────────────────────────────
# PROJECTS (tenant isolation для контент-бота)
# ──────────────────────────────────────────────────────────────────────────────

class Project(Base):
    """Проект контент-бота. Один user = один project."""
    __tablename__ = "project"

    id                  : Mapped[int]           = mapped_column(Integer, primary_key=True)
    user_id             : Mapped[int]           = mapped_column(Integer, ForeignKey("user.id", ondelete="CASCADE"), unique=True, nullable=False)
    telegram_channel_id : Mapped[Optional[str]] = mapped_column(String(255))
    channel_footers     : Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON: {"@ch": "footer text"}
    channel_watermarks  : Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON: {"@ch": "watermark"}
    channel_buttons     : Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON: {"@ch": [{"text":"Чат","url":"https://..."}]}
    photo_crop_bottom   : Mapped[int]           = mapped_column(Integer, default=0)   # % обрезки снизу (0-30)
    post_schedule       : Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON: ["09:00","14:00","19:00"]
    schedule_utc_offset : Mapped[int]           = mapped_column(Integer, default=3)   # UTC offset (fallback when timezone_name is null)
    timezone_name       : Mapped[Optional[str]] = mapped_column(String(50), nullable=True, default="Europe/Moscow")  # IANA tz (pytz)
    min_post_interval   : Mapped[int]           = mapped_column(Integer, default=30)  # мин. интервал между постами (минуты)
    keyword_blacklist   : Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON: ["слово1","слово2"]
    auto_square_photos  : Mapped[bool]          = mapped_column(Boolean, default=False)  # crop photos to 1080x1080 card with bottom bar
    created_at          : Mapped[datetime]      = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at          : Mapped[datetime]      = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    user    : Mapped["User"]            = relationship("User", back_populates="project")
    sources : Mapped[List["Source"]]    = relationship("Source", back_populates="project", cascade="all, delete-orphan")
    posts   : Mapped[List["PostDraft"]] = relationship("PostDraft", back_populates="project", cascade="all, delete-orphan")


class Source(Base):
    __tablename__ = "source"

    id              : Mapped[int]           = mapped_column(Integer, primary_key=True)
    project_id      : Mapped[int]           = mapped_column(Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True)
    name            : Mapped[str]           = mapped_column(String(255), nullable=False)
    source_url      : Mapped[str]           = mapped_column(String(1000), nullable=False)
    source_type     : Mapped[SourceType]    = mapped_column(SQLEnum(SourceType, values_callable=lambda x: [e.value for e in x]), nullable=False)
    status          : Mapped[SourceStatus]  = mapped_column(SQLEnum(SourceStatus), default=SourceStatus.ACTIVE)
    target_channel  : Mapped[Optional[str]] = mapped_column(String(255), nullable=True)   # устарело
    target_channels : Mapped[Optional[str]] = mapped_column(Text, nullable=True)           # JSON: ["@ch1","@ch2"]
    custom_prompt   : Mapped[Optional[str]] = mapped_column(Text, nullable=True)           # кастомный AI промпт
    default_style   : Mapped[Optional[str]] = mapped_column(String(20), nullable=True)    # стиль по умолчанию
    total_collected : Mapped[int]           = mapped_column(Integer, default=0)
    last_parsed_at  : Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)  # когда последний раз парсился
    seen_post_ids   : Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # JSON: последние 500 seen post_id (не зависит от PostDraft)
    created_at      : Mapped[datetime]      = mapped_column(DateTime(timezone=True), server_default=func.now())

    project : Mapped["Project"] = relationship("Project", back_populates="sources")


class PostDraft(Base):
    __tablename__ = "post_draft"

    id               : Mapped[int]            = mapped_column(Integer, primary_key=True)
    project_id       : Mapped[int]            = mapped_column(Integer, ForeignKey("project.id", ondelete="CASCADE"), nullable=False, index=True)
    source_id        : Mapped[Optional[int]]  = mapped_column(Integer, ForeignKey("source.id", ondelete="SET NULL"))
    original_text    : Mapped[Optional[str]]  = mapped_column(Text)
    rewritten_title  : Mapped[Optional[str]]  = mapped_column(String(500))
    rewritten_text   : Mapped[Optional[str]]  = mapped_column(Text)
    media_url        : Mapped[Optional[str]]  = mapped_column(String(2000))   # URL фото/видео из оригинала
    media_type       : Mapped[Optional[str]]  = mapped_column(String(10))     # photo / video / None
    custom_media     : Mapped[Optional[str]]  = mapped_column(String(2000))   # вручную добавленное медиа (file_id)
    custom_buttons   : Mapped[Optional[str]]  = mapped_column(Text, nullable=True)             # JSON: [{"text":"...","url":"..."}]
    status           : Mapped[PostStatus]     = mapped_column(SQLEnum(PostStatus), default=PostStatus.PENDING_APPROVAL)
    approved_by      : Mapped[Optional[int]]  = mapped_column(BigInteger)
    approved_at      : Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    published_to_channel : Mapped[Optional[str]] = mapped_column(String(255), nullable=True)  # в какой канал опубликован
    published_message_id : Mapped[Optional[int]]  = mapped_column(BigInteger, nullable=True)   # message_id в канале
    published_at     : Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    source_post_id   : Mapped[Optional[str]]  = mapped_column(String(255), nullable=True, index=True)  # уникальный ID поста из источника (напр. channel/12345)
    scheduled_for    : Mapped[Optional[str]]  = mapped_column(String(10), nullable=True)  # конкретный слот HH:MM выбранный пользователем
    created_at       : Mapped[datetime]       = mapped_column(DateTime(timezone=True), server_default=func.now())

    project : Mapped["Project"] = relationship("Project", back_populates="posts")

    __table_args__ = (
        Index("ix_post_project_status", "project_id", "status"),
    )


# ──────────────────────────────────────────────────────────────────────────────
# RESELLER SHOP
# ──────────────────────────────────────────────────────────────────────────────

class ResellerShop(Base):
    """
    Магазин реселлера.
    Каждый reseller имеет один магазин с настройками.
    """
    __tablename__ = "reseller_shop"

    id              : Mapped[int]           = mapped_column(Integer, primary_key=True)
    reseller_id     : Mapped[int]           = mapped_column(Integer, ForeignKey("user.id", ondelete="CASCADE"), unique=True, nullable=False)
    shop_name       : Mapped[str]           = mapped_column(String(255), nullable=False)
    description     : Mapped[Optional[str]] = mapped_column(Text)
    commission_rate : Mapped[Decimal]       = mapped_column(DECIMAL(5, 2), default=Decimal("15.00"))  # % комиссия реселлера
    is_active       : Mapped[bool]          = mapped_column(Boolean, default=True)
    created_at      : Mapped[datetime]      = mapped_column(DateTime(timezone=True), server_default=func.now())

    reseller : Mapped["User"]           = relationship("User", foreign_keys=[reseller_id])
    products : Mapped[List["Product"]]  = relationship("Product", back_populates="shop", cascade="all, delete-orphan")


class Product(Base):
    """
    Цифровой товар в магазине реселлера.
    Реселлер ставит свою цену поверх cost_price (нашей цены).
    """
    __tablename__ = "product"

    id            : Mapped[int]          = mapped_column(Integer, primary_key=True)
    shop_id       : Mapped[int]          = mapped_column(Integer, ForeignKey("reseller_shop.id", ondelete="CASCADE"), nullable=False, index=True)
    name          : Mapped[str]          = mapped_column(String(255), nullable=False)
    description   : Mapped[Optional[str]]= mapped_column(Text)
    product_type  : Mapped[ProductType]  = mapped_column(SQLEnum(ProductType), nullable=False)
    delivery_type : Mapped[DeliveryType] = mapped_column(SQLEnum(DeliveryType), default=DeliveryType.AUTO)
    cost_price    : Mapped[Decimal]      = mapped_column(DECIMAL(10, 4), nullable=False)   # наша закупочная
    retail_price  : Mapped[Decimal]      = mapped_column(DECIMAL(10, 4), nullable=False)   # цена для клиента
    stock_count   : Mapped[int]          = mapped_column(Integer, default=0)
    is_active     : Mapped[bool]         = mapped_column(Boolean, default=True)
    created_at    : Mapped[datetime]     = mapped_column(DateTime(timezone=True), server_default=func.now())

    shop        : Mapped["ResellerShop"]    = relationship("ResellerShop", back_populates="products")
    stock_items : Mapped[List["StockItem"]] = relationship("StockItem", back_populates="product", cascade="all, delete-orphan")
    orders      : Mapped[List["Order"]]     = relationship("Order", back_populates="product")

    @property
    def margin(self) -> Decimal:
        return self.retail_price - self.cost_price


class StockItem(Base):
    """Единица товара на складе (аккаунт, ключ и т.д.)."""
    __tablename__ = "stock_item"

    id          : Mapped[int]           = mapped_column(Integer, primary_key=True)
    product_id  : Mapped[int]           = mapped_column(Integer, ForeignKey("product.id", ondelete="CASCADE"), nullable=False, index=True)
    data        : Mapped[str]           = mapped_column(Text, nullable=False)  # зашифрованные данные (login:pass / key)
    is_sold     : Mapped[bool]          = mapped_column(Boolean, default=False, index=True)
    sold_at     : Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    order_id    : Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("order.id", ondelete="SET NULL"))

    product : Mapped["Product"] = relationship("Product", back_populates="stock_items")


# ──────────────────────────────────────────────────────────────────────────────
# ORDERS & COMMISSIONS
# ──────────────────────────────────────────────────────────────────────────────

class Order(Base):
    """Заказ клиента."""
    __tablename__ = "order"

    id            : Mapped[int]          = mapped_column(Integer, primary_key=True)
    buyer_id      : Mapped[int]          = mapped_column(Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    product_id    : Mapped[int]          = mapped_column(Integer, ForeignKey("product.id", ondelete="RESTRICT"), nullable=False)
    quantity      : Mapped[int]          = mapped_column(Integer, default=1)
    unit_price    : Mapped[Decimal]      = mapped_column(DECIMAL(10, 4), nullable=False)
    total_amount  : Mapped[Decimal]      = mapped_column(DECIMAL(10, 4), nullable=False)
    status        : Mapped[OrderStatus]  = mapped_column(SQLEnum(OrderStatus), default=OrderStatus.PENDING)
    delivery_data : Mapped[Optional[str]]= mapped_column(Text)   # что отдали клиенту
    created_at    : Mapped[datetime]     = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    delivered_at  : Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    buyer        : Mapped["User"]               = relationship("User", back_populates="orders", foreign_keys=[buyer_id])
    product      : Mapped["Product"]            = relationship("Product", back_populates="orders")
    transactions : Mapped[List["Transaction"]]  = relationship("Transaction", back_populates="order")
    commissions  : Mapped[List["Commission"]]   = relationship("Commission", back_populates="order")

    __table_args__ = (
        Index("ix_order_buyer_created", "buyer_id", "created_at"),
    )


class Commission(Base):
    """
    Комиссия реселлеру за каждый заказ его клиента.
    """
    __tablename__ = "commission"

    id              : Mapped[int]     = mapped_column(Integer, primary_key=True)
    order_id        : Mapped[int]     = mapped_column(Integer, ForeignKey("order.id", ondelete="CASCADE"), nullable=False, index=True)
    beneficiary_id  : Mapped[int]     = mapped_column(Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    rate            : Mapped[Decimal] = mapped_column(DECIMAL(5, 2), nullable=False)   # % на момент сделки
    amount          : Mapped[Decimal] = mapped_column(DECIMAL(10, 4), nullable=False)  # сумма в USD
    paid_at         : Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at      : Mapped[datetime]= mapped_column(DateTime(timezone=True), server_default=func.now())

    order        : Mapped["Order"] = relationship("Order", back_populates="commissions")
    beneficiary  : Mapped["User"]  = relationship("User", back_populates="commissions")


# ──────────────────────────────────────────────────────────────────────────────
# CRYPTOBOT INVOICES
# ──────────────────────────────────────────────────────────────────────────────

class CryptoBotInvoice(Base):
    """Инвойс CryptoBot — привязка платежа к пользователю."""
    __tablename__ = "cryptobot_invoice"

    id           : Mapped[int]            = mapped_column(Integer, primary_key=True)
    user_id      : Mapped[int]            = mapped_column(Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    invoice_id   : Mapped[int]            = mapped_column(BigInteger, unique=True, nullable=False)  # от CryptoBot
    amount       : Mapped[Decimal]        = mapped_column(DECIMAL(12, 4), nullable=False)
    asset        : Mapped[str]            = mapped_column(String(20), nullable=False)   # USDT, TON, BTC…
    status       : Mapped[str]            = mapped_column(String(50), default="active") # active / paid / expired
    pay_url      : Mapped[str]            = mapped_column(String(1000), nullable=False)
    created_at   : Mapped[datetime]       = mapped_column(DateTime(timezone=True), server_default=func.now())
    paid_at      : Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_invoice_invoice_id", "invoice_id"),
    )


# ──────────────────────────────────────────────────────────────────────────────
# TRON INVOICES
# ──────────────────────────────────────────────────────────────────────────────

class TronInvoice(Base):
    """Инвойс TRON — уникальный адрес для каждого платежа."""
    __tablename__ = "tron_invoice"

    id            : Mapped[int]               = mapped_column(Integer, primary_key=True)
    user_id       : Mapped[int]               = mapped_column(Integer, ForeignKey("user.id", ondelete="CASCADE"), nullable=False, index=True)
    plan          : Mapped[str]               = mapped_column(String(50), nullable=False)   # starter/pro/business
    amount_usd    : Mapped[Decimal]           = mapped_column(DECIMAL(12, 4), nullable=False)
    amount_trx    : Mapped[Decimal]           = mapped_column(DECIMAL(16, 4), nullable=False)
    address       : Mapped[str]               = mapped_column(String(50), nullable=False)   # TRON адрес
    status        : Mapped[str]               = mapped_column(String(20), default="pending") # pending/paid/expired
    txid          : Mapped[Optional[str]]     = mapped_column(String(200))
    trx_usd_rate  : Mapped[Optional[Decimal]] = mapped_column(DECIMAL(12, 6))   # курс на момент создания
    created_at    : Mapped[datetime]          = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at    : Mapped[Optional[datetime]]= mapped_column(DateTime(timezone=True))
    paid_at       : Mapped[Optional[datetime]]= mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("ix_tron_invoice_address", "address"),
        Index("ix_tron_invoice_status", "status"),
    )


# ──────────────────────────────────────────────────────────────────────────────
# DAILY DIGEST
# ──────────────────────────────────────────────────────────────────────────────

class DailyDigest(Base):
    """Ежедневный дайджест — автопост с ценами/новостями в канал."""
    __tablename__ = "daily_digests"

    id               : Mapped[int]               = mapped_column(Integer, primary_key=True)
    project_id       : Mapped[int]               = mapped_column(Integer, ForeignKey("project.id", ondelete="CASCADE"), index=True, nullable=False)
    is_enabled       : Mapped[bool]              = mapped_column(Boolean, default=False)
    post_time        : Mapped[str]               = mapped_column(String(5), default="09:00")   # HH:MM
    target_channels  : Mapped[Optional[str]]     = mapped_column(Text, nullable=True)            # JSON list of channel IDs
    digest_type      : Mapped[str]               = mapped_column(String(50), default="crypto")   # crypto | news | custom
    custom_template  : Mapped[Optional[str]]     = mapped_column(Text, nullable=True)
    footer_text      : Mapped[Optional[str]]     = mapped_column(String(500), nullable=True)
    last_sent_date   : Mapped[Optional[str]]     = mapped_column(String(10), nullable=True)      # YYYY-MM-DD — защита от двойной отправки в один день
    created_at       : Mapped[datetime]          = mapped_column(DateTime(timezone=True), server_default=func.now())