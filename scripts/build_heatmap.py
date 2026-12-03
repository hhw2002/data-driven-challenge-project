"""BESS opportunity heat map: where would a battery developer choose to build?

Ported from the team repo's local experiment (yainge/bess-opportunity-map-ddc,
experiments/heatmap/build_heatmap_near_substation.py, by Isabella). The algorithm
and every parameter are kept; some inputs are swapped for this repo's sources.

Algorithm (presence-background model):
1. Cut Catalonia into 500 m pixels.
2. For each pixel, compute grid, renewables, demand and land features (below).
3. Label as positive every pixel that holds a stand-alone battery project from the
   Generalitat layer (any status except refused); every other pixel is background.
4. Keep only pixels within DOMAIN_KM of a 220/400 kV substation, so distance to the
   grid stops dominating and the other features can show what they add.
5. Fit a regularised logistic regression (standardised features, balanced classes).
   Its coefficients are the learned weights; the predicted probability per pixel is
   the heat-map colour. Validated with 25 km spatial block cross-validation.
6. Draw hard exclusions (protected areas, T100 flood zones, urban zoning) as a red
   overlay; they are not removed from the fit.
7. Pick 20 candidate zones: best non-excluded pixels with no battery project within
   10 km, at least 10 km apart.

Inputs that differ from the team experiment:
- 220/400 kV substations: REE's transmission nodes at CNMC's points
  (data/grid/clean/cnmc_generacion_transporte_catalunya.csv), one point per REE
  substation code, instead of OSM substations via PyPSA-Eur.
- Access capacity of the nearest REE node: REE's storage static nodal capacity
  ("CRITERIO ESTÁTICO ALMACENAMIENTO | Capacidad de acceso nodal", demand file),
  September 2026, attached by exact location. The team sheet held the same quantity
  from an earlier month (r = 0.99) at two-decimal coordinates.
- Distribution substations: every distributor's substations from CNMC, not only
  e-distribución's.
- Transmission lines: OSM via scripts/fetch_osm_lines.py instead of the PyPSA file.

Writes data/gis/clean/heatmap/ (rasters, coefficients, metrics, candidate zones and
the map-ready overlays that scripts/plot_capacity_map.py adds to the map).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import geopandas as gpd
import matplotlib
import numpy as np
import pandas as pd
import pyogrio
import rasterio
from matplotlib import pyplot as plt
from rasterio import features as rfeatures
from rasterio.enums import MergeAlg, Resampling
from rasterio.transform import from_origin
from rasterio.warp import calculate_default_transform, reproject
from scipy import ndimage
from shapely.strtree import STRtree
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

matplotlib.use("Agg")

PROJECT_DIR = Path(__file__).resolve().parent.parent
GRID_RAW = PROJECT_DIR / "data" / "grid" / "raw"
GRID_CLEAN = PROJECT_DIR / "data" / "grid" / "clean"
GIS_RAW = PROJECT_DIR / "data" / "gis" / "raw"
GIS_LAYERS = GIS_RAW / "catalonia_layers"
OUT = PROJECT_DIR / "data" / "gis" / "clean" / "heatmap"

REGION = "catalunya"
CRS = "EPSG:25831"
CELL = 500        # model / map pixel (m)
FINE = 100        # rasterisation resolution for land layers (m)
RADIUS_KM = 10    # neighbourhood for MW and demand sums
DOMAIN_KM = 10    # model domain: land within this distance of a 220/400 kV substation
ACCESS_CAP_KM = 20  # attach a node's access capacity only within this distance
EXCLUDED_SHARE = 0.5  # a pixel is excluded when at least half of it is protected/flood/urban
BLOCK_KM = 25     # spatial cross-validation block size
N_TOP = 20        # candidate zones
ZONE_SPACING_KM = 10
SEED = 42

ACCESS_CAP_COL = "CRITERIO ESTÁTICO ALMACENAMIENTO | Capacidad de acceso nodal"

# per-pixel indicators; FEATURES are the ones the model uses
LOG_COLS = ["access_capacity_nearest_node_mw", "renewable_operating_mw_10km",
            "renewable_pipeline_mw_10km", "demand_mwh_10km", "distribution_load_mw_10km"]
# distribution_load_mw_10km (r=0.77 with demand) and dist_line_km (r=0.55 with
# dist_substation) are computed but left out: in the team experiment they duplicated
# other features and flipped coefficient signs without improving validation.
FEATURES = ["dist_substation_km", "dist_substation_400kv_km", "access_capacity_nearest_node_mw",
            "renewable_operating_mw_10km", "renewable_pipeline_mw_10km", "demand_mwh_10km",
            "dist_distribution_substation_km", "dist_major_road_km", "suitable_land_share_1km"]

RENEWABLE_STATUS = {"En servei": "operating", "Servei": "operating",
                    "Autoritzat": "pipeline", "En tramitació": "pipeline"}

T0 = time.time()


def log(msg: str) -> None:
    print(f"[{time.time() - T0:6.0f}s] {msg}", flush=True)


# --- raster helpers ----------------------------------------------------------

def make_frame(geoms: gpd.GeoSeries, cell: int):
    minx, miny, maxx, maxy = geoms.total_bounds
    minx, miny = np.floor(minx / cell) * cell, np.floor(miny / cell) * cell
    maxx, maxy = np.ceil(maxx / cell) * cell, np.ceil(maxy / cell) * cell
    return from_origin(minx, maxy, cell, cell), (int((maxy - miny) / cell), int((maxx - minx) / cell))


def rasterize(geoms, transform, shape, values=None, all_touched=False, dtype="float32"):
    shapes = zip(geoms, values) if values is not None else ((g, 1) for g in geoms)
    return rfeatures.rasterize(shapes, out_shape=shape, transform=transform, fill=0,
                               all_touched=all_touched, dtype=dtype)


def sum_within(raster: np.ndarray, radius_m: float, cell: int) -> np.ndarray:
    r_cells = radius_m / cell
    r = int(np.ceil(r_cells))
    y, x = np.ogrid[-r:r + 1, -r:r + 1]
    kernel = (x * x + y * y <= r_cells * r_cells).astype("float32")
    return ndimage.convolve(raster, kernel, mode="constant", cval=0.0)


def fine_to_coarse_mean(fine: np.ndarray, factor: int) -> np.ndarray:
    nrow, ncol = fine.shape[0] // factor, fine.shape[1] // factor
    return fine[: nrow * factor, : ncol * factor].reshape(nrow, factor, ncol, factor).mean(axis=(1, 3))


def nearest(points_xy: np.ndarray, geoms) -> tuple[np.ndarray, np.ndarray]:
    """Index of and distance (km) to the nearest geometry for each point."""
    tree = STRtree(list(geoms))
    pts = gpd.points_from_xy(points_xy[:, 0], points_xy[:, 1])
    idx = tree.nearest(pts)
    dist = np.array([pts[i].distance(tree.geometries[j]) for i, j in enumerate(idx)]) / 1000
    return idx, dist


# --- inputs ------------------------------------------------------------------

def load_transmission_substations() -> gpd.GeoDataFrame:
    """One point per REE substation, with its highest voltage and storage access capacity."""
    pts = pd.read_csv(GRID_CLEAN / f"cnmc_generacion_transporte_{REGION}.csv")
    pts["node"] = pts["NUDO_AFECCION_RDT"].str.strip()
    ree = pd.read_csv(GRID_CLEAN / f"ree_demanda_{REGION}.csv")
    ree = ree[["Nombre y tensión del nudo", "Código de subestación", ACCESS_CAP_COL]].rename(
        columns={"Nombre y tensión del nudo": "node", "Código de subestación": "code", ACCESS_CAP_COL: "access_mw"})
    nodes = pts.merge(ree, on="node", how="left")
    nodes["access_mw"] = pd.to_numeric(nodes["access_mw"], errors="coerce")
    # the highest-voltage node stands for the site (its point, voltage and capacity)
    nodes = nodes.sort_values(["code", "NIVEL_TENSION", "access_mw"], ascending=[True, False, False])
    sites = nodes.groupby("code").first().reset_index()
    return gpd.GeoDataFrame(sites, geometry=gpd.points_from_xy(sites.lon, sites.lat), crs="EPSG:4326").to_crs(CRS)


def load_distribution_substations() -> gpd.GeoDataFrame:
    """Every distributor's substations (CNMC), with occupied demand capacity summed per point."""
    d = pd.read_csv(GRID_CLEAN / f"cnmc_demanda_distribucion_{REGION}.csv")
    subs = d.groupby(["GESTOR_RED", "SUBESTACION"]).agg(
        lat=("lat", "first"), lon=("lon", "first"), occ_mw=("CAP_OCUPADA", "sum")).reset_index()
    return gpd.GeoDataFrame(subs, geometry=gpd.points_from_xy(subs.lon, subs.lat), crs="EPSG:4326").to_crs(CRS)


def load_renewables() -> gpd.GeoDataFrame:
    folder = GRID_RAW / "generalitat_renovables"
    solar = pd.read_csv(folder / "ENERGIA_PARCSSOLARS_MULTIPOLI_20261015.csv", sep=";", encoding="utf-8-sig")
    wind = pd.read_csv(folder / "ENERGIA_EOLICA_CATALUNYA_20261015.csv", sep=";", encoding="utf-8-sig")
    cols = ["mw", "ESTAT", "X_UTM31N", "Y_UTM31N"]
    ren = pd.concat([solar.rename(columns={"POTENCIA": "mw"})[cols],
                     wind.rename(columns={"POTENCIA_MW": "mw"})[cols]])
    ren["status"] = ren["ESTAT"].map(RENEWABLE_STATUS)
    ren = ren.dropna(subset=["status", "mw", "X_UTM31N", "Y_UTM31N"])
    return gpd.GeoDataFrame(ren, geometry=gpd.points_from_xy(ren.X_UTM31N, ren.Y_UTM31N), crs=CRS)


def load_batteries() -> gpd.GeoDataFrame:
    path = GRID_RAW / "generalitat_baterias" / "ENERGIA_BATERIES_STANDALONE_20261105.gpkg"
    bess = gpd.read_file(path).to_crs(CRS)
    return bess[bess["ESTAT"] != "No autoritzat"]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    log("frame from municipal boundaries")
    muni = gpd.read_file(GIS_LAYERS / "municipalities.gpkg").to_crs(CRS)
    muni["municipality_code"] = muni["municipality_code"].astype(str).str.zfill(6).str[:5]
    region_geom = muni.geometry.union_all()
    transform, shape = make_frame(muni.geometry, CELL)
    nrow, ncol = shape
    factor = CELL // FINE
    ftransform = from_origin(transform.c, transform.f, FINE, FINE)
    fshape = (nrow * factor, ncol * factor)
    land_mask = rasterize([region_geom], transform, shape, dtype="uint8").astype(bool)
    rows, cols = np.where(land_mask)
    xs, ys = rasterio.transform.xy(transform, rows, cols)
    cxy = np.column_stack([xs, ys])
    log(f"{nrow} x {ncol} frame, {len(cxy):,} land pixels of {CELL} m")

    log("grid features")
    tso = load_transmission_substations()
    lines = gpd.read_file(GIS_RAW / "osm_lineas" / f"{REGION}_lineas_220_400kv.geojson").to_crs(CRS)
    _, f_dist_sub = nearest(cxy, tso.geometry)
    _, f_dist_sub400 = nearest(cxy, tso[tso.NIVEL_TENSION == 400].geometry)
    _, f_dist_line = nearest(cxy, lines.geometry)
    near_idx, near_km = nearest(cxy, tso.geometry)
    f_access = np.where(near_km <= ACCESS_CAP_KM, tso["access_mw"].fillna(0).to_numpy()[near_idx], 0.0)
    f_nearest_node = tso["node"].to_numpy()[near_idx]

    log("renewables features")
    ren = load_renewables()
    ren_sum = {}
    for status in ("operating", "pipeline"):
        part = ren[ren.status == status]
        raster = rasterize(part.geometry, transform, shape, values=part.mw.astype("float32"))
        ren_sum[status] = sum_within(raster, RADIUS_KM * 1000, CELL)[rows, cols]

    log("demand features")
    dem = pd.read_csv(GRID_RAW / "icaen_consumo_municipal" / "municipal_electricity_consumption_by_sector_2023.csv",
                      dtype={"muni_code": str})
    mwh = dem.groupby("muni_code")["consumption_kwh"].sum().div(1000).rename("mwh")
    muni = muni.merge(mwh, left_on="municipality_code", right_index=True, how="left")
    muni["mwh_per_cell"] = muni.mwh.fillna(0) / (muni.geometry.area / CELL**2)
    dem_raster = rasterize(muni.geometry, transform, shape, values=muni.mwh_per_cell.astype("float32"))
    f_demand = sum_within(dem_raster, RADIUS_KM * 1000, CELL)[rows, cols]
    dso = load_distribution_substations()
    load_raster = rasterize(dso.geometry, transform, shape, values=dso.occ_mw.astype("float32"))
    f_load = sum_within(load_raster, RADIUS_KM * 1000, CELL)[rows, cols]
    _, f_dist_dso = nearest(cxy, dso.geometry)

    log("land features: roads and exclusions")
    roads = gpd.read_file(GIS_LAYERS / "roads.gpkg").to_crs(CRS)
    _, f_dist_road = nearest(cxy, roads[roads.road_class.isin(["motorway", "primary"])].geometry)
    excl = {}
    for name, file, keep in (
        ("protected", "protected_areas.gpkg", None),
        ("flood", "flood_zones.gpkg", None),
        ("urban", "zoning.gpkg", ("zone_class", ["urban_residential", "urban_core"])),
    ):
        g = gpd.read_file(GIS_LAYERS / file).to_crs(CRS)
        if keep:
            g = g[g[keep[0]].isin(keep[1])]
        fine = rasterize(g.geometry, ftransform, fshape, dtype="uint8")
        excl[name] = fine_to_coarse_mean(fine.astype("float32"), factor)[:nrow, :ncol]
        log(f"  {name}: {len(g):,} features, {excl[name][land_mask].mean():.1%} of land")

    log("land features: suitable land cover (streamed)")
    lc_path = GIS_LAYERS / "land_cover.gpkg"
    n_feat = pyogrio.read_info(lc_path, layer="land_cover")["features"]
    fine_lc = np.zeros(fshape, dtype="uint8")
    for start in range(0, n_feat, 100_000):
        part = pyogrio.read_dataframe(lc_path, layer="land_cover", skip_features=start,
                                      max_features=100_000, columns=[])
        rfeatures.rasterize(((g, 1) for g in part.geometry), out=fine_lc, transform=ftransform,
                            default_value=1, merge_alg=MergeAlg.replace)
    suit = fine_to_coarse_mean(fine_lc.astype("float32"), factor)[:nrow, :ncol]
    f_suit = ndimage.uniform_filter(suit, size=3, mode="nearest")[rows, cols]  # 1.5 km window

    log("label: stand-alone battery projects")
    bess = load_batteries()
    union = bess.geometry.union_all()
    n_sites = len(union.geoms) if union.geom_type == "MultiPolygon" else 1
    y = rasterize(bess.geometry, transform, shape, dtype="uint8", all_touched=True).astype(bool)[rows, cols].astype(int)
    log(f"{n_sites} distinct sites -> {y.sum()} positive pixels")

    features = pd.DataFrame({
        "dist_substation_km": f_dist_sub,
        "dist_substation_400kv_km": f_dist_sub400,
        "dist_line_km": f_dist_line,
        "access_capacity_nearest_node_mw": f_access,
        "renewable_operating_mw_10km": ren_sum["operating"],
        "renewable_pipeline_mw_10km": ren_sum["pipeline"],
        "demand_mwh_10km": f_demand,
        "distribution_load_mw_10km": f_load,
        "dist_distribution_substation_km": f_dist_dso,
        "dist_major_road_km": f_dist_road,
        "suitable_land_share_1km": f_suit,
    })
    X = features[FEATURES].copy()
    for c in [c for c in LOG_COLS if c in X.columns]:
        X[c] = np.log1p(X[c])
    for c in [c for c in X.columns if c.startswith("dist_")]:
        X[c] = np.minimum(X[c], 50)

    domain = f_dist_sub <= DOMAIN_KM
    domain_r = np.zeros(shape, dtype=bool)
    domain_r[rows[domain], cols[domain]] = True
    n_pos_out = int(y[~domain].sum())
    log(f"domain: {domain.sum():,} pixels within {DOMAIN_KM} km of a substation; "
        f"{n_pos_out} positive pixel(s) outside are dropped")
    X, features = X.loc[domain].reset_index(drop=True), features.loc[domain].reset_index(drop=True)
    y, cxy, rows, cols = y[domain], cxy[domain], rows[domain], cols[domain]
    f_nearest_node = f_nearest_node[domain]

    def fit_model():
        return make_pipeline(StandardScaler(), LogisticRegression(C=0.5, class_weight="balanced", max_iter=2000))

    log("spatial block cross-validation")
    groups = (np.floor(cxy[:, 0] / (BLOCK_KM * 1000)).astype(int) * 1000
              + np.floor(cxy[:, 1] / (BLOCK_KM * 1000)).astype(int))
    oof = np.full(len(y), np.nan)
    for tr, te in GroupKFold(n_splits=5).split(X, y, groups):
        if y[tr].sum() == 0:
            continue
        oof[te] = fit_model().fit(X.iloc[tr], y[tr]).predict_proba(X.iloc[te])[:, 1]
    ok = ~np.isnan(oof)
    auc_cv = roc_auc_score(y[ok], oof[ok])
    auc_base = roc_auc_score(y, -X["dist_substation_km"].to_numpy())
    log(f"out-of-fold AUC {auc_cv:.3f} (distance to substation alone: {auc_base:.3f})")

    model = fit_model().fit(X, y)
    prob = model.predict_proba(X)[:, 1]

    rng = np.random.default_rng(SEED)
    pos_idx, neg_idx = np.where(y == 1)[0], np.where(y == 0)[0]
    boots = np.array([
        fit_model().fit(X.iloc[idx], y[idx])[-1].coef_[0]
        for idx in (np.concatenate([rng.choice(pos_idx, len(pos_idx)), rng.choice(neg_idx, min(20000, len(neg_idx)))])
                    for _ in range(200))
    ])
    coef = pd.DataFrame({
        "feature": X.columns,
        "coef_standardised": model[-1].coef_[0].round(3),
        "ci_low": np.percentile(boots, 2.5, axis=0).round(3),
        "ci_high": np.percentile(boots, 97.5, axis=0).round(3),
        "odds_ratio_per_sd": np.exp(model[-1].coef_[0]).round(2),
        "transform": ["log1p" if c in LOG_COLS else ("capped 50 km" if c.startswith("dist_") else "none")
                      for c in X.columns],
    }).sort_values("coef_standardised", key=np.abs, ascending=False)
    coef["significant_95"] = (coef.ci_low > 0) | (coef.ci_high < 0)
    coef.to_csv(OUT / "coefficients.csv", index=False)
    print(coef.to_string(index=False))

    log("rasters and pixel table")
    prob_r = np.full(shape, np.nan, dtype="float32")
    prob_r[rows, cols] = prob
    excluded = (np.maximum.reduce([excl["protected"], excl["flood"], excl["urban"]]) >= EXCLUDED_SHARE) & land_mask
    profile = dict(driver="GTiff", height=nrow, width=ncol, count=1, crs=CRS, transform=transform, compress="deflate")
    with rasterio.open(OUT / "heatmap_prob_500m.tif", "w", dtype="float32", nodata=np.nan, **profile) as dst:
        dst.write(prob_r, 1)
    with rasterio.open(OUT / "exclusion_mask_500m.tif", "w", dtype="uint8", nodata=255, **profile) as dst:
        dst.write(np.where(land_mask, excluded.astype("uint8"), 255).astype("uint8"), 1)
    cells = features.assign(
        probability=prob.round(4), label_bess_site=y, excluded=excluded[rows, cols],
        protected_share=excl["protected"][rows, cols].round(2), flood_share=excl["flood"][rows, cols].round(2),
        urban_share=excl["urban"][rows, cols].round(2), nearest_ree_node=f_nearest_node,
        x=cxy[:, 0], y=cxy[:, 1])
    cells.round(4).to_csv(OUT / "heatmap_pixels_500m.csv.gz", index=False)

    log("candidate zones")
    _, dist_bess = nearest(cxy, bess.geometry)
    cand = cells[(~cells.excluded) & (dist_bess > ZONE_SPACING_KM)].sort_values("probability", ascending=False)
    cand_xy = cand[["x", "y"]].to_numpy()
    keep, taken = [], np.zeros(len(cand), dtype=bool)
    for i in range(len(cand)):
        if taken[i]:
            continue
        keep.append(cand.index[i])
        taken |= np.hypot(*(cand_xy - cand_xy[i]).T) < ZONE_SPACING_KM * 1000
        if len(keep) >= N_TOP:
            break
    top = gpd.GeoDataFrame(cells.loc[keep].assign(dist_existing_bess_km=dist_bess[keep].round(1)),
                           geometry=gpd.points_from_xy(cells.loc[keep, "x"], cells.loc[keep, "y"]), crs=CRS)
    top = gpd.sjoin_nearest(top, muni[["municipality_name", "geometry"]], how="left").drop(columns="index_right")
    top = top[~top.index.duplicated(keep="first")]
    top_ll = top.to_crs("EPSG:4326")
    top_out = top.drop(columns="geometry").assign(lat=top_ll.geometry.y.round(5), lon=top_ll.geometry.x.round(5))
    top_out = top_out.reset_index(drop=True)
    top_out.index += 1
    top_out.to_csv(OUT / "candidate_zones_top20.csv", index_label="rank")

    metrics = {
        "domain_km": DOMAIN_KM, "cell_m": CELL, "n_land_pixels": int(land_mask.sum()),
        "n_domain_pixels": int(len(y)), "n_positive_pixels": int(y.sum()),
        "n_positive_pixels_outside_domain": n_pos_out, "n_bess_sites": int(n_sites),
        "auc_spatial_cv": round(auc_cv, 3), "auc_baseline_dist_substation": round(auc_base, 3),
        "block_km": BLOCK_KM, "excluded_share_of_land": round(float(excluded[land_mask].mean()), 3),
        "features": FEATURES,
    }
    (OUT / "metrics.json").write_text(json.dumps(metrics, indent=2))

    log("map overlays")
    write_map_layers(prob_r, excluded, land_mask, domain_r, transform, shape, lines, bess, top_ll, metrics)
    log(f"done -> {OUT}")


def write_map_layers(prob_r, excluded, land_mask, domain_r, transform, shape, lines, bess, top_ll, metrics):
    """PNG overlays in WGS84 plus small GeoJSON/CSV files for plot_capacity_map.py."""
    nrow, ncol = shape
    t4326, w, h = calculate_default_transform(
        CRS, "EPSG:4326", ncol, nrow, *rasterio.transform.array_bounds(nrow, ncol, transform))

    def warp(arr):
        out = np.full((h, w), -1, dtype="float32")
        reproject(arr.astype("float32"), out, src_transform=transform, src_crs=CRS, dst_transform=t4326,
                  dst_crs="EPSG:4326", src_nodata=-1, dst_nodata=-1, resampling=Resampling.nearest)
        return out

    p = warp(np.where(domain_r, prob_r, -1))
    rgba = plt.get_cmap("viridis")(np.clip(p, 0, 1))
    rgba[..., 3] = np.where(p >= 0, 0.75, 0)
    plt.imsave(OUT / "overlay_probability.png", rgba)
    for name, mask, colour in (
        ("overlay_exclusions.png", excluded & domain_r, (0.85, 0.1, 0.1, 0.6)),
        ("overlay_not_modelled.png", land_mask & ~domain_r, (0.6, 0.6, 0.6, 0.45)),
    ):
        m = warp(mask)
        img = np.zeros((h, w, 4))
        img[m >= 0.5] = colour
        plt.imsave(OUT / name, img)
    west, north = t4326.c, t4326.f
    bounds = [[north + h * t4326.e, west], [north, west + w * t4326.a]]
    (OUT / "overlay_bounds.json").write_text(json.dumps({"bounds": bounds, **metrics}, indent=2))

    lines_ll = lines.to_crs("EPSG:4326")[["voltage_kv", "geometry"]].copy()
    lines_ll["geometry"] = lines_ll.geometry.simplify(0.0005)
    lines_ll.to_file(OUT / "transmission_lines.geojson", driver="GeoJSON")
    pts = bess.to_crs("EPSG:4326")
    rep = pts.geometry.representative_point()
    pd.DataFrame({"name": pts["NOM"].astype(str).str.strip(), "mw": pts["POTENCIA"], "status": pts["ESTAT"],
                  "lat": rep.y.round(5), "lon": rep.x.round(5)}).to_csv(OUT / "battery_projects.csv", index=False)


if __name__ == "__main__":
    main()
