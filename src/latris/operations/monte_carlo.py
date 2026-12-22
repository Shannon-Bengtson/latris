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
import re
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


def _clock() -> float:
    return time.perf_counter()


class Pace:
    """Whether a run of ``total`` draws is heading past ``max_seconds``, judged as its draws finish.

    The first draw is the slowest by far: it pays for what happens once (imports, a network built for the
    first time, caches filling), and none of that comes again. So it is never multiplied by the number of
    draws. The run is judged once, when two draws after the first have been timed: the time so far, plus
    the faster of those two for each draw still to come (the faster, so one draw that a busy machine held
    up does not condemn the run). Before that it is refused only when the time already spent is past the
    limit with draws still to come, which no estimate is needed for. After that it is left to finish: a
    run is refused early or not at all.

    The clock starts when this is made, so make it before any setup the run pays for.
    """

    WARM = 2  # draws after the first that are timed before the run is judged

    def __init__(self, total: int, max_seconds: float | None, *, clock: Callable[[], float] | None = None) -> None:
        self._total, self._limit = total, max_seconds
        self._clock = clock or _clock
        self._started = self._last = self._clock()
        self._done = 0
        self._warm: list[float] = []

    def too_slow(self) -> float | None:
        """Call when a draw has finished: the seconds the whole run is heading for when that is past the
        limit, None when it is not, or when it is too soon or too late to say. Refused after the first
        draw alone, the figure is the time already spent, the least the run could take: there is no later
        draw to project from, and the first is not one."""
        now = self._clock()
        if self._done:
            self._warm.append(now - self._last)
        self._last, self._done = now, self._done + 1
        left = self._total - self._done
        if self._limit is None or left <= 0 or len(self._warm) > self.WARM:
            return None
        elapsed = now - self._started
        if len(self._warm) == self.WARM:
            estimate = elapsed + min(self._warm) * left
        elif elapsed > self._limit:
            estimate = elapsed + (min(self._warm) * left if self._warm else 0.0)
        else:
            return None
        return estimate if estimate > self._limit else None


def evaluate(prob: Problem, draws: list[dict[str, Any]], *, skip: tuple[type[Exception], ...] = (),
             max_seconds: float | None = None, too_slow: str = "use fewer runs", failures: list[str] | None = None
             ) -> tuple[list[dict[str, Any]], dict[str, list[Any]]]:
    """Each draw through the model: the draws kept (one raising an exception in ``skip`` is left out, and
    its message added to ``failures``) and each output's values over them (a number, or a series for a
    model that runs over time), in the order of the outputs at the first draw.

    With ``max_seconds``, a run heading past it is refused early (:class:`Pace`: judged from the draws
    after the first, never from the first alone; ``too_slow`` says what to do instead)."""
    outputs: dict[str, list[Any]] = {}
    kept: list[dict[str, Any]] = []
    pace = Pace(len(draws), max_seconds)
    for d in draws:
        try:
            values = prob.evaluate(d)
        except skip as exc:
            if failures is not None:
                failures.append(str(exc))
        else:
            kept.append(d)
            for n, v in values.items():
                outputs.setdefault(n, []).append(v)
        estimate = pace.too_slow()
        if estimate is not None:
            raise ValueError(f"{len(draws)} draws would take about {estimate:.0f} s (limit {max_seconds:g} s); "
                             + too_slow)
    return kept, outputs


_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_THRESHOLD = re.compile(rf"^\s*(?P<name>.+?)\s*(?P<op><=|>=|<|>)\s*(?P<value>{_NUMBER})(?P<rest>.*)$")
_AT = re.compile(rf"(?:^|\s)at\s+(?P<at>{_NUMBER})\s*$")
MEETS = {"<": lambda x, v: x < v, "<=": lambda x, v: x <= v, ">": lambda x, v: x > v, ">=": lambda x, v: x >= v}


def parse_threshold(text: str) -> dict[str, Any]:
    """``"Stock < 30 tonne at 10"`` → the variable named, the comparison, the value, its units (if given)
    and the time (if given; otherwise the end of the run)."""
    m = _THRESHOLD.match(text or "")
    if m is None:
        raise ValueError(f"a threshold reads 'Variable < value [units] [at T]' (or >, <=, >=), got {text!r}")
    rest = m["rest"]
    at = _AT.search(rest)
    units = (rest[:at.start()] if at else rest).strip()
    return {"name": m["name"], "op": m["op"], "value": float(m["value"]), "units": units or None,
            "at": float(at["at"]) if at else None}


def in_own_units(value: float, given: str | None, own: str, label: str) -> float:
    """A threshold's value in the units of what it is compared with."""
    if given is None or given == own:
        return value
    from latris.operations.units import parse_unit, quantity

    try:
        return float(quantity(value, given).to(parse_unit(own)).magnitude)
    except Exception as exc:  # noqa: BLE001 - pint raises its own errors for unknown and incompatible units
        raise ValueError(f"{label} is in {own or 'no units'}: a threshold in {given} can't be compared with "
                         "it") from exc


def share_meeting(values: list[float], op: str, value: float) -> tuple[int, float, float]:
    """How many of ``values`` meet the comparison, the share, and its Monte Carlo standard error.

    The error is the binomial one, sqrt(p(1−p)/n): right for random sampling, and no smaller than the true
    error under Latin hypercube sampling, which only reduces it."""
    n = len(values)
    met = sum(1 for x in values if MEETS[op](x, value))
    share = met / n
    return met, share, math.sqrt(share * (1 - share) / n)


def _pick_output(outputs: dict[str, Any], name: str) -> str:
    exact = [n for n in outputs if n.casefold() == name.casefold()]
    match = exact or [n for n in outputs if n.casefold().startswith(name.casefold())]
    if len(match) != 1:
        raise ValueError(f"no single output matches {name!r}; outputs: {', '.join(outputs)}")
    return match[0]


def threshold_rows(outputs: dict[str, list[float]], texts: list[Any],
                   units: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """The share of the draws in which an output meets each threshold ("Output < value [units]"), with its
    standard error. ``units``: each output's own units, which a threshold's value is converted to.

    A recorded decision threshold (a dict, ``threshold_results.recorded``) is answered when its factor is
    one of the outputs, by name, and left out quietly otherwise; its row carries it (``recorded``)."""
    rows = []
    for item in texts:
        text = item["text"] if isinstance(item, dict) else item
        said = parse_threshold(text)
        if isinstance(item, dict):
            names = [n for n in outputs if n.casefold() == item["label"].casefold()]
            if said["at"] is not None or len(names) != 1:
                continue
            try:
                own = (units or {}).get(names[0]) or ""
                value = in_own_units(said["value"], said["units"], own, names[0])
            except ValueError:
                continue
            met, share, se = share_meeting(outputs[names[0]], said["op"], value)
            rows.append({"asked": text, "output": names[0], "op": said["op"], "value": value, "units": own,
                         "met": met, "runs": len(outputs[names[0]]), "share": share, "se": se,
                         "recorded": item["recorded"]})
            continue
        if said["at"] is not None:
            raise ValueError(f"{text!r}: this model has no time axis, so a threshold has no 'at'")
        name = _pick_output(outputs, said["name"])
        own = (units or {}).get(name) or ""
        value = in_own_units(said["value"], said["units"], own, name)
        met, share, se = share_meeting(outputs[name], said["op"], value)
        rows.append({"asked": text, "output": name, "op": said["op"], "value": value, "units": own,
                     "met": met, "runs": len(outputs[name]), "share": share, "se": se})
    return rows


def describe_threshold(row: dict[str, Any]) -> str:
    """'Annual cost < 1200 USD: 83% of runs (1660 of 2000; ±0.8 points)'."""
    units = f" {row['units']}" if row["units"] else ""
    from latris.operations.threshold_results import recorded_note

    return (f"{row['output']} {row['op']} {row['value']:g}{units}{recorded_note(row)}: {row['share']:.0%} of runs "
            f"({row['met']} of {row['runs']}; ±{row['se'] * 100:.1f} points)")


def threshold_table(rows: list[dict[str, Any]]) -> list[str]:
    """The report's table of thresholds (nothing when none was asked)."""
    from latris.exporters import md

    if not rows:
        return []
    from latris.operations.threshold_results import recorded_note

    body = [[f"{r['output']} {r['op']} {r['value']:g}{' ' + r['units'] if r['units'] else ''}{recorded_note(r)}",
             f"{r['met']} of {r['runs']}", f"**{r['share']:.0%}** ± {r['se'] * 100:.1f} points"] for r in rows]
    return ["The share of the runs that meet each threshold (± its Monte Carlo standard error):", "",
            *md.table(["Threshold", "Runs that meet it", "Share"], body)]


def threshold_claims(rows: list[dict[str, Any]], out: dict[str, list[str]]) -> None:
    for row in rows:
        claim = f"Across the sampled runs, {describe_threshold(row)}."
        out["answer_to_question"].append(claim)
        out["confidence_assessment"].append(claim)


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
        driver_extra: Callable[[str, list[dict[str, float]]], dict[str, Any]] | None = None,
        thresholds: list[str] | None = None, units: dict[str, str] | None = None) -> dict[str, Any]:
    """Sample ``prob``'s ranged inputs ``runs`` times and summarise its outputs.

    ``thresholds`` ("Output < value [units]") adds the share of the draws that meet each (``units``: each
    output's own).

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
    primary = _pick_output(outputs, output) if output else prob.primary
    asked = threshold_rows(outputs, thresholds, units) if thresholds else None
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
            "drivers": drivers, "correlations": correlations, "fixed": list(prob.fixed),
            **({"thresholds": asked} if asked else {})}
