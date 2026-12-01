import io

import pytest

from app.documents import validation
from app.documents.validation import (
    DocumentSizeLimitError,
    DocumentStreamError,
    EmptyDocumentError,
    EncryptedPDFError,
    InvalidFilenameError,
    InvalidPDFError,
    PDFPageLimitError,
    UnsupportedDocumentTypeError,
    stage_and_validate_pdf,
)


def _validate(
    source: io.BytesIO,
    *,
    filename: str = "source.pdf",
    max_bytes: int = 25 * 1024 * 1024,
    max_pages: int = 300,
    mime_type: str | None = None,
):
    return stage_and_validate_pdf(
        source,
        filename=filename,
        max_file_size_bytes=max_bytes,
        max_pdf_pages=max_pages,
        mime_type=mime_type,
    )


def test_valid_single_and_multi_page_pdf_and_uppercase_extension(pdf_factory) -> None:
    for content, filename, expected_pages in (
        (pdf_factory(), "source.pdf", 1),
        (pdf_factory(3), "source.PDF", 3),
    ):
        source = io.BytesIO(content)
        with _validate(source, filename=filename) as staged:
            assert staged.page_count == expected_pages
            assert staged.size_bytes == len(content)
            assert staged.stream.read() == content
        assert staged.stream.closed
        assert not source.closed


def test_empty_invalid_filename_and_extension_are_rejected(pdf_factory) -> None:
    with pytest.raises(EmptyDocumentError):
        with _validate(io.BytesIO(b"")):
            pass

    for filename in (
        "../source.pdf",
        "folder/source.pdf",
        "folder\\source.pdf",
        "bad\n.pdf",
        "x" * 256,
    ):
        with pytest.raises(InvalidFilenameError):
            with _validate(io.BytesIO(pdf_factory()), filename=filename):
                pass
    with pytest.raises(UnsupportedDocumentTypeError):
        with _validate(io.BytesIO(pdf_factory()), filename="source.pdf.exe"):
            pass


def test_signature_and_structural_pdf_validation(pdf_factory) -> None:
    with pytest.raises(InvalidPDFError, match="signature"):
        with _validate(io.BytesIO(b"not a pdf")):
            pass
    with pytest.raises(InvalidPDFError):
        with _validate(io.BytesIO(b"%PDF-1.7\nthis is malformed")):
            pass


def test_file_size_limit_uses_actual_bytes_and_accepts_exact_boundary(pdf_factory) -> None:
    content = pdf_factory()
    with _validate(io.BytesIO(content), max_bytes=len(content)) as staged:
        assert staged.size_bytes == len(content)
    with pytest.raises(DocumentSizeLimitError):
        with _validate(io.BytesIO(content), max_bytes=len(content) - 1):
            pass


def test_validation_reads_in_bounded_chunks(pdf_factory) -> None:
    class RecordingStream(io.BytesIO):
        requested_sizes: list[int]

        def __init__(self, content: bytes) -> None:
            super().__init__(content)
            self.requested_sizes = []

        def read(self, size: int = -1) -> bytes:
            self.requested_sizes.append(size)
            return super().read(size)

    content = pdf_factory() + b"x" * 140_000
    source = RecordingStream(content)
    with _validate(source, max_bytes=len(content)) as staged:
        assert staged.size_bytes == len(content)
        assert staged.stream.read() == content
    assert max(source.requested_sizes) <= 64 * 1024


def test_failed_validation_closes_staging_file(monkeypatch, pdf_factory) -> None:
    real_temporary_file = validation.tempfile.TemporaryFile
    staged_files = []

    def tracked_temporary_file(*args, **kwargs):
        staged = real_temporary_file(*args, **kwargs)
        staged_files.append(staged)
        return staged

    monkeypatch.setattr(validation.tempfile, "TemporaryFile", tracked_temporary_file)

    class FailingStream:
        def __init__(self) -> None:
            self.prefix = pdf_factory()
            self.did_read = False

        def read(self, size: int) -> bytes:
            if not self.did_read:
                self.did_read = True
                return self.prefix
            raise OSError("read failed")

    with pytest.raises(DocumentStreamError):
        with _validate(FailingStream()):
            pass
    assert len(staged_files) == 1
    assert staged_files[0].closed


def test_page_limit_accepts_boundary_and_rejects_first_page_over(pdf_factory) -> None:
    with _validate(io.BytesIO(pdf_factory(3)), max_pages=3) as staged:
        assert staged.page_count == 3
    with pytest.raises(PDFPageLimitError):
        with _validate(io.BytesIO(pdf_factory(4)), max_pages=3):
            pass


@pytest.mark.parametrize("password", ["", "secret"])
def test_encrypted_pdfs_are_rejected_even_with_empty_password(pdf_factory, password: str) -> None:
    with pytest.raises(EncryptedPDFError):
        with _validate(io.BytesIO(pdf_factory(password=password))):
            pass


def test_image_only_pdf_is_valid_and_mime_type_is_advisory(pdf_factory) -> None:
    content = pdf_factory(image_only=True)
    with _validate(io.BytesIO(content), mime_type="text/plain", filename="scan.PDF") as staged:
        assert staged.page_count == 1


def test_non_seekable_input_is_staged_and_caller_owned(pdf_factory) -> None:
    class NonSeekable:
        def __init__(self, content: bytes) -> None:
            self.source = io.BytesIO(content)
            self.closed = False

        def read(self, size: int) -> bytes:
            return self.source.read(size)

    source = NonSeekable(pdf_factory(2))
    with stage_and_validate_pdf(
        source, filename="stream.pdf", max_file_size_bytes=100_000, max_pdf_pages=10
    ) as staged:
        assert staged.page_count == 2
        assert staged.stream.read() == source.source.getvalue()
    assert not source.closed
    assert not source.source.closed


def test_source_read_failure_cleans_staging_and_preserves_input_ownership(pdf_factory) -> None:
    class FailingStream:
        def __init__(self, prefix: bytes) -> None:
            self.prefix = prefix
            self.failed = False
            self.closed = False

        def read(self, size: int) -> bytes:
            if not self.failed:
                self.failed = True
                return self.prefix
            raise OSError("source read failed")

    source = FailingStream(pdf_factory())
    with pytest.raises(DocumentStreamError):
        with stage_and_validate_pdf(
            source, filename="failure.pdf", max_file_size_bytes=100_000, max_pdf_pages=10
        ):
            pass
    assert not source.closed
