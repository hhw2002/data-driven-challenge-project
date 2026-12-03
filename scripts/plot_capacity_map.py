"""Draw the project map: REE transmission nodes of mainland Spain + the BESS heat map.

Writes docs/index.html, so the published site opens straight on the map, framed
on mainland Spain. docs/map_catalunya.html is kept as a redirect to it so older
links still work. docs/ is the folder GitHub Pages publishes.

REE nodes (data/grid/clean/ree_nudos_peninsula.csv, from scripts/build_ree_nodes.py)
are coloured by a battery developer's strategy category; each category is its own
layer, so the layer control doubles as a filter. Hovering a node shows its largest
physical margin (smallest of REE's short-circuit, static and dynamic criteria), the
capacity REE actually opens to storage requests, the gap and REE's reason for it,
and its connection bays. Clicking shows REE's reason in Spanish.

If scripts/build_heatmap.py has been run, the map also gets the BESS heat-map layers
from data/gis/clean/heatmap/ (Catalunya only): the opportunity probability,
exclusions, the not-modelled area, 220/400 kV lines, battery projects and the top 20
candidate zones. The overlay images are embedded in the HTML, so the published page
needs no extra files.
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
# initial view: mainland Spain, (south, west), (north, east)
SPAIN_BOUNDS = [[35.8, -9.6], [43.9, 3.5]]
HEATMAP_OVERLAYS = {
    "overlay_probability.png": ("BESS heat map (Catalunya): opportunity probability", True),
    "overlay_exclusions.png": ("Heat map: protected / flood / urban", True),
    "overlay_not_modelled.png": ("Heat map: not modelled (> 10 km from a substation)", True),
}

# strategy category -> (map label, colour)
CATEGORIES = {
    "0 open now": ("Open now", "#1a9e77"),
    "1 physical limit": ("Physical limit: no short-term prospect", "#8a8a86"),
    "2 tender reserved": ("Tender reserved: prepare for the tender", "#e6a100"),
    "3 no connection bay": ("No connection bay: negotiate a bay with REE", "#3a6fd8"),
    "4 reason not stated": ("Gap, reason not stated", "#c94f9a"),
}
CRITERIA_LABELS = {"wscr": "short-circuit (WSCR)", "static": "static", "dynamic": "dynamic"}


def _swatch(color: str) -> str:
    return (
        f'<span style="display:inline-block;width:12px;height:12px;border-radius:50%;'
        f'background:{color};border:1px solid #ffffff;box-shadow:0 0 0 1px #9a9a96;'
        f'margin-right:6px;vertical-align:-1px;"></span>'
    )


def _mw(value) -> str:
    return f"{value:,.0f} MW"


def node_tooltip(r: pd.Series) -> str:
    """Hover text: physical margin, administrative capacity, gap and reason, bays."""
    binding = " + ".join(CRITERIA_LABELS[c] for c in r["binding_criteria"].split(" + "))
    ree_note = ("" if r["physical_matches_ree_total"]
                else f'<br><i>REE&#39;s own total margin: {_mw(r["ree_total_margin_mw"])}</i>')
    gap = (f'<b>Gap:</b> {_mw(r["gap_mw"])} · {html.escape(r["gap_reasons"])}' if r["gap_mw"] > 0
           else "<b>Gap:</b> none")
    borrowed = (f'<br><i>Location of {html.escape(r["coordenadas_prestadas_de"])}</i>'
                if isinstance(r["coordenadas_prestadas_de"], str) and r["coordenadas_prestadas_de"] else "")
    return (
        f'<b>{html.escape(r["nudo"])}</b> · {r["tension_kv"]} kV<br>'
        f'{html.escape(str(r["municipio"]))}, {html.escape(r["comunidad_autonoma"])}{borrowed}<br>'
        f'<b>{CATEGORIES[r["categoria"]][0]}</b> · {r["subcategoria"]} {html.escape(r["subcategoria_texto"])}'
        '<hr style="margin:4px 0">'
        f'<b>Largest physical margin:</b> {_mw(r["physical_margin_mw"])} (limited by {binding}){ree_note}<br>'
        f'&nbsp;&nbsp;short-circuit {_mw(r["margin_wscr_mw"])} · static {_mw(r["margin_static_mw"])} · '
        f'dynamic {_mw(r["margin_dynamic_mw"])}<br>'
        f'<b>Open to requests:</b> {_mw(r["admin_rdt_mw"])} on transmission · '
        f'{_mw(r["admin_rdd_mw"])} via distribution<br>'
        f'{gap}<br>'
        f'<b>Connection bays</b> (existing / planned): transmission {r["bays_transmission_existing"]} / '
        f'{r["bays_transmission_planned"]} · distribution {r["bays_distribution_existing"]} / '
        f'{r["bays_distribution_planned"]}' + (" · bay capacity cap reached" if r["position_limit_flag"] else "")
        + '<br><span style="color:#6b6b68;">Battery storage (MPE), REE September 2026</span>'
    )


def add_ree_nodes(m: folium.Map) -> pd.DataFrame:
    nodes = pd.read_csv(NODES_PATH)
    for cat, (label, colour) in CATEGORIES.items():
        sub = nodes[nodes["categoria"] == cat]
        layer = folium.FeatureGroup(name=f"{_swatch(colour)}{label} · {len(sub)}")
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
                popup=folium.Popup(
                    f'<b>{html.escape(r["nudo"])}</b><br>REE reason: '
                    f'{html.escape(r["reason_ree"]) if isinstance(r["reason_ree"], str) else "(none)"}',
                    max_width=320),
            ).add_to(layer)
        layer.add_to(m)
    return nodes


def _nodes_legend_html(nodes: pd.DataFrame) -> str:
    rows = "".join(
        f'<div style="margin-top:4px;">{_swatch(colour)}{label}'
        f'<span style="color:#6b6b68;"> · {int((nodes["categoria"] == cat).sum())}</span></div>'
        for cat, (label, colour) in CATEGORIES.items()
    )
    return (
        '<div style="position:fixed;bottom:24px;left:12px;z-index:1000;'
        "background:#ffffff;color:#1f1f1e;padding:10px 12px;border-radius:6px;"
        "box-shadow:0 1px 4px rgba(0,0,0,0.3);font:13px/1.3 'Open Sans',Arial,sans-serif;"
        'max-width:300px;">'
        "<b>REE transmission nodes, mainland Spain</b>"
        '<div style="color:#6b6b68;">Battery developer\'s situation · number of nodes. '
        "Larger dots are 400 kV. Hover a node for its margins.</div>"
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

    folium.GeoJson(
        str(HEATMAP_BOUNDARY),
        name="Catalunya (heat-map area)",
        style_function=lambda _: {"fillOpacity": 0, "color": "#444444", "weight": 1.5},
    ).add_to(m)

    # heat-map overlays go in first so the node points draw on top of them
    heatmap = add_heatmap_layers(m)
    nodes = add_ree_nodes(m)

    folium.LayerControl(collapsed=False).add_to(m)
    m.get_root().html.add_child(folium.Element(_nodes_legend_html(nodes)))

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
