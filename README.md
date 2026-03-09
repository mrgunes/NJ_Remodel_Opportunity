# NJ Kitchen & Bath Remodeling Opportunity Model

A reproducible Python pipeline to rank New Jersey municipalities by business opportunity
for kitchen and bath remodeling, using public data sources and the Google Places API.

## Project Structure

```
nj_remodel_opportunity/
├── config/
│   └── settings.py          # API keys, constants, weights
├── src/
│   ├── _01_permits.py       # NJ construction permit ingestion
│   ├── _02_census.py        # ACS data via Census API
│   ├── _03_zillow.py        # Zillow home value CSV ingestion
│   ├── _04_places.py        # Google Places API competitor density
│   ├── _05_normalize.py     # Geography normalization (town name matching)
│   ├── _06_features.py      # Feature engineering
│   ├── _07_score.py         # Opportunity scoring model
│   └── pipeline.py          # Orchestrator: runs all steps end-to-end
├── data/
│   ├── raw/                 # Downloaded source files (gitignored)
│   └── processed/           # Cleaned, merged intermediate files (gitignored)
├── outputs/
│   ├── nj_opportunity_ranked.csv   # Final ranked output (gitignored)
│   └── dashboard.html              # Interactive visual dashboard (open in browser)
├── .env                     # Your API keys — never commit this file
├── requirements.txt
└── README.md
```

---

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Add your API keys to the .env file (see section below)

# 3. Run the pipeline (skip Google Places during dev to avoid API charges)
python src/pipeline.py --skip-places

# 4. Open the dashboard
outputs/dashboard.html   # just double-click it in Explorer
```

---

## API Keys Setup

Copy your keys into the `.env` file in the project root:

```
CENSUS_API_KEY=your_key_here
GOOGLE_PLACES_API_KEY=your_key_here
SOCRATA_APP_TOKEN=your_token_here
```

The app loads them automatically on every run — no `export` or `set` needed.

---

### 1. Census API Key — Free, instant

Used for: ACS income, housing age, and tenure data (Step 2).

1. Go to: [api.census.gov/data/key_signup.html](https://api.census.gov/data/key_signup.html)
2. Fill in your name and email address
3. Click **Request Key** — your key arrives by email within a minute
4. Paste it into `.env` as `CENSUS_API_KEY=...`

---

### 2. Google Places API Key — ~$72–$128 per full run

Used for: competitor density within 5 miles of each NJ municipality (Step 4).

> **Cost warning:** A full run queries 564 towns × 4 search keywords = 2,256 requests at $0.032 each ≈ $72–$128.
> Use `--skip-places` during development to avoid charges. Only run Step 4 when you need fresh competitor data.

1. Go to: [console.cloud.google.com](https://console.cloud.google.com)
2. Create a new project (or select an existing one)
3. Go to **APIs & Services → Library**
4. Search for **Places API (New)** and click **Enable**
5. Go to **APIs & Services → Credentials**
6. Click **Create Credentials → API Key**
7. Copy the key and paste into `.env` as `GOOGLE_PLACES_API_KEY=...`
8. Recommended: click **Edit API key** → restrict it to "Places API (New)" only

---

### 3. NJ Open Data App Token — Free, optional but recommended

Used for: fetching NJ construction permit data without rate limits (Step 1).

> Without this token the pipeline still works, but unauthenticated requests are throttled to ~1 req/sec
> and may be blocked on large downloads. With a token there is no rate limit.

1. Go to: [data.nj.gov](https://data.nj.gov)
2. Click **Sign In** (top right) → create a free account
3. After signing in, click your name → **My Profile**
4. Click **App Tokens** in the left sidebar
5. Click **Create New App Token** → give it a name (e.g. "NJ Remodel Pipeline")
6. Copy the **App Token** value and paste into `.env` as `SOCRATA_APP_TOKEN=...`

---

## Pipeline Steps

| Step | Script              | Description                           | API Required          |
| ---- | ------------------- | ------------------------------------- | --------------------- |
| 1    | `_01_permits.py`    | NJ construction permit ingestion      | NJ Open Data (free)   |
| 2    | `_02_census.py`     | ACS income, tenure, housing age       | Census API key        |
| 3    | `_03_zillow.py`     | Zillow home value data                | None (CSV download)   |
| 4    | `_04_places.py`     | Google Places competitor density      | Google Places API key |
| 5    | `_05_normalize.py`  | Geography normalization + merge       | None                  |
| 6    | `_06_features.py`   | Feature engineering                   | None                  |
| 7    | `_07_score.py`      | Opportunity scoring + ranking         | None                  |

### Run options

```bash
python src/pipeline.py                  # run with resume (skips completed steps)
python src/pipeline.py --force          # re-run all steps from scratch
python src/pipeline.py --skip-places    # skip Step 4 (saves Google API cost)
python src/pipeline.py --from 3         # re-run from Step 3 onward
```

---

## Scoring Model

The opportunity score (0–100) is a weighted sum of four normalized sub-scores:

| Component             | Weight | Proxy Metric                             |
| --------------------- | ------ | ---------------------------------------- |
| Demand                | 35%    | Alteration permits per 1,000 households  |
| Affluence             | 25%    | Median household income + home value     |
| Housing Age           | 20%    | % homes built before 1980                |
| Competition Advantage | 20%    | Competitor count / rating within 5 miles |

Weights are configurable in `config/settings.py` under `SCORE_WEIGHTS`.

---

## Data Sources

| Source                               | Geography                         | Update Cadence |
| ------------------------------------ | --------------------------------- | -------------- |
| NJ Open Data — Construction Permits  | Municipality                      | Monthly        |
| Census ACS 5-Year                    | Municipality / County subdivision | Annual         |
| Zillow Home Value Index City CSV     | City                              | Monthly        |
| Google Places API (Nearby Search)    | Lat/Lng radius                    | On-demand      |

---

## Assumptions & Limitations

- **Permit data** may undercount municipalities that self-report late or inconsistently.
- **Census ACS** place-level data covers incorporated places; unincorporated CDPs may be missing.
  County subdivision (MCD) data is used as a fallback for full NJ municipal coverage.
- **Zillow** city names do not always match Census place names — fuzzy matching bridges the gap.
- **Google Places** radius searches overlap between nearby towns; `competitor_count` is an approximation.
- **Opportunity Score** weights should be validated against ground-truth sales data before acting on results.
