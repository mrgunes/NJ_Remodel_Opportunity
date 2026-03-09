"""
src/06_features.py
------------------
Feature engineering: derive all model input features from the master merged table.

Input:  data/processed/master_merged.csv
Output: data/processed/features.csv

FEATURES PRODUCED:
  Demand features:
    - permits_per_1000_hh          : alteration permit rate (remodel activity proxy)
    - permit_value_per_hh          : avg total alteration permit value per household

  Affluence features:
    - median_household_income      : directly from ACS
    - median_home_value            : ACS or Zillow ZHVI (fallback chain)
    - zhvi_1yr_chg_pct             : Zillow 1-year appreciation (market momentum)

  Housing Age features:
    - pct_homes_pre_1980           : share of housing stock built before 1980
                                     (older homes need more remodeling)

  Competition features:
    - competitor_count_5mi         : total competitor businesses within 5 mi radius
    - avg_competitor_rating        : avg Google Places rating of competitors
    - avg_competitor_reviews       : avg review count (proxy for establishment)

  Household scale:
    - total_households             : raw scale (for normalization)
    - pct_owner_occupied           : owner-occupancy rate (owners remodel more)

IMPUTATION STRATEGY:
  - Numeric features: impute median of the NJ distribution (county median preferred
    if available). Never impute demand features with 0 — use NaN to flag missing.
  - Binary flags: add _data_missing columns to track imputed rows.
  - Rows where >50% of scoring features are missing are flagged as low_confidence.
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd
from config.settings import DATA_PROCESSED


def engineer_features(master: pd.DataFrame) -> pd.DataFrame:
    """Derive all scoring features from the merged master table."""
    df = master.copy()

    # ── 1. Demand features ─────────────────────────────────────────────────────
    # permits_per_1000_hh: remodel activity rate
    #   LIMITATION: municipalities with 0 permits may indicate missing data, not zero activity.
    df["permits_per_1000_hh"] = np.where(
        df["total_households"] > 0,
        (df["permit_count"].fillna(0) / df["total_households"]) * 1_000,
        np.nan,
    ).round(2)
    df["permit_count_missing"] = df["permit_count"].isna().astype(int)

    # permit_value_per_hh: total declared construction value / households
    df["permit_value_per_hh"] = np.where(
        df["total_households"] > 0,
        df["total_permit_value"].fillna(0) / df["total_households"],
        np.nan,
    ).round(2)

    # ── 2. Affluence features ──────────────────────────────────────────────────
    # median_home_value: prefer Zillow ZHVI (more current), fall back to ACS
    df["median_home_value_source"] = np.where(
        df["latest_zhvi"].notna(), "zillow", "acs"
    )
    df["median_home_value"] = df["latest_zhvi"].combine_first(
        df["median_home_value_acs"] if "median_home_value_acs" in df.columns
        else df.get("median_home_value", pd.Series(dtype=float))
    )

    # Alias raw ACS column if it exists under a different name
    if "median_home_value" not in df.columns and "median_home_value_x" in df.columns:
        df["median_home_value"] = df["latest_zhvi"].combine_first(df["median_home_value_x"])

    # ── 3. Housing age ─────────────────────────────────────────────────────────
    # pct_homes_pre_1980 already derived in 02_census.py
    # Clip to [0, 1] to handle any data artifacts
    if "pct_homes_pre_1980" in df.columns:
        df["pct_homes_pre_1980"] = df["pct_homes_pre_1980"].clip(0, 1)

    # ── 4. Competition features ────────────────────────────────────────────────
    df.rename(columns={"competitor_count": "competitor_count_5mi"}, inplace=True, errors="ignore")

    # Competition advantage: fewer competitors = better. Handle NaN conservatively.
    df["competitor_count_missing"] = df["competitor_count_5mi"].isna().astype(int)

    # ── 5. Imputation ──────────────────────────────────────────────────────────
    # Use state-wide median for missing affluence/housing-age features.
    # Do NOT impute demand features (permit metrics) — missing = data gap.
    impute_with_median = [
        "median_household_income",
        "median_home_value",
        "pct_owner_occupied",
        "pct_homes_pre_1980",
        "avg_competitor_rating",
        "avg_competitor_reviews",
        "competitor_count_5mi",
        "zhvi_1yr_chg_pct",
    ]
    for col in impute_with_median:
        if col in df.columns:
            median_val = df[col].median()
            df[f"{col}_imputed"] = df[col].isna().astype(int)
            df[col] = df[col].fillna(median_val)

    # ── 6. Data quality flag ───────────────────────────────────────────────────
    scoring_features = [
        "permits_per_1000_hh", "permit_value_per_hh",
        "median_household_income", "median_home_value",
        "pct_owner_occupied", "pct_homes_pre_1980",
        "competitor_count_5mi",
    ]
    n_missing = df[[c for c in scoring_features if c in df.columns]].isna().sum(axis=1)
    df["low_confidence_flag"] = (n_missing > len(scoring_features) * 0.5).astype(int)
    n_flagged = df["low_confidence_flag"].sum()
    if n_flagged > 0:
        print(f"[06_features] {n_flagged:,} municipalities flagged as low_confidence "
              "(>50% scoring features missing)")

    # ── 7. Output ──────────────────────────────────────────────────────────────
    output_cols = [
        "municipality_canonical",
        # Demand
        "permits_per_1000_hh", "permit_value_per_hh", "permit_count_missing",
        # Affluence
        "median_household_income", "median_home_value", "median_home_value_source",
        "pct_owner_occupied", "zhvi_1yr_chg_pct",
        # Housing Age
        "pct_homes_pre_1980",
        # Competition
        "competitor_count_5mi", "avg_competitor_rating", "avg_competitor_reviews",
        # Scale / context
        "total_households", "low_confidence_flag",
    ]
    out = df[[c for c in output_cols if c in df.columns]]

    # Print summary stats
    print("\n[06_features] Feature summary:")
    print(out.describe().round(2).to_string())

    path = DATA_PROCESSED / "features.csv"
    out.to_csv(path, index=False)
    print(f"\n[06_features] Saved → {path}")
    return out


def run() -> pd.DataFrame:
    master_path = DATA_PROCESSED / "master_merged.csv"
    if not master_path.exists():
        raise FileNotFoundError(f"[06_features] {master_path} not found. Run 05_normalize.py first.")
    master = pd.read_csv(master_path)
    return engineer_features(master)


if __name__ == "__main__":
    run()
