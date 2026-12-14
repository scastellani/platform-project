"""12-factor configuration: every setting comes from the environment (prefix LEDGER_).

Nothing secret has a default. In AWS the DB password is injected by ECS from the
RDS-managed Secrets Manager secret, so the app can be given either a full
LEDGER_DATABASE_URL (local dev) or the individual LEDGER_DB_* parts (ECS).
"""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LEDGER_", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"

    # Either a full URL...
    database_url: SecretStr | None = None
    # ...or parts (how ECS injects them from Secrets Manager).
    db_host: str | None = None
    db_port: int = 5432
    db_name: str = "ledger"
    db_user: str | None = None
    db_password: SecretStr | None = None

    # Pool sizing is deliberately small so exhaustion is reproducible (see runbook).
    db_pool_size: int = 5
    db_max_overflow: int = 5
    db_pool_timeout_seconds: float = 2.0
    db_statement_timeout_ms: int = 5000

    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "transfers"
    worker_metrics_port: int = 9000

    # Failure-injection knobs for drills. Never allowed in prod (validated below).
    chaos_enabled: bool = False
    saga_step_delay_seconds: float = 0.0

    @model_validator(mode="after")
    def _validate(self) -> "Settings":
        if self.env == "prod" and self.chaos_enabled:
            raise ValueError("LEDGER_CHAOS_ENABLED must not be set in prod")
        if self.database_url is None and not (self.db_host and self.db_user and self.db_password):
            raise ValueError(
                "Set LEDGER_DATABASE_URL, or LEDGER_DB_HOST + LEDGER_DB_USER + LEDGER_DB_PASSWORD"
            )
        return self

    @property
    def sqlalchemy_url(self) -> URL:
        if self.database_url is not None:
            return make_url(self.database_url.get_secret_value())
        assert self.db_password is not None  # noqa: S101 - guaranteed by validator
        return URL.create(
            "postgresql+psycopg",
            username=self.db_user,
            password=self.db_password.get_secret_value(),
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
