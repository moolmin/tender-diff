"""Application-level document storage settings."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class DocumentStorageSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="",
        env_file=Path(__file__).resolve().parents[4] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    root: Path = Field(
        default_factory=lambda: Path.home() / ".local" / "share" / "tenderdiff",
        validation_alias="DOCUMENT_STORAGE_ROOT",
    )
