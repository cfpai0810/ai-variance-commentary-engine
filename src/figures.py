# =============================================================================
# src/figures.py: the figures a commentary is checked against (Step 9b)
# =============================================================================
# The figure check (src/checks.py, P7's check, copied byte for byte) reads the
# digits, units, signs and direction words in a model's text and flags any
# that the figures Python computed do not support. It flags for the reviewer:
# it never blocks and never changes a sentence.
#
# This module builds those figures for one period's run, from the period's
# rows and the review thresholds only, never from the model's text. For each
# line: its actual and its budget, as the prompt and the table give them; its
# variance against budget and against last year, each as an amount and as a
# percentage, with the line's polarity (more than budget is good on revenue,
# bad on a cost), wherever the inputs exist, so a flagged line's variance is
# read too; and its review threshold.
#
# Each line's figures carry every name the app shows for it: the account, the
# department, the short label of the thresholds note, and the account with
# "and" for " & " (the stored example writes "Legal and Compliance"). No name is
# an ordinary short word: the check matches names in any case, so a figure
# named "IT" (the thresholds note's label for IT Infrastructure) would bind to
# the pronoun "it", and is left out.
#
# The labels (the entity's name and the period's name) are masked before the
# check reads a text, so their digits are never read as figures.
# =============================================================================

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pandas as pd

from config import CURRENCY_CODE, DEFAULT_ENTITY
from src.checks import MONEY, PERCENT, Figure, Flag, check_text
from src.hashing import file_sha256

CHECKS_FILE = Path(__file__).with_name("checks.py")

# Words the check would match in ordinary prose: no figure may be named one
SHORT_WORDS = ("a", "an", "as", "at", "by", "in", "is", "it", "of", "on", "or",
               "the", "to")

# The thresholds note's short label for each account
# (streamlit_app/lib/policy.py's SHORT_LABELS, repeated so src/ needs no page code)
SHORT_LABELS = {
    "Revenue": "Revenue",
    "COGS": "COGS",
    "Marketing Spend": "Marketing",
    "Headcount Cost": "Headcount",
    "IT Infrastructure": "IT",
    "Legal & Compliance": "Legal",
    "R&D Expense": "R&D",
}

NOTHING_TO_FLAG = "The figure check found nothing to flag."
BOX_TITLE = "Figures and words to check"


@dataclass(frozen=True)
class RunFigures:
    """The figures and labels one run's text is checked against."""
    figures: tuple
    labels: tuple
    currency: str = CURRENCY_CODE


def _dec(value, places) -> Decimal:
    return Decimal(str(round(float(value), places)))


# A money figure as the prompt writes it (Step 9h). The prompt gives each
# amount with Python's own formatting ("{:,.0f}" and "{:+,.0f}" in
# src/step2_ai_engine.py), which rounds half to even; the check rounds a
# figure half up at the precision written. The two differ only at an exact
# half (1,234.50 is written "1,234"), so there a money figure is also
# registered at the value the prompt shows. The check itself is unchanged.
PROMPT_MONEY_FORMAT = ".0f"


def _values(value, unit, places):
    """The values a figure is registered at: its own, to places; for money,
    also the value the prompt writes it at, where the check's own rounding of
    the first would not give that value."""
    own = _dec(value, places)
    if unit != MONEY:
        return (own,)
    shown = Decimal(format(float(value), PROMPT_MONEY_FORMAT))
    if own.quantize(shown, rounding=ROUND_HALF_UP) == shown:
        return (own,)
    return (own, shown)


def _is_revenue_line(account) -> bool:
    """More than budget is good on an income line, bad on every other line
    (step1's rule, the one the flags and the status dot use)."""
    return "revenue" in str(account).lower()


def line_names(account, department) -> tuple:
    """Every name the app shows for a line, each once, none a short word."""
    names = []
    for name in (account, department, SHORT_LABELS.get(account),
                 str(account).replace(" & ", " and ")):
        name = " ".join(str(name or "").split())
        if (name and name.lower() not in SHORT_WORDS
                and name.lower() not in (n.lower() for n in names)):
            names.append(name)
    return tuple(names)


class _Builder:
    def __init__(self):
        self.figures: list[Figure] = []
        self._seen: set[Figure] = set()

    def add(self, names, value, unit, places=2, **kwargs):
        if value is None or pd.isna(value):
            return
        for name in names:
            for number in _values(value, unit, places):
                figure = Figure(name, number, unit, **kwargs)
                if figure not in self._seen:
                    self._seen.add(figure)
                    self.figures.append(figure)

    def variance(self, names, value, base, against, higher_is_better):
        """A variance against a comparator: the amount, and the percentage of
        the comparator where it is not zero."""
        if pd.isna(value) or pd.isna(base):
            return
        polarity = {"against": against, "higher_is_better": higher_is_better}
        self.add(names, value - base, MONEY, **polarity)
        if base != 0:
            self.add(names, (value - base) / abs(base) * 100, PERCENT, 4, **polarity)


def build(df, policy, *, period, entity=DEFAULT_ENTITY) -> RunFigures:
    """The figures and labels for one period's run: df is the period's rows,
    policy the review thresholds it was flagged with (fractions, with
    '_default')."""
    b = _Builder()
    for _, row in df.iterrows():
        account, department = row["account"], row["department"]
        names = line_names(account, department)
        b.add(names, row["actual"], MONEY)
        b.add(names, row["budget"], MONEY)
        higher_is_better = _is_revenue_line(account)
        b.variance(names, row["actual"], row["budget"], "budget", higher_is_better)
        b.variance(names, row["actual"], row["prior_year"], "last year", higher_is_better)
        threshold = policy.get(account, policy.get("_default"))
        if threshold is not None:
            b.add(names, float(threshold) * 100, PERCENT)
    labels = tuple(label for label in (entity, period) if label)
    return RunFigures(tuple(b.figures), labels)


def example_figures(example) -> RunFigures:
    """The worked example's figures: its period's rows and thresholds."""
    return build(example["df"], example["policy"], period=example["period"],
                 entity=example["entity"])


def check(text, run: RunFigures) -> list[Flag]:
    """The figure check over one model text: the flags, in order. The text is
    never changed. strict_names is left at its default, False."""
    return check_text(text, run.figures, currency=run.currency, labels=run.labels)


def flag_records(flags) -> list[dict]:
    """The flags as the audit line and the sign-off record keep them."""
    return [{"kind": f.kind, "text": f.text, "figure": f.figure,
             "reason": f.reason} for f in flags]


def checks_sha256() -> str:
    """SHA-256 of src/checks.py, the check that ran."""
    return file_sha256(CHECKS_FILE)


def figure_check_record(flags) -> dict:
    """The audit line's figure_check and checks_sha256."""
    return {"figure_check": flag_records(flags), "checks_sha256": checks_sha256()}


def box_lines(flags) -> list[str]:
    """The lines of the "Figures and words to check" box: one per flag, giving
    its own reason; or the one line that says nothing was flagged."""
    return [f.reason for f in flags] or [NOTHING_TO_FLAG]
