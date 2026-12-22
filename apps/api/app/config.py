from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

WEAK_SECRET_KEYS = ("change-me", "changeme", "secret")


def normalize_database_url(url: str | None) -> str | None:
    """Hosts hand out `postgres://...`; SQLAlchemy needs `postgresql://...`."""
    if url and url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    secret_key: str = "change-me"

    database_url: str = "postgresql://fundlens:fundlens_dev@localhost:5432/fundlens"
    redis_url: str = "redis://localhost:6379/0"

    # Websites allowed to call this API from a browser, comma separated.
    # "*" means any website, which is fine for development and a read-only public API.
    cors_origins: str = "*"

    enable_timescale: bool = False

    @field_validator("database_url")
    @classmethod
    def _fix_database_scheme(cls, value: str) -> str:
        return normalize_database_url(value) or value

    @model_validator(mode="after")
    def _refuse_unsafe_production_settings(self) -> "Settings":
        if self.app_env == "production" and self.secret_key.lower().startswith(WEAK_SECRET_KEYS):
            raise ValueError(
                "SECRET_KEY must be set to a long random value when APP_ENV=production."
            )
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


settings = Settings()
