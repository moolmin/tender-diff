"""Small provider boundary for unverified procurement extraction candidates."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    TypeAdapter,
    ValidationError,
    field_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.extraction.models import (
    AmendmentIntent,
    CandidateStatus,
    ExtractionOutput,
    ProcurementCategory,
)


class ExtractionProviderError(Exception):
    """Sanitized terminal provider failure with a stable category."""

    def __init__(
        self,
        code: str,
        *,
        stage: str | None = None,
        errors: list | None = None,
        metadata: ExtractionMetadata | None = None,
    ):
        self.code = code
        self.stage = stage or "provider_request"
        self.errors = errors or []
        self.metadata = metadata
        super().__init__(code)


class ExtractionConfigurationError(ExtractionProviderError):
    def __init__(self, code: str):
        super().__init__(code)


class ExtractionRequestError(ExtractionProviderError):
    def __init__(self, code: str):
        super().__init__(code)


class ExtractionRefusalError(ExtractionProviderError):
    def __init__(self, metadata: ExtractionMetadata | None = None):
        super().__init__("model_refusal", stage="response_parsing", metadata=metadata)


class ExtractionIncompleteError(ExtractionProviderError):
    def __init__(self, metadata: ExtractionMetadata | None = None):
        super().__init__("incomplete_response", stage="response_parsing", metadata=metadata)


class ExtractionOutputError(ExtractionProviderError):
    def __init__(
        self,
        stage: str,
        errors: list | None = None,
        metadata: ExtractionMetadata | None = None,
    ):
        super().__init__("invalid_structured_output", stage=stage, errors=errors, metadata=metadata)


class LLMSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LLM_",
        env_file=Path(__file__).resolve().parents[4] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    model: str | None = Field(default=None, min_length=1)
    api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("OPENAI_API_KEY", "api_key"),
        repr=False,
    )
    request_timeout_seconds: float = Field(default=120, gt=0, le=600)
    retry_limit: int = Field(default=0, ge=0, le=5)
    max_output_tokens: int = Field(default=8192, gt=0, le=32768)
    max_pdf_size_bytes: int = Field(default=25 * 1024 * 1024, gt=0, le=50_000_000)
    max_text_size_bytes: int = Field(default=10 * 1024 * 1024, gt=0, le=10_485_760)


class PdfExtractionInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["pdf"] = "pdf"
    filename: str = Field(min_length=1)
    content: bytes = Field(min_length=1, repr=False)

    @field_validator("filename")
    @classmethod
    def require_pdf_filename(cls, value: str) -> str:
        if not value.lower().endswith(".pdf"):
            raise ValueError("Native file input must be a PDF")
        return value


class TextExtractionInput(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["text"] = "text"
    text: str = Field(min_length=1, repr=False)


class ExtractionRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    instructions: str = Field(min_length=1)
    input: Annotated[PdfExtractionInput | TextExtractionInput, Field(discriminator="kind")]


@dataclass(frozen=True, slots=True)
class ExtractionMetadata:
    provider: str
    requested_model: str
    actual_model: str | None
    response_id: str | None
    request_id: str | None
    input_tokens: int | None
    output_tokens: int | None
    cached_input_tokens: int | None
    reasoning_tokens: int | None
    total_tokens: int | None
    duration_seconds: float
    outcome: str
    request_timeout_seconds: float
    retry_limit: int
    max_output_tokens: int
    input_size_bytes: int
    max_input_size_bytes: int


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    output: ExtractionOutput
    metadata: ExtractionMetadata


def openai_error_code(exc: Exception) -> tuple[str, str]:
    """Return the stable public code and stage for a terminal OpenAI SDK error."""
    from openai import (
        APIConnectionError,
        APIStatusError,
        APITimeoutError,
        AuthenticationError,
        BadRequestError,
        InternalServerError,
        PermissionDeniedError,
        RateLimitError,
    )

    if isinstance(exc, AuthenticationError):
        return "authentication_failed", "provider_request"
    if isinstance(exc, PermissionDeniedError):
        return "authorization_failed", "provider_request"
    if isinstance(exc, RateLimitError):
        return (
            "quota_exhausted" if exc.code == "insufficient_quota" else "rate_limited"
        ), "provider_request"
    if isinstance(exc, BadRequestError):
        return "provider_rejected_request", "provider_request"
    if isinstance(exc, APITimeoutError):
        return "provider_timeout", "provider_request"
    if isinstance(exc, APIConnectionError):
        return "network_failure", "provider_request"
    if isinstance(exc, (InternalServerError, APIStatusError)):
        return "provider_failure", "provider_request"
    return "provider_failure", "provider_request"


def openai_context_limit_error(exc: Exception) -> bool:
    """Recognize provider request rejections that explicitly report context overflow."""
    from openai import BadRequestError

    if not isinstance(exc, BadRequestError):
        return False
    message = str(getattr(exc, "body", None) or exc).casefold()
    return any(term in message for term in ("context length", "context_length", "maximum context"))


def openai_response_metadata(
    response: Any,
    *,
    requested_model: str,
    duration: float,
    request_timeout_seconds: float,
    retry_limit: int,
    max_output_tokens: int,
    input_size_bytes: int,
    max_input_size_bytes: int,
) -> dict:
    usage = response.usage
    return {
        "provider": "openai",
        "requested_model": requested_model,
        "actual_model": response.model,
        "response_id": response.id,
        "request_id": getattr(response, "_request_id", None),
        "input_tokens": usage.input_tokens if usage else None,
        "output_tokens": usage.output_tokens if usage else None,
        "cached_input_tokens": usage.input_tokens_details.cached_tokens if usage else None,
        "reasoning_tokens": usage.output_tokens_details.reasoning_tokens if usage else None,
        "total_tokens": usage.total_tokens if usage else None,
        "duration_seconds": duration,
        "outcome": "completed",
        "request_timeout_seconds": request_timeout_seconds,
        "retry_limit": retry_limit,
        "max_output_tokens": max_output_tokens,
        "input_size_bytes": input_size_bytes,
        "max_input_size_bytes": max_input_size_bytes,
    }


class ExtractionProvider(Protocol):
    def extract(self, request: ExtractionRequest) -> ExtractionResult: ...


class _ProviderEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page_number: int | None
    quote: str | None
    section_hint: str | None
    table_context: str | None


class _ProviderCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: ProcurementCategory
    name: str
    status: CandidateStatus
    extracted_value: str | None
    evidence: list[_ProviderEvidence]
    issue: str | None


class _ProviderProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: AmendmentIntent
    category: ProcurementCategory
    target_description: str | None
    section_hint: str | None
    target_quote: str | None
    previous_value: str | None
    proposed_value: str | None
    evidence: list[_ProviderEvidence]
    issue: str | None


class _ProviderOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_kind: Literal["original", "amendment"]
    metadata: list[_ProviderCandidate]
    requirements: list[_ProviderCandidate]
    proposals: list[_ProviderProposal]
    instructions: list[_ProviderCandidate]

    def to_contract(self) -> ExtractionOutput:
        if self.document_kind == "original":
            if self.proposals or self.instructions:
                raise ExtractionOutputError(
                    "cross_field_validation",
                    [{"code": "original_unexpected_amendment_fields", "path": []}],
                )
            return _OUTPUT_ADAPTER.validate_python(
                {
                    "document_kind": self.document_kind,
                    "metadata": tuple(_candidate_values(item) for item in self.metadata),
                    "requirements": tuple(_candidate_values(item) for item in self.requirements),
                }
            )
        if self.metadata or self.requirements:
            raise ExtractionOutputError(
                "cross_field_validation",
                [{"code": "amendment_unexpected_original_fields", "path": []}],
            )
        return _OUTPUT_ADAPTER.validate_python(
            {
                "document_kind": self.document_kind,
                "proposals": tuple(_proposal_values(item) for item in self.proposals),
                "instructions": tuple(_candidate_values(item) for item in self.instructions),
            }
        )


def _candidate_values(candidate: _ProviderCandidate) -> dict:
    values = candidate.model_dump(exclude={"evidence"})
    values["evidence"] = tuple(item.model_dump() for item in candidate.evidence)
    return values


def _proposal_values(proposal: _ProviderProposal) -> dict:
    values = proposal.model_dump(exclude={"evidence"})
    values["evidence"] = tuple(item.model_dump() for item in proposal.evidence)
    return values


_OUTPUT_ADAPTER = TypeAdapter(ExtractionOutput)


@cache
def provider_schema_fingerprint() -> str:
    from openai.lib._pydantic import to_strict_json_schema

    schema = json.dumps(
        to_strict_json_schema(_ProviderOutput),
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(schema.encode()).hexdigest()


def OpenAI(*args, **kwargs):
    """Load the SDK only when the live provider is constructed."""
    from openai import OpenAI as OpenAIClient

    return OpenAIClient(*args, **kwargs)


_SAFE_VALIDATION_CODES = {
    "Only extracted candidates have an extracted value": "candidate_status_value_invariant",
    "Uncertain candidates require an issue description": "candidate_uncertainty_requires_issue",
    "Addition proposals require a proposed value": "amendment_addition_requires_value",
    "Update proposals require a proposed value": "amendment_update_requires_value",
    "Removal proposals cannot have a proposed value": "amendment_removal_value_forbidden",
    "Clarification and unresolved proposals require an issue description": (
        "amendment_uncertainty_requires_issue"
    ),
    "Unresolved intent cannot assert previous or proposed values": (
        "unresolved_amendment_values_forbidden"
    ),
    "Evidence references require at least one source clue": "evidence_reference_requires_clue",
}
_SAFE_PATH_FIELDS = {
    "original",
    "amendment",
    "document_kind",
    "metadata",
    "requirements",
    "proposals",
    "instructions",
    "category",
    "name",
    "status",
    "extracted_value",
    "evidence",
    "issue",
    "page_number",
    "quote",
    "section_hint",
    "table_context",
    "intent",
    "target_description",
    "target_quote",
    "previous_value",
    "proposed_value",
}


def _safe_validation_errors(exc: ValidationError) -> list[dict]:
    return [
        {
            "code": _SAFE_VALIDATION_CODES.get(
                str(item.get("ctx", {}).get("error", "")), item["type"]
            ),
            "path": [
                part if isinstance(part, int) else part if part in _SAFE_PATH_FIELDS else "[key]"
                for part in item["loc"]
            ],
        }
        for item in exc.errors()
    ]


def openai_response_output(response: Any) -> tuple[list[str], bool]:
    output_texts = []
    refusal = False
    for item in response.output:
        if item.type != "message":
            continue
        for part in item.content:
            if part.type == "output_text":
                output_texts.append(part.text)
            elif part.type == "refusal":
                refusal = True
    return output_texts, refusal and not output_texts


class OpenAIExtractionProvider:
    def __init__(self, settings: LLMSettings, client: Any | None = None):
        if not settings.model:
            raise ExtractionConfigurationError("model_required")
        if settings.api_key is None or not settings.api_key.get_secret_value():
            raise ExtractionConfigurationError("api_key_required")
        self._settings = settings
        # SDK retries are the sole retry policy; request timeout is not a wall-clock deadline.
        self._client = (
            client
            if client is not None
            else OpenAI(
                api_key=settings.api_key.get_secret_value(),
                timeout=settings.request_timeout_seconds,
                max_retries=settings.retry_limit,
            )
        )

    def extract(self, request: ExtractionRequest) -> ExtractionResult:
        from openai import (
            APIConnectionError,
            APIStatusError,
            APITimeoutError,
            AuthenticationError,
            BadRequestError,
            InternalServerError,
            PermissionDeniedError,
            RateLimitError,
        )

        size = (
            len(request.input.content)
            if isinstance(request.input, PdfExtractionInput)
            else len(request.input.text.encode("utf-8"))
        )
        input_limit = (
            self._settings.max_pdf_size_bytes
            if isinstance(request.input, PdfExtractionInput)
            else self._settings.max_text_size_bytes
        )
        if size > input_limit:
            raise ExtractionRequestError("input_size_limit_exceeded")
        content: list[dict[str, str]]
        if isinstance(request.input, PdfExtractionInput):
            content = [
                {
                    "type": "input_file",
                    "filename": request.input.filename,
                    "file_data": "data:application/pdf;base64,"
                    + base64.b64encode(request.input.content).decode("ascii"),
                }
            ]
        else:
            content = [{"type": "input_text", "text": request.input.text}]
        started = time.monotonic()
        try:
            # Use create so response status is checked before structured parsing.
            from openai.lib._parsing._responses import type_to_text_format_param

            response = self._client.responses.create(
                model=self._settings.model,
                instructions=request.instructions,
                input=[{"role": "user", "content": content}],
                text={"format": type_to_text_format_param(_ProviderOutput)},
                max_output_tokens=self._settings.max_output_tokens,
                store=False,
                tools=[],
            )
        except (
            AuthenticationError,
            PermissionDeniedError,
            RateLimitError,
            BadRequestError,
            APITimeoutError,
            APIConnectionError,
            InternalServerError,
            APIStatusError,
        ) as exc:
            code, _ = openai_error_code(exc)
            if code == "provider_rejected_request":
                raise ExtractionRequestError(code) from None
            raise ExtractionProviderError(code) from None

        duration = time.monotonic() - started
        metadata = ExtractionMetadata(
            **openai_response_metadata(
                response,
                requested_model=self._settings.model,
                duration=duration,
                request_timeout_seconds=self._settings.request_timeout_seconds,
                retry_limit=self._settings.retry_limit,
                max_output_tokens=self._settings.max_output_tokens,
                input_size_bytes=size,
                max_input_size_bytes=input_limit,
            )
        )
        if response.status == "incomplete":
            raise ExtractionIncompleteError(metadata=metadata)
        if response.status != "completed":
            raise ExtractionProviderError("provider_failure", metadata=metadata)
        output_texts, refusal = openai_response_output(response)
        if refusal:
            raise ExtractionRefusalError(metadata=metadata)
        if not output_texts:
            raise ExtractionOutputError("response_parsing", metadata=metadata)
        try:
            parsed_outputs = [_ProviderOutput.model_validate_json(text) for text in output_texts]
        except ValidationError as exc:
            raise ExtractionOutputError(
                "schema_validation", _safe_validation_errors(exc), metadata=metadata
            ) from None
        parsed = parsed_outputs[0]
        try:
            output = parsed.to_contract()
        except ExtractionProviderError as exc:
            exc.metadata = metadata
            raise
        except ValidationError as exc:
            raise ExtractionOutputError(
                "cross_field_validation", _safe_validation_errors(exc), metadata=metadata
            ) from None
        except (ValueError, AttributeError):
            raise ExtractionOutputError(
                "cross_field_validation",
                [{"code": "contract_mapping_failure", "path": []}],
                metadata=metadata,
            ) from None
        return ExtractionResult(output=output, metadata=metadata)


class FakeExtractionProvider:
    def __init__(self, output: ExtractionOutput):
        self.output = _OUTPUT_ADAPTER.validate_python(output)

    def extract(self, request: ExtractionRequest) -> ExtractionResult:
        size = (
            len(request.input.content)
            if isinstance(request.input, PdfExtractionInput)
            else len(request.input.text.encode("utf-8"))
        )
        return ExtractionResult(
            output=self.output,
            metadata=ExtractionMetadata(
                provider="fake",
                requested_model="fake",
                actual_model=None,
                response_id=None,
                request_id=None,
                input_tokens=None,
                output_tokens=None,
                cached_input_tokens=None,
                reasoning_tokens=None,
                total_tokens=None,
                duration_seconds=0.0,
                outcome="completed",
                request_timeout_seconds=0,
                retry_limit=0,
                max_output_tokens=0,
                input_size_bytes=size,
                max_input_size_bytes=0,
            ),
        )


__all__ = [
    "ExtractionConfigurationError",
    "ExtractionIncompleteError",
    "ExtractionMetadata",
    "ExtractionOutputError",
    "ExtractionProvider",
    "ExtractionProviderError",
    "ExtractionRefusalError",
    "ExtractionRequest",
    "ExtractionRequestError",
    "ExtractionResult",
    "FakeExtractionProvider",
    "LLMSettings",
    "OpenAIExtractionProvider",
    "PdfExtractionInput",
    "TextExtractionInput",
    "provider_schema_fingerprint",
]
