"""Write the province boundary files used by the map and the heat map.

- boundary_<region>.geojson: the region's provinces from the official IGN WFS
  extract (fetch_ign_boundaries.py), full detail.
- boundary_provincias_peninsula.geojson: all 47 mainland provinces from IGN's
  national administrative units (fetch_ign_admin_units.py), simplified for
  drawing as outlines on the map. Islands, Ceuta and Melilla are left out.
"""
import json
from pathlib import Path

import geopandas as gpd

PROJECT_DIR = Path(__file__).resolve().parent.parent
RAW_PATH = PROJECT_DIR / "data" / "gis" / "raw" / "boundaries" / "spain_provinces_ign.geojson"
CLEAN_DIR = PROJECT_DIR / "data" / "gis" / "clean"

REGIONS = {
    "catalunya": ["Barcelona", "Girona", "Lleida", "Tarragona"],
}

NATIONAL_GML = PROJECT_DIR / "data" / "gis" / "raw" / "boundaries" / "ign_lineas_limite" / "au_AdministrativeUnit_3rdOrder0.gml"
# INE province codes left out: Illes Balears, Las Palmas, Santa Cruz de Tenerife,
# Ceuta, Melilla, and IGN's "territories not attached to any province" (54)
NON_MAINLAND = {"07", "35", "38", "51", "52", "54"}
# outline simplification in degrees (~200 m): invisible at national and regional zoom, smaller file
SIMPLIFY_DEG = 0.002


def write_mainland_provinces() -> Path:
    g = gpd.read_file(NATIONAL_GML)
    code = g["nationalCode"].astype(str).str[4:6]
    g = g[~code.isin(NON_MAINLAND)].assign(codigo_ine=code[~code.isin(NON_MAINLAND)])
    g = g[["text", "codigo_ine", "geometry"]].rename(columns={"text": "name"}).to_crs("EPSG:4326")
    g["geometry"] = g.geometry.simplify(SIMPLIFY_DEG, preserve_topology=True)
    out_path = CLEAN_DIR / "boundary_provincias_peninsula.geojson"
    g.to_file(out_path, driver="GeoJSON", COORDINATE_PRECISION=5)  # ~1 m
    print(f"mainland: {len(g)} provinces -> {out_path}")
    return out_path


def main() -> None:
    data = json.loads(RAW_PATH.read_text(encoding="utf-8"))

    for region_key, province_names in REGIONS.items():
        features = [
            f for f in data["features"]
            if f["properties"].get("name") in province_names
        ]
        out = {"type": "FeatureCollection", "features": features}

        CLEAN_DIR.mkdir(parents=True, exist_ok=True)
        out_path = CLEAN_DIR / f"boundary_{region_key}.geojson"
        out_path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        print(f"{region_key}: {len(features)} provinces -> {out_path}")

    write_mainland_provinces()


if __name__ == "__main__":
    main()
