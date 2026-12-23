import json
import os
from dataclasses import asdict, replace
from datetime import datetime

import pandas as pd
import streamlit as st

from components.lab import lab
from components.geo_map import export_map, network_map, reference_map
from components.planner import planner, settings_page
from components.visuals import bars, line, perspective, route_rows
from core import VERSION
from core.emergency import contingency
from core.experiments import comparisons, experiment, summaries
from core.network import Station, google_reference, route_position, version
from core.optimisation import OBJECTIVES
from core.scenarios import MANUAL, Scenario
from core.settings import load_settings, offline_mode
from core.simulation import PRESETS, STAGES, engineering, preset, run

PAGES = ("Command Center", "Scenario Lab", "Route Intelligence", "EV Energy Analysis",
         "Charging Network", "Emergency Response", "Research and Experiments", "About Project",
         "Nationwide Planner", "Application Settings")

load_settings()
st.set_page_config(page_title="MINOR | EV Dispatch Intelligence", page_icon="⚡", layout="wide")
st.markdown("""
<style>
.block-container {max-width: 1460px; padding-top: 2.45rem; padding-bottom: 3rem;}
[data-testid="stSidebar"] {border-right: 1px solid #29384a;}
[data-testid="stMetric"] {background: #192433; padding: .85rem 1rem; border-radius: .6rem; height: 100%;}
[data-testid="stMetricLabel"] p {font-size: .83rem; color: #becde0;}
[data-testid="stMetricValue"] {font-size: clamp(1.1rem, 2vw, 1.75rem);}
h1 {letter-spacing: -.035em;}
</style>
""", unsafe_allow_html=True)


def submit(graph, stations, cfg, show=True):
    holder = st.empty()
    progress = holder.progress(0, text=STAGES[0]) if show else None
    try:
        result = run(graph, stations, cfg, trace=True, progress=(
            lambda i, title: progress.progress((i + 1) / len(STAGES), text=f"{i + 1}/{len(STAGES)} · {title}")
        ) if progress is not None else None)
    except ValueError as error:
        holder.error(str(error))
        return False
    holder.empty()
    st.session_state.bundle = (graph, stations, cfg, result)
    st.session_state.breakdown = False
    st.session_state.pop("google_reference", None)
    history = st.session_state.get("history", [])
    history.insert(0, {"Run": datetime.now().strftime("%H:%M:%S"), "Study area": cfg.area,
                       "Scenario": cfg.scenario.kind, "Seed": cfg.scenario.seed,
                       "Dispatch plan": result.recommended.label if result.recommended else "Hold dispatch"})
    st.session_state.history = history[:10]
    st.session_state.pop("experiment", None)
    return True


def to_page(page):
    st.session_state.pending_page = page


def launch_presets():
    st.subheader("Demonstration presets")
    for column, (label, code) in zip(st.columns(5), PRESETS.items()):
        if column.button(label, width="stretch"):
            st.session_state.notice = ""
            st.session_state.breakdown = False
            st.session_state.revision += 1
            if code == "E":
                to_page(PAGES[3])
            else:
                submit(*preset(code, real=True))
                to_page(PAGES[5] if code == "D" else PAGES[2])
            st.rerun()


def metrics(result, cfg):
    r = result.recommended
    for column, label, value in zip(st.columns(4),
        ("Candidates", "Recommended", "Journey time", "Estimated energy"),
        (len(result.routes), r.label if r else "Hold dispatch", f"{r.driven.seconds / 60:.1f} min" if r else "—",
         f"{r.driven.energy:.3f} kWh" if r else "—")):
        column.metric(label, value)
    for column, label, value in zip(st.columns(4),
        ("Arrival SoC", "Charge", "Grid CO₂", "Disruption"),
        (f"{r.driven.arrival:.1%}" if r else "—", f"{r.charging / 60:.1f} min" if r and r.station else "None" if r else "—",
         f"{r.carbon:.3f} kg" if r else "—", cfg.scenario.kind)):
        column.metric(label, value)


def exports(graph, stations, cfg, result, frame):
    net_version = version(graph)
    data = {"software_version": VERSION, "network": {"source": graph.graph["source"], "version": net_version},
            "configuration": asdict(cfg), "charging_stations": [asdict(s) for s in stations]}
    recommendation = result.recommended
    report = (f"MINOR {VERSION} | Simulation report\n{cfg.area}\n{graph.graph['source']} | {net_version}\n"
              f"Scenario: {cfg.scenario.kind} | Seed: {cfg.scenario.seed}\n"
              "Synthetic scenario · Grid-attributed operational CO₂\n")
    if recommendation:
        d = recommendation.driven
        report += (f"Recommendation: {recommendation.label}\nJourney: {d.seconds / 60:.2f} min, {d.metres / 1000:.2f} km\n"
                   f"Energy: {d.energy:.3f} kWh | Minimum SoC: {d.minimum:.1%} | Arrival SoC: {d.arrival:.1%}\n"
                   f"Grid CO₂: {recommendation.carbon:.3f} kg | Charger: {recommendation.station or 'None'}\n")
    else:
        report += "NO SAFE ROUTE AVAILABLE\nHold or cancel dispatch.\n"
    report += "\n" + json.dumps(data, indent=2, ensure_ascii=False)
    a, b, c = st.columns(3)
    a.download_button("Configuration JSON", json.dumps(data, indent=2), "minor-config.json", "application/json")
    b.download_button("Routes CSV", frame.to_csv(index=False), "minor-routes.csv", "text/csv")
    c.download_button("Simulation report", report, "minor-report.txt", "text/plain")


def route_intelligence(graph, stations, cfg, result):
    selectable = result.ranking + [r for r in result.routes if not r.feasible] + [result.reference]
    # Epoch isolates selection state when routes change between runs.
    selected_label = st.selectbox("Inspect a route", [r.label for r in selectable],
                                  key=f"inspect-{st.session_state.revision}")
    selected = next(r for r in selectable if r.label == selected_label)
    if result.recommended:
        r = result.recommended
        alternatives = result.ranking[1:]
        if alternatives:
            runner = alternatives[0]
            st.success(f"{r.label} ranks first with score {r.score:.3f} versus {runner.score:.3f} for "
                       f"{runner.label}. Differences are {(r.driven.seconds - runner.driven.seconds) / 60:+.2f} min, "
                       f"{(r.driven.metres - runner.driven.metres) / 1000:+.2f} km, "
                       f"{r.driven.energy - runner.driven.energy:+.3f} kWh and {r.penalty - runner.penalty:+.2f} percentage points of resilience penalty.")
        else:
            st.success(f"{r.label} is the only ranked feasible plan. Minimum SoC is {r.driven.minimum:.1%} "
                       f"against a {cfg.vehicle.reserve:.1%} reserve.")
    else:
        st.error("NO SAFE ROUTE AVAILABLE")
    marker = None
    if len(selected.driven.trace) > 1 and st.toggle("Show trajectory playback"):
        sample = st.slider("Simulated sample", 0, len(selected.driven.trace) - 1, key=f"play-{selected.label}-{st.session_state.revision}")
        stamp, km, speed, soc, energy = selected.driven.trace[sample]
        st.caption(f"{stamp / 60:.1f} min · {km:.2f} km · {speed:.1f} km/h · {soc:.1f}% SoC · {energy:.2f} kWh")
        marker = {"name": f"Simulated vehicle · {soc:.1f}% SoC", "point": route_position(graph, selected.legs, km * 1000),
                  "color": "#8c69f0"}
    network_map(graph, stations, cfg, result, selected, "intelligence-map", marker=marker)
    if st.toggle("Show perspective road network"):
        perspective(graph, cfg, result, selected)
    st.subheader("Candidate comparison")
    if result.events:
        with st.expander("Synthetic event windows"):
            st.dataframe([{"Event": e.kind, "Start (hours from midnight IST)": e.start / 3600,
                           "End (hours from midnight IST)": e.end / 3600, "Radius (m)": e.radius,
                           "Affected directed edges": len(e.affected), "Closed directed edges": len(e.blocked),
                           "Speed factor": e.multiplier} for e in result.events], hide_index=True)
    frame = route_rows(result, cfg)
    st.dataframe(frame.round(4), hide_index=True)
    if selected.stops:
        st.subheader("Charging plan")
        st.dataframe([{"Station": stop.name, "Distance (km)": stop.km, "Arrival SoC (%)": stop.arrival * 100,
                       "Departure SoC (%)": stop.departure * 100, "Charge (min)": stop.seconds / 60}
                      for stop in selected.stops], hide_index=True)
    if selected.driven.blocked:
        u, v = selected.driven.blocked
        st.warning(f"Traversal stops at {graph.nodes[u]['label']} → {graph.nodes[v]['label']}. Charts show the completed portion only.")
    a, b = st.columns(2)
    with a:
        line(selected.driven, "Distance (km)", "SoC (%)", "Battery reserve by distance", "route-soc", cfg.vehicle.reserve * 100)
        line(selected.driven, "Distance (km)", "Energy (kWh)", "Cumulative consumption", "route-energy")
        bars("Travel time", ["Normal", "Scenario"], [selected.normal.seconds / 60,
             selected.driven.seconds / 60 if selected.driven.accessible else None], "min", "route-time")
    with b:
        line(selected.driven, "Time (min)", "Speed (km/h)", "Driving cycle", "route-speed")
        bars("Energy breakdown", ["Net traction", "Auxiliary"], [selected.driven.traction, selected.driven.auxiliary],
             "kWh", "route-breakdown")
        if selected.contributions is not None:
            bars("Weighted score contributions", OBJECTIVES, selected.contributions, "Score", "route-score")
    st.caption("Grid-attributed operational CO₂ uses battery consumption and charging losses. The default 0.727 kg CO₂/kWh is the historical CEA FY 2023–24 factor specified in the project brief.")
    exports(graph, stations, cfg, result, frame)
    if st.toggle("Show PNG-ready road map"):
        export_map(graph, stations, cfg, result, selected)
    with st.expander("Compare with Google Routes"):
        route_key = os.getenv("GOOGLE_ROUTES_API_KEY") or os.getenv("GOOGLE_MAPS_API_KEY")
        if route_key and os.getenv("GOOGLE_MAPS_API_KEY") and not offline_mode():
            if st.button("Fetch Google reference route"):
                a, b = (graph.nodes[n]["point"] for n in (cfg.origin, cfg.destination))
                try:
                    st.session_state.google_reference = google_reference(a, b, route_key, report_errors=True)
                    if not st.session_state.google_reference:
                        st.warning("Google Routes did not return a reference for this journey.")
                except ValueError as error:
                    st.session_state.pop("google_reference", None)
                    st.warning(str(error))
            if st.session_state.get("google_reference"):
                reference_map(st.session_state.google_reference)
        else:
            st.caption("Configure a Google Maps JavaScript key and enable Compute Routes to compare against a separate Google route.")


def energy_page(cfg, result):
    r = result.recommended or result.reference
    st.subheader(r.label)
    a, b = st.columns(2)
    with a:
        line(r.driven, "Distance (km)", "SoC (%)", "State of charge", "energy-soc", cfg.vehicle.reserve * 100)
    with b:
        bars("Net battery energy draw", ["Net traction", "Auxiliary"], [r.driven.traction, r.driven.auxiliary], "kWh", "energy-parts")
    st.subheader("12 km engineering example")
    st.caption("40 km/h and 6 stops versus 20 km/h and 36 stops. Acceleration 1.0 m/s², braking 1.2 m/s², zero dwell. Terrain is flat.")
    auxiliary = st.toggle("Apply 1 kW auxiliary load", value=True)
    normal, disrupted = engineering(auxiliary)
    a, b, c = st.columns(3)
    a.metric("Free-flow battery energy", f"{normal.energy:.3f} kWh")
    b.metric("Disrupted battery energy", f"{disrupted.energy:.3f} kWh",
             f"{(disrupted.energy / normal.energy - 1) * 100:+.1f}%")
    c.metric("Additional auxiliary energy", f"{disrupted.auxiliary - normal.auxiliary:.3f} kWh")
    bars("12 km comparison", ["Free flow", "Disrupted"], [normal.energy, disrupted.energy], "kWh", "engineering")
    st.caption("Historical analytical reference from the brief · 1.63 kWh free flow, 1.77 kWh disrupted, approximately +8.4%.")


def charging_page(graph, stations, cfg, result):
    st.caption("Availability is assumed. Stations are attached to network nodes, and the solver validates both legs against the reserve.")
    network_map(graph, stations, cfg, result, result.recommended, "charging-map")
    nodes = list(graph)
    columns = ["node", "name", "power", "connector", "available"]
    frame = pd.DataFrame([asdict(s) for s in stations], columns=columns).astype(
        {"node": "str", "name": "str", "power": "float64", "connector": "str", "available": "bool"})
    with st.form(f"stations-{st.session_state.revision}"):
        edited = st.data_editor(frame, num_rows="dynamic", hide_index=True, column_config={
            "node": st.column_config.SelectboxColumn("Network node", options=nodes, required=True),
            "name": st.column_config.TextColumn("Station name", required=True),
            "power": st.column_config.NumberColumn("Power (kW)", min_value=1, max_value=500, required=True),
            "connector": st.column_config.SelectboxColumn("Connector", options=["CCS2", "Type 2", "CHAdeMO"], required=True),
            "available": st.column_config.CheckboxColumn("Assumed available", default=True)})
        apply = st.form_submit_button("Apply stations and recalculate")
    if apply:
        if edited.isna().any().any() or any(not str(n).strip() for n in edited["name"]):
            st.error("Complete each station name, node, power, connector and availability field.")
        elif submit(graph, [Station(**row) for row in edited.to_dict("records")], cfg):
            st.session_state.revision += 1
            st.rerun()
    if stations:
        st.dataframe([{"Station": s.name, "Latitude": graph.nodes[s.node]["point"][0],
                       "Longitude": graph.nodes[s.node]["point"][1]} for s in stations], hide_index=True)


def emergency_page(graph, stations, cfg, result):
    options = ("Current scenario", "Road blocked 50 km ahead", "No reachable charging station",
               "Low battery", "Severe festival", "Vehicle breakdown", "All alternative routes blocked",
               "Charging station outage", "Delivery deadline failure")
    st.caption("Contingency exercise. Dispatch, recovery and reassignment actions are simulated.")
    case = st.selectbox("Emergency exercise", options)
    if st.button("Run emergency assessment", type="primary"):
        st.session_state.breakdown = case == options[5]
        if case == options[1]:
            path = result.reference.legs[0]
            remaining, node = 50000, path[0]
            for u, v in zip(path, path[1:]):
                remaining -= graph.edges[u, v]["length"]
                node = v
                if remaining <= 0:
                    break
            obstruction = Scenario(MANUAL, graph.nodes[node]["point"], start=cfg.departure,
                                   duration=43200, radius=220)
            submit(graph, stations, replace(cfg, extra_scenarios=(*cfg.extra_scenarios, obstruction)))
        elif case == options[2]:
            if cfg.journey_date:
                submit(graph, [], replace(cfg, vehicle=replace(cfg.vehicle, initial=cfg.vehicle.reserve)))
            else:
                submit(*preset("D", real=True))
        elif case == options[3]:
            submit(graph, stations, replace(cfg, vehicle=replace(cfg.vehicle, initial=max(0, cfg.vehicle.reserve - .01))))
        elif case == options[4]:
            g, ss, config = preset("B", real=True)
            submit(g, ss, replace(config, scenario=replace(config.scenario, radius=1150, probability=.60)))
        elif case == options[6]:
            event = replace(cfg.scenario, kind=MANUAL, center=graph.nodes[cfg.origin]["point"],
                            radius=160, start=cfg.departure, duration=43200, close_all=True)
            submit(graph, stations, replace(cfg, scenario=event))
        elif case == options[7]:
            submit(graph, [replace(station, available=False) for station in stations], cfg)
        elif case == options[8]:
            submit(graph, stations, replace(cfg, deadline=.1))
        st.session_state.revision += 1
        st.rerun()
    breakdown = st.session_state.breakdown or (not result.recommended and any(e.kind == "Vehicle breakdown" for e in result.events))
    status, actions = contingency(result, breakdown)
    if result.recommended and cfg.deadline is not None and result.recommended.driven.seconds / 60 > cfg.deadline:
        st.warning("The safe journey misses the delivery deadline. Update customer commitments and consider reassignment.")
    (st.error if status.startswith("NO SAFE") else st.success)(status)
    for label, action in zip(("Incident detection", "Vehicle state assessment", "Alternative route feasibility",
                              "Reachable charger assessment", "Assistance resource selection", "Delivery recovery"), actions):
        st.markdown(f"**{label}** · {action}")
    network_map(graph, stations, cfg, result, None if st.session_state.breakdown else result.recommended, "emergency-map")


def research_page(graph, stations, cfg):
    st.caption("Synthetic simulation results. Each scenario and seed is matched across the four routing strategies.")
    a, b = st.columns(2)
    seeds = a.number_input("Matched seeds per scenario", 2, 50, 20)
    start = b.number_input("First seed", 0, 2147483500, 100)
    a, b = st.columns(2)
    full = a.button(f"Run {seeds * 20} evaluations", type="primary")
    quick = b.button("Quick demo · 40 evaluations")
    if full or quick:
        count = seeds if full else 2
        bar = st.progress(0., text="Evaluating matched scenarios")
        frame = experiment(graph, stations, cfg, range(start, start + count), progress=bar.progress)
        bar.empty()
        st.session_state.experiment = frame, summaries(frame, cfg.deadline), comparisons(frame)
    if "experiment" in st.session_state:
        frame, summary, statistics = st.session_state.experiment
        metadata = json.dumps({"software_version": VERSION, "network_source": graph.graph["source"],
                               "network_version": version(graph), "configuration": asdict(cfg),
                               "stations": [asdict(s) for s in stations],
                               "matched_seeds": [int(seed) for seed in frame["seed"].unique()]}, indent=2)
        st.subheader("Reliability and conditional performance")
        st.caption("Completion includes battery feasibility. On-time rate uses all trials. Time and energy use completed routes.")
        st.dataframe(summary.round(3), hide_index=True)
        st.subheader("Paired comparisons with S4")
        st.caption("Holm adjustment is applied within each test family. Bootstrap intervals use 10,000 draws for paired mean differences in the measure's units. Blank tests indicate insufficient pairs, a constant difference, or an inapplicable test.")
        st.dataframe(statistics.round(5), hide_index=True)
        a, b, c, d = st.columns(4)
        a.download_button("Evaluations CSV", frame.to_csv(index=False), "minor-evaluations.csv", "text/csv")
        b.download_button("Reliability CSV", summary.to_csv(index=False), "minor-reliability.csv", "text/csv")
        c.download_button("Paired statistics CSV", statistics.to_csv(index=False), "minor-statistics.csv", "text/csv")
        d.download_button("Experiment JSON", metadata, "minor-experiment.json", "application/json")
    with st.expander("Historical reference results supplied in the brief"):
        st.markdown("""
**Central Pune** · Reference 0.2214 kWh, eco route 0.1941 kWh, saving 12.3%, arrival SoC 79.68%.

**Dehu Phata to Shirdi Airport** · Baseline approximately 153 km, 2 h 39 min, 120.6 kWh, 29.7% arrival SoC.
Disruption alternative approximately 177 km, 3 h 27 min, 127.8 kWh, 26.1% arrival SoC.

**12 km delivery leg** · Free flow approximately 1.63 kWh, disrupted approximately 1.77 kWh, increase approximately 8.4%.
""")


if "bundle" not in st.session_state:
    st.session_state.revision = 0
    st.session_state.breakdown = False
    submit(*preset("A", real=True), show=False)
graph, stations, cfg, result = st.session_state.bundle
if "pending_page" in st.session_state:
    st.session_state.page = st.session_state.pop("pending_page")
with st.sidebar:
    st.title("MINOR")
    st.caption("EV Dispatch Intelligence")
    st.radio("Navigation", PAGES, key="page", label_visibility="collapsed")
    st.divider()
    st.caption(f"{cfg.area}\n\n{graph.graph['source']}\n\nPrototype v{VERSION}")

page = st.session_state.page
st.title(page)
if page == PAGES[0]:
    st.caption(f"{cfg.area}  /  {graph.graph['source']}  /  Synthetic simulation")
    st.button("Launch Scenario Lab", type="primary", on_click=to_page, args=(PAGES[1],))
    st.button("Open Nationwide Planner", on_click=to_page, args=(PAGES[8],))
    metrics(result, cfg)
    if not result.recommended:
        st.error("NO SAFE ROUTE AVAILABLE")
    network_map(graph, stations, cfg, result, result.recommended, "command-map")
    launch_presets()
    st.subheader("Recent simulation runs")
    st.dataframe(st.session_state.history, hide_index=True)
elif page == PAGES[1]:
    launch_presets()
    lab(graph, stations, cfg, submit, st.session_state.revision)
elif page == PAGES[2]:
    route_intelligence(graph, stations, cfg, result)
elif page == PAGES[3]:
    energy_page(cfg, result)
elif page == PAGES[4]:
    charging_page(graph, stations, cfg, result)
elif page == PAGES[5]:
    emergency_page(graph, stations, cfg, result)
elif page == PAGES[6]:
    research_page(graph, stations, cfg)
elif page == PAGES[8]:
    planner(submit, lambda: to_page(PAGES[2]))
elif page == PAGES[9]:
    settings_page()
else:
    st.subheader("MIT Academy of Engineering")
    st.caption("Alandi, Pune · Mechanical Engineering · Academic Year 2026–2027")
    st.markdown("### AI-Driven Scenario Generation and Dynamic Multi-Objective Route Planning for Resilient Transportation and Supply Chain Networks")
    st.markdown("**Project Guide** · Mr. B. R. Patil")
    st.table(pd.DataFrame([("Piyush Misal", 2216), ("Tanmay Mutkule", 2208),
                           ("Harshvardhan Lokhande", 2261), ("Shivendrasinh Thorat", 2243)],
                          columns=["Team member", "Roll number"]))
    st.markdown("MINOR 2.0 uses rule-based stochastic scenarios with reproducible seeds. Traffic, station availability and emergency actions are simulations.")
