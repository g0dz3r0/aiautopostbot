"""Initial SaaS schema

Revision ID: 0001_initial
Revises: 
Create Date: 2026-02-19
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0001_initial'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # user
    op.create_table('user',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('telegram_id', sa.BigInteger(), nullable=False),
        sa.Column('username', sa.String(255)),
        sa.Column('full_name', sa.String(255)),
        sa.Column('role', sa.Enum('super_admin', 'reseller', 'customer', name='userrole'), nullable=False, server_default='customer'),
        sa.Column('reseller_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='SET NULL')),
        sa.Column('subscription_plan', sa.Enum('free', 'starter', 'pro', 'business', name='subscriptionplan'), nullable=False, server_default='free'),
        sa.Column('subscription_expires_at', sa.DateTime(timezone=True)),
        sa.Column('posts_used_this_month', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('last_reset_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_user_telegram_id', 'user', ['telegram_id'], unique=True)
    op.create_index('ix_user_role', 'user', ['role'])
    op.create_index('ix_user_reseller', 'user', ['reseller_id'])

    # wallet
    op.create_table('wallet',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='CASCADE'), nullable=False),
        sa.Column('balance', sa.DECIMAL(12, 4), nullable=False, server_default='0.0000'),
        sa.Column('locked', sa.DECIMAL(12, 4), nullable=False, server_default='0.0000'),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_wallet_user', 'wallet', ['user_id'], unique=True)

    # project
    op.create_table('project',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='CASCADE'), nullable=False),
        sa.Column('telegram_channel_id', sa.String(255)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_project_user', 'project', ['user_id'], unique=True)

    # source
    op.create_table('source',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('project.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('source_url', sa.String(1000), nullable=False),
        sa.Column('source_type', sa.Enum('telegram', 'rss', name='sourcetype'), nullable=False),
        sa.Column('status', sa.Enum('active', 'paused', 'error', name='sourcestatus'), nullable=False, server_default='active'),
        sa.Column('total_collected', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_source_project', 'source', ['project_id'])

    # post_draft
    op.create_table('post_draft',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('project_id', sa.Integer(), sa.ForeignKey('project.id', ondelete='CASCADE'), nullable=False),
        sa.Column('source_id', sa.Integer(), sa.ForeignKey('source.id', ondelete='SET NULL')),
        sa.Column('original_text', sa.Text()),
        sa.Column('rewritten_title', sa.String(500)),
        sa.Column('rewritten_text', sa.Text()),
        sa.Column('status', sa.Enum('pending_approval', 'approved', 'rejected', 'published', name='poststatus'), nullable=False, server_default='pending_approval'),
        sa.Column('approved_by', sa.BigInteger()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_post_project_status', 'post_draft', ['project_id', 'status'])

    # reseller_shop
    op.create_table('reseller_shop',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('reseller_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='CASCADE'), nullable=False),
        sa.Column('shop_name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text()),
        sa.Column('commission_rate', sa.DECIMAL(5, 2), nullable=False, server_default='15.00'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_shop_reseller', 'reseller_shop', ['reseller_id'], unique=True)

    # product
    op.create_table('product',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('shop_id', sa.Integer(), sa.ForeignKey('reseller_shop.id', ondelete='CASCADE'), nullable=False),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('description', sa.Text()),
        sa.Column('product_type', sa.Enum('account', 'stars', 'license', 'gift_card', 'custom', name='producttype'), nullable=False),
        sa.Column('delivery_type', sa.Enum('auto', 'manual', name='deliverytype'), nullable=False, server_default='auto'),
        sa.Column('cost_price', sa.DECIMAL(10, 4), nullable=False),
        sa.Column('retail_price', sa.DECIMAL(10, 4), nullable=False),
        sa.Column('stock_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_product_shop', 'product', ['shop_id'])

    # stock_item
    op.create_table('stock_item',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('product_id', sa.Integer(), sa.ForeignKey('product.id', ondelete='CASCADE'), nullable=False),
        sa.Column('data', sa.Text(), nullable=False),
        sa.Column('is_sold', sa.Boolean(), nullable=False, server_default='false'),
        sa.Column('sold_at', sa.DateTime(timezone=True)),
        sa.Column('order_id', sa.Integer(), sa.ForeignKey('order.id', ondelete='SET NULL')),
    )
    op.create_index('ix_stock_product_sold', 'stock_item', ['product_id', 'is_sold'])

    # order
    op.create_table('order',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('buyer_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='CASCADE'), nullable=False),
        sa.Column('product_id', sa.Integer(), sa.ForeignKey('product.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('unit_price', sa.DECIMAL(10, 4), nullable=False),
        sa.Column('total_amount', sa.DECIMAL(10, 4), nullable=False),
        sa.Column('status', sa.Enum('pending', 'paid', 'delivered', 'refunded', 'cancelled', name='orderstatus'), nullable=False, server_default='pending'),
        sa.Column('delivery_data', sa.Text()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('delivered_at', sa.DateTime(timezone=True)),
    )
    op.create_index('ix_order_buyer', 'order', ['buyer_id', 'created_at'])

    # transaction
    op.create_table('transaction',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('wallet_id', sa.Integer(), sa.ForeignKey('wallet.id', ondelete='CASCADE'), nullable=False),
        sa.Column('order_id', sa.Integer(), sa.ForeignKey('order.id', ondelete='SET NULL')),
        sa.Column('type', sa.Enum('deposit', 'purchase', 'commission', 'refund', 'withdrawal', 'platform_fee', name='transactiontype'), nullable=False),
        sa.Column('status', sa.Enum('pending', 'completed', 'failed', 'cancelled', name='transactionstatus'), nullable=False, server_default='pending'),
        sa.Column('amount', sa.DECIMAL(12, 4), nullable=False),
        sa.Column('balance_before', sa.DECIMAL(12, 4), nullable=False),
        sa.Column('balance_after', sa.DECIMAL(12, 4), nullable=False),
        sa.Column('reference', sa.String(255)),
        sa.Column('description', sa.String(500)),
        sa.Column('meta', sa.JSON()),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index('ix_tx_wallet_created', 'transaction', ['wallet_id', 'created_at'])
    op.create_index('ix_tx_reference', 'transaction', ['reference'])

    # commission
    op.create_table('commission',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('order_id', sa.Integer(), sa.ForeignKey('order.id', ondelete='CASCADE'), nullable=False),
        sa.Column('beneficiary_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='CASCADE'), nullable=False),
        sa.Column('rate', sa.DECIMAL(5, 2), nullable=False),
        sa.Column('amount', sa.DECIMAL(10, 4), nullable=False),
        sa.Column('paid_at', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    # cryptobot_invoice
    op.create_table('cryptobot_invoice',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('user.id', ondelete='CASCADE'), nullable=False),
        sa.Column('invoice_id', sa.BigInteger(), nullable=False),
        sa.Column('amount', sa.DECIMAL(12, 4), nullable=False),
        sa.Column('asset', sa.String(20), nullable=False),
        sa.Column('status', sa.String(50), nullable=False, server_default='active'),
        sa.Column('pay_url', sa.String(1000), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column('paid_at', sa.DateTime(timezone=True)),
    )
    op.create_index('ix_invoice_id', 'cryptobot_invoice', ['invoice_id'], unique=True)


def downgrade() -> None:
    op.drop_table('cryptobot_invoice')
    op.drop_table('commission')
    op.drop_table('transaction')
    op.drop_table('order')
    op.drop_table('stock_item')
    op.drop_table('product')
    op.drop_table('reseller_shop')
    op.drop_table('post_draft')
    op.drop_table('source')
    op.drop_table('project')
    op.drop_table('wallet')
    op.drop_table('user')
