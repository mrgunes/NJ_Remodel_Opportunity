"""
config/settings.py
------------------
Central configuration for API keys, file paths, model weights, and constants.
Set sensitive keys via environment variables; never hardcode them here.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

# ── Paths ──────────────────────────────────────────────────────────────────────
ROOT_DIR        = Path(__file__).resolve().parent.parent

# Load .env from project root (silently ignored if file doesn't exist)
load_dotenv(ROOT_DIR / ".env")
DATA_RAW        = ROOT_DIR / "data" / "raw"
DATA_PROCESSED  = ROOT_DIR / "data" / "processed"
OUTPUT_DIR      = ROOT_DIR / "outputs"

for p in [DATA_RAW, DATA_PROCESSED, OUTPUT_DIR]:
    p.mkdir(parents=True, exist_ok=True)

# ── API Keys (read from environment — never hardcode) ──────────────────────────
CENSUS_API_KEY        = os.getenv("CENSUS_API_KEY", "")
GOOGLE_PLACES_API_KEY = os.getenv("GOOGLE_PLACES_API_KEY", "")

# NJ Open Data / Socrata — no key required for public datasets,
# but an app token raises the rate limit from ~1 req/s to unlimited.
SOCRATA_APP_TOKEN = os.getenv("SOCRATA_APP_TOKEN", "")

# ── Census ACS settings ────────────────────────────────────────────────────────
ACS_YEAR    = 2022   # Most recent stable 5-year ACS
ACS_DATASET = "acs5"
NJ_FIPS     = "34"   # New Jersey state FIPS

# ACS variable codes → friendly names
# Full variable catalog: https://api.census.gov/data/2022/acs/acs5/variables.json
ACS_VARIABLES = {
    "B19013_001E": "median_household_income",
    "B25003_001E": "total_occupied_housing_units",
    "B25003_002E": "owner_occupied_units",
    "B25077_001E": "median_home_value",
    "B25035_001E": "median_year_structure_built",
    "B25034_001E": "total_units_by_year",
    "B25034_002E": "units_built_2020_or_later",
    "B25034_003E": "units_built_2010_to_2019",
    "B25034_004E": "units_built_2000_to_2009",
    "B25034_005E": "units_built_1990_to_1999",
    "B25034_006E": "units_built_1980_to_1989",
    "B25034_007E": "units_built_1970_to_1979",
    "B25034_008E": "units_built_1960_to_1969",
    "B25034_009E": "units_built_1950_to_1959",
    "B25034_010E": "units_built_1940_to_1949",
    "B25034_011E": "units_built_1939_or_earlier",
    "B11001_001E": "total_households",
}

# ── NJ Permit data (Socrata) ───────────────────────────────────────────────────
# Source: https://data.nj.gov/Housing/Construction-Permit-Data/87d9-4qd5
# Dataset ID confirmed on NJ Open Data portal as of 2024.
SOCRATA_DOMAIN     = "data.nj.gov"
PERMIT_DATASET_ID  = "w9se-dmra"
PERMIT_LIMIT       = 500_000   # Max records per pull; increase if dataset grows

# ── Zillow ─────────────────────────────────────────────────────────────────────
# Zillow ZHVI All Homes (SFR, Condo/Co-op), City, smoothed, seasonally adjusted
# Download page: https://www.zillow.com/research/data/
# Direct CSV URL (may change — verify at download page)
ZILLOW_CITY_CSV_URL = (
    "https://files.zillowstatic.com/research/public_csvs/zhvi/"
    "City_zhvi_uc_sfrcondo_tier_0.33_0.67_sm_sa_month.csv"
)

# ── Google Places API ──────────────────────────────────────────────────────────
PLACES_SEARCH_RADIUS_METERS = 8_047   # ~5 miles
PLACES_SEARCH_TYPES = [
    "kitchen remodeler",
    "bathroom remodeler",
    "general contractor",
    "cabinet store",
]

# ── Scoring model weights (must sum to 1.0) ────────────────────────────────────
SCORE_WEIGHTS = {
    "demand":              0.35,
    "affluence":           0.25,
    "housing_age":         0.20,
    "competition_advantage": 0.20,
}

# ── Geography normalization ────────────────────────────────────────────────────
FUZZY_MATCH_THRESHOLD = 80  # Levenshtein score (0–100); tweak if match rate drops
