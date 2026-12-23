from dataclasses import dataclass, replace

import networkx as nx
import requests

from .charging import recover
from .energy import Leg, Vehicle, evaluate, safe
from .itinerary import Stop, sequential
from .network import nearest, offline, osm, snap_stations
from .optimisation import WEIGHTS, rank
from .resilience import degradation
from .routing import baseline, diversified_paths, overlap, paths, through
from .scenarios import MANUAL, Scenario, generate

STAGES = ("Network and fleet setup", "Candidate route generation", "Stochastic disruption generation",
          "Geospatial and traffic evaluation", "EV energy, battery and emissions analysis",
          "Multi-objective route scoring", "Resilience and reliability assessment",
          "Experimental comparison and visualisation")


@dataclass(frozen=True)
class Configuration:
    area: str
    origin: str
    destination: str
    vehicle: Vehicle
    scenario: Scenario
    departure: float = 8 * 3600
    deadline: float | None = None
    priorities: tuple = WEIGHTS
    grid: float = .727
    count: int = 5
    waypoints: tuple = ()
    extra_scenarios: tuple = ()
    journey_date: str = ""


@dataclass
class Route:
    label: str
    legs: list
    normal: Leg
    driven: Leg
    feasible: bool
    penalty: float | None
    carbon: float
    station: str | None = None
    charging: float = 0
    detour_km: float | None = None
    detour_kwh: float | None = None
    contributions: list | None = None
    score: float | None = None
    stops: tuple = ()
    starting: float = 0
    failure: str | None = None


@dataclass
class Result:
    events: tuple
    reference: Route
    routes: list
    ranking: list
    traffic: Route | None
    fastest_ev: Route | None

    @property
    def recommended(self):
        return self.ranking[0] if self.ranking else None


def route_result(path, normal, driven, cfg, label=""):
    time = degradation(normal.seconds, driven.seconds)
    energy = degradation(normal.energy, driven.energy)
    penalty = None if not driven.accessible else ((time or 0) + (energy or 0)) / 2
    carbon = max(0, driven.energy) * cfg.grid / cfg.vehicle.charge_eff
    return Route(label, [path], normal, driven, safe(driven, cfg.vehicle), penalty, carbon,
                 starting=cfg.vehicle.initial)


def charging_result(recovery, graph, cfg, direct):
    a, b = recovery.before, recovery.after
    duration = a.seconds + recovery.charging
    charged = a.trace + ([(duration, a.metres / 1000, 0, recovery.target * 100, a.energy)] if a.trace else [])
    trace = charged + [(t + duration, km + a.metres / 1000, speed, soc, e + a.energy)
                       for t, km, speed, soc, e in b.trace]
    driven = Leg(recovery.total, a.metres + b.metres, a.energy + b.energy, b.arrival,
                 min(a.minimum, b.minimum), a.traction + b.traction, a.auxiliary + b.auxiliary,
                 True, trace)
    # Replay the same two legs with the same target and charge power in free flow.
    power = (recovery.target - a.arrival) * cfg.vehicle.battery / (cfg.vehicle.charge_eff * recovery.charging)
    n1 = evaluate(graph, recovery.first, cfg.vehicle)
    target = max(n1.arrival, recovery.target)
    n2 = evaluate(graph, recovery.second, cfg.vehicle, initial=target)
    nominal_charge = (target - n1.arrival) * cfg.vehicle.battery / (cfg.vehicle.charge_eff * power)
    normal = Leg(n1.seconds + nominal_charge + n2.seconds, n1.metres + n2.metres, n1.energy + n2.energy,
                 n2.arrival, min(n1.minimum, n2.minimum), n1.traction + n2.traction,
                 n1.auxiliary + n2.auxiliary, True)
    route = route_result(recovery.first, normal, driven, cfg, "Charger recovery")
    route.legs = [recovery.first, recovery.second]
    route.station = recovery.station
    route.charging = recovery.charging
    route.stops = (Stop(recovery.station, a.arrival, recovery.target, recovery.charging, a.metres / 1000),)
    route.detour_km = (driven.metres - direct.driven.metres) / 1000 if direct else None
    route.detour_kwh = driven.energy - direct.driven.energy if direct else None
    return route


def run(graph, stations, cfg, trace=False, progress=None):
    def step(index):
        if progress:
            progress(index, STAGES[index])

    step(0)
    if cfg.origin == cfg.destination:
        raise ValueError("Select different origin and destination points.")
    step(1)
    required = (cfg.origin, *cfg.waypoints, cfg.destination)
    frozen = graph.graph.get("candidates")
    if frozen:
        free = baseline(graph, cfg.origin, cfg.destination)
    elif cfg.waypoints:
        free = next(iter(through(graph, required, (), cfg.departure, 1, free=True)), None)
    else:
        free = baseline(graph, cfg.origin, cfg.destination)
    if free is None:
        raise ValueError("The selected endpoints are disconnected on this network.")
    step(2)
    scenes = (cfg.scenario, *cfg.extra_scenarios)
    events = tuple(event for scene in scenes for event in generate(graph, scene))
    for scene in scenes:
        if scene.enabled and scene.start <= cfg.departure < scene.start + (scene.duration or 21600):
            if scene.kind == "Battery emergency":
                cfg = replace(cfg, vehicle=replace(cfg.vehicle, initial=min(cfg.vehicle.initial, max(0, .35 - .18 * scene.severity))))
            elif scene.kind == "High auxiliary load":
                cfg = replace(cfg, vehicle=replace(cfg.vehicle, auxiliary=cfg.vehicle.auxiliary + 4 * scene.severity))
    travel_estimate = sum(graph.edges[p]["time"] for p in zip(free, free[1:]))
    breakdown = any(e.kind == "Vehicle breakdown" and e.start < cfg.departure + travel_estimate and e.end > cfg.departure
                    for e in events)
    step(3)
    if frozen:
        scan = frozen
    elif cfg.waypoints:
        scan = through(graph, required, events, cfg.departure, cfg.count * 3)
    else:
        scan = paths(graph, cfg.origin, cfg.destination, events, cfg.departure, max(cfg.count * 3, 12), diverse=False)
    if not frozen and not cfg.waypoints and graph.graph["source"].startswith("OpenStreetMap"):
        scan.extend(diversified_paths(graph, cfg.origin, cfg.destination, events, cfg.departure, cfg.count))
    step(4)
    evaluated = {}
    for path in [free] + scan:
        if tuple(path) not in evaluated:
            nominal = evaluate(graph, path, cfg.vehicle)
            actual = evaluate(graph, path, cfg.vehicle, events, cfg.departure, trace=trace)
            evaluated[tuple(path)] = route_result(path, nominal, actual, cfg)
    reference = replace(evaluated[tuple(free)], label="Free-flow reference")
    available = sorted((r for r in evaluated.values() if r.driven.accessible), key=lambda r: r.driven.seconds)
    routes = []
    for candidate in available:
        if all(overlap(candidate.legs[0], other.legs[0], graph) <= .70 for other in routes):
            routes.append(replace(candidate, label=f"Route {len(routes) + 1}"))
            if len(routes) >= cfg.count:
                break
    if not any(r.feasible for r in routes) and any(r.feasible for r in available):
        feasible = next(r for r in available if r.feasible)
        routes = [replace(feasible, label="Route 1")]
        for candidate in available:
            if len(routes) >= cfg.count:
                break
            if all(overlap(candidate.legs[0], other.legs[0], graph) <= .70 for other in routes):
                routes.append(replace(candidate, label=f"Route {len(routes) + 1}"))
    fastest_ev = next((r for r in available if r.feasible), None)
    if fastest_ev is None and not breakdown:
        charging_options = []
        if frozen or cfg.waypoints or len(stations) > 1:
            for item in available[:max(cfg.count, 5)]:
                path = item.legs[0]
                plan = sequential(graph, path, cfg.vehicle, stations, events, cfg.departure, trace)
                if plan:
                    (actual, pieces, stops, charging), (normal, *_) = plan
                    route = route_result(path, normal, actual, cfg, f"{item.label or 'Corridor'} · charging")
                    route.legs = pieces
                    route.stops = tuple(stops)
                    route.station = " → ".join(s.name for s in stops)
                    route.charging = charging
                    route.detour_km = 0.
                    route.detour_kwh = actual.energy - item.driven.energy
                    charging_options.append(route)
        recovery = None if frozen or cfg.waypoints else recover(
            graph, cfg.origin, cfg.destination, cfg.vehicle, stations, events, cfg.departure, trace)
        if recovery:
            charging_options.append(charging_result(recovery, graph, cfg, available[0] if available else None))
        if charging_options:
            for i, candidate in enumerate(charging_options, start=1):
                if candidate.label != "Charger recovery":
                    candidate.label = f"Charging plan {i}"
            routes.extend(charging_options)
            fastest_ev = min(charging_options, key=lambda route: route.driven.seconds)
    if frozen:
        routes.extend(replace(item, label=f"Blocked candidate {i}") for i, item in enumerate(evaluated.values(), 1)
                      if not item.driven.accessible and item.legs != reference.legs)
    if breakdown:
        reference.feasible = False
        reference.failure = "Vehicle breakdown"
        for route in routes:
            route.feasible = False
            route.failure = "Vehicle breakdown"
        fastest_ev = None
    step(5)
    ranking = rank(routes, cfg.priorities)
    step(6)
    result = Result(events, reference, routes, ranking, available[0] if available and not breakdown else None, fastest_ev)
    step(7)
    return result


PRESETS = {
    "A · Central Pune EV delivery": "A",
    "B · Festival disruption": "B",
    "C · Intercity bridge closure": "C",
    "D · Battery emergency": "D",
    "E · 12 km engineering example": "E",
}


def preset(code, real=False):
    area = "Dehu–Shirdi corridor" if code == "C" else "Central Pune"
    graph, stations = offline(area)
    vehicle = Vehicle(mass=1650, battery=60, initial=.80, auxiliary=1.20)
    scenario = Scenario("Normal traffic", (18.518, 73.850), start=8 * 3600)
    if code == "B":
        scenario = replace(scenario, kind="Festival", seed=17, radius=550)
    elif code == "C":
        vehicle = Vehicle(mass=9800, battery=200, initial=.90, drag=.66, area=7.8,
                          crr=.009, auxiliary=5.0, acceleration=.7)
        scenario = replace(scenario, kind=MANUAL, center=(19.0185, 74.0075), radius=400)
    elif code == "D":
        vehicle = replace(vehicle, initial=.202)
        scenario = replace(scenario, kind=MANUAL, radius=270)
        stations = [replace(station, available=False) for station in stations]
    origin, destination = "O", "D"
    if real and area == "Central Pune":
        try:
            roads = osm(allow_network=False)
            a, b = (nearest(roads, graph.nodes[node]["point"]) for node in ("O", "D"))
            if nx.has_path(roads, a, b) and a != b:
                stations = snap_stations(stations, graph, roads)
                graph, origin, destination = roads, a, b
                if code == "B":
                    scenario = replace(scenario, seed=10, probability=.23)
                if code == "D":
                    scenario = replace(scenario, center=(18.51545, 73.84445), radius=180)
        except (requests.RequestException, OSError, KeyError, ValueError):
            pass
    return graph, stations, Configuration(area, origin, destination, vehicle, scenario, deadline=300 if code == "C" else 30)


def engineering(aux=True):
    from .network import edge
    import networkx as nx

    graph = nx.DiGraph()
    graph.add_node("a", point=(0., 0.))
    graph.add_node("b", point=(0., .1))
    vehicle = Vehicle(auxiliary=float(aux))
    outputs = []
    for speed, stops in ((40, 6), (20, 36)):
        edge(graph, "a", "b", speed, 12000, stops)
        outputs.append(evaluate(graph, ["a", "b"], vehicle, trace=True))
    return outputs
