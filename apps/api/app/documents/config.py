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
    max_file_size_bytes: int = Field(default=25 * 1024 * 1024, gt=0)
    max_pdf_pages: int = Field(default=300, gt=0)
    max_artifact_size_bytes: int = Field(default=512 * 1024 * 1024, gt=0)
