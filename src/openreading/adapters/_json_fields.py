"""Normalize JSON field objects from chat models and report unavailable field citations."""

from __future__ import annotations

import json
import math
from typing import Any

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
