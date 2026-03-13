"""Internationalization — bilingual support (RU / EN)."""
from __future__ import annotations
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.db.models import User

TEXTS: dict[str, dict[str, str]] = {

    # ── Welcome / Start ────────────────────────────────────────────────────────

    "welcome_admin": {
        "ru": "👑 <b>Super Admin</b>\n\nПривет, {name}!",
        "en": "👑 <b>Super Admin</b>\n\nHello, {name}!",
    },
    "welcome_trial": {
        "ru": (
            "🎁 <b>Добро пожаловать! У тебя пробный период — 3 дня бесплатно!</b>\n\n"
            "💳 План: <b>{plan}</b>\n"
            "⏳ Осталось: <b>{days}</b>\n\n"
            "Попробуй все функции и купи подписку чтобы продолжить:"
        ),
        "en": (
            "🎁 <b>Welcome! You have a free trial — 3 days for free!</b>\n\n"
            "💳 Plan: <b>{plan}</b>\n"
            "⏳ Remaining: <b>{days}</b>\n\n"
            "Try all features and subscribe to continue:"
        ),
    },
    "welcome_paid": {
        "ru": "✅ <b>Добро пожаловать!</b>\n\n💳 План: <b>{plan}</b>{exp}\n\nВыбери действие:",
        "en": "✅ <b>Welcome!</b>\n\n💳 Plan: <b>{plan}</b>{exp}\n\nChoose an action:",
    },
    "welcome_free": {
        "ru": (
            "👋 <b>Привет, {name}!</b>\n\n"
            "Бот для автопостинга в Telegram каналы.\n\n"
            "<b>Что умеет:</b>\n"
            "• 📡 Парсит посты из каналов и RSS\n"
            "• ✏️ Переписывает через AI\n"
            "• 📢 Публикует в твои каналы\n"
            "• 📊 Статистика\n\n"
            "💰 Баланс: <b>${balance}</b>\n\n"
            "👇 Пробный период закончился. Купи доступ чтобы продолжить:"
        ),
        "en": (
            "👋 <b>Hi, {name}!</b>\n\n"
            "Auto-posting bot for Telegram channels.\n\n"
            "<b>Features:</b>\n"
            "• 📡 Parses posts from channels and RSS\n"
            "• ✏️ Rewrites via AI\n"
            "• 📢 Publishes to your channels\n"
            "• 📊 Analytics\n\n"
            "💰 Balance: <b>${balance}</b>\n\n"
            "👇 Trial period ended. Buy access to continue:"
        ),
    },
    "trial_days": {
        "ru": "{days} дн.",
        "en": "{days} d.",
    },
    "expiry_prefix": {
        "ru": "\n📅 До: {date}",
        "en": "\n📅 Until: {date}",
    },

    # ── Buy Access ─────────────────────────────────────────────────────────────

    "buy_access_header": {
        "ru": (
            "💳 <b>Выбери план подписки:</b>\n\n"
            "⭐️ <b>Базовый — $5/мес</b>\n"
            "  1 канал · 5 источников · 100 постов/мес\n\n"
            "🚀 <b>Про — $15/мес</b>\n"
            "  5 каналов · 20 источников · 500 постов/мес\n\n"
            "♾️ <b>Безлимит — $40/мес</b>\n"
            "  Всё без ограничений\n\n"
            "🔥 <b>Lifetime — $150 один раз</b>\n"
            "  Безлимит навсегда · никаких ежемесячных платежей\n\n"
            "Выбери план и оплати криптовалютой:"
        ),
        "en": (
            "💳 <b>Choose a subscription plan:</b>\n\n"
            "⭐️ <b>Starter — $5/mo</b>\n"
            "  1 channel · 5 sources · 100 posts/mo\n\n"
            "🚀 <b>Pro — $15/mo</b>\n"
            "  5 channels · 20 sources · 500 posts/mo\n\n"
            "♾️ <b>Unlimited — $40/mo</b>\n"
            "  Everything unlimited\n\n"
            "🔥 <b>Lifetime — $150 once</b>\n"
            "  Unlimited forever · no monthly payments\n\n"
            "Choose a plan and pay with crypto:"
        ),
    },
    "plan_starter": {
        "ru": "⭐️ Базовый — $5/мес",
        "en": "⭐️ Starter — $5/mo",
    },
    "plan_pro": {
        "ru": "🚀 Про — $15/мес",
        "en": "🚀 Pro — $15/mo",
    },
    "plan_business": {
        "ru": "♾️ Безлимит — $40/мес",
        "en": "♾️ Unlimited — $40/mo",
    },
    "plan_lifetime": {
        "ru": "🔥 Lifetime — $150 раз",
        "en": "🔥 Lifetime — $150 once",
    },
    "btn_deposit": {
        "ru": "💰 Пополнить кошелёк",
        "en": "💰 Top up wallet",
    },

    # ── Help — features block (common) ────────────────────────────────────────

    "help_features": {
        "ru": (
            "━━━━━━━━━━━━━━━\n"
            "⚡️ <b>ЧТО УМЕЕТ БОТ</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "📡 Парсит посты из Telegram каналов и RSS\n"
            "🤖 Переписывает через AI в нужном стиле\n"
            "✂️ Убирает рекламу и спам автоматически\n"
            "📢 Публикует в твои каналы по одобрению\n"
            "🖼 Добавляет водяные знаки на фото\n"
            "🎬 Поддерживает фото, GIF и видео\n"
            "⏰ Публикует по расписанию (свой часовой пояс)\n"
            "🕐 Контролирует интервал между постами\n"
            "🚫 Фильтрует по черному списку слов\n"
            "🔗 Реферальная программа +7 дней\n"
            "📊 Ведёт статистику публикаций\n\n"
        ),
        "en": (
            "━━━━━━━━━━━━━━━\n"
            "⚡️ <b>WHAT THE BOT CAN DO</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "📡 Parses posts from Telegram channels and RSS\n"
            "🤖 Rewrites them via AI in any style you want\n"
            "✂️ Removes ads and spam automatically\n"
            "📢 Publishes to your channels after approval\n"
            "🖼 Adds watermarks to photos\n"
            "🎬 Supports photos, GIFs and videos\n"
            "⏰ Publishes on schedule (your timezone)\n"
            "🕐 Controls interval between posts\n"
            "🚫 Filters by keyword blacklist\n"
            "🔗 Referral program +7 days\n"
            "📊 Tracks publication statistics\n\n"
        ),
    },

    # ── Help — admin ───────────────────────────────────────────────────────────

    "help_admin": {
        "ru": (
            "👑 <b>Super Admin — панель управления</b>\n\n"
            "{features}"
            "👥 <b>Пользователи</b>\n"
            "  • Просмотр всех пользователей\n"
            "  • Изменение ролей и планов\n"
            "  • Блокировка/разблокировка\n\n"
            "💰 <b>Доход</b>\n"
            "  • Общая выручка и статистика\n"
            "  • Активные подписки\n\n"
            "📣 <b>Рассылка</b>\n"
            "  • Отправка сообщений всем пользователям\n\n"
            "📢 <b>Каналы / источники / очередь</b>\n"
            "  • Полный доступ без ограничений\n\n"
            "⚙️ <b>Настройки</b>\n"
            "  • Расписание, интервал, часовой пояс\n"
            "  • Черный список слов-фильтров\n\n"
            "🔗 <b>Рефералка</b>\n"
            "  • Пользователи приглашают друзей за +7 дней\n\n"
            "— {support}"
        ),
        "en": (
            "👑 <b>Super Admin — control panel</b>\n\n"
            "{features}"
            "👥 <b>Users</b>\n"
            "  • View all users\n"
            "  • Change roles and plans\n"
            "  • Ban/unban users\n\n"
            "💰 <b>Revenue</b>\n"
            "  • Total revenue and statistics\n"
            "  • Active subscriptions\n\n"
            "📣 <b>Broadcast</b>\n"
            "  • Send messages to all users\n\n"
            "📢 <b>Channels / sources / queue</b>\n"
            "  • Full access without limits\n\n"
            "⚙️ <b>Settings</b>\n"
            "  • Schedule, interval, timezone\n"
            "  • Keyword blacklist filters\n\n"
            "🔗 <b>Referral</b>\n"
            "  • Users invite friends for +7 days\n\n"
            "— {support}"
        ),
    },

    # ── Help — paid user ───────────────────────────────────────────────────────

    "help_paid": {
        "ru": (
            "📖 <b>Как пользоваться ботом</b>\n\n"
            "{features}"
            "━━━━━━━━━━━━━━━\n"
            "📢 <b>МОИ КАНАЛЫ</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• Добавь Telegram канал куда бот будет постить\n"
            "• Бот должен быть <b>администратором</b> в канале с правом публикации\n"
            "• Можно добавить несколько каналов (зависит от плана)\n"
            "• <b>Футеры</b> — свой текст/ссылка в конце каждого поста\n"
            "• <b>Водяные знаки</b> — текст поверх фото при публикации\n\n"
            "━━━━━━━━━━━━━━━\n"
            "📡 <b>МОИ ИСТОЧНИКИ</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• Добавь Telegram канал или RSS ссылку для парсинга\n"
            "• Бот автоматически берёт новые посты каждые 10 минут\n"
            "• Для каждого источника можно настроить:\n"
            "  — 🤖 <b>AI стиль</b>: новостной, вирусный, краткий, свой промпт\n"
            "  — 🔀 <b>Целевой канал</b> — куда публиковать посты из этого источника\n"
            "  — ⏸ <b>Пауза</b> — временно остановить парсинг\n"
            "• Дубликаты автоматически отфильтровываются\n\n"
            "━━━━━━━━━━━━━━━\n"
            "📝 <b>ОЧЕРЕДЬ ПОСТОВ</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• Все новые посты попадают сюда на проверку\n"
            "• Для каждого поста доступно:\n"
            "  — ✅ <b>Одобрить</b> — выбрать когда опубликовать (сейчас или по расписанию)\n"
            "  — ❌ <b>Отклонить</b> — удалить пост из очереди\n"
            "  — ✏️ <b>Редактировать</b> — изменить текст вручную\n"
            "  — 👁 <b>Предпросмотр</b> — посмотреть как будет выглядеть\n"
            "  — 📄 <b>Оригинал</b> — переключиться на исходный текст\n"
            "  — 🎨 <b>Стиль AI</b> — перегенерировать в другом стиле\n"
            "  — 🖼 <b>Добавить фото/GIF/видео</b> — прикрепить медиа к посту\n\n"
            "━━━━━━━━━━━━━━━\n"
            "🤖 <b>AI ОБРАБОТКА</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• Каждый пост автоматически переписывается через AI\n"
            "• Доступные стили:\n"
            "  — 📰 Новостной — сухо и по делу\n"
            "  — 🔥 Виральный — цепляющий заголовок\n"
            "  — ✂️ Кратко — суть в 2-3 предложениях\n"
            "  — 📋 Копировать — минимум изменений\n"
            "  — ✏️ Свой промпт — полный контроль\n\n"
            "━━━━━━━━━━━━━━━\n"
            "⚙️ <b>НАСТРОЙКИ</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• <b>Расписание</b> — точное время публикаций\n"
            "  Пример: 09:00, 14:00, 19:00\n"
            "• <b>Интервал</b> — мин. пауза между постами (по умолч. 30 мин.)\n"
            "• <b>Часовой пояс</b> — твой UTC (по умолч. UTC+3 Москва)\n"
            "• <b>Черный список</b> — слова-фильтры для пропуска постов\n\n"
            "━━━━━━━━━━━━━━━\n"
            "🔗 <b>РЕФЕРАЛКА</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• Пригласи друга — получи +7 дней к подписке\n\n"
            "━━━━━━━━━━━━━━━\n"
            "💳 <b>ПЛАНЫ</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "⭐️ Базовый — $5/мес · 1 канал · 5 источников\n"
            "🚀 Про — $15/мес · 5 каналов · 20 источников\n"
            "♾️ Безлимит — $40/мес · всё без ограничений\n"
            "🔥 Lifetime — $150 раз навсегда · безлимит\n\n"
            "— {support}"
        ),
        "en": (
            "📖 <b>How to use the bot</b>\n\n"
            "{features}"
            "━━━━━━━━━━━━━━━\n"
            "📢 <b>MY CHANNELS</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• Add a Telegram channel where the bot will post\n"
            "• The bot must be an <b>administrator</b> with posting rights\n"
            "• Multiple channels supported (depends on plan)\n"
            "• <b>Footers</b> — custom text/link at the end of each post\n"
            "• <b>Watermarks</b> — text overlay on photos\n\n"
            "━━━━━━━━━━━━━━━\n"
            "📡 <b>MY SOURCES</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• Add a Telegram channel or RSS link to parse\n"
            "• Bot automatically fetches new posts every 10 minutes\n"
            "• For each source you can configure:\n"
            "  — 🤖 <b>AI style</b>: news, viral, short, custom prompt\n"
            "  — 🔀 <b>Target channel</b> — where to publish posts from this source\n"
            "  — ⏸ <b>Pause</b> — temporarily stop parsing\n"
            "• Duplicates are filtered automatically\n\n"
            "━━━━━━━━━━━━━━━\n"
            "📝 <b>POST QUEUE</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• All new posts land here for review\n"
            "• For each post:\n"
            "  — ✅ <b>Approve</b> — choose when to publish (now or scheduled)\n"
            "  — ❌ <b>Reject</b> — remove post from queue\n"
            "  — ✏️ <b>Edit</b> — modify text manually\n"
            "  — 👁 <b>Preview</b> — see how it will look\n"
            "  — 📄 <b>Original</b> — switch to source text\n"
            "  — 🎨 <b>AI Style</b> — regenerate in another style\n"
            "  — 🖼 <b>Add photo/GIF/video</b> — attach media\n\n"
            "━━━━━━━━━━━━━━━\n"
            "🤖 <b>AI PROCESSING</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• Every post is automatically rewritten by AI\n"
            "• Available styles:\n"
            "  — 📰 News — dry and factual\n"
            "  — 🔥 Viral — catchy headline\n"
            "  — ✂️ Short — 2-3 sentence summary\n"
            "  — 📋 Copy — minimal changes\n"
            "  — ✏️ Custom prompt — full control\n\n"
            "━━━━━━━━━━━━━━━\n"
            "⚙️ <b>SETTINGS</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• <b>Schedule</b> — set exact publication times\n"
            "  Example: 09:00, 14:00, 19:00\n"
            "• <b>Interval</b> — min. pause between posts (default 30 min)\n"
            "• <b>Timezone</b> — your UTC offset (default UTC+3 Moscow)\n"
            "• <b>Blacklist</b> — keyword filters to skip posts\n\n"
            "━━━━━━━━━━━━━━━\n"
            "🔗 <b>REFERRAL</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "• Invite a friend — get +7 days to your subscription\n\n"
            "━━━━━━━━━━━━━━━\n"
            "💳 <b>PLANS</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "⭐️ Starter — $5/mo · 1 channel · 5 sources\n"
            "🚀 Pro — $15/mo · 5 channels · 20 sources\n"
            "♾️ Unlimited — $40/mo · everything unlimited\n"
            "🔥 Lifetime — $150 once forever · unlimited\n\n"
            "— {support}"
        ),
    },

    # ── Help — free user ───────────────────────────────────────────────────────

    "help_free": {
        "ru": (
            "👋 <b>Добро пожаловать!</b>\n\n"
            "Это бот для <b>автоматического постинга</b> в Telegram каналы.\n\n"
            "{features}"
            "━━━━━━━━━━━━━━━\n"
            "💳 <b>ПЛАНЫ</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "⭐️ <b>Базовый — $5/мес</b>\n"
            "  1 канал · 5 источников · 100 постов\n\n"
            "🚀 <b>Про — $15/мес</b>\n"
            "  5 каналов · 20 источников · 500 постов\n\n"
            "♾ <b>Безлимит — $40/мес</b>\n"
            "  Без ограничений\n\n"
            "Нажми 🔓 <b>Купить доступ</b> чтобы начать.\n\n"
            "— {support}"
        ),
        "en": (
            "👋 <b>Welcome!</b>\n\n"
            "This is a bot for <b>automatic posting</b> to Telegram channels.\n\n"
            "{features}"
            "━━━━━━━━━━━━━━━\n"
            "💳 <b>PLANS</b>\n"
            "━━━━━━━━━━━━━━━\n"
            "⭐️ <b>Starter — $5/mo</b>\n"
            "  1 channel · 5 sources · 100 posts\n\n"
            "🚀 <b>Pro — $15/mo</b>\n"
            "  5 channels · 20 sources · 500 posts\n\n"
            "♾ <b>Unlimited — $40/mo</b>\n"
            "  No limits\n\n"
            "Tap 🔓 <b>Buy Access</b> to get started.\n\n"
            "— {support}"
        ),
    },

    # ── Language ───────────────────────────────────────────────────────────────

    "lang_set_ru": {
        "ru": "🇷🇺 Язык изменён на <b>Русский</b>",
        "en": "🇷🇺 Language changed to <b>Russian</b>",
    },
    "lang_set_en": {
        "ru": "🇬🇧 Language changed to <b>English</b>",
        "en": "🇬🇧 Language changed to <b>English</b>",
    },
    "btn_support": {
        "ru": "🙋 Написать в поддержку",
        "en": "🙋 Contact support",
    },

    # ── Approve timing ─────────────────────────────────────────────────────────

    "approve_choose_time": {
        "ru": "🕐 <b>Когда опубликовать пост?</b>",
        "en": "🕐 <b>When to publish the post?</b>",
    },
    "approve_btn_now": {
        "ru": "🚀 Прямо сейчас",
        "en": "🚀 Right now",
    },
    "approve_btn_scheduled": {
        "ru": "⏰ По расписанию (след: {slot})",
        "en": "⏰ On schedule (next: {slot})",
    },
    "approve_published_now": {
        "ru": "✅ Опубликовано в <code>{channel}</code>!",
        "en": "✅ Published to <code>{channel}</code>!",
    },
    "approve_no_channel": {
        "ru": (
            "⚠️ Пост одобрен, но не удалось отправить в канал.\n"
            "Проверь что бот добавлен как администратор в канал."
        ),
        "en": (
            "⚠️ Post approved, but failed to send to channel.\n"
            "Make sure the bot is an administrator in the channel."
        ),
    },
    "approve_queued": {
        "ru": "✅ Пост одобрен и будет опубликован по расписанию в <b>{slot}</b>.",
        "en": "✅ Post approved and will be published on schedule at <b>{slot}</b>.",
    },
    "post_not_found": {
        "ru": "Пост не найден",
        "en": "Post not found",
    },
    "approve_answer": {
        "ru": "✅ Опубликовано!",
        "en": "✅ Published!",
    },
    "approve_queued_answer": {
        "ru": "✅ Одобрено",
        "en": "✅ Approved",
    },

    # ── Reply keyboard button labels ──────────────────────────────────────────

    "btn_buy_access": {
        "ru": "🔓 Купить доступ",
        "en": "🔓 Buy Access",
    },
    "btn_help": {
        "ru": "ℹ️ Помощь",
        "en": "ℹ️ Help",
    },
    "btn_my_channels": {
        "ru": "📢 Мои каналы",
        "en": "📢 My Channels",
    },
    "btn_add_source": {
        "ru": "➕ Добавить источник",
        "en": "➕ Add Source",
    },
    "btn_queue": {
        "ru": "📝 Очередь постов",
        "en": "📝 Post Queue",
    },
    "btn_analytics": {
        "ru": "📊 Аналитика",
        "en": "📊 Analytics",
    },
    "btn_my_sources": {
        "ru": "📡 Мои источники",
        "en": "📡 My Sources",
    },
    "btn_settings": {
        "ru": "⚙️ Настройки",
        "en": "⚙️ Settings",
    },
    "btn_referral": {
        "ru": "🔗 Рефералка",
        "en": "🔗 Referral",
    },
    "btn_profile": {
        "ru": "👤 Профиль",
        "en": "👤 Profile",
    },
    "btn_users": {
        "ru": "👥 Пользователи",
        "en": "👥 Users",
    },
    "btn_revenue": {
        "ru": "💰 Доход",
        "en": "💰 Revenue",
    },
    "btn_broadcast": {
        "ru": "📣 Рассылка",
        "en": "📣 Broadcast",
    },
    "btn_back": {
        "ru": "◀️ Назад",
        "en": "◀️ Back",
    },
    "btn_cancel": {
        "ru": "❌ Отмена",
        "en": "❌ Cancel",
    },
    "btn_buy_plan": {
        "ru": "💳 Купить / сменить план",
        "en": "💳 Buy / change plan",
    },
    "btn_pay_usdt": {
        "ru": "💵 Оплатить USDT",
        "en": "💵 Pay USDT",
    },
    "btn_check_payment": {
        "ru": "✅ Проверить оплату",
        "en": "✅ Check payment",
    },
    "btn_add_channel": {
        "ru": "➕ Добавить канал",
        "en": "➕ Add Channel",
    },
    "btn_delete_channel": {
        "ru": "🗑 Удалить канал",
        "en": "🗑 Delete Channel",
    },
    "btn_configure_footers": {
        "ru": "📝 Настроить футеры",
        "en": "📝 Configure Footers",
    },
    "btn_watermarks": {
        "ru": "🖼 Водяные знаки",
        "en": "🖼 Watermarks",
    },

    # ── Moderation keyboard buttons ────────────────────────────────────────────

    "btn_approve": {
        "ru": "✅ Одобрить",
        "en": "✅ Approve",
    },
    "btn_reject": {
        "ru": "❌ Отклонить",
        "en": "❌ Reject",
    },
    "btn_edit": {
        "ru": "✏️ Редактировать",
        "en": "✏️ Edit",
    },
    "btn_preview": {
        "ru": "👁 Предпросмотр",
        "en": "👁 Preview",
    },
    "btn_original": {
        "ru": "📄 Оригинал",
        "en": "📄 Original",
    },
    "btn_show_ai": {
        "ru": "🤖 Показать AI версию",
        "en": "🤖 Show AI version",
    },
    "btn_ai_style": {
        "ru": "🎨 Стиль",
        "en": "🎨 Style",
    },
    "btn_regen": {
        "ru": "🔄 Регенерировать",
        "en": "🔄 Regenerate",
    },
    "btn_original_media": {
        "ru": "🖼 Оригинал",
        "en": "🖼 Original",
    },
    "btn_replace_photo": {
        "ru": "📷 Заменить",
        "en": "📷 Replace",
    },
    "btn_remove_media": {
        "ru": "🗑 Без фото",
        "en": "🗑 No photo",
    },
    "btn_add_photo": {
        "ru": "🖼 Добавить фото",
        "en": "🖼 Add photo",
    },

    # ── AI styles ──────────────────────────────────────────────────────────────

    "style_copy": {
        "ru": "📋 Копировать",
        "en": "📋 Copy",
    },
    "style_news": {
        "ru": "📰 Новостной",
        "en": "📰 News",
    },
    "style_short": {
        "ru": "✂️ Кратко",
        "en": "✂️ Short",
    },
    "style_viral": {
        "ru": "🔥 Виральный",
        "en": "🔥 Viral",
    },

    # ── Profile ────────────────────────────────────────────────────────────────

    "profile_title": {
        "ru": "👤 <b>Профиль</b>",
        "en": "👤 <b>Profile</b>",
    },
    "profile_plan": {
        "ru": "💳 План: <b>{plan}</b>",
        "en": "💳 Plan: <b>{plan}</b>",
    },
    "profile_active_until": {
        "ru": "📅 Активен до: {exp}",
        "en": "📅 Active until: {exp}",
    },
    "profile_lifetime_exp": {
        "ru": "♾️ Навсегда",
        "en": "♾️ Forever",
    },
    "profile_limits": {
        "ru": "<b>Лимиты плана:</b>",
        "en": "<b>Plan limits:</b>",
    },
    "profile_channels": {
        "ru": "  📢 Каналов: {n}",
        "en": "  📢 Channels: {n}",
    },
    "profile_sources": {
        "ru": "  📡 Источников: {n}",
        "en": "  📡 Sources: {n}",
    },
    "profile_posts_month": {
        "ru": "  📝 Постов/мес: {n}",
        "en": "  📝 Posts/mo: {n}",
    },
    "profile_used": {
        "ru": "  Использовано: {used}/{total}",
        "en": "  Used: {used}/{total}",
    },

    # ── Subscription plan selection ────────────────────────────────────────────

    "sub_plans_header": {
        "ru": (
            "💳 <b>Выбери план подписки:</b>\n\n"
            "⭐️ <b>Базовый — $5/мес</b>\n"
            "  1 канал, 5 источников, 100 постов\n\n"
            "🚀 <b>Про — $15/мес</b>\n"
            "  5 каналов, 20 источников, 500 постов\n\n"
            "♾ <b>Безлимит — $40/мес</b>\n"
            "  Всё без ограничений"
        ),
        "en": (
            "💳 <b>Choose a subscription plan:</b>\n\n"
            "⭐️ <b>Starter — $5/mo</b>\n"
            "  1 channel, 5 sources, 100 posts\n\n"
            "🚀 <b>Pro — $15/mo</b>\n"
            "  5 channels, 20 sources, 500 posts\n\n"
            "♾ <b>Unlimited — $40/mo</b>\n"
            "  Everything unlimited"
        ),
    },
    "sub_invoice_created": {
        "ru": (
            "📄 <b>Инвойс создан</b>\n\n"
            "📦 План: <b>{plan}</b>\n"
            "💵 Сумма: <b>${price} USDT</b>\n"
            "⏱ Действует 1 час\n\n"
            "После оплаты нажми <b>«Проверить оплату»</b>:"
        ),
        "en": (
            "📄 <b>Invoice created</b>\n\n"
            "📦 Plan: <b>{plan}</b>\n"
            "💵 Amount: <b>${price} USDT</b>\n"
            "⏱ Valid for 1 hour\n\n"
            "After payment press <b>«Check payment»</b>:"
        ),
    },
    "sub_creating_invoice": {
        "ru": "⏳ Создаю инвойс...",
        "en": "⏳ Creating invoice...",
    },
    "sub_invalid_plan": {
        "ru": "❌ Неверный план",
        "en": "❌ Invalid plan",
    },
    "sub_plan_lifetime_suffix": {
        "ru": "навсегда",
        "en": "forever",
    },
    "sub_plan_monthly_suffix": {
        "ru": "на 1 месяц",
        "en": "for 1 month",
    },
    "sub_plan_lifetime_price": {
        "ru": "🔥 {name} — ${price} раз",
        "en": "🔥 {name} — ${price} once",
    },
    "sub_plan_monthly_price": {
        "ru": "{name} — ${price}/мес",
        "en": "{name} — ${price}/mo",
    },

    # ── No access message ──────────────────────────────────────────────────────

    "no_access_msg": {
        "ru": "🔒 Эта функция доступна по подписке.\n\nНажми 🔓 <b>Купить доступ</b>",
        "en": "🔒 This feature requires a subscription.\n\nTap 🔓 <b>Buy Access</b>",
    },
}


def get_lang(user) -> str:
    """Returns user's language code ('ru' or 'en'), defaults to 'ru'."""
    lang = getattr(user, "language", None)
    if lang in ("ru", "en"):
        return lang
    return "ru"


def t(key: str, lang: str, **kwargs) -> str:
    """Get translated string for key in given language."""
    entry = TEXTS.get(key, {})
    text = entry.get(lang) or entry.get("ru") or key
    if kwargs:
        try:
            text = text.format(**kwargs)
        except (KeyError, ValueError):
            pass
    return text
