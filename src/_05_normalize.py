"""
src/05_normalize.py
-------------------
Geography normalization: harmonize municipality names across all four data sources
so they can be joined into a single master table.

PROBLEM:
  Each source uses slightly different naming conventions:
    - NJ Permits:  "PRINCETON TWP"  /  "HOBOKEN CITY"
    - Census:      "Princeton township"  /  "Hoboken city"
    - Zillow:      "Princeton"  /  "Hoboken"
    - Places:      normalized from geocode output

STRATEGY (in order of preference):
  1. Exact match (after uppercasing + suffix normalization).
  2. Fuzzy match using token_sort_ratio from thefuzz (Levenshtein-based).
     Match threshold: configurable in settings.py (default: 80).
  3. Manual override table for known problem cases.

KNOWN HARD CASES IN NJ:
  - "Princeton" (merged in 2013: Princeton Borough + Princeton Township → Princeton)
  - "Neptune City Borough" vs "Neptune Township" — distinct municipalities
  - "Egg Harbor City" vs "Egg Harbor Township" — distinct municipalities
  - "Millburn Township" contains the village of Short Hills — only one permit entity
  - "South Orange Village Township" — unusual suffix
  - "Rockaway Borough" vs "Rockaway Township" — distinct municipalities

OUTPUT:
  A lookup table: municipality_name_canonical → {permits_key, census_key, zillow_key}
  Saved to data/processed/geo_lookup.csv.
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
from thefuzz import process as fuzz_process
from config.settings import DATA_PROCESSED, FUZZY_MATCH_THRESHOLD

# ── Manual override table ──────────────────────────────────────────────────────
# Format: {raw_name_in_source: canonical_name}
# Add entries here when automated matching fails for a known municipality.
MANUAL_OVERRIDES = {
    # Permit name variants
    "PRINCETON TWP":              "PRINCETON",
    "PRINCETON TOWNSHIP":         "PRINCETON",
    "PRINCETON BOROUGH":          "PRINCETON",
    "SOUTH ORANGE VILLAGE TWP":   "SOUTH ORANGE VILLAGE",
    "SOUTH ORANGE VILLAGE TOWNSHIP": "SOUTH ORANGE VILLAGE",
    # Zillow may not include suffix
    "HOBOKEN":                    "HOBOKEN CITY",
    # Census may include "city" suffix that others don't
    "PASSAIC CITY":               "PASSAIC",
    "LINDEN CITY":                "LINDEN",
    "PLAINFIELD CITY":            "PLAINFIELD",
}

# Standard NJ suffix normalizations
SUFFIX_MAP = {
    r"\bTWP\b":       "TOWNSHIP",
    r"\bBORO\b":      "BOROUGH",
    r"\bCITY OF\b":   "",
    r"\bVILLAGE\b":   "VILLAGE",
}


def normalize_name(name: str) -> str:
    """Apply standard NJ suffix normalization and apply manual overrides."""
    import re
    name = str(name).strip().upper()
    for pattern, replacement in SUFFIX_MAP.items():
        name = re.sub(pattern, replacement, name).strip()
    # Apply manual overrides
    return MANUAL_OVERRIDES.get(name, name)


def build_canonical_list(
    permits_df: pd.DataFrame,
    census_df: pd.DataFrame,
    zillow_df: pd.DataFrame,
    places_df: pd.DataFrame,
) -> pd.DataFrame:
    """
    Build a unified canonical municipality list and match each source to it.
    The Census MCD list is the most complete (covers all 564 NJ municipalities)
    and is used as the canonical reference.
    """
    # ── Step 1: Normalize names in each source ─────────────────────────────────
    for df in [permits_df, census_df, zillow_df, places_df]:
        df["_norm"] = df["municipality_name"].apply(normalize_name)

    canonical_names = census_df["_norm"].unique().tolist()
    print(f"[05_normalize] Canonical reference: {len(canonical_names):,} municipalities (Census)")

    # ── Step 2: Exact match each source to canonical list ─────────────────────
    canonical_set = set(canonical_names)

    def match_to_canonical(source_df: pd.DataFrame, source_label: str) -> dict:
        """Returns {source_norm_name: canonical_name}"""
        mapping = {}
        unmatched = []
        for name in source_df["_norm"].unique():
            if name in canonical_set:
                mapping[name] = name
            else:
                unmatched.append(name)

        # ── Step 3: Fuzzy match unmatched names ───────────────────────────────
        for name in unmatched:
            result = fuzz_process.extractOne(
                name, canonical_names, score_cutoff=FUZZY_MATCH_THRESHOLD
            )
            if result:
                matched_name, score = result[0], result[1]
                mapping[name] = matched_name
                print(f"  [05_normalize] {source_label}: '{name}' → '{matched_name}' (score={score})")
            else:
                mapping[name] = None
                print(f"  [05_normalize] {source_label}: NO MATCH for '{name}'")

        n_total   = len(source_df["_norm"].unique())
        n_matched = sum(1 for v in mapping.values() if v is not None)
        print(f"[05_normalize] {source_label}: {n_matched}/{n_total} matched "
              f"({100*n_matched/n_total:.1f}%)")
        return mapping

    permit_map  = match_to_canonical(permits_df, "permits")
    zillow_map  = match_to_canonical(zillow_df,  "zillow")
    places_map  = match_to_canonical(places_df,  "places")
    census_map  = {n: n for n in census_df["_norm"].unique()}  # identity

    # ── Step 4: Build lookup table ─────────────────────────────────────────────
    records = []
    for canonical in canonical_names:
        records.append({
            "municipality_canonical": canonical,
            "census_key":  canonical,  # census IS the canonical
            "permit_key":  next((k for k, v in permit_map.items() if v == canonical), None),
            "zillow_key":  next((k for k, v in zillow_map.items() if v == canonical), None),
            "places_key":  next((k for k, v in places_map.items() if v == canonical), None),
        })

    lookup_df = pd.DataFrame(records)

    # Coverage summary
    for col in ["permit_key", "zillow_key", "places_key"]:
        n = lookup_df[col].notna().sum()
        print(f"[05_normalize] Coverage — {col}: {n}/{len(lookup_df)} "
              f"({100*n/len(lookup_df):.1f}%)")

    path = DATA_PROCESSED / "geo_lookup.csv"
    lookup_df.to_csv(path, index=False)
    print(f"[05_normalize] Saved lookup → {path}")
    return lookup_df


def merge_all_sources(
    lookup_df: pd.DataFrame,
    permits_df: pd.DataFrame,
    census_df: pd.DataFrame,
    zillow_df: pd.DataFrame,
    places_df: pd.DataFrame,
) -> pd.DataFrame:
    """
    Use the lookup table to join all four source DataFrames into one master DataFrame.
    Left join on canonical names — all 564 Census municipalities are preserved.
    Missing source values will be NaN (handled in feature engineering step).
    """

    def prep(df: pd.DataFrame) -> pd.DataFrame:
        df["_norm"] = df["municipality_name"].apply(normalize_name)
        return df

    permits_df = prep(permits_df)
    zillow_df  = prep(zillow_df)
    places_df  = prep(places_df)
    census_df  = prep(census_df)

    # Rename census municipality_name to canonical
    census_df = census_df.rename(columns={"_norm": "municipality_canonical"})

    # Merge permits
    permits_merge = permits_df.rename(columns={"_norm": "permit_key"})
    permits_cols  = ["permit_key", "permit_count", "total_permit_value", "avg_permit_value"]
    permits_merge = permits_merge[[c for c in permits_cols if c in permits_merge.columns]]

    # Merge zillow
    zillow_merge = zillow_df.rename(columns={"_norm": "zillow_key"})
    zillow_cols  = ["zillow_key", "latest_zhvi", "zhvi_1yr_chg_pct", "zhvi_3yr_chg_pct"]
    zillow_merge = zillow_merge[[c for c in zillow_cols if c in zillow_merge.columns]]

    # Merge places
    places_merge = places_df.rename(columns={"_norm": "places_key"})
    places_cols  = ["places_key", "competitor_count", "avg_competitor_rating",
                    "avg_competitor_reviews", "max_competitor_reviews"]
    places_merge = places_merge[[c for c in places_cols if c in places_merge.columns]]

    master = census_df.copy()

    if "permit_key" in lookup_df.columns:
        master = master.merge(
            lookup_df[["municipality_canonical", "permit_key"]], on="municipality_canonical", how="left"
        ).merge(permits_merge, on="permit_key", how="left")

    if "zillow_key" in lookup_df.columns:
        master = master.merge(
            lookup_df[["municipality_canonical", "zillow_key"]], on="municipality_canonical", how="left"
        ).merge(zillow_merge, on="zillow_key", how="left")

    if "places_key" in lookup_df.columns:
        master = master.merge(
            lookup_df[["municipality_canonical", "places_key"]], on="municipality_canonical", how="left"
        ).merge(places_merge, on="places_key", how="left")

    # Clean up helper columns
    drop_cols = ["permit_key", "zillow_key", "places_key", "_norm", "municipality_name",
                 "geo_type", "geo_id"]
    master.drop(columns=[c for c in drop_cols if c in master.columns], inplace=True)

    path = DATA_PROCESSED / "master_merged.csv"
    master.to_csv(path, index=False)
    print(f"[05_normalize] Master merged table: {len(master):,} rows → {path}")
    return master


if __name__ == "__main__":
    # Stand-alone test with existing processed files
    permits_df = pd.read_csv(DATA_PROCESSED / "permits_clean.csv")
    census_df  = pd.read_csv(DATA_PROCESSED / "census_clean.csv")
    zillow_df  = pd.read_csv(DATA_PROCESSED / "zillow_clean.csv")
    places_df  = pd.read_csv(DATA_PROCESSED / "places_clean.csv")

    lookup = build_canonical_list(permits_df, census_df, zillow_df, places_df)
    master = merge_all_sources(lookup, permits_df, census_df, zillow_df, places_df)
    print(master.head())
