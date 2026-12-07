import hashlib
import io
from contextlib import nullcontext
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from app.documents.config import DocumentStorageSettings
from app.documents.storage import LocalBlobStorage
from app.domain.models import DocumentKind, SourceDocument
from app.extraction.instructions import PROMPT_VERSION, prompt, prompt_fingerprint
from app.extraction.models import (
    AmendmentDocumentExtraction,
    AmendmentProposal,
    CandidateEvidenceReference,
    CandidateStatus,
    InformationCandidate,
    OriginalDocumentExtraction,
    ProcurementCategory,
)
from app.extraction.provider import (
    ExtractionOutputError,
    ExtractionProviderError,
    ExtractionRequest,
    ExtractionResult,
    FakeExtractionProvider,
    LLMSettings,
    OpenAIExtractionProvider,
    PdfExtractionInput,
    TextExtractionInput,
)
from app.extraction.service import (
    ExtractionServiceError,
    ProcurementExtractionService,
)


class RegisteredSourceRepository:
    source = None
    lookups = 0

    def __init__(self, _session):
        pass

    def get_by_id(self, _source_id):
        type(self).lookups += 1
        return type(self).source


class RecordingProvider:
    def __init__(self, output, error=None):
        self.delegate = FakeExtractionProvider(output)
        self.error = error
        self.request = None
        self.finished_at = None

    def extract(self, request: ExtractionRequest) -> ExtractionResult:
        self.request = request
        if self.error:
            self.finished_at = datetime.now(UTC)
            raise self.error
        return self.delegate.extract(request)


def make_document(storage, pdf_factory, kind=DocumentKind.ORIGINAL):
    content = pdf_factory(text="Evidence on physical page one")
    blob = storage.store(io.BytesIO(content), max_bytes=len(content))
    document = SourceDocument(
        tender_id=uuid4(),
        kind=kind,
        filename="registered-source.pdf",
        content_sha256=blob.sha256,
        amendment_order=1 if kind == DocumentKind.AMENDMENT else None,
    )
    RegisteredSourceRepository.source = document
    RegisteredSourceRepository.lookups = 0
    return document, content


def make_service(monkeypatch, storage, provider, *, strategy="native_pdf"):
    from app.extraction import service

    monkeypatch.setattr(service, "SourceDocumentRepository", RegisteredSourceRepository)
    monkeypatch.setattr(
        service,
        "ExtractionRunRepository",
        type(
            "RunRepository",
            (),
            {
                "__init__": lambda self, _session: None,
                "add": lambda self, _run: None,
            },
        ),
    )

    class SessionFactory:
        def __call__(self):
            return nullcontext(object())

        def begin(self):
            return nullcontext(object())

    return ProcurementExtractionService(
        SessionFactory(),
        storage,
        provider,
        DocumentStorageSettings(_env_file=None, root=storage.root),
        strategy=strategy,
    )


@pytest.mark.parametrize("kind", [DocumentKind.ORIGINAL, DocumentKind.AMENDMENT])
def test_extracts_registered_document_with_kind_specific_contract_and_provenance(
    monkeypatch, tmp_path, pdf_factory, kind
):
    storage = LocalBlobStorage(tmp_path)
    source, content = make_document(storage, pdf_factory, kind)
    provider = RecordingProvider(
        OriginalDocumentExtraction()
        if kind == DocumentKind.ORIGINAL
        else AmendmentDocumentExtraction()
    )
    result = make_service(monkeypatch, storage, provider).extract(source.id)

    assert isinstance(provider.request.input, PdfExtractionInput)
    assert provider.request.instructions == prompt("native_pdf")
    assert provider.request.input.content == content
    assert result.source_document == source
    assert result.output.document_kind == kind.value
    assert result.metadata.source_document_id == source.id
    assert result.metadata.source_sha256 == hashlib.sha256(content).hexdigest()
    assert result.metadata.strategy == "native_pdf"
    assert result.metadata.prompt_version == PROMPT_VERSION
    assert result.metadata.prompt_fingerprint == prompt_fingerprint("native_pdf")
    assert result.run.configuration["prompt_version"] == "procurement-extraction-v4"
    assert result.run.configuration["prompt_fingerprint"] == prompt_fingerprint("native_pdf")
    assert len(result.metadata.contract_fingerprint) == 64
    assert len(result.metadata.provider_schema_fingerprint) == 64
    assert result.metadata.provider_metadata.provider == "fake"
    assert result.metadata.provider_metadata.requested_model == "fake"
    assert result.metadata.provider_metadata.actual_model is None
    assert result.metadata.provider_metadata.outcome == "completed"
    assert result.metadata.input_fingerprint == source.content_sha256
    assert RegisteredSourceRepository.lookups == 1


def test_parsed_document_strategy_is_explicit_and_keeps_parser_provenance(
    monkeypatch, tmp_path, pdf_factory
):
    storage = LocalBlobStorage(tmp_path)
    source, _ = make_document(storage, pdf_factory)
    provider = RecordingProvider(OriginalDocumentExtraction())

    result = make_service(monkeypatch, storage, provider, strategy="parsed_document").extract(
        source.id
    )

    assert isinstance(provider.request.input, TextExtractionInput)
    assert '"source_sha256":"' + source.content_sha256 + '"' in provider.request.input.text
    assert result.metadata.strategy == "parsed_document"
    assert result.metadata.parser_metadata.configuration_fingerprint


def test_amendment_proposal_and_target_evidence_remain_candidates(
    monkeypatch, tmp_path, pdf_factory
):
    storage = LocalBlobStorage(tmp_path)
    source, _ = make_document(storage, pdf_factory, DocumentKind.AMENDMENT)
    proposal = AmendmentProposal(
        intent="clarify",
        category=ProcurementCategory.ELIGIBILITY,
        target_description="M1 experience requirement",
        proposed_value="Must have relevant experience.",
        issue="The answer clarifies how to meet the existing criterion.",
        evidence=(CandidateEvidenceReference(page_number=2, quote="The requirement remains."),),
    )
    provider = RecordingProvider(AmendmentDocumentExtraction(proposals=(proposal,)))

    result = make_service(monkeypatch, storage, provider).extract(source.id)

    assert result.output.proposals == (proposal,)
    assert result.output.proposals[0].evidence[0].page_number == 2
    assert result.normalization.proposals[0].proposal is result.output.proposals[0]
    assert result.normalization.proposals[0].previous.status == "unresolved"
    assert result.normalization.proposals[0].proposed.status == "unsupported"
    assert result.source_document.id == source.id
    assert not hasattr(result, "amendment_operations")


def test_preserves_absence_uncertainty_and_evidence_without_promoting_candidates(
    monkeypatch, tmp_path, pdf_factory
):
    storage = LocalBlobStorage(tmp_path)
    source, _ = make_document(storage, pdf_factory)
    output = OriginalDocumentExtraction(
        metadata=(
            InformationCandidate(
                category=ProcurementCategory.TENDER_METADATA,
                name="closing date",
                status=CandidateStatus.EXPLICITLY_ABSENT,
                evidence=(CandidateEvidenceReference(page_number=1, quote="No closing date"),),
            ),
        ),
        requirements=(
            InformationCandidate(
                category=ProcurementCategory.OTHER_REQUIREMENT,
                name="unclear work quantity",
                status=CandidateStatus.INSUFFICIENT_CONTEXT,
                issue="The source does not state a quantity.",
                evidence=(CandidateEvidenceReference(page_number=1, quote="Work as requested"),),
            ),
        ),
    )
    provider = RecordingProvider(output)

    result = make_service(monkeypatch, storage, provider).extract(source.id)

    assert result.output.metadata[0].status == CandidateStatus.EXPLICITLY_ABSENT
    assert result.output.metadata[0].evidence[0].quote == "No closing date"
    assert result.output.requirements[0].status == CandidateStatus.INSUFFICIENT_CONTEXT
    assert result.output.requirements[0].extracted_value is None
    assert result.output.requirements[0].issue == "The source does not state a quantity."
    assert result.normalization.source_document_id == source.id
    assert result.normalization.metadata[0].value.status == "absent"
    assert result.normalization.requirements[0].value.status == "unresolved"
    assert result.normalization.requirements[0].candidate is result.output.requirements[0]
    assert not hasattr(result, "tender_state")
    assert RegisteredSourceRepository.lookups == 1


def test_source_integrity_failure_is_reported_before_provider_call(
    monkeypatch, tmp_path, pdf_factory
):
    storage = LocalBlobStorage(tmp_path)
    source, _ = make_document(storage, pdf_factory)
    storage._path_for(source.content_sha256).write_bytes(b"altered")
    provider = RecordingProvider(OriginalDocumentExtraction())

    with pytest.raises(ExtractionServiceError) as exc:
        make_service(monkeypatch, storage, provider).extract(source.id)

    assert (exc.value.code, exc.value.stage) == ("source_integrity_failure", "source_storage")
    assert provider.request is None


def test_missing_source_blob_is_reported_separately(monkeypatch, tmp_path, pdf_factory):
    storage = LocalBlobStorage(tmp_path)
    source, content = make_document(storage, pdf_factory)
    storage._path_for(source.content_sha256).unlink()
    provider = RecordingProvider(OriginalDocumentExtraction())

    with pytest.raises(ExtractionServiceError, match="source_blob_missing") as exc:
        make_service(monkeypatch, storage, provider).extract(source.id)

    assert exc.value.stage == "source_storage"
    assert exc.value.metadata.source_sha256 == hashlib.sha256(content).hexdigest()
    assert provider.request is None


def test_unsupported_source_and_missing_registration_are_distinct(
    monkeypatch, tmp_path, pdf_factory
):
    storage = LocalBlobStorage(tmp_path)
    source, _ = make_document(storage, pdf_factory)
    invalid = b"not a pdf"
    blob = storage.store(io.BytesIO(invalid), max_bytes=len(invalid))
    RegisteredSourceRepository.source = source.model_copy(update={"content_sha256": blob.sha256})
    provider = RecordingProvider(OriginalDocumentExtraction())
    service = make_service(monkeypatch, storage, provider)

    with pytest.raises(ExtractionServiceError, match="unsupported_document_input"):
        service.extract(source.id)
    RegisteredSourceRepository.source = None
    with pytest.raises(ExtractionServiceError, match="source_document_not_found") as exc:
        service.extract(uuid4())
    assert exc.value.stage == "source_resolution"
    assert provider.request is None


def test_provider_configuration_and_execution_failures_keep_safe_metadata(
    monkeypatch, tmp_path, pdf_factory
):
    storage = LocalBlobStorage(tmp_path)
    source, _ = make_document(storage, pdf_factory)

    with pytest.raises(ExtractionServiceError, match="provider_not_configured") as config_error:
        make_service(monkeypatch, storage, None).extract(source.id)
    assert config_error.value.stage == "provider_configuration"

    completed = (
        FakeExtractionProvider(OriginalDocumentExtraction())
        .extract(ExtractionRequest(instructions="test", input=TextExtractionInput(text="test")))
        .metadata
    )
    provider = RecordingProvider(
        OriginalDocumentExtraction(),
        ExtractionProviderError("provider_timeout", metadata=completed),
    )
    with pytest.raises(ExtractionServiceError, match="provider_timeout") as provider_error:
        make_service(monkeypatch, storage, provider).extract(source.id)
    assert provider_error.value.stage == "provider_execution"
    assert provider_error.value.metadata.provider_metadata == completed
    assert provider.finished_at <= provider_error.value.metadata.finished_at
    assert provider_error.value.metadata.duration_seconds > 0

    provider = RecordingProvider(OriginalDocumentExtraction(), RuntimeError("private detail"))
    with pytest.raises(ExtractionServiceError, match="provider_failure") as unexpected_error:
        make_service(monkeypatch, storage, provider).extract(source.id)
    assert unexpected_error.value.stage == "provider_execution"
    assert unexpected_error.value.metadata.input_fingerprint == source.content_sha256
    assert unexpected_error.value.metadata.provider_metadata is None
    assert "private detail" not in str(unexpected_error.value)


def test_incomplete_provider_response_is_recorded_with_response_metadata(
    monkeypatch, tmp_path, pdf_factory
):
    storage = LocalBlobStorage(tmp_path)
    source, _ = make_document(storage, pdf_factory)
    client = Mock()
    client.responses.create.return_value = SimpleNamespace(
        status="incomplete",
        output=[
            SimpleNamespace(
                type="message",
                content=[SimpleNamespace(type="output_text", text='{"document_kind":')],
            )
        ],
        usage=SimpleNamespace(
            input_tokens=5,
            output_tokens=11,
            total_tokens=16,
            input_tokens_details=SimpleNamespace(cached_tokens=0),
            output_tokens_details=SimpleNamespace(reasoning_tokens=0),
        ),
        model="test-model",
        id="response-test",
        _request_id="request-test",
    )
    provider = OpenAIExtractionProvider(
        LLMSettings(_env_file=None, model="test-model", api_key="test-key"), client=client
    )

    with pytest.raises(ExtractionServiceError) as error:
        make_service(monkeypatch, storage, provider).extract(source.id)

    assert (error.value.code, error.value.stage) == (
        "incomplete_response",
        "provider_execution",
    )
    assert error.value.metadata.provider_metadata.output_tokens == 11
    assert error.value.run.failure == {
        "code": "incomplete_response",
        "stage": "provider_execution",
        "validation_errors": [],
    }
    assert error.value.run.configuration["provider_metadata"]["output_tokens"] == 11
    client.responses.create.assert_called_once()


def test_invalid_structured_output_keeps_provider_metadata_and_safe_diagnostics(
    monkeypatch, tmp_path, pdf_factory
):
    storage = LocalBlobStorage(tmp_path)
    source, _ = make_document(storage, pdf_factory)
    provider_metadata = (
        FakeExtractionProvider(OriginalDocumentExtraction())
        .extract(ExtractionRequest(instructions="test", input=TextExtractionInput(text="test")))
        .metadata
    )
    provider = RecordingProvider(
        OriginalDocumentExtraction(),
        ExtractionOutputError(
            "cross_field_validation",
            [{"code": "candidate_status_value_invariant", "path": ["metadata", 0]}],
            provider_metadata,
        ),
    )

    with pytest.raises(ExtractionServiceError, match="domain_contract_validation_failure") as exc:
        make_service(monkeypatch, storage, provider).extract(source.id)

    assert exc.value.metadata.provider_metadata == provider_metadata
    assert exc.value.validation_errors == [
        {"code": "candidate_status_value_invariant", "path": ["metadata", 0]}
    ]


def test_output_for_wrong_registered_document_kind_is_rejected(monkeypatch, tmp_path, pdf_factory):
    storage = LocalBlobStorage(tmp_path)
    source, _ = make_document(storage, pdf_factory, DocumentKind.ORIGINAL)
    provider = RecordingProvider(AmendmentDocumentExtraction())

    with pytest.raises(ExtractionServiceError, match="document_kind_mismatch") as exc:
        make_service(monkeypatch, storage, provider).extract(source.id)

    assert exc.value.stage == "domain_contract_validation"
    assert exc.value.metadata.provider_metadata.provider == "fake"
