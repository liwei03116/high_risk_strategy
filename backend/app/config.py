from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    database_path: str = "data/alerts.db"
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    market_poll_seconds: int = Field(default=4, ge=3, le=5)
    impulse_change_threshold_pct: float = Field(default=5.0, gt=0)
    impulse_turnover_threshold_usdt: float = Field(default=500_000, gt=0)
    early_move_threshold_pct: float = Field(default=2.0, gt=0)
    early_turnover_threshold_usdt: float = Field(default=100_000, gt=0)
    early_volume_multiple: float = Field(default=3.0, gt=0)
    trend_move_threshold_pct: float = Field(default=0.5, gt=0)
    trend_turnover_threshold_usdt: float = Field(default=50_000, gt=0)
    trend_flow_dominance: float = Field(default=0.65, gt=0.5, le=1)
    trend_window_seconds: int = Field(default=15, ge=10, le=30)
    trend_alert_cooldown_minutes: int = Field(default=10, ge=1)
    extreme_range_threshold_pct: float = Field(default=35.0, gt=0)
    exit_trailing_drawdown_pct: float = Field(default=3.5, gt=0)
    exit_time_stop_minutes: int = Field(default=20, ge=15, le=30)
    exit_partial_profit_pct: float = Field(default=6.5, gt=0)
    exit_partial_fraction: float = Field(default=0.6, gt=0, le=1)
    oi_drop_threshold_pct: float = Field(default=5.0, gt=0)
    oi_poll_seconds: int = Field(default=30, ge=10)
    cors_origins: str = "http://localhost:5173"

    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")


settings = Settings()
