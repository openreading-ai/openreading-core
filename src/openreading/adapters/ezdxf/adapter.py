"""Read DXF entities in process and expose their source handles in normalized blocks.

Modelspace and paper layouts carry drawing coordinates. Their entities use unpaginated
block references so a consumer can cite a drawing without inventing a physical page.
The optional raw channel preserves the structured entity evidence behind each block.
The local Docling profile delegates DXF files to the same entity reader.
"""

from __future__ import annotations

import base64
import importlib
from importlib.metadata import version
from pathlib import Path

from openreading.adapters.base import BackendAdapter
from openreading.adapters.docling_local.unpaginated import project_unpaginated
from openreading.types.cost import CostReport, infra_only
from openreading.types.descriptor import (
    AdapterDescriptor,
    Capabilities,
    LivenessProbe,
    Output,
    OutputChannels,
    Provisioning,
    RuntimeProfile,
    Source,
)
from openreading.types.enums import BackendType, ChannelGrade, JobState, WaitMode
from openreading.types.errors import TerminalError, UnsupportedFeatureError
from openreading.types.job import Job
from openreading.types.liveness import ProbeResult
from openreading.types.request import OpenReadingRequest, Outputs
from openreading.types.response import BackendRaw, NormalizedResponse
from openreading.types.runtime import Health, RawResult, RunContext


class EzdxfAdapter(BackendAdapter):
    def __init__(self) -> None:
        self.descriptor = AdapterDescriptor(
            id="ezdxf",
            type=BackendType.OSS_LIBRARY,
            provisioning=Provisioning(byo_mode=["pip"], auth="none"),
            protocol_version=2,
            adapter_impl="in_process",
            wait_modes=[WaitMode.INLINE],
            capabilities=Capabilities(input_formats=["dxf"]),
            liveness=LivenessProbe(probe="local", method="import ezdxf"),
            runtime=RuntimeProfile(
                offline_capable=True, license="MIT", hardware="cpu", sandbox="in_process"
            ),
            output=Output(
                block_granularity="element",
                channels=OutputChannels(text=ChannelGrade.DERIVABLE, blocks=ChannelGrade.NATIVE),
            ),
            sources=[
                Source(
                    url="https://ezdxf.readthedocs.io/en/stable/introduction.html",
                    accessed="2026-12-03",
                    supports="The MIT-licensed library reads Autodesk DXF drawings locally.",
                )
            ],
        )

    def health(self) -> Health:
        try:
            importlib.import_module("ezdxf")
        except ImportError:
            return Health(ready=False, missing_deps=["openreading[ezdxf]"])
        return Health(ready=True, version=version("ezdxf"))

    def probe_liveness(self, ctx: RunContext, *, timeout_s: float) -> ProbeResult:
        health = self.health()
        if not health.ready:
            return ProbeResult.unreachable("The ezdxf library could not be imported.")
        return ProbeResult.live("The ezdxf library loaded in this process.", version=health.version)

    def submit(self, req: OpenReadingRequest, ctx: RunContext) -> Job:
        from openreading.adapters.ezdxf.entities import (
            DXFReadError,
            UnsupportedDWGError,
            project_dxf,
        )

        self.assert_supports(req)
        if req.pages:
            raise UnsupportedFeatureError(
                "DXF entities belong to drawing layouts. Physical page selection is unavailable.",
                feature="pages",
            )
        if req.features and req.features.ocr == "force":
            raise UnsupportedFeatureError("The DXF reader cannot run OCR.", feature="ocr")
        if req.document.password or req.document.url:
            raise TerminalError("The DXF reader requires unencrypted local input.")
        source = (
            Path(req.document.path)
            if req.document.path
            else base64.b64decode(req.document.bytes_base64 or "", validate=True)
        )
        try:
            payload = project_dxf(source)
        except ImportError:
            raise TerminalError(
                "Install openreading[ezdxf] to read DXF files.", backend_code="missing_dependency"
            ) from None
        except UnsupportedDWGError:
            raise TerminalError(
                "DWG input requires a DWG reader. Supply a DXF export for this backend.",
                backend_code="unsupported_format",
            ) from None
        except DXFReadError:
            raise TerminalError(
                "The input could not be read as DXF.", backend_code="invalid_dxf"
            ) from None

        job = self.new_job(
            WaitMode.INLINE, state=JobState.SUCCEEDED, idempotency_key=ctx.idempotency_key
        )
        job.raw = RawResult(
            payload=payload, encoding="json", media_type="application/vnd.openreading.dxf+json"
        )
        return job

    def normalize(
        self, job: Job, ctx: RunContext, slim_req: OpenReadingRequest
    ) -> NormalizedResponse:
        assert job.raw is not None
        outputs = slim_req.outputs or Outputs()
        response = project_unpaginated(job.raw.payload, outputs, backend_id="ezdxf")
        if outputs.include_backend_raw:
            response.backend_raw = BackendRaw(
                encoding=job.raw.encoding, media_type=job.raw.media_type, payload=job.raw.payload
            )
        return response

    def report_cost(self, job: Job) -> CostReport:
        return infra_only("doc", 1)
