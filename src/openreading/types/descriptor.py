"""AdapterDescriptor: the static, machine-readable record each adapter ships.

Two kinds of field live here, and only one of them is allowed to change what core does.

**Facts about this machine and this process.** `id`, `type`, `wait_modes`, `protocol_version`,
`credentials_spec`, `config_spec`, `signup_url`, `accepts_url`, `batch`, `liveness`. Core verifies
each of these every run: the id is what the registry resolves, the credentials either are in the
environment or are not, the adapter either implements the protocol version it claims or fails
registration. These are load-bearing, and they are safe to be load-bearing because being wrong
about one produces an error rather than a quieter success.

**Claims about a vendor.** `capabilities.*`, `runtime.*`, `input_formats`, `max_pages_per_request`,
`languages`, `idempotency_supported`, `cancel_supported`, `router.normalization_difficulty`. Every
one is a maintainer's reading of a docs page owned by a company this project does not control.
**Core never branches on these.** They are documentation, and `tests/test_descriptor_is_documentation.py`
holds them to it: each is asserted to be read at zero sites outside this module and the adapter
that fills it in.

The reason is not tidiness. Three features used to read exactly this kind of field and decide with
it: the compliance filter, the capability gate, and the cost scorer. All three are gone. Each was
wrong the same way. A vendor revises a page, nothing here detects the drift, and the failure is
silent: the run succeeds having routed a document somewhere the operator believed was excluded, or
having skipped a backend that would have worked. **A fact core cannot verify must not change what
core does.** Being wrong must produce an error, not a quieter success.

Keeping them current is a documentation job, not a correctness one, which is the point: a stale
`languages` list misinforms a person reading the catalog and cannot mis-route a document. Every
claim carries its evidence in `sources`, a list of `{url, accessed, supports}` — the URL a
maintainer read, the day they read it, and what it established. That dated citation is the honest
form for a fact about someone else, because it lets a reader judge staleness instead of trusting
it. The refresh procedure lives in the `openreading.adapters` runbook.

Mirrors the file `openreading.schemas.DESCRIPTOR_SCHEMA_FILE` names, currently
`src/openreading/schemas/adapter-descriptor.v0.9.json`. Bump the constant and this line
together.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

from openreading.types.enums import BackendType, ChannelGrade, OutputParadigm, WaitMode

# A capability value is 'verified' (live-run/benchmark), 'claimed' (vendor doc only), or False.
CapabilityValue = Literal["verified", "claimed"] | bool


class Provisioning(BaseModel):
    model_config = ConfigDict(extra="forbid")

    byo_mode: list[
        Literal[
            "api_key", "cloud_credential", "pip", "container", "weights", "endpoint", "executable"
        ]
    ] = Field(default_factory=list)
    auth: Literal["none", "api_key", "sigv4", "oauth2", "entra", "gcp_adc", "cli_managed"] = "none"


class CredentialField(BaseModel):
    """One secret/credential an adapter reads from `ctx.credentials.values` (v0.2). The
    EnvCredentialBroker resolves `key` from the first present env var in `env` (precedence order,
    including legacy aliases). `secret=True` values must never be logged, echoed, or committed."""

    model_config = ConfigDict(extra="forbid")

    key: str
    required: bool = True
    secret: bool = True
    env: list[str] = Field(default_factory=list)
    description: str | None = None
    example: str | None = None


class ConfigField(BaseModel):
    """One non-secret config value an adapter reads from `ctx.runtime` (v0.2) — an endpoint URL,
    a model name, a processor id, a region. Resolved from `env` (precedence order) with
    `request.backend.runtime` overriding."""

    model_config = ConfigDict(extra="forbid")

    key: str
    required: bool = False
    env: list[str] = Field(default_factory=list)
    description: str | None = None
    example: str | None = None


class Capabilities(BaseModel):
    model_config = ConfigDict(extra="allow")

    ocr: CapabilityValue = False
    handwriting: CapabilityValue = False
    printed_tables: CapabilityValue = False
    complex_tables: CapabilityValue = False
    forms_key_value: CapabilityValue = False
    layout: CapabilityValue = False
    reading_order: CapabilityValue = False
    multi_column: CapabilityValue = False
    figures_charts: CapabilityValue = False
    signatures: CapabilityValue = False
    classification: CapabilityValue = False
    splitting: CapabilityValue = False
    custom_schema_extraction: CapabilityValue = False
    vlm_based: CapabilityValue = False
    human_in_the_loop: CapabilityValue = False
    languages: list[str] = Field(default_factory=list)
    input_formats: list[str] = Field(default_factory=list)
    # §2.7: the backend can parse a NAMED SUBSET of pages, so a page-granularity cascade can
    # re-run only the pages that failed a gate. A ceiling like `max_pages` is not selection and
    # does not qualify. Declared rather than left to `extra="allow"`: `_supports_page_ranges`
    # reads it through `getattr`, so while it was undeclared it returned False for every backend
    # and the whole per-page path was unreachable outside the fakes in `tests/fakes.py`.
    page_range_selection: bool = False
    max_pages_per_request: int | str | None = None
    max_file_size: str | None = None


class OutputChannels(BaseModel):
    """Per-channel N/D/X grade (internal/research/openreading/normalized_schema.md §4). The
    router never asks a backend for a channel graded X, and warns (never fabricates) when a
    requested channel is X."""

    model_config = ConfigDict(extra="forbid")

    markdown: ChannelGrade = ChannelGrade.IMPOSSIBLE
    text: ChannelGrade = ChannelGrade.IMPOSSIBLE
    blocks: ChannelGrade = ChannelGrade.IMPOSSIBLE
    block_bbox: ChannelGrade = ChannelGrade.IMPOSSIBLE
    block_confidence: ChannelGrade = ChannelGrade.IMPOSSIBLE
    typed_fields: ChannelGrade = ChannelGrade.IMPOSSIBLE
    table_cells: ChannelGrade = ChannelGrade.IMPOSSIBLE


class Output(BaseModel):
    model_config = ConfigDict(extra="forbid")

    paradigms: list[OutputParadigm] = Field(default_factory=list)
    channels: OutputChannels = Field(default_factory=OutputChannels)
    # v0.3 — native block granularity hint (§4.3); lets consumers/compare reason about packaging.
    block_granularity: Literal["word", "line", "paragraph", "section", "element"] | None = None


class RuntimeProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    offline_capable: bool = False
    license: str | None = None
    system_deps: list[str] = Field(default_factory=list)
    version_pin: str | None = None
    hardware: Literal["cpu", "gpu_small", "gpu_mid", "gpu_large", "managed"] | None = None
    vram_class: Literal["cpu", "le8", "le28", "ge40", "na"] | None = None
    cold_start_s: float | None = None
    serving: Literal["transformers", "vllm", "ollama", "sglang", "remote_endpoint", "na"] | None = (
        None
    )
    sandbox: Literal["in_process", "subprocess", "container"] | None = None


class RouterHints(BaseModel):
    model_config = ConfigDict(extra="forbid")

    normalization_difficulty: Literal["low", "medium", "high"] | None = None


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: str | None = None
    accessed: str | None = None
    supports: str | None = None


class BatchIntake(BaseModel):
    """v0.4 — native batch declaration (Manifest v0.6). Absent (or native=False) ⇒ the platform
    batches this backend by fanning out single-document runs. native truthy ⇒ the adapter accepts a
    whole item list via submit_many/normalize_many. Grades follow the honesty ladder: `verified`
    (proven live), `claimed` (documented, unaudited)."""

    model_config = ConfigDict(extra="forbid")

    native: Literal["verified", "claimed", False] = False
    max_items: int | None = None  # provider's per-batch cap
    max_concurrency: int | None = None  # platform-batching cap when native is False (locals)
    notes: str | None = None  # transport constraints (GCS/blob staging, completion windows)


class LivenessProbe(BaseModel):
    """v0.5 — liveness-probe declaration (internal/design/liveness.md §3.3). Absent (or
    `probe="none"`) ⇒ this adapter implements no probe and the platform INFERS a status from
    configuration instead. Present with `probe != "none"` ⇒ the adapter implements the optional
    `LivenessProbeAdapter` method and it may be called.

    Statically readable with no call — which is the point: a UI must be able to say "cannot be
    tested", or "checking this leaves your network", before probing anything.

    `probe` is a KIND, not a boolean, because the kind answers the question an operator actually
    has before pressing a button: `local` is in-process and free; `endpoint` reaches infrastructure
    they operate themselves; `vendor` leaves their network and may count against a rate limit.
    What it never means is "billed" — a probe is never a billed request, and a vendor with no free
    liveness call declares `none` and takes the inferred status instead (§4)."""

    model_config = ConfigDict(extra="forbid")

    probe: Literal["none", "local", "endpoint", "vendor"] = "none"
    method: str | None = None  # "GET /health", "GET /v1/models", "import fitz"
    timeout_s: float | None = None  # the adapter's own recommended bound; the caller still caps it
    notes: str | None = None


class AdapterDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: BackendType
    provisioning: Provisioning
    wait_modes: list[WaitMode]
    capabilities: Capabilities
    runtime: RuntimeProfile
    operations: list[str] = Field(default_factory=list)
    adapter_impl: Literal["http", "in_process", "subprocess", "container"] | None = None
    output: Output = Field(default_factory=Output)
    router: RouterHints | None = None
    sources: list[Source] = Field(default_factory=list)
    # v0.4 — native batch declaration (Manifest v0.6). None ⇒ platform batching.
    batch: BatchIntake | None = None
    # v0.5 — liveness-probe declaration (Pulse). None ⇒ no probe; the platform infers a status
    # from configuration instead. Never read by the router: liveness is a diagnostic, never
    # routing input, so it cannot widen the resolved backend set (internal/design/liveness.md §7).
    liveness: LivenessProbe | None = None
    # v0.2 — BYO-credential declaration (drives the env broker + readiness UI; the router never
    # branches on backend type, and the broker never hard-codes per-adapter keys).
    credentials_spec: list[CredentialField] = Field(default_factory=list)
    config_spec: list[ConfigField] = Field(default_factory=list)
    signup_url: str | None = None
    # native document-by-URL intake (the CLI/run() pass the URL through instead of downloading).
    accepts_url: bool = False
    # env vars that gate the @pytest.mark.live test (explicit for ambient-chain backends whose
    # spec keys are all optional, e.g. textract's boto3 chain); defaults to required spec envs.
    live_gate_env: list[str] = Field(default_factory=list)
    # v0.6 (BL-166) — true iff submit() forwards a caller/OpenReading idempotency key to the
    # vendor in a form it actually honors. false is an honest declaration, never an invented,
    # vendor-ignored token.
    idempotency_supported: bool = True
    # v0.6 (BL-164) — true iff cancel() actually stops the job at the vendor, not merely locally.
    cancel_supported: bool = True
    # v0.7 (Ledger T4a, AC-8): the adapter-contract version this adapter implements. No default,
    # so every adapter declares one explicitly. A default would let a new adapter skip the
    # declaration and still register, which is the failure this field exists to stop.
    # `1` is the pre-Ledger-T4a shape (poll/resolve_webhook/cancel take no
    # `ctx`, an adapter MAY cache a client on `self`); `2` is T4a's shape (poll/resolve_webhook/
    # cancel take `ctx: RunContext`, and no built-in client is ever cached on `self` — R1/R2 in
    # testing/conformance.py, see internal/design/ledger.md §11-§13). `adapters/registry.py` refuses to
    # register a descriptor declaring a version below the router's own current floor.
    protocol_version: int

    # Local connection settings participate in replay identity without entering the wire catalog.
    # An adapter can decline reuse when a serving identity cannot be confirmed before dispatch.
    _cacheable: bool = PrivateAttr(default=True)
    _profile_base_url: str | None = PrivateAttr(default=None)
    _profile_read_settings: dict[str, str | int] = PrivateAttr(default_factory=dict)
    # The built-in client's factory origin also accepts its saved key when repeated in dotenv.
    _default_origin: str | None = PrivateAttr(default=None)
    # SDK-native destination selectors also govern whether a project can read a saved key.
    # A runtime key pins the resolved URL. None leaves SDK-specific precedence to its client.
    _sdk_endpoint_envs: dict[tuple[str, ...], str | None] = PrivateAttr(default_factory=dict)
    _sdk_config_envs: tuple[str, ...] = PrivateAttr(default=())

    def to_schema_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_none=True)


def descriptor_digest(descriptor: AdapterDescriptor) -> str:
    """Identify the execution target for strategy compilation, journal pins and resume (BL-163)."""
    data = descriptor.to_schema_dict()
    if descriptor._profile_base_url is not None:
        data["profile_base_url"] = descriptor._profile_base_url
    if descriptor._profile_read_settings:
        data["profile_read_settings"] = descriptor._profile_read_settings
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()
