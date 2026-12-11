"""Normalize JSON field objects from chat models and report unavailable field citations."""

from __future__ import annotations

import json
import math
from typing import Any

from openreading.types.errors import TerminalError
from openreading.types.request import OpenReadingRequest, Outputs
from openreading.types.response import NormalizedResponse


def parse_json_object(content: str) -> dict[str, Any] | None:
    """The reply as a JSON object, tolerating a Markdown code fence around it. None when the
    model answered with something else, which normalize reports as PARTIAL."""
    raw = content.strip()
    if raw.startswith("```"):
        raw = raw.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0]

    def distinct_keys(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError("The JSON object has duplicate keys.")
        return result

    def finite_number(token: str) -> float:
        value = float(token)
        if not math.isfinite(value):
            raise ValueError("This number cannot be represented in the JSON response.")
        return value

    try:
        obj = json.loads(
            raw,
            object_pairs_hook=distinct_keys,
            parse_float=finite_number,
            parse_constant=finite_number,
        )
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def warn_unavailable_citations(response: NormalizedResponse) -> None:
    """Tell callers when a chat response supplies a field without a verifiable source location."""
    for key, field in (response.typed_fields or {}).items():
        if field.value is not None and not field.citations:
            response.add_warning(
                "field_citation_unavailable",
                "The model response does not supply a verified source location for this field.",
                f"typed_fields.{key}.citations",
            )


# Which channels each mode fills. The two modes never share a channel, so a channel the caller
# requested that the active mode cannot fill is named in a warning instead of dropped.
_MODE_PRODUCES = {
    "parse": frozenset({"markdown", "text"}),
    "extract": frozenset({"typed_fields"}),
}
_PROVENANCE = {
    "parse": {"markdown": "native", "text": "derived"},
    "extract": {"typed_fields": "native"},
}
_REQUESTED = {
    "markdown": lambda o: o.markdown,
    "text": lambda o: o.text,
    "blocks": lambda o: o.blocks,
    "typed_fields": lambda o: o.typed_fields,
    "table_cells": lambda o: o.tables == "cells",
}
_NEVER_PRODUCED = frozenset({"blocks", "table_cells"})


def report_channels(resp: NormalizedResponse, mode: str, outputs: Outputs, *, reader: str) -> None:
    """Name every requested channel this response leaves empty, never drop one silently."""
    resp.channel_provenance = _PROVENANCE.get(mode)
    produced = _MODE_PRODUCES.get(mode, frozenset())
    for channel, requested in _REQUESTED.items():
        if not requested(outputs) or channel in produced:
            continue
        if channel in _NEVER_PRODUCED:
            resp.add_warning(
                "channel_unavailable",
                f"{reader} carries no {channel} channel, so {resp.backend.id} never fills it.",
                channel,
            )
        else:
            resp.add_warning(
                "channel_unavailable_in_mode",
                f"The {mode} operation does not fill the {channel} channel. Parse fills "
                "markdown and text, and extract fills typed_fields.",
                channel,
            )


def selected_pages(n: int, req: OpenReadingRequest) -> list[int]:
    """0-based page indexes the request selects, clamped to the document's page count.

    A selection that misses every page raises instead of widening to the whole document. The
    widened set would upload pages the caller never chose to a hosted endpoint."""
    if req.pages is None:
        return list(range(n))
    idx: list[int] = []
    for rng in req.pages.ranges or []:
        end = min(rng.end or rng.start, n)
        idx += [p - 1 for p in range(rng.start, end + 1)]
    if req.pages.ranges and not idx:
        raise TerminalError(
            f"the page selection matches no page, and the document has {n} "
            f"page{'' if n == 1 else 's'}",
            backend_code="unsupported_input",
        )
    idx = idx or list(range(n))
    return sorted(set(idx[: req.pages.max_pages] if req.pages.max_pages else idx))
