import os
import time as system_time
from datetime import date, time
from xml.etree.ElementTree import ParseError

import networkx as nx
import pandas as pd
import requests
import streamlit as st

from components.event_editor import add_event, editor
from components.geo_map import map_data, render_map
from components.lab import seconds, vehicle_form
from core.energy import Vehicle
from core.nationwide import INDIA, PRESETS, ProviderError, apply_pin, bypass_point, fetch, point, regional_pins, route_graph, search
from core.network import Station, distance, nearest, offline, osm, route_geometry, snap_stations
from core.osm_import import extract_chargers, load_extract
from core.scenarios import Scenario
from core.settings import APP_DATA, offline_mode
from core.simulation import Configuration

MODES = {"Select Origin": "origin", "Select Destination": "destination", "Add Waypoint": "waypoint",
         "Add Disruption": "disruption", "Add Charging Station": "charger", "Explore Map": "explore"}
PROFILES = {
    "Light commercial EV": Vehicle(),
    "Electric delivery van": Vehicle(mass=1650, battery=60, initial=.80, auxiliary=1.2),
    "Electric cargo vehicle": Vehicle(mass=4200, battery=110, area=4.5, drag=.45, auxiliary=2),
    "Electric truck": Vehicle(mass=11000, battery=300, area=7, drag=.65, auxiliary=4, acceleration=.65),
    "Electric city bus": Vehicle(mass=9800, battery=200, initial=.90, drag=.66, area=7.8, crr=.009, auxiliary=5),
    "Custom electric vehicle": Vehicle(),
}


def blank():
    return {"origin": None, "destination": None, "waypoints": [], "events": [],
            "stations": [], "event_revision": 0, "pin_revision": 0, "responses": [], "search_cache": {}}


def accept_pin(state, action, coordinates, departure):
    p = point(coordinates)
    if action == "disruption":
        add_event(state, p, departure)
    elif action == "charger":
        if len(state["stations"]) >= 20:
            raise ValueError("This planner supports up to twenty user-defined charging stops.")
        state["stations"].append({"name": f"Assumed charger {len(state['stations']) + 1}",
                                  "latitude": p[0], "longitude": p[1], "power_kW": 100., "connector": "CCS2",
                                  "available": True})
    else:
        state.update(apply_pin(state, action, p))
        state["pin_revision"] += 1


def pins_panel(state, departure):
    with st.expander("Search for a city, address or landmark"):
        with st.form("national-search"):
            query = st.text_input("Place or address in India")
            search_button = st.form_submit_button("Search places", disabled=offline_mode())
        if search_button and query.strip():
            normalized = query.casefold().strip()
            try:
                cached = state["search_cache"]
                if normalized not in cached:
                    if system_time.monotonic() - state.get("last_search", -999) < 1:
                        raise ProviderError("Wait a moment before sending another search.")
                    state["last_search"] = system_time.monotonic()
                    cached[normalized] = search(query)
                state["search_results"] = cached[normalized]
                if not state["search_results"]:
                    st.info("No matching place was returned. Try a different address or enter coordinates.")
            except (ProviderError, ValueError, KeyError) as exc:
                st.error(str(exc))
        results = state.get("search_results", [])
        if results:
            index = st.selectbox("Search result", range(len(results)), format_func=lambda i: results[i][0])
            a, b, c = st.columns(3)
            for col, label, action in zip((a, b, c), ("Use as origin", "Use as destination", "Add as waypoint"),
                                          ("origin", "destination", "waypoint")):
                if col.button(label):
                    try:
                        accept_pin(state, action, results[index][1], departure)
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        st.caption("Place search from Photon using OpenStreetMap data.")
    with st.expander("Coordinates and delivery waypoints"):
        with st.form(f"coordinates-{state['pin_revision']}"):
            a, b = st.columns(2)
            def entry(column, label, value):
                return column.text_input(label, "" if value is None else f"{value[0]:.6f}, {value[1]:.6f}",
                                         placeholder="Latitude, longitude")
            origin = entry(a, "Origin coordinates", state["origin"])
            destination = entry(b, "Destination coordinates", state["destination"])
            waypoint = entry(a, "Add a waypoint by coordinates", None)
            if st.form_submit_button("Apply coordinates"):
                try:
                    new_o = point(origin.split(",")) if origin.strip() else None
                    new_d = point(destination.split(",")) if destination.strip() else None
                    new_w = point(waypoint.split(",")) if waypoint.strip() else None
                    if new_w is not None and len(state["waypoints"]) >= 6:
                        raise ValueError("Up to six delivery waypoints are supported.")
                    state["origin"], state["destination"] = new_o, new_d
                    if new_w is not None:
                        state["waypoints"].append(new_w)
                    state["pin_revision"] += 1
                    st.rerun()
                except (ValueError, TypeError):
                    st.error("Use latitude, longitude within India and up to six intermediate waypoints.")
        if state["waypoints"]:
            waypoint_index = st.selectbox("Delivery waypoint", range(len(state["waypoints"])),
                                           format_func=lambda i: f"{i + 1} · {state['waypoints'][i]}")
            a, b, c = st.columns(3)
            if a.button("Remove waypoint"):
                state["waypoints"].pop(waypoint_index)
                st.rerun()
            if b.button("Move up", disabled=waypoint_index == 0):
                state["waypoints"][waypoint_index - 1], state["waypoints"][waypoint_index] = (
                    state["waypoints"][waypoint_index], state["waypoints"][waypoint_index - 1])
                st.rerun()
            if c.button("Move down", disabled=waypoint_index == len(state["waypoints"]) - 1):
                state["waypoints"][waypoint_index + 1], state["waypoints"][waypoint_index] = (
                    state["waypoints"][waypoint_index], state["waypoints"][waypoint_index + 1])
                st.rerun()


def station_editor(state):
    with st.expander("Charging stations"):
        st.caption("Use Add Charging Station on the map or add coordinates below. Power, connector and availability are assumed.")
        cols = ["name", "latitude", "longitude", "power_kW", "connector", "available"]
        data = pd.DataFrame(state["stations"], columns=cols).astype(
            {"name":"str", "latitude":"float64", "longitude":"float64", "power_kW":"float64",
             "connector":"str", "available":"bool"})
        with st.form("national-stations"):
            edited = st.data_editor(data, num_rows="dynamic", hide_index=True, column_config={
                "latitude": st.column_config.NumberColumn(min_value=6., max_value=38., required=True, format="%.6f"),
                "longitude": st.column_config.NumberColumn(min_value=67., max_value=98., required=True, format="%.6f"),
                "power_kW": st.column_config.NumberColumn("Power (kW)", min_value=1., max_value=1000., required=True),
                "connector": st.column_config.SelectboxColumn(options=["CCS2", "Type 2", "CHAdeMO"], required=True),
                "available": st.column_config.CheckboxColumn(default=True)})
            if st.form_submit_button("Save charging stations"):
                if edited.isna().any().any() or len(edited) > 20 or not edited["name"].str.strip().ne("").all():
                    st.error("Complete each station row and limit the list to 20 stations.")
                else:
                    state["stations"] = edited.to_dict("records")
                    st.rerun()


def station_nodes(graph, state, defaults):
    snapped = list(defaults)
    missed = []
    for row in [*state.get("imported_stations", []), *state["stations"]]:
        loc = (row["latitude"], row["longitude"])
        node = nearest(graph, loc)
        if distance(loc, graph.nodes[node]["point"]) > 500:
            missed.append(row["name"])
            continue
        snapped.append(Station(node, row["name"], row["power_kW"], row["connector"], row["available"]))
    return snapped, missed


def preview(state, departure):
    pins = []
    for role, title, color in (("origin", "Origin", "#1880d3"), ("destination", "Destination", "#283747")):
        if state[role]:
            pins.append({"name": title, "point": state[role], "color": color, "role": role})
    pins.extend({"point": p, "name": f"Waypoint {i}", "color": "#e9992a"} for i, p in enumerate(state["waypoints"], 1))
    pins.extend({"point": (s["latitude"], s["longitude"]), "name": s["name"], "color": "#9660f4"} for s in state["stations"])
    mode = st.radio("Map interaction", list(MODES), horizontal=True)
    current = state.get("current_bundle")
    data = map_data(*current, current[-1].recommended) if current and state.get("active_signature") == signature(state) else {
        "lines": [], "events": [], "markers": [], "origin": INDIA, "destination": INDIA, "fit": [],
        "places": [{"name": title, "point": cities[0]} for title, cities in PRESETS.items()], "zoom": 4.6}
    if not current and os.getenv("MINOR_MAP_LOCATION"):
        try:
            lat, lon, zoom = map(float, os.environ["MINOR_MAP_LOCATION"].split(","))
            data.update(origin=point((lat, lon)), zoom=max(3, min(16, zoom)))
        except ValueError:
            pass
    data["markers"] = pins + [marker for marker in data["markers"] if marker["name"] not in {"Origin", "Destination"}]
    if not data["fit"]:
        data["fit"] = [p["point"] for p in pins if "role" in p or p["name"].startswith("Waypoint")]
    data["events"] = [{"point": event.center, "radius": event.radius or 650, "name": event.name}
                      for event in state["events"] if event.enabled]
    data["pinMode"] = MODES[mode]
    data["instructions"] = "Drag the O or D pins, or select a map action and click the desired point."
    selected = render_map(data, "nationwide-map")
    if selected and len(selected) == 3:
        try:
            accept_pin(state, selected[2], selected[:2], departure)
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))
    return data


def signature(state):
    return state["origin"], tuple(state["waypoints"]), state["destination"]


def generate_network(state, source, upload):
    coords = (state["origin"], *state["waypoints"], state["destination"])
    if not coords[0] or not coords[-1]:
        raise ValueError("Choose an origin and a destination before generating routes.")
    if source == "Nationwide · OSRM corridors":
        state["responses"] = [fetch(coords)]
        return route_graph(state["responses"]), [], ("origin", "destination")
    if source == "Regional · OpenStreetMap graph":
        if upload is not None:
            graph = load_extract(upload.name, upload.getvalue())
            graph.graph["area"] = "India · regional extract"
            if upload.name.lower().endswith((".osm", ".xml")):
                known = {item["name"] for item in state["stations"]}
                state["stations"] = (state["stations"] + [s for s in extract_chargers(upload.getvalue())
                                                         if s["name"] not in known])[:20]
            defaults = []
        else:
            graph = osm(allow_network=False)
            fallback, bundled = offline("Central Pune")
            defaults = snap_stations(bundled, fallback, graph)
    else:
        graph, defaults = offline("Central Pune")
    return graph, defaults, regional_pins(graph, coords)


def planner(submit, navigate):
    state = st.session_state.setdefault("national", blank())
    st.caption("Plan an India-wide journey on a regional road graph or a bounded set of online road corridors.")
    main, action = st.columns([3, 1])
    template = main.selectbox("Journey preset", ("Custom journey", *PRESETS, "Delhi → Jaipur · multi-disruption"))
    if action.button("Load journey pins"):
        if template != "Custom journey":
            state["origin"], state["destination"] = PRESETS[template.split(" · ")[0]]
            state["waypoints"] = []
            state["events"] = []
            if "multi-disruption" in template:
                add_event(state, (28.49, 77.05), 28800, "Heavy rainfall", 12000)
                add_event(state, (27.55, 76.20), 31000, "Road construction", 14000)
            state["pin_revision"] += 1
            st.rerun()
    a, b, c, d = st.columns(4)
    if a.button("Swap origin and destination"):
        state["origin"], state["destination"] = state["destination"], state["origin"]
        state["waypoints"].reverse()
        state["pin_revision"] += 1
        st.rerun()
    for col, role in ((b, "origin"), (c, "destination")):
        if col.button(f"Remove {role}", disabled=not state[role]):
            state[role] = None
            state["pin_revision"] += 1
            st.rerun()
    if d.button("Reset entire journey"):
        st.session_state.national = blank()
        st.rerun()
    a, b, c = st.columns(3)
    journey_date = a.date_input("Journey date (IST)", state.get("journey_date", date.today()))
    dispatch = b.time_input("Dispatch time (IST)", state.get("dispatch", time(8)), step=60)
    departure = seconds(dispatch)
    deadline = c.number_input("Delivery limit (hours, 0 = none)", 0., 336., state.get("deadline", 0.), step=.5)
    state.update(journey_date=journey_date, dispatch=dispatch, deadline=deadline)
    pins_panel(state, departure)
    preview(state, departure)
    options = ("Nationwide · OSRM corridors", "Regional · OpenStreetMap graph", "Offline · illustrative Pune graph")
    source = st.selectbox("Routing network", options, index=options.index(state.get("source_preference", options[1 if offline_mode() else 0])))
    state["source_preference"] = source
    upload = st.file_uploader("Optional regional OSM XML, GraphML or JSON", type=["osm", "xml", "graphml", "json"]) if source == options[1] else None
    current = state.get("current_bundle")
    active = current and state.get("active_signature") == signature(state) and state.get("source") == source
    graph = current[0] if active else None
    shape = route_geometry(graph, current[-1].reference.legs[0]) if active else []
    if active:
        st.info(f"{graph.graph.get('mode', 'Full regional graph optimisation' if source == options[1] else 'Illustrative demonstration')} · {graph.graph['source']}")
    station_editor(state)
    editor(state, journey_date, departure, shape, graph)
    names = list(PROFILES)
    default = state.get("profile", os.getenv("MINOR_VEHICLE"))
    profile = st.selectbox("Nationwide vehicle profile", names, index=names.index(default) if default in names else 0)
    with st.expander("Vehicle parameters · illustrative unless specified by the research model"):
        vehicle = vehicle_form(state.get("vehicle", PROFILES[profile]) if default == profile else PROFILES[profile])
    state.update(profile=profile, vehicle=vehicle)
    if "status" in state:
        st.caption(state["status"])
    a, b, c, d = st.columns(4)
    generate = a.button("Generate Routes", type="primary")
    simulate = b.button("Run Simulation")
    restore = c.button("Restore Baseline", disabled=not active)
    if d.button("Compare Alternatives", disabled=not active):
        st.session_state.bundle = current
        st.session_state.revision += 1
        navigate()
        st.rerun()
    side = st.selectbox("Bypass side (relative to travel)", ("Left", "Right"))
    bypass = st.button("Request verified bypass candidate", disabled=not active or source != options[0] or not state["events"])
    if not any((generate, simulate, restore, bypass)):
        return
    try:
        if generate or not active or (upload is not None and (upload.name, upload.size) != state.get("upload_signature")):
            if not (generate or not simulate):
                st.info("Generating a new route snapshot for the changed journey.")
            with st.spinner("Loading road graph or provider routes…"):
                graph, defaults, ids = generate_network(state, source, upload)
        else:
            defaults, ids = state["defaults"], state["ids"]
        if bypass:
            scene = next((e for e in state["events"] if e.enabled and e.kind not in
                          ("High auxiliary load", "Vehicle breakdown", "Battery emergency", "Charging station outage")), None)
            if scene is None:
                raise ValueError("Enable a road disruption before requesting a bypass.")
            pin = bypass_point(shape, scene.center, scene.radius or 650, 1 if side == "Left" else -1)
            via = list(state["waypoints"])
            route_index = lambda p: min(range(len(shape)), key=lambda i: distance(shape[i], p))
            i = route_index(scene.center)
            j = next((j for j, p in enumerate(via) if route_index(p) >= i), len(via))
            via.insert(j, pin)
            if len(state["responses"]) >= 3:
                raise ValueError("Two bypass requests already accompany this snapshot. Generate Routes to start a new snapshot.")
            new = fetch((state["origin"], *via, state["destination"]))
            graph = route_graph([*state["responses"], new])
            state["responses"].append(new)
        stations, missed = station_nodes(graph, state, defaults)
        scenes = tuple(state["events"]) if simulate or bypass else ()
        cfg = Configuration(graph.graph["area"], ids[0], ids[-1], vehicle,
                            Scenario("Normal traffic", state["origin"], start=departure), departure,
                            deadline * 60 if deadline else None, waypoints=tuple(ids[1:-1]),
                            extra_scenarios=scenes, journey_date=journey_date.isoformat())
        if submit(graph, stations, cfg):
            state.update(current_bundle=st.session_state.bundle, active_signature=signature(state),
                         source=source, ids=ids, defaults=defaults,
                         upload_signature=(upload.name, upload.size) if upload else None)
            result = state["current_bundle"][-1]
            message = (f"{len(result.routes)} candidates evaluated · {result.recommended.label} recommended."
                       if result.recommended else "NO SAFE ROUTE AVAILABLE · See Emergency Response or Compare Alternatives.")
            message += f" Applied events: {len(result.events)}."
            if missed:
                message += " Off-network stations omitted: " + ", ".join(missed)
            state["status"] = message
            st.rerun()
    except (ValueError, KeyError, TypeError, OSError, requests.RequestException, nx.NetworkXError, ParseError) as exc:
        st.error(str(exc) if isinstance(exc, ValueError) else "The network or local extract could not be loaded.")


def settings_page():
    st.subheader("Local configuration")
    st.markdown("Set values through your environment or a local `.env` and restart MINOR. Keys stay out of exports and the portable package.")
    st.code(str(APP_DATA / ".env"))
    table = {
        "GOOGLE_MAPS_API_KEY": "Browser key restricted to local HTTP referrers",
        "GOOGLE_ROUTES_API_KEY": "Server-only Routes key", "OSM_TILE_URL": "OSM tile URL",
        "OSRM_BASE_URL": "OSRM profile base URL", "PHOTON_URL": "Photon place-search endpoint",
        "MINOR_MAP_PROVIDER": "Default basemap", "MINOR_VEHICLE": "Default nationwide vehicle",
        "MINOR_MAP_LOCATION": "Startup latitude,longitude,zoom", "MINOR_OFFLINE": "1 disables online planner and map calls",
    }
    st.dataframe([{"Variable": key, "Purpose": description, "State": "Configured" if os.getenv(key) else "Default / unset"}
                  for key, description in table.items()], hide_index=True)

