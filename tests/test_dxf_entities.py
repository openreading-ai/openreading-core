"""Native CAD evidence retains plotted labels, placed entities and their source identity."""

import hashlib
import io

import pytest

from openreading.adapters.dxf.entities import (
    DXFReadError,
    UnsupportedDWGError,
    project_dxf,
)

ezdxf = pytest.importorskip("ezdxf")


def drawing_bytes(doc):
    output = io.StringIO()
    doc.write(output)
    return output.getvalue().encode(doc.output_encoding)


def items_of(payload, kind):
    return [item for item in payload["items"] if item["cad"]["entity_type"] == kind]


def test_reads_placed_text_attributes_layouts_and_transformed_circles(tmp_path):
    doc = ezdxf.new(units=4)
    unused = doc.blocks.new("unused")
    unused.add_text("UNPLACED")
    nested = doc.blocks.new("notes")
    nested.add_text("Reference A", dxfattribs={"insert": (1, 2)})
    circle = nested.add_circle((0, 1), 2)
    nested.add_attdef("LOT", insert=(4, 2), text="unset")
    fixture = doc.blocks.new("fixture")
    placement = fixture.add_blockref("notes", (4, 2))
    placement.add_attrib("LOT", "A9", (8, 4))
    model = doc.modelspace()
    first = model.add_blockref(
        "fixture", (20, 10), dxfattribs={"layer": "OUTLINE", "xscale": 2, "yscale": 2}
    )
    model.add_blockref("fixture", (40, 10), dxfattribs={"rotation": 90})
    doc.layouts.get("Layout1").add_mtext("Sheet copy")
    source = drawing_bytes(doc)
    path = tmp_path / "part.dxf"
    path.write_bytes(source)
    result = project_dxf(path)
    assert result == project_dxf(source)
    assert result["sha256"] == hashlib.sha256(source).hexdigest()
    assert result["partial"] is False
    assert "UNPLACED" not in result["document_text"]
    assert "unset" not in result["document_text"]
    assert result["document_text"].count("Reference A") == 2
    assert "Sheet copy" in result["document_text"]
    items = items_of(result, "CIRCLE")
    assert len(items) == 2 and len({item["self_ref"] for item in items}) == 2
    one, two = [item["cad"] for item in items]
    assert one["handle"] == circle.dxf.handle and one["layer"] == "OUTLINE"
    assert one["insert_path"] == [first.dxf.handle, placement.dxf.handle]
    assert one["center"] == [28, 16, 0] and one["diameter"] == 8 and one["units"] == "millimeters"
    assert two["center"] == pytest.approx([37, 14, 0])
    assert items_of(result, "ATTRIB")[0]["cad"]["position"] == [36, 18, 0]


def test_captions_come_from_dimension_graphics_and_unknowns_stay_unknown():
    doc = ezdxf.new()
    model = doc.modelspace()
    dim = model.add_linear_dim(base=(0, 4), p1=(0, 0), p2=(450, 0), text="<> REF").dimension
    block = doc.blocks.new("DRAWN_CAPTION")
    dim.dxf.geometry = block.name
    fragment = block.add_mtext("4.500 REF")
    block.add_text("TYP.")
    missing = model.add_linear_dim(base=(0, 10), p1=(0, 0), p2=(500, 0)).dimension
    missing.dxf.text = "<>"
    result = project_dxf(drawing_bytes(doc))
    first, second = items_of(result, "DIMENSION")
    assert first["cad"]["label_source"] == "dimension_block"
    assert first["cad"]["override"] == "<> REF"
    assert [f["text"] for f in first["cad"]["fragments"]] == ["4.500 REF", "TYP."]
    assert first["cad"]["fragments"][0]["handle"] == fragment.dxf.handle
    assert "450" not in first["text"]
    assert second["cad"]["label_source"] == "unavailable"
    assert "500" not in second["text"]
    assert result["partial"] and result["warnings"]


def test_gdt_preserves_literal_letters_font_scope_and_native_cell_boundaries():
    doc = ezdxf.new()
    frame = r"{\Fgdt;j}%%v{\Fgdt;n}.004{\Fgdt;m}%%vj^J{\Fgdt;c}%%v.001"
    doc.modelspace().new_entity("TOLERANCE", {"content": frame, "insert": (3, 5)})
    raw = project_dxf(drawing_bytes(doc))
    item = items_of(raw, "TOLERANCE")[0]
    assert item["cad"]["raw"] == frame
    rows = item["cad"]["rows"]
    assert rows[0][0] == "position" and rows[0][2] == "j"
    assert "diameter" in rows[0][1] and "maximum material condition" in rows[0][1]
    assert rows[1] == ["flatness", ".001"]
    assert not raw["partial"]


def test_unverified_dwg_and_invalid_inputs_are_distinct():
    with pytest.raises(UnsupportedDWGError):
        project_dxf(b"AC1032\x00binary")
    with pytest.raises(DXFReadError):
        project_dxf(b"ordinary text")


def test_entity_budget_signals_actual_truncation_including_nested_boundary(monkeypatch):
    import openreading.adapters.dxf.entities as reader

    doc = ezdxf.new()
    block = doc.blocks.new("piece")
    block.add_text("nested")
    doc.modelspace().add_blockref("piece", (0, 0))
    monkeypatch.setattr(reader, "_MAX_VISITS", 2)
    exact = project_dxf(drawing_bytes(doc))
    assert "nested" in exact["document_text"] and not exact["partial"]
    doc.modelspace().add_text("another")
    truncated = project_dxf(drawing_bytes(doc))
    assert "another" not in truncated["document_text"]
    assert truncated["partial"] and "limit" in truncated["warnings"][0]["message"]


def test_binary_and_legacy_encoded_dxf_preserve_original_identity():
    doc = ezdxf.new("R2000")
    doc.modelspace().add_text("Café")
    for fmt in ("asc", "bin"):
        output = io.StringIO() if fmt == "asc" else io.BytesIO()
        doc.write(output, fmt=fmt)
        data = output.getvalue()
        if isinstance(data, str):
            data = data.encode(doc.output_encoding)
        result = project_dxf(data)
        assert "Café" in result["document_text"]
        assert result["sha256"] == hashlib.sha256(data).hexdigest()


def test_partial_reference_frames_and_nonuniform_circle_instances():
    doc = ezdxf.new()
    piece = doc.blocks.new("piece")
    piece.add_circle((2, 1), 3)
    placed = doc.modelspace().add_blockref("piece", (1, 1), dxfattribs={"xscale": 2})
    placed.grid(size=(1, 2), spacing=(0, 10))
    doc.modelspace().new_entity("TOLERANCE", {"content": r"{\Fgdt;z}", "insert": (0, 0)})
    doc.modelspace().add_blockref("MISSING", (12, 3))
    result = project_dxf(drawing_bytes(doc))
    circles = items_of(result, "CIRCLE")
    assert len(circles) == 2
    assert circles[0]["cad"]["center"] == [5, 2, 0]
    assert circles[1]["cad"]["center"] == [15, 2, 0]
    assert circles[0]["cad"]["diameter"] is None
    assert len({item["self_ref"] for item in circles}) == 2
    assert {item["code"] for item in result["warnings"]} == {"partial_conversion"}
    assert len(result["warnings"]) == 2


def test_suppressed_and_literal_dimension_overrides_without_plotted_text():
    doc = ezdxf.new()
    for label in (" ", "SEE NOTE"):
        dimension = doc.modelspace().add_linear_dim(base=(0, 1), p1=(0, 0), p2=(77, 0))
        dimension.dimension.dxf.text = label
    result = project_dxf(drawing_bytes(doc))
    assert [i["cad"]["label_source"] for i in result["items"]] == [
        "suppressed",
        "literal_override",
    ]
    assert "SEE NOTE" in result["document_text"] and "77" not in result["document_text"]
    assert not result["partial"]


def test_gdt_runs_in_text_keep_their_font_scope_and_report_unknown_symbols():
    doc = ezdxf.new()
    model = doc.modelspace()
    model.add_mtext(r"2X %%C.250 THRU {\Fgdt;v} %%C.500 {\fgdt.shx|b0;x} .125")
    model.add_mtext(r"x {\Fgdt;{\H2x;w}y} x")
    style = doc.styles.new("SYMBOLS", dxfattribs={"font": "gdt.shx"})
    model.add_text("v", dxfattribs={"style": style.dxf.name})
    model.add_mtext(r"{\Fgdt;z}")
    result = project_dxf(drawing_bytes(doc))
    assert [item["text"] for item in result["items"]] == [
        "2X Ø.250 THRU counterbore Ø.500 depth .125",
        "x countersink conical taper x",
        "counterbore",
        "[unknown GDT glyph 'z']",
    ]
    assert result["partial"] and len(result["warnings"]) == 1
    assert "unrecognized" in result["items"][-1]["cad"]["warning"]


def test_dimension_uses_the_plotted_value_and_font_override_for_graphical_symbols():
    doc = ezdxf.new()
    model = doc.modelspace()
    doc.blocks.new("SHAPE").add_line((0, 0), (0, 1))
    for i, template in enumerate(
        [
            r"<>X %%c.35 THRU\P{\Fgdt;v}%%c.8 {\Fgdt;x} .09",
            r"<>X %%c.35 THRU\P{\Fgdt;v}%%c.8 {\Fgdt;x} .30",
            "<>",
        ]
    ):
        dim = model.add_linear_dim(base=(1, 4), p1=(0, 0), p2=(8, 0), text=template).dimension
        block = doc.blocks.new(f"CALLOUT_{i}")
        dim.dxf.geometry = block.name
        block.add_text("3X")
        block.add_mtext("%%c .35 THRU")
        block.add_blockref("SHAPE", (5, 0))
        block.add_mtext("%%c .8")
        block.add_blockref("SHAPE", (7, 0))
        block.add_text(".09")
    result = project_dxf(drawing_bytes(doc))
    one, other, no_template = items_of(result, "DIMENSION")
    assert one["text"] == "3X Ø .35 THRU counterbore Ø .8 depth .09"
    assert one["cad"]["label_source"] == "dimension_block_and_override"
    assert [ref["block"] for ref in one["cad"]["caption_inserts"]] == ["SHAPE", "SHAPE"]
    assert other["cad"]["label_source"] == "unavailable"
    assert "disagree" in other["cad"]["warning"] and result["partial"]
    assert no_template["cad"]["label_source"] == "unavailable"


def test_dimension_reads_gdt_from_a_literal_override_or_plotted_fragment():
    doc = ezdxf.new()
    for index, label in enumerate((r"%%c.6 {\Fgdt;x} .14", "<>", r"{\Fgdt;w} <>")):
        dim = doc.modelspace().add_linear_dim(base=(1, 4), p1=(0, 0), p2=(5, 0), text=label)
        if index:
            block = doc.blocks.new(f"FRAGMENT_{index}")
            dim.dimension.dxf.geometry = block.name
            block.add_mtext(r"{\Fgdt;w} %%c.75")
    result = project_dxf(drawing_bytes(doc))
    assert [i["text"] for i in items_of(result, "DIMENSION")] == [
        "Ø.6 depth .14",
        "countersink Ø.75",
        "countersink Ø.75",
    ]
    assert not result["partial"]
