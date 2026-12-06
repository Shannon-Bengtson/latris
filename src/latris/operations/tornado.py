"""One-at-a-time sensitivity (a tornado) on a model type's uncertainty problem (latris#151).

Each input with a range is swung from its 5th to its 95th percentile while every other input stays at its
point value, and the change in the headline result is that input's swing. The inputs are ranked by swing,
and one whose range nobody has checked, or that is contested, is flagged. It is the cheapest sensitivity
analysis — two runs per input — and the easiest to read; it misses what inputs do together, which global
sensitivity (``operations/global_sensitivity.py``) measures.

A set of probabilities (a chance node's branches, a state's transitions out) moves as a whole and can't be
swung one way, so it is held at its point and listed; the Monte Carlo and Sobol indices take it in.

The payload has the shape system dynamics' tornado has (``sd_sensitivity.tornado``): ``parameters`` rows
with ``low``/``high``, ``result_low``/``result_high`` and ``swing``, so one chart draws both. Types with a
tornado of their own (one declared at the ``analyse.sensitivity`` step) keep it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations import _sampling as smp
from latris.operations.uncertainty_problem import Problem
from latris.repo.project import require_project

LOW, HIGH = 0.05, 0.95


def _r(x: float | None) -> float | None:
    return None if x is None else round(x, 6)


def _pick(prob: Problem, names: list[str], output: str | None) -> str:
    if not output:
        return prob.primary
    exact = [n for n in names if n.casefold() == output.casefold()]
    match = exact or [n for n in names if n.casefold().startswith(output.casefold())]
    if len(match) != 1:
        raise ValueError(f"no single output matches {output!r}; outputs: {', '.join(names)}")
    return match[0]


def swing(prob: Problem, *, output: str | None = None) -> dict[str, Any]:
    """Swing each single-valued input of ``prob`` across its 5th–95th percentile, the rest at their points."""
    point = prob.point_values()
    base = prob.evaluate(point)
    primary = _pick(prob, list(base), output)
    rows: list[dict[str, Any]] = []
    held = [prob.labels[k] for k in prob.keys if k in prob.groups]
    runs = 1
    for k in prob.keys:
        if k in prob.groups:
            continue
        spec = prob.specs[k]
        sampler = smp.Sampler(spec)
        lo, hi = sampler.quantile(LOW), sampler.quantile(HIGH)
        result = {side: prob.evaluate({**point, k: v})[primary] for side, v in (("low", lo), ("high", hi))}
        runs += 2
        s = abs(result["high"] - result["low"])
        rows.append({
            "target_id": k.split("|", 1)[0], "label": prob.labels[k], "units": "",
            "baseline_value": _r(prob.points.get(k)), "low": _r(lo), "high": _r(hi),
            "range_source": f"{spec.distribution} 5th–95th percentile", "range_kind": "uncertainty",
            "distribution": spec.distribution, "params": dict(spec.params), "reason": spec.rationale,
            "origin": spec.origin, "range_origin": spec.origin, "range_source_id": spec.source_id,
            "checked": spec.checked is not None, "contested": spec.contested,
            "weak": (spec.checked is None or spec.contested) and s > 0,
            "result_low": _r(result["low"]), "result_high": _r(result["high"]), "swing": _r(s), "inactive": s == 0,
        })
    rows.sort(key=lambda r: (r["inactive"], -(r["swing"] or 0.0)))
    return {"label": primary, "metric_label": "value", "units": prob.units or "", "baseline": _r(base[primary]),
            "primary": primary, "outputs": list(base), "parameters": rows, "held": held, "fixed": list(prob.fixed),
            "skipped": [], "runs": runs, "percentiles": [LOW, HIGH]}


def _source(model_type: str):  # noqa: ANN202
    from latris.operations import formalisms

    plugin = formalisms.get(model_type)
    return plugin.problem if plugin else None


def model_types() -> list[str]:
    """The types this tornado is for: those with an uncertainty problem and no tornado of their own."""
    from latris.operations import formalisms

    own = {f.model_type for f in formalisms.all_formalisms()
           if any(r.step == "analyse.sensitivity" for r in f.results)}
    return [f.model_type for f in formalisms.all_formalisms() if f.problem is not None and f.model_type not in own]


def analyse(model_type: str, *, output: str | None = None, root: Path | None = None) -> dict[str, Any]:
    """The tornado of ``model_type``'s result (``output`` picks it by the start of its name; default the
    model's headline result: the top event, the best option's advantage, the net benefit)."""
    if model_type not in model_types():
        raise ValueError(f"this tornado is for {', '.join(model_types())}")
    source = _source(model_type)
    paths = require_project(root)
    prob = source.build(paths, {})
    if not [k for k in prob.keys if k not in prob.groups]:
        raise ValueError(f"no single value has a range yet (`{source.ranges_how}`); a tornado swings each one")
    return {"model_type": model_type, **swing(prob, output=output)}


def describe(p: dict[str, Any]) -> str:
    """'Top event: 1.2e-3 at the point values; Pump fails moves it most (8.1e-4 to 2.0e-3)'."""
    s = f"{p['primary']}: {p['baseline']:.4g} at the point values"
    top = next((r for r in p["parameters"] if r["swing"]), None)
    if top:
        s += (f"; {top['label']} moves it most ({top['result_low']:.4g} to {top['result_high']:.4g} over its "
              "5th–95th percentile)")
    return s


def kind(model_type: str) -> str:
    """A type's tornado result kind, named as its global sensitivity is (``ft-gsa`` → ``ft-tornado``)."""
    from latris.operations.global_sensitivity import KINDS

    return KINDS[model_type].removesuffix("-gsa") + "-tornado"


def record(payload: dict[str, Any], *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result

    top = next((r for r in payload["parameters"] if r["swing"]), None)
    k = kind(payload["model_type"])
    sha, run = record_result(
        kind=k, key=f"{k}|{payload['primary']}", payload=payload, purpose="sensitivity-analysis",
        algorithm="one-at-a-time: each input with a range at its 5th and 95th percentile, the rest at their points",
        library_version="latris", summary=describe(payload), model_type=payload["model_type"],
        hyperparameters={"output": payload["primary"]}, uncertainty=False,
        metrics={"baseline": payload["baseline"], **({"top_swing": top["swing"]} if top else {})},
        commit_subject=f"Analysis: tornado of {payload['primary']}", root=root,
    )
    return sha, run.id
