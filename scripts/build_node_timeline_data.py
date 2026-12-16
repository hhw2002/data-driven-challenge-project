"""Build the data behind the node-timeline map and the trend charts.

Inputs : data/grid/clean/ree_generacion_catalunya_history.csv  (parse_ree_generacion_history.py)
         data/grid/clean/ree_demanda_catalunya_history.csv     (optional, parse_ree_demanda_history.py)
         data/grid/clean/miteco_concurso_nodes_catalunya.csv   (parse_miteco_tender_resolutions.py)
         data/grid/clean/ree_nudos_peninsula.csv                (node coordinates, build_ree_nodes.py)
Outputs: presentations/node_timeline/data.json   per-node series + monthly summary + outline
         presentations/node_timeline/*.png       charts for the slides
"""
import json
from pathlib import Path

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CLEAN = ROOT / "data/grid/clean"
OUT = ROOT / "presentations/node_timeline"


def status(row):
    parts = set(row["motivo_cat"].split("+")) if isinstance(row["motivo_cat"], str) else set()
    if row["avail_alm_mpe_rdt"] > 0:
        return "open"
    if "tender" in parts:
        return "tender"
    if "possible_tender" in parts:
        return "possible"
    if "no_bay" in parts:
        return "no_bay"
    if "zonal_reserve" in parts:
        return "zonal"
    return "full"  # no reason given and nothing available: physically used up


def mark_method_change(ax):
    """REE's Dec-2024 data edition added storage-specific criteria (layout B)."""
    x = pd.Timestamp("2024-11-15")
    ax.axvline(x, color="#8a8a86", lw=1, ls=":")
    ax.annotate("REE adds storage-specific\ncriteria (Dec 2024 data)", (x, ax.get_ylim()[1] * 0.97), xytext=(6, 0),
                textcoords="offset points", va="top", fontsize=10, color="#62625e")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    h = pd.read_csv(CLEAN / "ree_generacion_catalunya_history.csv")
    h["status"] = h.apply(status, axis=1)
    dem_path = CLEAN / "ree_demanda_catalunya_history.csv"
    dem = pd.read_csv(dem_path) if dem_path.exists() else None
    res = pd.read_csv(CLEAN / "miteco_concurso_nodes_catalunya.csv")
    res = res[res.kind == "acuerda_concurso"].sort_values("signed").drop_duplicates("node")
    xy = pd.read_csv(CLEAN / "ree_nudos_peninsula.csv")[["nudo", "lat", "lon"]].rename(columns={"nudo": "node"})
    months = sorted(h.date.unique())

    summary = (h.groupby("date").agg(open=("status", lambda s: (s == "open").sum()),
                                     tender=("status", lambda s: (s == "tender").sum()),
                                     possible=("status", lambda s: (s == "possible").sum()),
                                     no_bay=("status", lambda s: (s == "no_bay").sum()),
                                     zonal=("status", lambda s: (s == "zonal").sum()),
                                     full=("status", lambda s: (s == "full").sum()),
                                     open_mw=("avail_alm_mpe_rdt", "sum"),
                                     granted_alm=("granted_alm", "sum"), pending_alm=("pending_alm", "sum"),
                                     nodes=("node", "nunique"), layout=("layout", "first")).reset_index())
    nodes = {}
    for node, g in h.groupby("node"):
        g = g.set_index("date")
        rec = {"m": [], "alm": [], "gen": [], "st": [], "ga": [], "pa": [], "why": []}
        for mth in months:
            if mth in g.index:
                r = g.loc[mth]
                rec["m"].append(mth)
                rec["alm"].append(None if pd.isna(r.avail_alm_mpe_rdt) else round(float(r.avail_alm_mpe_rdt)))
                rec["gen"].append(None if pd.isna(r.avail_gen_mpe_rdt) else round(float(r.avail_gen_mpe_rdt)))
                rec["st"].append(r.status)
                rec["ga"].append(None if pd.isna(r.granted_alm) else round(float(r.granted_alm)))
                rec["pa"].append(None if pd.isna(r.pending_alm) else round(float(r.pending_alm)))
                rec["why"].append(r.motivo if isinstance(r.motivo, str) else "")
        if dem is not None and node in set(dem.node):
            d = dem[dem.node == node].set_index("date")
            rec["dch"] = [None if (mm not in d.index or pd.isna(d.loc[mm, "avail_alm_charge"]))
                          else round(float(d.loc[mm, "avail_alm_charge"])) for mm in rec["m"]]
        rr = res[res.node == node]
        if len(rr):
            rec["res"] = {"signed": rr.signed.iloc[0], "file": rr.resolution.iloc[0]}
        nodes[node] = rec

    xy = xy[xy.node.isin(nodes)]
    b = gpd.read_file(ROOT / "data/gis/clean/boundary_catalunya.geojson").to_crs(4326)
    geom = b.geometry.union_all().simplify(0.01)
    polys = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
    outline = [[[round(x, 3), round(y, 3)] for x, y in p.exterior.coords] for p in polys if p.area > 0.001]
    data = {"months": months, "summary": summary.to_dict(orient="records"),
            "nodes": nodes, "xy": {r.node: [round(r.lon, 4), round(r.lat, 4)] for r in xy.itertuples()},
            "outline": outline}
    (OUT / "data.json").write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
    summary.to_csv(OUT / "monthly_summary.csv", index=False)

    # charts use a full monthly index: missing months stay empty (line breaks) and are shaded
    full = pd.period_range(months[0], months[-1], freq="M").astype(str)
    sm = summary.set_index("date").reindex(full)
    missing = [m for m in full if m not in set(months)]

    def shade(ax):
        for m in missing:
            t = pd.Timestamp(m)
            ax.axvspan(t - pd.Timedelta(days=15), t + pd.Timedelta(days=15), color="#ececea", lw=0, zorder=0)

    summary_all = summary
    summary = sm.reset_index(names="date")
    # chart 1: open vs tender nodes
    x = pd.to_datetime(summary.date)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 13})
    fig, ax = plt.subplots(figsize=(11, 5.2), dpi=160)
    ax.plot(x, summary.tender, color="#e8251a", lw=3, marker="o", ms=4, label="Reserved for a tender")
    ax.plot(x, summary.open, color="#111111", lw=3, marker="o", ms=4, label="Open to new storage requests")
    ax.plot(x, summary.no_bay, color="#8a8a86", lw=2, ls="--", label="No connection bay")
    ax.set_ylabel("Catalan transmission nodes")
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e2e2de")
    ax.legend(frameon=False, loc="upper left")
    ax.set_ylim(0, max(summary.tender.max(), summary.no_bay.max()) * 1.25)
    mark_method_change(ax)
    shade(ax)
    ax.text(pd.Timestamp("2026-04-01"), ax.get_ylim()[1] * 0.62, "REE files for these\nmonths not available", ha="center", fontsize=10, color="#62625e")
    for col, c in (("tender", "#e8251a"), ("open", "#111111")):
        ax.annotate(f"{int(summary[col].iloc[-1])}", (x.iloc[-1], summary[col].iloc[-1]), xytext=(8, 0),
                    textcoords="offset points", va="center", color=c, fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT / "trend_open_vs_tender.png")
    plt.close(fig)

    # chart 2: storage capacity open (MW)
    fig, ax = plt.subplots(figsize=(11, 4.6), dpi=160)
    ax.bar(x, summary.open_mw, width=20, color="#111111")
    ax.set_ylim(0, summary.open_mw.max() * 1.2)
    shade(ax)
    ax.set_ylabel("MW open to new storage (injection)")
    mark_method_change(ax)
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#e2e2de")
    fig.tight_layout()
    fig.savefig(OUT / "trend_open_mw.png")
    plt.close(fig)

    # chart 3: storage queue (granted + pending), layout B months only
    q = summary.copy()
    q.loc[q.layout == "A", ["granted_alm", "pending_alm"]] = None
    q = q[q.date >= "2024-12"]
    if len(q):
        xq = pd.to_datetime(q.date)
        fig, ax = plt.subplots(figsize=(11, 4.6), dpi=160)
        ax.bar(xq, q.granted_alm / 1000, width=20, color="#111111", label="Granted")
        ax.bar(xq, q.pending_alm / 1000, bottom=q.granted_alm / 1000, width=20, color="#d8d8d4", label="Pending")
        ax.set_ylabel("Storage access requests (GW)")
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color="#e2e2de")
        ax.legend(frameon=False, loc="upper left", bbox_to_anchor=(1.0, 1.0))
        ax.set_ylim(0, 8)
        shade(ax)
        ax.set_xlim(pd.Timestamp("2024-11-10"), pd.Timestamp("2026-09-25"))
        fig.tight_layout()
        fig.savefig(OUT / "trend_storage_queue.png")
        plt.close(fig)
    print(summary_all.to_string())


if __name__ == "__main__":
    main()
