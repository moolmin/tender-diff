"""Small provider boundary for unverified procurement extraction candidates."""

import base64
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Protocol

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    BadRequestError,
    InternalServerError,
    OpenAI,
    PermissionDeniedError,
    RateLimitError,
)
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

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class ExtractionConfigurationError(ExtractionProviderError):
    def __init__(self, code: str):
        super().__init__(code)


class ExtractionRequestError(ExtractionProviderError):
    def __init__(self, code: str):
        super().__init__(code)


class ExtractionRefusalError(ExtractionProviderError):
    def __init__(self):
        super().__init__("model_refusal")


class ExtractionIncompleteError(ExtractionProviderError):
    def __init__(self):
        super().__init__("incomplete_response")


class ExtractionOutputError(ExtractionProviderError):
    def __init__(self):
        super().__init__("invalid_structured_output")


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
                raise ValueError("Unexpected fields for original extraction")
            return _OUTPUT_ADAPTER.validate_python(
                {
                    "document_kind": self.document_kind,
                    "metadata": tuple(_candidate_values(item) for item in self.metadata),
                    "requirements": tuple(_candidate_values(item) for item in self.requirements),
                }
            )
        if self.metadata or self.requirements:
            raise ValueError("Unexpected fields for amendment extraction")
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


class OpenAIExtractionProvider:
    def __init__(self, settings: LLMSettings, client: OpenAI | None = None):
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
            response = self._client.responses.parse(
                model=self._settings.model,
                instructions=request.instructions,
                input=[{"role": "user", "content": content}],
                text_format=_ProviderOutput,
                max_output_tokens=self._settings.max_output_tokens,
                store=False,
                tools=[],
            )
        except AuthenticationError:
            raise ExtractionProviderError("authentication_failed") from None
        except PermissionDeniedError:
            raise ExtractionProviderError("authorization_failed") from None
        except RateLimitError as exc:
            code = "quota_exhausted" if exc.code == "insufficient_quota" else "rate_limited"
            raise ExtractionProviderError(code) from None
        except BadRequestError:
            raise ExtractionRequestError("provider_rejected_request") from None
        except APITimeoutError:
            raise ExtractionProviderError("provider_timeout") from None
        except APIConnectionError:
            raise ExtractionProviderError("network_failure") from None
        except InternalServerError:
            raise ExtractionProviderError("provider_failure") from None
        except APIStatusError:
            raise ExtractionProviderError("provider_failure") from None
        except ValidationError:
            raise ExtractionOutputError() from None

        duration = time.monotonic() - started
        if response.status == "incomplete":
            raise ExtractionIncompleteError()
        if response.status != "completed":
            raise ExtractionProviderError("provider_failure")
        parsed = response.output_parsed
        if parsed is None:
            refusal = any(
                item.type == "message" and any(part.type == "refusal" for part in item.content)
                for item in response.output
            )
            if refusal:
                raise ExtractionRefusalError()
            raise ExtractionOutputError()
        try:
            output = parsed.to_contract()
        except (ValidationError, ValueError, AttributeError):
            raise ExtractionOutputError() from None
        usage = response.usage
        return ExtractionResult(
            output=output,
            metadata=ExtractionMetadata(
                provider="openai",
                requested_model=self._settings.model,
                actual_model=response.model,
                response_id=response.id,
                request_id=getattr(response, "_request_id", None),
                input_tokens=usage.input_tokens if usage else None,
                output_tokens=usage.output_tokens if usage else None,
                cached_input_tokens=(usage.input_tokens_details.cached_tokens if usage else None),
                reasoning_tokens=(usage.output_tokens_details.reasoning_tokens if usage else None),
                total_tokens=usage.total_tokens if usage else None,
                duration_seconds=duration,
                outcome="completed",
                request_timeout_seconds=self._settings.request_timeout_seconds,
                retry_limit=self._settings.retry_limit,
                max_output_tokens=self._settings.max_output_tokens,
                input_size_bytes=size,
                max_input_size_bytes=input_limit,
            ),
        )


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
]
