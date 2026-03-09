# NJ Kitchen & Bath Remodeling Opportunity Model

A reproducible Python pipeline to rank New Jersey municipalities by business opportunity
for kitchen and bath remodeling, using public data sources and the Google Places API.

## Project Structure

```
nj_remodel_opportunity/
├── config/
│   └── settings.py          # API keys, constants, weights
├── src/
│   ├── 01_permits.py        # NJ construction permit ingestion (Socrata)
│   ├── 02_census.py         # ACS data via Census API
│   ├── 03_zillow.py         # Zillow ZHVI CSV ingestion
│   ├── 04_places.py         # Google Places API competitor density
│   ├── 05_normalize.py      # Geography normalization (town name matching)
│   ├── 06_features.py       # Feature engineering
│   ├── 07_score.py          # Opportunity scoring model
│   └── pipeline.py          # Orchestrator: runs all steps end-to-end
├── data/
│   ├── raw/                 # Downloaded source files (gitignored)
│   └── processed/           # Cleaned, merged intermediate files
├── outputs/
│   └── nj_opportunity_ranked.csv   # Final deliverable
├── requirements.txt
└── README.md
```

## Data Sources

| Source | Geography | Update Cadence | Notes |
|---|---|---|---|
| NJ Open Data (Socrata) — Construction Permits | Municipality | Monthly | Permit type, value, count |
| Census ACS 5-Year (Census API) | Municipality (place) + County subdivision | Annual | Income, tenure, housing age |
| Zillow ZHVI City-level CSV | City | Monthly | Proxy for home value appreciation |
| Google Places API (Nearby Search) | Lat/Lng radius | On-demand | Competitor density, ratings |

## Quick Start

```bash
pip install -r requirements.txt

# Set your API keys in config/settings.py or as env vars:
export CENSUS_API_KEY="your_key"        # https://api.census.gov/data/key_signup.html
export GOOGLE_PLACES_API_KEY="your_key" # https://console.cloud.google.com/

python src/pipeline.py
```

## Output Schema

See `outputs/nj_opportunity_ranked.csv` — full schema documented in `src/07_score.py`.

## Assumptions & Limitations

- **Permit data** may undercount municipalities that self-report late or inconsistently.
- **Census ACS** place-level data covers incorporated places; unincorporated CDPs may be missing.
  Use county subdivision (MCD) data as fallback for full NJ municipal coverage.
- **Zillow** city names do not always match Census place names — fuzzy matching is required.
- **Google Places** radius searches overlap between nearby towns; competitor_count is an approximation.
- **Opportunity Score** weights are configurable and should be validated against ground-truth sales data.
