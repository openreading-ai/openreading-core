"""Native text, OCR selection and progress must account for the complete physical PDF."""

from __future__ import annotations

import subprocess
import sys
from unittest.mock import Mock

import pytest

import openreading
from openreading import pdf_reading

TEXT = {1: "alpha " * 12, 2: "", 3: "  ", 4: "delta " * 12, 5: "stamp", 6: "", 7: "last page " * 8}
SCANNED = {2: "Visible on scanned page two", 3: "", 5: "stmp", 6: "Visible on scanned page six"}
WARNING = {"code": "confidence_unavailable", "message": "deterministic parser"}


def _part(text, numbers, warnings=()):
    return {
        "state": "succeeded",
        "page_count": len(TEXT),
        "warnings": list(warnings),
        "pages": [
            {"page_number": n, "text": text[n], "blocks": [{"text": text[n]}]} for n in numbers
        ],
    }


def _in_turn(function, jobs, workers, finished):
    results = [function(job) for job in jobs]
    for result in results:
        finished(result)
    return results


@pytest.fixture
def local(monkeypatch):
    monkeypatch.setattr(pdf_reading, "pdf_page_count", lambda path: len(TEXT))
    monkeypatch.setattr(
        pdf_reading, "_native_range", lambda job: _part(TEXT, range(job[1], job[2] + 1), [WARNING])
    )
    monkeypatch.setattr(pdf_reading, "_ocr_pages", lambda job: _part(SCANNED, job[1]))
    monkeypatch.setattr(pdf_reading, "_fan_out", _in_turn)
    monkeypatch.setattr(pdf_reading.os, "cpu_count", lambda: 4)


def test_native_and_ocr_results_and_measured_progress(local):
    events = []
    result = openreading.read_pdf("original.pdf", progress=events.append)
    pages = result["document"]["pages"]
    assert [p["page_number"] for p in pages] == list(TEXT)
    assert [p["text"] for p in pages] == [
        TEXT[1],
        SCANNED[2],
        TEXT[3],
        TEXT[4],
        TEXT[5],
        SCANNED[6],
        TEXT[7],
    ]
    assert result["page_text_origins"] == {
        "1": "native",
        "2": "ocr",
        "3": "none",
        "4": "native",
        "5": "native",
        "6": "ocr",
        "7": "native",
    }
    assert result["fast"] == {
        "workers": 2,
        "pages_without_text": 4,
        "pages_read_by_ocr": 2,
        "ocr_ran": True,
    }
    assert result["warnings"] == [WARNING]
    assert result["status"] == {"state": "succeeded"}
    assert result["backend"] == {"id": "pymupdf"}
    assert events[:2] == [{"stage": "preflight"}, {"stage": "preflight", "pages": 7, "workers": 2}]
    for stage, total in (("native", 7), ("ocr", 4)):
        counts = [e["done"] for e in events if e["stage"] == stage]
        assert counts == sorted(counts)
        assert counts[0] == 0 and counts[-1] == total


@pytest.mark.parametrize("failure", ["all", "some", "pool", "omitted"])
def test_partial_ocr_keeps_every_native_page_and_successful_groups(local, monkeypatch, failure):
    def flaky(job):
        if failure == "omitted" and 2 in job[1]:
            return _part({}, [])
        if failure == "all" or (failure == "some" and 2 in job[1]):
            raise RuntimeError("failed page")
        return _part(SCANNED, job[1])

    def no_pool(function, jobs, workers, finished):
        if failure == "pool" and function is pdf_reading._ocr_pages_or_reason:
            raise RuntimeError("failed pool")
        return _in_turn(function, jobs, workers, finished)

    monkeypatch.setattr(pdf_reading, "_ocr_pages", flaky)
    monkeypatch.setattr(pdf_reading, "_fan_out", no_pool)
    result = openreading.read_pdf("original.pdf")
    assert result["document"]["page_count"] == 7
    assert [p["page_number"] for p in result["document"]["pages"]] == list(TEXT)
    assert result["status"]["state"] == "partial"
    assert result["warnings"][-1]["code"] == "ocr_unavailable"
    assert result["page_text_origins"]["2"] == "none"
    assert result["page_text_origins"]["6"] == ("ocr" if failure in {"some", "omitted"} else "none")
    assert result["fast"]["ocr_ran"] == (failure in {"some", "omitted"})


def test_missing_native_page_or_unavailable_inventory_is_an_error(local, monkeypatch):
    monkeypatch.setattr(pdf_reading, "_fan_out", lambda *args: _in_turn(*args)[:-1])
    with pytest.raises(RuntimeError, match="did not return every page"):
        openreading.read_pdf("original.pdf")
    monkeypatch.setattr(pdf_reading, "pdf_page_count", lambda path: None)
    with pytest.raises(RuntimeError, match="how many pages"):
        openreading.read_pdf("original.pdf")


def test_ranges_use_named_local_backends_and_check_each_response(monkeypatch):
    envelope = {
        "status": {"state": "succeeded"},
        "backend": {"id": "pymupdf"},
        "document": {"page_count": 9},
    }
    run = Mock(return_value=envelope)
    monkeypatch.setattr(pdf_reading, "run", run)
    assert pdf_reading._native_range(("input.pdf", 3, 5))["page_count"] == 9
    assert run.call_args.kwargs["features"] == {"ocr": "off", "tables": True}
    assert run.call_args.kwargs["pages"] == {"ranges": [{"start": 3, "end": 5}]}
    run.return_value = dict(envelope, backend={"id": "tesseract"})
    pdf_reading._ocr_pages(("input.pdf", [2, 6]))
    assert run.call_args.kwargs["pages"] == {
        "ranges": [{"start": 2, "end": 2}, {"start": 6, "end": 6}]
    }
    assert run.call_args.kwargs["deadline_ms"] <= 24 * 60 * 60 * 1000
    with pytest.raises(RuntimeError, match="unexpected backend"):
        pdf_reading._native_range(("input.pdf", 1, 1))
    run.return_value = dict(envelope, status={"state": "failed"})
    with pytest.raises(RuntimeError, match="successful extraction"):
        pdf_reading._native_range(("input.pdf", 1, 1))


def test_real_spawn_preserves_stdout_for_callers_json(tmp_path):
    import pymupdf

    doc_path = tmp_path / "original.pdf"
    with pymupdf.open() as doc:
        for i in range(2):
            page = doc.new_page()
            page.insert_text((50, 50), f"Page {i + 1}: " + "full native text. " * 4)
        doc.save(doc_path)
    script = tmp_path / "caller.py"
    script.write_text(
        "import json, sys, openreading\n"
        "if __name__ == '__main__':\n"
        "    print(json.dumps(openreading.read_pdf(sys.argv[1])['page_text_origins']))\n"
    )
    done = subprocess.run(
        [sys.executable, str(script), str(doc_path)], capture_output=True, text=True, check=True
    )
    import json

    assert json.loads(done.stdout) == {"1": "native", "2": "native"}


def test_requires_a_local_pdf():
    with pytest.raises(ValueError, match="local original"):
        openreading.read_pdf("https://example.invalid/input.pdf")
