"""
app/core/config.py – centralised settings loaded from environment / .env
"""
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    # ── API keys ──────────────────────────────────────────────
    anthropic_api_key: str = Field(..., description="Anthropic API key")
    finnhub_api_key: str = Field(..., description="Finnhub free API key")
    fred_api_key: str = Field(..., description="FRED API key")

    # ── Redis ─────────────────────────────────────────────────
    redis_url: str = "redis://redis:6379/0"
    cache_ttl_prices: int = 60
    cache_ttl_news: int = 300
    cache_ttl_macro: int = 3600
    cache_ttl_analysis: int = 120

    # ── App ───────────────────────────────────────────────────
    log_level: str = "INFO"
    environment: str = "production"
    allowed_origins: str = "http://localhost:3000"

    @property
    def origins_list(self) -> list[str]:
        return [o.strip() for o in self.allowed_origins.split(",")]

    # ── Tickers ───────────────────────────────────────────────
    supported_tickers: list[str] = ["SPY", "QQQ", "NVDA", "TSLA", "META", "AAPL"]

    # ── Claude ────────────────────────────────────────────────
    claude_model: str = "claude-sonnet-4-20250514"
    claude_max_tokens: int = 1024


@lru_cache
def get_settings() -> Settings:
    return Settings()
