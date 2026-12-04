"""Read native CAD annotations and circle geometry from placed DXF entities.

Items identify the layout, source handle and enclosing INSERT handles. Reused blocks therefore
retain separate placements. Modelspace and paperspace are drawing coordinate systems. Neither
identifies a physical page. The raw layout inventory counts other entities without interpreting
linework as features. The projection does not reproduce a plot or resolve viewport visibility.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from urllib.parse import quote


class DXFReadError(ValueError):
    """The original bytes could not be read as a DXF drawing."""


class UnsupportedDWGError(DXFReadError):
    """DWG needs a different native reader."""


# Autodesk ObjectARX, AcDbFcf::setText. These letters have special meanings only in a GDT font run.
_GDT = {
    "a": "angularity",
    "b": "perpendicularity",
    "c": "flatness",
    "d": "profile of a surface",
    "e": "circularity",
    "f": "parallelism",
    "g": "cylindricity",
    "h": "circular runout",
    "i": "symmetry",
    "j": "position",
    "k": "profile of a line",
    "l": "least material condition",
    "m": "maximum material condition",
    "n": "diameter",
    "p": "circled P",
    "r": "concentricity",
    "s": "regardless of feature size",
    "t": "total runout",
    "u": "straightness",
}
_GDT_RUN = re.compile(r"\{\\[fF](?i:gdt)(?:\.(?i:shx|ttf))?(?:\|[^;{}]*)?;([^{}]+)\}")
_TEXT = {"TEXT", "MTEXT", "ATTRIB", "ATTDEF"}
_MAX_VISITS = 250_000
_MAX_DEPTH = 32


class _TraversalLimit(Exception):
    """Stop nested block walks when the next placed entity exceeds the shared budget."""


def _content(entity) -> tuple[str, str]:
    if entity.dxftype() in {"ATTRIB", "ATTDEF"} and entity.has_embedded_mtext_entity:
        entity = entity.virtual_mtext_entity()
    if entity.dxftype() == "MTEXT":
        return entity.text, entity.plain_text(fast=False)
    return entity.dxf.text, entity.plain_text()


def _frame(raw: str) -> tuple[list[list[str]], bool]:
    unknown = False

    def replace(match: re.Match) -> str:
        nonlocal unknown
        chars = match.group(1)
        if not all(char in _GDT for char in chars):
            unknown = True
            return match.group(0)
        return " " + " ".join(_GDT[char] for char in chars) + " "

    decoded = _GDT_RUN.sub(replace, raw)
    rows = [
        [" ".join(cell.split()) for cell in re.split("%%v", row, flags=re.I)]
        for row in re.split(r"\^J|\\P|\r?\n", decoded)
        if row
    ]
    return rows, unknown


def _circle(entity, matrix, cad) -> str:
    ocs = entity.ocs()
    center = matrix.transform(ocs.to_wcs(entity.dxf.center))
    radius = entity.dxf.radius
    x = matrix.transform_direction(ocs.ux * radius)
    y = matrix.transform_direction(ocs.uy * radius)
    cad.update(center=list(center), radius_vectors=[list(x), list(y)])
    # Unequal scales or shear can turn a placed source circle into an ellipse.
    if math.isclose(x.magnitude, y.magnitude) and math.isclose(
        x.dot(y), 0, abs_tol=x.magnitude * y.magnitude * 1e-10
    ):
        cad["diameter"] = 2 * x.magnitude
        shape = f"diameter {cad['diameter']:.12g}"
    else:
        cad["diameter"] = None
        shape = f"transformed radius vectors {tuple(x)} and {tuple(y)}"
    return f"Circle entity at {tuple(center)}, {shape} ({cad['units']}, {cad['layout']} WCS)"


def _dimension(entity, matrix, cad) -> tuple[str, str]:
    override = entity.dxf.get("text", "")
    cad.update(override=override, dimension_block=entity.dxf.get("geometry"), fragments=[])
    if entity.dxf.hasattr("defpoint"):
        cad["position"] = list(matrix.transform(entity.dxf.defpoint))
    # Witness points locate two visually identical captions on different geometry.
    cad["definition_points"] = {
        name: list(matrix.transform(entity.dxf.get(name)))
        for name in ("defpoint", "defpoint2", "defpoint3", "defpoint4")
        if entity.dxf.hasattr(name)
    }
    if entity.dxf.hasattr("text_midpoint"):
        cad["text_midpoint"] = list(matrix.transform(entity.ocs().to_wcs(entity.dxf.text_midpoint)))
    block = entity.get_geometry_block()
    if block is not None:
        for child in block:
            if child.dxftype() in {"TEXT", "MTEXT"}:
                raw, text = _content(child)
                if text.strip():
                    # The display block's own coordinates remain valid on oblique dimension planes.
                    local = child.dxf.insert
                    if child.dxftype() == "TEXT":
                        local = child.ocs().to_wcs(local)
                    cad["fragments"].append(
                        {
                            "handle": child.dxf.handle,
                            "raw": raw,
                            "text": text,
                            "position_in_block": list(local),
                        }
                    )
    fragments = cad["fragments"]
    if fragments:
        cad["label_source"] = "dimension_block"
        text = " ".join(fragment["text"].strip() for fragment in fragments)
        if "<>" not in text and "[]" not in text:
            return text, ""
    elif override == " ":
        cad["label_source"] = "suppressed"
        return "Dimension label suppressed", ""
    elif override.strip() and "<>" not in override and "[]" not in override:
        from ezdxf.tools.text import plain_mtext

        cad["label_source"] = "literal_override"
        return str(plain_mtext(override)), ""
    cad["label_source"] = "unavailable"
    return "Dimension label unavailable", "A dimension has no resolved display caption."


def _units(doc) -> str:
    from ezdxf.enums import InsertUnits

    code = doc.header.get("$INSUNITS")
    try:
        return InsertUnits(code).name.lower()
    except ValueError:
        return "unspecified" if code is None else f"unknown unit code {code}"


class _Projection:
    def __init__(self, doc):
        self.doc = doc
        self.units = _units(doc)
        self.items: list[dict] = []
        self.layouts: dict[str, dict] = {}
        self.losses: Counter[str] = Counter()
        self.visits = 0
        self.hidden_layers = {
            layer.dxf.name.casefold() for layer in doc.layers if layer.is_off() or layer.is_frozen()
        }

    def run(self, digest: str) -> dict:
        from ezdxf.math import Matrix44

        for layout in self.doc.layouts:
            counts = Counter(entity.dxftype() for entity in layout)
            self.layouts[layout.name] = {"entity_counts": dict(sorted(counts.items()))}
        identity = Matrix44()
        try:
            for layout in self.doc.layouts:
                for entity in layout:
                    self.visit(entity, layout.name, identity, (), (), "0")
        except _TraversalLimit:
            self.losses["The placed entity limit interrupted traversal."] = 1
        if not self.items and any(layout["entity_counts"] for layout in self.layouts.values()):
            self.losses["The layouts contain no supported annotation or circle evidence."] += 1
        return {
            "reader": "ezdxf",
            "unpaginated": True,
            "pages": {},
            "sha256": digest,
            "version": self.doc.dxfversion,
            "units": self.units,
            "layouts": self.layouts,
            "document_text": "\n".join(item["text"] for item in self.items),
            "items": self.items,
            "partial": bool(self.losses),
            "warnings": [
                {"code": "partial_conversion", "message": f"{message} Occurrences: {count}."}
                for message, count in self.losses.items()
            ],
        }

    def visit(
        self,
        entity,
        layout: str,
        matrix,
        path: tuple,
        ancestors: tuple,
        inherited: str,
        source_handle: str | None = None,
    ):
        if self.visits >= _MAX_VISITS:
            raise _TraversalLimit
        self.visits += 1
        kind = entity.dxftype()
        layer = entity.dxf.get("layer", "0") if entity.dxf.is_supported("layer") else "0"
        layer = inherited if layer == "0" else layer
        if layer.casefold() in self.hidden_layers or (
            entity.dxf.is_supported("invisible") and entity.dxf.get("invisible", 0)
        ):
            return
        if kind == "INSERT":
            self.insert(entity, layout, matrix, path, ancestors, layer)
            return
        handle = source_handle or entity.dxf.handle
        cad: dict[str, Any] = {
            "entity_type": kind,
            "handle": handle,
            "layout": layout,
            "layer": layer,
            "insert_path": list(path),
            "coordinate_system": "layout WCS",
            "units": self.units if layout.casefold() == "model" else "paperspace drawing units",
        }
        if kind in _TEXT:
            if kind in {"ATTRIB", "ATTDEF"}:
                if entity.is_invisible or (kind == "ATTDEF" and not entity.is_const):
                    return
                cad["tag"] = entity.dxf.tag
            raw, text = _content(entity)
            if not text.strip():
                return
            location = entity.dxf.insert
            if kind != "MTEXT":
                location = entity.ocs().to_wcs(location)
            cad.update(raw=raw, position=list(matrix.transform(location)))
        elif kind == "CIRCLE":
            text = _circle(entity, matrix, cad)
        elif kind in {"DIMENSION", "ARC_DIMENSION", "LARGE_RADIAL_DIMENSION"}:
            text, loss = _dimension(entity, matrix, cad)
            if loss:
                self.losses[loss] += 1
        elif kind == "TOLERANCE":
            raw = entity.dxf.content
            rows, unknown = _frame(raw)
            cad.update(raw=raw, rows=rows, position=list(matrix.transform(entity.dxf.insert)))
            text = "\n".join(" | ".join(row).rstrip(" |") for row in rows)
            if unknown:
                self.losses["A tolerance frame contains an unrecognized GDT glyph."] += 1
        else:
            if kind in {
                "ACAD_TABLE",
                "ACAD_PROXY_ENTITY",
                "MULTILEADER",
                "MLEADER",
                "IMAGE",
                "OLE2FRAME",
                "PDFUNDERLAY",
            }:
                self.losses[f"{kind} content is outside the native reader's evidence scope."] += 1
            return
        ref = "/".join(("dxf", quote(layout, safe=""), *path, handle))
        self.items.append({"self_ref": ref, "label": kind.lower(), "text": text, "cad": cad})

    def insert(self, entity, layout, matrix, path, ancestors, layer):
        block = entity.block()
        handle = entity.dxf.handle
        name = entity.dxf.name.casefold()
        if block is None or block.block.is_xref or block.block.is_xref_overlay:
            self.losses["A referenced block has no embedded contents."] += 1
            return
        if name in ancestors or len(path) >= _MAX_DEPTH:
            self.losses["A recursive or deeply nested block reference was skipped."] += 1
            return
        count = entity.dxf.row_count * entity.dxf.column_count
        if count > _MAX_VISITS:
            self.losses["A block array exceeds the placed entity limit."] += 1
            return
        array = entity.mcount > 1
        for i, placed in enumerate(entity.multi_insert() if array else [entity]):
            next_path = (*path, f"{handle}[{i}]" if array else handle)
            # Attached ATTRIB positions already include their immediate INSERT transform.
            for attrib, source in zip(placed.attribs, entity.attribs, strict=True):
                self.visit(attrib, layout, matrix, next_path, ancestors, layer, source.dxf.handle)
            world = placed.matrix44() @ matrix
            for child in block:
                if child.dxftype() == "ATTDEF" and placed.has_attrib(child.dxf.tag):
                    continue
                self.visit(child, layout, world, next_path, (*ancestors, name), layer)


def project_dxf(source: str | Path | bytes) -> dict:
    """Project the same original bytes for file identity and native layout evidence."""
    if isinstance(source, bytes):
        data = source
    else:
        path = Path(source)
        if path.suffix.casefold() == ".dwg":
            raise UnsupportedDWGError("DWG requires a native DWG reader.")
        data = path.read_bytes()
    if re.match(rb"AC10[0-9]{2}", data):
        raise UnsupportedDWGError("DWG requires a native DWG reader.")

    from ezdxf.filemanagement import readfile
    from ezdxf.lldxf.const import DXFError

    # readfile detects code pages and binary DXF. Close the snapshot before reopening on Windows.
    with TemporaryDirectory(prefix="openreading-dxf-") as directory:
        drawing = Path(directory) / "source.dxf"
        drawing.write_bytes(data)
        try:
            doc = readfile(drawing, errors="strict")
            return _Projection(doc).run(hashlib.sha256(data).hexdigest())
        except (
            DXFError,
            AttributeError,
            OSError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            ArithmeticError,
        ) as exc:
            raise DXFReadError("The file could not be read as a native DXF drawing.") from exc
