# GIS data

Geographic layers for Catalunya: administrative boundaries, substation, line and power-plant locations, land layers for the BESS heat map, and saved IGN service metadata.

- `raw/` — source snapshots. Not in the repo.
- `clean/` — Catalunya layers generated from `raw/`. Kept in the repo.

Substation coordinates used in the grid tables come from the grid sources themselves (e-distribución, CNMC); see `data/grid/README.md`.

## Raw (`raw/`)

Immutable source snapshots. Do not edit these files in place — if a correction is needed, re-download and keep the old version for traceability.

### boundaries/

- `spain_provinces_ign.geojson` — official province boundaries from IGN's INSPIRE Administrative Units WFS (`scripts/fetch_ign_boundaries.py`). Used by `scripts/filter_boundaries.py`.
- `ign_lineas_limite/` — IGN's national administrative units (Base de Datos de Límites Jurisdiccionales de España, INSPIRE GML, ETRS89), downloaded 2026-12-03 by `scripts/fetch_ign_admin_units.py` from IGN's ATOM download service (`lineas_limite_gml.zip`, 66 MB, dated 2026-08-10). Holds country, autonomous-community, province and municipality units and lines; the province units (`au_AdministrativeUnit_3rdOrder0.gml`, 52 provinces plus Ceuta, Melilla and one unattached territory) are extracted and used for the map's outlines. The CNIG server returns an empty response unless the request has a browser-like User-Agent.
- `spain_provinces.geojson` — the earlier community-sourced version (codeforgermany/click_that_hood, downloaded 2026-09-17; simplified geometry). Kept for reference, no longer used. Details in `raw/boundaries/README.md`.

### BTN_T_energia.gpkg and ign_btn_energia_gpkg/

IGN's BTN (*Base Topográfica Nacional*) energy theme as a GeoPackage, downloaded manually from the CNIG download centre (centrodedescargas.cnig.es → "BTN Tema - Energía"). `scripts/extract_btn_energy_gpkg.py` cuts out Catalunya's power plants (`btn0713s_cen_elec`) and substations (`btn0719s_tra_elec`) into `ign_btn_energia_gpkg/catalunya_energia.geojson`. This is the authoritative version of the BTN energy layers.

### ign_btn_energia/

The same two BTN layers from an earlier route: IGN's vector tiles, swept at zoom 13 over Catalunya's bounding box (`scripts/fetch_btn_energy_infra.py`). Output `catalunya_energia.geojson`; `tile_cache/` (about 380 MB, 3,370 tiles) only lets a re-run skip tiles already downloaded and can be deleted. Superseded by the GeoPackage above.

### osm_subestaciones/

**Source:** OpenStreetMap, via the Overpass API (`scripts/fetch_osm_substations.py`). Every `power=substation` tagged with a 220 kV or 400 kV voltage inside each region's bounding box.

**Downloaded:** 2026-10-15.

**Files:**
- `catalunya_220_400kv.json` — 105 substations.

Raw Overpass JSON: one element per substation with its tags (`name`, `operator`, `voltage`, …) and a `center` point.

**Why it's here:** REE's capacity files have no coordinates. OSM is used only to locate REE's transmission substations (see `scripts/classify_substations.py`).

**Known limitations:**
- Community-mapped. Names, operators and completeness are not guaranteed; some substations have no name.
- Bounding boxes include parts of neighbouring regions, so the counts above are not per-region totals.
- The public Overpass server often answers 502/504 under load; the script retries with backoff.

### catalonia_layers/

Land and boundary layers for the BESS heat map, downloaded 2026-12-03 by `scripts/fetch_gis_layers.py` (ported from the team repo's `scripts/download_gis_data.py`). The script keeps each raw download in a sub-folder (with a `_provenance.json`) and writes one standardised GeoPackage per layer, EPSG:25831, next to them. About 1.9 GB in total, almost all of it land cover.

| GeoPackage | Content | Source |
|---|---|---|
| `municipalities.gpkg` | 947 municipal boundaries | ICGC WFS, divisions administratives |
| `protected_areas.gpkg` | PEIN + Natura 2000, dissolved (764 polygons) | Generalitat WFS `ESPAIS_NATURALS` |
| `flood_zones.gpkg` | T100 flood zones (30,386 polygons) | ACA WFS `AIGUA` |
| `zoning.gpkg` | Urban classes of the MUC planning map (12,119 polygons) | Generalitat WFS `PLANEJAMENT` |
| `roads.gpkg` | Motorways and major roads | Geofabrik OpenStreetMap shapefile, snapshot 2026-01-01 (`cataluna-260101-free.shp.zip`; Geofabrik no longer serves a "latest" shapefile for Catalonia) |
| `land_cover.gpkg` | Land-cover polygons in the classes counted as suitable for a battery: dryland crops, scrub/grassland, bare/industrial (843,454 polygons) | ICGC Mapa de Cobertes del Sòl 2024 v1.0 |

### siose_ar/

**Why:** the project is being extended from Catalunya to all of Spain, and `land_cover.gpkg` (ICGC MCSC) covers Catalunya only. SIOSE AR (*Sistema de Información de Ocupación del Suelo en España de Alta Resolución*, IGN, reference year about 2017, CC BY 4.0) covers the whole country. Before switching, `scripts/siose_ar.py` checks on Catalunya whether SIOSE AR reproduces the MCSC-based land feature.

**Data model:** unlike MCSC, a SIOSE AR polygon is not one class. Its covers are listed in a separate table (`T_VALORES`) with a percentage each, summing to 100% (*Documento Técnico SIOSE AR* v1.3). A polygon's suitable share is the sum of the percentages of its suitable covers. Land use (*uso*, e.g. industrial) is a separate table (`T_USOS`) and is not used yet.

**Download (by hand):** CNIG's download centre has bot protection, so the files are not fetched by script. At https://centrodedescargas.cnig.es/CentroDescargas/catalogo.do?Serie=SIOAR, take the GeoPackage of the most recent year for Barcelona, Girona, Lleida and Tarragona (each one to several GB) and save the zips here. `python scripts/siose_ar.py status` lists what is on disk.

**Steps:**
1. `python scripts/siose_ar.py inspect` unzips the files and records their hashes in `_provenance.json`. It also writes `_schema.md` / `_schema.json` (tables, row counts, detected id / cover-code / percentage columns, and a check that cover percentages sum to 100), dumps the code lists to `lookups/`, and drafts `data/gis/siose_class_map.csv`.
2. Review `data/gis/siose_class_map.csv` (kept in the repo). It maps each SIOSE cover to the heat map's classes (`agricultural_dryland`, `grassland_scrub`, `bare_industrial`, as in `fetch_gis_layers._MCSC_CLASS_MAP`). Suggestions come from keywords in the cover names; set `status` to `ok` once checked. Column names that `inspect` could not detect are filled by hand in `_schema.json`.
3. `python scripts/siose_ar.py compare [--fine 25]` writes `clean/siose_comparison/` (below).

**Known differences to expect:** MCSC's class 347 (industrial and commercial zones) has no single SIOSE AR cover. In SIOSE AR an industrial estate is a mix of buildings, roads and *suelo no edificado*, and "industrial" is a land use. The reference years also differ: 2017 for SIOSE AR, 2024 for MCSC.

### osm_lineas/

**Source:** OpenStreetMap via the Overpass API (`scripts/fetch_osm_lines.py`): every `power=line` way tagged 220 kV or 400 kV in Catalunya's bounding box. Downloaded 2026-12-03.

**File:** `catalunya_lineas_220_400kv.geojson` — 727 line segments (388 at 220 kV, 339 at 400 kV), about 3,550 km, WGS84, with `voltage_kv`, `circuits`, `operator`, `name`.

**Use:** drawn on the heat map, and a "distance to line" indicator that is computed but not used by the model. Replaces the team repo's PyPSA-Eur file, which had no script to rebuild it.

### spaignBTN/, spaignLLM/, spaignapi_features_ign.xml

Saved IGN / IDEE service-catalogue metadata (ISO 19139 records with an `index.csv` / `index.html` per folder), downloaded 2026-09-17 while looking for official layers. Reference only; no script reads them.

## Clean (`clean/`)

### Province boundaries + maps

- `boundary_catalunya.geojson` — province outlines for Catalunya, generated by `scripts/filter_boundaries.py` from `raw/boundaries/spain_provinces_ign.geojson`.
- `boundary_provincias_peninsula.geojson` — the 47 mainland provinces (Balearic and Canary Islands, Ceuta and Melilla left out), generated by `scripts/filter_boundaries.py` from `raw/boundaries/ign_lineas_limite/`. Simplified to about 200 m and rounded to 5 decimals, for drawing only; use the raw GML for any area or overlay calculation. Drawn as thin black lines on the map.
The interactive map (province boundary outline, one marker per substation with name/municipality/summed firm demand capacity, and the BESS heat-map layers) is written to `docs/index.html` by `scripts/plot_capacity_map.py`, so the published site opens straight on it, framed on the whole of Spain. `docs/map_catalunya.html` only redirects there, for older links. `docs/` is published with GitHub Pages.

### BESS heat map (`heatmap/`)

Generated by `scripts/build_heatmap.py`. `scripts/plot_capacity_map.py` can draw it on the map, but it is switched off for now (`SHOW_HEATMAP = False`) until national geographic inputs are chosen.

**Concept.** Every 500 m pixel of Catalunya gets the probability that a battery developer would choose it, learned from where developers have actually applied: a presence-background logistic regression, with the 76 stand-alone battery sites of the Generalitat layer as positives and every other pixel as background. The fitted coefficients are the weights; nothing is weighted by hand. The model is fitted and applied only within 10 km of a 220/400 kV substation, so that distance to the grid does not explain everything on its own. Protected areas, T100 flood zones and urban zoning are shown as a red overlay, not removed from the fit. Ported from the team repo's local experiment (`experiments/heatmap/build_heatmap_near_substation.py`, Isabella); algorithm and parameters unchanged.

**Features per pixel:** distance to the nearest REE substation and to a 400 kV one; storage access capacity of the nearest REE node within 20 km (REE, September 2026); operating and pipeline renewable MW within 10 km; 2023 municipal electricity demand within 10 km; distance to the nearest distribution substation (all distributors, CNMC); distance to a motorway or primary road; share of suitable land cover in a 1.5 km window.

**Where it differs from the team version:** substations are REE's transmission nodes at CNMC's points (not OSM/PyPSA substations), access capacity is attached at exact coordinates (not two-decimal ones), distribution substations include every distributor (not only e-distribución), and lines come from OSM directly.

**Result (46,807 pixels in the domain, 64 positive):** spatial block cross-validation AUC 0.92, against 0.90 for distance to the nearest substation alone. Weights with 95% bootstrap intervals are in `coefficients.csv`.

**Files:**
- `heatmap_prob_500m.tif`, `exclusion_mask_500m.tif` — rasters, EPSG:25831.
- `heatmap_pixels_500m.csv.gz` — every pixel in the domain with all features, probability, label, exclusion shares and nearest REE node.
- `coefficients.csv`, `metrics.json` — learned weights and validation.
- `candidate_zones_top20.csv` — best non-excluded pixels with no battery project within 10 km, at least 10 km apart.
- `overlay_*.png`, `overlay_bounds.json`, `transmission_lines.geojson`, `battery_projects.csv` — map-ready layers.

**Caveats:** the label is "a developer applied here", which mixes real opportunity with developer habits and permitting rules (many ~5 MW sites in industrial zones); 64 positive pixels is a small sample, so intervals are wide; curtailment (ERNI) is not a feature yet; the map is a screening aid, not a statement about connection capacity or permitting.

### SIOSE AR vs MCSC (`siose_comparison/`)

Generated by `scripts/siose_ar.py compare` (see `raw/siose_ar/` above). Both sources are rasterised on the heat map's frame (500 m pixels, 100 m fine grid by default) and turned into the same `suitable_land_share_1km` feature as `build_heatmap.py`.

- `summary.csv`: per class and in total, the area in each source, the pixel correlation and the mean difference.
- `metrics.json`: whether the MCSC raster rebuilt here matches the heat map's own feature (sanity check, should be r ≈ 1), the correlation of the SIOSE feature with it, and the mean feature value at battery pixels against background for both sources.
- `pixels_500m.csv.gz`: per pixel shares from both sources.
- `scatter.png`, `diff_map.png`: where SIOSE AR finds more or less suitable land than MCSC.
