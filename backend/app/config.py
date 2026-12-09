"""Application configuration, read from environment variables.

No secrets are stored in code. Copy `.env.example` to `.env` for local
overrides; every setting has a safe demo default.
"""
import os
from pathlib import Path

# Project root = two levels above backend/ (psx-riskguard/)
PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings:
    """Settings snapshot read once from the environment at import time."""

    def __init__(self) -> None:
        self.app_name: str = os.getenv("APP_NAME", "PSX RiskGuard")
        self.environment: str = os.getenv("APP_ENV", "development")
        self.database_url: str = os.getenv(
            "DATABASE_URL",
            f"sqlite:///{PROJECT_ROOT / 'data' / 'psx_riskguard.db'}",
        )
        # CORS origins for the frontend dev server, comma-separated.
        self.cors_origins: list[str] = os.getenv(
            "CORS_ORIGINS", "http://localhost:5173"
        ).split(",")


settings = Settings()
