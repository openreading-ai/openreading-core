"""Schema-evolution meta-tests (DESIGN §7/§8) — the machinery that makes an accidental breaking
change impossible to ship silently:

* BACKWARD_TRANSITIVE: every released version's golden fixture validates against its own and
  every NEWER response schema, under the version-field substitution rule.
* Forward-tolerance: the response envelope parses unknown future fields and survives
  re-serialization (extra is not "forbid").
* Non-additive schema-diff gate: released vendored schema files are byte-frozen.
* Response-additivity twin: a response carrying none of the v0.3 fields still validates against
  v0.3 (the twin of the descriptor additivity test).
* x-stability registry agreement: the generated experimental-field registry equals the schema
  annotations.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from jsonschema.validators import validator_for

from openreading import schemas
from openreading.types import NormalizedResponse

SCHEMA_DIR = Path(schemas.__file__).parent
GOLDEN_DIR = Path(__file__).parent / "golden" / "response"

# Response versions with a golden fixture, oldest first. v0.3 and v0.4 are in-progress
# (unreleased) cuts and are NOT frozen: §6 permits editing an unreleased file during the
# milestone it ships in.
RELEASED_RESPONSE = ["v0.1", "v0.2", "v0.3", "v0.4"]


def _response_schema(version: str) -> dict:
    return json.loads((SCHEMA_DIR / f"response.{version}.json").read_text())


def _validate(schema: dict, instance: dict) -> None:
    validator_for(schema)(schema).validate(instance)


# --------------------------------------------------------------- BACKWARD_TRANSITIVE
def test_golden_fixture_exists_per_released_response_version():
    for v in RELEASED_RESPONSE:
        assert (GOLDEN_DIR / f"{v}.json").exists(), f"missing golden response fixture for {v}"


@pytest.mark.parametrize("golden_version", RELEASED_RESPONSE)
def test_backward_transitive_golden_validates_against_every_newer_schema(golden_version):
    """A frozen golden from an older version must validate against its own and every newer
    response schema. The substitution rule (§7) rewrites schema_version to the target schema's
    const first — schema_version is a per-version const, so a literal old value can never match a
    newer const. This is what proves additive evolution never broke an older instance."""
    golden = json.loads((GOLDEN_DIR / f"{golden_version}.json").read_text())
    start = RELEASED_RESPONSE.index(golden_version)
    for target in RELEASED_RESPONSE[start:]:
        schema = _response_schema(target)
        target_const = schema["properties"]["schema_version"]["const"]
        probe = {**golden, "schema_version": target_const}  # documented substitution rule
        _validate(schema, probe)


def test_backward_transitive_never_edits_old_goldens_or_schemas():
    """Guard: the substitution happens on a COPY; the golden files and old schemas are read-only."""
    before = {p.name: p.read_bytes() for p in GOLDEN_DIR.glob("*.json")}
    test_backward_transitive_golden_validates_against_every_newer_schema("v0.1")
    after = {p.name: p.read_bytes() for p in GOLDEN_DIR.glob("*.json")}
    assert before == after


# --------------------------------------------------------------- forward-tolerance gate
def test_response_envelope_tolerates_unknown_future_fields():
    """A synthetic instance with an unknown top-level field must parse under the current pydantic
    model and survive re-serialization (§7 forward-tolerance; §8 unknown-field tolerance is
    contract). 'ignore' drops the unknown so the re-serialized output stays schema-valid."""
    base = {
        "schema_version": "0.3",
        "status": {"state": "succeeded"},
        "backend": {"id": "future-backend", "type": "hosted_api"},
        "document": {"text": "hello"},
        "some_field_from_a_newer_version": {"nested": [1, 2, 3]},
    }
    obj = NormalizedResponse.model_validate(base)  # must NOT raise
    out = obj.to_schema_dict()
    assert "some_field_from_a_newer_version" not in out  # dropped, not fabricated
    schemas.validate_response(out)  # survives re-serialization as a valid response


# --------------------------------------------------------------- non-additive schema-diff gate
# sha256 of every RELEASED vendored schema file. Editing any of them (immutable per §8) flips this
# test red. Unreleased v0.3 files are intentionally absent — they may still change this milestone.
# Re-pinned once, 2026-08-18: the openmanifold -> openreading project rename rewrote $id (domain
# openmanifold.dev -> openreading.ai), title, and the `billing_target` enum value in place across
# every released file. Deliberate identity change, not schema evolution — pre-1.0, never published
# to PyPI, so no consumer had pinned the old $ids. §8 immutability resumes from these digests.
# Re-pinned a second time, 2026-08-29, for request.v0.1.json alone: the `require_baa` field's own
# `description` said the gate admits "backends with a signed-BAA path". The router cannot see any
# agreement an organisation signed; it reads what a vendor publishes about its own BAA. Every prose
# page was corrected to "advertises a BAA, necessary and not sufficient" during the documentation
# repair, and this string was the last site still telling a reader the opposite in the file
# AGENTS.md names as the source of truth. Validation behaviour is byte-for-byte unchanged (a
# description is inert), so this is a documentation correction inside a schema rather than schema
# evolution, and a new version would have made every consumer migrate for a sentence.
# request.v0.2.json frozen at cut, 2026-08-31 (M12, security review): additionalProperties:false
# now closes every nested object node, not only the top level, matching the pydantic mirrors'
# extra="forbid" (openreading.types.request). request.v0.1.json is untouched and stays frozen
# above — this is a new file, not an edit to the old one.
_FROZEN_RELEASED = {
    "import-job.v0.3.json": "84afea373a31c4f2f1f01977dac3ba3e662ad9e7d35f5d0e9bd228dea9ca7965",
    "agent-document-tool.v0.4.json": "82cc73a08f1543c31b116eb5450d355850be1b4982c0b47c4e787b269f6ddb0b",
    "local-document.v0.4.json": "45328ff803b0537d64431201d0acf6bf5bc921b4f39c8e46369f7cebb14c87e9",
    "import-job.v0.2.json": "bfb15572474bbe2598e13f5103bf6c0792aa1e26943f9f7a560c586041e1aaf8",
    "document-tool.v0.3.json": "b41b87e8995e5babf1903e2c8723e42aeb054e4ceb4d0d09f8e2b2f2b99d74ed",
    "agent-document-tool.v0.3.json": "e4a63ce3658626db83a75677a27d3388b4b837e6e6fa8d186710b6f076257268",
    "passage.v0.3.json": "b17536a4bcbc045f7cac1b1c9104e2a3866f9fd2ea069b1148c9daf54720fafd",
    "local-document.v0.3.json": "5b6d20e45fea7e3dfa7750868d82d1ba571ba346ac387341a956f323ee14e9fa",
    "selection-tool.v0.1.json": "021d58f1a7e36cbfb47cf25e37c720366a8242d2e512c5d24ceb610aa7ce59f9",
    "import-job.v0.1.json": "cf38432320ce5f6a736249170f2fe79a97a7e3f15fb8ce7ca746f6229392f669",
    "document-tool.v0.2.json": "d78d87a6fdf836b4ddbd1c41387a7944c14fa7d90136cd4db967d7736f83b5d4",
    "local-document.v0.1.json": "626ed168340d2ecf0410d3321bed573cd2a1003ba834dfb04c121453ffb3c1b5",
    "local-document.v0.2.json": "77615561a24b5f7fa8ff2e5a93b24c003ac2a37f0999c2b4b473ea2ae246bfe2",
    "passage.v0.1.json": "4eebac39056b9e0072d08d61bad04b9cd717d3a657cb3bc488d40feb38e25ae9",
    "passage.v0.2.json": "ca6771dd18f3c914e471f0d07e4e520a4b8545bc3dcd043f034930d95f07c077",
    "agent-document-tool.v0.1.json": "1f542ed26c062b262effa222909ec1e899bc319a7510c7a8b3c4c2f36948b900",
    "agent-document-tool.v0.2.json": "ae35988f90b38af39bd9ab7016b5d3cabda13a7bbe5c71dd777443e11ed82183",
    "request.v0.1.json": "c3fdc3ee4e3fcf5eddc3a7d6be4ef3fb938479f1f982f47d0f72a6b2e4f42a26",
    "request.v0.2.json": "31a32a3b1d1c59a76066477b2565bab39a5fdc197cbbdaf850fb3e7b5d181ad4",
    "response.v0.1.json": "41a1506091027f894508327b50d27f47205dd689f9d5dcfc48b3375ea19d0772",
    "response.v0.2.json": "aad609e0ad1e1d09891bd1a19649b352532ef12443dfc44cc08342cefa9f6d69",
    "adapter-descriptor.v0.1.json": "fb5f5f366ae06c8f8c536e1a2300b8a5b17387308050e4ac0c2e4b7ae03818f8",
    "adapter-descriptor.v0.2.json": "ca7ae59c46e1fad2d216ec30139f1899d630a33b5fd1d9d94fb1a91f6fb5449f",
    "comparison-report.v0.1.json": "ad7cb3154bd6dc4083682f7f356cd33e34c8c898297be77b5fb63f8a6953d4c3",
    "strategy-config.v0.1.json": "1080ed4b28d0455766ed5789535c8d4d075eb73b78d167d18c79ed582cd5c0b2",
}
_UNRELEASED = {
    "import-job.v0.4.json",
    "document-tool.v0.1.json",
    "document-tool.v0.4.json",
    "selection-tool.v0.2.json",
    "local-document.v0.5.json",
    "passage.v0.4.json",
    "agent-document-tool.v0.5.json",
    "response.v0.3.json",
    # Schema check: the optional top-level `schema_check` object (not yet byte-frozen):
    "response.v0.4.json",
    "adapter-descriptor.v0.3.json",
    "comparison-report.v0.2.json",
    # Manifest v0.6 — new/in-progress this milestone (not yet byte-frozen):
    "adapter-descriptor.v0.4.json",
    "batch-result.v0.1.json",
    "corpus-report.v0.1.json",
    # Plain v0.7 — new/in-progress this milestone (freeze at milestone end):
    "strategy-config.v0.2.json",
    # One file — `policy` closed to its nine typed keys (freeze at milestone end):
    "strategy-config.v0.3.json",
    "strategy-config.v0.4.json",
    "strategy-config.v0.5.json",
    "strategy-config.v0.6.json",
    "strategy-config.v0.7.json",
    "strategy-config.v0.8.json",
    # Leaderboard (BL-160) — brand-new family this milestone (not yet byte-frozen):
    "leaderboard-report.v0.1.json",
    # Criticality scoring: per-backend weighted_f1, critical_pass_rate, n_critical_scored and
    # weights_version (not yet byte-frozen):
    "leaderboard-report.v0.2.json",
    # The removal set — batch intake dispatches every source, so `skip_reason`, the `skipped`
    # item state and `summary.skipped` all leave:
    "batch-result.v0.2.json",
    # The removal set — compliance, optimize_for and `auto` leave the request; the compliance
    # profile and the priority hints leave the descriptor; `policy` becomes one key:
    "request.v0.3.json",
    "adapter-descriptor.v0.7.json",
    "adapter-descriptor.v0.8.json",
    "adapter-descriptor.v0.9.json",
    # Pulse (internal/design/liveness.md) — brand-new family + the additive descriptor bump that
    # carries its optional `liveness` block (freeze both at milestone end):
    "liveness-report.v0.1.json",
    "adapter-descriptor.v0.5.json",
    # BL-166 + BL-164 — additive descriptor bump carrying idempotency_supported/cancel_supported
    # (one bump for both defects; not yet byte-frozen):
    "adapter-descriptor.v0.6.json",
    # Ledger T1 (internal/design/ledger.md §5.4) — brand-new families this milestone, first shipped by
    # T1 (not yet byte-frozen):
    "step.v0.1.json",
    "journal.v0.1.json",
    # Ledger T4a (AC-8) — additive descriptor bump carrying the optional `protocol_version`
    # integer (not yet byte-frozen):
}


@pytest.mark.parametrize("name,digest", sorted(_FROZEN_RELEASED.items()))
def test_released_schema_files_are_byte_frozen(name, digest):
    actual = hashlib.sha256((SCHEMA_DIR / name).read_bytes()).hexdigest()
    assert actual == digest, (
        f"{name} is a RELEASED (immutable) schema file but its bytes changed — cut a new version "
        f"instead of editing it in place (§8)."
    )


def test_every_versioned_schema_file_is_either_frozen_or_unreleased():
    """No released version can slip in unpinned: every vendored vX.Y.json is either in the frozen
    set or explicitly on the unreleased list."""
    assert not (_FROZEN_RELEASED.keys() & _UNRELEASED)
    for p in SCHEMA_DIR.glob("*.v*.json"):
        assert p.name in _FROZEN_RELEASED or p.name in _UNRELEASED, (
            f"{p.name} is neither frozen-released nor listed unreleased — pin it or list it."
        )


# --------------------------------------------------------------- response-additivity twin
def test_response_additivity_a_pre_v0_3_response_still_validates():
    """Twin of the descriptor additivity test: a response using none of the v0.3-added fields
    (document.confidence / channel_provenance / schema_url) must remain valid under v0.3."""
    pre_v03 = {
        "schema_version": "0.3",
        "status": {"state": "succeeded"},
        "backend": {"id": "pymupdf", "type": "oss_library"},
        "document": {
            "text": "hello",
            "pages": [{"page_number": 1, "blocks": [{"type": "text", "text": "hello"}]}],
        },
        "orchestration": {"strategy": "x"},  # a v0.2 field, still fine
    }
    schemas.validate_response(pre_v03)
    for forbidden in ("confidence", "doc_type"):
        assert forbidden not in pre_v03["document"]
    assert "channel_provenance" not in pre_v03 and "schema_url" not in pre_v03


# --------------------------------------------------------------- leaderboard-report v0.1 -> v0.2
_LEADERBOARD_V01 = {
    "schema_version": "0.1",
    "dataset": {"path": "ds", "case_count": 1, "case_names": ["a"]},
    "backends": [
        {
            "backend_id": "pymupdf",
            "rank": 1,
            "mean_score": 1.0,
            "n_cases": 1,
            "n_scored": 1,
            "errors": 0,
            "non_deterministic": False,
            "dimensions": {"text_contains": 1.0},
        }
    ],
    "cases": [{"name": "a", "winner": "pymupdf", "scores": {"pymupdf": 1.0}}],
}


def _leaderboard_schema(version: str) -> dict:
    return json.loads((SCHEMA_DIR / f"leaderboard-report.{version}.json").read_text())


def test_leaderboard_v0_1_still_validates_its_old_fixture():
    _validate(_leaderboard_schema("v0.1"), _LEADERBOARD_V01)


def test_leaderboard_v0_1_report_validates_against_v0_2_under_substitution():
    """Additive: a v0.1 report carries no criticality field, and every field v0.2 adds is
    optional."""
    _validate(_leaderboard_schema("v0.2"), {**_LEADERBOARD_V01, "schema_version": "0.2"})


def test_leaderboard_v0_1_refuses_the_v0_2_fields():
    import jsonschema

    row = {**_LEADERBOARD_V01["backends"][0], "weighted_f1": 0.5}
    with pytest.raises(jsonschema.ValidationError):
        _validate(_leaderboard_schema("v0.1"), {**_LEADERBOARD_V01, "backends": [row]})


# --------------------------------------------------------------- request nested-strictness parity (M12)
def _walk_object_nodes(node: dict, path: str, skip_subtrees: frozenset[str]):
    """Yield (path, node) for every JSON-Schema object node (``type: object`` + ``properties``)
    reachable from `node`, depth-first, without following `$ref`/`$defs` (the request schema is
    built entirely inline, unlike response). `path` is dotted for a property and suffixed `[]` for
    array items. Recursion stops at any path listed in `skip_subtrees`: that value is a caller-
    supplied blob the wire contract does not own, not a field of the request shape itself."""
    if path in skip_subtrees:
        return
    if node.get("type") == "object" and "properties" in node:
        yield path, node
    for name, sub in (node.get("properties") or {}).items():
        if isinstance(sub, dict):
            yield from _walk_object_nodes(sub, f"{path}.{name}" if path else name, skip_subtrees)
    items = node.get("items")
    if isinstance(items, dict):
        yield from _walk_object_nodes(items, f"{path}[]", skip_subtrees)


def test_request_schema_extraction_schema_value_stays_open():
    """Twin of the structural walk above: `extraction_schema.json_schema` is deliberately EXCLUDED
    from the additionalProperties sweep because its value is an arbitrary caller-supplied JSON
    Schema (routed to the backend's native extraction mechanism), not a field this contract
    defines the shape of. Pin that the node exists and carries no `additionalProperties` /
    `properties` of its own, so a future edit cannot accidentally close it back up."""
    node = schemas.request_schema()["properties"]["extraction_schema"]["properties"]["json_schema"]
    assert node.get("type") == "object"
    assert "properties" not in node and "additionalProperties" not in node


# --------------------------------------------------------------- x-stability registry agreement
def test_x_stability_registry_matches_schema_annotations():
    """The generated registry (§8) and the raw schema annotations must agree — neither can drift
    without the other. channel_provenance is the one experimental field in v0.3."""
    registry = schemas.experimental_fields()
    assert registry == {"channel_provenance"}

    # cross-check against the raw annotation so a rename of the field or the keyword is caught
    resp = schemas.response_schema()
    assert resp["properties"]["channel_provenance"]["x-stability"] == "experimental"
    # nothing STABLE is mislabelled experimental
    assert "text" not in registry and "schema_version" not in registry
