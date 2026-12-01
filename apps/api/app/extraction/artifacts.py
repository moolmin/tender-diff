"""Canonical encoding shared by extraction artifact writers and readers."""

import json


def canonical_artifact_bytes(artifact: dict) -> bytes:
    return json.dumps(
        artifact,
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
