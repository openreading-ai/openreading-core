# Local CLI provider profiles

This design awaits implementation approval on `feat/local-cli-providers`, branched from
`feat/visual-document-reading` at commit `94c28bd`. [Product spec](../product/specs/local-cli-providers.product-spec.md)

## Who reads the document

A backend is the reader that processes the document you submit to OpenReading.
The local CLI receives your selected files, instructions and requested output shape together.
It chooses how to read the material with its existing tools and permissions.
For example, it can examine an entire drawing or zoom into a detail on an earlier sheet.

## Select the CLI and model

A profile in `openreading.yaml` names a backend you can select for individual tasks.
Each local profile sets `kind: local-cli`, `tool` and the `model` string passed to that program.
Two profiles can name the same CLI with different models or reasoning effort.
Omitting `reasoning_effort` keeps the default you already configured in the CLI itself.
Select a profile with `--backend`, name it in a strategy or put it in `policy.backends`.

A YAML recipe describes the executable, arguments, input delivery and final answer format for an installed CLI.
OpenReading ships recipes for the installed Codex and Claude Code programs under the names `codex` and `claude-code`.
Vendor switches live in these recipes so you can change an invocation without editing Python.
For example, the adapter expands `["--model", "{model}"]` into separate arguments and starts the executable directly.
You can register another installed program under a distinct recipe name in the file named by `OPENREADING_CLI_RECIPES`.

## Run the requested read

Deliver whole documents in their original format by readable path or native attachment.
For input supplied as bytes, stage a temporary file the CLI can read under its existing permissions.
Identify the supplied files and preserve any explicit page selection with its original page numbers.
Start one unattended CLI session with the complete selection available from the beginning.
Each input in a batch keeps its own response through the existing batch interface.

Launch Codex through `exec` and Claude Code through `--print` with the installation's existing provider, sign-in, native tools and permissions.
Where the CLI supports sandboxing, the unattended session uses the operator's configured sandbox.
A locally installed CLI can send documents to the model provider selected during its setup.

Close piped input after delivery and enforce the request deadline for the entire session.
When a login or approval prompt prevents completion, return the CLI's diagnostic for the selected profile.
For example, an expired login directs the operator to renew that CLI's configured sign-in outside the read.
Surface a missing executable, an unreadable input or a timeout through the existing backend error path.

## Return the OpenReading result

For a parse, normalize the CLI's final answer into the document content the caller requested.
For extraction, send the caller's instructions and resolved schema, including its field descriptions.
An extraction requested through `--extract` alone receives the generic schema already supplied by OpenReading.
Ask for values supported by the selected material and allow absent or illegible fields to be omitted.
Use native structured output when it supports that shape, falling back to a JSON request in the prompt.

OpenReading reports malformed extraction output as a validation error from the selected reader.
Its existing finalizer checks the returned fields against the caller's original schema, including its criticality labels.
The CLI interprets which terms an amendment changes and which quantities belong to each part.
Record the CLI version, selected model and any serving model or usage the CLI reports.
Existing result reuse also requires matching profile settings, CLI version and a reported serving model equal to the configured model.
[Response contract](../src/openreading/schemas/response.v0.4.json)

## Implementation and acceptance

Register the profiles through the existing provider registry across the CLI, Python, strategies and HTTP.
A descriptor tells OpenReading how a backend runs and who manages its credentials.
Declare subprocess execution and `cli_managed` authentication for these profiles in `adapter-descriptor.v0.9`.
Add the profile kind in `strategy-config.v0.7` and document its setup alongside the existing providers.
Profiles served over HTTP use the server's existing backend scope for each caller.

Use fixture programs to check file delivery, model selection, normalization, authentication errors and timeouts offline.
Include a successful fixture that emits ordinary tool activity before returning its final answer.
In the opt-in live suite, give both CLIs the bank examples and check their answers against the expected records.
Those records cover printed drawing precision, quantity breaks by part and payment terms spanning pages.
[Example documents](../examples/README.md)
