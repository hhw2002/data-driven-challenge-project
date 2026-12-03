"""Download REE's monthly ERNI-by-node reports and extract their tables.

ERNI (Energía Renovable No Integrable) is renewable energy that REE had to
cut in the day-ahead technical-constraints process (PDBF Fase I) because of
transmission (RTT) or distribution (RTD) grid limits. REE publishes one PDF
per month on ESIOS ("ERNI Nudos RR.TT PDBF Fase I_YYYYMM.pdf"):

- p.2: bar chart of ERNI per node (the ~60 most affected nodes, names only
  are machine-readable; the GWh values are only drawn).
- p.3: Top 30 table with renewable PDBF schedule, ERNI and % per node.

The ESIOS document list needs an API token, so the document ids are kept by
hand in DOCS. `--discover FIRST LAST` scans an id range for new reports, one
request every few seconds: ESIOS blocks the client (HTTP 403) for a while if
it is scanned quickly.

Outputs (Catalunya flag = node matches an REE Catalunya node name):
- data/grid/clean/erni_top30.csv: every Top 30 row, all of Spain.
- data/grid/clean/erni_chart_nodes.csv: every node named in the p.2 chart.
"""
import argparse
import re
import sys
import time
import unicodedata
from pathlib import Path
from urllib.parse import unquote

import pandas as pd
import requests
from pypdf import PdfReader

PROJECT_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_DIR / "data" / "grid" / "raw" / "ree_erni"
CLEAN_DIR = PROJECT_DIR / "data" / "grid" / "clean"
REE_NODES = CLEAN_DIR / "ree_generacion_catalunya.csv"

URL = "https://api.esios.ree.es/documents/{}/download?locale=es"
FILE_PREFIX = "ERNI Nudos RR.TT PDBF Fase I_"

# data month -> ESIOS document id (peninsular PDBF report only)
DOCS = {
    "2026-01": 3848,
    "2026-02": 3914,
    "2026-03": 4013,
    "2026-04": 4080,
    "2026-05": 4211,
    "2026-06": 4245,
    "2026-07": 4278,
    "2026-08": 4314,
    "2026-09": 4347,
}

# ERNI codes that don't follow the 8-character rule -> REE node name (checked by hand)
CODE_ALIASES = {
    "RIBARROJ": "RIBA-ROJA",
}

TOP30_ROW = re.compile(
    r"^(?P<nudo>.+?) (?P<kv>220|400) (?P<pdbf>[\d.,]+) (?P<erni>[\d.,]+) "
    r"(?P<pct_nudo>[\d.,]+) % (?P<pct_pen>[\d.,]+) %$"
)
# chart labels: one per line in most months, run together on one line in others
CHART_NODE = re.compile(r"(?P<nudo>[A-Z][A-Z.]*(?: [A-Z][A-Z.]*)?) (?P<kv>220|400)(?!\d)")


def es_float(s: str) -> float:
    return float(s.replace(".", "").replace(",", "."))


def filename(doc_id: int) -> str | None:
    resp = requests.get(URL.format(doc_id), headers={"Range": "bytes=0-0"}, timeout=30)
    if resp.status_code == 403:
        sys.exit(f"ESIOS returned 403 at id {doc_id}: blocked, try again later")
    m = re.search(r"filename=(.+)", resp.headers.get("content-disposition", ""))
    return unquote(m.group(1)) if m else None


def discover(first: int, last: int, delay: float) -> None:
    for doc_id in range(first, last + 1):
        name = filename(doc_id)
        if name and name.startswith(FILE_PREFIX):
            month = name.removeprefix(FILE_PREFIX)[:6]
            print(f'    "{month[:4]}-{month[4:]}": {doc_id},')
        time.sleep(delay)


def download(month: str, doc_id: int) -> Path:
    path = RAW_DIR / f"{month.replace('-', '_')}_erni_nudos_pdbf.pdf"
    if not path.exists():
        resp = requests.get(URL.format(doc_id), timeout=60)
        resp.raise_for_status()
        path.write_bytes(resp.content)
        time.sleep(3)
    return path


def parse(month: str, path: Path) -> tuple[list[dict], list[dict]]:
    pages = [p.extract_text() for p in PdfReader(path).pages]
    top30 = []
    for line in pages[2].splitlines():
        if m := TOP30_ROW.match(line.strip()):
            top30.append({
                "mes": month, "nudo": m["nudo"], "tension_kv": int(m["kv"]),
                "pdbf_renovable_gwh": es_float(m["pdbf"]), "erni_gwh": es_float(m["erni"]),
                "erni_pct_nudo": es_float(m["pct_nudo"]), "erni_pct_peninsular": es_float(m["pct_pen"]),
            })
    chart_matches = list(CHART_NODE.finditer(pages[1]))
    chart = [
        {"mes": month, "rank": i + 1, "nudo": m["nudo"], "tension_kv": int(m["kv"])}
        for i, m in enumerate(chart_matches)
    ]
    if len(top30) != 30:
        print(f"warning: {month} Top 30 table gave {len(top30)} rows")
    return top30, chart


def code(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Z0-9]", "", ascii_name.upper())[:8]


def erni_code(nudo: str) -> str:
    return code(CODE_ALIASES.get(nudo, nudo))


def catalunya_codes() -> set[tuple[str, int]]:
    """(ERNI-style node code, kV) for each REE Catalunya node.

    The ERNI report uses REE's 8-character codes (e.g. RIBARROJ), which are
    the full name without spaces/punctuation, cut to 8 characters, in most
    cases. Nodes REE abbreviates differently are missed.
    """
    ree = pd.read_csv(REE_NODES, usecols=["nombre_nudo", "tension_kv"])
    return {
        (code(name), int(kv))
        for name, kv in zip(ree["nombre_nudo"], ree["tension_kv"])
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--discover", nargs=2, type=int, metavar=("FIRST", "LAST"))
    parser.add_argument("--delay", type=float, default=4.0, help="seconds between discover requests")
    args = parser.parse_args()
    if args.discover:
        discover(*args.discover, args.delay)
        return

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    top30, chart = [], []
    for month, doc_id in sorted(DOCS.items()):
        t, c = parse(month, download(month, doc_id))
        top30 += t
        chart += c

    cat = catalunya_codes()
    for name, rows in (("erni_top30", top30), ("erni_chart_nodes", chart)):
        df = pd.DataFrame(rows)
        df["catalunya"] = [
            (erni_code(n), kv) in cat for n, kv in zip(df["nudo"], df["tension_kv"])
        ]
        df.to_csv(CLEAN_DIR / f"{name}.csv", index=False)
        print(f"{name}.csv: {len(df)} rows, {df['catalunya'].sum()} in Catalunya")


if __name__ == "__main__":
    main()
