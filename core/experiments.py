from dataclasses import replace

import numpy as np
import pandas as pd
from scipy import stats

from .resilience import reliability
from .scenarios import TYPES
from .simulation import run

STRATEGIES = ("S1 Static Shortest", "S2 Traffic-Aware", "S3 EV-Aware", "S4 Scenario-Aware")


def experiment(graph, stations, cfg, seeds, progress=None):
    seeds = tuple(seeds)
    rows = []
    for kind in TYPES:
        for seed in seeds:
            scenario = replace(cfg.scenario, kind=kind, radius=0, duration=0, probability=None, seed=seed)
            result = run(graph, stations, replace(cfg, scenario=scenario, extra_scenarios=()))
            for strategy, route in zip(STRATEGIES, (result.reference, result.traffic, result.fastest_ev, result.recommended)):
                accessible = bool(route and route.driven.accessible)
                feasible = bool(route and route.feasible)
                rows.append(dict(scenario=kind, seed=seed, strategy=strategy, accessible=accessible,
                                 feasible=feasible, minutes=route.driven.seconds / 60 if feasible else None,
                                 energy=route.driven.energy if feasible else None,
                                 status="Complete" if feasible else "Below reserve" if accessible else "No accessible plan"))
            if progress:
                progress(len(rows) / (len(TYPES) * len(seeds) * len(STRATEGIES)))
    return pd.DataFrame(rows)


def summaries(frame, deadline):
    results = []
    for (scenario, strategy), group in frame.groupby(["scenario", "strategy"], sort=False):
        values = group["energy"].dropna().astype(float)
        results.append({"Scenario": scenario, "Strategy": strategy, **reliability(group.to_dict("records"), deadline),
                        "Failure (%)": 100 * (1 - group["feasible"].mean()),
                        "Mean energy (kWh)": values.mean(), "Energy SD (kWh)": values.std(ddof=1)})
    return pd.DataFrame(results)


def comparisons(frame):
    tests = []
    rng = np.random.default_rng(2026)
    for kind, group in frame.groupby("scenario", sort=False):
        for metric, threshold in (("minutes", 5), ("energy", 3)):
            pivot = group.pivot(index="seed", columns="strategy", values=metric)
            feasibility = group.pivot(index="seed", columns="strategy", values="feasible")
            for strategy in STRATEGIES[:3]:
                pair = pivot[[strategy, STRATEGIES[3]]].dropna().to_numpy(dtype=float)
                difference = pair[:, 0] - pair[:, 1]
                n = len(difference)
                mean = difference.mean() if n else np.nan
                sd = difference.std(ddof=1) if n > 1 else np.nan
                improvement = 100 * mean / pair[:, 0].mean() if n and pair[:, 0].mean() else np.nan
                p = float(stats.ttest_rel(pair[:, 0], pair[:, 1]).pvalue) if n > 1 and sd > 1e-10 else np.nan
                w = float(stats.wilcoxon(difference).pvalue) if n >= 5 and np.any(difference) else np.nan
                low, high = (np.percentile(rng.choice(difference, (10000, n), replace=True).mean(axis=1), [2.5, 97.5])
                             if n > 1 else (np.nan, np.nan))
                delta = feasibility[STRATEGIES[3]].astype(int) - feasibility[strategy].astype(int)
                wins, losses = int((delta == 1).sum()), int((delta == -1).sum())
                feasible_p = stats.binomtest(wins, wins + losses).pvalue if wins + losses else 1.
                tests.append({"Scenario": kind, "Measure": metric, "S4 compared with": strategy, "Pairs": n,
                              "Improvement (%)": improvement, "Paired t p": p, "Wilcoxon p": w,
                              "Cohen dz": mean / sd if sd > 1e-10 else np.nan,
                              "95% CI low": low, "95% CI high": high,
                              "Feasibility change (pp)": 100 * delta.mean(),
                              "Feasibility p": feasible_p if metric == "minutes" else np.nan,
                              "Practical threshold (%)": threshold,
                              "Test note": "Insufficient pairs" if n < 2 else "Zero variance" if sd <= 1e-10 else "Paired"})
    result = pd.DataFrame(tests)
    for column, label in (("Paired t p", "Holm t p"), ("Wilcoxon p", "Holm Wilcoxon p"),
                          ("Feasibility p", "Holm feasibility p")):
        result[label] = np.nan
        ordered = result[column].dropna().sort_values()
        if len(ordered):
            adjusted = np.minimum(1, np.maximum.accumulate(ordered.to_numpy() * np.arange(len(ordered), 0, -1)))
            result.loc[ordered.index, label] = adjusted
    result["Meets time/energy criterion"] = ((result["Holm t p"] < .05)
                                            & (result["Improvement (%)"] >= result["Practical threshold (%)"]))
    result["Feasibility improvement significant"] = ((result["Holm feasibility p"] < .05)
                                                     & (result["Feasibility change (pp)"] > 0))
    return result
