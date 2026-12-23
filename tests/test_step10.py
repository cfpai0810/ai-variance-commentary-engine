"""Step 10 on Project 1, line by line (the brief's section 6).

10a  no new arithmetic: the rule in the system prompt; a LARGE_VARIANCE
     row's variance and prior-year comparison, calculated and given in the
     prompt, the table and the PDF; the worked example's fixed note;
10c  Step 9's carried items: no truncated reason, the exact-half
     sentence, the README's built-from sentence gone and its rates held
     to config.py;
10d  the live check on the new prompt, on the step10 branch.

No test reaches the network or needs a key: a fake client plays the model.
"""

import hashlib

import pandas as pd
import pytest

from tests import step9_fakes as fakes
from tests.test_step9 import (  # noqa: F401  (fixtures and helpers)
    EXAMPLE_FLAGS, ROOT, TEXT, _flags_of, _live, _live_check, _live_check_run, _march,
    _page, _stand_in_key_accepted, cli, example, read,
)

# The rule, word for word (the brief's section 3)
RULE = ("Use only the figures given. Do not work out any new figure: no totals, "
        "shares, averages, differences, growth rates or what-ifs of your own. If a "
        "figure you want is not given, make the point without a number.")

# The prompt's lines for the two LARGE_VARIANCE rows, exactly
SALES = ("  Sales | Revenue | Actual: €1,250,000 | Budget: €1,100,000 | "
         "Variance: €+150,000 (+13.6%) | Prior Year: +19.0% vs prior year")
PRODUCT = ("  Product | R&D Expense | Actual: €890,000 | Budget: €400,000 | "
           "Variance: €+490,000 (+122.5%) | Prior Year: +394.4% vs prior year")
# The rows with a zero or a missing actual stay as they were
TECHNOLOGY = ("  Technology | IT Infrastructure | Actual: €0 | Budget: €45,000 | "
              "Variance: N/A - see flags | Prior Year: N/A")
ADMIN = ("  Admin | Legal & Compliance | Actual: MISSING | Budget: €25,000 | "
         "Variance: N/A - see flags | Prior Year: N/A")

NOTE = ("Recorded with claude-sonnet-4-6 on its first run, from a prompt that did not "
        "yet give the variance of a flagged row, so the commentary says it was not "
        "provided.")
HALF = ("A figure that falls exactly on a half is also accepted as the prompt rounds it, "
        "so at that half a written value with more places than the prompt shows can pass.")
# The stored example's module, byte for byte as on main
EXAMPLE_SHA256 = "edfffafeef8c6f0a2ce7026ca1f39ba07d1aced1e429fc47e3877447f341bd31"


def _prompt():
    import config
    from src.step2_ai_engine import build_prompt
    df, _ = _march()
    from src.step1_data_loader import filter_to_period, load_pnl, validate_and_flag
    _, flags = validate_and_flag(filter_to_period(load_pnl(config.SAMPLE_DATA),
                                                  "March 2026"))
    return build_prompt(df, flags, config.DEFAULT_PERIOD, config.DEFAULT_ENTITY)


def _run_figures():
    import config
    from src import figures
    df, policy = _march()
    return figures.build(df, policy, period="March 2026", entity=config.DEFAULT_ENTITY)


# =============================================================================
# 10a: no new arithmetic
# =============================================================================

class Test10aTheRule:
    def test_line1_the_rule_once(self):
        from src.step2_ai_engine import NO_NEW_ARITHMETIC
        assert NO_NEW_ARITHMETIC == RULE
        system, _ = _prompt()
        assert system.count(RULE) == 1

    def test_line1_on_the_command_line_and_the_page(self, cli, capsys, monkeypatch):
        outcome = fakes.reply([fakes.text_block(TEXT)])
        code, _, _, client, _ = cli(outcome, capsys)
        assert code == 0
        _, page_client = _live(outcome, monkeypatch)
        for request in (client.requests[0], page_client.requests[0]):
            assert request["system"].count(RULE) == 1
        assert client.requests[0]["messages"] == page_client.requests[0]["messages"]


class Test10aFlaggedRowsVariances:
    def test_line2_the_prompts_lines(self):
        _, user = _prompt()
        lines = user.splitlines()
        for line in (SALES, PRODUCT, TECHNOLOGY, ADMIN):
            assert lines.count(line) == 1, line

    def test_line2_the_variances_are_worked_from_exact_values(self):
        df, _ = _march()
        rows = {r["department"]: r for _, r in df.iterrows()}
        sales, product = rows["Sales"], rows["Product"]
        assert sales["variance_abs"] == 150000 and product["variance_abs"] == 490000
        assert sales["variance_pct"] == pytest.approx(150000 / 1100000)
        assert product["prior_year_pct"] == pytest.approx(
            (890000 - product["prior_year"]) / product["prior_year"])
        assert "{:+.1%}".format(product["prior_year_pct"]) == "+394.4%"
        for dept in ("Technology", "Admin"):
            assert all(pd.isna(rows[dept][c]) for c in
                       ("variance_abs", "variance_pct", "prior_year_pct"))

    def test_line2_every_other_flag_keeps_none(self):
        """A zero or missing figure has no meaningful variance: ZERO_ACTUAL,
        MISSING_ACTUAL, ZERO_BUDGET and MISSING_BUDGET rows keep None."""
        from src.step1_data_loader import calculate_variances, validate_and_flag
        df = pd.DataFrame([
            {"date": "2026-03-31", "account": "Revenue", "department": "A",
             "actual": 0.0, "budget": 100.0, "prior_year": 90.0},
            {"date": "2026-03-31", "account": "COGS", "department": "B",
             "actual": None, "budget": 100.0, "prior_year": 90.0},
            {"date": "2026-03-31", "account": "COGS", "department": "C",
             "actual": 50.0, "budget": 0.0, "prior_year": 90.0},
            {"date": "2026-03-31", "account": "COGS", "department": "D",
             "actual": 50.0, "budget": None, "prior_year": 90.0},
            {"date": "2026-03-31", "account": "COGS", "department": "E",
             "actual": 500.0, "budget": 100.0, "prior_year": 250.0},
        ])
        df, flags = validate_and_flag(df)
        assert [f.split(":")[0] for f in flags] == [
            "ZERO_ACTUAL", "MISSING_ACTUAL", "ZERO_BUDGET", "MISSING_BUDGET",
            "LARGE_VARIANCE"]
        out = calculate_variances(df, flags)
        assert all(pd.isna(v) for v in out["variance_abs"].tolist()[:4])
        e = out.iloc[4]
        assert (e["variance_abs"], e["variance_pct"], e["prior_year_pct"]) == (400.0, 4.0, 1.0)

    def test_line2_the_command_line_counts(self, cli, capsys):
        code, stdout, _, _, _ = cli(fakes.reply([fakes.text_block(TEXT)]), capsys)
        assert code == 0
        assert "     Rows calculated: 5\n" in stdout
        assert "     Rows skipped (flagged): 2\n" in stdout

    def test_line2_the_table_and_the_pdf(self, monkeypatch):
        from src.step3_output_writer import _variance_table
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        table = next(m.value for m in at.tabs[1].markdown if "<table" in m.value)
        for cell in ("+150,000", "+13.6%", "+19.0%", "+490,000", "+122.5%", "+394.4%"):
            assert "'>{}</td>".format(cell) in table, cell
        df, _ = _march()
        cells = [[getattr(c, "text", c) for c in row] for row in _variance_table(df)._cellvalues]
        rows = {row[0]: row for row in cells[1:]}
        assert rows["Sales"][4:6] == ["+150,000", "+13.6%"]
        assert rows["Product"][4:6] == ["+490,000", "+122.5%"]
        assert rows["Technology"][4] == rows["Admin"][4] != "+0"

    def test_line2_the_worked_example_shows_the_fixed_note(self, monkeypatch, example):
        assert example["model"] == "claude-sonnet-4-6"
        at = _page(fakes.RecordingClient(None), monkeypatch)
        notes = [c.value for c in at.tabs[0].caption if c.value == NOTE]
        assert notes == [NOTE]
        # The live result has no note
        live, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        assert NOTE not in [c.value for c in live.tabs[1].caption]


class Test10aTheFigureList:
    def test_line6_every_new_number_gives_no_flag(self):
        run = _run_figures()
        for line in (SALES, PRODUCT):
            assert _flags_of(line.strip() + ".", run) == [], line
        text = ("Sales revenue of EUR 1,250,000 is EUR +150,000 (+13.6%) above budget and "
                "+19.0% on the prior year. Product R&D Expense of EUR 890,000 is EUR "
                "+490,000 (+122.5%) above budget and +394.4% on the prior year.")
        assert _flags_of(text, run) == []

    def test_line6_a_wrong_variance_is_still_flagged(self):
        run = _run_figures()
        assert _flags_of("Sales is EUR 160,000 above budget.", run) == [
            ("numeric", "EUR 160,000", "Sales")]

    def test_line7_the_stored_example_is_checked_as_before(self, example):
        from src import figures
        assert _flags_of(example["commentary"], figures.example_figures(example)) == \
            EXAMPLE_FLAGS

    def test_line7_the_stored_example_is_byte_for_byte(self):
        data = (ROOT / "streamlit_app" / "lib" / "example_variance.py").read_bytes()
        assert hashlib.sha256(data).hexdigest() == EXAMPLE_SHA256


# =============================================================================
# 10c: carried items
# =============================================================================

class Test10cCarriedItems:
    def test_line12_the_exact_half_sentence(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        assert readme.count(HALF) == 1
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(ROOT / "streamlit_app" / "views" / "how_its_built.py"),
                               default_timeout=180).run()
        assert not at.exception
        assert [m.value for m in at.markdown].count("- " + HALF) == 1

    def test_line14_no_truncated_review_reason(self):
        from src.step3_output_writer import compute_requires_review
        for path in ("src/step3_output_writer.py", "main.py",
                     "streamlit_app/views/variance_commentary.py"):
            source = (ROOT / path).read_text(encoding="utf-8")
            assert "truncated" not in source.lower(), path
            assert "Consider raising MAX_TOKENS" not in source
            assert '== "max_tokens"' not in source
        assert compute_requires_review([], "max_tokens", "word " * 200) == (False, [])

    def test_line14_a_cut_off_reply_still_ends_with_reply_cut_off(self, cli, capsys):
        from streamlit_app.lib.errors import model_failure_message
        outcome = fakes.reply([fakes.thinking_block()], stop_reason="max_tokens")
        code, stdout, lines, _, texts = cli(outcome, capsys)
        assert code == 1 and lines == [] and texts == []
        assert stdout.rstrip().endswith(model_failure_message("reply_cut_off"))

    def test_line15_no_built_from_sentence(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        assert "This sentence is built from" not in readme
        assert "a test holds the README to it" not in readme

    def test_line15_the_readmes_rates_are_configs(self):
        import config
        from tests.test_step9 import _rebuilt
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        rates = config.MODEL_RATES_USD_PER_MTOK
        rin, rout = rates[config.MODEL]
        assert ("`{}` at USD {:g} per million input tokens and USD {:g} per million "
                "output tokens".format(config.MODEL, rin, rout)) in readme
        from streamlit_app.lib.example_variance import load_example
        model = load_example()["model"]
        ein, eout = rates[model]
        assert ("was written by `{}` and is costed at that model's rates, USD {:g} and "
                "USD {:g}".format(model, ein, eout)) in readme
        # The built sentence stays, held to LIVE_CHECK and the rates
        assert readme.count(_rebuilt(config.LIVE_CHECK)) == 1


# =============================================================================
# 10d: the live check, prepared
# =============================================================================

class Test10dTheLiveCheck:
    def test_line16_the_new_prompt(self, tmp_path, monkeypatch):
        client = fakes.RecordingClient(fakes.reply([fakes.text_block(TEXT)]))
        lines, _ = _live_check_run(client, tmp_path, monkeypatch)
        # The commentary's line first; Step 11's redrafts follow it
        assert lines[0]["call"] == "commentary" and lines[0]["flags"] == []
        system, user = _prompt()
        assert client.requests[0]["system"] == system
        assert client.requests[0]["messages"][0]["content"] == user
        assert SALES in user and PRODUCT in user

    def test_line16_the_branch_is_step10(self):
        # Step 11 moved the live check on to its own branch
        assert _live_check().BRANCH == "step11"
        source = (ROOT / "scripts" / "live_check.py").read_text(encoding="utf-8")
        assert "step9 head" not in source and "branch step9" not in source


# =============================================================================
# Everything
# =============================================================================

class TestEverything:
    def test_line19_the_check_is_unchanged(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "checks.py") == (
            "cf4b2daa5505a420fd572e3c0780b1545396509b94f126d0f49a1d37d5428aba")

    def test_line20_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step10.py").read_text(encoding="utf-8")
