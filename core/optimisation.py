import numpy as np

OBJECTIVES = ("Time", "Distance", "Energy", "Resilience")
WEIGHTS = (.4, .1, .3, .2)


def weights(values):
    values = np.asarray(values, dtype=float)
    if values.sum() == 0:
        return np.asarray(WEIGHTS)
    return values / values.sum()


def rank(routes, priorities):
    eligible = [route for route in routes if route.feasible]
    if not eligible:
        return []
    values = np.array([[r.driven.seconds, r.driven.metres, r.driven.energy, r.penalty] for r in eligible])
    span = np.ptp(values, axis=0)
    normal = np.divide(values - values.min(axis=0), span, out=np.zeros_like(values), where=span > 1e-10)
    for route, contributions in zip(eligible, normal * weights(priorities), strict=True):
        route.contributions = list(contributions)
        route.score = float(contributions.sum())
    return sorted(eligible, key=lambda r: (r.score, r.driven.seconds))
