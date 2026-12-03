"""Draw the project map: REE transmission nodes of mainland Spain + the BESS heat map.

Writes docs/index.html, so the published site opens straight on the map, framed
on mainland Spain, with the 47 mainland province boundaries as thin black lines
(data/gis/clean/boundary_provincias_peninsula.geojson, IGN). docs/map_catalunya.html is kept as a redirect to it so older
links still work. docs/ is the folder GitHub Pages publishes.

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

The BESS heat-map layers (data/gis/clean/heatmap/, Catalunya only) are hidden for now
(SHOW_HEATMAP = False) until national geographic inputs are chosen; the code to draw
them is kept.
"""
import html
import json
from pathlib import Path

import folium
import matplotlib
import pandas as pd

PROJECT_DIR = Path(__file__).resolve().parent.parent
CLEAN_DIR = PROJECT_DIR / "data" / "grid" / "clean"
GIS_CLEAN_DIR = PROJECT_DIR / "data" / "gis" / "clean"
HEATMAP_DIR = GIS_CLEAN_DIR / "heatmap"
DOCS_DIR = PROJECT_DIR / "docs"
NODES_PATH = CLEAN_DIR / "ree_nudos_peninsula.csv"
HEATMAP_BOUNDARY = GIS_CLEAN_DIR / "boundary_catalunya.geojson"
PROVINCES_PATH = GIS_CLEAN_DIR / "boundary_provincias_peninsula.geojson"
# initial view: mainland Spain, (south, west), (north, east)
SPAIN_BOUNDS = [[35.8, -9.6], [43.9, 3.5]]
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


def add_ree_nodes(m: folium.Map) -> pd.DataFrame:
    nodes = pd.read_csv(NODES_PATH)
    for cat, (label_en, label_es, colour) in CATEGORIES.items():
        sub = nodes[nodes["categoria"] == cat]
        layer = folium.FeatureGroup(name=f"{_swatch(colour)}{tr(label_en, label_es)} · {len(sub)}")
        for _, r in sub.iterrows():
            folium.CircleMarker(
                location=[r["lat"], r["lon"]],
                radius=6 if r["tension_kv"] >= 400 else 4.5,
                color="#ffffff",
                weight=1,
                fill=True,
                fill_color=colour,
                fill_opacity=0.95,
                tooltip=folium.Tooltip(node_tooltip(r), max_width=420),
                popup=folium.Popup(node_popup(r), max_width=320),
            ).add_to(layer)
        layer.add_to(m)
    return nodes


def _nodes_legend_html(nodes: pd.DataFrame) -> str:
    rows = "".join(
        f'<div style="margin-top:4px;">{_swatch(colour)}{tr(label_en, label_es)}'
        f'<span style="color:#6b6b68;"> · {int((nodes["categoria"] == cat).sum())}</span></div>'
        for cat, (label_en, label_es, colour) in CATEGORIES.items()
    )
    return (
        '<div style="position:fixed;bottom:24px;left:12px;z-index:1000;'
        "background:#ffffff;color:#1f1f1e;padding:10px 12px;border-radius:6px;"
        "box-shadow:0 1px 4px rgba(0,0,0,0.3);font:13px/1.3 'Open Sans',Arial,sans-serif;"
        'max-width:300px;">'
        f'<b>{tr("REE transmission nodes, mainland Spain", "Nudos de la red de transporte de REE, España peninsular")}</b>'
        f"{rows}</div>"
    )


def _heatmap_legend_html(meta: dict) -> str:
    stops = ", ".join(matplotlib.colors.to_hex(matplotlib.colormaps["viridis"](v)) for v in (0, 0.25, 0.5, 0.75, 1))
    return (
        '<div style="position:fixed;bottom:24px;right:12px;z-index:1000;'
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
    # province outlines under the nodes; not interactive, so hovering a node is unaffected
    folium.GeoJson(
        str(PROVINCES_PATH),
        name=tr("Province boundaries", "Límites provinciales"),
        style_function=lambda _: {"fillOpacity": 0, "color": "#000000", "weight": 1, "opacity": 0.8},
        interactive=False,
    ).add_to(m)
    nodes = add_ree_nodes(m)

    folium.LayerControl(collapsed=False).add_to(m)
    root = m.get_root().html
    root.add_child(folium.Element(LANG_CSS))
    root.add_child(folium.Element(_nodes_legend_html(nodes)))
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
