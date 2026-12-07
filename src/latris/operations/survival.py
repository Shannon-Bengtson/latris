"""Survival extrapolation — fitting survival distributions to time-to-event data, for a Markov model's hazards.

A Markov model often needs a transition probability beyond the data that inform it: a trial follows people for
five years, the model runs for forty. The usual answer (NICE DSU TSD 14, Latimer 2011) is to fit parametric
survival distributions to the individual times, with censoring, compare them, and extrapolate the one that fits
and is plausible. Here:

- **Distributions**, in the same proportional-hazards form Markov hazards take (``schema/markov.py``): exponential
  H(t) = λt, Weibull λt^γ, Gompertz (λ/γ)(e^(γt) − 1).
- **A group** (a treatment arm, a prognostic group) enters as proportional hazards: the reference group has the
  hazard, each other group a hazard ratio — which a Markov strategy takes as ``hazard_ratio``.
- **Maximum likelihood** with right-censoring: Σ dᵢ log h(tᵢ) − H(tᵢ) (``scipy.optimize``), standard errors and
  covariance from the observed information (a numerical Hessian), on the log scale for the positive parameters.
- **Comparison**: log-likelihood, AIC and BIC, ranked by AIC; each fit against the Kaplan–Meier curve of each
  group over the follow-up; the median, and the survival each implies past the data — where distributions that
  fit the data alike can part company, which is the point of looking.

Applying a fit (``apply_fit``) writes the hazard on a Markov transition (and each group's ratio on a strategy),
``data-derived`` and citing the recorded fit; with ``ranges``, PSA ranges too, from the fit's own covariance:
lognormal on the log-scale parameters, normal on a Gompertz shape, with their correlations.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from latris.operations import ranges as rg
from latris.repo.project import require_project

MODEL_TYPE = "markov"
DISTRIBUTIONS = ("exponential", "weibull", "gompertz")
FEW_EVENTS = 20

ASSUMPTIONS = (
    "Censoring is independent of the event: people lost to follow-up had the same prospects as those still "
    "followed.",
    "The distribution's shape holds beyond the data, which the data can't show: the extrapolation is an assumption "
    "about the future, to be judged on clinical and external evidence, not only on AIC.",
    "Groups differ by a constant hazard ratio (proportional hazards).",
)


class SurvivalError(ValueError):
    """The fit can't be made as asked; the message says why and what would fix it."""


def _cumulative(dist: str, t: Any, lam: float, shape: float | None) -> Any:
    import numpy as np

    if dist == "exponential":
        return lam * t
    if dist == "weibull":
        return lam * t ** shape
    g = float(shape)  # type: ignore[arg-type]
    return lam * (np.expm1(g * t) / g if abs(g) > 1e-12 else t)


def _log_hazard(dist: str, t: Any, lam: float, shape: float | None) -> Any:
    import numpy as np

    if dist == "exponential":
        return np.full_like(t, math.log(lam))
    if dist == "weibull":
        k = float(shape)  # type: ignore[arg-type]
        return math.log(lam) + math.log(k) + (k - 1) * np.log(t)
    return math.log(lam) + float(shape) * t  # type: ignore[arg-type]


def _unpack(dist: str, x: Any, n_groups: int) -> tuple[float, float | None, Any]:
    """(rate, shape, log hazard ratios) from the optimiser's vector: log λ, then log γ (Weibull) or γ (Gompertz)."""
    lam = math.exp(x[0])
    k = 1
    shape = None
    if dist == "weibull":
        shape, k = math.exp(x[1]), 2
    elif dist == "gompertz":
        shape, k = float(x[1]), 2
    return lam, shape, x[k:k + n_groups]


def _negloglik(dist: str, t: Any, d: Any, Z: Any):  # noqa: ANN202
    import numpy as np

    def f(x) -> float:
        try:
            lam, shape, beta = _unpack(dist, x, Z.shape[1])
            eta = Z @ beta if Z.shape[1] else np.zeros_like(t)
            with np.errstate(over="ignore", invalid="ignore"):
                ll = d * (_log_hazard(dist, t, lam, shape) + eta) - _cumulative(dist, t, lam, shape) * np.exp(eta)
        except (ValueError, OverflowError):  # a rate or shape too small or large to hold: as bad as can be
            return 1e300
        total = float(ll.sum())
        return -total if math.isfinite(total) else 1e300

    return f


def _hessian(f, x) -> Any:  # noqa: ANN001
    """The negative log-likelihood's Hessian by central differences (the observed information)."""
    import numpy as np

    x = np.asarray(x, dtype=float)
    n = len(x)
    h = 1e-4 * np.maximum(1.0, np.abs(x))
    H = np.zeros((n, n))
    for i in range(n):
        for j in range(i, n):
            ei, ej = np.eye(n)[i] * h[i], np.eye(n)[j] * h[j]
            H[i, j] = H[j, i] = (f(x + ei + ej) - f(x + ei - ej) - f(x - ei + ej) + f(x - ei - ej)) / (4 * h[i] * h[j])
    return H


def _kaplan_meier(t: Any, d: Any) -> tuple[Any, Any]:
    """The Kaplan–Meier estimate at each distinct event time: (times, survival)."""
    import numpy as np

    times = np.unique(t[d == 1])
    surv, s = [], 1.0
    for u in times:
        at_risk = (t >= u).sum()
        s *= 1 - ((t == u) & (d == 1)).sum() / at_risk
        surv.append(s)
    return times, np.array(surv)


def _median(dist: str, lam: float, shape: float | None, hr: float) -> float | None:
    """The time at which survival is a half: H(t) = log 2 / HR (None if it never falls that far)."""
    target = math.log(2) / hr
    if dist == "exponential":
        return target / lam
    if dist == "weibull":
        return (target / lam) ** (1 / float(shape))  # type: ignore[arg-type]
    g = float(shape)  # type: ignore[arg-type]
    inner = 1 + g * target / lam
    return math.log(inner) / g if inner > 0 else None


def _number(v: Any) -> float | None:
    """``v`` as a float, or None where it isn't a finite number: JSON has no NaN (#190)."""
    v = float(v)
    return v if math.isfinite(v) else None


def _interval(x: float, se: Any, z: float, f: Any = float) -> list[float | None]:
    """The 95% interval ``f(x ± z·se)``, or two Nones when the fit gave no standard error."""
    if _number(se) is None:
        return [None, None]
    return [f(x - z * se), f(x + z * se)]


def _fit_one(dist: str, t: Any, d: Any, Z: Any, groups: list[str], warnings: list[str]) -> dict[str, Any]:
    import numpy as np
    from scipy.optimize import minimize

    f = _negloglik(dist, t, d, Z)
    rate0 = max(d.sum(), 0.5) / t.sum()
    x0 = [math.log(rate0)] + ([0.0] if dist == "weibull" else [0.01] if dist == "gompertz" else []) + [0.0] * Z.shape[1]
    res = minimize(f, x0, method="BFGS", options={"gtol": 1e-8, "maxiter": 2000})
    if not res.success:
        res = minimize(f, res.x, method="Nelder-Mead", options={"xatol": 1e-10, "fatol": 1e-10, "maxiter": 20000})
    names = ["log rate"] + (["log shape"] if dist == "weibull" else ["shape"] if dist == "gompertz" else [])
    names += [f"log hazard ratio, {g}" for g in groups[1:]]
    try:
        cov = np.linalg.inv(_hessian(f, res.x))
        se = np.sqrt(np.clip(np.diag(cov), 0, None))
    except np.linalg.LinAlgError:
        cov = np.full((len(res.x),) * 2, np.nan)
        se = np.full(len(res.x), np.nan)
        warnings.append(f"the {dist} fit's information matrix is singular, so it has no standard errors")
    lam, shape, beta = _unpack(dist, res.x, Z.shape[1])
    ll = -float(res.fun)
    k, n = len(res.x), len(t)
    z = 1.959963984540054
    out = {
        "distribution": dist, "rate": lam, "shape": shape,
        "rate_ci": _interval(res.x[0], se[0], z, math.exp),
        "hazard_ratios": {g: {"estimate": math.exp(b), **dict(zip(("ci_low", "ci_high"), _interval(b, s, z, math.exp),
                                                                  strict=True))}
                          for g, b, s in zip(groups[1:], beta, se[len(se) - len(groups) + 1:], strict=True)},
        "parameters": names, "estimates": [float(v) for v in res.x], "se": [_number(v) for v in se],
        "covariance": [[_number(v) for v in row] for row in cov],
        "loglik": ll, "aic": 2 * k - 2 * ll, "bic": k * math.log(n) - 2 * ll, "k": k,
        "converged": bool(res.success),
    }
    if dist == "weibull":
        out["shape_ci"] = _interval(res.x[1], se[1], z, math.exp)
        out["aft"] = {"scale": lam ** (-1 / shape), "coefficients": {g: -float(b) / shape for g, b in  # type: ignore[operator]
                                                                     zip(groups[1:], beta, strict=True)}}
    elif dist == "gompertz":
        out["shape_ci"] = _interval(res.x[1], se[1], z)
        if shape is not None and shape < 0:
            warnings.append(f"the Gompertz shape is negative ({shape:.3g}): its survival levels off above zero, so "
                            "it extrapolates that some never have the event (a cure fraction)")
    if not res.success:
        warnings.append(f"the {dist} fit didn't converge: {res.message}")
    return out


def _data(df, time: str, event: str, group: str | None, reference: str | None, warnings: list[str]):  # noqa: ANN001
    import numpy as np
    import pandas as pd

    if len({time, event, group or time}) < (3 if group else 2):
        raise SurvivalError("the time, event and group columns must be different columns")
    for col in (time, event, *([group] if group else [])):
        if col not in df.columns:
            raise SurvivalError(f"the dataset has no column {col!r}")
    frame = df[[time, event, *([group] if group else [])]].dropna()
    if not pd.api.types.is_numeric_dtype(frame[time]):
        raise SurvivalError(f"the time column {time!r} must hold numbers")
    ev = frame[event].astype(float) if pd.api.types.is_numeric_dtype(frame[event]) or frame[event].dtype == bool \
        else None
    if ev is None or not set(ev.unique()) <= {0.0, 1.0}:
        raise SurvivalError(f"the event column {event!r} must be 1 (the event happened) or 0 (censored)")
    keep = frame[time] > 0
    if (~keep).any():
        warnings.append(f"{int((~keep).sum())} row(s) with a time of zero or less left out")
    frame, ev = frame[keep], ev[keep]
    t, d = frame[time].to_numpy(dtype=float), ev.to_numpy(dtype=float)
    if d.sum() == 0:
        raise SurvivalError("no events in the data: nothing to fit a hazard to")
    if d.sum() < FEW_EVENTS:
        warnings.append(f"only {int(d.sum())} events; the fits, and above all their extrapolations, are fragile")
    groups = ["all"]
    Z = np.zeros((len(t), 0))
    g = None
    if group:
        g = frame[group].astype(str).to_numpy()
        levels = sorted(set(g))
        if reference is not None and reference not in levels:
            raise SurvivalError(f"no group is called {reference!r}; the groups are {', '.join(levels)}")
        if len(levels) < 2:
            raise SurvivalError(f"{group!r} has only one group")
        ref = reference or levels[0]
        groups = [ref, *[x for x in levels if x != ref]]
        for x in groups:
            if d[g == x].sum() == 0:
                raise SurvivalError(f"group {x!r} has no events; its hazard ratio can't be estimated")
        Z = np.column_stack([(g == x).astype(float) for x in groups[1:]])
    return t, d, g, groups, Z


def fit_survival(
    dataset: str,
    *,
    time: str,
    event: str,
    group: str | None = None,
    reference: str | None = None,
    distributions: list[str] | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Fit survival distributions to ``dataset`` (no writes): ``time`` is each person's time to the event or to
    censoring, ``event`` is 1 for the event and 0 for censored; ``group`` (optional) gives each group a hazard
    ratio against ``reference`` (default: the first group by name)."""
    import numpy as np
    import scipy

    from latris.operations import datasets as data_ops
    from latris.operations._data_engine import load_dataframe
    from latris.operations.estimation import _file_hash

    dists = list(distributions or DISTRIBUTIONS)
    unknown = [x for x in dists if x not in DISTRIBUTIONS]
    if unknown:
        raise SurvivalError(f"distribution {unknown[0]!r}: use {', '.join(DISTRIBUTIONS)}")
    paths = require_project(root)
    ds = data_ops.get_dataset(dataset, root=paths.root)
    file = paths.root / ds.location
    warnings: list[str] = []
    t, d, g, groups, Z = _data(load_dataframe(file), time, event, group, reference, warnings)
    if float(np.ptp(t)) == 0 and dists != ["exponential"]:  # one time for everybody: no shape to estimate
        if "exponential" not in dists:
            raise SurvivalError("every time in the data is the same, so a Weibull or Gompertz shape can't be "
                                "estimated; only the exponential can be fitted")
        warnings.append("every time in the data is the same, so only the exponential is fitted: a Weibull or "
                        "Gompertz shape can't be estimated")
        dists = ["exponential"]
    fits = [_fit_one(dist, t, d, Z, groups, warnings) for dist in dists]
    fits.sort(key=lambda f: f["aic"])
    best = fits[0]["aic"]
    for f in fits:
        f["delta_aic"] = f["aic"] - best
    horizon = float(t.max())
    checkpoints = sorted({round(x, 6) for x in (horizon * 0.25, horizon * 0.5, horizon * 0.75, horizon,
                                               horizon * 2, horizon * 4)})
    by_group = []
    for i, name in enumerate(groups):
        mask = (g == name) if g is not None else np.ones(len(t), dtype=bool)
        km_t, km_s = _kaplan_meier(t[mask], d[mask])
        row: dict[str, Any] = {"group": name, "n": int(mask.sum()), "events": int(d[mask].sum()),
                               "km": [{"time": float(a), "survival": float(b)}
                                      for a, b in zip(km_t, km_s, strict=True)],
                               "fits": {}}
        for f in fits:
            hr = 1.0 if i == 0 else f["hazard_ratios"][name]["estimate"]
            fitted = np.exp(-hr * _cumulative(f["distribution"], km_t, f["rate"], f["shape"]))
            row["fits"][f["distribution"]] = {
                "max_gap": float(np.abs(fitted - km_s).max()) if len(km_s) else None,
                "median": _median(f["distribution"], f["rate"], f["shape"], hr),
                "survival": {str(c): float(math.exp(-hr * _cumulative(f["distribution"], np.array(c), f["rate"],
                                                                     f["shape"]))) for c in checkpoints},
            }
        by_group.append(row)
    return {
        "dataset": {"id": ds.id, "name": ds.name, "location": ds.location, "sha256": _file_hash(file)},
        "time": time, "event": event, "group": group, "groups": groups, "reference": groups[0],
        "n": int(len(t)), "events": int(d.sum()), "time_at_risk": float(t.sum()), "follow_up": horizon,
        "checkpoints": checkpoints,
        "fits": fits, "best": fits[0]["distribution"], "by_group": by_group,
        "warnings": warnings, "assumptions": list(ASSUMPTIONS),
        "library_version": f"scipy {scipy.__version__}",
    }


def _g(x: float | None) -> str:
    return "—" if x is None else f"{x:.4g}"


def describe(p: dict[str, Any]) -> str:
    f = p["fits"][0]
    shape = f", shape {_g(f['shape'])}" if f["shape"] is not None else ""
    hrs = "; ".join(f"hazard ratio {g} {_g(v['estimate'])}" for g, v in f["hazard_ratios"].items())
    others = ", ".join(f"{x['distribution']} ΔAIC {x['delta_aic']:.1f}" for x in p["fits"][1:])
    return (f"Survival fitted to {p['dataset']['name']} ({p['events']} events in {p['n']}): best by AIC "
            f"{f['distribution']} (rate {_g(f['rate'])}{shape}" + (f"; {hrs}" if hrs else "") + ")"
            + (f"; {others}" if others else ""))


def record(payload: dict[str, Any], *, link_id: str | None = None, root: Path | None = None) -> tuple[str, str]:
    """Record the fits. ``link_id``: the transition the fit is written onto, whose hazards (the reference
    group's and each strategy's ratio) the fingerprint leaves out, so writing them doesn't age the fit."""
    from latris.operations.analysis_results import record_result

    key = f"markov-survival|{payload['dataset']['id']}|{payload['time']}|{payload['event']}|{payload['group'] or ''}"
    sha, run = record_result(
        kind="markov-survival",
        key=key,
        payload=payload,
        purpose="parameter-estimation",
        algorithm="parametric survival models by maximum likelihood with right-censoring (exponential, Weibull, "
                  "Gompertz; proportional hazards by group); observed-information standard errors; AIC",
        library_version=payload["library_version"],
        summary=describe(payload),
        model_type=MODEL_TYPE,
        hyperparameters={"time": payload["time"], "event": payload["event"], "group": payload["group"],
                         "reference": payload["reference"],
                         "distributions": [f["distribution"] for f in payload["fits"]]},
        input_dataset_ids=[payload["dataset"]["id"]],
        metrics={"n": payload["n"], "events": payload["events"], "best": payload["best"]},
        fitted={"hazard": [link_id]} if link_id else None,
        commit_subject=f"Analysis: survival fitted to {payload['dataset']['name']}",
        root=root,
    )
    return sha, run.id


def _lognormal(mu: float, sigma: float) -> dict[str, float]:
    """A lognormal whose log is N(mu, sigma²), as the mean and sd the PSA takes."""
    mean = math.exp(mu + sigma * sigma / 2)
    return {"mean": mean, "sd": mean * math.sqrt(math.expm1(sigma * sigma))}


def apply_fit(
    payload: dict[str, Any],
    run_id: str,
    link: str,
    *,
    distribution: str | None = None,
    strategies: dict[str, str] | None = None,
    ranges: bool = False,
    clock: str = "model",
    root: Path | None = None,
) -> list[str]:
    """Write a fitted distribution (default: the best by AIC) on the Markov transition ``link``, as
    ``data-derived`` citing ``run_id``; ``strategies`` maps a group to the strategy that takes its hazard ratio.
    With ``ranges``, PSA ranges from the fit's covariance too. ``clock`` "state": the hazard counts from entering
    the from-state (a tunnel state), as it should when the data's times start there. Returns the commits."""
    from latris.operations import markov

    paths = require_project(root)
    f = check_apply(payload, link, distribution=distribution, strategies=strategies, ranges=ranges, clock=clock,
                    root=paths.root)
    name = f["distribution"]
    strategies = strategies or {}
    shas = [markov.set_hazard(link, name, f["rate"], shape=f["shape"], clock=clock, origin="data-derived",
                              source_id=run_id,
                              notes=f"{name} fitted to {payload['dataset']['name']} (reference group "
                                    f"{payload['reference']})", root=paths.root)[1]]
    for g, strategy in strategies.items():
        shas.append(markov.set_hazard(link, strategy=strategy, hazard_ratio=f["hazard_ratios"][g]["estimate"],
                                      origin="data-derived", source_id=run_id,
                                      notes=f"hazard ratio of {g} against {payload['reference']}",
                                      root=paths.root)[1])
    if ranges:
        shas += _apply_ranges(payload, f, link, strategies, run_id, paths)
    return shas


def check_apply(payload: dict[str, Any], link: str, *, distribution: str | None = None,
                strategies: dict[str, str] | None = None, ranges: bool = False, clock: str = "model",
                root: Path | None = None) -> dict[str, Any]:
    """The fit that would be written, after checking that all of it can be: the link joins two states, the
    distribution was fitted, each group has a hazard ratio and each strategy is one, and (for ``ranges``) the fit
    has standard errors. Nothing is written, so a mistake can't leave the hazard half applied."""
    from latris.operations import markov

    paths = require_project(root)
    if clock not in ("model", "state"):
        raise SurvivalError(f"clock {clock!r}: use model (time since the start) or state (time in the state)")
    name = distribution or payload["best"]
    f = next((x for x in payload["fits"] if x["distribution"] == name), None)
    if f is None:
        raise SurvivalError(f"no {name} fit in this result")
    unknown = [g for g in (strategies or {}) if g not in f["hazard_ratios"]]
    if unknown:
        raise SurvivalError(f"{unknown[0]!r} isn't a group with a hazard ratio; the reference group "
                            f"({payload['reference']}) takes the hazard itself")
    markov._transition_edge(paths, link)
    for strategy in (strategies or {}).values():
        markov._strategy(paths, strategy)
    if ranges and not all(v is not None and math.isfinite(v) and v > 0 for v in f["se"]):
        raise SurvivalError(f"the {name} fit has no usable standard errors (the data don't pin its values down), "
                            "so it can't give ranges; apply it without them")
    return f


def run(
    dataset: str,
    *,
    time: str,
    event: str,
    group: str | None = None,
    reference: str | None = None,
    distributions: list[str] | None = None,
    record_it: bool = True,
    link: str | None = None,
    distribution: str | None = None,
    strategies: dict[str, str] | None = None,
    ranges: bool = False,
    clock: str = "model",
    root: Path | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Fit, record the fits (``record_it``) and, with ``link``, write one onto that transition: the whole of what
    the command, the route and a build spec do. What was asked to be written is checked before anything is
    recorded, and kept in the result (``apply``) so the analysis can be run again as it was. Returns the payload
    (with ``run_id`` and ``applied``, the commits that wrote the hazard) and the recording commit."""
    if link and not record_it:
        raise SurvivalError("writing the fit onto a link cites the recorded fit, so the fit must be recorded")
    if not link and (distribution or strategies or ranges or clock != "model"):
        raise SurvivalError("the distribution to write, strategies, ranges and clock say how to write the fit; "
                            "give the link to write it onto too")
    payload = fit_survival(dataset, time=time, event=event, group=group, reference=reference,
                           distributions=distributions, root=root)
    how: dict[str, Any] = {"distribution": distribution, "strategies": strategies or {}, "ranges": ranges,
                           "clock": clock}
    link_id = None
    if link:
        from latris.operations import markov

        check_apply(payload, link, root=root, **how)
        payload["apply"] = {"link": link, **how}
        link_id = markov._transition_edge(require_project(root), link)[0]
    sha = None
    if record_it:
        sha, payload["run_id"] = record(payload, link_id=link_id, root=root)
        if link:
            payload["applied"] = apply_fit(payload, payload["run_id"], link, root=root, **how)
    return payload, sha


def _apply_ranges(payload: dict[str, Any], f: dict[str, Any], link: str, strategies: dict[str, str], run_id: str,
                  paths) -> list[str]:  # noqa: ANN001
    """PSA ranges from the fit: each parameter's sampling distribution, and their rank correlations."""

    est, se, cov = f["estimates"], f["se"], f["covariance"]
    why = f"from the {f['distribution']} fit to {payload['dataset']['name']}"
    common = {"rationale": why, "source_id": run_id, "origin": "data-derived", "root": paths.root}
    slots: list[tuple[int, str, str | None]] = [(0, "rate", None)]
    shas = [rg.set_range("markov", link, "lognormal", _lognormal(est[0], se[0]), quantity="rate", **common)[1]]
    if f["distribution"] == "weibull":
        shas.append(rg.set_range("markov", link, "lognormal", _lognormal(est[1], se[1]), quantity="shape",
                                  **common)[1])
        slots.append((1, "shape", None))
    elif f["distribution"] == "gompertz":
        shas.append(rg.set_range("markov", link, "normal", {"mean": est[1], "sd": se[1]}, quantity="shape",
                                  **common)[1])
        slots.append((1, "shape", None))
    first = len(est) - len(f["hazard_ratios"])
    for j, g in enumerate(f["hazard_ratios"]):
        if g in strategies:
            i = first + j
            shas.append(rg.set_range("markov", link, "lognormal", _lognormal(est[i], se[i]),
                                      quantity="hazard_ratio", strategy=strategies[g], **common)[1])
            slots.append((i, "hazard_ratio", strategies[g]))
    pairs = []
    for a in range(len(slots)):
        for b in range(a + 1, len(slots)):
            (i, qa, sa), (j, qb, sb) = slots[a], slots[b]
            r = cov[i][j] / math.sqrt(cov[i][i] * cov[j][j])
            rho = 6 / math.pi * math.asin(r / 2)  # Spearman's rho of a bivariate normal
            if abs(rho) >= 0.01:
                pairs.append({"target": link, "other": link, "rho": round(rho, 4), "quantity": qa, "strategy": sa,
                              "other_quantity": qb, "other_strategy": sb})
    if pairs:
        shas.append(rg.set_correlations("markov", pairs, rationale=why, source_id=run_id, origin="data-derived",
                                         root=paths.root)[1])
    return shas
