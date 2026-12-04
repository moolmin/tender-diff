import hashlib
import io
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from app.documents.storage import (
    BlobIntegrityError,
    BlobNotFoundError,
    BlobSizeLimitError,
    BlobStorageError,
    BlobStreamError,
    InvalidDigestError,
    LocalBlobStorage,
)


def _blob_path(root: Path, digest: str) -> Path:
    return root / "blobs" / digest[:2] / digest[2:4] / digest


def _staged_files(root: Path) -> list[Path]:
    staging = root / ".staging"
    return list(staging.iterdir()) if staging.exists() else []


def test_store_preserves_bytes_hash_and_content_addressed_key(tmp_path: Path) -> None:
    content = b"\x00original PDF bytes\xff"
    storage = LocalBlobStorage(tmp_path)

    metadata = storage.store(io.BytesIO(content), max_bytes=len(content))

    assert metadata.sha256 == hashlib.sha256(content).hexdigest()
    assert metadata.size_bytes == len(content)
    expected_key = f"blobs/{metadata.sha256[:2]}/{metadata.sha256[2:4]}/{metadata.sha256}"
    assert metadata.storage_key == expected_key
    assert _blob_path(tmp_path, metadata.sha256).read_bytes() == content
    assert _staged_files(tmp_path) == []


def test_repeated_and_different_content_have_expected_identities(tmp_path: Path) -> None:
    storage = LocalBlobStorage(tmp_path)
    content = b"same bytes"

    first = storage.store(io.BytesIO(content), max_bytes=100)
    repeated = storage.store(io.BytesIO(content), max_bytes=100)
    different = storage.store(io.BytesIO(b"other bytes"), max_bytes=100)

    assert repeated == first
    assert different.sha256 != first.sha256
    assert different.storage_key != first.storage_key
    assert _staged_files(tmp_path) == []


def test_open_reads_blob_and_reports_missing_or_malformed_digests(tmp_path: Path) -> None:
    storage = LocalBlobStorage(tmp_path)
    metadata = storage.store(io.BytesIO(b"read me"), max_bytes=20)

    with storage.open(metadata.sha256) as stored:
        assert stored.read() == b"read me"
    with pytest.raises(BlobNotFoundError):
        storage.open("0" * 64)
    for digest in ("../" + "0" * 61, "A" * 64, "0" * 63, "0" * 65):
        with pytest.raises(InvalidDigestError):
            storage.open(digest)


def test_open_rejects_corrupted_content_before_exposing_it(tmp_path: Path) -> None:
    storage = LocalBlobStorage(tmp_path)
    metadata = storage.store(io.BytesIO(b"original bytes"), max_bytes=100)
    _blob_path(tmp_path, metadata.sha256).write_bytes(b"altered bytes")

    with pytest.raises(BlobIntegrityError):
        storage.open(metadata.sha256)


def test_read_verified_returns_hashed_bytes_and_closes_handle_on_every_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = LocalBlobStorage(tmp_path)
    content = b"verified PDF"
    digest = hashlib.sha256(content).hexdigest()
    storage.store(io.BytesIO(content), max_bytes=100)

    assert storage.read_verified(digest, max_bytes=100) == content
    assert hashlib.sha256(storage.read_verified(digest, max_bytes=100)).hexdigest() == digest

    oversized = LocalBlobStorage(tmp_path / "oversized")
    oversized_digest = hashlib.sha256(b"12345").hexdigest()
    oversized.store(io.BytesIO(b"12345"), max_bytes=10)
    with pytest.raises(BlobSizeLimitError):
        oversized.read_verified(oversized_digest, max_bytes=4)

    path = _blob_path(tmp_path, digest)
    path.write_bytes(b"different")
    with pytest.raises(BlobIntegrityError):
        storage.read_verified(digest, max_bytes=100)
    with pytest.raises(BlobNotFoundError):
        storage.read_verified("0" * 64, max_bytes=100)
    for invalid in ("../" + "0" * 61, "A" * 64, "0" * 63):
        with pytest.raises(InvalidDigestError):
            storage.read_verified(invalid, max_bytes=100)
    for invalid in (0, -1, True):
        with pytest.raises(ValueError, match="positive integer"):
            storage.read_verified(digest, max_bytes=invalid)

    opened = []
    real_open = Path.open

    class TrackingFile:
        def __init__(self, wrapped):
            self.wrapped = wrapped
            self.read_sizes = []

        def __enter__(self):
            opened.append(self)
            return self

        def read(self, size):
            self.read_sizes.append(size)
            return self.wrapped.read(size)

        def __exit__(self, *args):
            self.wrapped.close()

        @property
        def closed(self):
            return self.wrapped.closed

    monkeypatch.setattr(
        Path, "open", lambda path, *args, **kwargs: TrackingFile(real_open(path, *args, **kwargs))
    )
    with pytest.raises(BlobSizeLimitError):
        oversized.read_verified(oversized_digest, max_bytes=4)
    assert opened[-1].read_sizes == [5]
    assert opened[-1].closed
    with real_open(path, "wb") as stored:
        stored.write(content)
    assert storage.read_verified(digest, max_bytes=100) == content
    assert opened[-1].read_sizes == [101]
    assert opened[-1].closed
    with real_open(path, "wb") as stored:
        stored.write(b"different")
    with pytest.raises(BlobIntegrityError):
        storage.read_verified(digest, max_bytes=100)
    assert opened[-1].closed


def test_store_reads_in_bounded_chunks_and_leaves_stream_open(tmp_path: Path) -> None:
    class RecordingStream(io.BytesIO):
        requests: list[int]

        def __init__(self, content: bytes) -> None:
            super().__init__(content)
            self.requests = []

        def read(self, size: int = -1) -> bytes:
            self.requests.append(size)
            return super().read(size)

    content = b"x" * (150 * 1024)
    source = RecordingStream(content)
    metadata = LocalBlobStorage(tmp_path).store(source, max_bytes=len(content))

    assert metadata.size_bytes == len(content)
    assert max(source.requests) <= 64 * 1024
    assert len(source.requests) >= 4
    assert not source.closed


def test_store_accepts_exact_limit_and_rejects_oversize_without_publication(
    tmp_path: Path,
) -> None:
    storage = LocalBlobStorage(tmp_path)
    accepted = storage.store(io.BytesIO(b"1234"), max_bytes=4)

    assert accepted.size_bytes == 4
    with pytest.raises(BlobSizeLimitError):
        storage.store(io.BytesIO(b"12345"), max_bytes=4)
    assert not _blob_path(tmp_path, hashlib.sha256(b"12345").hexdigest()).exists()
    assert _staged_files(tmp_path) == []
    for invalid_limit in (0, -1, True):
        with pytest.raises(ValueError, match="positive integer"):
            storage.store(io.BytesIO(b"x"), max_bytes=invalid_limit)


def test_stream_failure_cleans_stage_and_does_not_publish_incomplete_blob(tmp_path: Path) -> None:
    class FailingStream:
        def __init__(self) -> None:
            self.calls = 0

        def read(self, size: int) -> bytes:
            self.calls += 1
            if self.calls == 1:
                return b"partial"
            raise OSError("source failed")

    with pytest.raises(BlobStreamError):
        LocalBlobStorage(tmp_path).store(FailingStream(), max_bytes=100)  # type: ignore[arg-type]

    assert _staged_files(tmp_path) == []
    assert not (tmp_path / "blobs").exists()


def test_corrupt_existing_destination_is_not_replaced(tmp_path: Path) -> None:
    content = b"original content"
    digest = hashlib.sha256(content).hexdigest()
    destination = _blob_path(tmp_path, digest)
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"corrupt existing content")

    with pytest.raises(BlobIntegrityError):
        LocalBlobStorage(tmp_path).store(io.BytesIO(content), max_bytes=100)

    assert destination.read_bytes() == b"corrupt existing content"
    assert _staged_files(tmp_path) == []


def test_concurrent_identical_writes_converge_on_one_blob(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.documents.storage as storage_module

    real_link = storage_module.os.link
    link_barrier = threading.Barrier(2)

    def synchronized_link(source: Path, destination: Path) -> None:
        link_barrier.wait(timeout=5)
        real_link(source, destination)

    monkeypatch.setattr(storage_module.os, "link", synchronized_link)
    storage = LocalBlobStorage(tmp_path)
    content = b"concurrent source bytes" * 10_000

    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [
            workers.submit(storage.store, io.BytesIO(content), max_bytes=len(content))
            for _ in range(2)
        ]
        results = [future.result(timeout=10) for future in futures]

    assert results[0] == results[1]
    assert _blob_path(tmp_path, results[0].sha256).read_bytes() == content
    assert _staged_files(tmp_path) == []


def test_publication_failure_does_not_fall_back_to_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.documents.storage as storage_module

    def unavailable_link(source: Path, destination: Path) -> None:
        raise OSError("hard links unavailable")

    monkeypatch.setattr(storage_module.os, "link", unavailable_link)
    content = b"must not be published"

    with pytest.raises(BlobStorageError, match="filesystem operation failed"):
        LocalBlobStorage(tmp_path).store(io.BytesIO(content), max_bytes=100)

    assert not _blob_path(tmp_path, hashlib.sha256(content).hexdigest()).exists()
    assert _staged_files(tmp_path) == []
