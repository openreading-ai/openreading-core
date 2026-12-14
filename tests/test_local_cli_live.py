"""Opt-in reads of synthetic examples through the operator's installed CLIs.

Environment variables this module reads
--------------------------------------
Export OPENREADING_TEST_CODEX_MODEL or OPENREADING_TEST_CLAUDE_MODEL to select
a model for the corresponding program in the live test lane. Each enabled
program makes five bank reads and three fresh reads of each changed document.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from openreading import run
from openreading.credentials import dotenv_loaded_names
from openreading.schema_io import load_schema

pytestmark = pytest.mark.live
BANK = Path(__file__).resolve().parents[1] / "examples" / "bank"
RFQ = BANK / "rfq_ardent_letter_quote.pdf"
DRAWING = BANK / "drawing_mounting_bracket_asme.pdf"
AGREEMENT = BANK / "cta_pellucid_short.pdf"


@pytest.fixture(params=["codex", "claude-code"])
def read(request):
    tool = request.param
    variable = (
        "OPENREADING_TEST_CODEX_MODEL" if tool == "codex" else "OPENREADING_TEST_CLAUDE_MODEL"
    )
    model = os.environ.get(variable)
    if not model or variable in dotenv_loaded_names():
        pytest.skip(f"Export {variable} to run the installed CLI.")

    def extract(data: bytes, schema: dict):
        profile = {"kind": "local-cli", "tool": tool, "model": model}
        result = run(
            data,
            backend="reader",
            config={"version": 1, "providers": {"reader": profile}},
            extraction_schema={"json_schema": schema},
        )
        assert result["status"]["state"] == "succeeded"
        return {k: f["value"] for k, f in result["typed_fields"].items()}

    return extract


def _changed(original: Path, change: str, *, before: bool = False) -> bytes:
    import pymupdf

    with pymupdf.open(original) as pdf:
        page = pdf.new_page(pno=0 if before else -1)
        page.insert_textbox(pymupdf.Rect(50, 50, 530, 500), change, fontsize=14)
        return pdf.tobytes()


def test_original_rfq(read):
    fields = read(RFQ.read_bytes(), load_schema("rfq"))
    assert [(row["part_number"], row["quantities"]) for row in fields["line_items"]] == [
        ("55335-053", [5, 250, 1000, 2500]),
        ("69669-025", [1, 100, 500]),
    ]


def test_drawing_precision(read):
    fields = read(DRAWING.read_bytes(), load_schema("drawing_title_block"))
    expected = json.loads(DRAWING.with_suffix(".expected.json").read_text())
    for key in ("drawing_number", "revision", "material", "finish", "units"):
        assert fields[key] == expected[key]
    assert "X.XX = ±0.010" in fields["general_tolerances"]["linear"]


def test_drawing_v2_identifiers_and_specifications(read):
    drawing = BANK / "drawing_guide_rail.pdf"
    fields = read(drawing.read_bytes(), load_schema("drawing_title_block@v2"))
    expected = json.loads(drawing.with_suffix(".expected.json").read_text())
    for key in (
        "drawing_number",
        "buyer_part",
        "aliases",
        "revision",
        "sheet_number",
        "sheet_count",
        "sheet_size",
        "material",
        "finish",
        "general_tolerances",
        "notes",
    ):
        assert fields[key] == expected[key], key


def test_drawing_v3_keeps_quantities_and_derived_length_with_their_parts(read):
    drawing = BANK / "drawing_display_stand.pdf"
    fields = read(drawing.read_bytes(), load_schema("drawing_title_block@v3"))
    assert [(p["id"], p["quantity"]) for p in fields["parts"]] == [("A", 1), ("B", 2)]
    length = next(
        d
        for d in fields["dimensions"]
        if d["part_id"] == "A" and d["dimension"] == "overall_length"
    )
    assert length["source"] == "derived" and length["value"] == "4.750"
    assert length["components"] == [".250", "4.000", ".500"]
    assert length["expression"].replace(" ", "") == ".250+4.000+.500"


@pytest.mark.parametrize("attempt", range(3))
@pytest.mark.parametrize("before", [True, False], ids=["amendment-first", "amendment-last"])
def test_amendment_and_withdrawal(read, before, attempt):
    data = _changed(
        AGREEMENT,
        "Executed amendment to the attached clinical trial agreement. "
        "In Section 4, 'within 60 days' is replaced by 'within 45 days'. "
        "The 5% holdback and its release condition no longer apply. All other terms continue.",
        before=before,
    )
    terms = load_schema("clinical_trial_agreement")["properties"]["payment_terms"]
    fields = read(data, {"type": "object", "properties": {"payment_terms": terms}})
    payment = fields["payment_terms"]
    assert payment["invoice_due_days"] == 45
    assert payment["payment_frequency"].casefold() == "quarterly"
    assert payment["currency"] == "USD"
    assert "holdback_percent" not in payment and "holdback_release" not in payment


@pytest.mark.parametrize("attempt", range(3))
def test_cancelled_line(read, attempt):
    data = _changed(
        RFQ, "RFQ-62288, amendment 2. Line 2 (part 69669-025) is cancelled. Quote line 1 only."
    )
    fields = read(data, load_schema("rfq"))
    assert [(row["part_number"], row["quantities"]) for row in fields["line_items"]] == [
        ("55335-053", [5, 250, 1000, 2500])
    ]


@pytest.mark.parametrize("attempt", range(3))
def test_independent_sheet_revisions(read, attempt):
    import pymupdf

    with pymupdf.open(DRAWING) as pdf:
        pdf.fullcopy_page(0)
        for i, page in enumerate(pdf):
            for word in page.get_text("words"):
                x, y, right, bottom, text = word[:5]
                if x > 1100 and y > 755 and text == "B" and i == 1:
                    page.add_redact_annot((x, y + 3, right, bottom - 3), text="C", fontsize=15)
                if x > 1080 and y > 785 and text == "1":
                    replacement = str(i + 1) if x < 1090 else "2"
                    page.add_redact_annot((x, y, right, bottom), text=replacement, fontsize=6)
            page.apply_redactions()
        data = pdf.tobytes()
    schema = {
        "type": "object",
        "properties": {
            "revisions": {
                "description": "Title block revision of each sheet in sheet order.",
                "type": "array",
                "items": {"type": "string"},
            }
        },
    }
    assert read(data, schema)["revisions"] == ["B", "C"]
