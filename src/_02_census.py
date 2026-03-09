"""
src/02_census.py
----------------
Pull ACS 5-year estimates for NJ municipalities via the Census Bureau API.

API docs:  https://www.census.gov/data/developers/data-sets/acs-5year.html
Key signup: https://api.census.gov/data/key_signup.html

GEOGRAPHY STRATEGY:
  NJ has 564 municipalities. The Census recognizes these through two geographies:
    1. "place"            — Incorporated places (cities, boroughs, towns).
                            Covers ~360 of 564 NJ municipalities.
    2. "county subdivision" (MCD) — Minor Civil Divisions.
                            Covers all 564 NJ municipalities, including townships
                            that are not incorporated "places".
  We pull BOTH and merge, preferring "place" data when available.
  This is the most complete approach for NJ without resorting to ZIP-level proxies.

LIMITATIONS:
  - ACS 5-year estimates smooth data over 5 years; they lag real-time conditions.
  - Margins of error are significant for small municipalities (<5,000 pop).
  - B25035 (median year structure built) is a single-number proxy; use B25034
    (units by year built) for a more precise "pct_homes_pre_1980" calculation.
  - Negative values (Census sentinel = -666666666) mean data not available — replace with NaN.
"""

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import requests
from config.settings import (
    CENSUS_API_KEY, ACS_YEAR, ACS_DATASET, NJ_FIPS,
    ACS_VARIABLES, DATA_PROCESSED,
)

CENSUS_SENTINEL = -666666666   # Census uses this for suppressed / unavailable data
BASE_URL = f"https://api.census.gov/data/{ACS_YEAR}/acs/{ACS_DATASET}"


def _query_census(geo_for: str, geo_in: str, variables: list[str]) -> pd.DataFrame:
    """
    Generic Census API GET request.
    geo_for: e.g. "place:*" or "county subdivision:*"
    geo_in:  e.g. "state:34"
    """
    var_str = ",".join(["NAME"] + variables)
    params = {
        "get": var_str,
        "for": geo_for,
        "in":  geo_in,
        "key": CENSUS_API_KEY,
    }
    url = BASE_URL
    print(f"[02_census] GET {url}?for={geo_for}&in={geo_in}&get={var_str[:60]}...")
    resp = requests.get(url, params=params, timeout=30)
    resp.raise_for_status()

    data = resp.json()
    df = pd.DataFrame(data[1:], columns=data[0])   # first row is header
    return df


def fetch_places() -> pd.DataFrame:
    """Pull ACS data for all incorporated places in NJ (geo: place)."""
    vars_list = list(ACS_VARIABLES.keys())
    df = _query_census(
        geo_for=f"place:*",
        geo_in=f"state:{NJ_FIPS}",
        variables=vars_list,
    )
    df["geo_type"] = "place"
    df["geo_id"]   = df["state"] + df["place"]
    return df


def fetch_county_subdivisions() -> pd.DataFrame:
    """
    Pull ACS data for all county subdivisions (MCDs) in NJ.
    MCDs cover all 564 NJ municipalities including unincorporated townships.
    """
    vars_list = list(ACS_VARIABLES.keys())
    df = _query_census(
        geo_for=f"county subdivision:*",
        geo_in=f"state:{NJ_FIPS} county:*",
        variables=vars_list,
    )
    df["geo_type"] = "mcd"
    df["geo_id"]   = df["state"] + df["county"] + df["county subdivision"]
    return df


def clean_census(df: pd.DataFrame) -> pd.DataFrame:
    """
    Shared cleaning logic for both place and MCD dataframes.
    1. Rename variables to friendly names.
    2. Convert to numeric; replace sentinels with NaN.
    3. Extract clean municipality name from the Census 'NAME' field.
    4. Derive pct_owner_occupied and pct_homes_pre_1980.
    """
    df = df.rename(columns=ACS_VARIABLES)

    # Numeric coercion
    numeric_cols = list(ACS_VARIABLES.values())
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
            df[col] = df[col].replace(CENSUS_SENTINEL, pd.NA)

    # Census NAME format: "Princeton borough, New Jersey" or "Hamilton township, Mercer County, New Jersey"
    # Extract just the municipality portion (before first comma)
    df["municipality_name"] = (
        df["NAME"]
        .str.split(",").str[0]
        .str.strip()
        .str.upper()
        .str.replace(r"\bTWP\b", "TOWNSHIP", regex=True)
        .str.replace(r"\bBORO\b", "BOROUGH", regex=True)
        .str.replace(r"\bCITY OF\b", "", regex=True)
        .str.strip()
    )

    # ── Derived features ───────────────────────────────────────────────────────
    df["pct_owner_occupied"] = (
        pd.to_numeric(df["owner_occupied_units"], errors="coerce") /
        pd.to_numeric(df["total_occupied_housing_units"], errors="coerce").replace(0, float("nan"))
    ).round(4)

    # Units built before 1980 = sum of cohorts 1970s, 1960s, 1950s, 1940s, pre-1940
    pre_1980_cols = [
        "units_built_1970_to_1979",
        "units_built_1960_to_1969",
        "units_built_1950_to_1959",
        "units_built_1940_to_1949",
        "units_built_1939_or_earlier",
    ]
    existing_pre1980 = [c for c in pre_1980_cols if c in df.columns]
    df["units_pre_1980"] = df[existing_pre1980].sum(axis=1, skipna=True)
    df["pct_homes_pre_1980"] = (
        pd.to_numeric(df["units_pre_1980"], errors="coerce") /
        pd.to_numeric(df["total_units_by_year"], errors="coerce").replace(0, float("nan"))
    ).round(4)

    return df


def merge_geo_layers(df_place: pd.DataFrame, df_mcd: pd.DataFrame) -> pd.DataFrame:
    """
    Merge place and MCD layers.
    - Prefer 'place' data when available (more precise geography).
    - Fill gaps with MCD data.
    - Dedup on municipality_name (keep place over mcd).
    """
    df_place_c = clean_census(df_place)
    df_mcd_c   = clean_census(df_mcd)

    combined = pd.concat([df_place_c, df_mcd_c], ignore_index=True)
    # Keep place rows preferentially
    combined["_priority"] = combined["geo_type"].map({"place": 0, "mcd": 1})
    combined = (
        combined
        .sort_values("_priority")
        .drop_duplicates(subset="municipality_name", keep="first")
        .drop(columns=["_priority"])
        .reset_index(drop=True)
    )

    keep_cols = [
        "municipality_name", "geo_type", "geo_id",
        "median_household_income", "total_households",
        "total_occupied_housing_units", "owner_occupied_units",
        "median_home_value", "median_year_structure_built",
        "pct_owner_occupied", "pct_homes_pre_1980", "units_pre_1980",
        "total_units_by_year",
    ]
    out = combined[[c for c in keep_cols if c in combined.columns]]

    print(f"[02_census] Final census table: {len(out):,} municipalities")

    path = DATA_PROCESSED / "census_clean.csv"
    out.to_csv(path, index=False)
    print(f"[02_census] Saved → {path}")
    return out


def run():
    df_place = fetch_places()
    df_mcd   = fetch_county_subdivisions()
    df_clean = merge_geo_layers(df_place, df_mcd)
    return df_clean


if __name__ == "__main__":
    run()
