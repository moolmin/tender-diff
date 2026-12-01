"""Explicit settings that define canonical PDF text rendering."""

import hashlib
import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True, slots=True)
class ParsingConfig:
    x_tolerance: float = 3.0
    y_tolerance: float = 3.0
    use_text_flow: bool = False
    expand_ligatures: bool = False
    line_dir: str = "ttb"
    char_dir: str = "ltr"
    line_dir_render: str = "ttb"
    char_dir_render: str = "ltr"
    table_strategy: str = "lines"
    table_extraction_enabled: bool = True
    table_snap_tolerance: float = 3.0
    table_join_tolerance: float = 3.0
    table_intersection_tolerance: float = 3.0
    table_edge_min_length: float = 3.0
    table_min_words_vertical: int = 3
    table_min_words_horizontal: int = 1
    ocr_sparse_text_chars: int = 30
    ocr_large_image_coverage: float = 0.6
    ocr_mixed_image_coverage: float = 0.25

    def __post_init__(self) -> None:
        if self.table_strategy not in {"lines", "lines_strict", "text"}:
            raise ValueError("Unsupported table strategy")
        if self.ocr_sparse_text_chars < 0 or not (
            0 <= self.ocr_mixed_image_coverage <= self.ocr_large_image_coverage <= 1
        ):
            raise ValueError("Invalid OCR assessment thresholds")
        if (
            min(
                self.table_snap_tolerance,
                self.table_join_tolerance,
                self.table_intersection_tolerance,
                self.table_edge_min_length,
            )
            < 0
            or min(self.table_min_words_vertical, self.table_min_words_horizontal) < 1
        ):
            raise ValueError("Invalid table extraction settings")

    def fingerprint(self) -> str:
        return configuration_fingerprint(tuple(asdict(self).items()))


def configuration_fingerprint(
    configuration: tuple[tuple[str, str | int | float | bool], ...],
) -> str:
    values = dict(configuration)
    if len(values) != len(configuration):
        raise ValueError("Parser configuration keys must be unique")
    serialized = json.dumps(values, allow_nan=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
