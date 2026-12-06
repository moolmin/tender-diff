"""Real-world evaluation artifact storage and quote permissions."""

from copy import deepcopy

_REAL_WORLD_PROVENANCE_KEYS = {
    "source_urls",
    "retrieved_at",
    "retrieval_method",
    "licence",
    "artifact_storage_permitted",
    "quote_redistribution_permitted",
}


def artifact_storage_permitted(case_provenance: dict) -> bool:
    return (
        isinstance(case_provenance, dict)
        and case_provenance.get("artifact_storage_permitted") is True
    )


def quote_redistribution_permitted(case_provenance: dict) -> bool:
    return (
        isinstance(case_provenance, dict)
        and case_provenance.get("quote_redistribution_permitted") is True
    )


def _case_records(artifact: dict) -> list[dict]:
    rows = artifact.get("dataset_provenance")
    if not isinstance(rows, list) and "dataset_provenance" not in artifact:
        rows = artifact.get("selected_cases", [])
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _case_documents(case: dict, *, fallback: bool) -> list[dict]:
    key = "source_documents" if fallback else "documents"
    documents = case.get(key)
    return (
        [doc for doc in documents if isinstance(doc, dict)] if isinstance(documents, list) else []
    )


def _resolve_record(artifact: dict, record: dict, cases: list[dict]) -> list[dict]:
    if artifact.get("mode") == "extraction":
        source_sha256 = record.get("source_sha256")
        if not isinstance(source_sha256, str):
            return []
        fallback = "dataset_provenance" not in artifact
        return [
            case
            for case in cases
            if any(
                document.get("source_sha256") == source_sha256
                for document in _case_documents(case, fallback=fallback)
            )
        ]
    if artifact.get("mode") == "end_to_end":
        return [case for case in cases if record.get("case_id") == case.get("case_id")]
    return []


def _provenance(case: dict) -> dict | None:
    value = case.get("provenance")
    return value if isinstance(value, dict) else None


def _redact_restricted_fields(value) -> bool:
    changed = False
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"quote", "target_quote", "table_context"} and isinstance(item, str):
                value[key] = "[redacted]"
                changed = True
            elif key == "raw_provider_output" and isinstance(item, str):
                value[key] = "[redacted]"
                changed = True
            else:
                changed = _redact_restricted_fields(item) or changed
    elif isinstance(value, list):
        for item in value:
            changed = _redact_restricted_fields(item) or changed
    return changed


def redact_expected_outputs(expected: dict, case) -> dict:
    """Return expected outputs with unlicensed real-world source quotes removed."""
    redacted = deepcopy(expected)
    cohort = case.get("cohort") if isinstance(case, dict) else getattr(case, "cohort", None)
    provenance = (
        case.get("provenance") if isinstance(case, dict) else getattr(case, "provenance", None)
    )
    if cohort == "real_world" and not quote_redistribution_permitted(provenance):
        if _redact_restricted_fields(redacted):
            redacted["redaction"] = {
                "quotes": "redacted",
                "reason": "quote_redistribution_not_permitted",
            }
    return redacted


def _restricted_reason(record: dict, candidates: list[dict]) -> str | None:
    previous = record.get("redaction")
    if isinstance(previous, dict) and previous.get("quotes") == "redacted":
        return previous.get("reason", "provenance_unresolved")
    if len(candidates) != 1:
        return "provenance_unresolved"
    case = candidates[0]
    provenance = _provenance(case)
    if provenance is None:
        return "provenance_unresolved"
    if case.get("cohort") == "real_world":
        return (
            None
            if quote_redistribution_permitted(provenance)
            else "quote_redistribution_not_permitted"
        )
    return None


def _sanitize_real_world_provenance(artifact: dict) -> None:
    for key in ("dataset_provenance", "selected_cases"):
        rows = artifact.get(key)
        for case in rows if isinstance(rows, list) else []:
            if isinstance(case, dict) and case.get("cohort") == "real_world":
                provenance = _provenance(case) or {}
                case["provenance"] = {
                    name: value
                    for name, value in provenance.items()
                    if name in _REAL_WORLD_PROVENANCE_KEYS
                }


def redact_unpermitted_quotes(artifact: dict) -> dict:
    redacted = deepcopy(artifact)
    cases = _case_records(redacted)
    restricted_reasons = []
    for record in redacted.get("records", []):
        candidates = _resolve_record(redacted, record, cases)
        reason = _restricted_reason(record, candidates)
        if reason is not None:
            _redact_restricted_fields(record)
            record["redaction"] = {"quotes": "redacted", "reason": reason}
            restricted_reasons.append(reason)
    _sanitize_real_world_provenance(redacted)
    previous = redacted.get("redaction")
    previous = previous if isinstance(previous, dict) else {}
    count = sum(
        isinstance(record.get("redaction"), dict)
        and record["redaction"].get("quotes") == "redacted"
        for record in redacted.get("records", [])
    )
    count = max(count, previous.get("redacted_record_count", 0))
    reasons = restricted_reasons or [
        record["redaction"]["reason"]
        for record in redacted.get("records", [])
        if isinstance(record.get("redaction"), dict)
        and record["redaction"].get("quotes") == "redacted"
    ]
    reason = (
        "provenance_unresolved"
        if "provenance_unresolved" in reasons
        else ("quote_redistribution_not_permitted" if reasons else None)
    )
    if count or previous.get("rescore_supported") is False:
        redacted["redaction"] = {
            "redacted_record_count": count,
            "rescore_supported": False,
            "reason": reason or previous.get("reason", "provenance_unresolved"),
        }
    else:
        redacted["redaction"] = {"redacted_record_count": 0, "rescore_supported": True}
    return redacted


def has_real_world_cases(artifact: dict) -> bool:
    return any(case.get("cohort") == "real_world" for case in _case_records(artifact))


def real_world_storage_permitted(artifact: dict) -> bool:
    cases = _case_records(artifact)
    if any(
        case.get("cohort") == "real_world"
        and not artifact_storage_permitted(_provenance(case) or {})
        for case in cases
    ):
        return False
    for record in artifact.get("records", []):
        candidates = _resolve_record(artifact, record, cases)
        if record.get("cohort") == "real_world" or any(
            case.get("cohort") == "real_world" for case in candidates
        ):
            if (
                len(candidates) != 1
                or candidates[0].get("cohort") != "real_world"
                or _provenance(candidates[0]) is None
            ):
                return False
    return True


def prepare_artifact_for_storage(artifact: dict) -> dict:
    if not real_world_storage_permitted(artifact):
        raise ValueError("real_world_storage_not_permitted")
    return redact_unpermitted_quotes(artifact)


def require_rescore_supported(artifact: dict) -> None:
    redaction = artifact.get("redaction")
    redaction = redaction if isinstance(redaction, dict) else {}
    if redaction.get("rescore_supported") is False or any(
        isinstance(record.get("redaction"), dict)
        and record["redaction"].get("quotes") == "redacted"
        for record in artifact.get("records", [])
    ):
        raise ValueError("rescore_unavailable_redacted_quotes")
