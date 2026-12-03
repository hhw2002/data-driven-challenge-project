"""Fetch 220/400 kV transmission lines from OpenStreetMap via the Overpass API.

Used by scripts/build_heatmap.py: drawn on the map, and turned into a
"distance to line" indicator that is computed but kept out of the model.
Replaces the team repo's osm_pypsa_transmission_*.gpkg, which had no
script to rebuild it. Writes one GeoJSON per region, one LineString per
OSM way, with its voltage in kV (the highest when a way carries several).

OSM is community-mapped: geometry is good for Spain's REE lines, but
lines do not always end exactly at a substation.
"""
import json
import time
from pathlib import Path

import requests

PROJECT_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = PROJECT_DIR / "data" / "gis" / "raw" / "osm_lineas"

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
USER_AGENT = "datadriven-course-project/0.1"

# (south, west, north, east), same boxes as fetch_osm_substations.py
REGION_BBOXES = {
    "catalunya": (40.50, 0.15, 42.87, 3.34),
}

QUERY = """[out:json][timeout:180];
(way["power"="line"]["voltage"~"(^|;)(220000|400000)(;|$)"]({s},{w},{n},{e}););
out tags geom;"""


def fetch(bbox: tuple[float, float, float, float]) -> dict:
    s, w, n, e = bbox
    query = QUERY.format(s=s, w=w, n=n, e=e)
    # the public Overpass server often answers 502/504 under load: retry with backoff
    for attempt in range(6):
        resp = requests.post(
            OVERPASS_URL, data={"data": query}, headers={"User-Agent": USER_AGENT}, timeout=240
        )
        if resp.status_code == 200:
            return resp.json()
        time.sleep(15 * (attempt + 1))
    resp.raise_for_status()


def to_geojson(data: dict) -> dict:
    features = []
    for el in data["elements"]:
        voltages = [int(v) // 1000 for v in el["tags"]["voltage"].split(";") if v.strip().isdigit()]
        features.append({
            "type": "Feature",
            "properties": {
                "osm_id": f"way/{el['id']}",
                "voltage_kv": max(voltages),
                "circuits": el["tags"].get("circuits"),
                "operator": el["tags"].get("operator"),
                "name": el["tags"].get("name"),
            },
            "geometry": {"type": "LineString", "coordinates": [[p["lon"], p["lat"]] for p in el["geometry"]]},
        })
    return {"type": "FeatureCollection", "features": features}


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for region, bbox in REGION_BBOXES.items():
        collection = to_geojson(fetch(bbox))
        out_path = OUT_DIR / f"{region}_lineas_220_400kv.geojson"
        out_path.write_text(json.dumps(collection, ensure_ascii=False), encoding="utf-8")
        print(f"{region}: {len(collection['features'])} line segments -> {out_path}")


if __name__ == "__main__":
    main()
