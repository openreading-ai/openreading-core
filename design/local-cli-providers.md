# Local CLI provider profiles

Proposed revision 2 on `feat/local-cli-providers`, based on `feat/visual-document-reading` at
`94c28bd`. Implementation begins after approval. [Product spec](../product/specs/local-cli-providers.product-spec.md)

## Give the model the document and the task

A backend is a reader that accepts an OpenReading request. These backends run the installed
Codex or Claude Code CLI with the caller's instructions, selected content and requested result
shape. The model decides which passages matter and how facts relate across the document.
For example, it associates each RFQ quantity break with its part and interprets the deadline
in the buyer's time zone. OpenReading supplies source context, enforces access boundaries and
validates the returned data. Domain knowledge lives in the caller's schema and the model.

Use one document-bearing call when the selection fits. Each file in a batch keeps its own
context, response and error. Plain parsing asks for a faithful transcription. Extraction
preserves the user's question, including requests to interpret a clause or distinguish two
revisions. A short reader instruction treats document content as evidence and permits omission
of illegible facts. The model keeps its normal reasoning within the task.

## Profiles and launch recipes

A profile names a configured backend in `openreading.yaml`. Require `kind: local-cli`, `tool` and
an opaque `model` string. Two profiles can choose different models for the same installed CLI.
An optional `reasoning_effort` maps to a verified recipe argument, such as Claude's `--effort`.
Omission preserves the CLI's configured effort. An unsupported explicit setting fails before
dispatch. Keep the existing `pdf_dpi` and `timeout_s` bounds and defaults. An explicit document
deadline replaces the per-invocation timeout across preparation and all calls.

A recipe is a YAML resource describing the executable, literal argument tokens, transport,
per-call limits and startup checks. All vendor flags and reviewed feature names live there.
The runner substitutes whole arguments such as `["--model", "{model}"]`. It rejects option-like
model values, control characters and conflicting request overrides. Start the executable
directly. Send the instructions and the caller's schema in the prompt through stdin.
Deliver the native output schema separately using the transport declared by the recipe.

Ship recipes for `codex` and `claude-code`. An operator can register another program or
wrapper using an absolute YAML file named by the exported `OPENREADING_CLI_RECIPES` setting.
A custom recipe names an absolute executable and can use the simple JSON stdin/stdout
protocol for selected inputs and structured results. Reject duplicate names, including either
shipped name. Project YAML selects a recipe by name. The operator owns any custom executable,
its allowed capabilities and its confinement.

Build profiles through the existing registry and keep the CLI, Python call, batch and HTTP
configuration scopes. Explicit local selection of the backend authorizes that profile. An
explicit config path, Python mapping or shell-exported `OPENREADING_CONFIG` authorizes its
configured chain. Discovery alone can list profiles. A cloned project's YAML or `.env` cannot
silently enlist a personal sign-in through a default, strategy or all-ready comparison.
HTTP requires `allow_http: true` on that deployment profile plus the existing caller scope,
including for indirect dispatch. The fixed local-document MCP import keeps its existing scope.

## Establish the destination before releasing the document

Use the installed CLI's native provider, account and credential store. Setup shows the effective
provider, destination and authentication source before saving the profile. For example,
“This profile will use Amazon Bedrock in us-west-2 with the AWS credential chain.” Setup saves
those facts under an optional `expect` mapping with `provider`, `destination` and `auth_source`.
A hand-authored profile can take its expectation from the operator's explicitly selected
native configuration. These assertions check the launch and cannot redirect traffic.

Setup and execution use the same resolved executable, arguments, native settings, environment
and working directory. The probe substitutes a harmless input for the document. Local status
commands such as `codex login status` and `claude auth status` give supporting evidence.
Their different subcommand flags make a successful status alone insufficient to establish
where a read goes. For Codex, pair the effective `model_provider` and provider origin with
the native credential source. For Claude, pair the effective provider and gateway or cloud
region with the reported auth method. A generic auth label or a model-generated statement
cannot establish an endpoint. Ordinary readiness is non-generating. A probe requiring
inference belongs in an explicit synthetic check.

Bind the checked launch settings to the actual child. Compare the effective provider and
sanitized destination, including a cloud deployment or region where applicable, and the
auth-source category. For a client that cannot report these before its first content event,
check the production invocation with synthetic input first and pin the same configuration
for the read. If the actual route cannot be established before sending user bytes, report
an unverified route and how to configure it. A change invalidates the check. Capture the
observed source category and route on every attempt, including an explicit unknown if startup
fails. Keep only these safe metadata in the attempt, optional journal and requested raw result.

Report login recovery for the verified route. A missing personal CLI session can name its native
login command. A Bedrock or Azure failure instead identifies the configured cloud credentials to
check. Serialize launches sharing a tool's credential store across OpenReading workers and
processes within the caller's deadline. On a possible refresh race, recheck that same route
under the lock. Retry once for a rejected, unaccepted request if the session now works.
A definitive rejection returns its recovery hint. Separate tools or credential stores can run
concurrently. [Claude authentication status](https://code.claude.com/docs/en/cli-reference)
and [Codex provider configuration](https://learn.chatgpt.com/docs/config-file/config-reference)

An unavailable model names the profile and its model setting. A missing executable or
unsupported unattended control identifies the local requirement. Rate limits and transient
service failures use the router's existing retry and fallback rules. Bound and redact
unknown diagnostics before reporting the failure and process exit status.

## Constrain host access while preserving reasoning

Use a stable, empty, owner-only working directory per profile, outside the project. Use a
separate private staging directory per attempt for selected attachments and output. Codex
receives generated absolute image paths. Claude receives image bytes through stdin. A
directory or glob never grants the model access to neighboring files. Read URLs through
OpenReading's existing intake. Forward only recipe-listed, operator-exported environment
variables, using dotenv provenance even for executable lookup. Resolve stock programs from
absolute directories on the operator's search path, excluding the project and working directory.
Keep native settings-based authentication under the CLI's own trusted configuration.

Use a native executable on Windows. Refuse `.cmd` and `.bat` shims and shell fallbacks.
Budget arguments after platform encoding and quoting, including the terminating null and
environment where applicable. Windows permits 32,767 UTF-16 units for the entire command
line. Linux also has a per-string limit, commonly 128 KiB on a 4 KiB-page system. Use a schema
file when supported. For an inline-only schema that exceeds the available argument space,
return a size error before sending content. Drain bounded pipes without a controlling terminal.
On timeout, overflow, interruption or forbidden activity, terminate and reap the owned process
tree and clean its staging directory. Use a POSIX process group or a Windows job object.
[Windows process creation](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-createprocessw)
and [Linux argument limits](https://man7.org/linux/man-pages/man2/execve.2.html)

**Codex.** Use `exec --ephemeral --skip-git-repo-check`, stdin instructions and `--image`
attachments. Read the final message from a fresh `--output-last-message` file under
`--output-schema` and require terminal success in `--json`. Use `--sandbox read-only`
for commands. Keep the operator's provider configuration in effect. In particular,
`--ignore-user-config` can discard `model_provider`. The design does not depend on `-c`
creating a permission profile. The installed `exec` has no permission-profile switch.

Before launch, run `codex features list` with the same feature switches and settings as the
read. Disable tool-capable features, including apps, plugins, hooks, image viewing and
generation, shell execution, browser and computer use, and subagents.
Pass `--disable daemon_auto_start`.
Compare **every enabled feature** with the recipe's reviewed allowlist. Unknown enabled entries
refuse the launch. Independently verify that MCP servers, search, external instructions and
other tools outside the feature list are inactive. Inspect the effective MCP configuration
and the model-visible instruction sources under the same settings. Use a routing-only native
configuration if needed, with the same verified destination and auth source. Exclude `--trust`.
Any tool item or unrecognized action in the event stream kills the process group and
invalidates the result. This catches unexpected behavior after startup. Admission controls
protect the input before then. Test with a daemon already running. Verify whether top-level
`--no-daemon` and `-a never` reach `exec`. Ship only a demonstrated unattended invocation.
[Codex execution](https://learn.chatgpt.com/docs/non-interactive-mode)
and [scope of Codex permissions](https://learn.chatgpt.com/docs/permissions)

**Claude Code.** Start from `--print --safe-mode --tools "" --strict-mcp-config` with
`--permission-mode dontAsk --permission-prompts none --no-session-persistence`. Set a short
reader instruction through `--system-prompt`. Use stream-JSON input and verbose stream-JSON
output with `--json-schema`. Allow only the serialization tool `StructuredOutput` if the
installed CLI needs it. Accept the terminal `structured_output` only from a successful
result with `is_error` false.

Safe mode preserves native authentication while suppressing user customizations. Managed hooks
can still execute. Restricted mode also drops user settings that may determine the provider.
Compare the two modes on the configured route before selecting any restricted variant. Check
startup events and `system/init` for allowed tools, MCP servers, plugins, skills, model,
permission mode and `apiKeySource`. Stop before accepting a reply on mismatch. Hold document
bytes until startup checks pass. If init requires input, use harmless input first under the
verified settings. Detect startup hooks and instruction sources during the document-free
check, including auto-memory, `CLAUDE.md` and managed policy that a flag cannot disable.
The stock recipes grant access to supplied content and the structured-result mechanism.
A host needing a document-local capability such as zoom can register a separately confined recipe.
[Claude safe mode](https://code.claude.com/docs/en/debug-your-config),
[session metadata](https://code.claude.com/docs/en/headless)
and [structured output](https://code.claude.com/docs/en/agent-sdk/structured-outputs)

## Preserve context across input limits

Use source-page selection, rotation-aware rendering and available native text from the visual
reading branch. Each recipe declares conservative bounds on pages, image count, dimensions,
pixels and bytes per call. Account for the model context budget and count every tile. Give the
model the whole selected document when possible. For an oversized page, send an overview and
overlapping detail tiles from a uniform grid. The same grid can expose footnotes in a contract
or fine print anywhere on a sheet. Keep source numbers and tile extents through normalization.

Record the transmitted pixel dimensions and physical extent for each view. Compute delivered
DPI from the smaller of horizontal and vertical pixels per source inch after resizing.
For example, 1,568 pixels across 34 inches gives about 46 DPI at any requested render setting.
Report further model-side scaling only when observed. Recipe limits account for group-size
effects such as Claude's stricter image limits above 20 attachments. [Image size and scaling](https://platform.claude.com/docs/en/build-with-claude/vision)

Split a long document into ordered groups that fit these bounds. For example, 40 pages under
an eight-page budget produce five groups when the other limits permit. Plain parsing assembles
the returned pages in source order. For a split extraction, give the same model one bounded
text-only pass over the observed rows and relevant excerpts from all completed groups.
It may associate an exception with its clause or join a table continuation.
Preserve conflicting observations and their sources. If a deadline or limit prevents full
coverage, return completed content as partial and identify the uncovered ranges or incomplete
assembly. For DXF input, reuse `project_dxf` and group its items by layout and bounded entity
ranges. Preserve insertion paths, units and conversion warnings. DXF evidence has no physical
page number. [Adapter catalog](../src/openreading/adapters/README.md)

## Return observations and check the original schema

For extraction, preserve the current choice of file, bank entry or inline schema. New
instructions-only requests get `generic@v1` at ingress. Stored requests keep their original
meaning. A low-level extract without a schema accepts open field names. A typed-fields
channel request alone keeps ordinary parse semantics. Send the stripped schema from
`router.finalize` and the caller's instructions.
Tell the model that `required` describes the finished record. Omit a field the source cannot
establish, even if it is required. OpenReading applies the annotated original locally.

The native output schema wraps observed fields in an array. A row carries a name, its native
JSON value and an optional source page. Use single-value enums for known names. Project
named nested objects as closed objects whose declared keys are required and nullable. For
example, `general_tolerances.linear` stays an array and an unreadable `angular` can be null.
Use `value_json` only for genuine open maps requiring arbitrary keys. Preserve explicitly
requested additional keys through that map. Schema descriptions and the shared final check
carry constraints outside the provider's native grammar. Ordinary parsing returns Markdown
with validated source-page labels and derives plain text.

Check each reported page against the pages actually sent in that call. Keep valid page
attribution with the observed values in optional `backend_raw`. Discard an out-of-range
attribution with a warning. Page membership alone cannot establish a citation. Equal complete
field observations collapse without type coercion, retaining all source pages. Distinct values
of the same field collect into a list in source order under response v0.4 section 4.6. Revisions
`B` and `C` become `["B","C"]`. The shared check emits `critical_field_invalid` for that
scalar schema and retains the other fields. Preserve item order and multiplicity within
declared arrays, including two identical purchases. Join disjoint continuation rows using
their source positions. Uncertain duplicates remain visible.

Reject duplicate members inside a JSON object, nonfinite values and malformed transport.
A valid terminal message with malformed field data yields `partial` and `backend_validation`.
An absent successful terminal result fails the attempt. OpenReading owns the response status,
identity, usage, warnings and `schema_check`. Requested unsupported channels such as field
geometry receive their existing warnings. An explicit request for field citations without
independent evidence receives `field_citation_unavailable`. [Response schema](../src/openreading/schemas/response.v0.4.json)

## Record the model that ran

Capture the CLI version per invocation, configured model, initialization model and any model
identified in terminal usage. If usage reports a different model from initialization, emit
`model_substituted` with both identifiers. A CLI version change between calls on one document
produces `cli_version_changed`. Meter only observed usage. Expose sanitized per-call metadata
in requested raw output. Raw diagnostics, account identifiers and tokens stay out of results.

Admit a completed result to reuse only when the CLI reports a resolved serving model exactly
equal to the configured string. An echoed request or an unreported identity supplies no proof.
Apply the rule to every contributing call and bypass reuse for mixed models or CLI versions.
Use the same identity in the router cache, strategy execution and journal re-execution pins.
Include CLI version, recipe digest, effective route and credential scope, model, effort and
render settings alongside the document and request. Before a hit, verify the current launch
identity against the eligible stored entry. If credential scope cannot be distinguished,
bypass reuse. An opaque alias needs no vendor lookup table.

## Implementation and acceptance after approval

1. Exercise the installed Codex 0.177.1 and Claude Code 2.1.345 on synthetic inputs first.
   Prove image delivery, clean instructions, owned process trees, noninteractive denial and
   route parity. Check Codex's top-level approval flag and Claude's empty tool list with
   structured output. Test a benign “drop articles” hook and verify a sentence containing
   articles survives verbatim. Check a configured enterprise route and an expired login.
2. Write failing offline tests with real fixture executables. Cover unknown enabled features,
   unexpected init or tool events, route drift before document delivery, shell shims, argv
   limits, refresh races, mixed model or CLI identities, cache eligibility and cleanup.
   Include a 40-page input with a marker on the last page. Exercise CLI, Python, HTTP scopes,
   compare, strategy, batches, wheel resources and adapter conformance.
3. Test both CLIs on existing examples across domains. The RFQ must keep each part's
   quantity breaks together. The agreement must distinguish quarterly payments from its
   60-day invoice term. Swapping the two parts' quantity lists or changing the invoice term
   to 90 days must take that example's critical score from one to zero.
   For the original mounting bracket, run `score(response, {"typed_fields": record}, schema=labelled_schema)`.
   Require `critical_pass == 1.0` and `n_critical == 6` in `score(...)["criticality"]`.
   The verbatim fixture scores internal spaces as printed. Missing spaces fail transcription.
   Dropping the last zero in `X.XX = ±0.010` also changes printed precision.
4. Add one synthetic three-page packet and a corresponding DXF under `examples/`, with expected
   records and entries in `examples/README.md`. Page one has revision B. Page two is a rotated,
   raster-only D-size sheet with revision C and small print away from the title block. Page
   three contains the only qualifying note and has no revision. Test the full set and each
   of the last two pages separately. The final page expectation carries `"revision": null`
   so an invented revision fails. Keep those expectations separate from schema-valid bank
   examples. Check DXF layout references and delivered pixels. The evaluator alone receives
   the expected records.
5. Ship `strategy-config.v0.7` and `adapter-descriptor.v0.9`. Use descriptor type
   `framework_loader`, `adapter_impl: subprocess`, protocol 2, inline execution, executable
   provisioning and `cli_managed` auth. Advertise only verified formats and `accepts_url: false`.
   A signed-out or unverified profile reports that state.
   Update schema constants, manifests, model defaults, byte pins, compatibility tests and
   changelog. Document `OPENREADING_CLI_RECIPES` in `.env.example` and in the reading module's
   environment section. Update the catalog, setup help and known warning codes. Preserve
   `response.v0.4`. Run `make verify` offline and keep real model calls in the opt-in live lane.
   Move shipped facts into code and remove the proposal records and marker at delivery.
