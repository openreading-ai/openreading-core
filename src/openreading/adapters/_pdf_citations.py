"""Locate explicit field labels and values together in the PDF's own text.

A citation identifies a native text span that requests painting. Overlapping later drawing
operations or pending redactions disqualify a span. This cannot establish full visual legibility,
such as the contrast between the text and its background, or confirm a calculation or a model's
interpretation of a drawing. The response can cite a top-level scalar field. A nested item has
no citation slot of its own, so its parent's citation list cannot identify that item.
"""

from __future__ import annotations

import re
from typing import Any

from openreading.types.blocks import Citation
from openreading.types.enums import NativeOrigin, NativeUnit
from openreading.types.geometry import to_canonical
from openreading.types.response import NormalizedResponse


def _label(text: str) -> str:
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    return " ".join(re.split(r"[\s_-]+", words.strip())).casefold()


class PrintedFields:
    """Keep at most one independently located printed line per requested field."""

    def __init__(self, schema: dict):
        self.labels: dict[str, set[str]] = {}
        self.found: dict[str, tuple[str, Citation] | None] = {}
        properties = schema.get("properties")
        if not isinstance(properties, dict):
            return
        for key, spec in properties.items():
            title = spec.get("title") if isinstance(spec, dict) else None
            for name in (key, title):
                if isinstance(name, str) and name.strip():
                    self.labels.setdefault(_label(name), set()).add(key)

    def read_page(self, page: Any) -> None:
        if not self.labels:
            return
        import pymupdf

        flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
        try:
            blocks = page.get_text("dict", flags=flags)["blocks"]
            paint = [(kind, pymupdf.Rect(box)) for kind, box in page.get_bboxlog()]
            redactions = [annot.rect for annot in page.annots() if annot.type[1] == "Redact"]
        except (RuntimeError, ValueError):
            # An unreadable page could contain a second, conflicting occurrence of any label.
            self.labels.clear()
            self.found.clear()
            return
        for block in blocks:
            for line in block.get("lines", []):
                self._read_line(page, line["spans"], paint, redactions)

    def _read_line(self, page: Any, spans: list[dict], paint: list, redactions: list) -> None:
        import pymupdf

        # Adjacent columns and words with unrelated styles can share a native text line.
        # Require a complete label and value in one span before treating it as a pair.
        visible = [s for s in spans if s.get("alpha") and s.get("char_flags", 0) & (16 | 32)]
        text = "".join(s["text"] for s in visible).strip()
        pair = re.split(r"[:=]", text, maxsplit=1)
        if len(pair) != 2 or not (keys := self.labels.get(_label(pair[0]))):
            return
        if len(keys) != 1 or len(visible) != 1:
            for key in keys:
                self.found[key] = None
            return
        key = next(iter(keys))
        if key in self.found:
            self.found[key] = None
            return
        source_rect = pymupdf.Rect(visible[0]["bbox"])
        overlapping = [kind for kind, box in paint if source_rect.intersects(box)]
        text_operations = {"fill-text", "stroke-text"}
        # Another paint command can hide the label or value even when the text layer contains both.
        if (
            not overlapping
            or overlapping[-1] not in text_operations
            or sum(kind in text_operations for kind in overlapping) != 1
            or any(source_rect.intersects(box) for box in redactions)
        ):
            self.found[key] = None
            return
        rect = source_rect * page.rotation_matrix
        if rect.is_empty or not page.rect.contains(rect):
            self.found[key] = None
            return
        number = page.number + 1
        bounds = to_canonical(
            list(rect),
            origin=NativeOrigin.TOP_LEFT,
            unit=NativeUnit.PDF_POINT,
            page_width=page.rect.width,
            page_height=page.rect.height,
            page=number,
        )
        self.found[key] = (pair[1].strip(), Citation(page=number, text=text, bbox=bounds))

    def matching(self, fields: dict) -> dict[str, dict]:
        citations = {}
        for key, value in fields.items():
            evidence = self.found.get(key)
            if (
                type(value) in (str, int, float)
                and evidence
                and str(value) == evidence[0]
                and evidence[0]
            ):
                citations[key] = evidence[1].model_dump(mode="json", exclude_none=True)
        return citations


def apply_citations(response: NormalizedResponse, matched: dict[str, dict]) -> None:
    """Attach corroborated source locations when the caller requested field citations."""
    for key, field in (response.typed_fields or {}).items():
        if key in matched:
            field.citations = [Citation.model_validate(matched[key])]
        elif field.value is not None:
            response.add_warning(
                "field_citation_unavailable",
                "No unique native PDF line corroborates this field label and value.",
                f"typed_fields.{key}.citations",
            )
