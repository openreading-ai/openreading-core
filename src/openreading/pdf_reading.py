"""Read a local PDF using its text layer and OCR, preserving physical page numbers.

The PyMuPDF backend reads every page, including native tables and text blocks. Pages with
fewer than 50 non-padding characters are retried through Tesseract. The longer reading wins.
A failed OCR group leaves the native output in place and emits a warning. Consumers can inspect
the measured origin of each page and follow native and OCR counts through a progress callback.
"""

from __future__ import annotations

import json
import multiprocessing
import os
import sys
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from openreading.api import run
from openreading.derive.pages import pdf_page_count

_NATIVE_OUTPUTS = {
    "text": True,
    "markdown": False,
    "blocks": True,
    "tables": "cells",
    "include_backend_raw": False,
}
_OCR_OUTPUTS = {**_NATIVE_OUTPUTS, "tables": "none"}
_NATIVE_BUDGET_MS = 365 * 24 * 60 * 60 * 1000
# pytesseract passes its timeout through the OS poll API, which cannot take the native budget.
_OCR_BUDGET_MS = 24 * 60 * 60 * 1000


def _quiet_child() -> None:
    """Keep stdout available to callers that return a machine-readable result over a pipe."""
    os.dup2(2, 1)
    sys.stdout = sys.stderr


def _checked(result: dict, backend: str) -> dict:
    if result.get("status", {}).get("state") not in {"succeeded", "partial"}:
        raise RuntimeError(f"OpenReading {backend} did not return a successful extraction.")
    if result.get("backend", {}).get("id") != backend:
        raise RuntimeError(f"OpenReading {backend} pass returned an unexpected backend.")
    document = result.get("document") or {}
    return {
        "state": result["status"]["state"],
        "pages": document.get("pages") or [],
        "page_count": document.get("page_count"),
        "warnings": result.get("warnings") or [],
    }


def _native_range(job: tuple[str, int, int]) -> dict:
    path, start, end = job
    return _checked(
        run(
            path,
            backend="pymupdf",
            config={"version": 1},
            deadline_ms=_NATIVE_BUDGET_MS,
            features={"ocr": "off", "tables": True},
            outputs=_NATIVE_OUTPUTS,
            pages={"ranges": [{"start": start, "end": end}]},
        ),
        "pymupdf",
    )


def _ocr_pages(job: tuple[str, list[int]]) -> dict:
    path, numbers = job
    return _checked(
        run(
            path,
            backend="tesseract",
            config={"version": 1},
            deadline_ms=_OCR_BUDGET_MS,
            outputs=_OCR_OUTPUTS,
            pages={"ranges": [{"start": n, "end": n} for n in numbers]},
        ),
        "tesseract",
    )


def _ocr_pages_or_reason(job: tuple[str, list[int]]) -> dict:
    try:
        result = _ocr_pages(job)
    except Exception as exc:
        return {
            "state": "failed",
            "pages": [],
            "warnings": [],
            "unread": job[1],
            "reason": str(exc)[:200],
        }
    returned = {page["page_number"] for page in result["pages"]}
    missing = [number for number in job[1] if number not in returned]
    if missing:
        result.update(state="partial", unread=missing, reason="OCR omitted the requested pages.")
    return result


def _fan_out(function: Callable, jobs: list, workers: int, finished: Callable) -> list[dict]:
    # spawn works with the OCR subprocess and MuPDF on all supported platforms.
    completed: dict[int, dict] = {}
    with ProcessPoolExecutor(
        max_workers=min(workers, len(jobs)),
        mp_context=multiprocessing.get_context("spawn"),
        initializer=_quiet_child,
    ) as pool:
        futures = {pool.submit(function, job): index for index, job in enumerate(jobs)}
        for future in as_completed(futures):
            part = future.result()
            completed[futures[future]] = part
            finished(part)
    return [completed[index] for index in range(len(jobs))]


def _characters(page: dict) -> int:
    return len((page.get("text") or "").strip())


def read_pdf(
    source: str | os.PathLike[str], *, progress: Callable[[dict[str, Any]], None] | None = None
) -> dict[str, Any]:
    """Read one local PDF with PyMuPDF plus Tesseract and report measured per-page text origins.

    Supply a path. The return contains `status`, `backend`, `document` (page count and ordered
    pages), `warnings`, `page_text_origins` (one-based string keys with native/ocr/none), and
    `fast` (worker count, sparse pages, OCR replacements, whether OCR ran). The optional callback
    receives a dict for each preflight, native, or OCR progress event. A missing native page
    fails the read. Failed OCR groups retain the native result and mark the report partial.

    This local pipeline spawns worker processes. Call it from an importable module under an
    `if __name__ == "__main__"` guard when using Python's spawn start method.
    """
    path = os.fspath(source)
    if path.startswith(("http://", "https://")):
        raise ValueError("Reading PDF text and tables requires a local original.")
    workers = max(1, min(12, (os.cpu_count() or 4) - 2))

    def report(**event: Any) -> None:
        if progress is not None:
            progress(event)

    report(stage="preflight")
    total = pdf_page_count(Path(path))
    if type(total) is not int or total < 1:
        raise RuntimeError("OpenReading did not report how many pages the file has.")
    report(stage="preflight", pages=total, workers=workers)
    size = max(1, -(-total // (workers * 4)))
    jobs = [(path, start, min(total, start + size - 1)) for start in range(1, total + 1, size)]
    pages: dict[int, dict] = {}
    warnings: list = []
    partial = False
    counted = 0
    report(stage="native", done=0, total=total)

    def native_finished(part: dict) -> None:
        nonlocal counted
        counted += len(part["pages"])
        report(stage="native", done=counted, total=total)

    for part in _fan_out(_native_range, jobs, workers, native_finished):
        partial = partial or part["state"] == "partial"
        warnings.extend(part["warnings"])
        for page in part["pages"]:
            pages[page["page_number"]] = page
    if sorted(pages) != list(range(1, total + 1)):
        raise RuntimeError("OpenReading's text-layer pass did not return every page.")
    origins = {str(n): "native" if _characters(p) else "none" for n, p in pages.items()}
    thin = [n for n in sorted(pages) if _characters(pages[n]) < 50]
    summary = {
        "workers": workers,
        "pages_without_text": len(thin),
        "pages_read_by_ocr": 0,
        "ocr_ran": bool(thin),
    }
    if thin:
        report(stage="ocr", done=0, total=len(thin))
        size = max(1, -(-len(thin) // (workers * 3)))
        groups = [(path, thin[index : index + size]) for index in range(0, len(thin), size)]
        seen = 0

        def ocr_finished(part: dict) -> None:
            nonlocal seen
            seen += len(part["pages"]) + len(part.get("unread", []))
            report(stage="ocr", done=seen, total=len(thin))

        try:
            parts = _fan_out(_ocr_pages_or_reason, groups, workers, ocr_finished)
        except Exception as exc:
            parts = [
                {
                    "state": "failed",
                    "pages": [],
                    "warnings": [],
                    "unread": thin,
                    "reason": str(exc)[:200],
                }
            ]
        unread = [n for part in parts for n in part.get("unread", [])]
        if unread:
            reason = next(part["reason"] for part in parts if part.get("unread"))
            summary["ocr_ran"] = len(unread) < len(thin)
            message = (
                f"{len(thin)} pages have no text layer and OCR could not run: {reason}"
                if len(unread) == len(thin)
                else f"OCR could not read {len(unread)} of the {len(thin)} pages with no text layer (pages {unread[0]} to {unread[-1]}): {reason}"
            )
            warnings.append({"code": "ocr_unavailable", "message": message})
        for part in parts:
            partial = partial or part["state"] in {"partial", "failed"}
            warnings.extend(part["warnings"])
            for page in part["pages"]:
                number = page["page_number"]
                if number in pages and _characters(page) > _characters(pages[number]):
                    pages[number] = page
                    origins[str(number)] = "ocr"
                    summary["pages_read_by_ocr"] += 1
    # The same backend warning can be repeated in each page range.
    unique = {json.dumps(warning, sort_keys=True): warning for warning in warnings}
    return {
        "status": {"state": "partial" if partial else "succeeded"},
        "backend": {"id": "pymupdf"},
        "document": {"page_count": total, "pages": [pages[n] for n in sorted(pages)]},
        "warnings": list(unique.values()),
        "page_text_origins": origins,
        "fast": summary,
    }
