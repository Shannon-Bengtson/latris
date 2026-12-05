"""Monte Carlo on a model type's uncertainty problem: one sampling loop for every type (latris#151).

Each uncertain input is drawn from its range (Latin hypercube by default, seeded), the model is evaluated
for each draw through the type's own ``Problem.evaluate`` (``operations/uncertainty_problem.py``), and
every output is summarised: its point value, mean, median, 5th and 95th percentiles, and how the mean
compares with the point (for skewed inputs the mean is higher: the point estimate is not the expected
value). The inputs are ranked by how strongly they drive the headline output (Spearman rank correlation),
and an input whose range nobody has checked, or that is contested, is flagged.

A type's own Monte Carlo calls :func:`run` with its problem and adds what is its alone (an equation
model's units and valid ranges, a risk model's quantity). The types ported so far: the risk types and
the equation model.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from latris.operations import _sampling as smp
from latris.operations.uncertainty_problem import Problem


def summary(values: list[float], point: float) -> dict[str, Any]:
    """An output's spread over the runs, against its point value."""
    s = sorted(values)
    mean = math.fsum(s) / len(s)
    return {"point": point, "mean": mean, "p5": smp.percentile(s, 5), "p50": smp.percentile(s, 50),
            "p95": smp.percentile(s, 95), "min": s[0], "max": s[-1],
            "mean_over_point": mean / point if point > 0 else None,
            "share_above_point": sum(1 for v in s if v > point) / len(s)}


def check_runs(runs: int, max_runs: int) -> None:
    if not 10 <= runs <= max_runs:
        raise ValueError(f"runs must be between 10 and {max_runs}")


def run(prob: Problem, *, runs: int, seed: int, sampling: str, output: str | None = None,
        skip: tuple[type[Exception], ...] = (), no_ranges: str = "no input has an uncertainty range yet",
        driver_extra: Callable[[str, list[dict[str, float]]], dict[str, Any]] | None = None) -> dict[str, Any]:
    """Sample ``prob``'s ranged inputs ``runs`` times and summarise its outputs.

    ``output`` picks the headline output by the start of its name (default: the problem's primary). A draw
    whose evaluation raises one of ``skip`` is left out and counted (``evaluated``); fewer than half kept
    is refused. ``driver_extra(key, kept draws)`` adds a type's own columns to an input's row.
    """
    if prob.groups:
        raise ValueError("this Monte Carlo samples single values; a set of probabilities isn't ported yet")
    if not prob.keys:
        raise ValueError(no_ranges)
    draws = smp.sample(prob.specs, runs, seed=seed, method=sampling)
    point = prob.evaluate(prob.point_values())
    outputs: dict[str, list[float]] = {n: [] for n in point}
    kept: list[dict[str, float]] = []
    for d in draws:
        try:
            values = prob.evaluate(d)
        except skip:
            continue
        kept.append(d)
        for n in outputs:
            outputs[n].append(values[n])
    if skip and len(kept) < max(10, runs // 2):
        raise ValueError(f"the model could be evaluated for only {len(kept)} of {runs} draws; the ranges reach "
                         "values it can't take")
    primary = prob.primary
    if output:
        exact = [n for n in outputs if n.casefold() == output.casefold()]
        match = exact or [n for n in outputs if n.casefold().startswith(output.casefold())]
        if len(match) != 1:
            raise ValueError(f"no single output matches {output!r}; outputs: {', '.join(outputs)}")
        primary = match[0]
    correlations = {n: {prob.labels[k]: smp.spearman([d[k] for d in kept], v) for k in prob.keys}
                    for n, v in outputs.items()}
    drivers: list[dict[str, Any]] = []
    for k in prob.keys:
        e = prob.specs[k]
        sampler = smp.Sampler(e)
        row: dict[str, Any] = {"input": prob.labels[k], "point": prob.points[k], "distribution": e.distribution,
                               "params": e.params, "reason": e.rationale, "origin": e.origin, "source": e.source_id,
                               "weak": e.checked is None or e.contested,
                               "p5": sampler.quantile(0.05), "p95": sampler.quantile(0.95),
                               "spearman": correlations[primary][prob.labels[k]]}
        if driver_extra:
            row.update(driver_extra(k, kept))
        drivers.append(row)
    drivers.sort(key=lambda r: -abs(r["spearman"] or 0))
    return {"primary": primary, "runs": runs, "seed": seed, "sampling": sampling, "evaluated": len(kept),
            "outputs": [{"output": n, **summary(v, point[n])} for n, v in outputs.items()],
            "drivers": drivers, "correlations": correlations, "fixed": list(prob.fixed)}
