"""Probabilistic sensitivity analysis of a Markov cohort model: each strategy's cost and outcome across the
runs, the incremental analysis on their means, the acceptability curve and the expected value of perfect
information.

The draws, the summaries and the partial value of information are the shared code's
(``operations/psa.py``, ``operations/monte_carlo.py``); what is this type's own is here: which of its
values can carry a range, how sampled values go into the model, and the decision's results.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

from latris.operations import monte_carlo as mc
from latris.operations import ranges as rg
from latris.operations._resolve import resolve_target
from latris.operations.psa import cell, check_runs, correlation_rows, describe_cell, evppi_rows, summary_of
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import Substrate
from latris.schema.attributes import ParameterUncertainty
from latris.schema.markov import HAZARD_WORDS

CEAC_POINTS = 41
# a hazard's rate, shape and hazard ratio are ranges on its link
QUANTITIES = ("transition", "cost", "utility", "leaving", "rate", "shape", "hazard_ratio")


def target(target: str, quantity: str | None, strategy: str | None, paths) -> dict[str, Any]:
    from latris.operations import markov

    m = markov.load(root=paths.root)
    sub = load_model(Substrate, paths.conceptual_yaml)
    tid = resolve_target(target, sub)
    sid = markov._strategy(paths, strategy)
    who = f" under {m.labels[sid]}" if sid else ""
    if quantity is not None and quantity not in QUANTITIES:
        raise ValueError(f"a Markov range is on a {', '.join(QUANTITIES)}")
    edge = next((e for e in sub.edges if e.id == tid), None)
    if edge is not None and quantity in ("rate", "shape", "hazard_ratio"):
        return _mk_hazard_target(m, tid, quantity, sid, edge, who)
    if edge is not None:
        if quantity not in (None, "transition"):
            raise ValueError("a link's range is on its transition probability, or its hazard's rate or shape")
        cur = m.transitions.get((tid, sid))
        name = f"{m.labels.get(edge.from_id, '?')} → {m.labels.get(edge.to_id, '?')}"
        if cur is None:
            where = f" for {m.labels[sid]}" if sid else ""
            raise ValueError(f"{name} has no transition probability{where} yet; set it (`latris markov "
                             "transition`) first" + (" — a range for one strategy needs that strategy's own value"
                                                     if sid else ""))
        return {"id": tid, "label": f"P({name}){who}", "cell": cell("markov", "transition", sid),
                "quantity": "transition", "value": cur.probability, "bounded": True}
    if m.labels.get(tid) is None or tid not in m.states:
        raise ValueError(f"{target!r} is neither a state nor a transition between states")
    label = m.labels[tid]
    if quantity is None:
        raise ValueError(f"say what about {label} is uncertain: --quantity cost, utility, or leaving (a Dirichlet "
                         "over its transitions out)")
    if quantity == "leaving":
        out = [e for e, (a, _) in m.edges.items() if a == tid and m.prob(e, sid)]
        if not out:
            raise ValueError(f"no transition leaves {label}{who}")
        return {"id": tid, "label": f"Leaving {label}{who}", "cell": cell("markov", "leaving", sid),
                "quantity": "leaving", "value": None, "bounded": True}
    if quantity == "transition":
        raise ValueError("a transition's range goes on the link, 'From state -> To state'")
    r = m.rewards.get((tid, sid))
    v = getattr(r, quantity) if r is not None else None
    if v is None:
        where = f" for {m.labels[sid]}" if sid else ""
        raise ValueError(f"{label} has no {quantity}{where} yet; set it (`latris markov reward --{quantity}`) first")
    return {"id": tid, "label": f"{label} {quantity}{who}", "cell": cell("markov", quantity, sid),
            "quantity": quantity, "value": v, "bounded": quantity == "utility" and 0 <= v <= 1}


def _mk_hazard_target(m, tid: str, quantity: str, sid: str | None, edge, who: str) -> dict[str, Any]:  # noqa: ANN001
    """A hazard's rate or shape, as a PSA input."""
    name = f"{m.labels.get(edge.from_id, '?')} → {m.labels.get(edge.to_id, '?')}"
    h = m.hazards.get((tid, sid))
    if h is None:
        where = f" for {m.labels[sid]}" if sid else ""
        raise ValueError(f"{name} has no hazard{where} (`latris markov hazard`); a range on a rate or shape goes on "
                         "the hazard" + (" — one strategy's range needs that strategy's own hazard" if sid else ""))
    value = getattr(h, quantity)
    if value is None:
        raise ValueError(f"{name}'s hazard has no {quantity.replace('_', ' ')}" + (
            "; give it one (`latris markov hazard … --hazard-ratio`) first" if quantity == "hazard_ratio" else ""))
    return {"id": tid, "label": f"{name} {HAZARD_WORDS[quantity]}{who}", "cell": cell("markov", quantity, sid),
            "quantity": quantity, "value": value, "bounded": False}


def inputs(m, rs: list[ParameterUncertainty]):
    scalar: dict[str, ParameterUncertainty] = {}
    sets: dict[str, tuple[ParameterUncertainty, list[float]]] = {}
    labels: dict[str, str] = {}
    points: dict[str, float | None] = {}
    leaving: dict[str, list[str]] = {}  # key → the edges out, in the Dirichlet's order (stay last)
    for e in sorted(rs, key=lambda x: (x.parameter_cell_id or "", x.target_id)):
        q, sid = describe_cell(e.parameter_cell_id or "")
        if sid is not None and sid not in m.strategies:
            continue
        who = f" under {m.labels[sid]}" if sid else ""
        key = f"{e.target_id}|{e.parameter_cell_id}"
        if q == "transition" and (e.target_id, sid) in m.transitions:
            a, b = m.edges[e.target_id]
            scalar[key] = e
            labels[key] = f"P({m.labels[a]} → {m.labels[b]}){who}"
            points[key] = m.transitions[(e.target_id, sid)].probability
        elif q in ("rate", "shape", "hazard_ratio") and (e.target_id, sid) in m.hazards:
            a, b = m.edges[e.target_id]
            scalar[key] = e
            labels[key] = f"{m.labels[a]} → {m.labels[b]} {HAZARD_WORDS[q]}{who}"
            points[key] = getattr(m.hazards[(e.target_id, sid)], q)
        elif q in ("cost", "utility") and (e.target_id, sid) in m.rewards \
                and getattr(m.rewards[(e.target_id, sid)], q) is not None:
            scalar[key] = e
            labels[key] = f"{m.labels[e.target_id]} {q}{who}"
            points[key] = getattr(m.rewards[(e.target_id, sid)], q)
        elif q == "leaving" and e.target_id in m.states:
            out = sorted((x for x, (a, _) in m.edges.items() if a == e.target_id and m.prob(x, sid)),
                         key=lambda x: m.labels[m.edges[x][1]])
            if not out:
                continue
            ps = [m.prob(x, sid).probability for x in out]  # type: ignore[union-attr]
            sets[key] = (e, [*ps, max(0.0, 1.0 - sum(ps))])
            leaving[key] = out
            labels[key] = f"Leaving {m.labels[e.target_id]}{who}"
            points[key] = None
    for key in sets:
        sid = describe_cell(key.split("|", 1)[1])[1]
        for x in leaving[key]:
            clash = f"{x}|markov:transition" + (f":{sid}" if sid else "")
            if clash in scalar:
                raise ValueError(f"{labels[clash]} has a range of its own and is also in {labels[key]}'s Dirichlet; "
                                 "keep one")

    from latris.operations.predictors.markov import MarkovPredictor

    predictor = MarkovPredictor(m)  # a draw is applied by the same code a prediction runs through

    def apply(d: dict[str, Any]):
        return predictor.apply(d, leaving)

    return scalar, sets, labels, points, leaving, apply


def _nice_ceiling(x: float) -> float:
    if x <= 0:
        return 1.0
    mag = 10 ** math.floor(math.log10(x))
    for step in (1, 2, 2.5, 5, 10):
        if step * mag >= x:
            return step * mag
    return 10 * mag


def _wtp_grid(wtp: float | None, icers: list[float]) -> list[float]:
    top = max([2 * wtp if wtp else 0.0] + [2 * i for i in icers if i and i > 0])
    top = _nice_ceiling(top if top > 0 else 100_000.0)
    return [top * i / (CEAC_POINTS - 1) for i in range(CEAC_POINTS)]


def _mk_ceac(grid: list[float], names: list[str], cost: Any, out: Any) -> dict[str, Any]:
    """The cost-effectiveness acceptability curve: at each WTP, each strategy's chance of the highest net
    benefit, the strategy with the highest mean (the frontier), and the EVPI."""
    p: list[list[float]] = [[] for _ in names]
    frontier: list[str] = []
    evpi: list[float] = []
    for w in grid:
        nmb = w * out - cost
        win = nmb.argmax(axis=1)
        for j in range(len(names)):
            p[j].append(float((win == j).mean()))
        mean_nmb = nmb.mean(axis=0)
        frontier.append(names[int(mean_nmb.argmax())])
        evpi.append(float(nmb.max(axis=1).mean() - mean_nmb.max()))
    return {"wtp": grid, "strategies": names, "p": p, "frontier": frontier, "evpi": evpi}


def _mk_strategy_rows(names: list[str], cost: Any, out: Any, point: dict[str, tuple[float, float]],
                      wtp: float | None) -> list[dict[str, Any]]:
    rows = []
    for j, n in enumerate(names):
        row = {"strategy": n, "cost": summary_of(cost[:, j], point[n][0]),
               "outcome": summary_of(out[:, j], point[n][1])}
        if wtp is not None:
            row["nmb"] = summary_of(wtp * out[:, j] - cost[:, j], wtp * point[n][1] - point[n][0])
        rows.append(row)
    return rows


def _mk_decision(payload: dict[str, Any], names: list[str], cost: Any, out: Any, wtp: float | None,
                 outcome_units: str | None, evppi: Callable[[Any], list[dict[str, Any]]]) -> tuple[Any, str]:
    """What drives the decision: incremental net benefit at the willingness to pay (with the choice, its
    chance of being cost-effective, EVPI and EVPPI into ``payload``), else incremental outcome. Returns the
    per-draw target the drivers are ranked against, and what it is."""
    import numpy as np

    if len(names) > 1 and wtp is not None:
        nmb = wtp * out - cost
        means = nmb.mean(axis=0)
        order = list(np.argsort(-means, kind="stable"))
        a, b = int(order[0]), int(order[1])
        win = nmb.argmax(axis=1)
        payload.update(choice=names[a], rival=names[b], p_cost_effective=float((win == a).mean()),
                       evpi=float(nmb.max(axis=1).mean() - means.max()), evppi=evppi(nmb))
        return nmb[:, a] - nmb[:, b], f"net monetary benefit of {names[a]} over {names[b]}"
    if len(names) > 1:
        a = int(np.argmax(out.mean(axis=0)))
        b = int(np.argmin(out.mean(axis=0)))
        target = out[:, a] - out[:, b] if a != b else out[:, a]
        return target, f"{outcome_units or 'outcome'} gained by {names[a]} over {names[b]}"
    return out[:, 0], f"{outcome_units or 'outcome'} of {names[0]}"


def _mk_drivers(m: Any, scalar: dict[str, ParameterUncertainty], sets: dict[str, Any], labels: dict[str, str],
                points: dict[str, float | None], leaving: dict[str, list[str]], draws: list[dict[str, Any]],
                target: list[float]) -> list[dict[str, Any]]:
    """Each sampled input's rank correlation with the target, strongest first; a Dirichlet set gives one
    row per transition leaving its state."""
    drivers = [mc.driver_row(labels[k], scalar[k], points[k], [d[k] for d in draws], target)
               for k in sorted(scalar, key=lambda k: labels[k])]
    for k in sorted(sets, key=lambda k: labels[k]):
        e, _ = sets[k]
        sid = describe_cell(k.split("|", 1)[1])[1]
        who = f" under {m.labels[sid]}" if sid else ""
        for i, x in enumerate(leaving[k]):
            a_, b_ = m.edges[x]
            prob = m.prob(x, sid)
            drivers.append(mc.driver_row(f"P({m.labels[a_]} → {m.labels[b_]}){who}", e,
                                         prob.probability if prob is not None else None,
                                         [d[k][i] for d in draws], target))
    drivers.sort(key=lambda r: -abs(r["spearman"] or 0))
    return drivers


def fixed(m: Any, scalar: dict[str, ParameterUncertainty], sets: dict[str, Any],
              leaving: dict[str, list[str]]) -> list[str]:
    """The transitions and rewards no range moves."""
    used = {(k.split("|", 1)[0], describe_cell(k.split("|", 1)[1])[1]) for k in scalar
            if describe_cell(k.split("|", 1)[1])[0] == "transition"}
    used |= {(x, describe_cell(k.split("|", 1)[1])[1]) for k in sets for x in leaving[k]}
    fixed = sorted(f"P({m.labels[m.edges[e][0]]} → {m.labels[m.edges[e][1]]})"
                   + (f" under {m.labels[sid]}" if sid else "")
                   for (e, sid) in m.transitions if (e, sid) not in used)
    fixed += sorted(f"{m.labels[st]} {q}" + (f" under {m.labels[sid]}" if sid else "")
                    for (st, sid), r in m.rewards.items() for q in ("cost", "utility")
                    if getattr(r, q) is not None and f"{st}|{cell('markov', q, sid)}" not in scalar)
    who = lambda sid: f" under {m.labels[sid]}" if sid else ""  # noqa: E731
    fixed += sorted(f"{m.labels[m.edges[e][0]]} → {m.labels[m.edges[e][1]]} {HAZARD_WORDS[q]}{who(sid)}"
                    for (e, sid), h in m.hazards.items() for q in ("rate", "shape", "hazard_ratio")
                    if getattr(h, q) is not None and f"{e}|{cell('markov', q, sid)}" not in scalar)
    fixed += sorted(f"P({m.labels[m.edges[e][0]]} → {m.labels[m.edges[e][1]]}), {t.cycles_text()}{who(sid)}"
                    for (e, sid), ts in m.timed_transitions.items() for t in ts)
    fixed += sorted(f"{m.labels[st]} {q}, {r.cycles_text()}{who(sid)}"
                    for (st, sid), rs in m.timed_rewards.items() for r in rs for q in ("cost", "utility")
                    if getattr(r, q) is not None)
    return fixed


def psa(*, runs: int = 1000, seed: int = 1234, sampling: str = "lhs",
               root: Path | None = None) -> dict[str, Any]:
    """Sample every Markov input with a range; costs and outcomes per strategy, the CEAC and the EVPI.

    The draws and the model's evaluation are the shared Monte Carlo's (``operations/monte_carlo.py``); the
    decision's own results (the CEAC, EVPI, EVPPI) are here."""
    import numpy as np

    from latris.operations import formalisms, markov
    from latris.operations.uncertainty_problem import first_parts

    check_runs(runs)
    paths = require_project(root)
    m = markov.load(root=paths.root)
    if m.problems:
        raise ValueError("the Markov model is incomplete; run `latris check structure --type markov`")
    scalar, sets, labels, points, leaving, _ = inputs(m, rg.entries("markov", paths))
    if not scalar and not sets:
        raise ValueError("no input has a range yet; give some a distribution first "
                         "(e.g. `latris range set 'Healthy -> Sick' beta --mean 0.1 --sd 0.02`)")
    s = m.settings
    strategies = m.strategy_names()
    names = [m.labels[x] if x else markov.BASE_CASE for x in strategies]
    point = {n: markov.totals(m, x)[:2] for n, x in zip(names, strategies, strict=True)}
    hits: list[int] = []
    prob = formalisms.get("markov").problem.build(paths, {"rescaled": hits})  # type: ignore[union-attr]
    sampled = mc.draw(prob, runs, seed=seed, sampling=sampling)
    _, columns = mc.evaluate(prob, sampled)
    draws = [first_parts(d, sets) for d in sampled]
    ou = s.outcome_units or "outcome"
    cost = np.ascontiguousarray(np.array([columns[f"{n} cost"] for n in names], dtype=float).T)
    out = np.ascontiguousarray(np.array([columns[f"{n} {ou}"] for n in names], dtype=float).T)
    rescaled = len(hits)
    results = [{"strategy": n, "cost": float(cost[:, j].mean()), "outcome": float(out[:, j].mean())}
               for j, n in enumerate(names)]
    rows = markov.incremental(results) if len(names) > 1 else []
    grid = _wtp_grid(s.wtp, [r["icer"] for r in rows if r["icer"] is not None])
    payload: dict[str, Any] = {
        "model_type": "markov", "runs": runs, "seed": seed, "sampling": sampling,
        "cost_units": s.cost_units, "outcome_units": s.outcome_units, "wtp": s.wtp,
        "strategies": _mk_strategy_rows(names, cost, out, point, s.wtp), "incremental": rows,
        "ceac": _mk_ceac(grid, names, cost, out), "rescaled_runs": rescaled,
    }

    def evppi(nmb: Any) -> list[dict[str, Any]]:
        return evppi_rows(draws, sorted([*scalar, *sets], key=lambda k: labels[k]), labels, nmb,
                           rg.correlations("markov", paths=paths))

    target, driver_target = _mk_decision(payload, names, cost, out, s.wtp, s.outcome_units, evppi)
    drivers = _mk_drivers(m, scalar, sets, labels, points, leaving, draws, [float(v) for v in target])
    payload.update(driver_target=driver_target, drivers=drivers, fixed=fixed(m, scalar, sets, leaving),
                   correlations=correlation_rows("markov", paths, labels))
    return payload


def money(x: float | None, units: str | None) -> str:
    from latris.operations import markov

    return "—" if x is None else markov.money(x, units)


def summary(p: dict[str, Any]) -> str:
    """What the runs say about the strategies, in a sentence (``psa.describe`` adds what drives it)."""
    cu, ou = p["cost_units"], p["outcome_units"] or "outcome unit"
    if p.get("choice"):
        s = (f"At {money(p['wtp'], cu)} per {ou}, {p['choice']} is the most cost-effective in "
             f"{p['p_cost_effective']:.0%} of {p['runs']} runs; the expected value of perfect information is "
             f"{money(p['evpi'], cu)} per person")
    else:
        st = p["strategies"][0]
        s = (f"Over {p['runs']} runs, {st['strategy']}: cost {money(st['cost']['mean'], cu)} (90% "
             f"{money(st['cost']['p5'], cu)}–{money(st['cost']['p95'], cu)}), {st['outcome']['mean']:.3f} {ou} "
             f"(90% {st['outcome']['p5']:.3f}–{st['outcome']['p95']:.3f})")
    for r in p["incremental"]:
        if r["icer"] is not None:
            s += f"; probabilistic ICER of {r['strategy']} vs {r['versus']} {money(r['icer'], cu)} per {ou}"
    return s


def metrics(p: dict[str, Any]) -> dict[str, Any]:
    return {"choice": p.get("choice"), "p_cost_effective": p.get("p_cost_effective"), "evpi": p.get("evpi")}
