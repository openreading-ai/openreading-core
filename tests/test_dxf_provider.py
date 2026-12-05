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


def test_dxf_adapter_conforms(drawing):
    from openreading.adapters.dxf import DXFAdapter
    from openreading.testing import ConformanceCase, check_adapter_conformance
    from openreading.types.request import OpenReadingRequest

    request = OpenReadingRequest.model_validate(
        {
            "document": {"path": str(drawing[0]), "mime_type": "image/vnd.dxf"},
            "backend": {"id": "dxf", "type": "oss_library"},
            "outputs": {"tables": "cells", "typed_fields": True},
        }
    )
    check_adapter_conformance(
        DXFAdapter(),
        [ConformanceCase(request=request, deterministic=True, label="sample.dxf")],
        strict_checks={"C1", "C6"},
        adapter_factory=DXFAdapter,
    )


def test_block_arrays_share_the_drawing_visit_budget(tmp_path, monkeypatch):
    import ezdxf

    from openreading.adapters.dxf import entities

    monkeypatch.setattr(entities, "_MAX_VISITS", 6)
    doc = ezdxf.new()
    doc.blocks.new("EMPTY")
    model = doc.modelspace()
    model.add_text("Before")
    for x in (0, 10):
        model.add_blockref("EMPTY", (x, 0)).grid(size=(1, 3), spacing=(0, 1))
    model.add_text("After")
    path = tmp_path / "small-arrays.dxf"
    doc.saveas(path)
    result = run(str(path), backend="dxf", config={"version": 1})
    assert result["status"]["state"] == "partial"
    assert result["document"]["text"] == "Before\nAfter"
    assert any("block array" in warning["message"] for warning in result["warnings"])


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


def test_gdt_font_aliases_preserve_measurements_and_scope(tmp_path):
    import ezdxf

    doc = ezdxf.new()
    layout = doc.modelspace()
    layout.add_mtext(r"2X %%C.250 THRU {\Famgdt;v} %%C.500 {\Famgdt;x} .125")
    layout.add_mtext(r"CHECK {\fAIGDT|b0|i0|c0|p0;n}.250")
    layout.add_mtext(r"HOLE {\Fgdt;n.250} THRU")
    layout.add_mtext(r"{\FAIGDT;v {\FArial;x} x}")
    layout.add_mtext(r"{\FAIGDT;w} {\FAIGDT;n.125}")
    for i, font in enumerate((r"C:\Fonts\GDT.SHX", "/CAD/fonts/AmGdT___.ttf", "aigdt.shx")):
        style = doc.styles.new(f"Symbols{i}", dxfattribs={"font": font})
        layout.add_text("n", dxfattribs={"style": style.dxf.name})
        layout.add_mtext("n", dxfattribs={"style": style.dxf.name})
    style = doc.styles.new("Letters", dxfattribs={"font": "/cad/gdt/Arial.ttf"})
    layout.add_text("v x n", dxfattribs={"style": style.dxf.name})
    path = tmp_path / "scoped.dxf"
    doc.saveas(path)

    result = run(str(path), backend="dxf", config={"version": 1})
    items = result["backend_raw"]["payload"]["items"]
    texts = [item["text"] for item in items if item.get("cad")]
    assert texts == [
        "2X Ø.250 THRU counterbore Ø.500 depth .125",
        "CHECK diameter .250",
        "HOLE diameter .250 THRU",
        "counterbore x depth",
        "countersink diameter .125",
        *(["diameter"] * 6),
        "v x n",
    ]
    assert all(value in result["document"]["text"] for value in texts)
    assert not any(w["code"] == "partial_conversion" for w in result["warnings"])


def test_unknown_gdt_font_is_partial_with_original_evidence(tmp_path):
    import ezdxf

    doc = ezdxf.new()
    layout = doc.modelspace()
    raw = r"DEPTH {\FshopGDT;v} .125"
    layout.add_mtext(raw)
    style = doc.styles.new("Custom", dxfattribs={"font": r"C:\fonts\shopGDT.ttf"})
    layout.add_text("x", dxfattribs={"style": style.dxf.name})
    style = doc.styles.new("CustomDotted", dxfattribs={"font": "/fonts/GDT.shop.ttf"})
    layout.add_mtext("n", dxfattribs={"style": style.dxf.name})
    path = tmp_path / "unknown-font.dxf"
    doc.saveas(path)

    result = run(str(path), backend="dxf", config={"version": 1})
    assert result["status"]["state"] == "partial"
    assert "partial_conversion" in {w["code"] for w in result["warnings"]}
    items = [item for item in result["backend_raw"]["payload"]["items"] if item.get("cad")]
    assert [item["cad"]["raw"] for item in items] == [raw, "x", "n"]
    for item, original, family in zip(
        items, ("v", "x", "n"), ("shopgdt", "shopgdt", "gdt.shop"), strict=True
    ):
        assert family in item["text"]
        assert repr(original) in item["text"]
        assert "warning" in item["cad"]
