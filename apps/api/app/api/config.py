from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.documents.config import DocumentStorageSettings


class DocumentAPISettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DOCUMENT_API_",
        env_file=Path(__file__).resolve().parents[4] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    enabled: bool = False
    extraction_enabled: bool = False
    request_body_limit_bytes: int = Field(default=26 * 1024 * 1024, gt=0)
    multipart_overhead_bytes: int = Field(default=1024 * 1024, gt=0)
    artifact_limit_bytes: int = Field(default=64 * 1024 * 1024, gt=0)
    max_concurrent_operations: int = Field(default=1, ge=1, le=8)
    evaluation_datasets_root: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[2] / "evaluation",
        validation_alias="EVALUATION_DATASETS_ROOT",
    )

    @property
    def upload_body_limit_bytes(self) -> int:
        return min(
            self.request_body_limit_bytes,
            DocumentStorageSettings().max_file_size_bytes + self.multipart_overhead_bytes,
        )
