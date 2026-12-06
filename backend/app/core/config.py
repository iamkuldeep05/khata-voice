from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ENV_FILE = BACKEND_DIR / ".env"


class Settings(BaseSettings):
    """Centralized application settings loaded from backend/.env."""

    model_config = SettingsConfigDict(
        env_file=str(ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Khata Voice"
    app_env: str = "development"
    debug: bool = True
    enable_dev_seed: bool = True
    default_store_id: str = "store_sharma_kirana"

    google_cloud_project: str = "khata-voice-516709"
    google_cloud_location: str = "asia-south1"
    google_genai_use_vertexai: bool = True

    gemini_live_model: str = "gemini-3.8-live"
    gemini_voice: str = "Aoede"

    firestore_database: str = "(default)"

    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    frontend_url: str = "http://localhost:3000"

    auth_secret_key: str = "dev-only-change-in-production-khata-voice"
    auth_token_ttl_seconds: int = 86400
    auth_owner_username: str = "owner"
    auth_owner_password: str = "owner123"
    auth_operator_username: str = "staff"
    auth_operator_password: str = "staff123"
    auth_judge_username: str | None = "judge"
    auth_judge_password: str | None = "judge123"
    auth_jstaff_username: str | None = "jstaff"
    auth_jstaff_password: str | None = "jstaff123"

    @property
    def cors_origins(self) -> list[str]:
        origins: set[str] = set()
        for raw in self.frontend_url.split(","):
            url = raw.strip().rstrip("/")
            if not url:
                continue
            origins.add(url)
            if "localhost" in url:
                origins.add(url.replace("localhost", "127.0.0.1"))
            elif "127.0.0.1" in url:
                origins.add(url.replace("127.0.0.1", "localhost"))
        return sorted(origins)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
