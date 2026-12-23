from dataclasses import replace
from pathlib import Path

import networkx as nx
import pytest
import requests
from streamlit.testing.v1 import AppTest

from components.planner import accept_pin, blank
from core.energy import Vehicle, evaluate
from core.itinerary import sequential
from core.nationwide import ProviderError, apply_pin, fetch, get_json, point, regional_pins, route_graph
from core.network import Station, edge, osm, route_geometry, route_position
from core.scenarios import Scenario, generate, stochastic
from core.simulation import Configuration, run
from core.traffic import conditions


def provider_payload():
    roads = [
        [[77.21, 28.61], [77.22, 28.61], [77.23, 28.61]],
        [[77.21, 28.61], [77.22, 28.62], [77.23, 28.61]],
    ]
    durations = (220, 330)
    locations = [{"location": roads[0][0]}, {"location": roads[0][-1]}]
    return {"code": "Ok", "waypoints": locations, "routes": [
        {"geometry": {"coordinates": coords}, "distance": 2000 + index * 900, "duration": durations[index],
         "legs": [{"annotation": {"distance": [1000, 1000 + index * 900], "duration": [100, durations[index] - 100]}}]}
        for index, coords in enumerate(roads)
    ]}


def test_pin_backend_sync_and_validation():
    state = blank()
    accept_pin(state, "origin", (28.61, 77.21), 28800)
    accept_pin(state, "destination", (28.61, 77.23), 28800)
    accept_pin(state, "waypoint", (28.62, 77.22), 28800)
    accept_pin(state, "disruption", (28.609, 77.22), 28800)
    accept_pin(state, "charger", (28.61, 77.225), 28800)
    assert state["origin"] == (28.61, 77.21) and state["waypoints"] == [(28.62, 77.22)]
    assert state["events"][0].center == (28.609, 77.22)
    assert state["stations"][0]["longitude"] == 77.225
    for wrong in [(90, 80), (20, 100), (float("nan"), 73)]:
        with pytest.raises(ValueError):
            point(wrong)
    assert apply_pin(state, "explore", (20, 73)) == state


def test_provider_exact_geometry_and_times(monkeypatch):
    payload = provider_payload()

    def fake(url, params, timeout):
        assert "/route/v1/driving/77.210000,28.610000;77.230000,28.610000" in url
        assert params["geometries"] == "geojson" and params["annotations"] == "distance,duration"
        return payload

    monkeypatch.setattr("core.nationwide.get_json", fake)
    graph = route_graph([fetch([(28.61, 77.21), (28.61, 77.23)])])
    for road, route in zip(graph.graph["candidates"], payload["routes"]):
        assert sum(graph.edges[e]["length"] for e in zip(road, road[1:])) == pytest.approx(route["distance"])
        assert sum(graph.edges[e]["time"] for e in zip(road, road[1:])) == pytest.approx(route["duration"])
        assert route_geometry(graph, road) == [(lat, lon) for lon, lat in route["geometry"]["coordinates"]]
        assert evaluate(graph, road, Vehicle(), trace=True).trace[-1][1] == pytest.approx(route["distance"] / 1000)
    assert not nx.has_path(graph, "destination", "origin")
    assert route_position(graph, [graph.graph["candidates"][0]], 1000) == pytest.approx((28.61, 77.22))


def test_simultaneous_events_block_baseline_and_slow_alternate():
    graph = route_graph([provider_payload()])
    normal = Scenario("Normal traffic", (28.61, 77.21))
    config = Configuration("India", "origin", "destination", Vehicle(), normal, departure=0)
    r = run(graph, [], config)
    assert r.reference.driven.accessible
    bridge = Scenario("Bridge closure", (28.610, 77.215), 0, 600, 130, seed=14)
    rain = Scenario("Heavy rainfall", (28.62, 77.22), 0, 600, 450, speed=.5)
    custom = Scenario("Custom event", rain.center, 0, 600, 450, probability=0., speed=.6)
    changed = run(graph, [], replace(config, extra_scenarios=(bridge, rain, custom)))
    assert not changed.reference.driven.accessible and changed.recommended
    edge_pair = next(iter(changed.events[1].affected & changed.events[2].affected))
    assert conditions(changed.events, edge_pair, 0, 50)[0] == pytest.approx(.3)
    assert conditions(changed.events, edge_pair, 601, 50)[0] == 1
    shape = route_geometry(graph, r.reference.legs[0])
    args = (shape, 0, 3, ("Festival", "Accident"), (.5, .9), (100, 400), (.5, 2), 5, 500)
    assert stochastic(*args) == stochastic(*args)


def test_sequential_charging_and_outage():
    graph = nx.DiGraph(source="Fixture")
    for i, node in enumerate("ABCD"):
        graph.add_node(node, point=(18., 73. + i * .01))
    for a, b in zip("ABC", "BCD"):
        edge(graph, a, b, 40, 14000)
    vehicle = Vehicle(battery=3.5, initial=.95)
    stations = [Station("B", "First", 50), Station("C", "Second", 75)]
    plan = sequential(graph, list("ABCD"), vehicle, stations, (), 0, trace=True)
    assert plan
    (actual, _, stops, dwell), _ = plan
    assert [stop.name for stop in stops] == ["First", "Second"]
    assert actual.minimum >= vehicle.reserve
    assert actual.metres == 42000 and dwell > 0
    interruption = generate(graph, Scenario("Charging station outage", (18., 73.01), 0, 50000, 200,
                                             station="First"))
    assert sequential(graph, list("ABCD"), vehicle, stations, interruption, 0) is None


def test_provider_timeout_quota_and_road_snap(monkeypatch):
    def timeout(*args, **kwargs):
        raise requests.Timeout()

    monkeypatch.setattr("core.nationwide.requests.get", timeout)
    with pytest.raises(ProviderError, match="timed out"):
        get_json("https://example.org", {})
    response = type("Response", (), {"status_code": 429})()
    monkeypatch.setattr("core.nationwide.requests.get", lambda *args, **kwargs: response)
    with pytest.raises(ProviderError, match="quota"):
        get_json("https://example.org", {})
    local = osm(allow_network=False)
    assert len(regional_pins(local, [(18.51610, 73.84172), (18.51955, 73.85533)])) == 2
    with pytest.raises(ProviderError, match="outside"):
        regional_pins(local, [(18.51610, 73.84172), (28.61, 77.21)])


def test_nationwide_planner_loads_and_generates_mocked_interstate(monkeypatch):
    monkeypatch.setattr("components.planner.fetch", lambda points: provider_payload())
    ui = AppTest.from_file(Path(__file__).resolve().parents[1] / "app.py", default_timeout=45).run()
    ui.radio[0].set_value("Nationwide Planner").run()
    assert not ui.exception
    next(v for v in ui.selectbox if v.label == "Journey preset").select("Delhi → Jaipur · multi-disruption").run()
    next(b for b in ui.button if b.label == "Load journey pins").click().run()
    next(b for b in ui.button if b.label == "Generate Routes").click().run()
    assert not ui.exception
    assert ui.session_state["bundle"][0].graph["mode"] == "Provider-supplied alternatives"
    next(b for b in ui.button if b.label == "Run Simulation").click().run()
    assert not ui.exception and len(ui.session_state["bundle"][2].extra_scenarios) == 2

