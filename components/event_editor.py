from dataclasses import replace
from datetime import date, datetime, timedelta
from uuid import uuid4

import streamlit as st

from components.lab import clock, seconds
from core.scenarios import CATALOGUE, FLEET_EVENTS, Scenario, stochastic


def add_event(state, location, start=28800, kind="Custom event", radius=650):
    uid = uuid4().hex[:10]
    event = Scenario(kind, location, start, 7200, radius, event_id=uid, name=f"Event {len(state['events']) + 1}")
    state["events"].append(event)
    state["event_selection"] = uid
    state["event_revision"] += 1


def editor(state, journey_date, departure, route_shape, graph):
    st.subheader("Multi-event Scenario Lab")
    mode = st.radio("Scenario generation", ("Manual", "Automatic stochastic", "Compound"), horizontal=True)
    if mode != "Manual":
        with st.expander("Stochastic settings"):
            with st.form("national-auto"):
                n = st.number_input("Number of events", 1, 12, 3 if mode == "Compound" else 2)
                types = st.multiselect("Event categories", CATALOGUE[1:], default=["Accident", "Festival", "Road construction"])
                severity = st.slider("Severity range", .05, 1., (.45, .9))
                radius = st.slider("Radius range (m)", 50, 10000, (300, 1200))
                duration = st.slider("Duration range (hours)", .25, 24., (1., 4.))
                seed = st.number_input("Generation seed", 0, 2147483647, 42)
                offset = st.number_input("Maximum offset from route (m)", 0, 10000, 250)
                if st.form_submit_button("Generate events"):
                    if not route_shape or not types:
                        st.error("Generate a route and choose at least one event category.")
                    else:
                        generated = stochastic(route_shape, departure, n, types, severity, radius, duration, seed, offset)
                        staff = [e for e in state["events"] if not e.event_id.startswith("auto-")] if mode == "Compound" else []
                        state["events"] = staff + list(generated)
                        state["event_revision"] += 1
                        st.rerun()
    a, b = st.columns(2)
    if a.button("Add event at selected origin"):
        if state.get("origin") is None:
            st.warning("Select an origin or use Add Disruption on the map.")
        else:
            add_event(state, state["origin"], departure)
            st.rerun()
    if b.button("Reset Disruptions", disabled=not state["events"]):
        state["events"] = []
        state["event_revision"] += 1
        st.rerun()
    entries = state["events"]
    if entries:
        st.dataframe([{"ID": e.event_id, "Event": e.name, "Type": e.kind, "Enabled": e.enabled,
                       "Start (IST)": datetime.combine(journey_date, datetime.min.time()) + timedelta(seconds=e.start),
                       "Duration (h)": e.duration / 3600, "Radius (m)": e.radius, "Seed": e.seed}
                      for e in entries], hide_index=True)
        keys = [e.event_id for e in entries]
        selected_id = st.selectbox("Edit disruption", keys,
                                   index=keys.index(state["event_selection"]) if state.get("event_selection") in keys else 0,
                                   format_func=lambda key: next(e.name for e in entries if e.event_id == key),
                                   key=f"event-select-{state['event_revision']}")
        index = keys.index(selected_id)
        selected = entries[index]
        with st.form(f"event-{selected_id}-{state['event_revision']}"):
            cols = st.columns(3)
            name = cols[0].text_input("Event name", selected.name)
            kind = cols[1].selectbox("Event type", CATALOGUE, index=CATALOGUE.index(selected.kind))
            enabled = cols[2].checkbox("Enabled", selected.enabled)
            cols = st.columns(3)
            lat = cols[0].number_input("Event latitude", 6., 38., float(selected.center[0]), format="%.6f")
            lon = cols[1].number_input("Event longitude", 67., 98., float(selected.center[1]), format="%.6f")
            radius = cols[2].number_input("Affected radius (m)", 10., 200000., float(selected.radius or 650), step=50.)
            cols = st.columns(3)
            date_at = cols[0].date_input("Start date (IST)", journey_date + timedelta(days=int(selected.start // 86400)))
            time_at = cols[1].time_input("Start time (IST)", clock(selected.start), step=60)
            hours = cols[2].number_input("Duration (hours)", .1, 168., float(selected.duration / 3600 or 2), step=.25)
            cols = st.columns(3)
            seed = cols[0].number_input("Event seed", 0, 2147483647, selected.seed)
            severity = cols[1].slider("Severity", .05, 1., float(selected.severity))
            speed = cols[2].number_input("Speed multiplier (0 = scenario default)", 0., 1., float(selected.speed or 0), step=.05)
            cols = st.columns(3)
            demand = cols[0].number_input("Congestion demand increase (%)", 0., 250.,
                                          30. if selected.demand is None else selected.demand * 100, step=5.)
            override = cols[1].checkbox("Override closure probability", selected.probability is not None)
            probability = cols[2].slider("Closure probability", 0., 1., .3 if selected.probability is None else selected.probability)
            names = {"": "Use event radius"}
            if graph is not None:
                names.update({d.get("edge_id", f"{a} → {b}"): f"{d.get('name') or 'Road'} · {d.get('edge_id', f'{a} → {b}')}"
                              for a, b, d in graph.edges(data=True)})
            segment = st.selectbox("Target road segment (optional)", list(names),
                                   index=list(names).index(selected.segment) if selected.segment in names else 0,
                                   format_func=names.get)
            station = st.text_input("Target charging station name (blank uses radius)", selected.station)
            close_all = st.checkbox("Close all affected edges for manual road closure", selected.close_all)
            save = st.form_submit_button("Save event")
        if save:
            state["events"][index] = replace(selected, name=name.strip() or selected.event_id, kind=kind,
                                             center=(lat, lon), radius=radius, duration=hours * 3600,
                                             start=(date_at - journey_date).days * 86400 + seconds(time_at),
                                             seed=seed, severity=severity, speed=speed or None, demand=demand / 100,
                                             probability=probability if override else None, enabled=enabled, segment=segment,
                                             station=station.strip(), close_all=close_all)
            st.rerun()
        a, b = st.columns(2)
        if a.button("Duplicate selected event"):
            uid = uuid4().hex[:10]
            state["events"].append(replace(selected, event_id=uid, name=selected.name + " copy"))
            state["event_selection"] = uid
            state["event_revision"] += 1
            st.rerun()
        if b.button("Delete selected event"):
            state["events"].pop(index)
            state["event_revision"] += 1
            st.rerun()
    with st.expander("Event model and assumptions"):
        st.write("An active closure overrides all speed modifiers. Overlapping speed factors multiply. "
                 "Automatic events sample the route shape with a seeded lateral offset. "
                 "Charging outages apply during the charge window. Battery and auxiliary events active at dispatch "
                 "change the starting vehicle configuration. A breakdown during the planned trip holds dispatch. "
                 "Event defaults are synthetic engineering assumptions.")

