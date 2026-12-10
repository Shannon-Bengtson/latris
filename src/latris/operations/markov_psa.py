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
from latris.operations.psa import (
    Span,
    cell,
    check_runs,
    correlation_rows,
    cycles_of,
    describe_cell,
    evppi_rows,
    span_of,
    summary_of,
    threshold_rows,
    with_cycles,
)
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import Substrate
from latris.schema.attributes import ParameterUncertainty
from latris.schema.markov import HAZARD_WORDS

CEAC_POINTS = 41
# a hazard's rate, shape and hazard ratio are ranges on its link
QUANTITIES = ("transition", "cost", "utility", "leaving", "rate", "shape", "hazard_ratio")


def when(span: Span | None) -> str:
    """How a label names the cycles a value holds for (", cycles 3–5"); "" for every cycle."""
    if span is None:
        return ""
    a, b, clock = span
    text = f"from cycle {a}" if b is None else (f"cycle {b}" if a == b else f"cycles {a}–{b}")
    return f", {text}" + (" in the state" if clock == "state" else "")


def ways_out(m, state: str, sid: str | None, span: Span | None) -> list[tuple[str, Any]]:  # noqa: ANN001
    """The transitions out of ``state`` a Dirichlet on its leaving covers, as (edge, entry), in the Dirichlet's
    order (by the state each goes to): for every cycle, the values for every cycle; for a span of cycles, the
    values for exactly those cycles. Each is ``sid``'s own, or else every strategy's."""
    out = []
    for x, (a, _) in m.edges.items():
        if a != state:
            continue
        if span is None:
            e = m.prob(x, sid)
        else:
            e = m.timed("transition", x, sid, span) or (m.timed("transition", x, None, span) if sid else None)
        if e is not None:
            out.append((x, e))
    return sorted(out, key=lambda xe: m.labels[m.edges[xe[0]][1]])


def target(target: str, quantity: str | None, strategy: str | None, paths, from_cycle: int | None = None,
           to_cycle: int | None = None, clock: str | None = None) -> dict[str, Any]:
    from latris.operations import markov

    m = markov.load(root=paths.root)
    sub = load_model(Substrate, paths.conceptual_yaml)
    tid = resolve_target(target, sub)
    sid = markov._strategy(paths, strategy)
    span = span_of(from_cycle, to_cycle, clock)
    who = f" under {m.labels[sid]}" if sid else ""
    if quantity is not None and quantity not in QUANTITIES:
        raise ValueError(f"a Markov range is on a {', '.join(QUANTITIES)}")
    edge = next((e for e in sub.edges if e.id == tid), None)
    if edge is not None and quantity in ("rate", "shape", "hazard_ratio"):
        if span is not None:
            raise ValueError("a hazard holds for every cycle; its range takes no --from-cycle or --to-cycle")
        return _mk_hazard_target(m, tid, quantity, sid, edge, who)
    if edge is not None:
        if quantity not in (None, "transition"):
            raise ValueError("a link's range is on its transition probability, or its hazard's rate or shape")
        return _mk_transition_target(m, tid, sid, edge, span, who)
    if m.labels.get(tid) is None or tid not in m.states:
        raise ValueError(f"{target!r} is neither a state nor a transition between states")
    label = m.labels[tid]
    if quantity is None:
        raise ValueError(f"say what about {label} is uncertain: --quantity cost, utility, or leaving (a Dirichlet "
                         "over its transitions out)")
    if quantity == "leaving":
        if not ways_out(m, tid, sid, span):
            raise ValueError(f"no transition leaves {label}{who}" + (
                f" with a value for exactly{when(span)[1:]} (`latris markov transition … --from-cycle`)"
                if span else ""))
        return {"id": tid, "label": f"Leaving {label}{when(span)}{who}",
                "cell": cell("markov", with_cycles("leaving", span), sid), "quantity": "leaving", "value": None,
                "bounded": True}
    if quantity == "transition":
        raise ValueError("a transition's range goes on the link, 'From state -> To state'")
    r = m.rewards.get((tid, sid)) if span is None else m.timed("reward", tid, sid, span)
    v = getattr(r, quantity) if r is not None else None
    if v is None:
        where = (f" for {m.labels[sid]}" if sid else "") + (f" for exactly{when(span)[1:]}" if span else "")
        raise ValueError(f"{label} has no {quantity}{where} yet; set it (`latris markov reward --{quantity}"
                         + (" --from-cycle …" if span else "") + "`) first")
    return {"id": tid, "label": f"{label} {quantity}{when(span)}{who}",
            "cell": cell("markov", with_cycles(quantity, span), sid), "quantity": quantity, "value": v,
            "bounded": quantity == "utility" and 0 <= v <= 1}


def _mk_transition_target(m, tid: str, sid: str | None, edge, span: Span | None, who: str) -> dict[str, Any]:  # noqa: ANN001
    """A transition probability, for every cycle or for a span of cycles, as a PSA input."""
    name = f"{m.labels.get(edge.from_id, '?')} → {m.labels.get(edge.to_id, '?')}"
    cur = m.transitions.get((tid, sid)) if span is None else m.timed("transition", tid, sid, span)
    if cur is None:
        where = (f" for {m.labels[sid]}" if sid else "") + (f" for exactly{when(span)[1:]}" if span else "")
        raise ValueError(f"{name} has no transition probability{where} yet; set it (`latris markov "
                         "transition" + (" … --from-cycle" if span else "") + "`) first"
                         + (" — a range for one strategy needs that strategy's own value" if sid else ""))
    return {"id": tid, "label": f"P({name}){when(span)}{who}",
            "cell": cell("markov", with_cycles("transition", span), sid), "quantity": "transition",
            "value": cur.probability, "bounded": True}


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


def _scalar(m, e: ParameterUncertainty, q: str, span: Span | None, sid: str | None) -> tuple[str, float] | None:  # noqa: ANN001
    """A single sampled value's (label, point value) in this model; None where the value is no longer there."""
    who = f" under {m.labels[sid]}" if sid else ""
    if q == "transition":
        t = m.transitions.get((e.target_id, sid)) if span is None else m.timed("transition", e.target_id, sid, span)
        if t is None:
            return None
        a, b = m.edges[e.target_id]
        return f"P({m.labels[a]} → {m.labels[b]}){when(span)}{who}", t.probability
    if q in ("rate", "shape", "hazard_ratio"):
        if span is not None or (e.target_id, sid) not in m.hazards:
            return None
        a, b = m.edges[e.target_id]
        return f"{m.labels[a]} → {m.labels[b]} {HAZARD_WORDS[q]}{who}", getattr(m.hazards[(e.target_id, sid)], q)
    if q in ("cost", "utility"):
        r = m.rewards.get((e.target_id, sid)) if span is None else m.timed("reward", e.target_id, sid, span)
        if r is None or getattr(r, q) is None:
            return None
        return f"{m.labels[e.target_id]} {q}{when(span)}{who}", getattr(r, q)
    return None


def inputs(m, rs: list[ParameterUncertainty]):
    scalar: dict[str, ParameterUncertainty] = {}
    sets: dict[str, tuple[ParameterUncertainty, list[float]]] = {}
    labels: dict[str, str] = {}
    points: dict[str, float | None] = {}
    leaving: dict[str, list[str]] = {}  # key → the edges out, in the Dirichlet's order (stay last)
    for e in sorted(rs, key=lambda x: (x.parameter_cell_id or "", x.target_id)):
        qs, sid = describe_cell(e.parameter_cell_id or "")
        q, span = cycles_of(qs)
        if sid is not None and sid not in m.strategies:
            continue
        key = f"{e.target_id}|{e.parameter_cell_id}"
        if q == "leaving" and e.target_id in m.states:
            out = ways_out(m, e.target_id, sid, span)
            if not out:
                continue
            ps = [x.probability for _, x in out]
            sets[key] = (e, [*ps, max(0.0, 1.0 - sum(ps))])
            leaving[key] = [x for x, _ in out]
            labels[key] = f"Leaving {m.labels[e.target_id]}{when(span)}" + (f" under {m.labels[sid]}" if sid else "")
            points[key] = None
        elif (got := _scalar(m, e, q, span, sid)) is not None:
            scalar[key] = e
            labels[key], points[key] = got
    for key in sets:
        qs, sid = describe_cell(key.split("|", 1)[1])
        span = cycles_of(qs)[1]
        for x in leaving[key]:
            clash = f"{x}|{cell('markov', with_cycles('transition', span), sid)}"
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
        qs, sid = describe_cell(k.split("|", 1)[1])
        span = cycles_of(qs)[1]
        who = f" under {m.labels[sid]}" if sid else ""
        point = {x: t.probability for x, t in ways_out(m, e.target_id, sid, span)}
        for i, x in enumerate(leaving[k]):
            a_, b_ = m.edges[x]
            drivers.append(mc.driver_row(f"P({m.labels[a_]} → {m.labels[b_]}){when(span)}{who}", e, point.get(x),
                                         [d[k][i] for d in draws], target))
    drivers.sort(key=lambda r: -abs(r["spearman"] or 0))
    return drivers


def fixed(m: Any, scalar: dict[str, ParameterUncertainty], sets: dict[str, Any],
              leaving: dict[str, list[str]]) -> list[str]:
    """The transitions and rewards no range moves."""
    def span_key(k: str) -> tuple[str, Span | None, str | None]:
        qs, sid = describe_cell(k.split("|", 1)[1])
        q, span = cycles_of(qs)
        return q, span, sid

    used = {(k.split("|", 1)[0], span_key(k)[2], span_key(k)[1]) for k in scalar if span_key(k)[0] == "transition"}
    used |= {(x, span_key(k)[2], span_key(k)[1]) for k in sets for x in leaving[k]}
    who = lambda sid: f" under {m.labels[sid]}" if sid else ""  # noqa: E731
    link = lambda e: f"{m.labels[m.edges[e][0]]} → {m.labels[m.edges[e][1]]}"  # noqa: E731
    fixed = sorted(f"P({link(e)}){who(sid)}" for (e, sid) in m.transitions if (e, sid, None) not in used)
    fixed += sorted(f"{m.labels[st]} {q}{who(sid)}" for (st, sid), r in m.rewards.items() for q in ("cost", "utility")
                    if getattr(r, q) is not None and f"{st}|{cell('markov', q, sid)}" not in scalar)
    fixed += sorted(f"{link(e)} {HAZARD_WORDS[q]}{who(sid)}"
                    for (e, sid), h in m.hazards.items() for q in ("rate", "shape", "hazard_ratio")
                    if getattr(h, q) is not None and f"{e}|{cell('markov', q, sid)}" not in scalar)

    def span(t: Any) -> Span:
        return (t.from_cycle or 1, t.to_cycle, t.clock)

    fixed += sorted(f"P({link(e)}), {t.cycles_text()}{who(sid)}" for (e, sid), ts in m.timed_transitions.items()
                    for t in ts if (e, sid, span(t)) not in used)
    fixed += sorted(f"{m.labels[st]} {q}, {r.cycles_text()}{who(sid)}"
                    for (st, sid), rs in m.timed_rewards.items() for r in rs for q in ("cost", "utility")
                    if getattr(r, q) is not None
                    and f"{st}|{cell('markov', with_cycles(q, span(r)), sid)}" not in scalar)
    return fixed


def psa(*, runs: int = 1000, seed: int = 1234, sampling: str = "lhs", thresholds: list[str] | None = None,
               root: Path | None = None) -> dict[str, Any]:
    """Sample every Markov input with a range; costs and outcomes per strategy, the CEAC and the EVPI.

    ``thresholds`` ("Treatment cost < 5000 [units]") adds the share of the runs in which a strategy's cost or
    outcome (or, at a willingness to pay, the best strategy's net monetary benefit over the next) meets each.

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
    outcomes = {f"{n} {ou}" for n in names}  # the rest are costs, or a net monetary benefit in money
    units = {c: (s.outcome_units if c in outcomes else s.cost_units) or "" for c in columns}
    payload.update(driver_target=driver_target, drivers=drivers, fixed=fixed(m, scalar, sets, leaving),
                   correlations=correlation_rows("markov", paths, labels),
                   **threshold_rows(columns, thresholds, units))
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
