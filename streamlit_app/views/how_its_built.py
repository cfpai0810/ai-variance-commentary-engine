# =============================================================================
# pages/how_its_built.py: "How it's built" (trust story, then technical depth)
# =============================================================================
# Two audiences on one page. Part 1 is for a finance leader: why an AI-assisted
# variance tool can be trusted (the separated layers, the flag-for-review model,
# the deterministic core, the audit trail). Part 2 is for a technical evaluator:
# the pipeline, the AI boundary, the shared builders, the safety properties, and
# the test coverage. Prose, not a README dump. Matches Project 4's page structure
# so the two read as a family, but every specific is Project 1's real design, and
# the governance model is flag-for-review, not confirm-before-run.
# =============================================================================

import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from streamlit_app.lib.theme import header_html, inject_css
from streamlit_app.lib.governance_flow import governance_flow_html
from streamlit_app.lib.governance_lifecycle import governance_lifecycle_html
from streamlit_app.lib.pipeline_flow import pipeline_flow_html
from config import EFFORT, MODEL, MODEL_RATES_USD_PER_MTOK

st.markdown(inject_css(), unsafe_allow_html=True)

st.markdown(header_html(
    "How it's built",
    "Why the numbers can be trusted, then the pipeline, the AI boundary and "
    "the tests."),
    unsafe_allow_html=True)
st.write(
    "This tool was built on one idea: an AI system that touches financial numbers "
    "has to earn trust before it earns time. The sections below explain how that "
    "idea shapes the design, first for a finance reader and then in technical "
    "detail.")

# ── Part 1: the trust story (finance reader) ─────────────────────────────────
st.markdown("---")
st.markdown("#### Why you can trust the numbers")

st.write(
    "Python produces every reported figure, and the language model writes the "
    "wording around it. That is the whole idea. A language model is good at "
    "reading figures and describing them in clear prose. It is not a "
    "calculator, and it is not asked to be one. Every variance you see is "
    "computed by deterministic Python, the same way a spreadsheet would "
    "compute it, and the same input always produces the same output.")

st.markdown("**The work happens in separated layers.**")
st.markdown(governance_flow_html(), unsafe_allow_html=True)
st.write(
    "You pick a period; Python scopes the data to that month, computes every "
    "variance, and checks each line against its review threshold; the model reads "
    "the computed figures and writes the commentary; and Python decides whether "
    "the run needs a human to review it. Python produces every reported figure; "
    "the model writes the wording around it; the figure check reads the numbers "
    "and direction words in that wording against those figures and flags what "
    "they do not support, under a box headed Figures and words to check.")

st.markdown("**Anything the data cannot support is flagged, not explained away.**")
st.write(
    "When a line has a missing actual, a zero posting, or a variance beyond its "
    "review threshold, the tool does not ask the model to invent a confident "
    "story about it. It records the flag, leaves a missing or zero line's "
    "variance uncomputed, and marks the run for review. It is better to say "
    '"this needs a human" than to '
    "narrate around a number that is missing or suspect.")

st.markdown("**Every run leaves a record.**")
st.write(
    "Each run is written to an audit record with a fingerprint (a SHA-256 hash) "
    "of the exact input data it used, the flags raised, the review status, the "
    "threshold policy, and the token usage. The hash is the lineage: it proves "
    "which figures produced this commentary, so a run can always be traced and "
    "reproduced. This is what a finance function needs before it will rely on a "
    "tool, assisted by AI or not. The record also keeps the model that served "
    "the run, the SHA-256 of the input file and the figure check's flags, and a "
    "sign-off keeps every flag acknowledged and the SHA-256 of the exact "
    "commentary signed.")

st.markdown("**The reviewer's note and redraft.**")
st.write(
    "Before signing, the reviewer can add a note: their context beside the "
    "commentary, with their name and the time. The note is a person's context, "
    "not data. It never clears a flag, it is printed in the PDF and kept with "
    "the sign-off, and it is read only once the result is signed. The reviewer "
    "can then ask the model for a redraft in the light of the note, up to three "
    "times a result. The note reaches the model as data, in its own block after "
    "the instructions, and the model is told to say where it uses the note, to "
    "take no number from it and to ignore any part of it that asks to change "
    "the rules. The redraft is checked against the same figures as the first "
    "draft, and the box also flags a redraft that does not say which words come "
    "from the note. The reviewer sees the redraft with its changes marked and "
    "uses it or keeps the current text before signing; every draft stays on "
    "record, and the PDF lists the drafts not signed. If the note is replaced "
    "after a redraft was asked with it, that text carries one more flag, saying "
    "it was redrafted with an earlier note, until the note is put back word for "
    "word. The cost line counts every call made for the result, each redraft's "
    "included, a failed one too.")

st.info(
    "In one line: the model reads the figures and writes the commentary; Python "
    "computes every variance and flags what needs a human; you review what is "
    "flagged, then sign off. The intelligence is at the edges, and the numbers "
    "in the middle are deterministic and checkable.")

st.markdown("#### The governance lifecycle")
st.markdown(governance_lifecycle_html(), unsafe_allow_html=True)
st.write(
    "In a production deployment, review is the start of the record, not "
    "the end. Once a reviewer approves the commentary, the approved version "
    "becomes the immutable record: it is what everyone reads afterwards, "
    "and it cannot be edited. A later change is issued as a new, "
    "separately approved version, and the original approved commentary still "
    "stands unchanged. This live demo stops at a typed sign-off kept for "
    "the session; it does not store or lock anything, so no data is "
    "retained. The lifecycle diagram above shows the full model this design "
    "is built towards.")

# ── Part 2: the technical detail (engineer / evaluator) ──────────────────────
st.markdown("---")
st.markdown("#### The technical detail")

st.write(
    "The system is a small, layered pipeline. Each stage has one responsibility, "
    "and the boundary between the model and the deterministic code is deliberate "
    "and strict.")

st.markdown("**The pipeline.**")
st.markdown(pipeline_flow_html(), unsafe_allow_html=True)
st.write(
    "Each stage has one job. The loader reads the profit-and-loss data and scopes "
    "it to the chosen period. The validator checks every line for the five "
    "conditions that raise a flag and applies the per-line review thresholds. The "
    "variance calculator computes actual-versus-budget and year-on-year figures, "
    "and leaves a line with a missing or zero figure uncomputed on purpose. The "
    "output layer writes the "
    "commentary, the PDF, the data-lineage hash, and the audit record.")

st.markdown("**The AI boundary is the important design choice.**")
st.write(
    "The language model appears in exactly one stage: it is handed the computed "
    "figures and the flags, and asked only to write the commentary. Python "
    "produces every reported figure; the model writes the wording around it; "
    "the figure check reads the numbers in that wording against Python's "
    "figures. Everything numeric, the variances, the flags, the "
    "thresholds, the hash, is deterministic Python. This is what makes the "
    "output reproducible and testable, and the model is not asked to "
    "calculate: Python produces every figure in the table.")

st.markdown("**The model and the figure check.**")
_RATE_IN, _RATE_OUT = MODEL_RATES_USD_PER_MTOK[MODEL]
st.write(
    "The commentary comes from {model}, run at effort {effort}, through one "
    "function that makes every model call. A reply is read by its stop reason "
    "first: a refusal, a reply cut off at the token limit, or a reply with no "
    "text shows one plain line and none of its text. A live run is costed at "
    "the rates of the model that served it: for {model}, USD {rin:g} per "
    "million input tokens and USD {rout:g} per million output tokens, read "
    "from Anthropic's pricing page on 6 December 2026. The worked example was "
    "written by an earlier model and keeps that model's rates.".format(
        model=MODEL, effort=EFFORT, rin=_RATE_IN, rout=_RATE_OUT))
st.write(
    "Every commentary, live or the worked example, passes through the figure "
    "check before it is shown. It is P7's check, byte for byte. It reads each "
    "number written in digits, with its units and sign, and the direction "
    "words (above, below, favourable, adverse, offset and their kin), and "
    "compares them with the figures Python computed for the period: each "
    "line's actual and budget, its variance against budget and against last "
    "year, and its review threshold. It flags for the reviewer and never "
    "blocks: the text is never changed. The flags show in the Figures and "
    "words to check box under the commentary, after the commentary on the "
    "command line and in its text file, in the PDF, in the audit record and "
    "in the sign-off.")
st.markdown("Its limits:")
for _limit in (
        "Numbers spelt out in words are not read.",
        'A number binds to the nearest figure name in its clause: the worked '
        'example\'s "EUR 15,000" is Marketing\'s overspend, but its clause '
        'names revenue after it, so it is flagged.',
        "Offset words need a favourable and an adverse movement.",
        "A figure that falls exactly on a half is also accepted as the prompt "
        "rounds it, so at that half a written value with more places than the "
        "prompt shows can pass."):
    st.markdown("- " + _limit)
st.write(
    'The worked example\'s "favourable" is flagged too: HR\'s headcount cost '
    "is below budget, which is favourable, but its clause names the prior "
    "year, against which the cost rose, and the check reads the word against "
    "the comparator its clause names.")

st.markdown("**The input hashes.**")
st.write(
    "Every run hashes its input file, data/sample_pnl.csv, from its raw "
    "bytes (SHA-256). The audit record keeps it in full as input_files, "
    "beside the older hash of the period's rows, and a new PDF prints its "
    "first 12 characters. The sign-off record holds the same input hash and "
    "the SHA-256 of the exact commentary signed, so a signed result names the "
    "input it came from.")

st.markdown("**One implementation, reused everywhere.**")
st.write(
    "The figures on the screen, in the PDF, in the trend chart, and in the audit "
    "come from the same functions. The PDF is built by one builder that the "
    "command-line tool writes to a file and the web serves as a download; the "
    "trend chart is one builder drawn on the screen and embedded in the report, "
    "and it asks the same validator the table does which months to flag; the data "
    "hash is one function used by both the command-line tool and the web page; "
    "and the review decision is one function shared by both. There is no second "
    "implementation to drift out of sync, so the figures on the screen, in the "
    "report, and in the record cannot disagree.")

st.markdown("**Safety properties that are enforced, not hoped for.**")
st.write(
    "A line with a missing or zero figure carries no computed variance "
    "anywhere: the table, the PDF, "
    "and the chart all show it as flagged rather than inventing a number for it. "
    "The commentary is stripped of stray typographic dashes by a normaliser "
    "before it is written, so the output style is guaranteed rather than left to "
    "the model. The threshold policy used for a run is recorded in the audit, so "
    "the flags are always explained by the policy that produced them. And the "
    "worked example is held to the real pipeline by tests: its commentary must "
    "match the captured run verbatim, its flags and its hash must equal what the "
    "pipeline produces for the same data, and its rows with a missing or zero "
    "figure must carry no variance. Each of these is covered by a test that fails if the property is "
    "broken.")

st.markdown("**Tested to a level a finance tool should be.**")
st.write(
    "The suite covers the flag logic and its five conditions, the per-line "
    "thresholds, the period scoping, the variance calculations, the review "
    "decision, the cost estimate, the shared builders, and the fabrication guards "
    "on the worked example. The web layer reuses the same tested pipeline "
    "unchanged; the pages orchestrate and render, they never recompute. Reports "
    "and charts are generated in memory for download rather than written to a "
    "shared file, so nothing one visitor does can affect another. Every reply "
    "kind the model can give is tested on both call paths with a fake client, "
    "and no test reaches the network. CI runs the suite on Python 3.13 and "
    "3.14 on every push.")

st.markdown("**Built for a public, keyless demo.**")
st.write(
    "Everything here runs on a synthetic sample entity, so there is no "
    "confidential data anywhere in the app or its history. The worked example "
    "needs no API key, so the reasoning and the output are visible even without "
    "running a live analysis.")

st.divider()
st.caption(
    "The sample data is synthetic and the figures are illustrative. The "
    "architecture, the governance model, and the test coverage are real.")
