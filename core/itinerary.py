"""Bounded sequential charging along a verified road route."""
from dataclasses import dataclass

from .energy import Leg, evaluate, safe
from .network import distance


@dataclass(frozen=True)
class Stop:
    name: str
    arrival: float
    departure: float
    seconds: float
    km: float


def station_on_route(station, graph, path):
    if station.node in path:
        return path.index(station.node)
    if graph.graph.get("mode") != "Provider-supplied alternatives" or station.node not in graph:
        return None
    # Identical roadway positions can occur in several disconnected candidate chains.
    station_point = graph.nodes[station.node]["point"]
    index = min(range(len(path)), key=lambda i: distance(station_point, graph.nodes[path[i]]["point"]))
    return index if distance(station_point, graph.nodes[path[index]]["point"]) <= 45 else None


def outage(events, station, graph, start, end):
    return any(e.kind == "Charging station outage" and start < e.end and end > e.start
               and (e.station == station.name if e.station else
                    distance(e.center, graph.nodes[station.node]["point"]) <= e.radius)
               for e in events)


def sequential(graph, path, vehicle, stations, events, departure, trace=False, limit=6):
    options = {}
    for station in stations:
        if station.available and station.power > 0 and station.connector == vehicle.connector:
            i = station_on_route(station, graph, path)
            if i is not None and i < len(path) - 1:
                options.setdefault(i, []).append(station)
    if not options:
        return None

    def expand(index, soc, now, remaining):
        leg = evaluate(graph, path[index:], vehicle, events, now, soc)
        if safe(leg, vehicle):
            return ((len(path) - 1, None, 0.),)
        if not remaining:
            return None
        # Try the farthest safely reachable chargers first, and bound backtracking.
        return choices(index, soc, now, remaining)

    budget = 35

    def choices(index, soc, now, remaining):
        nonlocal budget
        for next_index in sorted((i for i in options if i >= index), reverse=True):
            if budget <= 0:
                return None
            budget -= 1
            before = evaluate(graph, path[index:next_index + 1], vehicle, events, now, soc)
            if not safe(before, vehicle) or before.arrival >= .999999:
                continue
            start = now + before.seconds
            for station in sorted(options[next_index], key=lambda s: -s.power)[:2]:
                seconds = (1 - before.arrival) * vehicle.battery * 3600 / (vehicle.charge_eff * station.power)
                if outage(events, station, graph, start, start + seconds):
                    continue
                rest = expand(next_index, 1., start + seconds, remaining - 1)
                if rest:
                    return ((next_index, station, seconds), *rest)
        return None

    steps = expand(0, vehicle.initial, departure, limit)
    if not steps or not any(station for _, station, _ in steps):
        return None
    return replay(graph, path, vehicle, events, departure, steps, trace), replay(graph, path, vehicle, (), departure, steps)


def replay(graph, path, vehicle, events, departure, steps, trace=False):
    now = metres = energy = traction = aux = charging = 0.
    index, soc = 0, vehicle.initial
    minimum = soc
    pieces, stops, points = [], [], []
    for stop_index, station, _ in steps:
        portion = path[index:stop_index + 1]
        leg = evaluate(graph, portion, vehicle, events, departure + now, soc, trace)
        points.extend((t + now, km + metres / 1000, speed, value, kwh + energy)
                      for t, km, speed, value, kwh in leg.trace)
        pieces.append(portion)
        now += leg.seconds
        metres += leg.metres
        energy += leg.energy
        traction += leg.traction
        aux += leg.auxiliary
        minimum = min(minimum, leg.minimum)
        soc = leg.arrival
        index = stop_index
        if station:
            dwell = max(0, 1 - soc) * vehicle.battery * 3600 / (vehicle.charge_eff * station.power)
            stops.append(Stop(station.name, soc, 1., dwell, metres / 1000))
            now += dwell
            charging += dwell
            soc = 1.
            if trace:
                points.append((now, metres / 1000, 0, 100., energy))
    return Leg(now, metres, energy, soc, minimum, traction, aux, True, points), pieces, stops, charging

