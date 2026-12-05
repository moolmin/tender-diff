"""Dev-only deterministic synthetic lifecycle fixture for TenderDiff 8.8 (fictional data).

Two setup-only operations; everything else is meant to be driven through the UI:

  pdfs <dir>                  write the synthetic source PDFs (original, amendment-1, amendment-2)
  extract <document_id> <key> record an extraction run for an already registered document through
                              the real ProcurementExtractionService with
                              FakeExtractionProvider (no LLM call)

Run from apps/api with the dev .env loaded (DB_* and DOCUMENT_STORAGE_ROOT), e.g.
  cd apps/api && set -a && . ../../.env && set +a &&
    uv run --locked python scripts/lifecycle_fixture.py pdfs /tmp/x

This dev-only script imports make_pdf from tests/conftest.py by adding tests to sys.path and relies
on running from apps/api to import the application. It is not application code and is not exposed
through a product API.
"""

import json
import sys
from pathlib import Path
from uuid import UUID

# Dev-only: run from apps/api so both application and test imports resolve.
sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path.cwd() / "tests"))

from conftest import make_pdf  # noqa: E402

from app.api.router import _storage  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.documents.config import DocumentStorageSettings  # noqa: E402
from app.extraction.models import (  # noqa: E402
    AmendmentDocumentExtraction,
    OriginalDocumentExtraction,
)
from app.extraction.provider import FakeExtractionProvider  # noqa: E402
from app.extraction.service import ProcurementExtractionService  # noqa: E402

PAGES = {
    "original": (
        "FICTIONAL TENDER WM-2027 Water meter supply. Submission deadline: 2027-04-30. "
        "Bid security of EUR 15,000.00 is required. Minimum supply quantity: 500 units. "
        "Liquidated damages apply. Liquidated damages apply.",
        "Delivery period: 90 days. Warranty: 24 months.",
    ),
    "amendment-1": (
        "FICTIONAL AMENDMENT 1 TO WM-2027. Minimum supply quantity is now 600 units. "
        "A site visit is mandatory for all bidders.",
    ),
    "amendment-2": (
        "FICTIONAL AMENDMENT 2 TO WM-2027. Bid security is now EUR 12,500.00. "
        "The warranty requirement is deleted.",
    ),
}


def _cand(category, name, value, page, quote):
    return {
        "category": category,
        "name": name,
        "status": "extracted",
        "extracted_value": value,
        "evidence": [{"page_number": page, "quote": quote}],
    }


def _proposal(intent, category, target, previous, proposed, quote):
    return {
        "intent": intent,
        "category": category,
        "target_description": target,
        "previous_value": previous,
        "proposed_value": proposed,
        "evidence": [{"page_number": 1, "quote": quote}],
    }


OUTPUTS = {
    "original": (
        OriginalDocumentExtraction,
        {
            "document_kind": "original",
            "metadata": [_cand("date", "Submission deadline", "2027-04-30", 1, "2027-04-30")],
            "requirements": [
                _cand("bonding_requirement", "Bid security", "EUR 15,000.00", 1, "EUR 15,000.00"),
                _cand(
                    "mandatory_requirement",
                    "Minimum supply quantity",
                    "500 units",
                    1,
                    "500 units",
                ),
                _cand(
                    "other_requirement",
                    "Liquidated damages",
                    "apply",
                    1,
                    "Liquidated damages apply.",
                ),
                _cand("other_requirement", "Delivery period", "90 days", 2, "90 days"),
                _cand("mandatory_requirement", "Warranty", "24 months", 2, "24 months"),
            ],
        },
    ),
    "amendment-1": (
        AmendmentDocumentExtraction,
        {
            "document_kind": "amendment",
            "instructions": [],
            "proposals": [
                _proposal(
                    "update",
                    "mandatory_requirement",
                    "Minimum supply quantity",
                    "500 units",
                    "600 units",
                    "Minimum supply quantity is now 600 units.",
                ),
                _proposal(
                    "add",
                    "mandatory_requirement",
                    "Site visit",
                    None,
                    "Mandatory",
                    "A site visit is mandatory for all bidders.",
                ),
            ],
        },
    ),
    "amendment-2": (
        AmendmentDocumentExtraction,
        {
            "document_kind": "amendment",
            "instructions": [],
            "proposals": [
                _proposal(
                    "update",
                    "bonding_requirement",
                    "Bid security",
                    "EUR 15,000.00",
                    "EUR 12,500.00",
                    "Bid security is now EUR 12,500.00.",
                ),
                _proposal(
                    "remove",
                    "mandatory_requirement",
                    "Warranty",
                    "24 months",
                    None,
                    "The warranty requirement is deleted.",
                ),
            ],
        },
    ),
}


def main() -> None:
    command = sys.argv[1]
    if command == "pdfs":
        out = Path(sys.argv[2])
        out.mkdir(parents=True, exist_ok=True)
        for key, texts in PAGES.items():
            (out / f"wm-2027-{key}.pdf").write_bytes(make_pdf(len(texts), page_texts=texts))
            print(out / f"wm-2027-{key}.pdf")
    elif command == "extract":
        document_id, key = UUID(sys.argv[2]), sys.argv[3]
        model, output = OUTPUTS[key]
        service = ProcurementExtractionService(
            get_session_factory(),
            _storage(),
            FakeExtractionProvider(model.model_validate_json(json.dumps(output))),
            DocumentStorageSettings(),
        )
        run = service.extract(document_id).run
        print(json.dumps({"run_id": str(run.id), "outcome": run.outcome}))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
