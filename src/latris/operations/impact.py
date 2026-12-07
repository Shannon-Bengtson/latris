"""Impact estimation for a theory of change — did the outcome change when the intervention started?

Two quasi-experimental designs on a registered dataset, for one factor of the
theory of change (usually an outcome or the impact):

- **Interrupted time series** (no comparison group): segmented regression of
  the outcome on time, with the impact model chosen in advance — a step at the
  start, a change of slope after it, or both (Wagner et al. 2002; Bernal,
  Cummins & Gasparrini 2017, Figure 2). The effect at the last period is the
  gap between the fitted series and the pre-period trend projected forward.
  - *Linear* (the default): least squares with AR(1) errors (Prais & Winsten
    1954), so autocorrelation doesn't make the interval falsely narrow; the
    effect is a difference.
  - *Poisson* or *quasi-Poisson*, for counts: a log-linear model, with the log
    of an offset column (the population at risk) when given, so the outcome is
    a rate; the effect is a rate ratio. Quasi-Poisson scales the standard
    errors by the Pearson dispersion, for counts more variable than Poisson
    allows (Bhaskaran et al. 2013). Plain Poisson warns when they are.
  - *Seasonality*: optional Fourier terms, pairs of sine and cosine over a
    stated period (e.g. 12 for monthly data), in either family.
- **Difference-in-differences** (a comparison group): the change in the
  treated group minus the change in the comparison group, from
  ``y ~ treated + post + treated:post`` (Angrist & Pischke 2009). Before
  estimating, the pre-period trends of the two groups are compared — the
  design's central assumption is that they would have stayed parallel.

The validity guardrails are the substance: each design states what it assumes,
and the result carries a warning for each check that fails or can't be made
(too few periods, autocorrelation, diverging pre-trends, too few groups to
cluster, irregular time spacing). Rows are aggregated to one value per period
(per group, for DiD).
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from latris.operations._resolve import resolve_entity
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import Substrate

MODEL_TYPE = "theory_of_change"
MIN_PERIODS = 3  # per segment, to fit at all
ADVISED_PERIODS = 8  # per segment, for a stable ITS (Wagner et al. 2002)
MIN_CLUSTERS = 20  # groups needed for cluster-robust errors to be trusted
FAMILIES = ("linear", "poisson", "quasi_poisson")
IMPACT_MODELS = ("level_and_slope", "level", "slope")  # Bernal et al. (2017), Figure 2 (c), (a), (b)
OVERDISPERSED = 1.5  # Pearson chi-squared / df above which a plain Poisson model's interval is too narrow
AUTOCORRELATED = 0.3  # lag-1 residual correlation worth a caution

ITS_ASSUMPTIONS = (
    "Nothing else that affects the outcome changed at the same time as the intervention.",
    "Without the intervention, the pre-period trend would have continued in a straight line.",
    "How the outcome is measured, and who it is measured on, didn't change at the start.",
    "Seasonality, if any, is not confused with the change (the model has no seasonal terms).",
)
_IMPACT_FORMS = {
    "level_and_slope": "a step at the start and a change of slope after it",
    "level": "a step at the start, with no change of slope",
    "slope": "a change of slope from the start, with no step",
}


def its_assumptions(family: str = "linear", impact_model: str = "level_and_slope", seasons: int = 0,
                    period: float | None = None) -> list[str]:
    """What an interrupted time series estimate rests on, for the model as fitted."""
    out = list(ITS_ASSUMPTIONS[:3])
    if family != "linear":
        out[1] = "Without the intervention, the pre-period trend in the log of the rate would have continued."
    out.append(f"The intervention's effect has the form assumed in advance: {_IMPACT_FORMS[impact_model]}.")
    out.append(ITS_ASSUMPTIONS[3] if not seasons else
               f"The seasonal pattern is captured by {seasons} sine-cosine pair(s) over a period of {period:g} "
               "periods, and is the same before and after the start.")
    if family == "poisson":
        out.append("The counts vary as Poisson counts do around the fitted rate (variance equal to the mean).")
    elif family == "quasi_poisson":
        out.append("The counts' variance is proportional to the fitted rate (quasi-Poisson).")
    return out

DID_ASSUMPTIONS = (
    "Without the intervention, the treated and comparison groups would have changed in parallel.",
    "Nothing else that affects the outcome changed for one group and not the other at the start.",
    "The intervention didn't affect the comparison group (no spill-over), and group membership didn't change "
    "because of it.",
)


class ImpactError(ValueError):
    pass


def _times(series):
    """Numeric time values: numbers as they are, dates as days. Returns (values, is_date)."""
    import pandas as pd

    if pd.api.types.is_numeric_dtype(series):
        return series.astype(float), False
    parsed = pd.to_datetime(series, errors="coerce")
    if parsed.isna().any():
        bad = series[parsed.isna()].iloc[0]
        raise ImpactError(f"the time column has a value that is neither a number nor a date: {bad!r}")
    return (parsed - pd.Timestamp("1970-01-01")).dt.days.astype(float), True


def _at(value: str | float, is_date: bool) -> float:
    import pandas as pd

    if is_date:
        try:
            return float((pd.Timestamp(str(value)) - pd.Timestamp("1970-01-01")).days)
        except (ValueError, TypeError) as exc:
            raise ImpactError(f"the start {value!r} isn't a date, but the time column holds dates") from exc
    try:
        return float(value)
    except (ValueError, TypeError) as exc:
        raise ImpactError(f"the start {value!r} isn't a number, but the time column holds numbers") from exc


def _coef(res, term: str) -> dict[str, float]:
    ci = res.conf_int().loc[term]
    return {"estimate": float(res.params[term]), "se": float(res.bse[term]), "ci_low": float(ci.iloc[0]),
            "ci_high": float(ci.iloc[1]), "p": float(res.pvalues[term])}


def _contrast(res, weights: dict[str, float]) -> dict[str, float]:
    import numpy as np

    c = np.array([[weights.get(n, 0.0) for n in res.params.index]])
    t = res.t_test(c)
    ci = np.asarray(t.conf_int())[0]
    return {"estimate": float(np.asarray(t.effect).ravel()[0]), "se": float(np.asarray(t.sd).ravel()[0]),
            "ci_low": float(ci[0]), "ci_high": float(ci[1]), "p": float(np.asarray(t.pvalue).ravel()[0])}


def _spacing_warning(times) -> str | None:
    import numpy as np

    d = np.diff(np.sort(np.unique(times)))
    if len(d) and d.min() > 0 and d.max() / d.min() > 1.2:
        return ("the periods are unevenly spaced; the model treats each period as one step, so the trend is per "
                "period, not per unit of time")
    return None


def _lag1(resid) -> float:
    import numpy as np

    r = np.asarray(resid, dtype=float)
    return float(np.corrcoef(r[:-1], r[1:])[0, 1]) if len(r) > 2 and r.std() > 0 else 0.0


def _ratio(c: dict[str, float]) -> dict[str, float]:
    """A log-scale coefficient as a ratio; ``se`` stays on the log scale."""
    return {"estimate": math.exp(c["estimate"]), "se": c["se"], "ci_low": math.exp(c["ci_low"]),
            "ci_high": math.exp(c["ci_high"]), "p": c["p"]}


def _its_series(frame, warnings: list[str], count: bool):
    """One value per period (counts and offsets summed; otherwise the mean), and the offset if there is one."""
    has_offset = "off" in frame
    grouped = frame.groupby("t", sort=True)
    if (grouped.size() > 1).any():
        warnings.append(("several rows share a period; their counts are summed" + (" (and their offsets)" if
                         has_offset else "")) if count else "several rows share a period; each period's mean is used")
    s = grouped["y"].sum() if count else grouped["y"].mean()
    return s, (grouped["off"].sum().to_numpy(dtype=float) if has_offset else None)


def _its_design(s, impact_model: str, seasons: int, period: float | None):
    """The segmented-regression design: trend, the impact model's terms and any Fourier terms; the same design
    with the intervention's terms set to zero (the counterfactual); and the weights that read the effect at the
    last period."""
    import numpy as np
    import pandas as pd
    import statsmodels.api as sm

    post = s.index >= s.attrs["at"]
    k = np.arange(len(s), dtype=float)  # period number
    k0 = float(k[post][0])
    terms: dict[str, Any] = {"trend": k}
    if impact_model in ("level_and_slope", "level"):
        terms["level_change"] = post.astype(float)
    if impact_model in ("level_and_slope", "slope"):
        terms["slope_change"] = np.where(post, k - k0, 0.0)
    cycle = float(period or 1.0)
    for j in range(1, seasons + 1):  # Fourier terms (Bhaskaran et al. 2013); the phase is free, so k is enough
        if 2 * j != cycle:  # at half the period the sine is zero in every period: only the cosine is a term
            terms[f"season_sin_{j}"] = np.sin(2 * np.pi * j * k / cycle)
        terms[f"season_cos_{j}"] = np.cos(2 * np.pi * j * k / cycle)
    X = sm.add_constant(pd.DataFrame(terms), has_constant="add")
    weights = {t: w for t, w in (("level_change", 1.0), ("slope_change", float(k[-1]) - k0)) if t in X.columns}
    X_cf = X.copy()
    X_cf[list(weights)] = 0.0
    return post, X, X_cf, weights


def _fit_linear(y, X, X_cf, weights: dict[str, float], warnings: list[str]) -> dict[str, Any]:
    import statsmodels.api as sm
    from statsmodels.stats.stattools import durbin_watson

    ols = sm.OLS(y, X).fit()
    # Prais–Winsten-style AR(1) errors (iterated GLS): in simulation, with series this short it keeps the 95%
    # interval near its stated coverage with or without autocorrelation, where Newey–West errors fall well short.
    res = sm.GLSAR(y, X, rho=1).iterative_fit(maxiter=20)
    rho = float(res.model.rho[0])
    if abs(rho) >= AUTOCORRELATED and len(y) < 50:
        warnings.append(f"the residuals are autocorrelated (lag-1 correlation {rho:.2f}); the model allows for it, "
                        "but with fewer than 50 periods the interval is still likely somewhat too narrow")
    effect = _contrast(res, weights)
    cf = X_cf.to_numpy() @ res.params.to_numpy()
    return {
        "coef": lambda t: _coef(res, t), "effect": effect,
        "fitted": X.to_numpy() @ res.params.to_numpy(), "cf": cf,
        "relative": effect["estimate"] / float(cf[-1]) if float(cf[-1]) else None,
        "fit": {"r2": float(ols.rsquared)}, "ar1": rho, "durbin_watson": float(durbin_watson(ols.resid)),
        "se_type": f"GLS with AR(1) errors (lag-1 correlation {rho:.2f})",
    }


def _fit_count(y, off, X, X_cf, weights: dict[str, float], warnings: list[str], *, family: str,
               seasons: int) -> dict[str, Any]:
    import numpy as np
    import statsmodels.api as sm
    from statsmodels.stats.stattools import durbin_watson

    if (y < 0).any():
        raise ImpactError("a count model needs counts, and the outcome has negative values")
    if family == "poisson" and not np.allclose(y, np.round(y)):
        warnings.append("the outcome has values that aren't whole numbers; a Poisson model is for counts")
    if not y.any():
        raise ImpactError("every count is zero, so a count model has nothing to fit")
    log_off = np.log(off) if off is not None else None
    try:
        res = sm.GLM(y, X, family=sm.families.Poisson(), offset=log_off).fit(
            scale="X2" if family == "quasi_poisson" else None)
    except (ValueError, FloatingPointError, np.linalg.LinAlgError) as exc:
        raise ImpactError("the count model couldn't be fitted to these counts (too many zeros, or terms the data "
                          f"can't tell apart): {exc}") from None
    dispersion = float(res.pearson_chi2 / res.df_resid)
    if family == "poisson" and dispersion > OVERDISPERSED:
        warnings.append(f"the counts vary more than a Poisson model allows (dispersion {dispersion:.2f}), so its "
                        "interval is too narrow; quasi-Poisson allows for it")
    rho = _lag1(res.resid_pearson)
    if abs(rho) >= AUTOCORRELATED:
        warnings.append(f"the residuals are autocorrelated (lag-1 correlation {rho:.2f}), which the model doesn't "
                        "allow for, so the interval is likely too narrow" + ("" if seasons else
                                                                              "; seasonal terms may explain it"))
    effect = _ratio(_contrast(res, weights))
    return {
        "coef": lambda t: _ratio(_coef(res, t)), "effect": effect,
        "fitted": np.asarray(res.predict(X, offset=log_off), dtype=float),
        "cf": np.asarray(res.predict(X_cf, offset=log_off), dtype=float),
        "relative": effect["estimate"] - 1.0,
        "fit": {"dispersion": dispersion, "deviance": float(res.deviance)},
        "ar1": rho, "durbin_watson": float(durbin_watson(res.resid_pearson)),
        "se_type": ("Poisson maximum likelihood" if family == "poisson" else
                    f"quasi-Poisson (standard errors scaled by the Pearson dispersion, {dispersion:.2f})"),
    }


def _its(frame, warnings: list[str], *, family: str = "linear", impact_model: str = "level_and_slope",
         seasons: int = 0, period: float | None = None) -> dict[str, Any]:
    count = family != "linear"
    s, off = _its_series(frame, warnings, count)
    s.attrs["at"] = frame.attrs["at"]
    post = s.index >= s.attrs["at"]
    n_pre, n_post = int((~post).sum()), int(post.sum())
    if n_pre < MIN_PERIODS or n_post < MIN_PERIODS:
        raise ImpactError(f"an interrupted time series needs at least {MIN_PERIODS} periods before and after the "
                          f"start; there are {n_pre} before and {n_post} after")
    post, X, X_cf, weights = _its_design(s, impact_model, seasons, period)
    for n, when in ((n_pre, "before"), (n_post, "after")):
        if n < ADVISED_PERIODS:
            warnings.append(f"only {n} period(s) {when} the start; at least {ADVISED_PERIODS} on each side are "
                            "advised for a stable trend")
    y = s.to_numpy(dtype=float)
    f = (_fit_count(y, off, X, X_cf, weights, warnings, family=family, seasons=seasons) if count
         else _fit_linear(y, X, X_cf, weights, warnings))
    coef = f["coef"]
    return {
        "family": family, "impact_model": impact_model, "seasons": seasons, "period": period,
        "scale": "ratio" if count else "difference",
        "periods_before": n_pre, "periods_after": n_post,
        "pre_trend": coef("trend"),
        "level_change": coef("level_change") if "level_change" in X.columns else None,
        "slope_change": coef("slope_change") if "slope_change" in X.columns else None,
        "effect": f["effect"],
        "counterfactual_end": float(f["cf"][-1]),
        "relative": f["relative"],
        "durbin_watson": f["durbin_watson"], "ar1": f["ar1"], "se_type": f["se_type"],
        "series": [{"time": float(t), "observed": float(o), "fitted": float(v), "counterfactual": float(c),
                    "post": bool(p)} for t, o, v, c, p in zip(s.index, y, f["fitted"], f["cf"], post, strict=True)],
        "fit": f["fit"],
    }


def its_rows(p: dict[str, Any]) -> list[tuple[str, dict[str, float]]]:
    """The coefficients of an interrupted time series, named for a table (CLI and report share it)."""
    ratio = p.get("scale") == "ratio"
    rows = [("Trend before (ratio per period)" if ratio else "Trend before (per period)", p["pre_trend"]),
            ("Step at the start (ratio)" if ratio else "Step at the start", p.get("level_change")),
            ("Change of slope (ratio per period)" if ratio else "Change of slope (per period)", p.get("slope_change")),
            ("Effect by the last period (rate ratio)" if ratio else "Effect by the last period", p["effect"])]
    return [(name, c) for name, c in rows if c is not None]


def _did(frame, treated_values: list[str], warnings: list[str]) -> dict[str, Any]:
    import pandas as pd
    import statsmodels.formula.api as smf

    frame = frame.copy()
    frame["treated"] = frame["g"].astype(str).isin(treated_values).astype(float)
    if frame["treated"].sum() == 0:
        raise ImpactError(f"no row's group is {', '.join(treated_values)}; check --treated against the group column")
    if frame["treated"].min() == 1:
        raise ImpactError("every row is in the treated group; difference-in-differences needs a comparison group")
    # One value per group per period, the mean of its rows (#197): each group-period is one observation, so a
    # group isn't weighted by how many rows it has, and rows within a group aren't counted as independent.
    at = frame.attrs["at"]
    frame = frame.groupby(["g", "t"], sort=True).agg(y=("y", "mean"), treated=("treated", "first")).reset_index()
    frame["post"] = (frame["t"] >= at).astype(float)
    pre, post = frame[frame["post"] == 0], frame[frame["post"] == 1]
    if pre.empty or post.empty:
        raise ImpactError("difference-in-differences needs rows both before and after the start")
    cells = frame.groupby(["treated", "post"]).size()
    if len(cells) < 4:
        raise ImpactError("each group needs rows both before and after the start")
    groups = frame["g"].astype(str).nunique()
    if groups >= MIN_CLUSTERS:
        res = smf.ols("y ~ treated + post + treated:post", data=frame).fit(
            cov_type="cluster", cov_kwds={"groups": pd.factorize(frame["g"].astype(str))[0]})
        se_type = f"cluster-robust by group ({groups} groups)"
    else:
        res = smf.ols("y ~ treated + post + treated:post", data=frame).fit(cov_type="HC3")
        se_type = "HC3 robust"
        warnings.append(f"only {groups} group(s), too few to cluster the standard errors by group; the interval "
                        "ignores shocks shared within a group and is likely too narrow")
    # Parallel pre-trends: do the groups' trends differ before the start?
    pre_periods = pre["t"].nunique()
    if pre_periods >= 2:
        pt = smf.ols("y ~ treated * t", data=pre).fit(cov_type="HC3")
        trend = _coef(pt, "treated:t")
        trend["testable"] = True
        if trend["p"] < 0.10:
            warnings.append(f"before the start the groups' trends already differ (p = {trend['p']:.2g}); the "
                            "parallel-trends assumption looks doubtful, so the estimate may be biased")
    else:
        trend = {"testable": False}
        warnings.append("only one period before the start, so whether the groups were on parallel trends can't "
                        "be checked")
    means = frame.groupby(["treated", "post"])["y"].mean()
    return {
        "effect": _coef(res, "treated:post"),
        "se_type": se_type,
        "groups": groups,
        "group_periods": int(len(frame)),
        "periods_before": int(pre_periods), "periods_after": int(post["t"].nunique()),
        "means": {"treated_before": float(means[(1.0, 0.0)]), "treated_after": float(means[(1.0, 1.0)]),
                  "comparison_before": float(means[(0.0, 0.0)]), "comparison_after": float(means[(0.0, 1.0)])},
        "pre_trend_difference": trend,
        "fit": {"r2": float(res.rsquared)},
    }


def _check_options(family: str, impact_model: str, offset: str | None, seasons: int, period: float | None, *,
                   group: str | None, columns) -> None:
    """Refuse an interrupted time series model that can't be fitted as asked, saying why."""
    if family not in FAMILIES:
        raise ImpactError(f"family {family!r}: use one of {', '.join(FAMILIES)}")
    if impact_model not in IMPACT_MODELS:
        raise ImpactError(f"impact model {impact_model!r}: use one of {', '.join(IMPACT_MODELS)}")
    if group and (family != "linear" or impact_model != "level_and_slope" or offset or seasons):
        raise ImpactError("difference-in-differences fits the linear model only; family, impact model, offset and "
                          "seasons are options of the interrupted time series")
    if offset and family == "linear":
        raise ImpactError("an offset is for a count model (family poisson or quasi_poisson), which it turns into a "
                          "rate; a linear model takes the rate itself as the outcome")
    if offset and offset not in columns:
        raise ImpactError(f"the dataset has no column {offset!r} (offset)")
    if seasons < 0 or (seasons and (period is None or period < 2 or seasons > period / 2)):
        raise ImpactError("seasonal terms need a period of at least 2 (e.g. 12 for monthly data) and no more than "
                          "period / 2 sine-cosine pairs")


def _positive(series, column: str):
    import pandas as pd

    if not pd.api.types.is_numeric_dtype(series) or (series <= 0).any():
        raise ImpactError(f"the offset column {column!r} must hold positive numbers (the population at risk)")
    return series.astype(float)


def estimate(
    outcome: str,
    dataset: str,
    *,
    time: str,
    at: str | float,
    group: str | None = None,
    treated: list[str] | None = None,
    column: str | None = None,
    family: str = "linear",
    impact_model: str = "level_and_slope",
    offset: str | None = None,
    seasons: int = 0,
    period: float | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Estimate the intervention's impact on ``outcome`` from ``dataset``.

    ``time`` is the dataset's time column (numbers or dates) and ``at`` the first period the intervention
    could affect. With ``group`` and ``treated`` (the group values that received it), difference-in-differences;
    otherwise an interrupted time series. ``column`` names the outcome's column if it isn't the factor's label.

    Interrupted time series only: ``family`` is ``linear`` (a difference), or ``poisson`` / ``quasi_poisson``
    for counts (a rate ratio), with ``offset`` the column of the population at risk; ``impact_model`` is
    ``level_and_slope``, ``level`` or ``slope``; ``seasons`` pairs of Fourier terms over ``period`` periods
    model seasonality.
    """
    import pandas as pd
    import statsmodels

    from latris.operations import datasets as data_ops
    from latris.operations import toc
    from latris.operations._data_engine import load_dataframe
    from latris.operations.estimation import _file_hash, _map_columns

    paths = require_project(root)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    ent = resolve_entity(outcome, substrate.entities)
    level = toc.get_levels(root=paths.root).get(ent.id)
    if level is None:
        raise ImpactError(f"{ent.label} has no theory-of-change level; impact is estimated for a factor in the "
                          "results chain (`latris toc level`)")
    ds = data_ops.get_dataset(dataset, root=paths.root)
    file = paths.root / ds.location
    df = load_dataframe(file)
    colmap = _map_columns(df, [ent], {ent.id: column} if column else {})
    if ent.id not in colmap:
        raise ImpactError(f"the dataset has no column for {ent.label}; name it with --column <column>")
    needed = {"time": time} | ({"group": group} if group else {})
    for role, col in needed.items():
        if col not in df.columns:
            raise ImpactError(f"the dataset has no column {col!r} ({role})")
    if group and not treated:
        raise ImpactError("with a comparison group, say which group value(s) received the intervention (--treated)")
    if treated and not group:
        raise ImpactError("--treated needs --group, the column that says which group each row is in")
    _check_options(family, impact_model, offset, seasons, period, group=group, columns=df.columns)

    ycol = colmap[ent.id]
    frame = pd.DataFrame({"y": df[ycol], "t_raw": df[time]} | ({"g": df[group]} if group else {})
                         | ({"off": df[offset]} if offset else {}))
    n_rows = len(frame)
    frame = frame.dropna()
    warnings: list[str] = []
    if n_rows - len(frame):
        warnings.append(f"{n_rows - len(frame)} of {n_rows} rows dropped for missing values")
    if not pd.api.types.is_numeric_dtype(frame["y"]):
        raise ImpactError(f"{ent.label} ({ycol}) isn't numeric")
    frame["y"] = frame["y"].astype(float)
    if offset:
        frame["off"] = _positive(frame["off"], offset)
    frame["t"], is_date = _times(frame["t_raw"])
    frame.attrs["at"] = _at(at, is_date)
    if (w := _spacing_warning(frame["t"].to_numpy())) is not None:
        warnings.append(w)
    if level in ("input", "activity", "output"):
        warnings.append(f"{ent.label} is an {level.replace('_', ' ')} in the theory of change; impact estimation "
                        "usually concerns an outcome or the impact")

    method = "did" if group else "its"
    body = (_did(frame, [str(v) for v in treated or []], warnings) if group else
            _its(frame, warnings, family=family, impact_model=impact_model, seasons=seasons, period=period))
    return {
        "method": method,
        "outcome": ent.label, "outcome_id": ent.id, "level": level,
        "dataset": {"id": ds.id, "name": ds.name, "location": ds.location, "sha256": _file_hash(file)},
        "column": ycol, "time": time, "at": str(at), "time_is_date": is_date,
        "group": group, "treated": [str(v) for v in treated or []], "offset": offset,
        "n": int(len(frame)),
        **body,
        "warnings": warnings,
        "assumptions": list(DID_ASSUMPTIONS) if group else its_assumptions(family, impact_model, seasons, period),
        "library_version": f"statsmodels {statsmodels.__version__}",
    }


def _g(x: float) -> str:
    return f"{x:.4g}"


def describe(p: dict[str, Any]) -> str:
    e = p["effect"]
    ci = f"95% CI {_g(e['ci_low'])} to {_g(e['ci_high'])}"
    if p["method"] == "its":
        rel = f", {p['relative']:+.0%} on the projected trend" if p.get("relative") is not None \
            and math.isfinite(p["relative"]) else ""
        ratio = p.get("scale") == "ratio"
        model = ""
        if ratio:
            model = (f", {'quasi-' if p['family'] == 'quasi_poisson' else ''}Poisson"
                     + (f" with offset {p['offset']}" if p.get("offset") else ""))
        if p.get("seasons"):
            model += f", {p['seasons']} seasonal pair(s) over {p['period']:g} periods"
        size = f"a rate ratio of {_g(e['estimate'])}" if ratio else _g(e["estimate"])
        return (f"Interrupted time series for {p['outcome']} ({p['dataset']['name']}, {p['periods_before']} periods "
                f"before and {p['periods_after']} after {p['at']}{model}): by the last period {size} against "
                f"the pre-period trend ({ci}{rel})")
    cells = p.get("group_periods")
    averaged = f"; {p['n']} rows averaged to {cells} group-periods" if cells and cells < p["n"] else ""
    return (f"Difference-in-differences for {p['outcome']} ({p['dataset']['name']}, from {p['at']}, treated: "
            f"{', '.join(p['treated'])}{averaged}): {_g(e['estimate'])} relative to the comparison group ({ci})")


ITS_DEFAULTS = {"family": "linear", "impact_model": "level_and_slope", "offset": None, "seasons": 0, "period": None}


def its_options(p: dict[str, Any]) -> dict[str, Any]:
    """An interrupted time series' model options, as its payload records them (none for difference-in-differences,
    which has no options)."""
    return {k: p[k] for k in ITS_DEFAULTS} if p["method"] == "its" else {}


def record(payload: dict[str, Any], *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result

    its = payload["method"] == "its"
    key = f"toc-impact|{payload['outcome_id']}|{payload['dataset']['id']}|{payload['method']}"
    # A different model is a different analysis; the default model keeps the short key.
    if its and its_options(payload) != ITS_DEFAULTS:
        key += "|" + json.dumps(its_options(payload), sort_keys=True)
    algorithm = "difference-in-differences: two-way regression with interaction"
    if its:
        algorithm = ("interrupted time series: segmented regression, " + {
            "linear": "GLS with AR(1) errors", "poisson": "Poisson GLM",
            "quasi_poisson": "quasi-Poisson GLM"}[payload["family"]])
    sha, run = record_result(
        kind="toc-impact",
        key=key,
        payload=payload,
        purpose="parameter-estimation",
        algorithm=algorithm,
        library_version=payload["library_version"],
        summary=describe(payload),
        model_type=MODEL_TYPE,
        hyperparameters={"time": payload["time"], "at": payload["at"], "group": payload["group"],
                         "treated": payload["treated"], "column": payload["column"],
                         **its_options(payload)},
        input_dataset_ids=[payload["dataset"]["id"]],
        metrics={"n": payload["n"], "estimate": payload["effect"]["estimate"], "p": payload["effect"]["p"]},
        affected_target_ids=[payload["outcome_id"]],
        commit_subject=f"Analysis: impact on {payload['outcome']} ({'ITS' if its else 'DiD'})",
        root=root,
    )
    return sha, run.id
