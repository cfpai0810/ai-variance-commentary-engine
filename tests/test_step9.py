"""Step 9: the P7 engineering kit on Project 1, line by line.

9a  the model, claude-sonnet-5-5: one function makes every model call, the
    request it sends, and every reply kind on both call paths (the command
    line and the Variance commentary page's Generate commentary);
9b  the figure check (src/checks.py, P7's, byte for byte) on the commentary:
    the stored example's flags, the seeded errors, the box on the page, the
    command line and its text file, the audit line and the sign-off record;
9c  hash lineage: one hash of an input file, the input file in the audit,
    the outputs and the sign-off record;
9d  the lock files and CI (the network guard and the count are in
    test_guard.py and test_counts.py);
9e  the README and the How it's built page;
and the owner's live check (scripts/live_check.py), run with fakes only;
9g  the short-output rule in words, the live check's text and seconds, and
    the words that were no longer true;
9h  the cost and time sentence built from the measured run, on the Home
    page and in the README, and money figures also registered as the
    prompt writes them.

No test reaches the network or needs a key: a fake client plays the model.
"""

import ast
import json
import re
import runpy
import shutil
from pathlib import Path

import anthropic
import pytest

from tests import step9_fakes as fakes

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "streamlit_app"
PAGE = APP_DIR / "views" / "variance_commentary.py"

INPUTS = {"data/sample_pnl.csv":
          "d97d7ac66ba379628e295241e641a121b7accdefbd24afa71de3ed79eb71859c"}
CHECKS_SHA256 = "cf4b2daa5505a420fd572e3c0780b1545396509b94f126d0f49a1d37d5428aba"
TEST_CHECKS_SHA256 = "b6d23f166d3c8120b3de365640bc412cc61d6a6682060ae6772c47f26b167adb"
HASHING_SHA256 = "c76f79d0ee93bb35e532085153c91cf52811dc79ac313d3a1a13748da907b9dd"
# The hash of March's rows, input_hash: its meaning and its value stay
MARCH_ROWS_HASH = "sha256:84df784503b6a4773a99b2ef8dc7ce9dddea9059aab15fc1059140ed7704ca4f"

# The stored example's flags, exactly (the brief's 9b.8): both are the
# check's known limits. "EUR 15,000" binds to revenue, the name after it in
# its clause; "favourable" is read against the prior year its clause names.
EXAMPLE_FLAGS = [("numeric", "EUR 15,000", "Revenue"),
                 ("direction", "favourable", "Headcount")]
# The worked example's cost line, at claude-sonnet-4-6's rates, as before
EXAMPLE_COST_LINE = (
    "2,028 tokens (955 in + 1,073 out). Estimated cost about EUR 0.02 (about "
    "USD 0.02 at an assumed 1.08 USD/EUR). This is an estimate; your actual "
    "cost is billed by Anthropic.")

# A March commentary in the page's sections, whole and in two blocks; the
# check finds nothing in it
TEXT = ("EXECUTIVE SUMMARY\nMarch 2026 shows COGS of EUR 480,000 against a budget "
        "of EUR 420,000.\n\nLINE ITEM COMMENTARY\n[Operations | COGS]: COGS of "
        "EUR 480,000 is EUR 60,000 (+14.3%) above budget.\n\nDATA FLAGS\n"
        "No flags raised.")
FIRST = "EXECUTIVE SUMMARY\nMarch 2026 shows COGS of EUR 480,000 against a budget "
SECOND = TEXT[len(FIRST):]
# The same commentary with one wrong figure
SEEDED = TEXT.replace("EUR 60,000", "EUR 6,000")
OUTCOMES = fakes.every_outcome(TEXT, FIRST, SECOND)
IDS = [name for name, *_ in OUTCOMES]
REQUEST_KEYS = {"model", "max_tokens", "messages", "output_config", "system"}


@pytest.fixture(autouse=True)
def _stand_in_key_accepted(monkeypatch):
    """The key gate takes the stand-in key as complete; every other key is
    judged by its real check."""
    from streamlit_app.lib import claude_client, key_gate
    real = claude_client.looks_like_anthropic_key
    monkeypatch.setattr(key_gate, "looks_like_anthropic_key", lambda key: (
        (key or "").strip().startswith(fakes.STAND_IN_KEY) or real(key)))


@pytest.fixture
def read(monkeypatch):
    """Every text the figure check reads while the test runs."""
    import src.figures
    texts = []
    real_check = src.figures.check

    def check(text, run):
        texts.append(text)
        return real_check(text, run)

    monkeypatch.setattr(src.figures, "check", check)
    return texts


@pytest.fixture(scope="module")
def example():
    from streamlit_app.lib.example_variance import load_example
    return load_example()


def _march():
    """March's rows and the config thresholds, as the command line runs them."""
    import config
    from src.step1_data_loader import (
        _resolve_thresholds, calculate_variances, filter_to_period, load_pnl,
        validate_and_flag,
    )
    df, flags = validate_and_flag(filter_to_period(load_pnl(config.SAMPLE_DATA),
                                                   "March 2026"))
    return calculate_variances(df, flags), _resolve_thresholds(None)


def _flags_of(text, run):
    from src import figures
    return [(f.kind, f.text, f.figure) for f in figures.check(text, run)]


@pytest.fixture
def cli(tmp_path, monkeypatch, read):
    """Runs main.py as the command line does, with a recording fake client and
    the outputs in a temporary folder. Returns (exit code, stdout, the audit
    lines, the client, the text files written)."""
    import config
    import src.step2_ai_engine as engine
    import src.step3_output_writer as writer
    out = tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr(writer, "OUTPUT_DIR", out)
    monkeypatch.setattr(writer, "AUDIT_LOG", out / "audit_log.jsonl")
    monkeypatch.setattr(config, "AUDIT_LOG", out / "audit_log.jsonl")

    def run(outcome, capsys):
        client = fakes.RecordingClient(outcome)
        monkeypatch.setattr(engine, "client", client)
        code = 0
        try:
            runpy.run_path(str(ROOT / "main.py"), run_name="__main__")
        except SystemExit as stop:
            code = stop.code
        stdout = capsys.readouterr().out
        audit = out / "audit_log.jsonl"
        lines = ([json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
                 if audit.exists() else [])
        return code, stdout, lines, client, sorted(out.glob("*.txt"))
    return run


def _page(client, monkeypatch):
    """The Variance commentary page with the fake client behind the key gate
    and the stand-in key entered."""
    from streamlit.testing.v1 import AppTest
    monkeypatch.setattr(anthropic, "Anthropic", lambda api_key=None, **kwargs: client)
    at = AppTest.from_file(str(PAGE), default_timeout=180).run()
    at.sidebar.text_input(key="byo_api_key").input(fakes.STAND_IN_KEY).run()
    return at


def _live(outcome, monkeypatch):
    """The page with Generate commentary clicked for March."""
    client = fakes.RecordingClient(outcome)
    at = _page(client, monkeypatch)
    next(b for b in at.button if b.label == "Generate commentary").click().run()
    assert not at.exception, at.exception
    return at, client


def _live_markdown(at):
    return [m.value for m in at.tabs[1].markdown]


def _boxes(values):
    return [v for v in values if "Figures and words to check" in v]


def _sign(at, name="A. Reviewer"):
    at.text_input(key="vc_reviewer").input(name).run()
    at.text_input(key="vc_sign").input("SIGN").run()
    at.button(key="vc_signoff").click().run()
    assert not at.exception


# =============================================================================
# 9a: the model
# =============================================================================

class Test9aTheModel:
    def test_line1_the_model_block(self):
        import config
        assert (config.MODEL, config.EFFORT, config.MAX_TOKENS) == (
            "claude-sonnet-5-5", "medium", 16000)

    def test_line2_no_file_names_a_model_but_config(self, example):
        named = re.compile(r"claude-(?:sonnet|opus|haiku)|\b(?:Sonnet|Opus|Haiku)\s+\d",
                           re.IGNORECASE)
        places = [ROOT / "main.py"] + [
            path for folder in ("src", "streamlit_app", "scripts")
            for path in sorted((ROOT / folder).rglob("*")) if path.is_file()]
        found = []
        for path in places:
            rel = path.relative_to(ROOT).as_posix()
            if "__pycache__" in rel or not path.exists():
                continue
            if named.search(path.read_text(encoding="utf-8", errors="replace")):
                found.append(rel)
        assert found == []
        # The worked example's model is read from its stored audit line
        assert example["model"] == "claude-sonnet-4-6"

    def test_line3_one_place_calls_the_model(self):
        skip = {".git", "tests", "__pycache__", "venv", ".venv", "output", "generated"}
        found = []
        for path in ROOT.rglob("*"):
            if not path.is_file() or skip & set(path.relative_to(ROOT).parts):
                continue
            if path.suffix not in (".py", ".md", ".txt", ".toml", ".yml", ".yaml", ".cfg"):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            found += [path.relative_to(ROOT).as_posix()] * text.count("messages.create")
        assert found == ["src/model_call.py"]

    @staticmethod
    def _request_is_the_kit(request):
        assert set(request) == REQUEST_KEYS
        assert request["model"] == "claude-sonnet-5-5"
        assert request["max_tokens"] == 16000
        assert request["output_config"] == {"effort": "medium"}
        assert not {"temperature", "top_p", "top_k", "thinking"} & set(request)
        assert [m["role"] for m in request["messages"]] == ["user"]

    def test_line4_the_request_on_the_command_line(self, cli, capsys):
        code, _, _, client, _ = cli(fakes.reply([fakes.text_block(TEXT)]), capsys)
        assert code == 0
        (request,) = client.requests
        self._request_is_the_kit(request)

    def test_line4_the_request_on_the_page(self, monkeypatch):
        _, client = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        (request,) = client.requests
        self._request_is_the_kit(request)

    @pytest.mark.parametrize("name, outcome, code, shown", OUTCOMES, ids=IDS)
    def test_line5_every_outcome_on_the_command_line(self, cli, capsys, read, name,
                                                     outcome, code, shown):
        from streamlit_app.lib.errors import model_failure_message
        exit_code, stdout, lines, _, texts = cli(outcome, capsys)
        if code is None:
            assert exit_code == 0
            assert read == [shown]
            (line,) = lines
            assert line["output_tokens"] == 612
            (text,) = texts
            written = text.read_text(encoding="utf-8")
            assert shown in written
            assert written.index(shown) < written.index("FIGURES AND WORDS TO CHECK")
            assert "FIGURES AND WORDS TO CHECK" in stdout
        else:
            # One plain line; nothing written, no model text, and the figure
            # check never runs on a text that does not exist
            assert exit_code == 1
            assert stdout.rstrip().endswith(
                "[ERROR] " + " ".join(model_failure_message(code).split()))
            assert "Traceback" not in stdout
            assert "FIGURES AND WORDS TO CHECK" not in stdout
            assert lines == [] and texts == [] and read == []

    @pytest.mark.parametrize("name, outcome, code, shown", OUTCOMES, ids=IDS)
    def test_line5_every_outcome_on_the_page(self, monkeypatch, read, example, name,
                                             outcome, code, shown):
        from streamlit_app.lib.errors import model_failure_message
        at, _ = _live(outcome, monkeypatch)
        live_reads = [text for text in read if text != example["commentary"]]
        boxes = _boxes(_live_markdown(at))
        if code is None:
            assert at.session_state["vc_result"]["commentary"] == shown
            assert live_reads == [shown]
            assert len(boxes) == 2       # under the commentary, and in the sign-off
            assert not at.error
        else:
            assert [e.value for e in at.error] == [model_failure_message(code)]
            assert "Traceback" not in at.error[0].value
            assert at.session_state["vc_result"] is None
            assert live_reads == [] and boxes == []
            assert "#### Commentary" not in _live_markdown(at)

    def test_line5_each_code_has_one_plain_message(self):
        from streamlit_app.lib.errors import MODEL_FAILURE_MESSAGES
        for code in ("model_refused", "reply_cut_off", "unreadable_reply"):
            message = MODEL_FAILURE_MESSAGES[code]
            assert message and "{" not in message and "Traceback" not in message

    def test_line6_live_cost_at_two_and_ten_dollars(self, monkeypatch):
        from streamlit_app.lib.cost import estimate_cost
        cost = estimate_cost(1_000_000, 1_000_000, model="claude-sonnet-5-5")
        assert round(cost["usd"], 6) == 12.0
        assert round(estimate_cost(1_000_000, 0, model="claude-sonnet-4-6")["usd"], 6) == 3.0
        # A live run is costed at the rates of the model that served it
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)], input_tokens=1_000_000,
                                  output_tokens=1_000_000), monkeypatch)
        captions = [c.value for c in at.tabs[1].caption]
        assert any("about USD 12.00" in c for c in captions)

    def test_line6_the_worked_example_cost_line_is_unchanged(self, example):
        from streamlit.testing.v1 import AppTest
        from streamlit_app.lib.cost import format_cost
        assert format_cost(example["input_tokens"], example["output_tokens"],
                           model=example["model"]) == EXAMPLE_COST_LINE
        at = AppTest.from_file(str(PAGE), default_timeout=180).run()
        assert EXAMPLE_COST_LINE in [c.value for c in at.tabs[0].caption]


# =============================================================================
# 9b: the figure check
# =============================================================================

class Test9bTheCheck:
    def test_line7_the_check_is_p7s_byte_for_byte(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "checks.py") == CHECKS_SHA256
        assert file_sha256(ROOT / "tests" / "test_checks.py") == TEST_CHECKS_SHA256

    def test_line8_the_stored_examples_flags(self, example):
        from src import figures
        assert _flags_of(example["commentary"], figures.example_figures(example)) == \
            EXAMPLE_FLAGS

    @pytest.mark.parametrize("old, new, flagged", [
        ("(+18.8%)", "(+81.8%)", ("numeric", "+81.8%", "Marketing Spend")),
        ("EUR 10,000 (-3.1%) below budget", "EUR 10,000 (-3.1%) above budget",
         ("direction", "above", "Headcount")),
    ], ids=["a wrong figure", "a wrong direction"])
    def test_line9_the_seeded_errors_are_flagged(self, example, old, new, flagged):
        from src import figures
        text = example["commentary"]
        assert text.count(old) == 1
        found = _flags_of(text.replace(old, new), figures.example_figures(example))
        assert [f for f in found if f not in EXAMPLE_FLAGS] == [flagged]

    def test_line10_the_box_on_the_worked_example(self, example):
        from streamlit.testing.v1 import AppTest
        from src import figures
        from streamlit_app.lib.figure_box import figure_box_html
        at = AppTest.from_file(str(PAGE), default_timeout=180).run()
        flags = figures.check(example["commentary"], figures.example_figures(example))
        values = [m.value for m in at.tabs[0].markdown]
        assert _boxes(values) == [figure_box_html(flags)]
        for flag in flags:
            assert flag.reason.replace("'", "&#x27;") in _boxes(values)[0]
        # Under the model's text
        commentary = next(i for i, v in enumerate(values) if "class='vc-comm'" in v)
        assert values.index(_boxes(values)[0]) == commentary + 1

    def test_line10_live_run_box_audit_and_signoff(self, monkeypatch):
        from streamlit_app.lib.figure_box import figure_box_html
        at, _ = _live(fakes.reply([fakes.text_block(SEEDED)]), monkeypatch)
        flags = at.session_state["vc_result"]["figure_flags"]
        assert [(f.kind, f.text, f.figure) for f in flags] == [
            ("numeric", "EUR 6,000", "COGS")]
        assert _live_markdown(at).count(figure_box_html(flags)) == 2
        (row,) = at.session_state["vc_audit"]
        assert row["figure_check"] == [{"kind": "numeric", "text": "EUR 6,000",
                                        "figure": "COGS", "reason": flags[0].reason}]
        assert row["checks_sha256"] == CHECKS_SHA256
        _sign(at)
        (row,) = at.session_state["vc_audit"]
        assert row["status"] == "final"
        assert row["acknowledged_flags"] == row["figure_check"]

    def test_line10_the_command_line_and_its_text_file(self, cli, capsys):
        code, stdout, (line,), _, (text,) = cli(
            fakes.reply([fakes.text_block(SEEDED)]), capsys)
        assert code == 0
        reason = "'EUR 6,000' matches no figure for COGS."
        assert reason in stdout
        written = text.read_text(encoding="utf-8")
        assert written.index(SEEDED) < written.index("FIGURES AND WORDS TO CHECK") < \
            written.index(reason)
        assert [f["text"] for f in line["figure_check"]] == ["EUR 6,000"]
        assert line["checks_sha256"] == CHECKS_SHA256
        assert line["model"] == fakes.SERVED and line["effort"] == "medium"

    def test_line11_no_figure_name_is_a_short_word(self):
        import config
        from src import figures
        from src.step1_data_loader import (
            _resolve_thresholds, available_periods, filter_to_period, load_pnl,
        )
        full = load_pnl(config.SAMPLE_DATA)
        names = set()
        for _, period in available_periods(full):
            run = figures.build(filter_to_period(full, period), _resolve_thresholds(None),
                                period=period)
            names |= {f.name.lower() for f in run.figures}
        assert not names & set(figures.SHORT_WORDS)
        assert "it" not in [n.lower() for n in figures.line_names("IT Infrastructure",
                                                                  "Technology")]
        assert figures.SHORT_WORDS == ("a", "an", "as", "at", "by", "in", "is", "it", "of",
                                       "on", "or", "the", "to")

    def test_the_check_never_changes_the_text(self, example):
        from src import figures
        text = example["commentary"]
        before = str(text)
        figures.check(text, figures.example_figures(example))
        assert text == before


# =============================================================================
# 9c: hashes
# =============================================================================

class Test9cHashes:
    def test_line12_one_hash_of_an_input_file(self):
        from src.hashing import file_sha256
        assert file_sha256(ROOT / "src" / "hashing.py") == HASHING_SHA256
        offenders = []
        places = [ROOT / "main.py", ROOT / "config.py"] + [
            p for folder in ("src", "streamlit_app", "scripts")
            for p in (ROOT / folder).rglob("*.py")]
        for path in places:
            rel = path.relative_to(ROOT).as_posix()
            if rel == "src/hashing.py" or not path.exists():
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if name in ("file_digest",) or (name == "new" and node.args and getattr(
                        node.args[0], "value", None) == "sha256"):
                    offenders.append(rel)
                if name == "sha256":
                    # A hash of a text is fine: its argument is the text, encoded
                    arg = node.args[0] if node.args else None
                    encoded = (isinstance(arg, ast.Call)
                               and getattr(arg.func, "attr", "") == "encode")
                    if not encoded:
                        offenders.append(rel)
        assert offenders == []

    def test_line13_a_sample_run_on_the_command_line(self, cli, capsys):
        code, _, (line,), _, _ = cli(fakes.reply([fakes.text_block(TEXT)]), capsys)
        assert code == 0
        assert line["input_files"] == INPUTS
        # input_hash, the hash of March's rows, keeps its meaning and its value
        assert line["input_hash"] == MARCH_ROWS_HASH

    def test_line13_the_page_gives_the_same_hashes(self, cli, capsys, monkeypatch):
        _, _, (line,), _, _ = cli(fakes.reply([fakes.text_block(TEXT)]), capsys)
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        (row,) = at.session_state["vc_audit"]
        assert row["input_files"] == line["input_files"] == INPUTS
        assert row["input_hash"] == line["input_hash"]

    def test_the_app_takes_no_upload(self):
        # 9c.3: P1 reads data/sample_pnl.csv and takes no upload, so every
        # hash of an input file is of a file on disk
        for path in APP_DIR.rglob("*.py"):
            assert "file_uploader" not in path.read_text(encoding="utf-8"), path

    def test_line14_one_byte_changes_only_its_own_hash(self, tmp_path):
        from src import lineage
        copies = []
        for name in ("sample_pnl.csv", "a_second_file.csv"):
            copy = tmp_path / name
            shutil.copyfile(ROOT / "data" / "sample_pnl.csv", copy)
            copies.append(copy)
        before = lineage.input_files(copies)
        assert list(before.values()) == list(INPUTS.values()) * 2
        target = copies[1]
        data = bytearray(target.read_bytes())
        data[-2] = data[-2] ^ 1
        target.write_bytes(bytes(data))
        after = lineage.input_files(copies)
        assert [k for k in before if before[k] != after[k]] == [lineage.path_key(target)]

    def test_line14_one_character_changes_only_the_signed_hash(self):
        from src import lineage
        signed = lineage.signoff_links(flags=[{"text": "x"}], input_files_used=INPUTS,
                                       signed_text=TEXT)
        other = lineage.signoff_links(flags=[{"text": "x"}], input_files_used=INPUTS,
                                      signed_text=TEXT.replace("COGS", "Cogs", 1))
        assert [k for k in signed if signed[k] != other[k]] == ["signed_text_sha256"]

    def test_the_signoff_record_links_it_up(self, monkeypatch):
        from src import lineage
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _sign(at)
        (row,) = at.session_state["vc_audit"]
        assert row["input_files"] == INPUTS
        assert row["signed_text_sha256"] == lineage.text_sha256(TEXT)
        assert row["acknowledged_flags"] == []

    def test_the_pdf_carries_the_hashes_and_the_flags(self):
        from src import figures, lineage
        from src.step3_output_writer import build_pdf_bytes
        from tests.test_pipeline import _pdf_text
        df, policy = _march()
        flags = figures.check(SEEDED, figures.build(df, policy, period="March 2026"))
        pdf = _pdf_text(build_pdf_bytes(
            SEEDED, df, [], 1, 1, "March 2026", "Valencia Operations",
            "2026-12-06T00:00:00+00:00", figure_flags=flags, input_files=INPUTS))
        for rel, sha in INPUTS.items():
            assert "{} SHA-256 {}".format(rel, lineage.short(sha)) in pdf
            assert sha not in pdf
        assert "FIGURES AND WORDS TO CHECK" in pdf
        assert "matches no figure for COGS" in pdf


# =============================================================================
# 9d: the lock files and CI
# =============================================================================

class Test9dSuiteAndCI:
    def test_line15_the_lock_files_are_exact_pins(self):
        pin = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*==[0-9][^\s;]*$")
        for name in ("requirements.txt", "requirements-dev.txt"):
            for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
                line = line.strip()
                assert (not line or line.startswith("#") or line.startswith("-r ")
                        or pin.match(line)), (name, line)

    def test_line16_ci_runs_on_both_pythons_without_secrets(self):
        workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        assert "python-version: [\"3.13\", \"3.14\"]" in workflow
        assert "permissions:\n  contents: read" in workflow
        assert "push:" in workflow and "pull_request:" in workflow
        assert "secrets" not in workflow
        assert "pip install -r requirements.txt -r requirements-dev.txt" in workflow


class Test9dTheRealKeyCheck:
    """The key gate's own format check, unpatched. The stand-in key never
    starts with a real key's prefix, and the autouse fixtures let it through
    key_gate only; here claude_client's function runs as the app runs it."""

    def test_the_prefix_is_pinned_by_its_parts(self):
        from streamlit_app.lib import claude_client
        assert claude_client.KEY_PREFIX == "-".join(("sk", "ant", ""))

    def test_the_real_check_accepts_a_whole_key_and_rejects_the_rest(self, monkeypatch):
        # The prefix is a stand-in, so no test key starts with the real one;
        # the function reads it at each call
        from streamlit_app.lib import claude_client
        monkeypatch.setattr(claude_client, "KEY_PREFIX", "stand-in-")
        check = claude_client.looks_like_anthropic_key
        assert check("stand-in-" + "x" * 90) is True
        assert check("  stand-in-" + "x" * 90 + "  ") is True
        # Too short with the right prefix (the length rule), the wrong
        # prefix, and no key at all
        for key in ("stand-in-x", "other-" + "x" * 90, "", None):
            assert not check(key), key


# =============================================================================
# 9e: the docs
# =============================================================================

class Test9eDocs:
    def test_line18_the_readme_says_what_changed(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        for said in ("claude-sonnet-5-5", "effort medium", "6 December 2026",
                     "Figures and words to check",
                     "flags for the reviewer and never blocks", "P7's check, byte for byte",
                     "Numbers spelt out in words are not read",
                     "A number binds to the nearest figure name in its clause",
                     '"EUR 15,000"', "need a favourable and an adverse movement",
                     "input_files", "signed_text_sha256",
                     "CI runs the suite on Python 3.13 and 3.14"):
            assert said in readme, said

    def test_line18_how_its_built_says_what_changed(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(APP_DIR / "views" / "how_its_built.py"),
                               default_timeout=60).run()
        assert not at.exception
        text = " ".join(" ".join(m.value for m in at.markdown).split())
        for said in ("claude-sonnet-5-5", "effort medium", "6 December 2026",
                     "Figures and words to check", "never blocks",
                     "P7's check, byte for byte", "Numbers spelt out in words are not read",
                     '"EUR 15,000"', "SHA-256", "Python 3.13 and 3.14"):
            assert said in text, said


# =============================================================================
# Section 7: the owner's live check (scripts/live_check.py), with fakes only
# =============================================================================

def _live_check():
    """scripts/live_check.py as a module; each test replaces its git calls."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "live_check", ROOT / "scripts" / "live_check.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git_says(branch="step11", head="1" * 40, changed=""):
    answers = {("rev-parse", "--abbrev-ref", "HEAD"): branch,
               ("rev-parse", "HEAD"): head,
               ("status", "--porcelain", "--untracked-files=no"): changed}
    return lambda *args: answers[args]


def _never_built():
    pytest.fail("a client was built")


LIVE_LINE_KEYS = {"app", "call", "model_asked", "model_served", "stop_reason", "effort",
                  "input_tokens", "output_tokens", "code", "flags", "input_files",
                  "text", "seconds"}
# The key prefix, by its parts, so no file in the branch holds it whole
KEY_PREFIX = "-".join(("sk", "ant"))


def _live_check_run(client, tmp_path, monkeypatch, ticks=None):
    """main() at the expected head with the fake client given: (lines, raw file).
    ticks, when given, are the clock's readings, in turn."""
    import dotenv
    from types import SimpleNamespace
    monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
    check = _live_check()
    monkeypatch.setattr(check, "_git", _git_says())
    monkeypatch.setattr(check, "build_client", lambda: client)
    if ticks is not None:
        clock = iter(ticks)
        monkeypatch.setattr(check, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    out = tmp_path / "results.jsonl"
    assert check.main(["--expect-head", "1" * 40, "--out", str(out)]) == 0
    raw = out.read_text(encoding="utf-8")
    return [json.loads(line) for line in raw.splitlines()], raw


class TestLiveCheckGates:
    @pytest.mark.parametrize("git, said", [
        (dict(branch="main"), "not step11"),
        (dict(head="2" * 40), "the head is"),
        (dict(changed=" M config.py"), "a tracked file has changed"),
    ], ids=["another branch", "another head", "a changed file"])
    def test_it_stops_before_anything_is_sent(self, git, said, tmp_path, monkeypatch,
                                              capsys):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says(**git))
        monkeypatch.setattr(check, "build_client", _never_built)
        out = tmp_path / "results.jsonl"
        assert check.main(["--expect-head", "1" * 40, "--out", str(out)]) == 2
        printed = capsys.readouterr().out
        assert "Nothing was sent" in printed and said in printed
        assert not out.exists()

    def test_the_results_file_sits_outside_the_clone(self, tmp_path, monkeypatch, capsys):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says())
        monkeypatch.setattr(check, "build_client", _never_built)
        assert check.main(["--expect-head", "1" * 40,
                           "--out", str(ROOT / "results.jsonl")]) == 2
        assert "inside the clone" in capsys.readouterr().out
        assert not (ROOT / "results.jsonl").exists()
        assert check.out_problem(tmp_path / "results.jsonl") is None

    def test_the_client_is_anthropics_api_with_no_retries(self, monkeypatch):
        check = _live_check()
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
        client = check.build_client()
        assert str(client.base_url).rstrip("/") == "https://api.anthropic.com"
        assert client.max_retries == 0
        monkeypatch.setenv("ANTHROPIC_API_KEY", "")
        with pytest.raises(SystemExit, match="Nothing was sent"):
            check.build_client()

    def test_it_names_no_model_and_reads_the_key_from_the_environment_only(self):
        source = (ROOT / "scripts" / "live_check.py").read_text(encoding="utf-8")
        assert "claude-" not in source
        assert source.count("ANTHROPIC_API_KEY") == 3
        assert 'os.environ.get("ANTHROPIC_API_KEY"' in source
        assert "getenv" not in source and "environ[" not in source

    def test_no_env_file_is_read(self, monkeypatch):
        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        _live_check()._no_env_file()
        assert dotenv.load_dotenv() is False


class TestLiveCheckLines:
    def test_one_line_for_the_commentary_with_its_text_and_no_key(self, tmp_path,
                                                                  monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        client = fakes.RecordingClient(fakes.reply([fakes.thinking_block(),
                                                    fakes.text_block(TEXT)]))
        lines, raw = _live_check_run(client, tmp_path, monkeypatch)
        # One line for the commentary, then Step 11's redrafts of it
        assert [l["call"] for l in lines] == ["commentary", "redraft",
                                              "redraft (instruction)"]
        assert len(client.requests) == 3
        assert set(client.requests[0]) == REQUEST_KEYS
        line = lines[0]
        assert set(line) == LIVE_LINE_KEYS
        assert (line["app"], line["call"], line["model_asked"], line["model_served"],
                line["stop_reason"], line["effort"], line["input_tokens"],
                line["output_tokens"], line["code"], line["flags"]) == (
            "P1", "commentary", "claude-sonnet-5-5", fakes.SERVED, "end_turn", "medium",
            1742, 612, None, [])
        assert line["input_files"] == INPUTS
        # The text the page and the command line show; never the thinking
        assert line["text"] == TEXT and "Stand-in reasoning" not in raw
        assert isinstance(line["seconds"], float) and line["seconds"] >= 0
        assert "stand-in" not in raw
        assert KEY_PREFIX not in raw and "request_id" not in raw

    def test_a_seeded_error_shows_in_the_line(self, tmp_path, monkeypatch):
        client = fakes.RecordingClient(fakes.reply([fakes.text_block(SEEDED)]))
        lines, raw = _live_check_run(client, tmp_path, monkeypatch)
        assert [flag["text"] for flag in lines[0]["flags"]] == ["EUR 6,000"]

    @pytest.mark.parametrize("name, outcome, code, shown", OUTCOMES[2:], ids=IDS[2:])
    def test_a_failure_is_one_line_with_its_code(self, name, outcome, code, shown,
                                                 tmp_path, monkeypatch):
        lines, raw = _live_check_run(fakes.RecordingClient(outcome), tmp_path, monkeypatch)
        assert len(lines) == 1
        assert lines[0]["code"] == code and lines[0]["flags"] is None
        assert lines[0]["input_files"] == INPUTS
        # A failure shows no text: the line's text is null
        assert lines[0]["text"] is None and "\"text\": null" in raw
        assert isinstance(lines[0]["seconds"], float)


class TestLiveCheck9g:
    """9g.2: each line gains the text the app shows (null for a failure) and
    the call's seconds; no line holds a request id or the key prefix."""

    def test_a_fake_replys_text_is_in_its_line(self, tmp_path, monkeypatch):
        shown = "EXECUTIVE SUMMARY\nA stand-in commentary of a few words."
        client = fakes.RecordingClient(fakes.reply([fakes.thinking_block(),
                                                    fakes.text_block(shown)]))
        lines, raw = _live_check_run(client, tmp_path, monkeypatch)
        assert lines[0]["text"] == shown

    def test_the_text_is_the_commentary_as_shown(self, tmp_path, monkeypatch):
        # The page and the command line show the commentary with its dashes
        # made plain; the line holds exactly that
        from src.step3_output_writer import _normalise_dashes
        written = "Revenue rose \u2014 strongly \u2013 in March."
        client = fakes.RecordingClient(fakes.reply([fakes.text_block(written)]))
        lines, _ = _live_check_run(client, tmp_path, monkeypatch)
        assert lines[0]["text"] == _normalise_dashes(written) == (
            "Revenue rose - strongly - in March.")

    @pytest.mark.parametrize("name, outcome, code, shown", OUTCOMES[2:], ids=IDS[2:])
    def test_a_failures_line_has_null_text(self, name, outcome, code, shown, tmp_path,
                                           monkeypatch):
        lines, raw = _live_check_run(fakes.RecordingClient(outcome), tmp_path, monkeypatch)
        assert lines[0]["code"] == code and lines[0]["text"] is None

    def test_seconds_to_one_decimal_place(self, tmp_path, monkeypatch):
        client = fakes.RecordingClient(fakes.reply([fakes.text_block(TEXT)]))
        lines, raw = _live_check_run(client, tmp_path, monkeypatch,
                                     ticks=[100.0, 112.34])
        assert lines[0]["seconds"] == 12.3 and '"seconds": 12.3' in raw

    def test_no_line_holds_a_request_id(self, tmp_path, monkeypatch):
        reply = fakes.reply([fakes.text_block(TEXT)])
        reply._request_id = "req_stand_in_0001"     # as the SDK's reply carries one
        lines, raw = _live_check_run(fakes.RecordingClient(reply), tmp_path, monkeypatch)
        assert "req_stand_in_0001" not in raw and "request_id" not in raw
        assert not any("request" in key for key in lines[0])

    def test_the_key_prefix_is_never_in_the_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "stand-in")
        lines, raw = _live_check_run(
            fakes.RecordingClient(fakes.reply([fakes.text_block(TEXT)])),
            tmp_path, monkeypatch)
        assert raw.count(KEY_PREFIX) == 0 and "stand-in" not in raw


# =============================================================================
# 9g.1: the short-output rule reads the words shown, not the output tokens
# =============================================================================

def _words(count):
    """A commentary of exactly count words, with no figure in it."""
    return " ".join(["steady"] * count)


# (words, output tokens, short): the verdict's cases. On claude-sonnet-5-5
# the output tokens include the thinking, so only the words can say short.
SHORT_CASES = [(40, 1500, True), (300, 1500, False), (40, 100, True)]
SHORT_IDS = ["40 words, 1,500 tokens", "300 words, 1,500 tokens", "40 words, 100 tokens"]
SHORT_REASON = "The commentary was unusually short: 40 words, under 150."


def _short_reply(words, tokens):
    return fakes.reply([fakes.thinking_block(), fakes.text_block(_words(words))],
                       output_tokens=tokens)


class Test9gShortOutput:
    def test_the_floor_and_the_word_rule(self):
        from src.step3_output_writer import LOW_WORD_FLOOR, is_short, word_count
        assert LOW_WORD_FLOOR == 150
        # A word is a whitespace-separated run with a letter or a digit in it
        assert word_count("## EXECUTIVE SUMMARY\n- COGS of EUR 480,000 (+14.3%) -- ok") == 8
        assert word_count("") == word_count(None) == 0
        assert is_short(_words(149)) and not is_short(_words(150))

    @pytest.mark.parametrize("words, tokens, short", SHORT_CASES, ids=SHORT_IDS)
    def test_the_shared_decision_reads_words(self, words, tokens, short):
        from src.step3_output_writer import compute_requires_review
        required, reasons = compute_requires_review([], "end_turn", _words(words))
        assert required is short
        assert reasons == ([SHORT_REASON] if short else [])

    @pytest.mark.parametrize("words, tokens, short", SHORT_CASES, ids=SHORT_IDS)
    def test_on_the_command_line(self, cli, capsys, words, tokens, short):
        exit_code, stdout, lines, _, _ = cli(_short_reply(words, tokens), capsys)
        assert exit_code == 0
        (line,) = lines
        assert line["output_tokens"] == tokens
        warned = "[WARN] The commentary is unusually short (40 words, under 150)."
        block = "The commentary is unusually short (40 words, under 150) - it may be"
        if short:
            assert warned in stdout and block in stdout
            assert "Reason: " + SHORT_REASON in stdout
            assert line["requires_review"] is True
        else:
            # Not required for this reason: no short warning, no short reason;
            # March's data flags still require review, as they always have
            assert "unusually short" not in stdout
            assert line["requires_review"] is True and line["flags_raised"]

    @pytest.mark.parametrize("words, tokens, short", SHORT_CASES, ids=SHORT_IDS)
    def test_on_the_page(self, monkeypatch, words, tokens, short):
        at, _ = _live(_short_reply(words, tokens), monkeypatch)
        shown = _live_markdown(at)
        row = at.session_state["vc_audit"][0]
        assert row["output_tokens"] == tokens
        assert ("- " + SHORT_REASON in shown) is short
        if not short:
            assert not any("unusually short" in value for value in shown)
        assert row["requires_review"] is True     # March's data flags, as today

    def test_the_stored_worked_example_is_as_today(self, example):
        from src.step3_output_writer import compute_requires_review, word_count
        # 635 words, well over the floor: only the data flags ask for review,
        # as the stored audit line recorded
        assert word_count(example["commentary"]) == 635
        assert compute_requires_review(
            example["flags"], example["stop_reason"], example["commentary"]) == (
            True, ["Data flags were raised for this period."])
        assert example["requires_review"] is True

    def test_the_stored_worked_example_on_the_page(self, monkeypatch):
        at = _page(fakes.RecordingClient(fakes.reply([fakes.text_block(TEXT)])),
                   monkeypatch)
        shown = [m.value for m in at.tabs[0].markdown]
        assert "- Data flags were raised for this period." in shown
        assert not any("unusually short" in value for value in shown)


# =============================================================================
# 9g.3: the words that were no longer true
# =============================================================================

def _prose(path):
    """A page's or README's words with adjacent string literals joined and
    whitespace collapsed, so a phrase split across source lines is found."""
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"[\"']\s*\n\s*[\"']", "", text)
    return " ".join(text.split()).lower()


class Test9gWords:
    def test_no_page_or_readme_says_it_does_not_check_the_numbers(self):
        places = [ROOT / "README.md"] + sorted(APP_DIR.rglob("*.py"))
        found = [path.relative_to(ROOT).as_posix() for path in places
                 if "does not check the numbers" in _prose(path)]
        assert found == []
        home = _prose(APP_DIR / "Home.py")
        assert ("a figure check flags any number or direction word in its wording "
                "that the figures do not support. it never blocks, and signing "
                "acknowledges every flag.") in home

    def test_the_readme_review_list_is_the_decisions_conditions(self):
        from src.step3_output_writer import (
            LOW_WORD_FLOOR, compute_requires_review, word_count,
        )
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        section = readme.split("## Human review", 1)[1].split("\n## ", 1)[0]
        bullets = [" ".join(b.split()) for b in
                   re.findall(r"^- \*\*(.+?)(?=^- |^\s*$)", section, re.M | re.S)]
        assert len(bullets) == 2, bullets
        flags_said, short_said = bullets
        assert flags_said.startswith("One or more data flags were raised")
        assert short_said.startswith("The commentary is short")
        floor = int(re.search(r"under (\d+) words", short_said).group(1))
        assert floor == LOW_WORD_FLOOR
        # Each condition the README lists trips the decision, with its reason;
        # with neither, nothing does
        long_text, short_text = _words(floor), _words(floor - 1)
        assert compute_requires_review(["a data flag"], "end_turn", long_text) == (
            True, ["Data flags were raised for this period."])
        assert compute_requires_review([], "end_turn", short_text) == (
            True, ["The commentary was unusually short: {} words, under {}.".format(
                word_count(short_text), floor)])
        assert compute_requires_review([], "end_turn", long_text) == (False, [])
        # A reply cut off is never shown, so it never reaches the decision
        said = " ".join(section.split())
        assert ("A reply cut off at max tokens is never shown: the run stops with the "
                "`reply_cut_off` line, and no commentary or PDF is written.") in said
        assert "200 tokens" not in said and "truncated" not in said

    def test_a_reply_cut_off_writes_nothing(self, cli, capsys):
        cut = fakes.reply([fakes.thinking_block()], stop_reason="max_tokens",
                          output_tokens=16000)
        exit_code, stdout, lines, _, texts = cli(cut, capsys)
        assert exit_code == 1 and lines == [] and texts == []
        assert "HUMAN REVIEW REQUIRED" not in stdout

    def test_how_it_works_says_words(self):
        said = _prose(APP_DIR / "views" / "how_it_works.py")
        assert "unusually short (under 150 words)" in said
        assert "a reply cut off at the token limit is never shown" in said
        assert "truncated" not in said


# =============================================================================
# 9h.1: claims from the measured run, never typed by hand
# =============================================================================

# The owner's live check, as the verdict's section 2 table gives it: since
# Step 10e, the Step 10 check of 13 December 2026
LIVE_CHECK = {"date": "13 December 2026", "model": "claude-sonnet-5-5",
              "input_tokens": 1474, "output_tokens": 1321, "seconds": 9.2}
LIVE_SENTENCE = ("On the sample, a run on 13 December 2026 used 1,474 input and "
                 "1,321 output tokens (thinking included), about 1.6 US cents at "
                 "claude-sonnet-5-5's rates, and the model took 9.2 seconds.")
# A cost or time figure: US cents, a sub-unit amount of money, or seconds
COST_OR_TIME = re.compile(r"US cents|\d\s*cents?\b|(?:EUR|USD|US\$|\$|\u20ac)\s?0\.\d|"
                          r"\d+(?:\.\d+)?\s*seconds?\b", re.IGNORECASE)


def _rebuilt(entry, what="a run"):
    """The cost and time sentence, rebuilt here from a live check's entry and
    config.py's rates: the cents exact in Decimal, rounded half up to one
    decimal place; the seconds as measured, to one decimal place."""
    from decimal import ROUND_HALF_UP, Decimal
    from config import MODEL_RATES_USD_PER_MTOK
    rate_in, rate_out = MODEL_RATES_USD_PER_MTOK[entry["model"]]
    cents = ((Decimal(entry["input_tokens"]) * Decimal(str(rate_in))
              + Decimal(entry["output_tokens"]) * Decimal(str(rate_out)))
             / Decimal(10000)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return ("On the sample, {} on {} used {:,} input and {:,} output tokens "
            "(thinking included), about {} US cents at {}'s rates, and the model "
            "took {:.1f} seconds.".format(what, entry["date"], entry["input_tokens"],
                                          entry["output_tokens"], cents, entry["model"],
                                          entry["seconds"]))


def _source(path):
    """A page's or README's text with adjacent string literals joined and
    whitespace collapsed, case kept."""
    text = re.sub(r"[\"']\s*\n\s*[\"']", "", path.read_text(encoding="utf-8"))
    return " ".join(text.split())


def _no_other_cost_or_time_figure(built, rendered):
    """Every page's source and the README hold no cost or time figure but the
    built sentences (lib/cost.py is the builder itself), and neither does
    the rendered text given."""
    # The scan finds the kinds of line Step 9 typed by hand
    for typed in ("costs about 1.9 US cents", "costs about 2 US cents",
                  "Approximately EUR 0.02.", "Under 15 seconds."):
        assert COST_OR_TIME.search(typed), typed
    places = [ROOT / "README.md"] + [path for path in sorted(APP_DIR.rglob("*.py"))
                                     if path != APP_DIR / "lib" / "cost.py"]
    found = {}
    for path in places:
        said = _source(path)
        if path.name == "README.md":
            # A README is static, so a built sentence there is text (P1's test
            # holds it to the sentence built now). A page builds its sentence,
            # so a copy typed on a page is found.
            for sentence in built:
                said = said.replace(sentence, "")
        hits = COST_OR_TIME.findall(said)
        if hits:
            found[path.relative_to(ROOT).as_posix()] = hits
    assert found == {}
    for value in rendered:
        for sentence in built:
            value = value.replace(sentence, "")
        assert not COST_OR_TIME.search(value), value


def _home_markdown():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(str(APP_DIR / "Home.py"), default_timeout=180).run()
    assert not at.exception
    return [m.value for m in at.markdown]


class Test9hClaimsFromTheMeasuredRun:
    def test_live_check_is_the_measured_run(self):
        import config
        assert config.LIVE_CHECK == LIVE_CHECK

    def test_the_sentence_is_rebuilt_from_live_check_and_the_rates(self):
        import config
        from streamlit_app.lib.cost import live_check_cents, live_check_sentence
        assert str(live_check_cents(config.LIVE_CHECK)) == "1.6"
        assert live_check_sentence(config.LIVE_CHECK) == _rebuilt(config.LIVE_CHECK)
        assert _rebuilt(config.LIVE_CHECK) == LIVE_SENTENCE

    def test_the_cents_round_half_up_at_one_place(self):
        """The rule in all five apps: the cents exact in Decimal, then half up
        to one decimal place. 1,250 input tokens at USD 2 per million are
        exactly 0.25 US cents: half up gives 0.3, half to even would give 0.2."""
        from decimal import Decimal
        import config
        from streamlit_app.lib.cost import live_check_cents, live_check_sentence
        half = dict(config.LIVE_CHECK, input_tokens=1250, output_tokens=0)
        assert live_check_cents(half) == Decimal("0.3")
        assert live_check_cents(dict(half, input_tokens=1249)) == Decimal("0.2")
        assert "about 0.3 US cents" in live_check_sentence(half)
        assert live_check_sentence(half) == _rebuilt(half)

    def test_the_home_page_gives_the_built_sentence(self):
        import config
        built = _rebuilt(config.LIVE_CHECK)
        shown = [v for v in _home_markdown() if built in v]
        assert len(shown) == 1
        assert ("each run bills your own Anthropic account a small amount; the tool "
                "shows an estimate for every run. " + built + " The key is used only "
                "for your session") in shown[0]

    def test_the_readme_holds_exactly_the_built_sentence(self):
        import config
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        said = " ".join(readme.split())
        built = _rebuilt(config.LIVE_CHECK)
        assert said.count(built) == 1
        assert "**Time and API cost per run:** " + built in said
        # The typed lines are gone
        for typed in ("Under 15 seconds", "under 15 seconds", "EUR 0.02",
                      "**Time per run:**", "**API cost per run:**"):
            assert typed not in said, typed

    def test_no_other_cost_or_time_figure_on_a_page_or_in_the_readme(self):
        import config
        _no_other_cost_or_time_figure([_rebuilt(config.LIVE_CHECK)], _home_markdown())
        assert "1.9 US cents" not in _source(APP_DIR / "Home.py")


# =============================================================================
# 9h.2: figures as the prompt writes them
# =============================================================================

def _half_march():
    """March with COGS's actual at an exact half, 480,000.50: the prompt
    writes it half to even, as 480,000; the check alone would round it half
    up, to 480,001."""
    df, policy = _march()
    half = df.copy()
    half.loc[half["account"] == "COGS", "actual"] = 480000.5
    return half, policy


class Test9hFiguresAsThePromptWritesThem:
    def test_the_prompt_writes_half_to_even(self):
        from src.step2_ai_engine import build_prompt
        df, _ = _half_march()
        _, prompt = build_prompt(df, [], "March 2026", "Valencia Operations")
        assert "COGS | Actual: \u20ac480,000 |" in prompt

    def test_a_figure_written_as_the_prompt_writes_it_gives_no_flag(self):
        from src import figures
        df, policy = _half_march()
        run = figures.build(df, policy, period="March 2026")
        assert _flags_of("COGS was EUR 480,000 in March.", run) == []
        assert _flags_of("COGS was EUR 480,001 in March.", run) == []

    def test_without_the_prompts_value_it_would_be_flagged(self):
        from decimal import Decimal
        from src import figures
        from src.checks import check_text
        df, policy = _half_march()
        run = figures.build(df, policy, period="March 2026")
        kept = [f for f in run.figures if f.value != Decimal("480000")]
        assert [(f.text, f.figure) for f in check_text(
            "COGS was EUR 480,000 in March.", kept, currency=run.currency,
            labels=run.labels)] == [("EUR 480,000", "COGS")]

    def test_only_an_exact_half_adds_a_figure(self):
        from decimal import Decimal
        from src.checks import MONEY, PERCENT
        from src.figures import PROMPT_MONEY_FORMAT, _values
        assert PROMPT_MONEY_FORMAT == ".0f"
        assert _values(480000.5, MONEY, 2) == (Decimal("480000.5"), Decimal("480000"))
        assert _values(-60000.5, MONEY, 2) == (Decimal("-60000.5"), Decimal("-60000"))
        assert _values(480001.5, MONEY, 2) == (Decimal("480001.5"),)
        assert _values(480000, MONEY, 2) == (Decimal("480000"),)
        assert _values(12.5, PERCENT, 4) == (Decimal("12.5"),)

    def test_the_stored_examples_flags_do_not_change(self, example):
        from src import figures
        assert _flags_of(example["commentary"], figures.example_figures(example)) == (
            EXAMPLE_FLAGS)
