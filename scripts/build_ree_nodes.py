"""REE transmission nodes of mainland Spain, classified by a battery developer's options.

For every REE node (220/400 kV) of the peninsular system this computes, for a
stand-alone battery (storage, MPE = power-electronics module):

- physical margin: the smallest unoccupied margin of REE's three criteria —
  short-circuit power (WSCR), static storage and dynamic. This is what the grid
  could still physically take at that node. The criterion that sets it is
  recorded too.
- administrative capacity: what REE actually opens to new storage requests,
  directly on the transmission grid (RdT) and through the distribution grid (RdD).
- the gap between the two, and REE's stated reason for it.

Each node then gets a category (colour on the map) and a sub-category (shown on
hover). Categories are numbered by how feasible a new connection is, most
feasible first:
- "0 open now": administrative capacity > 0 and no blocking reason.
    0a directly on the transmission grid; 0b only through the distribution grid.
- "1 tender reserved": capacity held for a tender. Prepare for it.
    1a tender (concurso); 1b Just Transition node (NTJ); 1c zone reserved for a
    tender; 1+2 tender reserved and also no usable bay.
- "2 no connection bay": a new or bigger bay could be negotiated with REE.
    2a no bay at all (sin posibilidad de conexión); 2b bay capacity cap reached.
- "3 physical limit": physical margin is 0. No short-term prospect.
- "4 reason not stated": physical margin > 0, nothing open, no reason given.
The checks run in a different order from the numbering: physical limit first,
then open now, then tender, then bay, then reason not stated.

The connection bays for generation/storage at each node ("POSICIONES DE GEN/ALM",
existing E and planned P, towards the transmission and distribution grid) are
carried along for the map.

Islands and North-African cities (Balearics, Canaries, Ceuta, Melilla) are
separate electricity systems and are left out. Coordinates come from CNMC's
capacity map. A node CNMC does not locate borrows the point of another node of
the same substation (the other half of a "binudo", e.g. SAN MIGUEL DE SALINAS
(SAN MIGUEL DE SALINAS B) 220), flagged in coordenadas_prestadas_de.

Several nodes can share one capacity under a criterion: REE lists these "zones"
(binudos for short-circuit, static zones, dynamic zones) in the workbook's Zonas
sheet. Each node's margin is already capped at its zone's margin, so adding up
the margins of nodes in one zone counts the shared capacity more than once. The
node table records each node's zones (a node can be in several static zones), and
a zone table holds each zone's margin, so totals over many nodes can respect the
shared limits (scripts/zonal_capacity.py).

Writes data/grid/clean/ree_nudos_peninsula.csv and ree_zonas_peninsula.csv.
"""
import json
from pathlib import Path

import numpy as np
import openpyxl
import pandas as pd

from filter_ree_transporte import FILES as REE_FILES
from filter_ree_transporte import NODE_COL, read_sheet

PROJECT_DIR = Path(__file__).resolve().parent.parent
CNMC_RAW = PROJECT_DIR / "data" / "grid" / "raw" / "cnmc_mapas_capacidad" / "generacion_transporte.geojson"
OUT_PATH = PROJECT_DIR / "data" / "grid" / "clean" / "ree_nudos_peninsula.csv"
ZONES_OUT_PATH = PROJECT_DIR / "data" / "grid" / "clean" / "ree_zonas_peninsula.csv"

EXCLUDED_REGIONS = ["Canarias", "Islas Baleares", "Ceuta", "Melilla"]

CRITERIA = {
    "wscr": "CRITERIO DE POTENCIA DE CORTOCIRCUITO (WSCR) | Margen no ocupado",
    "static": "CRITERIO ESTÁTICO ALMACENAMIENTO | Margen no ocupado",
    "dynamic": "CRITERIO DINÁMICO | Margen no ocupado",
}
# the zone(s) each node shares capacity with, per criterion (comma-separated in REE's file)
ZONE_COLUMNS = {
    "wscr": "CRITERIO DE POTENCIA DE CORTOCIRCUITO (WSCR) | Binudos",
    "static": "CRITERIO ESTÁTICO ALMACENAMIENTO | Zona con capacidad compartida a la que pertenece el nudo",
    "dynamic": "CRITERIO DINÁMICO | Zona con capacidad compartida a la que pertenece el nudo",
}
# Zonas sheet: criterion label -> (our key, capacity column, margin column), 0-based.
# Static zones list generation and storage separately; storage (ALM) is used.
ZONE_SHEET = {"WSCR": ("wscr", 3, 4), "Estático": ("static", 4, 6), "Dinámico": ("dynamic", 3, 4)}
NO_ZONE = {"", "N/A", "NA", "nan", "None"}
REE_TOTAL = "MARGEN DE CAPACIDAD DE ACCESO TOTAL | Almacenamiento | MPE [MW]"
_AVAILABLE = "CAPACIDAD DE ACCESO DISPONIBLE PARA SOLICITUDES A LA RED DE TRANSPORTE Y ACEPTABILIDADES | Almacenamiento | "
ADMIN_RDT = _AVAILABLE + "MPE RdT [MW]"
ADMIN_RDD = _AVAILABLE + "MPE RdD [MW]"
REASON = "CAPACIDAD DE ACCESO NO DISPONIBLE PARA SOLICITUDES A LA RED DE TRANSPORTE Y ACEPTABILIDADES | Motivo capacidad no disponible"
POSITION_LIMIT = "CRITERIOS LIMITANTES | Limitación por Posición | ¿Existe limitación por posición?"
POSITIONS = {
    "bays_transmission_existing": "POSICIONES DE GEN/ALM | A red de transporte | E",
    "bays_transmission_planned": "POSICIONES DE GEN/ALM | A red de transporte | P",
    "bays_distribution_existing": "POSICIONES DE GEN/ALM | A red de distribución | E",
    "bays_distribution_planned": "POSICIONES DE GEN/ALM | A red de distribución | P",
}

# REE's reason text -> short reason flags (one cell can hold several)
REASON_FLAGS = {
    "tender": ("Concurso por resolución SEE", "Posible concurso"),
    "zone_reserved": ("Margen zonal reservado",),
    "just_transition": ("Nudo de Transición Justa",),
    "no_bay": ("Sin posibilidad de conexión",),
    "bay_capacity_cap": ("Limitación de capacidad por posición",),
}
REASON_LABELS = {
    "tender": "tender (concurso)",
    "zone_reserved": "zone reserved for a tender",
    "just_transition": "Just Transition node (NTJ)",
    "no_bay": "no connection bay",
    "bay_capacity_cap": "bay capacity cap reached",
}

CAT_OPEN = "0 open now"
CAT_TENDER = "1 tender reserved"
CAT_BAY = "2 no connection bay"
CAT_PHYSICAL = "3 physical limit"
CAT_UNSTATED = "4 reason not stated"

SUBCATEGORIES = {
    "0a": (CAT_OPEN, "open directly on the transmission grid"),
    "0b": (CAT_OPEN, "open only through the distribution grid"),
    "1a": (CAT_TENDER, "tender (concurso)"),
    "1b": (CAT_TENDER, "Just Transition node (NTJ)"),
    "1c": (CAT_TENDER, "zone reserved for a tender"),
    "1+2": (CAT_TENDER, "tender reserved, and no usable bay"),
    "2a": (CAT_BAY, "no connection bay at all"),
    "2b": (CAT_BAY, "bay capacity cap reached"),
    "3": (CAT_PHYSICAL, "physical limit"),
    "4": (CAT_UNSTATED, "reason not stated"),
}


def load_cnmc_points() -> pd.DataFrame:
    features = json.loads(CNMC_RAW.read_text(encoding="utf-8"))["features"]
    rows = [{NODE_COL: f["properties"]["NUDO_AFECCION_RDT"].strip(),
             "provincia": f["properties"]["PROVINCIA"], "municipio": f["properties"]["MUNICIPIO"],
             "lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1]} for f in features]
    return pd.DataFrame(rows)


def subcategory(row) -> str:
    if row["physical_margin_mw"] <= 0:
        return "3"
    tender = row["tender"] or row["zone_reserved"] or row["just_transition"]
    bay = row["no_bay"] or row["bay_capacity_cap"]
    if row["admin_max_mw"] > 0 and not (tender or bay):
        return "0a" if row["admin_rdt_mw"] > 0 else "0b"
    if tender and bay:
        return "1+2"
    if tender:
        return "1a" if row["tender"] else ("1b" if row["just_transition"] else "1c")
    if bay:
        return "2a" if row["no_bay"] else "2b"
    return "4"


def node_zones(value) -> str:
    """REE's comma-separated zone ids as "; "-joined text ("" for none)."""
    ids = [z.strip() for z in str(value).split(",") if z.strip() not in NO_ZONE]
    return "; ".join(ids)


def load_zones() -> pd.DataFrame:
    """Every zone in the Zonas sheet with its margin (storage figures for static zones)."""
    ws = openpyxl.load_workbook(REE_FILES["generacion"], data_only=True, read_only=True)["Zonas"]
    rows = []
    for r in ws.iter_rows(values_only=True):
        if not r or r[0] not in ZONE_SHEET:
            continue
        key, cap_i, margin_i = ZONE_SHEET[r[0]]
        rows.append({"criterio": key, "zona": str(r[1]).strip(), "nudos_ree": r[2],
                     "capacidad_zonal_mw": r[cap_i], "margen_zonal_mw": r[margin_i]})
    zones = pd.DataFrame(rows)
    zones[["capacidad_zonal_mw", "margen_zonal_mw"]] = zones[["capacidad_zonal_mw", "margen_zonal_mw"]].apply(
        pd.to_numeric, errors="coerce")
    return zones


def borrow_coordinates(out: pd.DataFrame) -> pd.DataFrame:
    """Give a node CNMC does not locate the point of another node of its substation."""
    out["coordenadas_prestadas_de"] = ""
    for i in out.index[out["lat"].isna()]:
        donors = out[(out["codigo_subestacion"] == out.at[i, "codigo_subestacion"]) & out["lat"].notna()]
        if donors.empty:
            continue
        donor = donors.iloc[0]
        out.loc[i, ["lat", "lon", "provincia", "municipio"]] = donor[["lat", "lon", "provincia", "municipio"]].to_numpy()
        out.at[i, "coordenadas_prestadas_de"] = donor["nudo"]
    return out


def main() -> None:
    ree = read_sheet(REE_FILES["generacion"])
    ree = ree[~ree["Comunidad Autónoma"].isin(EXCLUDED_REGIONS)].copy()
    numeric = list(CRITERIA.values()) + [REE_TOTAL, ADMIN_RDT, ADMIN_RDD]
    ree[numeric] = ree[numeric].apply(pd.to_numeric, errors="coerce")

    out = pd.DataFrame({
        "nudo": ree[NODE_COL],
        "codigo_subestacion": ree["Código Subestación"],
        "comunidad_autonoma": ree["Comunidad Autónoma"],
        "tension_kv": ree[NODE_COL].str.rsplit(" ", n=1).str[1].astype(int),
    })
    for key, col in CRITERIA.items():
        out[f"margin_{key}_mw"] = ree[col].to_numpy()
    for key, col in ZONE_COLUMNS.items():
        out[f"zones_{key}"] = ree[col].map(node_zones).to_numpy()
    margins = out[[f"margin_{k}_mw" for k in CRITERIA]]
    out["physical_margin_mw"] = margins.min(axis=1)
    out["binding_criteria"] = margins.apply(
        lambda r: " + ".join(k for k in CRITERIA if r[f"margin_{k}_mw"] == r.min()), axis=1)
    out["ree_total_margin_mw"] = ree[REE_TOTAL].to_numpy()
    out["physical_matches_ree_total"] = (out["physical_margin_mw"].round(0) == out["ree_total_margin_mw"].round(0))
    out["admin_rdt_mw"] = ree[ADMIN_RDT].fillna(0).to_numpy()
    out["admin_rdd_mw"] = ree[ADMIN_RDD].fillna(0).to_numpy()
    out["admin_max_mw"] = out[["admin_rdt_mw", "admin_rdd_mw"]].max(axis=1)
    out["gap_mw"] = (out["physical_margin_mw"] - out["admin_max_mw"]).clip(lower=0)
    reason = ree[REASON].fillna("").astype(str).str.strip().to_numpy()
    out["reason_ree"] = reason
    for flag, needles in REASON_FLAGS.items():
        out[flag] = [any(n in r for n in needles) for r in reason]
    out["position_limit_flag"] = ree[POSITION_LIMIT].fillna("").astype(str).str.strip().eq("SI").to_numpy()
    out["gap_reasons"] = out.apply(
        lambda r: "; ".join(REASON_LABELS[f] for f in REASON_FLAGS if r[f]) or ("not stated" if r["gap_mw"] > 0 else ""),
        axis=1)
    for col, src in POSITIONS.items():
        out[col] = pd.to_numeric(ree[src], errors="coerce").fillna(0).astype(int).to_numpy()
    out["subcategoria"] = out.apply(subcategory, axis=1)
    out["categoria"] = out["subcategoria"].map(lambda s: SUBCATEGORIES[s][0])
    out["subcategoria_texto"] = out["subcategoria"].map(lambda s: SUBCATEGORIES[s][1])

    pts = load_cnmc_points()
    out = out.merge(pts.rename(columns={NODE_COL: "nudo"}), on="nudo", how="left")
    out = borrow_coordinates(out)
    out.to_csv(OUT_PATH, index=False)

    zones = load_zones()
    used = {(k, z) for k in ZONE_COLUMNS for v in out[f"zones_{k}"] for z in v.split("; ") if z}
    zones = zones[[(k, z) in used for k, z in zip(zones["criterio"], zones["zona"])]]
    missing = used - set(zip(zones["criterio"], zones["zona"]))
    zones.to_csv(ZONES_OUT_PATH, index=False)
    print(f"{len(zones)} zones used by mainland nodes -> {ZONES_OUT_PATH}"
          + (f"; not in the Zonas sheet: {sorted(missing)}" if missing else ""))

    print(f"{len(out)} mainland REE nodes -> {OUT_PATH}")
    print(out.groupby(["categoria", "subcategoria"]).size().to_string())
    print(f"physical margin differs from REE's total on {(~out['physical_matches_ree_total']).sum()} nodes")
    borrowed = out[out["coordenadas_prestadas_de"] != ""][["nudo", "coordenadas_prestadas_de"]].values.tolist()
    print(f"coordinates borrowed: {borrowed}")
    print(f"still without coordinates: {out[out['lat'].isna()]['nudo'].tolist()}")


if __name__ == "__main__":
    main()
