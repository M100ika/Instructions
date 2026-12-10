from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)
    database_url: str
    app_env: Literal["development", "test", "production"] = "development"
    redis_url: str = "redis://redis:6379/0"
    public_origin: str = "https://ets.nu.edu.kz"
    cookie_secure: bool = True
    session_hours: int = 12
    # Duty schedules are entered and shown in this zone; the database stores UTC.
    duty_timezone: str = "Asia/Qyzylorda"
    # Emergency tasks call the on-duty employee automatically; unanswered calls escalate.
    duty_auto_call: bool = True
    duty_accept_minutes: int = Field(default=10, ge=1, le=120)
    # Uploaded documents live here (a volume outside the web root), backed up with the DB.
    files_dir: str = "/data/files"
    files_max_mb: int = Field(default=25, ge=1, le=200)

    @model_validator(mode="after")
    def production_transport(self):
        origin = urlsplit(self.public_origin)
        if self.app_env == "production" and (
            not self.cookie_secure
            or origin.scheme != "https"
            or not origin.hostname
            or origin.username
            or origin.password
            or origin.path not in {"", "/"}
            or origin.query
            or origin.fragment
        ):
            raise ValueError(
                "Production requires COOKIE_SECURE=true and an HTTPS PUBLIC_ORIGIN without a path"
            )
        return self


@lru_cache
def settings() -> Settings:
    return Settings()
