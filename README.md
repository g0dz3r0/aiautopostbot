# 🤖 AI Autopost Bot

Telegram SaaS-бот для автопостинга: парсит источники (каналы, сайты, Twitter), переписывает посты через ИИ, даёт модерацию и публикует в твои каналы по расписанию. Внутри — мультиарендность (у каждого пользователя свои проекты), подписки, кошелёк и оплата через CryptoBot.

> Telegram autoposting SaaS bot: parses sources → AI rewrite → moderation queue → scheduled publishing. Multi-tenant, subscriptions, CryptoBot payments. (Docs below are in Russian; the code and `.env.example` are self-explanatory.)

## ✨ Возможности

- 📥 **Источники**: Telegram-каналы, сайты, Twitter; чёрный список ключевых слов, защита от дублей
- 🧠 **ИИ-рерайт** постов (OpenAI / Groq-ключ пользователя), стили, замена фото, очистка вотермарков
- ✅ **Модерация**: очередь, предпросмотр, одобрить / отклонить / заменить фото, кастомные кнопки
- ⏰ **Автопостинг по расписанию** (`["09:00","14:00"]`), часовые пояса, дневной дайджест
- 👤 **Userbot-публикация** (Pyrogram `.session`) — для премиум-эмодзи
- 💳 **Подписки** (Free / Starter / Pro / Business / Lifetime), кошелёк, оплата **CryptoBot** (USDT) через webhook
- 🔗 **Реферальная система**, 🌐 **i18n** (RU/EN), режим техобслуживания, веб-API + JWT
- 🛡 Роли: `super_admin` / `reseller` / `customer`

## 🧱 Стек

Python 3.11 · aiogram 3 · FastAPI · PostgreSQL 16 · SQLAlchemy (async) · Alembic · Pyrogram · Docker Compose

## 🏗 Структура

```
main.py                    # точка входа бота
app/
  bot/handlers/            # хендлеры (контент, кошелёк, подписки, админ…)
  services/                # парсер, ИИ, публикатор, дайджест, платежи, userbot
  db/                      # модели и сессия БД
  middleware/              # tenant (авто-создание User/Project), RBAC
  web/                     # веб-API (JWT)
  webhook.py               # FastAPI-webhook для CryptoBot
alembic/versions/          # миграции
docker-compose.yml  Dockerfile  deploy.sh
```

## 🚀 Быстрый старт

### 1. Что нужно заранее

| Что | Где взять |
|---|---|
| `BOT_TOKEN` | [@BotFather](https://t.me/BotFather) → `/newbot` |
| Свой Telegram ID | [@userinfobot](https://t.me/userinfobot) → в `SUPER_ADMIN_IDS` |
| `CRYPTOBOT_TOKEN` | [@CryptoBot](https://t.me/CryptoBot) → Crypto Pay → Create App (нужен для платежей) |
| `OPENAI_API_KEY` | https://platform.openai.com (для ИИ-рерайта) |
| `TELEGRAM_API_ID/HASH` | https://my.telegram.org → API development tools (только для userbot-публикации) |
| Docker + Docker Compose v2 | https://docs.docker.com/get-docker/ |

### 2. Настройка

```bash
git clone https://github.com/g0dz3r0/aiautopostbot.git
cd aiautopostbot
cp .env.example .env
```

Заполни `.env`. Секреты сгенерируй:

```bash
openssl rand -hex 32   # для JWT_SECRET
openssl rand -hex 32   # для ENCRYPTION_KEY
```

Обязательно задай свой `POSTGRES_PASSWORD` (и такой же пароль в `DATABASE_URL`) и `SUPPORT_USERNAME` (без `@`).

### 3. Запуск

```bash
docker compose up -d --build
docker compose logs -f bot
```

Таблицы создаются при первом старте. Для миграций:

```bash
docker compose exec bot alembic upgrade head
```

### 4. Первый вход

1. Открой своего бота → `/start`
2. Твой ID из `SUPER_ADMIN_IDS` автоматически получает роль **super_admin**
3. Добавь проект / источник, подключи канал (бот должен быть админом канала)
4. Настрой расписание в `⚙️ Настройки`, посты попадут в очередь на модерацию

## 🌐 Деплой на сервер (VPS)

```bash
# скопируй проект и .env на сервер, затем на сервере:
bash deploy.sh
```

Скрипт проверит `.env`, поставит Docker, соберёт контейнеры и прогонит миграции.

### CryptoBot webhook

Webhook слушает порт `8080` (`/webhook/cryptobot`). Нужен публичный HTTPS-URL — nginx + Let's Encrypt на своём домене, либо `ngrok http 8080` для локальных тестов. Укажи URL в @CryptoBot → Crypto Pay → Your App → Webhooks. Подпись каждого запроса проверяется по HMAC.

## ⚙️ Переменные окружения

| Переменная | Назначение |
|---|---|
| `BOT_TOKEN` | токен бота |
| `SUPER_ADMIN_IDS` | Telegram ID админов через запятую |
| `POSTGRES_PASSWORD`, `DATABASE_URL` | доступ к БД (пароли должны совпадать) |
| `CRYPTOBOT_TOKEN`, `CRYPTOBOT_API_URL` | оплата |
| `OPENAI_API_KEY` | ИИ-рерайт |
| `TWITTER_BEARER_TOKEN` | источник Twitter (опц.) |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | userbot-публикация (опц.) |
| `PLATFORM_FEE_RATE` | комиссия платформы, % |
| `JWT_SECRET`, `ENCRYPTION_KEY` | веб-API и шифрование чувствительных полей БД |
| `SUPPORT_USERNAME` | username поддержки в /help |

## 📋 Планы подписки

| План | Цена | Каналов | Источников | Постов/мес |
|---|---|---|---|---|
| Free | $0 | 0 (пробный период) | 0 | 0 |
| Starter | $5/мес | 1 | 5 | 100 |
| Pro | $15/мес | 5 | 20 | 500 |
| Business | $40/мес | ∞ | ∞ | ∞ |
| Lifetime | $150 разово | ∞ | ∞ | ∞ |

Лимиты и цены меняются в `app/services/subscription_service.py`.

## 🧪 Тесты

```bash
pip install -r requirements.txt pytest
pytest
```

## 🔒 Безопасность

- **Никогда не коммить `.env`** — он в `.gitignore`. Не публикуй токены, `.session`-файлы и пароль БД.
- Порт Postgres привязан только к `127.0.0.1` — не открывай 5432 наружу.
- Чувствительные поля в БД (userbot-сессии, API-ключи пользователей) шифруются `ENCRYPTION_KEY`.
- Суперадмин определяется только через `SUPER_ADMIN_IDS`.
- Транзакции кошелька — append-only журнал, выдача стока через `SELECT … FOR UPDATE`.

## ⚠️ Дисклеймер

Проект как есть, без гарантий. Соблюдай правила Telegram и источников контента, уважай авторские права. Использование userbot-аккаунтов — на свой риск.

## 📄 Лицензия

Добавь файл `LICENSE` на свой выбор (например MIT), если хочешь разрешить свободное использование.
