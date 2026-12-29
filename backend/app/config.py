from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JOBPILOT_", env_file=BACKEND_DIR / ".env", extra="ignore")

    env: Literal["development", "production"] = "development"
    database_url: str = f"sqlite:///{BACKEND_DIR / 'data' / 'jobpilot.db'}"
    allowed_origins: list[str] = ["http://localhost:3000"]
    session_hours: int = 12

    @property
    def is_production(self) -> bool:
        return self.env == "production"


settings = Settings()
