"""
src/pipeline.py
---------------
End-to-end pipeline orchestrator.
Runs all 7 steps in order with checkpointing:
  if a step's output file already exists, it is loaded from disk (skipped).
  Use --force to re-run all steps from scratch.

Usage:
  python src/pipeline.py              # run with checkpointing
  python src/pipeline.py --force      # re-run all steps
  python src/pipeline.py --skip-places  # skip Google Places (saves API cost during dev)
  python src/pipeline.py --from step3   # re-run from step 3 onward

COST ESTIMATE (one full run):
  - NJ Open Data (Socrata):   Free
  - Census API:               Free (key required)
  - Zillow ZHVI CSV:          Free (~15 MB download)
  - Google Places API:        ~$72–$128 USD
                              (564 towns × 4 keywords × $0.032/request)
                              Use --skip-places + manually provide a competitor CSV
                              during development to avoid repeated charges.
"""

import sys
import io
import argparse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Force UTF-8 output on Windows (avoids UnicodeEncodeError for arrow/checkmark chars)
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

import pandas as pd
from config.settings import DATA_PROCESSED, OUTPUT_DIR


def checkpoint_exists(filename: str) -> bool:
    return (DATA_PROCESSED / filename).exists()


def load_checkpoint(filename: str) -> pd.DataFrame:
    path = DATA_PROCESSED / filename
    print(f"[pipeline] ✓ Loading checkpoint: {path}")
    return pd.read_csv(path)


def run(force: bool = False, skip_places: bool = False, from_step: int = 1):
    print("=" * 70)
    print(" NJ Kitchen & Bath Remodeling Opportunity Pipeline")
    print("=" * 70)

    # ── Step 1: NJ Permits ─────────────────────────────────────────────────────
    if from_step <= 1 and (force or not checkpoint_exists("permits_clean.csv")):
        print("\n[pipeline] Step 1: NJ Construction Permits")
        from src._01_permits import run as run_permits
        permits_df = run_permits()
    else:
        permits_df = load_checkpoint("permits_clean.csv")

    # ── Step 2: Census ACS ─────────────────────────────────────────────────────
    if from_step <= 2 and (force or not checkpoint_exists("census_clean.csv")):
        print("\n[pipeline] Step 2: Census ACS")
        from src._02_census import run as run_census
        census_df = run_census()
    else:
        census_df = load_checkpoint("census_clean.csv")

    # ── Step 3: Zillow ─────────────────────────────────────────────────────────
    if from_step <= 3 and (force or not checkpoint_exists("zillow_clean.csv")):
        print("\n[pipeline] Step 3: Zillow ZHVI")
        from src._03_zillow import run as run_zillow
        zillow_df = run_zillow()
    else:
        zillow_df = load_checkpoint("zillow_clean.csv")

    # ── Step 4: Google Places ──────────────────────────────────────────────────
    if skip_places:
        print("\n[pipeline] Step 4: Google Places — SKIPPED (--skip-places flag)")
        if checkpoint_exists("places_clean.csv"):
            places_df = load_checkpoint("places_clean.csv")
        else:
            print("[pipeline] WARNING: No places_clean.csv found. "
                  "Creating empty stub — competition scores will use median imputation.")
            places_df = census_df[["municipality_name"]].copy()
            places_df["competitor_count"] = None
            places_df["avg_competitor_rating"] = None
            places_df["avg_competitor_reviews"] = None
            places_df["max_competitor_reviews"] = None
            places_df.to_csv(DATA_PROCESSED / "places_clean.csv", index=False)
    elif from_step <= 4 and (force or not checkpoint_exists("places_clean.csv")):
        print("\n[pipeline] Step 4: Google Places API")
        print("[pipeline] ⚠️  This step will call the Google Places API.")
        print("[pipeline] Estimated cost: ~$72–$128 USD for all 564 NJ municipalities.")
        confirm = input("[pipeline] Continue? (y/N): ").strip().lower()
        if confirm != "y":
            print("[pipeline] Skipping Places step. Run with --skip-places to suppress this prompt.")
            places_df = pd.read_csv(DATA_PROCESSED / "places_clean.csv") if checkpoint_exists("places_clean.csv") else census_df[["municipality_name"]].copy()
        else:
            from src._04_places import run as run_places
            places_df = run_places(municipalities=census_df["municipality_name"])
    else:
        places_df = load_checkpoint("places_clean.csv")

    # ── Step 5: Geography normalization + merge ────────────────────────────────
    if from_step <= 5 and (force or not checkpoint_exists("master_merged.csv")):
        print("\n[pipeline] Step 5: Geography normalization + merge")
        from src._05_normalize import build_canonical_list, merge_all_sources
        lookup = build_canonical_list(permits_df, census_df, zillow_df, places_df)
        master = merge_all_sources(lookup, permits_df, census_df, zillow_df, places_df)
    else:
        master = load_checkpoint("master_merged.csv")

    # ── Step 6: Feature engineering ───────────────────────────────────────────
    if from_step <= 6 and (force or not checkpoint_exists("features.csv")):
        print("\n[pipeline] Step 6: Feature engineering")
        from src._06_features import engineer_features
        features = engineer_features(master)
    else:
        features = load_checkpoint("features.csv")

    # ── Step 7: Scoring ────────────────────────────────────────────────────────
    print("\n[pipeline] Step 7: Opportunity scoring")
    from src._07_score import compute_opportunity_score, output_csv, sensitivity_analysis
    df_scored = compute_opportunity_score(features)
    df_output = output_csv(df_scored)
    sensitivity_analysis(df_scored)

    print("\n" + "=" * 70)
    print(f" ✅  Pipeline complete!")
    print(f"     Output: {OUTPUT_DIR / 'nj_opportunity_ranked.csv'}")
    print("=" * 70)
    return df_output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="NJ Remodel Opportunity Pipeline")
    parser.add_argument("--force", action="store_true", help="Re-run all steps")
    parser.add_argument("--skip-places", action="store_true",
                        help="Skip Google Places API (use cached or empty data)")
    parser.add_argument("--from", dest="from_step", type=int, default=1,
                        metavar="STEP", help="Re-run from this step number (1–7)")
    args = parser.parse_args()

    run(force=args.force, skip_places=args.skip_places, from_step=args.from_step)
