"""Monte Carlo uncertainty for the risk types — how sure is that probability or frequency?

A fault tree's top-event probability, a bow-tie's layer-of-protection
frequencies and an event tree's end-state frequencies are all computed from
point values that are rarely known exactly. Here each input can carry a
distribution (stored with the other parameter uncertainty, with provenance):

- fault tree: a basic event's probability (cell ``fault_tree:probability``);
- bow-tie: a barrier's probability of failure on demand (``bow_tie:pfd``) or a
  threat's frequency (``bow_tie:frequency``);
- event tree: a heading's P(yes), in general or given earlier answers
  (``event_tree:probability[:<heading>=<answer>,…]``), or the initiating
  frequency (``event_tree:frequency``).

Probabilistic risk assessment conventionally describes such a value as a
lognormal by its median and *error factor* (the 95th percentile over the
median; NUREG/CR-2300); :func:`error_factor_lognormal` converts that to the
stored mean and standard deviation. Probabilities are kept within [0, 1] and
frequencies non-negative by truncation.

The Monte Carlo samples every input that has a distribution (Latin hypercube
by default, seeded), recomputes the result through the type's own engine and
reports percentiles, the mean against the point estimate (for skewed inputs
the mean is higher — the point estimate is not the expected value) and which
inputs drive the spread (Spearman rank correlation). Each input is sampled
once per run, so a barrier on several lines, or an event under several gates,
takes the same value everywhere in that run — the state-of-knowledge
dependence that sampling each occurrence separately would miss.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from latris.operations import _sampling as smp
from latris.operations._resolve import resolve_entity
from latris.operations.uncertainty_problem import ProblemSource, source_for
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import Entity, Substrate

MAX_RUNS = 100_000
error_factor_lognormal = smp.error_factor_lognormal  # where risk analyses have long found it


# ── what can be uncertain, and its point value ───────────────────────


def given_key(given) -> str:
    return ",".join(f"{h}={a}" for h, a in sorted(given))


def cell(model_type: str, quantity: str, given: str = "") -> str:
    return f"{model_type}:{quantity}" + (f":{given}" if given else "")


# ── the models, as functions of their inputs ─────────────────────────


class Model:
    """Point inputs by cell key, their labels, and a function from inputs to named outputs. Each risk type
    builds its own from its predictor (``operations/predictors``), so a prediction and a sampled run go
    through the same code."""

    def __init__(self, inputs: dict[str, float], labels: dict[str, str], evaluate, primary: str, quantity: str):
        self.inputs, self.labels, self.evaluate, self.primary, self.quantity = (inputs, labels, evaluate, primary,
                                                                                quantity)


def labels(predictor) -> dict[str, str]:  # noqa: ANN001
    return {c.key: c.label for c in predictor.inputs() if c.key in predictor.point}


@dataclass(frozen=True, kw_only=True)
class RiskSource(ProblemSource):
    """A risk type's uncertainty problem (``Formalism.problem``), with what the Monte Carlo the risk types
    share needs from each: its model as a function of its inputs, and how a person's target names one."""

    model: Callable[[ProjectPaths], Model]
    # (factor, given, paths, model map) → {id, label, cell, quantity ("probability"/"frequency"), value}
    target: Callable[[Entity, list[tuple[str, str]] | None, ProjectPaths, Substrate], dict[str, Any]]
    hint: tuple[str, str]  # its CLI group and what its `uncertainty` command takes, when nothing has a range


def risk_types() -> list[str]:
    """The model types this Monte Carlo is for: those whose formalism declares a :class:`RiskSource`."""
    from latris.operations import formalisms

    return [f.model_type for f in formalisms.all_formalisms() if isinstance(f.problem, RiskSource)]


def risk_source(model_type: str) -> RiskSource:
    source = source_for(model_type)
    if not isinstance(source, RiskSource):
        raise ValueError(f"Monte Carlo here is for {', '.join(risk_types())}")
    return source


def kind(model_type: str) -> str:
    """A risk type's Monte Carlo result kind (``ft-monte-carlo``)."""
    return f"{risk_source(model_type).short}-monte-carlo"


def target(model_type: str, name: str, given: list[tuple[str, str]] | None, paths: ProjectPaths) -> dict[str, Any]:
    """Resolve what is uncertain: {id, label, cell, quantity ("probability"/"frequency"), value}."""
    sub = load_model(Substrate, paths.conceptual_yaml)
    return risk_source(model_type).target(resolve_entity(name, sub.entities), given, paths, sub)


def _bounded(distribution: str, params: dict[str, float], quantity: str) -> dict[str, float]:
    """Keep a probability in [0, 1] and a frequency non-negative, truncating where the family allows."""
    p = dict(params)
    if distribution in ("normal", "lognormal", "gamma"):
        if distribution == "normal":
            p.setdefault("min", 0.0)
        if quantity == "probability":
            p.setdefault("max", 1.0)
    lo, hi = (0.0, 1.0) if quantity == "probability" else (0.0, math.inf)
    # A missing min or max is the distribution's own check to report (ParameterUncertainty), not a KeyError.
    if distribution in ("uniform", "triangular") and not (lo <= p.get("min", lo) and p.get("max", hi) <= hi):
        raise ValueError(f"a {quantity} must lie in [{lo:g}, {hi:g}]; this range goes outside it")
    if distribution == "beta" and not (lo <= p.get("min", 0.0) and p.get("max", 1.0) <= hi):
        raise ValueError(f"a {quantity} must lie in [{lo:g}, {hi:g}]; this range goes outside it")
    return p


def _is_probability(key: str) -> bool:
    return not key.split("|", 1)[1].endswith(":frequency")


def monte_carlo(model_type: str, *, runs: int = 2000, seed: int = 1234, sampling: str = "lhs",
                output: str | None = None, thresholds: list[str] | None = None,
                root: Path | None = None) -> dict[str, Any]:
    """Sample every input with a distribution; summarise each output and rank what drives it
    (``operations/monte_carlo.py``, on the type's uncertainty problem).

    ``output`` picks the headline result (an event tree's end state, a bow-tie's consequence); by default the
    top event, or an event tree's rarest end state. ``thresholds`` ("Result < value") adds the share of the
    runs that meet each.
    """
    from latris.operations import monte_carlo as mc

    source = risk_source(model_type)
    mc.check_runs(runs, MAX_RUNS)
    paths = require_project(root)
    prob = source.build(paths, {})
    cmd, what = source.hint
    from latris.operations.threshold_results import default_thresholds

    p = mc.run(prob, runs=runs, seed=seed, sampling=sampling, output=output,
               thresholds=default_thresholds(thresholds, paths),
               no_ranges="no input has an uncertainty range yet; give some a distribution first "
                         f"(e.g. `latris {cmd} uncertainty <{what}> lognormal --median 1e-3 --error-factor 3`)")
    p.pop("evaluated")
    return {"model_type": model_type, "quantity": prob.units, **p}


def _g(x: float | None) -> str:
    return "—" if x is None else f"{x:.3g}"


def describe(p: dict[str, Any]) -> str:
    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    top = p["drivers"][0] if p["drivers"] else None
    s = (f"{p['primary']}: 90% of {p['runs']} runs between {_g(main['p5'])} and {_g(main['p95'])} "
         f"(median {_g(main['p50'])}, mean {_g(main['mean'])}, point estimate {_g(main['point'])})")
    if top and top["spearman"] is not None:
        s += f"; most of the spread comes from {top['input']} (rank correlation {top['spearman']:.2f})"
    if p["fixed"]:
        s += f"; {len(p['fixed'])} input(s) held at their point value"
    from latris.operations.monte_carlo import describe_threshold

    return s + "".join(f"; {describe_threshold(t)}" for t in p.get("thresholds") or [])


def record(payload: dict[str, Any], *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result

    main = next(o for o in payload["outputs"] if o["output"] == payload["primary"])
    sha, run = record_result(
        kind=kind(payload["model_type"]),
        key=kind(payload["model_type"]),
        payload=payload,
        purpose="sensitivity-analysis",
        algorithm=f"Monte Carlo ({'Latin hypercube' if payload['sampling'] == 'lhs' else 'random'} sampling) "
                  "through the model's own calculation; Spearman rank correlation for drivers",
        library_version="latris",
        summary=describe(payload),
        model_type=payload["model_type"],
        hyperparameters={"runs": payload["runs"], "sampling": payload["sampling"], "output": payload["primary"],
                         **({"thresholds": [t["asked"] for t in payload["thresholds"]]}
                            if payload.get("thresholds") else {})},
        uncertainty=True,
        seed=payload["seed"],
        metrics={"p5": main["p5"], "p50": main["p50"], "p95": main["p95"], "mean": main["mean"],
                 "point": main["point"]},
        commit_subject=f"Analysis: Monte Carlo on the {payload['model_type'].replace('_', ' ')}",
        root=root,
    )
    return sha, run.id
