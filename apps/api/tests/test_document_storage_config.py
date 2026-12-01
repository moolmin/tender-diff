from pathlib import Path

import pytest

from app.documents.config import DocumentStorageSettings


def test_document_storage_root_defaults_outside_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DOCUMENT_STORAGE_ROOT", raising=False)
    settings = DocumentStorageSettings(_env_file=None)

    assert settings.root == Path.home() / ".local" / "share" / "tenderdiff"


def test_document_storage_root_can_be_configured_with_environment(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DOCUMENT_STORAGE_ROOT", str(tmp_path))

    assert DocumentStorageSettings(_env_file=None).root == tmp_path


def test_document_validation_limits_are_configurable_and_positive() -> None:
    settings = DocumentStorageSettings(
        _env_file=None,
        max_file_size_bytes=1024,
        max_pdf_pages=12,
    )

    assert settings.max_file_size_bytes == 1024
    assert settings.max_pdf_pages == 12
