"""Download IGN's official administrative units for all of Spain.

IGN publishes its Base de Datos de Límites Jurisdiccionales (BDLJE) as one zip of
INSPIRE GML files through its ATOM download service
(https://www.ign.es/atom/dataset_feeds/lin_lim_mun.es.xml): boundary lines and
units for four levels (1st country, 2nd autonomous community, 3rd province,
4th municipality), ETRS89 lat/lon. This keeps the zip and extracts the
province units (au_AdministrativeUnit_3rdOrder0.gml), which
scripts/filter_boundaries.py turns into the map's province outlines.

The WFS route in fetch_ign_boundaries.py cannot return every province (its
province filter also matches municipalities, and six provinces never come
back), so this file is the source for national outlines.
"""
import zipfile
from pathlib import Path

import requests

PROJECT_DIR = Path(__file__).resolve().parent.parent
OUT_DIR = PROJECT_DIR / "data" / "gis" / "raw" / "boundaries" / "ign_lineas_limite"

ZIP_URL = "https://centrodedescargas.cnig.es/CentroDescargas/documentos/atom/au/lineas_limite_gml.zip"
# the CNIG server answers plain clients with an empty response
USER_AGENT = "Mozilla/5.0 (datadriven-course-project)"
PROVINCES_GML = "au_AdministrativeUnit_3rdOrder0.gml"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = OUT_DIR / "lineas_limite_gml.zip"
    with requests.get(ZIP_URL, headers={"User-Agent": USER_AGENT}, stream=True, timeout=600) as resp:
        resp.raise_for_status()
        with open(zip_path, "wb") as f:
            for chunk in resp.iter_content(1024 * 256):
                f.write(chunk)
    with zipfile.ZipFile(zip_path) as z:
        z.extract(PROVINCES_GML, OUT_DIR)
        z.extract("readme.txt", OUT_DIR)
    print(f"{zip_path.stat().st_size / 1e6:.0f} MB -> {zip_path}; extracted {PROVINCES_GML}")


if __name__ == "__main__":
    main()
