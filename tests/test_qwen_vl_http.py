"""Real `_HttpxQwenClient` request-construction tests (respx, NO network).

The injected-fake tests in test_qwen_vl.py never exercise the real HTTP client — the OpenAI-
compatible chat body shape, the optional Bearer auth (qwen-vl is `auth="none"` by descriptor;
BYO endpoints are commonly unauthenticated), and the response-parsing boundary are only ever
proven against a hand-written fake. `chat()`'s own `r.json()["choices"][0]` is the identical
unguarded-access shape as `_HttpxAzureClient.analyze()`'s `r.headers["operation-location"]`
(both a direct index/key access on an assumed-present response field, no guard) — the same bug
class, just not yet named as its own finding. These tests pin the actual wire contract, mirroring
`test_reducto_http.py`'s shape.
"""

from __future__ import annotations

import json
from base64 import b64encode

import httpx
import pytest
import respx

from openreading.adapters.qwen_vl.adapter import QwenVLAdapter, _HttpxQwenClient
from openreading.types.errors import RetryableError, TerminalError
from openreading.types.request import OpenReadingRequest
from openreading.types.runtime import RunContext

_ENDPOINT = "http://localhost:8000/v1"
_OK = {"choices": [{"message": {"content": "<div>hi</div>"}, "finish_reason": "stop"}]}


@respx.mock
def test_extract_repeated_rows_in_one_request_with_original_page_numbers():
    pymupdf = pytest.importorskip("pymupdf")
    with pymupdf.open() as doc:
        for name in ("Alpha", "Excluded", "Omega"):
            doc.new_page().insert_text((40, 40), name)
        encoded = b64encode(doc.tobytes()).decode()
    rows = [{"label": "Alpha", "count": 2}, {"label": "Omega", "count": 4}]
    route = respx.post(f"{_ENDPOINT}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": json.dumps({"items": rows})}, "finish_reason": "stop"}
                ]
            },
        )
    )
    req = OpenReadingRequest.model_validate(
        {
            "document": {"bytes_base64": encoded, "mime_type": "application/pdf"},
            "backend": {"id": "qwen-vl"},
            "pages": {"ranges": [{"start": 1}, {"start": 3}]},
            "extraction_schema": {"json_schema": {"properties": {"items": {"type": "array"}}}},
        }
    )
    adapter = QwenVLAdapter(client=_HttpxQwenClient(_ENDPOINT), dpi=72)
    ctx = RunContext()
    result = adapter.normalize(adapter.submit(req, ctx), ctx, req)
    assert route.call_count == 1
    parts = json.loads(route.calls[0].request.content)["messages"][0]["content"]
    assert [p["type"] for p in parts] == ["text", "image_url", "text", "image_url", "text"]
    assert [parts[i]["text"] for i in (0, 2)] == ["Source page 1", "Source page 3"]
    assert result.document.page_count == 2
    assert result.typed_fields["items"].value == rows
    assert result.typed_fields["items"].citations is None


@respx.mock
def test_extraction_rejects_oversized_selection_before_any_rasterization(monkeypatch):
    pymupdf = pytest.importorskip("pymupdf")
    with pymupdf.open() as doc:
        for _ in range(30):
            doc.new_page(width=180, height=140)
        source = b64encode(doc.tobytes()).decode()
    req = OpenReadingRequest.model_validate(
        {
            "document": {"bytes_base64": source, "mime_type": "application/pdf"},
            "backend": {"id": "qwen-vl"},
            "extraction_schema": {"json_schema": {"type": "object"}},
        }
    )
    monkeypatch.setattr(
        pymupdf.Page,
        "get_pixmap",
        lambda *a, **kw: pytest.fail("rendered before checking selection"),
    )
    adapter = QwenVLAdapter(client=_HttpxQwenClient(_ENDPOINT))
    with pytest.raises(TerminalError, match="pages.max_pages") as exc:
        adapter.submit(req, RunContext())
    assert exc.value.backend_code == "doc_too_large"
    assert "30" in str(exc.value) and "8" in str(exc.value)
    assert len(respx.calls) == 0


@respx.mock
def test_operator_image_limit_checks_only_selected_pages():
    pymupdf = pytest.importorskip("pymupdf")
    with pymupdf.open() as doc:
        for _ in range(3):
            doc.new_page(width=180, height=140)
        source = b64encode(doc.tobytes()).decode()
    req = OpenReadingRequest.model_validate(
        {
            "document": {"bytes_base64": source, "mime_type": "application/pdf"},
            "backend": {"id": "qwen-vl"},
            "extraction_schema": {"json_schema": {"type": "object"}},
        }
    )
    adapter = QwenVLAdapter(client=_HttpxQwenClient(_ENDPOINT))
    ctx = RunContext(runtime={"max_images_per_request": "2"})
    with pytest.raises(TerminalError, match="pages.max_pages") as exc:
        adapter.submit(req, ctx)
    assert exc.value.backend_code == "doc_too_large"
    chosen = OpenReadingRequest.model_validate({**req.model_dump(), "pages": {"max_pages": 2}})
    route = respx.post(f"{_ENDPOINT}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]},
        )
    )
    job = adapter.submit(chosen, ctx)
    assert job.raw.payload["pages"][0]["source_pages"] == [1, 2]
    assert route.call_count == 1


@pytest.mark.parametrize("value", ["many", "0", "1.5", "-2"])
def test_invalid_image_limit_reports_configuration_error(value):
    req = OpenReadingRequest.model_validate(
        {
            "document": {"bytes_base64": "ZA==", "mime_type": "application/pdf"},
            "backend": {"id": "qwen-vl"},
            "extraction_schema": {"json_schema": {"type": "object"}},
        }
    )
    adapter = QwenVLAdapter(client=_HttpxQwenClient(_ENDPOINT))
    with pytest.raises(TerminalError, match="QWEN_VL_MAX_IMAGES_PER_REQUEST") as exc:
        adapter.submit(req, RunContext(runtime={"max_images_per_request": value}))
    assert exc.value.backend_code == "invalid_config"


@respx.mock
def test_chat_posts_openai_compatible_body_with_bearer_auth():
    route = respx.post(f"{_ENDPOINT}/chat/completions").mock(
        return_value=httpx.Response(200, json=_OK)
    )

    content, finish_reason = _HttpxQwenClient(_ENDPOINT, "test-key").chat(
        "data:image/png;base64,abc", "QwenVL HTML", "Qwen/Qwen3-VL-8B-Instruct"
    )

    req = route.calls.last.request
    assert req.headers.get("authorization") == "Bearer test-key"
    body = json.loads(req.content)
    assert body["model"] == "Qwen/Qwen3-VL-8B-Instruct"
    assert body["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,abc"}},
                {"type": "text", "text": "QwenVL HTML"},
            ],
        }
    ]
    assert content == "<div>hi</div>"
    assert finish_reason == "stop"


@respx.mock
def test_chat_without_api_key_omits_authorization_header():
    # descriptor declares auth="none" — a BYO endpoint is commonly unauthenticated; the client
    # must not send a bogus "Bearer None" header in that case.
    route = respx.post(f"{_ENDPOINT}/chat/completions").mock(
        return_value=httpx.Response(200, json=_OK)
    )

    _HttpxQwenClient(_ENDPOINT).chat("data:image/png;base64,abc", "prompt", "model-x")

    assert "authorization" not in route.calls.last.request.headers


@respx.mock
def test_chat_503_raises_retryable_with_fixed_retry_after():
    # cold-start signal: a self-hosted endpoint loading weights answers 503 while warming up.
    respx.post(f"{_ENDPOINT}/chat/completions").mock(return_value=httpx.Response(503))

    with pytest.raises(RetryableError) as exc_info:
        _HttpxQwenClient(_ENDPOINT, "test-key").chat("data:image/png;base64,abc", "p", "m")

    assert exc_info.value.backend_code == "503"
    assert exc_info.value.retry_after == 5.0


@respx.mock
def test_chat_401_raises_terminal_auth_rejected():
    respx.post(f"{_ENDPOINT}/chat/completions").mock(
        return_value=httpx.Response(401, text="invalid api key")
    )

    with pytest.raises(TerminalError) as exc_info:
        _HttpxQwenClient(_ENDPOINT, "bad-key").chat("data:image/png;base64,abc", "p", "m")

    assert exc_info.value.backend_code == "auth_rejected"


@respx.mock
def test_chat_empty_choices_raises_indexerror():
    # Malformed/incomplete response: `choice = r.json()["choices"][0]` assumes at least one
    # choice is always present with no guard — the same unguarded-access bug class this sprint's
    # finding names for `_HttpxAzureClient.analyze()`'s missing-header access. An OpenAI-compatible
    # server can legitimately answer 200 with an empty choices list (e.g. a content-filter path on
    # some servers) — pin today's actual behavior (an uncaught IndexError) rather than leaving it
    # untested.
    respx.post(f"{_ENDPOINT}/chat/completions").mock(
        return_value=httpx.Response(200, json={"choices": []})
    )

    with pytest.raises(IndexError):
        _HttpxQwenClient(_ENDPOINT, "test-key").chat("data:image/png;base64,abc", "p", "m")
