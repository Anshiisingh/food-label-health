"""Settings, read from environment variables or a .env file."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FOODLABEL_", env_file=".env", extra="ignore")

    database_url: str = "mysql+pymysql://foodlabel:foodlabel@localhost:3306/foodlabel?charset=utf8mb4"
    max_upload_mb: int = 12
    photos_at_once: int = 4  # further ones are told to come back, so that memory and CPU do not run out
    ocr_threads: int = 4
