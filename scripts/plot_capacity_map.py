"""Draw the project map: REE transmission nodes of mainland Spain + the BESS heat map.

Writes docs/index.html, so the published site opens straight on the map, framed
on mainland Spain. docs/map_catalunya.html is kept as a redirect to it so older
links still work. docs/ is the folder GitHub Pages publishes.

Two levels:
- Spain overview: the 47 mainland provinces (data/gis/clean/boundary_provincias_peninsula.geojson,
  IGN) are shaded by the capacity their REE nodes open to storage requests, and each
  carries a badge with its node count and category mix. Hovering a province shows its
  summary; no individual node is drawn.
- Province view: clicking a province (or its badge) zooms to it and draws only its
  nodes, with the full hover/click detail below. The other provinces stay clickable to
  switch; "All of Spain" goes back to the overview.
A node belongs to the province its point falls in (spatial join), not to the province
name in REE's table, so what is drawn and what is counted always agree.

REE nodes (data/grid/clean/ree_nudos_peninsula.csv, from scripts/build_ree_nodes.py)
are coloured by a battery developer's strategy category; each category is its own
layer, so the layer control doubles as a filter. Hovering a node shows its largest
physical margin (smallest of REE's short-circuit, static and dynamic criteria), the
capacity REE actually opens to storage requests, the gap and REE's reason for it,
and its connection bays. Clicking shows REE's reason in Spanish.

All map text exists in English and Spanish: every label is written twice, as
<span class="lang-en"> and <span class="lang-es">, and the EN/ES button only switches
which one is visible (#es in the URL opens the Spanish version). Numbers and layout
are the same in both.

Layout: the map fills the left two thirds of the page; the right third is a side
panel. With no province selected it explains how to use the map; with a province
selected it shows the province summary (and the way back to all of Spain); clicking a
node adds that node's detail and, for Catalan nodes, its month-by-month history from
REE's access-capacity files (Dec 2023 - Sep 2026, data/grid/clean/ree_generacion_catalunya_history.csv
from parse_ree_generacion_history.py), with the date of the SEE resolution that
reserved it for a tender (miteco_concurso_nodes_catalunya.csv). Hover tooltips and
click popups on the map are unchanged.

The BESS heat-map layers (data/gis/clean/heatmap/, Catalunya only) are hidden for now
(SHOW_HEATMAP = False) until national geographic inputs are chosen; the code to draw
them is kept.
"""
import html
import json
from pathlib import Path

import folium
import geopandas as gpd
import matplotlib
import pandas as pd
from branca.element import MacroElement
from jinja2 import Template

from build_node_timeline_data import status as history_status
from zonal_capacity import max_simultaneous

PROJECT_DIR = Path(__file__).resolve().parent.parent
CLEAN_DIR = PROJECT_DIR / "data" / "grid" / "clean"
GIS_CLEAN_DIR = PROJECT_DIR / "data" / "gis" / "clean"
HEATMAP_DIR = GIS_CLEAN_DIR / "heatmap"
DOCS_DIR = PROJECT_DIR / "docs"
NODES_PATH = CLEAN_DIR / "ree_nudos_peninsula.csv"
ZONES_PATH = CLEAN_DIR / "ree_zonas_peninsula.csv"
HEATMAP_BOUNDARY = GIS_CLEAN_DIR / "boundary_catalunya.geojson"
PROVINCES_PATH = GIS_CLEAN_DIR / "boundary_provincias_peninsula.geojson"
HISTORY_PATH = CLEAN_DIR / "ree_generacion_catalunya_history.csv"
RESOLUTIONS_PATH = CLEAN_DIR / "miteco_concurso_nodes_catalunya.csv"
# initial view: mainland Spain, (south, west), (north, east)
SPAIN_BOUNDS = [[35.8, -9.6], [43.9, 3.5]]
# province shading: capacity the province's nodes open to storage requests (admin_max_mw),
# in MW, with capacity shared inside REE zones counted once (zonal_capacity.py).
# One-hue sequential ramp (light -> dark blue); grey for provinces with none open.
OPEN_CLASSES = [  # (upper bound exclusive, colour, English label, Spanish label)
    (1, "#efefef", "none", "ninguna"),
    (200, "#84b9f3", "1-199 MW", "1-199 MW"),
    (500, "#338ced", "200-499 MW", "200-499 MW"),
    (2000, "#1b64be", "500-1,999 MW", "500-1.999 MW"),
    (float("inf"), "#0e3d7e", "2,000 MW or more", "2.000 MW o más"),
]
# heat map stays off the map until its national inputs are chosen
SHOW_HEATMAP = False
HEATMAP_OVERLAYS = {
    "overlay_probability.png": ("BESS heat map (Catalunya): opportunity probability", True),
    "overlay_exclusions.png": ("Heat map: protected / flood / urban", True),
    "overlay_not_modelled.png": ("Heat map: not modelled (> 10 km from a substation)", True),
}

# category -> (English label, Spanish label, colour), in order of how feasible a
# new connection is; this is also the order of the legend and the layer list
CATEGORIES = {
    "0 open now": ("Open now", "Disponible ahora", "#1a9e77"),
    "1 tender reserved": ("Tender reserved", "Reservado para concurso", "#e6a100"),
    "2 no connection bay": ("No connection bay", "Sin posición de conexión", "#3a6fd8"),
    "3 physical limit": ("Physical limit", "Límite físico", "#8a8a86"),
    "4 reason not stated": ("Gap, reason not stated", "Diferencia sin motivo indicado", "#c94f9a"),
}
# Spanish wording follows REE's own terms where it has one
SUBCATEGORY_ES = {
    "0a": "disponible directamente en la red de transporte",
    "0b": "disponible solo a través de la red de distribución",
    "1a": "concurso",
    "1b": "nudo de Transición Justa (NTJ)",
    "1c": "margen zonal reservado para concurso",
    "1+2": "reservado para concurso y sin posición utilizable",
    "2a": "sin posibilidad de conexión",
    "2b": "limitación de capacidad por posición",
    "3": "límite físico",
    "4": "motivo no indicado",
}
GAP_REASON_ES = {
    "tender (concurso)": "concurso",
    "zone reserved for a tender": "margen zonal reservado para concurso",
    "Just Transition node (NTJ)": "nudo de Transición Justa (NTJ)",
    "no connection bay": "sin posibilidad de conexión",
    "bay capacity cap reached": "limitación de capacidad por posición",
    "not stated": "no indicado",
}
# REE's reason phrases in English, for the click popup
REASON_PHRASES_EN = {
    "Concurso por resolución SEE.": "Tender by resolution of the Secretary of State for Energy (SEE).",
    "Margen zonal reservado concurso por resolución SEE/posible concurso/NTJ.":
        "Zonal margin reserved for an SEE tender / possible tender / Just Transition node.",
    "Sin posibilidad de conexión.": "No possibility of connection.",
    "Limitación de capacidad por posición": "Capacity limit per bay",
    "Nudo de Transición Justa.": "Just Transition node.",
    "Posible concurso.": "Possible tender.",
}
CRITERIA_LABELS = {
    "wscr": ("short-circuit (WSCR)", "potencia de cortocircuito (WSCR)"),
    "static": ("static", "estático"),
    "dynamic": ("dynamic", "dinámico"),
}
LANG_CSS = (
    "<style>.lang-es{display:none}body.show-es .lang-es{display:inline}"
    "body.show-es .lang-en{display:none}"
    ".lang-btn{position:fixed;top:10px;left:56px;z-index:1000;display:flex;"
    "box-shadow:0 1px 4px rgba(0,0,0,0.3);border-radius:6px;overflow:hidden;"
    "font:bold 13px 'Open Sans',Arial,sans-serif}"
    ".lang-btn button{border:0;padding:6px 12px;background:#ffffff;color:#1f1f1e;cursor:pointer}"
    ".lang-btn button.on{background:#1f1f1e;color:#ffffff}</style>"
)
LANG_SWITCH = (
    '<div class="lang-btn"><button id="btn-en" class="on" onclick="setLang(\'en\')">EN</button>'
    '<button id="btn-es" onclick="setLang(\'es\')">ES</button></div>'
    "<script>function setLang(l){document.body.classList.toggle('show-es',l==='es');"
    "document.getElementById('btn-en').classList.toggle('on',l==='en');"
    "document.getElementById('btn-es').classList.toggle('on',l==='es');"
    "history.replaceState(null,'',l==='es'?'#es':'#');}"
    "document.addEventListener('DOMContentLoaded',function(){if(location.hash==='#es'){setLang('es');}});</script>"
)


def tr(en: str, es: str) -> str:
    """The same text in both languages; CSS shows the one that is selected."""
    return f'<span class="lang-en">{en}</span><span class="lang-es">{es}</span>'


def _swatch(color: str) -> str:
    return (
        f'<span style="display:inline-block;width:12px;height:12px;border-radius:50%;'
        f'background:{color};border:1px solid #ffffff;box-shadow:0 0 0 1px #9a9a96;'
        f'margin-right:6px;vertical-align:-1px;"></span>'
    )


def _mw(value) -> str:
    return f"{value:,.0f} MW"


def reason_en(reason: str) -> str:
    """REE's Spanish reason text, phrase by phrase in English."""
    out = reason
    for es, en in REASON_PHRASES_EN.items():
        out = out.replace(es, en)
    return out


def node_tooltip(r: pd.Series) -> str:
    """Hover text: physical margin, administrative capacity, gap and reason, bays."""
    crits = r["binding_criteria"].split(" + ")
    binding = tr(" + ".join(CRITERIA_LABELS[c][0] for c in crits), " + ".join(CRITERIA_LABELS[c][1] for c in crits))
    ree_note = ("" if r["physical_matches_ree_total"] else
                f'<br><i>{tr("REE&#39;s own total margin", "Margen total según REE")}: '
                f'{_mw(r["ree_total_margin_mw"])}</i>')
    if r["gap_mw"] > 0:
        reasons = r["gap_reasons"].split("; ")
        gap = (f'<b>{tr("Gap", "Diferencia")}:</b> {_mw(r["gap_mw"])} · '
               + tr(html.escape("; ".join(reasons)), html.escape("; ".join(GAP_REASON_ES[x] for x in reasons))))
    else:
        gap = f'<b>{tr("Gap", "Diferencia")}:</b> {tr("none", "ninguna")}'
    borrowed = (f'<br><i>{tr("Location of", "Ubicación de")} {html.escape(r["coordenadas_prestadas_de"])}</i>'
                if isinstance(r["coordenadas_prestadas_de"], str) and r["coordenadas_prestadas_de"] else "")
    cat_en, cat_es, _ = CATEGORIES[r["categoria"]]
    cap_note = tr(" · bay capacity cap reached", " · limitación de capacidad por posición") if r["position_limit_flag"] else ""
    return (
        f'<b>{html.escape(r["nudo"])}</b> · {r["tension_kv"]} kV<br>'
        f'{html.escape(str(r["municipio"]))}, {html.escape(r["comunidad_autonoma"])}{borrowed}<br>'
        f'<b>{tr(cat_en, cat_es)}</b> · {r["subcategoria"]} '
        f'{tr(html.escape(r["subcategoria_texto"]), SUBCATEGORY_ES[r["subcategoria"]])}'
        '<hr style="margin:4px 0">'
        f'<b>{tr("Largest physical margin", "Mayor margen físico")}:</b> {_mw(r["physical_margin_mw"])} '
        f'({tr("limited by", "limitado por")} {binding}){ree_note}<br>'
        f'&nbsp;&nbsp;{tr("short-circuit", "cortocircuito")} {_mw(r["margin_wscr_mw"])} · '
        f'{tr("static", "estático")} {_mw(r["margin_static_mw"])} · '
        f'{tr("dynamic", "dinámico")} {_mw(r["margin_dynamic_mw"])}<br>'
        f'<b>{tr("Open to requests", "Disponible para solicitudes")}:</b> {_mw(r["admin_rdt_mw"])} '
        f'{tr("on transmission", "en transporte")} · {_mw(r["admin_rdd_mw"])} '
        f'{tr("via distribution", "vía distribución")}<br>'
        f'{gap}<br>'
        f'<b>{tr("Connection bays", "Posiciones de conexión")}</b> '
        f'({tr("existing / planned", "existentes / planificadas")}): '
        f'{tr("transmission", "transporte")} {r["bays_transmission_existing"]} / {r["bays_transmission_planned"]} · '
        f'{tr("distribution", "distribución")} {r["bays_distribution_existing"]} / {r["bays_distribution_planned"]}'
        f'{cap_note}<br><span style="color:#6b6b68;">'
        f'{tr("Battery storage (MPE), REE September 2026", "Almacenamiento con baterías (MPE), REE septiembre 2026")}'
        "</span>"
    )


def node_popup(r: pd.Series) -> str:
    """Click text: REE's reason for the gap, in English or in REE's own Spanish."""
    if isinstance(r["reason_ree"], str) and r["reason_ree"]:
        reason = tr(html.escape(reason_en(r["reason_ree"])), html.escape(r["reason_ree"]))
    else:
        reason = tr("(none given)", "(ninguno)")
    return f'<b>{html.escape(r["nudo"])}</b><br>{tr("REE reason", "Motivo según REE")}: {reason}'


def open_class(mw: float) -> int:
    return next(i for i, (upper, *_rest) in enumerate(OPEN_CLASSES) if mw < upper)


def load_nodes_and_provinces() -> tuple[pd.DataFrame, gpd.GeoDataFrame]:
    """Nodes with the INE code of the province their point falls in; provinces with summaries."""
    nodes = pd.read_csv(NODES_PATH)
    prov = gpd.read_file(PROVINCES_PATH).to_crs("EPSG:4326")
    pts = gpd.GeoDataFrame(nodes, geometry=gpd.points_from_xy(nodes["lon"], nodes["lat"]), crs="EPSG:4326")
    joined = gpd.sjoin(pts, prov[["codigo_ine", "geometry"]], how="left", predicate="within")
    joined = joined[~joined.index.duplicated()]  # a point exactly on a shared border
    missing = joined["codigo_ine"].isna()
    if missing.any():  # a point just off the coast: nearest province
        near = gpd.sjoin_nearest(pts[missing].to_crs(3035), prov[["codigo_ine", "geometry"]].to_crs(3035))
        joined.loc[missing, "codigo_ine"] = near.loc[~near.index.duplicated(), "codigo_ine"]
    nodes["prov_code"] = joined["codigo_ine"].values

    # MW totals: the most the province's nodes could take at once, capacity shared
    # inside a REE zone counted once (a plain sum would count it at every node)
    zones = pd.read_csv(ZONES_PATH)
    g = nodes.groupby("prov_code")
    summary = pd.DataFrame({
        "n_nodes": g.size(),
        "n_400kv": g["tension_kv"].apply(lambda s: int((s >= 400).sum())),
        "open_mw": g.apply(lambda s: max_simultaneous(s, zones, "admin_max_mw"), include_groups=False),
        "physical_mw": g.apply(lambda s: max_simultaneous(s, zones, "physical_margin_mw"), include_groups=False),
    })
    summary["gap_mw"] = (summary["physical_mw"] - summary["open_mw"]).clip(lower=0)
    for cat in CATEGORIES:
        summary[cat] = g["categoria"].apply(lambda s, c=cat: int((s == c).sum()))
    prov = prov.merge(summary, left_on="codigo_ine", right_index=True, how="left").fillna(0)
    return nodes, prov


def province_summary_html(p) -> str:
    """Hover text of a province in the overview, and body of the province panel."""
    head = f'<b style="font-size:14px">{html.escape(p["name"])}</b><br>'
    if p["n_nodes"] == 0:
        return head + tr("No REE storage node in this province.", "Ningún nudo de REE en esta provincia.")
    cats = "".join(
        f'<div>{_swatch(colour)}{tr(en, es)}<span style="color:#6b6b68;"> · {int(p[cat])}</span></div>'
        for cat, (en, es, colour) in CATEGORIES.items()
    )
    return (
        head
        + f'{int(p["n_nodes"])} {tr("REE nodes", "nudos de REE")} '
        f'({int(p["n_400kv"])} {tr("at 400 kV", "de 400 kV")})'
        f'<div style="margin:4px 0">{cats}</div>'
        f'<b>{tr("Open to storage requests", "Disponible para almacenamiento")}:</b> {_mw(p["open_mw"])}<br>'
        f'<b>{tr("Largest physical margin", "Mayor margen físico")}:</b> {_mw(p["physical_mw"])}<br>'
        f'<b>{tr("Gap", "Diferencia")}:</b> {_mw(p["gap_mw"])}<br>'
        f'<span style="color:#6b6b68;">{tr("Most the province&#39;s nodes could take at once; capacity shared within a REE zone counted once", "Máximo que los nudos de la provincia admiten a la vez; la capacidad compartida en una zona de REE se cuenta una sola vez")}</span>'
    )


def province_badge_html(p) -> str:
    """Node count and a thin bar of the category mix, drawn at the province's centre."""
    n = int(p["n_nodes"])
    if n == 0:
        return ""
    segs = "".join(
        f'<span style="flex:{int(p[cat])} 0 0;background:{colour};"></span>'
        for cat, (_en, _es, colour) in CATEGORIES.items() if p[cat] > 0
    )
    return (
        '<div class="prov-badge"><div class="prov-badge-n">' + str(n) + "</div>"
        f'<div class="prov-badge-bar">{segs}</div></div>'
    )


def _round_or_none(v):
    return None if pd.isna(v) else round(float(v))


def load_history() -> tuple[dict, list]:
    """Per node, its status and storage capacity open to requests in every REE file we have.

    Returns ({node: {m, st, mw, ga, pa, res}}, every month from the first to the last file).
    Storage granted/pending (ga/pa) only exists from the Dec 2024 data on (REE layout B and
    the 2026 xlsx); earlier months carry None. Empty if the history has not been built.
    """
    if not HISTORY_PATH.exists():
        return {}, []
    h = pd.read_csv(HISTORY_PATH).sort_values("date")
    h["status"] = h.apply(history_status, axis=1)
    res = pd.DataFrame(columns=["node", "signed", "resolution"])
    if RESOLUTIONS_PATH.exists():
        res = pd.read_csv(RESOLUTIONS_PATH)
        res = res[res["kind"] == "acuerda_concurso"].sort_values("signed").drop_duplicates("node")
    has_storage = h["layout"] != "A"
    hist = {}
    for node, g in h.groupby("node"):
        rec = {
            "m": g["date"].tolist(),
            "st": g["status"].tolist(),
            "mw": [_round_or_none(v) for v in g["avail_alm_mpe_rdt"]],
            "ga": [_round_or_none(v) if b else None for v, b in zip(g["granted_alm"], has_storage[g.index])],
            "pa": [_round_or_none(v) if b else None for v, b in zip(g["pending_alm"], has_storage[g.index])],
        }
        r = res[res["node"] == node]
        if len(r):
            rec["res"] = {"signed": r["signed"].iloc[0], "file": r["resolution"].iloc[0]}
        hist[node] = rec
    months = pd.period_range(h["date"].min(), h["date"].max(), freq="M").astype(str).tolist()
    return hist, months


class ProvinceDrilldown(MacroElement):
    """Leaflet code for the two-level map: province overview, click to see that province's nodes."""
    _template = Template("""
{% macro script(this, kwargs) %}
(function(){
  var map = {{ this._parent.get_name() }};
  var GROUPS = { {% for cat, name in this.groups %}"{{ cat }}": {{ name }}{% if not loop.last %}, {% endif %}{% endfor %} };
  var D = {{ this.data }};
  var SPAIN = {{ this.spain }};
  var selected = null, layerByCode = {}, badges = [];

  map.createPane('provinces'); map.getPane('provinces').style.zIndex = 350;

  function baseStyle(f){
    return {pane:'provinces', color:'#000000', weight:1, opacity:0.8,
            fillColor:D.prov[f.properties.codigo_ine].fill, fillOpacity:0.75};
  }
  function provStyle(f){
    var code = f.properties.codigo_ine;
    if (selected === null) return baseStyle(f);
    if (code === selected) return {pane:'provinces', color:'#000000', weight:3, opacity:1, fillOpacity:0};
    return {pane:'provinces', color:'#3d3d3a', weight:1.2, opacity:0.9, fillColor:'#ffffff', fillOpacity:0.65};  // fade the rest
  }

  var provLayer = L.geoJSON(D.geo, {
    pane: 'provinces',
    style: provStyle,
    onEachFeature: function(f, layer){
      var code = f.properties.codigo_ine;
      layerByCode[code] = layer;
      layer.bindTooltip(D.prov[code].tip, {sticky:true, maxWidth:360});
      layer.on('mouseover', function(){ if (code !== selected) layer.setStyle({weight:2.5}); });
      layer.on('mouseout', function(){ provLayer.resetStyle(layer); });
      layer.on('click', function(){ select(code); });
    }
  }).addTo(map);

  D.badges.forEach(function(b){
    if (!b.html) return;
    var mk = L.marker([b.lat, b.lon], {icon: L.divIcon({className:'', html:b.html, iconSize:null}),
                                       interactive:true, keyboard:false});
    mk.on('click', function(){ select(b.code); });
    mk.bindTooltip(D.prov[b.code].tip, {maxWidth:360});
    mk.addTo(map); badges.push(mk);
  });

  function clearNodes(){ for (var c in GROUPS) GROUPS[c].clearLayers(); }

  function drawNodes(code){
    clearNodes();
    var counts = {};
    D.nodes.forEach(function(n){
      if (n.p !== code) return;
      counts[n.c] = (counts[n.c] || 0) + 1;
      L.circleMarker([n.lat, n.lon], {radius:n.r, color:'#ffffff', weight:1, fill:true,
                                      fillColor:D.colour[n.c], fillOpacity:0.95})
        .bindTooltip(n.tip, {maxWidth:420})
        .bindPopup(n.pop, {maxWidth:320})
        .on('click', function(){ showNode(n); })
        .addTo(GROUPS[n.c]);
    });
    return counts;
  }

  // ---- side panel: node detail and history ----
  var ST = {
    open:     ['#1a9e77', 'Open to storage requests', 'Disponible para almacenamiento'],
    tender:   ['#e6a100', 'Reserved for a tender', 'Reservado para concurso'],
    possible: ['#efc24a', 'Tender proposed (posible concurso)', 'Posible concurso'],
    zonal:    ['#b98a1c', 'Zonal margin reserved', 'Margen zonal reservado'],
    no_bay:   ['#3a6fd8', 'No connection bay', 'Sin posibilidad de conexión'],
    full:     ['#8a8a86', 'Used up, no reason given', 'Agotado, sin motivo indicado']
  };
  var MON_EN = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  var MON_ES = ['ene','feb','mar','abr','may','jun','jul','ago','sep','oct','nov','dic'];
  function tr(en, es){ return '<span class="lang-en">'+en+'</span><span class="lang-es">'+es+'</span>'; }
  function esc(s){ return String(s).replace(/[&<>"]/g, function(c){ return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]; }); }
  function mlab(m){ var y=m.slice(0,4), k=+m.slice(5,7)-1; return tr(MON_EN[k]+' '+y, MON_ES[k]+' '+y); }
  function mwTxt(v){ return v === null ? '–' : v.toLocaleString('en-US') + ' MW'; }
  function stTxt(s){ return tr(ST[s][1], ST[s][2]); }
  function sw(c){ return '<span class="sw" style="background:'+c+'"></span>'; }

  function historyChart(h){
    var M = D.months, W = 420, H = 190, L = 40, R = 8, T = 14, B = 46;
    var pw = W-L-R, ph = H-T-B, step = pw/M.length, bw = Math.max(3, step*0.72);
    var max = Math.max.apply(null, h.mw.map(function(v){ return v || 0; }).concat([1]));
    var idx = {}; h.m.forEach(function(m, i){ idx[m] = i; });
    var svg = '<svg viewBox="0 0 '+W+' '+H+'" class="hist-svg" role="img" aria-label="Monthly history">';
    M.forEach(function(m, j){
      var x = L + j*step;
      if (!(m in idx)) { svg += '<rect x="'+x+'" y="'+T+'" width="'+step+'" height="'+(ph+18)+'" fill="#f1f1ef"/>'; return; }
      var i = idx[m], v = h.mw[i] || 0, bh = v/max*ph, s = h.st[i];
      if (v > 0) svg += '<rect x="'+(x+(step-bw)/2)+'" y="'+(T+ph-bh)+'" width="'+bw+'" height="'+bh+'" fill="'+ST.open[0]+'"><title>'+m+': '+v+' MW</title></rect>';
      svg += '<rect x="'+(x+(step-bw)/2)+'" y="'+(T+ph+6)+'" width="'+bw+'" height="10" fill="'+ST[s][0]+'"><title>'+m+': '+ST[s][1]+'</title></rect>';
    });
    svg += '<line x1="'+L+'" x2="'+(W-R)+'" y1="'+(T+ph)+'" y2="'+(T+ph)+'" stroke="#9a9a96"/>';
    svg += '<text x="'+(L-4)+'" y="'+(T+8)+'" text-anchor="end" class="ax">'+max.toLocaleString('en-US')+'</text>';
    svg += '<text x="'+(L-4)+'" y="'+(T+ph)+'" text-anchor="end" class="ax">0</text>';
    svg += '<text x="'+(L-4)+'" y="'+(T+22)+'" text-anchor="end" class="ax">MW</text>';
    M.forEach(function(m, j){
      if (j === 0 || j === M.length-1 || (m.slice(5) === '01' && j >= 4 && j <= M.length-5)) {
        var lab = MON_EN[+m.slice(5,7)-1]+' '+m.slice(2,4);
        var anchor = j === 0 ? 'start' : (j === M.length-1 ? 'end' : 'middle');
        var x = j === 0 ? L : (j === M.length-1 ? W-R : L+(j+0.5)*step);
        svg += '<text x="'+x+'" y="'+(H-14)+'" text-anchor="'+anchor+'" class="ax">'+lab+'</text>';
      }
    });
    if (h.res) {
      var d = h.res.signed, j = M.indexOf(d.slice(0,7));
      if (j >= 0) {
        var x = L + (j + (+d.slice(8,10)-1)/30)*step;
        svg += '<line x1="'+x+'" x2="'+x+'" y1="'+T+'" y2="'+(T+ph+18)+'" stroke="#d62d20" stroke-dasharray="3,3" stroke-width="1.5"/>';
        svg += '<text x="'+(x+3)+'" y="'+(T+8)+'" class="ax" fill="#d62d20">SEE</text>';
      }
    }
    return svg + '</svg>';
  }

  function historyEvents(h){
    var ev = [], prev = null;
    h.m.forEach(function(m, i){
      var s = h.st[i];
      if (s !== prev) ev.push({d: m+'-00', html: '<b>'+mlab(m)+'</b> · '+sw(ST[s][0])+stTxt(s)+(s === 'open' ? ' · '+mwTxt(h.mw[i]) : '')});
      prev = s;
    });
    if (h.res) {
      var before = h.res.signed < h.m[0];
      ev.push({d: h.res.signed, html: '<b>'+esc(h.res.signed)+'</b> · <span style="color:#d62d20">'
        + tr('SEE resolution reserves this node for a tender', 'Resolución de la SEE reserva este nudo para concurso')
        + '</span>' + (before ? tr(' (before this history)', ' (antes de este historial)') : '')
        + '<div class="muted">'+esc(h.res.file)+'</div>'});
    }
    ev.sort(function(a, b){ return a.d < b.d ? -1 : a.d > b.d ? 1 : 0; });
    return '<ul class="events">' + ev.map(function(e){ return '<li>'+e.html+'</li>'; }).join('') + '</ul>';
  }

  function showNode(n){
    var el = document.getElementById('node-panel');
    var out = '<h3 class="side-h">'+tr('Node detail', 'Detalle del nudo')+'</h3><div class="node-detail">'+n.tip+'<div style="margin-top:6px">'+n.pop+'</div></div>';
    var h = D.hist[n.n];
    out += '<h3 class="side-h">'+tr('History', 'Historial')+'</h3>';
    if (!h) {
      out += '<p class="muted">'+tr('Monthly history is available for Catalan nodes only so far (REE files Dec 2023 – Sep 2026).',
                                     'Por ahora el historial mensual solo existe para los nudos de Cataluña (archivos de REE dic 2023 – sep 2026).')+'</p>';
    } else {
      var last = h.m.length - 1, k = last;
      while (k >= 0 && h.ga[k] === null) k--;
      out += '<div class="muted">'+tr('Bars: storage capacity open to requests (MPE, transmission). Strip: status in each REE file. Shaded: no REE file for that month.',
                                     'Barras: capacidad disponible para almacenamiento (MPE, transporte). Franja: estado en cada archivo de REE. Sombreado: mes sin archivo de REE.')+'</div>';
      out += historyChart(h);
      var used = {}; h.st.forEach(function(s){ used[s] = 1; });
      out += '<div class="hist-legend">' + Object.keys(ST).filter(function(s){ return used[s]; })
               .map(function(s){ return '<span>'+sw(ST[s][0])+stTxt(s)+'</span>'; }).join('') + '</div>';
      out += historyEvents(h);
      if (k >= 0) out += '<p>'+tr('Storage access requests at this node', 'Solicitudes de acceso de almacenamiento en este nudo')
                       + ' ('+mlab(h.m[k])+'): <b>'+mwTxt(h.ga[k])+'</b> '+tr('granted', 'otorgadas')
                       + ' · <b>'+mwTxt(h.pa[k])+'</b> '+tr('pending', 'en curso')+'</p>';
      out += '<p class="muted">'+tr('Before the Dec 2024 data REE did not list storage separately; generation values are shown for those months.',
                                     'Antes de los datos de dic 2024 REE no separaba el almacenamiento; para esos meses se muestran los valores de generación.')+'</p>';
    }
    el.innerHTML = out;
    el.style.display = 'block';
    document.getElementById('side').scrollTop = document.getElementById('prov-panel').offsetHeight;
  }

  function clearNode(){
    var el = document.getElementById('node-panel'); el.innerHTML = ''; el.style.display = 'none';
  }

  function setCounts(counts){
    document.querySelectorAll('.legend-count').forEach(function(el){
      el.textContent = counts[el.dataset.cat] || 0;
    });
  }

  function select(code){
    if (selected !== null && layerByCode[selected])
      layerByCode[selected].bindTooltip(D.prov[selected].tip, {sticky:true, maxWidth:360});
    selected = code;
    var layer = layerByCode[code];
    layer.closeTooltip(); layer.unbindTooltip();   // the nodes inside carry the detail now
    provLayer.setStyle(provStyle);
    badges.forEach(function(b){ map.removeLayer(b); });
    setCounts(drawNodes(code));
    document.getElementById('prov-panel-body').innerHTML = D.prov[code].tip;
    document.getElementById('prov-panel').style.display = 'block';
    document.getElementById('side-intro').style.display = 'none';
    clearNode();
    document.body.classList.add('province-view');
    map.fitBounds(layer.getBounds(), {padding:[30, 30]});
  }

  function overview(){
    if (selected !== null && layerByCode[selected])
      layerByCode[selected].bindTooltip(D.prov[selected].tip, {sticky:true, maxWidth:360});
    selected = null;
    clearNodes();
    provLayer.setStyle(provStyle);
    badges.forEach(function(b){ b.addTo(map); });
    setCounts(D.total);
    document.getElementById('prov-panel').style.display = 'none';
    document.getElementById('side-intro').style.display = 'block';
    clearNode();
    document.body.classList.remove('province-view');
    map.fitBounds(SPAIN);
  }

  window.showSpainOverview = overview;
  document.addEventListener('keydown', function(e){ if (e.key === 'Escape' && selected !== null) overview(); });
  setCounts(D.total);
})();
{% endmacro %}
""")

    def __init__(self, groups: dict, data: dict):
        super().__init__()
        self._name = "ProvinceDrilldown"
        self.groups = list(groups.items())
        # JSON inside <script>: keep "</" from closing the tag
        self.data = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
        self.spain = json.dumps(SPAIN_BOUNDS)


def add_ree_nodes(m: folium.Map) -> pd.DataFrame:
    """Empty category layers (they drive the layer control) filled by the province view."""
    nodes, prov = load_nodes_and_provinces()
    hist, months = load_history()
    missing = sorted(set(hist) - set(nodes["nudo"]))
    print(f"history: {len(hist)} nodes, {len(months)} months; not on the map: {missing}")
    groups = {}
    for cat, (label_en, label_es, colour) in CATEGORIES.items():
        fg = folium.FeatureGroup(name=f"{_swatch(colour)}{tr(label_en, label_es)}")
        fg.add_to(m)
        groups[cat] = fg.get_name()

    prov["fill"] = prov["open_mw"].map(lambda v: OPEN_CLASSES[open_class(v)][1])
    rep = prov.to_crs(3035).representative_point().to_crs(4326)
    data = {
        "geo": json.loads(prov[["codigo_ine", "name", "geometry"]].to_json()),
        "prov": {p["codigo_ine"]: {"tip": province_summary_html(p), "fill": p["fill"]} for _, p in prov.iterrows()},
        "badges": [{"code": p["codigo_ine"], "lat": round(pt.y, 4), "lon": round(pt.x, 4),
                    "html": province_badge_html(p)} for (_, p), pt in zip(prov.iterrows(), rep)],
        "nodes": [{"n": r["nudo"], "p": r["prov_code"], "c": r["categoria"], "lat": round(r["lat"], 5), "lon": round(r["lon"], 5),
                   "r": 6 if r["tension_kv"] >= 400 else 4.5, "tip": node_tooltip(r), "pop": node_popup(r)}
                  for _, r in nodes.iterrows()],
        "colour": {cat: colour for cat, (_en, _es, colour) in CATEGORIES.items()},
        "total": {cat: int((nodes["categoria"] == cat).sum()) for cat in CATEGORIES},
        "hist": hist,
        "months": months,
    }
    m.add_child(ProvinceDrilldown(groups, data))
    print(f"{len(prov)} provinces, {int((prov['n_nodes'] > 0).sum())} with nodes")
    return nodes


DRILL_CSS = (
    "<style>"
    ".prov-badge{display:inline-flex;flex-direction:column;align-items:center;transform:translate(-50%,-50%);"
    "background:#ffffff;border-radius:6px;padding:2px 5px 3px;box-shadow:0 1px 3px rgba(0,0,0,0.35);cursor:pointer;"
    "font:bold 12px/1.1 'Open Sans',Arial,sans-serif;color:#1f1f1e}"
    ".prov-badge-bar{display:flex;gap:1px;width:30px;height:4px;margin-top:2px;border-radius:2px;overflow:hidden}"
    # map on the left two thirds, side panel on the right third (stacked on narrow screens)
    ".folium-map{position:fixed!important;top:0;left:0;bottom:0;width:66.667%!important;height:100%!important}"
    "#side{position:fixed;top:0;right:0;bottom:0;width:33.333%;overflow-y:auto;box-sizing:border-box;"
    "background:#ffffff;color:#1f1f1e;border-left:1px solid #d9d9d6;padding:16px 20px 28px;"
    "font:14px/1.45 'Open Sans',Arial,sans-serif;z-index:1000}"
    "@media (max-width:820px){.folium-map{width:100%!important;height:58%!important;bottom:auto}"
    "#side{top:58%;width:100%;border-left:0;border-top:1px solid #d9d9d6}}"
    "#side .side-title{font-size:17px;font-weight:bold;margin:0 0 6px}"
    "#side .side-h{font-size:15px;font-weight:bold;margin:16px 0 6px;padding-top:12px;border-top:1px solid #e3e3e0}"
    "#side .muted{color:#6b6b68;font-size:13px}"
    "#side .node-detail{font-size:13.5px}"
    "#side .hist-svg{width:100%;height:auto;display:block;margin:6px 0 2px}"
    "#side .hist-svg .ax{font:11px 'Open Sans',Arial,sans-serif;fill:#6b6b68}"
    "#side .hist-legend{display:flex;flex-wrap:wrap;gap:4px 12px;font-size:12.5px;color:#3d3d3a}"
    "#side .sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}"
    "#side .events{list-style:none;padding:0;margin:10px 0}"
    "#side .events li{padding:5px 0;border-bottom:1px solid #eeeeec;font-size:13.5px}"
    "#side p{margin:8px 0}"
    "#prov-panel{display:none}#node-panel{display:none}"
    "#prov-panel button{border:0;border-radius:4px;background:#1f1f1e;color:#ffffff;padding:5px 10px;"
    "margin-bottom:8px;cursor:pointer;font:bold 12px 'Open Sans',Arial,sans-serif}"
    ".view-province{display:none}body.province-view .view-province{display:block}"
    "body.province-view .view-overview{display:none}"
    "</style>"
)
PROVINCE_PANEL = (
    '<div id="side">'
    '<div id="side-intro">'
    f'<p class="side-title">{tr("Grid access for battery storage", "Acceso a la red para baterías")}</p>'
    f'<p>{tr("Click a province to see its REE nodes, then click a node: its detail and, for Catalan nodes, its month-by-month history appear here.", "Haz clic en una provincia para ver sus nudos de REE y luego en un nudo: aquí aparecen su detalle y, para los nudos de Cataluña, su historial mensual.")}</p>'
    f'<p class="muted">{tr("Hover a province or node on the map for a quick summary.", "Pasa el cursor por una provincia o un nudo para ver un resumen.")}</p>'
    "</div>"
    '<div id="prov-panel"><button onclick="showSpainOverview()">'
    f'&larr; {tr("All of Spain", "Toda España")}</button>'
    '<div id="prov-panel-body"></div></div>'
    '<div id="node-panel"></div>'
    "</div>"
)


def _nodes_legend_html(nodes: pd.DataFrame) -> str:
    rows = "".join(
        f'<div style="margin-top:4px;">{_swatch(colour)}{tr(label_en, label_es)}'
        f'<span style="color:#6b6b68;"> · <span class="legend-count" data-cat="{cat}">'
        f'{int((nodes["categoria"] == cat).sum())}</span></span></div>'
        for cat, (label_en, label_es, colour) in CATEGORIES.items()
    )
    shades = "".join(
        f'<div style="margin-top:3px;"><span style="display:inline-block;width:14px;height:10px;background:{colour};'
        f'border:1px solid #9a9a96;margin-right:6px;vertical-align:-1px;"></span>{tr(en, es)}</div>'
        for _upper, colour, en, es in OPEN_CLASSES
    )
    return (
        '<div style="position:fixed;bottom:24px;left:12px;z-index:1000;'
        "background:#ffffff;color:#1f1f1e;padding:10px 12px;border-radius:6px;"
        "box-shadow:0 1px 4px rgba(0,0,0,0.3);font:13px/1.3 'Open Sans',Arial,sans-serif;"
        'max-width:300px;">'
        f'<b>{tr("REE transmission nodes, mainland Spain", "Nudos de la red de transporte de REE, España peninsular")}</b>'
        f'<div class="view-province" style="color:#6b6b68;">'
        f'{tr("Counts for the selected province", "Recuento de la provincia seleccionada")}</div>'
        f"{rows}"
        '<div class="view-overview" style="margin-top:8px;">'
        f'<b>{tr("Province shading", "Color de la provincia")}</b>'
        f'<div style="color:#6b6b68;">{tr("Capacity its nodes open to storage requests (shared zones counted once)", "Capacidad que sus nudos abren a solicitudes de almacenamiento (zonas compartidas contadas una vez)")}</div>'
        f"{shades}"
        f'<div style="margin-top:6px;color:#6b6b68;">{tr("Click a province to see its nodes.", "Haz clic en una provincia para ver sus nudos.")}</div>'
        "</div></div>"
    )


def _heatmap_legend_html(meta: dict) -> str:
    stops = ", ".join(matplotlib.colors.to_hex(matplotlib.colormaps["viridis"](v)) for v in (0, 0.25, 0.5, 0.75, 1))
    return (
        '<div style="position:fixed;bottom:24px;right:calc(33.333% + 12px);z-index:1000;'
        "background:#ffffff;color:#1f1f1e;padding:10px 12px;border-radius:6px;"
        "box-shadow:0 1px 4px rgba(0,0,0,0.3);font:13px/1.3 'Open Sans',Arial,sans-serif;"
        'max-width:270px;">'
        "<b>BESS heat map</b>"
        '<div style="color:#6b6b68;">Probability that a battery developer would choose a 500 m pixel, '
        f"learned from {meta['n_bess_sites']} stand-alone battery projects; fitted within "
        f"{meta['domain_km']} km of a 220/400 kV substation (spatial-CV AUC {meta['auc_spatial_cv']:.2f}).</div>"
        f'<div style="margin-top:6px;height:10px;background:linear-gradient(to right,{stops});"></div>'
        '<div style="display:flex;justify-content:space-between;color:#6b6b68;"><span>0</span><span>1</span></div>'
        '<div style="margin-top:4px;"><span style="display:inline-block;width:12px;height:12px;'
        'background:#d91a1a;opacity:.6;margin-right:6px;vertical-align:-1px;"></span>protected / flood / urban</div>'
        '<div><span style="display:inline-block;width:12px;height:12px;background:#999;opacity:.6;'
        'margin-right:6px;vertical-align:-1px;"></span>not modelled</div>'
        "</div>"
    )


def add_heatmap_layers(m: folium.Map) -> dict | None:
    """Add the heat-map layers if build_heatmap.py has produced them; return its metrics."""
    meta_path = HEATMAP_DIR / "overlay_bounds.json"
    if not meta_path.exists():
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    for file, (name, show) in HEATMAP_OVERLAYS.items():
        # a local path is embedded as a data URI
        folium.raster_layers.ImageOverlay(str(HEATMAP_DIR / file), bounds=meta["bounds"], name=name, show=show).add_to(m)

    folium.GeoJson(
        str(HEATMAP_DIR / "transmission_lines.geojson"),
        name="Transmission lines 220/400 kV (OSM)",
        style_function=lambda f: {"color": "#ffffff", "weight": 2 if f["properties"]["voltage_kv"] == 400 else 1,
                                  "opacity": 0.8},
        show=False,
    ).add_to(m)

    projects = folium.FeatureGroup(name="Battery projects (Generalitat)")
    for _, r in pd.read_csv(HEATMAP_DIR / "battery_projects.csv").iterrows():
        folium.CircleMarker([r["lat"], r["lon"]], radius=4, color="#1f1f1e", weight=1, fill=True,
                            fill_color="#f28e2b", fill_opacity=0.95,
                            tooltip=f"{r['name']} | {r['mw']} MW | {r['status']}").add_to(projects)
    projects.add_to(m)

    zones = folium.FeatureGroup(name="Top 20 candidate zones")
    for rank, r in pd.read_csv(HEATMAP_DIR / "candidate_zones_top20.csv").iterrows():
        folium.Marker(
            [r["lat"], r["lon"]],
            icon=folium.DivIcon(html=(
                '<div style="font:bold 12px sans-serif;color:#fff;background:#1f1f1e;border-radius:10px;'
                f'width:20px;height:20px;text-align:center;line-height:20px">{r["rank"]}</div>')),
            tooltip=(f"#{r['rank']} {r['municipality_name']} | p = {r['probability']:.2f} | nearest REE node "
                     f"{r['nearest_ree_node']} | {r['dist_substation_km']:.1f} km to substation"),
        ).add_to(zones)
    zones.add_to(m)
    m.get_root().html.add_child(folium.Element(_heatmap_legend_html(meta)))
    return meta


def build_map() -> Path:
    m = folium.Map(location=[40.2, -3.5], zoom_start=6)
    m.fit_bounds(SPAIN_BOUNDS)

    heatmap = None
    if SHOW_HEATMAP:
        folium.GeoJson(
            str(HEATMAP_BOUNDARY),
            name="Catalunya (heat-map area)",
            style_function=lambda _: {"fillOpacity": 0, "color": "#444444", "weight": 1.5},
        ).add_to(m)
        # heat-map overlays go in first so the node points draw on top of them
        heatmap = add_heatmap_layers(m)
    # provinces (shaded overview, click to drill down) and the nodes of the selected province
    nodes = add_ree_nodes(m)

    folium.LayerControl(collapsed=False).add_to(m)
    root = m.get_root().html
    root.add_child(folium.Element(LANG_CSS))
    root.add_child(folium.Element(DRILL_CSS))
    root.add_child(folium.Element(_nodes_legend_html(nodes)))
    root.add_child(folium.Element(PROVINCE_PANEL))
    root.add_child(folium.Element(LANG_SWITCH))

    if heatmap:
        print(f"heat-map layers added (spatial-CV AUC {heatmap['auc_spatial_cv']:.2f})")
    print(f"{len(nodes)} REE nodes:")
    print(nodes["categoria"].value_counts().sort_index().to_string())

    out_path = DOCS_DIR / "index.html"
    m.save(str(out_path))
    return out_path


def write_redirect(old_name: str, target: str = "index.html") -> Path:
    """Replace an old map page with a redirect, so links to it keep working."""
    out_path = DOCS_DIR / old_name
    out_path.write_text(
        "<!doctype html>\n"
        '<html lang="en">\n<head>\n  <meta charset="utf-8">\n'
        f'  <meta http-equiv="refresh" content="0; url={target}">\n'
        f'  <link rel="canonical" href="{target}">\n'
        "  <title>Data Driven Challenge Project</title>\n</head>\n<body>\n"
        f'  <p>The map has moved to <a href="{target}">{target}</a>.</p>\n'
        "</body>\n</html>\n",
        encoding="utf-8",
    )
    return out_path


def main() -> None:
    DOCS_DIR.mkdir(exist_ok=True)
    print(f"map -> {build_map()}")
    print(f"redirect -> {write_redirect('map_catalunya.html')}")


if __name__ == "__main__":
    main()
