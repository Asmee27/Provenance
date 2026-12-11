from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application and database configuration loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=(str(BASE_DIR / ".env"), ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "ProjectPulse API"
    app_version: str = "0.1.0"
    environment: str = "development"
    debug: bool = False

    database_url: str | None = None
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "projectpulse"
    postgres_user: str | None = None
    postgres_password: str | None = None
    db_echo: bool = False

    max_report_size_bytes: int = 10 * 1024 * 1024

    llm_provider: str = "openai"
    llm_model: str = "gpt-4o-mini"
    llm_fallback_models: str = ""
    llm_api_key: str | None = None
    llm_base_url: str | None = None
    llm_timeout_seconds: float = 60.0
    llm_temperature: float = 0.0
    llm_max_tokens: int = 8192

    github_token: str | None = None
    github_api_base_url: str = "https://api.github.com"
    github_timeout_seconds: float = 30.0
    max_repo_size_bytes: int = 50 * 1024 * 1024
    max_repo_files: int = 5000
    max_analysis_file_bytes: int = 1 * 1024 * 1024
    repo_workspace_base_dir: str | None = None

    @property
    def sqlalchemy_database_url(self) -> str:
        """Return a SQLAlchemy URL configured for the psycopg (v3) driver."""
        if self.database_url:
            url = self.database_url.strip()
            if url.startswith("postgres://"):
                return "postgresql+psycopg://" + url.removeprefix("postgres://")
            if url.startswith("postgresql://"):
                return "postgresql+psycopg://" + url.removeprefix("postgresql://")
            return url

        url_obj = URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        )
        return url_obj.render_as_string(hide_password=False)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


settings = get_settings()
