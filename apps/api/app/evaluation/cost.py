"""Explicit pricing-file validation and deterministic token cost estimates."""

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class _ModelPrice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    input_per_million: float = Field(ge=0)
    cached_input_per_million: float | None = Field(default=None, ge=0)
    output_per_million: float = Field(ge=0)


class _Pricing(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    source: str = Field(min_length=1)
    retrieved_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    currency: str = Field(min_length=1)
    models: dict[str, _ModelPrice]


def validate_pricing(pricing: dict | None) -> dict | None:
    if pricing is None:
        return None
    try:
        return _Pricing.model_validate(pricing).model_dump(mode="json")
    except ValidationError as exc:
        raise ValueError("invalid_pricing_file") from exc


def estimate_cost(records: list[dict], pricing: dict | None) -> dict:
    pricing = validate_pricing(pricing)
    currency = pricing["currency"] if pricing else None
    basis = (
        {"source": pricing["source"], "retrieved_at": pricing["retrieved_at"]} if pricing else None
    )
    if pricing is None:
        return {"value": None, "currency": None, "basis": None, "unknown_reason": "pricing_missing"}
    total = 0.0
    for record in records:
        model_id = record.get("returned_model") or record.get("requested_model")
        model = pricing["models"].get(model_id)
        if model is None:
            reason = "model_pricing_missing" if model_id else "model_unknown"
            return {"value": None, "currency": currency, "basis": basis, "unknown_reason": reason}
        input_tokens = record.get("input_tokens")
        output_tokens = record.get("output_tokens")
        cached_tokens = record.get("cached_input_tokens")
        if input_tokens is None or output_tokens is None:
            return {
                "value": None,
                "currency": currency,
                "basis": basis,
                "unknown_reason": "usage_unknown",
            }
        if cached_tokens is None:
            return {
                "value": None,
                "currency": currency,
                "basis": basis,
                "unknown_reason": "cached_usage_unknown",
            }
        if cached_tokens and model["cached_input_per_million"] is None:
            return {
                "value": None,
                "currency": currency,
                "basis": basis,
                "unknown_reason": "cached_input_price_missing",
            }
        if cached_tokens > input_tokens:
            return {
                "value": None,
                "currency": currency,
                "basis": basis,
                "unknown_reason": "invalid_cached_usage",
            }
        uncached = input_tokens - cached_tokens
        total += uncached * model["input_per_million"] / 1_000_000
        total += output_tokens * model["output_per_million"] / 1_000_000
        if cached_tokens:
            total += cached_tokens * model["cached_input_per_million"] / 1_000_000
    return {"value": total, "currency": currency, "basis": basis, "unknown_reason": None}
