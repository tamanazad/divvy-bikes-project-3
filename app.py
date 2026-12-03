"""Divvy station clustering dashboard.

Run from the project root (the folder that contains data/):
    pip install "streamlit>=1.50" plotly scikit-learn pandas numpy
    streamlit run app.py
"""
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st
from sklearn.cluster import KMeans
from sklearn.metrics import silhouette_score
from sklearn.preprocessing import StandardScaler

st.set_page_config(page_title="Divvy station clusters", layout="wide")

MIN_DEPARTURES = 365
SEED = 42
K = 4
PAL = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]
FEATURES = ["am_share", "pm_share", "weekend_share", "member_share", "am_net"]

for parent in [Path(__file__).resolve().parent, *Path(__file__).resolve().parents]:
    if (parent / "data").is_dir():
        DATA = parent / "data"
        break
else:
    st.error("data/ folder not found next to app.py")
    st.stop()


# ---------- data + model (cached, so widgets don't re-run k-means) ----------
@st.cache_data
def load_data():
    prof = pd.read_csv(DATA / "station_profiles.csv")
    hr = pd.read_csv(DATA / "station_hourly.csv")
    return prof, hr


@st.cache_data
def run_model(prof: pd.DataFrame, hr: pd.DataFrame):
    keep = prof[(prof.dep >= MIN_DEPARTURES) & (prof.months_active == 12)].set_index("station")
    F = pd.DataFrame({
        "am_share": keep.wd_am / keep.dep,
        "pm_share": keep.wd_pm / keep.dep,
        "weekend_share": keep.weekend / keep.dep,
        "member_share": keep.member / keep.dep,
        "am_net": (keep.arr_wd_am - keep.wd_am)
                  / (keep.arr_wd_am + keep.wd_am).replace(0, np.nan),
    })
    X = StandardScaler().fit_transform(F.to_numpy())

    # choosing k
    ks = list(range(2, 11))
    inertia, sil = [], []
    for k in ks:
        m = KMeans(n_clusters=k, n_init=50, random_state=SEED).fit(X)
        inertia.append(m.inertia_)
        sil.append(silhouette_score(X, m.labels_))
    k_df = pd.DataFrame({"k": ks, "inertia": inertia, "silhouette": sil})

    # final clustering, named by behaviour (not k-means' arbitrary label order)
    km = KMeans(n_clusters=K, n_init=50, random_state=SEED).fit(X)
    F["cluster_id"] = km.labels_
    summary = F.groupby("cluster_id").mean()
    leisure = summary.member_share.idxmin()
    rest = summary.drop(index=leisure)
    origin, dest = rest.am_net.idxmin(), rest.am_net.idxmax()
    mixed = [i for i in summary.index if i not in (leisure, origin, dest)][0]
    names = {origin: "Morning origin", dest: "Workday destination",
             leisure: "Leisure / lakefront", mixed: "Mixed neighbourhood"}
    order = [names[i] for i in (origin, dest, mixed, leisure)]
    F["cluster"] = F.cluster_id.map(names)
    stations = keep.join(F[FEATURES + ["cluster"]])

    # cluster summary table
    tab = (stations.groupby("cluster")
           .agg(stations=("dep", "size"), departures=("dep", "sum"),
                am=("am_share", "mean"), pm=("pm_share", "mean"),
                weekend=("weekend_share", "mean"), member=("member_share", "mean"),
                am_net=("am_net", "mean"))
           .reindex(order))
    tab["share_of_rides"] = tab.departures / tab.departures.sum()

    # hourly shape: mean share of each station's own departures by hour
    hrk = hr[hr.station.isin(stations.index)].merge(
        stations[["cluster"]], left_on="station", right_index=True)
    hrk["share"] = hrk.rides / hrk.groupby("station").rides.transform("sum")
    shape = hrk.groupby(["cluster", "daytype", "hour"]).share.mean().reset_index()
    shape["pct"] = 100 * shape.share

    coverage = keep.dep.sum() / prof.dep.sum()
    return stations.reset_index(), tab, shape, k_df, order, coverage


prof, hr = load_data()
stations, tab, shape, k_df, ORDER, coverage = run_model(prof, hr)
COLOR = dict(zip(ORDER, PAL))

# ---------- sidebar ----------
st.sidebar.header("Filters")
chosen = st.sidebar.multiselect("Clusters", ORDER, default=ORDER)
top_n = st.sidebar.slider("Top stations to list per cluster", 3, 15, 5)
st.sidebar.caption("Filters apply to every tab except 'Choosing k'.")

if not chosen:
    st.warning("Select at least one cluster in the sidebar.")
    st.stop()

sel = stations[stations.cluster.isin(chosen)]

# ---------- header ----------
st.title("Station clustering: Chicago Divvy, 2025")
st.markdown(
    "k-means (k=4) on five volume-normalised behaviour features: weekday AM-peak share, "
    "weekday PM-peak share, weekend share, member share, and AM net flow. "
    "A cluster describes how a station is used, not how big it is."
)
c1, c2, c3, c4 = st.columns(4)
c1.metric("Stations clustered", f"{len(stations):,}", f"of {len(prof):,} names")
c2.metric("Docked departures covered", f"{coverage:.0%}")
c3.metric("Stations selected", f"{len(sel):,}")
c4.metric("Share of rides selected", f"{sel.dep.sum() / stations.dep.sum():.0%}")

tab_over, tab_hour, tab_map, tab_k, tab_lim = st.tabs(
    ["Overview", "Hourly shape", "Map", "Choosing k", "Limits"])

# ---------- overview ----------
with tab_over:
    st.subheader("Cluster profiles")
    show = tab.loc[[c for c in ORDER if c in chosen]].rename(columns={
        "am": "AM share", "pm": "PM share", "weekend": "weekend share",
        "member": "member share", "am_net": "AM net flow",
        "share_of_rides": "share of rides"})
    st.dataframe(
        show.style.format({"departures": "{:,.0f}", "AM share": "{:.3f}",
                           "PM share": "{:.3f}", "weekend share": "{:.3f}",
                           "member share": "{:.3f}", "AM net flow": "{:+.3f}",
                           "share of rides": "{:.1%}"}),
        width="stretch")

    left, right = st.columns(2)
    with left:
        fig = px.bar(show.reset_index(), x="cluster", y="stations", color="cluster",
                     color_discrete_map=COLOR, title="Stations per cluster", text="stations")
        fig.update_layout(showlegend=False, xaxis_title=None)
        st.plotly_chart(fig, width="stretch")
    with right:
        z = show[["AM share", "PM share", "weekend share", "member share", "AM net flow"]]
        fig = px.imshow(z, aspect="auto", color_continuous_scale="RdBu_r",
                        color_continuous_midpoint=None, text_auto=".2f",
                        title="Mean feature value by cluster")
        st.plotly_chart(fig, width="stretch")

    st.subheader(f"Busiest {top_n} stations per cluster")
    cols = st.columns(len(chosen))
    for col, name in zip(cols, [c for c in ORDER if c in chosen]):
        top = sel[sel.cluster == name].nlargest(top_n, "dep")[["station", "dep"]]
        col.markdown(f"**{name}**")
        col.dataframe(top.rename(columns={"dep": "departures"}),
                      hide_index=True, width="stretch")

    with st.expander("Browse / search all stations"):
        q = st.text_input("Station name contains")
        view = sel[sel.station.str.contains(q, case=False, na=False)] if q else sel
        st.dataframe(view[["station", "cluster", "dep"] + FEATURES].sort_values(
            "dep", ascending=False), hide_index=True, width="stretch")
        st.download_button("Download clusters (CSV)",
                           view.to_csv(index=False).encode(), "station_clusters.csv")

# ---------- hourly ----------
with tab_hour:
    st.subheader("When each cluster is used")
    d = shape[shape.cluster.isin(chosen)]
    fig = px.line(d, x="hour", y="pct", color="cluster", facet_col="daytype",
                  color_discrete_map=COLOR, category_orders={"daytype": ["weekday", "weekend"]},
                  labels={"pct": "% of station's yearly departures", "hour": "hour of day"})
    fig.update_xaxes(dtick=3)
    fig.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]))
    st.plotly_chart(fig, width="stretch")
    st.caption("Weekday commuter peaks (06-08, 16-18) vs. the broad midday weekend hump.")

# ---------- map ----------
with tab_map:
    st.subheader("Where the clusters are")
    st.caption("Marker size = annual departures.")
    fig = px.scatter_map(sel, lat="lat", lon="lng", color="cluster", size="dep",
                         size_max=16, zoom=10.3, hover_name="station",
                         hover_data={"dep": ":,", "lat": False, "lng": False},
                         color_discrete_map=COLOR, category_orders={"cluster": ORDER},
                         map_style="carto-positron", height=650)
    fig.update_layout(margin=dict(l=0, r=0, t=0, b=0))
    st.plotly_chart(fig, width="stretch")

# ---------- choosing k ----------
with tab_k:
    st.subheader("Choosing k")
    a, b = st.columns(2)
    for col, y, title in [(a, "inertia", "Elbow (within-cluster sum of squares)"),
                          (b, "silhouette", "Mean silhouette")]:
        fig = px.line(k_df, x="k", y=y, markers=True, title=title)
        fig.add_vline(x=K, line_dash="dash", line_color="#9a9995")
        col.plotly_chart(fig, width="stretch")
    st.markdown(
        "Silhouette is highest at k=2 and never exceeds 0.35, so the structure is a "
        "**gradient**, not well-separated islands. k=4 is taken at the elbow because the "
        "four groups map to distinct operational handling.")
    st.dataframe(k_df.round(3), hide_index=True)

# ---------- limits ----------
with tab_lim:
    st.subheader("Limits")
    st.markdown(
        "- ~21% of 2025 starts have no station name (dockless e-bikes) and are excluded.\n"
        f"- Stations under {MIN_DEPARTURES} departures or not active all 12 months are dropped "
        f"({len(stations):,} of {len(prof):,} names kept).\n"
        "- Silhouette is low at k=4: clusters are groupings along a continuum, and "
        "boundary stations could sit either side.\n"
        "- One year of data; a station that changes character would not be caught.")
