from datetime import date
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="CWP_", extra="ignore")
    mode: Literal["demo"] = "demo"
    database_url: str = "sqlite:///data/demo/archive.sqlite3"
    demo_day: date = date(2026, 1, 12)
    port: int = 8000
