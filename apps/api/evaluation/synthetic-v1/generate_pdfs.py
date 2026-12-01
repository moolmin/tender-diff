"""Regenerate the deterministic PDFs from the synthetic source text files."""

from pathlib import Path

ROOT = Path(__file__).parent


def make_pdf(pages: list[list[str]], table_page: int | None = None) -> bytes:
    page_ids = list(range(3, 3 + len(pages)))
    content_ids = list(range(3 + len(pages), 3 + 2 * len(pages)))
    font_id = 3 + 2 * len(pages)
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        font_id: (
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
        ),
    }
    kids = " ".join(f"{number} 0 R" for number in page_ids)
    objects[2] = f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode()
    for i, (page_id, content_id, lines) in enumerate(
        zip(page_ids, content_ids, pages, strict=True)
    ):
        commands = ["BT /F1 11 Tf"]
        if i == table_page:
            rows = [
                ("Criterion", "Score"),
                ("Technical approach", "70 points"),
                ("Price", "30 points"),
            ]
            for row, y in zip(rows, (700, 670, 640), strict=True):
                commands += [f"72 {y} m 360 {y} l S", f"72 {y - 25} m 360 {y - 25} l S"]
                commands += [
                    f"72 {y} m 72 {y - 25} l S",
                    f"260 {y} m 260 {y - 25} l S",
                    f"360 {y} m 360 {y - 25} l S",
                ]
                commands += [
                    f"1 0 0 1 80 {y - 18} Tm ({row[0]}) Tj",
                    f"1 0 0 1 270 {y - 18} Tm ({row[1]}) Tj",
                ]
        else:
            for line, y in zip(lines, range(720, 720 - 24 * len(lines), -24), strict=False):
                escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                commands.append(f"1 0 0 1 72 {y} Tm ({escaped}) Tj")
        commands.append("ET")
        stream = " ".join(commands).encode("cp1252")
        page_object = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>"
        )
        objects[page_id] = page_object.encode()
        objects[content_id] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        )
    data = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {0: 0}
    for number, body in sorted(objects.items()):
        offsets[number] = len(data)
        data.extend(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {max(objects) + 1}\n0000000000 65535 f \n".encode())
    for number in range(1, max(objects) + 1):
        data.extend(f"{offsets[number]:010d} 00000 n \n".encode())
    data.extend(
        f"trailer\n<< /Size {max(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(data)


def main() -> None:
    manifest = __import__("json").loads((ROOT / "dataset.json").read_text())
    for case in manifest["cases"]:
        source = (
            (ROOT / "sources" / case["source_document"].removeprefix("sources/"))
            .read_text()
            .splitlines()
        )
        pages = [source]
        if case["case_id"] == "ambiguous-scan":
            pages = [
                ["Scanned annex contains an unclear certification requirement;"],
                ["bidders should request clarification."],
            ]
        (ROOT / "pdfs" / f"{case['case_id']}.pdf").write_bytes(
            make_pdf(pages, table_page=0 if case["case_id"] == "evaluation-table" else None)
        )


if __name__ == "__main__":
    main()
