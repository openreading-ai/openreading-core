"""Public DXF reads preserve the same native handles for files and uploaded bytes."""

import hashlib
import sys

import pytest

from openreading import route, run, run_batch, schemas
from openreading.adapters.registry import make_adapter
from openreading.liveness import check_liveness
from openreading.types.errors import TerminalError, UnsupportedFeatureError
from openreading.types.liveness import LivenessStatus


@pytest.fixture
def drawing(tmp_path):
    import ezdxf

    path = tmp_path / "sample.dxf"
    doc = ezdxf.new()
    note = doc.modelspace().add_text("Review sample outline")
    circle = doc.modelspace().add_circle(center=(2, 3), radius=4)
    doc.saveas(path)
    return path, note.dxf.handle, circle.dxf.handle


def test_entity_handles_survive_file_and_byte_reads(drawing):
    path, text_handle, circle_handle = drawing
    data = path.read_bytes()
    for source in (str(path), data):
        result = run(source, backend="dxf", config={"version": 1})
        schemas.validate_response(result)
        assert result["backend"]["id"] == "dxf"
        assert "Review sample outline" in result["document"]["text"]
        assert "page_count" not in result["document"]
        assert "page_attribution_unavailable" in {w["code"] for w in result["warnings"]}
        payload = result["backend_raw"]["payload"]
        assert payload["sha256"] == hashlib.sha256(data).hexdigest()
        entities = {item["cad"]["handle"]: item for item in payload["items"] if item.get("cad")}
        blocks = {block["id"]: block for block in result["document"]["pages"][0]["blocks"]}
        for handle in (text_handle, circle_handle):
            block = blocks[entities[handle]["self_ref"]]
            assert block["text"] == entities[handle]["text"]
            assert "bbox" not in block


def test_blocks_remain_citable_when_raw_is_disabled(drawing):
    path, _, _ = drawing
    result = run(
        str(path),
        backend="dxf",
        outputs={"include_backend_raw": False, "markdown": False, "text": False},
        config={"version": 1},
    )
    assert "backend_raw" not in result and "text" not in result["document"]
    blocks = result["document"]["pages"][0]["blocks"]
    assert any("Review sample outline" in block.get("text", "") for block in blocks)


def test_policy_routes_typed_upload_and_batch_directory_to_dxf(drawing, tmp_path):
    path, _, _ = drawing
    drawings = tmp_path / "drawings"
    drawings.mkdir()
    path = path.rename(drawings / path.name)
    config = tmp_path / "openreading.yaml"
    config.write_text("version: 1\npolicy:\n  backends: [dxf]\n")
    data = path.read_bytes()
    assert route(data, mime_type="image/vnd.dxf", config=config).eligible_ids == ["dxf"]
    result = run(data, mime_type="image/vnd.dxf", config=config)
    assert (
        result["backend"]["id"] == "dxf" and "Review sample outline" in result["document"]["text"]
    )
    batch = run_batch([str(path.parent)], config=config)
    assert [(item["source"]["format"], item["state"]) for item in batch["items"]] == [
        ("dxf", "succeeded")
    ]


@pytest.mark.parametrize(
    ("data", "error_code"),
    [(b"AC1027" + bytes(100), "unsupported_format"), (b"not a DXF file", "invalid_dxf")],
)
def test_no_success_for_dwg_or_invalid_dxf(data, error_code):
    with pytest.raises(TerminalError) as error:
        run(data, backend="dxf", config={"version": 1})
    assert error.value.backend_code == error_code


@pytest.mark.parametrize(
    ("selection", "feature"),
    [
        ({"pages": {"ranges": [{"start": 1, "end": 1}]}}, "pages"),
        ({"features": {"ocr": "force"}}, "ocr"),
    ],
)
def test_unavailable_features_are_explicit(drawing, selection, feature):
    with pytest.raises(UnsupportedFeatureError) as error:
        run(str(drawing[0]), backend="dxf", config={"version": 1}, **selection)
    assert error.value.feature == feature


def test_optional_dependency_is_discoverable_without_credentials(monkeypatch):
    with pytest.raises(KeyError, match="unknown backend"):
        make_adapter("ezdxf")
    adapter = make_adapter("dxf")
    health = adapter.health()
    assert health.ready
    live = check_liveness(adapter)
    assert live.status is LivenessStatus.LIVE and live.measured and live.version == health.version
    assert not adapter.descriptor.credentials_spec and not adapter.descriptor.config_spec
    monkeypatch.setitem(sys.modules, "ezdxf", None)
    assert adapter.health().missing_deps == ["openreading[dxf]"]
    assert check_liveness(adapter).status is LivenessStatus.NOT_CONFIGURED
