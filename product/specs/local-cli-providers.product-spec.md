# Read documents with an installed CLI

Proposed revision 5 on `feat/local-cli-providers`, based on `feat/visual-document-reading`
at `94c28bd`. Implementation starts after approval.

## Choose a reader for the task

A backend is a program OpenReading uses to read a document. Name the installed CLI and
model in a YAML profile. Select that profile by name from the CLI, Python or a strategy.
Replace `YOUR_CODEX_MODEL_ID` with the model you already use in Codex.

```yaml
version: 1
providers:
  codex-read:
    kind: local-cli
    tool: codex
    model: YOUR_CODEX_MODEL_ID
  claude-read:
    kind: local-cli
    tool: claude-code
    model: sonnet
  detailed-read:
    kind: local-cli
    tool: claude-code
    model: opus
    reasoning_effort: high
policy:
  backends: [codex-read, claude-read]
```

This command asks the detailed reader to keep each quantity break with its part.

```sh
openreading parse examples/bank/rfq_ardent_letter_quote.pdf --config ./openreading.yaml \
  --backend detailed-read --schema rfq --extract "Keep each quantity break with its part."
```

To use the configured order, keep `--config ./openreading.yaml`. Replace
`--backend detailed-read` with `--no-strategy`. A discovered project file alone cannot
enroll your sign-in. You can supply your own schema or use `--extract` alone for the generic schema.

## What to expect from a run

`openreading setup --provider` shows where content can go and which credentials the CLI
uses. That includes any mandatory company exporter. Expected destinations stay in private
operator settings. A mismatch stops the read. An unconfirmed route detail requires explicit
acceptance in local setup. An expired login identifies the credentials to repair.

The model gets the full selection in one call when it fits. To force one page per group,
set `max_pages_per_group: 1` under the chosen YAML profile. Each group sees earlier
observations, and a final pass connects facts across pages.

The agreement's payment deadline on page one and currency on page four belong to one
`payment_terms` object. Completing that object emits no warning. An amendment replacing
60 days with 45 makes 45 current wherever its page appears. The optional raw result
links the earlier term to the replacement and its passage. An explicit cancellation removes
the affected field or line item and emits `field_superseded`. A cancellation without a
supporting passage leaves the old value visible in a partial result. Revisions applying
to different sheets both remain visible. A batch returns one result per file.

Both CLIs must return the expected payment terms, part quantities and drawing revisions
in three fresh runs of each whole-document and forced split case. Whole-record scores
are tracked alongside those field checks. [Technical design](../../design/local-cli-providers.md)
