"""Probabilistic sensitivity analysis (PSA) for decision trees and Markov cohort models.

A decision tree's expected values and a Markov model's costs and outcomes are
computed from point values — a probability, a payoff, a cost per cycle, a
utility weight — that are rarely known exactly. Probabilistic sensitivity
analysis (Briggs, Claxton & Sculpher 2006, ch. 4–5; Doubilet et al. 1985)
gives each uncertain input a distribution, samples them all together and
reruns the model for each sample, so the answer carries the uncertainty of
everything it rests on at once rather than one input at a time.

What can carry a range (stored with the other parameter uncertainty, with
provenance; the cell names what it describes):

- decision tree: a terminal node's payoff (``decision_tree:payoff``); a
  branch's value (``decision_tree:value``); the probability of one branch of a
  two-branch chance node (``decision_tree:probability``, the other branch
  takes the rest); or a chance node's whole set of branch probabilities as a
  Dirichlet "worth n observations" (``decision_tree:probabilities``). Chance
  nodes that resolve the same uncertainty under different choices take the
  same sampled probabilities in a run.
- Markov: a transition probability (``markov:transition``), a state's cost per
  cycle (``markov:cost``) or utility (``markov:utility``), or every
  probability of leaving a state as a Dirichlet (``markov:leaving``); each for
  every strategy, or for one (``:<strategy id>`` on the cell). A value that
  holds for some cycles only names them on its quantity
  (``markov:transition@cycles3-5``, ``markov:cost@state1-2`` for cycles counted
  in the state; :func:`with_cycles`).

The conventional families are beta for probabilities and utilities and gamma
for costs, often described by a mean and standard error from a study;
:func:`moments` converts that to the distribution's parameters (the method of
moments). Probabilities are kept within [0, 1].

The decision-tree PSA reports each first choice's expected value across the
runs, how often each is best, and the expected value of perfect information
on the parameters (Claxton 1999): the most it is worth to remove all of the
parameter uncertainty before choosing. The Markov PSA reports each strategy's
cost and outcome across the runs, the incremental analysis on their means,
and — at each willingness to pay — the probability each strategy is the most
cost-effective (the cost-effectiveness acceptability curve; Fenwick, Claxton
& Sculpher 2001) and the EVPI. Both rank the inputs by how strongly they drive
the decision (Spearman rank correlation).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from latris.operations import _sampling as smp
from latris.operations import uncertainty as unc
from latris.operations.uncertainty_problem import ProblemSource, source_for

MAX_RUNS = 20_000


moments = smp.moments  # a beta's or gamma's parameters from its mean and sd (method of moments)


# ── what each type gives ─────────────────────────────────────────────


@dataclass(frozen=True, kw_only=True)
class PsaSource(ProblemSource):
    """A decision type's uncertainty problem (``Formalism.problem``), with what the probabilistic sensitivity
    analysis needs from each: its own run, how a person's target names a value, and how its result reads."""

    psa: Callable[..., dict[str, Any]]  # (runs=, seed=, sampling=, thresholds=, root=) → the payload
    # (target, quantity, strategy, paths) → {id, label, cell, quantity, value, bounded}
    target: Callable[[str, str | None, str | None, Any], dict[str, Any]]
    summary: Callable[[dict[str, Any]], str]  # payload → what the runs say, in a sentence
    metrics: Callable[[dict[str, Any]], dict[str, Any]]  # payload → the recorded run's metrics
    algorithm: str  # how the recorded run names its method


def psa_types() -> list[str]:
    """The model types this analysis is for: those whose formalism declares a :class:`PsaSource`."""
    from latris.operations import formalisms

    return [f.model_type for f in formalisms.all_formalisms() if isinstance(f.problem, PsaSource)]


def psa_source(model_type: str) -> PsaSource:
    source = source_for(model_type)
    if not isinstance(source, PsaSource):
        raise ValueError(f"probabilistic sensitivity analysis here is for {', '.join(psa_types())}")
    return source


def kind(model_type: str) -> str:
    """A type's result kind for this analysis (``dt-psa``)."""
    return f"{psa_source(model_type).short}-psa"


# ── what can be uncertain ────────────────────────────────────────────


def cell(model_type: str, quantity: str, strategy: str | None = None) -> str:
    return f"{model_type}:{quantity}" + (f":{strategy}" if strategy else "")


def _bounded(distribution: str, params: dict[str, float], probability: bool) -> dict[str, float]:
    """Keep a probability (or a utility given in [0, 1]) within [0, 1], truncating where the family allows."""
    if not probability:
        return dict(params)
    p = dict(params)
    if distribution in ("normal", "lognormal", "gamma"):
        p.setdefault("min", 0.0)
        p.setdefault("max", 1.0)
    if distribution in ("uniform", "triangular") and not (p["min"] >= 0 and p["max"] <= 1):
        raise ValueError("a probability must lie in [0, 1]; this range goes outside it")
    if distribution == "beta" and not (p.get("min", 0.0) >= 0 and p.get("max", 1.0) <= 1):
        raise ValueError("a probability must lie in [0, 1]; this range goes outside it")
    return p


def correlation_rows(model_type: str, paths, labels: dict[str, str]) -> list[dict[str, Any]]:
    """The correlations a run used, by input label (both ends must be inputs of this run)."""
    store = unc.load(paths)
    prefix = f"|{model_type}:"
    return [{"a": labels[c.a], "b": labels[c.b], "rho": c.rho, "reason": c.rationale,
             "weak": c.checked is None}
            for c in store.correlations if prefix in c.a and c.a in labels and c.b in labels]


Span = tuple[int, int | None, str]  # cycles first–last (last None: to the end), counted on the "model" or "state" clock


def span_of(from_cycle: int | None, to_cycle: int | None, clock: str | None) -> Span | None:
    """The cycles a value holds for, as one key (``from_cycle`` 1 when left open); None for every cycle."""
    if from_cycle is None and to_cycle is None:
        if clock is not None:
            raise ValueError("--clock says how --from-cycle and --to-cycle count; give one of them too")
        return None
    return (from_cycle or 1, to_cycle, clock or "model")


def with_cycles(quantity: str, span: Span | None) -> str:
    """A quantity with the cycles its value holds for (``transition@cycles3-5``, ``cost@state1-``); as it was
    for a value of every cycle."""
    if span is None:
        return quantity
    a, b, clock = span
    return f"{quantity}@{'state' if clock == 'state' else 'cycles'}{a}-{'' if b is None else b}"


def cycles_of(quantity: str) -> tuple[str, Span | None]:
    """(the quantity, the cycles its value holds for or None) from a cell's quantity (:func:`with_cycles`)."""
    if "@" not in quantity:
        return quantity, None
    q, span = quantity.split("@", 1)
    clock = "state" if span.startswith("state") else "model"
    a, b = span.removeprefix("state").removeprefix("cycles").split("-", 1)
    return q, (int(a), int(b) if b else None, clock)


def describe_cell(cell: str) -> tuple[str, str | None]:
    """(quantity, strategy id or None) from a stored cell."""
    parts = cell.split(":", 2)
    return parts[1], (parts[2] if len(parts) == 3 else None)


# ── sampling ─────────────────────────────────────────────────────────


def summary_of(values, point: float | None) -> dict[str, Any]:
    s = sorted(float(v) for v in values)
    mean = math.fsum(s) / len(s)
    return {"point": point, "mean": mean, "p5": smp.percentile(s, 5), "p50": smp.percentile(s, 50),
            "p95": smp.percentile(s, 95), "min": s[0], "max": s[-1]}


def check_runs(runs: int) -> None:
    if not 10 <= runs <= MAX_RUNS:
        raise ValueError(f"runs must be between 10 and {MAX_RUNS}")


# ── partial value of information ─────────────────────────────────────


EVPPI_FOLDS = 5  # the decision rule for each run is learnt from the other four fifths of the runs
EVPPI_Z = 1.645  # a partial EVPI under this many standard errors (one-sided 95%) is reported as 0
# Interior knots of the cubic spline, as quantiles of the input: more once there are runs to place them.
EVPPI_KNOTS = (0.2, 0.4, 0.6, 0.8)
EVPPI_KNOTS_MANY = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9)


def _evppi_design(x):
    """The regression basis for E(NB | x): a cubic spline in the input's rank for one value, a quadratic in
    its components for a set. Ranks make the fit the same under any monotone rescaling and steady in a long
    tail; tied values share a rank."""
    import numpy as np
    from scipy.stats import rankdata

    runs = len(x)
    if x.shape[1] == 1:
        u = (rankdata(x[:, 0]) - 0.5) / runs
        # Fewer knots with few runs: each needs enough runs either side of it to be more than noise.
        knots = (EVPPI_KNOTS_MANY if runs >= 2000 else EVPPI_KNOTS if runs >= 200
                 else (0.5,) if runs >= 50 else ())
        return np.column_stack([np.ones(runs), u, u ** 2, u ** 3,
                                *[np.clip(u - k, 0, None) ** 3 for k in knots]])
    x = x[:, x.std(axis=0) > 0]
    return np.column_stack([np.ones(runs), x, x ** 2])


def evppi(nb, x) -> float:
    """The expected value of perfect information on one input (or one set of probabilities), from PSA runs.

    ``nb``: runs × options, each option's net benefit (larger is better) in each run; ``x``: runs × columns,
    the input's sampled value(s). EVPPI = E_x[max_d E(NB_d | x)] − max_d E(NB_d): what knowing x before
    choosing is worth, with the rest still uncertain. E(NB_d | x) is a least-squares regression of each
    option's net benefit on the input, from the same runs (Strong, Oakley & Brennan 2014): a cubic spline in
    its rank for one value, a quadratic in its components for a set.

    Averaging the largest *fitted* mean is biased upward — a regression on pure noise still finds some x
    where one option looks better, so an irrelevant input scores a few percent of the EVPI. The estimate here
    is cross-fitted instead: the runs are split into fifths; the option to choose at each run's x comes from
    the regression on the other four fifths, and is then paid that run's own net benefit. That is the value
    of a decision rule learnt without the run it is scored on: unbiased for that rule, so at most the true
    EVPPI in expectation (a rule from finite runs is not quite the best one) and never above the EVPI of the
    same runs. An estimate within sampling noise of 0 — under ``EVPPI_Z`` standard errors of the per-run
    gains — is reported as 0, so an input the choice doesn't depend on is worth nothing rather than
    something small. It needs runs to say anything: with a few hundred only a strong dependence clears that.
    """
    import numpy as np

    nb = np.asarray(nb, dtype=float)
    x = np.asarray(x, dtype=float).reshape(len(nb), -1)
    runs = len(nb)
    best = int(nb.mean(axis=0).argmax())
    if nb.shape[1] < 2 or runs < 2 * EVPPI_FOLDS:
        return 0.0
    design = _evppi_design(x)
    fold = np.random.default_rng(runs).permutation(runs) % EVPPI_FOLDS  # fixed: same runs, same answer
    choice = np.full(runs, best)
    for k in range(EVPPI_FOLDS):
        held = fold == k
        coef, *_ = np.linalg.lstsq(design[~held], nb[~held], rcond=None)
        choice[held] = (design[held] @ coef).argmax(axis=1)
    gain = nb[np.arange(runs), choice] - nb[:, best]  # what choosing by x paid over the best fixed choice
    value = float(gain.mean())
    if value <= EVPPI_Z * float(gain.std(ddof=1)) / math.sqrt(runs):
        return 0.0
    return value


def evppi_rows(draws: list[dict[str, Any]], keys: list[str], labels: dict[str, str], nb,
                corr: dict[tuple[str, str], float] | None = None) -> list[dict[str, Any]]:
    """Each input's partial EVPI, and each correlated pair's together: when two values move together, it is
    often knowing both — their difference — that would change the choice, while either alone is worth little."""
    import numpy as np

    rows = []
    for k in keys:
        x = np.array([np.atleast_1d(d[k]) for d in draws], dtype=float)
        rows.append({"input": labels[k], "evppi": evppi(nb, x)})
    for a, b in sorted(corr or {}):
        if a in keys and b in keys:
            x = np.array([[d[a], d[b]] for d in draws], dtype=float)
            rows.append({"input": f"{labels[a]} and {labels[b]} together", "evppi": evppi(nb, x), "pair": True})
    return sorted(rows, key=lambda r: -r["evppi"])


# ── describing and recording ─────────────────────────────────────────


def _g(x: float | None) -> str:
    return "—" if x is None else f"{x:,.4g}"


def describe(p: dict[str, Any]) -> str:
    """The run in a sentence: the type's own summary (``PsaSource.summary``), then what drives the decision."""
    s = psa_source(p["model_type"]).summary(p)
    top = p["drivers"][0] if p["drivers"] else None
    if top and top["spearman"] is not None:
        s += f"; the {p['driver_target']} depends most on {top['input']} (rank correlation {top['spearman']:+.2f})"
    from latris.operations.monte_carlo import describe_threshold

    return s + "".join(f"; {describe_threshold(t)}" for t in p.get("thresholds") or [])


def threshold_rows(columns: dict[str, list[float]], texts: list[str] | None,
                   units: dict[str, str]) -> dict[str, Any]:
    """The payload's ``thresholds`` entry: the share of the runs in which a per-run result (one of the type's
    uncertainty problem's outputs, named by the start of its name) meets each threshold, with its binomial
    standard error; nothing when none was asked."""
    from latris.operations import monte_carlo as mc

    return {"thresholds": mc.threshold_rows(columns, texts, units)} if texts else {}


def run(model_type: str, *, runs: int | None = None, seed: int | None = None, sampling: str | None = None,
        thresholds: list[str] | None = None, root: Path | None = None) -> dict[str, Any]:
    """The type's PSA. ``thresholds`` ("Output < value [units]") adds the share of the runs in which one of the
    type's per-run results meets each (:func:`threshold_rows`)."""
    from latris.operations.threshold_results import default_thresholds
    from latris.repo.project import require_project

    kw: dict[str, Any] = {"seed": 1234 if seed is None else seed, "sampling": sampling or "lhs", "root": root}
    asked = default_thresholds(thresholds, require_project(root))
    if asked:
        kw["thresholds"] = asked
    if runs is not None:
        kw["runs"] = runs
    return psa_source(model_type).psa(**kw)


def record(payload: dict[str, Any], *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result

    mt = payload["model_type"]
    source = psa_source(mt)
    sha, r = record_result(
        kind=kind(mt),
        key=kind(mt),
        payload=payload,
        purpose="sensitivity-analysis",
        algorithm=f"{source.algorithm} ({'Latin hypercube' if payload['sampling'] == 'lhs' else 'random'} sampling)",
        library_version="latris",
        summary=describe(payload),
        model_type=mt,
        hyperparameters={"runs": payload["runs"], "sampling": payload["sampling"],
                         **({"thresholds": [t["asked"] for t in payload["thresholds"]]}
                            if payload.get("thresholds") else {})},
        uncertainty=True,
        seed=payload["seed"],
        metrics=source.metrics(payload),
        commit_subject=f"Analysis: probabilistic sensitivity analysis of the {mt.replace('_', ' ')}",
        root=root,
    )
    return sha, r.id
