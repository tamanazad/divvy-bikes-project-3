# Divvy Ridership Forecasting — DSDA 310 Project 3

Seven-day forecast of daily citywide Chicago Divvy ridership, built from calendar
year 2025 trip records and daily weather.

**Team:** Taman Azad, Isaac Guttormson
**Showcase:** Thursday 3 December 2026 · **Repo due:** Tuesday 2 December 2026

---

## The decision this serves

An operations manager deciding **how many bikes to stage tomorrow morning**. The
target is therefore total completed rides per local calendar day, citywide —
the quantity that determines how much fleet has to be in the street. Every
modelling choice traces back to that.

---

## Run the dashboard

```bash
python3 -m venv .venv && source .venv/bin/activate   # Windows: py -m venv .venv && .\\.venv\\Scripts\\Activate.ps1
pip install -r dashboard/requirements.txt
streamlit run dashboard/app.py
```

Opens at <http://localhost:8501>. Full notes, including what to do before
presenting live, are in [`dashboard/README.md`](dashboard/README.md).

---

## Run it from a clean clone

```bash
git clone https://github.com/tamanazad/divvy-bikes-project-3
cd divvy-bikes-project-3
pip install -r requirements.txt
python build_dataset.py          # ~2 min: downloads, aggregates, merges, verifies
jupyter lab 02_eda_milestone.ipynb
```

`build_dataset.py` needs no API key and no manual download. It fetches the twelve
2025 Divvy archives (~204 MB, cached in `data/raw/` and gitignored) and the
Open-Meteo ERA5 weather, then writes the modelling tables plus
`data/merge_report.txt`. Re-running it is safe — cached inputs are reused.

`data/weather_hourly_utc.csv` is committed, so a clean clone does **not** call
the weather API at all. It is only re-fetched if you delete that file — and the
Open-Meteo archive endpoint enforces a daily request quota per IP, so if you do
delete it you may get `Daily API request limit exceeded` and have to wait. Keep
the cached file unless you have a reason to re-pull.

A partial run for testing: `MONTHS=02,03 python build_dataset.py`.

---

## What is here

| Path | What it is |
|---|---|
| `build_dataset.py` | the whole pipeline: download → aggregate → merge → verify |
| `02_eda_milestone.ipynb` | the 19 Nov milestone: daily table, seasonal charts, merge verification, data quality, baseline plan |
| `data/data_description.md` | sources, units, exclusions, timezone decision, column notes |
| `data/divvy_daily_merged.csv` | **the forecasting target** — 365 rows |
| `data/divvy_hourly_merged.csv` | hourly grain, 8,759 rows |
| `data/station_profiles.csv` | per-station 2025 departure/arrival aggregates — 1,893 names |
| `data/station_hourly.csv` | per-station hour-of-day profile, weekday and weekend |
| `data/station_clusters.csv` | cluster assignment for the 584 stations that qualify |
| `data/merge_report.txt` | verification log from the last run |
| `dashboard/app.py` | the interactive Streamlit dashboard — see `dashboard/README.md` |
| `cluster.ipynb` | station clustering: usage-profile features, k selection, k-means, cluster map |
| `exploratory_findings.ipynb` | rides against temperature and weather: bins, histograms, box plots, outliers by temperature band |
| `PredictRides_LinearReg.ipynb` | **the forecasting model** (Isaac) — linear regression on daily weather and day of week, validated on January 2026, with the error analysis |
| `dataframe_merger.ipynb` | superseded — see below |

---

## Headline numbers

| | |
|---|---|
| Rides in scope, CY2025 | **5,552,941** |
| Peak month | August, 790,317 (14.2 % of the year) |
| Trough month | January, 138,651 |
| Seasonal swing | **5.70×** |
| Busiest / quietest day | 2 Aug, 32,308 · 29 Nov, 1,024 (snowstorm) |
| Member / casual | 64.0 % / 36.0 % |
| Best single weather predictor | apparent temperature, r = **+0.905** |
| Baseline to beat | **MAE 2,538** (lag-1), *not* 3,245 (lag-7) |

---

## Forecasting model

Built by Isaac in `PredictRides_LinearReg.ipynb`.

Ordinary least squares on four Januaries, 2022–2025 (n = 124 days). Predictors:
mean daily temperature, rain, snowfall, maximum wind speed, and day of week as
dummies. **Train R² 0.748.**

Evaluated on **January 2026** — a chronological holdout later than every training
day, scored against that month's actual weather. No random split, and no realised
ridership among the predictors.

| | |
|---|---|
| Mean absolute error | **718 rides/day** (22,252 rides over 31 days) |
| Lag-1 persistence on the same month | 1,564 rides/day |
| Net bias | **−4,522 rides, −3.3 %** (133,242 predicted vs 137,764 actual) |

The model beats same-day persistence by **54 %**. The net −3.3 % is worth reading
carefully, though: the cumulative chart shows the error **changes sign**. The model
runs high through the first week (cumulative **+4,500 rides by 4 January**), crosses
zero around the 9th, and runs low for the rest of the month (bottoming near
**−5,900** on the 24th). The two halves partly cancel, so the monthly total looks
more accurate than any individual week — a manager staging bikes off this would be
over-supplied in early January and under-supplied from mid-month on.

### Error analysis

In the same notebook:

- **Coefficient table** — standard errors, t statistics, p values, 95 % confidence
  intervals, adjusted R² and the F test. Temperature (**+266 rides per °C**),
  snowfall (**−337 per cm**) and rain (**−120 per mm**) are each significant at
  p < 0.001. Wind is not (p = 0.18). Against a Friday baseline, Sunday costs
  **−1,510 rides** and Saturday **−1,190**; Monday is not distinguishable from
  Friday.
- **Permutation importance** — predictors ranked by the R² they cost when shuffled.
- **Actual vs predicted**, plotted daily across January 2026.
- **Cumulative signed difference**, which is what exposes the sign change above —
  the single most useful chart here for anyone acting on the forecast.

---

## Two things that will bite anyone who touches this pipeline

**1. The weather must be pulled in UTC and converted, never requested in local
time.** Asking Open-Meteo for `timezone=America/Chicago` returns a uniform
24-hours-per-day grid that cannot represent either DST transition. We pull UTC
and `tz_convert`, which reproduces local time by construction — including the
missing 2025-03-09 02:00 and the doubled 2025-11-02 01:00.

**2. `data/open-meteo_chicago.xlsx` is in GMT and is deprecated.** It is kept
only as the audit exhibit in section 4 of the notebook.
`dataframe_merger.ipynb` joined it straight onto Divvy's local timestamps; that
join matches 100 % of rows and raises nothing, while attaching each ride the
weather from five or six hours earlier — 2.58 °C mean absolute error, 12.6 % of
ride-hours wrong by more than 5 °C, and hourly temperature-vs-rides correlation
cut from +0.585 to +0.497. `build_dataset.py` supersedes it and asserts zero
unmatched ride-hours so the failure can never be silent again.

---

## Status

- [x] CY2025 data acquired and reconciled (5,552,941 rides)
- [x] Daily ridership table
- [x] Seasonal visualisation
- [x] Weather merge **verified**
- [x] Data-quality summary
- [x] Baseline plan
- [x] Clustering — station usage profiles, k-means, k=4
- [x] Forecasting model and chronological evaluation — MAE 718/day on January 2026, against 1,564 for lag-1
- [x] Dashboard — Streamlit, five views, `streamlit run dashboard/app.py`
- [ ] Executive memo, 3 pages (2 Dec)

---

## Data sources

Divvy system data, `https://divvy-tripdata.s3.amazonaws.com/`, under the
[Divvy Data License Agreement](https://divvybikes.com/data-license-agreement).

Weather from the [Open-Meteo](https://open-meteo.com/) ERA5 archive
(Copernicus Climate Change Service).
