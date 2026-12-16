"""Parse REE's monthly generation access-capacity PDFs into one Catalunya time series.

Input : data/grid/raw/ree_capacidad_transporte/<YYYY_MM>_generacion_ree.pdf  (data month)
        data/grid/clean/ree_generacion_catalunya.csv                         (2026-09, from the xlsx)
Output: data/grid/clean/ree_generacion_catalunya_history.csv   one row per node and data month
        data/grid/clean/ree_generacion_catalunya_history_issues.csv  rows that failed checks

REE changed the table layout over time. Each row is located by its region name
("Cataluña") and anchored on the block of limiting-criteria codes (D_Nudo, E_Zona,
WSCR...), which every layout has:
  layout A (2 criteria; until ~2024): no separate storage columns.
      ... granted[4] pending[4] | crit[2] | not_available[2] reason | available[4] ...
  layout B (4 criteria; generation + storage):
      ... granted[7] pending[7] margin[4] | crit[4] | [position block] not_available[4] reason | available[8] ...
Checks: granted GEN + ALM = granted total, pending GEN + ALM = pending total (layout B),
available <= margin, overlap month compared with the xlsx.
"""
import re
import sys
from pathlib import Path

import pandas as pd
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/grid/raw/ree_capacidad_transporte"
CLEAN = ROOT / "data/grid/clean"
TXT_CACHE = RAW / "_txt"

REGIONS = ["Andalucía", "Aragón", "Canarias", "Cantabria", "Castilla y León", "Castilla-La Mancha",
           "Cataluña", "Comunidad de Madrid", "Comunidad Foral de Navarra", "Comunidad Valenciana",
           "Extremadura", "Galicia", "Illes Balears", "Islas Baleares", "La Rioja", "País Vasco", "Principado de Asturias",
           "Región de Murcia", "Ceuta", "Melilla"]
ROW_START = re.compile(r"((?:[A-ZÀ-ÜÑ(][A-ZÀ-ÜÑ0-9'\.\(\)/,-]*\s+)+?)(\d{2,3})\s*(" + "|".join(map(re.escape, REGIONS)) + r")\s")
# old spellings -> the 2026-09 name, so one node keeps one id over time
ALIASES = {"TANGER (CATALUÑA) 220": "TANGER CATALUÑA 220", "MASDENVERGE (CAMARLES) 400": "MASDENVERGE 400",
           "SAGRERA, LA 220": "LA SAGRERA 220", "BEGUES B 220": "BEGUES (BEGUES B) 220",
           "CAN JARDI B 220": "CAN JARDI (CAN JARDI B) 220", "GRAMANET B 220": "GRAMANET (GRAMANET B) 220",
           "VILADECANS B 220": "VILADECANS (VILADECANS B) 220"}
CRIT = re.compile(r"^(?:[DE]_(?:Nudo|Zona)|WSCR|Est_|Din)")  # not zone codes like E_BIN


def num(t):
    if t in ("N/A", "-"):
        return None
    t = t.replace(".", "").replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def pdf_text(pdf: Path) -> str:
    TXT_CACHE.mkdir(exist_ok=True)
    cache = TXT_CACHE / (pdf.stem + ".txt")
    if not cache.exists():
        cache.write_text("\n".join(p.extract_text() or "" for p in PdfReader(pdf).pages), encoding="utf-8")
    return cache.read_text(encoding="utf-8")


def motivo_cat(m):
    m = m if isinstance(m, str) else ""
    if not m.strip():
        return "open"
    k = []
    if "Concurso por" in m:
        k.append("tender")
    if "Posible concurso." in m or m.startswith("Posible concurso"):
        k.append("possible_tender")
    if "Sin posibilidad" in m:
        k.append("no_bay")
    if "Margen zonal" in m:
        k.append("zonal_reserve")
    if "posición" in m.lower():
        k.append("bay_limit")
    return "+".join(k) or "other"


def parse_row(tok):
    """tok = tokens after the region name. Returns dict of fields or raises ValueError."""
    ci = [i for i, t in enumerate(tok) if CRIT.match(t)]
    if not ci:
        raise ValueError("no criteria block")
    c0 = ci[0]
    block = [i for i in ci if i < c0 + 4]
    nc = 4 if len(block) >= 4 else 2
    c_end = c0 + nc
    before = [num(t) for t in tok[:c0]]
    after = tok[c_end:]
    label = bool(after) and after[-1] == "Concurso"
    if label:
        after = after[:-1]
    rec = {"criteria": " ".join(tok[c0:c_end]), "layout": "B" if nc == 4 else "A"}
    nums_after, reason, i = [], [], 0
    while i < len(after) and num(after[i]) is not None:
        nums_after.append(num(after[i]))
        i += 1
    while i < len(after) and num(after[i]) is None and after[i] != "N/A":
        reason.append(after[i])
        i += 1
    if reason and reason[0] not in ("Concurso", "Posible", "Sin", "Margen", "Limitación", "Capacidad", "Reserva", "Nudo"):
        raise ValueError(f"unexpected text after criteria: {' '.join(reason[:3])}")
    rest = [num(t) for t in after[i:] if num(t) is not None]
    rec["motivo"] = " ".join(reason)
    rec["concurso_label"] = "Concurso" if label else ""
    nd, na, nauto = (4, 8, 6) if nc == 4 else (2, 4, 6)
    if reason:
        nodisp, avail = nums_after[-nd:], rest[:na]
    else:
        nodisp = nums_after[:nd]
        avail = nums_after[-(na + nauto):-nauto] if len(nums_after) >= nd + na + nauto else nums_after[-na:]
    if len(avail) < na or len(nodisp) < nd:
        raise ValueError(f"layout {rec['layout']}: available block has {len(avail)} values")
    if nc == 4:
        if len(before) < 18 or any(v is None for v in before[-18:]):
            raise ValueError("layout B: granted/pending/margin block incomplete")
        g, p, mg = before[-18:-11], before[-11:-4], before[-4:]
        rec.update(granted_total=g[0], granted_gen=g[5], granted_alm=g[6],
                   pending_total=p[0], pending_gen=p[5], pending_alm=p[6],
                   margin_gen_mpe=mg[1], margin_alm_mpe=mg[3], notavail_gen_mpe=nodisp[1],
                   avail_gen_mpe_rdt=avail[1], avail_gen_mpe_rdd=avail[3],
                   avail_alm_mpe_rdt=avail[5], avail_alm_mpe_rdd=avail[7])
    else:
        if len(before) < 8 or any(v is None for v in before[-8:]):
            raise ValueError("layout A: granted/pending block incomplete")
        g, p = before[-8:-4], before[-4:]
        # layout A has no separate storage columns: storage uses the generation values
        rec.update(granted_total=g[3], pending_total=p[3], notavail_gen_mpe=nodisp[1],
                   avail_gen_mpe_rdt=avail[1], avail_gen_mpe_rdd=avail[3],
                   avail_alm_mpe_rdt=avail[1], avail_alm_mpe_rdd=avail[3])
    return rec


def parse_pdf(pdf: Path, month: str):
    text = " ".join(pdf_text(pdf).split())  # one line, single spaces
    text = text.replace("E P E P ", " ").replace("MASDENVERGE 400 (antes CAMARLES 400)", "MASDENVERGE 400")
    text = re.sub(r"Página \d+ de \d+ ", "\x00 ", text)  # page footer + repeated header: cut rows there
    starts = list(ROW_START.finditer(text))
    rows, issues = [], []
    for k, m in enumerate(starts):
        if m.group(3) != "Cataluña":
            continue
        name = f"{m.group(1).strip()} {m.group(2)}"
        words = name.split()
        while words and (re.search(r"[/0-9]", words[0]) and len(words) > 2 or words[0] in ("NTJ", "NTJ.", "Concurso")):
            words.pop(0)  # tail of the previous row's reason text (e.g. ".../NTJ.", "TED/345/2024")
        name = re.sub(r"^(?:[A-Z]\s)+", "", " ".join(words))  # stray single-letter header tokens
        name = ALIASES.get(name, name)
        end = starts[k + 1].start() if k + 1 < len(starts) else len(text)
        tok = text[m.end():end].split("\x00")[0].split()
        try:
            rec = parse_row(tok)
            rec.update(node=name, date=month, source=pdf.name)
            rows.append(rec)
        except ValueError as e:
            issues.append({"node": name, "date": month, "source": pdf.name, "issue": str(e), "row": " ".join(tok)[:300]})
    return rows, issues


def parse_xlsx_csv(path: Path, month: str):
    d = pd.read_csv(path)
    c = d.columns
    out = []
    for _, r in d.iterrows():
        out.append(dict(node=r[c[0]], date=month, source=path.name, layout="xlsx",
                        criteria=" ".join(str(r[c[i]]) for i in range(41, 45)),
                        motivo=r[c[53]] if isinstance(r[c[53]], str) else "",
                        concurso_label=r[c[68]] if isinstance(r[c[68]], str) else "",
                        granted_total=r[c[23]], granted_gen=r[c[28]], granted_alm=r[c[29]],
                        pending_total=r[c[30]], pending_gen=r[c[35]], pending_alm=r[c[36]],
                        margin_gen_mpe=r[c[38]], margin_alm_mpe=r[c[40]], notavail_gen_mpe=r[c[50]],
                        avail_gen_mpe_rdt=r[c[55]], avail_alm_mpe_rdt=r[c[59]],
                        avail_gen_mpe_rdd=r[c[57]], avail_alm_mpe_rdd=r[c[61]]))
    return out


def checks(df):
    issues = []
    b = df[df.layout.isin(["B", "xlsx"])]
    for col, parts in (("granted_total", ("granted_gen", "granted_alm")), ("pending_total", ("pending_gen", "pending_alm"))):
        bad = b[(b[parts[0]] + b[parts[1]] - b[col]).abs() > 1]
        issues += [dict(node=r.node, date=r.date, source=r.source, issue=f"{col} != gen+alm") for r in bad.itertuples()]
    bad = b[b.avail_alm_mpe_rdt > b.margin_alm_mpe + 1]
    issues += [dict(node=r.node, date=r.date, source=r.source, issue="available > margin") for r in bad.itertuples()]
    neg = df[(df[["avail_gen_mpe_rdt", "avail_alm_mpe_rdt"]] < 0).any(axis=1)]
    issues += [dict(node=r.node, date=r.date, source=r.source, issue="negative value") for r in neg.itertuples()]
    return issues


def main():
    rows, issues = [], []
    for pdf in sorted(RAW.glob("*_generacion_ree.pdf")):
        month = pdf.name[:7].replace("_", "-")
        r, i = parse_pdf(pdf, month)
        rows += r
        issues += i
    rows += parse_xlsx_csv(CLEAN / "ree_generacion_catalunya.csv", "2026-09")
    df = pd.DataFrame(rows)
    df["motivo_cat"] = df["motivo"].map(motivo_cat)
    df["tender"] = df["motivo_cat"].str.contains("tender")
    issues += checks(df)
    cols = ["date", "node", "layout", "avail_gen_mpe_rdt", "avail_alm_mpe_rdt", "avail_gen_mpe_rdd", "avail_alm_mpe_rdd",
            "margin_gen_mpe", "margin_alm_mpe", "notavail_gen_mpe", "granted_total", "granted_gen", "granted_alm",
            "pending_total", "pending_gen", "pending_alm", "criteria", "motivo", "motivo_cat", "tender", "concurso_label", "source"]
    df = df[cols].sort_values(["date", "node"])
    df.to_csv(CLEAN / "ree_generacion_catalunya_history.csv", index=False)
    pd.DataFrame(issues).to_csv(CLEAN / "ree_generacion_catalunya_history_issues.csv", index=False)
    summary = df.groupby("date").agg(nodes=("node", "nunique"), layout=("layout", "first"))
    summary["issues"] = pd.DataFrame(issues).groupby("date").size() if issues else 0
    print(summary.fillna(0).to_string())
    return 0


if __name__ == "__main__":
    sys.exit(main())
