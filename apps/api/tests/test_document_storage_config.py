from pathlib import Path

from app.documents.config import DocumentStorageSettings


def test_document_storage_root_defaults_outside_repository() -> None:
    settings = DocumentStorageSettings(_env_file=None)

    assert settings.root == Path.home() / ".local" / "share" / "tenderdiff"


def test_document_storage_root_can_be_configured_with_environment(
    monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DOCUMENT_STORAGE_ROOT", str(tmp_path))

    assert DocumentStorageSettings(_env_file=None).root == tmp_path
