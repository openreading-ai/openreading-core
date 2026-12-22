r"""`openreading` command-line reference: every subcommand, the flags that matter,
the exit codes.

The implementation is `openreading.cli.app` (`main` is re-exported here). The
CLI is a thin shell over the public API (`openreading.api`): a file or URL
becomes one request, credentials resolve from the environment (never from the
command line -- see `openreading.credentials`), the request goes to one
backend, a strategy, or the router, and the one response schema is printed.

Quickstart
----------
Four commands parse and compare local documents with no key and no account.
A backend is the parser or extraction engine that reads your documents.
Install the clone's dependencies first with `make sync`, as the root README
explains. The comparison also needs the `tesseract` executable on your PATH.

    F=examples/john_smith_1000_2026_01.pdf

    openreading backends
    openreading parse $F --backend pymupdf > out.json
    openreading parse 'examples/*.pdf' --backend pymupdf > all.json
    openreading compare $F --backends pymupdf,tesseract --format table

`backends` says what runs on this machine and what each other backend still
needs. The first `parse` reads one document and prints one response envelope.
The second selects five PDFs and prints one batch result. The final command
compares the two readings of the same page.

    $ jq -r .status.state out.json
    succeeded
    $ jq -c '.summary | {total,succeeded,failed}' all.json
    {"total":5,"succeeded":5,"failed":0}

A folder path includes documents and supporting files in its subfolders.
The quoted glob selects the PDFs and leaves the expected records out.

For an installed Codex or Claude Code CLI, see `openreading help setup`.
The CLI uses its own account and may send documents to a model provider.

From a clone the command is `uv run openreading`; an installed package puts
`openreading` on your PATH. Read the topics with `openreading help`.

Want the guided version? https://openreading.ai/oss-tutorial walks the tool
in seventeen steps, from this first parse to a policy, an escalating strategy,
a folder run and the HTTP server. The walkthrough lives in `openreading-web`
and uses the documents in this clone's `examples/` directory without a key.
The chapters below are the reference; the hosted tutorial is the tour.

Your next step is `openreading help response`, which explains the JSON you
saved, the content you can consume, and the fields that may be absent.

Understanding the response JSON
-------------------------------
You can switch backends without rewriting the code that reads their results.
A backend is the parser or extraction engine that reads your document.
The response envelope is one JSON object containing its content and outcome.
The field names stay consistent, but available content depends on the backend.

Start with the bundled statement, then inspect the result with `jq`:

    F=examples/john_smith_1000_2026_01.pdf
    openreading parse "$F" --backend pymupdf > response-mu.json
    jq -r '.status.state, .backend.id' response-mu.json
    jq -r '.document.text // empty' response-mu.json

The first query prints `succeeded` and `pymupdf` on separate lines. The second
prints the statement's text, beginning with `First National Bank`.
`// empty` prints nothing for an absent field. It does not prove completeness.

Choose the content your application needs:

    document.text              plain text for search and text processing
    document.markdown          formatted content for display or model input
    document.pages[].blocks[]   page elements in their reading order
    blocks[].table             table cells, spans, and a convenient rows grid
    typed_fields               named extracted values, when produced
    chunks[]                   chunks linked to source blocks, when produced

`blocks[]` above lives beneath `document.pages[]`, not at the top level.
For example, this prints page numbers beside each available text block:

    jq -r '.document.pages[]? | .page_number as $p |
      .blocks[]? | [$p, .type, (.text // "")] | @tsv' response-mu.json

Four top-level keys are required: `schema_version`, `status`, `backend`, and
`document`. Version `0.4` identifies the JSON contract, not the package.
At least one of `document.text`, `document.markdown`, `document.pages`, or
top-level `typed_fields` is present. Presence does not imply nonempty content.
A field extractor can return `document: {}` with `typed_fields` instead.

Read quality separately from content. `succeeded` says the operation completed,
not that it read every word correctly. `partial` carries incomplete content.
Do not treat `failed` or `processing` as a finished reading. Some failures
raise an error instead of producing a response at all; read `help output`.

A channel is one kind of output, such as text, tables, or block confidence.
`channel_provenance` records produced channels as `native` or `derived`.
Native means the backend supplied it. Derived means core computed it from
that output. This map is experimental; check the content fields themselves.
Warnings explain some limitations, but no warnings does not mean no gaps.

    jq '.channel_provenance // {}' response-mu.json
    jq -r '.warnings[]? | [.code, .message] | @tsv' response-mu.json

PyMuPDF produces no measured confidence and omits that field. Tesseract
produces OCR confidence but no structured table cells. Try the same consumer:

    openreading parse "$F" --backend tesseract > response-te.json
    jq -r '.backend.id, .document.pages[0].blocks[0].text' \
      response-mu.json response-te.json

Both runs print `First National Bank` in this captured example. They can still
disagree elsewhere in the document. OCR values can vary across installations.

Optional does not mean zero, empty, or null. Use `response.get("warnings", [])`
in Python and `.warnings[]?` in jq. Missing confidence is not confidence zero.
In Python, use `is not None` when zero is a valid measured value.
The value of an extracted field can contain false, zero, or nested nulls.
Covered positions in a table's `rows` grid can also contain null.

A run with `--schema` or `--extract` adds `schema_check`, which measures
`typed_fields` against the schema in the request. The generic schema has
no required fields, so an empty object can pass validation. Check the
status of each field you need. A criticality label is the
`x-read-criticality` keyword on a schema property. Its value is `critical`,
`expected` (the default), `optional` or `ignore`. Each `fields[]` entry names
a `path`, its criticality and a status of `present`, `missing` or `invalid`.
`critical_ok` is false when a critical field is missing or invalid, and a
`critical_field_missing` or `critical_field_invalid` warning names it:

    jq -c '.schema_check | {valid, critical_ok}' extract.json
    jq -r '.schema_check.fields[]? | [.path, .status] | @tsv' extract.json

The check reports and never acts. It changes no status and no value, and a
key the schema does not declare stays in `typed_fields`, listed in `extra`.

Bounding boxes use `x`, `y`, `w`, `h` in [0,1], with a top-left origin.
`page` is one-based in the source document. Multiply by the page dimensions
to draw an overlay. Geometry is optional; never invent a box when absent.
`bbox_native` preserves the original coordinates and their units.

`usage` reports counters such as `pages_processed`, `input_tokens`, and
`output_tokens`, not a dollar cost. Missing counters are unknown, not free.
`backend_raw` holds the native payload for vendor-specific inspection. Its
contents are outside the versioned contract; prefer normalized content first.

Do not confuse the outer shapes:

    one-document parse       this response JSON
    strategy parse           this response plus orchestration details
    folder or multi-input    batch-result, with items[].response when available
                             and per-item errors for failed documents
    compare                  comparison-report, not another parsed document
    POST /v1/jobs             async handle; its response appears when available

A strategy can retain a successful parse with `orchestration.outcome` set to
`degraded`. Inspect that outcome and the warnings before accepting its quality.
`orchestration` is permissive control-plane data, not a closed schema inside
the response. `openreading explain run.json` is its human-readable view.

For validation and Python consumers, read the worked response guide:
`src/openreading/schemas/README.md`. The web tutorial explains the same shape:
https://openreading.ai/oss-tutorial#3-understanding-the-response-json
`python -m pydoc openreading.schemas` lists the contract beside its validator.

help [TOPIC]
------------
Print one chapter of this manual, or the topic index when you omit TOPIC.
Every chapter comes from the `openreading.cli` docstring, so `pydoc` carries
the same text in source order.

    openreading help
    openreading help batch
    openreading help folder
    openreading help exit-codes | grep 143

Topic names and aliases ignore case, so `folder` and `BATCH` open the same
chapter. Pipe a chapter to `less` when you want a pager. For nested command
flags, run `openreading strategy show --help` or `openreading benchmark run
--help`. Their longer chapters are `help strategy` and `help benchmark`.

Exits: 0 an index or chapter; 2 an unknown topic, with suggestions on stderr;
3 when `python -OO` discarded the docstrings. Use a normal interpreter then.

Invariants shared by every subcommand
-------------------------------------
- `--env-file PATH` is accepted by every verb (default `./.env` when present).
  On `strategy` and `benchmark` it belongs before the sub-verb. For example:
  `openreading strategy --env-file ci.env validate`. An exported process
  variable always beats the file.
- `openreading --version` prints `openreading <version>` on stdout and exits 0,
  with no subcommand -- the same string as `openreading.__version__` and the
  `version` field of the server's `GET /healthz`, so an incident's first
  question has an answer that does not require a running server.
- The three streams have their own chapter, `openreading help output`.
  Output formats depend on the command. For example, `parse` prints JSON while
  `strategy show` prints YAML. Read that chapter before building a pipeline.
- A `<file>` starting with `http(s)://` is a URL: backends that ingest URLs
  natively get it as-is, the rest download to bytes first.
- No fallback widens the policy's default backend chain (D7, D7a).
  A policy with no registered backend prevents dispatch. `route`, including
  `route --run`, prints the empty plan and exits 4. Other commands report the
  refusal through their own exit codes or per-case results.
- The CLI passes no result cache (DECISIONS D-v3-3): silent memoization inside
  a library call is a footgun; a caller who wants it constructs one in Python.
- `OPENREADING_LEDGER` (a directory) arms the run journal that `resume` and
  exit 6 depend on. There is deliberately no CLI flag for it (arming is
  environment/config only, so `parse --help` gains nothing). Which runs
  actually journal: `openreading.cli.app`.

What lands on stdout, on stderr, and in the exit code
-----------------------------------------------------
`parse`, `resume` and `replay` print JSON envelopes on stdout. Their progress,
backend chatter and errors go to stderr, so a successful `> out.json` parses.
`help`, `backends`, `explain` and strategy inspection print human-readable text
or YAML. `benchmark run` prints its preflight and publisher report on stdout.
Use `benchmark report --format json` to obtain JSON from its saved artifacts.
For the fields inside a parsed document, run `openreading help response`.

    openreading parse examples/ --backend pymupdf > all.json   # JSON only
    openreading parse examples/ --backend pymupdf 2> run.log   # the story

When stderr is a terminal, `parse` and `compare` announce work as it starts.
Every ten seconds they show elapsed time for the command. Redirecting stdout
to a file keeps these updates visible. Use `--progress` to capture them when
redirecting stderr, or `--no-progress` to suppress routine updates. Batch
completion lines still appear by default when stderr goes to a file.
Warnings, partial batch responses and failures remain visible in quiet mode.

A printed envelope is schema-validated before it is printed
(`schemas.validate_response` / `validate_batch_result`), so a non-conforming
document never reaches stdout. Only the batch path turns a conformance failure
into a coded exit (its validation sits inside the try, BL-84); in
single-document `parse`, `resume` and `replay` the call sits after every except
clause, so a non-conforming response surfaces as an uncaught traceback rather
than a coded exit.

stderr lines carry a bracket tag. `[<command>]` (`[route]`, `[resume]`,
`[compare]`, `[calibrate]`, ...) is the common shape. A single-document `parse`
tags its error lines with the run label instead of the command: the backend
slug, `strategy:<name>` or `router` (`[pymupdf] missing credentials ...`). On
that path `[parse]` appears only on selector misuse, a slug that fails catalog
lookup, and the interrupt lines. A batch `parse` prints `[batch]` for usage and
unexpected errors and for the `empty_batch` warning, `[i/N]` for progress, and
`[preflight]` when `--jobs` exceeds the named backend's descriptor cap.
Its exit-3 cannot-run line carries the run
label, not `[batch]`. During fan-out, `[compare]` announces each reader when
progress is enabled. A reader failure carries its own `[<backend>]` tag.

Some lines carry no tag. Argument-parser usage errors and server logs use
their own formats. A backend's own chatter is redirected from
stdout to stderr and arrives exactly as that library wrote it, so PyMuPDF's
layout advisory shows up untagged in front of your own lines. And `strategy
validate`'s grammar error prints untagged on purpose, so every line of that
report shares one `LEVEL source:path: message` shape.

The exit code is the third stream, and it is the one a script reads. Branch on
it before you parse anything: see the "Exit codes" ladder below, or run
`openreading help exit-codes`. Exit 0 does not mean every document was read,
and on a strategy run it does not mean nothing was gated. Read `summary.failed`
on a batch, and `orchestration.outcome` and `warnings[]` on a single response.

Environment variables this module reads
---------------------------------------
Credentials never come from the command line. They come from the process
environment, a `.env` file, or the OS keychain, so a key cannot land in your
shell history or in a `ps` listing. `openreading help keys` covers the
keychain. Commands with `--env-file PATH` load that file or default to
`./.env` when present. The MCP launcher skips dotenv loading. On `keys`,
`strategy` and `benchmark`, put the flag before the subcommand:

    openreading strategy --env-file ci.env validate

A file never overrides a variable already set in the process, so an exported
value always beats the file. `.env.example` at the repo root is the
per-variable reference, one commented line each, and `openreading.credentials`
is the contract for per-backend keys and their precedence.

These are the variables the CLI itself changes behaviour on.

  OPENREADING_CONFIG        an explicit `openreading.yaml` path. Discovery
                            order, first hit wins: `--config`, then this, then
                            `./openreading.yaml`. Two files are never merged.
                            Export it before `resume`, because the journal
                            records the config's hash and not its path.
  OPENREADING_LEDGER        a directory, and setting it arms the run journal
                            that `resume` and exit 6 depend on. There is no
                            flag for it on purpose: arming is an environment
                            decision, and a per-run flag would put document
                            payloads on disk by accident. Only a strategy
                            dispatch journals, so a named `--backend` run
                            writes nothing while appearing armed.
  OPENREADING_LLM_DECIDER   the second enablement key for the LLM decider.
                            Set `1`, `true`, `yes` or `on` to enable it.
                            Unset, a configured decision point downgrades to
                            the engine default with reason `env_disabled`. Two
                            keys are deliberate, so a checked-in YAML cannot
                            start spending tokens on its own.
  OPENREADING_KEYCHAIN      set `off` and this process neither reads nor
                            writes the OS keychain, so `keys set` exits 2.
                            CI and the offline tests set it, so a developer's
                            saved keys never change a test result.
  OPENREADING_ALLOW_PRIVATE_URLS
                            allow a document URL whose host resolves to a
                            private or loopback address. Any nonempty value
                            enables it, including `0`. Unset refuses one
                            before the request leaves this process, which is
                            what stops a supplied URL from probing your
                            internal network.

`serve` reads its own set, and they are environment only because they are read
once at startup: `OPENREADING_API_KEYS` turns authentication on,
`OPENREADING_API_KEY_SCOPES` narrows one token to named backends, and
`OPENREADING_SERVER_PATH_ROOT` is the one directory beneath which a request may
name a local file by path. Without it set, a request uploads the file as
multipart form data, or sends `bytes_base64` or a URL, and a `document.path`
is refused. `openreading help serve` and `openreading.server` carry the rest.

Chaining one verb into the next
-------------------------------
`parse` is the hub. Every other verb either decides what `parse` should do or
reads what `parse` wrote. Two things pick the chain: the input FORM decides
which envelope you get back, and the FLAG decides which verb can read that
envelope next.

    parse FILE                     one response JSON
    parse DIR | 'GLOB' | A B       one batch-result JSON over all of them

    parse --save-dir DIR       -> DIR/<relpath>.json -> compare a.json b.json
    parse --keep-candidates    -> candidates[]       -> compare --from run.json
    parse --strategy NAME      -> orchestration{}    -> explain, replay
    parse + OPENREADING_LEDGER -> a run id on Ctrl-C -> resume RUN_ID

Decide before you run.

    openreading backends --check pymupdf         # is it reachable right now
    openreading route doc.pdf                    # which backends may see it
    openreading strategy plan doc.pdf --strategy main   # the pruned tree

Read what a run did.

    openreading parse doc.pdf --strategy main > run.json
    openreading explain run.json                       # gate by gate
    openreading replay doc.pdf --trace run.json        # take the same path

Find where two backends differ. `compare` reads what `parse` wrote, so a saved
response is a first-class subject and so is a whole folder run.

    openreading parse examples/ --backend pymupdf   > mu.json
    openreading parse examples/ --backend tesseract > te.json
    openreading compare mu.json te.json --format table   # a corpus verdict

Two batch-results pair their documents by `relpath`, so name each run after the
backend that produced it; the labels come from the filenames.

Compare a strategy's winner against completed parallel alternatives. A cascade
of backend steps retains no candidates, even when it escalates. The `fast` race
can cancel every loser before its response exists. Put this comparison
strategy in `openreading.yaml` to wait for both backends:

    version: 1
    strategies:
      duel:
        compare: [pymupdf, tesseract]

    openreading parse doc.pdf --strategy duel --keep-candidates > run.json
    openreading compare --from run.json --format table

Both backends must complete successfully to produce a winner and a retained
alternative. `--from` reads one response, so save a batch's individual
responses with `parse DIR --strategy duel --keep-candidates --save-dir out`.
Then compare one with `openreading compare --from out/invoice.pdf.json`.

Pick a run back up. Arm the journal first, because a run that journalled
nothing cannot be resumed.

    export OPENREADING_LEDGER=./.openreading
    openreading parse big.pdf --strategy main   # Ctrl-C prints a run id
    openreading resume 7dbf6b71-adb5-4e90-9188-a184fdba9d05

A resumed run reads its options from the journal, and the journal records the
config's HASH rather than its path. When your config is not
`./openreading.yaml` export `OPENREADING_CONFIG` before you resume, or the
resumed run cannot find the strategy by name.

An interrupted batch prints no single run ID. Its per-document journals may
be resumable individually. `openreading help resume` explains where IDs live.

Tune a gate from your own documents, then check what you pasted.

    openreading calibrate samples/ --strategy main --target-escalation 0.15
    # paste the printed escalate_if: into openreading.yaml, then
    openreading strategy validate

One pair that looks like a chain and is not. `leaderboard` does not read a
`--save-dir` tree: it takes a labeled dataset of `<case>/case.json` and runs
the backends itself, where `compare` needs no labels and scores nothing. They
answer different questions, so no arrow joins them.

`explain` reads a folder run as well as a single one, naming each document:

    openreading parse examples/ --strategy fast > all.json
    openreading explain all.json

What a run uses, and how to use less
------------------------------------
Every response carries a `usage` block, and it reports what the backend
consumed in the unit that backend meters in: `pages_processed`, `credits`,
`input_tokens`, `output_tokens`, `duration_ms`. A counter the backend did not
report is absent rather than zero.

    $ jq -c .usage out.json
    {"pages_processed":1}

There is no dollar figure anywhere in this package. `usage.cost_usd` and
`usage.cost_basis` were removed along with the per-vendor price tables that
filled them. Turning a page count into money needed a rate read off a vendor
page and typed into this source, which nothing here could verify and nothing
could tell had gone stale. The derived figure then sat on `usage` beside
counters that were genuinely measured, and no reader could tell which was
which. Multiply these counters by the prices on your own invoice, which is the
one rate card carrying your tier and your negotiated rate.

Four commands do more work than you may expect, each for its own reason.

  parse <folder>      one run per document. A hosted backend with more than ten
                      live items prints a `[preflight]` line to stderr first,
                      naming how many calls leave your machine and on whose
                      key.
  compare --backends  one full run per subject. Three backends on one document
                      is three runs of that document, not one.
  leaderboard         cases times backends. `--all-ready` over a real dataset
                      is the largest run in this CLI.
  benchmark run       someone else's corpus, so it runs two documents unless
                      you say otherwise, prints pages and a call count first,
                      and asks before a large or unbounded hosted run. CI
                      passes `--yes`.

How to use less.

Start local. `pymupdf` and `tesseract` need no key and no network, so a
pipeline is worth debugging on them before a hosted backend ever sees it. Ask
first. `openreading route doc.pdf` and `openreading strategy
plan doc.pdf --strategy main` print what WOULD run and execute nothing. Cascade
instead of fanning out. A `try:` strategy reaches the expensive backend only on
the documents the cheap one could not read, where `compare:` calls both on
every document. Keep the sample small. `calibrate` and `benchmark run` both
take a subset, and a threshold found on 30 documents transfers to 3000. Raise
`--jobs` freely. Concurrency changes how long a folder takes and never how many
calls it makes.

Every source is dispatched, so a file a backend cannot read still costs one
call: it comes back as a failed item carrying that backend's own reason.
`openreading help batch` has the shape.

parse <file|url|dir|glob ...>
-----------------------------
Usage: `parse SOURCE... (--backend SLUG | --strategy NAME | --no-strategy)`.
Run one backend, a named strategy or preset from `openreading.yaml`, or the
router, and print the normalized response. Exactly one of the three selectors
is required (else exit 2).

    openreading parse loan.pdf --backend pymupdf --pages 1
    openreading parse https://example.com/loan.pdf --backend reducto
    openreading parse invoice.pdf --backend anthropic-claude \
      --extract "totals and dates"
    openreading parse statement.pdf --backend google-gemini \
      --schema bank_statement
    openreading parse loan.pdf --strategy cheap_first

For one run, choose your installed program and model without a YAML file.
Each file starts a session that can use your account, tools and credits.
Keep the output directory and batch JSON outside the folder you read.

    openreading parse inbox/ --backend claude --model opus \
      --effort high --extract --save-dir out/ > batch.json
    openreading parse invoice.pdf --backend codex --model gpt-5.4

The folder command extracts general fields from each file. The second
command asks Codex to transcribe the invoice into Markdown and text.
Either program can do either task. Use `openreading schema show generic`
to preview the default fields without sending a document.

Reader and output options:
  --progress          show file starts and elapsed time on stderr even
                      in a log. Terminals show these updates by default.
  --no-progress       hide routine updates. Failures and advisories remain.
  --backend SLUG      one built-in ID or configured profile name.
                      Run `openreading backends` to list both kinds.
                      With --model you can also use claude or codex.
                      An unknown name exits 2.
  --model ID          required for claude or codex without a saved
                      profile of that name. For a saved installed CLI
                      profile, this overrides only the model for this
                      run. Every file uses the same choice. The YAML
                      stays unchanged. Other backends, --strategy and
                      --no-strategy reject this option with exit 2.
  --effort LEVEL      optional reasoning effort for an installed CLI.
                      For example, --backend codex-read --effort high
                      keeps the saved model and sets effort for every
                      file in this run. Omit the flag to keep the
                      profile's reasoning_effort or the CLI's default.
                      The program decides which levels its model accepts.
                      Other backends, recipes without effort support
                      and either strategy selector exit 2.
  --strategy NAME     a strategy or preset; the response then carries an
                      `orchestration` block. An unknown name is exit 2
                      (`unknown_strategy`, DECISIONS D-v3-2).
  --no-strategy       force the router's configured chain, ignoring
                      `defaults.strategy` (`strategy:none`, the reserved escape
                      hatch back to the plain router).
  --config PATH       an `openreading.yaml`; else `OPENREADING_CONFIG`, else
                      `./openreading.yaml`.
  --operation OP      backend sub-operation (e.g. `AnalyzeLending`,
                      `prebuilt-invoice`).
  --pages N [N ...]   1-based page numbers.
  --extract [TEXT]    add the generic schema to the request unless you
                      supply --schema. Codex and Claude Code use it to
                      extract fields. TEXT adds instructions for readers
                      that accept them. A detected document type never
                      changes the requested schema.

                      With reducto, add --operation extract to send the
                      schema. The default operation calls /parse even
                      with --extract. The /extract call sends the schema
                      without the instruction text.
                      aws-textract, azure-document-intelligence and
                      google-document-ai return their own fields without
                      applying the schema. Every generic field can be
                      missing even when schema_check.valid is true.
                      The schema_ref identifies the requested schema,
                      for example bank:generic@v1. Check typed_fields
                      and schema_check.fields for the values you need.
                      Mistral bills annotation at a separate per-page price.
                      For one file, an unsupported request to a named
                      backend exits 3 (DECISIONS D13). In a folder run,
                      check each item's state and error. Put FILE before
                      --extract and --pages or end the options with --.
  --schema NAME|FILE  select the fields and request extraction even when
                      you omit --extract. OpenReading fills the request's
                      `extraction_schema.json_schema` and returns values
                      under `typed_fields`. NAME is a bank schema such as
                      `bank_statement`, and `bank_statement@v1` pins a
                      version (`openreading help schema`). FILE is a JSON
                      Schema as JSON or YAML. A value with a path separator,
                      or ending in `.json`, `.yaml` or `.yml`, is a file, so
                      write `./myschema` for one with no extension. No lookup
                      on disk decides, so a local file named `rfq` never hides
                      the bank's `rfq`. `--extract TEXT` adds instructions
                      beside it. A batch sends the same schema with every
                      document. An unknown name, a file that cannot be read,
                      does not parse, is not an object, is not a valid JSON
                      Schema, holds an unquoted YAML date, or carries an
                      unknown `x-read-criticality` label exits 2 before any
                      document is opened, so a typo never costs a hosted call.
                      Quote a date such as `default: "2024-01-01"`. The same
                      refusal rules apply as for --extract. See
                      `help response` for the returned `schema_check`.
                      No backend receives an `x-read-*` keyword.
  --keep-candidates   retain completed parallel alternatives under
                      `orchestration.candidates[]` (what `compare --from`
                      reads). Off by default (payload bloat); no effect on a
                      direct backend run; in batch mode it applies per item
                      (DECISIONS D-v4-14).
  --deadline SECONDS  set a document budget for a directly named backend.
                      Built-ins default to 120s. Endpoint profiles default
                      to 300s per chat call. Installed CLI profiles default
                      to 300s per document. An explicit deadline covers all
                      selected pages. Zero or less means fail fast.
                      An endpoint can return completed pages as partial.
                      A CLI timeout ends that document's session.
                      Neither --strategy nor --no-strategy uses this flag.
                      Strategies default to 120s per document. To change
                      the outer limit, set limits.max_duration_per_doc.

Single-document exits: 0 printed; 2 selector misuse, unknown backend/strategy,
unresolvable source; 3 cannot run (missing credentials -- the message names the
exact vars and signup URL -- `auth_rejected` with its `check <VAR>` hint,
`unsupported_format` for a named backend, `unsupported_feature`,
`ScopeRefused`, an exhausted router plan, or a
`RetryableError` reaching a directly-named backend: rate-limit exhaustion or a
poll job past its deadline / `MAX_CONSECUTIVE_FAULTS`
(`openreading.router.driver`, 120), which has no next rung to fall back to the
way a resolved chain does); 6 interrupted while the ledger was armed
(below); 1 anything
else. Every other backend error message has any resolved secret value redacted
to `***`.

Batch: a directory, a glob, or two or more sources
...................................................
The envelope is decided by input FORM (invariant M2): a directory, a glob, or
>=2 arguments produce ONE `batch-result` JSON over every document; a single
explicit file/URL stays the single-document `response` above, byte-identical.
Sources may mix files, dirs, globs and URLs; a directory expands recursively
(sorted; hidden files and symlinks skipped). Quote a glob so your shell hands
it over whole, and `**` matches every depth. Each glob selects a file once,
even when its directory matches overlap. Repeating a source in separate
arguments still requests repeated processing. Each item's `relpath` is measured
from the directory you named, or from the fixed part of the pattern before the
first wildcard, so two files with one name under different parents stay two
records and `--save-dir` writes two files. Each succeeded item carries a full
`response` envelope, so a batch is a first-class `compare` subject. Under
`--no-strategy` routing is per file (`summary.backends` tallies which backend
took what).

    openreading parse invoices/ --backend pymupdf > run.json
    openreading parse invoices/ extra/w2.png --no-strategy
    openreading parse 'scans/**/*.png' --backend tesseract --jobs 4
    openreading parse inbox/ --backend codex --model gpt-5.4 \
      --effort high --extract --save-dir out/ > batch.json

The Codex command requests the same model, effort and fields for each file.
Each file can start a billable session, including any JSON from earlier
reads. Save both outputs outside the folder you pass to `parse`.

Batch flags (in addition to the single-document ones):
  --jobs N            concurrent workers. Default 1 (serial: deterministic,
                      rate-limit-safe); `N <= 0` clamps to 1; above
                      `--max-jobs` exits 2.
  --max-jobs N        ceiling on `--jobs` (default 32,
                      `openreading.batch.runner.MAX_BATCH_JOBS`) -- the same
                      floor-clamp / ceiling-reject the server enforces on `POST
                      /v1/batch`, with a caller escape hatch the server's
                      untrusted boundary lacks.
  --max-items N       hard cap on expanded files (default 200); exceeding it
                      exits 2.
  --deadline SECONDS  in batch mode, overrides the deadline of a directly-named
                      NATIVE-batch backend's one vendor `submit_many`
                      (currently `anthropic-claude`); no effect on the platform
                      fan-out path. The default here is NOT the 120s above but
                      an adapter-appropriate budget (1h for `anthropic-claude`,
                      per its descriptor's "most <1h"). `0` or negative means
                      fail fast.
  --save-dir DIR      write each succeeded item's response as it finishes
                      to `DIR/<relpath>.json`, including partial responses.
                      If destinations repeat or overlap input files, all
                      saves wait until the end and follow input order.
  --progress          include starts and elapsed time in redirected stderr.
  --no-progress       hide routine starts, updates and completion lines.

The combined JSON appears on stdout only after the batch finishes.
Interrupting a batch leaves completed saves in place. Use a fresh output
directory outside the inputs so earlier runs cannot look like new results.

A directory includes its subfolders. Each selected file can start a
billable CLI session. A reader's refusal produces a failed item with
`items[].error`. Inspect `items[].response.status` for partial answers.
A failure in one file leaves other files eligible for processing.

A `[preflight]` advisory names the requested concurrency and the backend's
limit when `--jobs N` exceeds `descriptor.batch.max_concurrency`. Only the
capped value survives into `request.jobs`.
A source list that resolves to zero
documents prints the envelope's `empty_batch` warning to stderr so silence is
never mistaken for a hang. Exits: 0 nothing FAILED; 4 partial (some items
failed); 1 nothing succeeded (an unknown `--strategy` becomes a failed item per
file, so it lands here with the same hint on stderr AND each item's `error` --
`code: unknown_strategy` -- in the envelope); 2 unresolvable source,
`--max-items` or `--max-jobs` exceeded; 3 cannot run at all, which on a batch
means only a native-batch backend's one vendor call refusing before any item
ran (missing credentials, `ScopeRefused`, or a `RetryableError` / deadline
from `submit_many`, which has no next rung and does not retry), or an
`openreading.yaml` that will not load; 6 interrupted while
`OPENREADING_LEDGER` was set -- per-item runs may be individually resumable,
but batch-level resume is not supported, so no single run id is named.

Exit 0 does NOT mean every document was read. Every source is dispatched, so a
folder of 40 PDFs and one stray `.txt` sends all 41 and the `.txt` comes back
as a FAILED item carrying the backend's own reason. That batch is `partial` and
exits 4. Branch on `summary.failed`, never on exit 0 alone.

The same missing key that exits 3 on one file exits 1 on a folder. Per-item
isolation is the point of a batch: one item's failure never stops the rest, so
a missing credential becomes a failed item per document rather than a refusal
of the run. The envelope names the cause on every item; the exit code only says
how much survived.

schema <list|show>
------------------
Start an extraction from a name instead of a blank file. The schema bank is
the small set of extraction schemas that ship inside OpenReading. `schema
list` prints each entry's name, its version, how many fields carry each
criticality code, and what it is for. `schema show NAME` prints one as JSON,
labels included, so you can send it as `json_schema` over HTTP or copy it into
a file you edit.

    openreading schema list
    openreading schema show generic
    openreading schema show bank_statement > my_statement.json
    openreading parse statement.pdf --backend anthropic-claude \
      --schema bank_statement

`parse --extract` adds the generic schema to the request. Readers that
apply the schema use it to choose fields. See `openreading help parse`
for exceptions. Use `--schema NAME` alone to request specific fields.
With Claude Code or Codex, add `--extract "Keep printed identifiers"`
to supply instructions for that schema.

NAME selects the latest version. NAME@vN pins a version from `schema list`.
An unavailable pin returns an error. The `generic` schema has no labels.
Every other entry gives a reason beside each criticality label.

`drawing_title_block` selects v4. Pin it with `drawing_title_block@v4`.
The schema requires the drawing number and revision. Match a dimension's
`part_id` in `typed_fields.dimensions.value` to the corresponding `id` in
`typed_fields.parts.value`. For a derived span, check the reader's
`components` and `expression` against the drawing. Look for textures in
`surface_finishes` and instructions in `general_requirements` and
`special_requirements`.

Read one drawing per request. A dimension's `scope` can distinguish a
part, an assembly and an exposed projection. Use `internal_diameter` for
the bore. Check `referenced_drawings` and `document_markings` separately.
A `material_status` or `finish_status` can explain a missing specification.
The critical check still reports that specification as missing.

`rfq` selects `rfq@v2`. Each line needs a `part_number`, a `drawing_ref`
or both. A buyer can print the drawing number and requested quantity in
the description even when the quantity column is empty.

`--schema` reads a value with a path separator, or ending in .json, .yaml or
.yml, as a file. It reads anything else as a bank name. No lookup on disk
decides, so `--schema rfq` is the bank's rfq even where a file named rfq sits
in the folder. Write `./rfq` for that file. An unknown name exits 2 and lists
the names. In Python, `openreading.load_schema` follows the same rule.

To write your own schema, start from `schema show` or from a JSON Schema you
already have. A schema is a JSON Schema object, written as JSON or YAML.
Read returned values under `typed_fields`. The `schema_check` block
reports missing and invalid fields against your schema. Add the keyword
`x-read-criticality` to a property to say how much a wrong or missing value
matters to you. Core reads the label and never sends it to a backend. The
check reports and never acts: the status, the values and the backend chain
stay as they were.

    critical   A wrong or missing value breaks what you do next. A missing or
               invalid one sets `critical_ok` to false and adds a warning.
    expected   The default for a property with no label. It shows in
               `schema_check.fields` and raises no warning.
    optional   A missing value is normal, such as a field many documents
               omit. It raises no warning.
    ignore     No reading of it is right or wrong. An error under an ignored
               column stays in `errors` and leaves its parent present.

An annotated schema, saved as invoice.yaml. Quote a date such as
`default: "2024-01-01"`, because YAML turns a bare one into a date object.

    type: object
    required: [invoice_number, total]
    properties:
      invoice_number:
        type: string
        x-read-criticality: critical  # critical: a wrong number pays a bill
      total:
        type: number
        x-read-criticality: critical  # critical: a wrong total misstates debt
      po_number:
        type: string
        x-read-criticality: optional  # optional: many invoices carry none
      notes:
        type: string
        x-read-criticality: ignore    # ignore: free text, no right answer

    openreading parse invoice.pdf --backend google-gemini \\
      --schema ./invoice.yaml > out.json
    jq -c '.schema_check | {schema_ref, valid, critical_ok}' out.json

`schema_ref` is `bank:rfq@v2` when the schema you sent is exactly a bank entry
and null for your own. `schema list --json` prints the entries as data
without their schemas.

Exits: 0 done. 2 an unknown name or version.

resume RUN_ID
-------------
Re-drive a run recorded under `OPENREADING_LEDGER` from its own journal: every
step already terminal there replays byte-identical with zero network calls;
anything genuinely unreached executes for real. Takes ONLY `RUN_ID` -- every
other option comes from the ledger, not the command line. A run is resumable
once the ledger was armed for it, whether the original `parse` went on to
succeed, was interrupted (exit 6) or crashed; the id is a UUIDv4, 36
characters, printed by `parse` on interrupt or read from the run's own header
under `$OPENREADING_LEDGER`.

    export OPENREADING_LEDGER=./.openreading
    openreading parse big-batch.pdf --strategy cheap_first  # Ctrl-C: exit 6
    openreading resume 7dbf6b71-adb5-4e90-9188-a184fdba9d05

    [parse] interrupted; run 7dbf6b71-adb5-4e90-9188-a184fdba9d05 is resumable
    [parse] resume with: openreading resume 7dbf6b71-adb5-4e90-9188-...

A resumed run REFUSES BY NAME (exit 3) rather than falling back to a fresher
config when `openreading.yaml` (`config_hash`), the compiled plan, or the
journal's record format no longer match what the original run saw -- a resumed
run replays recorded decisions; a changed config would silently mean a
different run:

    [resume] refused: openreading.yaml changed since 7dbf6b71-adb5-...
             (sha256 3f9a... -> c21b...)
    [resume] a resumed run replays recorded decisions; start a new run instead

The `policy:` block counts as part of that config. Editing its default backend
chain refuses the resume because it changes the compiled plan.

Also exit 3: an unknown `RUN_ID`, `OPENREADING_LEDGER` unset, or a run whose
payload files are missing or fail their recorded digest check.
Python: `openreading.resume(id)`.

route <file|url> [--config FILE] [--run]
----------------------------------------
Print the chain that would run; with `--run`, execute it (chosen, then
fallbacks). The list comes from `openreading.yaml`, found in the working
directory or named with `--config`.

    cat > openreading.yaml <<'YAML'
    version: 1
    policy:
      backends: [pymupdf, tesseract, aws-textract]
    YAML
    openreading route loan.pdf
    openreading route loan.pdf --run > plan.json
    jq '.result' plan.json > out.json

`route --run` puts the response inside its plan's `result` field. Check the
exit code before extracting it for `compare` or other response consumers.
`parse` reads the same file and the same list, so a chain you print here is the
chain a `parse` in that directory runs. A different list is a different file:
`openreading route loan.pdf --config airgapped.yaml`.

`policy:` has one key, `backends`: the default backend ids for an unnamed
request, in preference order. A request or strategy may name another backend
explicitly. Any other policy key is refused by name (with a `did you mean` for
a near miss), and a value of the wrong type is refused too. A malformed block
is exit 3 before a backend is contacted.

Nine keys used to live here, asking the engine to enforce a compliance posture
from a per-vendor table it kept in its own source: whether each vendor signs a
BAA, trains on customer data, or retains a document for so many hours. Nothing
in this tool can observe any of that, so a stale entry did not fail loudly. It
routed a document to a backend the operator believed was excluded, and the run
succeeded. You already know which vendors you hold agreements with; `backends:`
is that conclusion, written by the one party who can reach it.

Selection with no list is a lookup, not a guess: the backend you named, else
`policy.backends` in order, else `pymupdf`, which needs no key and no config.
An EMPTY list permits nothing and refuses.

Output is `{chosen, fallbacks, dropped, terminal_reason}` plus, with `--run`, a
`result`. `dropped` carries a backend your own allow-list excluded, never a
judgement about a vendor. `--run` never widens the chain; a fallback actually
used is recorded in the result's `warnings[]`. Exits: 0; 4 no backend left in
scope (the empty plan is still printed as JSON); 3 an unloadable config file,
an unreadable document, or a plan-exhausted `--run` (the plan is still printed;
the stderr trail names each backend's failure and a `check <VAR>` hint for
every rejected key).

backends [--check SLUG[,SLUG...]|all] [--timeout SECONDS]
---------------------------------------------------------
Show every backend and whether it is CONFIGURED to run here (extra installed,
credentials found), with the exact env vars still missing. Bare `openreading
backends` is offline and free: it never touches the network.

    BACKEND                        TYPE               CONFIGURED  MISSING
    pymupdf                        oss_library        yes         -
    reducto                      hosted_api       no        REDUCTO_API_KEY

Once any key resolves from the OS keychain, a SOURCE column appears between
CONFIGURED and MISSING. It names where each backend's secrets come from:
`env`, `.env` or `keychain`, and `-` for none. With nothing saved the table
is unchanged, so a script reading it keeps working.

A remote profile can use a key saved for its origin. To use an exported key
there, list the origin in an exported `OPENREADING_PROVIDER_ORIGINS`. With
neither source available, the profile reads `no` with its key under MISSING.
If an environment key was ignored, stderr names the variable and origin.

"Configured" is not "reachable" -- a `DOCLING_SERVE_URL` pointing at a dead
port is configured. `--check` answers the other question by actually probing,
and it is NEVER implicit: on a CLI, a flag the user typed is the consent a page
load can never be. Reports print as they complete, so a slow backend never
hides the ones that already answered.

    BACKEND  PROBE     STATUS          MEASURED  LATENCY  DETAIL
    pymupdf  local     live            yes       0ms      responding, the...
    chunkr   none      not_configured  no        -        not configured:...
    docling  endpoint  not_configured  no        -        not configured:...
                                          (columns abridged for this page)

The table includes profiles from the selected file's `providers` block.
The claude and codex shortcuts in `parse` create no catalog entries.
Use a configured name such as `claude-read` with `backends --check`.
An installed CLI profile can appear before you authorize any reads.
The offline check looks for the executable. Use the profile name with
`--check` to check sign-in without sending a document. A live sign-in
check cannot establish which models the account can use.

    OPENREADING_CONFIG=./ci/openreading.yaml openreading backends

Otherwise the command discovers the configuration in the working directory.
A keyed profile lists its variable as missing until it resolves. A file that
does not load lists the built-ins only, and one `[config]` line on stderr names
the file and what is wrong with it, such as a missing `version: 1`. Every
command that does not read the file itself prints that line too. `parse`,
`route`, `strategy` and the other commands that read it still exit 3.
`pydoc openreading.config` prints the grammar.

Status ladder (`openreading.types.liveness.LivenessStatus`), seven states
ascending in what is known: `not_supported` (no probe AND nothing declared to
infer from -- "every requirement resolves" is vacuous there, so it declines to
guess) < `not_configured` (the same `backend_readiness().ready` judgement as
the table above, so "configured" cannot mean two things; short-circuits the
probe) < `configured_unverified` (inferred) < `live` (measured), with
`unreachable`, `unauthorized` (key rejected) and `error` (the probe itself
raised -- reported as a finding, never a crash) as the measured negatives.
`MEASURED` is the column to read: `yes` means the backend was called, `no`
means the status was inferred from the environment with no round trip (so no
latency). Inference is a first-class state distinct from measurement (DECISIONS
D-v7-3) because rendering an inference as `live` is exactly the "configured
wearing the word ready" defect the column exists to fix. A probe is never a
billed request (D-v7-4): a vendor with no free liveness call declares no probe
and reports `configured_unverified` rather than spending your money. `--check
all` probes only backends that DECLARE a probe (probing the rest would re-print
the free inference). `--timeout` omitted means the adapter's own declared
`liveness.timeout_s`, else 5s (`openreading.liveness.
DEFAULT_PROBE_TIMEOUT_S`); any value is clamped to [0.1, 30] (clamped, not
rejected, so nobody parks a worker indefinitely). Liveness is a diagnostic,
never routing input (D-v7-6). An unknown slug exits 3.

keys <set|list|unset|import>
----------------------------
Save a backend key once and every folder finds it. `keys set` asks for each
secret a backend declares, with hidden input, and saves it to your OS
keychain: the macOS Keychain, the Windows Credential Manager, or a Secret
Service keyring on Linux. It needs the `[setup]` extra (`pip install
'openreading[setup]'`), and without it the environment and `.env` work as
before. This is the one case in which OpenReading writes a key, and it never
writes one to a file.

    openreading keys set anthropic-claude
    anthropic-claude
      Get a key: https://console.anthropic.com
    ANTHROPIC_API_KEY (hidden, Enter to skip):
      ✓ Saved ANTHROPIC_API_KEY to the macOS Keychain
    Test the key now? This makes one small request. [y/N]

The keychain is read last. An exported variable beats the same line in
`.env`, which beats the saved key, so an export you made for one shell never
loses to a value saved weeks ago. A blank `ANTHROPIC_API_KEY=` line counts as
unset and does not hide the saved key. A saved key is never copied into the
process environment, so a worker process such as `tesseract` never inherits
it. Every verb reads the keychain except `serve` and `mcp`, which each read it
only when started with their own `--keychain` flag.

Only secrets reach the keychain. `keys set` takes a backend slug, never a free
variable name. Naming one variable after the slug saves only that one, and it
must be a secret the backend declares. `keys set anthropic-claude
ANTHROPIC_MODEL` exits 2, because a model name is a setting that stays in the
environment or `openreading.yaml`. An endpoint profile names its optional
key with `key_env`. Installed CLI profiles use the program's own sign-in.
For example, sign in with Claude Code to use a `tool: claude-code` profile.
The key for `anthropic-claude` belongs to the separate hosted API.

An endpoint profile's key is bound to that profile's origin, because a
cloned repository's `openreading.yaml` could otherwise point a profile at its
author's host. `keys set openrouter-gpt` saves `OPENROUTER_API_KEY` for
`https://openrouter.ai` only, so another profile naming the same variable for
another host never reads it. The environment and `.env` reach a profile only
when its host is loopback, or when `OPENREADING_PROVIDER_ORIGINS` lists its
origin, such as `https://openrouter.ai`. That setting counts only when your
shell or service environment exports it. A value from `.env` is ignored.
When neither holds, `keys list` shows SOURCE `env-ignored`, and a line on
stderr names the setting, never the value.

A built-in accepts a saved key at its default origin or a loopback endpoint.
For other dotenv endpoints, export the endpoint setting in your shell or list
its origin in an exported `OPENREADING_PROVIDER_ORIGINS`.
Until then, a required key blocks that backend. An optional saved key stays
unread. For example, keyless Qwen can still run and Textract can use its
AWS profile. Export `AWS_PROFILE` itself to use saved keys with that selector.
`keys list` names the setting to export. If Anthropic reports a missing key
after you saved one, check whether `ANTHROPIC_BASE_URL` came from dotenv.

A key never crosses the command line. There is no flag that takes a value,
because argv shows up in `ps` and in shell history. A `--value` you type out
of habit exits 2 with that reason and is never echoed. Scripts pipe the value:

    pass show reducto | openreading keys set reducto --stdin

`--stdin` reads one line per secret, in the order `keys list` prints them. A
blank line skips one, and more lines than secrets is refused before anything
is saved. So `aws-textract` reads `AWS_ACCESS_KEY_ID`, then
`AWS_SECRET_ACCESS_KEY`, then the optional `AWS_SESSION_TOKEN`. A probe is a
network call, so `keys set` offers one only at a terminal, and only after
asking. The probe uses the selected saved key even when your shell supplies
another value for normal runs.

`keys list` prints where each declared secret resolves from. SOURCE is `env`
(exported), `.env`, `keychain`, `env-ignored`, or `missing`, and `--json`
prints the same rows as an array. It never prints a value, a prefix, or a
length.

    BACKEND           VAR                SOURCE
    anthropic-claude  ANTHROPIC_API_KEY  keychain
    reducto           REDUCTO_API_KEY    .env
    mistral-ocr       MISTRAL_API_KEY    missing

`keys unset SLUG [VAR ...]` removes that backend's saved secrets. One variable
can serve several backends: the four `llamaparse-*` slugs read one key, so
the output names the others it affects. `keys import PATH` copies every
built-in backend's secret in a `.env` file into the keychain. A provider
profile's key moves only with `keys import PATH SLUG`, because the variable
alone cannot say which endpoint the key is for. The output prints `Binding
VAR to <origin>` before it saves a profile's key, and `keys set` does too.
The output names the copied lines and any setting to export before removing
them. Conflicting values for one selected variable stop the import before any
key is saved.

A failed or timed-out keychain refresh keeps the last value this process
read. Without a cached value the lookup returns nothing. An unavailable
keychain causes a save or deletion to exit 2. `OPENREADING_KEYCHAIN=off`
disables keychain access for one process.

Exits: 0 done, or nothing to do. 2 invalid input, conflicting import values,
a failed keychain operation, or an interactive save without a terminal.
3 an unreadable import file. 130 a save interrupted with Ctrl+C.

setup [--provider] [--config PATH]
----------------------------------
Run `setup --provider` to configure Codex, Claude Code or a model endpoint.
For a backend with an API key, run `setup` and enter the key at the hidden
prompt. The wizard offers to test it and update `openreading.yaml`.
Both paths need the `[setup]` extra and a terminal.

    OpenReading setup
    Keys are saved to the macOS Keychain. Your shell and .env still take
    priority.

    ? Which backends do you want to set up?  anthropic-claude

    anthropic-claude
      Get a key: https://console.anthropic.com
    ? ANTHROPIC_API_KEY  (hidden, Enter to skip)  ****************
      ✓ Saved ANTHROPIC_API_KEY to the macOS Keychain
    ? Test the key now? This makes one small request.  Yes
      ✓ anthropic-claude is working (412 ms)

      policy:
        backends: [anthropic-claude, pymupdf]
    ? Add these to policy.backends in ./openreading.yaml?  Yes
      ✓ Written to ./openreading.yaml.

    Next: openreading parse FILE

`setup` adds no capability of its own. It reads readiness the way `backends`
does, saves keys the way `keys set` does, and probes the way `backends
--check` does, so the wizard and a script never disagree about a backend.

Enter always takes the safe choice: no backend picked, keep a saved key, and
no to every question. The wizard asks before checking a sign-in,
contacting an endpoint or writing the configuration.
Every step ends with a ✓, ✗ or - line. After a rejected key, the ✗ line
names the variable. You can enter the key again, keep it or remove it.
A key no probe answered, because you declined the test or the
backend has no free one, is "saved, not tested" and marked -. It is offered
for `policy.backends` only in its own question, and Enter leaves it out.
A backend already in the keychain shows as "set up, from keychain",
and picking it again offers keep, replace or remove. Colour is only a hint, so
`NO_COLOR` keeps every mark and every word.

The `policy.backends` edit keeps the rest of the file as you wrote it,
comments included. When it cannot change that one block alone, it changes
nothing and prints the block to add by hand. The file is `--config PATH`,
else the one other commands read here, else `./openreading.yaml`.

For one read without saving a profile, use `parse` with
`--backend claude --model opus` or `--backend codex --model gpt-5.4`.

`setup --provider` adds an installed CLI or a model endpoint. A provider
profile is a named backend in the `providers:` block of `openreading.yaml`.
Choose Codex CLI or Claude Code CLI, enter a model ID and name the profile.
The program must be installed on PATH and signed in under your account.
The wizard offers a sign-in check without sending a document. This setup
path can add a CLI profile without an OS keychain.

The profile name becomes the backend ID. For example, choose `codex-read`
for the `codex` tool or `claude-read` for the `claude-code` tool.
The latter runs the `claude` command. The `anthropic-claude` backend
uses a separate hosted API.

    openreading setup --provider
    openreading backends --check codex-read
    openreading parse FILE --backend codex-read --extract
    openreading parse FILE --backend claude-read --schema rfq

Run only the examples for profiles you created. Each file starts a real
session that can use the program's tools, network access and credits.
The program decides how to inspect each file. Plain parse transcribes
it. Use `--extract` for generic fields or `--schema` to name a field set.
One schema applies to every input in a folder.

Use `parse --backend NAME --model ID` to override a saved CLI model once.
Use `--effort high` to override `reasoning_effort` with or without a model
override. Both flags leave the file unchanged.
Outside strategies, `timeout_s` defaults to 300 seconds per document.
A strategy shares 120 seconds per document by default. To give a
sequential strategy ten minutes, set this at the top level of the file.

    limits: {max_duration_per_doc: 10m}
For chains and strategies, pass `--config PATH` or export
`OPENREADING_CONFIG`. HTTP also requires `allow_http: true` per profile.

For OpenAI-compatible endpoints the starting points (OpenAI,
OpenRouter, Groq, Ollama, LM Studio, other) fill in a base URL and a key
variable for you to confirm. You type the model id. No price, model list or
capability claim comes with a starting point. The wizard writes the entry,
saves its key bound to that endpoint, as `keys set` does, and offers a probe.
It needs no `OPENREADING_PROVIDER_ORIGINS`. The name may not be a built-in
backend id.

The probe requests the endpoint's model list. A matching id confirms the
model, including an Ollama model listed with its default `:latest` tag.
If the list omits your model, setup reports that the endpoint responded and
still offers it for `policy.backends`. A parse tests the model itself.

Exits: 0 done, with every ✗ already reported. 2 no terminal, no `[setup]`
extra, or no usable keychain for a flow that needs saved keys.
3 an `openreading.yaml` that does not load. 130 stopped with Ctrl+C, after
naming the keys already saved.

compare <subjects...>
---------------------
Usage: `compare a.json b.json ...`, or one document with `--backends a,b`,
or `--all-ready`, or `--from run.json`.
Compare backends' outputs and print the delta (fields / text / blocks). Three
ways to get the N subjects: response JSON files (the primitive); fan-out over
one document (`--backends a,b` or `--all-ready`, optionally `--save-dir DIR` to
keep each envelope as `DIR/<backend>.json`); or a strategy run's retained
losers (`--from run.json` after `parse --keep-candidates`, the winner compared
against `orchestration.candidates[]`). The comparison is pure; fan-out is
CLI-only sugar over independent direct parses, run SERIALLY (deterministic
subject order, one hosted call in flight, so a wide `--all-ready` cannot
stampede provider rate limits). With `--all-ready`, a terminal error from a
backend is reported on stderr and the remaining backends run. Explicit
`--backends` stops at the first backend error.

Terminals show elapsed time and the current reader on stderr. Use
`--progress` to include updates in logs or `--no-progress` to hide them.
Comparing saved results reports progress without calling any reader.

    openreading compare a.json b.json --format table          # delta-first
    openreading compare a.json b.json --format table --show-agreements
    openreading compare doc.pdf --backends pymupdf,tesseract  # fan out first
    openreading compare a.json b.json --format diff       # exactly 2 subjects
    openreading compare a.json b.json --baseline pymupdf  # a.json's backend
    openreading compare a.json b.json --truth golden.json   # score vs golden
    openreading compare --from run.json
    openreading explain report.json                 # render a saved report

Flags: `--format json` (default, schema-valid, pipeable) | `table` | `md` |
`diff` (2-way git-style text diff plus field deltas; exactly two subjects) |
`diffs` (N-way content verdict + structure view, no packaging noise; see
`openreading.comparison`). `--show-agreements` lists agreeing fields in the
table and Markdown formats (hidden by default). `--baseline LABEL` signs deltas
against one subject. Labels come from `backend.id`, not the response filename.
Read `subjects[].label` in the JSON report when backend IDs repeat. A response
path instead adds a new baseline subject. `--truth golden.json`
scores each subject against a golden in the evals `expected` shape. The
`--deadline SECONDS` flag gives each backend its own document budget, as in
`parse --backend --deadline`. Zero or a negative value means fail fast.

Corpus mode: when EVERY subject is a `batch-result` envelope (from `parse
<dir>`), documents are paired across runs by identity (`relpath`, then
`filename`, then `sha256`) and a corpus report is emitted -- a per-document
verdict (`equivalent` / `divergent` / `mixed` / `unpaired`) with a rollup.
`--format json` is the schema-valid `corpus-report`; `table` prints one verdict
line per document; `diffs` is VALUE-FIRST: under each divergent document it
prints the actual content each backend captured that the other missed (real
lines, token-coverage matched so packaging never fakes a delta), capped at a
few per side with a `... N more` tail, plus a footer one-liner to dump one
document's full text. It is not counts and not structure (table shapes / types
/ granularity live in `table` and the single-pair drill), because a corpus-wide
four-section diff is a wall. Mixing batch and single-response subjects is a
usage error (exit 2); `--format diff` is 2-way text only and is refused in
corpus mode. Corpus mode also refuses `--baseline`, `--truth` and
`--show-agreements` at exit 2. Those options apply to single-response subjects.

Exits: 0; 2 misuse (<2 subjects, fan-out with more than one document, <2 or
unknown fan-out backends, `--format diff` with != 2 subjects, mixed subject
kinds); 3 a backend error stops the run, or `--all-ready` has fewer than
two responses after skipping terminal failures; 5 inputs are not
schema-valid responses (unreadable file, invalid envelope) or `--from` on a run
that kept no candidates (the message explains completed parallel alternatives
and `--keep-candidates`, DECISIONS D-v4-14); 1 anything else.

Datasets for calibrate, leaderboard and rules
--------------------------------------------
A dataset groups documents with their expected results, one `case.json` per
case directory. `calibrate`, `leaderboard` and `rules` read this layout.
A folder of documents from `parse` or `--save-dir` is not a dataset.

Save this example as `samples/one/case.json` to use the generated local sample:

    {
      "name": "one",
      "input": {"builtin_sample": true, "pages": [1]},
      "expected": {"text_contains": ["OpenReading Test Document"]}
    }

For your own document, replace `input` with `{"path": "invoice.pdf"}` and
put that file beside `case.json`. Each backend reads the formats its
descriptor claims. A descriptor is the backend's static capability record.
See `src/openreading/adapters/README.md` for the catalog and installation.

`expected` holds the labels used for scoring. Omit it, or use `{}`, for an
unlabeled calibration case. Those cases still inform escalation rates, but
do not contribute to scorer agreement. `leaderboard` needs expectations for
meaningful scores, and `rules` needs existing expectations to generate rules.

    openreading leaderboard samples/ --backends pymupdf,tesseract
    openreading calibrate samples/ --strategy main
    openreading rules samples/

The calibration command also needs the cascade from `openreading help
calibrate`. `openreading.evals.dataset` documents the remaining case fields.
For `compare --truth golden.json`, put only the `expected` object in that
file, such as `{"text_contains": ["OpenReading Test Document"]}`.

leaderboard <dataset_dir>
-------------------------
Usage: `leaderboard DIR (--backends a,b | --all-ready) [--config FILE]
[--format table|json]`.
Rank N registered backends on ONE dataset -- measured, not vendor-claimed. Runs
the same `case.json` corpus (`openreading.evals.dataset`; the repo ships one
under `src/openreading/evals/sample`) through the unchanged
`openreading.evals.runner.run_case` path for every named backend. It uses the
same five-dimension scorer and prints one ranked `BenchmarkReport`: measured
mean score,
per-dimension breakdown, per-case result table, and error tally.

Each named backend is an explicit benchmark target. `--config` supplies shared
runtime settings.

    openreading leaderboard datasets/paystubs/ \
      --backends aws-textract,google-document-ai
    openreading leaderboard src/openreading/evals/sample \
      --backends pymupdf,tesseract --format json
    openreading leaderboard datasets/paystubs/ --all-ready

`--format table` (default) prints the dataset's own identity (path, case count,
case names) above the ranking so a screenshot is never read as a universal
verdict rather than "on these N documents"; `--format json` is the schema-valid
`BenchmarkReport` (`leaderboard-report.v0.2.json` in `openreading.schemas`) a
script or CI job consumes.

When a case's `extraction_schema.json_schema` carries `x-read-criticality`
labels, a row also ends with `weighted_f1=` and `critical_pass_rate=`, after
the dimensions. Both sit outside `mean`, which stays the unweighted headline.
`openreading.evals.scorers` defines the weights and the pass rule.

The table carries `scored` (`n_scored/n_cases`) beside `mean`, and prints
`mean` as an em dash when `n_scored` is 0, because a mean over no scored case
is not a measurement and a printed `0.000` is indistinguishable from a backend
that measured 0.00 on every case it ran. `errors` does not separate them
either: a case naming no recognized `expected` dimension is unscored without
erroring. A non-deterministic backend's row is marked in place -- its mean is
one labeled sample. The per-case block states `winner=`, `tie=`, `no winner
(every scored backend got 0.00)` or `no result (no backend produced a score)`,
and totals the four, because the report's own `winner` field breaks a tie
alphabetically for byte-stability and printing that as a result turns ties and
mutual failures into a clean sweep for anyone tallying the block. The JSON
`winner` is unchanged. Any backend per-case fault
per-case fault, is that backend's own scored, error-carrying case -- in its
error tally, excluded from its mean -- never a silently skipped case, never a
crash. Every backend makes a REAL call per case: `--all-ready` over a large
dataset is N x M billable calls, not N + M. The numbers are evidence a human
reads and are never fed back into the router's scoring or any adapter's
`integration_priority`. Exits: 0; 2 <2 backends or an unknown `--backends` id;
3 an openreading.yaml that will not load, an unresolvable/empty dataset
directory, or a cannot-run fault.

rules <dataset>
---------------
Turn the expectations a dataset's cases already carry into ParseBench rule
objects, so nobody hand-authors another company's JSON to get started.

    openreading rules mydata            # print what it would add
    openreading rules mydata --write    # edit the case.json files in place

`text_contains` becomes a `present` rule per string, passed through untouched.
Each table cell becomes a `table` rule carrying its right neighbour and its
column heading, which is what makes it structural rather than a second presence
check. `text`, `markdown` and `typed_fields` generate nothing: a whole-document
string is a similarity measure, and forcing it into a rule would demand a
character-exact reproduction no backend passes.

Printing is the default because this rewrites files a person hand-labeled. A
case that already has `rules` is skipped unless `--force`. The rule worth
having most, `absent`, cannot be generated at all, because nothing in a case
says what must NOT appear; the command says so when it finishes. Scoring the
result needs the `parsebench` extra (`openreading.evals.rules`). Exits: 0; 3 a
dataset directory with no `<case>/case.json`, or a `case.json` that will not
parse.

benchmark <list|show|prepare|estimate|run|report>
--------------------------------------------------
A benchmark profile connects one public dataset and official scorer to
OpenReading. A target is one backend or strategy evaluated on that dataset.
Discovery is offline and requires no optional package.

    openreading benchmark list
    openreading benchmark show parsebench
    openreading benchmark prepare parsebench --preset smoke
    openreading benchmark estimate parsebench --preset full \
      --target backend:pymupdf
    openreading benchmark run parsebench --target backend:pymupdf  # 2 docs
    openreading benchmark run parsebench --target backend:pymupdf \
      --limit 0 --yes                                          # all of them

`list` displays runnable and cataloged profiles with separate dataset-terms
lanes. `show` prints publisher sources, data and code licenses, published
scale, metric dimensions, and the install extra. Runnable profiles are
ParseBench and ExtractBench. Their official packages require Python 3.12 or
newer and stay outside the base installation.

`prepare` uses the publisher's downloader and writes beneath
`~/.cache/openreading/benchmarks` by default. `run` prepares the same cache,
executes every repeated `--target`, and writes publisher artifacts beneath
`./benchmark-results`. `--jobs` controls document concurrency. `--force`
replaces complete publisher artifacts, while an ordinary rerun resumes by
letting the official harness skip valid results.

What a benchmark run uses, and how to use less
.............................................
`run` prints the comparison when it finishes, ranked by the publisher's own
numbers, and writes `openreading-run.json` beside the artifacts so a later
reader can tell which pipeline was which target. `report` prints that same
table again from a finished run without re-running anything, with `--format
json` for a script. Neither computes a score: both read the publisher's
`_evaluation_report.json` back, so the terminal and the publisher's dashboard
cannot disagree.

`run` touches **two documents** unless you say otherwise, because it calls
someone else's API on your key. `--limit N` runs N, `--limit 0` runs the
whole prepared corpus, and `--doc NAME` (repeatable) runs documents you name by
id (`table/doc1`) or file stem. A limited run is written out as a corpus in the
publisher's own format, so every metric and report behaves exactly as it does
over the full set. A run that covers everything uses the prepared cache in
place.

Documents under `--limit` are chosen round-robin across the corpus's
categories, so two documents span two categories rather than two charts. The
order is stable, so the same `--limit` picks the same documents and a rerun
resumes instead of running them again.

Before a target runs, `run` prints the documents it chose, their PAGE count,
and the call count per target. Pages expose volume that document counts hide:
ExtractBench is 370 documents and 4,869 pages. It quotes no price: the rates it
used to multiply were a vendor rate card typed into this package's own source,
unverifiable from here. One target reports its calls as a floor rather than a
count: a `strategy:` target escalates, so one document is one or more calls,
and nothing here knows how many rungs fire.

A hosted run above twenty-five pages, or one whose call count cannot be stated
at all, asks before it starts. `--yes` answers in advance. With no terminal
attached the question is not asked and the run refuses, naming `--yes`, because
a CI job hung on stdin is worse than one that stops.

Every document calls `openreading.run`, including a `strategy:NAME` target
selected with `--config`. The file's `policy.backends` remains the default
chain for null-backend
requests. The raw publisher artifact retains the complete
OpenReading response. The official normalized artifact receives Markdown and
layout for ParseBench,
or typed values and citations for ExtractBench. Two or more successful targets
also produce the publisher's cross-pipeline leaderboard.

A commercial lane needs no CLI acknowledgement. Research-only terms require
`--allow-research-only`. Missing, mixed, or source-specific terms require the
separate `--allow-unverified-terms` flag. Neither flag makes a cataloged
profile runnable or claims a use is lawful. `estimate` refuses a cataloged
profile too, because its published scale would otherwise read as a run you
could start.

A per-document fault is the publisher's to record, not this command's to raise.
The official harness catches whatever one document's provider call throws,
marks that case failed, and keeps going, so a `ScopeRefused` or a missing
key on document 40 of 300 surfaces as exit 1 with a failed case in the
publisher's report, never as exit 3. Read the report to find out which
documents fell over and why. Exit 3 is left for a fault raised outside that
per-document boundary. Exits: 0 complete; 1 publisher inference, scoring, or
comparison failure, including documents the publisher recorded as failed; 2
invalid profile, target, preset, `--jobs`, terms acknowledgement, optional
package, preparation, an unknown `--doc`, or a run stopped at the spending
confirmation; 3 an OpenReading cannot-run fault raised before or around the
publisher run.

strategy <verb>: list, show, validate, normalize, plan
------------------------------------------------------
Inspect and drive `openreading.yaml` strategies. `openreading.strategies` maps
the package and `openreading.strategies.model` is the grammar reference. Every
verb takes `--config PATH` (else the discovery order above). `validate`,
`plan`, `normalize`,
`replay` and `calibrate` need a config and exit 3 without one ("no
openreading.yaml found"); `list` and `show` run config-free on the built-in
presets (an unparseable config is exit 3 for every verb).

For exact escalation rules, examples, and defaults, run `openreading help
gates`. That chapter also explains how missing measurements affect a gate.

    openreading strategy validate
    openreading strategy plan doc.pdf --strategy NAME
    openreading strategy show NAME [--longhand]
    openreading strategy list
    openreading strategy normalize
    openreading explain response.json
    openreading replay doc.pdf --trace response.json [--strategy NAME]
    openreading calibrate samples/ --strategy NAME [--target-escalation 0.15]

- `validate`: grammar (schema) + world-consistency check of the whole file,
  then per strategy a dialect badge (`dialect: plain` or `dialect: advanced
  (first advanced key: ...)`), the body as written, a plain-English summary,
  and a glossary of the criterion words used. Errors go to stderr and warnings
  to stdout; exit 3 on any error, 0 otherwise -- warnings never fail (DECISIONS
  D-v3-8). Issues are located by file + node path, not line number. Steps
  unreachable under the file's own `policy:` block are flagged. A grammar error
  prints untagged (`ERROR <source>: <detail>`) so every line shares one `LEVEL
  source:path: message` shape.
- `plan`: the Terraform-style speculative plan -- the pruned tree for THIS
  document + policy (`{strategy, config_hash, eligible, dropped[], tree}`), no
  execution. Exit 3 on an unreadable document or config file, an unknown
  strategy, or `ScopeRefused`.
- `show NAME`: a strategy or preset body AS WRITTEN (a Plain strategy prints
  Plain); `--longhand` prints the canonical desugared full-grammar tree
  instead. Unknown name: exit 3.
- `list`: built-in presets, then the configured strategies (with the config
  path).
- `normalize`: the whole config as canonical longhand YAML (the `docker compose
  config` analog).

Gates: exact checks behind strategy shorthand
............................................
You choose when to try another backend by writing `escalate_when` in a
strategy. A backend is one document-processing implementation, such as
PyMuPDF. A gate checks its result against your conditions before continuing.
A signal is a measured value, such as the mean extracted characters per page.
A predicate compares one signal with a threshold, such as a minimum of 100.

Plain is the short YAML syntax that compiles into the engine's explicit
checks. These checks run locally in Python, without an LLM or vendor call.
They do not establish whether extracted text or values are correct.

Start here. Save this as openreading.yaml in your core clone:

    version: 1
    strategies:
      scan_aware:
        try: [pymupdf, tesseract]
        escalate_when: looks_bad

Inspect the actual rules before parsing, then inspect their observed values:

    openreading strategy validate
    openreading strategy show scan_aware --longhand
    openreading parse examples/1040-1988.pdf --strategy scan_aware > run.json
    openreading explain run.json

The parse requires the Tesseract system binary; inspecting the file does not
execute a backend. For installation, use `openreading help quickstart`.

Writing the four checks

Only `looks_bad` accepts the scalar spelling shown above. The other checks
must be keys in a map, and multiple keys mean ANY reason can escalate:

    escalate_when:
      looks_bad: true
      low_confidence: 0.7

`looks_bad` expands into three alternative conditions at the defaults:

  1. An input PDF page has no text layer but contains an image, AND mean
     extracted characters per response page is below 100.
  2. The garble score is above 0.3, using replacement/control characters,
     word shapes, and the share of non-ASCII letters in the extracted text.
  3. More than 20% of response pages contain fewer than 25 characters after
     trimming whitespace. One empty page in five does not fire; two do.

The scan test uses the input PDF bytes. Its character count is a document
mean, not a check of each scanned page against that page's extracted text.
Without input PDF measurements, that scan condition cannot fire. With no
response pages, text or Markdown length supplies the character count; the
empty-page fraction is zero for nonblank text and one otherwise.

The garble heuristic assumes Latin-script word shapes and can flag valid
non-Latin text. Disable that member for such documents when appropriate:

    escalate_when:
      looks_bad:
        garbled: false
        empty_pages: 0.3

Unlisted members keep their defaults. `false` disables a member, `true`
enables its default, and a numeric value changes a numeric threshold:

  garbled              true   score above 0.3; boolean only in Plain
  empty_pages          0.2    fraction of pages with fewer than 25 characters
  no_text_from_images  true   scan detection AND the character-count check
  min_text_per_page    false  optional standalone mean-character minimum

Setting `min_text_per_page: 80` also changes the scan pair's cutoff to 80.
It adds a standalone character-count check that can fire without a scan.

`low_confidence: 0.7` checks whether the mean of reported
`document.pages[].confidence` values is below 0.7. It does not inspect
block confidence or typed-field confidence. `true` uses the default 0.6.
Pages reporting 0.5 and 0.8 give 0.65, so the 0.7 check fires. A missing
page score is omitted from the mean; no page scores means unavailable.
An equal score does not fire. Backend scores are not calibrated probabilities.
Tesseract reports block confidence, not page confidence, so its block scores
cannot drive this shorthand. Inspect the response paths before choosing it.

`missing: [total]` checks `typed_fields.total.value`, not the document text.
It fires when the field is absent, null, or a blank string. Zero and false
are present values. For example, {value: 0} satisfies a required total,
while {value: null} does not. It checks presence, not correctness or type.

`disagree: 0.3` is legal only with `compare` and a `then` destination.
With `then` but no explicit checks, `compare` uses `disagree` OR `looks_bad`
at their defaults. An explicit `escalate_when` replaces that default gate.
It checks the largest pairwise text difference among successful, non-shadow
branches. A shadow branch is observed but excluded from selection.
`true` uses the default 0.3. The calculation is one minus shared tokens
divided by all distinct tokens, using lowercase, whitespace-split text.
"invoice total 10" and "invoice total 11" share two of four tokens, giving
0.5, which fires. Word order and repetition are ignored; field values,
tables, and geometry are not compared by this check. Two empty texts score
zero; fewer than two successful branches leaves the measurement unavailable.

Unavailable is not a pass

In Plain, an unavailable measurement is recorded as skipped and does not
fire. A missing confidence score is not treated as zero. Required fields
are different: `missing` deliberately fires on absence, so inspect whether
your backend can produce typed fields before relying on that check.

In `try`, these quality gates apply to every nonfinal backend step. A
referenced strategy runs its own rules, not the outer gate; validation warns
about that exception. A final backend's successful response is accepted
without another Plain quality gate. In longhand, a final-step gate can still
fire. Use `explain` to inspect observations and decisions. Success alone is
not evidence of content quality.

Follow the implementation

`openreading.strategies.plain._compile_gate` expands the shorthand, while
`_compile_looks_bad` builds its defaults and overrides. In
`openreading.strategies.signals`, `probe` measures the response,
`garble_score` implements the text heuristic, and `evaluate_gate` combines
predicates. `openreading.strategies.engine._branch_disagreement` measures
the parallel text difference. These modules can be read in your checkout.

The worked tutorial and source links are maintained in openreading-web:
https://openreading.ai/oss-tutorial#writing-escalation-checks

explain <response.json | batch-result.json | comparison-report.json>
..................................................................
Render a response's `orchestration` block as a story (strategy, chosen backend
and outcome; each attempt's node, backend, category and duration; gate
rows -- grouped under their Plain source word when present -- with
observed/threshold and FIRED/skipped/ok; decisions with `decider=` and, when a
point resolved to something other than its configured choice, `downgraded=`;
dropped backends by stage and code). A file that is a comparison report
(`subjects` + `fields` + `findings`) renders as the compare table instead. No
orchestration block: exit 3. A batch-result renders each item's orchestration
and names failed or directly parsed items too. If no item carries
orchestration, it exits 3. An unreadable or invalid JSON file also exits 3.
A corpus comparison report is not a supported `explain` input. Re-run
`compare` over the saved batch-results with `--format table` to render it.

replay <file|url> --trace <response.json>
.........................................
Re-execute the strategy for the document but take, at each decision point, the
choice logged in `--trace` (a saved response or bare orchestration JSON) -- the
TraceDecider (`decider: "trace"` in the new records, DECISIONS D-v3-18). A
decision absent from the trace takes the engine default (`trace_missing`).
Replay reuses decisions and runs the selected readers again. An installed
CLI can contact its provider and spend credits during replay.
The strategy name comes from `--strategy` or the trace. Omitting both
exits 2. A mismatch between the trace and the compiled `config_hash`
exits 3. If the trace lacks this hash, each missing decision uses the
`trace_missing` fallback.

calibrate <dataset> --strategy NAME
...................................
Derive gate thresholds from a sample (a dataset dir of `*/case.json`). Runs the
strategy's rung-1 backend over the sample, scores each result with the eval
scorers, sweeps each gated threshold, and prints candidate operating points
(threshold -> predicted escalation rate and scorer agreement) plus a
ready-to-paste `escalate_if:` recommendation for `--target-escalation`. It
never rewrites the config (DECISIONS D-v3-21). A case whose `expected` names
none of the
scorer's five recognized dimensions is an ordinary "not labeled yet" case:
excluded from `scorer_agreement` rather than silently required; the report's
`n_scored` (next to `n_docs`) says how many contributed and a `[calibrate]`
stderr advisory fires when some or all of the sample went unscored -- an
unlabeled sample would otherwise yield a flat, precise-looking agreement number
that measured nothing. A first step using an installed CLI can contact
its provider for each case. The first step runs under a fixed 60s deadline.
`RetryableError` and `unsupported_feature` exit 3.

Calibration needs a cascade whose first step names one backend. A race such
as `fast`, or a cascade starting with a parallel step, exits 3. Only numeric
first-step predicates can be swept. For example, save this `openreading.yaml`:

    version: 1
    strategies:
      main:
        steps:
          - backend: pymupdf
            escalate_if:
              chars_per_page_below: 100
          - tesseract

    openreading calibrate samples/ --strategy main \
      --target-escalation 0.15 > calibration.json
    jq '.recommended.escalate_if' calibration.json

`openreading help datasets` shows how to create `samples/`. Stdout is a JSON
report, with the proposed gate under `recommended.escalate_if`. Copy those
thresholds into the first step's `escalate_if`, then run `strategy validate`.
For a Plain strategy, use `strategy show NAME --longhand` to obtain an advanced
body before adding advanced gate keys. Mixing both dialects in one body fails
validation. An empty `recommended` means there is no numeric gate to propose.

Local extraction and OCR setup
-----------------------------
You can extract readable embedded text without OCR, or recognize text from
page images with a configured OCR engine. A backend is the engine that
processes your document, such as LiteParse or Tesseract. OCR means optical
character recognition: reading words from pixels instead of embedded text.

Start without OCR when copied text matches the visible page. Use OCR for
scans, empty extraction, or broken text encoding. For example, selectable
text that copies as control characters still needs an OCR trial. Page count
and status.state="succeeded" do not establish that readable text exists.
Inspect document.text, document.pages, and warnings before using a result.

Core installs adapters, not every system executable or model file. Each
backend reads the formats its descriptor claims; the catalog is in
src/openreading/adapters/README.md. Choose the setup chapter you need:

    openreading help liteparse
    openreading help tesseract
    openreading help docling-local
    openreading help docling

These recipes assume a Core clone and its activated Python environment.
After the README's dependency installation, activate it and check discovery:

    . .venv/bin/activate
    openreading backends

The README's all-extras installation already includes the Python packages
used by these chapters. Skip their pip install lines in that case.
For a minimal environment, install the chosen extra with pip. If the
activated environment lacks pip, enable it first with python -m ensurepip.
These commands install Python dependencies; system engines and model files
still need the separate setup steps below.

CONFIGURED means the backend passed its readiness checks, not that OCR
assets were validated or your document produced usable text. Run the small
example in the selected chapter before processing a long document.

Save only the variables you use in .env at the directory where you launch
Core. Copy the absolute paths printed by the setup commands. Core's .env
loader does not expand ~, $HOME, ${HOME}, or shell commands. Already exported
variables override .env, including empty values. Use --env-file PATH to
select another file, and restart serve after changing its environment.

To use LiteParse for requests without a backend id, save openreading.yaml:

    version: 1
    policy:
      backends: [liteparse]

Export OPENREADING_CONFIG to that file's absolute path before starting the
server. The server does not discover a working-directory YAML. Choose
tesseract, docling_local, or
docling instead when testing those engines. An explicitly named backend
bypasses this default chain. There is no automatic OCR-quality fallback
merely because a result is empty; see openreading help gates for strategies.

    openreading serve --port 7777

In another terminal, verify the server's selection without parsing:

    curl -sS http://127.0.0.1:7777/v1/route \
      -F 'file=@examples/john_smith_1000_2026_01.pdf' \
      -F 'request={"backend":{"id":null}}'

Inspect chosen and fallbacks. Use /v1/parse with the same body to process the
sample, and inspect backend.id, warnings, and document.text in the result.
GET /healthz only establishes server availability, not OCR readiness.

Core's HTTP result cache holds at most 256 entries for 15 minutes. Restarting
clears it. An agent client can also retain its own results. A Core restart
does not clear those; request a fresh import through that client's workflow.

LiteParse with OCR
------------------
You get local extraction with bundled PDFium and Tesseract from the
liteparse extra. English OCR language data still needs explicit provisioning.
Installing the Python package alone does not enable OCR in Core.

If this extra is not installed, enable pip with python -m ensurepip first
when needed, then install it from the Core clone:

    python -m pip install -e '.[liteparse]'

Core accepts only the pinned English tessdata_fast or tessdata_best files
listed in openreading.adapters.liteparse.assets. A directory containing an
arbitrary eng.traineddata is insufficient. Download the pinned fast variant
once into your own directory, then verify its bytes before parsing:

    export LITEPARSE_TESSDATA="$HOME/.local/share/openreading/tessdata"
    python - <<'PY'
import os
from pathlib import Path
from urllib.request import urlretrieve
from openreading.adapters.liteparse.assets import (
    PINNED_TESSDATA, verify_tessdata,
)
root = Path(os.environ["LITEPARSE_TESSDATA"])
root.mkdir(parents=True, exist_ok=True)
_, _, source = PINNED_TESSDATA["eng"]["tessdata_fast"]
url = source.replace("github.com/", "raw.githubusercontent.com/")
url = url.replace("/blob/", "/")
urlretrieve(url, root / "eng.traineddata")
print(verify_tessdata(str(root), "eng"))
print("LITEPARSE_TESSDATA=" + str(root))
PY

The download contacts GitHub during setup. Parsing uses the verified local
file and does not download OCR data. Save the printed LITEPARSE_TESSDATA
line in .env. To reuse installed data, set that variable to its directory
and call verify_tessdata first. For example, Homebrew commonly stores it
under $(brew --prefix)/share/tessdata; verification still applies.

    openreading parse examples/john_smith_1000_2026_01.pdf \
      --backend liteparse > liteparse.json
    python - <<'PY'
import json
result = json.load(open("liteparse.json"))
print(result["backend"]["id"], result["status"]["state"])
print(result.get("warnings", []))
print(result["document"]["text"][:200])
PY

features.ocr defaults to "auto". With verified data, LiteParse chooses which
regions need OCR. Without LITEPARSE_TESSDATA, it reads the text layer and
returns ocr_skipped. Invalid data produces ocr_assets_unverified or
ocr_assets_missing. Only English is supported by this pinned profile.
"off" disables OCR. "force" is unsupported; direct Tesseract or local
Docling can OCR full pages when selective recognition misses broken text.
The parse CLI has no --ocr flag. Python and HTTP accept features.ocr;
openreading help docling-local shows a multipart request using that field.

The supervised worker has a 120-second whole-document budget by default.
A long OCR run can fail with worker_timeout even when individual pages are
readable. LITEPARSE_WORKER_MEMORY_BYTES controls memory, not this timeout;
it defaults to 2147483648 bytes (2 GiB). There is no LiteParse timeout env
variable or serve flag. A named CLI call can supply a longer budget:

    openreading parse examples/john_smith_1000_2026_01.pdf \
      --backend liteparse --deadline 600 > liteparse.json

Python accepts the same budget in milliseconds:

    python - <<'PY'
import json
import openreading
result = openreading.run(
    "examples/john_smith_1000_2026_01.pdf", backend="liteparse",
    features={"ocr": "auto"}, deadline_ms=600_000, env_file=".env",
)
print(json.dumps(result))
PY

Those ten-minute budgets apply to the named CLI or Python call, not
subsequent server requests. The adapter does not support page subsets.
Start with a separate small document before sending a long job through serve.

Tesseract OCR
-------------
You get OCR of every selected page, including pages whose embedded text is
unusable. Core rasterizes PDFs with PyMuPDF, then calls the system Tesseract
executable through pytesseract. For a minimal install, enable pip with
python -m ensurepip when needed, then install both extras for PDF input:

    python -m pip install -e '.[tesseract,pymupdf]'

Install the system engine and English data using your platform's package
manager. On macOS with Homebrew:

    brew install tesseract
    tesseract --version
    tesseract --list-langs

On Debian or Ubuntu:

    sudo apt install tesseract-ocr tesseract-ocr-eng
    tesseract --list-langs

The language list must include eng. Windows setup follows the upstream
instructions at https://tesseract-ocr.github.io/tessdoc/Installation.html.
The executable must be on PATH for the process that launches Core.
No Core-specific environment variable or API key is required. If you use
custom language files, set TESSDATA_PREFIX to their absolute directory.
That variable is interpreted by Tesseract, not Core's credential broker.

    openreading parse examples/john_smith_1000_2026_01.pdf \
      --backend tesseract --pages 1 > tesseract.json

Inspect the text and warnings as shown in openreading help liteparse.
PDFs are rasterized at 150 DPI by default. OCR always runs in this adapter;
features.ocr="off" does not turn it into a text-layer extractor. Choose
pymupdf for that purpose. Python and HTTP can set features.ocr_languages,
for example ["eng", "deu"], after installing those Tesseract language files.

Normal Core CLI, Python, and HTTP calls allow 120 seconds per OCR page.
This differs from LiteParse's 120-second whole-document limit. A named CLI
call can override that budget with --deadline SECONDS. A long document can take
several minutes. Rasterized pages are held in memory before recognition;
try --pages 1 first rather than assuming arbitrary document sizes fit.
Tesseract returns word confidence but has no table or layout model.
OCR can misread digits even when processing succeeds; inspect source pages
before relying on extracted amounts.

Local Docling Slim with OCR
--------------------------
You get Core's pinned CPU layout pipeline through the docling_local backend.
Its extra installs docling-slim 2.142.0 and selected conversion dependencies.
Slim uses the Docling codebase with selected dependencies. It is not a
separate OCR engine and does not include every model or system executable.
Core's local pipeline disables table recognition and uses ONNX layout.
Installing full upstream docling does not enable those stages in this
adapter. See openreading help docling for the separate HTTP integration.

For a minimal install, enable pip with python -m ensurepip when needed:

    python -m pip install -e '.[docling_local]'

Provision the exact layout model revision required by this Core version.
The setup below contacts Hugging Face. The local adapter never fetches models
when processing documents and refuses missing or changed assets.

    export DOCLING_LOCAL_ASSETS="$HOME/.local/share/openreading/docling"
    python - <<'PY'
import os
from pathlib import Path
from huggingface_hub import snapshot_download
from openreading.adapters.docling_local.config import (
    MODEL_REPOSITORY, MODEL_REVISION, MODEL_FILES, LocalDoclingConfig,
)
root = Path(os.environ["DOCLING_LOCAL_ASSETS"])
model = root / MODEL_REPOSITORY.replace("/", "--")
snapshot_download(
    MODEL_REPOSITORY, revision=MODEL_REVISION,
    allow_patterns=list(MODEL_FILES), local_dir=model,
)
hashes = LocalDoclingConfig(root).validate_assets()
print("Verified model files:", len(hashes))
print("DOCLING_LOCAL_ASSETS=" + str(root))
PY

Save the printed DOCLING_LOCAL_ASSETS line in .env. For text-layer extraction
with layout only, leave both OCR variables unset. Automatic requests then
return ocr_skipped. To enable OCR, install Tesseract as described in
openreading help tesseract and set both paths. On Homebrew macOS:

    export DOCLING_LOCAL_TESSERACT="$(command -v tesseract)"
    export DOCLING_LOCAL_TESSDATA="$(brew --prefix)/share/tessdata"
    printf 'DOCLING_LOCAL_TESSERACT=%s\n' "$DOCLING_LOCAL_TESSERACT"
    printf 'DOCLING_LOCAL_TESSDATA=%s\n' "$DOCLING_LOCAL_TESSDATA"

Copy those printed absolute paths into .env. On Linux, locate the binary
with command -v tesseract. Find its data directory with tesseract --list-langs.
The directory must contain eng.traineddata, osd.traineddata, and configs/tsv.
A lone eng.traineddata is sufficient for LiteParse, but insufficient for this
adapter.
Verify the entire local setup, including OCR files:

    python - <<'PY'
import os
from pathlib import Path
from openreading.credentials import load_dotenv
from openreading.adapters.docling_local.config import LocalDoclingConfig
load_dotenv()
config = LocalDoclingConfig(
    Path(os.environ["DOCLING_LOCAL_ASSETS"]), ocr=True,
    tesseract_cmd=Path(os.environ["DOCLING_LOCAL_TESSERACT"]),
    tessdata_path=Path(os.environ["DOCLING_LOCAL_TESSDATA"]),
)
print("Verified model and OCR files:", len(config.validate_assets()))
PY

    openreading parse examples/john_smith_1000_2026_01.pdf \
      --backend docling_local > docling-local.json

features.ocr="auto" enables selective OCR when both Tesseract paths are set.
"off" disables it; "force" rasterizes every page and requires both paths.
For broken embedded text, test forced OCR through Python or HTTP. With Core
serve running on port 7777, this multipart request forces local Docling OCR:

    ocr_request='{"backend":{"id":"docling_local"},"features":{"ocr":"force"}}'
    curl -sS http://127.0.0.1:7777/v1/parse \
      -F 'file=@examples/john_smith_1000_2026_01.pdf' \
      -F "request=$ocr_request"

The Core parse CLI does not expose --ocr. The general docling_local adapter
runs in process; it does not use LiteParse's supervised worker limits.
Plan capacity with a small real conversion. Legacy-format conversion can
also require LibreOffice, as the adapter's format providers document.

Full Docling through your own Docling Serve
------------------------------------------
You can run upstream Docling Serve separately and connect Core's docling
backend to it. The docling_local backend remains Core's Slim CPU pipeline.
Installing docling alone does not start Docling Serve or change that pipeline.
Use a separate environment to avoid changing Core's pinned dependencies.
Skip the first line if Core already has its docling extra installed.
Otherwise, enable pip with python -m ensurepip when needed before installing:

    python -m pip install -e '.[docling]'
    docling_env="$HOME/.local/share/openreading/docling-serve-venv"
    python3 -m venv "$docling_env"
    "$docling_env/bin/pip" install docling-serve
    "$docling_env/bin/docling-tools" models download
    export DOCLING_SERVE_ARTIFACTS_PATH="$HOME/.cache/docling/models"
    "$docling_env/bin/docling-serve" run --host 127.0.0.1 --port 5001

The model download is a separate network step and can be large. Check the
printed destination and adjust DOCLING_SERVE_ARTIFACTS_PATH if it differs.
That variable belongs to the Docling Serve process, not Core's .env.
Without explicit provisioning, upstream Docling can download models on
first use. Its model prefetching instructions are at:
https://docling-project.github.io/docling/usage/advanced_options/

Alternatively, with a container engine installed, start the upstream CPU
image. The image supplies its own dependencies and model assets:

    docker run --rm -p 127.0.0.1:5001:5001 \
      quay.io/docling-project/docling-serve-cpu:latest

Use one method, not both on the same port. Follow the upstream installation
and model provisioning instructions for your chosen version and hardware:
https://github.com/docling-project/docling-serve#readme
The moving latest tag is a trial example, not a Core-tested version pin.
Pin a tested image version or digest for reproducible deployments.

Set this variable in Core's .env, not in the other server's environment:

    DOCLING_SERVE_URL=http://127.0.0.1:5001

In another terminal with Core's environment activated:

    openreading backends --check docling
    openreading parse examples/john_smith_1000_2026_01.pdf \
      --backend docling > docling.json

Docling Serve listens on port 5001 in this example. Your openreading serve
process uses a different port, such as 7777, and forwards document bytes to
DOCLING_SERVE_URL. Point the agent plugin at Core's port, not Docling Serve.
Setting the URL does not start Docling Serve or verify a real conversion.

Core sends do_ocr=true unless features.ocr="off". It does not forward OCR
engine, language, or force-full-page options through this adapter today.
In particular, "force" currently enables OCR without forcing every page.
Configure the upstream installation's engines and models separately; its
full options are not all exposed through Core's normalized request.
The synchronous HTTP client timeout is 300 seconds; Docling Serve can impose
its own conversion or synchronous-wait limits. Check both sides on failure.
serve
-----
`serve [--host H] [--port P] [--cors-origin O ...] [--keychain]` runs the
HTTP API (`openreading.server`). It needs the `[server]` extra, else exit 3.
Default
`127.0.0.1:8787`. (This package ships no web UI. `serve` exposes the JSON API
only.) Binding any host other than `127.0.0.1` prints a warning: anyone who can
reach the socket spends your vendor keys, so put it behind your own auth/proxy.
The server never reads the working directory for a config -- pass
`OPENREADING_CONFIG`. Run openreading help local-ocr for local engine setup,
OCR assets, and a request that verifies the default backend.

Keys come from the server's own environment: exported variables, a systemd
`EnvironmentFile`, or a container secret mapped to variables. `--keychain`
also reads keys saved with `openreading keys set`, for a server you run on
your own laptop. The default avoids keychain unlock prompts on headless hosts.

A request may not name a local file by path unless
`OPENREADING_SERVER_PATH_ROOT` is set to a directory. With it set,
`document.path` may resolve beneath that directory and nowhere else. Without
it, a client uploads the file as multipart form data, or sends `bytes_base64`
or a URL. Authentication is OFF until
`OPENREADING_API_KEYS` holds a comma-separated list of bearer tokens; every
endpoint but `GET /healthz` and `POST /v1/webhooks/{backend_id}` then answers
401 without an `Authorization: Bearer` header. `OPENREADING_API_KEY_SCOPES`
(`token=backend1|backend2`, comma-separated) narrows one token to an allow-list
of backends, and a token absent from it reaches every backend. Mint one with
`python -c 'import secrets; print(secrets.token_urlsafe(32))'`. All three are
environment only and are read once at startup, so rotating a token means
restarting the server.

Startup and readiness. The listening socket is claimed BEFORE uvicorn is handed
control, so a port conflict is one `[serve] cannot bind ...` line and exit 3
with nothing served, and every uvicorn startup line that follows is true when
it prints. (Left to uvicorn, the order is lifespan-then-bind: `INFO:
Application startup complete.` is logged before the port is claimed, so a
readiness gate grepping the log passed a server that was about to die of a
conflict.) The one line this CLI prints is `[serve] listening on
http://HOST:PORT. Readiness: GET /healthz`, after the bind, naming the port the
kernel actually gave (`--port 0` resolves to a real one). Do not gate on any
log line: poll `GET /healthz` until it answers 200. Logging otherwise is
uvicorn's own -- access logs on stdout, lifecycle on stderr, no request id, no
level knob.

Signals. SIGTERM is uvicorn's while the server runs: it drains in-flight
requests, logs the shutdown, and the process exits 143. `serve` is the one
command excluded from this CLI's own SIGTERM handling, which would otherwise
fire after that clean shutdown.

mcp --profile local-document-proof-v1
------------------------------------
Serve nine document tools over stdio with openreading[agent,pymupdf], plus
the openreading_backends readiness tool. The client-only wheel and a launch
with an ImportExecution omit the readiness tool.
You grant an absolute --input-root and a separate absolute --artifact-root.
For example, use /absolute/documents and /absolute/evidence respectively.
The server retains source bytes and page evidence until you remove the store.
Requested document content enters the calling agent. Treat it as untrusted.

Start long work with openreading_start_import and a granted relative path.
Keep its job_id and check openreading_get_import for stages and elapsed time.
For example, call status with job_id and wait_seconds set to 20.
Use openreading_cancel_import to stop that job. Host Stop does not cancel it.
A succeeded job carries a receipt. Failed or cancelled jobs carry an error.
Jobs continue after client disconnect; restarting can retrieve their status.
Use openreading_list_imports with {} to recover job IDs after reconnecting.
Follow next_cursor for more jobs, then inspect status before cancelling.
Cancel unwanted jobs before uninstalling. Client removal does not stop them.
Call openreading_import for synchronous use, then pass its artifact_id to
openreading_get_document for the complete retained normalized JSON.
This excludes backend_raw and keeps existing channels, warnings and origins.
Set delivery to auto for one complete result or a saved local JSON file.
The response budget counts serialized MCP bytes, including escaping.
--document-response-bytes defaults to 1000000. It does not limit parsing.
--document-export-root selects a trusted local export directory.
Without that flag, exports stay under the private artifact store.
A local-file receipt includes byte count, SHA-256, and warning-code counts.
It does not mean the host received a file. Attach it or use authorized access.
Attaching an export sends its content to the assistant host.
Set delivery to file to export even when the result fits the budget.
Omitting delivery retains fragments mode and its ordered JSON Pointer spans.
Follow every next_cursor in that mode for complete retained content.
The openreading.artifacts.document docstring defines fragment reconstruction.
Alternatively, use openreading_search for a focused query.
Call openreading_read with evidence_ids returned by any retrieval tool.
Cite the returned filename, physical page, and evidence identifier.
Follow next_cursor when present. A failed search does not prove absence.
Call openreading_select_document with {} when a trusted launcher supplies
an optional local chooser. Import the returned path to create evidence.
Without a chooser, selection returns selection_unavailable; other tools work.

In the local Core launcher, call openreading_backends with {} for readiness.
Each row names missing and found variables and their source, never a value.
For example, ANTHROPIC_API_KEY found in the keychain shows source keychain.
No tool accepts a key. Run `openreading setup` in a terminal to configure one.
The launcher skips dotenv and never discovers a working-directory config.
--config PATH names the openreading.yaml whose provider profiles it reports.
Without --keychain, the process reads the environment only.
--keychain also reads keys saved with `openreading keys set`.
Your MCP client config then carries no env block with a key in it.
Imports use the fixed local profile. Listing a CLI reader here does not
select it for imports. Use `parse --backend NAME` for an installed reader.

This profile accepts one PDF, at most 25 MiB and 100 physical pages.
It uses local PyMuPDF without OCR, passwords, routing, or hosted fallback.
Imports allow 45 seconds and retain at most 512 MiB across the artifact store.
Import, search, and read allow 4096, 8192, and 16384 UTF-8 bytes.
Full-document replies allow 65536 UTF-8 bytes per continuation.
These return the stored result, not a promise of complete OCR recognition.
The import profile still determines which normalized channels are available.
These byte limits do not prove token savings or impose a native memory limit.
Select --profile local-document-proof-v2 for openreading[agent,docling-local].
That profile requires --profile-config pointing to a local JSON setup file.
It names pages, deadline_seconds, worker_memory_bytes, worker_idle_seconds,
and docling. Null page, deadline, and memory fields disable those ceilings.
Optional source_bytes, extraction_bytes, and store_bytes default to null.
Explicit positive values still impose operator limits for those resources.
The docling object names artifacts_path and dependency_lock.
Optional ocr, tesseract_cmd, tessdata_path, languages, and threads select OCR.
For example, set ocr to true with absolute executable and language-data paths.
No model assets download automatically. Invalid or absent setup exits 2.
The artifact guide demonstrates setup. No measured release defaults exist.
The warm child reports bounded progress, then shuts down after idle timeout.
Physical-page text_origin labels identify native, OCR, or mixed extraction.
These labels are provenance, never measured accuracy or confidence.
Exit 0 means transport closure, 2 invalid setup, and 130 interruption.
This POSIX profile resolves root symlinks before establishing its input grant.
SIGINT and SIGTERM stop synchronous imports before the server exits 130.
Detached jobs remain active until they finish or receive explicit cancellation.
The openreading.artifacts package owns storage, provenance, and error codes.

Exit codes
----------
  0  success.
  1  unexpected error (printed as `[tag] error: <Type>: <message>`); a batch in
     which nothing succeeded.
  2  usage: unknown `--backend` (argparse) or `--strategy` on a single
     document; `parse` with an unresolvable source, more files than
     `--max-items`, or more `--jobs` than `--max-jobs`; `compare` misuse (<2
     subjects, unknown fan-out backend, `--format diff` with != 2 subjects,
     mixed subject kinds); `leaderboard` misuse (<2 backends, unknown id);
     `benchmark` profile (unknown, or cataloged where a runnable one is
     required), target, preset, `--jobs`, terms, package, or preparation
     errors; `replay` with no strategy name anywhere; `help` with an unknown
     topic; `keys` with conflicting import values, an unknown slug, an
     undeclared variable, no terminal and no `--stdin`, or a keychain failure;
     `setup` without a terminal or the `[setup]` extra. Default setup also
     requires a usable keychain. With `setup --provider` you can add an
     installed CLI without a keychain.
  3  cannot run: missing credentials (names the exact vars + signup URL),
     `auth_rejected`, `unsupported_format` on a named single-document parse,
     `unsupported_feature`, an unreadable `--config` / document / `--trace` /
     `explain` argument, a `policy:` block that is not a policy (an unknown
     key, a non-object block, or a value of the wrong type), a
     `ScopeRefused` refusal (from
     `parse`, `strategy plan`, `replay`, `calibrate`, `compare`, `leaderboard`;
     under `benchmark` only when it is raised outside the publisher's own
     per-document boundary, which otherwise records the refusal as a failed
     case at exit 1), a plan-exhausted `route --run`, `serve` without its extra
     or with a malformed `OPENREADING_API_KEYS` / `OPENREADING_API_KEY_SCOPES`
     (one `[serve] ...` line naming the bad entry's position, never its value),
     an unresolvable/empty `leaderboard` dataset, a `rules` dataset with no
     `<case>/case.json` or an unparseable `case.json`, `resume` refusal /
     unknown run / expired payloads, an `OPENREADING_LEDGER` pointing at a path
     this process cannot journal to (`ledger_unavailable`; an armed ledger is a
     hard dependency, so the run fails rather than parsing unjournalled), an
     unknown `backends --check` slug, a `serve` port already bound (one
     `[serve] cannot bind ...` line), or a `RetryableError` reaching a
     directly-named backend on `parse` / `compare` (rate-limit exhaustion, or a
     poll job past its deadline /
     `openreading.router.driver.MAX_CONSECUTIVE_FAULTS` -- a named backend has
     no next rung to fall back to); `help` under `python -OO`, which discarded
     the manual's docstrings; a `keys import` file that cannot be read; an
     `openreading.yaml` that does not load when `setup` starts.
  4  `route`: no registered backend permitted by policy (the empty plan is
     printed as JSON); batch `parse`: partial -- some items failed.
  5  `compare`: inputs are not schema-valid responses, or `--from` on a run
     that kept no candidates.
  6  interrupted, resumable: `parse` was interrupted while `OPENREADING_LEDGER`
     was armed -- Ctrl-C or SIGTERM, which the CLI turns into the same
     interrupt so a supervisor's stop signal parks a run the way an interactive
     one does. The run did not fail; it parked mid-walk. A single-document run
     names its own `RUN_ID` for `openreading resume`; a batch names none
     (batch-level resume is out of scope). Only a strategy dispatch journals,
     and the two paths test that differently. A single document tests what
     actually armed, so an interrupted `--backend` run exits 143 and says
     nothing was resumable, which is right. A batch tests only whether the
     variable is set, so an interrupted `--backend` batch exits 6 and names no
     id, and there is nothing for `resume` to replay. Arm the ledger for the
     strategy runs you mean to resume.
130  `keys set` or `setup` stopped with Ctrl+C. The keys saved before the stop
     stay saved, and one `[keys]` or `[setup]` line names them.
143  terminated by SIGTERM with no ledger armed (MCP instead exits 130).
     Nothing was resumable, so one
     `[openreading]` line says so and names `OPENREADING_LEDGER`. Unarmed
     Ctrl-C is unchanged -- it stays an ordinary `KeyboardInterrupt`
     (traceback, 130), byte-for-byte the pre-ledger behaviour.

Signals, and what a stopped run leaves behind
---------------------------------------------
SIGINT and SIGTERM both reach the interrupt path above; SIGKILL cannot be
caught and journals nothing. Only the FIRST stop signal acts, and that first
one claims BOTH signals: once a stop is under way, a further SIGTERM or SIGINT
is dropped, whichever kind started it. The exit code belongs to the signal that
arrived first, so `kill` followed by Ctrl-C is 143 (or 6 when armed) and Ctrl-C
followed by `kill` is 130 (or 6). Two stop signals are in practice one stop
arriving twice -- a forwarding parent such as `uv run` or a container init
shim, a `killpg` that reaches both a wrapper and the process it wraps, or a
responder who runs `kill` and then reaches for Ctrl-C -- and raising a second
interrupt into the shutdown the first one started is what strands the run
mid-teardown at exit 1. A stop that must not wait escalates to SIGKILL, never
to another catchable signal. The one pair not covered is two SIGINTs with no
SIGTERM involved: that is asyncio's own "Ctrl-C twice to force out" escalation,
deliberately left alone, because taking SIGINT over before a run starts would
cost every Ctrl-C the safe cancellation path. A process started with SIGINT
already ignored -- a shell's asynchronous `&` job in a non-interactive shell,
`nohup`, a masking supervisor -- keeps ignoring it, because a parent that
shielded this process said so on purpose and reinstalling a handler over that
shield would break it for everyone downstream. Send SIGTERM to such a process,
or run it in the foreground."""

from __future__ import annotations

from openreading.cli.app import main

__all__ = ["main"]
