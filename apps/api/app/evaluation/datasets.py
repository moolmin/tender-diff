"""Version 2 sequence evaluation dataset contracts and validation."""

import hashlib
import json
import unicodedata
from pathlib import Path
from typing import Literal

import pdfplumber
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from app.extraction.evaluation import evidence_quote_occurs
from app.extraction.models import ExtractionOutput

_OUTPUT = TypeAdapter(ExtractionOutput)


def normalize_alias(value: str) -> str:
    value = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    start, end = 0, len(value)
    while start < end and (
        value[start].isspace() or unicodedata.category(value[start]).startswith("P")
    ):
        start += 1
    while end > start and (
        value[end - 1].isspace() or unicodedata.category(value[end - 1]).startswith("P")
    ):
        end -= 1
    return value[start:end]


class FrozenModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StateEvidence(FrozenModel):
    document_id: str = Field(min_length=1)
    page_number: int = Field(ge=1)
    quote: str = Field(min_length=1)


class ExpectedStateItem(FrozenModel):
    key: str = Field(min_length=1)
    category: str = Field(min_length=1)
    aliases: tuple[str, ...] = ()
    value: str = Field(min_length=1)
    value_aliases: tuple[str, ...] = ()
    evidence: tuple[StateEvidence, ...]


class ExpectedOperation(FrozenModel):
    document_id: str = Field(min_length=1)
    intent: Literal["add", "update", "remove"]
    key: str = Field(min_length=1)
    value: str | None = None


class ExpectedIssue(FrozenModel):
    document_id: str = Field(min_length=1)
    kind: Literal["conflict", "ambiguity", "unsupported"]
    keys: tuple[str, ...]
    description: str = Field(min_length=1)


class Annotation(FrozenModel):
    status: Literal["synthetic_by_construction", "llm_draft", "human_reviewed"]
    coverage: Literal["full", "partial"]
    annotator: str | None = None
    reviewed_at: str | None = None
    notes: str


class SequenceDocument(FrozenModel):
    document_id: str = Field(min_length=1)
    kind: Literal["original", "amendment"]
    order: int = Field(ge=0)
    source_path: str = Field(min_length=1)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    page_count: int = Field(ge=1)
    expected_extraction: dict | None = None


class SequenceCase(FrozenModel):
    case_id: str = Field(min_length=1)
    case_version: str = Field(min_length=1)
    cohort: Literal["synthetic_regression", "synthetic_adversarial", "real_world"]
    split: Literal["development", "held_out"]
    scenario_tags: tuple[str, ...]
    provenance: dict
    annotation: Annotation
    documents: tuple[SequenceDocument, ...]
    expected_states: tuple[tuple[ExpectedStateItem, ...], ...]
    expected_operations: tuple[ExpectedOperation, ...]
    expected_issues: tuple[ExpectedIssue, ...]
    out_of_scope: tuple[dict, ...]


class SequenceDataset(FrozenModel):
    dataset_id: str = Field(min_length=1)
    dataset_version: str = Field(min_length=1)
    dataset_schema_version: Literal["2"]
    annotation_guidelines_version: str = Field(min_length=1)
    cases: tuple[SequenceCase, ...]


class DatasetError(ValueError):
    """Invalid dataset or source artifact."""


def extraction_record_documents(dataset: SequenceDataset):
    return {
        (f"{case.case_id}--{document.document_id}", document.source_path): (case, document)
        for case in dataset.cases
        for document in case.documents
    }


def _fail(message: str) -> None:
    raise DatasetError(message)


def _quoted_evidence(value):
    if isinstance(value, dict):
        if "page_number" in value and value.get("quote"):
            yield value["page_number"], value["quote"]
        for child in value.values():
            yield from _quoted_evidence(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from _quoted_evidence(child)


def load_sequence_dataset(path: Path) -> SequenceDataset:
    try:
        dataset = SequenceDataset.model_validate_json(path.read_text())
    except (OSError, ValidationError, ValueError) as exc:
        raise DatasetError(f"Invalid sequence dataset: {exc}") from exc
    if len({case.case_id for case in dataset.cases}) != len(dataset.cases):
        _fail("Duplicate case_id")
    root = path.parent.resolve()
    for case in dataset.cases:
        annotation = case.annotation
        if annotation.status == "human_reviewed" and not (
            annotation.annotator and annotation.reviewed_at
        ):
            _fail(f"human_reviewed annotation requires annotator and reviewed_at: {case.case_id}")
        if annotation.status != "human_reviewed" and annotation.reviewed_at is not None:
            _fail(f"reviewed_at requires human_reviewed: {case.case_id}")
        if case.cohort == "real_world" and annotation.status == "synthetic_by_construction":
            _fail(f"real_world cannot be synthetic_by_construction: {case.case_id}")
        if annotation.status == "synthetic_by_construction" and not case.cohort.startswith(
            "synthetic_"
        ):
            _fail(f"synthetic annotation requires synthetic cohort: {case.case_id}")
        if not case.documents or [d.order for d in case.documents] != list(
            range(len(case.documents))
        ):
            _fail(f"Document order must be contiguous from zero: {case.case_id}")
        if [d.kind for d in case.documents].count("original") != 1 or case.documents[
            0
        ].kind != "original":
            _fail(f"Exactly one original at order zero required: {case.case_id}")
        if len(case.expected_states) != len(case.documents):
            _fail(f"Expected state count must match documents: {case.case_id}")
        if annotation.coverage == "full" and any(
            document.expected_extraction is None for document in case.documents
        ):
            _fail(f"Full annotation requires expected_extraction: {case.case_id}")
        by_id = {d.document_id: d for d in case.documents}
        if len(by_id) != len(case.documents):
            _fail(f"Duplicate document_id: {case.case_id}")
        for document in case.documents:
            source = (root / document.source_path).resolve()
            if root not in source.parents or not source.is_file():
                _fail(f"Invalid source path: {case.case_id}/{document.document_id}")
            content = source.read_bytes()
            if hashlib.sha256(content).hexdigest() != document.sha256:
                _fail(f"Source sha256 mismatch: {case.case_id}/{document.document_id}")
            if content.startswith(b"%PDF-"):
                try:
                    with pdfplumber.open(source) as pdf:
                        if len(pdf.pages) != document.page_count:
                            _fail(f"PDF page_count mismatch: {case.case_id}/{document.document_id}")
                except DatasetError:
                    raise
                except Exception as exc:
                    raise DatasetError(
                        f"Invalid PDF: {case.case_id}/{document.document_id}"
                    ) from exc
            elif len(content.decode("utf-8").split("\f")) != document.page_count:
                _fail(f"Text page_count mismatch: {case.case_id}/{document.document_id}")
            if document.expected_extraction is not None:
                try:
                    output = _OUTPUT.validate_json(json.dumps(document.expected_extraction))
                except ValidationError as exc:
                    raise DatasetError(
                        f"Invalid expected_extraction: {case.case_id}/{document.document_id}"
                    ) from exc
                if output.document_kind != document.kind:
                    _fail(
                        f"Expected extraction kind mismatch: {case.case_id}/{document.document_id}"
                    )
                for page_number, quote in _quoted_evidence(document.expected_extraction):
                    if page_number > document.page_count:
                        _fail(
                            f"Evidence page outside source: {case.case_id}/{document.document_id}"
                        )
                    if source.suffix.lower() == ".pdf":
                        present = evidence_quote_occurs(source, page_number, quote)
                    else:
                        present = quote in source.read_text().split("\f")[page_number - 1]
                    if not present:
                        _fail(
                            "Evidence quote absent from source: "
                            f"{case.case_id}/{document.document_id}"
                        )
        for index, state in enumerate(case.expected_states):
            keys = [item.key for item in state]
            if len(keys) != len(set(keys)):
                _fail(f"Duplicate key in state {index}: {case.case_id}")
            aliases: dict[str, str] = {}
            for item in state:
                for alias in (item.key, *item.aliases):
                    normalized = normalize_alias(alias)
                    if normalized in aliases and aliases[normalized] != item.key:
                        _fail(f"Alias collision in state {index}: {case.case_id}")
                    aliases[normalized] = item.key
                for evidence in item.evidence:
                    doc = by_id.get(evidence.document_id)
                    if doc is None:
                        _fail(f"Unknown evidence document: {case.case_id}/{evidence.document_id}")
                    source = (root / doc.source_path).resolve()
                    if evidence.page_number > doc.page_count:
                        _fail(
                            f"Evidence page outside source: {case.case_id}/{evidence.document_id}"
                        )
                    if source.suffix.lower() == ".pdf":
                        present = evidence_quote_occurs(
                            source, evidence.page_number, evidence.quote
                        )
                    else:
                        pages = source.read_text().split("\f")
                        present = evidence.quote in pages[evidence.page_number - 1]
                    if not present:
                        _fail(
                            "Evidence quote absent from source: "
                            f"{case.case_id}/{evidence.document_id}"
                        )
        operations_by_doc: dict[str, list[ExpectedOperation]] = {}
        operation_keys: set[tuple[str, str]] = set()
        for operation in case.expected_operations:
            doc = by_id.get(operation.document_id)
            if doc is None or doc.kind != "amendment":
                _fail(
                    "Operations require amendment documents: "
                    f"{case.case_id}/{operation.document_id}"
                )
            operation_key = (operation.document_id, operation.key)
            if operation_key in operation_keys:
                _fail(
                    "Duplicate operation for document/key: "
                    f"{case.case_id}/{operation.document_id}/{operation.key}"
                )
            operation_keys.add(operation_key)
            if operation.intent == "remove" and operation.value is not None:
                _fail(
                    "Remove operation value must be null: "
                    f"{case.case_id}/{operation.document_id}/{operation.key}"
                )
            operations_by_doc.setdefault(operation.document_id, []).append(operation)
        for issue in case.expected_issues:
            doc = by_id.get(issue.document_id)
            if doc is None:
                _fail(f"Unknown issue document: {case.case_id}/{issue.document_id}")
            if doc.order == 0:
                _fail(f"Issue keys must exist in prior state: {case.case_id}/{issue.document_id}")
            prior_keys = {item.key for item in case.expected_states[doc.order - 1]}
            if any(key not in prior_keys for key in issue.keys):
                _fail(f"Issue keys must exist in prior state: {case.case_id}/{issue.document_id}")
        for index in range(1, len(case.documents)):
            before = {item.key: item for item in case.expected_states[index - 1]}
            after = {item.key: item for item in case.expected_states[index]}
            doc_id = case.documents[index].document_id
            operations = operations_by_doc.get(doc_id, [])
            targeted = {op.key for op in operations}
            disputed = {
                key
                for issue in case.expected_issues
                if issue.document_id == doc_id
                for key in issue.keys
            }
            for op in operations:
                prior, current = before.get(op.key), after.get(op.key)
                valid = (
                    op.intent == "add"
                    and prior is None
                    and current is not None
                    and current.value == op.value
                    or op.intent == "update"
                    and prior is not None
                    and current is not None
                    and current.value == op.value
                    and current.value != prior.value
                    or op.intent == "remove"
                    and prior is not None
                    and current is None
                )
                if not valid:
                    _fail(f"Operation/state inconsistency: {case.case_id}/{doc_id}/{op.key}")
                if op.key in disputed:
                    _fail(f"Issue key changed without resolution: {case.case_id}/{doc_id}/{op.key}")
            for key in before.keys() | after.keys():
                if key not in targeted and (
                    key not in before or key not in after or before[key].value != after[key].value
                ):
                    _fail(f"Unchanged key differs without operation: {case.case_id}/{doc_id}/{key}")
    return dataset


def dataset_fingerprint(dataset: SequenceDataset) -> str:
    canonical = json.dumps(
        dataset.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def derive_unaffected_keys(case: SequenceCase, index: int) -> set[str]:
    if index <= 0 or index >= len(case.expected_states):
        return set()
    before = {item.key: item for item in case.expected_states[index - 1]}
    after = {item.key: item for item in case.expected_states[index]}
    excluded = {
        op.key
        for op in case.expected_operations
        if op.document_id == case.documents[index].document_id
    }
    excluded |= {
        key
        for issue in case.expected_issues
        if issue.document_id == case.documents[index].document_id
        for key in issue.keys
    }
    return {
        key
        for key in before.keys() & after.keys()
        if before[key].value == after[key].value and key not in excluded
    }


def provider_input_view(case: SequenceCase, dataset_dir: Path) -> list[dict]:
    result = []
    root = dataset_dir.resolve()
    for doc in case.documents:
        path = (root / doc.source_path).resolve()
        if root not in path.parents:
            _fail(f"Invalid source path: {case.case_id}/{doc.document_id}")
        result.append(
            {
                "document_id": doc.document_id,
                "kind": doc.kind,
                "order": doc.order,
                "filename": path.name,
                "bytes": path.read_bytes(),
            }
        )
    return result
