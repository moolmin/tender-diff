"""Generate deterministic sequence fixture PDFs from the fictional manifest."""

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent / "synthetic-v1"))
from generate_pdfs import make_pdf  # noqa: E402


def main() -> None:
    manifest = json.loads((HERE / "dataset.json").read_text())
    for case in manifest["cases"]:
        for doc in case["documents"]:
            source = HERE / "sources" / case["case_id"] / f"{doc['document_id']}.txt"
            pages = source.read_text().split("\f")
            pdf = HERE / "pdfs" / case["case_id"] / f"{doc['document_id']}.pdf"
            pdf.parent.mkdir(parents=True, exist_ok=True)
            content = make_pdf(
                [page.splitlines() for page in pages],
                table_page=1
                if case["case_id"] == "table-and-wording"
                and doc["kind"] == "original"
                and len(pages) > 1
                else None,
            )
            pdf.write_bytes(content)
            doc["source_path"] = f"pdfs/{case['case_id']}/{doc['document_id']}.pdf"
            doc["sha256"] = hashlib.sha256(content).hexdigest()
            doc["page_count"] = len(pages)
    (HERE / "dataset.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
