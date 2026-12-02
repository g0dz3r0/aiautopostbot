#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────────────────────
# Деплой SaaS-бота на сервер (Kamatera / любой Ubuntu/Debian VPS).
# Запуск НА СЕРВЕРЕ из папки проекта:  bash deploy.sh
# ──────────────────────────────────────────────────────────────────────────────
set -euo pipefail
cd "$(dirname "$0")"

echo "═══ 1/5 Проверка .env ═══"
if [ ! -f .env ]; then
    echo "❌ Файл .env не найден. Скопируйте его на сервер рядом с deploy.sh"
    exit 1
fi
grep -q "^BOT_TOKEN=" .env || { echo "❌ В .env нет BOT_TOKEN"; exit 1; }
echo "✅ .env на месте"

echo "═══ 2/5 Docker ═══"
if ! command -v docker >/dev/null 2>&1; then
    echo "Docker не найден — устанавливаю..."
    curl -fsSL https://get.docker.com | sh
    systemctl enable --now docker
fi
docker compose version >/dev/null 2>&1 || { echo "❌ Нужен docker compose v2"; exit 1; }
echo "✅ $(docker --version)"

echo "═══ 3/5 Сборка и запуск ═══"
docker compose up -d --build

echo "═══ 4/5 Миграции БД (alembic) ═══"
# Ждём готовности postgres (healthcheck уже есть, но подстрахуемся)
sleep 5
docker compose exec -T bot alembic upgrade head || \
    echo "⚠️  alembic не отработал (для свежей БД таблицы создаст init_db при старте бота)"

echo "═══ 5/5 Статус ═══"
docker compose ps
echo
echo "Логи бота:      docker compose logs -f bot"
echo "Логи webhook:   docker compose logs -f webhook"
echo "Остановить:     docker compose down"
echo
echo "🤖 Готово. Проверьте бота в Telegram командой /start"
