from datetime import date
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CWP_", extra="ignore")
    mode: Literal["demo"] = "demo"
    database_url: str = "sqlite:///data/demo/archive.sqlite3"
    demo_day: date = date(2026, 1, 12)
    ai_provider: Literal["openai", "ollama"] = "openai"
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    openai_model: str = "gpt-4.1-mini"
    ollama_model: str = ""
    review_model: str = ""
    reddit_client_id: str = ""
    reddit_client_secret: SecretStr | None = None
    reddit_contact: str = ""
