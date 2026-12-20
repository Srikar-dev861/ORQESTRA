from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The repo-root .env when running from a checkout. Inside the Docker image the file sits at
# /app/app/core/config.py, which has fewer parents, and Compose passes the settings as env vars.
_parents = Path(__file__).resolve().parents
_ENV = _parents[4] / ".env" if len(_parents) > 4 else Path("/nonexistent/.env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_ENV if _ENV.exists() else None, extra="ignore")

    database_url_migrator: str
    database_url_app: str
    database_url_platform: str
    database_url_lg: str
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str
    jwt_ttl_hours: int = 8
    secrets_keys: str
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    demo_receiver_url: str = "http://localhost:8000/demo/receiver"
    public_base_url: str = "http://localhost:8000"
    app_base_url: str = "http://localhost:5173"
    cors_origins: str = "http://localhost:5173"
    trusted_proxies: str = ""
    ip_rate_limit_per_min: int = 600
    trigger_max_body_bytes: int = 256 * 1024
    sync_wait_seconds: float = 25.0
    sync_max_waiters: int = 50
    ai_turns_per_min: int = 10
    checkpoint_retention_days: int = 7
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_starttls: bool = True
    mail_from: str = "ORQESTRA <no-reply@orqestra.local>"
    seed_platform_email: str = "admin@platform.local"
    seed_platform_password: str = "Admin123!"

    @field_validator("jwt_secret")
    @classmethod
    def _jwt_len(cls, v: str) -> str:
        if len(v) < 32:
            raise ValueError("JWT_SECRET must be at least 32 characters")
        return v

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def trusted_proxy_list(self) -> list[str]:
        return [o.strip() for o in self.trusted_proxies.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
