# Backend adapters: what each backend reads, needs, and promises

<sub>[Docs home](../README.md) · [← JSON Schemas](../schemas/README.md)</sub>

> **In one sentence.** These tables are what every backend declares about itself: its formats, its
> variables and the ceilings it puts on one request.

You want to know which backend can read your file, what key it needs, and what it can put in a
response. This page answers all three from the descriptor each backend ships. A backend is one
parser, such as the local `pymupdf` library or a hosted API. An adapter is the package that wraps
one backend. Its descriptor is the static record in which the backend declares the formats it
reads, the environment variables it needs and where it runs.

The five tables under [Catalog](#catalog) cover what each backend reads, needs, where it runs,
its limits, and what it can put in a response. You need the package installed with `uv sync --all-extras --dev`, and a
key for any hosted backend you want to call. Local backends such as `pymupdf` and `tesseract` need
no key.

## What this is

One command tells you which backends are ready on this machine. Each backend lives in its own
package, and `BUILTIN_ADAPTERS` in `registry.py` is the only registration point for a built-in.
A [provider profile](#provider-profiles) adds a backend from `openreading.yaml` instead. Run
`uv run openreading backends` to check dependencies and credential sources offline.
For an [installed CLI](#installed-cli), this checks whether the executable is available.
Use `uv run openreading backends --check <id>` to check the CLI's sign-in or probe an endpoint.
A configured backend without a free probe reports `configured_unverified`.
After `uv sync --all-extras --dev`, with no keys set, you should see this output.

```
BACKEND                        TYPE               CONFIGURED  MISSING
anthropic-claude               hosted_api         no          ANTHROPIC_API_KEY, ANTHROPIC_MODEL, ANTHROPIC_REASONING_EFFORT, ANTHROPIC_MAX_TOKENS
aws-textract                   hosted_api         no          AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_SESSION_TOKEN, AWS_REGION, OPENREADING_TEXTRACT_S3_BUCKET
azure-document-intelligence    hosted_api         no          AZURE_DOCUMENT_INTELLIGENCE_KEY, AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT
chunkr                         hosted_api         no          CHUNKR_API_KEY
docling                        oss_library        no          DOCLING_SERVE_URL
docling_local                  oss_library        no          DOCLING_LOCAL_ASSETS
dxf                            oss_library        yes         -
google-document-ai             hosted_api         no          GCP_PROJECT_ID, GCP_PROCESSOR_ID
google-gemini                  hosted_api         no          GEMINI_API_KEY
liteparse                      oss_library        yes         LITEPARSE_TESSDATA, LITEPARSE_WORKER_MEMORY_BYTES
llamaparse-agentic             hosted_api         no          LLAMA_CLOUD_API_KEY
llamaparse-agentic-plus        hosted_api         no          LLAMA_CLOUD_API_KEY
llamaparse-cost-effective      hosted_api         no          LLAMA_CLOUD_API_KEY
llamaparse-fast                hosted_api         no          LLAMA_CLOUD_API_KEY
mistral-ocr                    hosted_api         no          MISTRAL_API_KEY
nuextract                      hosted_api         no          NUEXTRACT_API_KEY
open-ocr                       hosted_api         no          OPENOCR_API_KEY
pulse                          hosted_api         no          PULSE_API_KEY
pymupdf                        oss_library        yes         -
qwen-vl                        self_hosted_model  no          QWEN_VL_ENDPOINT
reducto                        hosted_api         no          REDUCTO_API_KEY
tesseract                      oss_library        yes         -
```

The two commands below run against `sample.pdf`, the generated document every guide uses. Build it
first.

```bash
uv run python -c 'from openreading.testing.sample_pdf import build_sample_pdf; open("sample.pdf","wb").write(build_sample_pdf())'
```

Using a backend without its key gives exit code 3, not a crash. `uv run openreading parse sample.pdf
--backend reducto` prints this message.

```
[reducto] missing required credentials/config: REDUCTO_API_KEY. Sign up / configure: https://platform.reducto.ai
```

Every adapter is tested offline against recorded vendor responses and injected faults, and that
offline suite is what the CI badge covers. Real vendor calls run only in a manual, key-gated lane
(`make verify-live`), so nothing here proves a hosted backend answered today. Measure that yourself
with `uv run openreading backends --check <id>`, which probes the vendor.

Every adapter passes a conformance kit before it ships, which checks bbox geometry, channel
honesty, usage shape and determinism. Channel honesty means a channel graded `N`, `D` or `X` in
[the fifth table](#what-each-backend-can-put-in-a-response) behaves that way.

## Local setup

The CLI manual owns local setup recipes. Run `uv run openreading help local-ocr` to select a
backend, then open that backend's chapter for its required assets and a small verification run.
`GET /healthz` only proves that Core answers. It does not prove an OCR engine can read a page.

### DXF Reader

Install `openreading[dxf]` and run `openreading parse drawing.dxf --backend dxf`.
For a DXF-only YAML policy, set `policy.backends` to `[dxf]`. The reader uses the local
`ezdxf` Python library.
Each evidence block identifies its layout and source entities. A dimension carries its plotted
caption, including text overrides and supported font-coded symbols. Unresolved symbols produce
a partial conversion warning. Circle coordinates describe geometry in the drawing.
The optional backend raw payload includes structured entity attributes and the source digest.
To compare revisions, first compare the file digests, then compare the dimension captions as a
multiset within the same layout. That comparison finds added or removed captions. Check
placement and geometry separately. Handles can change when a drawing is saved again.

The local document profile also delegates DXF reads to this provider. Its response identifies
`dxf` in a `delegated_reader` warning. DWG requires a separate reader or a DXF export.
For a visual check alongside the entity data, the installed library can render a layout locally
with `ezdxf draw --backend custom_svg --background WHITE -l Model -o drawing.svg drawing.dxf`.
Font substitutions and unsupported entities can affect the preview. Read the tolerance frame
data for its stored symbols.

## Catalog

A table cell reading none means the descriptor sets no value for that field, which is different
from a value of zero. A required env var has `required: true` in the backend's descriptor (its
`AdapterDescriptor`). Some SDKs use ambient credentials. Installed CLI profiles rely on the program's own authentication.

Source: `src/openreading/adapters/registry.py` (the `BUILTIN_ADAPTERS` mapping) and each
`make_adapter(id).descriptor` (`credentials_spec`, `config_spec`, `type`, `runtime.license`,
`signup_url`). The install extra is the `pyproject.toml` extra of the same name. The one exception
is `aws-textract`, whose extra is named `textract`. `scripts/check_extras_parity.py` holds it in
`EXTRA_NAME_EXCEPTIONS`. Live truth: `uv run
openreading backends` (readiness) and `uv run python -c "from openreading.adapters.registry import
make_adapter; print(make_adapter('reducto').descriptor.to_schema_dict())"` (every field). If a
table and that output disagree, the output is right and the table needs fixing.

### What each backend reads

The table summarizes each backend's declared formats. A format marked `(rasterized)` means the reader
turns each page into an image before reading it. Batch intake offers each selected file to the reader.
A refusal produces a failed item with the reader's reason, such as `unsupported_format`.
An installed CLI can start a billable session for each file, including text and JSON alongside the PDFs.
Use a quoted glob such as `'examples/bank/*.pdf'` to select the intended inputs.

Source: `Capabilities.input_formats` in `src/openreading/types/descriptor.py`, read
through `make_adapter(id).descriptor.capabilities.input_formats`. Live truth: `uv run python -c
"from openreading.adapters.registry import make_adapter, BUILTIN_ADAPTERS; [print(i,
make_adapter(i).descriptor.capabilities.input_formats) for i in BUILTIN_ADAPTERS]"`. If the table
and that output disagree, the output is right and the table needs fixing.

| id | input formats |
|---|---|
| `anthropic-claude` | pdf, png, jpg |
| `aws-textract` | pdf, png, jpg, tiff |
| `azure-document-intelligence` | pdf, png, jpg, tiff, bmp, docx, xlsx, pptx, html |
| `chunkr` | pdf, docx, pptx, xlsx, png, jpg, tiff, webp, html |
| `docling_local` | Configured provider formats in `openreading.adapters.docling_local.formats.INPUT_FORMATS` |
| `dxf` | dxf (ASCII and binary) |
| `docling` | pdf, docx, pptx, xlsx, html, png, jpg |
| `google-document-ai` | pdf, tiff, gif, png, jpg, bmp, webp |
| `google-gemini` | pdf |
| `liteparse` | pdf, png, jpg, jpeg |
| `llamaparse-fast` | pdf, doc, docx, ppt, pptx, xls, xlsx, csv, html, rtf, epub, png, jpg, jpeg, tiff, webp, gif, bmp |
| `llamaparse-cost-effective` | pdf, doc, docx, ppt, pptx, xls, xlsx, csv, html, rtf, epub, png, jpg, jpeg, tiff, webp, gif, bmp |
| `llamaparse-agentic` | pdf, doc, docx, ppt, pptx, xls, xlsx, csv, html, rtf, epub, png, jpg, jpeg, tiff, webp, gif, bmp |
| `llamaparse-agentic-plus` | pdf, doc, docx, ppt, pptx, xls, xlsx, csv, html, rtf, epub, png, jpg, jpeg, tiff, webp, gif, bmp |
| `mistral-ocr` | pdf, docx, pptx, png, jpg, jpeg, avif |
| `nuextract` | pdf, png, jpg, pptx, odt, txt |
| `open-ocr` | pdf, png, jpg, gif, webp, tiff, bmp |
| `<profile>` (`openai-compatible`) | pdf (rasterized), png, jpeg, webp, gif |
| `<profile>` (`local-cli`) | the original file in a format supported by the installed reader |
| `pulse` | pdf, docx, pptx, xlsx, png, jpg |
| `pymupdf` | pdf, xps, epub, mobi, cbz, svg |
| `qwen-vl` | png, jpg, pdf (rasterized) |
| `reducto` | pdf, png, jpg, docx, xlsx, pptx |
| `tesseract` | png, jpg, tiff, bmp, pdf (rasterized) |

### What each backend needs to run

The second table gives each backend's install extra and environment variables. In the env columns,
none means the backend declares no variable of that kind.

| id | type | install extra | required env | optional env |
|---|---|---|---|---|
| `anthropic-claude` | hosted_api | `anthropic-claude` | none | `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `ANTHROPIC_REASONING_EFFORT`, `ANTHROPIC_MAX_TOKENS` |
| `aws-textract` | hosted_api | `textract` | none | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `AWS_REGION` or `AWS_DEFAULT_REGION`, `OPENREADING_TEXTRACT_S3_BUCKET` |
| `azure-document-intelligence` | hosted_api | `azure-document-intelligence` | `AZURE_DOCUMENT_INTELLIGENCE_KEY`, `AZURE_DOCUMENT_INTELLIGENCE_ENDPOINT` | none |
| `chunkr` | hosted_api | `chunkr` | `CHUNKR_API_KEY` | `CHUNKR_BASE_URL` |
| `docling_local` | oss_library | `docling_local` | `DOCLING_LOCAL_ASSETS` | `DOCLING_LOCAL_TESSERACT`, `DOCLING_LOCAL_TESSDATA` |
| `dxf` | oss_library | `dxf` | none | none |
| `docling` | oss_library | `docling` | `DOCLING_SERVE_URL` | none |
| `google-document-ai` | hosted_api | `google-document-ai` | `GCP_PROJECT_ID` or `GOOGLE_CLOUD_PROJECT`, `GCP_PROCESSOR_ID` | `GOOGLE_APPLICATION_CREDENTIALS`, `GCP_LOCATION` |
| `google-gemini` | hosted_api | `google-gemini` | `GEMINI_API_KEY` | `GEMINI_MODEL` |
| `liteparse` | oss_library | `liteparse` | none | `LITEPARSE_TESSDATA`, `LITEPARSE_WORKER_MEMORY_BYTES` |
| `llamaparse-fast` | hosted_api | `llamaparse` | `LLAMA_CLOUD_API_KEY` or `LLAMA_PARSE_API_KEY` | `LLAMA_CLOUD_BASE_URL` |
| `llamaparse-cost-effective` | hosted_api | `llamaparse` | `LLAMA_CLOUD_API_KEY` or `LLAMA_PARSE_API_KEY` | `LLAMA_CLOUD_BASE_URL` |
| `llamaparse-agentic` | hosted_api | `llamaparse` | `LLAMA_CLOUD_API_KEY` or `LLAMA_PARSE_API_KEY` | `LLAMA_CLOUD_BASE_URL` |
| `llamaparse-agentic-plus` | hosted_api | `llamaparse` | `LLAMA_CLOUD_API_KEY` or `LLAMA_PARSE_API_KEY` | `LLAMA_CLOUD_BASE_URL` |
| `mistral-ocr` | hosted_api | `mistral-ocr` | `MISTRAL_API_KEY` | `MISTRAL_OCR_MODEL` |
| `nuextract` | hosted_api | `nuextract` | `NUEXTRACT_API_KEY` or `NUMIND_API_KEY` | `NUEXTRACT_BASE_URL` |
| `open-ocr` | hosted_api | `open-ocr` | `OPENOCR_API_KEY` | `OPENOCR_ENGINE` |
| `<profile>` (`openai-compatible`) | hosted_api with `key_env`, else self_hosted_model | `http`, plus `pymupdf` or `pypdfium2` and Pillow for PDF input | the profile's `key_env`, if set | none |
| `<profile>` (`local-cli`) | framework_loader | installed executable | sign-in managed by CLI | none |
| `pulse` | hosted_api | `pulse` | `PULSE_API_KEY` | none |
| `pymupdf` | oss_library | `pymupdf` | none | none |
| `qwen-vl` | self_hosted_model | `qwen-vl` | `QWEN_VL_ENDPOINT` | `QWEN_VL_API_KEY`, `QWEN_VL_MODEL`, `QWEN_VL_MAX_IMAGES_PER_REQUEST` |
| `reducto` | hosted_api | `reducto` | `REDUCTO_API_KEY` | `REDUCTO_WEBHOOK_SECRET` |
| `tesseract` | oss_library | `tesseract` | none (needs the system `tesseract` binary) | none |

Two rows read `none` under required env and still fail without a key. `anthropic-claude` and
`aws-textract` resolve credentials through their vendor SDK's own chain, so the descriptor marks
those fields optional. Run either with nothing set and the command exits 3 with a message naming
the variable.

### Where each backend runs, its license, and where to sign up

The third table gives facts about the code and the account, which are things this repository can
check. `type` says where the work happens: `oss_library` in this process, `self_hosted_model` on
hardware you run, `hosted_api` on someone else's. The license column quotes each descriptor's
`runtime.license` string as written. In the signup column, none means the backend runs on your own
machine and has nothing to sign up for.

| id | `type` | license | signup |
|---|---|---|---|
| `anthropic-claude` | hosted_api | proprietary | https://console.anthropic.com |
| `aws-textract` | hosted_api | proprietary | https://aws.amazon.com/textract/ |
| `azure-document-intelligence` | hosted_api | proprietary | https://azure.microsoft.com/products/ai-services/ai-document-intelligence |
| `chunkr` | hosted_api | proprietary (AGPL-3.0 self-host available) | https://chunkr.ai |
| `docling_local` | oss_library | MIT | none |
| `dxf` | oss_library | MIT | none |
| `docling` | oss_library | MIT | none |
| `google-document-ai` | hosted_api | proprietary | https://cloud.google.com/document-ai |
| `google-gemini` | hosted_api | proprietary | https://aistudio.google.com/apikey |
| `liteparse` | oss_library | Apache-2.0 | none |
| `llamaparse-fast` | hosted_api | proprietary | https://cloud.llamaindex.ai |
| `llamaparse-cost-effective` | hosted_api | proprietary | https://cloud.llamaindex.ai |
| `llamaparse-agentic` | hosted_api | proprietary | https://cloud.llamaindex.ai |
| `llamaparse-agentic-plus` | hosted_api | proprietary | https://cloud.llamaindex.ai |
| `mistral-ocr` | hosted_api | proprietary | https://console.mistral.ai/api-keys |
| `nuextract` | hosted_api | proprietary (open-weight NuExtract 2.0 [MIT 2B/8B] self-hostable via vLLM, different wire protocol, separate adapter) | https://nuextract.ai |
| `open-ocr` | hosted_api | proprietary | https://open-ocr.com |
| `<profile>` (`openai-compatible`) | hosted_api with `key_env`, else self_hosted_model | none | the origin of `base_url`, with `key_env` only |
| `<profile>` (`local-cli`) | framework_loader | none | existing CLI setup |
| `pulse` | hosted_api | proprietary | https://www.runpulse.com |
| `pymupdf` | oss_library | AGPL-3.0 | none |
| `qwen-vl` | self_hosted_model | Apache-2.0 (Qwen3-VL; Qwen2.5-VL per-size) | none |
| `reducto` | hosted_api | proprietary | https://platform.reducto.ai |
| `tesseract` | oss_library | Apache-2.0 | none |

Source: `AdapterDescriptor.type`, `RuntimeProfile.license` and `signup_url` in
`src/openreading/types/descriptor.py`. Live truth: `uv run python -c "from
openreading.adapters.registry import make_adapter, BUILTIN_ADAPTERS; [print(i,
make_adapter(i).descriptor.to_schema_dict()['runtime'].get('license')) for i in BUILTIN_ADAPTERS]"`.

### What each descriptor no longer claims about your data

There used to be a fourth table here, and a `compliance` block on every descriptor behind it:
twelve fields per backend, 180 claims in all, saying whether each vendor signs a business associate
agreement, trains on customer data, which regions it offers, and how long it retains a document.
The router filtered on them.

Every one was a claim about a company this project does not control, published on a page that
changes without notice, with nothing here able to detect drift and no way for you to tell a fact
verified last week from one copied at import time. Being wrong did not fail loudly: it routed a
document to a backend the operator believed was excluded, and the run succeeded. So the block is
gone, and so is the filter. **Core holds no fact it cannot verify, and a constraint core cannot
check is one it must not appear to enforce.**

What replaces it is your own conclusion, written down: `policy.backends` is the list of backends
this deployment permits, in the order you want them tried, and core honours it exactly. Read each
vendor's own terms, confirm your own executed agreements out of band, and put the survivors in that
list. [Routing and keys](../router/README.md) has the mechanics.

A descriptor still carries `sources`, a list of `{url, accessed, supports}` entries naming the
pages a maintainer read. That is documentation with a date on it rather than a routing input, which
is the only honest form for a fact about someone else:

```bash
uv run python -c "
from openreading.adapters.registry import make_adapter
for s in make_adapter('azure-document-intelligence').descriptor.to_schema_dict()['sources']:
    print(s['accessed'], s['url'], s['supports'])
"
```

### The ceilings on one request

The fourth table gives the limits each backend puts on one request. It used to open with a price:
each descriptor carried `usd_per_page_equiv_low`/`_high` and a `basis`, and this table printed
them for all fifteen backends. Those numbers were a rate card this project had read off vendor
pages and typed into Python, unverifiable from here and silently wrong the day a vendor repriced.
They are gone, along with `usage.cost_usd`, the `cost/doc` leaderboard column and the spending
preflight built on them. Price a run from your own provider invoice,
which carries your tier and your negotiated rate. What core reports is what a backend consumed:
`usage.pages_processed`, `credits`, `input_tokens`, `output_tokens`.

The three limit columns say how much work one request may carry. Max pages per request is the page
count the vendor accepts, quoted from the descriptor as free text. Nothing in the router or the
batch runner reads it, so check it yourself before you send a long document. The batch concurrency
cap is the ceiling that `--jobs` is reduced to for that backend, which the batch guide demonstrates
in
[walkthrough step 2](../batch/README.md#2-a-single-file-a-glob-several-files---jobs-the-size-guard-a-strategy).
Native batch max items is how many documents the vendor's own bulk endpoint accepts in one job.

| id | max pages per request | batch concurrency cap | native batch max items |
|---|---|---|---|
| `anthropic-claude` | 100 (<1M ctx) / 600 (1M ctx) | none | 100000 |
| `aws-textract` | 1 sync / 3000 async | none | none |
| `azure-document-intelligence` | 2000 | none | none |
| `chunkr` | 2000 (soft) | none | none |
| `docling_local` | explicit profile cap | explicit profile cap | none |
| `dxf` | none | none | none |
| `docling` | none | none | none |
| `google-document-ai` | 15 sync / 500 batch | none | none |
| `google-gemini` | 1000 | none | none |
| `liteparse` | none | none | none |
| `llamaparse-fast` | none | none | none |
| `llamaparse-cost-effective` | none | none | none |
| `llamaparse-agentic` | none | none | none |
| `llamaparse-agentic-plus` | none | none | none |
| `mistral-ocr` | none | none | none |
| `nuextract` | none | none | none |
| `open-ocr` | engine-dependent: 200 (tesseract) / 5-20 (vision LLMs) | none | none |
| `<profile>` (`openai-compatible`) | none | none | none |
| `<profile>` (`local-cli`) | none | none | none |
| `pulse` | none | none | none |
| `pymupdf` | unbounded | none | none |
| `qwen-vl` | schema extraction only, 8 images by default (configurable) | none | none |
| `reducto` | unbounded (async) | none | none |
| `tesseract` | none | 4 | none |

Source: `Capabilities.max_pages_per_request` and `BatchSupport` in
`src/openreading/types/descriptor.py`, read through `make_adapter(id).descriptor`. Live truth: `uv
run python -c "from openreading.adapters.registry import make_adapter, BUILTIN_ADAPTERS; [print(i,
make_adapter(i).descriptor.to_schema_dict()['capabilities'].get('max_pages_per_request')) for i in
BUILTIN_ADAPTERS]"`, with `.get('batch')` for the other two columns, because `to_schema_dict()`
drops a field the descriptor leaves unset. If the table and that output disagree, the output is
right and the table needs fixing.

A corpus of two hundred thousand documents averaging twelve pages is 2.4 million pages of work,
and no run of that size belongs in one invocation. A single run holds every response in memory and
has no resume of its own. [Sizing a large run](../batch/README.md#sizing-a-large-run) gives the
ceiling and the shard size.

### What each backend can put in a response

Check that a backend can fill the part of the response you plan to read. A backend that cannot will
omit the field rather than invent one. A channel is one part of a response, such as
`text`, `table_cells` or per-block confidence. Each descriptor grades every channel with one of
three letters. `N` means the backend emits that channel itself. `D` means this project computes it
deterministically from what the backend does emit. `X` means there is no faithful way to produce
it, so the channel is left out. An `X` channel is always missing from the response's
`channel_provenance` map, and only sometimes named in `warnings[]`. `pymupdf` warns about its
missing confidence on every run, while `tesseract` says nothing at all about its missing
`table_cells`. So read this table against `channel_provenance` rather than waiting for a warning
that may never come. [The channel
contract](../derive/README.md#which-signal-to-trust-when-a-channel-is-missing) explains the rules
that grading enforces, C1 to C11.

| id | `text` | `markdown` | `blocks` | `block_bbox` | `block_confidence` | `table_cells` | `typed_fields` |
|---|---|---|---|---|---|---|---|
| `anthropic-claude` | `D` | `N` | `D` | `X` | `X` | `D` | `D` |
| `aws-textract` | `D` | `D` | `N` | `N` | `N` | `N` | `N` |
| `azure-document-intelligence` | `N` | `N` | `N` | `N` | `D` | `N` | `N` |
| `chunkr` | `D` | `N` | `N` | `N` | `N` | `D` | `N` |
| `docling_local` | `D` | `X` | `N` | `N` | `X` | `N` | `X` |
| `dxf` | `D` | `X` | `N` | `X` | `X` | `X` | `X` |
| `docling` | `N` | `N` | `N` | `N` | `X` | `N` | `D` |
| `google-document-ai` | `N` | `D` | `N` | `N` | `N` | `N` | `N` |
| `google-gemini` | `D` | `N` | `D` | `X` | `X` | `D` | `N` |
| `liteparse` | `N` | `N` | `N` | `N` | `X` | `N` | `N` |
| `llamaparse-fast` | `N` | `X` | `X` | `X` | `X` | `X` | `X` |
| `llamaparse-cost-effective` | `N` | `N` | `N` | `X` | `X` | `N` | `X` |
| `llamaparse-agentic` | `N` | `N` | `N` | `X` | `X` | `N` | `X` |
| `llamaparse-agentic-plus` | `N` | `N` | `N` | `X` | `X` | `N` | `X` |
| `mistral-ocr` | `D` | `N` | `N` | `N` | `N` | `D` | `N` |
| `nuextract` | `D` | `N` | `D` | `X` | `X` | `D` | `N` |
| `open-ocr` | `N` | `D` | `X` | `X` | `X` | `X` | `X` |
| `<profile>` (`openai-compatible`) | `D` | `D` | `X` | `X` | `X` | `X` | `D` |
| `<profile>` (`local-cli`) | `D` | `D` | `X` | `X` | `X` | `X` | `D` |
| `pulse` | `D` | `N` | `N` | `N` | `X` | `D` | `D` |
| `pymupdf` | `N` | `D` | `N` | `N` | `X` | `N` | `X` |
| `qwen-vl` | `D` | `D` | `D` | `D` | `X` | `D` | `D` |
| `reducto` | `D` | `N` | `N` | `N` | `D` | `N` | `N` |
| `tesseract` | `N` | `D` | `N` | `N` | `N` | `X` | `X` |

Local Docling table cells come from model-free provider formats. Its raster table-recognition stage remains disabled.
Formats requiring external resources refuse those resources under the local profile, and legacy conversion requires its declared system dependency.

Source: `OutputChannels` in `src/openreading/types/descriptor.py`, read through
`make_adapter(id).descriptor.output.channels`. Live truth: `uv run python -c "from
openreading.adapters.registry import make_adapter, BUILTIN_ADAPTERS; [print(i,
make_adapter(i).descriptor.to_schema_dict()['output']['channels']) for i in BUILTIN_ADAPTERS]"`. If
the table and that output disagree, the output is right and the table needs fixing.

## Hosted Claude Messages API

Choose `anthropic-claude` to send documents directly to the Claude API with your own API key.
This backend bills your API account. The installed `claude` command uses a separate sign-in and may use local tools.
Set `ANTHROPIC_API_KEY` privately before running the example.

```sh
ANTHROPIC_MODEL=claude-fable-5-2 ANTHROPIC_REASONING_EFFORT=xhigh ANTHROPIC_MAX_TOKENS=48000 \
  openreading parse ./sheet.pdf --backend anthropic-claude --schema drawing_observations --deadline 3600
```

The default model is `claude-opus-4-8`. The request's backend version takes precedence over `ANTHROPIC_MODEL`.
Omit `ANTHROPIC_REASONING_EFFORT` to keep the model's default. Choose a level the model accepts from
`low`, `medium`, `high`, `xhigh` and `max`. The default output cap is 8,192 tokens per message.
Adjust `ANTHROPIC_MAX_TOKENS` within the model's limit. A higher cap can raise the cost of each read.

Single reads stream to one final response. The CLI deadline in seconds sets the SDK timeout.
In Python, pass `deadline_ms=3600000` for the same setting. The SDK does not retry a submission.
Both single reads and native batches use the same model, effort, output cap and schema.

[Claude Fable 5.2 rejects forced tool calls](https://platform.claude.com/docs/en/models/fable-5-2/whats-new-fable-5-2).
For models with this restriction, simple closed schemas use
[JSON outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs).
A closed schema sets `additionalProperties: false` on each object.
Open or more complex schemas retain their original tool input schema and request a tool call in the prompt.
Check the response status before using fields. Refusals, missing extractions and truncation return partial results.
The raw response retains the stop reason and token usage when you request it.

## Provider profiles

Run `openreading setup --provider` to choose an installed reader or an OpenAI-compatible endpoint.
A provider profile names the backend and model you want to use for a task.
You can choose a different profile for each read with `--backend`.

### Installed CLI

Choose this route when you already use Codex CLI or Claude Code in your terminal.
OpenReading launches the installed program once per document and passes your instructions and requested fields.
The program decides how to inspect a private working copy with its configured tools, sandbox and permissions.
It can contact a model service and spend credits. Review the [security boundary](../../../SECURITY.md#installed-command-line-readers)
before processing sensitive or untrusted files.

For a single run, use `parse` with `--backend claude --model opus` or `--backend codex --model gpt-5.4`.
These shortcuts build a temporary profile. They require a model and create no entries in `openreading backends`.
If the name belongs to a saved profile, `--model` and `--effort` require the matching tool.
For example, a profile named `claude` must specify `tool: claude-code` for either override.

#### Set up a reader

1. Install the program on the machine running OpenReading and sign in there.
   The executable must be on `PATH`. On Windows, select a native executable because batch shims can invoke a shell.
2. Run `uv run openreading setup --provider`. Choose the CLI, enter a model ID and confirm a profile name.
   The wizard writes the profile to `openreading.yaml` and offers a sign-in check.
3. Select the saved name with `--backend`. For Claude Code, the wizard suggests `claude-code-read`.
   Enter `claude-read` to match the examples below, or substitute your chosen name in every command.
   The separate `anthropic-claude` backend uses a hosted API and its own credentials.

| Program in setup | YAML `tool` | Executable | Example profile | Sign-in check |
|---|---|---|---|---|
| Codex CLI | `codex` | `codex` | `codex-read` | `codex login status` |
| Claude Code CLI | `claude-code` | `claude` | `claude-read` | `claude auth status --json` |

You can also add entries under an existing `providers` mapping. Choose model IDs that your account supports.

```yaml
version: 1
providers:
  codex-read:
    kind: local-cli
    tool: codex
    model: gpt-5.4
  claude-read:
    kind: local-cli
    tool: claude-code
    model: claude-opus-5-5
```

The [complete example](../../../examples/configs/17-installed-cli.yaml) adds a second Claude Code profile named `claude-fable`.
Switch saved profiles with `--backend claude-fable` or use `--backend claude-read --model claude-fable-5-2` for one run.
Use `--backend claude-read --effort high` to change reasoning effort alone or combine it with `--model`.
Only the supplied settings change for this run. The file stays unchanged.
Use a full ID when the version matters. An alias can resolve differently after a program update.

| Optional setting | Effect |
|---|---|
| `reasoning_effort: high` | `parse --effort LEVEL` overrides this setting. Omit both to use the program's default. |
| `timeout_s: 600` | Outside strategies, allows 600 seconds per document. The default is 300 seconds and the range is 1–86400. |
| `allow_http: true` | Makes the profile available to [the HTTP server](../server/README.md#serve-an-installed-cli-profile) when explicitly configured. The default is off. |

A [strategy](../strategies/README.md#recipes) supplies its own deadline. It has 120 seconds per document by default.
For a ten-minute sequential strategy, set `limits: {max_duration_per_doc: 10m}` alongside `providers` and `strategies`.

#### Check and run a profile

With the YAML above in the repository root's `openreading.yaml`, list profiles and check one sign-in.

```bash
uv run openreading backends
uv run openreading backends --check claude-read
```

The offline list checks for an executable. A sign-in check starts the program without sending a document.
Neither check tests model access or document quality. This command starts an actual extraction.

```bash
uv run openreading parse examples/bank/rfq_ardent_letter_quote.pdf --backend claude-read --schema rfq
```

Use an explicit `--config PATH` or export `OPENREADING_CONFIG` when a default chain or strategy selects an installed program.
Discovery alone lets you list the profiles and directly name a reader for a document.
See [routing and keys](../router/README.md#recipes) for the difference between selecting and authorizing a backend.

#### Request the fields you need

OpenReading passes one file per session under a neutral filename. For a PDF page selection,
it copies the selected pages together and includes their original page numbers in the prompt.
A plain parse asks for Markdown in reading order and derives text from that answer.
With Codex or Claude Code, `--extract` asks for the generic fields.
Supply a bank name or schema file with `--schema` to request specific fields directly.
Add instructions with `--extract "Keep each part number with its quantity breaks"` alongside `--schema rfq`.

OpenReading includes field descriptions in the prompt and keeps its criticality labels for validation.
When the schema can be represented by the CLI's output constraint, OpenReading also supplies a nullable field structure.
Codex receives a schema file through `--output-schema`. Claude Code receives JSON through `--json-schema`.
A complex schema or an oversized schema argument can leave the prompt as the only output instruction.
The final check still uses the original schema. Missing values stay absent from `typed_fields`.

The answer contains final values without verified source pages or a history of changes across pages.
Request an array such as `revisions` in a custom schema to preserve several sheet revisions.
A scalar `revision` holds one value. Inspect [the response fields](../schemas/README.md#what-names-the-producer)
to distinguish the requested model from any identity the CLI reported.

#### Use the same profile in Python

From the repository root, pass the configuration path explicitly. This example starts a real Codex read.

```python
import openreading

result = openreading.run(
    "examples/bank/rfq_ardent_letter_quote.pdf",
    backend="codex-read",
    config="examples/configs/17-installed-cli.yaml",
    extraction_schema={"json_schema": openreading.load_schema("rfq")},
)
print(result["backend"]["id"], result["schema_check"]["schema_ref"])
# codex-read bank:rfq@v2
```

Use `extraction_schema={}` to request generic fields. Omit the argument altogether for transcription.
For a folder, see the [batch example](../../../examples/README.md#read-a-mixed-folder-with-an-installed-cli).

#### Troubleshoot an unattended read

| Symptom or error code | What to check |
|---|---|
| Unknown profile | Check the profile name and configuration path. A strategy needs an explicitly selected file. |
| `missing_dependency` or `cli_start_failed` | Check the executable and `PATH` under the account running OpenReading. |
| `auth_rejected` | Check the installed program's sign-in under that account before trying the document again. |
| `permission_denied` | Inspect the CLI's tool permissions and sandbox. The read cannot pause for approval. |
| `model_error` or `rate_limited` | Check model access or wait for the provider's usage limit to reset. |
| `timeout` | For direct reads, adjust `timeout_s` or `--deadline`. For strategies, check `limits.max_duration_per_doc` (default 120 seconds) and budgets on the strategy or nested `steps` blocks. |
| `cli_failed` or `backend_validation` | Check the program version and output format. Check `status.state` for partial extraction results. |

A budget on a step naming a `backend` passes validation but has no effect.
To cap one reader within a sequence, put the budget on a [nested `steps` block](../strategies/README.md#recipes) containing that reader.

The [bundled recipes](local_cli/recipes.yaml) supply command arguments. To register another program,
export `OPENREADING_CLI_RECIPES` with the absolute path to a trusted YAML file. See `python -m pydoc openreading.adapters.local_cli.recipes`
for a complete entry and its input and output contract.

### Model endpoint

The same setup command lets you name an endpoint that speaks the OpenAI chat API.

```yaml
version: 1
providers:
  openrouter-gpt:
    kind: openai-compatible
    base_url: https://openrouter.ai/api/v1
    model: openai/gpt-5.1
    key_env: OPENROUTER_API_KEY
```

For an endpoint with an API key, `key_env` names the variable
that holds the key, and the file never holds the key itself. The key reaches only that profile's
endpoint. Save it with `openreading keys set openrouter-gpt`, which binds it to
`https://openrouter.ai`. An exported key is read only when `OPENREADING_PROVIDER_ORIGINS` lists
that origin, or when the host is loopback. That setting counts only when your shell or service
environment exports it, and a value in `.env` is ignored. `uv run python -m pydoc openreading.credentials`
explains the binding. Parsing returns markdown and text. Extraction returns typed fields. A
model that refuses images fails that one call, and the chain moves on.
`uv run python -m pydoc openreading.config` prints the grammar and the shadow rule.
`uv run python -m pydoc openreading.adapters.openai_compatible.adapter` prints the wire flow.

`openreading backends` checks local configuration without contacting the provider.
`openreading backends --check openrouter-gpt` requests the provider's model list.
A readable list reports `live` even if it omits your model. Only a parse or extraction
exercises the model on a document and can incur vendor charges.

A local vision model can use the same provider profile. For example:

```yaml
version: 1
providers:
  local-vision:
    kind: openai-compatible
    base_url: http://127.0.0.1:11434/v1
    model: qwen3.5:27b
    pdf_dpi: 200
    reasoning_effort: none
    timeout_s: 1800
```

- For extraction from UTF-8 text, supply `text/plain` without page selections. The model receives the original text.
- Set `pdf_renderer: pdfium` to render with `pypdfium2` and Pillow. The default is `pymupdf`.
  Install the selected renderer in the same Python environment as OpenReading.
- `pdf_dpi` accepts integers from 72 through 600 and defaults to 150. Higher DPI produces
  larger images and may help small lettering if the model retains the extra resolution.
- Both operations use the PDF's display rotation. Above 150 DPI, the target resolution is
  reduced only on pages whose raster would exceed 32 million pixels.
  `pdf_render_dpi_reduced` identifies the affected pages and their effective resolution.
  Include backend raw output to see per-page DPI in `backend_raw.payload.pdf_render`.
  A page that exceeds this limit even at 72 DPI returns `render_limit`.
- `reasoning_effort` optionally sends `none`, `minimal`, `low`, `medium`, `high` or `xhigh`
  to the endpoint. Choose a value supported by the specific model and server version.
  Omit the setting to use the server's default.
- `timeout_s` sets how many seconds one chat call may take, from 1 through 86400, default 300.
  A local model extracting a long document can need far more, because the reply arrives only
  when it is complete. An explicit `parse --deadline` replaces this limit for that request.

During extraction, `Source page N` labels refer to one-based page numbers in the original
document. The configured chat adapter omits the label for a single image of page one.
The model can refer to the original page numbers in its reply. With `extraction_schema.citations: true`, a returned non-null field without a
verified source location receives `field_citation_unavailable`.

The built-in `qwen-vl` reader sends the selected images together for document-level
extraction. Its default limit is eight images per call. Set `QWEN_VL_MAX_IMAGES_PER_REQUEST`
to match your endpoint. A selection above the limit fails before rasterization. Use
`pages.ranges` to select an explicit range when a document exceeds the endpoint's capacity.

## Override form

Set `OPENREADING_<SLUG>_<KEY>` and it wins over the vendor's own variable name. `<SLUG>` is the id
in upper case with `-` replaced by `_`, and `<KEY>` is the descriptor's spec key in upper case. For
example, `OPENREADING_REDUCTO_API_KEY` beats `REDUCTO_API_KEY`. Source: `credentials.py`
(`_slug_env`). The precedence rules are in `uv run python -m pydoc openreading.credentials`.

## Not built yet

- Nothing reads `capabilities.max_pages_per_request`. A document over the vendor's ceiling fails
  at the vendor rather than before the call. Reproduce it with
  `grep -rn max_pages_per_request src/openreading/router src/openreading/batch`, which prints
  nothing.
## Maintenance

This section is the bookkeeping a backend owes this page, and it is not the work of building one.
Once the adapter itself works, register it in `BUILTIN_ADAPTERS`. Add one row to each of the five
tables here from its descriptor. Add a block to `.env.example`. Add the extra to `pyproject.toml`.
`scripts/check_extras_parity.py` fails until the extra exists. It also fails until a slug that
differs from its extra name is in `EXTRA_NAME_EXCEPTIONS`. A changed format, env var, license,
limit or channel grade is one cell here. When a "Not built yet" line stops being true,
delete it. The full table of what to update for each kind of change is under *Where a change gets
documented* in [`AGENTS.md`](../../../AGENTS.md).

## See also

- [Docs home](../README.md)
- [`.env.example`](../../../.env.example) lists every var with its signup URL.
- `uv run python -m pydoc openreading.credentials` prints the precedence and the `.env` rules.
- [Routing and keys](../router/README.md#how-it-decides) states the three selection rules.
  `uv run python -m pydoc openreading.router.router` prints them and the law behind them.
- `uv run python -m pydoc openreading.adapters` prints the runbook for adding a backend, and
  [`scripts/new_adapter.py`](../../../scripts/new_adapter.py) scaffolds it.
- [JSON Schemas](../schemas/README.md) describes the response every backend returns.

<sub>[Docs home](../README.md) · [← JSON Schemas](../schemas/README.md)</sub>
