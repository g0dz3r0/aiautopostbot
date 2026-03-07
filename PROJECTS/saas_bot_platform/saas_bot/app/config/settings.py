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

    # CryptoBot
    cryptobot_token: str = ""
    cryptobot_api_url: str = "https://pay.crypt.bot/api"

    # Platform fee charged on every order (%)
    platform_fee_rate: float = 5.0

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

    @property
    def super_admin_list(self) -> list[int]:
        if not self.super_admin_ids:
            return []
        return [int(x.strip()) for x in self.super_admin_ids.split(",") if x.strip()]


settings = Settings()  # type: ignore[call-arg]