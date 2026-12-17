"""Run the configured Docling converter and retain measured page-origin diagnostics.

Only local bytes enter conversion. PDFium preflight distinguishes encrypted inputs,
while the standard pipeline supplies item order and physical-page provenance.
Body iteration excludes Docling furniture, such as running headers and page numbers.
The client counts furniture items that carry text so projection can disclose the omission.
Both walks descend into pictures, whose children can contain an entire page's extracted text.
The payload preserves each item's provider label, parent reference, order, and page provenance.

Ordinary API and HTTP requests share one converter per process through convert_shared.
Conversions are serialized because the pipeline and its native session carry mutable state.
Changed settings or asset hashes evict the existing converter before another request can reuse it.
Failed native conversions discard the converter. Refused CAD inputs preserve its native state.
Replacement collects unreachable native-session cycles before another model is initialized.
Assets are verified on every call. The cache retains no document inputs or conversion results.
Request OCR modes select stages inside the loaded pipeline without replacing its layout session.
Off requests verify model files, while automatic and forced OCR also verify Tesseract assets.
Previously verified OCR hashes remain cached so later OCR requests detect changed language data.
Omitting a request override restores the client's configured OCR default for that conversion.
The supervised artifact worker owns its separate LocalDoclingClient and process lifecycle.
Its optional observer receives assembled page numbers without changing parser inputs or output.
Observer failures are raised on the conversion caller, never inside a pipeline stage thread.
Session eviction does not promise a process-memory ceiling. Repeated asset or configuration changes
can leave native allocations resident even after the previous session has been destroyed.
"""

from __future__ import annotations

import gc
import io
import os
import threading
from dataclasses import replace
from pathlib import Path
from typing import Literal

from openreading.adapters.docling_local.config import LocalDoclingConfig
from openreading.adapters.dxf.entities import DXFReadError

OcrMode = Literal["auto", "force", "off"]


def _selected_config(config: LocalDoclingConfig, mode: OcrMode | None) -> LocalDoclingConfig:
    if mode is None:
        return config
    if mode not in {"auto", "force", "off"}:
        raise ValueError("Unknown local OCR mode.")
    return replace(config, ocr=mode != "off")


def preflight_pdf(source) -> tuple[int, bool]:
    import pypdfium2 as pdfium

    try:
        with pdfium.PdfDocument(source) as document:
            return len(document), False
    except pdfium.PdfiumError as error:
        if error.err_code == 4:
            return 0, True
        raise ValueError("Unreadable PDF input.") from None


class LocalDoclingClient:
    def __init__(self, config: LocalDoclingConfig):
        self.config = config
        self._converter = None
        self._ocr_mode: OcrMode | None = None

    def convert(
        self, data: bytes, *, ocr_mode: OcrMode | None = None, filename: str = "source.pdf"
    ) -> dict:
        if Path(filename).suffix.lower() in {".dxf", ".dwg"}:
            return self._read_drawing(data, filename)
        from docling.datamodel.base_models import DocumentStream

        return self._convert(
            DocumentStream(name=Path(filename).name, stream=io.BytesIO(data)), ocr_mode
        )

    def convert_path(
        self, path: Path, *, ocr_mode: OcrMode | None = None, page_completed=None
    ) -> dict:
        """Convert a private local input without duplicating its bytes in Python memory."""
        if path.suffix.lower() in {".dxf", ".dwg"}:
            return self._read_drawing(path, path.name)
        return self._convert(path, ocr_mode, page_completed)

    @staticmethod
    def _read_drawing(source: Path | bytes, filename: str) -> dict:
        from openreading.adapters.dxf.entities import UnsupportedDWGError, project_dxf

        if Path(filename).suffix.lower() == ".dwg":
            raise UnsupportedDWGError("The local profile requires a DXF export of this DWG.")
        return project_dxf(source)

    def _convert(self, source, ocr_mode: OcrMode | None, page_completed=None) -> dict:
        from docling_core.types.doc.common.content_layer import ContentLayer

        from openreading.adapters.docling_local.pipeline import create_converter

        selected = _selected_config(self.config, ocr_mode)
        selected.validate_assets()
        if self._converter is None:
            self._converter = create_converter(selected)
        if ocr_mode != self._ocr_mode:
            self._converter.set_ocr_mode(ocr_mode or ("auto" if self.config.ocr else "off"))
            self._ocr_mode = ocr_mode
        observer_errors = []

        def observed(page):
            if not observer_errors:
                try:
                    assert page_completed is not None
                    page_completed(page)
                except Exception as error:
                    # An exception escaping the threaded stage can strand its output queue.
                    observer_errors.append(error)

        if page_completed is not None:
            self._converter.set_page_completed(observed)
        try:
            result = self._converter.convert(source)
        finally:
            if page_completed is not None:
                self._converter.set_page_completed(None)
        if observer_errors:
            raise ValueError("Local page-progress observation failed.") from None
        if result.status.value not in {"success", "partial_success"}:
            raise ValueError("Local conversion failed.")
        origins = {}
        for page in result.pages:
            if page.predictions.layout is None:
                origins[str(page.page_no)] = "unknown"
                continue
            flags = {
                cell.from_ocr
                for cluster in page.predictions.layout.clusters
                for cell in cluster.cells
            }
            origins[str(page.page_no)] = (
                "none"
                if not flags
                else "native"
                if flags == {False}
                else "ocr"
                if flags == {True}
                else "mixed"
            )
        document = result.document.export_to_dict()
        source_format = getattr(getattr(result, "input", None), "format", None)
        unpaginated = source_format is not None and source_format.value not in {"pdf", "image"}
        furniture = result.document.iterate_items(
            included_content_layers={ContentLayer.FURNITURE}, traverse_pictures=True
        )
        return {
            **(
                {"document_text": result.document.export_to_text(), "unpaginated": True}
                if unpaginated
                else {}
            ),
            "partial": result.status.value == "partial_success",
            "pages": document["pages"],
            "items": [
                item.model_dump(mode="json")
                for item, _ in result.document.iterate_items(traverse_pictures=True)
            ],
            "page_origins": origins,
            "omitted_furniture_items": sum(
                1 for item, _ in furniture if getattr(item, "text", None)
            ),
        }


class _SharedClient:
    def __init__(self):
        self.pid = os.getpid()
        self.lock = threading.Lock()
        self.client: LocalDoclingClient | None = None
        self.assets: dict[str, str] | None = None

    def _discard(self):
        if self.client is not None:
            # Native allocations do not trigger Python's cyclic garbage collector promptly.
            # Drop the converter even if a failed conversion's traceback still holds the client.
            self.client._converter = None
            self.client = None
            self.assets = None
            gc.collect()

    def convert(
        self,
        config: LocalDoclingConfig,
        data: bytes,
        *,
        ocr_mode: OcrMode | None = None,
        filename: str | None = None,
    ) -> dict:
        if self.pid != os.getpid():
            # A fork can inherit a locked mutex and a session owned by the parent process.
            self.__init__()
        with self.lock:
            try:
                assets = _selected_config(config, ocr_mode).validate_assets()
                # Off-mode validation omits OCR files. Keep their last verified hashes so an
                # unchanged off/auto/force sequence reuses layout, while changed files evict it.
                known_assets = self.assets or {}
                changed = any(
                    key in known_assets and known_assets[key] != value
                    for key, value in assets.items()
                )
                if self.client is None or self.client.config != config or changed:
                    self._discard()
                    self.client = LocalDoclingClient(config)
                self.assets = {**(self.assets or {}), **assets}
                if filename is not None:
                    return self.client.convert(data, ocr_mode=ocr_mode, filename=filename)
                if ocr_mode is None:
                    return self.client.convert(data)
                return self.client.convert(data, ocr_mode=ocr_mode)
            except DXFReadError:
                # Delegated CAD reads never enter the native conversion pipeline.
                raise
            except BaseException:
                self._discard()
                raise


_shared = _SharedClient()


def convert_shared(
    config: LocalDoclingConfig,
    data: bytes,
    *,
    ocr_mode: OcrMode | None = None,
    filename: str | None = None,
) -> dict:
    """Convert through the process's single bounded, serialized native session."""
    return _shared.convert(config, data, ocr_mode=ocr_mode, filename=filename)
