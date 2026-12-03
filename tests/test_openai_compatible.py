"""The `openai-compatible` provider-profile adapter, against respx-mocked chat-completions routes.

The real httpx client runs in every test here, with respx intercepting the transport, so no
socket is ever opened. The sample PDF is really rasterized, so the request body carries a real
PNG data URL. Generation is not deterministic, so the conformance cases say so.
"""

from __future__ import annotations

import base64
import json
from dataclasses import replace

import httpx
import pytest
import respx

from openreading.adapters.openai_compatible import OpenAICompatibleAdapter, ProviderProfile
from openreading.liveness import check_liveness
from openreading.router import finalize
from openreading.testing import ConformanceCase, check_adapter_conformance
from openreading.testing.sample_pdf import build_sample_pdf
from openreading.types import ResponseState
from openreading.types.errors import RetryableError, TerminalError
from openreading.types.liveness import LivenessStatus
from openreading.types.request import OpenReadingRequest
from openreading.types.runtime import ResolvedCredentials, RunContext

pytest.importorskip("pymupdf", reason="pymupdf (rasterizer) not installed")

BASE = "https://llm.example.test/v1"
CHAT = f"{BASE}/chat/completions"
KEYED = ProviderProfile(
    name="example-llm", base_url=BASE, model="vision-1", key_env="EXAMPLE_LLM_API_KEY"
)
KEYLESS = ProviderProfile(name="local-llm", base_url=BASE, model="llava")
PDF_B64 = base64.b64encode(build_sample_pdf()).decode()
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


def _reply(content: str | None, finish: str = "stop", **message) -> dict:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content, **message},
                "finish_reason": finish,
            }
        ],
        "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
    }


MARKDOWN = "# Invoice\n\n| Item | Total |\n| --- | --- |\n| Widget | 10 |\n"


def _req(**over) -> OpenReadingRequest:
    body = {
        "document": {"bytes_base64": PDF_B64, "mime_type": "application/pdf"},
        "backend": {"id": KEYED.name},
        "pages": {"ranges": [{"start": 1, "end": 1}]},
    }
    body.update(over)
    return OpenReadingRequest.model_validate(body)


def _ctx(key: str | None = "sk-test-key") -> RunContext:
    creds = ResolvedCredentials(values={"api_key": key}, source="env") if key else None
    return RunContext(credentials=creds)


def _run(adapter, req, ctx=None):
    ctx = ctx or _ctx()
    return adapter.normalize(adapter.submit(req, ctx), ctx, req)


def _sent(route) -> dict:
    return json.loads(route.calls.last.request.content)


# --- descriptor -------------------------------------------------------------------------------


def test_keyed_profile_declares_its_key_env_as_the_only_secret():
    from openreading import schemas

    desc = OpenAICompatibleAdapter(KEYED).descriptor
    schemas.validate_descriptor(desc.to_schema_dict())
    assert desc.id == "example-llm"
    assert [(f.key, f.env, f.secret, f.required) for f in desc.credentials_spec] == [
        ("api_key", ["EXAMPLE_LLM_API_KEY"], True, True)
    ]
    assert desc.config_spec == []
    assert desc.type.value == "hosted_api"
    assert desc.signup_url == "https://llm.example.test"
    assert desc.runtime.version_pin == "vision-1"
    assert desc.output.channels.block_confidence.value == "X"


def test_keyless_profile_declares_no_credentials():
    desc = OpenAICompatibleAdapter(KEYLESS).descriptor
    assert desc.credentials_spec == []
    assert desc.type.value == "self_hosted_model"
    assert desc.signup_url is None
    assert desc.provisioning.auth == "none"


# --- conformance --------------------------------------------------------------------------------


@respx.mock
def test_conforms_in_both_modes_with_fresh_instances():
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(MARKDOWN)))
    check_adapter_conformance(
        OpenAICompatibleAdapter(KEYED),
        [ConformanceCase(request=_req(), ctx=_ctx(), deterministic=False, label="parse")],
        strict_checks={"C1", "C6", "C10"},
        adapter_factory=lambda: OpenAICompatibleAdapter(KEYED),
    )
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply('{"total": 10}')))
    extract = _req(
        extraction_schema={"json_schema": {"type": "object", "properties": {"total": {}}}},
        outputs={"typed_fields": True},
    )
    check_adapter_conformance(
        OpenAICompatibleAdapter(KEYED),
        [ConformanceCase(request=extract, ctx=_ctx(), deterministic=False, label="extract")],
        strict_checks={"C1", "C6", "C10"},
        adapter_factory=lambda: OpenAICompatibleAdapter(KEYED),
    )


# --- parse ------------------------------------------------------------------------------------


@respx.mock
def test_parse_sends_one_image_call_per_page_and_returns_markdown():
    route = respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(MARKDOWN)))
    resp = _run(OpenAICompatibleAdapter(KEYED), _req())
    assert route.call_count == 1
    sent = _sent(route)
    assert set(sent) == {"model", "messages"}  # the smallest body most endpoints accept
    assert sent["model"] == "vision-1"
    parts = sent["messages"][0]["content"]
    assert parts[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert route.calls.last.request.headers["authorization"] == "Bearer sk-test-key"
    d = resp.to_schema_dict()
    assert d["document"]["markdown"] == MARKDOWN
    assert "|" not in d["document"]["text"]
    assert d["document"]["pages"][0]["page_number"] == 1
    assert d["usage"] == {"input_tokens": 120, "output_tokens": 30}
    assert d["backend"]["id"] == "example-llm" and d["backend"]["version"] == "vision-1"
    assert {w["field"] for w in d["warnings"]} == {"blocks"}  # requested by default, never made
    assert "confidence" not in json.dumps(d["document"])


@pytest.mark.parametrize("dpi,orientation", [(288, "preserve"), (150, "auto"), (72, "auto")])
def test_render_limit_checks_integer_pixels_before_either_raster(monkeypatch, dpi, orientation):
    import pymupdf

    from openreading.adapters.openai_compatible import adapter as provider

    # The fractional area is below 20,000; the rendered raster is 101 by 200.
    with pymupdf.open() as doc:
        doc.new_page(width=100.1 * 72 / dpi, height=199.4 * 72 / dpi)
        req = _req(
            document={
                "bytes_base64": base64.b64encode(doc.tobytes()).decode(),
                "mime_type": "application/pdf",
            }
        )
    monkeypatch.setattr(provider, "_MAX_RENDER_PIXELS", 20_000)
    monkeypatch.setattr(
        pymupdf.Page, "get_pixmap", lambda *a, **kw: pytest.fail("allocated pixels")
    )
    profile = replace(KEYED, pdf_dpi=dpi, pdf_orientation=orientation)
    with pytest.raises(TerminalError, match="32 megapixels") as exc:
        OpenAICompatibleAdapter(profile).submit(req, _ctx())
    assert exc.value.backend_code == "render_limit"


@pytest.mark.parametrize("dpi", [72, 150])
@respx.mock
def test_preserved_pdf_at_or_below_default_dpi_retains_original_render_path(monkeypatch, dpi):
    from openreading.adapters.openai_compatible import adapter as provider

    monkeypatch.setattr(provider, "_MAX_RENDER_PIXELS", 1)
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(MARKDOWN)))
    result = _run(OpenAICompatibleAdapter(replace(KEYED, pdf_dpi=dpi)), _req())
    assert result.document.markdown == MARKDOWN


@respx.mock
def test_parse_keeps_source_page_numbers_under_subsetting():
    pdf = build_sample_pdf()
    import pymupdf

    doc = pymupdf.open(stream=pdf, filetype="pdf")
    if doc.page_count < 2:
        doc.insert_page(-1, text="second page")
    two_pages = base64.b64encode(doc.tobytes()).decode()
    doc.close()
    route = respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply("page")))
    req = _req(
        document={"bytes_base64": two_pages, "mime_type": "application/pdf"},
        pages={"ranges": [{"start": 2, "end": 2}]},
    )
    resp = _run(OpenAICompatibleAdapter(KEYED), req)
    assert route.call_count == 1
    assert [p.page_number for p in resp.document.pages] == [2]


@respx.mock
def test_page_selection_outside_the_document_sends_nothing():
    # Falling back to every page would upload pages the caller never selected.
    route = respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(MARKDOWN)))
    req = _req(pages={"ranges": [{"start": 50, "end": 60}]})
    with pytest.raises(TerminalError, match=r"has \d+ page") as exc:
        OpenAICompatibleAdapter(KEYED).submit(req, _ctx())
    assert exc.value.backend_code == "unsupported_input"
    assert route.call_count == 0


@respx.mock
def test_keyless_profile_sends_no_authorization_header():
    route = respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(MARKDOWN)))
    _run(OpenAICompatibleAdapter(KEYLESS), _req(), ctx=RunContext())
    assert "authorization" not in route.calls.last.request.headers


@respx.mock
def test_image_document_is_sent_as_one_page():
    route = respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply("hello")))
    req = _req(
        document={"bytes_base64": base64.b64encode(PNG_1PX).decode(), "mime_type": "image/jpg"},
        pages=None,
    )
    resp = _run(OpenAICompatibleAdapter(KEYED), req)
    url = _sent(route)["messages"][0]["content"][1]["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,")
    assert resp.document.page_count == 1


@respx.mock
def test_image_outside_selected_pages_sends_nothing():
    req = _req(
        document={"bytes_base64": base64.b64encode(PNG_1PX).decode(), "mime_type": "image/png"},
        pages={"ranges": [{"start": 2, "end": 2}]},
    )
    with pytest.raises(TerminalError, match="selection matches no page"):
        OpenAICompatibleAdapter(KEYED).submit(req, _ctx())
    assert not respx.calls


@respx.mock
def test_expired_budget_stops_before_rendering(monkeypatch):
    adapter = OpenAICompatibleAdapter(KEYLESS)
    monkeypatch.setattr(adapter, "_render", lambda *args: pytest.fail("rendered after deadline"))
    with pytest.raises(RetryableError) as failure:
        adapter.submit(_req(), RunContext(deadline_ms=0))
    assert failure.value.backend_code == "timeout"
    assert not respx.calls


@respx.mock
@pytest.mark.parametrize(
    ("budget", "page_seconds", "timeout_on_second", "expected_timeouts", "returned_pages"),
    [
        (None, 75.0, False, [300, 300], 2),
        (1000, 0.75, False, [1, 0.25], 2),
        (120000, 130.0, False, [120], 1),
        (1000, 0.75, True, [1, 0.25], 1),
    ],
)
def test_pages_keep_completed_replies_and_observe_explicit_budgets(
    monkeypatch, budget, page_seconds, timeout_on_second, expected_timeouts, returned_pages
):
    from openreading.adapters.openai_compatible import adapter as module
    from openreading.adapters.registry import profile_scope
    from openreading.api import run_request

    now = [10.0]
    monkeypatch.setattr(module, "monotonic", lambda: now[0], raising=False)
    timeouts = []

    def reply(request):
        timeouts.append(request.extensions["timeout"]["read"])
        now[0] += page_seconds
        if timeout_on_second and len(timeouts) == 2:
            raise httpx.ReadTimeout("page timed out", request=request)
        return httpx.Response(200, json=_reply("page"))

    respx.post(CHAT).mock(side_effect=reply)
    req = _req(backend={"id": KEYLESS.name}, pages=None)
    with profile_scope({KEYLESS.name: KEYLESS}):
        resp = run_request(req, deadline_ms=budget)
    assert timeouts == pytest.approx(expected_timeouts)
    assert [p["page_number"] for p in resp["document"]["pages"]] == list(
        range(1, returned_pages + 1)
    )
    assert resp["usage"]["input_tokens"] == 120 * returned_pages
    assert resp["status"]["state"] == ("succeeded" if returned_pages == 2 else "partial")
    if returned_pages < 2:
        assert any("deadline" in w["message"] for w in resp["warnings"])


@respx.mock
def test_truncated_reply_is_partial_with_a_warning():
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(MARKDOWN, "length")))
    resp = _run(OpenAICompatibleAdapter(KEYED), _req())
    assert resp.status.state is ResponseState.PARTIAL
    assert any(w.code == "output_truncated" for w in resp.warnings or [])


def test_slow_response_chunks_stop_at_the_call_budget(monkeypatch):
    from openreading.adapters import _http
    from openreading.adapters.openai_compatible import adapter as module

    now = [0.0]
    chunks = []
    monkeypatch.setattr(module, "monotonic", lambda: now[0])

    class SlowReply(httpx.SyncByteStream):
        def __iter__(self):
            for part in (b'{"choices":', b"[", b'{"message":{"content":"page"}}]}'):
                now[0] += 0.6
                chunks.append(part)
                yield part

    transport = httpx.MockTransport(lambda req: httpx.Response(200, stream=SlowReply()))
    monkeypatch.setattr(
        _http, "build_httpx_client", lambda **kw: httpx.Client(transport=transport, **kw)
    )
    with pytest.raises(RetryableError) as failure:
        OpenAICompatibleAdapter(KEYLESS).submit(_req(), RunContext(deadline_ms=1000))
    assert failure.value.backend_code == "timeout"
    assert len(chunks) == 2


@respx.mock
def test_disabled_outputs_suppress_channels_and_keep_backend_raw():
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(MARKDOWN)))
    req = _req(
        outputs={"markdown": False, "text": False, "blocks": False, "include_backend_raw": True}
    )
    resp = _run(OpenAICompatibleAdapter(KEYED), req)
    assert resp.document.markdown is None and resp.document.text is None
    assert not resp.warnings
    assert resp.backend_raw is not None and resp.backend_raw.payload["mode"] == "parse"


@respx.mock
def test_table_cells_request_is_warned_not_fabricated():
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(MARKDOWN)))
    resp = _run(OpenAICompatibleAdapter(KEYED), _req(outputs={"tables": "cells"}))
    assert any(w.field == "table_cells" for w in resp.warnings or [])


# --- extract ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pages", "labels"),
    [
        (None, ["Source page 1", "Source page 2"]),
        ({"ranges": [{"start": 2, "end": 2}]}, ["Source page 2"]),
    ],
)
@respx.mock
def test_extract_labels_each_selected_image_with_its_original_page(pages, labels):
    route = respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply('{"value":"x"}')))
    _run(
        OpenAICompatibleAdapter(KEYED),
        _req(extraction_schema={"instructions": "Read the values"}, pages=pages),
    )
    parts = _sent(route)["messages"][0]["content"][1:]
    assert [p["text"] for p in parts if p["type"] == "text"] == labels
    assert [p["type"] for p in parts] == ["text", "image_url"] * len(labels)


@respx.mock
def test_extract_sends_json_schema_response_format_and_returns_typed_fields():
    schema = {"type": "object", "properties": {"total": {"type": "number"}}}
    route = respx.post(CHAT).mock(
        return_value=httpx.Response(200, json=_reply('```json\n{"total": 10}\n```'))
    )
    req = _req(
        extraction_schema={"json_schema": schema, "instructions": "Read the invoice."},
        outputs={"typed_fields": True},
    )
    resp = _run(OpenAICompatibleAdapter(KEYED), req)
    sent = _sent(route)
    assert sent["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "extraction", "schema": schema},
    }
    assert sent["messages"][0]["content"][0]["text"].startswith("Read the invoice.")
    assert resp.typed_fields["total"].value == 10
    assert resp.document.markdown is None
    fields = {w.field for w in resp.warnings or []}
    assert {"markdown", "text"} <= fields


@respx.mock
def test_extract_with_instructions_only_asks_for_a_json_object():
    route = respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply('{"a": 1}')))
    resp = _run(OpenAICompatibleAdapter(KEYED), _req(extraction_schema={"instructions": "fields"}))
    assert _sent(route)["response_format"] == {"type": "json_object"}
    assert resp.typed_fields["a"].value == 1


@pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "1e1000"])
@respx.mock
def test_nonfinite_model_numbers_cannot_succeed_as_document_data(token):
    respx.post(CHAT).mock(
        return_value=httpx.Response(200, json=_reply('{"rows":[{"value":' + token + "}]}"))
    )
    resp = _run(
        OpenAICompatibleAdapter(KEYED), _req(extraction_schema={"instructions": "Read values"})
    )
    assert resp.status.state is ResponseState.PARTIAL
    assert not resp.typed_fields


@respx.mock
def test_extract_reply_that_is_not_json_is_partial():
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply("sorry, no")))
    resp = _run(OpenAICompatibleAdapter(KEYED), _req(extraction_schema={"instructions": "x"}))
    assert resp.status.state is ResponseState.PARTIAL
    assert resp.status.error is not None and resp.status.error.code == "backend_validation"
    assert resp.typed_fields is None


@respx.mock
@pytest.mark.parametrize(("reply", "state"), [("{}", "succeeded"), ("sorry, no", "partial")])
def test_a_reply_with_no_fields_still_yields_a_valid_checked_response(reply, state):
    # A response must carry at least one channel. With no fields and no text, the check's
    # empty typed_fields is the channel, and it reports every field missing.
    from openreading import schemas
    from openreading.router import finalize

    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(reply)))
    schema = {"type": "object", "properties": {"total": {"type": "number"}}}
    req = _req(extraction_schema={"json_schema": schema})
    adapter, ctx = OpenAICompatibleAdapter(KEYED), _ctx()
    resp = finalize.finalize_response(adapter, finalize.submit(adapter, req, ctx), ctx, req)
    out = resp.to_schema_dict()
    schemas.validate_response(out)
    assert out["status"]["state"] == state
    assert out["typed_fields"] == {}
    assert [(f["path"], f["status"]) for f in out["schema_check"]["fields"]] == [
        ("total", "missing")
    ]


@pytest.mark.parametrize(
    ("schema", "reply", "valid"),
    [
        ({"required": ["total"]}, {}, False),
        ({"type": "unknown-type"}, {"total": 42}, False),
        ({"$ref": "#"}, {"total": 42}, False),
        ({"properties": {"total": {"type": "number"}}}, {"total": "private text"}, False),
        (
            {
                "$defs": {"number": {"type": "number"}},
                "properties": {"total": {"$ref": "#/$defs/number"}},
            },
            {"total": 42},
            True,
        ),
        ({"$ref": "https://schema.example.test/total"}, {"total": 42}, False),
    ],
)
@respx.mock
def test_extraction_keeps_a_json_object_and_the_shared_check_reports_it(schema, reply, valid):
    """D5: a non-conforming JSON object is SUCCEEDED with its fields, and the router's shared
    check reports the mismatch offline (no network for a remote `$ref`)."""
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(json.dumps(reply))))
    adapter = OpenAICompatibleAdapter(KEYED)
    req = _req(extraction_schema={"json_schema": schema})
    ctx = _ctx()
    response = finalize.finalize_response(adapter, finalize.submit(adapter, req, ctx), ctx, req)
    assert response.status.state is ResponseState.SUCCEEDED
    assert response.status.error is None
    assert response.schema_check is not None
    assert response.schema_check.valid is valid
    if reply:
        assert response.typed_fields["total"].value == reply["total"]
    else:
        assert response.typed_fields == {}  # asked for fields, got none: an empty map


# --- failures ---------------------------------------------------------------------------------


def test_missing_key_is_no_credentials():
    with pytest.raises(TerminalError) as ei:
        OpenAICompatibleAdapter(KEYED).submit(_req(), RunContext())
    assert ei.value.backend_code == "no_credentials"
    assert "EXAMPLE_LLM_API_KEY" in str(ei.value)


@respx.mock
def test_model_that_refuses_images_fails_the_call_with_a_terminal_error():
    respx.post(CHAT).mock(
        return_value=httpx.Response(
            400, json={"error": {"message": "model does not support image input"}}
        )
    )
    with pytest.raises(TerminalError) as ei:
        OpenAICompatibleAdapter(KEYED).submit(_req(), _ctx())
    assert ei.value.backend_code == "http_400"
    assert "image input" in str(ei.value)


@pytest.mark.parametrize(
    ("status", "body", "kind", "code"),
    [
        (401, {"error": {"message": "bad key"}}, TerminalError, "auth_rejected"),
        (403, b"forbidden", TerminalError, "auth_rejected"),
        (429, {"error": "slow down"}, RetryableError, "http_429"),
    ],
)
@respx.mock
def test_http_errors_map_to_the_taxonomy(status, body, kind, code):
    if isinstance(body, bytes):
        response = httpx.Response(status, content=body)
    else:
        response = httpx.Response(status, json=body)
    respx.post(CHAT).mock(return_value=response)
    with pytest.raises(kind) as ei:
        OpenAICompatibleAdapter(KEYED).submit(_req(), _ctx())
    assert ei.value.backend_code == code


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        ({"choices": []}, "malformed_response"),
        (_reply(None, refusal="I can't help with that."), "model_refused"),
        (_reply(None), "malformed_response"),
    ],
)
@respx.mock
def test_unusable_replies_fail_the_call(reply, code):
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=reply))
    with pytest.raises(TerminalError) as ei:
        OpenAICompatibleAdapter(KEYED).submit(_req(), _ctx())
    assert ei.value.backend_code == code


@respx.mock
def test_transport_failure_is_mapped():
    respx.post(CHAT).mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(TerminalError) as ei:
        OpenAICompatibleAdapter(KEYED).submit(_req(), _ctx())
    assert ei.value.backend_code == "ConnectError"


@pytest.mark.parametrize(
    ("document", "code"),
    [
        (
            {"bytes_base64": base64.b64encode(b"plain words").decode(), "mime_type": "text/plain"},
            "unsupported_input",
        ),
        ({"url": "https://example.test/a.pdf"}, "unsupported_input"),
    ],
)
def test_unreadable_inputs_are_refused(document, code):
    with pytest.raises(TerminalError) as ei:
        OpenAICompatibleAdapter(KEYED).submit(_req(document=document), _ctx())
    assert ei.value.backend_code == code


def test_corrupt_pdf_is_a_rasterization_failure():
    bad = base64.b64encode(b"%PDF-1.7 not really").decode()
    with pytest.raises(TerminalError) as ei:
        OpenAICompatibleAdapter(KEYED).submit(
            _req(document={"bytes_base64": bad, "mime_type": "application/pdf"}), _ctx()
        )
    assert "rasterization failed" in str(ei.value)


def test_path_document_is_read(tmp_path):
    class _Fake:
        def __init__(self):
            self.bodies = []

        def chat(self, body):
            self.bodies.append(body)
            return _reply("x")

    p = tmp_path / "a.pdf"
    p.write_bytes(build_sample_pdf())
    fake = _Fake()
    adapter = OpenAICompatibleAdapter(KEYED, client=fake)
    assert adapter.health().ready is True
    resp = _run(adapter, _req(document={"path": str(p)}, pages=None), ctx=RunContext())
    assert len(fake.bodies) == resp.document.page_count


def test_report_cost_needs_observed_usage():
    adapter = OpenAICompatibleAdapter(KEYED)
    job = adapter.new_job(adapter.descriptor.wait_modes[0])
    with pytest.raises(ValueError, match="usage"):
        adapter.report_cost(job)


@pytest.mark.parametrize(
    ("first", "last", "expected"),
    [
        ({"prompt_tokens": 3, "completion_tokens": 2}, {}, (None, None, None)),
        ({"total_tokens": 4}, {"total_tokens": 3}, (None, None, 7)),
        (
            {"prompt_tokens": 0, "completion_tokens": 0},
            {"prompt_tokens": 0, "total_tokens": 2},
            (0, None, 2),
        ),
    ],
)
@respx.mock
def test_metering_requires_a_count_for_every_page(first, last, expected):
    respx.post(CHAT).mock(
        side_effect=[
            httpx.Response(200, json={**_reply("page"), "usage": usage}) for usage in (first, last)
        ]
    )
    adapter = OpenAICompatibleAdapter(KEYLESS)
    req = _req(pages=None)
    job = adapter.submit(req, RunContext())
    response = adapter.normalize(job, RunContext(), req)
    assert (response.usage.input_tokens, response.usage.output_tokens) == expected[:2]
    if expected[2] is None:
        from openreading.router.cost import apply_cost_report

        metered = apply_cost_report(adapter, job, response)
        assert metered.status.state is ResponseState.SUCCEEDED
        assert "cost_unavailable" in {warning.code for warning in metered.warnings}
    else:
        assert adapter.report_cost(job).native_quantity == expected[2]


@respx.mock
def test_report_cost_after_a_run():
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(MARKDOWN)))
    adapter = OpenAICompatibleAdapter(KEYED)
    job = adapter.submit(_req(), _ctx())
    report = adapter.report_cost(job)
    assert (report.native_unit, report.native_quantity) == ("token", 150.0)


def test_health_without_a_client_reports_the_endpoint():
    health = OpenAICompatibleAdapter(KEYED).health()
    assert health.ready is True and "endpoint" in (health.detail or "")


# --- liveness ---------------------------------------------------------------------------------


@respx.mock
def test_probe_is_live_when_models_answers(monkeypatch):
    monkeypatch.setenv("OPENREADING_PROVIDER_ORIGINS", BASE)
    monkeypatch.setenv("EXAMPLE_LLM_API_KEY", "sk-probe")
    route = respx.get(f"{BASE}/models").mock(
        return_value=httpx.Response(200, json={"data": [{"id": "vision-1"}]})
    )
    report = check_liveness(OpenAICompatibleAdapter(KEYED))
    assert report.status is LivenessStatus.LIVE and report.version == "vision-1"
    assert route.calls.last.request.headers["authorization"] == "Bearer sk-probe"


@respx.mock
def test_probe_reports_a_rejected_key_by_its_variable(monkeypatch):
    monkeypatch.setenv("OPENREADING_PROVIDER_ORIGINS", BASE)
    monkeypatch.setenv("EXAMPLE_LLM_API_KEY", "sk-wrong")
    respx.get(f"{BASE}/models").mock(return_value=httpx.Response(401, json={"error": "no"}))
    report = check_liveness(OpenAICompatibleAdapter(KEYED))
    assert report.status is LivenessStatus.UNAUTHORIZED
    assert "EXAMPLE_LLM_API_KEY" in report.detail
    assert "sk-wrong" not in report.detail


@respx.mock
def test_keyless_probe_sends_no_key():
    route = respx.get(f"{BASE}/models").mock(
        return_value=httpx.Response(200, json={"data": [{"id": KEYLESS.model}]})
    )
    report = check_liveness(OpenAICompatibleAdapter(KEYLESS))
    assert report.status is LivenessStatus.LIVE
    assert "authorization" not in route.calls.last.request.headers


@pytest.mark.parametrize(
    ("models", "status", "version"),
    [
        ({"data": [{"id": "another-model"}], "has_more": True}, LivenessStatus.LIVE, None),
        ({"data": [{"id": "llava:latest"}]}, LivenessStatus.LIVE, "llava:latest"),
        (["llava"], LivenessStatus.LIVE, "llava"),
        ({}, LivenessStatus.ERROR, None),
    ],
)
@respx.mock
def test_probe_distinguishes_reachability_from_a_listed_model(models, status, version):
    respx.get(f"{BASE}/models").mock(return_value=httpx.Response(200, json=models))
    report = check_liveness(OpenAICompatibleAdapter(KEYLESS))
    assert report.status is status
    assert report.version == version
    if status is LivenessStatus.LIVE and version is None:
        assert "not listed" in report.detail


# --- live -------------------------------------------------------------------------------------


@pytest.mark.live
def test_live_parse_against_the_openai_api():  # pragma: no cover - keyed live lane only
    """One page through api.openai.com, gated on OPENAI_API_KEY. It skips cleanly without it."""
    import os

    if not os.environ.get("OPENAI_API_KEY"):
        pytest.skip("OPENAI_API_KEY not set")
    profile = ProviderProfile(
        name="openai-live",
        base_url="https://api.openai.com/v1",
        model="gpt-4.1-mini",
        key_env="OPENAI_API_KEY",
    )
    resp = _run(OpenAICompatibleAdapter(profile), _req(), ctx=_ctx(os.environ["OPENAI_API_KEY"]))
    assert resp.document.markdown


@respx.mock
def test_requested_citations_identify_unique_printed_pairs_on_selected_rotated_page():
    import pymupdf

    with pymupdf.open() as doc:
        doc.new_page().insert_text((24, 64), "Item reference: alternate")
        page = doc.new_page(width=360, height=480)
        page.insert_text((24, 64), "Item reference: A-275")
        page.insert_text((24, 96), "Set size = 4")
        page.set_rotation(90)
        expected = page.search_for("Set size = 4")[0] * page.rotation_matrix
        display_width, display_height = page.rect.width, page.rect.height
        pdf_bytes = doc.tobytes()
    fields = {"part": "A-275", "setSize": 4}
    req = _req(
        document={
            "bytes_base64": base64.b64encode(pdf_bytes).decode(),
            "mime_type": "application/pdf",
        },
        pages={"ranges": [{"start": 2, "end": 2}]},
        extraction_schema={
            "citations": True,
            "json_schema": {
                "properties": {
                    "part": {"title": "Item reference", "type": "string"},
                    "setSize": {"type": "integer"},
                }
            },
        },
    )
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(json.dumps(fields))))
    resp = _run(OpenAICompatibleAdapter(KEYED), req)
    assert resp.status.state is ResponseState.SUCCEEDED
    assert resp.typed_fields["part"].citations[0].text == "Item reference: A-275"
    cite = resp.typed_fields["setSize"].citations[0]
    assert cite.page == cite.bbox.page == 2
    assert cite.text == "Set size = 4"
    assert [cite.bbox.x, cite.bbox.y, cite.bbox.w, cite.bbox.h] == pytest.approx(
        [
            expected.x0 / display_width,
            expected.y0 / display_height,
            expected.width / display_width,
            expected.height / display_height,
        ]
    )
    assert not any(w.code == "field_citation_unavailable" for w in resp.warnings or [])
    req.extraction_schema.citations = False
    assert _run(OpenAICompatibleAdapter(KEYED), req).typed_fields["part"].citations is None


@respx.mock
def test_requested_citations_abstain_when_print_does_not_corroborate_returned_field():
    import pymupdf

    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((24, 64), "Count: 4")
        page.insert_text((24, 96), "Unit price: 150")
        page.insert_text((24, 128), "Amount: 10")
        page.insert_text((24, 160), "Maker: hidden", render_mode=3)
        page.insert_text((24, 192), "SKU: keep private")
        page.draw_rect((45, 183, 119, 194), fill=(0, 0, 0))
        page.insert_text((24, 218), "Grade: redact")
        page.add_redact_annot((61, 204, 100, 222))
        doc.new_page().insert_text((24, 64), "Count: 5")
        pdf_bytes = doc.tobytes()
    fields = {
        "count": 4,
        "quantity": 150,
        "price": 50,
        "total": 10,
        "cost": 10,
        "maker": "hidden",
        "sku": "keep private",
        "grade": "redact",
        "details": [{"line": 1}],
        "missing": None,
    }
    props = dict.fromkeys(fields, {})
    props.update(total={"title": "Amount"}, cost={"title": "Amount"}, price={"title": "Unit price"})
    req = _req(
        document={
            "bytes_base64": base64.b64encode(pdf_bytes).decode(),
            "mime_type": "application/pdf",
        },
        pages=None,
        extraction_schema={"citations": True, "json_schema": {"properties": props}},
    )
    respx.post(CHAT).mock(return_value=httpx.Response(200, json=_reply(json.dumps(fields))))
    resp = _run(OpenAICompatibleAdapter(KEYED), req)
    assert {k: field.value for k, field in resp.typed_fields.items()} == fields
    assert all(field.citations is None for field in resp.typed_fields.values())
    assert {w.field for w in resp.warnings if w.code == "field_citation_unavailable"} == {
        f"typed_fields.{k}.citations" for k in fields if k != "missing"
    }


@respx.mock
def test_image_only_extraction_never_promotes_model_evidence_to_verified_citation():
    req = _req(
        document={"bytes_base64": base64.b64encode(PNG_1PX).decode(), "mime_type": "image/png"},
        extraction_schema={
            "citations": True,
            "json_schema": {
                "properties": {"quantity": {"type": "integer"}, "quote": {"type": "string"}}
            },
        },
    )
    respx.post(CHAT).mock(
        return_value=httpx.Response(200, json=_reply('{"quantity":4,"quote":"Quantity: 4"}'))
    )
    fields = _run(OpenAICompatibleAdapter(KEYED), req).typed_fields
    assert fields["quantity"].citations is None and fields["quote"].citations is None
