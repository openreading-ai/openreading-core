"""Validate model-generated field objects before exposing them as structured document data."""

from __future__ import annotations

import json
import math
from typing import Any


def matches_schema(value: dict, schema: dict) -> bool:
    from jsonschema import Draft202012Validator
    from jsonschema.exceptions import SchemaError
    from referencing import Registry
    from referencing.exceptions import Unresolvable

    try:
        Draft202012Validator.check_schema(schema)
        # An empty registry resolves local references and makes no network requests.
        return Draft202012Validator(schema, registry=Registry()).is_valid(value)
    except (SchemaError, Unresolvable, RecursionError):
        return False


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
