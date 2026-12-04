"""Exercise the whole-original pagewise extraction API through a named visual provider."""

import base64
import json

import httpx
import pytest
import respx

import openreading
from openreading.testing.sample_pdf import build_scanned_pdf
from openreading.types.errors import TerminalError

URL = "http://localhost:11434/v1"
CONFIG = {
    "version": 1,
    "providers": {
        "visual": {
            "kind": "openai-compatible",
            "base_url": URL,
            "model": "chosen:vision",
        }
    },
}
SCHEMA = {"json_schema": {"type": "object", "properties": {"label": {"type": "string"}}}}
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def _extract(source, **options):
    return openreading.extract_pages(
        source, backend="visual", config=CONFIG, extraction_schema=SCHEMA, **options
    )


def _reply(value):
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {"content": json.dumps({"label": value})},
                    "finish_reason": "stop",
                }
            ]
        },
    )


@respx.mock
def test_every_source_page_number_and_selected_model_survive_a_failed_middle_page(tmp_path):
    path = tmp_path / "original.txt"
    path.write_bytes(build_scanned_pdf(3))
    route = respx.post(URL + "/chat/completions").mock(
        side_effect=[
            _reply("first"),
            httpx.Response(422, json={"error": {"message": "page refused"}}),
            _reply("last"),
        ]
    )
    report = _extract(path)
    assert report["page_count"] == 3
    assert [r["page_number"] for r in report["pages"]] == [1, 2, 3]
    first, middle, last = report["pages"]
    assert first["response"]["typed_fields"]["label"]["value"] == "first"
    assert "page refused" in middle["error"]["message"]
    assert last["response"]["typed_fields"]["label"]["value"] == "last"
    assert last["response"]["schema_check"]["valid"]
    assert not any(
        warning["code"].startswith("channel_unavailable")
        for warning in last["response"].get("warnings", [])
    )
    assert route.call_count == 3
    for n, call in enumerate(route.calls, 1):
        payload = json.loads(call.request.content)
        assert payload["model"] == "chosen:vision"
        parts = payload["messages"][0]["content"]
        labels = [p["text"] for p in parts if p.get("text", "").startswith("Source page")]
        assert labels == ([f"Source page {n}"] if n > 1 else [])
        assert sum(p["type"] == "image_url" for p in parts) == 1


@respx.mock
def test_single_original_image_has_one_schema_checked_result(tmp_path):
    route = respx.post(URL + "/chat/completions").mock(return_value=_reply("stamp"))
    path = tmp_path / "image.txt"
    path.write_bytes(PNG)
    report = _extract(path)
    assert report["page_count"] == route.call_count == 1
    assert report["pages"][0]["page_number"] == 1
    assert report["pages"][0]["response"]["backend"]["version"] == "chosen:vision"


@pytest.mark.parametrize("data", [b"", b"ordinary text", b"%PDF-broken"])
def test_unreadable_and_unsupported_sources_cannot_claim_zero_pages(data):
    with pytest.raises(TerminalError):
        _extract(data)


@respx.mock
def test_expired_document_deadline_accounts_for_every_page_without_sending_images():
    result = _extract(build_scanned_pdf(2), deadline_ms=0)
    assert [(r["page_number"], r["error"]["code"]) for r in result["pages"]] == [
        (1, "timeout"),
        (2, "timeout"),
    ]
    assert not respx.calls


@pytest.mark.parametrize("backend", ["", "strategy:main"])
def test_pagewise_read_requires_a_named_backend(backend):
    with pytest.raises(ValueError, match="named backend"):
        openreading.extract_pages(PNG, backend=backend, extraction_schema=SCHEMA)


def test_only_local_originals_are_accepted():
    with pytest.raises(ValueError, match="local original"):
        _extract("https://example.test/original.pdf")


def test_refuses_backend_without_range_selection_before_a_single_page_is_dispatched(monkeypatch):
    from openreading import api
    from openreading.types.errors import UnsupportedFeatureError

    original = api.prepare_named_backend

    def without_ranges(*args, **kwargs):
        adapter, request, context = original(*args, **kwargs)
        adapter.descriptor.capabilities.page_range_selection = False
        return adapter, request, context

    monkeypatch.setattr(api, "prepare_named_backend", without_ranges)
    with pytest.raises(UnsupportedFeatureError, match="page selection"):
        _extract(PNG)
