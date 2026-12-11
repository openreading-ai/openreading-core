# Local CLI provider profiles

Proposed revision 3 on `feat/local-cli-providers`, based on `feat/visual-document-reading` at
`94c28bd`. Implementation starts after approval. [Product spec](../product/specs/local-cli-providers.product-spec.md)

## One reading path

A backend is a reader that accepts an OpenReading request. Give the installed Codex or Claude
Code CLI the selected document, the caller's instructions and the requested schema. Use one
model call whenever the selection fits. The model interprets the material, including which
quantities belong to a part or which contract term applies. OpenReading supplies context,
checks the result and builds its usual response. Each file in a batch keeps its own result.

A profile names the reader in `openreading.yaml`. Require `kind: local-cli`, `tool` and an
opaque `model`. Select another profile to change models by task. Optional `reasoning_effort`
uses the verified recipe switch, such as Claude's `--effort`. Omission keeps the native
preference. An unsupported explicit setting fails before dispatch. Reuse the existing
`pdf_dpi`, `timeout_s` and document deadline across preparation and calls.

Ship two YAML recipes, `codex` and `claude-code`. They contain the executable, argument
tokens, transport, budgets and reviewed allowances for features and native settings. Start
the executable directly, substituting whole tokens such as `["--model", "{model}"]`. Reject
option-like model values and control characters. An operator can register a local wrapper
with an absolute executable and JSON stdin/stdout through exported `OPENREADING_CLI_RECIPES`.
Reject duplicate names, including the shipped names. Project YAML only selects a recipe.

Use the existing registry for CLI, Python, strategy, compare, batch and HTTP. An explicit
backend authorizes that profile. An explicit config path, Python mapping or exported
`OPENREADING_CONFIG` authorizes its chain. Discovery alone cannot enlist a personal sign-in.
HTTP also requires deployment opt-in through `allow_http: true` and the caller's existing
scope. The fixed local-document MCP profile retains its current scope.

## What may receive a document

Before invoking a CLI that loads settings, inspect the active user, profile and managed
configuration, including settings-injected environment values. Each recipe accepts only
reviewed keys and values for routing, authentication or settings with no effect on content
access. Setup lists other key names and their sources. Use just the reviewed settings or
refuse with the setting that prevents a safe launch. This check covers each configured
recipient of instructions, document content or answers, including proxies, callbacks and exporters.

| Reader | Configuration and evidence |
|---|---|
| Codex | Resolve `model_provider`, its provider definition, actual base-URL origin, deployment and credential source from the child's settings. Native login status supplies the credential mode when available. Inspect `notify`, `otel` and `mcp_servers` independently of model tools. A notification can receive `input-messages` and `last-assistant-message`. An exporter with `otel.log_user_prompt` can receive prompts. |
| Claude Code | `claude auth status --json` can report `loggedIn`, `authMethod` and `apiProvider`. Startup adds `apiKeySource`. Determine the region and gateway origin from the actual child environment, settings and referenced cloud profile. Examples include `AWS_REGION` for Bedrock and `ANTHROPIC_BASE_URL` for a gateway. Inspect the settings `env` block for content export such as `OTEL_LOG_USER_PROMPTS`. |

For Codex installations with extra settings, test `exec --ignore-user-config` with the
existing credential store. Pass `-c 'model_provider="corp"'` and reconstruct the selected
`model_providers.corp` definition using reviewed keys such as `base_url`, `wire_api` and
`env_key`. Preserve applicable route and effort overrides. Keep credential values out of
argv. The installed help describes `-c` as a legacy override. Prove this combination reaches
the intended endpoint before shipping it. Use `codex mcp list --json` and
`codex debug prompt-input` on reviewed settings and harmless input. The prompt command lacks
`-m`, `--sandbox` and `--ignore-user-config`. Login status and doctor also lack the full read
flags. These commands provide supporting evidence until an exact-invocation test establishes
equivalence. [Codex configuration](https://learn.chatgpt.com/docs/config-file/config-reference)
and [notification payloads](https://learn.chatgpt.com/docs/config-file/config-advanced)

For Claude, safe mode still loads settings that can affect authentication or telemetry. If
extra user settings must be excluded, test restricted mode with a private `--settings` file
containing only the reviewed route and auth references. Require the same account and provider.
Show any unavoidable managed export, its recipient and payload category during setup. An
unreadable active policy, unknown content channel or hook that can rewrite instructions
blocks delivery. [Claude CLI reference](https://code.claude.com/docs/en/cli-reference),
[managed telemetry](https://code.claude.com/docs/en/monitoring-usage) and [Bedrock configuration](https://code.claude.com/docs/en/amazon-bedrock)

**Admission.** Compare the actual launch against the intended provider, destination, auth
source and content channels. Show which facts came from the CLI and which came from
settings. For example, the CLI can report Bedrock while the child configuration supplies
`us-west-2`. A mismatch refuses the read. An unconfirmed route detail also refuses by
default. Only the operator can accept a specific unknown, such as an undisclosed upstream
behind a known gateway, or an identified mandatory exporter. Record accepted uncertainty
on each run and bypass result reuse. An exception cannot override a mismatch or failed isolation.

Store `expect.provider`, `expect.destination`, `expect.auth_source` and `expect.channels` in
private operator state outside the project. A first explicitly selected, fully verified
profile can record its native route there without a setup prompt. Extra recipients and
exceptions require private setup. Project YAML, request bodies and `.env` cannot grant them.
A fingerprint covers executable path and hash, CLI version, recipe digest, route-affecting
arguments, forwarded environment names and values, and hashes of contributing native, cloud
and managed configuration files. Include settings-injected values and file additions or
removals. Use a private keyed digest for sensitive values. A change invalidates verification
and exceptions. Recheck against the saved expectation before a read or cache hit.

Bind the reviewed settings to the document process. A preflight requiring the production
invocation uses synthetic input and those same settings. Ordinary readiness performs local
checks. Report the observed auth source, sanitized recipients and verification outcome per
attempt. Keep internal endpoint names in operator state.

## Unattended execution

Use a stable, empty, private working directory per profile and private per-attempt staging.
Pass only recipe-listed, operator-exported variables. Exclude project dotenv values and the
project directory from executable lookup. Read selected sources through existing intake.
Use native executables on Windows and refuse shell shims. Check encoded argument limits
before launch, including Windows' 32,767 UTF-16 units and Linux's per-string bound. Use a
schema file where supported and refuse an oversized inline schema. Bound pipes, time and
output. On cancellation or forbidden activity, terminate and reap the process group or
Windows job and clean staging. [Windows limits](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-createprocessw)
and [Linux limits](https://man7.org/linux/man-pages/man2/execve.2.html)

- **Codex.** Start `exec --ephemeral --skip-git-repo-check --sandbox read-only` with stdin
  instructions, ordered `--image` attachments, `--output-schema`, `--output-last-message`
  and `--json`. Check the route before launching with image paths. Run `codex features list`
  with the recipe's feature switches. Disable tool-capable features and pass `--disable daemon_auto_start`.
  Refuse every enabled feature outside the reviewed set. Check MCP, external instructions,
  search and other tool surfaces separately. Exclude `--trust`. Any tool item or unknown
  action in the stream terminates the process. Require a successful terminal result.
  [Codex execution](https://learn.chatgpt.com/docs/non-interactive-mode) and [permissions](https://learn.chatgpt.com/docs/permissions)
- **Claude Code.** Use `--print --safe-mode --tools "" --strict-mcp-config`,
  `--permission-mode dontAsk --permission-prompts none --no-session-persistence`, and a short
  `--system-prompt`. Send image bytes through stream-JSON stdin. Use verbose stream-JSON
  output, `--include-hook-events` and `--json-schema`. Permit only `StructuredOutput` if the
  empty tool set prevents serialization. Check hook events and `system/init` for tools,
  MCP servers, plugins, skills, model, permission mode and auth source before releasing
  content. Use harmless input first if startup needs input. Accept `structured_output`
  from a terminal result with `is_error` false. [Safe mode](https://code.claude.com/docs/en/debug-your-config),
  [session events](https://code.claude.com/docs/en/headless) and [structured output](https://code.claude.com/docs/en/agent-sdk/structured-outputs)

Serialize startup per credential store only through the first authenticated provider event.
An init event listing a key source alone is insufficient. Reads can then overlap. If a
release exposes no early event, verify a short serialized auth probe or document its limit.
Recheck a possible refresh race under the lock and retry an unaccepted request once.
Definitive failures name the affected login, cloud credential, program or model setting.
Use existing retry categories and bounded, redacted diagnostics. Reads never wait for input.

## What the model sees

Every call identifies total page count, original selection, group number and count, and the
pages actually supplied. Label every attachment in order with its page, view, tile extent
and rotation. Include the available native text. Absence refers to the covered selection.

Reuse the branch's rotation-aware rendering. When a page rendered at `pdf_dpi` exceeds a
recipe image dimension, send an overview and overlapping grid tiles. Budget pages, images,
pixels, bytes and model context, counting each tile. Label any continuation with its original
page. Record **DPI sent to the CLI** from the actual image pixels and source extent, using
the smaller axis. For example, 1,568 pixels across 34 inches gives about 46 DPI. Internal
resizing can change that. Report uploaded dimensions only when observed. Include group-size
limits such as Claude's stricter bounds above 20 images. [Image sizing](https://platform.claude.com/docs/en/build-with-claude/vision)

Only oversized extractions need a second stage. Read consecutive groups with the same task
and schema. Each group receives all earlier observation IDs, values, sources and short
quotes, labelled as prior context. The model can include quoted definitions, units or table
headings for later groups. Give the same model one final text-only pass over every collected
row and excerpt. The model chooses the excerpts. OpenReading preserves them. If history,
final input or remaining pages exceed the budget, return partial and identify the incomplete
coverage or assembly. Plain parsing returns pages in source order. For DXF, use the existing
`project_dxf` layout, entity range, insertion path, units and conversion warnings as source
labels. DXF has no physical page number. [Adapter catalog](../src/openreading/adapters/README.md)

## Which values enter the response

Use the caller's file, inline or bank schema. An instructions-only extraction gets
`generic@v1` at ingress. Stored requests keep their meaning. A low-level extract without
a schema allows open field names. A typed-fields channel request alone keeps parse
semantics. Send the caller's instructions and stripped schema through stdin. Keep the
annotated original for the shared finalizer. Ordinary parsing returns Markdown and derived text.

Give both CLIs one reader instruction. Return what the selected material makes current.
Report a replaced value with its source and the passage giving its replacement precedence.
If different values still apply, report each with its source. Omit an absent or illegible
field even when the finished schema requires it. A later page alone establishes no precedence.

An observation carries its field, native JSON value, source page or view, and a short
verbatim quote. Use singleton enums for known names and nullable, closed properties for
declared nested objects. Keep `general_tolerances.linear` as an array. Reserve `value_json`
for open maps. Assign stable IDs from group and row ordinal, including item ordinal for
array fragments. In a single reply the model can reference rows by ordinal. Check page
membership and match quotes against native text on that page, allowing whitespace differences
for matching only. Flag mismatches and discard invalid page attributions. For scans, record
a model-reported quote or mark it unavailable for a visual fact. Page and quote alone do
not establish a field citation.

The single reply or final split decision accounts for every observation. Each value contributes
to the current record or is marked superseded with its replacement ID and supporting passage.
A change inside an object identifies its property path. When an amendment changes 60 days
to 45, the payment frequency can remain quarterly. Validate IDs, value preservation and
replacement links before applying response v0.4 section 4.6. A missing observation or
unsupported replacement leaves the unresolved values visible and the result partial.
Retain superseded rows and source pages in requested `backend_raw`. Emit `field_superseded`
even when raw output is off.

Apply section 4.6 to current values only. Collapse equal scalars and retain their sources.
Different current revisions become `["B","C"]` in source order. The shared schema check
flags `critical_field_invalid` for a scalar revision. Join declared array fragments in
source and item order. Quantities stay inside each part's row. The model can link two
fragments of the same item by source ID. Preserve duplicate purchases from distinct
occurrences. Keep uncertain occurrences visible.

The shared finalizer owns the response, warnings and `schema_check`. Reject duplicate JSON
members and nonfinite values. Usable content with malformed field data yields `partial` and
`backend_validation`. A missing successful terminal result fails the attempt. Unsupported
citations receive `field_citation_unavailable` when requested. [Response schema](../src/openreading/schemas/response.v0.4.json)

## Model identity and reuse

Record the CLI version, configured model, init model and usage-reported model per call.
Emit `model_substituted` only when init and terminal usage report distinct, resolved IDs
in the same provider namespace.
An echoed `opus` or a label decorated with `[1m]` supplies no canonical comparison. Report
`cli_version_changed` if the CLI changes inside one document. Meter observed usage only.

Reuse requires a resolved serving model exactly equal to the configured string on every
contributing call. Bypass reuse for mixed versions or models, unconfirmed identity or unknown
credential scope. Router, strategy and journal re-execution share the document and request
identity, CLI version, recipe digest, verified route, credential scope, model, effort and
render settings.

## Acceptance after approval

**First prove the native commands.** On Codex 0.177.1 and Claude Code 2.1.345, send synthetic
content through the exact recipes to controlled recipients. Check the selected endpoint and
prove excluded notification, MCP and telemetry receivers get no content. Exercise a managed
export, changed route and expired login. Prove Codex's legacy routing overrides, prompt
inspection, containment with an existing daemon and whether top-level `--no-daemon` and
`-a never` reach `exec`. Check Claude's empty tool set, hook events, user `CLAUDE.md` and
auto-memory. A test sentence must retain its articles with a benign “drop articles” hook
installed. Swap visibly marked attachments and include progressively smaller markers to
verify ordering and readable resolution.

**Run each CLI on the same fixtures in both modes.** Use one whole-document call, then force
one page per group with the same model, effort, schema and instructions. Verify multiple
nonempty groups and a real final reconciliation. Both results must independently match
the expected values below and agree with each other. Keep the expected records in the evaluator.

| Example | Acceptance |
|---|---|
| RFQ | Match every part and its ordered quantities, including multiplicity. `55335-053` has `[5,250,1000,2500]` and `69669-025` has `[1,100,500]`. The original is one page. Use the same two-page copy in both modes, with a part's quantities continued across the break. |
| Agreement | The four-page original must return `payment_terms.invoice_due_days == 60` and `payment_terms.payment_frequency == "quarterly"`. Use a short amendment in a test copy to require 45 current, 60 superseded with its page, and quarterly preserved. |
| Drawing packet | Require both current revisions B and C with their pages, the scalar-schema warning and the qualifying note from sheet three. Check the fine print on the rotated, raster-only D-size sheet two. Read sheets two and three individually. The sheet-three expectation includes `"revision": null`. |

Keep the existing mounting-bracket check on its six labelled fields, including printed spaces
and the trailing zero in `X.XX = ±0.010`. Check DXF layout references on the packet's DXF
counterpart. Add the synthetic fixtures, expected records and example catalog entries during
implementation. Report whole-record `critical_pass` and `n_critical` using the existing scorer
with `{"typed_fields": record}` and `schema=labelled_schema`. The bracket reference scores
`1.0` over six fields. Payment terms and part associations are gated on the named values.
Dropping an unrelated agreement clause can change the tracked score without failing those terms.

**Offline coverage and delivery.** Start with failing tests and fixture executables. Exercise
route changes, machine-only exceptions, supervision, serialized refresh, cache identity,
missing rows, continued arrays and the last page of a 40-page input. Cover the existing
surfaces, conformance and installed wheel. Use descriptor type `framework_loader`, subprocess
implementation, protocol 2, inline execution, executable provisioning, `cli_managed` auth
and `accepts_url: false`. Ship `strategy-config.v0.7` and `adapter-descriptor.v0.9` with
their constants, manifests, defaults, compatibility tests, pins and changelog. Update setup,
adapter catalog, warning codes and the environment documentation for `OPENREADING_CLI_RECIPES`,
including `.env.example`. Keep real model calls in the opt-in live lane and `make verify`
offline. Retire these proposal records and their marker when the feature ships.
