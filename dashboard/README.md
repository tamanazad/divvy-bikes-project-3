# Dashboard

Interactive Streamlit dashboard for the morning bike-staging decision.
Five views: seven-day outlook, where to stage, seasonality, weather, model accuracy.

## Setup

Run these **from the repo root**, once.

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r dashboard/requirements.txt
```

### Windows (PowerShell)

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r dashboard\requirements.txt
```

### Anaconda, either platform

If you would rather keep this with your other conda environments:

```bash
conda create -n divvy python=3.12 -y
conda activate divvy
pip install -r dashboard/requirements.txt
```

## Run

```bash
streamlit run dashboard/app.py
```

`app.py` finds `data/` by walking up from itself, so it works anywhere inside
the clone — `dashboard/app.py`, the repo root, wherever. It only needs to sit
somewhere under the `divvy-bikes-project-3` folder.

It opens at <http://localhost:8501>. `Ctrl-C` in the terminal stops it.
Edit `dashboard/app.py` and the page reloads on save — keep the browser open
beside the editor while you work.

## Before presenting

- The seven-day outlook calls the Open-Meteo forecast API live. **Open the
  dashboard once on the venue wifi before you present**, so the hour-long cache
  is warm and a slow network does not stall the demo.
- If the API is unreachable the outlook tab shows an error and the other four
  tabs still work; nothing else needs the network.
- Everything else reads the CSVs committed in `data/`. No downloads, no keys.

## What it reads

| File | Used for |
|---|---|
| `data/divvy_daily_merged.csv` | seasonality, weather, the model and its holdout |
| `data/station_clusters.csv` | the cluster map and the staging split |
| `data/station_hourly.csv` | hour-of-day shape per cluster |

## The model behind the outlook

Rides respond to temperature as an S-curve rather than a line, and
multiplicatively — so the model is a **cubic spline on apparent temperature**
with precipitation, snowfall, wind and day-of-week dummies, fitted to
**log rides**. A plain linear fit loses to the "same as yesterday" baseline;
this specification beats it.

Scored on a chronological holdout, the last 8 weeks of 2025, on the 46
non-holiday days — model and baselines on the same days:

| | MAE, rides/day |
|---|---|
| **Model** | **1,265** |
| Baseline: yesterday (lag-1) | 2,013 |
| Baseline: same weekday last week (lag-7) | 3,834 |

The 22 Dec – 1 Jan window is reported separately inside the app, because the
model over-predicted Christmas Day by a factor of five. With one calendar year
of data and that year's Christmas inside the holdout, it has never seen a
holiday collapse and cannot anticipate one.
