# Local CLI provider profiles

Proposed for review on `feat/local-cli-providers`, branched from `feat/visual-document-reading`
at `94c28bd`. The product spec includes a complete configuration and drawing command.
[Product spec](../product/specs/local-cli-providers.product-spec.md)

## Configuration and dispatch

A backend is a reader that accepts an OpenReading request. A provider profile names one
configured reader under `providers` in `openreading.yaml`. Add one profile kind, `local-cli`,
with required `tool` and `model` strings. Ship recipes named `codex` and `claude-code`.
A recipe describes how to start an installed program and exchange a document result with it.

Several profiles can use the same tool. For example, a strategy can select `claude-read` for
transcription and `drawing-review` for extraction. The profile supplies the literal model value
for every invocation. Model names are opaque to OpenReading. Reject empty values, leading
option markers, control characters and conflicting request overrides before launch. Optional
`pdf_dpi` and `timeout_s` follow the existing profile bounds and defaults of 150 DPI and
300 seconds. Only configured profile names enter the backend catalog.

Extend `strategy-config.v0.6` into a new `v0.7` with separate branches for the two profile
kinds. Keep file, inline mapping and strategy validation together in `openreading.config`.
The registry builds the adapter by kind, preserving per-call, batch and HTTP application
snapshots. Explicit backend selection, policy order, compare and strategy leaves already
resolve these names. HTTP callers select profiles from their deployment within their key scope.
The existing local-document MCP profile continues to own its fixed import path.

The descriptor is the machine-readable description of one reader. Use the existing
`framework_loader` response type for a reader delegated to an agent framework,
`adapter_impl: subprocess`, protocol 2 and inline execution. Declare `accepts_url: false`
and advertise only verified input support. The next descriptor schema should express
bring-your-own `executable` and `cli_managed` authentication. The conformance kit should accept
that combination without requiring an invented OpenReading secret. Local launch alone cannot
establish offline capability. [Adapter catalog](../src/openreading/adapters/README.md)

## Keep vendor options in YAML

Package the two recipes under `openreading.adapters.local_cli` as versioned YAML resources.
Each contains the executable name, ordered argument tokens, input and result formats, and
the commands for version checks, sign-in status and recovery. For example, two tokens
`["--model", "{model}"]` forward the selected model. All vendor switches, including the
unattended and sandbox switches, belong in these resources.

The runner substitutes typed values into complete tokens. An image slot repeats its argument
pair once per selected image. It starts the resolved executable directly and sends instructions
through stdin. Python owns process supervision and the wire decoders. There is no shell
evaluation, vendor option catalog or runtime generation of flags from help text.

For another installed tool, the operator can register a named recipe in an absolute YAML file
selected by the exported `OPENREADING_CLI_RECIPES` setting. The two shipped recipes work
without this setting. Custom names are additive and select an absolute executable. Support a
plain structured-JSON stdin/stdout protocol for compatible tools and local wrappers, alongside
the two vendor protocols. A wrapper receives the operation, instructions, stripped schema and
selected staged inputs and returns the same parse or field payload described below.
The operator owns that executable and its confinement.

For example, an operator could register this wrapper in the machine's recipe file.
The project would select `tool: archives-reader` and set its model in the provider profile.

```yaml
archives-reader:
  executable: /opt/archives/bin/read-document
  argv: ["--model", "{model}"]
  protocol: json-stdio-v1
```

Project YAML and request bodies can select a registered name. They cannot supply commands,
override recipe arguments, select credential files, or widen permissions. Resolve stock
executables from absolute directories on the operator's search path, excluding the project and
working directory. Use the existing dotenv provenance so a project file cannot set the recipe
registry, executable path, child startup options or credential destination. Pass only the
platform runtime and tool-specific authentication settings needed by the trusted recipe.

## Unattended execution on the installed CLIs

The local help pages inspected for this proposal were `codex-cli 0.177.1` and
`Claude Code 2.1.345`. These are research versions. Compatibility depends on the controls
the recipe needs. The first implementation check exercises those controls together.

| | Codex | Claude Code |
|---|---|---|
| Launch and input | Top-level `--ask-for-approval never`, then `exec` with `--ephemeral`, `--skip-git-repo-check`, stdin prompt and repeated `--image` arguments. | `--print` with one `--input-format stream-json` user message containing labeled text and image blocks. Close stdin after the message. |
| Result | `--output-schema` points to a generated schema file. `--output-last-message` names a fresh private result file. The `--json` event stream supplies terminal status and available usage. | `--json-schema` receives compact JSON. Read `structured_output` from a successful terminal result in `--output-format stream-json --verbose`. Check `is_error` and subtype. |
| Model permissions | Use a scoped read-only permission profile, with command networking disabled. Ignore user configuration and execution rules for the stock recipe. Disable shell tools, web search, hooks and external integrations. | Use `--restricted`, `--permission-mode dontAsk`, `--permission-prompts none`, `--strict-mcp-config` and `--no-session-persistence`. Disable customizations and general-purpose tools. Permit the built-in structured-result mechanism. |
| Sign-in recovery | Check with `codex login status`. Tell the operator to run `codex login`. | Check with `claude auth status`. Tell the operator to run `claude auth login`. |

A sandbox limits what a program or its tools may access. Codex's read-only mode alone can
allow reads outside the working directory. Its recipe uses restricted filesystem permissions
for the staging directory and minimal platform files. Legacy `--sandbox` overrides named
permission profiles, so omit it from that recipe. CLI authentication and model traffic use
separate access from model-issued commands. [Codex permissions](https://learn.chatgpt.com/docs/permissions)
and [Codex noninteractive mode](https://learn.chatgpt.com/docs/non-interactive-mode)

Claude receives image bytes directly, with filesystem and shell tools disabled. Its restricted
mode controls agent tools. Machine-managed policy still applies. Preserve the CLI's native
sign-in path, including keychain access under a normal login. Claude's `--bare` mode excludes
that login. Show an incompatibility if the installed CLI or machine policy cannot establish
the recipe's restrictions. [Claude CLI reference](https://code.claude.com/docs/en/cli-reference)
and [Claude structured results](https://code.claude.com/docs/en/agent-sdk/structured-outputs)

Each attempt gets a private working directory outside the caller's repository, generated
filenames, fresh result destinations and pipes without a controlling terminal. Materialize URL
inputs through OpenReading's existing intake checks. Stage selected content without symlinking
source files or exposing sibling documents. Close stdin after delivery, drain bounded output
concurrently, and remove temporary files on every exit. Enforce deadlines while writing,
reading and waiting. Terminate and reap the owned process tree on timeout, overflow or
interruption, using process groups on POSIX and job objects on Windows. CLI diagnostics and
transcripts can contain document text or credentials. Keep them out of errors, logs, the
journal and `backend_raw`. Ending a local process establishes local cancellation only.

## Preserve the drawing evidence

Use the branch's existing source-page selection, rotation-aware PDF rendering and DPI limits.
Share those helpers with the vision profile where their behavior matches. Bound pixels,
attachment bytes and aggregate input before allocating or launching. Preserve effective DPI
and render warnings. Pair each rendered sheet with its original page number and bounded native
text when present. The image remains available for title blocks, symbols and raster-only scans.
Treat instructions printed in a document as source evidence. Preserve diameter signs, degree
marks, units and significant zeros in transcriptions of dimensions and tolerances.

Parse one selected page at a time, returning Markdown and derived plain text in source order.
Extract across all selected pages of one document in one invocation. This lets a revision on
one sheet qualify notes on another. An empty selection or an oversized extraction reports
what the caller can change. Page one alone cannot stand in for the requested set. Platform
batching applies the same rules to every file, with separate directories, records and errors.

For native DXF, reuse `openreading.adapters.dxf.entities.project_dxf` with the existing
optional dependency. Send bounded layout, entity, handle, unit and decoded callout evidence.
Preserve its partial-conversion warnings and its refusal of physical page ranges. The same
handle can appear in multiple block insertions, so keep the existing layout and insertion
path. A model-generated value has no verified field citation merely because its text matches
a source entity. [Adapter catalog](../src/openreading/adapters/README.md)

## Request the fields and validate the result

The public response schema describes the entire OpenReading result. The model supplies only
document content. OpenReading owns status, backend identity, source page numbers, usage,
warnings and the final `response.v0.4` envelope.

Plain parsing uses a small native output schema requiring a `markdown` string. Extraction uses
the caller's file, inline schema or bank entry resolved at the existing ingress. An extraction
request with instructions alone gets `generic@v1` there. A stored request keeps its original
meaning. An explicit low-level extract operation without a schema uses open field names.
Requesting the typed-fields output channel alone keeps ordinary parse semantics.
Send instructions and the full schema delivered by `router.finalize.strip_request`
in the prompt. The original annotated schema stays in core for the final check.

For extraction, build a native wire schema for an array of **observed fields** inside an
object. An absent field has no array entry, even when the user's schema requires that field.
For example, the drawing can yield `{"name":"revision","value":"B"}` and
`{"name":"sheet_count","value":1}`. A known property gets a branch with its literal name
and supported native value shape, including enums. Open objects, complex values and schemas
outside the common provider subset can use a row such as `{"name":"lengths","value_json":"[3,4]"}`.
Decode that string as one JSON value, preserving nested rows, numbers, nulls and printed strings.
A small generic array
schema handles open field names or schemas exceeding the native grammar or argument-size budget.
Choose the representation before launch and always send the caller's schema in the prompt.
This gives both CLIs a strict outer grammar without demanding invented values.
[OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
and [Claude structured results](https://code.claude.com/docs/en/agent-sdk/structured-outputs)

Validate the terminal payload locally before constructing `TypedField` values. Reject duplicate
keys, conflicting field entries, nonfinite numbers and malformed JSON. The shared finalizer
checks usable fields against the original schema and reports missing or invalid critical values.
Keep schema mismatches visible through `schema_check`, including its hash and bank reference.
A successful terminal message with malformed field data yields `partial` with the existing
`backend_validation` error. An attempt lacking a successful terminal message fails at the
transport boundary. A channel is one named part of the response, such as confidence.
Unavailable geometry, field citations, confidence or table cells produce their usual warnings
when requested.

## Failure, setup and identity

| Condition | Observable behavior |
|---|---|
| Missing binary, unsupported option or sandbox failure | Name the program and the missing requirement. Refuse the attempt with its protections intact. |
| Login missing or expired | Map supported diagnostics to `no_credentials` or `auth_rejected` and keep the recipe's sign-in hint through the shared readiness, CLI, HTTP and batch error paths. |
| Model unavailable or access denied | Name the configured profile and model. Identify the YAML setting or permission to check. |
| Rate limit, transient service failure or timeout | Use the existing retryable category and the caller's fallback order. An explicit document deadline replaces the per-invocation timeout across staging and all calls. Preserve completed parse pages as partial at that deadline. |
| Refusal, truncation or malformed terminal result | Surface refusal as an adapter error. Mark usable truncated content partial. Reject a missing terminal result even when the process exits zero. An unknown failure gets a bounded diagnostic with the exit status. |

The setup wizard writes the same profiles as hand-authored YAML and offers a local status
check. Defer its OpenReading keychain requirement to flows that store OpenReading keys.
Ordinary readiness can check the executable and dependencies offline. A sign-in status check
can establish what the CLI reports locally. Model access is proven by a real extraction.
Meter only counters reported by the CLI. Missing usage follows the existing cost-unavailable path.

Pin the tool, recipe digest, configured model and render settings in cache and journal identity.
The router and strategy caches currently use a version string. Both need the same profile
identity to distinguish, for example, two tools behind the same renamed profile. Record the
actual CLI and model versions when reported. An unresolved model alias or executable identity
should bypass cross-run result reuse. An alias such as `opus` can change its target.

## Delivery and proof

1. After approval, exercise both installed recipes on synthetic content. Verify image delivery,
   terminal result selection, native sign-in compatibility, unattended denial and scoped reads.
   Record each CLI version and model. Release support only for combinations demonstrated to work.
2. Write offline failures first for config resolution, both transports, supervision and schema
   checking. Use fixture executables to inspect actual argv, cwd, stdin and exit handling.
   Cover a missing binary, expired login, unsupported control, noisy streams, exit-zero error,
   oversized input, timeout during I/O, cancellation and cleanup of descendants.
3. Run conformance in parse and extract modes with fresh instances. Exercise CLI, Python, HTTP
   scope, compare, strategy, concurrent batches, setup without a keychain, and cache or replay
   after a profile edit. Package and load the YAML recipes from the installed wheel.
4. Use the existing bank examples in the opt-in live lane for both configured CLI profiles.
   Pass the mounting-bracket expected record to the scorer as `{"typed_fields": record}`.
   Require all six critical fields to pass, including `49051-069`, revision `B`, inch units
   and `X.XX = ±0.010`. Check rotated and raster-only sheets, notes on a later selected page,
   an absent critical field, and DXF layout references.
   A schema-valid wrong revision must fail the accuracy check. Keep expected answers outside
   the model input and report synthetic results separately from broader accuracy claims.
5. Run `make verify` offline. Move shipped behavior into the owning docstrings, catalog and
   setup help. Remove the proposal and its known-gap marker when the implementation lands.
