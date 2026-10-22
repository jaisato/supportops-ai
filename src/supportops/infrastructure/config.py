from functools import lru_cache
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SUPPORTOPS_", env_file=".env", extra="ignore")

    environment: Literal["development", "test", "production"] = "development"
    database_url: str = "postgresql+psycopg://supportops_app:local@localhost:55439/supportops"
    admin_database_url: str = ""
    redis_url: str = "redis://localhost:56389/0"
    public_origin: str = "http://localhost:3010"
    provider: Literal["demo", "gemini"] = "demo"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    embedding_backend: Literal["hash", "sentence-transformers"] = "hash"
    embedding_model: str = "intfloat/multilingual-e5-small"
    reranker_model: str = ""
    model_input_usd_per_million: float = 0
    model_output_usd_per_million: float = 0
    session_hours: int = 8
    otlp_endpoint: str = ""
    otlp_headers: str = ""
    demo_password: str = ""
    webhook_url: str = "http://receiver:8001"
    webhook_secret: str = ""

    @model_validator(mode="after")
    def validate_config(self) -> "Settings":
        if self.provider == "gemini" and not self.gemini_api_key:
            raise ValueError("SUPPORTOPS_GEMINI_API_KEY es obligatoria para Gemini")
        if self.environment == "production" and not self.public_origin.startswith("https://"):
            raise ValueError("Producción requiere SUPPORTOPS_PUBLIC_ORIGIN con HTTPS")
        if self.session_hours < 1 or self.session_hours > 24:
            raise ValueError("Duración de sesión fuera de rango")
        if self.model_input_usd_per_million < 0 or self.model_output_usd_per_million < 0:
            raise ValueError("Precios negativos")
        return self


@lru_cache
def settings() -> Settings:
    return Settings()
