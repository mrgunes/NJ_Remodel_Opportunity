"""
src/03_zillow.py
----------------
Download and process Zillow Home Value Index (ZHVI) data for NJ cities.

Source:    https://www.zillow.com/research/data/
Dataset:   "ZHVI All Homes (SFR, Condo/Co-op) Time Series, Smoothed, Seasonally Adjusted"
Geography: City-level (not ZIP or county — city gives the best town-level proxy)
Format:    Wide CSV with one column per month (YYYY-MM-DD)

LIMITATIONS:
  - Zillow "city" names do not map 1:1 to Census municipality names.
    Fuzzy matching is required (handled in 05_normalize.py).
  - Zillow suppresses values for very small markets (<50 transactions/quarter).
    Approximately 15–25% of NJ municipalities will have no Zillow data.
    Fallback: use Census median_home_value (ACS) for those towns.
  - ZHVI is a smoothed index — it represents the typical home value,
    not a transaction-based median. Good for ranking; less good for absolute values.
  - The CSV URL may change when Zillow updates their site.
    Always verify at: https://www.zillow.com/research/data/

WHAT WE EXTRACT:
  - latest_zhvi         : most recent month's home value (proxy for current market)
  - zhvi_1yr_chg_pct    : 12-month % change (demand momentum signal)
  - zhvi_3yr_chg_pct    : 36-month % change (longer-term appreciation)
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import requests
from config.settings import ZILLOW_CITY_CSV_URL, DATA_RAW, DATA_PROCESSED


def download_zillow_csv() -> Path:
    """
    Download the Zillow ZHVI city-level CSV.
    Saves to data/raw/zillow_city_zhvi.csv.
    Returns the local path.
    """
    local_path = DATA_RAW / "zillow_city_zhvi.csv"

    if local_path.exists():
        print(f"[03_zillow] Using cached file: {local_path}")
        return local_path

    print(f"[03_zillow] Downloading Zillow ZHVI from:\n  {ZILLOW_CITY_CSV_URL}")
    resp = requests.get(ZILLOW_CITY_CSV_URL, timeout=120, stream=True)
    resp.raise_for_status()

    with open(local_path, "wb") as f:
        for chunk in resp.iter_content(chunk_size=65536):
            f.write(chunk)

    print(f"[03_zillow] Download complete → {local_path} ({local_path.stat().st_size / 1_048_576:.1f} MB)")
    return local_path


def process_zillow(csv_path: Path) -> pd.DataFrame:
    """
    Process the wide-format Zillow CSV into a clean NJ city-level table.

    CSV schema (as of 2024):
      RegionID, SizeRank, RegionName, RegionType, StateName, State,
      City, Metro, CountyName, <YYYY-MM-DD columns...>

    Steps:
    1. Load CSV.
    2. Filter to State == "NJ".
    3. Identify the latest month column and months 12/36 months prior.
    4. Compute latest_zhvi, zhvi_1yr_chg_pct, zhvi_3yr_chg_pct.
    5. Normalize city name for fuzzy matching.
    """
    print("[03_zillow] Loading CSV...")
    df = pd.read_csv(csv_path, low_memory=False)
    print(f"[03_zillow] Total rows: {len(df):,} | Columns: {len(df.columns)}")

    # ── Filter to NJ ───────────────────────────────────────────────────────────
    # 'State' column contains 2-letter abbreviation
    df_nj = df[df["State"] == "NJ"].copy()
    print(f"[03_zillow] NJ rows: {len(df_nj):,}")

    if len(df_nj) == 0:
        raise ValueError(
            "[03_zillow] No NJ rows found. "
            "Check that the 'State' column uses 2-letter abbreviations and the CSV downloaded correctly."
        )

    # ── Identify date columns ──────────────────────────────────────────────────
    # Date columns have format YYYY-MM-DD; other cols are metadata
    meta_cols = ["RegionID", "SizeRank", "RegionName", "RegionType",
                 "StateName", "State", "City", "Metro", "CountyName"]
    date_cols = [c for c in df.columns if c not in meta_cols and len(c) == 10 and c[4] == "-"]
    date_cols_sorted = sorted(date_cols)  # ascending

    if not date_cols_sorted:
        raise ValueError("[03_zillow] Could not identify date columns. Check CSV schema.")

    latest_col = date_cols_sorted[-1]
    print(f"[03_zillow] Latest ZHVI month: {latest_col}")

    # Find the column closest to 12 months ago and 36 months ago
    def find_col_n_months_ago(months: int) -> str | None:
        from datetime import datetime, timedelta
        latest_dt = pd.to_datetime(latest_col)
        target_dt = latest_dt - pd.DateOffset(months=months)
        # Find closest available date column
        diffs = {c: abs((pd.to_datetime(c) - target_dt).days) for c in date_cols_sorted}
        best = min(diffs, key=diffs.get)
        if diffs[best] > 45:  # more than 45 days off — data gap
            return None
        return best

    col_1yr = find_col_n_months_ago(12)
    col_3yr = find_col_n_months_ago(36)
    print(f"[03_zillow] 1-year-ago column: {col_1yr} | 3-year-ago column: {col_3yr}")

    # ── Build output table ─────────────────────────────────────────────────────
    out = df_nj[["RegionName", "CountyName"]].copy()
    out.rename(columns={"RegionName": "zillow_city", "CountyName": "county_name"}, inplace=True)
    out["zillow_region_name"] = out["zillow_city"]

    out["latest_zhvi"] = pd.to_numeric(df_nj[latest_col], errors="coerce")

    if col_1yr:
        v1 = pd.to_numeric(df_nj[col_1yr], errors="coerce")
        out["zhvi_1yr_chg_pct"] = ((out["latest_zhvi"] - v1) / v1.replace(0, float("nan"))).round(4)
    else:
        out["zhvi_1yr_chg_pct"] = pd.NA
        print("[03_zillow] WARNING: Could not compute 1-year change (missing historical column).")

    if col_3yr:
        v3 = pd.to_numeric(df_nj[col_3yr], errors="coerce")
        out["zhvi_3yr_chg_pct"] = ((out["latest_zhvi"] - v3) / v3.replace(0, float("nan"))).round(4)
    else:
        out["zhvi_3yr_chg_pct"] = pd.NA
        print("[03_zillow] WARNING: Could not compute 3-year change (missing historical column).")

    # ── Normalize city name for matching ──────────────────────────────────────
    out["municipality_name"] = (
        out["zillow_city"]
        .astype(str)
        .str.strip()
        .str.upper()
        .str.replace(r"\bTWP\b", "TOWNSHIP", regex=True)
        .str.replace(r"\bBORO\b", "BOROUGH", regex=True)
        .str.strip()
    )

    # Drop rows with no ZHVI value
    n_before = len(out)
    out = out.dropna(subset=["latest_zhvi"])
    n_dropped = n_before - len(out)
    if n_dropped > 0:
        print(f"[03_zillow] Dropped {n_dropped:,} rows with missing ZHVI values.")

    print(f"[03_zillow] Final NJ Zillow table: {len(out):,} cities")

    path = DATA_PROCESSED / "zillow_clean.csv"
    out.to_csv(path, index=False)
    print(f"[03_zillow] Saved → {path}")
    return out


def run():
    csv_path = download_zillow_csv()
    df_clean = process_zillow(csv_path)
    return df_clean


if __name__ == "__main__":
    run()
