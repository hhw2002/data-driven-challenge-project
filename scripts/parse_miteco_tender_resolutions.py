"""Crosswalk: Catalunya transmission nodes <-> MITECO/SEE tender (concurso) resolutions.

The Secretaría de Estado de Energía (SEE) agrees, by resolution, to hold an access-capacity
tender at given transmission nodes (RD 1183/2020). From that date the node's released capacity
is reserved for the tender, which REE's monthly files show as "Concurso por resolución SEE".
MITECO posts the resolutions on its "Acceso y conexión" page (downloaded into RAW_DIR).

Output: data/grid/clean/miteco_concurso_nodes_catalunya.csv
        one row per (node, resolution): node, resolution file, title type, signature date,
        date of the REE report the resolution answers.
Usage : python scripts/parse_miteco_tender_resolutions.py RAW_DIR
"""
import re
import sys
from pathlib import Path

import pandas as pd
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
MESES = {m: i + 1 for i, m in enumerate(["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
                                         "agosto", "septiembre", "octubre", "noviembre", "diciembre"])}
# MITECO spelling -> REE spelling
ALIASES = {"LA POBLA 220": "POBLA 220"}
NODE = re.compile(r"^([A-ZÀ-ÜÑ][A-ZÀ-ÜÑ0-9 '\.\(\)/,-]*?) (\d{2,3})\b(?: \(antes [^)]*\))?(?: [A-Z]+)? Cataluña\b")


def es_date(s):
    m = re.search(r"(\d{1,2}) de (\w+) de (\d{4})", s)
    return f"{m[3]}-{MESES[m[2].lower()]:02d}-{int(m[1]):02d}" if m and m[2].lower() in MESES else None


def main(raw):
    rows = []
    for pdf in sorted(Path(raw).glob("*.pdf")):
        try:
            text = "\n".join(p.extract_text() or "" for p in PdfReader(pdf).pages)
        except Exception as e:  # noqa: BLE001
            print(f"skip {pdf.name}: {e}")
            continue
        flat = " ".join(text.split())
        signed = re.search(r"Firmado el (\d{2})/(\d{2})/(\d{4})", flat)
        signed = f"{signed[3]}-{signed[2]}-{signed[1]}" if signed else None
        rep = re.search(r"(?:con fecha|Con fecha) (\d{1,2} de \w+ de \d{4}),? ?el operador del sistema", flat)
        title = re.search(r"RESOLUCIÓN DE LA SECRETARÍA DE ESTADO DE ENERGÍA[^.]{0,250}", flat)
        title = title[0] if title else flat[:200]
        kind = ("acuerda_concurso" if "ACUERDA LA CELEBRACIÓN" in title.upper()
                else "convoca" if "CONVOCA" in title.upper() else "other")
        for line in text.splitlines():
            m = NODE.match(line.strip())
            if m:
                name = f"{m[1].strip()} {m[2]}"
                rows.append(dict(node=ALIASES.get(name, name), resolution=pdf.name, kind=kind,
                                 signed=signed, ree_report=es_date(rep[1]) if rep else None, line=line.strip()[:120]))
    df = pd.DataFrame(rows).drop_duplicates(["node", "resolution"])
    out = ROOT / "data/grid/clean/miteco_concurso_nodes_catalunya.csv"
    df.to_csv(out, index=False)
    print(df.groupby(["resolution", "kind", "signed"]).size().to_string())
    print(f"{df.node.nunique()} Catalunya nodes in {df.resolution.nunique()} resolutions -> {out.name}")


if __name__ == "__main__":
    main(sys.argv[1])
