"""Deterministic JSON encoding for immutable ParsedDocument artifacts."""

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.parsing.models import ParsedDocument

SUPPORTED_ARTIFACT_SCHEMAS = frozenset({"2"})


class ArtifactError(ValueError):
    """A serialized parsing artifact is invalid or unsupported."""


class UnsupportedArtifactSchemaError(ArtifactError):
    """The artifact schema has no compatible parser model."""


@dataclass(frozen=True, slots=True)
class SerializedArtifact:
    content: bytes
    sha256: str


def serialize_parsed_document(document: ParsedDocument) -> SerializedArtifact:
    """Encode schema 2 as UTF-8 JSON with sorted keys and compact separators."""
    if document.metadata.artifact_schema_version not in SUPPORTED_ARTIFACT_SCHEMAS:
        raise UnsupportedArtifactSchemaError("Unsupported parsing artifact schema")
    try:
        content = json.dumps(
            document.model_dump(mode="json"),
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeError) as exc:
        raise ArtifactError("Could not serialize parsing artifact") from exc
    return SerializedArtifact(content=content, sha256=hashlib.sha256(content).hexdigest())


def deserialize_parsed_document(content: bytes) -> ParsedDocument:
    """Validate the schema marker before parsing content into current models."""
    try:
        value: Any = json.loads(
            content.decode("utf-8"),
            parse_constant=_reject_constant,
            parse_float=_parse_float,
        )
        version = value["metadata"]["artifact_schema_version"]
    except (UnicodeError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ArtifactError("Parsing artifact is malformed") from exc
    if not isinstance(version, str) or version not in SUPPORTED_ARTIFACT_SCHEMAS:
        raise UnsupportedArtifactSchemaError("Unsupported parsing artifact schema")
    try:
        return ParsedDocument.model_validate_json(content, strict=True)
    except ValidationError as exc:
        raise ArtifactError("Parsing artifact violates processing-model invariants") from exc


def _reject_constant(value: str) -> None:
    raise ValueError(f"Non-finite JSON number: {value}")


def _parse_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number
