"""Step 11 on Project 1: the reviewer's note on the live result of the
Variance commentary page, line by line (the brief's section 6).

Stage 1, the note: the section between the commentary with its box and the
Sign-off section; the refusals and the cleaning on the page; the saved note
with its line; the sign-off record (reviewer_note, signed_note_sha256,
notes_replaced); a note clears nothing; the note in the DRAFT and the FINAL
PDF, once; read only after sign-off; a new result has no note.

No test reaches the network or needs a key: a fake client plays the model.
"""

import hashlib

from src import lineage
from src.review_note import (
    NOTE_EMPTY_REFUSAL, NOTE_HEADING, NOTE_LIMIT, NOTE_MEANS, NOTE_NAME_REFUSAL,
    NOTE_SIGNED_REFUSAL, clean_note,
)
from src.signoff import when_text
from streamlit_app.lib.figure_box import figure_box_html
from streamlit_app.lib.note_box import note_html
from tests import step9_fakes as fakes
from tests.test_pipeline import _pdf_text, _signoff_section, downloads  # noqa: F401
from tests.test_step9 import (  # noqa: F401  (the stand-in key fixture)
    ROOT, SEEDED, TEXT, _live, _live_markdown, _stand_in_key_accepted,
)

# The shared parts, the same bytes in all five projects (section 2)
SHARED = {
    "src/review_note.py":
        "0928d09a595311a625f48fc05a2d217dd31486831ff66c8c566b5b3bc86c9629",
    "tests/test_review_note.py":
        "b2fc1e7fbb597ed82eae8f2a0832a380c01b65b1d9751b9a15de385ed2485a3d",
    "src/lineage.py":
        "b3af93b4a8d261c982bc81f8d18db9fda561811609c445af54d0a0d94958f599",
    "streamlit_app/lib/note_box.py":
        "667b6f5cab32e1dcac8d3ca1a060ffefc20744d3d30ea4c0309c4154fffd67b7",
}
NOTE = ("The Product R&D overspend is the prototype build the board approved in "
        "February; it was not in the original budget.")
HEADING = "#### " + NOTE_HEADING
REFUSALS = (NOTE_NAME_REFUSAL, NOTE_EMPTY_REFUSAL, NOTE_SIGNED_REFUSAL)


def _generate(at):
    next(b for b in at.button if b.label == "Generate commentary").click().run()
    assert not at.exception, at.exception
    return at


def _name(at, name):
    at.text_input(key="vc_reviewer").input(name).run()


def _add(at, text, name=None):
    """Writes the note (set_value, so a note over the limit still reaches the
    page) and presses Add note."""
    if name is not None:
        _name(at, name)
    at.text_area(key="vc_note_text").set_value(text).run()
    at.button(key="vc_add_note").click().run()
    assert not at.exception, at.exception


def _sign(at, name=None):
    if name is not None:
        _name(at, name)
    at.text_input(key="vc_sign").input("SIGN").run()
    at.button(key="vc_signoff").click().run()
    assert not at.exception, at.exception


def _note_section(at):
    """The Reviewer's note section's markdown, from its heading to Sign-off."""
    values = _live_markdown(at)
    return values[values.index(HEADING):values.index("#### Sign-off")]


def _note_refusals(at):
    return [w.value for w in at.tabs[1].warning if w.value in REFUSALS]


def _captions(at):
    return [c.value for c in at.tabs[1].caption]


def _squeezed(text):
    return "".join(text.split())


def _row(at, n=0):
    return at.session_state["vc_audit"][n]


class Test11Shared:
    def test_line1_the_shared_files_are_the_series_bytes(self):
        for rel, sha in SHARED.items():
            assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == sha, rel


class Test11Stage1TheNote:
    def test_the_section_sits_between_the_box_and_signoff(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(SEEDED)]), monkeypatch)
        values = _live_markdown(at)
        box = figure_box_html(at.session_state["vc_result"]["figure_flags"])
        assert values.index(box) < values.index(HEADING) < values.index("#### Sign-off")
        assert _note_section(at) == [HEADING, NOTE_MEANS]
        (area,) = at.tabs[1].text_area
        assert (area.key, area.label, area.max_chars, area.value) == (
            "vc_note_text", "Note", NOTE_LIMIT, "")
        button = at.button(key="vc_add_note")
        assert button.label == "Add note" and not button.disabled
        assert NOTE_SIGNED_REFUSAL not in _captions(at)

    def test_line3_the_refusals_on_the_page(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        # No name, then a name of control characters only
        for name in ("", "\x07\x1b "):
            _add(at, NOTE, name=name)
            assert _note_refusals(at) == [NOTE_NAME_REFUSAL]
            assert "vc_note" not in at.session_state
        # An empty note, then one of control characters only
        for text in ("   \n  ", "\x00\x07\x1b"):
            _add(at, text, name="A. Reviewer")
            assert _note_refusals(at) == [NOTE_EMPTY_REFUSAL]
            assert "vc_note" not in at.session_state
        assert "reviewer_note" not in _row(at) and "notes_replaced" not in _row(at)
        assert _note_section(at) == [HEADING, NOTE_MEANS]

    def test_line3_the_cleaning_on_the_page(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        raw = "  \x07Line one\n\nLine\ttwo \x1b  "
        _add(at, raw, name="A. Reviewer")
        note = at.session_state["vc_note"]
        assert note.text == clean_note(raw) == "Line one\n\nLinetwo"
        assert not _note_refusals(at)
        # A note over the limit is cut at NOTE_LIMIT characters
        _add(at, "x" * (NOTE_LIMIT + 1))
        assert at.session_state["vc_note"].text == "x" * NOTE_LIMIT

    def test_line4_a_saved_note_shows_under_the_heading_with_its_line(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _add(at, NOTE, name="A. Reviewer")
        note = at.session_state["vc_note"]
        assert (note.by, note.text) == ("A. Reviewer", NOTE)
        assert note.line == "Added by A. Reviewer on {}.".format(when_text(note.at))
        assert _note_section(at) == [HEADING, NOTE_MEANS, note_html(note)]
        shown = note_html(note)
        assert "R&amp;D" in shown and note.line in shown

    def test_line5_the_record_with_a_note_and_a_replaced_note(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _add(at, "A first note.", name="A. Reviewer")
        first = at.session_state["vc_note"]
        assert _row(at)["reviewer_note"] == first.record()
        assert _row(at)["notes_replaced"] == []
        _add(at, NOTE)
        note = at.session_state["vc_note"]
        assert _note_section(at) == [HEADING, NOTE_MEANS, note_html(note)]
        assert _row(at)["notes_replaced"] == [first.record()]
        _sign(at)
        row = _row(at)
        assert row["status"] == "final"
        assert row["reviewer_note"] == note.record() == {
            "text": NOTE, "by": "A. Reviewer", "at": note.at.isoformat(),
            "sha256": lineage.text_sha256(NOTE)}
        assert row["signed_note_sha256"] == lineage.text_sha256(NOTE)
        assert row["notes_replaced"] == [first.record()]
        assert row["signed_text_sha256"] == lineage.text_sha256(TEXT)

    def test_line5_without_a_note_both_are_null(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _sign(at, "A. Reviewer")
        row = _row(at)
        assert row["status"] == "final"
        assert row["reviewer_note"] is None and row["signed_note_sha256"] is None
        assert row["notes_replaced"] == []

    def test_line6_a_note_clears_nothing(self, monkeypatch):
        def run(with_note):
            at, _ = _live(fakes.reply([fakes.text_block(SEEDED)]), monkeypatch)
            result = at.session_state["vc_result"]
            assert result["flags"] and result["figure_flags"]
            if with_note:
                _add(at, "This explains the COGS flag and the Product overspend.",
                     name="A. Reviewer")
                assert "vc_note" in at.session_state
            else:
                _name(at, "A. Reviewer")
            section = _signoff_section(at)
            _sign(at)
            row = _row(at)
            return section, row["acknowledged_flags"], row["acknowledged_at_sign_off"]

        without, with_note = run(False), run(True)
        assert with_note == without
        assert without[1] and without[2]

    def test_line7_the_pdf_holds_the_note_once_in_draft_and_final(self, monkeypatch,
                                                                  downloads):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        draft = _pdf_text(downloads(at, "Download the DRAFT PDF"))
        assert NOTE_HEADING.upper() not in draft
        _add(at, NOTE + "\nA second line.", name="Zo\u00eb \u674e")
        note = at.session_state["vc_note"]
        line = "Added by Zo\u00eb ? on {}.".format(when_text(note.at))
        said = " ".join(note.text.split())

        def holds_it_once(pdf):
            # The PDF draws "R&D" in three runs, so the words are compared
            # without their spaces
            for part in (NOTE_HEADING.upper(), said, line):
                assert _squeezed(pdf).count(_squeezed(part)) == 1, part
            pdf = _squeezed(pdf)
            said_, line_ = _squeezed(said), _squeezed(line)
            assert (pdf.index("LINEITEMCOMMENTARY")
                    < pdf.index(_squeezed(NOTE_HEADING.upper()))
                    < pdf.index(said_) < pdf.index(line_) < pdf.index("DATAFLAGS"))

        draft = _pdf_text(downloads(at, "Download the DRAFT PDF"))
        assert "DRAFT: not signed off" in draft
        holds_it_once(draft)
        _sign(at)
        final = _pdf_text(downloads(at, "Download the FINAL PDF"))
        assert "FINAL: signed off by Zo\u00eb ?" in final
        holds_it_once(final)

    def test_line8_after_signoff_the_note_cannot_change(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _add(at, NOTE, name="A. Reviewer")
        note = at.session_state["vc_note"]
        _sign(at)
        # Read only: the note stands, the box to write one is gone, and Add
        # note is disabled with the refusal as its caption
        assert _note_section(at) == [HEADING, NOTE_MEANS, note_html(note)]
        assert not at.tabs[1].text_area
        assert at.button(key="vc_add_note").disabled
        assert _captions(at).count(NOTE_SIGNED_REFUSAL) == 1
        # And the rule refuses a press that lands anyway
        at.button(key="vc_add_note").click().run()
        assert not at.exception
        assert _note_refusals(at) == [NOTE_SIGNED_REFUSAL]
        assert at.session_state["vc_note"] is note
        assert _row(at)["reviewer_note"] == note.record()
        assert _row(at)["notes_replaced"] == []

    def test_line9_a_new_result_has_no_note(self, monkeypatch):
        at, _ = _live(fakes.reply([fakes.text_block(TEXT)]), monkeypatch)
        _add(at, NOTE, name="A. Reviewer")
        note = at.session_state["vc_note"]
        _generate(at)
        assert "vc_note" not in at.session_state
        assert _note_section(at) == [HEADING, NOTE_MEANS]
        assert at.text_area(key="vc_note_text").value == ""
        assert at.text_input(key="vc_reviewer").value == "A. Reviewer"
        new, old = at.session_state["vc_audit"]
        assert "reviewer_note" not in new
        assert old["reviewer_note"] == note.record()
        # Signed, then a new result: the same
        _add(at, "A note on the second run.")
        _sign(at)
        _generate(at)
        assert "vc_note" not in at.session_state
        assert _note_section(at) == [HEADING, NOTE_MEANS]
        rows = at.session_state["vc_audit"]
        assert [r.get("reviewer_note", {}).get("text") if r.get("reviewer_note") else None
                for r in rows] == [None, "A note on the second run.", NOTE]


class TestEverything:
    def test_no_key_prefix_in_this_file(self):
        prefix = "-".join(("sk", "ant"))
        assert prefix not in (ROOT / "tests" / "test_step11.py").read_text(encoding="utf-8")
