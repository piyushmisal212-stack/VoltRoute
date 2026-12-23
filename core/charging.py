from dataclasses import dataclass

from .energy import evaluate, safe
from .itinerary import outage
from .routing import paths


@dataclass
class Recovery:
    station: str
    before: object
    after: object
    first: list
    second: list
    charging: float
    target: float

    @property
    def total(self):
        return self.before.seconds + self.charging + self.after.seconds


def recover(graph, origin, destination, vehicle, stations, events, departure, trace=False):
    best = None
    for station in stations:
        if not station.available or station.connector != vehicle.connector or station.power <= 0:
            continue
        for first in paths(graph, origin, station.node, events, departure, 3, diverse=False):
            before = evaluate(graph, first, vehicle, events, departure, trace=trace)
            if not safe(before, vehicle):
                continue
            for target in (.5, .7, .85, 1.):
                if target <= before.arrival + 1e-9:
                    continue
                duration = (target - before.arrival) * vehicle.battery / (vehicle.charge_eff * station.power) * 3600
                arrival = departure + before.seconds + duration
                if outage(events, station, graph, departure + before.seconds, arrival):
                    continue
                for second in paths(graph, station.node, destination, events, arrival, 3, diverse=False):
                    after = evaluate(graph, second, vehicle, events, arrival, target, trace)
                    if safe(after, vehicle):
                        option = Recovery(station.name, before, after, first, second, duration, target)
                        if best is None or option.total < best.total:
                            best = option
    return best
