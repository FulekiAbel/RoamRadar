"""Configuration loader for RoamRadar using pydantic-settings."""

from typing import Optional
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # API credentials
    TRAVELPAYOUTS_TOKEN: Optional[str] = None
    SERPAPI_API_KEY: Optional[str] = None
    TELEGRAM_BOT_TOKEN: Optional[str] = None
    TELEGRAM_CHAT_ID: Optional[str] = None

    # Database & environment
    DATABASE_URL: str = "sqlite:///roamradar.db"
    ROAMRADAR_ENV: str = "development"
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    # Flight search & accuracy defaults
    DEFAULT_ORIGIN: str = "BUD"
    DEFAULT_CURRENCY: str = "EUR"
    DEFAULT_ADULTS: int = 1
    ENABLE_RYANAIR_DIRECT: bool = True
    DIRECT_FLIGHTS_ONLY: bool = True
    MAX_CACHE_AGE_DAYS: int = 2
    MAX_VERIFICATIONS_PER_SCAN: int = 5

    # Local automated scheduling
    SCHEDULER_ENABLED: bool = True
    SCAN_INTERVAL_MINUTES: int = 360
    SCAN_AUTO_VERIFY: bool = False

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
