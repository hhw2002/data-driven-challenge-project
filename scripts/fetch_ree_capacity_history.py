"""Discover and download REE's monthly transmission access-capacity files (history).

REE does not list old editions on its pages (the file list is loaded by JavaScript),
so this script guesses each month's URL from the naming patterns seen so far and
probes them one by one, waiting WAIT seconds between any two requests to ree.es.

Naming patterns (publication date = first working days of the month):
  2024-2025  Capacidad_de_acceso_a_RdT_ED_<DD><mmm><YY>.pdf   e.g. ..._ED_02ene24.pdf
  2026       <YYYY>_<MM>_<DD>_GRT_generacion.pdf / _GRT_demanda.pdf

Files are saved under data/grid/raw/ree_capacidad_transporte/ named by the DATA month
(publication month minus one), e.g. 2024_12_generacion_ree.pdf for the 2 Jan 2025 edition.
Every request is logged to data/grid/raw/ree_capacidad_transporte/_fetch_log.csv.

Usage: python scripts/fetch_ree_capacity_history.py [--kind generacion|demanda] [--from 2024-02] [--to 2026-09]
"""

import argparse
import csv
import datetime as dt
import time
from pathlib import Path

import requests

BASE = "https://www.ree.es/sites/default/files/12_CLIENTES/Documentos/"
WAIT = 30  # seconds between requests to ree.es (user requirement)
MES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
HOLIDAYS = {(1, 1), (1, 6), (5, 1)}
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/grid/raw/ree_capacidad_transporte"
LOG = OUT / "_fetch_log.csv"
_last = [0.0]

# URLs found by web search (publication month -> file name); tried before any guess
KNOWN = {
    ("generacion", "2024-05"): "Capacidad_de_acceso_a_RdT_ED_16may24.pdf",
    ("generacion", "2024-09"): "Capacidad_de_acceso_a_RdT_ED_02sep24.pdf",
    ("generacion", "2024-11"): "capacidad-acceso-24-11.pdf",
    ("generacion", "2025-05"): "Capacidad_de_acceso_a_RdT_ED_05may25.pdf",
    ("generacion", "2025-06"): "Capacidad_de_acceso_a_RdT_ED_02jun25.pdf",
    ("generacion", "2025-10"): "Capacidad_de_acceso_a_RdT_ED_01Oct25.pdf",
    ("generacion", "2026-04"): "2026_04_01_GRT_generacion.pdf",
    ("generacion", "2026-06"): "2026_06_01_GRT_generacion.pdf",
    ("generacion", "2026-07"): "2026_07_01_GRT_generacion.pdf",
    ("demanda", "2026-05"): "2026_05_04_GRT_demanda.pdf",
}


def first_working_days(year, month, n=5):
    days, d = [], dt.date(year, month, 1)
    while len(days) < n:
        if d.weekday() < 5 and (d.month, d.day) not in HOLIDAYS:
            days.append(d)
        d += dt.timedelta(days=1)
    return days


def candidates(kind, pub):
    out = []
    known = KNOWN.get((kind, pub.strftime("%Y-%m")))
    if known:
        out.append(known)
    if pub.year in (2024, 2025) and kind == "generacion":
        out.append(f"capacidad-acceso-{pub.year % 100:02d}-{pub.month:02d}.pdf")
    for d in first_working_days(pub.year, pub.month, 3):
        dd, mmm, yy = f"{d.day:02d}", MES[d.month - 1], f"{d.year % 100:02d}"
        if d.year >= 2026:
            out.append(f"{d.year}_{d.month:02d}_{dd}_GRT_{kind}.pdf")
        if kind == "generacion" and d.year < 2026:
            out.append(f"Capacidad_de_acceso_a_RdT_ED_{dd}{mmm}{yy}.pdf")
            out.append(f"Capacidad_de_acceso_a_RdT_ED_{dd}{mmm.capitalize()}{yy}.pdf")
    return out


def polite_get(session, url):
    gap = time.time() - _last[0]
    if gap < WAIT:
        time.sleep(WAIT - gap)
    _last[0] = time.time()
    try:
        r = session.get(url, timeout=120)
        return r.status_code, r.headers.get("content-type", ""), r.content
    except requests.RequestException as e:
        return -1, str(e)[:80], b""


def log(row):
    new = not LOG.exists()
    with LOG.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "kind", "data_month", "url", "status", "content_type", "bytes", "saved_as"])
        w.writerow(row)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", default="generacion", choices=["generacion", "demanda"])
    ap.add_argument("--from", dest="start", default="2024-02")  # publication months
    ap.add_argument("--to", dest="end", default="2026-09")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = "Mozilla/5.0 (student research; monthly archive)"
    y, m = map(int, a.start.split("-"))
    ey, em = map(int, a.end.split("-"))
    tried = set()
    if LOG.exists():
        tried = {r["url"] for r in csv.DictReader(LOG.open()) if r["status"] == "404"}
    while (y, m) <= (ey, em):
        pub = dt.date(y, m, 1)
        data = (pub - dt.timedelta(days=1)).strftime("%Y_%m")
        target = OUT / f"{data}_{a.kind}_ree.pdf"
        if target.exists() or target.with_suffix(".xlsx").exists():
            print(f"{data} {a.kind}: already have", flush=True)
        else:
            found = False
            for name in candidates(a.kind, pub):
                if BASE + name in tried:
                    continue
                st, ct, body = polite_get(s, BASE + name)
                ok = st == 200 and body[:4] == b"%PDF"
                if ok:
                    target.write_bytes(body)
                log([dt.datetime.now().isoformat(timespec="seconds"), a.kind, data, BASE + name, st, ct, len(body), target.name if ok else ""])
                print(f"{data} {a.kind}: {st} {name}", flush=True)
                if ok:
                    found = True
                    break
            if not found:
                print(f"{data} {a.kind}: NOT FOUND", flush=True)
        m += 1
        if m == 13:
            y, m = y + 1, 1


if __name__ == "__main__":
    main()
