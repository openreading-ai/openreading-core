"""Exercise PDFium through a regular endpoint profile with an offline chat transport."""

import base64
import io
import json
import sys

import pytest
import respx
from PIL import Image
from pypdf import PdfWriter

import openreading
from openreading.adapters.openai_compatible import adapter
from openreading.types.errors import TerminalError


def _pdf():
    stream = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.add_blank_page(width=240, height=360).rotate(90)
    writer.write(stream)
    return stream.getvalue()


def _read():
    return openreading.run(
        _pdf(),
        mime_type="application/pdf",
        backend="vision",
        config={
            "version": 1,
            "providers": {
                "vision": {
                    "kind": "openai-compatible",
                    "base_url": "http://localhost:11434/v1",
                    "model": "test",
                    "pdf_dpi": 200,
                    "pdf_renderer": "pdfium",
                }
            },
        },
        pages={"ranges": [{"start": 2, "end": 2}]},
        extraction_schema={"instructions": "Read the name"},
    )


@respx.mock
def test_pdfium_keeps_page_selection_rotation_and_pixel_limit_without_mupdf(monkeypatch):
    monkeypatch.setitem(sys.modules, "pymupdf", None)
    monkeypatch.setattr(adapter, "_MAX_RENDER_PIXELS", 650_000)
    reply = {"choices": [{"message": {"content": '{"name":"X"}'}, "finish_reason": "stop"}]}
    chat = respx.post("http://localhost:11434/v1/chat/completions").respond(200, json=reply)
    result = _read()
    assert result["backend_raw"]["payload"]["pdf_render"] == [
        {"page": 2, "dpi": 197, "requested_dpi": 200}
    ]
    parts = json.loads(chat.calls.last.request.content)["messages"][0]["content"]
    (image,) = [part["image_url"]["url"] for part in parts if part["type"] == "image_url"]
    with Image.open(io.BytesIO(base64.b64decode(image.split(",")[1]))) as page:
        assert page.size == (985, 657)
    assert result["typed_fields"]["name"]["value"] == "X"


def test_pdfium_missing_never_falls_back(monkeypatch):
    monkeypatch.setitem(sys.modules, "pypdfium2", None)
    with pytest.raises(TerminalError, match="pypdfium2") as exc:
        _read()
    assert exc.value.backend_code == "missing_dependency"


@respx.mock
def test_text_extraction_sends_original_utf8_without_rasterization():
    reply = {"choices": [{"message": {"content": '{"name":"X"}'}, "finish_reason": "stop"}]}
    chat = respx.post("http://localhost:11434/v1/chat/completions").respond(200, json=reply)
    config = {
        "version": 1,
        "providers": {
            "local": {
                "kind": "openai-compatible",
                "base_url": "http://localhost:11434/v1",
                "model": "text",
            }
        },
    }
    text = "Ø 42 ±0.2\nLine two"
    kwargs = dict(
        mime_type="text/plain",
        backend="local",
        config=config,
        extraction_schema={"instructions": "Identify"},
    )
    result = openreading.run(text.encode(), **kwargs)
    parts = json.loads(chat.calls.last.request.content)["messages"][0]["content"]
    assert parts[1] == {"type": "text", "text": text}
    assert result["typed_fields"]["name"]["value"] == "X"
    assert not result["document"].get("page_count")
    with pytest.raises(TerminalError):
        openreading.run(text.encode(), pages={"ranges": [{"start": 1, "end": 1}]}, **kwargs)
    with pytest.raises(TerminalError):
        openreading.run(b"\xff", **kwargs)
    assert len(chat.calls) == 1
