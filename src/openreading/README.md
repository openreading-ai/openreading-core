# OpenReading: an intelligent, policy-aware router for document processing

<sub>Docs home · [The command line →](cli/README.md)</sub>

> OpenReading returns one JSON structure for each document, whichever reader you select.

## What OpenReading is

A backend is a reader such as a library, hosted API, self-hosted model or installed command.
OpenReading wraps each reader's answer in a common JSON structure called the response envelope.
For example, `openreading parse sample.pdf --backend pymupdf` and the same command with
`--backend tesseract` print envelopes with the same field names.
You can compare the two results to find differences such as a misread invoice total.

A channel is one kind of output inside the envelope, such as plain text, tables, or per-block
confidence. When a backend cannot produce a channel, the envelope leaves it out rather than
inventing a value. `channel_provenance` lists the channels this run did produce. A `warnings[]`
entry names some of those gaps and not others, so read provenance rather than waiting for a warning
([The channel contract](derive/README.md#which-signal-to-trust-when-a-channel-is-missing)).

A backend policy lists the readers to try in order when a request names none.
An explicit backend runs directly. HTTP caller scopes restrict both forms of selection.

Start with the [installation instructions](../../README.md#install). The offline walkthroughs use local parsers.
Examples using an installed CLI may contact its model provider even when OpenReading runs on your laptop.

The CLI, Python API and HTTP server share the same request and response schemas.
Agents can also use [MCP tools](mcp_server/README.md) for the fixed local document workflow.

| Job | CLI `openreading …` | API (Python `openreading.*`; HTTP `openreading serve`) | Agent branches on |
|---|---|---|---|
| `parse` | `parse doc.pdf --backend X` | `run()`, `run_batch()`; `POST /v1/parse`, `POST /v1/batch` | the exit code, then `status.state` and `warnings[]` |
| `compare` | `compare a.json b.json` | `compare()`; `POST /v1/compare` | `headline.verdict`: `equivalent`, `divergent`, `mixed` |
| `strategy` | `parse --strategy X`; `route doc.pdf` | `run(strategy=)`, `route()`; `backend.id "strategy:X"`; `POST /v1/route` | `orchestration.outcome`, `attempts[].category`, `decisions[]` |
| `evals` | `benchmark run NAME --target backend:X`; `leaderboard DIR --backends X,Y` | CLI only | official reports or the ranked rows |

Source: `src/openreading/__init__.py` (The 3x3). Live truth: `uv run python -m pydoc openreading`.

### The mechanisms

Each mechanism below holds on every surface, and each links to the guide that demonstrates it.

- **One envelope over every backend.** `response.v0.4` is the contract. Every surface validates
  against it before a result leaves the process. [JSON Schemas](schemas/README.md), [The channel
  contract](derive/README.md).
- **Typed compare verdicts.** `compare` reads saved envelopes and returns a `headline.verdict` plus
  a closed set of finding codes. Closed means the list is fixed, so an agent can switch on it
  exhaustively. For example, `divergent` means the backends disagree on every channel compared,
  such as the text and the table cells. Over saved envelopes it runs no backend and costs nothing.
  The fan-out form, `compare doc.pdf --backends x,y,z`, is the exception: it runs every backend
  named, and each hosted one charges your own key. [Compare](comparison/README.md).
- **Replayable strategy traces.** A strategy is a tree of backends under quality gates. A gate is a
  test on each result that decides whether to accept it or move on. Every attempt carries
  one category from a closed vocabulary. `explain` renders the trace, and `replay --trace`
  re-executes its decisions. [Strategies](strategies/README.md).
- **You name the backends; selection is a lookup.** Three rules, in order: the backend you named,
  else `policy.backends` in written order, else `pymupdf`. Nothing is inferred, because core holds
  no fact it cannot verify. The router used to filter on a per-vendor compliance table, gate on a
  capability table and score on a "quality" number that was this project's own build priority;
  every input to all three was a claim it could not check, and being wrong routed a document to a
  backend the operator believed was excluded. [Routing and keys](router/README.md).
- **Ledger resume.** With `OPENREADING_LEDGER` set, a strategy run journals every step, meaning it
  writes each step to disk as it completes. `resume <run_id>` replays the recorded steps and runs
  the rest. [The run ledger](ledger/README.md).
- **Batch to corpus.** A corpus is a folder of documents you process as one job. A folder goes in
  and one `batch-result` comes out. Two of those results compare into one verdict per document.
  [Batch runs](batch/README.md).
- **Measured leaderboards.** `leaderboard` ranks backends on a dataset you supply, through the same
  scorer `compare --truth` uses. [Evals](evals/README.md).

### One document's path

Every document follows the path below, whichever backend answers.

<!-- diagram:src-openreading-1 -->
<p align="center"><a href="../../assets/diagrams/src-openreading-1.svg"><img src="../../assets/diagrams/src-openreading-1.svg" alt="A request resolves its named backend, policy chain, or default PyMuPDF. Ordered dispatch applies caller scope. The adapter submits, polls, and normalizes; derive produces shared channels. The response feeds comparison and strategy gates. A next rung returns to dispatch, while a ledger supports resume and replay." /></a></p>

<details>
<summary>Logical flow (Mermaid)</summary>

```mermaid
%%{init: {"theme":"base","fontFamily":"Arial","deterministicIds":true,"deterministicIDSeed":"openreading","htmlLabels":false,"themeVariables":{"fontFamily":"Arial","fontSize":"17px","lineColor":"#8194ad","textColor":"#183451","primaryTextColor":"#183451","primaryColor":"#edf3fc","primaryBorderColor":"#9db4d0","edgeLabelBackground":"#ffffff","clusterBkg":"#f5f8fc","clusterBorder":"#d7e1ee","titleColor":"#183451","actorBkg":"#edf3fc","actorBorder":"#9db4d0","actorTextColor":"#183451","actorLineColor":"#9db4d0","signalColor":"#527095","signalTextColor":"#183451","labelBoxBkgColor":"#fff4de","labelBoxBorderColor":"#c6953a","labelTextColor":"#70501b","loopTextColor":"#527095","noteBkgColor":"#edf3fc","noteBorderColor":"#9db4d0","noteTextColor":"#183451","sequenceNumberColor":"#ffffff","activationBkgColor":"#e7f3ee","activationBorderColor":"#679780"},"flowchart":{"curve":"monotoneY","nodeSpacing":32,"rankSpacing":48,"padding":18,"useMaxWidth":true},"sequence":{"useMaxWidth":true,"actorMargin":65,"messageMargin":38,"mirrorActors":false}}}%%
flowchart TD
  Q[/"request plus policy"/]:::src --> R1{{"named backend, policy chain,<br>or default pymupdf"}}:::gate
  R1 --> R2["ordered dispatch<br>apply server caller scope"]:::work
  R2 --> AD["adapter<br>submit, poll, normalize"]:::work
  AD --> DV["derive<br>text, tables, geometry"]:::work
  DV --> EN(["envelope<br>response.v0.4"]):::hero
  EN --> CP["compare<br>typed verdict"]:::out
  EN --> ST{{"strategy gates<br>accept or escalate"}}:::gate
  ST -- "next rung" --> R2
  ST --> LG[("ledger journal<br>resume, replay")]:::store
  classDef src fill:#f5f8fc,stroke:#a7b9d0,stroke-width:1px,color:#29445f;
  classDef work fill:#edf3fc,stroke:#9db4d0,stroke-width:1px,color:#183451;
  classDef gate fill:#fff4de,stroke:#c6953a,stroke-width:1px,color:#70501b;
  classDef good fill:#e7f3ee,stroke:#679780,stroke-width:1px,color:#245740;
  classDef bad fill:#fbeeee,stroke:#c78686,stroke-width:1px,color:#803d3d;
  classDef store fill:#e7f3ee,stroke:#679780,stroke-width:1px,color:#245740;
  classDef out fill:#edf3fc,stroke:#9db4d0,stroke-width:1px,color:#183451;
  classDef hero fill:#164bc5,stroke:#164bc5,stroke-width:1px,color:#ffffff;
  linkStyle default stroke-width:1.4px;
```

</details>

An adapter wraps one backend and exposes its declared capabilities through a static descriptor.
The router follows the caller's backend order and never branches on backend type. `derive`
computes every derived channel once, deterministically, so a declared channel always has an
implementation or a warning. Each strategy leaf names the backend it runs, and a rung is one
step in the sequence of backends a strategy tries. The ledger journals each rung as it completes.

## The map

The table below tells you which guide answers which need and how long each takes to read.

| You want to… | Guide | Read time |
|---|---|---|
| set up local OCR, language data, and Docling models | [Local setup](adapters/README.md#local-setup), or `uv run openreading help local-ocr` | 10 min |
| use Codex or Claude Code on one document or a folder | [Agent instructions](#invoke-it), [example YAML](../../examples/configs/17-installed-cli.yaml), [CLI profiles](adapters/README.md#installed-cli) | 5 min |
| set up a model endpoint and inspect credential sources | [Provider profiles](adapters/README.md#provider-profiles), `openreading help setup`, and `openreading help keys` | 5 min |
| retrieve retained local evidence through an agent | [MCP tools](mcp_server/README.md) | 5 min |
| inspect source spans and retained files | [Artifacts](artifacts/README.md) | 5 min |
| know what this is, where to go next, and how an agent uses it | this page | 10 min |
| understand and consume the response JSON across backends | [Response guide](schemas/README.md#understanding-the-response-json), or `uv run openreading help response` | 10 min |
| script it from a shell or CI: stdout, exit codes, `.env` | [The command line](cli/README.md) | 10 min |
| look up one CLI chapter without leaving the terminal | `uv run openreading help` lists the topics; `uv run openreading help batch` prints one | look up as needed |
| inspect the default chain, choose a backend and check its credentials | [Routing and keys](router/README.md) | 10 min |
| run backends in cascades or races under gates, then explain or replay the trace | [Strategies](strategies/README.md) | 20 min |
| pick a gate threshold from documents you labeled, instead of guessing | [Strategies, step 8](strategies/README.md#8-ask-for-thresholds-from-a-sample) | 8 min |
| find **where** two backends disagree on your documents, when you have no labels to judge with | [Compare](comparison/README.md) | 15 min |
| parse a folder into one JSON, then compare two runs of it | [Batch runs](batch/README.md) | 8 min |
| resume, replay, or erase a run from its journal | [The run ledger](ledger/README.md) | 8 min |
| run the same engine over HTTP, with auth | [The HTTP server](server/README.md) | 10 min |
| understand why a field is absent rather than wrong | [The channel contract](derive/README.md) | 5 min |
| run a public benchmark, then rank backends on your labeled documents | [Evals](evals/README.md) | 10 min |
| decide whether to approve this for regulated data | [What this software protects, and what it does not](../../SECURITY.md#what-this-software-protects-and-what-it-does-not) | 10 min |
| look up the exact JSON shapes and enums | [JSON Schemas](schemas/README.md) | look up as needed |
| look up a backend's variables, license, and runtime requirements | [Backend adapters](adapters/README.md) | look up as needed |
| call it from Python: `run()`, `route()`, `compare()`, `run_batch()`, and one exception type per condition | reference only: `uv run python -m pydoc openreading.api` | look up as needed |
| look up the pydantic models that mirror the schemas | reference only: `uv run python -m pydoc openreading.types` | look up as needed |
| register a local command for document reading | [Provider profiles](adapters/README.md#provider-profiles) and `uv run python -m pydoc openreading.adapters.local_cli.recipes` | look up as needed |
| look up configuration discovery, `policy.backends`, and the `providers:` grammar | reference only: `uv run python -m pydoc openreading.config` | look up as needed |
| start an extraction from a named schema, or look up what the bank ships | reference only: `uv run python -m pydoc openreading.schema_bank`, or `openreading help schema` | look up as needed |
| gate your own adapter against the conformance kit | reference only: `uv run python -m pydoc openreading.testing` | look up as needed |

### Every guide, by file

The same set as a reviewer's checklist, one row per file. The order is a reading order rather
than an alphabet: the front door, then this page, then one guide per surface, then the reference
pages you look things up in. Each guide stands alone and carries its own `See also` line, so
reading them out of order costs nothing.

| File | Guide | What is in it |
|---|---|---|
| [`README.md`](../../README.md) | The front door | Installation, first reads and choosing a backend. |
| [`src/openreading/README.md`](README.md) | Docs home | This page. The map above, plus how an agent drives the engine. |
| [`src/openreading/cli/README.md`](cli/README.md) | The command line | One JSON envelope on stdout, everything else on stderr, and an exit code a script can branch on. |
| [`src/openreading/router/README.md`](router/README.md) | Routing and keys | How a policy sets the default chain, why entries may be absent, and how to write `policy:`. |
| [`src/openreading/strategies/README.md`](strategies/README.md) | Strategies | Cascades, races and gates in `openreading.yaml`, and the trace each run leaves. |
| [`src/openreading/batch/README.md`](batch/README.md) | Batch runs | A folder, a glob or several files as one `batch-result` envelope. |
| [`src/openreading/comparison/README.md`](comparison/README.md) | Compare | Where two backends disagree on one document, as a verdict plus findings. |
| [`src/openreading/evals/README.md`](evals/README.md) | Evals | Public benchmarks, and ranking backends on documents you labeled. |
| [`src/openreading/ledger/README.md`](ledger/README.md) | The run ledger | Resume after an interruption and replay completed work offline. |
| [`src/openreading/server/README.md`](server/README.md) | The HTTP server | `openreading serve`: the same engine behind a local HTTP API that takes JSON or a file upload, with bearer auth. |
| [`src/openreading/adapters/README.md`](adapters/README.md) | Backend adapters | The catalog: each backend's formats, variables, and runtime requirements. |
| [`src/openreading/schemas/README.md`](schemas/README.md) | JSON Schemas | The contract every surface speaks, and how a version is cut. |
| [`src/openreading/derive/README.md`](derive/README.md) | The channel contract | Why a field is absent rather than wrong, and who computed it. |
| [`examples/README.md`](../../examples/README.md) | Example documents | Synthetic documents, expected records and a mixed folder example. |
| [`examples/configs/README.md`](../../examples/configs/README.md) | Example configurations | Complete files for backend selection, strategies and installed CLI profiles. |

Three more files sit at the repository root and are not guides. [`SECURITY.md`](../../SECURITY.md)
states the package's security boundaries and is the page to read before approving it for
sensitive data. [`CHANGELOG.md`](../../CHANGELOG.md) carries every breaking
change with the reason for it. [`AGENTS.md`](../../AGENTS.md) is the contributor contract, and
explains why there is no `docs/` directory: documentation lives in the module docstring beside
the code, and each directory's `README.md` indexes those places rather than restating them.
The Evals and Compare rows sound alike and answer different questions. `compare` has no ground
truth, so it can only tell you which fields two backends read differently. `leaderboard` scores
each backend against documents you labeled yourself, so it is the only one that can say which
backend is right. Label first, run the leaderboard, then use compare to read the disagreements it
surfaces.

The Next arrow at the top and bottom of every guide follows this table's order.

The subsystem guides share one section order covering what it gives you, mental model, walkthrough,
recipes, how it decides, reference, not built yet, see also. The command line and the HTTP server
add an Operations section to that order. [JSON Schemas](schemas/README.md) and [Backend
adapters](adapters/README.md) are lookup pages rather than walkthroughs, so they are organized as
tables. Every guide ends with a "Not built yet" section naming what is missing, then a "See also".
The two lookup pages add a "Maintenance" section for contributors after that. Reference truth stays
in docstrings. `uv run python -m pydoc openreading.<module>` prints a package's contract, and `uv
run openreading <cmd> --help` prints every flag. A guide demonstrates and points, and it never
restates a docstring. The maintenance rule is "Where a change gets documented" in
[`AGENTS.md`](../../AGENTS.md).

## Using OpenReading from an agent

For retained local evidence, start with the [MCP guide](mcp_server/README.md).
The [artifact guide](artifacts/README.md) explains page citations and local retention.

Everything an agent needs to act (succeed, retry, escalate, reject) is a typed field, not prose.

### Invoke it

For one run without YAML, use `parse` with `--backend claude --model opus` or `--backend codex --model gpt-5.4`.
These shortcuts require a model and create no saved profiles. The [folder example](../../examples/README.md#read-a-mixed-folder-with-an-installed-cli)
shows how to find partial responses and failed files in a batch report.

List configured readers with `uv run openreading backends`. An installed CLI profile appears by its configured name.
For example, the [sample configuration](../../examples/configs/17-installed-cli.yaml) defines `codex-read` and `claude-read`.
The profile name selects a program and model. The program uses its own sign-in and can send content to its provider.

```bash
OPENREADING_CONFIG=examples/configs/17-installed-cli.yaml uv run openreading backends
OPENREADING_CONFIG=examples/configs/17-installed-cli.yaml uv run openreading backends --check codex-read
```

The first command checks local availability. The second checks sign-in without passing a document.
Use `parse --backend NAME --config PATH` for a direct read or pass the same path to Python as `config=`.
On `parse`, use `--model ID`, `--effort high` or both to override a saved installed CLI profile for one run.
Omitting `--effort` keeps the saved `reasoning_effort` or the program's default. Other backends and strategies reject both flags.

With Codex or Claude Code, choose the output independently of the model.

- Omit extraction options for transcription. Consume `document.markdown` or `document.text`.
- Use `--extract` for unknown inputs. The model can name the document type within the generic schema.
  Add instructions with `--extract "Preserve printed identifiers"`. Instructions keep the same fields.
- Use `--schema drawing_title_block` for a defined set of fields. Inspect `typed_fields` and `schema_check`.
  A valid result can still contain a transcription error. Verify important values against the source.
- A folder yields one response or error per file. Inspect `items[].state` and each returned `response.status.state`.
  A succeeded item can contain a partial response, which `--save-dir` also saves.

Some hosted readers return their own fields regardless of the schema. See `uv run openreading help parse` for exceptions.

From a shell, the exit code is the first branch. `3` means it cannot run, and stderr says why:

```bash
uv run openreading parse sample.pdf --backend reducto > out.json; echo "exit=$?"
```
```text
[reducto] missing required credentials/config: REDUCTO_API_KEY. Sign up / configure: https://platform.reducto.ai
exit=3
```

To inspect a default chain before sending a document, run `route` without `--run`.
[Routing and keys](router/README.md) explains why the chain does not limit a directly named backend.

```bash
uv run openreading route examples/john_smith_1000_2026_01.pdf \
  --config examples/configs/17-installed-cli.yaml
```

The example defaults to `pymupdf`. Selecting `--backend claude-read` on a parse uses Claude Code directly.

From Python, `run()` returns the envelope as a dict. `POST /v1/parse` returns the same envelope
over HTTP ([The HTTP server](server/README.md)). This run uses the `offline_first` preset, a
strategy that ships with the package, so the `orchestration` block is present. Printed values
appear as trailing comments:

```python
import openreading
resp = openreading.run("sample.pdf", strategy="offline_first")
state = resp["status"]["state"]
outcome = resp.get("orchestration", {}).get("outcome")
codes = [w["code"] for w in resp.get("warnings", [])]
print(state, outcome, codes)                                        # succeeded ok ['confidence_unavailable']
print([a["category"] for a in resp["orchestration"]["attempts"]])   # ['succeeded']
if state == "failed" or outcome == "degraded" or "quality_below_threshold" in codes:
    print("escalate")
else:
    print("consume", len(resp["document"]["text"]))                 # consume 336
```

### Branch on typed fields

The three surfaces do not describe the same condition at the same resolution, so the first thing to
decide is which surface you call. Python raises a distinct exception type per condition and is the
only surface that separates all of them. HTTP returns a machine-readable `error.category`. The CLI
gives you an exit code. Exit `3` covers the six conditions in the `3` rows below, and their correct
actions disagree. [The command line](cli/README.md) lists every cause of exit `3`, not only these
six. An agent that must distinguish configuration refusal from a rate limit cannot use the CLI.

Source: `src/openreading/__init__.py` ("Let your agents decide", the triage playbook),
`openreading.api` (Exceptions) and `openreading.server` (HTTP status codes). Live truth: `uv run
python -m pydoc openreading`. If this table and that output disagree, the output is right. Fix the
table.

| Condition | CLI | Python | HTTP | What to do |
|---|---|---|---|---|
| clean parse | exit `0`, `orchestration.outcome` `ok` or no `orchestration` | returns a dict | `200` | consume `document` / `typed_fields` |
| every rung gated, best result kept | exit `0`, `orchestration.outcome` `degraded` + warning `quality_below_threshold` | same dict | `200` | escalate: a stronger backend, a `compare` strategy, or reject. Exit `0` does not mean clean |
| the time budget ended the walk | exit `0`, `orchestration.outcome` `degraded` + warning `budget_exhausted` | same dict | `200` | do **not** escalate. Raise `budget.max_duration`, or accept the result |
| a rung gated and a later one answered | exit `0`, warning `quality_escalated` / `fallback_used` | same dict | `200` | consume, and log the trail. Unattended, alert on it: a permanent host fault looks like a one-off blip |
| some channels or pages missing | exit `0`, `status.state` `partial` | same dict | `200` | consume what is present. `warnings[]` names what is missing |
| this backend has no confidence to give | exit `0`, warning `confidence_unavailable` | same dict | `200` | do not gate on a number that is not there |
| the allow-list permits no registered backend | exit `3` from a `parse` run. `route` prints the empty chain and exits `4` | `ScopeRefused` | `403`, `error.category` `scope_denied` | inspect the default chain and the caller's HTTP scope before retrying |
| retryable failure or deadline exhausted | exit `3` | `RetryableError` | `504`, `error.category` `retryable_exhausted` | retry later with backoff. Same CLI exit code as the row above, opposite action |
| a key is missing | exit `3` | `MissingCredentialsError` | `424`, `error.backend_code` `missing_credentials`, `missing_env[]` | provision the named vars |
| authentication rejected | exit `3` | `TerminalError` | `424`, `error.backend_code` `auth_rejected` | check the backend key or the installed CLI's own sign-in |
| the backend cannot do what you asked | exit `3` | `UnsupportedFeatureError` | `422`, `error.category` `unsupported_feature` | route to a capable backend |
| every backend in the plan failed | exit `3` | `PlanExhaustedError` | `502`, `error.category` `plan_exhausted`, `trail` | read `trail`. Each entry says why that rung failed |
| a batch had failures | exit `4`, `status.state` `partial` | dict, `items[].error.code` | `200` | retry the failed subset only. `items[].error.code` is the only error code you ever see |
| backends disagree on your documents | corpus verdict `divergent` | same | `200` | route it through a `compare:` plus `then:` strategy |

> [!IMPORTANT]
> Exit `0` does not mean the result is clean, and no exit code reports degradation.
> `orchestration.outcome` is the field that says so. A run where every rung gated still exits `0`
> with `status.state` `succeeded`. A CI gate written as `jq -e '.status.state == "succeeded"'`
> therefore passes a result this table tells you to escalate.

Read errors in the field each surface returns. For example, an installed CLI can report a usage limit.
The HTTP error then carries `error.category` of `terminal` and `error.backend_code` of `rate_limited`.
Use the backend code to distinguish a quota problem from a request to sign in again.
A [strategy](strategies/README.md) uses `on_error` to decide what to do next.
Its configuration keys can overlap with backend codes without covering every possible failure.
Inside a strategy trace, inspect `attempts[].code` for the specific cause.
See [reading an error](schemas/README.md#reading-an-error) for the difference between a failed call and a partial result.

#### What is closed, and what only looks closed

An open set means new values will appear, so match the ones you know and tolerate the rest. A
closed set means you can switch on it exhaustively today. Nothing inside `orchestration` is closed
at the schema level. In `response.v0.4.json` the block is `additionalProperties: true` with zero
declared properties. Every closure below is a guarantee made by code, not one a validator will
enforce for you.

| Value | Open or closed | Where the set lives |
|---|---|---|
| `attempts[].category` | closed, 13 values | `openreading.strategies.trace.CATEGORIES`, a real `frozenset` |
| `headline.verdict`, finding codes | closed | `comparison-report.v0.2.json`, with live-truth commands in [Compare](comparison/README.md) |
| `document.pages[].blocks[].type` | closed, 22 values | `response.v0.4.json` |
| `orchestration.outcome` | closed in code, `ok` / `degraded` | a comment in `strategies/trace.py`. No schema enumerates it |
| `decisions[].downgraded` | closed in code, 9 values | `openreading.strategies.decider.DOWNGRADE_REASONS` |
| `decisions[].point` | **open** | four values ship (`decide`, `gate_band`, `judge`, `route`). A code comment names only the first three |
| `warnings[].code` | **open** | known codes listed in the `openreading.schemas` docstring (`warnings[]`) |
| `status.error.code` | **open**, populated by some adapters, not an exhaustive vocabulary | `response.v0.4.json` types it as a bare string |
| batch `items[].error.code` | **open** | the adapter's `backend_code`, else the Python exception class name |
| HTTP `error.category` | closed in code | the status ladder in the `openreading.server` docstring |

Live truth for the two frozensets:

```bash
uv run python -c "from openreading.strategies import trace, decider; print(len(trace.CATEGORIES), len(decider.DOWNGRADE_REASONS))"
```
```text
13 9
```

### Read the trace

No LLM executor ships today, so every decision point resolves to the engine default. Read this
section to understand a run you are auditing, not to configure a model. The gap is in [Not built
yet](#not-built-yet).

A strategy run carries an `orchestration` block recording why every backend ran or did not. The
open and closed register above says which of its fields you may switch on. Two details decide
whether an agent reads it correctly.

**A gate that could not be measured also reports `fired: false`.** Each gate record carries
`predicate`, `threshold`, `observed` and `fired`, plus `skipped` when the signal was unavailable.
The wire key is `skipped`, and its value is a reason string. Check `skipped` before you read
`fired`, because a missing measurement is never dressed up as a pass:

```bash
uv run openreading parse sample.pdf --strategy offline_first 2>/dev/null \
  | jq -c '.orchestration.attempts[0].gates[] | select(.skipped)'
```
```json
{"predicate":"confidence_below","threshold":0.6,"observed":null,"fired":false,"skipped":"signal_unavailable"}
```

**`decisions[]` is not a log of every choice.** It records only the decision points an LLM is
allowed to take over. Those are a `decide:` node and the gray band of a `review_if:` gate. A gray
band is the range where a score falls between the accept and reject thresholds. A plain `pick:
best` selection is neither, so it leaves no decision record and no quality number. It appears only
as the `judged_lost` category on the losing attempts. An `offline_first` run prints
`.orchestration.decisions` as `[]`, and that does not mean nothing was chosen.

A decision record carries `decision_id`, `node_path`, `label`, `point`, `eligible`, `chosen`,
`decider`, `config_hash`, `strategy` and `downgraded`. **`eligible` is the audit hook.** It is the
candidate list the engine enumerated, so a second agent can assert `chosen` is in `eligible` and
prove the choice was in bounds. The engine builds that list, and a decision cannot exceed caller
scope.

The record below comes from step 7 of the [Strategies
walkthrough](strategies/README.md#7-declare-a-decision-point-run-it-without-an-llm-replay-it). Save
the `choose.yaml` shown there, then write the trace with `uv run openreading parse sample.pdf
--config choose.yaml --strategy choose > choose.json`.

```json
{"decision_id":"dp_fc18231afc32f40428df74a3fd","node_path":"root","label":"root","point":"decide",
 "eligible":["text_layer","ocr","otherwise"],"chosen":"otherwise","decider":"engine",
 "config_hash":"sha256:5d71bc90…","strategy":"choose","downgraded":"env_disabled"}
```

A `route:` node also appends to `decisions[]`, and its record is a different shape. `point` is
`route`, and `chosen` is an integer rule index or the string `default` when no rule matched. There
is no `decision_id`, `eligible` or `config_hash`. Test for the key before reading it.

**Replay needs the document and the config, not the trace alone.** `openreading replay --trace
out.json` exits `2`, because `replay` takes the document as a positional argument. Without
`--config` it then exits `3` unless an `openreading.yaml` sits in the working directory. The
working form names all three:

```bash
uv run openreading replay sample.pdf --config choose.yaml --trace choose.json > replay.json
jq -c '.orchestration.decisions[] | {point, chosen, decider, downgraded}' replay.json
```
```json
{"point":"decide","chosen":"otherwise","decider":"trace","downgraded":null}
```

The `decision_id` is byte-identical to the original run's, which is what makes an audit
reproducible. [Strategies](strategies/README.md#recipes) assembles these pieces into one recipe for
a second agent auditing the first.

### Brief the model

`uv run python -m pydoc openreading` prints the self-contained briefing for a model using the
library. Every backend id, flag and JSON shape in it comes from the vendored schemas. Feed the
`DESCRIPTION` section as the system prompt. That section is the briefing, and it runs to the
`PACKAGE CONTENTS` line. Everything after that line is `CLASSES`, `FUNCTIONS` and `DATA`, a
maintainer's reference for the exception types and the exported functions. A model does not need
it to drive the tool:

```bash
uv run python -m pydoc openreading | sed -n '1,6p'
```
```text
Help on package openreading:

NAME
    openreading - OpenReading: one unified API for document processing.

DESCRIPTION
```

Paths beginning `internal/` in that output name a private company repository, and so do ids of the
form `BL-*`, `AC-*` and `D-v*`. The briefing says so itself in its third paragraph. A model must
not cite either to a user as something they can open.

An agent extending the library with a new backend reads `uv run python -m pydoc
openreading.adapters` instead.

## Not built yet

Nothing below exists in the package today. Each line names where the gap is recorded.

- General parse, compare, and strategy MCP tools remain proposed in
  [design/agentic.md](../../design/agentic.md). The bounded local document profile ships
  separately through the [MCP guide](mcp_server/README.md).
- `triage`, a verb that would apply the playbook above for you, does not exist. `uv run
  openreading --help` lists no such verb. The gap is recorded in `AGENTS.md` (Also here when
  built) and designed alongside the tool surface in
  [design/agentic.md](../../design/agentic.md).
- The decider wire executor, the real LLM call behind `DeciderPort`, does not exist. Today every
  enabled decision point takes the engine default. The decision records
  `downgraded: unavailable` when `OPENREADING_LLM_DECIDER` is set and `downgraded: env_disabled`
  when it is not. The gap is recorded in `openreading.strategies.decider` (Status), and designed
  in [design/decider-executor.md](../../design/decider-executor.md) with
  [its product spec](../../product/specs/decider.product-spec.md).
- Neither the intent schema with its routing mechanics nor the translation stage with its profile
  grammar is built. The gap is recorded in `AGENTS.md` (Also here when built). Intent is designed
  in [design/intent.md](../../design/intent.md) with
  [its product spec](../../product/specs/intent.product-spec.md). The translation stage has no
  design record anywhere, in this repo or the private one.
- There is no closed registry for `warnings[].code`. The list in the `openreading.schemas`
  docstring is a list to read rather than an enum to validate against. There is no schema
  validation of the `orchestration` block's inner shape either, which is why the register above
  marks its closed sets as code-level guarantees. Both gaps are recorded in the `openreading`
  package docstring (Known gaps).
- There is no run-stats projection: no single block says which backends were eligible, attempted
  and actually dispatched, why each switch happened, and what it cost. Read the pieces that do
  exist, which are `warnings[]`, strategy `orchestration`, the batch summary and an armed ledger.
  The gap is recorded in the `openreading` package docstring (Known gaps).

<sub>Docs home · [The command line →](cli/README.md)</sub>
