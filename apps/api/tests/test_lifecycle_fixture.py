import importlib.util
import json
import sys
from pathlib import Path

FIXTURE_PATH = Path(__file__).parents[1] / "scripts" / "lifecycle_fixture.py"
SPEC = importlib.util.spec_from_file_location("lifecycle_fixture", FIXTURE_PATH)
assert SPEC is not None and SPEC.loader is not None
fixture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fixture)


def test_outputs_match_models_and_quotes_appear_in_source_pages() -> None:
    for key, (model, output) in fixture.OUTPUTS.items():
        parsed = model.model_validate_json(json.dumps(output))
        assert parsed.document_kind == ("original" if key == "original" else "amendment")
        source_text = "\n".join(fixture.PAGES[key])
        for collection in ("metadata", "requirements", "instructions", "proposals"):
            for item in output.get(collection, []):
                for evidence in item.get("evidence", []):
                    assert evidence["quote"] in source_text


def test_pdfs_command_writes_three_non_empty_files(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        ["lifecycle_fixture.py", "pdfs", str(tmp_path)],
    )

    fixture.main()

    paths = sorted(tmp_path.glob("wm-2027-*.pdf"))
    assert {path.name for path in paths} == {
        "wm-2027-original.pdf",
        "wm-2027-amendment-1.pdf",
        "wm-2027-amendment-2.pdf",
    }
    assert all(path.stat().st_size > 0 and path.read_bytes().startswith(b"%PDF-") for path in paths)
