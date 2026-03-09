"""
src/07_score.py
---------------
Opportunity scoring model: rank NJ municipalities by business opportunity
for kitchen & bath remodeling.

SCORING FORMULA:
  Opportunity Score = 0.35 × Demand + 0.25 × Affluence + 0.20 × Housing Age + 0.20 × Competition Advantage

Each sub-score is normalized to [0, 1] using min-max scaling across all NJ municipalities.

SUB-SCORE COMPONENTS:
  Demand Score (0.35):
    - 60% permits_per_1000_hh      (remodel activity rate)
    - 40% permit_value_per_hh      (declared construction spend per household)
    NOTE: If both permit features are missing, demand_score = 0.5 (neutral / unknown).

  Affluence Score (0.25):
    - 40% median_household_income  (ability to spend)
    - 35% median_home_value        (home value = remodel ROI incentive)
    - 15% pct_owner_occupied       (owners remodel, renters don't)
    - 10% zhvi_1yr_chg_pct         (market momentum; appreciating markets → more remodels)

  Housing Age Score (0.20):
    - 100% pct_homes_pre_1980      (older = more in need of kitchen/bath update)
    Higher is better — old housing stock = more potential work.

  Competition Advantage Score (0.20):
    - 70% inverse competitor density (fewer competitors = better)
    - 15% avg competitor rating     (lower avg rating = weaker competition quality)
    - 15% avg competitor reviews    (inverse — less-reviewed = less entrenched)
    NOTE: Competition Advantage = 1 - Competition Threat. More competitors = lower score.

OUTPUT CSV SCHEMA:
  municipality_canonical       : town name (canonical, uppercase)
  opportunity_score            : final weighted score [0–100]
  opportunity_rank             : rank 1 = best opportunity
  demand_score                 : sub-score [0–1]
  affluence_score              : sub-score [0–1]
  housing_age_score            : sub-score [0–1]
  competition_advantage_score  : sub-score [0–1]
  permits_per_1000_hh          : feature value
  permit_value_per_hh          : feature value
  median_household_income      : feature value ($)
  median_home_value            : feature value ($)
  pct_owner_occupied           : feature value [0–1]
  zhvi_1yr_chg_pct             : feature value [decimal, e.g. 0.08 = 8%]
  pct_homes_pre_1980           : feature value [0–1]
  competitor_count_5mi         : feature value (integer)
  avg_competitor_rating        : feature value [1–5]
  avg_competitor_reviews       : feature value (float)
  total_households             : context value
  low_confidence_flag          : 1 if >50% features were imputed
  median_home_value_source     : "zillow" or "acs"
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd
from sklearn.preprocessing import MinMaxScaler
from config.settings import DATA_PROCESSED, OUTPUT_DIR, SCORE_WEIGHTS


def minmax(series: pd.Series) -> pd.Series:
    """Min-max normalize a Series to [0, 1]. Handles NaN by skipping them."""
    scaler = MinMaxScaler()
    arr = series.values.reshape(-1, 1).astype(float)
    # Replace NaN with column mean for scaling (imputed values neutral)
    col_mean = np.nanmean(arr)
    arr_filled = np.where(np.isnan(arr), col_mean, arr)
    scaled = scaler.fit_transform(arr_filled).flatten()
    # Restore NaN positions
    result = pd.Series(scaled, index=series.index)
    result[series.isna()] = 0.5  # neutral for truly unknown values
    return result.round(4)


def compute_demand_score(df: pd.DataFrame) -> pd.Series:
    """
    Demand Score: combination of permit rate and permit value per household.
    Reflects how actively the market is spending on renovations.
    """
    s_permits   = minmax(df["permits_per_1000_hh"])
    s_val_per_hh = minmax(df["permit_value_per_hh"])

    demand = 0.60 * s_permits + 0.40 * s_val_per_hh

    # Municipalities with missing permit data get neutral score + flag
    both_missing = df["permits_per_1000_hh"].isna() & df["permit_value_per_hh"].isna()
    demand[both_missing] = 0.5
    return demand.round(4)


def compute_affluence_score(df: pd.DataFrame) -> pd.Series:
    """
    Affluence Score: income, home value, owner occupancy, market momentum.
    High-income, high-value, owner-occupied markets have best remodel ROI.
    """
    s_income    = minmax(df["median_household_income"])
    s_home_val  = minmax(df["median_home_value"])
    s_owner     = minmax(df["pct_owner_occupied"])
    s_momentum  = minmax(df["zhvi_1yr_chg_pct"])

    affluence = (
        0.40 * s_income
        + 0.35 * s_home_val
        + 0.15 * s_owner
        + 0.10 * s_momentum
    )
    return affluence.round(4)


def compute_housing_age_score(df: pd.DataFrame) -> pd.Series:
    """
    Housing Age Score: higher % pre-1980 homes = more kitchens/baths due for update.
    Direct proxy for latent remodel demand.
    """
    return minmax(df["pct_homes_pre_1980"])


def compute_competition_advantage_score(df: pd.DataFrame) -> pd.Series:
    """
    Competition Advantage Score: fewer, weaker competitors = better.

    Inversion logic:
      - competitor_count_5mi: normalize then INVERT (1 - x) → fewer = better
      - avg_competitor_rating: normalize then INVERT → lower avg rating = weaker competition
      - avg_competitor_reviews: normalize then INVERT → lower avg reviews = less entrenched

    CAVEAT: A market with zero competitors could mean:
      (a) Underserved — genuine opportunity.
      (b) Demand doesn't exist — no market.
    The demand score must be high too for a zero-competitor town to score well overall.
    """
    # Invert: fewer competitors = higher score
    s_density  = 1 - minmax(df["competitor_count_5mi"])
    # Invert: lower avg rating = weaker competition quality = better for entrant
    s_rating   = 1 - minmax(df["avg_competitor_rating"])
    # Invert: fewer reviews = less market share captured = opportunity to take
    s_reviews  = 1 - minmax(df["avg_competitor_reviews"])

    competition_adv = (
        0.70 * s_density
        + 0.15 * s_rating
        + 0.15 * s_reviews
    )
    return competition_adv.round(4)


def compute_opportunity_score(df: pd.DataFrame) -> pd.DataFrame:
    """
    Compute all sub-scores and the final weighted opportunity score.
    Returns the input DataFrame with score columns appended.
    """
    df = df.copy()

    df["demand_score"]               = compute_demand_score(df)
    df["affluence_score"]            = compute_affluence_score(df)
    df["housing_age_score"]          = compute_housing_age_score(df)
    df["competition_advantage_score"] = compute_competition_advantage_score(df)

    w = SCORE_WEIGHTS
    df["opportunity_score_raw"] = (
        w["demand"]               * df["demand_score"]
        + w["affluence"]          * df["affluence_score"]
        + w["housing_age"]        * df["housing_age_score"]
        + w["competition_advantage"] * df["competition_advantage_score"]
    )

    # Scale to 0–100 for readability
    df["opportunity_score"] = (df["opportunity_score_raw"] * 100).round(1)

    # Rank: 1 = best opportunity
    df["opportunity_rank"] = df["opportunity_score"].rank(ascending=False, method="min").astype(int)

    df = df.sort_values("opportunity_rank").reset_index(drop=True)
    return df


def output_csv(df: pd.DataFrame) -> pd.DataFrame:
    """Select and order output columns, save final CSV."""
    output_cols = [
        "opportunity_rank",
        "municipality_canonical",
        "opportunity_score",
        "demand_score",
        "affluence_score",
        "housing_age_score",
        "competition_advantage_score",
        # Feature values for transparency / validation
        "permits_per_1000_hh",
        "permit_value_per_hh",
        "median_household_income",
        "median_home_value",
        "median_home_value_source",
        "pct_owner_occupied",
        "zhvi_1yr_chg_pct",
        "pct_homes_pre_1980",
        "competitor_count_5mi",
        "avg_competitor_rating",
        "avg_competitor_reviews",
        "total_households",
        "low_confidence_flag",
    ]
    out = df[[c for c in output_cols if c in df.columns]]

    path = OUTPUT_DIR / "nj_opportunity_ranked.csv"
    out.to_csv(path, index=False)
    print(f"[07_score] Saved final output → {path}")
    print(f"\n[07_score] Top 20 municipalities by opportunity score:")
    print(out.head(20)[["opportunity_rank", "municipality_canonical", "opportunity_score",
                         "demand_score", "affluence_score", "housing_age_score",
                         "competition_advantage_score"]].to_string(index=False))
    return out


def sensitivity_analysis(df: pd.DataFrame) -> None:
    """
    Print how top rankings change with alternative weight schemes.
    Useful for validating that the model is not over-fit to one weight set.
    """
    alt_weights = [
        ("Demand-heavy",      {"demand": 0.50, "affluence": 0.20, "housing_age": 0.15, "competition_advantage": 0.15}),
        ("Affluence-heavy",   {"demand": 0.20, "affluence": 0.45, "housing_age": 0.20, "competition_advantage": 0.15}),
        ("Competition-heavy", {"demand": 0.30, "affluence": 0.20, "housing_age": 0.15, "competition_advantage": 0.35}),
    ]
    print("\n[07_score] Sensitivity analysis — top 5 towns under alternative weights:")
    for label, w in alt_weights:
        alt_score = (
            w["demand"]               * df["demand_score"]
            + w["affluence"]          * df["affluence_score"]
            + w["housing_age"]        * df["housing_age_score"]
            + w["competition_advantage"] * df["competition_advantage_score"]
        ) * 100
        top5 = df.loc[alt_score.nlargest(5).index, "municipality_canonical"].tolist()
        print(f"  {label}: {', '.join(top5)}")


def run() -> pd.DataFrame:
    features_path = DATA_PROCESSED / "features.csv"
    if not features_path.exists():
        raise FileNotFoundError(f"[07_score] {features_path} not found. Run 06_features.py first.")

    df = pd.read_csv(features_path)
    print(f"[07_score] Loaded {len(df):,} municipalities for scoring.")

    df_scored = compute_opportunity_score(df)
    df_output = output_csv(df_scored)
    sensitivity_analysis(df_scored)

    return df_output


if __name__ == "__main__":
    run()
