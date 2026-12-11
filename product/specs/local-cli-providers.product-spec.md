# Read documents with an installed CLI

Proposed revision 2 on `feat/local-cli-providers`, based on `feat/visual-document-reading`
at `94c28bd`. Implementation starts after approval.

## Choose a reader for the task

A backend is a program OpenReading uses to read a document. A provider profile names a
backend and model in `openreading.yaml`. You can use the same installed program for a quick
transcription and a more involved reading. Select the profile by name from the CLI, Python
or a strategy. Replace `YOUR_CODEX_MODEL_ID` with the model you already use in Codex.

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

For example, ask the detailed reader to extract quote terms and preserve the quantities
associated with each part.

```sh
openreading parse examples/bank/rfq_ardent_letter_quote.pdf --backend detailed-read \
  --schema rfq --extract "Keep each quantity break with the part it applies to."
```

You can use the same profile with `--schema drawing_title_block@v1` or a schema of your own.
With `--extract` alone you get the existing generic schema. Ordinary parsing gives you text
or Markdown. The model sees the selected document in context and decides how to interpret it.

## What to expect from a run

- `openreading setup --provider` shows where the installed CLI will send the selected content
  and which credential source it will use. Reads use the same route. If authentication
  expires, the error names the account or cloud configuration to repair. Processing never
  waits for someone to sign in.
- If the selected document fits, the reader gets it in one call. Oversized inputs retain
  page context through ordered groups and overlapping detail views. A batch still returns one
  result per file.
- The model returns observed fields. OpenReading checks them against your original schema.
  For example, two different printed revisions remain visible, along with a warning if your
  schema expects one. An unreadable required value is reported as missing.
- Model substitution and mid-document CLI upgrades are visible. You can inspect per-call
  metadata and reported source pages in the optional raw result. Serving a local profile
  through HTTP requires the deployment to enable it.

Acceptance uses the existing RFQ, agreement and mounting-bracket examples, plus a multi-page
packet with a rotated scan. Tests cover interpretation across pages, nested records, absent
values and fine print. The same reader and prompt serve each case. [Technical design](../../design/local-cli-providers.md)
