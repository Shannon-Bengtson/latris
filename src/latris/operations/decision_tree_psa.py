"""Probabilistic sensitivity analysis of a decision tree: each option's expected value across the runs, how
often each is best, and the expected value of perfect information.

The draws, the summaries and the partial value of information are the shared code's
(``operations/psa.py``, ``operations/monte_carlo.py``); what is this type's own is here: which of its
values can carry a range, how sampled values go into the model, and the decision's results.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from latris.operations import monte_carlo as mc
from latris.operations import ranges as rg
from latris.operations._resolve import resolve_target
from latris.operations.psa import (
    cell,
    check_runs,
    correlation_rows,
    describe_cell,
    evppi_rows,
    summary_of,
    threshold_rows,
)
from latris.repo.project import require_project
from latris.repo.yaml_io import load_model
from latris.schema import Substrate
from latris.schema.attributes import ParameterUncertainty

QUANTITIES = ("payoff", "value", "probability", "probabilities")


def target(target: str, quantity: str | None, strategy: str | None, paths) -> dict[str, Any]:
    """What a person's target names that can carry a range here: {id, label, cell, quantity, value, bounded}."""
    from latris.operations import decision_tree as dt

    if strategy:
        raise ValueError("--strategy applies to Markov models")

    t = dt.load_tree(root=paths.root)
    sub = load_model(Substrate, paths.conceptual_yaml)
    tid = resolve_target(target, sub)
    edge = next((e for e in sub.edges if e.id == tid), None)
    if quantity is not None and quantity not in QUANTITIES:
        raise ValueError(f"a decision-tree range is on a {', '.join(QUANTITIES)}")
    if edge is None:
        kind = t.kind.get(tid)
        label = t.labels.get(tid, target)
        if kind == "terminal" and quantity in (None, "payoff"):
            if tid not in t.payoffs:
                raise ValueError(f"{label} has no payoff yet; set one (`latris dt payoff`) first")
            return {"id": tid, "label": f"{label} (payoff)", "cell": cell("decision_tree", "payoff"),
                    "quantity": "payoff", "value": t.payoffs[tid].value, "bounded": False}
        if kind == "chance" and quantity in (None, "probabilities"):
            kids = t.children.get(tid, [])
            if not kids or any(e not in t.branches or t.branches[e].probability is None for e, _ in kids):
                raise ValueError(f"{label}'s branches need probabilities first (`latris dt branch -p`)")
            return {"id": tid, "label": f"{label} (branch probabilities)",
                    "cell": cell("decision_tree", "probabilities"), "quantity": "probabilities", "value": None,
                    "bounded": True}
        raise ValueError(f"{label} isn't a terminal node (its payoff) or a chance node (its branch probabilities); "
                         "for a branch, name the link 'Parent -> Child'")
    a, b = edge.from_id, edge.to_id
    label = f"{t.labels[a]} → {t.branch_label(edge.id, b) if t.kind.get(b) else t.labels[b]}"
    kind = t.kind.get(a)
    if kind not in ("decision", "chance") or b not in t.kind:
        raise ValueError("a branch runs from a decision or chance node to another decision-tree node")
    br = t.branches.get(edge.id)
    if quantity is None:
        quantity = "probability" if kind == "chance" else "value"
    if quantity == "probability":
        if kind != "chance":
            raise ValueError("only branches from a chance node have a probability")
        if len(t.children.get(a, [])) != 2:
            raise ValueError(f"{t.labels[a]} has {len(t.children.get(a, []))} branches; a range on one branch's "
                             "probability needs exactly two (the other takes the rest). For more, give the chance "
                             "node a Dirichlet: `latris range set <chance node> dirichlet --n 50`")
        if br is None or br.probability is None:
            raise ValueError(f"{label} has no probability yet; set one (`latris dt branch -p`) first")
        return {"id": edge.id, "label": f"P({t.uncertainty[a]} = {t.branch_label(edge.id, b)})",
                "cell": cell("decision_tree", "probability"), "quantity": "probability", "value": br.probability,
                "bounded": True}
    if quantity == "value":
        if br is None:
            raise ValueError(f"{label} has no value along it yet; set one (`latris dt branch --value`) first")
        return {"id": edge.id, "label": f"{label} (value)", "cell": cell("decision_tree", "value"),
                "quantity": "value", "value": br.value, "bounded": False}
    raise ValueError(f"a branch's range is on its probability or its value, not its {quantity}")


def inputs(t, rs: list[ParameterUncertainty]):
    """Map ranges onto the tree: scalar ranges by key, Dirichlet ranges by key, and how to apply a draw."""
    from latris.operations import decision_tree as dt

    groups, nodes, _ = dt._groups(t)
    group_of = {n: u for u, ns in nodes.items() for n in ns}
    parent = {e: n for n, kids in t.children.items() for e, _ in kids}
    scalar: dict[str, ParameterUncertainty] = {}
    sets: dict[str, tuple[ParameterUncertainty, list[float]]] = {}
    labels: dict[str, str] = {}
    points: dict[str, float | None] = {}
    claimed: dict[str, str] = {}  # uncertainty → key already ranging it

    def claim(n: str, key: str) -> None:
        u = group_of.get(n, n)
        if u in claimed:
            raise ValueError(f"{t.uncertainty.get(n, t.labels[n])} has more than one probability range; give it "
                             "one (on one of its chance nodes)")
        claimed[u] = key

    for e in sorted(rs, key=lambda x: (x.parameter_cell_id or "", x.target_id)):
        q = describe_cell(e.parameter_cell_id or "")[0]
        key = f"{e.target_id}|{e.parameter_cell_id}"
        if q == "payoff" and e.target_id in t.payoffs:
            scalar[key] = e
            labels[key], points[key] = f"{t.labels[e.target_id]} (payoff)", t.payoffs[e.target_id].value
        elif q == "value" and e.target_id in parent and e.target_id in t.branches:
            n = parent[e.target_id]
            child = dict(t.children[n])[e.target_id]
            scalar[key] = e
            labels[key] = f"{t.labels[n]} → {t.branch_label(e.target_id, child)} (value)"
            points[key] = t.branches[e.target_id].value
        elif q == "probability" and e.target_id in parent and len(t.children[parent[e.target_id]]) == 2:
            n = parent[e.target_id]
            claim(n, key)
            child = dict(t.children[n])[e.target_id]
            scalar[key] = e
            labels[key] = f"P({t.uncertainty[n]} = {t.branch_label(e.target_id, child)})"
            points[key] = t.branches[e.target_id].probability
        elif q == "probabilities" and t.kind.get(e.target_id) == "chance":
            claim(e.target_id, key)
            kids = t.children[e.target_id]
            sets[key] = (e, [t.branches[x].probability or 0.0 for x, _ in kids])
            labels[key] = f"{t.uncertainty[e.target_id]} (branch probabilities)"
            points[key] = None

    from latris.operations.predictors.decision_tree import DecisionTreePredictor

    apply = DecisionTreePredictor(t).apply  # the same code a prediction runs through

    return scalar, sets, labels, points, apply


def options(t, ev: dict[str, float]) -> dict[str, float]:
    if t.kind[t.root] != "decision":
        return {t.labels[t.root]: ev[t.root]}
    return {t.branch_label(e, c): (t.branches[e].value if e in t.branches else 0.0) + ev[c]
            for e, c in t.children[t.root]}


def fixed(t, used: set[str]) -> list[str]:
    out = []
    for n, k in t.kind.items():
        if k == "terminal" and f"{n}|decision_tree:payoff" not in used:
            out.append(f"{t.labels[n]} (payoff)")
    return sorted(out)


def psa(*, runs: int = 2000, seed: int = 1234, sampling: str = "lhs", thresholds: list[str] | None = None,
           root: Path | None = None) -> dict[str, Any]:
    """Sample every decision-tree input with a range; each option's expected value, how often it's best, EVPI.

    ``thresholds`` ("Launch < 100 [units]") adds the share of the runs in which an option's expected value (or
    the best option's advantage over the next) meets each.

    The draws and the tree's evaluation are the shared Monte Carlo's (``operations/monte_carlo.py``, on the
    type's uncertainty problem); what is the decision's own (EVPI, EVPPI, the rival) is here."""
    from latris.operations import decision_tree as dt
    from latris.operations import formalisms
    from latris.operations.uncertainty_problem import first_parts

    check_runs(runs)
    paths = require_project(root)
    t = dt.load_tree(root=paths.root)
    if t.problems or t.root is None:  # a tree without problems has its root
        raise ValueError("the decision tree is incomplete; run `latris check structure --type decision_tree`")
    scalar, sets, labels, points, _ = inputs(t, rg.entries("decision_tree", paths))
    if not scalar and not sets:
        raise ValueError("no input has a range yet; give some a distribution first "
                         "(e.g. `latris range set 'Launched, high demand' normal --mean 500 --sd 100`)")
    sign = t.sign
    point = options(t, dt.rollback(t)[0])
    prob = formalisms.get("decision_tree").problem.build(paths, {})  # type: ignore[union-attr]
    sampled = mc.draw(prob, runs, seed=seed, sampling=sampling)
    _, columns = mc.evaluate(prob, sampled)
    draws = [first_parts(d, sets) for d in sampled]
    values: dict[str, list[float]] = {o: columns[f"{o} (expected value)"] for o in point}
    best_count = dict.fromkeys(point, 0)
    for i in range(runs):
        best_count[max(point, key=lambda o: (sign * values[o][i], -list(point).index(o)))] += 1
    means = {o: math.fsum(v) / runs for o, v in values.items()}
    order = sorted(point, key=lambda o: (-sign * means[o], list(point).index(o)))
    best = order[0]
    point_best = max(point, key=lambda o: (sign * point[o], -list(point).index(o)))
    per_run_best = [max(sign * values[o][i] for o in point) for i in range(runs)]
    evpi = max(0.0, math.fsum(per_run_best) / runs - sign * means[best])
    outputs = []
    for o in order:
        row = {"output": o, **summary_of(values[o], point[o]), "p_best": best_count[o] / runs}
        row["mean_over_point"] = (row["mean"] / point[o] if point[o] > 0
                                  else 1.0 if point[o] == 0 and row["mean"] == 0 else None)
        outputs.append(row)
    if len(order) > 1:
        rival = order[1]
        target = [values[best][i] - values[rival][i] for i in range(runs)]
        driver_target = f"advantage of {best} over {rival}"
    else:
        rival = None
        target = values[best]
        driver_target = f"expected value of {best}"
    drivers = []
    for key in sorted(scalar, key=lambda k: labels[k]):
        drivers.append(mc.driver_row(labels[key], scalar[key], points[key], [d[key] for d in draws], target))
    for key in sorted(sets, key=lambda k: labels[k]):
        e, _ = sets[key]
        kids = t.children[key.split("|", 1)[0]]
        for i, (x, c) in enumerate(kids[:-1] if len(kids) == 2 else kids):
            n = key.split("|", 1)[0]
            drivers.append(mc.driver_row(f"P({t.uncertainty[n]} = {t.branch_label(x, c)})", e,
                                         t.branches[x].probability, [d[key][i] for d in draws], target))
    drivers.sort(key=lambda r: -abs(r["spearman"] or 0))
    partial: list[dict[str, Any]] = []
    if len(order) > 1:
        import numpy as np

        nb = sign * np.array([values[o] for o in order], dtype=float).T
        partial = evppi_rows(draws, sorted([*scalar, *sets], key=lambda k: labels[k]), labels, nb,
                             rg.correlations("decision_tree", paths=paths))
    return {
        "model_type": "decision_tree", "quantity": "expected value", "objective": t.settings.objective,
        "units": t.settings.units,
        "runs": runs, "seed": seed, "sampling": sampling, "decision": t.labels[t.root],
        "primary": best, "best": best, "point_best": point_best, "rival": rival,
        "p_best": best_count[best] / runs, "evpi": evpi, "evppi": partial, "outputs": outputs,
        "driver_target": driver_target, "drivers": drivers,
        "fixed": fixed(t, set(scalar)),
        "correlations": correlation_rows("decision_tree", paths, labels),
        **threshold_rows(columns, thresholds, dict.fromkeys(columns, t.settings.units or "")),
    }


def summary(p: dict[str, Any]) -> str:
    """What the runs say about the choice, in a sentence (``psa.describe`` adds what drives it)."""
    from latris.operations.decision_tree import fmt

    u = p["units"]
    main = next(o for o in p["outputs"] if o["output"] == p["best"])
    s = (f"Over {p['runs']} runs, {p['best']} has the best expected value (mean {fmt(main['mean'], u)}, 90% "
         f"between {fmt(main['p5'], u)} and {fmt(main['p95'], u)}) and is best in {p['p_best']:.0%} of them")
    if p["point_best"] != p["best"]:
        s += f"; on the point values {p['point_best']} is best instead"
    return s + f"; removing all the parameter uncertainty before choosing is worth up to {fmt(p['evpi'], u)}"


def metrics(p: dict[str, Any]) -> dict[str, Any]:
    main = next(o for o in p["outputs"] if o["output"] == p["best"])
    return {"best": p["best"], "p_best": p["p_best"], "evpi": p["evpi"],
            "mean": main["mean"], "p5": main["p5"], "p95": main["p95"]}
