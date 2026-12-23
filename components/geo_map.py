import os
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from core.network import route_geometry
from core.settings import offline_mode

ROOT = Path(__file__).resolve().parent
PROVIDERS = ("OpenStreetMap", "Google Maps", "Google Satellite", "Google Hybrid", "Offline Road Network")
GOOGLE = PROVIDERS[1:4]
COLORS = {"Baseline": "#2979e8", "Recommended": "#10ac71", "Alternatives": "#e49621",
          "Disruption": "#e84756", "Charging detour": "#9660f4"}


@st.cache_resource
def map_component():
    leaflet = (ROOT / "vendor" / "leaflet.js").read_text(encoding="utf-8").split("//# sourceMappingURL=")[0]
    js = ("const L = {}; ((exports, module) => {\n" + leaflet + "\n})(L, {exports:L});\n"
          + (ROOT / "geo_map.js").read_text(encoding="utf-8"))
    css = (ROOT / "vendor" / "leaflet.css").read_text(encoding="utf-8")
    css += (ROOT / "geo_map.css").read_text(encoding="utf-8")
    return st.components.v2.component(
        "minor_road_map", html='<div class="map-tools"></div><div class="road-map" aria-label="Interactive road map"></div>'
        '<div class="map-status" role="status"></div>', css=css, js=js)


def map_data(graph, stations, cfg, result, selected):
    origin = graph.nodes[cfg.origin]["point"]
    destination = graph.nodes[cfg.destination]["point"]
    lines = []

    def add(group, name, shape, weight, color=None):
        lines.append({"group": group, "name": name, "path": shape, "width": weight,
                      "color": color or COLORS[group]})

    for u, v, edge in (() if graph.graph.get("candidates") else graph.edges(data=True)):
        if v < u and graph.has_edge(v, u) and graph.edges[v, u]["geometry"][::-1] == edge["geometry"]:
            continue
        add("Network", edge.get("name") or "Road", edge["geometry"], 2, "#7d93ad")
    # Draw alternatives first so baseline and recommended remain legible where roads overlap.
    for route in result.routes:
        if route is result.recommended:
            continue
        for leg in route.legs:
            add("Charging detour" if route.stops else "Alternatives", route.label, route_geometry(graph, leg),
                7 if route is selected else 4)
    for leg in result.reference.legs:
        add("Baseline", "Free-flow baseline", route_geometry(graph, leg), 7 if selected is result.reference else 5)
    if result.recommended:
        for leg in result.recommended.legs:
            add("Charging detour" if result.recommended.stops else "Recommended",
                result.recommended.label, route_geometry(graph, leg), 5)
    closed = sorted(set().union(*(event.blocked for event in result.events)))
    for pair in closed:
        edge = graph.edges[pair]
        add("Disruption", edge.get("name") or "Closed road segment", edge["geometry"], 5)

    stations = [{"name": s.name + (" · assumed available" if s.available else " · unavailable"),
                 "point": graph.nodes[s.node]["point"], "color": "#906fe4" if s.available else "#8995a1"}
                for s in stations]
    markers = [{"name": "Origin", "point": origin, "color": "#1686de"},
               {"name": "Destination", "point": destination, "color": "#172d42"}, *stations]
    return {"lines": lines, "events": [{"point": e.center, "radius": e.radius, "name": e.kind} for e in result.events],
            "markers": markers, "origin": origin, "destination": destination,
            "fit": [p for leg in (selected or result.recommended or result.reference).legs for p in route_geometry(graph, leg)],
            "places": [{"name": name, "point": point} for name, point in searchable(graph, cfg.area)]}


def searchable(graph, area):
    if area == "Central Pune":
        yield "Goodluck Chowk · Deccan Gymkhana", (18.51610, 73.84172)
        yield "Shaniwar Wada · Shivaji Road", (18.51955, 73.85533)
    seen = set()
    for _, data in graph.nodes(data=True):
        name = data["label"]
        if not name.startswith(("OSM node ", "Corridor ")) and name not in seen:
            seen.add(name)
            yield name, data["point"]


def network_map(graph, stations, cfg, result, selected, key, placement=False, marker=None):
    real = "OpenStreetMap" in graph.graph["source"]
    caption = "Road network © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright) · ODbL" if real else "Illustrative road network · routes are simulated on demo geometry"
    st.caption(f"{caption}  /  Synthetic traffic and disruptions")
    data = map_data(graph, stations, cfg, result, selected)
    if marker:
        data["markers"].append(marker)
    return render_map(data, key, placement, real)


def render_map(data, key, placement=False, real=True):
    preferred = os.getenv("MINOR_MAP_PROVIDER") or (PROVIDERS[0] if real else PROVIDERS[-1])
    provider = st.selectbox("Map provider", PROVIDERS, index=PROVIDERS.index(preferred) if preferred in PROVIDERS else 0,
                            key=f"{key}-provider", disabled=offline_mode())
    if offline_mode():
        provider = PROVIDERS[-1]
    google_key = os.getenv("GOOGLE_MAPS_API_KEY")
    if provider in GOOGLE and not google_key:
        st.info("Google Maps credentials are unavailable. Showing the OpenStreetMap interface.")
        provider = PROVIDERS[0]
    data.update(provider=provider, googleKey=google_key if provider in GOOGLE else None, placement=placement,
                tileUrl=os.getenv("OSM_TILE_URL") or "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
    response = map_component()(data=data, key=key, on_point_change=lambda: None)
    return response.get("point")


def reference_map(reference):
    key = os.getenv("GOOGLE_MAPS_API_KEY")
    if not key:
        return
    st.subheader("Google Maps reference")
    st.caption("Separate static Google Routes estimate")
    map_component()(key="google-reference-map", data={
        "provider": "Google Maps", "googleKey": key, "reference": reference,
        "fit": reference["geometry"], "origin": reference["geometry"][0], "destination": reference["geometry"][-1],
        "markers": [], "events": [], "places": [], "lines": [], "placement": False})


def export_map(graph, stations, cfg, result, selected):
    """Plot the same road geometries in Plotly for its built-in PNG export."""
    scene = map_data(graph, stations, cfg, result, selected)
    fig = go.Figure()
    for group in ("Network", "Alternatives", "Baseline", "Recommended", "Charging detour", "Disruption"):
        lines = [line for line in scene["lines"] if line["group"] == group]
        if not lines:
            continue
        x, y = [], []
        for line in lines:
            x.extend([p[1] for p in line["path"]] + [None])
            y.extend([p[0] for p in line["path"]] + [None])
        fig.add_scatter(x=x, y=y, name=group, mode="lines",
                        line={"color": lines[0]["color"], "width": 1 if group == "Network" else 4})
    for marker in scene["markers"]:
        lat, lon = marker["point"]
        fig.add_scatter(x=[lon], y=[lat], name=marker["name"], mode="markers",
                        marker={"color": marker["color"], "size": 9}, showlegend=False)
    fig.update_layout(height=450, title="MINOR road network", margin=dict(l=8, r=8, t=55, b=25),
                      xaxis={"visible": False}, yaxis={"visible": False, "scaleanchor": "x"})
    st.plotly_chart(fig, key="network-snapshot", config={"displaylogo": False,
                    "toImageButtonOptions": {"filename": "minor-route-map"}})

