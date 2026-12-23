import numpy as np


def degradation(normal, actual):
    return 100 * (actual - normal) / normal if abs(normal) > 1e-10 else None


def reliability(group, deadline=None):
    good = [row for row in group if row["feasible"]]
    times = np.asarray([row["minutes"] for row in good])
    mean = float(times.mean()) if len(times) else None
    sd = float(times.std(ddof=1)) if len(times) > 1 else None
    return {
        "Mean time (min)": mean,
        "SD (min)": sd,
        "CV (%)": 100 * sd / mean if sd is not None and mean else None,
        "P95 (min)": float(np.percentile(times, 95)) if len(times) else None,
        "Accessible (%)": 100 * sum(row["accessible"] for row in group) / len(group),
        "Completion (%)": 100 * len(good) / len(group),
        "On time (%)": 100 * sum(t <= deadline for t in times) / len(group) if deadline is not None else None,
    }
