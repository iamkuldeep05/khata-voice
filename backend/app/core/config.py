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
    whatsapp_webhook_url: str | None = None

    @property
    def cors_origins(self) -> list[str]:
        origins = {self.frontend_url.rstrip("/")}
        if "localhost" in self.frontend_url:
            origins.add(self.frontend_url.replace("localhost", "127.0.0.1").rstrip("/"))
        elif "127.0.0.1" in self.frontend_url:
            origins.add(self.frontend_url.replace("127.0.0.1", "localhost").rstrip("/"))
        return sorted(origins)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
