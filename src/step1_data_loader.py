# =============================================================================
# data_loader.py: Layer 2: Data Loading and Validation
# =============================================================================
# Responsibilities:
#   - Load the P&L CSV and enforce schema and data types
#   - Validate every row for edge cases and return flags
#   - Calculate all variances in Python (never delegated to Claude)
#
# This layer knows about: pandas, file paths, data validation
# This layer does NOT know about: Claude, prompts, output files
# =============================================================================

import pandas as pd
from pathlib import Path

from config import LARGE_VARIANCE_THRESHOLD, VARIANCE_THRESHOLDS, CURRENCY_SYMBOL

# Required columns — any CSV missing these is rejected immediately
REQUIRED_COLUMNS = {'date', 'account', 'department', 'actual', 'budget', 'prior_year'}

# Fixed English month names - locale-safe period parsing. Never strftime('%B'),
# which returns a localised name on some machines and silently breaks the match.
MONTH_NAMES = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
]


# =============================================================================
# FUNCTION 1: Load the P&L data
# =============================================================================
def load_pnl(filepath):
    """
    Load a P&L CSV file and return a clean, typed DataFrame.

    Finance context: This is the equivalent of opening your P&L export
    from the ERP. We enforce column presence and data types upfront —
    garbage in, garbage out. A missing column or wrong type here would
    silently corrupt every variance calculation downstream.

    Args:
        filepath: Path to the CSV file (string or Path object)

    Returns:
        pandas DataFrame with validated columns and correct dtypes

    Raises:
        FileNotFoundError: if the file does not exist
        ValueError: if required columns are missing or file is empty
    """
    filepath = Path(filepath)

    # 1. Check the file exists before pandas tries to open it
    if not filepath.exists():
        raise FileNotFoundError(
            f"Data file not found: {filepath}\n"
            f"Expected location: {filepath.resolve()}\n"
            f"Check the filename and folder path."
        )

    # 2. Read the CSV with explicit dtypes
    #    actual, budget, prior_year are float (not int) because:
    #    - float naturally handles NaN (missing values) — int cannot
    #    - real P&L exports often contain decimals
    #    - a blank cell in a float column becomes NaN automatically
    df = pd.read_csv(
        filepath,
        dtype={
            'date':       'str',
            'account':    'str',
            'department': 'str',
            'actual':     'float64',
            'budget':     'float64',
            'prior_year': 'float64',
        }
    )

    # 3. Strip whitespace from string columns
    #    ERP exports often have trailing spaces — "Sales " != "Sales"
    for col in ['date', 'account', 'department']:
        if col in df.columns:
            df[col] = df[col].str.strip()

    # 4. Validate that all required columns are present
    actual_columns  = set(df.columns)
    missing_columns = REQUIRED_COLUMNS - actual_columns

    if missing_columns:
        raise ValueError(
            f"CSV is missing required columns: {sorted(missing_columns)}\n"
            f"Columns found in file: {sorted(actual_columns)}\n"
            f"Check that the CSV header row matches the expected format."
        )

    # 5. Check the file has at least one data row
    if len(df) == 0:
        raise ValueError(
            f"Data file is empty: {filepath}\n"
            f"The file was found but contains no data rows."
        )

    print(f"[OK] Loaded {len(df)} rows from {filepath.name}")
    print(f"     Columns: {list(df.columns)}")
    print(f"     Missing actuals: {df['actual'].isna().sum()} row(s)")
    print(f"     Missing budgets:  {df['budget'].isna().sum()} row(s)")

    return df


# =============================================================================
# Period scoping: filter the loaded data to a single reporting period
# =============================================================================
def _period_to_prefix(period):
    """Resolve a period to a 'YYYY-MM' prefix.

    Accepts either a label ('March 2026') or an ISO date ('2026-03-31').
    Locale-safe: uses the fixed MONTH_NAMES list, never locale-dependent
    strftime, so it behaves the same on any machine.
    """
    period = period.strip()
    # ISO date form: '2026-03-31' -> '2026-03'
    if len(period) >= 7 and period[:4].isdigit() and period[4] == "-":
        return period[:7]
    # Label form: 'March 2026' -> '2026-03'
    parts = period.split()
    if len(parts) == 2 and parts[0] in MONTH_NAMES and parts[1].isdigit():
        month = MONTH_NAMES.index(parts[0]) + 1
        return f"{parts[1]}-{month:02d}"
    raise ValueError(f"Unrecognised period: {period!r}")


def available_periods(df):
    """Return an ordered list of (date, label) for each period in the data.

    Chronological. The web picker uses this; the CLI can use it to validate the
    default period.
    """
    periods = []
    for d in sorted(df["date"].unique()):
        year, month = d[:4], int(d[5:7])
        periods.append((d, f"{MONTH_NAMES[month - 1]} {year}"))
    return periods


def filter_to_period(df, period):
    """Return the rows for one period as a copy, leaving df unchanged.

    period may be a label ('March 2026') or an ISO date ('2026-03-31'). Matching
    is on the 'YYYY-MM' prefix, so it is insensitive to the month-end day (28/30/31).
    Raises ValueError (listing available periods) if nothing matches.
    """
    prefix = _period_to_prefix(period)
    subset = df[df["date"].str.startswith(prefix)].copy()
    if subset.empty:
        labels = [label for _, label in available_periods(df)]
        raise ValueError(
            f"No data for period {period!r}. Available periods: {labels}"
        )
    return subset


# =============================================================================
# FUNCTION 2: Validate data and flag edge cases
# =============================================================================
def _resolve_thresholds(thresholds):
    """Return a policy dict with a guaranteed '_default' key.

    thresholds=None -> build from config (global default + per-account map).
    A caller (e.g. the web layer) may pass its own dict; we still ensure a
    '_default' key so lookups never fail.
    """
    if thresholds is None:
        policy = dict(VARIANCE_THRESHOLDS)
        policy["_default"] = LARGE_VARIANCE_THRESHOLD
        return policy
    policy = dict(thresholds)
    policy.setdefault("_default", LARGE_VARIANCE_THRESHOLD)
    return policy


def _is_revenue_line(account):
    """True for an income line, where more than budget is good. Every other line
    is a cost, where more than budget is bad. The same test step3's get_status
    uses for the status colour, so the flag and the dot agree."""
    return "revenue" in str(account).lower()


def validate_and_flag(df, thresholds=None):
    """
    Scan every row for edge cases and return a list of flags.

    Finance context: Before sending data to Claude, we need to know
    which rows have problems. We never drop or fix the data — we flag it.
    The flag travels forward to the prompt so Claude knows to handle
    those rows differently in the commentary.

    Five edge cases we check for:
    1. Missing actual  — blank cell in the actual column
    2. Missing budget  — blank cell in the budget column
    3. Zero budget     — division by zero would crash the next step
    4. Zero actual     — valid data but needs different language
    5. Large variance  — beyond threshold, needs stronger language

    Args:
        df: DataFrame returned by load_pnl()
        thresholds: optional dict {account: fraction, '_default': fraction}.
            When None, the per-account policy from config is used. Each row's
            LARGE_VARIANCE check uses its account's threshold, falling back to
            '_default'.

    Returns:
        (df, flags) - same DataFrame unchanged + list of flag strings
    """
    policy = _resolve_thresholds(thresholds)
    flags = []

    for _, row in df.iterrows():
        acct   = row['account']
        dept   = row['department']
        actual = row['actual']
        budget = row['budget']

        # 1. Missing actual
        if pd.isna(actual):
            flags.append(f"MISSING_ACTUAL: {dept}")
            continue

        # 2. Missing budget
        if pd.isna(budget):
            flags.append(f"MISSING_BUDGET: {dept}")
            continue

        # 3. Zero budget
        if budget == 0:
            flags.append(f"ZERO_BUDGET: {dept}")
            continue

        # 4. Zero actual — different meaning from large variance
        if actual == 0:
            flags.append(f"ZERO_ACTUAL: {dept} (budget was {budget:,.0f})")
            continue

        # 5. Large variance - beyond this account's threshold, either direction.
        # Above or below comes from the sign of the variance; adverse or
        # favourable also needs the line's polarity (revenue below budget is
        # adverse, a cost above budget is adverse).
        variance_pct = (actual - budget) / budget
        thr = policy.get(acct, policy["_default"])
        if abs(variance_pct) > thr:
            above = actual > budget
            direction = "above budget" if above else "below budget"
            effect = "adverse" if above != _is_revenue_line(acct) else "favourable"
            flags.append(
                f"LARGE_VARIANCE: {dept} "
                f"({variance_pct:+.1%} {direction}, {effect}, threshold {thr:.0%})"
            )

    print(f"\n[OK] Validation complete")
    print(f"     Rows checked: {len(df)}")
    print(f"     Flags raised: {len(flags)}")
    if flags:
        for flag in flags:
            print(f"     --> {flag}")

    return df, flags


# =============================================================================
# FUNCTION 3: Calculate variances — Python does ALL arithmetic
# =============================================================================
def calculate_variances(df, flags):
    """
    Add variance columns to the DataFrame for every valid row.

    CRITICAL DESIGN RULE: Python produces every reported figure; the
    model writes the wording around it; the figure check (src/figures.py)
    reads the numbers and direction words in that wording against these
    figures and flags what they do not support.

    Three calculations per row:
    - variance_abs:   actual - budget
    - variance_pct:   (actual - budget) / budget
    - prior_year_pct: (actual - prior_year) / prior_year

    A row flagged LARGE_VARIANCE is real data beyond its review threshold,
    so its variances are calculated as for any other row, and its flag
    stays (Step 10a): the prompt, the table and the PDF give them. A row
    flagged for a zero or missing figure (ZERO_ACTUAL, MISSING_ACTUAL,
    ZERO_BUDGET, MISSING_BUDGET) receives None for all three columns,
    because a zero or missing figure has no meaningful variance: never a
    wrong number, never a crash.

    Args:
        df:    DataFrame returned by validate_and_flag()
        flags: list of flag strings from validate_and_flag()

    Returns:
        DataFrame with three new columns added
    """
    # Work on a copy — never mutate the DataFrame passed in
    df = df.copy()

    # The departments whose flag leaves no meaningful variance: every flag
    # but LARGE_VARIANCE, whose row is real data and is calculated
    flagged_depts = set()
    for flag in flags:
        if ': ' in flag and not flag.startswith('LARGE_VARIANCE:'):
            dept_part = flag.split(': ')[1]
            dept_name = dept_part.split(' (')[0].strip()
            flagged_depts.add(dept_name)

    # Initialise all three variance columns with None
    df['variance_abs']   = None
    df['variance_pct']   = None
    df['prior_year_pct'] = None

    for idx, row in df.iterrows():
        dept       = row['department']
        actual     = row['actual']
        budget     = row['budget']
        prior_year = row['prior_year']

        # Skip a row flagged for a zero or missing figure: its variance
        # columns stay as None
        if dept in flagged_depts:
            continue

        # Absolute variance — always safe once flags are cleared
        df.at[idx, 'variance_abs'] = actual - budget

        # Percentage variance — guard denominator
        if pd.notna(budget) and budget != 0:
            df.at[idx, 'variance_pct'] = (actual - budget) / budget

        # Prior year variance — Step 2 does not check this, so guard here
        if pd.notna(prior_year) and prior_year != 0:
            df.at[idx, 'prior_year_pct'] = (actual - prior_year) / prior_year

    # Summary print
    calculated = df['variance_abs'].notna().sum()
    skipped    = df['variance_abs'].isna().sum()

    print(f"\n[OK] Variances calculated")
    print(f"     Rows calculated: {calculated}")
    print(f"     Rows skipped (flagged): {skipped}")
    print(f"\n     {'Department':<25} {'Actual':>12} {'Budget':>12} "
          f"{('Var ' + CURRENCY_SYMBOL):>12} {'Var %':>8} {'vs PY':>8}")
    print(f"     {'-'*25} {'-'*12} {'-'*12} {'-'*12} {'-'*8} {'-'*8}")

    for _, row in df.iterrows():
        actual_str  = f"{row['actual']:>12,.0f}"      if pd.notna(row['actual'])        else f"{'MISSING':>12}"
        budget_str  = f"{row['budget']:>12,.0f}"      if pd.notna(row['budget'])        else f"{'MISSING':>12}"
        var_abs_str = f"{row['variance_abs']:>+12,.0f}" if pd.notna(row['variance_abs']) else f"{'N/A':>12}"
        var_pct_str = f"{row['variance_pct']:>+8.1%}"  if pd.notna(row['variance_pct']) else f"{'N/A':>8}"
        py_str      = f"{row['prior_year_pct']:>+8.1%}" if pd.notna(row['prior_year_pct']) else f"{'N/A':>8}"

        print(f"     {row['department']:<25} {actual_str} {budget_str} "
              f"{var_abs_str} {var_pct_str} {py_str}")

    return df