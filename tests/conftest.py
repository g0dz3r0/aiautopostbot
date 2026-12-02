"""Общая конфигурация тестов — задаёт env ДО импорта app.config.settings."""
import os
import sys

# Тестовые значения, чтобы Settings() не падал без .env (например, в CI)
os.environ.setdefault("BOT_TOKEN", "123456789:TEST-TOKEN-FOR-UNIT-TESTS")
os.environ.setdefault("SUPER_ADMIN_IDS", "111, 222")
os.environ.setdefault("ENCRYPTION_KEY", "unit-test-encryption-key")
os.environ.setdefault("JWT_SECRET", "unit-test-jwt-secret")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
