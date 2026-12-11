# Read documents with an installed CLI

Proposed revision 3 on `feat/local-cli-providers`, based on `feat/visual-document-reading`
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

The model gets the full selection in one call when it fits. For a split read, each group
sees earlier observations, and a final pass connects facts across pages. OpenReading checks
the result against your schema. An amendment replacing 60 days with 45 makes 45 current.
The optional raw result retains the earlier term and its source. Revisions applying to
different sheets both remain visible. A batch returns one result per file.

Both CLIs must return the expected payment terms, part quantities and drawing revisions
in whole-document and forced split reads. Whole-record scores are tracked alongside those
field checks. [Technical design](../../design/local-cli-providers.md)
