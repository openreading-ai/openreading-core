"""Checks for the optional OCR orientation probe. External processes are simulated."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from openreading.adapters import _page_orientation as detector

pytest.importorskip("pymupdf", reason="the PDF orientation pilot uses the optional PDF rasterizer")

_SOURCE = bytes(range(1, 7))
_PGM = {
    b"P5\n3 2\n255\n" + bytes([1, 2, 3, 4, 5, 6]): 0,
    b"P5\n2 3\n255\n" + bytes([4, 1, 5, 2, 6, 3]): 90,
    b"P5\n3 2\n255\n" + bytes([6, 5, 4, 3, 2, 1]): 180,
    b"P5\n2 3\n255\n" + bytes([3, 6, 2, 5, 1, 4]): 270,
}


class Page:
    rect = SimpleNamespace(width=72, height=144)
    expected_dpi = 150

    def __init__(self):
        self.renders = 0

    def get_pixmap(self, *, dpi, colorspace, alpha):
        self.renders += 1
        assert dpi == self.expected_dpi and not alpha
        return SimpleNamespace(width=3, height=2, samples=_SOURCE)


def _mock_ocr(monkeypatch, vote, counts, *, osd_error=None, on_call=None):
    calls = []
    monkeypatch.setattr(detector.shutil, "which", lambda _: "/mock/tesseract")

    def run(args, *, input, capture_output, timeout, env, check):
        angle = _PGM[input]
        mode = args[args.index("--psm") + 1]
        calls.append((mode, angle, timeout))
        assert capture_output and not check and env["OMP_THREAD_LIMIT"] == "1"
        assert args[:3] == ["/mock/tesseract", "stdin", "stdout"]
        if on_call:
            on_call()
        if mode == "0":
            assert args[args.index("-l") + 1] == "osd"
            if osd_error:
                return subprocess.CompletedProcess(args, 1, b"", osd_error)
            report = vote if b"Script:" in vote else vote + b"Script: Latin\n"
            return subprocess.CompletedProcess(args, 0, report, b"")
        assert args[args.index("-l") + 1] == "eng"
        # Dimensions and low-scoring words cannot corroborate any angle.
        tsv = "level\tconf\ttext\n5\t99\t14.25\n5\t69\tdamaged\n" + "5\t90\tsource\n" * counts.get(
            angle, 0
        )
        return subprocess.CompletedProcess(args, 0, tsv.encode(), b"")

    monkeypatch.setattr(detector.subprocess, "run", run)
    return calls


@pytest.mark.parametrize("angle", [0, 90, 180, 270])
def test_quarter_turn_requires_consistent_support_over_every_alternative(monkeypatch, angle):
    page = Page()
    calls = _mock_ocr(monkeypatch, f"Rotate: {angle}\n".encode(), {angle: 20})
    result = detector.detect_pdf_orientation(page)
    assert (result.clockwise, result.status, result.reason) == (
        angle,
        "rotated" if angle else "preserve",
        "ocr_agreement",
    )
    assert page.renders == 1
    assert calls[0][:2] == ("0", 0)
    assert sorted(a for m, a, _ in calls if m == "11") == [0, 90, 180, 270]


def test_balanced_mixed_layout_and_sparse_image_abstain(monkeypatch):
    _mock_ocr(monkeypatch, b"Rotate: 0\n", {0: 20, 90: 18})
    assert detector.detect_pdf_orientation(Page()) == detector.PageOrientation(
        0, "abstained", "ambiguous_orientation"
    )
    calls = _mock_ocr(monkeypatch, b"Rotate: 90\n", {90: 5})
    assert detector.detect_pdf_orientation(Page()) == detector.PageOrientation(
        0, "abstained", "insufficient_text"
    )
    assert [mode for mode, _, _ in calls] == ["0", "11"]


def test_too_few_characters_skips_comparison_and_missing_language_data_is_unavailable(monkeypatch):
    calls = _mock_ocr(monkeypatch, b"", {}, osd_error=b"Too few characters. Skipping this page")
    assert detector.detect_pdf_orientation(Page()).reason == "insufficient_text"
    assert len(calls) == 1
    _mock_ocr(monkeypatch, b"", {}, osd_error=b"Error opening data file")
    assert detector.detect_pdf_orientation(Page()) == detector.PageOrientation(
        0, "unavailable", "orientation_probe_failed"
    )


def test_oversized_page_and_missing_binary_never_render(monkeypatch):
    page = Page()
    monkeypatch.setattr(detector.shutil, "which", lambda _: None)
    assert detector.detect_pdf_orientation(page).reason == "tesseract_unavailable"
    monkeypatch.setattr(detector.shutil, "which", lambda _: "/mock/tesseract")
    for width, height, reason in [
        (6000.0, 1, "pilot_resolution_too_low"),
        (3500, 3500, "pilot_resolution_too_low"),
        (float("inf"), 10, "pilot_size"),
    ]:
        page.rect = SimpleNamespace(width=width, height=height)
        assert detector.detect_pdf_orientation(page) == detector.PageOrientation(
            0, "abstained", reason
        )
    assert page.renders == 0


def test_large_format_uses_highest_pilot_density_within_pixel_budget(monkeypatch):
    page = Page()
    page.rect = SimpleNamespace(width=1800, height=2400)
    page.expected_dpi = 77
    _mock_ocr(monkeypatch, b"Rotate: 90\n", {90: 20})
    assert detector.detect_pdf_orientation(page) == detector.PageOrientation(
        90, "rotated", "ocr_agreement"
    )


def test_all_ocr_calls_share_the_remaining_deadline(monkeypatch):
    clock = [10.0]
    monkeypatch.setattr(detector, "monotonic", lambda: clock[0])

    def step():
        clock[0] += 1

    calls = _mock_ocr(monkeypatch, b"Rotate: 180\n", {180: 20}, on_call=step)
    assert detector.detect_pdf_orientation(Page(), deadline=13) == detector.PageOrientation(
        0, "unavailable", "orientation_timeout"
    )
    assert [t for _, _, t in calls] == [3, 2, 1]
    page = Page()
    assert detector.detect_pdf_orientation(page, deadline=13).reason == "orientation_timeout"
    assert page.renders == 0


def test_unreadable_votes_outputs_and_subprocess_timeout_preserve_pixels(monkeypatch):
    calls = _mock_ocr(monkeypatch, b"Rotate: 180\nScript: Han\n", {180: 24})
    assert detector.detect_pdf_orientation(Page()).reason == "unsupported_script"
    assert len(calls) == 1
    _mock_ocr(monkeypatch, b"Rotate: unsupported\n", {})
    assert detector.detect_pdf_orientation(Page()).reason == "orientation_output_unreadable"
    _mock_ocr(monkeypatch, b"Rotate: 270\n", {})

    def bad_ocr(exe, image, mode, deadline, dpi):
        return b"Rotate: 270\nScript: Latin\n" if mode == 0 else b"no tabular OCR data"

    monkeypatch.setattr(detector, "_ocr", bad_ocr)
    assert detector.detect_pdf_orientation(Page()).reason == "orientation_probe_failed"

    def timeout(*args):
        raise subprocess.TimeoutExpired("tesseract", 1)

    monkeypatch.setattr(detector, "_ocr", timeout)
    assert detector.detect_pdf_orientation(Page()).reason == "orientation_timeout"
