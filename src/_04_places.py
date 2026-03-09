"""
src/04_places.py
----------------
Use the Google Places API (Nearby Search) to estimate competitor density
per NJ municipality.

API reference: https://developers.google.com/maps/documentation/places/web-service/search-nearby
Pricing:       https://developers.google.com/maps/documentation/places/web-service/usage-and-billing
               ~$32 per 1,000 Nearby Search requests (as of 2024) — budget accordingly!

APPROACH:
  For each municipality, we use its approximate centroid (lat/lng) and search
  within a configurable radius (default: 5 miles / 8,047 meters) for:
    - "kitchen remodeler"
    - "bathroom remodeler"
    - "general contractor"
    - "cabinet store"
  We sum results and record count, avg rating, avg review count.

KNOWN LIMITATIONS:
  - A 5-mile radius around a dense urban centroid (e.g. Newark) will overlap
    with neighboring municipalities — competitor_count_5mi is an approximation.
  - Google Places returns a max of 60 results per query (3 pages × 20).
    In dense markets, the true count may be higher.
  - Results quality depends on business profile completeness on Google Maps.
  - General contractors are the noisiest category — many are not remodel-focused.
  - API costs can accumulate quickly for 564 municipalities × 4 search types.
    Use the cache mechanism below to avoid re-running paid calls.

CENTROID DATA:
  We use a bundled CSV of NJ municipality centroids derived from NJ GIS data.
  Source: https://www.nj.gov/dep/gis/digidownload/zips/statewide/
  (municipalityboundaries_shp.zip → compute centroid from shapefile)
  For convenience, a pre-computed CSV is included in data/raw/nj_municipality_centroids.csv.
  If that file is missing, this module will fall back to geocoding via
  the Google Geocoding API (additional cost).
"""

import sys
import json
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import requests
from config.settings import (
    GOOGLE_PLACES_API_KEY, PLACES_SEARCH_RADIUS_METERS,
    PLACES_SEARCH_TYPES, DATA_RAW, DATA_PROCESSED,
)

NEARBY_SEARCH_URL = "https://maps.googleapis.com/maps/api/place/nearbysearch/json"
GEOCODE_URL       = "https://maps.googleapis.com/maps/api/geocode/json"
CACHE_FILE        = DATA_RAW / "places_cache.json"


def load_cache() -> dict:
    if CACHE_FILE.exists():
        with open(CACHE_FILE) as f:
            return json.load(f)
    return {}


def save_cache(cache: dict):
    with open(CACHE_FILE, "w") as f:
        json.dump(cache, f)


def geocode_municipality(municipality: str, state: str = "NJ") -> tuple[float, float] | None:
    """
    Geocode a municipality name to lat/lng using the Google Geocoding API.
    Returns (lat, lng) or None if failed.
    """
    params = {
        "address": f"{municipality}, {state}",
        "key": GOOGLE_PLACES_API_KEY,
    }
    resp = requests.get(GEOCODE_URL, params=params, timeout=10)
    resp.raise_for_status()
    data = resp.json()

    if data["status"] == "OK" and data["results"]:
        loc = data["results"][0]["geometry"]["location"]
        return loc["lat"], loc["lng"]
    return None


def nearby_search_all_pages(lat: float, lng: float, keyword: str) -> list[dict]:
    """
    Fetch all pages (up to 3) of a Nearby Search for a given keyword.
    Google Places Nearby Search returns max 20 results/page, max 3 pages = 60 results.
    """
    results = []
    params = {
        "location": f"{lat},{lng}",
        "radius": PLACES_SEARCH_RADIUS_METERS,
        "keyword": keyword,
        "key": GOOGLE_PLACES_API_KEY,
    }

    for page_num in range(3):  # max 3 pages
        resp = requests.get(NEARBY_SEARCH_URL, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        if data["status"] not in ("OK", "ZERO_RESULTS"):
            print(f"  [places] API status {data['status']} for keyword='{keyword}'")
            break

        results.extend(data.get("results", []))

        next_token = data.get("next_page_token")
        if not next_token:
            break

        # Google requires a short delay before using next_page_token
        time.sleep(2.5)
        params = {"pagetoken": next_token, "key": GOOGLE_PLACES_API_KEY}

    return results


def fetch_competitors_for_municipality(
    municipality: str, lat: float, lng: float, cache: dict
) -> dict:
    """
    For one municipality, search all PLACES_SEARCH_TYPES and aggregate results.
    Uses cache to avoid duplicate API calls.
    """
    cache_key = f"{municipality}|{lat:.4f},{lng:.4f}"
    if cache_key in cache:
        return cache[cache_key]

    all_places = {}
    for keyword in PLACES_SEARCH_TYPES:
        results = nearby_search_all_pages(lat, lng, keyword)
        for place in results:
            pid = place.get("place_id")
            if pid and pid not in all_places:
                all_places[pid] = {
                    "rating":        place.get("rating"),
                    "user_ratings_total": place.get("user_ratings_total"),
                    "name":          place.get("name"),
                }
        # Polite delay between keyword searches
        time.sleep(0.5)

    # Aggregate
    ratings  = [v["rating"] for v in all_places.values() if v["rating"] is not None]
    reviews  = [v["user_ratings_total"] for v in all_places.values()
                if v["user_ratings_total"] is not None]

    result = {
        "competitor_count":    len(all_places),
        "avg_competitor_rating":  round(sum(ratings) / len(ratings), 2) if ratings else None,
        "avg_competitor_reviews": round(sum(reviews) / len(reviews), 1) if reviews else None,
        "max_competitor_reviews": max(reviews) if reviews else None,
    }

    cache[cache_key] = result
    return result


def load_centroids() -> pd.DataFrame:
    """
    Load NJ municipality centroids from pre-computed CSV.
    Expected columns: municipality_name, lat, lng

    If file doesn't exist, returns empty DataFrame — callers will fall back to geocoding.
    The centroids CSV can be generated from the NJ DEP shapefile:
      https://www.nj.gov/dep/gis/digidownload/zips/statewide/municipalityboundaries_shp.zip
    Or obtained from NJGIN Open Data: https://njgin.nj.gov/

    To generate from shapefile (requires geopandas):
      import geopandas as gpd
      gdf = gpd.read_file("municipalityboundaries_shp/Municipal_Boundaries_of_NJ.shp")
      gdf = gdf.to_crs(epsg=4326)
      gdf["lat"] = gdf.geometry.centroid.y
      gdf["lng"] = gdf.geometry.centroid.x
      gdf[["MUN_LABEL", "lat", "lng"]].rename(columns={"MUN_LABEL": "municipality_name"}).to_csv(...)
    """
    centroid_path = DATA_RAW / "nj_municipality_centroids.csv"
    if not centroid_path.exists():
        print("[04_places] WARNING: nj_municipality_centroids.csv not found.")
        print("  Will fall back to Google Geocoding API (incurs additional cost).")
        return pd.DataFrame(columns=["municipality_name", "lat", "lng"])

    df = pd.read_csv(centroid_path)
    df["municipality_name"] = df["municipality_name"].str.strip().str.upper()
    print(f"[04_places] Loaded {len(df):,} municipality centroids.")
    return df


def run(municipalities: pd.Series | None = None) -> pd.DataFrame:
    """
    Main entry point. Optionally pass a Series of municipality names to process.
    If None, loads census data to get the full NJ municipality list.
    """
    if not GOOGLE_PLACES_API_KEY:
        raise ValueError(
            "[04_places] GOOGLE_PLACES_API_KEY is not set. "
            "Set it as an environment variable: export GOOGLE_PLACES_API_KEY='your_key'"
        )

    # Get municipality list
    if municipalities is None:
        census_path = DATA_PROCESSED / "census_clean.csv"
        if not census_path.exists():
            raise FileNotFoundError(
                "[04_places] Run 02_census.py first to generate census_clean.csv"
            )
        municipalities = pd.read_csv(census_path)["municipality_name"]

    centroids_df = load_centroids()
    cache = load_cache()
    records = []

    print(f"[04_places] Processing {len(municipalities):,} municipalities...")
    print(f"[04_places] Estimated API calls: ~{len(municipalities) * len(PLACES_SEARCH_TYPES):,}")
    print(f"[04_places] Estimated cost: ~${len(municipalities) * len(PLACES_SEARCH_TYPES) * 0.032:.0f} USD")
    print("  (Cached results will be reused — actual cost may be lower)")

    for i, mun in enumerate(municipalities):
        # Get centroid
        row = centroids_df[centroids_df["municipality_name"] == mun]
        if not row.empty:
            lat = float(row.iloc[0]["lat"])
            lng = float(row.iloc[0]["lng"])
        else:
            # Fall back to geocoding
            print(f"  [{i+1}/{len(municipalities)}] Geocoding: {mun}")
            coords = geocode_municipality(mun)
            if coords is None:
                print(f"  WARNING: Could not geocode {mun} — skipping.")
                records.append({"municipality_name": mun, "competitor_count": None,
                                "avg_competitor_rating": None, "avg_competitor_reviews": None,
                                "max_competitor_reviews": None})
                continue
            lat, lng = coords
            time.sleep(0.2)

        result = fetch_competitors_for_municipality(mun, lat, lng, cache)
        result["municipality_name"] = mun
        records.append(result)
        save_cache(cache)   # save after each municipality

        if (i + 1) % 10 == 0:
            print(f"  [{i+1}/{len(municipalities)}] completed...")

    df = pd.DataFrame(records)
    path = DATA_PROCESSED / "places_clean.csv"
    df.to_csv(path, index=False)
    print(f"[04_places] Saved → {path}")
    return df


if __name__ == "__main__":
    run()
