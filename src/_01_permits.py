"""
src/01_permits.py
-----------------
Ingest NJ construction permit data from NJ Open Data (Socrata).

Source:  https://data.nj.gov/Housing/Construction-Permit-Data/87d9-4qd5
Docs:    https://dev.socrata.com/foundry/data.nj.gov/87d9-4qd5

Fields used:
  - municipality_name  : town name (primary geography key)
  - permit_type        : "NEW", "ADDITION", "ALTERATION" — we want ALTERATION for remodels
  - permit_value       : declared value of construction work ($)
  - permit_count       : 1 per row; we aggregate
  - permit_date        : issue date — filter to recent years

LIMITATIONS:
  - Municipalities self-report; there are known gaps for some small towns.
  - "permit_value" is the declared/estimated construction cost, not actual spend.
  - Alteration permits include all alteration work (not just kitchen/bath);
    we cannot isolate kitchen/bath without description-text parsing.
  - Some rows have NULL permit_value; treat as 0 or exclude from value metrics only.
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
from sodapy import Socrata
from config.settings import (
    SOCRATA_DOMAIN, PERMIT_DATASET_ID, SOCRATA_APP_TOKEN,
    DATA_RAW, DATA_PROCESSED, PERMIT_LIMIT,
)

# ── Filter: keep alteration permits from the last 5 years ─────────────────────
# Alteration = most likely category for kitchen/bath remodels.
# "ADDITION" could also be relevant but is less targeted.
PERMIT_TYPES_KEEP = ["Alteration", "Addition"]
YEAR_CUTOFF = 2019  # permits issued >= Jan 1 of this year


def fetch_permits() -> pd.DataFrame:
    """
    Pull permit records from Socrata.
    Returns raw DataFrame saved to data/raw/permits_raw.csv.
    """
    print("[01_permits] Connecting to Socrata...")

    # None as app_token still works but is rate-limited to ~1 req/s
    client = Socrata(
        SOCRATA_DOMAIN,
        app_token=SOCRATA_APP_TOKEN or None,
        timeout=60,
    )

    # SoQL WHERE clause — filter server-side to reduce download size
    # Column names confirmed from dataset schema; verify at:
    # https://dev.socrata.com/foundry/data.nj.gov/87d9-4qd5
    where_clause = (
        f"permittypedesc IN ({', '.join(repr(t) for t in PERMIT_TYPES_KEEP)}) "
        f"AND date_extract_y(permitdate) >= {YEAR_CUTOFF}"
    )

    print(f"[01_permits] Fetching up to {PERMIT_LIMIT:,} records (filter: {where_clause})...")
    results = client.get(
        PERMIT_DATASET_ID,
        where=where_clause,
        limit=PERMIT_LIMIT,
        order="permitdate DESC",
    )

    df = pd.DataFrame.from_records(results)
    print(f"[01_permits] Fetched {len(df):,} records.")

    raw_path = DATA_RAW / "permits_raw.csv"
    df.to_csv(raw_path, index=False)
    print(f"[01_permits] Saved raw permits → {raw_path}")
    return df


def clean_permits(df: pd.DataFrame) -> pd.DataFrame:
    """
    Clean and aggregate permit data to municipality level.

    Cleaning steps:
    1. Standardize column names to lowercase/snake_case.
    2. Parse permit_value as numeric; NULLs → 0 for aggregation.
    3. Normalize municipality_name (strip, upper, remove suffixes like " TWP").
    4. Filter to ALTERATION type only for the remodel-proxy metric.
    5. Aggregate: total permit count + total permit value per municipality.
    """
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]

    # ── Column mapping: adjust if Socrata schema changes ──────────────────────
    # Confirm actual column names by printing df.columns after fetch.
    col_map = {
        # Socrata col name  : canonical name
        "muniname":        "municipality_name",
        "permittypedesc":  "permit_type",
        "constcost":       "permit_value",
        "permitdate":      "permit_date",
    }
    for src, dst in col_map.items():
        if src in df.columns and dst not in df.columns:
            df.rename(columns={src: dst}, inplace=True)

    # ── Validate required columns ──────────────────────────────────────────────
    required = ["municipality_name", "permit_type", "permit_value", "permit_date"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(
            f"[01_permits] Missing columns: {missing}. "
            f"Available: {list(df.columns)}\n"
            "Adjust col_map in clean_permits() to match current schema."
        )

    # ── Type coercion ──────────────────────────────────────────────────────────
    df["permit_value"] = pd.to_numeric(df["permit_value"], errors="coerce").fillna(0)
    df["permit_date"]  = pd.to_datetime(df["permit_date"], errors="coerce")

    # ── Normalize municipality name ────────────────────────────────────────────
    df["municipality_name"] = (
        df["municipality_name"]
        .astype(str)
        .str.strip()
        .str.upper()
        # NJ municipalities often appear as "PRINCETON TWP" vs "PRINCETON TOWNSHIP"
        .str.replace(r"\bTWP\b", "TOWNSHIP", regex=True)
        .str.replace(r"\bBORO\b", "BOROUGH", regex=True)
        .str.replace(r"\bCITY OF\b", "", regex=True)
        .str.strip()
    )

    # ── Filter to alteration permits only (remodel proxy) ─────────────────────
    df_alt = df[df["permit_type"].str.upper().str.contains("ALTERATION", na=False)].copy()
    print(f"[01_permits] Alteration permits: {len(df_alt):,} of {len(df):,} total")

    # ── Aggregate to municipality ──────────────────────────────────────────────
    agg = (
        df_alt
        .groupby("municipality_name", as_index=False)
        .agg(
            permit_count=("permit_value", "count"),
            total_permit_value=("permit_value", "sum"),
            avg_permit_value=("permit_value", "mean"),
        )
    )

    print(f"[01_permits] Aggregated to {len(agg):,} municipalities.")

    out_path = DATA_PROCESSED / "permits_clean.csv"
    agg.to_csv(out_path, index=False)
    print(f"[01_permits] Saved cleaned permits → {out_path}")
    return agg


def run():
    df_raw = fetch_permits()
    df_clean = clean_permits(df_raw)
    return df_clean


if __name__ == "__main__":
    run()
