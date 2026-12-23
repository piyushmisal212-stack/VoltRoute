import math
from dataclasses import dataclass, field

import numpy as np

from .traffic import closed, conditions


@dataclass(frozen=True)
class Vehicle:
    mass: float = 2400
    payload: float = 0
    crr: float = .010
    drag: float = .38
    area: float = 3.2
    drive_eff: float = .90
    regen: float = .60
    auxiliary: float = 1
    battery: float = 35
    initial: float = .90
    reserve: float = .20
    charge_eff: float = .90
    density: float = 1.225
    gravity: float = 9.81
    acceleration: float = 1
    braking: float = 1.2
    connector: str = "CCS2"

    @property
    def loaded_mass(self):
        return self.mass + self.payload


@dataclass
class Leg:
    seconds: float
    metres: float
    energy: float
    arrival: float
    minimum: float
    traction: float
    auxiliary: float
    accessible: bool
    trace: list = field(default_factory=list)
    blocked: tuple | None = None


def motion(length, limit, entry, exit_speed, vehicle):
    """Create distance-exact acceleration, cruise and braking steps."""
    a, b = vehicle.acceleration, vehicle.braking
    phases = []
    if entry > limit:
        speed_after_braking = max(limit, math.sqrt(max(0, entry**2 - 2 * b * length)))
        duration = (entry - speed_after_braking) / b
        length = max(0, length - (entry + speed_after_braking) * duration / 2)
        phases.append((duration, entry, speed_after_braking))
        entry = speed_after_braking
    exit_speed = min(exit_speed, math.sqrt(entry**2 + 2 * a * length))
    exit_speed = max(exit_speed, math.sqrt(max(0, entry**2 - 2 * b * length)))
    peak = math.sqrt((2 * length + entry**2 / a + exit_speed**2 / b) / (1 / a + 1 / b))
    peak = min(peak, max(limit, entry, exit_speed))
    up, down = max(0, (peak - entry) / a), max(0, (peak - exit_speed) / b)
    cruise = max(0, length - (peak + entry) * up / 2 - (peak + exit_speed) * down / 2)
    phases.extend(((up, entry, peak), (cruise / peak, peak, peak), (down, peak, exit_speed)))
    output = []
    for duration, start, end in phases:
        if duration > 1e-9:
            count = math.ceil(duration / 2)
            samples = np.linspace(start, end, count + 1)
            dt = np.full(count, duration / count)
            output.append((dt, (samples[:-1] + samples[1:]) / 2, np.diff(samples) / dt))
    return output, exit_speed


def evaluate(graph, path, vehicle, events=(), start=0, initial=None, trace=False):
    battery = vehicle.battery * (vehicle.initial if initial is None else initial)
    minimum = battery
    elapsed = metres = traction = auxiliary = energy = speed = 0.
    points = [(0., 0., 0., battery / vehicle.battery * 100, 0.)] if trace else []
    pairs = list(zip(path, path[1:]))
    stride = max(1, int(sum(graph.edges[p]["time"] for p in pairs) / 9000)) if trace else 1
    exit_limits = [0.] * len(pairs)
    for index in range(len(pairs) - 2, -1, -1):
        following = graph.edges[pairs[index + 1]]
        stopping_distance = following["length"] / (following["stops"] + 1)
        downstream = 0 if following["stops"] else exit_limits[index + 1]
        exit_limits[index] = min(following["speed"] / 3.6, math.sqrt(downstream**2 + 2 * vehicle.braking * stopping_distance))
    blocked = None
    for index, pair in enumerate(pairs):
        road = graph.edges[pair]
        factor, dwell = conditions(events, pair, start + elapsed, road["time"])
        stops = road["stops"] + int(dwell > 0)
        limit = road["speed"] / 3.6 * factor
        phases = []
        for interval in range(stops + 1):
            finish = 0 if interval < stops else min(exit_limits[index], limit)
            motion_phases, speed = motion(road["length"] / (stops + 1), limit, speed, finish, vehicle)
            phases.extend(motion_phases)
            if interval == 0 and dwell:
                phases.append((np.array([dwell]), np.zeros(1), np.zeros(1)))
        dt, velocities, acceleration = (np.concatenate(items) for items in zip(*phases))
        if not road["accessible"] or closed(events, pair, start + elapsed, start + elapsed + dt.sum()):
            blocked = pair
            break
        forces = (vehicle.crr * vehicle.loaded_mass * vehicle.gravity
                  + .5 * vehicle.density * vehicle.drag * vehicle.area * velocities**2
                  + vehicle.loaded_mass * acceleration)
        wheel = forces * velocities
        mechanical = np.where(wheel > 0, wheel / vehicle.drive_eff, wheel * vehicle.regen) / 1000
        aux_steps = vehicle.auxiliary * dt / 3600
        tr_steps = mechanical * dt / 3600
        raw = battery - np.cumsum(tr_steps + aux_steps)
        history = raw - np.maximum.accumulate(np.maximum(0, raw - vehicle.battery))
        minimum = min(minimum, float(history.min()))
        aux_used = float(aux_steps.sum())
        if trace:
            keep = np.unique(np.r_[np.arange(0, len(dt), stride), history.argmin(), len(dt) - 1])
            points.extend(zip(elapsed + np.cumsum(dt)[keep], (metres + np.cumsum(velocities * dt)[keep]) / 1000,
                              velocities[keep] * 3.6, history[keep] / vehicle.battery * 100,
                              energy + battery - history[keep]))
        elapsed += float(dt.sum())
        metres += road["length"]
        traction += battery - float(history[-1]) - aux_used
        auxiliary += aux_used
        energy += battery - float(history[-1])
        battery = float(history[-1])
    return Leg(elapsed, metres, energy, battery / vehicle.battery, minimum / vehicle.battery,
               traction, auxiliary, blocked is None, points, blocked)


def safe(leg, vehicle):
    return leg.accessible and leg.minimum >= vehicle.reserve - 1e-9
