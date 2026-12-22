"""Hosted Claude extraction with adaptive thinking, using no network or real credentials."""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from openreading.adapters.anthropic_claude import AnthropicClaudeAdapter
from openreading.credentials import EnvCredentialBroker, build_run_context
from openreading.ledger.header import slim_request
from openreading.router import finalize
from openreading.types.enums import ResponseState
from openreading.types.errors import TerminalError
from openreading.types.request import OpenReadingRequest

MODEL = "claude-fable-5-2"
SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {
        "labels": {
            "type": "array",
            "items": {"type": "string"},
            "x-read-criticality": "critical",
        },
    },
    "required": ["labels"],
    "additionalProperties": False,
}


def request(schema=SCHEMA):
    return OpenReadingRequest.model_validate(
        {
            "backend": {"id": "anthropic-claude"},
            "document": {"bytes_base64": "JVBERi0=", "mime_type": "application/pdf"},
            "extraction_schema": {"json_schema": schema, "instructions": "Keep leading zeros."},
        }
    )


def context(adapter, req, **settings):
    broker = EnvCredentialBroker(
        environ={
            "ANTHROPIC_MODEL": MODEL,
            "ANTHROPIC_REASONING_EFFORT": "xhigh",
            "ANTHROPIC_MAX_TOKENS": "48000",
            "ANTHROPIC_API_KEY": "test",
            **settings,
        }
    )
    return build_run_context(req, adapter.descriptor, broker=broker, deadline_ms=3600000)


def message(text='{"labels":["01","Ø.125"]}', stop="end_turn"):
    return {
        "model": MODEL,
        "stop_reason": stop,
        "content": [{"type": "thinking", "thinking": "ignore"}, {"type": "text", "text": text}],
        "usage": {"input_tokens": 203, "output_tokens": 9000},
    }


def test_fable_single_and_batch_send_identical_json_contract():
    client = Mock()
    client.create.return_value = message()
    client.create_batch.return_value = {"id": "batch"}
    adapter = AnthropicClaudeAdapter(client)
    req = request()
    ctx = context(adapter, req)
    resp = finalize.normalize(adapter, finalize.submit(adapter, req, ctx), ctx, req)
    finalize.submit_many(adapter, [req], ctx)
    params = client.create.call_args.kwargs
    assert params == client.create_batch.call_args.args[0][0]["params"]
    assert params["model"] == MODEL and params["max_tokens"] == 48000
    assert "tool_choice" not in params and "tools" not in params
    assert params["output_config"]["effort"] == "xhigh"
    fmt = params["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["schema"]["properties"]["labels"] == {"type": "array", "items": {"type": "string"}}
    assert "$schema" not in fmt["schema"]
    assert req.extraction_schema.json_schema == SCHEMA
    doc, prompt = params["messages"][0]["content"]
    assert doc["type"] == "document" and "citations" not in doc
    assert "Keep leading zeros." in prompt["text"]
    assert resp.status.state == ResponseState.SUCCEEDED
    assert resp.typed_fields["labels"].value == ["01", "Ø.125"]
    assert resp.document.markdown is None and resp.document.text is None
    assert resp.usage.output_tokens == 9000


@pytest.mark.parametrize(
    ("text", "stop"),
    [
        ('{"labels":["partial"]}', "max_tokens"),
        ('{"labels":["no"]}', "refusal"),
        ('{"labels":[],"labels":[]}', "end_turn"),
        ('{"labels":[', "model_context_window_exceeded"),
        ("not JSON", "end_turn"),
    ],
)
def test_incomplete_json_or_refusals_cannot_be_trusted(text, stop):
    client = Mock()
    client.create.return_value = message(text, stop)
    adapter = AnthropicClaudeAdapter(client)
    req = finalize.strip_request(request())
    ctx = context(adapter, req)
    resp = adapter.normalize(adapter.submit(req, ctx), ctx, slim_request(req))
    assert resp.status.state == ResponseState.PARTIAL
    assert resp.typed_fields is None
    assert resp.document.markdown is None
    assert resp.warnings


@pytest.mark.parametrize(
    "settings",
    [
        {"ANTHROPIC_REASONING_EFFORT": "extra"},
        {"ANTHROPIC_MAX_TOKENS": "0"},
        {"ANTHROPIC_MAX_TOKENS": "unlimited"},
    ],
)
def test_bad_config_stops_before_billing(settings):
    client = Mock()
    adapter = AnthropicClaudeAdapter(client)
    req = finalize.strip_request(request())
    with pytest.raises(TerminalError, match="ANTHROPIC_"):
        adapter.submit(req, context(adapter, req, **settings))
    client.create.assert_not_called()


def test_open_schema_keeps_dynamic_fields_and_does_not_force_a_tool():
    client = Mock()
    client.create.return_value = message("No call")
    adapter = AnthropicClaudeAdapter(client)
    req = request({"type": "object", "additionalProperties": True})
    ctx = context(adapter, req, ANTHROPIC_MODEL="claude-opus-5-5")
    resp = adapter.normalize(adapter.submit(req, ctx), ctx, slim_request(req))
    params = client.create.call_args.kwargs
    assert "tool_choice" not in params
    assert params["output_config"] == {"effort": "xhigh"}
    assert params["tools"][0]["input_schema"]["additionalProperties"] is True
    assert "extract_fields" in params["messages"][0]["content"][1]["text"]
    assert resp.status.state == ResponseState.PARTIAL


def test_sdk_stream_uses_caller_timeout_and_returns_final_message(monkeypatch):
    anthropic = pytest.importorskip("anthropic")
    calls = {}

    @contextmanager
    def stream(**kwargs):
        calls.update(kwargs)
        yield SimpleNamespace(get_final_message=lambda: SimpleNamespace(to_dict=message))

    sdk = Mock()
    sdk.return_value.messages.stream = stream
    monkeypatch.setattr(anthropic, "Anthropic", sdk)
    adapter = AnthropicClaudeAdapter()
    req = finalize.strip_request(request())
    ctx = context(adapter, req)
    job = adapter.submit(req, ctx)
    assert sdk.call_args.kwargs["timeout"] == 3600
    assert sdk.call_args.kwargs["max_retries"] == 0
    assert calls["output_config"]["effort"] == "xhigh"
    assert job.raw.payload["stop_reason"] == "end_turn"


def test_native_batch_sdk_maps_out_of_order_json_to_sources(tmp_path, monkeypatch):
    """Use the actual SDK's batch encoder and JSONL decoder against an in-memory endpoint."""
    import json

    import httpx

    import openreading
    from openreading.testing.sample_pdf import build_sample_pdf

    anthropic = pytest.importorskip("anthropic")
    original = anthropic.Anthropic
    submitted = []
    endpoint = "https://api.anthropic.com/v1/messages/batches/msgbatch_test/results"

    def respond(req):
        if req.method == "POST":
            assert req.url.path == "/v1/messages/batches"
            submitted.extend(json.loads(req.content)["requests"])
            return httpx.Response(
                200, json={"id": "msgbatch_test", "processing_status": "in_progress"}
            )
        if str(req.url) == endpoint:
            lines = [
                {
                    "custom_id": "item-1",
                    "result": {"type": "succeeded", "message": message('{"labels":["02"]}')},
                },
                {
                    "custom_id": "item-0",
                    "result": {"type": "succeeded", "message": message('{"labels":["01"]}')},
                },
            ]
            return httpx.Response(
                200,
                content="".join(json.dumps(row) + "\n" for row in lines),
                headers={"content-type": "application/x-jsonl"},
            )
        assert req.url.path == "/v1/messages/batches/msgbatch_test"
        return httpx.Response(
            200, json={"id": "msgbatch_test", "processing_status": "ended", "results_url": endpoint}
        )

    def client(**kw):
        return original(**kw, http_client=httpx.Client(transport=httpx.MockTransport(respond)))

    monkeypatch.setattr(anthropic, "Anthropic", client)
    for name in ("a.pdf", "b.pdf"):
        (tmp_path / name).write_bytes(build_sample_pdf())
    broker = EnvCredentialBroker(
        environ={
            "ANTHROPIC_API_KEY": "test",
            "ANTHROPIC_MODEL": MODEL,
            "ANTHROPIC_REASONING_EFFORT": "xhigh",
            "ANTHROPIC_MAX_TOKENS": "48000",
        }
    )
    batch = openreading.run_batch(
        [str(tmp_path)],
        backend="anthropic-claude",
        operation="extract",
        extraction_schema={"json_schema": SCHEMA},
        broker=broker,
        deadline_ms=3600000,
    )
    assert [r["custom_id"] for r in submitted] == ["item-0", "item-1"]
    for row in submitted:
        params = row["params"]
        assert "tool_choice" not in params
        assert params["model"] == MODEL and params["max_tokens"] == 48000
        assert params["output_config"]["effort"] == "xhigh"
        assert params["output_config"]["format"]["type"] == "json_schema"
        assert params["messages"][0]["content"][0]["source"]["media_type"] == "application/pdf"
    assert batch["summary"]["succeeded"] == 2
    for item, expected in zip(batch["items"], ["01", "02"], strict=True):
        assert item["transport"] == "native"
        assert item["response"]["typed_fields"]["labels"]["value"] == [expected]
        assert item["response"]["usage"]["output_tokens"] == 9000


@pytest.mark.parametrize(
    "schema",
    [
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {"meta": {"type": "object"}},
        },
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {"tags": {"type": "array", "items": {"type": "string", "pattern": "^a"}}},
        },
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {"value": {"type": ["number", "null"]}},
        },
    ],
)
def test_tool_schema_never_silently_closes_or_drops_constraints(schema):
    client = Mock()
    client.create.return_value = message()
    adapter = AnthropicClaudeAdapter(client)
    req = request(schema)
    ctx = context(adapter, req)
    resp = adapter.normalize(adapter.submit(req, ctx), ctx, slim_request(req))
    assert client.create.call_args.kwargs["tools"][0]["input_schema"] == schema
    assert resp.status.state == ResponseState.PARTIAL
    assert not resp.typed_fields


def test_model_version_and_default_settings_on_parse():
    client = Mock()
    client.create.return_value = message("Transcription")
    adapter = AnthropicClaudeAdapter(client)
    req = request().model_copy(update={"extraction_schema": None})
    req.backend.version = MODEL
    ctx = build_run_context(
        req, adapter.descriptor, broker=EnvCredentialBroker(environ={"ANTHROPIC_MODEL": "other"})
    )
    job = adapter.submit(req, ctx)
    params = client.create.call_args.kwargs
    assert params["model"] == MODEL
    assert params["max_tokens"] == 8192
    assert "output_config" not in params
    assert params["messages"][0]["content"][0]["citations"] == {"enabled": True}
    assert adapter.normalize(job, ctx, slim_request(req)).document.markdown == "Transcription"
