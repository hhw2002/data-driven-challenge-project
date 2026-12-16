# Data Driven Challenge Project

Course project for 240295 Data-Driven Challenges for Energy Engineering (UPC, autumn 2026).

**Research question:** how can public energy and geospatial data be combined to identify and rank promising areas for grid-scale battery storage (BESS) in Catalonia?

**GitHub repo:** https://github.com/hhw2002/data-driven-challenge-project (public)

**Live maps:** https://hhw2002.github.io/data-driven-challenge-project/

## Status

The project is at an early stage. What exists today: a map of every REE transmission node in mainland Spain, classified by what a battery developer can do there (see below); cleaned tables that link Catalunya's distribution substations to REE's nodes and classify every substation site (see `data/grid/README.md`); and a BESS opportunity heat map for Catalunya that combines grid, renewables, demand and land layers (see `data/gis/README.md`).

Not built yet:

- curtailment (ERNI) as a heat-map feature
- validation of the heat map against an independent set of projects
- national scale: in progress. Layers that cover only Catalunya are being replaced with national sources; the first is land cover, ICGC MCSC → IGN SIOSE AR (`scripts/siose_ar.py`, see `data/gis/README.md`)

## Run it

Requires Python 3 (developed on 3.14).

```bash
git clone https://github.com/hhw2002/data-driven-challenge-project.git
cd data-driven-challenge-project
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python scripts/plot_capacity_map.py
```

This rebuilds the map in `docs/` from the cleaned data in the repo. Open `docs/index.html` in a browser to view it; an internet connection is needed because the base map loads online. The map opens on the whole of Spain; the data itself covers Catalunya only.

## Update the live maps

GitHub Pages publishes the `docs/` folder on the `main` branch. Re-run the plot script, commit, and push; the site updates about a minute later.

## How the transmission nodes are classified

The map shows every REE transmission node (220/400 kV) of mainland Spain, 759 in all. The Balearic and Canary Islands, Ceuta and Melilla are separate electricity systems and are left out. Locations come from CNMC's capacity map. Everything below is for a stand-alone battery (REE's storage figures for power-electronics modules, MPE), September 2026; the table is built by `scripts/build_ree_nodes.py`.

For each node:

- **Largest physical margin** = the smallest unoccupied margin of REE's three criteria: short-circuit power (WSCR), static (storage) and dynamic. It is what the grid could still physically take. On 8 nodes this differs from REE's own total margin; the map shows both.
- **Open to requests** = the capacity REE actually opens to new storage requests, directly on the transmission grid and through the distribution grid.
- **Gap** = physical margin minus what is open, with REE's stated reason: tender (concurso), zone reserved for a tender, Just Transition node, no connection bay, or bay capacity cap.
- **Connection bays** for generation/storage, existing and planned, towards the transmission and distribution grids.

Categories are numbered by how feasible a new connection is, most feasible first. They are assigned in a different order: physical limit first, then open now, then tender, then bay.

| Category | Sub-category | Meaning | Mainland | Catalunya |
|---|---|---|---|---|
| 0 open now | 0a | open directly on the transmission grid | 23 | 4 |
| 0 open now | 0b | open only through the distribution grid | 63 | 22 |
| 1 tender reserved | 1a | tender (concurso) | 320 | 42 |
| 1 tender reserved | 1b | Just Transition node (NTJ) | 12 | 0 |
| 1 tender reserved | 1c | zone reserved for a tender | 34 | 6 |
| 1 tender reserved | 1+2 | tender reserved, and no usable bay | 63 | 12 |
| 2 no connection bay | 2a | no connection bay at all | 49 | 14 |
| 2 no connection bay | 2b | bay capacity cap reached | 8 | 1 |
| 3 physical limit | 3 | physical limit | 186 | 16 |
| 4 reason not stated | 4 | reason not stated | 1 | 0 |

Strategy reading: **tender reserved** means waiting for the tender and preparing for it; **no connection bay** means a new or bigger bay could be negotiated with REE; a **physical limit** means no short-term prospect. The map has two levels. It opens on the 47 mainland provinces, shaded by the capacity their nodes open to storage requests. Province MW totals (open capacity, physical margin, gap) are the most the province's nodes could take at the same time: REE lets several nodes share one capacity in a "zone" (binudos for short-circuit, static and dynamic zones; one node can be in several), so a plain sum would count shared capacity once per node. `scripts/zonal_capacity.py` solves a small linear programme per province instead (each node up to its own margin, each zone's nodes together up to the zone's margin, total as large as possible). Over mainland Spain this lowers the physical margin from 197,419 MW (plain sum) to 182,894 MW, and the open capacity from 28,278 to 26,036 MW. A zone crossing a province border is offered in full to each province, so province totals can add up to a little more than the national figure. Each province has a badge with its node count and a bar of its category mix, and hovering a province shows its totals. Click a province (or its badge) to zoom in: only that province's nodes are drawn, the legend counts switch to that province, and a panel shows its summary. "All of Spain" (or Esc) goes back to the overview. A node belongs to the province its location falls in. Each category is a separate layer, so the layer list in the top-right corner works as a filter. Hover a node for its numbers; click it for REE's reason (translated in the English version, REE's own Spanish in the Spanish one). The EN / ES button in the top-left switches all map text between English and Spanish (add `#es` to the link to open it in Spanish).

The Catalunya BESS heat map is built (`scripts/build_heatmap.py`) but hidden from the map for now (`SHOW_HEATMAP` in `scripts/plot_capacity_map.py`), until its geographic inputs for the rest of Spain are chosen.

## Repository layout

| Path | Contents |
|---|---|
| `scripts/` | Data download, cleaning and plotting scripts |
| `data/grid/` | Electricity-network data: e-distribución, REE and CNMC access capacity. `clean/` is in the repo, `raw/` is not |
| `data/gis/` | Geographic layers: province boundaries, IGN BTN energy layers, OSM substations. `clean/` is in the repo, `raw/` is not |
| `docs/` | Generated maps, published with GitHub Pages |

## Scripts

| Script | What it does | Needs raw data |
|---|---|---|
| `plot_capacity_map.py` | Draws the map (REE nodes + heat map) into `docs/` | No |
| `filter_edistribucion.py` | Filters the e-distribución capacity files to Catalunya and adds lat/lon | Yes |
| `filter_boundaries.py` | Writes the province outlines: Catalunya's, and all 47 mainland provinces for the map | Yes |
| `fetch_ign_admin_units.py` | Downloads IGN's national administrative units (country, regions, provinces, municipalities) | Downloads it |
| `fetch_erni_reports.py` | Downloads REE's monthly curtailment (ERNI) reports by node and extracts their tables | Downloads it |
| `fetch_ign_boundaries.py` | Downloads official province boundaries from the IGN web service | Downloads it |
| `extract_btn_energy_gpkg.py` | Extracts power plant and substation shapes from the IGN BTN GeoPackage | Yes |
| `fetch_btn_energy_infra.py` | Older tile-based version of the above, superseded | Downloads it |
| `filter_ree_transporte.py` | Flattens REE's transmission-node capacity workbooks and filters them to Catalunya | Yes |
| `merge_nodes.py` | Joins e-distribución demand and generation per node and adds the upstream REE node's capacity | Yes |
| `fetch_cnmc_capacity_maps.py` | Downloads the layers behind CNMC's capacity maps (all nodes, with coordinates) | Downloads it |
| `filter_cnmc.py` | Filters the CNMC layers to Catalunya and fixes known location errors | Yes |
| `fetch_osm_substations.py` | Downloads 220/400 kV substations from OpenStreetMap (fallback locations) | Downloads it |
| `classify_substations.py` | Classifies every substation site as TSO only, TSO + DSO or DSO only | Yes |
| `fetch_gis_layers.py` | Downloads the land and boundary layers for the heat map (ported from the team repo) | Downloads it |
| `fetch_osm_lines.py` | Downloads 220/400 kV transmission lines from OpenStreetMap | Downloads it |
| `build_heatmap.py` | Fits the BESS heat map and writes its rasters, weights and map layers | Yes |
| `build_ree_nodes.py` | Builds the mainland REE node table: physical margin, open capacity, gap reason, bays and strategy category | Yes |
| `geo_utils.py` | Coordinate conversion helpers used by the other scripts | No |

Only `plot_capacity_map.py` runs straight after cloning. To run the others, download the source files first by following `data/grid/README.md` and `data/gis/README.md`.

## Data sources

- **e-distribución** grid access capacity per distribution node (demand and generation), September 2026.
- **REE** access capacity per transmission node (demand and generation), September 2026.
- **CNMC** capacity maps: every network operator's nodes with coordinates, September 2026.
- **OpenStreetMap** 220/400 kV substations (fallback locations), 220/400 kV lines and major roads.
- **Generalitat de Catalunya** renewable plants, stand-alone battery projects, protected areas, urban zoning; **ICAEN** municipal electricity demand 2023; **ACA** flood zones; **ICGC** municipalities and land cover 2024.
- **IGN / CNIG** province boundaries (Catalunya and all mainland provinces) and the BTN energy infrastructure layer.

Months are always the month the data describes, not the publication month (see `data/grid/README.md`). Details, download dates and known limitations are in `data/grid/README.md` and `data/gis/README.md`.

## Known limitations

- The capacity data is one month (September 2026), not a time series. All three sources publish monthly, so one can be built by downloading again.
- The map shows transmission nodes only. Distribution substations are in the cleaned tables (Catalunya) but not on the map.
- The heat map covers Catalunya only; its inputs for the rest of Spain are not collected yet.
- The heat map learns from where developers have applied, not from where batteries would be most valuable; see the caveats in `data/gis/README.md`.
- Substation coordinates are assumed to be ETRS89 / UTM zone 30N (EPSG:25830); see `scripts/geo_utils.py`.
