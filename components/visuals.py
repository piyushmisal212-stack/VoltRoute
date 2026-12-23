import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk
import streamlit as st

from core.network import route_geometry
from core.optimisation import OBJECTIVES
from core.resilience import degradation

BLUE = "#6aa9ff"
GREEN = "#35d5a0"
AMBER = "#f5bd64"
RED = "#ff647c"


def layers(graph, result, selected):
    yield "Road network", [d["geometry"] for u, v, d in graph.edges(data=True) if u < v or not graph.has_edge(v, u)], "#47566c", 2
    affected = set().union(*(event.affected for event in result.events))
    blocked = set().union(*(event.blocked for event in result.events))
    yield "Disrupted roads", [graph.edges[p]["geometry"] for p in sorted(affected - blocked)], AMBER, 3
    for route, color, label in ((result.reference, BLUE, "Free-flow baseline"),
                                (selected, GREEN if selected and selected.feasible else AMBER, "Selected route")):
        if route:
            yield label, [route_geometry(graph, leg) for leg in route.legs], color, 6
    yield "Closure in event window", [graph.edges[p]["geometry"] for p in sorted(blocked)], RED, 5


def perspective(graph, cfg, result, selected):
    layer_data = []
    for label, shapes, color, width in layers(graph, result, selected):
        rgb = list(bytes.fromhex(color[1:]))
        layer_data.extend({"path": [[lon, lat] for lat, lon in shape], "color": rgb, "road": label, "width": width}
                          for shape in shapes)
    a, b = (graph.nodes[n]["point"] for n in (cfg.origin, cfg.destination))
    deck = pdk.Deck(layers=[pdk.Layer("PathLayer", layer_data, get_path="path", get_color="color",
                                    get_width="width", width_min_pixels=2, pickable=True)],
                    initial_view_state=pdk.ViewState(latitude=(a[0] + b[0]) / 2, longitude=(a[1] + b[1]) / 2,
                                                     zoom=13 if cfg.area == "Central Pune" else 7.4, pitch=48),
                    map_provider=None, tooltip={"text": "{road}"})
    st.pydeck_chart(deck, height=360)


def route_rows(result, cfg):
    routes = result.ranking + [r for r in result.routes if not r.feasible] + [result.reference]
    rows = []
    for r in routes:
        d, n = r.driven, r.normal
        done = d.accessible
        rows.append({"Route": r.label, "Status": r.failure or ("Feasible" if r.feasible else "Below reserve" if done else "Blocked"),
                     "Distance (km)": d.metres / 1000 if done else None,
                     "Normal (min)": n.seconds / 60, "Scenario (min)": d.seconds / 60 if done else None,
                     "Driving (min)": (d.seconds - r.charging) / 60 if done else None,
                     "Delay (min)": (d.seconds - n.seconds) / 60 if done else None,
                     "Normal (kWh)": n.energy, "Scenario (kWh)": d.energy if done else None,
                     "Traction (kWh)": d.traction if done else None, "Auxiliary (kWh)": d.auxiliary if done else None,
                     "Starting SoC (%)": r.starting * 100,
                     "Arrival SoC (%)": d.arrival * 100 if done else None,
                     "Min SoC (%)": d.minimum * 100 if done else None,
                     "Grid CO₂ (kg)": r.carbon if done else None,
                     "Charger": r.station, "Charging stops": len(r.stops), "Charge (min)": r.charging / 60 if done else None,
                     "Detour (km)": r.detour_km, "Detour energy (kWh)": r.detour_kwh,
                     "Time degradation (%)": degradation(n.seconds, d.seconds) if done else None,
                     "Energy degradation (%)": degradation(n.energy, d.energy) if done else None,
                     "Resilience penalty (%)": r.penalty,
                     "On time": d.seconds / 60 <= cfg.deadline if cfg.deadline is not None and r.feasible else None,
                     "Score": r.score,
                     **dict(zip((f"{x} contribution" for x in OBJECTIVES), r.contributions or [None] * 4))})
    return pd.DataFrame(rows)


def line(leg, x, y, title, key, threshold=None):
    frame = pd.DataFrame(leg.trace, columns=["Seconds", "Distance (km)", "Speed (km/h)", "SoC (%)", "Energy (kWh)"])
    frame["Time (min)"] = frame["Seconds"] / 60
    stride = max(1, len(frame) // 6500)
    subset = frame.iloc[::stride]
    fig = go.Figure(go.Scatter(x=subset[x], y=subset[y], mode="lines", line=dict(color=GREEN)))
    if threshold is not None:
        fig.add_hline(y=threshold, line_dash="dash", line_color=AMBER, annotation_text="Safe reserve")
    fig.update_layout(title=title, xaxis_title=x, yaxis_title=y, height=300,
                      margin=dict(l=16, r=12, t=52, b=42))
    st.plotly_chart(fig, key=key, config={"displaylogo": False, "toImageButtonOptions": {"filename": key}})


def bars(title, labels, values, unit, key, colors=(BLUE, GREEN, AMBER, RED)):
    fig = go.Figure(go.Bar(x=labels, y=values, marker_color=list(colors)[:len(values)],
                          text=[f"{v:.3g}" if v is not None else "" for v in values]))
    fig.update_layout(title=title, yaxis_title=unit, height=300, margin=dict(l=16, r=12, t=52, b=36))
    st.plotly_chart(fig, key=key, config={"displaylogo": False, "toImageButtonOptions": {"filename": key}})
