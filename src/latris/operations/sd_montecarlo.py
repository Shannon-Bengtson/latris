"""SD Monte Carlo — propagate parameter uncertainty into bands over time.

Pure computation over a compiled model (no file I/O): sample every uncertain
constant and initial value from its distribution (Latin hypercube by default,
seeded), simulate each draw on the shared fast path, and summarise each
chosen variable as percentile bands at every reported time — the 50/75/95/100%
envelopes Vensim and Stella draw — plus the baseline run for reference.

It also reports which uncertainty drives each outcome: the Spearman rank
correlation between each sampled parameter and the variable's end value.
That, together with each range's provenance, is what lets a report say
"the spread comes mostly from the dispersal rate, whose range is AI-proposed".

A threshold ("Stock < 30 at 10") is answered from the same runs: the share of them that meet it, with its
Monte Carlo error (``monte_carlo.parse_threshold``, :func:`_threshold_rows`).

The draws and the runs are the shared Monte Carlo's (``operations/monte_carlo.py``), on the model as a
problem whose outputs are series (:func:`series_problem`).
"""

from __future__ import annotations

import math
import time
from typing import Any

from latris.operations import monte_carlo as mc
from latris.operations._compare import arm_label
from latris.operations._compare import references as _references
from latris.operations._compare import share_text as _share
from latris.operations._sampling import PERCENTILES, percentile, spearman
from latris.operations._sd_eval import EquationError
from latris.operations.sd_inference import SDModel, simulate, with_values
from latris.operations.sd_scenarios import _r, _thin, apply_overrides
from latris.operations.uncertainty_problem import Problem
from latris.operations.units import Quantity
from latris.schema.attributes import ParameterUncertainty
from latris.schema.sd import SDScenario

MAX_RUNS = 1000
DEFAULT_RUNS = 200
DEFAULT_SEED = 1234
_DEFAULT_VARIABLES = 6


def resolve_variables(model: SDModel, names: list[str] | None) -> list[str]:
    """Variable ids from labels/ids; default: the stocks (at most six)."""
    reportable = [v for v in (*model.stocks, *model.order) if v not in model.hidden]
    if not names:
        return sorted((s for s in model.stocks if s not in model.hidden), key=lambda s: model.labels[s])[
            :_DEFAULT_VARIABLES
        ]
    by_label = {model.labels[v].lower(): v for v in reportable}
    out = []
    for n in names:
        v = n if n in reportable else by_label.get(n.strip().lower())
        if v is None:
            known = ", ".join(sorted(model.labels[x] for x in reportable))
            raise ValueError(f"{n!r} is not a stock, flow or auxiliary of this model; choose from: {known}")
        out.append(v)
    return list(dict.fromkeys(out))


def resolve_thresholds(model: SDModel, texts: list[str] | None, times: list[float],
                       units: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Each threshold with its variable found, its value in the variable's units and its time as the run's
    nearest reported time. ``units``: the run's units by variable, once it has run."""
    out = []
    for item in texts or []:
        if isinstance(item, dict):  # a recorded decision threshold: answered when the run has its factor
            found = _recorded(model, item, times, units)
            if found:
                out.append(found)
            continue
        text = item
        said = mc.parse_threshold(text)
        (v,) = resolve_variables(model, [said["name"]])
        label = model.labels[v]
        at = said["at"]
        if at is not None and not times[0] <= at <= times[-1]:
            raise ValueError(f"{text!r}: the run covers {times[0]:g} to {times[-1]:g}, so it has no value at {at:g}")
        index = len(times) - 1 if at is None else min(range(len(times)), key=lambda i: abs(times[i] - at))
        own = (units or model.unit_text).get(v, "")
        out.append({"asked": text, "variable": v, "op": said["op"],
                    "value": mc.in_own_units(said["value"], said["units"], own, label), "index": index})
    return out


def _recorded(model: SDModel, item: dict[str, Any], times: list[float],
              units: dict[str, str] | None) -> dict[str, Any] | None:
    """A recorded decision threshold (``threshold_results.recorded``) resolved like a typed one, or None
    when the model has no such variable, the run doesn't reach its time or its units don't convert."""
    v = item["factor_id"]
    if v not in model.labels or v in model.hidden or not (v in model.stocks or v in model.order):
        return None
    said = mc.parse_threshold(item["text"])
    at = said["at"]
    if at is not None and not times[0] <= at <= times[-1]:
        return None
    own = (units or model.unit_text).get(v, "")
    try:
        value = mc.in_own_units(said["value"], said["units"], own, model.labels[v])
    except ValueError:
        return None
    index = len(times) - 1 if at is None else min(range(len(times)), key=lambda i: abs(times[i] - at))
    return {"asked": item["text"], "variable": v, "op": said["op"], "value": value, "index": index,
            "recorded": item["recorded"]}


def _threshold_rows(resolved: list[dict[str, Any]], collected: dict[str, list[list[float]]],
                    times: list[float]) -> list[dict[str, Any]]:
    """The share of the runs that meet each threshold, with its Monte Carlo standard error.

    The error is the binomial one, sqrt(p(1−p)/n): right for random sampling, and no smaller than the true
    error under Latin hypercube sampling, which only reduces it."""
    rows = []
    for t in resolved:
        values = [row[t["index"]] for row in collected[t["variable"]]]
        n = len(values)
        met, share, se = mc.share_meeting(values, t["op"], t["value"])
        rows.append({"asked": t["asked"], "variable": t["variable"], "op": t["op"], "value": _r(t["value"]),
                     "at": _r(times[t["index"]]), "met": met, "runs": n, "share": _r(share),
                     "se": _r(se), **({"recorded": t["recorded"]} if t.get("recorded") else {})})
    return rows


def describe_threshold(payload: dict[str, Any], row: dict[str, Any]) -> str:
    """'PM2.5 Load < 120 tonne at 10 year: 83% of runs (166 of 200; ±2.7 points)'."""
    v = row["variable"]
    units = payload["units"].get(v, "")
    from latris.operations.threshold_results import recorded_note

    return (f"{payload['labels'][v]} {row['op']} {row['value']:g}{' ' + units if units else ''} at "
            f"{row['at']:g} {payload['time_units']}{recorded_note(row)}: {row['share']:.0%} of runs "
            f"({row['met']} of {row['runs']}; "
            f"±{row['se'] * 100:.1f} points)")


def _with_draw(model: SDModel, draw: dict[str, float]) -> SDModel:
    constants = {k: Quantity(v, model.constants[k].units) for k, v in draw.items() if k in model.constants}
    initial = {k: v for k, v in draw.items() if k in model.stock_units}
    return with_values(model, constants=constants, initial=initial)


def baseline_value(model: SDModel, target_id: str) -> float:
    if target_id in model.constants:
        return float(model.constants[target_id].magnitude)
    return float(model.initial[target_id])


def _uncertain(model: SDModel, specs: dict[str, ParameterUncertainty], scenario: SDScenario | None
               ) -> tuple[SDModel, dict[str, ParameterUncertainty], list[dict[str, Any]]]:
    """The model to sample (with the scenario applied), the ranges to sample, and those the scenario fixes."""
    base = apply_overrides(model, scenario.overrides) if scenario else model
    fixed = {o.target_id for o in scenario.overrides} if scenario else set()
    uncertain = {k: v for k, v in specs.items() if (k in base.constants or k in base.stock_units) and k not in fixed}
    skipped = [
        {"target_id": k, "label": model.labels.get(k, k), "reason": "fixed by the scenario"}
        for k in sorted(specs)
        if k in fixed
    ]
    if not uncertain:
        raise ValueError(
            "no uncertain values to sample — give constants or initial values a range first, "
            "e.g. `latris range set 'Emission Rate' triangular --min 80 --mode 120 --max 150`"
        )
    return base, uncertain, skipped


def series_problem(base: SDModel, uncertain: dict[str, ParameterUncertainty], var_ids: list[str],
                   n_times: int) -> Problem:
    """The model as an uncertainty problem whose outputs are series: each chosen variable over the run. A
    draw the model can't be run at raises :class:`EquationError` with why."""

    def evaluate(draw: dict[str, Any]) -> dict[str, Any]:
        res = simulate(_with_draw(base, draw))
        if not res.success or len(res.times) != n_times:
            raise EquationError(res.message)
        return {v: res.series[v] for v in var_ids}

    keys = sorted(uncertain)
    return Problem(keys, {k: base.labels.get(k, k) for k in keys}, uncertain,
                   {k: baseline_value(base, k) for k in keys}, evaluate, var_ids[0] if var_ids else "")


def _run_draws(base: SDModel, draws: list[dict[str, float]], var_ids: list[str], n_times: int,
               max_seconds: float, uncertain: dict[str, ParameterUncertainty]
               ) -> tuple[dict[str, list[list[float]]], list[dict[str, Any]], list[str]]:
    """Simulate every draw: each variable's series per successful run, the draws kept, and why others failed."""
    runs = len(draws)
    failures: list[str] = []
    kept_draws, collected = mc.evaluate(series_problem(base, uncertain, var_ids, n_times), draws,
                                        skip=(EquationError,), max_seconds=max_seconds, failures=failures,
                                        too_slow="use fewer runs, a larger --dt, or --method euler")
    if len(kept_draws) < max(2, runs // 2):
        detail = f" First error: {failures[0]}" if failures else ""
        raise ValueError(
            f"only {len(kept_draws)} of {runs} runs succeeded; the sampled ranges break the model.{detail}"
        )
    return {v: collected.get(v, []) for v in var_ids}, kept_draws, failures


def _band(matrix: list[list[float]], idx: list[int], baseline: list[float]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Percentile bands over time, and the spread of the end values."""
    per_time = [sorted(row[t] for row in matrix) for t in idx]
    band = {
        "percentiles": list(PERCENTILES),
        "series": {f"{p:g}": [_r(percentile(col, p)) for col in per_time] for p in PERCENTILES},
        "mean": [_r(sum(col) / len(col)) for col in per_time],
        "baseline": [_r(baseline[t]) for t in idx],
    }
    fs = sorted(row[-1] for row in matrix)
    end = {
        **{f"p{p:g}": _r(percentile(fs, p)) for p in PERCENTILES},
        "mean": _r(sum(fs) / len(fs)),
        "baseline": _r(baseline[-1]),
    }
    return band, end


def _influence(model: SDModel, uncertain: dict[str, ParameterUncertainty], kept_draws: list[dict[str, float]],
               finals: list[float]) -> list[dict[str, Any]]:
    """Each sampled value's rank correlation with a variable's end value, strongest first."""
    rows: list[dict[str, Any]] = []
    for k in sorted(uncertain):
        rho = spearman([d[k] for d in kept_draws], finals)
        rows.append({"target_id": k, "label": model.labels.get(k, k), "rho": None if rho is None else _r(rho)})
    rows.sort(key=lambda r: -abs(r["rho"] or 0.0))
    return rows


def _parameter_rows(model: SDModel, base: SDModel, uncertain: dict[str, ParameterUncertainty],
                    kept_draws: list[dict[str, float]]) -> list[dict[str, Any]]:
    parameters = []
    for k in sorted(uncertain, key=lambda x: model.labels.get(x, x)):
        spec = uncertain[k]
        values = [d[k] for d in kept_draws]
        parameters.append(
            {
                "target_id": k,
                "label": model.labels.get(k, k),
                "attribute": "constant" if k in base.constants else "initial_value",
                "units": model.unit_text.get(k, ""),
                "baseline_value": _r(baseline_value(base, k)),
                "distribution": spec.distribution,
                "params": spec.params,
                "reason": spec.rationale,
                "origin": spec.origin,
                "checked": spec.checked is not None,
                "source_id": spec.source_id,
                "sampled": {"min": _r(min(values)), "mean": _r(sum(values) / len(values)), "max": _r(max(values))},
            }
        )
    return parameters


def monte_carlo(
    model: SDModel,
    specs: dict[str, ParameterUncertainty],
    *,
    runs: int = DEFAULT_RUNS,
    seed: int = DEFAULT_SEED,
    sampling: str = "lhs",
    variables: list[str] | None = None,
    scenario: SDScenario | None = None,
    max_seconds: float = 60.0,
    thresholds: list[str] | None = None,
) -> dict[str, Any]:
    """Run ``runs`` sampled simulations and summarise the chosen variables as percentile bands.

    ``thresholds``: each 'Variable < value [units] [at T]' (or >, <=, >=) is answered with the share of the
    runs that meet it at T (the end of the run when no time is given). A variable a threshold names is
    followed too."""
    if not 2 <= runs <= MAX_RUNS:
        raise ValueError(f"runs must be between 2 and {MAX_RUNS}")
    base, uncertain, skipped = _uncertain(model, specs, scenario)
    var_ids = resolve_variables(base, variables)

    reference = simulate(base)
    if not reference.success:
        raise ValueError(f"the baseline run failed before sampling: {reference.message}")
    asked = resolve_thresholds(base, thresholds, list(reference.times), reference.units)
    var_ids = list(dict.fromkeys([*var_ids, *(t["variable"] for t in asked)]))
    n_times = len(reference.times)
    started = time.perf_counter()
    draws = mc.draw(series_problem(base, uncertain, var_ids, n_times), runs, seed=seed, sampling=sampling)
    collected, kept_draws, failures = _run_draws(base, draws, var_ids, n_times, max_seconds, uncertain)

    idx = _thin(n_times)
    bands: dict[str, Any] = {}
    end: dict[str, Any] = {}
    influence: dict[str, list[dict[str, Any]]] = {}
    for v in var_ids:
        bands[v], end[v] = _band(collected[v], idx, reference.series[v])
        influence[v] = _influence(model, uncertain, kept_draws, [row[-1] for row in collected[v]])
    parameters = _parameter_rows(model, base, uncertain, kept_draws)

    return {
        "times": [_r(reference.times[t]) for t in idx],
        "time_units": reference.time_units,
        "labels": {**{v: model.labels[v] for v in var_ids}, **{k: model.labels.get(k, k) for k in uncertain}},
        "units": {v: reference.units[v] for v in var_ids},
        "roles": {v: model.roles[v] for v in var_ids},
        "variables": var_ids,
        "runs": runs,
        "succeeded": len(kept_draws),
        "failed": len(failures),
        "failure_examples": failures[:3],
        "seed": seed,
        "sampling": sampling,
        "method": reference.method,
        "algorithm": reference.algorithm,
        "library_version": reference.library_version,
        "settings": reference.settings,
        "scenario": scenario.name if scenario else None,
        "parameters": parameters,
        "skipped_parameters": skipped,
        "bands": bands,
        "end": end,
        "influence": influence,
        **({"thresholds": _threshold_rows(asked, collected, list(reference.times))} if asked else {}),
        "seconds": round(time.perf_counter() - started, 3),
    }


def describe_end(payload: dict[str, Any], v: str) -> str:
    """'PM2.5 Load at t=10: median 118, 95% of runs 96.2–131 tonne'."""
    e = payload["end"][v]
    t = payload["times"][-1] if payload["times"] else math.nan
    return (
        f"{payload['labels'][v]} at {t:g} {payload['time_units']}: median {e['p50']:.4g}, "
        f"95% of runs {e['p2.5']:.4g}–{e['p97.5']:.4g} {payload['units'][v]}"
    )


# ── comparing options under uncertainty ──────────────────────────────


def compare_options(
    model: SDModel,
    specs: dict[str, ParameterUncertainty],
    options: list[SDScenario],
    *,
    variable: str,
    metric: str = "final",
    runs: int = DEFAULT_RUNS,
    seed: int = DEFAULT_SEED,
    sampling: str = "lhs",
    max_seconds: float = 60.0,
    reference: str | None = None,
    thresholds: list[str] | None = None,
) -> dict[str, Any]:
    """Run the baseline and every option on the SAME sampled draws and compare one result metric.

    Common random numbers: draw *i* of every option uses the same sampled values (a value an option
    fixes is the option's), so the difference between two options is measured draw by draw — the
    spread of that paired difference is far narrower, and more honest, than comparing two
    independent bands. Reports each option's metric (median, 95% of draws, the central-value run) and
    its paired difference from its **reference**, with the share of draws where it is lower or higher.

    The reference is explicit on every row. ``reference`` names one arm (``"baseline"`` or a compared
    scenario) for every row; left out, an option that ``extends`` a compared scenario is measured
    against that parent (delayed vs undelayed), every other option against the baseline. A row whose
    reference isn't the baseline also carries ``vs_baseline``. ``warnings`` flags comparisons likely
    to be misread (an option whose parent wasn't compared).

    ``thresholds`` ('Variable < value [units] [at T]', or >, <=, >=) adds to each row the share of the draws
    in which that option meets each, and, against its reference, the paired difference in that share
    (:func:`_option_thresholds`).
    """
    from latris.operations.sd_sensitivity import metric_label, metric_units, parse_metric

    if not 2 <= runs <= MAX_RUNS:
        raise ValueError(f"runs must be between 2 and {MAX_RUNS}")
    if not options:
        raise ValueError("name at least one saved scenario to compare with the baseline")
    kind, at = parse_metric(metric)
    (vid,) = resolve_variables(model, [variable])
    uncertain = {k: v for k, v in specs.items() if k in model.constants or k in model.stock_units}
    if not uncertain:
        raise ValueError(
            "no uncertain values to sample — give constants or initial values a range first (set_uncertainty)"
        )
    arms = [("baseline", model, set())] + [
        (sc.name, apply_overrides(model, sc.overrides), {o.target_id for o in sc.overrides}) for sc in options
    ]
    ref_run = simulate(model)
    if not ref_run.success:
        raise ValueError(f"the baseline run failed before sampling: {ref_run.message}")
    asked = resolve_thresholds(model, thresholds, list(ref_run.times), ref_run.units)

    def outcome(m: SDModel) -> dict[str, Any]:
        return _arm_outcome(m, vid, kind, at, asked)

    central = {name: outcome(m)["metric"] for name, m, _ in arms}

    def options_at(draw: dict[str, Any]) -> dict[str, Any]:  # every option on one draw (common random numbers)
        return {name: outcome(_with_draw(m, {k: v for k, v in draw.items() if k not in fixed}))
                for name, m, fixed in arms}

    keys = sorted(uncertain)
    prob = Problem(keys, {k: model.labels.get(k, k) for k in keys}, uncertain,
                   {k: baseline_value(model, k) for k in keys}, options_at, "baseline")
    failures: list[str] = []
    started = time.perf_counter()
    _, got = mc.evaluate(prob, mc.draw(prob, runs, seed=seed, sampling=sampling), skip=(EquationError, ValueError),
                         max_seconds=max_seconds, failures=failures,
                         too_slow=f"{len(arms)} options each; use fewer runs, a larger dt, or method euler")
    outcomes: dict[str, list[dict[str, Any]]] = {name: got.get(name, []) for name, _, _ in arms}
    per_arm = {name: [o["metric"] for o in got_] for name, got_ in outcomes.items()}
    kept = len(per_arm["baseline"])
    if kept < max(2, runs // 2):
        detail = f" First error: {failures[0]}" if failures else ""
        raise ValueError(f"only {kept} of {runs} draws succeeded; the sampled ranges break the model.{detail}")

    references, warnings, reference = _references(options, reference)
    parents = {sc.name: sc.extends for sc in options if sc.extends}
    rows = [_option_row(name, central[name], per_arm, outcomes, references.get(name), parents.get(name), asked,
                        list(ref_run.times)) for name, _, _ in arms]
    units = metric_units(kind, ref_run.units[vid], ref_run.time_units)
    return {
        "variable": vid,
        "label": model.labels[vid],
        "metric": kind,
        "at": at,
        "metric_label": metric_label(kind, at, ref_run.time_units),
        "units": units,
        "time_units": ref_run.time_units,
        "options": rows,
        "scenarios": [sc.name for sc in options],
        "reference": reference,
        **({"thresholds": [t["asked"] for t in asked], "labels": {t["variable"]: model.labels[t["variable"]]
                                                                  for t in asked},
            "threshold_units": {t["variable"]: ref_run.units[t["variable"]] for t in asked}} if asked else {}),
        "warnings": warnings,
        "uncertain": sorted(model.labels.get(k, k) for k in uncertain),
        "runs": runs,
        "succeeded": kept,
        "failed": len(failures),
        "failure_examples": failures[:3],
        "seed": seed,
        "sampling": sampling,
        "method": ref_run.method,
        "algorithm": ref_run.algorithm,
        "library_version": ref_run.library_version,
        "settings": ref_run.settings,
        "seconds": round(time.perf_counter() - started, 3),
    }


def _spread(xs: list[float]) -> dict[str, float]:
    ys = sorted(xs)
    return {"p2.5": _r(percentile(ys, 2.5)), "p50": _r(percentile(ys, 50)), "p97.5": _r(percentile(ys, 97.5)),
            "mean": _r(sum(ys) / len(ys))}


def _paired(xs: list[float], ref: list[float]) -> dict[str, float]:
    diffs = [x - b for x, b in zip(xs, ref, strict=True)]
    return {
        **_spread(diffs),
        "share_lower": _r(sum(d < 0 for d in diffs) / len(diffs)),
        "share_higher": _r(sum(d > 0 for d in diffs) / len(diffs)),
    }


def _option_row(name: str, central: float, per_arm: dict[str, list[float]],
                outcomes: dict[str, list[dict[str, Any]]], ref: str | None, parent: str | None,
                asked: list[dict[str, Any]], times: list[float]) -> dict[str, Any]:
    """One option's row: its metric's spread over the draws, its paired difference from its reference (and
    from the baseline, when that isn't its reference), its thresholds, and the scenario it extends."""
    xs = per_arm[name]
    row: dict[str, Any] = {"name": name, "central": _r(central), **_spread(xs)}
    if ref is not None:
        row["reference"] = ref
        row["difference"] = _paired(xs, per_arm[ref])
        if ref != "baseline":
            row["vs_baseline"] = _paired(xs, per_arm["baseline"])
    if asked:
        row["thresholds"] = _option_thresholds(asked, outcomes[name], outcomes[ref] if ref else None, times)
    if parent:
        row["extends"] = parent
    return row


def _arm_outcome(m: SDModel, vid: str, kind: str, at: float | None, asked: list[dict[str, Any]]) -> dict[str, Any]:
    """One arm's run on one draw: the compared metric, and the value each threshold reads (by its place)."""
    from latris.operations.sd_sensitivity import measure

    res = simulate(m)
    if not res.success:
        raise EquationError(res.message)
    return {"metric": measure(res.times, res.series[vid], kind, at),
            "thresholds": [res.series[t["variable"]][t["index"]] for t in asked]}


def _option_thresholds(asked: list[dict[str, Any]], mine: list[dict[str, Any]],
                       ref: list[dict[str, Any]] | None, times: list[float]) -> list[dict[str, Any]]:
    """For one option, the share of the draws that meet each threshold, with its binomial standard error;
    and, when it has a reference, the paired difference from the reference's share (``difference``, in
    shares) with its standard error, sqrt(var(d)/n) over the per-draw differences d ∈ {−1, 0, 1}. Pairing
    the draws makes that error far smaller than two independent shares' would be."""
    rows = []
    for i, t in enumerate(asked):
        values = [o["thresholds"][i] for o in mine]
        met, share, se = mc.share_meeting(values, t["op"], t["value"])
        row = {"asked": t["asked"], "variable": t["variable"], "op": t["op"], "value": _r(t["value"]),
               "at": _r(times[t["index"]]), "met": met, "runs": len(values), "share": _r(share), "se": _r(se)}
        if ref is not None:
            meets = mc.MEETS[t["op"]]
            d = [int(meets(a, t["value"])) - int(meets(o["thresholds"][i], t["value"]))
                 for a, o in zip(values, ref, strict=True)]
            mean = sum(d) / len(d)
            var = sum((x - mean) ** 2 for x in d) / len(d)
            row["difference"] = _r(mean)
            row["difference_se"] = _r(math.sqrt(var / len(d)))
        rows.append(row)
    return rows


def describe_option_threshold(p: dict[str, Any], row: dict[str, Any], t: dict[str, Any]) -> str:
    """'Water < 60 liter at 10 years: 83% of draws (50 of 60; ±4.8 points); 30 points higher than the baseline
    (±5.9)'."""
    v = t["variable"]
    units = p.get("threshold_units", {}).get(v, "")
    head = (f"{p['labels'][v]} {t['op']} {t['value']:g}{' ' + units if units else ''} at {t['at']:g} "
            f"{p['time_units']}: {t['share']:.0%} of draws ({t['met']} of {t['runs']}; ±{t['se'] * 100:.1f} points)")
    if "difference" in t:
        pts = t["difference"] * 100
        size = f"{abs(pts):.0f} points {'higher' if pts > 0 else 'lower'} than" if pts else "the same share as"
        head += f"; {size} {arm_label(row.get('reference', 'baseline'))} (±{t['difference_se'] * 100:.1f})"
    return head


def describe_option(p: dict[str, Any], row: dict[str, Any]) -> str:
    """One self-contained claim: the option, the result and metric, the value, the reference it is measured
    against with the sign spelled out, and the world it holds in, e.g.

    'Programme delayed 1 year — Bloom Weeks, total over the run: 48 week (95% of draws 40–57); vs Programme:
    31 week higher in the median draw (95% of draws: +22 to +40), lower in 0% of draws, higher in 100%;
    in every run: Internal Share=0.7'."""
    u = p["units"]
    name = "Baseline (no scenario changes)" if row["name"] == "baseline" else row["name"]
    head = (f"{name} — {p['label']}, {p['metric_label']}: {row['p50']:.4g} {u} "
            f"(95% of draws {row['p2.5']:.4g}–{row['p97.5']:.4g})")
    d = row.get("difference")
    if d:
        ref = row.get("reference", "baseline")
        word = "lower" if d["p50"] < 0 else "higher" if d["p50"] > 0 else "no different"
        size = f"{abs(d['p50']):.4g} {u} {word}" if d["p50"] else "no different"
        head += (f"; vs {arm_label(ref)}: {size} in the median draw "
                 f"(95% of draws: {d['p2.5']:+.4g} to {d['p97.5']:+.4g}), {_share(d)}")
        b = row.get("vs_baseline")
        if b:
            bword = "lower" if b["p50"] < 0 else "higher" if b["p50"] > 0 else "no different"
            head += f"; vs the baseline: {abs(b['p50']):.4g} {u} {bword} in the median draw"
    for t in row.get("thresholds") or []:
        head += "; " + describe_option_threshold(p, row, t)
    world = p.get("world")
    if world:
        head += f"; in every run: {', '.join(world)}"
    return head
