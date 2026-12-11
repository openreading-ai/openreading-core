# Read documents with your installed Codex or Claude Code CLI

Proposed for review on `feat/local-cli-providers`, based on `feat/visual-document-reading` at `94c28bd`.
Implementation starts after approval.

## Choose the reader and model by task

A backend is a program OpenReading uses to read a document. A provider profile gives that
backend a name you can use from the CLI, Python, HTTP, or a strategy.
You can use your existing Codex or Claude Code sign-in by choosing its profile.
The program starts on the machine running OpenReading. Its configured model service can receive
the selected document content.

This proposed `openreading.yaml` gives routine reading and drawing extraction separate model choices.
Replace `YOUR_CODEX_MODEL_ID` with a model your Codex installation accepts.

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
  drawing-review:
    kind: local-cli
    tool: claude-code
    model: opus
    pdf_dpi: 300
    timeout_s: 900
policy:
  backends: [codex-read, claude-read]
```

The drawing command selects the higher-resolution profile for this job.

```sh
openreading parse examples/bank/drawing_mounting_bracket_asme.pdf \
  --backend drawing-review --schema drawing_title_block@v1
```

`openreading setup --provider` offers both programs alongside the existing endpoint choice.
You enter a profile name and model, or write the same YAML yourself.
The wizard can check installation and local sign-in status without sending a document.
An expired session produces a terminal instruction such as `claude auth login`.
The person signs in separately and can rerun the original command.

## What a successful read delivers

- Ordinary parsing returns page text or Markdown. A schema names the fields you want extracted.
  For example, `--schema drawing_title_block@v1` asks for the printed drawing number, revision,
  material, units and tolerances. You can also supply your own schema and extraction instructions.
- `--extract` alone uses the existing generic bank schema. OpenReading checks the values against
  the selected schema and reports missing critical fields, such as an unreadable revision.
- Only selected pages contribute to an extraction. A title on sheet one and notes on sheet three
  can contribute to the same record. A batch of files returns one independent result per file.
- Processing runs unattended. A denied permission, unavailable model or expired deadline produces
  an actionable result. The setup wizard is the interactive part of this workflow.

## Acceptance

Both CLIs must read the synthetic mounting bracket with the drawing schema and match every
critical value in its expected record, including the printed precision of the tolerances.
An additional drawing with an unreadable revision must surface the missing value. A rotated,
scanned sheet must work from pixels alone. A native drawing must retain its layout and unit
semantics when the installed reader supplies entity evidence.

The offline suite exercises both profiles without accounts or vendor executables. A separate
opt-in run records which CLI version and model produced each measured result. The technical
design specifies the transports, failure behavior and tests. [Design record](../../design/local-cli-providers.md)
