"""Runtime configuration, read from environment variables (12-factor)."""

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SENSORHUB_", extra="ignore")

    database_url: str = "postgresql+psycopg://sensorhub:sensorhub@localhost:5432/sensorhub"
    # No default on purpose: the service refuses to start without an admin token.
    admin_token: SecretStr
    log_level: str = "INFO"
    environment: str = "local"

    # Ingest limits
    max_event_bytes: int = 16 * 1024

    # Worker
    worker_poll_interval_seconds: float = 1.0
    worker_batch_size: int = 20
    worker_concurrency: int = 8
    worker_metrics_port: int = 9100
    worker_stats_interval_seconds: float = 10.0

    # Delivery
    delivery_timeout_seconds: float = 5.0
    delivery_max_attempts: int = Field(default=6, ge=1)
    delivery_backoff_base_seconds: float = 2.0
    delivery_backoff_max_seconds: float = 300.0
    delivery_lease_seconds: float = 60.0


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
