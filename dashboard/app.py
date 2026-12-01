"""
Divvy operations dashboard — DSDA 310 Project 3.

Run from the repo root:  streamlit run dashboard/app.py
"""
from pathlib import Path
import json
import urllib.request

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sklearn.linear_model import LinearRegression
from sklearn.preprocessing import SplineTransformer
from pandas.tseries.holiday import USFederalHolidayCalendar

# ---------------------------------------------------------------- setup
st.set_page_config(page_title="Divvy operations dashboard", page_icon="🚲",
                   layout="wide", initial_sidebar_state="expanded")

def _find_data():
    """Walk up from this file for the repo's data/ folder, so the app runs
    whether it sits in dashboard/ or at the repo root."""
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        candidate = parent / "data" / "divvy_daily_merged.csv"
        if candidate.exists():
            return candidate.parent
    raise FileNotFoundError(
        "Could not find data/divvy_daily_merged.csv above " + str(here.parent) +
        ".\nPut app.py inside your divvy-bikes-project-3 clone and run it from there."
    )


DATA = _find_data()
LAT, LON = 41.8781, -87.6298
HOLDOUT_WEEKS = 8

CLUSTER_ORDER = ["Morning origin", "Workday destination",
                 "Mixed neighbourhood", "Leisure / lakefront"]
# validated all-pairs for colour-vision deficiency (see dataviz palette check)
CLUSTER_COLOR = dict(zip(CLUSTER_ORDER, ["#2a78d6", "#d94f9e", "#1baf7a", "#eda100"]))
INK, MUTED, GRID, SURFACE = "#0b0b0b", "#52514e", "#e8e7e3", "#fcfcfb"

DOW = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
N_KNOTS = 5          # cubic spline on apparent temperature

_cal = USFederalHolidayCalendar()
HOLIDAYS = set(_cal.holidays(start="2024-12-01", end="2027-06-30"))
HOLIDAYS |= {pd.Timestamp(y, 12, 24) for y in (2024, 2025, 2026)}
HOLIDAYS |= {pd.Timestamp(y, 12, 31) for y in (2024, 2025, 2026)}


def festive(dates):
    """22 Dec - 1 Jan. Ridership collapses then in a way one year of data
    cannot teach the model, so these days are reported separately."""
    d = pd.to_datetime(pd.Series(list(dates)))
    return (((d.dt.month == 12) & (d.dt.day >= 22)) | ((d.dt.month == 1) & (d.dt.day == 1))).to_numpy()


def style(fig, height=380, legend=True):
    """Legend sits below the plot so it never collides with the title."""
    fig.update_layout(
        height=height + (46 if legend else 0), paper_bgcolor=SURFACE, plot_bgcolor=SURFACE,
        margin=dict(l=10, r=10, t=44, b=64 if legend else 10),
        font=dict(color=MUTED, size=12), hovermode="x unified",
        showlegend=legend,
        title=dict(font=dict(color=INK, size=15), x=0, xanchor="left", y=0.97, yanchor="top"),
        legend=dict(orientation="h", yanchor="top", y=-0.18, x=0, title=None),
    )
    fig.update_xaxes(showgrid=False, linecolor="#d6d5d0")
    fig.update_yaxes(gridcolor=GRID, zeroline=False, linecolor=SURFACE)
    return fig


# ---------------------------------------------------------------- data
@st.cache_data
def load_daily():
    d = pd.read_csv(DATA / "divvy_daily_merged.csv", parse_dates=["date"])
    return d.sort_values("date").reset_index(drop=True)


@st.cache_data
def load_clusters():
    c = pd.read_csv(DATA / "station_clusters.csv")
    h = pd.read_csv(DATA / "station_hourly.csv")
    h = h[h.station.isin(c.station)]
    h["share"] = h.rides / h.groupby("station").rides.transform("sum")
    return c, h


def make_design(fit_frame):
    """Rides respond to temperature as an S-curve, not a line, and multiplicatively.
    So: a cubic spline on apparent temperature, and log rides as the target."""
    spline = SplineTransformer(n_knots=N_KNOTS, degree=3, include_bias=False)
    spline.fit(fit_frame[["apparent_temperature"]])

    def design(frame):
        return np.column_stack([
            np.ones(len(frame)),
            spline.transform(frame[["apparent_temperature"]]),
            frame.precipitation.to_numpy(float),
            frame.snowfall.to_numpy(float),
            frame.wind_speed_10m.to_numpy(float),
            *[frame.dow_name.eq(k).to_numpy(float) for k in DOW],
        ])
    return design


@st.cache_resource
def fit_models(daily):
    """Chronological holdout, plus a full-year model for the live outlook."""
    cut = daily.date.max() - pd.Timedelta(weeks=HOLDOUT_WEEKS)
    train, test = daily[daily.date <= cut].copy(), daily[daily.date > cut].copy()

    d_tr = make_design(train)
    m = LinearRegression().fit(d_tr(train), np.log(train.rides))
    test = test.assign(pred=np.exp(m.predict(d_tr(test))))

    # baselines the brief asks for, built only from information available on the day
    hist = daily.set_index("date").rides
    test["lag1"] = [hist.get(d - pd.Timedelta(days=1), np.nan) for d in test.date]
    test["lag7"] = [hist.get(d - pd.Timedelta(days=7), np.nan) for d in test.date]

    # the live model sees the whole year; the interval comes from holdout error,
    # measured in log space because the model is multiplicative
    d_full = make_design(daily)
    full = LinearRegression().fit(d_full(daily), np.log(daily.rides))

    test["festive"] = festive(test.date)
    log_err = np.log(test.rides) - np.log(test.pred)
    spread = {
        "log_sd_typical": float(log_err[~test.festive].std(ddof=1)),
        "log_sd_all": float(log_err.std(ddof=1)),
        "mae_typical": float((test.pred - test.rides)[~test.festive].abs().mean()),
        "mae_all": float((test.pred - test.rides).abs().mean()),
    }
    return train, test, (full, d_full), spread


@st.cache_data(ttl=3600)
def fetch_outlook():
    """Live Chicago forecast, aggregated to local days exactly as training was."""
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={LAT}&longitude={LON}"
           "&hourly=temperature_2m,apparent_temperature,precipitation,snowfall,"
           "wind_speed_10m,cloud_cover&timezone=UTC&temperature_unit=fahrenheit"
           "&precipitation_unit=inch&wind_speed_unit=mph&forecast_days=9")
    with urllib.request.urlopen(url, timeout=30) as r:
        payload = json.load(r)
    h = pd.DataFrame(payload["hourly"])
    h["local"] = (pd.to_datetime(h.time, utc=True)
                    .dt.tz_convert("America/Chicago").dt.tz_localize(None))
    h["date"] = h.local.dt.floor("D")
    g = h.groupby("date").agg(
        temperature_2m=("temperature_2m", "mean"),
        apparent_temperature=("apparent_temperature", "mean"),
        precipitation=("precipitation", "sum"), snowfall=("snowfall", "sum"),
        wind_speed_10m=("wind_speed_10m", "mean"), hours=("temperature_2m", "size"),
    ).reset_index()
    g = g[g.hours == 24]                       # complete local days only
    today = pd.Timestamp.now(tz="America/Chicago").normalize().tz_localize(None)
    g = g[g.date >= today].head(7).reset_index(drop=True)
    g["dow_name"] = g.date.dt.day_name()
    return g


daily = load_daily()
clusters, hourly = load_clusters()
train, test, (full_model, full_design), spread = fit_models(daily)
log_sd = spread["log_sd_typical"]

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("### The decision this serves")
    st.markdown(
        "**How many bikes should be staged tomorrow morning, and where?**\n\n"
        "Every view answers one part of that: how many rides to expect, how wrong "
        "that figure is likely to be, and which kind of station needs the bikes."
    )
    st.divider()
    st.caption(
        f"Trips: Divvy CY2025, {daily.rides.sum():,} rides over {len(daily)} days.  \n"
        "Weather: Open-Meteo ERA5 for history, Open-Meteo forecast for the outlook.  \n"
        f"Holdout: last {HOLDOUT_WEEKS} weeks of 2025, chronological."
    )

st.title("Divvy operations dashboard")
st.caption("Chicago · daily citywide ridership · built for the morning staging decision")

tab_outlook, tab_where, tab_season, tab_weather, tab_model = st.tabs(
    ["Seven-day outlook", "Where to stage", "Seasonality", "Weather", "Model accuracy"])

# ---------------------------------------------------------------- 1. outlook
with tab_outlook:
    try:
        out = fetch_outlook()
        log_pred = full_model.predict(full_design(out))
        out["pred"] = np.exp(log_pred)
        out["lo"] = np.exp(log_pred - 1.96 * log_sd)
        out["hi"] = np.exp(log_pred + 1.96 * log_sd)

        issued = pd.Timestamp.now(tz="America/Chicago")
        st.markdown(f"**Issued {issued:%A %d %B %Y, %H:%M} Central** — from the live "
                    "Chicago forecast. Forecast weather only; no realised ridership.")

        head = out.iloc[0]
        c1, c2, c3 = st.columns(3)
        c1.metric(f"{head.date:%A %d %b} — expected rides", f"{head.pred:,.0f}",
                  help="Point forecast from the full-year model.")
        c2.metric("Likely range (95%)", f"{head.lo:,.0f} – {head.hi:,.0f}",
                  help="±1.96 × holdout residual spread, measured in log space, so the "
                       "band scales with the forecast. Excludes 22 Dec – 1 Jan.")
        c3.metric("Next 7 days total", f"{out.pred.sum():,.0f}")

        fig = go.Figure()
        fig.add_trace(go.Scatter(x=list(out.date) + list(out.date[::-1]),
                                 y=list(out.hi) + list(out.lo[::-1]), fill="toself",
                                 fillcolor="rgba(42,120,214,0.13)", line=dict(width=0),
                                 hoverinfo="skip", name="95% range"))
        fig.add_trace(go.Scatter(x=out.date, y=out.pred, mode="lines+markers",
                                 line=dict(color="#2a78d6", width=3),
                                 marker=dict(size=9), name="Expected rides"))
        fig.update_layout(title="Expected daily rides, next seven days")
        st.plotly_chart(style(fig, 400), use_container_width=True)

        out["flag"] = np.where(festive(out.date), "holiday period",
                       np.where(out.date.isin(HOLIDAYS), "public holiday", ""))
        show = out[["date", "dow_name", "pred", "lo", "hi", "temperature_2m",
                    "precipitation", "snowfall", "flag"]].copy()
        show.columns = ["Date", "Day", "Expected", "Low", "High",
                        "Temp °F", "Precip in", "Snow in", "Note"]
        show["Date"] = show["Date"].dt.strftime("%a %d %b")
        st.dataframe(
            show.style.format({"Expected": "{:,.0f}", "Low": "{:,.0f}", "High": "{:,.0f}",
                               "Temp °F": "{:.0f}", "Precip in": "{:.2f}", "Snow in": "{:.2f}"}),
            use_container_width=True, hide_index=True)

        st.markdown("#### What to stage, by station type")
        share = (clusters.groupby("cluster").dep.sum() / clusters.dep.sum()).reindex(CLUSTER_ORDER)
        am = (clusters.groupby("cluster").wd_am.sum() / clusters.groupby("cluster").dep.sum()).reindex(CLUSTER_ORDER)
        plan = pd.DataFrame({
            "Station type": CLUSTER_ORDER,
            "Stations": clusters.cluster.value_counts().reindex(CLUSTER_ORDER).values,
            "Share of rides": share.values,
            f"Expected rides {head.date:%a}": (share.values * head.pred),
            "Of which 06:00–08:59": (share.values * head.pred * am.values),
        })
        st.dataframe(
            plan.style.format({"Share of rides": "{:.0%}",
                               f"Expected rides {head.date:%a}": "{:,.0f}",
                               "Of which 06:00–08:59": "{:,.0f}"}),
            use_container_width=True, hide_index=True)
        if out.flag.ne("").any():
            st.warning("A holiday falls in this window. The model has one year of data "
                       "and that year's Christmas sits in the holdout, so it has never "
                       "learned the holiday collapse — it over-predicted Christmas Day "
                       "2025 by a factor of five. Discount flagged days heavily.")
        st.caption(
            "Rides split by each cluster's 2025 share. **Morning origin** stations need "
            "bikes in place before the 06:00–08:59 window; **Workday destination** stations "
            "need empty docks then, and fill up by 17:00. Shares are stable across the year, "
            "so this split carries forward; the citywide total is what moves."
        )
    except Exception as exc:                      # a live demo should degrade, not crash
        st.error("Could not reach the Open-Meteo forecast API.")
        st.caption(f"{type(exc).__name__}: {exc}")
        st.info("Every other tab works offline from the committed CSVs.")

# ---------------------------------------------------------------- 2. clusters
with tab_where:
    st.markdown("#### Four kinds of station, found from usage alone")
    st.caption("k-means on five volume-normalised features. No geography went into the "
               "model — the pattern on the map is a result, not an input.")

    left, right = st.columns([3, 2])
    with left:
        fig = go.Figure()
        for name in CLUSTER_ORDER:
            s = clusters[clusters.cluster == name]
            fig.add_trace(go.Scattermap(
                lat=s.lat, lon=s.lng, mode="markers", name=name,
                marker=dict(size=np.clip(s.dep / 1200, 5, 18), color=CLUSTER_COLOR[name]),
                text=s.station,
                hovertemplate="<b>%{text}</b><br>" + name + "<br>%{customdata:,} departures<extra></extra>",
                customdata=s.dep))
        fig.update_layout(
            map=dict(style="carto-positron", center=dict(lat=41.90, lon=-87.65), zoom=10),
            height=560, margin=dict(l=0, r=0, t=0, b=0), hovermode="closest",
            legend=dict(orientation="h", yanchor="bottom", y=1.01, x=0, title=None))
        st.plotly_chart(fig, use_container_width=True)
    with right:
        shape = (hourly.merge(clusters[["station", "cluster"]], on="station")
                 .groupby(["cluster", "daytype", "hour"]).share.mean().reset_index())
        for dt in ["weekday", "weekend"]:
            fig = go.Figure()
            for name in CLUSTER_ORDER:
                d = shape[(shape.cluster == name) & (shape.daytype == dt)].sort_values("hour")
                fig.add_trace(go.Scatter(x=d.hour, y=100 * d.share, name=name,
                                         line=dict(color=CLUSTER_COLOR[name], width=2.4)))
            fig.update_layout(title=f"{dt.capitalize()} shape (% of the station's year)")
            fig.update_xaxes(dtick=3, title="hour")
            st.plotly_chart(style(fig, 258, legend=(dt == "weekday")), use_container_width=True)

    summary = pd.DataFrame({
        "Station type": CLUSTER_ORDER,
        "Stations": clusters.cluster.value_counts().reindex(CLUSTER_ORDER).values,
        "Share of rides": (clusters.groupby("cluster").dep.sum() / clusters.dep.sum()).reindex(CLUSTER_ORDER).values,
        "Member share": (clusters.groupby("cluster").member.sum() / clusters.groupby("cluster").dep.sum()).reindex(CLUSTER_ORDER).values,
        "What it means operationally": [
            "Residential. Bikes leave in the morning — stage them here overnight.",
            "Offices and Metra. Bikes arrive 06:00–09:00 and leave at 17:00 — keep docks free in the morning.",
            "The broad middle. Mild commute shape, no strong direction.",
            "Lakefront and tourist. Weekend and midday; the most weather-sensitive group.",
        ],
    })
    st.dataframe(summary.style.format({"Share of rides": "{:.0%}", "Member share": "{:.0%}"}),
                 use_container_width=True, hide_index=True)

# ---------------------------------------------------------------- 3. seasonality
with tab_season:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Rides, CY2025", f"{daily.rides.sum():,}")
    c2.metric("Busiest day", f"{daily.rides.max():,}",
              help=str(daily.loc[daily.rides.idxmax(), 'date'].date()))
    c3.metric("Quietest day", f"{daily.rides.min():,}",
              help=str(daily.loc[daily.rides.idxmin(), 'date'].date()))
    c4.metric("Seasonal swing, Aug vs Jan", "5.7×")

    fig = go.Figure(go.Scatter(x=daily.date, y=daily.rides, mode="lines",
                               line=dict(color="#2a78d6", width=1.6), name="Rides"))
    fig.add_trace(go.Scatter(x=daily.date, y=daily.rides.rolling(7, center=True).mean(),
                             mode="lines", line=dict(color="#d94f9e", width=2.6),
                             name="7-day average"))
    fig.update_layout(title="Daily rides across 2025")
    st.plotly_chart(style(fig, 360), use_container_width=True)

    c1, c2 = st.columns(2)
    with c1:
        m = daily.groupby("month").rides.sum()
        fig = go.Figure(go.Bar(x=[pd.Timestamp(2025, i, 1).strftime("%b") for i in m.index],
                               y=m.values, marker_color="#2a78d6"))
        fig.update_layout(title="Rides by month")
        st.plotly_chart(style(fig, 320, legend=False), use_container_width=True)
    with c2:
        order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        w = daily.groupby("dow_name").rides.mean().reindex(order)
        fig = go.Figure(go.Bar(x=order, y=w.values, marker_color="#1baf7a"))
        fig.update_layout(title="Average rides by day of week")
        st.plotly_chart(style(fig, 320, legend=False), use_container_width=True)

    st.caption("One calendar year is one winter and one summer. Nothing here can "
               "separate a seasonal pattern from something specific to 2025.")

# ---------------------------------------------------------------- 4. weather
with tab_weather:
    c1, c2 = st.columns([3, 2])
    with c1:
        fig = go.Figure(go.Scatter(
            x=daily.apparent_temperature, y=daily.rides, mode="markers",
            marker=dict(size=7, color="#2a78d6", opacity=.55,
                        line=dict(width=1, color=SURFACE)),
            text=daily.date.dt.strftime("%d %b"),
            hovertemplate="%{text}<br>%{x:.0f} °F · %{y:,} rides<extra></extra>"))
        fig.update_layout(title="Rides against how cold it feels")
        fig.update_xaxes(title="apparent temperature °F")
        st.plotly_chart(style(fig, 400, legend=False).update_layout(hovermode="closest"),
                        use_container_width=True)
        st.caption("Apparent temperature is the strongest single predictor in the data "
                   "(r = +0.905). The curve flattens above about 70 °F, so a straight "
                   "line misfits the top of the range.")
    with c2:
        d = daily.copy()
        d["cond"] = np.select([d.snowfall > 0.01, d.precipitation > 0.01],
                              ["Snow", "Rain"], default="Dry")
        d["season"] = np.where(d.month.isin([11, 12, 1, 2, 3]), "Nov–Mar", "Apr–Oct")
        fig = go.Figure()
        for cond, col in [("Dry", "#2a78d6"), ("Rain", "#1baf7a"), ("Snow", "#eda100")]:
            sub = d[d.cond == cond]
            fig.add_trace(go.Bar(x=["Nov–Mar", "Apr–Oct"],
                                 y=[sub[sub.season == s].rides.mean() for s in ["Nov–Mar", "Apr–Oct"]],
                                 name=cond, marker_color=col))
        fig.update_layout(title="Average rides by condition, within season", barmode="group")
        st.plotly_chart(style(fig, 400).update_layout(hovermode="closest"),
                        use_container_width=True)
        st.caption("Split by season on purpose. Compared across the whole year, snow "
                   "looks catastrophic and rain looks irrelevant — but 98% of snow days "
                   "are Nov–Mar, so that comparison is mostly winter against summer. "
                   "Within winter, rain days are **busier** than dry days, because a "
                   "rainy January day is a warm January day.")

# ---------------------------------------------------------------- 5. model
with tab_model:
    typical = ~test.festive                       # same days for model and baselines
    mae = lambda p: float(np.abs(p - test.rides)[typical].mean())
    rmse = float(np.sqrt((((test.pred - test.rides) ** 2)[typical]).mean()))

    st.markdown(f"#### Chronological holdout — last {HOLDOUT_WEEKS} weeks of 2025")
    st.caption(f"Trained on {train.date.min():%d %b} – {train.date.max():%d %b} "
               f"({len(train)} days), tested on {test.date.min():%d %b} – "
               f"{test.date.max():%d %b} ({len(test)} days). No random split, and no "
               "predictor that would not have existed on the morning of the forecast.  \n"
               f"The three figures below are scored on the **{int(typical.sum())} "
               "non-holiday days** of the holdout — model and baselines alike. The "
               "22 Dec – 1 Jan window is reported separately at the foot of this tab.")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Model MAE", f"{mae(test.pred):,.0f}",
              help="Excluding 22 Dec – 1 Jan, as are the two baselines beside it. "
                   f"Including those days the model is {spread['mae_all']:,.0f}.")
    c2.metric("Yesterday (lag-1)", f"{mae(test.lag1):,.0f}",
              delta=f"{mae(test.pred) - mae(test.lag1):,.0f}", delta_color="inverse")
    c3.metric("Same weekday last week (lag-7)", f"{mae(test.lag7):,.0f}",
              delta=f"{mae(test.pred) - mae(test.lag7):,.0f}", delta_color="inverse")
    c4.metric("RMSE", f"{rmse:,.0f}")

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=test.date, y=test.rides, mode="lines+markers",
                             line=dict(color="#2a78d6", width=2.4), marker=dict(size=6),
                             name="Actual"))
    fig.add_trace(go.Scatter(x=test.date, y=test.pred, mode="lines",
                             line=dict(color="#d94f9e", width=2.4), name="Predicted"))
    fig.add_trace(go.Scatter(x=test.date, y=test.lag1, mode="lines",
                             line=dict(color="#9a9995", width=1.4, dash="dot"),
                             name="Baseline: yesterday"))
    fig.update_layout(title="Holdout — actual against predicted")
    st.plotly_chart(style(fig, 400), use_container_width=True)

    c1, c2 = st.columns(2)
    with c1:
        err = test.pred - test.rides
        fig = go.Figure(go.Bar(x=test.date, y=err,
                               marker_color=np.where(err >= 0, "#d94f9e", "#2a78d6")))
        fig.update_layout(title="Daily error (predicted − actual)")
        st.plotly_chart(style(fig, 320, legend=False), use_container_width=True)
    with c2:
        fig = go.Figure(go.Scatter(x=test.date, y=err.cumsum(), mode="lines+markers",
                                   line=dict(color="#eda100", width=2.4), fill="tozeroy",
                                   fillcolor="rgba(237,161,0,0.15)"))
        fig.update_layout(title="Cumulative error — which way it runs")
        st.plotly_chart(style(fig, 320, legend=False), use_container_width=True)

    bias = float(err.mean())
    st.markdown(
        f"**What the manager should take from this.** Expect to be out by about "
        f"**{mae(test.pred):,.0f} rides a day**, against **{mae(test.lag1):,.0f}** if you "
        f"just assumed today looks like yesterday. On average the model runs "
        f"**{abs(bias):,.0f} rides {'high' if bias > 0 else 'low'}**. The cumulative chart "
        "is the one to watch: a forecast that is unbiased overall can still run one way "
        "for a fortnight, and that is what leaves you short."
    )
    with st.expander("Where the model fails: Christmas week 2025"):
        fest = test[test.festive][["date", "dow_name", "rides", "pred"]].copy()
        fest["miss"] = fest.pred - fest.rides
        fest.columns = ["Date", "Day", "Actual", "Predicted", "Over by"]
        fest["Date"] = fest["Date"].dt.strftime("%a %d %b")
        st.dataframe(fest.style.format({"Actual": "{:,.0f}", "Predicted": "{:,.0f}",
                                        "Over by": "{:+,.0f}"}),
                     use_container_width=True, hide_index=True)
        st.markdown(
            f"Christmas Day: **1,905 actual against ~9,800 predicted**. The model has one "
            f"calendar year of data and that year's Christmas falls inside the holdout, so "
            f"it has never seen a holiday collapse and cannot anticipate one. Including "
            f"these ten days, MAE rises from {spread['mae_typical']:,.0f} to "
            f"{spread['mae_all']:,.0f} and the 95% band widens from "
            f"±{100*(np.exp(1.96*spread['log_sd_typical'])-1):.0f}% to "
            f"±{100*(np.exp(1.96*spread['log_sd_all'])-1):.0f}%. Two years of data would "
            f"fix this; one cannot."
        )

    st.caption("The outlook tab uses forecast weather, which is less accurate than the "
               "recorded weather this holdout is scored on — so live error will run "
               "above these figures.")
