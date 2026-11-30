"""Bounded staging and structural validation for uploaded procurement PDFs."""

import tempfile
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import islice
from pathlib import PurePath
from typing import BinaryIO

import pdfplumber
from pdfminer.pdfdocument import PDFEncryptionError, PDFPasswordIncorrect
from pdfminer.pdfpage import PDFPage
from pdfplumber.utils.exceptions import PdfminerException

_CHUNK_SIZE = 64 * 1024
_SIGNATURE = b"%PDF-"
_MAX_FILENAME_LENGTH = 255


class DocumentValidationError(ValueError):
    """Base error for upload metadata and PDF validation failures."""


class EmptyDocumentError(DocumentValidationError):
    """The input stream contains no bytes."""


class UnsupportedDocumentTypeError(DocumentValidationError):
    """The filename does not identify a PDF document."""


class InvalidFilenameError(DocumentValidationError):
    """The supplied display filename is unsafe or invalid."""


class DocumentSizeLimitError(DocumentValidationError):
    """The input stream exceeds the configured byte limit."""


class InvalidPDFError(DocumentValidationError):
    """The bytes do not form a readable PDF structure."""


class EncryptedPDFError(DocumentValidationError):
    """The PDF contains encryption, including empty-password encryption."""


class UnsupportedPDFError(DocumentValidationError):
    """The PDF uses a detectable encryption or structure unsupported by pdfminer."""


class PDFPageLimitError(DocumentValidationError):
    """The PDF contains more pages than the configured limit."""


class DocumentStreamError(DocumentValidationError):
    """The source stream failed or returned data outside the binary stream contract."""


class DocumentStagingError(DocumentValidationError):
    """A temporary staging operation failed."""


@dataclass(frozen=True, slots=True)
class StagedPDF:
    stream: BinaryIO
    filename: str
    size_bytes: int
    page_count: int


def validate_filename(filename: str) -> None:
    if (
        not isinstance(filename, str)
        or not filename.strip()
        or len(filename) > _MAX_FILENAME_LENGTH
        or filename in {".", ".."}
        or "/" in filename
        or "\\" in filename
        or PurePath(filename).name != filename
        or any(unicodedata.category(character) == "Cc" for character in filename)
    ):
        raise InvalidFilenameError("Filename is invalid")
    if PurePath(filename).suffix.casefold() != ".pdf":
        raise UnsupportedDocumentTypeError("Only PDF documents are supported")


def _encrypted_error(error: Exception) -> DocumentValidationError | None:
    cause: BaseException | None = error
    while cause is not None:
        if isinstance(cause, PDFPasswordIncorrect):
            return EncryptedPDFError("Encrypted PDFs are not supported")
        if isinstance(cause, PDFEncryptionError):
            return UnsupportedPDFError("The PDF encryption method is unsupported")
        if isinstance(cause, PdfminerException) and cause.args:
            nested = cause.args[0]
            if isinstance(nested, BaseException):
                cause = nested
                continue
        cause = cause.__cause__
    return None


def _validate_pdf_structure(stream: BinaryIO, max_pages: int) -> int:
    document = None
    try:
        document = pdfplumber.open(stream, password="")
        if document.doc.encryption is not None:
            raise EncryptedPDFError("Encrypted PDFs are not supported")

        # pdfplumber's close() accesses .pages and fully enumerates the file.
        # Enumerate only max_pages + 1 here so oversized page trees stay bounded.
        page_count = sum(1 for _ in islice(PDFPage.create_pages(document.doc), max_pages + 1))
        if page_count == 0:
            raise InvalidPDFError("PDF contains no readable pages")
        if page_count > max_pages:
            raise PDFPageLimitError(f"PDF exceeds the {max_pages}-page limit")
        return page_count
    except DocumentValidationError:
        raise
    except Exception as exc:
        encryption_error = _encrypted_error(exc)
        if encryption_error is not None:
            raise encryption_error from exc
        raise InvalidPDFError("PDF structure is malformed or unsupported") from exc
    finally:
        if document is not None:
            # No pdfplumber Page objects were created; closing would enumerate every page.
            document.flush_cache()


@contextmanager
def stage_and_validate_pdf(
    source: BinaryIO,
    *,
    filename: str,
    max_file_size_bytes: int,
    max_pdf_pages: int,
    mime_type: str | None = None,
) -> Iterator[StagedPDF]:
    """Stage once, validate those exact bytes, and leave source ownership with its caller."""
    validate_filename(filename)
    if max_file_size_bytes <= 0 or max_pdf_pages <= 0:
        raise ValueError("Document validation limits must be positive")
    # MIME metadata is advisory; the signature and parser decide whether bytes are a PDF.
    _ = mime_type

    try:
        with tempfile.TemporaryFile(mode="w+b") as staged:
            size_bytes = 0
            while True:
                read_size = min(_CHUNK_SIZE, max_file_size_bytes - size_bytes + 1)
                try:
                    chunk = source.read(read_size)
                except Exception as exc:
                    raise DocumentStreamError("Could not read uploaded document") from exc
                if not isinstance(chunk, bytes):
                    raise DocumentStreamError("Document stream must return bytes")
                if not chunk:
                    break
                if size_bytes + len(chunk) > max_file_size_bytes:
                    raise DocumentSizeLimitError(
                        f"Document exceeds the {max_file_size_bytes}-byte limit"
                    )
                staged.write(chunk)
                size_bytes += len(chunk)

            if size_bytes == 0:
                raise EmptyDocumentError("Document is empty")
            staged.seek(0)
            if staged.read(len(_SIGNATURE)) != _SIGNATURE:
                raise InvalidPDFError("Document does not have a PDF signature")
            staged.seek(0)
            page_count = _validate_pdf_structure(staged, max_pdf_pages)
            staged.seek(0)
            yield StagedPDF(staged, filename, size_bytes, page_count)
    except DocumentValidationError:
        raise
    except OSError as exc:
        raise DocumentStagingError("Could not stage uploaded document") from exc
