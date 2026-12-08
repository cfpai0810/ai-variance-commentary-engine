"""The owner's live check (Step 9, section 7; Step 10d): the app's model
path, once, on the sample, with the owner's own key.

    python scripts/live_check.py --expect-head <step10 head> --out <results.jsonl>

It writes the March commentary, as python main.py does, through
src/model_call.py, the one function that makes the app's model calls. The
prompt is Step 10a's: it gives the variance of a LARGE_VARIANCE row.

For the call it writes one JSON line to --out: the model asked for and the
model served, the stop reason, the effort, the input and output tokens, the
failure code if any, the figure check's flags on the commentary, the input
files' SHA-256, the text (exactly the commentary the app would show, or null
for a failure) and the seconds the call took, to one decimal place (Step 9g).
It writes no key, no request id and no model text beyond what the app itself
shows. It writes nothing else, anywhere: no report, no CSV and no audit
line.

Before anything is sent it checks that the clone is on branch step10, at
the head given, with no change to a tracked file; and that --out is outside
the clone. The key is read from ANTHROPIC_API_KEY only, and no .env file is
read. The client is built
for https://api.anthropic.com with no retries, whatever ANTHROPIC_BASE_URL
says.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

API_URL = "https://api.anthropic.com"
BRANCH = "step10"
APP = "P1"


def _git(*args) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout.strip()


def head_problems(expected_head: str) -> list[str]:
    """What stops the check before anything is sent: another branch, another
    head, or a change to a tracked file."""
    problems = []
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    if branch != BRANCH:
        problems.append("the clone is on {}, not {}".format(branch, BRANCH))
    head = _git("rev-parse", "HEAD")
    if head != expected_head:
        problems.append("the head is {}, not {}".format(head, expected_head))
    if _git("status", "--porcelain", "--untracked-files=no"):
        problems.append("a tracked file has changed")
    return problems


def out_problem(out: Path):
    """The results file must sit outside the clone."""
    try:
        out.resolve().relative_to(ROOT)
    except ValueError:
        return None
    return "the results file is inside the clone"


def _no_env_file():
    """The app's modules call load_dotenv(); here it reads nothing, so the key
    and every setting come from the environment the launcher set."""
    import dotenv
    dotenv.load_dotenv = lambda *args, **kwargs: False


def build_client():
    """The owner's key from the environment only; api.anthropic.com, no retries."""
    import anthropic
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        raise SystemExit("ANTHROPIC_API_KEY is not set. Nothing was sent.")
    return anthropic.Anthropic(api_key=key, base_url=API_URL, max_retries=0)


def _line(call, result, flags, input_files, text, seconds) -> dict:
    """One call's line: text is what the app shows for it (None for a
    failure), seconds the call's elapsed time."""
    from src import figures
    return {
        "app": APP, "call": call,
        "model_asked": result.model, "model_served": result.served_by,
        "stop_reason": result.stop_reason, "effort": result.effort,
        "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
        "code": result.code,
        "flags": None if flags is None else figures.flag_records(flags),
        "input_files": input_files,
        "text": text,
        "seconds": round(seconds, 1),
    }


def run(client, out: Path) -> list[dict]:
    """The March commentary, its line written to out. Returns the lines."""
    from config import DEFAULT_ENTITY, DEFAULT_PERIOD, SAMPLE_DATA
    from src import figures
    from src.model_call import call_model
    from src.step1_data_loader import (
        _resolve_thresholds, calculate_variances, filter_to_period, load_pnl,
        validate_and_flag,
    )
    from src.step2_ai_engine import build_prompt
    from src.step3_output_writer import _normalise_dashes, run_input_files

    input_files = run_input_files()
    df = filter_to_period(load_pnl(SAMPLE_DATA), DEFAULT_PERIOD)
    df, flags = validate_and_flag(df)
    df = calculate_variances(df, flags)
    system_prompt, user_prompt = build_prompt(df, flags, DEFAULT_PERIOD, DEFAULT_ENTITY)

    started = time.monotonic()
    result = call_model(client, system=system_prompt, user=user_prompt)
    seconds = time.monotonic() - started
    figure_flags = text = None
    if result.ok:
        text = _normalise_dashes(result.text)       # the commentary as shown
        figure_flags = figures.check(text, figures.build(
            df, _resolve_thresholds(None), period=DEFAULT_PERIOD, entity=DEFAULT_ENTITY))
    line = _line("commentary", result, figure_flags, input_files, text, seconds)
    with open(out, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(line) + "\n")
    return [line]


def main(argv=None) -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--expect-head", required=True)
    args.add_argument("--out", required=True, type=Path)
    opts = args.parse_args(argv)
    _no_env_file()
    problems = head_problems(opts.expect_head)
    if out_problem(opts.out):
        problems.append(out_problem(opts.out))
    if problems:
        print("[STOP] Nothing was sent: {}.".format("; ".join(problems)))
        return 2
    lines = run(build_client(), opts.out)
    for line in lines:
        print("[OK] {}: {}, stop reason {}, {} flag(s)".format(
            line["call"], line["code"] or "a reply",
            line["stop_reason"], len(line["flags"] or [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
