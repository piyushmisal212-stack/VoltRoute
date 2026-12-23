from dataclasses import replace
from datetime import time
from xml.etree.ElementTree import ParseError

import networkx as nx
import requests
import streamlit as st

from core.energy import Vehicle
from components.geo_map import network_map
from core.network import nearest, offline, osm, snap_stations
from core.optimisation import OBJECTIVES, weights
from core.osm_import import load_extract
from core.scenarios import MANUAL, TYPES, Scenario
from core.simulation import Configuration

VEHICLE_FIELDS = (
    ("mass", "Base mass (kg)", 1., 60000., 50.),
    ("payload", "Additional payload (kg)", 0., 40000., 50.),
    ("crr", "Rolling coefficient", 0., .1, .001),
    ("drag", "Drag coefficient", 0., 2., .01),
    ("area", "Frontal area (m²)", .1, 30., .1),
    ("drive_eff", "Drivetrain efficiency", .01, 1., .01),
    ("regen", "Regeneration efficiency", 0., 1., .01),
    ("auxiliary", "Auxiliary power (kW)", 0., 30., .1),
    ("battery", "Usable capacity (kWh)", .1, 1000., 1.),
    ("initial", "Initial SoC (%)", 0., 100., .1),
    ("reserve", "Safe reserve (%)", 0., 100., .1),
    ("charge_eff", "Charging efficiency", .01, 1., .01),
    ("density", "Air density (kg/m³)", .1, 2., .001),
    ("gravity", "Gravity (m/s²)", .1, 20., .01),
    ("acceleration", "Acceleration (m/s²)", .1, 5., .1),
    ("braking", "Braking (m/s²)", .1, 8., .1),
)


def clock(seconds):
    minute = int(seconds / 60) % 1440
    return time(minute // 60, minute % 60)


def seconds(value):
    return value.hour * 3600 + value.minute * 60


def point(columns, label, values, key=None):
    lat = columns[0].number_input(f"{label} latitude", -89.0, 89.0, float(values[0]), format="%.6f",
                                  key=f"{key}-lat" if key else None)
    lon = columns[1].number_input(f"{label} longitude", -180.0, 180.0, float(values[1]), format="%.6f",
                                  key=f"{key}-lon" if key else None)
    return lat, lon


def vehicle_form(current):
    st.caption("Use gross mass with additional payload set to zero, or use curb mass and enter the actual payload.")
    fields = {}
    columns = st.columns(4)
    for i, (name, label, lower, upper, step) in enumerate(VEHICLE_FIELDS):
        unit = 100 if name in {"initial", "reserve"} else 1
        fields[name] = columns[i % 4].number_input(label, lower, upper, float(getattr(current, name) * unit), step,
                                                   format="%.3f" if step < .01 else None) / unit
    connectors = ("CCS2", "Type 2", "CHAdeMO")
    fields["connector"] = st.selectbox("Connector", connectors, index=connectors.index(current.connector))
    return Vehicle(**fields)


def lab(graph, stations, cfg, submit, revision):
    new = st.session_state.get("notice")
    if new:
        st.info(new)
    st.caption("Define the dispatch and apply a synthetic disruption to the road network.")
    offline_graph, _ = offline(cfg.area)
    node_ids = list(offline_graph)
    modes = ("Offline demonstration", "OpenStreetMap")
    mode = st.selectbox("Data provider", modes, key=f"provider-{revision}",
                        index=1 if graph.graph["source"].startswith("OpenStreetMap") else 0)
    imported = st.file_uploader("Local OSM extract (optional)", type=["osm", "xml", "graphml", "json"],
                                key=f"osm-{revision}") if mode == modes[1] else None
    if mode == modes[1]:
        st.caption("Uses the bundled Central Pune extract by default. You can supply OSM XML, WGS84 GraphML, or Overpass JSON with geometry.")
    chosen = None
    if st.toggle("Place disruption on map", key=f"place-{revision}"):
        result = st.session_state.bundle[-1]
        chosen = network_map(graph, stations, cfg, result, result.recommended, f"placement-{revision}", placement=True)
        if chosen:
            st.session_state[f"map-center-{revision}"] = tuple(round(value, 6) for value in chosen)
    picked = st.session_state.get(f"map-center-{revision}")
    profiles = ("Current settings", "Light commercial EV defaults")
    profile = st.selectbox("Vehicle profile", profiles, key=f"profile-{revision}")
    current = cfg.vehicle if profile == profiles[0] else Vehicle()
    with st.form(f"scenario-{revision}-{mode}-{profile}"):
        a, b, c = st.columns(3)
        areas = ("Central Pune", "Dehu–Shirdi corridor")
        area = a.selectbox("Study area", areas, index=areas.index(cfg.area))
        departure = b.time_input("Departure (IST)", clock(cfg.departure), step=60)
        deadline_default = clock(cfg.departure + (cfg.deadline or 60) * 60)
        deadline_at = c.time_input("Delivery deadline (IST)", deadline_default, step=60)
        use_deadline = c.checkbox("Apply deadline", cfg.deadline is not None)
        st.caption("An earlier deadline clock time is treated as the following day. Deadlines measure on-time performance.")
        if mode == modes[0]:
            a, b = st.columns(2)
            nodes = [None] + node_ids
            format_node = lambda node: "Study area default" if node is None else offline_graph.nodes[node]["label"]
            origin = a.selectbox("Origin", nodes, index=nodes.index(cfg.origin) if cfg.origin in node_ids else 1,
                                 format_func=format_node)
            destination = b.selectbox("Destination", nodes, index=nodes.index(cfg.destination) if cfg.destination in node_ids else 2,
                                      format_func=format_node)
            st.caption("Changing the study area resets selected endpoints to the new area's demonstration endpoints.")
        else:
            origin = point(st.columns(2), "Origin", graph.nodes[cfg.origin]["point"])
            destination = point(st.columns(2), "Destination", graph.nodes[cfg.destination]["point"])
        with st.expander("Vehicle parameters"):
            vehicle = vehicle_form(current)
        st.subheader("Disruption")
        a, b, c = st.columns(3)
        kinds = TYPES + (MANUAL,)
        kind = a.selectbox("Event type", kinds, index=kinds.index(cfg.scenario.kind))
        seed = b.number_input("Random seed", 0, 2147483647, cfg.scenario.seed)
        severity = c.slider("Severity", .05, 1., cfg.scenario.severity)
        center = point(st.columns(2), "Event centre", picked or cfg.scenario.center,
                       key=f"event-{revision}-{picked}")
        a, b, c = st.columns(3)
        radius = a.number_input("Radius override (m)", 0., 100000., float(cfg.scenario.radius), step=50.)
        duration = b.number_input("Duration override (h)", 0., 48., cfg.scenario.duration / 3600, step=.25)
        start = c.time_input("Event start (IST)", clock(cfg.scenario.start), step=60)
        next_day = c.checkbox("Start on following day", cfg.scenario.start >= 86400)
        st.caption("Zero radius or duration uses the scenario default. Compound events start 15 minutes apart.")
        close_all = st.checkbox("Manual closure affects every intersecting segment", cfg.scenario.close_all)
        custom = st.checkbox("Override Festival closure probability", cfg.scenario.probability is not None)
        probability = st.slider("Festival closure probability", 0., 1.,
                                .35 if cfg.scenario.probability is None else cfg.scenario.probability)
        with st.expander("Ranking and emissions"):
            columns = st.columns(4)
            priorities = [column.number_input(f"{name} weight", 0., 100., float(value) * 100, step=5.)
                          for column, name, value in zip(columns, OBJECTIVES, cfg.priorities)]
            grid = st.number_input("Grid factor (kg CO₂/kWh)", 0., 5., float(cfg.grid), step=.001, format="%.3f")
            count = st.number_input("Candidate routes", 1, 10, cfg.count)
        clicked = st.form_submit_button("Run scenario", type="primary")
    if not clicked:
        return
    graph_new, station_new = offline(area)
    note = ""
    if mode == modes[1]:
        try:
            if area != "Central Pune":
                raise ValueError("The OSM import covers Central Pune.")
            if imported is not None:
                graph_new = load_extract(imported.name, imported.getvalue())
            elif graph.graph["source"].startswith("OpenStreetMap"):
                graph_new = graph
            else:
                graph_new = osm()
            if not nx.has_path(graph_new, nearest(graph_new, origin), nearest(graph_new, destination)):
                raise ValueError("Network endpoints are disconnected.")
            station_new = snap_stations(station_new, offline_graph, graph_new)
        except (requests.RequestException, ValueError, KeyError, OSError, TypeError, ParseError, nx.NetworkXError):
            graph_new, station_new = offline(area)
            note = "OpenStreetMap is unavailable for these endpoints. The offline demonstration is active."
    if mode == modes[0]:
        origin, destination = ((origin or "O", destination or "D") if area == cfg.area else ("O", "D"))
    else:
        origin, destination = nearest(graph_new, origin), nearest(graph_new, destination)
    if graph_new.graph == graph.graph and imported is None:
        station_new = [station for station in stations if station.node in graph_new]
    if area != cfg.area and center == cfg.scenario.center:
        a, b = [graph_new.nodes[node]["point"] for node in (origin, destination)]
        center = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    deadline = ((seconds(deadline_at) - seconds(departure)) % 86400) / 60 if use_deadline else None
    scenario = Scenario(kind, center, seconds(start) + 86400 * next_day, duration * 3600,
                        radius, severity, probability if custom else None, seed, close_all)
    configuration = Configuration(area, origin, destination, vehicle, scenario, seconds(departure),
                                  deadline, tuple(weights(priorities)), grid, count)
    if submit(graph_new, station_new, configuration):
        st.session_state.notice = note
        st.session_state.revision += 1
        st.rerun()
