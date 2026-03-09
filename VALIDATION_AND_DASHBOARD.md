# Validation Checklist & Dashboard Recommendations
## NJ Kitchen & Bath Remodeling Opportunity Model

---

## ✅ Validation Checklist

Run this checklist after each pipeline execution before using results for business decisions.

### Data Ingestion

#### NJ Permits (01_permits.py)
- [ ] `permits_clean.csv` exists and has > 400 rows (< 400 suggests a Socrata filter issue)
- [ ] `permit_count` values are non-negative integers
- [ ] `total_permit_value` is numeric; check that P95 value is < $10M (outlier sentinel)
- [ ] Municipality name coverage: compare unique names to known NJ municipality list
- [ ] Check for any municipality appearing in BOTH "BOROUGH" and non-borough form
- [ ] Confirm `permit_date` range covers expected years (e.g., 2019–2024)
- [ ] Flag: if any single municipality has > 10,000 permits, likely a data artifact

#### Census ACS (02_census.py)
- [ ] `census_clean.csv` has 500–564 rows (Census recognizes ~564 NJ municipalities)
- [ ] `median_household_income` range: $30,000–$250,000 (NJ range); flag outliers
- [ ] `pct_owner_occupied` range: [0, 1]; values > 1 indicate a calculation error
- [ ] `pct_homes_pre_1980` range: [0, 1]
- [ ] `total_households` > 0 for all rows
- [ ] Check that "Princeton" appears as ONE row (post-2013 merger), not two
- [ ] Confirm no Census sentinel value (-666666666) remains in output

#### Zillow (03_zillow.py)
- [ ] `zillow_clean.csv` has 150–300 rows for NJ (Zillow suppresses small markets)
- [ ] `latest_zhvi` range: $100,000–$3,000,000 for NJ (flag values outside this range)
- [ ] `zhvi_1yr_chg_pct` range: [-0.30, +0.50] (flag extreme values)
- [ ] `zhvi_3yr_chg_pct` range: [-0.30, +2.00] (COVID-era appreciation was very high)
- [ ] Verify latest ZHVI date column is within last 3 months of pipeline run date

#### Google Places (04_places.py)
- [ ] `places_clean.csv` row count matches census municipality count
- [ ] `competitor_count_5mi` range: [0, 200]; values > 200 suggest an API error
- [ ] `avg_competitor_rating` range: [1.0, 5.0] or NULL
- [ ] Check that urban centers (Newark, Jersey City, Hoboken) have high competitor counts
- [ ] Check that rural towns (Stow Creek, Alloway) have low competitor counts
- [ ] Verify cache file exists at `data/raw/places_cache.json` after run

### Geography Normalization (05_normalize.py)
- [ ] `geo_lookup.csv` has same row count as census municipalities
- [ ] Match rate for permits: > 85%
- [ ] Match rate for Zillow: > 65% (Zillow suppresses small markets — lower is expected)
- [ ] Match rate for Places: > 90%
- [ ] Manually verify 5 known problem pairs:
      - "Princeton" (merged borough/township)
      - "Egg Harbor City" vs "Egg Harbor Township"
      - "Neptune City Borough" vs "Neptune Township"
      - "Rockaway Borough" vs "Rockaway Township"
      - "South Orange Village"
- [ ] `master_merged.csv` has 500–564 rows (no duplicates from merge)

### Feature Engineering (06_features.py)
- [ ] No `permits_per_1000_hh` value > 500 (extreme = data artifact)
- [ ] `low_confidence_flag = 1` for < 20% of municipalities (> 20% suggests data gaps)
- [ ] `median_home_value_source` distribution: check ratio of "zillow" vs "acs"
- [ ] Print correlation matrix: `permits_per_1000_hh` should correlate with demand

### Scoring Model (07_score.py)
- [ ] `opportunity_score` range: 0–100 for all rows
- [ ] `opportunity_rank` is unique integer for each row, no ties at top
- [ ] Top 10 towns are plausible: expect affluent, active-remodel suburbs (e.g., Short Hills,
      Summit, Westfield, Ridgewood, Montclair area — NOT rural towns or industrial cities)
- [ ] Bottom 10 towns are plausible: expect rural, low-income, or high-competition areas
- [ ] Sensitivity analysis results show consistent top-tier towns across weight schemes
      (if rankings flip dramatically, the model is unstable — revisit feature engineering)
- [ ] `low_confidence_flag = 1` towns are not in the top 20

### Sanity Cross-checks (manual)
- [ ] Pick 3 towns you know well (e.g., Ridgewood, Newark, Princeton):
      Do their scores match your intuition? Document reasoning.
- [ ] Compare top-ranked towns to NARI (National Association of the Remodeling Industry)
      NJ chapter active market data if available.
- [ ] Compare against your own Cortona Design historical project locations.

---

## 📊 Dashboard Recommendations

### Recommended Tool: Streamlit (Python-native, fastest to deploy)
Alternative: Tableau Public, Google Looker Studio (free, data upload)

### Dashboard Layout

#### Page 1: NJ Opportunity Map
- **Choropleth map** of NJ municipalities colored by `opportunity_score` (0–100)
  - Use `geopandas` + `folium` or `plotly` with NJ GIS shapefile
  - Color ramp: dark red (low) → yellow → dark green (high)
- **Tooltip on hover**: town name, rank, score, top 2 contributing sub-scores
- **Filter panel**: min household count, min income, min ZHVI
- **Toggle**: show/hide competitor location pins (from Places data)

#### Page 2: Town Deep-Dive
- Search / select box for municipality
- **Radar chart** (spider chart): 4 sub-scores plotted as axes
  - Helps visualize the specific opportunity profile per town
- **Comparison bar**: selected town vs. NJ median vs. top-ranked town
- **Feature table**: all raw feature values with data source labels
- **Confidence indicator**: green/yellow/red based on `low_confidence_flag` + imputation counts

#### Page 3: Top 50 Ranked Table
- Sortable, filterable table
- Columns: rank, town, score, demand, affluence, housing age, competition, households
- Export to CSV button
- Color-coded cells: green (high), yellow (mid), red (low) per feature

#### Page 4: Model Controls (for internal use)
- Sliders for SCORE_WEIGHTS (demand, affluence, housing_age, competition_advantage)
- Live re-ranking as weights change
- Side-by-side rank comparison: default vs. custom weights
- Sensitivity analysis output panel

### Streamlit Quick-Start Code Snippet

```python
import streamlit as st
import pandas as pd
import plotly.express as px

df = pd.read_csv("outputs/nj_opportunity_ranked.csv")
# Load NJ shapefile GeoJSON from:
# https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_admin_2_counties.geojson
# or NJ-specific: https://njgin.nj.gov/

st.title("NJ Remodeling Opportunity Map")

fig = px.choropleth(
    df,
    locations="municipality_canonical",
    color="opportunity_score",
    color_continuous_scale="RdYlGn",
    range_color=[0, 100],
    title="Opportunity Score by Municipality",
)
st.plotly_chart(fig)

st.dataframe(
    df[["opportunity_rank", "municipality_canonical", "opportunity_score",
        "demand_score", "affluence_score", "housing_age_score",
        "competition_advantage_score", "total_households"]]
    .head(50)
)
```

### Future Enhancements (Post-V1)
1. **Homeowner age data** (ACS B01001): households aged 45–65 drive remodel spend
2. **Recent home sale volume** (county recorder or Zillow sale counts): activity proxy
3. **Income growth trend** (multi-year ACS comparison): not just current income level
4. **Drive-time isochrones** from Cortona Design's Upper Saddle River location:
   prioritize towns within 30-min drive using Google Distance Matrix API
5. **Seasonal adjustment**: NJ permits are highly seasonal (spring peak);
   normalize by month if pulling partial-year data
6. **Lead source matching**: overlay with Cortona's actual lead/project ZIP codes
   to validate model against real conversions
