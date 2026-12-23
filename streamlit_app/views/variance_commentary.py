# =============================================================================
# pages/variance_commentary.py - the variance commentary tool
# =============================================================================
#   load_pnl -> filter_to_period -> validate_and_flag -> calculate_variances
#   -> build_prompt -> call_claude(client=per-session)
#
# The page orchestrates and renders only; it never recomputes a variance. All
# heavy logic is the existing, tested pipeline (src/step1..step3). The API is
# called ONLY when Generate is clicked, never on a passive rerun: the result is
# stored in session state and rendered from there.
#
# Two tabs, one renderer: "View a worked example" (a saved real March run, no
# key), first and open on arrival, and "Run it yourself" (live, needs a key).
# Both call _render_result, so the example looks exactly like a live run. The
# live result then ends with the Reviewer's note section (src/review_note.py,
# Step 11) and the Sign-off section (the rule in src/signoff.py, after Project
# 6), which carries its DRAFT or FINAL PDF.
#
# Step 11, the redraft: under the note, "Redraft with this note" asks the
# model once for a new draft of the commentary the reviewer would sign now
# (lib/redraft.py). The redraft shows with its changes and its own box; the
# reviewer uses it or keeps the current text before signing. Every draft of
# the result, the first included, is kept on its session audit row.
# =============================================================================

import hashlib
import json
import sys
import time
from pathlib import Path

import streamlit as st
import pandas as pd
import html as _html
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from streamlit_app.lib.theme import (
    inject_css, header_html, status_chip_html,
    DARK_BLUE, MID_BLUE, LIGHT_BLUE, RULE, NEAR_WHITE,
    AMBER, AMBER_BG, FLAG_RED, MUTED, BODY_DARK,
)
from streamlit_app.lib.key_gate import render_key_gate
from streamlit_app.lib.errors import friendly_message, model_failure_message
from streamlit_app.lib.policy import build_policy_from_ui, policy_note
from streamlit_app.lib.example_variance import load_example
from streamlit_app.lib.cost import estimate_cost, format_cost
from streamlit_app.lib.figure_box import figure_box_html
from streamlit_app.lib.note_box import note_html
from streamlit_app.lib import redraft

from config import (
    SAMPLE_DATA, DEFAULT_ENTITY, DEFAULT_PERIOD, EFFORT, MODEL,
    VARIANCE_THRESHOLDS, LARGE_VARIANCE_THRESHOLD,
)
from src.step1_data_loader import (
    load_pnl, filter_to_period, available_periods,
    validate_and_flag, calculate_variances,
)
from src.step2_ai_engine import build_prompt, call_claude
from src.step3_output_writer import (          # reuse tested helpers, never recompute
    _normalise_dashes, get_status, compute_requires_review,
    hash_input, build_pdf_bytes, parse_sections, extract_label, run_input_files,
)
from src import figures, lineage
from src.trend_chart import build_trend_chart   # shared 12-month trend builder
from src.signoff import (
    FINAL, SCOPE_NOTE, STALE_CAPTION, WORD_HELP, WORD_LABEL,
    SignOff, pdf_status_line, sign_off,
)
from src.review_note import (
    CHOOSE_FIRST, NOTE_HEADING, NOTE_LIMIT, NOTE_MEANS, NOTE_SIGNED_REFUSAL,
    add_note, diff_html,
)
from matplotlib import pyplot as plt

st.markdown(inject_css(), unsafe_allow_html=True)

# ── Header ────────────────────────────────────────────────────────────────────
st.markdown(header_html(
    "Variance commentary",
    "Generate the management-accounts commentary for a period. Python "
    "computes every variance; the model writes the narrative; you review it."),
    unsafe_allow_html=True)

# ── Key gate (sidebar): returns a per-session client or None ──────────────────
client = render_key_gate()


@st.cache_data(show_spinner="Loading the sample P&L...")
def _load_full():
    """Load the full 12-month sample once and cache it, to build the picker.
    filter_to_period() copies before scoping, so this cached frame is never
    mutated."""
    return load_pnl(SAMPLE_DATA)


# The worked example's fixed note (Step 10a): its commentary was written from
# a prompt that gave no variance for a flagged row, which the prompt gives
# now. The model's name comes from the stored record.
EXAMPLE_NOTE = ("Recorded with {} on its first run, from a prompt that did not "
                "yet give the variance of a flagged row, so the commentary says "
                "it was not provided.")


@st.cache_data(show_spinner=False)
def _example():
    """The keyless worked example (deterministic; no API). Cached per session.
    Step 9: with the figure check's flags on its commentary and the input
    file's SHA-256, as a live run has them."""
    example = load_example()
    example["figure_flags"] = figures.check(
        example["commentary"], figures.example_figures(example))
    example["input_files"] = run_input_files()
    example["note"] = EXAMPLE_NOTE.format(example["model"])
    return example


try:
    full_df = _load_full()
except Exception as exc:
    st.error("Could not load the sample P&L. " + friendly_message(exc))
    st.stop()

labels = [label for _, label in available_periods(full_df)]
default_idx = labels.index(DEFAULT_PERIOD) if DEFAULT_PERIOD in labels else 0

# ── Session state (vc_ namespace, to avoid cross-page collisions) ─────────────
if "vc_result" not in st.session_state:
    st.session_state.vc_result = None      # last live result
if "vc_audit" not in st.session_state:
    st.session_state.vc_audit = []         # session-only lineage record (no file)


# =============================================================================
# Presentation helpers (no variance is computed here)
# =============================================================================
def _fmt_int(x):
    """Whole-unit figure with thousand separators, or a plain hyphen if absent."""
    return "-" if pd.isna(x) else "{:,.0f}".format(x)


def _css_colour(c):
    """step3's get_status returns a reportlab Color (built for the PDF). Convert
    it to a CSS hex so the same status colour renders in the browser. This keeps
    one source of truth for status: we reuse get_status and only re-express its
    colour for the web."""
    return "#{:02x}{:02x}{:02x}".format(
        int(round(c.red * 255)), int(round(c.green * 255)),
        int(round(c.blue * 255)))


def _variance_table_html(df, flags):
    """Render the tested calculate_variances output as an HTML table. Computes
    nothing. The Status column's glyph AND colour come from step3's revenue-aware
    get_status (its reportlab colour re-expressed as CSS), so screen and PDF read
    from the same status function. A row flagged for a missing or zero figure has
    no computed variance, so its variance cells are blank and the amber Status
    marker (plus an amber row tint) flags the row; the reason is in the Flags
    raised list above. A LARGE_VARIANCE row is calculated (Step 10a)."""
    head = ("Account", "Department", "Actual", "Budget", "Variance",
            "Variance %", "Prior-year %", "Status")
    num_cols = {"Actual", "Budget", "Variance", "Variance %", "Prior-year %"}

    body = []
    for _, r in df.iterrows():
        flagged = pd.isna(r["variance_abs"])
        symbol, colour, _bg = get_status(
            r["account"], None if flagged else r["variance_abs"])
        variance = "" if flagged else "{:+,.0f}".format(r["variance_abs"])
        var_pct = "" if flagged else "{:+.1%}".format(r["variance_pct"])
        py = "" if pd.isna(r["prior_year_pct"]) else "{:+.1%}".format(
            r["prior_year_pct"])
        cells = {
            "Account": r["account"], "Department": r["department"],
            "Actual": _fmt_int(r["actual"]), "Budget": _fmt_int(r["budget"]),
            "Variance": variance, "Variance %": var_pct, "Prior-year %": py,
        }
        # Highlight the whole flagged row in amber so it reads as flagged at a
        # glance. Inline background overrides the zebra stripe.
        bg = "background:{};".format(AMBER_BG) if flagged else ""
        tds = []
        for col in head[:-1]:
            align = "right" if col in num_cols else "left"
            tds.append("<td style='{}text-align:{}'>{}</td>".format(
                bg, align, _html.escape(str(cells[col]))))
        tds.append(
            "<td style='{}text-align:center;color:{};font-weight:700;"
            "font-size:1.15rem'>{}</td>".format(bg, _css_colour(colour), symbol))
        body.append("<tr>" + "".join(tds) + "</tr>")

    ths = "".join("<th style='text-align:{}'>{}</th>".format(
        "right" if h in num_cols else "left", h) for h in head)
    return (
        "<style>"
        ".vc-wrap{{overflow-x:auto;}}"
        ".vc-table{{border-collapse:collapse;width:100%;font-size:0.84rem;"
        "font-variant-numeric:tabular-nums;}}"
        ".vc-table th{{background:{blue};color:#fff;padding:7px 9px;"
        "font-weight:600;white-space:nowrap;}}"
        ".vc-table td{{padding:6px 9px;border-bottom:1px solid {rule};"
        "white-space:nowrap;}}"
        ".vc-table tbody tr:nth-child(even) td{{background:{stripe};}}"
        "</style>"
        "<div class='vc-wrap'><table class='vc-table'>"
        "<thead><tr>{ths}</tr></thead><tbody>{body}</tbody></table></div>"
    ).format(blue=DARK_BLUE, rule=RULE, stripe=NEAR_WHITE,
             ths=ths, body="".join(body))


def _flag_chip_html(flag_text):
    """One flag rendered as a coloured chip. Amber for LARGE_VARIANCE (a computed
    variance past its threshold), red for a data-quality flag (missing/zero) - the
    same severity mapping the PDF's flag boxes use."""
    cls = "vc-flag-amber" if "LARGE_VARIANCE" in flag_text else "vc-flag-red"
    return "<div class='vc-flag {}'>▲ {}</div>".format(
        cls, _html.escape(flag_text))


def _commentary_html(commentary, df):
    """Re-present the model's commentary as structured, scannable HTML: an
    executive-summary callout, one card per line item (bold Department | Account
    label, a status dot straight from get_status so it matches the table, the
    prose, and any flag lifted into a coloured chip), then the data flags.

    It only RE-PRESENTS the model's text - it never rewrites a word. The split
    into sections and line items reuses step3's parse_sections and extract_label,
    the exact same parsing the PDF uses, so screen and report stay in step. All
    model text is HTML-escaped."""
    sections = parse_sections(commentary)

    # Status dot per account, from the same revenue-aware get_status the variance
    # table reads - so a line's dot on screen matches its dot in the table.
    status_map = {}
    for _, r in df.iterrows():
        sym, col, _bg = get_status(
            r["account"],
            None if pd.isna(r["variance_abs"]) else r["variance_abs"])
        status_map[str(r["account"])] = (sym, _css_colour(col))

    parts = []

    exec_txt = sections["executive_summary"].strip()
    if exec_txt:
        parts.append(
            "<div class='vc-comm-exec'>"
            "<div class='vc-comm-kicker'>Executive summary</div>"
            "<p>{}</p></div>".format(_html.escape(exec_txt)))

    line_items = sections["line_items"].strip()
    if line_items:
        parts.append(
            "<div class='vc-comm-kicker vc-comm-h'>Line-item commentary</div>")
        for line in [l.strip() for l in line_items.split("\n") if l.strip()]:
            if line.startswith("---") or line.startswith("##") or line == "--":
                continue
            label, body = extract_label(line)
            if label is None:
                parts.append(
                    "<p class='vc-comm-plain'>{}</p>".format(_html.escape(line)))
                continue
            # extract_label already strips the model's matched outer brackets, so
            # the heading reads cleanly and the account resolves for the status-dot
            # lookup below. The pipe separator is intended and stays.
            account = label.split(" | ")[-1].strip()
            sym, col = status_map.get(account, ("", MUTED))
            # Separate the prose from any [FLAG:...] marker(s) in the body.
            fi = body.find("[FLAG:")
            prose = (body if fi == -1 else body[:fi]).strip()
            chip = ""
            if fi != -1:
                flag_txt = body[fi:].strip()
                if flag_txt.startswith("[FLAG:"):
                    flag_txt = flag_txt[len("[FLAG:"):]
                flag_txt = flag_txt.rstrip("]").strip()
                chip = _flag_chip_html(flag_txt)
            dot = ("<span class='vc-dot' style='color:{}'>{}</span>".format(col, sym)
                   if sym else "")
            parts.append(
                "<div class='vc-comm-card'>"
                "<div class='vc-comm-label'>{dot}{label}</div>"
                "<p class='vc-comm-body'>{prose}</p>{chip}</div>".format(
                    dot=dot, label=_html.escape(label),
                    prose=_html.escape(prose), chip=chip))

    data_flags = sections["data_flags"].strip()
    if data_flags:
        # Only a line that names a flag type becomes a coloured chip. A clean
        # month's "No data quality issues identified." names none, so it renders
        # as plain text - not a stray red alert chip.
        FLAG_TYPES = ("LARGE_VARIANCE", "ZERO_ACTUAL", "MISSING_ACTUAL",
                      "ZERO_BUDGET", "MISSING_BUDGET")
        chips, plains = [], []
        for raw in data_flags.split("\n"):
            s = raw.strip().lstrip("-").strip()
            if not s:
                continue
            if any(t in s for t in FLAG_TYPES):
                chips.append(_flag_chip_html(s))
            else:
                plains.append(s)
        if chips or plains:
            parts.append(
                "<div class='vc-comm-kicker vc-comm-h'>Data flags</div>")
            for p in plains:
                parts.append(
                    "<p class='vc-comm-plain'>{}</p>".format(_html.escape(p)))
            parts.extend(chips)

    style = (
        "<style>"
        ".vc-comm{{font-size:0.92rem;line-height:1.5;color:{body};}}"
        ".vc-comm p{{margin:0;}}"
        ".vc-comm-kicker{{font-size:0.72rem;letter-spacing:0.06em;"
        "text-transform:uppercase;font-weight:700;color:{mid};margin-bottom:6px;}}"
        ".vc-comm-h{{margin-top:20px;padding-bottom:5px;"
        "border-bottom:1px solid {rule};}}"
        ".vc-comm-exec{{background:{light};border-left:4px solid {dark};"
        "border-radius:6px;padding:12px 15px;margin-bottom:4px;}}"
        ".vc-comm-card{{border:1px solid {rule};border-radius:8px;"
        "padding:11px 15px;margin:11px 0;background:#fff;}}"
        ".vc-comm-label{{font-weight:700;color:{dark};font-size:0.95rem;"
        "margin-bottom:5px;}}"
        ".vc-dot{{margin-right:8px;font-size:1.05rem;vertical-align:-1px;}}"
        ".vc-comm-body{{color:{body};}}"
        ".vc-comm-plain{{margin:9px 0;color:{body};}}"
        ".vc-flag{{border-radius:6px;padding:8px 12px;margin:9px 0 0;"
        "font-size:0.82rem;line-height:1.45;border:1px solid transparent;}}"
        ".vc-flag-amber{{background:{amberbg};color:{amber};border-color:#E8C88A;}}"
        ".vc-flag-red{{background:#FFF0F0;color:{red};border-color:#FFCCCC;}}"
        ".vc-comm-h + .vc-flag{{margin-top:9px;}}"
        "</style>"
    ).format(body=BODY_DARK, mid=MID_BLUE, rule=RULE, light=LIGHT_BLUE,
             dark=DARK_BLUE, amberbg=AMBER_BG, amber=AMBER, red=FLAG_RED)

    return style + "<div class='vc-comm'>" + "".join(parts) + "</div>"


def _render_result(res, key_prefix, download=True):
    """Render one result dict (live OR example) with the shared surfaces, so the
    two paths look identical: period/entity, policy note, review panel, variance
    table, commentary, and a PDF download. Pure rendering; no API call. The live
    result passes download=False: its PDF sits in the Sign-off section, as the
    DRAFT or the FINAL PDF.

    Order: what happened (review status, then the figures) before what it means
    (the commentary), so a reviewer can check the words against the numbers."""
    st.subheader("{} - {}".format(res["period"], res["entity"]))
    st.caption(policy_note(res["policy"]))

    # 1. Review panel (shared decision from step3; no recompute). The
    # short-output rule reads the commentary's words (Step 9g)
    required, reasons = compute_requires_review(
        res["flags"], res["stop_reason"], res["commentary"])
    st.markdown("#### Review status")
    if required:
        st.warning("Human review required before this commentary is used.")
        for reason in reasons:
            st.markdown("- " + reason)
        if res["flags"]:
            st.markdown("**Flags raised:**")
            for f in res["flags"]:
                st.markdown("- " + f)
    else:
        st.caption("No review flags for this period.")

    # 2. Variance table (revenue-aware status straight from step3)
    st.markdown("#### Variance table")
    st.markdown(_variance_table_html(res["df"], res["flags"]),
                unsafe_allow_html=True)
    st.caption(
        "The Status dot shows favourability: green favourable, red adverse, "
        "amber for a flagged line with no computed variance. Every figure is "
        "computed in Python.")

    # 2b. 12-month trend (full-year context; not the single period above). The
    # selector picks the line, defaulting to Revenue. Changing it re-draws the
    # chart deterministically; it does not call the API.
    st.markdown("#### 12-month trend")
    _accounts = list(VARIANCE_THRESHOLDS.keys())
    _account = st.selectbox(
        "Line", _accounts,
        index=_accounts.index("Revenue") if "Revenue" in _accounts else 0,
        key="vc_trend_" + key_prefix)
    _fig = build_trend_chart(full_df, _account)
    st.pyplot(_fig)
    plt.close(_fig)

    # 3. Commentary - re-presented as structured cards (never reworded). Same
    # parse_sections/extract_label the PDF uses, so the two surfaces stay in step.
    st.markdown("#### Commentary")
    st.markdown(_commentary_html(res["commentary"], res["df"]),
                unsafe_allow_html=True)
    # The worked example's fixed note, under its commentary (Step 10a)
    if res.get("note"):
        st.caption(res["note"])
    # The figure check's flags, under the model's text (Step 9b)
    st.markdown(figure_box_html(res["figure_flags"]), unsafe_allow_html=True)
    st.caption(format_cost(res["input_tokens"], res["output_tokens"],
                           model=res["model"]))

    # 4. PDF download (the worked example's; the live one is in Sign-off)
    if download:
        _pdf_download(res, "Download PDF", "vc_pdf_" + key_prefix)


def _pdf_download(res, label, key, status_line=None, note=None, earlier=None):
    """The PDF download for one result, built from it (no fresh API call, no
    file written). status_line is the live result's sign-off status, printed
    near the top, note its reviewer's note and earlier its drafts not signed
    (Step 11); the worked example passes none and prints as it always has."""
    try:
        pdf_bytes = build_pdf_bytes(
            res["commentary"], res["df"], res["flags"],
            res["input_tokens"], res["output_tokens"],
            res["period"], res["entity"], res["generated_at"],
            policy_note_text=policy_note(res["policy"]),
            df_12mo=full_df, status_line=status_line, model=res["model"],
            figure_flags=res["figure_flags"], input_files=res["input_files"],
            note=note, earlier=earlier)
        st.download_button(
            label, data=pdf_bytes,
            file_name="variance_commentary_{}.pdf".format(
                res["period"].replace(" ", "_")),
            mime="application/pdf", key=key)
    except Exception as exc:
        st.caption("The PDF is unavailable this session: " + friendly_message(exc))


# =============================================================================
# Sign-off (after Project 6: the rule and its messages live in src/signoff.py)
# =============================================================================
# The section belongs to one result: the live result it was drawn for (its
# fingerprint). A sign-off stands only for that result. A new Generate is a new
# result, so a new DRAFT with no note: the name stays filled in, and SIGN is
# typed again.
_SIGNOFF_FOR_KEY = "vc_signoff_for"     # the result the section is for
_SIGNED_KEY = "vc_signed_off"           # the SignOff that stands for it
_REVIEWER_KEY = "vc_reviewer"
_SIGN_KEY = "vc_sign"
_REFUSAL_KEY = "vc_signoff_refusal"     # the last refusal, shown once
# The reviewer's note (Step 11), the same result's
_NOTE_KEY = "vc_note"                   # the Note that stands for it
_NOTE_TEXT_KEY = "vc_note_text"         # the note being written
_NOTE_REFUSAL_KEY = "vc_note_refusal"   # the last refusal, shown once
# Its drafts (Step 11): every draft of the result, the first included, as
# lib/redraft.py builds them
_DRAFTS_KEY = "vc_drafts"
_REDRAFT_FAILED_KEY = "vc_redraft_failed"    # the last redraft's failure code, shown once
_REDRAFT_REFUSED_KEY = "vc_redraft_refused"  # why a press was refused, shown once


def _fingerprint(res):
    """The live result as its PDF prints it, as one hash: the run (its time and
    the hash of its input rows), the period, the review thresholds, the flags,
    the commentary and the token counts. Generate is the only way to change
    any of them, and each Generate is a new run with its own time."""
    printed = {name: res[name] for name in (
        "generated_at", "input_hash", "period", "entity", "policy", "flags",
        "commentary", "input_tokens", "output_tokens", "stop_reason")}
    text = json.dumps(printed, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _stale(res, period, policy):
    """The period or the review thresholds on screen no longer match the ones
    the result was made from: Generate has not been pressed since they changed.
    The key is not an input of the result, so a new key on its own changes
    nothing here; only a new Generate does."""
    return period != res["period"] or policy != res["policy"]


def _links(res, note):
    """What the sign-off record links (Steps 9 and 11): every figure check
    flag the reviewer saw, as acknowledged_flags (with the attribution flag
    of a redraft used, and the earlier-note flag, Step 11c); the run's input
    files; the SHA-256 of the exact
    commentary signed; and the SHA-256 of the note that stands, or None.
    res is the result as shown (_shown)."""
    return lineage.signoff_links(
        flags=figures.flag_records(res["figure_flags"]),
        input_files_used=res["input_files"], signed_text=res["commentary"],
        note_text=None if note is None else note.text)


def _audit_row(run):
    """This run's session audit row, found by its time and input hash."""
    for record in st.session_state.vc_audit:
        if (record["generated_at"], record["input_hash"]) == run:
            return record
    return None


def _draft_for(res):
    """A new result is a new DRAFT with no note and one draft, the run's
    (Steps 6 and 11). The name stays filled in; SIGN and the note are
    written again. Run before the result is drawn, so the boxes can be set.
    The fingerprint is the run's first draft: using a redraft does not make
    a new result."""
    fingerprint = _fingerprint(res)
    if st.session_state.get(_SIGNOFF_FOR_KEY) != fingerprint:
        signed = st.session_state.pop(_SIGNED_KEY, None)
        if signed is not None:
            st.session_state[_REVIEWER_KEY] = signed.name
        st.session_state[_SIGN_KEY] = ""
        st.session_state.pop(_NOTE_KEY, None)
        st.session_state[_NOTE_TEXT_KEY] = ""
        st.session_state[_DRAFTS_KEY] = [redraft.first_draft(
            res["commentary"], figures.flag_records(res["figure_flags"]),
            system=res["system_prompt"], user=res["user_prompt"],
            model_asked=MODEL, model_served=res["model"],
            input_tokens=res["input_tokens"], output_tokens=res["output_tokens"],
            seconds=res.get("seconds"))]
        st.session_state[_SIGNOFF_FOR_KEY] = fingerprint


def _shown(res):
    """The live result as shown, printed and signed: with the current
    draft's commentary and flags (the first draft's, until a redraft is
    used). Step 11c: the flags add the earlier-note flag when the note the
    text was redrafted with has been replaced, and the tokens are every
    call's, each redraft attempt's added to the run's, failures included."""
    drafts = st.session_state[_DRAFTS_KEY]
    entry = redraft.current(drafts)
    more_in, more_out = redraft.redraft_tokens(drafts)
    return dict(res, commentary=entry["text"],
                figure_flags=redraft.flags_shown(entry, st.session_state.get(_NOTE_KEY)),
                input_tokens=res["input_tokens"] + more_in,
                output_tokens=res["output_tokens"] + more_out)


def _keep_drafts(run):
    """The result's drafts on its session audit row, as they stand."""
    record = _audit_row(run)
    if record is not None:
        record["drafts"] = redraft.records(st.session_state[_DRAFTS_KEY])


def _redraft(res, note, client):
    """One redraft of the current commentary with the note (Step 11),
    never retried: checked with the run's own figures, as the first draft
    was. The text, the flags and what is signed do not change until the
    reviewer uses it. A failure is kept with its code, and counts toward
    MAX_REDRAFTS. Returns the failure code, or None."""
    drafts = st.session_state[_DRAFTS_KEY]
    parent = redraft.current(drafts)["text"]
    system, user, result, seconds = redraft.ask(
        client, res["system_prompt"], res["user_prompt"], parent, note)
    if result.ok:
        text = _normalise_dashes(result.text)
        flags = figures.check(text, figures.build(res["df"], res["policy"],
                                                  period=res["period"]))
        entry = redraft.redraft_entry(
            drafts, parent_text=parent, note=note, system=system, user=user,
            result=result, seconds=seconds, text=text,
            figure_check=figures.flag_records(flags))
    else:
        entry = redraft.redraft_entry(
            drafts, parent_text=parent, note=note, system=system, user=user,
            result=result, seconds=seconds)
    drafts.append(entry)
    _keep_drafts((res["generated_at"], res["input_hash"]))
    return None if result.ok else result.code


def _press_redraft(res, stale, client):
    """Redraft with this note (on_click). It runs before the page is drawn,
    as Sign off does, so the boxes below it keep what was typed in them. The
    rule decides first: a press on a refused button is refused, and nothing
    is sent. Then one call, never retried."""
    drafts = st.session_state[_DRAFTS_KEY]
    note = st.session_state.get(_NOTE_KEY)
    why = redraft.refusal(signed=_SIGNED_KEY in st.session_state, note=note,
                          drafts=drafts, stale=stale)
    if why is None and redraft.waiting(drafts) is not None:
        why = CHOOSE_FIRST
    if why is None and client is None:
        why = NO_KEY_FOR_REDRAFT
    if why is not None:
        st.session_state[_REDRAFT_REFUSED_KEY] = why
        return
    with st.spinner("Asking the model for a redraft..."):
        st.session_state[_REDRAFT_FAILED_KEY] = _redraft(res, note, client)


def _choose(run, n, use):
    """Use the redraft, or Keep the current text (on_click). The choice is
    never undone; a further redraft can be asked for, up to the limit."""
    redraft.choose(st.session_state[_DRAFTS_KEY], n, use)
    _keep_drafts(run)


def _add_note(run):
    """The Add note button (on_click). The rule in src/review_note.py decides;
    the page keeps the note and puts it on this run's session audit row. A
    note added again replaces the one before, which the row keeps in
    notes_replaced. The flags, the box and what signing acknowledges do not
    change."""
    note, refusal = add_note(
        st.session_state.get(_REVIEWER_KEY), st.session_state.get(_NOTE_TEXT_KEY),
        already_signed=_SIGNED_KEY in st.session_state)
    if refusal:
        st.session_state[_NOTE_REFUSAL_KEY] = refusal
        return
    replaced = st.session_state.get(_NOTE_KEY)
    st.session_state[_NOTE_KEY] = note
    record = _audit_row(run)
    if record is not None:
        kept = record.setdefault("notes_replaced", [])
        if replaced is not None:
            kept.append(replaced.record())
        record["reviewer_note"] = note.record()


def _sign_off(run, flags, res):
    """The Sign off button (on_click, as in Project 6). The rule decides; the
    page keeps the sign-off and adds it to this run's session audit row, with
    the flags shown at sign-off, the links (_links), the note that stands,
    the drafts and the draft signed (Step 11). A redraft waiting for the
    reviewer's choice is chosen first."""
    if redraft.waiting(st.session_state[_DRAFTS_KEY]) is not None:
        st.session_state[_REFUSAL_KEY] = CHOOSE_FIRST
        return
    signed, refusal = sign_off(
        st.session_state.get(_REVIEWER_KEY), st.session_state.get(_SIGN_KEY),
        already_signed=_SIGNED_KEY in st.session_state)
    if refusal:
        st.session_state[_REFUSAL_KEY] = refusal
        return
    st.session_state[_SIGNED_KEY] = signed
    note = st.session_state.get(_NOTE_KEY)
    drafts = st.session_state[_DRAFTS_KEY]
    record = _audit_row(run)
    if record is not None:
        record.update(signed.record(flags))
        record.update(_links(_shown(res), note))
        record["reviewer_note"] = None if note is None else note.record()
        record.setdefault("notes_replaced", [])
        record["drafts"] = redraft.records(drafts)
        record["signed_draft"] = redraft.current(drafts)["n"]


# What signing means, under the heading (Step 9b: signing acknowledges the
# figure check's flags, listed in the box)
SIGNING_MEANS = (
    "Signing says you have read the result against the figures above. The "
    "figures come from Python. The figure check flags numbers and direction "
    "words in the model's wording that the figures do not support; it never "
    "blocks, and signing acknowledges every flag listed below.")


def _render_note(res, stale=False, client=None):
    """The Reviewer's note section for the live result (Step 11), between the
    commentary with its box and the Sign-off section: what a note is, the
    note that stands, then the box to write one, Add note, and Redraft with
    this note, with the redraft waiting for the reviewer's choice under it.
    The name is the Sign-off section's. After sign-off the note is read
    only."""
    _draft_for(res)
    note = st.session_state.get(_NOTE_KEY)
    signed = _SIGNED_KEY in st.session_state
    refusal = st.session_state.pop(_NOTE_REFUSAL_KEY, None)
    failed = st.session_state.pop(_REDRAFT_FAILED_KEY, None)
    refused = st.session_state.pop(_REDRAFT_REFUSED_KEY, None)
    drafts = st.session_state[_DRAFTS_KEY]

    st.markdown("#### " + NOTE_HEADING)
    st.markdown(NOTE_MEANS)
    if note is not None:
        st.markdown(note_html(note), unsafe_allow_html=True)
    if not signed:
        st.text_area("Note", key=_NOTE_TEXT_KEY, max_chars=NOTE_LIMIT,
                     help="Added under the reviewer name in the Sign-off section "
                          "below. Adding a note again replaces it.")
    st.button("Add note", key="vc_add_note", on_click=_add_note,
              args=((res["generated_at"], res["input_hash"]),), disabled=signed)
    # The redraft (Step 11): offered while no redraft waits for a choice
    if redraft.waiting(drafts) is None:
        why = redraft.refusal(signed=signed, note=note, drafts=drafts, stale=stale)
        if why is None and client is None:
            why = NO_KEY_FOR_REDRAFT
        st.button(redraft.BUTTON, key="vc_redraft", disabled=why is not None,
                  on_click=_press_redraft, args=(res, stale, client))
        if why is not None and why != NOTE_SIGNED_REFUSAL:
            st.caption(why)
    if signed:
        st.caption(NOTE_SIGNED_REFUSAL)
    for line in (refusal, refused):
        if line:
            st.warning(line)
    if failed:
        st.warning(model_failure_message(failed))
    _render_waiting(res)


# Under Redraft with this note, with no key in the sidebar (Step 11)
NO_KEY_FOR_REDRAFT = "Paste your API key in the sidebar to ask for a redraft."
DIFF_CAPTION = ("The changes from the current text: removed words are struck "
                "through, added words are underlined.")


def _render_waiting(res):
    """The redraft waiting for the reviewer's choice, as Redraft N (its
    attempt): its text, its changes from the current text, its own box, and
    Use the redraft or Keep the current text."""
    drafts = st.session_state[_DRAFTS_KEY]
    entry = redraft.waiting(drafts)
    if entry is None:
        return
    run = (res["generated_at"], res["input_hash"])
    st.markdown("#### Redraft {}".format(entry["n"] - 1))
    st.markdown(_commentary_html(entry["text"], res["df"]), unsafe_allow_html=True)
    st.caption(DIFF_CAPTION)
    st.markdown("<div class='sc-redraft-diff'>{}</div>".format(
        diff_html(redraft.current(drafts)["text"], entry["text"]).replace("$", "&#36;")),
        unsafe_allow_html=True)
    # Its own flags, with the earlier-note flag once its note is replaced (Step 11c)
    note = st.session_state.get(_NOTE_KEY)
    st.markdown(figure_box_html(redraft.flags_shown(entry, note)), unsafe_allow_html=True)
    use, keep = st.columns(2)
    use.button(redraft.USE, key="vc_use_redraft", type="primary", on_click=_choose,
               args=(run, entry["n"], True))
    keep.button(redraft.KEEP, key="vc_keep_text", on_click=_choose,
                args=(run, entry["n"], False))


def _render_signoff(res, stale):
    """The Sign-off section for the live result: DRAFT with the boxes, the
    button and the DRAFT PDF, or FINAL, read only, with the FINAL PDF. Both
    PDFs carry the current commentary, the note that stands and the drafts
    not signed (Step 11). While a redraft waits for the reviewer's choice,
    Sign off is disabled with CHOOSE_FIRST."""
    _draft_for(res)
    signed = st.session_state.get(_SIGNED_KEY)
    note = st.session_state.get(_NOTE_KEY)
    refusal = st.session_state.pop(_REFUSAL_KEY, None)
    drafts = st.session_state[_DRAFTS_KEY]
    waiting = redraft.waiting(drafts) is not None
    earlier = redraft.earlier(drafts, redraft.current(drafts)["n"])
    shown = _shown(res)

    st.markdown("#### Sign-off")
    st.markdown(SIGNING_MEANS)

    if signed is not None:
        st.markdown("{}&nbsp; {}".format(
            status_chip_html("final"), _html.escape(signed.line)),
            unsafe_allow_html=True)
        if refusal:
            st.warning(refusal)
        _pdf_download(shown, "Download the FINAL PDF", "vc_pdf_live",
                      pdf_status_line(signed), note, earlier)
        st.caption(SCOPE_NOTE)
        return

    st.markdown(status_chip_html("draft"), unsafe_allow_html=True)
    flags = list(res["flags"])
    if flags:
        st.markdown("Outstanding before you sign:")
        st.markdown("\n".join("{}. {}".format(i, flag)
                              for i, flag in enumerate(flags, start=1)))
    else:
        st.markdown("Nothing is outstanding.")
    # The figure check's flags, each acknowledged by signing (Step 9b), on
    # the current commentary (Step 11)
    st.markdown(figure_box_html(shown["figure_flags"]), unsafe_allow_html=True)
    st.text_input("Reviewer name", key=_REVIEWER_KEY)
    st.text_input(WORD_LABEL, key=_SIGN_KEY, help=WORD_HELP)
    st.button("Sign off", key="vc_signoff", type="primary", on_click=_sign_off,
              args=((res["generated_at"], res["input_hash"]), flags, res),
              disabled=stale or waiting)
    if stale:
        st.caption(STALE_CAPTION)
    if waiting:
        st.caption(CHOOSE_FIRST)
    st.caption(SCOPE_NOTE)
    if refusal:
        st.warning(refusal)
    _pdf_download(shown, "Download the DRAFT PDF", "vc_pdf_live",
                  pdf_status_line(None), note, earlier)


# =============================================================================
# Tabs: the keyless worked example, then the live run
# =============================================================================
# The example is first, so it is the tab every visitor lands on, from Home's
# "See the worked example" button or from the sidebar alike.
tab_example, tab_live = st.tabs(["View a worked example", "Run it yourself"])

with tab_live:
    # ── Scope controls ────────────────────────────────────────────────────────
    st.markdown("#### Choose a period")
    period = st.selectbox(
        "Reporting period", labels, index=default_idx, key="vc_period")
    st.caption("Entity: {} (fixed in this phase)".format(DEFAULT_ENTITY))

    # ── Flagging thresholds (optional; per-line defaults handle the common case)
    # Read AT GENERATE time, like the period. Changing a value without clicking
    # Generate does not re-run and does not call the API.
    with st.expander("Flagging thresholds"):
        st.caption(
            "A line is flagged when its variance from budget exceeds its "
            "threshold. Each value is a percentage: for example, Revenue 10% "
            "flags any revenue variance beyond 10% in either direction. Change "
            "any value and regenerate to see the flags update.")

        def _reset_thresholds():
            for _acct, _frac in VARIANCE_THRESHOLDS.items():
                st.session_state["vc_thr_" + _acct] = _frac * 100.0
            st.session_state["vc_thr__default"] = LARGE_VARIANCE_THRESHOLD * 100.0

        # Initialise each input to its config percentage once, before the widget
        # reads it. Using key only (no value=) avoids the double-set warning and
        # lets Reset write session state cleanly.
        for _acct, _frac in VARIANCE_THRESHOLDS.items():
            st.session_state.setdefault("vc_thr_" + _acct, _frac * 100.0)
        st.session_state.setdefault(
            "vc_thr__default", LARGE_VARIANCE_THRESHOLD * 100.0)

        # Two columns so the eight inputs read as a tidy grid, not a tall list.
        _cols = st.columns(2)
        percent_map = {}
        for _i, _acct in enumerate(VARIANCE_THRESHOLDS):
            with _cols[_i % 2]:
                percent_map[_acct] = st.number_input(
                    _acct + " (%)", min_value=0.0, max_value=500.0, step=5.0,
                    format="%.0f", key="vc_thr_" + _acct)
        default_percent = st.number_input(
            "Default (%), any line without its own threshold",
            min_value=0.0, max_value=500.0, step=5.0,
            format="%.0f", key="vc_thr__default")

        st.button("Reset to defaults", on_click=_reset_thresholds)

    if client is None:
        st.info(
            "Paste your Anthropic API key in the sidebar to generate commentary, "
            "or open the worked-example tab to see a full result with no key.")

    # ── Generate (the ONLY place the API is called) ──────────────────────────
    if st.button("Generate commentary", type="primary"):
        if client is None:
            st.warning(
                "Paste your API key in the sidebar to run a live generation.")
        else:
            with st.spinner("Generating commentary..."):
                try:
                    policy = build_policy_from_ui(percent_map, default_percent)
                    scoped = filter_to_period(full_df, period)
                    scoped, flags = validate_and_flag(scoped, thresholds=policy)
                    scoped = calculate_variances(scoped, flags)
                    system_p, user_p = build_prompt(
                        scoped, flags, period, DEFAULT_ENTITY)
                    input_files = run_input_files()    # raw bytes (Step 9c)
                    started = time.monotonic()
                    result = call_claude(system_p, user_p, client=client)
                    seconds = round(time.monotonic() - started, 1)
                    commentary = _normalise_dashes(result.text)
                    in_tokens, out_tokens, stop_reason = (
                        result.input_tokens, result.output_tokens,
                        result.stop_reason)
                    # The figure check on the commentary as shown (Step 9b)
                    figure_flags = figures.check(commentary, figures.build(
                        scoped, policy, period=period))

                    generated_at = datetime.now(timezone.utc).isoformat()
                    input_hash = hash_input(scoped)     # data lineage; same as CLI
                    review_required, _ = compute_requires_review(
                        flags, stop_reason, commentary)

                    st.session_state.vc_result = {
                        "period": period,
                        "entity": DEFAULT_ENTITY,
                        "commentary": commentary,
                        "df": scoped,           # variance columns from calculate_variances
                        "flags": flags,
                        "policy": policy,       # fractions; provenance
                        "stop_reason": stop_reason,
                        "input_tokens": in_tokens,
                        "output_tokens": out_tokens,
                        "input_hash": input_hash,
                        "generated_at": generated_at,
                        "model": result.costed_model,
                        "figure_flags": figure_flags,
                        "input_files": input_files,
                        # The request and its seconds, for the drafts and a
                        # redraft's request (Step 11)
                        "system_prompt": system_p,
                        "user_prompt": user_p,
                        "seconds": seconds,
                    }
                    # Session-only audit record. No file is written, and the API
                    # key is never stored here (only hash, flags, tokens, policy).
                    st.session_state.vc_audit.insert(0, {
                        "generated_at": generated_at,
                        "period": period,
                        "entity": DEFAULT_ENTITY,
                        "input_hash": input_hash,
                        "flags": flags,
                        "requires_review": review_required,
                        "policy": policy,
                        "input_tokens": in_tokens,
                        "output_tokens": out_tokens,
                        "stop_reason": stop_reason,
                        "model": result.costed_model,
                        "effort": EFFORT,
                        "input_files": input_files,
                        **figures.figure_check_record(figure_flags),
                        # Raw tokens above stay authoritative; the estimate can be
                        # recomputed from them if rates change.
                        "cost": estimate_cost(in_tokens, out_tokens,
                                              model=result.costed_model),
                    })
                except Exception as exc:
                    st.session_state.vc_result = None
                    st.error(friendly_message(exc))

    if st.session_state.vc_result:
        _live = st.session_state.vc_result
        _live_stale = _stale(_live, period,
                             build_policy_from_ui(percent_map, default_percent))
        _draft_for(_live)
        st.divider()
        # The current commentary: the first draft's, until a redraft is used
        _render_result(_shown(_live), "live", download=False)
        _render_note(_live, _live_stale, client)
        _render_signoff(_live, _live_stale)

    # ── Session audit (this tab only: your live runs this session) ───────────
    if st.session_state.vc_audit:
        n = len(st.session_state.vc_audit)
        with st.expander("Session audit ({} run{})".format(
                n, "" if n == 1 else "s")):
            st.caption(
                "This session's live runs, most recent first. Session-only: it "
                "is cleared when the session ends, and your API key is never "
                "stored here. The CLI keeps the persistent audit log on disk.")
            for rec in st.session_state.vc_audit:
                # Every call's tokens, the redrafts' added (Step 11c); the
                # row's own token fields stay the run's
                more_in, more_out = redraft.redraft_tokens(rec.get("drafts") or [])
                tokens_in = rec["input_tokens"] + more_in
                tokens_out = rec["output_tokens"] + more_out
                st.markdown("**{} - {}**  ({} UTC)".format(
                    rec["period"], rec["entity"],
                    rec["generated_at"][:19].replace("T", " ")))
                st.markdown(
                    "Data lineage (sha256): `{}`".format(rec["input_hash"]))
                st.caption(policy_note(rec["policy"]))
                st.markdown(
                    "Flags: {}  |  Review required: {}  |  Tokens: {:,} in / "
                    "{:,} out  |  Stop: {}".format(
                        len(rec["flags"]),
                        "yes" if rec["requires_review"] else "no",
                        tokens_in, tokens_out, rec["stop_reason"]))
                if rec.get("status") == FINAL:      # SignOff.record, kept at sign-off
                    signed = SignOff(rec["signed_off_by"],
                                     datetime.fromisoformat(rec["signed_off_at"]))
                    st.markdown("{}&nbsp; {} Flags acknowledged at sign-off: {}.".format(
                        status_chip_html("final"), _html.escape(signed.line),
                        len(rec["acknowledged_at_sign_off"])),
                        unsafe_allow_html=True)
                st.caption(format_cost(tokens_in, tokens_out, model=rec["model"]))
                st.divider()

with tab_example:
    st.info("This is a saved example run for March 2026. It needs no API key.")
    try:
        example = _example()
    except Exception as exc:
        st.error("Could not load the worked example. " + friendly_message(exc))
        example = None
    if example:
        _render_result(example, "example")
        with st.expander("Example audit record"):
            st.markdown(
                "Data lineage (sha256): `{}`".format(example["input_hash"]))
            st.caption(policy_note(example["policy"]))
            st.markdown(
                "Flags: {}  |  Review required: {}  |  Tokens: {:,} in / {:,} out"
                "  |  Stop: {}".format(
                    len(example["flags"]),
                    "yes" if example["requires_review"] else "no",
                    example["input_tokens"], example["output_tokens"],
                    example["stop_reason"]))
            st.caption(
                format_cost(example["input_tokens"], example["output_tokens"],
                            model=example["model"]))
        st.caption(
            "Every figure here is computed from the committed March rows; the "
            "commentary is the saved text from that real run. Nothing is "
            "fabricated.")
