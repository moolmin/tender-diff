"""Deterministic, conservative representations of unverified extraction claims."""

import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Literal
from uuid import UUID

from app.extraction.models import (
    AmendmentProposal,
    CandidateStatus,
    ExtractionOutput,
    InformationCandidate,
    ProcurementCategory,
)

NORMALIZATION_VERSION = "procurement-values-v1"


class NormalizationStatus(StrEnum):
    NORMALIZED = "normalized"
    UNSUPPORTED = "unsupported"
    AMBIGUOUS = "ambiguous"
    INVALID = "invalid"
    ABSENT = "absent"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True)
class NormalizedValue:
    kind: Literal["date", "datetime", "money", "quantity", "percentage", "score", "duration"]
    value: date | datetime | Decimal
    operator: Literal["equal", "minimum", "maximum"] = "equal"
    unit: str | None = None
    currency: str | None = None
    timezone: str | None = None


@dataclass(frozen=True, slots=True)
class ValueNormalization:
    status: NormalizationStatus
    value: NormalizedValue | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class NormalizedCandidate:
    candidate: InformationCandidate
    value: ValueNormalization


@dataclass(frozen=True, slots=True)
class NormalizedProposal:
    proposal: AmendmentProposal
    previous: ValueNormalization
    proposed: ValueNormalization


@dataclass(frozen=True, slots=True)
class NormalizedExtraction:
    source_document_id: UUID
    source_sha256: str
    version: str
    document_kind: Literal["original", "amendment"]
    metadata: tuple[NormalizedCandidate, ...] = ()
    requirements: tuple[NormalizedCandidate, ...] = ()
    proposals: tuple[NormalizedProposal, ...] = ()
    instructions: tuple[NormalizedCandidate, ...] = ()


_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_AMOUNT = re.compile(rf"(?P<number>{_NUMBER})(?:\s+(?P<scale>thousand|million|billion))?", re.I)
_PREFIX = re.compile(
    r"(?:(?P<minimum>>=)|(?P<maximum><=))\s*"
    r"|(?:(?P<minimum_word>at least|minimum(?: of)?|no less than)"
    r"|(?P<maximum_word>at most|maximum(?: of)?|no more than))\s+",
    re.I,
)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DATETIME = re.compile(
    r"(?P<date>\d{4}-\d{2}-\d{2})[T ](?P<clock>\d{2}:\d{2}(?::\d{2})?)(?P<zone>Z|[+-]\d{2}:\d{2})?",
    re.I,
)
_MONEY = re.compile(
    rf"(?P<currency>USD|CAD|EUR|GBP|AUD)\s+(?P<amount>{_NUMBER}(?:\s+(?:thousand|million|billion))?)",
    re.I,
)
_UNIT = re.compile(
    r"(?P<amount>.+?)\s+(?P<unit>units?|items?|projects?|people|persons?|staff|days?|weeks?|months?|years?|hours?|minutes?|points?)",
    re.I,
)
_PERCENT = re.compile(r"(?P<amount>.+?)\s*(?:%|percent)", re.I)
_SCORE = re.compile(r"(?P<amount>.+?)/(?P<total>.+?)(?:\s+points?)?", re.I)
_SCALES = {None: 0, "thousand": 3, "million": 6, "billion": 9}
_DURATIONS = {"day", "week", "month", "year", "hour", "minute"}
_QUANTITIES = {"unit", "item", "project", "people", "person", "staff"}


def _number(raw: str) -> Decimal | None:
    match = _AMOUNT.fullmatch(raw.strip())
    if match is None:
        return None
    try:
        number = match["number"].replace(",", "")
        scale = _SCALES[match["scale"].lower() if match["scale"] else None]
        return Decimal(f"{number}e{scale}")
    except InvalidOperation:
        return None


def normalize_value(
    raw: str | None, *, category: ProcurementCategory, absent: bool = False
) -> ValueNormalization:
    if absent:
        return ValueNormalization(NormalizationStatus.ABSENT, reason="explicitly_absent")
    if raw is None:
        return ValueNormalization(NormalizationStatus.UNRESOLVED, reason="value_not_stated")

    text = raw.strip()
    if text.casefold() in {"not required", "none", "no requirement"}:
        return ValueNormalization(NormalizationStatus.ABSENT, reason="explicit_absence_in_value")
    if text.casefold() in {"unspecified", "not specified", "unknown"}:
        return ValueNormalization(NormalizationStatus.UNRESOLVED, reason="unresolved_value")
    prefix = _PREFIX.match(text)
    operator = "equal"
    if prefix:
        operator = "minimum" if prefix["minimum"] or prefix["minimum_word"] else "maximum"
        text = text[prefix.end() :]

    if _DATE.fullmatch(text):
        try:
            return ValueNormalization(
                NormalizationStatus.NORMALIZED,
                NormalizedValue("date", date.fromisoformat(text), operator),
            )
        except ValueError:
            return ValueNormalization(NormalizationStatus.INVALID, reason="invalid_date")
    match = _DATETIME.fullmatch(text)
    if match:
        try:
            value = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return ValueNormalization(
                NormalizationStatus.NORMALIZED,
                NormalizedValue("datetime", value, operator, timezone=match["zone"]),
            )
        except ValueError:
            return ValueNormalization(NormalizationStatus.INVALID, reason="invalid_datetime")

    match = _MONEY.fullmatch(text)
    if match:
        amount = _number(match["amount"])
        if amount is not None:
            return ValueNormalization(
                NormalizationStatus.NORMALIZED,
                NormalizedValue("money", amount, operator, currency=match["currency"].upper()),
            )
    if (
        category
        in {
            ProcurementCategory.FINANCIAL_REQUIREMENT,
            ProcurementCategory.INSURANCE_REQUIREMENT,
            ProcurementCategory.BONDING_REQUIREMENT,
        }
        and _number(text) is not None
    ):
        return ValueNormalization(NormalizationStatus.AMBIGUOUS, reason="currency_not_stated")

    match = _PERCENT.fullmatch(text)
    if match:
        amount = _number(match["amount"])
        if amount is not None and amount <= 100:
            return ValueNormalization(
                NormalizationStatus.NORMALIZED,
                NormalizedValue("percentage", amount, operator, unit="percent"),
            )
        return ValueNormalization(NormalizationStatus.INVALID, reason="invalid_percentage")
    match = _SCORE.fullmatch(text)
    # Prose such as "Manager/CEO" or "and/or" also contains a slash; only numeric
    # sides make a score, so anything else falls through to free-text handling.
    amount, total = (_number(match["amount"]), _number(match["total"])) if match else (None, None)
    if amount is not None and total is not None:
        if total > 0 and amount <= total:
            return ValueNormalization(
                NormalizationStatus.NORMALIZED,
                NormalizedValue("score", amount, operator, unit=f"of {total}"),
            )
        return ValueNormalization(NormalizationStatus.INVALID, reason="invalid_score")
    match = _UNIT.fullmatch(text)
    if match:
        amount = _number(match["amount"])
        unit = match["unit"].lower().removesuffix("s")
        if unit == "people":
            unit = "person"
        if amount is not None:
            kind = "duration" if unit in _DURATIONS else "score" if unit == "point" else "quantity"
            if kind == "quantity" and unit not in _QUANTITIES:
                return ValueNormalization(
                    NormalizationStatus.UNSUPPORTED, reason="unsupported_unit"
                )
            return ValueNormalization(
                NormalizationStatus.NORMALIZED,
                NormalizedValue(kind, amount, operator, unit=unit),
            )
        return ValueNormalization(NormalizationStatus.INVALID, reason="invalid_number")
    if _number(text) is not None:
        return ValueNormalization(NormalizationStatus.AMBIGUOUS, reason="unit_not_stated")
    if re.match(r"^(?:USD|CAD|EUR|GBP|AUD)\b", text, re.I):
        monetary_prefix = _MONEY.match(text)
        if monetary_prefix and not text[monetary_prefix.end() :].startswith((",", ".")):
            return ValueNormalization(
                NormalizationStatus.UNSUPPORTED, reason="text_not_safely_reducible"
            )
        return ValueNormalization(NormalizationStatus.INVALID, reason="invalid_monetary_amount")
    if category == ProcurementCategory.DATE and re.match(r"^\d{4}-", text):
        return ValueNormalization(NormalizationStatus.INVALID, reason="invalid_date")
    return ValueNormalization(NormalizationStatus.UNSUPPORTED, reason="text_not_safely_reducible")


def normalize_extraction(
    output: ExtractionOutput, *, source_document_id: UUID, source_sha256: str
) -> NormalizedExtraction:
    def candidate(item: InformationCandidate) -> NormalizedCandidate:
        if item.status == CandidateStatus.EXPLICITLY_ABSENT:
            value = normalize_value(None, category=item.category, absent=True)
        elif item.status != CandidateStatus.EXTRACTED:
            value = ValueNormalization(NormalizationStatus.UNRESOLVED, reason=item.status.value)
        else:
            value = normalize_value(item.extracted_value, category=item.category)
        return NormalizedCandidate(item, value)

    if output.document_kind == "original":
        return NormalizedExtraction(
            source_document_id,
            source_sha256,
            NORMALIZATION_VERSION,
            "original",
            metadata=tuple(map(candidate, output.metadata)),
            requirements=tuple(map(candidate, output.requirements)),
        )
    return NormalizedExtraction(
        source_document_id,
        source_sha256,
        NORMALIZATION_VERSION,
        "amendment",
        proposals=tuple(
            NormalizedProposal(
                item,
                normalize_value(item.previous_value, category=item.category),
                normalize_value(item.proposed_value, category=item.category),
            )
            for item in output.proposals
        ),
        instructions=tuple(map(candidate, output.instructions)),
    )
