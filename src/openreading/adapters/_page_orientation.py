"""Estimate the quarter turn that makes a rendered PDF page's text upright.

The PDF's own rotation is already applied to the pilot image. A local Tesseract orientation
vote must agree with a distinct lead in alphabetic text recognized by English OCR over every other turn.
The character counts are a consistency check between OCR modes, not calibrated confidence.
A sparse page, a mixed layout, or an unavailable OCR installation keeps its source orientation.
Only pixels in the local pilot image are passed to Tesseract. Source page numbers stay intact.
"""

from __future__ import annotations

import csv
import io
import math
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from time import monotonic
from typing import Any, Literal


@dataclass(frozen=True)
class PageOrientation:
    """Clockwise rotation relative to the PDF renderer's output and the reason for it."""

    clockwise: int
    status: Literal["preserve", "rotated", "abstained", "unavailable"]
    reason: str


_MAX_DPI = 150
_MIN_DPI = 72
_MAX_PIXELS = 5_000_000
_MAX_EDGE = 5000
_MAX_SECONDS = 15.0


def _pgm(pixels: bytes, w: int, h: int, angle: int) -> bytes:
    """Encode a grayscale quarter turn without another PDF render or image dependency."""
    if angle == 180:
        pixels = pixels[::-1]
    elif angle == 90:
        pixels = b"".join(pixels[x::w][::-1] for x in range(w))
        w, h = h, w
    elif angle == 270:
        pixels = b"".join(pixels[x::w] for x in reversed(range(w)))
        w, h = h, w
    return f"P5\n{w} {h}\n255\n".encode("ascii") + pixels


class _Unavailable(Exception):
    """A local orientation subprocess could not return usable evidence."""


def _ocr(executable: str, image: bytes, mode: int, deadline: float, dpi: int) -> bytes:
    timeout = deadline - monotonic()
    if timeout <= 0:
        raise TimeoutError
    args = [
        executable,
        "stdin",
        "stdout",
        "--dpi",
        str(dpi),
        "-l",
        "osd" if mode == 0 else "eng",
        "--psm",
        str(mode),
    ]
    if mode != 0:
        args.append("tsv")
    result = subprocess.run(
        args,
        input=image,
        capture_output=True,
        timeout=timeout,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        check=False,
    )
    if result.returncode:
        if mode == 0 and b"too few characters" in result.stderr.lower():
            return b""
        raise _Unavailable
    return result.stdout


def _words(tsv: bytes) -> tuple[int, int]:
    rows = csv.DictReader(io.StringIO(tsv.decode("utf-8")), delimiter="\t", quoting=csv.QUOTE_NONE)
    if not {"level", "conf", "text"}.issubset(rows.fieldnames or ()):
        raise _Unavailable
    count = weight = 0
    for row in rows:
        if row.get("level") != "5":
            continue
        confidence = float(row.get("conf") or "-1")
        if not 70 <= confidence <= 100:
            continue
        letters = sum(c.isalpha() for c in row.get("text") or "")
        if letters >= 3:
            count += 1
            weight += min(letters, 12)
    return count, weight


def detect_pdf_orientation(page: Any, *, deadline: float | None = None) -> PageOrientation:
    """Return an optional quarter turn; a zero on abstention preserves the original pixels.

    The absolute monotonic deadline includes elapsed rendering time and bounds every OCR call.
    Rendering finishes synchronously; the pilot's size limit bounds its output. Each probe also
    caps its OCR budget when the caller supplies no deadline.
    The detector reads a bounded grayscale page through the local eng and osd language data.
    """
    end = monotonic() + _MAX_SECONDS
    if deadline is not None:
        end = min(deadline, end)
    if monotonic() >= end:
        return PageOrientation(0, "unavailable", "orientation_timeout")
    executable = shutil.which("tesseract")
    if not executable:
        return PageOrientation(0, "unavailable", "tesseract_unavailable")
    try:
        import pymupdf
    except ImportError:
        return PageOrientation(0, "unavailable", "rasterizer_unavailable")

    width, height = page.rect.width, page.rect.height
    if not all(math.isfinite(v) and v > 0 for v in (width, height)):
        return PageOrientation(0, "abstained", "pilot_size")
    # Large-format source pages can contain legible type at a lower density. Choose the largest
    # density that fits before allocating pixels, and decline extreme spans below one pixel/point.
    for dpi in range(_MAX_DPI, _MIN_DPI - 1, -1):
        if max(width, height) > _MAX_EDGE * 72 / dpi:
            continue
        if math.ceil(width * dpi / 72) * math.ceil(height * dpi / 72) <= _MAX_PIXELS:
            break
    else:
        return PageOrientation(0, "abstained", "pilot_resolution_too_low")
    try:
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
        w, h, pixels = pix.width, pix.height, pix.samples
        source = _pgm(pixels, w, h, 0)
        orientation = _ocr(executable, source, 0, end, dpi)
        if not orientation:
            return PageOrientation(0, "abstained", "insufficient_text")
        match = re.search(rb"^Rotate:[ \t]*(0|90|180|270)[ \t]*\r?$", orientation, re.M)
        if not match:
            return PageOrientation(0, "unavailable", "orientation_output_unreadable")
        script = re.search(rb"^Script:[ \t]*([^\r\n]+)", orientation, re.M)
        if not script:
            return PageOrientation(0, "unavailable", "orientation_output_unreadable")
        if script[1].strip().lower() != b"latin":
            return PageOrientation(0, "abstained", "unsupported_script")
        proposed = int(match[1])

        def evidence(angle: int) -> tuple[int, int]:
            image = _pgm(pixels, w, h, angle) if angle else source
            return _words(_ocr(executable, image, 11, end, dpi))

        count, strength = evidence(proposed)
        # Recurring dimensions, line art, and one-letter labels cannot settle page orientation.
        if count < 12 or strength < 60:
            return PageOrientation(0, "abstained", "insufficient_text")
        for angle in (0, 90, 180, 270):
            if angle != proposed:
                _, alternative = evidence(angle)
                if strength < alternative * 1.55 or strength - alternative < 30:
                    return PageOrientation(0, "abstained", "ambiguous_orientation")
        if monotonic() >= end:
            return PageOrientation(0, "unavailable", "orientation_timeout")
        return PageOrientation(proposed, "rotated" if proposed else "preserve", "ocr_agreement")
    except (TimeoutError, subprocess.TimeoutExpired):
        return PageOrientation(0, "unavailable", "orientation_timeout")
    except (OSError, ValueError, RuntimeError, csv.Error, _Unavailable):
        return PageOrientation(0, "unavailable", "orientation_probe_failed")
