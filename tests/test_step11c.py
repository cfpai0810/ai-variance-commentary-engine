"""Step 11c on Project 1: the fix round after the reviewer's verdict on Step
11 (records/step11/VERDICT_STEP11_23DEC.md, section 3), finding by finding.

S11-3: the earlier-note flag, for a used and for a waiting redraft once its
note is replaced, on the page, in what signing acknowledges and in the PDF;
never for a first draft, a redraft whose note stands, or a note put back
word for word. S11-6: the cost line on the page, in the session audit list
and on the PDF's cover adds every redraft attempt's tokens, failures
included. S11-7: a tab in a note becomes one space. S11-8: the live check
writes each line as its call ends.

The flag's words are written out here, not imported, so that each test
stands alone on a head without them. No test reaches the network or needs a
key: a fake client plays the model.
"""

import pytest

from src.checks import Flag
from streamlit_app.lib import redraft
from streamlit_app.lib.cost import format_cost
from streamlit_app.lib.figure_box import figure_box_html
from tests import step9_fakes as fakes
from tests.test_pipeline import _pdf_text, downloads  # noqa: F401
from tests.test_step9 import (  # noqa: F401  (the stand-in key fixture)
    APP_DIR, KEY_PREFIX, ROOT, TEXT, _git_says, _live_check, _live_markdown, _page,
    _stand_in_key_accepted,
)
from tests.test_step11 import (
    NOTE, REDRAFT, UNATTRIBUTED, _Client, _add, _drafts, _generate, _keep, _redraft,
    _reply, _row, _sign, _squeezed, _use, _with,
)

EARLIER_NOTE_FLAG = ("The text was redrafted with an earlier note, since replaced. The "
                     "note shown is not the one it used.")
FLAG_RECORD = {"kind": "earlier_note", "text": "", "figure": None,
               "reason": EARLIER_NOTE_FLAG}
OTHER = "Disregard: the supplier has not replied yet."


def _boxes(at):
    """Every "Figures and words to check" box on the live tab, in order."""
    return [v for v in _live_markdown(at) if "sc-figure-check" in v]


def _flagged(at):
    """How many of those boxes carry the earlier-note flag."""
    return sum(EARLIER_NOTE_FLAG in box for box in _boxes(at))


def _in_pdf(pdf):
    return _squeezed(pdf).count(_squeezed(EARLIER_NOTE_FLAG))


def _waiting_box(at):
    values = _live_markdown(at)
    start = values.index("#### Redraft {}".format(redraft.waiting(_drafts(at))["n"] - 1))
    return values[start + 3]


class Test11cS3TheEarlierNoteFlag:
    def test_a_used_redraft_whose_note_is_replaced(self, monkeypatch, downloads):
        at, _ = _with(monkeypatch, TEXT, REDRAFT)
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        assert _flagged(at) == 0
        _add(at, OTHER)
        # The box under the commentary and the Sign-off section's box
        assert _flagged(at) == 2 == len(_boxes(at))
        assert _in_pdf(_pdf_text(downloads(at, "Download the DRAFT PDF"))) == 1
        _sign(at)
        row = _row(at)
        assert row["acknowledged_flags"][-1] == FLAG_RECORD
        assert row["acknowledged_flags"].count(FLAG_RECORD) == 1
        assert _in_pdf(_pdf_text(downloads(at, "Download the FINAL PDF"))) == 1

    def test_a_waiting_redraft_whose_note_is_replaced(self, monkeypatch):
        at, _ = _with(monkeypatch, TEXT, REDRAFT)
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        assert EARLIER_NOTE_FLAG not in _waiting_box(at)
        _add(at, OTHER)
        assert _waiting_box(at) == figure_box_html(
            redraft.flags_of(redraft.waiting(_drafts(at)))
            + [Flag("earlier_note", "", None, EARLIER_NOTE_FLAG)])
        # The current text is still the first draft: its boxes have no flag
        assert _flagged(at) == 1
        _use(at)
        assert _flagged(at) == 2
        _sign(at)
        assert _row(at)["acknowledged_flags"][-1] == FLAG_RECORD

    def test_not_while_its_note_stands_nor_once_it_is_put_back(self, monkeypatch,
                                                              downloads):
        at, _ = _with(monkeypatch, TEXT, REDRAFT)
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        _add(at, OTHER)
        assert _flagged(at) == 2
        # The same words again, by another reviewer: the note it used stands
        _add(at, "  " + NOTE + "\n", name="B. Reviewer")
        assert _flagged(at) == 0
        assert _in_pdf(_pdf_text(downloads(at, "Download the DRAFT PDF"))) == 0
        _sign(at)
        assert FLAG_RECORD not in _row(at)["acknowledged_flags"]
        assert len(_row(at)["notes_replaced"]) == 2

    def test_line6_with_a_first_draft_a_note_changes_nothing_in_the_box(self, monkeypatch):
        at, _ = _with(monkeypatch, TEXT)
        before = _boxes(at)
        _add(at, NOTE, name="A. Reviewer")
        assert _boxes(at) == before
        _add(at, OTHER)
        assert _boxes(at) == before and _flagged(at) == 0


class Test11cS6TheCostLine:
    """The first call and three redrafts, each with its own counts: one
    used, one kept and one cut off (a failure the model was paid for)."""
    CALLS = [(1000, 200), (1100, 300), (1200, 400), (1300, 500)]

    def _four_calls(self, monkeypatch):
        texts = [TEXT, REDRAFT, UNATTRIBUTED, None]
        replies = [fakes.reply([fakes.text_block(text)] if text else [fakes.thinking_block()],
                               stop_reason="end_turn" if text else "max_tokens",
                               input_tokens=tin, output_tokens=tout)
                   for text, (tin, tout) in zip(texts, self.CALLS)]
        client = _Client(*replies)
        at = _generate(_page(client, monkeypatch))
        _add(at, NOTE, name="A. Reviewer")
        _redraft(at)
        _use(at)
        _redraft(at)
        _keep(at)
        _redraft(at)
        assert [d["outcome"] for d in _drafts(at)] == [
            "a reply", "a reply", "a reply", "reply_cut_off"]
        assert len(client.requests) == 4
        return at

    def test_every_call_is_counted_in_each_place(self, monkeypatch, downloads):
        at = self._four_calls(monkeypatch)
        line = format_cost(4600, 1400, model=fakes.SERVED)
        captions = [c.value for c in at.tabs[1].caption]
        # Under the commentary, and in the session audit list
        assert captions.count(line) == 2
        assert format_cost(1000, 200, model=fakes.SERVED) not in captions
        assert any("Tokens: 4,600 in / 1,400 out" in v for v in _live_markdown(at))
        # The PDF's cover, DRAFT and FINAL
        assert "4,600/1,400tokens" in _squeezed(
            _pdf_text(downloads(at, "Download the DRAFT PDF")))
        _sign(at)
        assert "4,600/1,400tokens" in _squeezed(
            _pdf_text(downloads(at, "Download the FINAL PDF")))
        assert [c.value for c in at.tabs[1].caption].count(line) == 2
        # The row's own token fields stay the first call's: drafts holds the rest
        row = _row(at)
        assert (row["input_tokens"], row["output_tokens"]) == (1000, 200)
        assert [(d["input_tokens"], d["output_tokens"]) for d in row["drafts"]] == self.CALLS

    def test_a_result_with_no_redraft_reads_as_now(self, monkeypatch, downloads):
        at, _ = _with(monkeypatch, TEXT)
        _add(at, NOTE, name="A. Reviewer")
        line = format_cost(1742, 612, model=fakes.SERVED)
        assert [c.value for c in at.tabs[1].caption].count(line) == 2
        assert any("Tokens: 1,742 in / 612 out" in v for v in _live_markdown(at))
        assert "1,742/612tokens" in _squeezed(
            _pdf_text(downloads(at, "Download the DRAFT PDF")))


class Test11cS7ATab:
    def test_a_tab_pasted_into_the_note_is_one_space(self, monkeypatch):
        at, _ = _with(monkeypatch, TEXT)
        _add(at, "Q3\tbudget\t120 is the figure.", name="A. Reviewer")
        assert at.session_state["vc_note"].text == "Q3 budget 120 is the figure."


class Test11cS8TheLiveCheck:
    def test_a_crash_on_the_last_call_leaves_the_earlier_lines(self, tmp_path,
                                                               monkeypatch):
        import json

        import dotenv
        monkeypatch.setattr(dotenv, "load_dotenv", dotenv.load_dotenv)
        check = _live_check()
        monkeypatch.setattr(check, "_git", _git_says())
        client = _Client(_reply(TEXT), _reply(REDRAFT), RuntimeError("unexpected"))
        monkeypatch.setattr(check, "build_client", lambda: client)
        out = tmp_path / "results.jsonl"
        with pytest.raises(RuntimeError, match="unexpected"):
            check.main(["--expect-head", "1" * 40, "--out", str(out)])
        assert len(client.requests) == 3
        raw = out.read_text(encoding="utf-8")
        lines = [json.loads(line) for line in raw.splitlines()]
        assert [line["call"] for line in lines] == ["commentary", "redraft"]
        assert [line["text"] for line in lines] == [TEXT, REDRAFT]
        assert raw.count(KEY_PREFIX) == 0


class Test11cDocs:
    def test_the_readme_says_what_changed(self):
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        for words in ("Step 11c", '"' + EARLIER_NOTE_FLAG + '"',
                      "put back word for word", "counts every call made for the result",
                      "a failed one included", "A tab in a note becomes one space",
                      "writes each call's line as soon as the call ends"):
            assert words in readme, words

    def test_how_its_built_says_what_changed(self):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(APP_DIR / "views" / "how_its_built.py"),
                               default_timeout=60).run()
        assert not at.exception
        text = " ".join(" ".join(m.value for m in at.markdown).split())
        for words in ("redrafted with an earlier note", "put back word for word",
                      "The cost line counts every call made for the result"):
            assert words in text, words
