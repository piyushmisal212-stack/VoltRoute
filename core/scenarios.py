import math
import random
from dataclasses import dataclass

from .network import distance

TYPES = ("Normal traffic", "Congestion", "Accident", "Festival", "Compound")
MANUAL = "Manual road or bridge closure"
FLEET_EVENTS = ("Charging station outage", "Battery emergency", "Vehicle breakdown", "High auxiliary load")
ENGINEERING = {
    "Road construction": (.55, .20), "Bridge closure": (1., 1.), "Heavy rainfall": (.65, 0.),
    "Flooding": (.45, .65), "Landslide": (1., 1.), "Highway obstruction": (.55, 1.),
    "Public event or road procession": (.40, .35), "Custom event": (.55, .25),
}
CATALOGUE = TYPES + (MANUAL,) + tuple(ENGINEERING) + FLEET_EVENTS


@dataclass(frozen=True)
class Scenario:
    kind: str
    center: tuple
    start: float = 0
    duration: float = 0
    radius: float = 0
    severity: float = 1
    probability: float | None = None
    seed: int = 42
    close_all: bool = False
    event_id: str = ""
    name: str = ""
    enabled: bool = True
    speed: float | None = None
    demand: float | None = None
    segment: str = ""
    station: str = ""


@dataclass(frozen=True)
class Event:
    kind: str
    center: tuple
    radius: float
    start: float
    end: float
    multiplier: float
    dwell: float
    affected: frozenset
    blocked: frozenset
    event_id: str = ""
    name: str = ""
    station: str = ""


def segment_distance(center, a, b):
    scale = math.cos(math.radians(center[0]))
    ay, ax = (a[0] - center[0]) * 111195, (a[1] - center[1]) * 111195 * scale
    dy, dx = (b[0] - a[0]) * 111195, (b[1] - a[1]) * 111195 * scale
    norm = dy * dy + dx * dx
    fraction = min(1, max(0, -(ay * dy + ax * dx) / norm)) if norm else 0
    return math.hypot(ay + fraction * dy, ax + fraction * dx)


def footprint(graph, center, radius):
    lat, lon = center
    margin = radius / (111195 * max(.01, math.cos(math.radians(lat))))
    found = []
    for u, v, data in graph.edges(data=True):
        points = data["geometry"]
        if (max(p[0] for p in points) < lat - margin or min(p[0] for p in points) > lat + margin
                or max(p[1] for p in points) < lon - margin or min(p[1] for p in points) > lon + margin):
            continue
        gap = min(segment_distance(center, a, b) for a, b in zip(points, points[1:]))
        if gap <= radius:
            found.append((gap, u, v))
    return sorted(found)


def generate(graph, scenario):
    if not scenario.enabled or scenario.kind == TYPES[0]:
        return ()
    rng = random.Random(scenario.seed)
    kinds = ("Congestion", "Accident", "Festival") if scenario.kind == "Compound" else (scenario.kind,)
    events = []
    for index, kind in enumerate(kinds):
        start = scenario.start + index * 900
        center = scenario.center
        if index:
            center = (center[0] + rng.uniform(-.003, .003), center[1] + rng.uniform(-.003, .003))
        if kind == "Congestion":
            # BPR: congested/free-flow time = 1 + 0.15(v/c)^4.
            # Compare new and baseline demand at a baseline v/c of 0.9.
            base_ratio = .9
            ratio = base_ratio * (1 + (.30 if scenario.demand is None else scenario.demand) * scenario.severity)
            speed = (1 + .15 * base_ratio**4) / (1 + .15 * ratio**4)
            radius, hours, prob, dwell = 850, rng.uniform(2, 4), 0, 7
        elif kind == "Accident":
            speed = 1 - (1 - rng.uniform(.50, .80)) * scenario.severity
            radius, hours, prob, dwell = 300, rng.uniform(.5, 1.5), 0, 12
        elif kind == "Festival":
            speed = 1 - (1 - rng.uniform(.15, .40)) * scenario.severity
            radius, hours, prob, dwell = rng.uniform(500, 1500), rng.uniform(3, 6), rng.uniform(.20, .50), 18
        elif kind in ENGINEERING:
            factor, prob = ENGINEERING[kind]
            speed = 1 - (1 - factor) * scenario.severity
            radius, hours, dwell = 600, 3, 0
        else:
            radius, hours, speed, prob, dwell = 400, 6, 1, 0, 0
        radius = scenario.radius or radius
        speed = scenario.speed if scenario.speed is not None else speed
        matches = footprint(graph, center, radius)
        if scenario.segment:
            matches = [(0., u, v) for u, v, attrs in graph.edges(data=True)
                       if scenario.segment in {attrs.get("edge_id"), attrs.get("road_id"), f"{u} → {v}"}]
        affected = frozenset((u, v) for _, u, v in matches)
        if kind in FLEET_EVENTS:
            affected = blocked = frozenset()
        elif kind == "Accident":
            blocked = frozenset([matches[0][1:]]) if matches else frozenset()
        elif kind == MANUAL:
            # A manual closure targets the nearest segment in both directions.
            nearest_pair = frozenset(matches[0][1:]) if matches else frozenset()
            blocked = affected if scenario.close_all else frozenset(
                pair for pair in affected if frozenset(pair) == nearest_pair)
        else:
            chance = prob if scenario.probability is None or kind not in (*ENGINEERING, "Festival") else scenario.probability
            physical = sorted({tuple(sorted(pair)) for pair in affected})
            closed = {pair for pair in physical if rng.random() < chance}
            blocked = frozenset(pair for pair in affected if tuple(sorted(pair)) in closed)
        duration = scenario.duration or hours * 3600
        events.append(Event(kind, center, radius, start, start + duration, speed, dwell, affected, blocked,
                            scenario.event_id, scenario.name, scenario.station))
    return tuple(events)


def stochastic(shape, departure, count, types, severity, radius, duration, seed, max_offset):
    """Choose seeded locations along the road shape with bounded lateral offsets."""
    rng = random.Random(seed)
    items = []
    for index in range(count):
        lat, lon = rng.choice(shape)
        angle = rng.uniform(0, math.tau)
        offset = rng.uniform(0, max_offset) / 111195
        center = (lat + offset * math.sin(angle), lon + offset * math.cos(angle) / math.cos(math.radians(lat)))
        items.append(Scenario(rng.choice(types), center, departure + index * 600,
                              rng.uniform(*duration) * 3600, rng.uniform(*radius), rng.uniform(*severity),
                              seed=rng.randrange(2**31), event_id=f"auto-{seed}-{index + 1}", name=f"Generated event {index + 1}"))
    return tuple(items)
