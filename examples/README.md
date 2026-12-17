# Example documents and configurations

For ready-to-run `openreading.yaml` files, start with the [commented configuration examples](configs/README.md).
They progress from one backend to quality checks, parallel runs, routing, and composed strategies.

You can parse these five documents the moment the clone finishes. Your first run needs no key, no
vendor account, and no documents of your own. A backend is one document parser. Both of the parsers
that run locally with no key read these files. PyMuPDF reads the text layer. Tesseract rasterizes
the page and runs OCR over the pixels. [The tutorial](https://openreading.ai/oss-tutorial) walks the whole tool over them
in seventeen steps, and the root [README](../README.md) gives the short tour. This page says what
they are and where they came from.

| File | Pages | What it is | Text layer |
|---|---|---|---|
| `john_smith_1000_2026_01.pdf` | 1 | a business checking statement, 01/01/2026 – 01/31/2026, 8 transaction rows | yes |
| `john_smith_1000_2026_02.pdf` | 1 | a business checking statement, 02/01/2026 – 02/28/2026, 5 transaction rows | yes |
| `schedule_a_2024.pdf` | 1 | Schedule A (Form 1040) 2024, Itemized Deductions, filled in | yes |
| `1040_2024.pdf` | 2 | Form 1040 (2024), U.S. Individual Income Tax Return, filled in | yes |
| `1040-1988.pdf` | 5 | a scan of a filled Form 1040 (1988) and its schedules | **no** |

Those five split into three groups, and each group teaches something different.

## The two bank statements

Each file is a one-page business checking statement. It carries a bank header, an account block,
a four-line balance summary, and a dated transaction table. The table has withdrawal, deposit
and running-balance columns. That mix is the point. The account block is plain key-value text.
The summary puts each label above its value, which a naive left-to-right reader scrambles. The
transaction table is the part backends most often disagree about.

### Where they came from

Both files are synthetic, generated with ReportLab for backend testing. The account holder, the
account number, the balances and every transaction amount are invented. "John Smith" at "100 Main
Street" holds account `*1000`. Neither the person nor the account exists. The text around those
numbers is not all invented. The bank header carries a real street address in Kerrville, Texas.
The transaction rows name real companies such as DoorDash, ADP and United Rentals. None of
that is anyone's account data. You can send these files to a hosted backend, paste their output
into an issue, or build a regression fixture from them.

They are a parser fixture, not an accounting fixture. The two months do not chain. February ends
at `$10,596.78`, which is where January begins, so the pair reads as one statement out of order.
Nothing in OpenReading depends on the balances being consistent. The backends are compared on
whether they read the digits off the page, not on whether the digits add up.

### Why a PDF with a text layer

These files carry real text rather than a scanned image. That difference is what makes the pair
worth comparing. PyMuPDF lifts the characters the generator put in the file and gets them right.
Tesseract renders the page to a 150-DPI bitmap and reads it back with OCR. That is the same work
it would do on a photograph of a statement. The two paths disagree in a small, legible way. On
the January statement, Tesseract turns `Account Holder:` into `; Account Hotder-`. That one line
is the whole case for comparing backends.

Reading the same page with Tesseract shows it on the fourth line of the text channel:

```bash
uv run openreading parse examples/john_smith_1000_2026_01.pdf --backend tesseract 2>/dev/null \
  | jq -r '.document.text' | sed -n '4p'
```
```text
; Account Hotder-
```

For a page with no text layer at all, use `1040-1988.pdf` below, or build the two-page raster
fixture the signal probe uses:

```bash
uv run python -c 'from openreading.testing.sample_pdf import build_scanned_pdf; open("scanned.pdf","wb").write(build_scanned_pdf())'
```

Both of its pages are gray raster with no characters behind them. `uv run openreading parse
scanned.pdf --backend tesseract` therefore succeeds with zero blocks on each page. That is what
the fixture is for. It exists to trigger the `scanned_pages_detected` signal, not to hold
readable content.

## The two 2024 tax forms

`schedule_a_2024.pdf` and `1040_2024.pdf` are official IRS forms for tax year 2024, downloaded
from irs.gov and filled in. They are born-digital, meaning software wrote the characters into the
file, so PyMuPDF reads them exactly. The entered values were flattened into the page, so the
files carry no interactive form fields for a backend to read as fields.

They are here because a tax form is laid out as a dense grid rather than as paragraphs. PyMuPDF
returns the Schedule A body as a single `table` block and the whole 1040 as six of them, where a
statement comes back as ordinary text blocks. That difference is what makes the pair useful for
testing the `table_cells` channel and the `table_shape_mismatch` finding that `compare` raises
when one backend finds a grid and another does not.

| File | Pages | Characters PyMuPDF reads | Blocks | Block types |
|---|---|---|---|---|
| `schedule_a_2024.pdf` | 1 | 4204 | 2 | 1 table, 1 text |
| `1040_2024.pdf` | 2 | 8857 | 6 | 6 tables |

Every entered value is invented. The taxpayer is "Priya Rai" at a downtown Chicago office
address, and both forms print each social security number as a row of `X` characters rather than
digits. The dollar amounts do not reconcile between the two forms, because these are a parser
fixture rather than an accounting one. The blank forms are United States government works and
carry no copyright.

## The 1988 scan

`1040-1988.pdf` is five pages of scanned paper: a filled Form 1040 for tax year 1988 and the
schedules attached to it. Each page is one 2560x3300 image and nothing else. **It has no text
layer at all**, which is what makes it the most useful document in this folder.

```bash
uv run openreading parse examples/1040-1988.pdf --backend pymupdf \
  | jq -r '.status.state, (.document.text | length)'
```
```text
succeeded
8
```

Eight characters across five pages, and every block has `"type": "image"`. The run succeeded,
because PyMuPDF read the text layer correctly and there is no text layer. That gap between
`succeeded` and useful is the whole argument for a strategy, and
[The tutorial](https://openreading.ai/oss-tutorial) builds one around this file. Tesseract returns about 19,000
characters from the same document in roughly twenty seconds.

The entered values are synthetic and deliberately impossible. Both social security numbers begin
with a letter, which no real one does, and the ZIP code does not belong to the state beside it.
The scan therefore exercises OCR against handwriting-era print without carrying anyone's tax data.
It is also the slowest document here, so a command that OCRs it takes seconds rather than
milliseconds.

## The schema bank examples

The schema bank supplies named sets of fields that OpenReading can request from a reader.
The `bank/` folder contains example documents and expected records, including records for the January statement above. An expected record is the answer key a test checks
the schema against. `tests/test_schema_bank.py` validates each record against its bank schema
offline, so a schema that rejects its own proof document fails `make verify`.
The [installed CLI live tests](../tests/test_local_cli_live.py) exercise the examples with an explicitly chosen model.
Run `openreading schema list` to see the bank.

| File | Pages | What it is | Proves |
|---|---|---|---|
| `bank/rfq_ardent_letter_quote.pdf` | 1 | a manufacturing request for quotation with line items and quantity breaks | `rfq` |
| `bank/drawing_mounting_bracket_asme.pdf` | 1 | an engineering drawing with an ASME-style title block | `drawing_title_block@v4` |
| `bank/cta_pellucid_short.pdf` | 4 | a short clinical trial agreement with numbered clauses | `clinical_trial_agreement` |
| `bank/drawing_guide_rail.pdf` | 1 | an individual sheet with alternate part numbers and a two-line finish specification | `drawing_title_block@v4` |
| `bank/drawing_display_stand.pdf` | 1 | a base and two posts with a dimension chain across the base | `drawing_title_block@v4` |
| `bank/drawing_cable_guide.pdf` | 1 | a sleeve with a bore, exposed projection and referenced drawing | `drawing_title_block@v4` |
| `bank/rfq_drawing_reference.pdf` | 1 | a product identified by drawing number in the description | `rfq@v2` |
| `john_smith_1000_2026_01.pdf` | 1 | the January statement above, read with a hand-written record for each schema | `bank_statement`, `generic` |

All eight documents are synthetic. The first three
come from the OpenReading lab's document generator, version 0.2.0, with seed 20261116 and the
cases `rfq_letter_0000`, `dwg_asme_0000` and `cta_short_0000`. Their expected records sit
beside the documents as `bank/<name>.expected.json`. The bracket drawing and agreement use the
generator's original expected records.

The January statement did not come from that generator, so its two records are written by hand:
`bank/john_smith_1000_2026_01.bank_statement.expected.json` and
`bank/john_smith_1000_2026_01.generic.expected.json`. The first confirms the statement carries
every property the `bank_statement` schema requires.

The RFQ letter specifies noon in Boise (UTC-06:00) for its June 11, 2025 deadline.
Its expected record expresses the same instant in UTC as `2025-06-11T18:00:00Z`.

The [drawing-only request](bank/rfq_drawing_reference.pdf) gives the count and drawing reference in its description.
Its [record](bank/rfq_drawing_reference.expected.json) carries `quantities: [30]` and `drawing_ref: CG-021`.
The `rfq@v2` schema accepts a part number, a drawing reference or both for each line.

### Drawing title blocks

`--schema drawing_title_block` selects v4. Use `--schema drawing_title_block@v4` to pin the same version across readers.
The schema requires the drawing number and revision. You can inspect the fields offline.

```bash
uv run openreading schema show drawing_title_block@v4
```

Use `drawing_observations@v1` to inventory individual callouts by view on one sheet.
The [cable guide observations](bank/drawing_cable_guide.observations.expected.json) show
why 20.0 appears twice. The assembled height and the sleeve length have different targets.
Keep these observations separate from the overall dimensions used to select stock.

Request one drawing per extraction. The [cable guide](bank/drawing_cable_guide.pdf) matches the RFQ above.
Its [record](bank/drawing_cable_guide.expected.json) shows a sleeve with an 8.0 mm bore and 16.0 mm outside diameter.
The 20.0 mm sleeve has a 14.0 mm exposed projection. Check `scope` before using either measurement.
The sleeve reference belongs in `referenced_drawings`. The internal-use label belongs in `document_markings`.

Check `material_status` and `finish_status` for shared, part-specific, unstated or unreadable specifications.
A status leaves the original critical-field check intact. A missing finish can still require review.

The [display stand drawing](bank/drawing_display_stand.pdf) shows a base and two posts per assembly.
Its [expected record](bank/drawing_display_stand.expected.json) shows the part, dimension, texture and requirement arrays.
Look for `bank:drawing_title_block@v4` in `schema_check.schema_ref` and read the arrays under `typed_fields`.

- Match each `dimensions.value` row's `part_id` to an `id` in `parts.value` within this response.
  Detail A has a derived length of `4.750` inches from `.250 + 4.000 + .500`.
  Check the printed spans against `components` and verify the arithmetic in `expression` before using the result.
  Detail B has a printed length of `2.500` inches with a tolerance of `±.010`.
- `surface_finishes.value` separates the general texture of `125` from `63` on the post's top face.
  The coating stays in `finish.value`. A sheet with no coating specification can trigger a missing finish warning.
- `general_requirements.value` contains the instruction to remove burrs. `special_requirements.value` records the material certificate requirement.

The [guide rail drawing](bank/drawing_guide_rail.pdf) contains one PDF page marked sheet 2 of 3.
Its [expected record](bank/drawing_guide_rail.expected.json) keeps revision `"0"` separate from sheet size `"B"`.
It separates `buyer_part` from the drawing number and lists the two alternate identifiers in `aliases`.
The finish spans two lines, and the second numbered note continues on the next line.

Read the printed limits under `typed_fields.general_tolerances.value.fractional` and
`typed_fields.general_tolerances.value.straightness`. The schema leaves the application of those rules to the caller.

## Running them

Parse one document with one backend:

```bash
uv run openreading parse examples/john_smith_1000_2026_01.pdf --backend pymupdf > pymupdf.json
```

The PyMuPDF command can print one or two notices on stderr, a `fitz`
deprecation warning and a suggestion to use `pymupdf_layout`. Both are PyMuPDF's advice rather
than errors, and neither reaches the JSON. The command above sends stdout to a file, so those
notices are all you see. Confirm the run with `jq -r .status.state pymupdf.json`, which prints
`succeeded`.

Parse all five documents as a batch. Quote the glob so OpenReading expands it:

```bash
uv run openreading parse 'examples/*.pdf' --backend pymupdf > batch.json
```

Inside `batch.json`, `summary` records `"total": 5, "succeeded": 5, "failed": 0`.
The glob excludes this README and the YAML examples. Passing `examples/` instead recursively
includes those supporting files, and unsupported formats become failed items in a partial batch.

## Read a mixed folder with an installed CLI

Read a quote and a drawing from the same folder without choosing a document type.
From the repository root, copy only the source PDFs into a fresh folder to exclude the answer keys from the inputs.

```bash
work="$(mktemp -d)"
mkdir -p "$work/inbox/drawings"
cp examples/bank/rfq_ardent_letter_quote.pdf "$work/inbox/quote.pdf"
cp examples/bank/drawing_mounting_bracket_asme.pdf "$work/inbox/drawings/bracket.pdf"
echo "$work"
```

Sign in to the installed program and choose a model your account can use.
Each file starts a separate session that can send content to the provider and incur charges.
Run one of these commands in the same shell. Neither needs a YAML file.
Both request high reasoning effort for the folder. Omit `--effort high` to keep the program's default.

```bash
uv run openreading parse "$work/inbox" \
  --backend claude --model claude-opus-5-5 --effort high \
  --extract --save-dir "$work/results" > "$work/batch.json"
```

```bash
uv run openreading parse "$work/inbox" \
  --backend codex --model gpt-5.4 --effort high \
  --extract --save-dir "$work/results" > "$work/batch.json"
```

Watch the terminal for the active filename and an elapsed time update every ten seconds.
Each completed response appears under `$work/results` while the batch report waits for both files.
Use `--progress` to keep live updates when redirecting stderr or `--no-progress` to hide routine messages.

Inspect the report before consuming any fields. A batch can exit 0 and save a partial response.
Check both the item state and the response state for each file.

```bash
jq '.summary, (.items[] | {
  file: .source.relpath,
  item_state: .state,
  response_state: .response.status.state,
  schema: .response.schema_check.schema_ref,
  error: (.error // .response.status.error)
})' "$work/batch.json"
```

An item marked `succeeded` has a saved response even when `response_state` is `partial`.
With two responses, the files are `results/quote.pdf.json` and `results/drawings/bracket.pdf.json`.
Check the extracted values against the quote before using them.

```bash
jq '.typed_fields' "$work/results/quote.pdf.json"
```

Both extractions use `bank:generic@v1`. To transcribe instead, drop `--extract` and read `.document.markdown` in each response.
For your own files, replace `"$work/inbox"` with a quoted folder path or a pattern such as `'examples/bank/*.pdf'`.
Keep results outside the input folder. The [batch guide](../src/openreading/batch/README.md) explains per-file failures and the default limit of 200 inputs.

For detailed line items, this separate read uses the [saved Codex profile](configs/17-installed-cli.yaml).
`--schema rfq` selects the fields and `--extract` adds instructions. The expected part numbers are `55335-053` and `69669-025`.

```bash
uv run openreading parse examples/bank/rfq_ardent_letter_quote.pdf \
  --config examples/configs/17-installed-cli.yaml --backend codex-read \
  --schema rfq --extract "Keep each quantity with its part number" > quote.json
jq '.typed_fields.line_items.value[] | {part_number, quantities}' quote.json
```

Your own test documents belong in `samples/` at the clone root, which is gitignored for that
purpose. `scripts/batch_demo.sh` reads that folder by default, and a path argument such as
`scripts/batch_demo.sh path/to/docs` points it at another one. Either way it parses the whole
folder with both local backends and compares the two runs. The JSON lands in a hidden `.runs/`
folder inside whichever folder it read, so a second run never re-ingests the first. This
`examples/` directory holds only files that ship with the repository.
