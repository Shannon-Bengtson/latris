"""Global sensitivity analysis — which uncertain inputs the result's uncertainty comes from, all at once.

A Monte Carlo's rank correlations say which input moves with the result; a
tornado moves one input at a time with the rest held still. Neither sees
inputs that matter only together, or effects that aren't monotone. Global
sensitivity analysis varies every uncertain input over its whole range
together and apportions the result's variance among them (Saltelli et al.
2008, *Global Sensitivity Analysis: The Primer*):

- **Sobol indices** (Sobol 2001). The first-order index S1 of an input is the
  share of the result's variance it explains on its own; the total index ST
  adds every interaction it takes part in. ST near 0: the input could be
  fixed anywhere in its range without changing the result's spread. ST well
  above S1: it matters through interactions. Estimated on a scrambled Sobol
  sequence with Saltelli's (2010) first-order and Jansen's (1999) total
  estimators, n·(k + 2) model runs for k inputs, with bootstrap 95%
  intervals.
- **Morris elementary effects** (Morris 1991; Campolongo, Cariboni & Saltelli
  2007), a cheaper screen: r one-at-a-time trajectories through the inputs'
  quantiles, r·(k + 1) runs. μ* (the mean absolute effect) ranks importance;
  σ (their spread) flags interaction or non-linearity.

Inputs are the ranges already given for Monte Carlo or PSA — the same
distributions, with their provenance — sampled on the unit hypercube and
mapped through each distribution's quantile function, so the indices refer
to those distributions. Each model type supplies its inputs and a function
from them to named outputs, declared on its formalism (``Formalism.problem``,
``operations/uncertainty_problem.py``): the risk types, decision trees,
Markov models, system dynamics and Bayesian networks. Inputs are independent
(as the indices require). A set of probabilities — a chance node's branches,
a state's transitions out, a Bayesian-network table worth n observations —
is one input made of several columns (a group: Jacques, Lavergne & Devictor
2006), decoded into an exact Dirichlet draw; its index is the whole set's.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

from latris.operations import _sampling as smp
from latris.operations.uncertainty_problem import source_for
from latris.repo.project import require_project

METHODS = ("sobol", "morris")
MAX_RUNS = 200_000
BOOTSTRAP = 200
MORRIS_LEVELS = 4
MORRIS_TAIL = 0.025
FLAT_REL = 1e-20  # a variance at or under this × mean² is floating-point noise, not spread


# ── estimators (pure numpy) ─────────────────────────────────────────


def _unit_samples(k: int, n: int, seed: int):
    """(A, B): two n × k matrices on the unit hypercube from one scrambled Sobol sequence of dimension 2k."""
    import numpy as np
    from scipy.stats import qmc

    m = max(1, math.ceil(math.log2(n)))
    s = qmc.Sobol(d=2 * k, scramble=True, seed=seed).random_base2(m)[:n]
    s = np.clip(s, 1e-9, 1 - 1e-9)
    return s[:, :k], s[:, k:]


def _columns(k: int, widths: list[int] | None) -> list[list[int]]:
    """Each input's columns: one apiece, or ``widths[i]`` for an input that is a group of columns."""
    widths = widths or [1] * k
    out, c = [], 0
    for w in widths:
        out.append(list(range(c, c + w)))
        c += w
    return out


def _flat(variance: Any, mean: Any) -> Any:
    """Whether an output doesn't vary: no variance, or only floating-point noise beside its mean.

    A result that is the same in every run can still differ in its last bits (sums taken in another order), so
    an exact ``variance == 0`` test lets a variance of 1e-33 through and reports indices of pure rounding.
    """
    import numpy as np

    return ~(np.asarray(variance) > FLAT_REL * np.square(mean))


def sobol_indices(f: Callable[[Any], Any], k: int, n: int, seed: int,
                  widths: list[int] | None = None) -> dict[str, Any]:
    """Sobol S1 and ST of ``f`` (rows of unit-hypercube points → an array of outputs, one column each).

    Saltelli (2010) S1 = mean(f(B)·(f(AB_i) − f(A))) / V; Jansen (1999) ST = mean((f(A) − f(AB_i))²) / 2V,
    with V the variance of f over A and B; bootstrap 95% intervals. With ``widths``, input i spans that many
    columns, all swapped together (group indices; Jacques, Lavergne & Devictor 2006).
    """
    import numpy as np

    cols = _columns(k, widths)
    a, b = _unit_samples(sum(len(c) for c in cols), n, seed)
    ya, yb = f(a), f(b)
    yab = []
    for i in range(k):
        ab = a.copy()
        ab[:, cols[i]] = b[:, cols[i]]
        yab.append(f(ab))
    yab_arr = np.stack(yab)  # k × n × outputs
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(BOOTSTRAP, n))

    def est(ia):
        a_, b_, ab_ = ya[ia], yb[ia], yab_arr[:, ia]
        pooled = np.concatenate([a_, b_], axis=-2)
        m = np.mean(pooled, axis=-2)
        # Centre on the pooled mean of f(A) and f(B) first: the first-order estimator multiplies by f(B), so a
        # mean far from 0 adds noise in proportion to mean² — enough to swamp the index (Saltelli et al. 2010).
        a_, b_, ab_ = a_ - m, b_ - m, ab_ - m
        v = np.var(pooled, axis=-2)
        v = np.where(_flat(v, m), np.nan, v)
        s1 = np.mean(b_ * (ab_ - a_), axis=-2) / v
        st = 0.5 * np.mean((a_ - ab_) ** 2, axis=-2) / v
        return s1, st, v

    all_rows = np.arange(n)
    s1, st, _ = est(all_rows)
    boot_s1, boot_st = [], []
    for ia in idx:
        b1, bt, _ = est(ia)
        boot_s1.append(b1)
        boot_st.append(bt)
    q = lambda arr: 1.96 * np.nanstd(np.stack(arr), axis=0)  # noqa: E731
    both = np.concatenate([ya, yb])
    variance, mean = np.var(both, axis=0), np.mean(both, axis=0)
    return {"S1": s1, "ST": st, "S1_conf": q(boot_s1), "ST_conf": q(boot_st),
            "variance": np.where(_flat(variance, mean), 0.0, variance), "mean": mean, "runs": n * (k + 2)}


def morris_effects(f: Callable[[Any], Any], k: int, r: int, seed: int,
                   levels: int = MORRIS_LEVELS, widths: list[int] | None = None) -> dict[str, Any]:
    """Morris elementary effects over ``r`` trajectories on a ``levels``-level grid of quantiles.

    Each step moves one input by the standard Δ = p / 2(p − 1) of its grid; the effect is the output's change
    per unit of quantile. μ* = mean |EE|, σ = sd of EE, with bootstrap 95% on μ*. With ``widths``, an input
    spanning several columns moves them all in one step (groups; Campolongo, Cariboni & Saltelli 2007) — its
    μ* is then the one to read, as μ and σ mix the directions its columns moved in.
    """
    import numpy as np

    if levels < 2 or levels % 2:
        raise ValueError("Morris needs an even number of levels")
    rng = np.random.default_rng(seed)
    # The standard grid k/(p − 1) and step Δ = p / 2(p − 1), over the central 95% of each distribution (the
    # quantile function is unbounded at 0 and 1 for most families).
    grid = MORRIS_TAIL + (1 - 2 * MORRIS_TAIL) * np.arange(levels) / (levels - 1)
    jump = levels // 2
    delta = (1 - 2 * MORRIS_TAIL) * jump / (levels - 1)
    cols = _columns(k, widths)
    width = sum(len(c) for c in cols)
    points, moved, signs = [], [], []
    for _ in range(r):
        x = rng.integers(0, levels, size=width)
        order = rng.permutation(k)
        traj = [grid[x].copy()]
        for i in order:
            ups = [x[c] + jump < levels for c in cols[i]]
            for c, up in zip(cols[i], ups, strict=True):
                x[c] = x[c] + jump if up else x[c] - jump
            traj.append(grid[x].copy())
            moved.append(i)
            signs.append(1.0 if sum(ups) * 2 >= len(ups) else -1.0)
        points.append(np.array(traj))
    y = f(np.concatenate(points))  # (r·(k+1)) × outputs
    y = y.reshape(r, k + 1, -1)
    ee = np.zeros((r, k, y.shape[-1]))
    step = 0
    for t in range(r):
        for j in range(k):
            i = moved[step]
            ee[t, i] = (y[t, j + 1] - y[t, j]) * signs[step] / delta
            step += 1
    mu_star = np.mean(np.abs(ee), axis=0)
    boot = [np.mean(np.abs(ee[rng.integers(0, r, size=r)]), axis=0) for _ in range(BOOTSTRAP)]
    return {"mu_star": mu_star, "mu": np.mean(ee, axis=0), "sigma": np.std(ee, axis=0, ddof=1) if r > 1
            else np.zeros_like(mu_star), "mu_star_conf": 1.96 * np.std(np.stack(boot), axis=0),
            "runs": r * (k + 1)}


def model_types() -> list[str]:
    """The model types global sensitivity is for: those whose formalism declares an uncertainty problem."""
    from latris.operations import formalisms

    return [f.model_type for f in formalisms.all_formalisms() if f.problem is not None]


def short(model_type: str) -> str:
    """A type's short name in its recorded kinds (``ProblemSource.short``): "ft" for a fault tree."""
    source = source_for(model_type)
    if source is None:
        raise ValueError(f"global sensitivity here is for {', '.join(model_types())}")
    return source.short


def kind(model_type: str) -> str:
    """A type's global-sensitivity result kind (``ft-gsa``)."""
    return f"{short(model_type)}-gsa"


_TYPE_OPTIONS = frozenset({"variable", "metric", "state", "evidence"})


def unread_options(model_type: str) -> frozenset[str]:
    """The options of the shared global-sensitivity spec that ``model_type``'s analysis doesn't read, so a
    form generated from the spec needn't offer them: a fault tree takes no ``variable``, a BN no ``metric``,
    and a type recorded per question (SD, BN) has one result, so no ``output`` to pick."""
    provider = source_for(model_type)
    if provider is None:
        return frozenset()
    return (_TYPE_OPTIONS - provider.options) | (frozenset({"output"}) if provider.keyed_by_output else frozenset())


# ── the analysis ────────────────────────────────────────────────────


def analyse(model_type: str, *, method: str = "sobol", n: int | None = None, seed: int = 1234,
            output: str | None = None, variable: str | None = None, metric: str | None = None,
            state: str | None = None, evidence: dict[str, str] | None = None,
            root: Path | None = None) -> dict[str, Any]:
    """Sobol indices (``n`` base samples, a power of two) or Morris effects (``n`` trajectories) for each
    uncertain input of ``model_type``'s result. ``output`` picks the headline result; SD takes ``variable``
    and ``metric`` (final, peak, peak-time, min, mean, total, at:T) as its sensitivity analysis does; a BN
    takes ``variable`` (the factor asked about), ``state`` and ``evidence``."""
    import numpy as np

    provider = source_for(model_type)
    if provider is None:
        raise ValueError(f"global sensitivity analysis is for {', '.join(model_types())}")
    if method not in METHODS:
        raise ValueError(f"method must be one of {', '.join(METHODS)}")
    given = {"variable": variable, "metric": metric, "state": state, "evidence": evidence}
    extra = sorted(k for k, v in given.items() if v and k not in provider.options)
    if extra:
        raise ValueError(f"{', '.join(extra)} {'doesn' if len(extra) == 1 else 'don'}'t apply here" + (
            f" (this analysis takes {', '.join(sorted(provider.options))})" if provider.options else ""))
    paths = require_project(root)
    prob = provider.build(paths, given)
    k = len(prob.keys)
    if k < 2:
        raise ValueError(f"global sensitivity needs at least two inputs with a range (`{provider.ranges_how}`); "
                         "with one, it explains all of the spread")
    n = n or provider.default_n[METHODS.index(method)]
    if method == "sobol" and (n < 16 or n & (n - 1)):
        raise ValueError("for Sobol, n (base samples) must be a power of two, at least 16")
    if method == "morris" and n < 4:
        raise ValueError("for Morris, n (trajectories) must be at least 4")
    runs = n * (k + 2) if method == "sobol" else n * (k + 1)
    if runs > MAX_RUNS:
        raise ValueError(f"{runs} model runs is more than {MAX_RUNS}; lower n")
    samplers = {key: smp.Sampler(prob.specs[key]) for key in prob.keys if key not in prob.groups}
    widths = prob.widths()
    cols = _columns(k, widths)
    names: list[str] = list(prob.evaluate(prob.point_values()))

    def f(u):
        decoded = {key: _decode_group(prob.groups[key], u[:, cols[i]]) if key in prob.groups
                   else [samplers[key].ppf(float(x)) for x in u[:, cols[i][0]]]
                   for i, key in enumerate(prob.keys)}
        rows = []
        for r in range(len(u)):
            out = prob.evaluate({key: v[r] for key, v in decoded.items()})
            rows.append([out[nm] for nm in names])
        return np.array(rows, dtype=float)

    import warnings

    with warnings.catch_warnings(), np.errstate(divide="ignore", invalid="ignore"):
        warnings.simplefilter("ignore", RuntimeWarning)  # an output that doesn't vary has no indices (NaN)
        res = (sobol_indices(f, k, n, seed, widths) if method == "sobol"
               else morris_effects(f, k, n, seed, widths=widths))
    primary = prob.primary
    if output:
        match = [nm for nm in names if nm.casefold().startswith(output.casefold())]
        if len(match) != 1:
            raise ValueError(f"no single output matches {output!r}; outputs: {', '.join(names)}")
        primary = match[0]
    outputs = []
    for j, nm in enumerate(names):
        rows = []
        for i, key in enumerate(prob.keys):
            spec = prob.specs[key]
            sampler = samplers.get(key)
            row: dict[str, Any] = {"input": prob.labels[key], "distribution": spec.distribution,
                                   "point": prob.points.get(key), "reason": spec.rationale,
                                   "weak": spec.checked is None or spec.contested,
                                   "p5": sampler.quantile(0.05) if sampler else None,
                                   "p95": sampler.quantile(0.95) if sampler else None,
                                   "group": key in prob.groups}
            if key in prob.groups:
                row["n"] = spec.params.get("n")
            if method == "sobol":
                row.update({x: _num(res[x][i, j]) for x in ("S1", "ST", "S1_conf", "ST_conf")})
            else:
                row.update({x: _num(res[x][i, j]) for x in ("mu_star", "mu", "sigma", "mu_star_conf")})
            rows.append(row)
        rank = "ST" if method == "sobol" else "mu_star"
        rows.sort(key=lambda r: -(r[rank] if r[rank] is not None else -1))
        o: dict[str, Any] = {"output": nm, "indices": rows}
        if method == "sobol":
            o["variance"] = _num(res["variance"][j])
            o["mean"] = _num(res["mean"][j])
            s1 = [r["S1"] for r in rows if r["S1"] is not None]
            o["sum_S1"] = sum(s1) if s1 else None
        outputs.append(o)
    outputs.sort(key=lambda o: o["output"] != primary)
    return {"model_type": model_type, "method": method, "n": n, "seed": seed, "runs": res["runs"],
            "primary": primary, "outputs": outputs, "fixed": prob.fixed, "notes": prob.notes, "units": prob.units,
            "variable": variable, "metric": metric, "state": state, "evidence": dict(evidence or {})}


def _decode_group(parts: list[list[float]], u) -> list[list[list[float]]]:
    """Unit-uniform columns → each run's probabilities for every part of a Dirichlet group.

    Each component is a Gamma(α, 1) quantile of its own column, normalised within its part — the standard
    construction of a Dirichlet draw, so independent uniforms give exactly Dirichlet(α). A zero α stays 0.
    """
    import numpy as np
    from scipy.stats import gamma

    out: list[Any] = []
    c = 0
    for alpha in parts:
        a = np.asarray(alpha, dtype=float)
        m = len(a)
        g = np.where(a > 0, gamma.ppf(u[:, c:c + m], np.where(a > 0, a, 1.0)), 0.0)
        total = g.sum(axis=1, keepdims=True)
        point = a / a.sum()
        probs = np.where(total > 0, g / np.where(total > 0, total, 1.0), point)
        out.append(probs)
        c += m
    return [[p[r].tolist() for p in out] for r in range(len(u))]


def _share(x: float) -> float:
    """An index estimate as a share for prose: sampling noise can put it a little below 0 or above 1."""
    return min(max(x, 0.0), 1.0)


def _num(x: Any) -> float | None:
    v = float(x)
    return None if math.isnan(v) else v


def describe(p: dict[str, Any]) -> str:
    main = next(o for o in p["outputs"] if o["output"] == p["primary"])
    rows = main["indices"]
    if p["method"] == "sobol":
        if main.get("variance") is None or bool(_flat(main["variance"], main.get("mean") or 0.0)):
            return f"{p['primary']} doesn't vary over the ranges given ({p['runs']} runs)"
        top = [r for r in rows if r["ST"] is not None][:3]
        parts = ", ".join(f"{r['input']} (total {_share(r['ST']):.0%}, alone {_share(min(r['S1'] or 0, r['ST'])):.0%})"
                          for r in top)
        s = f"Sobol indices for {p['primary']} over {p['runs']} runs: most of its variance comes from {parts}"
        if main["sum_S1"] is not None and main["sum_S1"] < 0.85:
            s += f"; inputs acting alone explain {_share(main['sum_S1']):.0%}, the rest is interaction"
        negligible = [r["input"] for r in rows if r["ST"] is not None and r["ST"] + (r["ST_conf"] or 0) < 0.01]
        if negligible:
            s += f"; {', '.join(negligible)} could be fixed without changing the spread"
        return s
    top = rows[:3]
    s = (f"Morris screening of {p['primary']} over {p['runs']} runs ({p['n']} trajectories): most influential "
         + ", ".join(f"{r['input']} (μ* {r['mu_star']:.3g})" for r in top))
    nonlinear = [r["input"] for r in rows if r["mu_star"] and r["sigma"] and r["sigma"] > 0.5 * r["mu_star"]]
    if nonlinear:
        s += f"; interacting or non-linear: {', '.join(nonlinear[:4])}"
    return s


def record(payload: dict[str, Any], *, root: Path | None = None) -> tuple[str, str]:
    from latris.operations.analysis_results import record_result

    mt = payload["model_type"]
    main = next(o for o in payload["outputs"] if o["output"] == payload["primary"])
    top = main["indices"][0] if main["indices"] else {}
    source = source_for(mt)
    key = kind(mt) + (f"|{payload['primary']}" if source and source.keyed_by_output else "")
    sha, run = record_result(
        kind=kind(mt),
        key=key,
        payload=payload,
        purpose="sensitivity-analysis",
        algorithm=("Sobol indices: Saltelli (2010) first-order and Jansen (1999) total estimators on a scrambled "
                   "Sobol sequence, bootstrap intervals" if payload["method"] == "sobol" else
                   f"Morris elementary effects, {MORRIS_LEVELS}-level grid, μ* (Campolongo et al. 2007)"),
        library_version="latris (numpy, scipy)",
        summary=describe(payload),
        model_type=mt,
        hyperparameters={"method": payload["method"], "n": payload["n"], "output": payload["primary"],
                         "state": payload.get("state"), "evidence": payload.get("evidence") or None,
                         "variable": payload.get("variable"), "metric": payload.get("metric")},
        uncertainty=True,
        seed=payload["seed"],
        metrics={"top_input": top.get("input"), "top_ST": top.get("ST"), "top_mu_star": top.get("mu_star")},
        commit_subject=f"Analysis: global sensitivity ({payload['method']}) of the {mt.replace('_', ' ')}",
        root=root,
    )
    return sha, run.id
