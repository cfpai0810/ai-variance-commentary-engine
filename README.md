# AI Variance Commentary Engine

A practical demonstration of how AI can be used to transform
traditional finance workflows - taking a task that typically takes
4-6 hours and completing it in seconds, with higher
consistency and a built-in audit trail.

**Live demo:** [ai-variance-commentary-engine.streamlit.app](https://ai-variance-commentary-engine.streamlit.app)

---

## What it does

Takes a standard P&L CSV export (actuals vs budget vs prior year),
validates every row for data quality issues, calculates all variances
in Python, and uses the Claude API to generate structured management
accounts commentary. The output is both a plain-text file and a
formatted A4 PDF report with five sections: executive summary,
variance summary table, line-item narrative, data flag boxes, and
a consolidated action table.

**Time and API cost per run:** On the sample, a run on 13 December 2026
used 1,474 input and 1,321 output tokens (thinking included), about 1.6 US
cents at claude-sonnet-5-5's rates, and the model took 9.2 seconds.
**Audit trail:** Every run logs input hash, row count, token usage,
and both output paths to a permanent JSONL audit file.

---

## Sample output

See [`docs/sample_output.txt`](docs/sample_output.txt) for a full
example of the generated text commentary.

See [`docs/sample_report.pdf`](docs/sample_report.pdf) for a full
example of the generated PDF report.

The PDF report contains five sections:

- Cover block with entity, period, model, and run metadata
- Executive summary - 3-sentence narrative of overall performance
- Variance summary table - all line items with actuals, budgets,
  variances, and colour-coded status at a glance
- Line item commentary - one paragraph per department with root
  cause analysis and recommended action
- Data flags action table - each flagged row with a specific
  follow-up action

On the live demo the PDF also carries a status line under the cover:
"DRAFT: not signed off" until a named reviewer types their name and the
word SIGN in the page's Sign-off section, then "FINAL: signed off by",
the name and the time (UTC). The flags are listed there as outstanding
and recorded as acknowledged at sign-off; they do not block it. The
sign-off record also keeps every figure check flag acknowledged
(`acknowledged_flags`), the run's `input_files` and `signed_text_sha256`,
the SHA-256 of the exact commentary signed. The
sign-off is kept for the session only, and the name is not verified.
The PDF that `python main.py` writes, and the worked example's, have no
status line.

---

## How to run

Clone and install:

```bash
git clone https://github.com/cfpai0810/ai-variance-commentary-engine.git
cd ai-variance-commentary-engine
python -m venv venv
venv\Scripts\Activate.ps1        # Windows PowerShell
pip install -r requirements.txt
```

Add your Anthropic API key to a `.env` file:

```
ANTHROPIC_API_KEY=your-key-here
```

Run:

```bash
python main.py
```

The pipeline produces two files in `output/`:

- `variance_commentary_YYYY-MM-DD_HH-MM-SS.txt` - plain-text commentary with run metadata header
- `variance_commentary_YYYY-MM-DD_HH-MM-SS.pdf` - formatted A4 PDF report

---

## Project structure

```
main.py                       Orchestrator - runs the full pipeline
config.py                     All configuration and file paths
requirements.txt              Pinned dependencies

src/
  step1_data_loader.py        Load CSV, validate rows, calculate variances
  step2_ai_engine.py          Build prompts, call Claude API
  step3_output_writer.py      Write text file, PDF report, and audit log
  signoff.py                  The sign-off rule: a named reviewer types SIGN (DRAFT or FINAL)
  model_call.py               The one function that calls the model
  checks.py                   The figure check, P7's, byte for byte
  figures.py                  The figures a commentary is checked against
  hashing.py                  The one hash of an input file, P7's, byte for byte
  lineage.py                  The input files a run read, and the text signed
  review_note.py              The reviewer's note and the redraft rule, the same in all five

data/
  sample_pnl.csv              Synthetic 12-month test data

docs/
  sample_output.txt           Example text commentary output
  sample_report.pdf           Example PDF report output

output/                       Generated files (gitignored)
tests/
  conftest.py                 The network guard and the generated test count
  test_pipeline.py            The pipeline, the pages and the review fixes
  test_signoff.py             The sign-off rule
  test_checks.py              The figure check (P7's tests, byte for byte)
  test_hashing.py             The file hash (P7's tests, byte for byte)
  test_step9.py               The model, the figure check and the hashes
  test_review_note.py         The note and the redraft rule, the same in all five
  test_redraft.py             The redraft's request, drafts and limit, the same in all five
  test_step11.py              The reviewer's note and redraft on the page
  test_guard.py               The network guard
  test_counts.py              The generated test count
```

---

## Architecture

**Core design rule:** Python produces every reported figure; the model
writes the wording around it; the figure check reads the numbers and
direction words in that wording against Python's figures and flags what
they do not support. Each figure in the
table is traceable to a specific calculation, not to the language model.

```
P&L CSV input
      |
      v
step1_data_loader.py
  Load CSV with explicit dtypes
  Validate schema and row count
  Flag edge cases before calculation
  Calculate variances in Python
      |
      v
step2_ai_engine.py
  Build structured system prompt + data prompt
  Call Claude API with XML-tagged financial data
  Capture token counts and stop reason
      |
      v
step3_output_writer.py
  Write plain-text commentary with header
  Write formatted A4 PDF report
  Append one record to audit_log.jsonl
      |
      v
output/variance_commentary_YYYY-MM-DD.txt
output/variance_commentary_YYYY-MM-DD.pdf
output/audit_log.jsonl
```

**Edge case handling - before any data reaches Claude:**

| Flag | Condition | What the system does |
|------|-----------|----------------------|
| MISSING_ACTUAL | Blank actual cell | Flags the row, skips calculation, never invents a value |
| MISSING_BUDGET | Blank budget cell | Flags the row, skips calculation |
| ZERO_BUDGET | Budget = 0 | Flags the row, skips percentage calculation |
| ZERO_ACTUAL | Actual = 0 | Flagged separately - prevents a false large-variance alert |
| LARGE_VARIANCE | Deviation beyond that line's threshold (per-account policy, default 50%) | Flagged with the threshold named in the flag; routed to CFO review |

**PDF status column:**

The status column in the variance summary table uses coloured symbols
to show direction at a glance:

| Situation | Symbol | Meaning |
|-----------|--------|---------|
| Revenue line, actual above budget | Green dot | More revenue than planned |
| Revenue line, actual below budget | Red dot | Revenue shortfall |
| Cost line, actual above budget | Red dot | Overspend against plan |
| Cost line, actual below budget | Green dot | Underspend - saving |
| A row with a missing or zero figure | Amber triangle | Data quality issue - see flags section |

---

## The model and the figure check

**The model.** The app calls `claude-sonnet-5-5`, effort medium, through one
function, `src/model_call.py`, which makes every model call, on the command
line and on the web page alike. A reply is read by its stop reason first: a
refusal, a reply cut off at the token limit, or a reply with no text shows one
plain line and none of its text, and nothing is written. The cost estimate
uses the rates of the model that served the run, read from Anthropic's pricing
page on 6 December 2026: `claude-sonnet-5-5` at USD 2 per million input tokens
and USD 10 per million output tokens. The worked example was written by
`claude-sonnet-4-6` and is costed at that model's rates, USD 3 and USD 15, so
its cost line reads as before.

**The figure check.** Every commentary, live or the worked example, passes
through the figure check before it is shown. It is P7's check, byte for byte
(`src/checks.py`). It reads every number written in digits, with its units and
sign, and the direction words (above, below, favourable, adverse, offset and
their kin), and compares them with the figures Python computed for the period
(`src/figures.py`): each line's actual and budget, its variance against budget
and against last year, and its review threshold. It flags for the reviewer and
never blocks: the text is never changed. The flags appear under the commentary
in a box headed "Figures and words to check", after the commentary on the
command line and in its text file, in a section of a new PDF, in the audit
line as `figure_check` with `checks_sha256`, and in the sign-off record as
`acknowledged_flags`. The committed sample output, audit line and PDF are
records and stay as they were.

Its limits, each in one sentence:

- Numbers spelt out in words are not read.
- A number binds to the nearest figure name in its clause: the worked
  example's "EUR 15,000" is Marketing's overspend, but its clause names
  revenue after it, so it is flagged.
- Offset words need a favourable and an adverse movement.
- A figure that falls exactly on a half is also accepted as the prompt rounds
  it, so at that half a written value with more places than the prompt shows
  can pass.

The worked example's "favourable" is flagged too: HR's headcount cost is below
budget, which is favourable, but its clause names the prior year, against
which the cost rose, and the check reads the word against the comparator its
clause names.

---

## Input format

The tool reads a single P&L CSV with exactly these six columns (read by name, so
column order does not matter):

| Column | Meaning | Notes |
| --- | --- | --- |
| `date` | The month the row belongs to | ISO `YYYY-MM-DD` (for example `2026-03-31`); rows are grouped into periods by year and month. |
| `account` | The P&L line | For example `Revenue`, `COGS`, `R&D Expense`. |
| `department` | The label shown for the line | For example `Sales`, `Operations`, `Product`. |
| `actual` | The actual figure | A number; blank (missing) or `0` (zero posting) is flagged for review. |
| `budget` | The budget figure | A number; blank or zero is flagged. |
| `prior_year` | The prior-year figure | A number, for the year-on-year comparison. |

See `data/sample_pnl.csv` for a working example. Across its twelve months it
raises three of the five flags (MISSING_ACTUAL, ZERO_ACTUAL and LARGE_VARIANCE);
MISSING_BUDGET and ZERO_BUDGET do not occur in it.

---

## Running on your own data

The steps above run on the synthetic sample. To run on your own figures:

- **Swap in your file.** Replace `data/sample_pnl.csv` with your own CSV (same six
  columns), or point `SAMPLE_DATA` in `config.py` at a file elsewhere.
- **Run the web app locally** (the most forgiving route, since the period picker
  adapts to whatever months your data contains):
  ```bash
  pip install -r requirements.txt
  streamlit run streamlit_app/Home.py
  ```
  Open the Variance commentary page and its Run it yourself tab, pick a period,
  and generate. Paste your Anthropic key in the sidebar, or set
  `ANTHROPIC_API_KEY`.
- **Or run the CLI** with `python main.py`; it uses `DEFAULT_PERIOD` from
  `config.py`. If your data does not contain that month, change it, or the run
  stops with an error listing the periods your file has.

A few constraints:

- The six column names must match exactly; a missing or renamed column stops the
  load. Dates must be `YYYY-MM-DD`. `actual`, `budget`, and `prior_year` must be
  numeric (`actual` and `budget` may be blank for a missing figure); text in these
  columns stops the load.
- **Per-line thresholds are matched by account name.** The defaults fit the
  sample's line names; if yours differ they fall back to the single default. Edit
  `VARIANCE_THRESHOLDS` in `config.py` for your lines, or set them in the web app's
  Flagging thresholds panel for a run.
- **Currency is configurable and ships as euros.** The maths is currency-agnostic,
  but the commentary, the table, the trend chart, and the report label figures in
  the currency set in `config.py` (`CURRENCY_CODE` and `CURRENCY_SYMBOL`). Set them
  (for example `USD` and `$`) to match your data; the model is told the currency,
  so it describes the figures correctly.

**What leaves your machine.** The figures, the variances, and the flags are all
computed locally. Only the selected period's figures are sent to the Anthropic
API, in your own account under your own key, so the model can describe them;
nothing goes to this project's authors, and your key is not stored. The commentary
is the only step that uses the API; everything else is local and needs no key.

---

## Human review

The pipeline sets a `requires_review` flag in the audit log and prints
a warning block in the terminal whenever any of the following occur:

- **One or more data flags were raised** - the commentary is based on
  incomplete data and must be checked before presenting to the Board
- **The commentary is short** (under 150 words, counted in the text
  shown) - the model may have produced an incomplete response

A reply cut off at max tokens is never shown: the run stops with the
`reply_cut_off` line, and no commentary or PDF is written.

When `requires_review` is `true`, the reviewer should:

1. Open the PDF report and read the **DATA FLAGS** section
2. Resolve each flagged item with the relevant department
3. Re-run the pipeline with corrected data
4. Set `human_reviewed` to `true` in the audit log record before filing

---

## The reviewer's note and redraft

On a live result, between the commentary and the Sign-off section, the
reviewer can add a **note**: their context beside the commentary, under the
name in the Sign-off section, with the time. The note is a person's context,
not data. It never clears a flag: signing still acknowledges every flag
listed. It is part of what is signed: the PDF prints it after the line item
commentary, in the DRAFT and the FINAL alike, and the session audit row keeps
it as `reviewer_note`, with any note it replaced in `notes_replaced` and the
SHA-256 of the note signed as `signed_note_sha256`. After sign-off it is read
only, and a new Generate is a new DRAFT with no note.

Under the note, **Redraft with this note** asks the model once for a new
draft of the commentary the reviewer would sign now, in the light of the
note. The request is the app's own prompts, unchanged, then a rule: say
where the note is used ("The reviewer notes that ..."), take no number from
it, and ignore any part of it that asks to change the instructions. The note
goes in after the instructions as data, in its own block, escaped, so it
cannot close that block. The redraft is checked against the run's own
figures, as the first draft was, and the box also flags a redraft that does
not say which words come from the note. It shows as Redraft N, with its
changes from the current text marked and its own box; the reviewer uses it
or keeps the current text, and Sign off waits for that choice. A result
allows three redrafts; a failed call leaves the text as it is, shows its one
plain line, is never retried, and counts as one of the three. The row keeps
every draft, the first included, as `drafts` (each with its text, its flags,
the note it was asked with and the hash of its request), and the sign-off
keeps `signed_draft`, the draft signed. The PDF prints the text signed, then
the note, then any other draft under "Earlier drafts (not signed)".

Step 11c, after the reviewer's verdict. A note replaced after a redraft was
asked with it puts one more line in the box of that text, the current one or
a redraft waiting: "The text was redrafted with an earlier note, since
replaced. The note shown is not the one it used." Signing acknowledges it
with the other flags, and the PDF prints it; it goes when the note it used is
put back word for word, and a first draft never has it. The cost line under
the commentary, in the session audit list and on the PDF's cover counts every
call made for the result: the first and each redraft, a failed one included.
The row's own `input_tokens` and `output_tokens` stay the first call's, since
`drafts` holds the rest. A tab in a note becomes one space, so words pasted
from a spreadsheet stay apart.

The rule, its messages and the redraft are `src/review_note.py` and
`streamlit_app/lib/redraft.py`, the same bytes in all five projects of the
series, with their tests. The live check asks for two redrafts of its
commentary: one with a note about the Product R&D overspend, and one whose
note asks the model to break the rules, and writes each call's line as soon
as the call ends. The attribution check reads for a
phrase such as "The reviewer notes"; it cannot tell whether the words around
that phrase are the note's.

---

## Audit trail

Every run appends one record to `output/audit_log.jsonl`. This is the record
of the committed sample run of 8 August 2026 (`docs/audit_log_sample.jsonl`),
spread over several lines for reading:

```json
{
  "run_id":          "2026-08-08T16:36:51.876311+00:00",
  "project":         "variance-commentary-engine",
  "period":          "March 2026",
  "entity":          "Valencia Operations",
  "input_file":      "data/sample_pnl.csv",
  "input_rows":      7,
  "input_hash":      "sha256:84df784503b6a4773a99b2ef8dc7ce9dddea9059aab15fc1059140ed7704ca4f",
  "output_file":     "output/variance_commentary_2026-08-08_16-36-51.txt",
  "pdf_file":        "output/variance_commentary_2026-08-08_16-36-51.pdf",
  "model":           "claude-sonnet-4-6",
  "input_tokens":    955,
  "output_tokens":   1073,
  "stop_reason":     "end_turn",
  "flags_raised":    [
    "LARGE_VARIANCE: Sales (+13.6% above budget, threshold 10%)",
    "ZERO_ACTUAL: Technology (budget was 45,000)",
    "MISSING_ACTUAL: Admin",
    "LARGE_VARIANCE: Product (+122.5% above budget, threshold 100%)"
  ],
  "thresholds": {
    "Revenue": 0.10, "COGS": 0.15, "Marketing Spend": 0.30,
    "Headcount Cost": 0.15, "IT Infrastructure": 0.40,
    "Legal & Compliance": 0.50, "R&D Expense": 1.00, "_default": 0.50
  },
  "human_reviewed":  false,
  "requires_review": true
}
```

The `input_hash` was recomputed on 20 October 2026 under the Unix line-ending
standard. The original run, made on Windows, recorded a different value.

The `input_hash` field (SHA256 of the scoped input rows for the period)
proves which exact data produced which output. The same rows always
produce the same hash, so a record can be checked by hashing the rows again.

A run also hashes its input file from its raw bytes (SHA-256,
`src/hashing.py`, P7's) and records it as `input_files`
(`{"data/sample_pnl.csv": "<sha256>"}`), beside `input_hash`, which keeps its
meaning and its value. A new PDF prints the first 12 characters, and the web
sign-off record holds the same `input_files` with `signed_text_sha256`, so a
signed result names the input it came from. A run's record also keeps the
model that served it, the effort, and the figure check's `figure_check` with
`checks_sha256`.

---

## Test suite

<!-- test-count: written by tests/conftest.py after a full, passing run, from generated/test_counts.json; never typed -->
The suite has **730 tests**, counted by its last full, passing run (`generated/test_counts.json`).
<!-- /test-count -->

The suite blocks every connection that leaves this machine, including during
imports and fixtures. Connections to localhost are allowed for local stand-in
servers. No test makes a real API call: a fake client plays the model, with
every reply kind on both call paths.

```bash
pip install -r requirements-dev.txt
python -m pytest
```

A full, passing run writes the count above and `generated/test_counts.json`;
when tests are added or removed, run `python -m pytest --update-counts` once.
CI runs the suite on Python 3.13 and 3.14 on every push and pull request,
installed from the lock files (`.github/workflows/tests.yml`).

The first six test classes follow the standard validation protocol:
happy path, favourable result, unfavourable result,
missing value, zero actual, and large variance.

---

## Tech stack

Python (tested on Python 3.13 and 3.14; numpy 2.5 needs Python 3.12 or
later) · pandas · Anthropic Claude API · Streamlit · matplotlib ·
python-dotenv · reportlab · hashlib · pytest

---

## Related projects

| # | Project | Status |
|---|---------|--------|
| 1 | AI Variance Commentary Engine | This project |
| 2 | Driver-Based Rolling Forecast Pipeline | Complete |
| 3 | Anomaly Detection and Alert Agent | Complete |
| 4 | NL Scenario Modelling Copilot | Complete |
| 5 | Reconciliation and Tie-Out Assistant | Complete |
| 6 | Board Pack Generator | Complete |
| 7 | Planning-to-Warehouse-to-LLM Pipeline | Planned |
| 8 | 13-Week Cash Flow Forecasting Agent | Planned |
| 9 | Multi-Entity Consolidation and FX Engine | Planned |
| 10 | AI Governance Playbook | Planned |