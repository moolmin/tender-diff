"""Immutable, content-addressed local storage for original byte streams."""

import hashlib
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

_CHUNK_SIZE = 64 * 1024
_DIGEST_PATTERN = re.compile(r"^[0-9a-f]{64}$")


class BlobStorageError(Exception):
    """Base error for blob storage operations."""


class InvalidDigestError(BlobStorageError, ValueError):
    """A digest is not a lowercase SHA-256 hex string."""


class BlobSizeLimitError(BlobStorageError):
    """The input stream exceeds its caller-provided byte limit."""


class BlobStreamError(BlobStorageError):
    """The input stream failed or returned data outside the binary stream contract."""


class BlobNotFoundError(BlobStorageError, FileNotFoundError):
    """No blob exists for the requested digest."""


class BlobIntegrityError(BlobStorageError):
    """A blob at a content-addressed path does not match that digest."""


@dataclass(frozen=True, slots=True)
class BlobMetadata:
    sha256: str
    size_bytes: int
    storage_key: str


class LocalBlobStorage:
    """Store and open immutable blobs below an application-controlled root.

    The root and its parents must not be writable by untrusted users. Publication
    uses hard links, which must be supported by the local filesystem containing
    the root. Linking is atomic, but this implementation does not fsync data or
    directories and therefore does not promise durability across power loss.
    """

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self._staging = self.root / ".staging"

    @staticmethod
    def _validate_digest(digest: str) -> str:
        if not isinstance(digest, str) or not _DIGEST_PATTERN.fullmatch(digest):
            raise InvalidDigestError("Digest must be 64 lowercase hexadecimal characters")
        return digest

    @staticmethod
    def _storage_key(digest: str) -> str:
        return f"blobs/{digest[:2]}/{digest[2:4]}/{digest}"

    def _path_for(self, digest: str) -> Path:
        return self.root / self._storage_key(digest)

    def store(self, source: BinaryIO, *, max_bytes: int) -> BlobMetadata:
        """Stream bytes into storage without closing ``source``."""
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
            raise ValueError("max_bytes must be a positive integer")

        temporary_path: Path | None = None
        try:
            self._staging.mkdir(parents=True, exist_ok=True)
            descriptor, temporary_name = tempfile.mkstemp(prefix="blob-", dir=self._staging)
            temporary_path = Path(temporary_name)
            digest = hashlib.sha256()
            size_bytes = 0

            with os.fdopen(descriptor, "wb") as staged:
                while True:
                    # At the limit, read one extra byte to distinguish exact fit from overflow.
                    read_size = min(_CHUNK_SIZE, max_bytes - size_bytes + 1)
                    try:
                        chunk = source.read(read_size)
                    except Exception as exc:
                        raise BlobStreamError("Could not read input stream") from exc
                    if not isinstance(chunk, bytes):
                        raise BlobStreamError("Input stream must return bytes")
                    if not chunk:
                        break
                    if size_bytes + len(chunk) > max_bytes:
                        raise BlobSizeLimitError(f"Blob exceeds the {max_bytes}-byte limit")
                    staged.write(chunk)
                    digest.update(chunk)
                    size_bytes += len(chunk)

            hexdigest = digest.hexdigest()
            destination = self._path_for(hexdigest)
            destination.parent.mkdir(parents=True, exist_ok=True)
            try:
                # Same-filesystem link publishes the complete file atomically and never replaces.
                os.link(temporary_path, destination)
            except FileExistsError:
                self._verify_existing(destination, hexdigest)
                size_bytes = destination.stat().st_size
            return BlobMetadata(hexdigest, size_bytes, self._storage_key(hexdigest))
        except (BlobStorageError, ValueError):
            raise
        except OSError as exc:
            raise BlobStorageError("Blob storage filesystem operation failed") from exc
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError as exc:
                    # Surface cleanup failure on success; preserve the original failure otherwise.
                    if not sys.exc_info()[0]:
                        raise BlobStorageError("Could not remove staged blob") from exc

    @staticmethod
    def _verify_existing(path: Path, expected_digest: str) -> None:
        try:
            with path.open("rb") as existing:
                LocalBlobStorage._verify_content(existing, expected_digest)
        except OSError as exc:
            raise BlobIntegrityError("Existing content-addressed blob cannot be read") from exc

    @staticmethod
    def _verify_content(
        content: BinaryIO, expected_digest: str, *, max_bytes: int | None = None
    ) -> None:
        digest = hashlib.sha256()
        size = 0
        while chunk := content.read(_CHUNK_SIZE):
            size += len(chunk)
            if max_bytes is not None and size > max_bytes:
                raise BlobSizeLimitError(f"Blob exceeds the {max_bytes}-byte limit")
            digest.update(chunk)
        if digest.hexdigest() != expected_digest:
            raise BlobIntegrityError("Existing content-addressed blob failed SHA-256 verification")

    def open(self, digest: str, *, max_bytes: int | None = None) -> BinaryIO:
        """Open a stored blob by digest; the caller owns the returned file handle."""
        digest = self._validate_digest(digest)
        if max_bytes is not None and (
            isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0
        ):
            raise ValueError("max_bytes must be a positive integer")
        try:
            content = self._path_for(digest).open("rb")
        except FileNotFoundError as exc:
            raise BlobNotFoundError(f"No blob exists for digest {digest}") from exc
        except OSError as exc:
            raise BlobStorageError("Blob storage filesystem operation failed") from exc
        try:
            if max_bytes is not None and content.seek(0, os.SEEK_END) > max_bytes:
                raise BlobSizeLimitError(f"Blob exceeds the {max_bytes}-byte limit")
            content.seek(0)
            # Verify before returning the handle so callers never receive unverified bytes.
            self._verify_content(content, digest, max_bytes=max_bytes)
            content.seek(0)
            return content
        except (BlobIntegrityError, BlobSizeLimitError):
            content.close()
            raise
        except OSError as exc:
            content.close()
            raise BlobStorageError("Blob storage filesystem operation failed") from exc
        except BaseException:
            content.close()
            raise

    def read_verified(self, digest: str, *, max_bytes: int) -> bytes:
        """Return one bounded read only after verifying its content address."""
        digest = self._validate_digest(digest)
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
            raise ValueError("max_bytes must be a positive integer")
        try:
            with self._path_for(digest).open("rb") as content:
                data = content.read(max_bytes + 1)
        except FileNotFoundError as exc:
            raise BlobNotFoundError(f"No blob exists for digest {digest}") from exc
        except OSError as exc:
            raise BlobStorageError("Blob storage filesystem operation failed") from exc
        if len(data) > max_bytes:
            raise BlobSizeLimitError(f"Blob exceeds the {max_bytes}-byte limit")
        if hashlib.sha256(data).hexdigest() != digest:
            raise BlobIntegrityError("Blob failed SHA-256 verification")
        return data
