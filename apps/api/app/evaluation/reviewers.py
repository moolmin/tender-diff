"""Deterministic, explicitly labelled review conditions for evaluation runs."""

from dataclasses import dataclass
from typing import Literal

from app.evaluation.datasets import SequenceCase, normalize_alias

POLICY_REVIEWER_VERSION = "policy-reviewer-v2"
ORACLE_REVIEWER_VERSION = "oracle-reviewer-v1"


@dataclass(frozen=True, slots=True)
class ReviewChoice:
    decision: Literal["accept", "defer"]
    rationale: str
    reviewer_version: str
    selected_target_id: str | None = None
    approved_addition_name: str | None = None

    def provenance(self, condition: str) -> dict:
        return {
            "condition": condition,
            "reviewer_version": self.reviewer_version,
            "rationale": self.rationale,
        }


def policy_original(policy_status: str, reason: str | None = None) -> ReviewChoice:
    accepted = (
        policy_status == "eligible_for_human_decision" and reason == "supported_unique_evidence"
    )
    return ReviewChoice(
        "accept" if accepted else "defer",
        "Acceptance policy permits review"
        if accepted
        else "Requires human judgment; simulated reviewer defers"
        if policy_status == "eligible_for_human_decision"
        else "Acceptance policy requires deferral",
        POLICY_REVIEWER_VERSION,
    )


def policy_proposal(
    *,
    status: str,
    source_match: str,
    semantic_status: str,
    semantic_rule_id: str | None,
    intent: str,
    target_description: str,
    candidate_target_ids: tuple[str, ...],
) -> ReviewChoice:
    common = (
        status == "resolved"
        and source_match == "unique"
        and semantic_status == "supported"
        and bool(semantic_rule_id)
    )
    if common and intent == "add" and target_description.strip():
        return ReviewChoice(
            "accept",
            "Unique supported addition",
            POLICY_REVIEWER_VERSION,
            approved_addition_name=target_description,
        )
    if common and intent in {"update", "remove"} and len(candidate_target_ids) == 1:
        return ReviewChoice(
            "accept",
            "Unique supported exact target",
            POLICY_REVIEWER_VERSION,
            selected_target_id=candidate_target_ids[0],
        )
    return ReviewChoice(
        "defer", "Proposal is not uniquely and semantically supported", POLICY_REVIEWER_VERSION
    )


def oracle_candidate(
    case: SequenceCase,
    *,
    name: str,
    value: str | None,
    document_id: str,
    intent: str | None = None,
    target_name: str | None = None,
) -> bool:
    """Compare one candidate with the annotated state or operation for its document."""
    from app.evaluation.scoring import _candidate_matches_key, _value

    key_name = normalize_alias(target_name or name)
    doc = next((item for item in case.documents if item.document_id == document_id), None)
    if doc is None:
        return False
    if intent is not None:
        for operation in case.expected_operations:
            if operation.document_id != document_id or operation.intent != intent:
                continue
            if not _candidate_matches_key(
                case, doc.order, target_name or name, operation.key, "key"
            ):
                continue
            aliases = {
                _value(alias)
                for item in case.expected_states[doc.order]
                if item.key == operation.key
                for alias in item.value_aliases
            }
            if intent == "remove" or _value(value) in {_value(operation.value), *aliases}:
                return True
        return False
    if doc.order >= len(case.expected_states):
        return False
    return any(
        key_name in {normalize_alias(alias) for alias in (item.key, *item.aliases)}
        and _value(value) in {_value(item.value), *(_value(v) for v in item.value_aliases)}
        for item in case.expected_states[doc.order]
    )


def oracle_target_id(
    case: SequenceCase,
    *,
    document_id: str,
    target_name: str,
    prior_state: dict,
    candidate_target_ids: tuple[str, ...],
    intent: str,
) -> str | None:
    doc = next((item for item in case.documents if item.document_id == document_id), None)
    if doc is None:
        return None
    operation = next(
        (
            item
            for item in case.expected_operations
            if item.document_id == document_id and item.intent == intent
        ),
        None,
    )
    if operation is None:
        return None
    target = next(
        (item for item in case.expected_states[doc.order - 1] if item.key == operation.key),
        None,
    )
    if target is None:
        return None
    aliases = {normalize_alias(alias) for alias in (target.key, *target.aliases)}
    if normalize_alias(target_name) not in aliases:
        return None
    eligible = [
        requirement["id"]
        for requirement in prior_state.get("requirements", [])
        if requirement["id"] in candidate_target_ids
        and normalize_alias(requirement["name"]) in aliases
    ]
    return eligible[0] if len(eligible) == 1 else None
