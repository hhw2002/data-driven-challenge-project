# Data Driven Challenge Project

Course project for 240295 Data-Driven Challenges for Energy Engineering (UPC, autumn 2026).

**Research question:** how can public energy and geospatial data be combined to identify and rank promising areas for grid-scale battery storage (BESS) in Catalonia?

**GitHub repo:** https://github.com/hhw2002/data-driven-challenge-project (public)

**Live maps:** https://hhw2002.github.io/data-driven-challenge-project/

## Status

The project is at an early stage. What exists today: available access capacity per e-distribución substation, cleaned tables that link it to REE's transmission nodes and classify every substation site (see `data/grid/README.md`), and a BESS opportunity heat map that combines grid, renewables, demand and land layers (see `data/gis/README.md`). Both are on the interactive map for Catalunya. The project covers Catalunya only.

Not built yet:

- curtailment (ERNI) as a heat-map feature
- validation of the heat map against an independent set of projects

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

## How the capacity classes are calculated

Each substation is coloured by its available firm demand capacity, in MW. The MW ranges in the map legend are calculated from the data, not chosen by hand:

1. **Capacity per substation.** The source file has one row per substation and voltage level. The column `Capacidad firme disponible (MW)` is summed over all voltage levels of a substation, so each substation gets one value.
2. **Zero class.** Substations whose total is exactly 0 MW form their own class, "0 MW (no capacity)".
3. **Quartiles of the rest.** Among the Catalunya substations with more than 0 MW, the 25th, 50th and 75th percentiles are calculated. These three values split those substations into four classes of roughly equal size, from lowest to highest capacity.
4. **Rounding.** The three percentile values are rounded to 0.1 MW before the substations are classified, so the ranges in the legend are exactly the ranges used. The upper bound of each range is inclusive.

The ranges change whenever a new data month is loaded.

With the September 2026 data:

| Class | MW range | Catalunya substations |
|---|---|---|
| No capacity | 0 MW | 183 |
| Lowest quarter | > 0 – 7.8 MW | 5 |
| Second quarter | > 7.8 – 20.7 MW | 4 |
| Third quarter | > 20.7 – 25.9 MW | 4 |
| Highest quarter | > 25.9 MW | 5 |

Because most substations have no available capacity, each quarter holds only a few substations. A class says how a substation compares with the Catalunya substations that still have capacity; it does not say what share of that substation's own capacity is free.

Each class is a separate layer, so the layer list in the top-right corner of the map works as a filter: untick a class to hide it.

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
| `plot_capacity_map.py` | Draws the substation maps into `docs/` | No |
| `filter_edistribucion.py` | Filters the e-distribución capacity files to Catalunya and adds lat/lon | Yes |
| `filter_boundaries.py` | Filters the national province boundaries to Catalunya | Yes |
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
| `geo_utils.py` | Coordinate conversion helpers used by the other scripts | No |

Only `plot_capacity_map.py` runs straight after cloning. To run the others, download the source files first by following `data/grid/README.md` and `data/gis/README.md`.

## Data sources

- **e-distribución** grid access capacity per distribution node (demand and generation), September 2026.
- **REE** access capacity per transmission node (demand and generation), September 2026.
- **CNMC** capacity maps: every network operator's nodes with coordinates, September 2026.
- **OpenStreetMap** 220/400 kV substations (fallback locations), 220/400 kV lines and major roads.
- **Generalitat de Catalunya** renewable plants, stand-alone battery projects, protected areas, urban zoning; **ICAEN** municipal electricity demand 2023; **ACA** flood zones; **ICGC** municipalities and land cover 2024.
- **IGN / CNIG** province boundaries and the BTN energy infrastructure layer.

Months are always the month the data describes, not the publication month (see `data/grid/README.md`). Details, download dates and known limitations are in `data/grid/README.md` and `data/gis/README.md`.

## Known limitations

- The capacity data is one month (September 2026), not a time series. All three sources publish monthly, so one can be built by downloading again.
- The substation points still show e-distribución's demand capacity only; REE's transmission capacity and the other distributors are in the cleaned tables but not on the map yet.
- The heat map learns from where developers have applied, not from where batteries would be most valuable; see the caveats in `data/gis/README.md`.
- Substation coordinates are assumed to be ETRS89 / UTM zone 30N (EPSG:25830); see `scripts/geo_utils.py`.
