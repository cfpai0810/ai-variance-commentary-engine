# =============================================================================
# ai_engine.py - Layer 3: AI Prompt Engineering and API Calls
# =============================================================================
# Responsibilities:
#   - Build the system prompt and user prompt for every run
#   - Call the model through src/model_call.py, the one place that calls it,
#     and return its result with token counts (Step 9a)
#   - Turn a failed call into its code's one plain line
#
# This layer knows about: Claude API, prompts, pandas DataFrames
# This layer does NOT know about: file paths, output files, audit logs
# =============================================================================

import anthropic
import pandas as pd

from config import (
    ANTHROPIC_API_KEY,
    MODEL,
    EFFORT,
    DEFAULT_PERIOD,
    DEFAULT_ENTITY,
    CURRENCY_CODE,
    CURRENCY_SYMBOL,
)
from src.model_call import call_model, text_of
from src.step3_output_writer import LOW_WORD_FLOOR, is_short, word_count
from streamlit_app.lib.cost import estimate_cost

# ── Client seam ───────────────────────────────────────────────────────────────
# The CLI builds one client from the env key at import and reuses it. The web
# has no env key at import (the user pastes a key AFTER load) and two users have
# two keys, so a frozen module global will not do. Build the module client only
# when an env key is present (CLI); otherwise leave it None and let each web call
# pass its own per-session client into call_claude(). Never recreate per call.
client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY) if ANTHROPIC_API_KEY else None


# =============================================================================
# FUNCTION 1: Build the system prompt and user prompt
# =============================================================================
# The rule every system prompt gains (Step 10a), word for word, once
NO_NEW_ARITHMETIC = (
    "Use only the figures given. Do not work out any new figure: no totals, "
    "shares, averages, differences, growth rates or what-ifs of your own. If a "
    "figure you want is not given, make the point without a number.")


def build_prompt(df, flags, period, entity):
    """
    Build the system prompt and user prompt for the Claude API call.

    Finance context: This is where you hand the brief to Claude.
    The system prompt is the standing contract - written once, reused
    every run. The user prompt is the variable layer - changes with
    each period's data.

    Anthropic best practice: data goes inside XML tags, query goes
    at the end. This improves response quality by up to 30% vs
    unstructured prompts.

    Args:
        df:     DataFrame with variance columns from calculate_variances()
        flags:  list of flag strings from validate_and_flag()
        period: reporting period string e.g. 'March 2026'
        entity: entity name string e.g. 'Valencia Operations'

    Returns:
        (system_prompt string, user_prompt string)
    """

    # Guard: use defaults if period or entity are empty
    if not period or not period.strip():
        period = DEFAULT_PERIOD
    if not entity or not entity.strip():
        entity = DEFAULT_ENTITY

    # =========================================================================
    # SYSTEM PROMPT - fixed contract, never changes between runs
    # Five mandatory sections: role, success criteria, constraints,
    # uncertainty handling, output format
    # =========================================================================
    system_prompt = (
        "You are a senior FP&A analyst at a European company, "
        "preparing management accounts commentary for the CFO and Board.\n\n"
        "<success_criteria>\n"
        "- Identify the specific department and account driving each variance\n"
        "- Use direction-aware language: favourable variances are framed as "
        "opportunities or achievements, unfavourable variances include a root cause "
        "and a recommended corrective action\n"
        "- Commentary is concise, professional, and CFO-ready - no filler phrases, "
        "no corporate jargon\n"
        "- Prior year comparisons are included where data is available\n"
        "- The tone is analytical and confident, not hedged or vague\n"
        "</success_criteria>\n\n"
        "<constraints>\n"
        "- NEVER invent, estimate, or extrapolate any number not present in the data\n"
        "- " + NO_NEW_ARITHMETIC + "\n"
        "- NEVER round figures differently from how they are provided\n"
        "- If a row is flagged, acknowledge the flag explicitly - do not write "
        "commentary as if the data is complete\n"
        "- All amounts are in " + CURRENCY_CODE + " unless stated otherwise\n"
        "- Do not use phrases like 'it is worth noting' or 'it should be highlighted' "
        "- state the point directly\n"
        "- Never use em dashes or en dashes. Use plain hyphens only.\n"
        "</constraints>\n\n"
        "<uncertainty_handling>\n"
        "- If a data field is missing or flagged, write: "
        "[FLAG: reason] - e.g. [FLAG: Missing actual for Legal and Compliance]\n"
        "- Do not attempt to estimate or fill a missing value\n"
        "- If a variance is flagged as LARGE_VARIANCE, it has exceeded its review "
        "threshold for that line and requires CFO review. Refer to the threshold "
        "shown in the flag rather than any fixed percentage.\n"
        "</uncertainty_handling>\n\n"
        "<output_format>\n"
        "Produce output in exactly this structure - no deviation:\n\n"
        "EXECUTIVE SUMMARY\n"
        "[3 sentences maximum. Overall performance vs budget. "
        "Biggest positive driver. Biggest negative driver or risk.]\n\n"
        "LINE ITEM COMMENTARY\n"
        "[One paragraph per department. Format each paragraph as:]\n"
        "[Department | Account]: [2-3 sentences. Variance amount and %. "
        "Root cause or explanation. Prior year comparison if available. "
        "Recommended action if unfavourable.]\n\n"
        "DATA FLAGS\n"
        "[List each flag on its own line. If no flags, write: No flags raised.]\n"
        "</output_format>"
    )

    # =========================================================================
    # USER PROMPT - variable layer, rebuilt every run
    # Structure: context -> data (XML tags) -> flags -> query
    # Anthropic docs: put data before the query for best results
    # =========================================================================

    # Build the formatted data rows for injection into the prompt
    data_rows = []
    for _, row in df.iterrows():
        dept = row["department"]
        acct = row["account"]

        # Format actual - handle missing value
        if pd.isna(row["actual"]):
            actual_str = "MISSING"
        else:
            actual_str = CURRENCY_SYMBOL + "{:,.0f}".format(row["actual"])

        # Format budget - always present (validated in data_loader)
        budget_str = CURRENCY_SYMBOL + "{:,.0f}".format(row["budget"])

        # Format variance columns - None means the row was flagged for a zero
        # or missing figure; a LARGE_VARIANCE row is calculated (Step 10a)
        if pd.notna(row["variance_abs"]) and pd.notna(row["variance_pct"]):
            var_str = CURRENCY_SYMBOL + "{:+,.0f} ({:+.1%})".format(
                row["variance_abs"], row["variance_pct"]
            )
        else:
            var_str = "N/A - see flags"

        # Format prior year comparison
        if pd.notna(row["prior_year_pct"]):
            py_str = "{:+.1%} vs prior year".format(row["prior_year_pct"])
        else:
            py_str = "N/A"

        data_rows.append(
            "  {} | {} | Actual: {} | Budget: {} | Variance: {} | Prior Year: {}".format(
                dept, acct, actual_str, budget_str, var_str, py_str
            )
        )

    data_block = "\n".join(data_rows)

    # Build the flags block
    if flags:
        flags_block = "\n".join("  - {}".format(flag) for flag in flags)
    else:
        flags_block = "  No flags raised."

    # Assemble the full user prompt
    user_prompt = (
        "REPORTING CONTEXT\n"
        "Period:  {}\n"
        "Entity:  {}\n"
        "Currency: " + CURRENCY_CODE + "\n\n"
        "<financial_data>\n"
        "{}\n"
        "</financial_data>\n\n"
        "<data_flags>\n"
        "{}\n"
        "</data_flags>\n\n"
        "Using the financial data and flags above, produce the variance commentary "
        "in the exact output format specified."
    ).format(period, entity, data_block, flags_block)

    # Preview print
    print("\n[OK] Prompts built")
    print("     Period: {} | Entity: {}".format(period, entity))
    print("     Data rows injected: {}".format(len(data_rows)))
    print("     Flags in prompt: {}".format(len(flags)))

    return system_prompt, user_prompt


# =============================================================================
# FUNCTION 2: Call the Claude API
# =============================================================================
def call_claude(system_prompt, user_prompt, client=None):
    """
    Send the system and user prompts to the model and return its result.

    Finance context: This is the equivalent of handing the formatted
    brief to an analyst and receiving the commentary back. We capture
    everything needed for the audit log: tokens and stop reason.

    Step 9a: the call goes through src/model_call.py, the one place that
    calls the model. A reply is read by its stop reason first: a refusal, a
    reply cut off at the token limit, or a reply with no text comes to a
    failure code, as does any API failure (a rejected key, a rate limit, a
    busy service, a dropped connection). None of them shows any model text.

    Args:
        system_prompt: fixed contract prompt from build_prompt()
        user_prompt:   variable data prompt from build_prompt()
        client:        optional per-session Anthropic client (web, bring-your-own
                       -key). When None, falls back to the module client built
                       from the env key (CLI).

    Returns:
        the CallResult (src/model_call.py): the text, the token counts, the
        stop reason and the model that served it

    Raises:
        RuntimeError when no client is available, and ModelCallFailed (a
        RuntimeError) with the failure code's one plain line when the call
        comes to a failure code
    """
    # Per-session client if passed (web); otherwise the module client (CLI).
    client = client or globals().get("client")
    if client is None:
        raise RuntimeError(
            "No Anthropic client available. On the CLI, set ANTHROPIC_API_KEY "
            "in your .env; on the web, paste your API key first."
        )

    print("\n[..] Calling Claude API ({}, effort {})...".format(MODEL, EFFORT))

    result = call_model(client, system=system_prompt, user=user_prompt)
    text_of(result)             # the text, or ModelCallFailed with the code

    # Warn if the commentary is suspiciously short - it may be incomplete. The
    # rule reads the words shown, not the output tokens, which on
    # the model in config.py include the thinking (Step 9g; the shared rule)
    if is_short(result.text):
        print(
            "[WARN] The commentary is unusually short ({} words, under {}). "
            "It may be incomplete. Review before use.".format(
                word_count(result.text), LOW_WORD_FLOOR)
        )

    # Costed at the rates of the model that served the call (config.py)
    approx_cost = estimate_cost(result.input_tokens, result.output_tokens,
                                model=result.costed_model)["usd"]

    print("[OK] Claude responded")
    print("     Model:         {}".format(result.costed_model))
    print("     Stop reason:   {}".format(result.stop_reason))
    print("     Input tokens:  {:,}".format(result.input_tokens))
    print("     Output tokens: {:,}".format(result.output_tokens))
    print("     Approx cost:   USD {:.4f}".format(approx_cost))

    return result
