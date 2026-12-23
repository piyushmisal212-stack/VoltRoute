from dataclasses import replace
from itertools import combinations
import networkx as nx
import numpy as np
import pytest

from core.charging import recover
from core.emergency import contingency
from core.energy import Vehicle, evaluate, motion, safe
from core.experiments import STRATEGIES, comparisons, experiment, summaries
from core.network import Station, edge, parse_osm, version
from core.optimisation import rank, weights
from core.routing import baseline, overlap, paths
from core.scenarios import MANUAL, TYPES, Scenario, generate
from core.simulation import engineering, preset, run
from core.traffic import closed


def graph_for(roads):
    graph = nx.DiGraph(source="Test fixture")
    for u, v, length in roads:
        for node in (u, v):
            if node not in graph:
                graph.add_node(node, point=(18 + len(graph) * .005, 73.), label=node)
        edge(graph, u, v, 40, length)
    return graph


def test_offline_baseline_and_distinct_loopless_alternatives():
    graph, stations, cfg = preset("A")
    path = baseline(graph, cfg.origin, cfg.destination)
    assert nx.is_path(graph, path)
    assert path == ["O", "A", "B", "C", "D"]
    routes = paths(graph, "O", "D", (), 0)
    assert len(routes) == 5
    assert all(len(set(route)) == len(route) for route in routes)
    assert all(overlap(a, b) <= .70 for a, b in combinations(routes, 2))
    assert version(graph) == version(preset("A")[0])
    assert len(run(graph, stations, cfg).ranking) == 5


@pytest.mark.parametrize("kind", TYPES)
def test_scenario_seed_determinism(kind):
    graph, stations, cfg = preset("B")
    scenario = replace(cfg.scenario, kind=kind)
    assert generate(graph, scenario) == generate(graph, scenario)
    first = run(graph, stations, replace(cfg, scenario=scenario))
    second = run(graph, stations, replace(cfg, scenario=scenario))
    assert first.reference.driven == second.reference.driven
    assert [r.score for r in first.ranking] == [r.score for r in second.ranking]
    if kind == "Congestion":
        assert .7 < first.events[0].multiplier < 1
    if kind == "Accident":
        assert len(first.events[0].blocked) == 1


def test_closure_window_checked_during_traversal():
    graph = graph_for([("O", "D", 2000)])
    center = (18.0025, 73)
    event = generate(graph, Scenario(MANUAL, center, start=60, duration=120, radius=100))
    assert closed(event, ("O", "D"), 0, 180)
    assert not evaluate(graph, ["O", "D"], Vehicle(), event, start=0).accessible
    assert evaluate(graph, ["O", "D"], Vehicle(), event, start=180).accessible
    assert evaluate(graph, ["O", "D"], Vehicle(), event, start=-200).accessible


def test_intercity_bridge_closed_but_alternative_feasible():
    graph, stations, cfg = preset("C")
    result = run(graph, stations, cfg)
    assert result.reference.driven.blocked == ("B", "C")
    assert result.recommended and result.recommended.feasible
    assert all(("B", "C") not in zip(leg, leg[1:]) for leg in result.recommended.legs)


def test_units_auxiliary_and_regeneration():
    graph = graph_for([("O", "D", 10000)])
    electric = Vehicle(auxiliary=1.2)
    with_regen = evaluate(graph, ["O", "D"], electric, trace=True)
    without_regen = evaluate(graph, ["O", "D"], replace(electric, regen=0))
    assert with_regen.auxiliary == pytest.approx(1.2 * with_regen.seconds / 3600)
    assert with_regen.energy == pytest.approx(with_regen.traction + with_regen.auxiliary)
    assert with_regen.energy < without_regen.energy
    assert with_regen.trace[-1][1] == pytest.approx(10)
    assert with_regen.minimum < with_regen.arrival
    normal, disruption = engineering()
    assert disruption.seconds > normal.seconds and disruption.auxiliary > normal.auxiliary


def test_speed_restriction_brakes_at_entry():
    phases, end = motion(500, 5, 15, 5, Vehicle())
    dt, speeds, acceleration = phases[0]
    assert np.all(acceleration < 0)
    assert end == 5
    assert sum(np.dot(dt, speeds) for dt, speeds, _ in phases) == pytest.approx(500)
    assert sum(dt.sum() for dt, _, _ in phases) > 80


def test_capacity_and_intermittent_reserve():
    graph = graph_for([("O", "D", 1800)])
    model = Vehicle(initial=1, regen=1, auxiliary=0, crr=0, drag=0, drive_eff=1)
    leg = evaluate(graph, ["O", "D"], model, trace=True)
    assert max(point[3] for point in leg.trace) <= 100 + 1e-8
    assert leg.arrival == pytest.approx(1)
    assert 0 < leg.minimum < leg.arrival
    assert not safe(leg, replace(model, reserve=(leg.minimum + leg.arrival) / 2))


def test_charging_is_reachable_and_detour_and_time_are_counted():
    graph = graph_for([("O", "D", 30000), ("O", "C", 4000), ("C", "D", 29500), ("O", "U", 22000), ("U", "D", 10000)])
    _, _, cfg = preset("A")
    vehicle = Vehicle(battery=8, initial=.37)
    cfg = replace(cfg, vehicle=vehicle)
    stations = [Station("C", "Reachable", 60), Station("U", "Unreachable", 200)]
    assert recover(graph, "O", "D", vehicle, stations[1:], (), 0) is None
    assert recover(graph, "O", "D", vehicle, [replace(stations[0], connector="Type 2")], (), 0) is None
    result = run(graph, stations, cfg, trace=True)
    chosen = result.recommended
    assert chosen.station == "Reachable" and chosen.driven.minimum >= vehicle.reserve
    assert chosen.charging > 0
    assert chosen.detour_km == pytest.approx(3.5)
    before = evaluate(graph, ["O", "C"], vehicle)
    after_time = evaluate(graph, ["C", "D"], vehicle).seconds
    assert chosen.driven.seconds == pytest.approx(before.seconds + chosen.charging + after_time)
    assert chosen.carbon == pytest.approx(chosen.driven.energy * cfg.grid / vehicle.charge_eff)


def test_weights_and_constant_metrics():
    assert weights([4, 1, 3, 2]).tolist() == [.4, .1, .3, .2]
    assert np.isclose(weights([0] * 4).sum(), 1)
    g, s, cfg = preset("A")
    route = run(g, s, cfg).recommended
    ranked = rank([route, replace(route)], [1, 1, 1, 1])
    assert [r.score for r in ranked] == [0, 0]


def test_emergency_and_experiment_outputs():
    g, s, cfg = preset("D")
    result = run(g, s, cfg)
    assert result.recommended is None
    assert contingency(result)[0] == "NO SAFE ROUTE AVAILABLE"
    g, s, cfg = preset("A")
    frame = experiment(g, s, cfg, range(100, 102))
    assert len(frame) == 40 and set(frame.strategy) == set(STRATEGIES)
    assert frame.groupby(["scenario", "seed"]).size().eq(4).all()
    assert len(summaries(frame, cfg.deadline)) == 20
    assert len(comparisons(frame)) == 30
    assert "feasible" in frame.to_csv(index=False)


def test_osm_parsing_respects_one_way_and_access():
    p = [{"lat": 18.516, "lon": 73.84}, {"lat": 18.519, "lon": 73.85}]
    graph = parse_osm({"elements": [
        {"nodes": [1, 2], "tags": {"highway": "primary", "oneway": "-1", "maxspeed": "40"}, "geometry": p},
        {"nodes": [2, 3], "tags": {"highway": "residential", "access": "private"}, "geometry": p}]})
    assert list(graph.edges) == [("2", "1")]
    assert graph.edges["2", "1"]["speed"] == 40
