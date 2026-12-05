"""Monte Carlo on a model type's uncertainty problem: one sampling loop for every type (latris#151).

Each uncertain input is drawn from its range (Latin hypercube by default, seeded), the model is evaluated
for each draw through the type's own ``Problem.evaluate`` (``operations/uncertainty_problem.py``), and
every output is summarised: its point value, mean, median, 5th and 95th percentiles, and how the mean
compares with the point (for skewed inputs the mean is higher: the point estimate is not the expected
value). The inputs are ranked by how strongly they drive the headline output (Spearman rank correlation),
and an input whose range nobody has checked, or that is contested, is flagged.

Three steps, each usable alone: :func:`draw` (correlated where the problem says; a set of probabilities
as a Dirichlet draw), :func:`evaluate`, and :func:`run`, which summarises. A type's own Monte Carlo calls
:func:`run` with its problem and adds what is its alone (an equation model's units and valid ranges, a
risk model's quantity); a decision's probabilistic sensitivity analysis (``operations/psa.py``: EVPI,
EVPPI, the CEAC), a Bayesian network's (P(target) under draws of its tables, by scenario, and paired
across options in ``bn_compare``) and system dynamics' (each variable's series as bands over time, and
options compared on the same draws) draw and evaluate here and summarise their own way. Every type's
Monte Carlo now samples here; ``tests/operations/test_monte_carlo.py`` holds each to the results its own
loop gave before (latris#151).
"""

from __future__ import annotations

import math
import random
import time
from collections.abc import Callable
from typing import Any

from latris.operations import _sampling as smp
from latris.operations.uncertainty_problem import Problem
from latris.schema.attributes import ParameterUncertainty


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


def draw(prob: Problem, runs: int, *, seed: int, sampling: str) -> list[dict[str, Any]]:
    """``runs`` joint draws of ``prob``'s inputs: a value for each single-valued input (Latin hypercube or
    random, rank-correlated where ``prob.correlations`` says), and for each set of probabilities one
    Dirichlet draw per part (``[[p, ...], ...]``)."""
    single = {k: e for k, e in prob.specs.items() if k not in prob.groups}
    corr = {p: r for p, r in prob.correlations.items() if p[0] in single and p[1] in single}
    base = (smp.sample(single, runs, seed=seed, method=sampling, correlations=corr or None) if single
            else [{} for _ in range(runs)])
    if not prob.groups:
        return list(base)
    rng = random.Random(seed + prob.set_stream)
    out: list[dict[str, Any]] = []
    for sampled in base:
        d: dict[str, Any] = dict(sampled)
        for k in sorted(prob.groups):
            still = prob.point_parts.get(k, set())
            d[k] = [[a / sum(alpha) for a in alpha] if i in still else smp.dirichlet_alpha(rng, alpha)
                    for i, alpha in enumerate(prob.groups[k])]
        out.append(d)
    return out


def evaluate(prob: Problem, draws: list[dict[str, Any]], *, skip: tuple[type[Exception], ...] = (),
             max_seconds: float | None = None, too_slow: str = "use fewer runs", failures: list[str] | None = None
             ) -> tuple[list[dict[str, Any]], dict[str, list[Any]]]:
    """Each draw through the model: the draws kept (one raising an exception in ``skip`` is left out, and
    its message added to ``failures``) and each output's values over them (a number, or a series for a
    model that runs over time), in the order of the outputs at the first draw.

    With ``max_seconds``, the first draw's time says how long all would take, and more than that is
    refused (``too_slow`` says what to do instead)."""
    outputs: dict[str, list[Any]] = {}
    kept: list[dict[str, Any]] = []
    started = time.perf_counter()
    for i, d in enumerate(draws):
        if i == 1 and max_seconds is not None:
            estimate = (time.perf_counter() - started) * len(draws)
            if estimate > max_seconds:
                raise ValueError(f"{len(draws)} draws would take about {estimate:.0f} s (limit {max_seconds:g} s); "
                                 + too_slow)
        try:
            values = prob.evaluate(d)
        except skip as exc:
            if failures is not None:
                failures.append(str(exc))
            continue
        kept.append(d)
        for n, v in values.items():
            outputs.setdefault(n, []).append(v)
    return kept, outputs


def driver_row(label: str, e: ParameterUncertainty, point: float | None, column: list[float],
               target: list[float]) -> dict[str, Any]:
    """One input's row of a driver table: its range (5th–95th percentile; a set of probabilities' from its
    draws), where the range came from, and its rank correlation with the result across the draws."""
    if e.distribution == "dirichlet":
        lo, hi = smp.percentile(sorted(column), 5), smp.percentile(sorted(column), 95)
    else:
        sampler = smp.Sampler(e)
        lo, hi = sampler.quantile(0.05), sampler.quantile(0.95)
    return {"input": label, "point": point, "distribution": e.distribution, "params": dict(e.params),
            "reason": e.rationale, "origin": e.origin, "source": e.source_id,
            "weak": e.checked is None or e.contested, "p5": lo, "p95": hi,
            "spearman": smp.spearman(column, target)}


def driver_table(drivers: list[dict[str, Any]], lead: str, *, noun: str = "Input",
                 g: Callable[[float | None], str] | None = None,
                 high: Callable[[dict[str, Any]], str] | None = None) -> list[str]:
    """The report's table of what drives a result: each input's range, its rank correlation with the result,
    why the range is what it is, and whether anyone checked it. ``lead`` is the sentence above it."""
    from latris.exporters import md

    if not drivers:
        return []
    g = g or (lambda x: "—" if x is None else f"{x:,.4g}")
    high = high or (lambda d: g(d["p95"]))
    rows = [[d["input"], f"{d['distribution']} (5th–95th: {g(d['p5'])} – {high(d)})",
             "—" if d["spearman"] is None else f"{d['spearman']:+.2f}", d["reason"] or "—",
             "unverified" if d["weak"] else "verified"] for d in drivers[:md.MAX_ROWS]]
    return [lead, ""] + md.table([noun, "Range", "Rank correlation", "Why this range", "Range checked"], rows)


def run(prob: Problem, *, runs: int, seed: int, sampling: str, output: str | None = None,
        skip: tuple[type[Exception], ...] = (), no_ranges: str = "no input has an uncertainty range yet",
        driver_extra: Callable[[str, list[dict[str, float]]], dict[str, Any]] | None = None) -> dict[str, Any]:
    """Sample ``prob``'s ranged inputs ``runs`` times and summarise its outputs.

    ``output`` picks the headline output by the start of its name (default: the problem's primary). A draw
    whose evaluation raises one of ``skip`` is left out and counted (``evaluated``); fewer than half kept
    is refused. ``driver_extra(key, kept draws)`` adds a type's own columns to an input's row.
    """
    if prob.groups:
        raise ValueError("this summary ranks single values; a type with sets of probabilities adds its own rows "
                         "on draw and evaluate")
    if not prob.keys:
        raise ValueError(no_ranges)
    point = prob.evaluate(prob.point_values())
    kept, got = evaluate(prob, draw(prob, runs, seed=seed, sampling=sampling), skip=skip)
    outputs = {n: got.get(n, []) for n in point}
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
        row = driver_row(prob.labels[k], prob.specs[k], prob.points[k], [d[k] for d in kept], outputs[primary])
        if driver_extra:
            row.update(driver_extra(k, kept))
        drivers.append(row)
    drivers.sort(key=lambda r: -abs(r["spearman"] or 0))
    return {"primary": primary, "runs": runs, "seed": seed, "sampling": sampling, "evaluated": len(kept),
            "outputs": [{"output": n, **summary(v, point[n])} for n, v in outputs.items()],
            "drivers": drivers, "correlations": correlations, "fixed": list(prob.fixed)}
