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

    def fingerprint(self) -> str:
        serialized = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(serialized.encode()).hexdigest()
