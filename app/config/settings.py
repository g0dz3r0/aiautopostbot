"""Application settings loaded from environment variables."""
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Telegram
    bot_token: str

    # Database
    database_url: str = "postgresql+asyncpg://bot:bot@postgres:5432/saas_bot"

    # Super Admin telegram IDs (comma-separated)
    super_admin_ids: str = ""

    # OpenAI
    openai_api_key: str = ""

    # Twitter API v2
    twitter_bearer_token: str = ""

    # Support
    support_username: str = "your_support_username"

    # CryptoBot
    cryptobot_token: str = ""
    cryptobot_api_url: str = "https://pay.crypt.bot/api"

    # Platform fee charged on every order (%)
    platform_fee_rate: float = 5.0

    # Pyrogram userbot (https://my.telegram.org)
    telegram_api_id: str = ""
    telegram_api_hash: str = ""

    # JWT secret — отдельный ключ, не bot_token
    jwt_secret: str = ""

    # Ключ шифрования чувствительных полей БД (userbot_session, groq_api_key).
    # Если пуст — выводится из bot_token. Рекомендуется задать явно в .env.
    encryption_key: str = ""

    @property
    def jwt_secret_key(self) -> str:
        """Возвращает JWT секрет. Если не задан — генерирует из bot_token + соль."""
        if self.jwt_secret:
            return self.jwt_secret
        import hashlib
        return hashlib.sha256(f"jwt:{self.bot_token}:v2".encode()).hexdigest()

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

    @property
    def super_admin_list(self) -> list[int]:
        if not self.super_admin_ids:
            return []
        return [int(x.strip()) for x in self.super_admin_ids.split(",") if x.strip()]


settings = Settings()  # type: ignore[call-arg]
