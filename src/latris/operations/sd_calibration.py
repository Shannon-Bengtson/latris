"""Calibrating a system dynamics model to data — which constants and starting values make the run match what was
observed?

Least squares (``scipy.optimize.least_squares``): the chosen constants and stocks' starting values are moved,
from the values they have, until the model's series come as close as they can to the dataset's columns at its
time points. Each observed series counts equally on the chosen scale:

- ``linear``: the residual is model − observed, in the variable's units;
- ``log``: the residual is log(model) − log(observed), a relative error — the least-squares form of
  lognormal errors, the usual choice for populations and other positive counts (Carpenter 2018).

Standard errors come from the Jacobian at the fit (s² (JᵀJ)⁻¹, s² the residual variance on the fitting scale),
so the 95% intervals are local, normal approximations. The checks are the substance: too few points for the
parameters, a value at its bound, two parameters the data can't tell apart (correlation ≥ 0.95), a series the
fit leaves far off — each is a caution with the result.

Provenance: a value a person elicited or verified isn't fitted; asked to, the fit refuses and says so. The fit is
recorded as a result, and applying it (``apply_fit``) writes each estimate as ``data-derived``, citing that run.
A fitted value keeps the sign of its starting value, so a rate can't turn negative to chase noise; one that
starts at exactly 0 has no sign to keep and is free to go either way.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Literal

from latris.operations._resolve import resolve_entity
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import Substrate

MODEL_TYPE = "sd"
Scale = Literal["linear", "log"]
PROTECTED_ORIGINS = {"human-elicited"}
CORRELATED = 0.95  # parameters the data can't tell apart
FAILED = 1e6  # residual for a run that fails (the optimiser backs away from it)

ASSUMPTIONS = (
    "The model's structure is right: its equations, not just its numbers, describe how the system works.",
    "The values not fitted are right; a fitted value is only as good as the ones held fixed.",
    "The errors are independent from one time point to the next and similar in size on the fitting scale "
    "(absolute for linear, relative for log); the intervals are local approximations around the best fit.",
)


class CalibrationError(ValueError):
    """The fit can't be made as asked; the message says why and what would fix it."""


def _parameters(paths, model, substrate, fit: list[str]) -> list[dict[str, Any]]:
    from latris.operations import sd as sd_ops

    if not fit:
        raise CalibrationError("say which constants or stocks' starting values to fit (--fit NAME)")
    stored = {e.target_id: e for e in [*sd_ops.get_constants(root=paths.root).entries,
                                        *sd_ops.get_stocks(root=paths.root).entries]}
    out: list[dict[str, Any]] = []
    for name in fit:
        ent = resolve_entity(name, substrate.entities)
        if ent.id in model.constants:
            q = model.constants[ent.id]
            kind, start, units = "constant", float(q.magnitude), str(q.units)
        elif ent.id in model.stock_units:
            kind, start, units = "initial", float(model.initial[ent.id]), str(model.stock_units[ent.id])
        else:
            raise CalibrationError(f"{ent.label} is neither a constant nor a stock; only constants and stocks' "
                                   "starting values can be fitted")
        entry = stored.get(ent.id)
        if entry is not None and (entry.origin in PROTECTED_ORIGINS or entry.checked is not None):
            who = "elicited" if entry.origin in PROTECTED_ORIGINS else "verified by a person"
            raise CalibrationError(f"{ent.label}'s value was {who}, so the fit leaves it alone; take it out of --fit "
                                   "(or change its provenance first if it should be fitted)")
        if any(p["id"] == ent.id for p in out):
            raise CalibrationError(f"{ent.label} is listed twice")
        out.append({"id": ent.id, "name": ent.label, "kind": kind, "start": start,
                    "units": model.unit_text.get(ent.id) or units})
    return out


def _observed(df, model, substrate, time: str, columns: dict[str, str],
              bound: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Each observed series: the model variable, the dataset column, and its (time, value) points.

    The columns a caller names are the ones observed. With none named: every stock or variable bound to a
    column of this data (``bound``: factor id → binding, ``operations/bindings.py``) is observed from that
    column, and every other one with a column named like it from that."""
    import pandas as pd

    if time not in df.columns:
        raise CalibrationError(f"the dataset has no column {time!r} (time)")
    variables = [*model.stocks, *model.order]
    if columns:
        pairs = []
        for label, col in columns.items():
            ent = resolve_entity(label, substrate.entities)
            if ent.id not in variables:
                raise CalibrationError(f"{ent.label} isn't a stock or variable the model computes")
            if col not in df.columns:
                raise CalibrationError(f"the dataset has no column {col!r} (for {ent.label})")
            pairs.append((ent.id, col))
    else:
        by_name = {c.strip().casefold(): c for c in df.columns if c != time}
        bound = {v: b for v, b in (bound or {}).items() if v in variables}
        for v, binding in bound.items():
            if binding.column not in df.columns:
                raise CalibrationError(f"{model.labels[v]} is bound to column {binding.column!r}, which the data "
                                       "no longer has: bind it again (`latris data bind`) or map it with --column")
        pairs = [(v, bound[v].column) if v in bound else (v, by_name[model.labels[v].casefold()])
                 for v in variables
                 if v in bound or (v not in model.hidden and model.labels[v].casefold() in by_name)]
        if not pairs:
            raise CalibrationError("no dataset column is named like a model variable; map them with --column "
                                   "'Variable=column'")
    out = []
    for vid, col in pairs:
        part = df[[time, col]].dropna()
        if part.empty:
            raise CalibrationError(f"{col!r} has no observations: every row is empty there or in {time!r}")
        if not (pd.api.types.is_numeric_dtype(part[time]) and pd.api.types.is_numeric_dtype(part[col])):
            raise CalibrationError(f"the time column and {col!r} must hold numbers")
        part = part.sort_values(time, kind="stable")  # rows in any order
        out.append({"id": vid, "name": model.labels[vid], "column": col,
                    "t": part[time].to_numpy(dtype=float), "y": part[col].to_numpy(dtype=float)})
    return out


def _residuals(model, params, series, scale: Scale):
    """A function of the fitted values giving every residual, and one giving the model at the data's times."""
    import numpy as np

    from latris.operations import sd_inference
    from latris.operations.units import Quantity

    def run(x) -> list[Any] | None:
        constants = {p["id"]: Quantity(float(v), model.constants[p["id"]].units)
                     for p, v in zip(params, x, strict=True) if p["kind"] == "constant"}
        initial = {p["id"]: float(v) for p, v in zip(params, x, strict=True) if p["kind"] == "initial"}
        try:
            result = sd_inference.simulate(sd_inference.with_values(model, constants=constants, initial=initial))
        except ValueError:
            return None
        if not result.success:
            return None
        times = np.asarray(result.times, dtype=float)
        return [np.interp(s["t"], times, np.asarray(result.series[s["id"]], dtype=float)) for s in series]

    def residuals(x):
        fitted = run(x)
        if fitted is None:
            return np.full(sum(len(s["y"]) for s in series), FAILED)
        if scale == "log":
            parts = [np.log(np.maximum(f, 1e-300)) - np.log(s["y"]) for f, s in zip(fitted, series, strict=True)]
        else:
            parts = [f - s["y"] for f, s in zip(fitted, series, strict=True)]
        return np.concatenate(parts)

    return residuals, run


def _check_data(model, series, scale: Scale, n_params: int, warnings: list[str]) -> None:
    st = model.settings
    for s in series:
        if s["t"].min() < st.initial_time - 1e-9 or s["t"].max() > st.final_time + 1e-9:
            raise CalibrationError(f"{s['column']} has observations from {s['t'].min():g} to {s['t'].max():g}, "
                                   f"outside the run ({st.initial_time:g} to {st.final_time:g}); set the clock "
                                   "to cover them")
        if scale == "log" and (s["y"] <= 0).any():
            raise CalibrationError(f"{s['column']} has values of zero or less, which a log-scale fit can't use; "
                                   "fit on the linear scale")
    n = sum(len(s["y"]) for s in series)
    if n <= n_params:
        raise CalibrationError(f"{n} observations can't fit {n_params} values; fit fewer or add data")
    if n < 3 * n_params:
        warnings.append(f"only {n} observations for {n_params} fitted values; the estimates and their intervals "
                        "are fragile")
    gaps = [b - a for s in series for a, b in zip(s["t"], s["t"][1:], strict=False) if b > a]
    interval = st.saveper or st.dt
    if gaps and interval > min(gaps) + 1e-12:
        warnings.append(f"the model saves every {interval:g} {st.time_units} but the data are as close as "
                        f"{min(gaps):g} apart, so the model is interpolated between saved points; save more often")


def _uncertainty(res, params, warnings: list[str]) -> None:
    """Standard errors and intervals from the Jacobian at the fit; cautions for bounds and confounded values."""
    import numpy as np

    J = res.jac
    dof = len(res.fun) - len(params)
    s2 = float(2 * res.cost / dof)
    try:
        cov = s2 * np.linalg.inv(J.T @ J)
    except np.linalg.LinAlgError:
        cov = np.full((len(params),) * 2, np.nan)
        warnings.append("the fitted values can't all be told apart from the data (the fit is singular), so they "
                        "have no standard errors")
    se = np.sqrt(np.clip(np.diag(cov), 0, None))
    for p, v, e, at_bound in zip(params, res.x, se, res.active_mask != 0, strict=True):
        # A singular fit has no standard error: None, not NaN, which JSON can't carry (#190).
        known = bool(np.isfinite(e))
        p.update(estimate=float(v), se=float(e) if known else None,
                 ci_low=float(v - 1.959963984540054 * e) if known else None,
                 ci_high=float(v + 1.959963984540054 * e) if known else None)
        if at_bound:
            warnings.append(f"{p['name']} stopped at zero, the edge of its allowed range; the data may want it "
                            "to change sign, or the model may be missing something")
    if len(params) > 1 and np.isfinite(cov).all():
        d = np.sqrt(np.diag(cov))
        corr = cov / np.outer(d, d)
        for i in range(len(params)):
            for j in range(i + 1, len(params)):
                if abs(corr[i, j]) >= CORRELATED:
                    warnings.append(f"{params[i]['name']} and {params[j]['name']} are correlated {corr[i, j]:+.2f} "
                                    "in the fit: the data barely tell them apart")


def calibrate(
    dataset: str,
    *,
    time: str,
    fit: list[str],
    columns: dict[str, str] | None = None,
    scale: Scale = "linear",
    until: float | None = None,
    only_times: set[float] | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Fit ``fit`` (constants or stocks' starting values, by label) to ``dataset`` (no writes).

    ``until``: fit on the rows up to this time only (a test against data holds the later rows out).
    ``only_times``: fit on the rows at these times only (the training rows of any other split).

    ``time`` is the dataset's time column, on the model's clock. ``columns`` maps model variables to dataset
    columns; by default every stock or variable with a column named like it is observed. ``scale``: ``linear``
    or ``log`` (see the module docstring).
    """
    import numpy as np
    import scipy
    from scipy.optimize import least_squares

    from latris.operations import data_access
    from latris.operations import sd as sd_ops

    if scale not in ("linear", "log"):
        raise CalibrationError(f"scale {scale!r}: use linear or log")
    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    model = sd_ops.compile_project(root=paths.root)
    params = _parameters(paths, model, substrate, fit)
    loaded = data_access.load(dataset, paths)
    df = loaded.table
    if until is not None:
        if time not in df.columns:
            raise CalibrationError(f"the dataset has no column {time!r} (time)")
        df = df[df[time] <= until]
    if only_times is not None:
        if time not in df.columns:
            raise CalibrationError(f"the dataset has no column {time!r} (time)")
        df = df[df[time].astype(float).isin(only_times)]
    from latris.operations import _bindings as binding_ops

    bound = {} if columns else binding_ops.bound(paths, loaded.ref)
    series = _observed(df, model, substrate, time, columns or {}, bound)
    read_bound = {s["id"]: bound[s["id"]] for s in series if s["id"] in bound}
    warnings: list[str] = []
    for vid, binding in read_bound.items():
        own = (model.unit_text.get(vid) or "").strip()
        if binding.units and own and binding.units.strip() != own:
            # a bound column is read as it is: said, so nobody takes it for converted
            warnings.append(f"{model.labels[vid]} is in {own} and its bound column {binding.column} in "
                            f"{binding.units}: the column is compared as it is, not converted")
    _check_data(model, series, scale, len(params), warnings)

    residuals, run = _residuals(model, params, series, scale)
    x0 = np.array([p["start"] for p in params])
    if (residuals(x0) == FAILED).all():
        raise CalibrationError("the model doesn't run with its current values; fix it before fitting")
    lower = np.where(x0 > 0, 0.0, -np.inf)  # a fitted value keeps its starting value's sign; one that starts
    upper = np.where(x0 < 0, 0.0, np.inf)  # at 0 has none, and is free to go either way
    res = least_squares(residuals, x0, bounds=(lower, upper), x_scale="jac", method="trf")
    _uncertainty(res, params, warnings)
    fitted = run(res.x)
    if fitted is None:
        raise CalibrationError("the model doesn't run with the fitted values")

    out_series = []
    for s, f in zip(series, fitted, strict=True):
        resid = (np.log(f) - np.log(s["y"])) if scale == "log" else (f - s["y"])
        ss_tot = float(((s["y"] - s["y"].mean()) ** 2).sum())
        r2 = 1 - float(((f - s["y"]) ** 2).sum()) / ss_tot if ss_tot > 0 else None
        out_series.append({"variable": s["name"], "column": s["column"], "n": int(len(s["y"])),
                           "rmse": float(math.sqrt((resid ** 2).mean())), "r2": r2,
                           "points": [{"time": float(t), "observed": float(o), "fitted": float(v)}
                                      for t, o, v in zip(s["t"], s["y"], f, strict=True)]})
        if r2 is not None and r2 < 0:
            warnings.append(f"the fit tracks {s['column']} worse than its own mean does (R² {r2:.2f})")
    if not res.success:
        warnings.append(f"the optimiser stopped without converging: {res.message}")
    return {
        "dataset": loaded.described(),
        "time": time, "scale": scale,
        "parameters": params,
        "series": out_series,
        # the variables whose column came from their binding, and which binding (operations/bindings.py)
        "bindings": binding_ops.used(read_bound, [s["id"] for s in series], model.labels),
        "n": int(len(res.fun)), "dof": int(len(res.fun) - len(params)),
        "sse": float(2 * res.cost), "converged": bool(res.success), "evaluations": int(res.nfev),
        "warnings": warnings,
        "assumptions": list(ASSUMPTIONS),
        "library_version": f"scipy {scipy.__version__}",
    }


def _g(x: float) -> str:
    return f"{x:.4g}"


def _ci(q: dict[str, Any]) -> str:
    """A fitted value's interval, or that it has none (a singular fit)."""
    if q["ci_low"] is None:
        return "no interval: the fit is singular"
    return f"95% CI {_g(q['ci_low'])} to {_g(q['ci_high'])}"


def describe(p: dict[str, Any]) -> str:
    fitted = ", ".join(f"{q['name']} {_g(q['estimate'])} ({_ci(q)})" for q in p["parameters"])
    observed = ", ".join(s["column"] for s in p["series"])
    return (f"Calibrated to {p['dataset']['name']} ({observed}; {p['n']} observations, {p['scale']} scale): "
            f"{fitted}")


def record(payload: dict[str, Any], *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result

    names = ",".join(sorted(q["name"] for q in payload["parameters"]))
    sha, run = record_result(
        kind="sd-calibration",
        key=f"sd-calibration|{payload['dataset']['id']}|{names}|{payload['scale']}",
        payload=payload,
        purpose="parameter-estimation",
        algorithm=f"least squares on the {payload['scale']} scale (trust region reflective), Jacobian standard "
                  "errors",
        library_version=payload["library_version"],
        summary=describe(payload),
        model_type=MODEL_TYPE,
        hyperparameters={"time": payload["time"], "scale": payload["scale"],
                         "fit": [q["name"] for q in payload["parameters"]],
                         "columns": {s["variable"]: s["column"] for s in payload["series"]},
                         **({"bindings": {b["factor"]: b["id"] for b in payload["bindings"]}}
                            if payload.get("bindings") else {})},
        input_dataset_ids=[payload["dataset"]["id"]],
        metrics={"n": payload["n"], "sse": payload["sse"]},
        affected_target_ids=[q["id"] for q in payload["parameters"]],
        # What it fits isn't what it reads: writing the estimates in (apply) mustn't age the fit.
        fitted={"constant": [q["id"] for q in payload["parameters"] if q["kind"] == "constant"],
                "initial_value": [q["id"] for q in payload["parameters"] if q["kind"] != "constant"]},
        commit_subject=f"Analysis: calibrate {names} to {payload['dataset']['name']}",
        root=root,
    )
    return sha, run.id


def run(
    dataset: str,
    *,
    time: str,
    fit: list[str],
    columns: dict[str, str] | None = None,
    scale: Scale = "linear",
    record_it: bool = True,
    apply: bool = False,
    root: Path | None = None,
) -> tuple[dict[str, Any], str | None]:
    """Calibrate, record the fit (``record_it``) and write its estimates into the model (``apply``): the whole
    of what the command, the route and a build spec do. Returns the payload (with ``run_id`` and ``applied``,
    the commits that wrote the estimates) and the recording commit."""
    if apply and not record_it:
        raise CalibrationError("applying the estimates cites the recorded fit, so the fit must be recorded")
    payload = calibrate(dataset, time=time, fit=fit, columns=columns, scale=scale, root=root)
    sha = None
    if record_it:
        sha, payload["run_id"] = record(payload, root=root)
        if apply:
            payload["applied"] = apply_fit(payload, payload["run_id"], root=root)
    return payload, sha


def apply_fit(payload: dict[str, Any], run_id: str, *, root: Path | None = None) -> list[str]:
    """Write each estimate as the model's value, ``data-derived``, citing the run that fitted it. Returns the
    commits."""
    from latris.operations import sd as sd_ops

    paths = require_project(root)
    shas = []
    for q in payload["parameters"]:
        if q["kind"] == "constant":
            current = next(e for e in sd_ops.get_constants(root=paths.root).entries if e.target_id == q["id"])
            _, sha = sd_ops.set_constant(q["id"], q["estimate"], current.units, origin="data-derived",
                                         source_id=run_id, root=paths.root)
        else:
            current_s = next(e for e in sd_ops.get_stocks(root=paths.root).entries if e.target_id == q["id"])
            _, sha = sd_ops.set_initial_value(q["id"], q["estimate"], current_s.units,
                                              non_negative=current_s.non_negative, origin="data-derived",
                                              source_id=run_id, root=paths.root)
        shas.append(sha)
    return shas
