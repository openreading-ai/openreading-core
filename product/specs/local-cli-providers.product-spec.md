# Read documents with an installed CLI

This proposal for installed CLI backends on `feat/local-cli-providers` awaits approval before implementation begins.

A backend is the reader that processes the document you submit to OpenReading.
Choose an installed Codex or Claude Code CLI and model in your YAML configuration.
The CLI receives your selected files, instructions and requested schema in the same session.
It decides how to inspect the material using its own tools and permissions.

## Choose a model for each task

A profile names a backend and the model you want it to use.
You can select a different profile for each task, even when both profiles use the same CLI.
Replace `YOUR_CODEX_MODEL_ID` with an identifier your installed Codex CLI can use for the task.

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

This example selects the detailed reader and asks it to keep each quantity break with its part.

```sh
openreading parse examples/bank/rfq_ardent_letter_quote.pdf --config ./openreading.yaml \
  --backend detailed-read --schema rfq --extract "Keep each quantity break with its part."
```

Use `--no-strategy` in place of `--backend detailed-read` to use the configured backend order.
Supply your own schema or use `--extract` alone to use the generic schema.

## What you get back

The CLI runs unattended with its existing sign-in and its configured sandbox where supported.
OpenReading returns the usual parse or extraction response and checks extracted fields against your schema.
A batch gives you one response for each file the selected reader processes.
If the CLI needs a new login, the result names the affected profile and explains what needs attention.
[Technical design](../../design/local-cli-providers.md)
