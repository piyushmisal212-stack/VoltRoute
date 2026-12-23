import math


def intersects(event, start, end):
    return start < event.end and end > event.start


def closed(events, pair, start, end):
    return any(pair in event.blocked and intersects(event, start, end) for event in events)


def conditions(events, pair, start, nominal_seconds):
    """Blend speed and dwell across event windows over an estimated traversal."""
    relevant = [e for e in events if pair in e.affected]
    if not relevant:
        return 1, 0
    now = start
    remaining = nominal_seconds
    dwell = 0
    for boundary in sorted({time for e in relevant for time in (e.start, e.end) if time > start} | {math.inf}):
        active = [e for e in relevant if e.start <= now < e.end]
        speed = math.prod(e.multiplier for e in active)
        elapsed = min(boundary - now, remaining / speed)
        progressed = elapsed * speed
        remaining -= progressed
        dwell += max((e.dwell for e in active), default=0) * progressed / nominal_seconds
        now += elapsed
        if remaining < 1e-8:
            break
    return nominal_seconds / (now - start), dwell
