# =============================================================================
# main.py - Orchestrator
# =============================================================================
#
# Run this file to execute the full pipeline:
#   python main.py
#
# Pipeline sequence:
#   config.py                    Layer 1: all configuration
#   src/step1_data_loader.py     Layer 2: load CSV, validate, calculate
#   src/step2_ai_engine.py       Layer 3: build prompts, call Claude API
#   src/step3_output_writer.py   Layer 4: write text, PDF, and audit log
#
# This file contains NO business logic.
# =============================================================================

from dotenv import load_dotenv
load_dotenv()

from src.step1_data_loader   import load_pnl, filter_to_period, validate_and_flag, calculate_variances
from src.step2_ai_engine     import build_prompt, call_claude
from src.step3_output_writer import (
    write_output, write_pdf, run_input_files, box_text, _normalise_dashes,
    LOW_WORD_FLOOR, is_short, word_count,
)
from src                     import figures
from src.step1_data_loader   import _resolve_thresholds
from config                  import SAMPLE_DATA, DEFAULT_PERIOD, DEFAULT_ENTITY, AUDIT_LOG


if __name__ == "__main__":

    # Layer 2 - Data. The input file is hashed by its raw bytes (Step 9c)
    input_files     = run_input_files()
    full_df         = load_pnl(SAMPLE_DATA)          # full 12 months (kept for the trend)
    df              = filter_to_period(full_df, DEFAULT_PERIOD)   # scope to one period before anything downstream
    df, flags       = validate_and_flag(df)          # thresholds=None -> config per-line policy
    df              = calculate_variances(df, flags)

    # Layer 3 - AI Engine
    system_p, user_p = build_prompt(df, flags, DEFAULT_PERIOD, DEFAULT_ENTITY)
    # A missing or rejected key, or any failed call, ends in one [ERROR] line and
    # exit status 1, not a traceback. The message is joined onto one line, and
    # no model text goes with it (Step 9a).
    try:
        result = call_claude(system_p, user_p)
    except RuntimeError as exc:
        print("\n[ERROR] {}".format(" ".join(str(exc).split())))
        raise SystemExit(1)
    commentary = _normalise_dashes(result.text)      # the text as written out
    tok_in, tok_out, stop_reason = (
        result.input_tokens, result.output_tokens, result.stop_reason)

    # The figure check on the commentary (Step 9b): it flags and never blocks.
    # Printed here, and after the commentary in the text file.
    figure_flags = figures.check(commentary, figures.build(
        df, _resolve_thresholds(None), period=DEFAULT_PERIOD, entity=DEFAULT_ENTITY))
    print("\n" + box_text(figure_flags))

    # Layer 4 - Output
    # COUPLING: validate_and_flag(df) above used the config policy (thresholds=None),
    # so pass thresholds=None here too and the audit records that same config policy.
    # A future caller passing a custom policy to validate_and_flag MUST pass the
    # identical dict here, or the recorded policy will not match the flags.
    txt_path = write_output(
        commentary, SAMPLE_DATA, flags, tok_in, tok_out, stop_reason,
        input_rows=len(df), thresholds=None, df=df,
        model=result.costed_model, figure_flags=figure_flags,
        input_files=input_files,
    )
    pdf_path = write_pdf(commentary, df, flags, tok_in, tok_out, df_12mo=full_df,
                         model=result.costed_model, figure_flags=figure_flags,
                         input_files=input_files)

    print("\n[DONE] Pipeline complete.")
    print("       Text: {}".format(txt_path))
    print("       PDF:  {}".format(pdf_path))

    # ── Human review check — read back the audit record ───────────────────────
    # The requires_review flag is set when: flags raised, or the commentary is
    # short in words (Step 9g; a reply cut off never gets this far).
    # We read it back from the audit log rather than storing it in memory
    # so the warning reflects the actual persisted record.
    try:
        last_line   = open(AUDIT_LOG, encoding="utf-8").readlines()[-1]
        audit       = __import__("json").loads(last_line)
        if audit.get("requires_review"):
            print("\n" + "!" * 60)
            print("  HUMAN REVIEW REQUIRED")
            print("!" * 60)
            if audit.get("flags_raised"):
                print("  {} data flag(s) raised:".format(len(audit["flags_raised"])))
                for flag in audit["flags_raised"]:
                    print("    -> {}".format(flag))
            if audit.get("stop_reason") == "max_tokens":
                print("  Response was truncated - commentary may be incomplete.")
            if is_short(commentary):
                print("  The commentary is unusually short ({} words, under {}) - it "
                      "may be incomplete.".format(word_count(commentary), LOW_WORD_FLOOR))
            print("  Review the commentary before presenting to the CFO or Board.")
            print("!" * 60)
        else:
            print("\n[OK] No human review required for this run.")
    except Exception:
        pass  # never let the warning block crash the pipeline