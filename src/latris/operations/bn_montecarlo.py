"""Probabilistic sensitivity analysis (PSA) for Bayesian networks: how sure is this probability?

A table's numbers are estimates. Saying a table is "worth n observations"
puts a Dirichlet around each of its rows (Noisy-OR: a Beta around each cause's
strength and the leak), centred on the current values. Each draw re-samples
every uncertain table, rebuilds the network and re-asks the query; the spread
of answers is how much the conclusion depends on how well the numbers are
known. Small n — a rough expert guess — gives wide intervals; large n — a table
learned from plenty of data — narrow ones. Tables with no stated uncertainty
are held fixed and listed as such.

The output also says which tables drive the spread: the rank correlation
between each table's sampled values and the answer.

The draws and the queries are the shared Monte Carlo's (``operations/monte_carlo.py``) on the network's
uncertainty problem (:func:`table_problem`), which global sensitivity reads too.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, NamedTuple

from latris.operations import _bn_engine
from latris.operations import monte_carlo as mc
from latris.operations._bn_canonical import expand_noisy_or
from latris.operations._sampling import percentile, spearman
from latris.operations.bn_inference import applied_likelihood
from latris.operations.bn_uncertainty import BN_TABLE, row_cell
from latris.operations.uncertainty_problem import Problem
from latris.schema.attributes import ParameterUncertainty
from latris.schema.bn import CPTEntry, NoisyOrEntry

MAX_RUNS = 2000
DEFAULT_RUNS = 500
DEFAULT_SEED = 1234
PERCENTILES = (2.5, 25.0, 50.0, 75.0, 97.5)


def _r(x: float) -> float:
    return round(x, 6)


def _row_n(specs: dict[str, ParameterUncertainty], parents: list[str], parent_states: dict[str, str]) -> float | None:
    row = specs.get(row_cell(parents, parent_states)) if parents else None
    whole = specs.get(BN_TABLE)
    spec = row or whole
    return spec.params["n"] if spec else None


def sampled_tables(
    specs: dict[str, dict[str, ParameterUncertainty]],
    cpts: dict[str, CPTEntry],
    noisy: dict[str, NoisyOrEntry],
    fixed_rows: dict[str, set[int]] | None = None,
    held: set[str] | None = None,
) -> dict[str, dict[str, ParameterUncertainty]]:
    """The tables a draw samples: those with an uncertainty, less any held whole. A Noisy-OR table with a
    fixed row is held whole (its rows come from shared cause strengths, so one can't be fixed alone)."""
    held = set(held or ())
    held |= {n for n, rows in (fixed_rows or {}).items() if rows and n in noisy}
    return {k: v for k, v in specs.items() if k in cpts and k not in held}


def _groups(uncertain: dict[str, dict[str, ParameterUncertainty]], cpts: dict[str, CPTEntry],
            noisy: dict[str, NoisyOrEntry]) -> tuple[dict[str, list[list[float]]], dict[str, set[int]],
                                                     dict[str, ParameterUncertainty], dict[str, list[int]]]:
    """Each sampled table's parts (Dirichlet concentrations), the parts that can't move (a Noisy-OR
    probability of 0 or 1), the range shown for it, and which rows of a table its parts are."""
    groups: dict[str, list[list[float]]] = {}
    still: dict[str, set[int]] = {}
    shown: dict[str, ParameterUncertainty] = {}
    rows_of: dict[str, list[int]] = {}
    for node, node_specs in uncertain.items():
        if node in noisy:
            n = node_specs[BN_TABLE].params["n"]
            ne = noisy[node]
            probs = [ne.leak, *(lk.prob for lk in ne.links)]
            groups[node] = [[n * p, n * (1 - p)] for p in probs]
            still[node] = {i for i, p in enumerate(probs) if p <= 0 or p >= 1}  # a Beta can't move these
        else:
            entry = cpts[node]
            parts, idx = [], []
            for j, row in enumerate(entry.rows):
                rn = _row_n(node_specs, entry.parents, row.parent_states)
                if rn:
                    parts.append([rn * p if p > 0 else 0.0 for p in row.p])
                    idx.append(j)
            if not parts:
                continue
            groups[node], rows_of[node] = parts, idx
        shown[node] = node_specs.get(BN_TABLE) or next(iter(node_specs.values()))
    return groups, still, shown, rows_of


def table_problem(
    state_spaces: dict[str, list[str]],
    cpts: dict[str, CPTEntry],
    noisy: dict[str, NoisyOrEntry],
    specs: dict[str, dict[str, ParameterUncertainty]],
    target: str,
    *,
    state: str | None = None,
    evidence: dict[str, str] | None = None,
    soft: dict[str, dict[str, float]] | None = None,
    likelihood: dict[str, dict[str, float]] | None = None,
    labels: dict[str, str] | None = None,
    fixed_rows: dict[str, set[int]] | None = None,
    held: set[str] | None = None,
) -> TableProblem:
    """The network as an uncertainty problem (``operations/uncertainty_problem.py``): each sampled table is
    one input, a set of probabilities with a part per row worth n observations (a Noisy-OR table: a Beta
    around its leak and each cause's strength); the outputs are P(target = each state | evidence).

    A row in ``fixed_rows`` is drawn but kept as given, and a table in ``held`` isn't drawn, as a scenario's
    overrides and the factors it sets need (``sampled_tables``). The parts are drawn from ``Random(seed)``
    in node order, row by row, so a seed gives the draws it always has. Beside the problem: how a draw
    becomes the tables, and which parts of each table count as its sampled values (not a fixed row)."""
    evidence = dict(evidence or {})
    labels = labels or {}
    fixed_rows = fixed_rows or {}
    groups, still, shown, rows_of = _groups(sampled_tables(specs, cpts, noisy, fixed_rows, held), cpts, noisy)
    states = state_spaces[target]
    given = ", ".join(f"{labels.get(k, k)} = {v}" for k, v in evidence.items())
    names = [f"P({labels.get(target, target)} = {st}" + (f" | {given})" if given else ")") for st in states]

    def tables(x: dict[str, Any]) -> dict[str, CPTEntry]:
        out = dict(cpts)
        for node, parts in x.items():
            if node in noisy:
                ne = noisy[node]
                drawn = ne.model_copy(update={"leak": parts[0][0], "links": [
                    lk.model_copy(update={"prob": p[0]}) for lk, p in zip(ne.links, parts[1:], strict=True)]})
                out[node] = expand_noisy_or(drawn, state_spaces)
            else:
                entry = cpts[node]
                rows = list(entry.rows)
                keep = fixed_rows.get(node, set())
                for j, p in zip(rows_of[node], parts, strict=True):
                    if j not in keep:
                        rows[j] = rows[j].model_copy(update={"p": p})
                out[node] = entry.model_copy(update={"rows": rows})
        return out

    def evaluate(x: dict[str, Any]) -> dict[str, float]:
        network = _bn_engine.build_network(state_spaces, tables(x))
        soft_done = {k: dict(v) for k, v in (soft or {}).items()}
        applied = applied_likelihood(network, state_spaces, evidence, soft_done, dict(likelihood or {}))
        marg = _bn_engine.query_marginals(network, [target], evidence, likelihood=applied or None)[target]
        return {nm: marg[st] for nm, st in zip(names, states, strict=True)}

    keys = sorted(groups, key=lambda k: labels.get(k, k))
    focus = state if state in states else states[0]
    prob = Problem(keys, {k: f"{labels.get(k, k)} (probability table)" for k in keys}, shown,
                   dict.fromkeys(keys), evaluate, names[states.index(focus)],
                   sorted(labels.get(k, k) for k in cpts if k not in groups), units="probability",
                   groups=groups, set_stream=0, point_parts={k: v for k, v in still.items() if v})
    varied = {k: [i for i, j in enumerate(rows_of[k]) if j not in fixed_rows.get(k, set())] if k in rows_of
              else list(range(len(groups[k]))) for k in groups}
    return TableProblem(prob, tables, varied)


class TableProblem(NamedTuple):
    problem: Problem
    tables: Callable[[dict[str, Any]], dict[str, CPTEntry]]  # a draw → the network's tables
    varied: dict[str, list[int]]  # per table, the parts that vary (a fixed row doesn't)


def monte_carlo(
    state_spaces: dict[str, list[str]],
    cpts: dict[str, CPTEntry],
    noisy: dict[str, NoisyOrEntry],
    specs: dict[str, dict[str, ParameterUncertainty]],
    target: str,
    *,
    state: str | None = None,
    evidence: dict[str, str] | None = None,
    soft: dict[str, dict[str, float]] | None = None,
    likelihood: dict[str, dict[str, float]] | None = None,
    runs: int = DEFAULT_RUNS,
    seed: int = DEFAULT_SEED,
    max_seconds: float = 60.0,
    labels: dict[str, str] | None = None,
    fixed_rows: dict[str, set[int]] | None = None,
    held: set[str] | None = None,
    thresholds: list[str] | None = None,
) -> dict[str, Any]:
    """Re-ask P(target | evidence) under ``runs`` draws of the uncertain tables.

    ``fixed_rows`` (node → row indices) and ``held`` (whole tables) are kept as given — a scenario's
    table overrides and the factors it sets carry no sampled uncertainty of their own. ``thresholds``
    ('Target < 0.3', or >, <=, >=) adds the share of the draws in which the target state's probability meets
    each (:func:`threshold_rows`)."""
    if not 2 <= runs <= MAX_RUNS:
        raise ValueError(f"runs must be between 2 and {MAX_RUNS}")
    evidence = dict(evidence or {})
    labels = labels or {}
    if target not in cpts:
        raise ValueError(f"{labels.get(target, target)!r} is not in the network")
    if target in evidence:
        raise ValueError(f"{labels.get(target, target)} is observed; ask about a node that isn't")
    uncertain = _uncertain_tables(specs, cpts, noisy, fixed_rows, held)
    tp = table_problem(state_spaces, cpts, noisy, specs, target, state=state, evidence=evidence, soft=soft,
                       likelihood=likelihood, labels=labels, fixed_rows=fixed_rows, held=held)
    prob = tp.problem
    point = dict(zip(state_spaces[target], prob.evaluate({}).values(), strict=True))
    started = time.perf_counter()
    draws = mc.draw(prob, runs, seed=seed, sampling="random")
    _, outputs = mc.evaluate(prob, draws, max_seconds=max_seconds, too_slow="use fewer --runs")
    seconds = time.perf_counter() - started
    answers = [dict(zip(state_spaces[target], vals, strict=True)) for vals in zip(*outputs.values(), strict=True)]
    order = sorted(uncertain)  # every sampled table, also one none of whose rows has an n of its own
    sampled = {k: {str(i): [d[k][i][0] for d in draws] for i in tp.varied.get(k, [])} for k in order}

    states = state_spaces[target]
    by_state: dict[str, Any] = {}
    for s in states:
        values = sorted(a[s] for a in answers)
        by_state[s] = {
            "point": _r(point[s]),
            "mean": _r(sum(values) / len(values)),
            **{f"p{p:g}": _r(percentile(values, p)) for p in PERCENTILES},
        }
    if state is not None and state not in states:
        raise ValueError(f"{state!r} is not a state of {labels.get(target, target)} (states: {states})")
    focus = state or states[0]  # the state asked about; by default the first (usually the event)
    asked = threshold_rows(answers, states, focus, target, labels.get(target, target), thresholds or [])
    drivers = _drivers(order, sampled, [a[focus] for a in answers], labels)
    tables_out = _tables_report(cpts, noisy, uncertain, labels)
    return {
        "target": target,
        "focus_state": focus,
        "states": states,
        "by_state": by_state,
        "evidence": evidence,
        "soft": dict(soft or {}),
        "likelihood": dict(likelihood or {}),
        "runs": runs,
        "seed": seed,
        "tables": tables_out,
        "drivers": drivers,
        "labels": {**{k: labels.get(k, k) for k in cpts}},
        "seconds": round(seconds, 3),
        **({"thresholds": asked} if asked else {}),
    }


def threshold_rows(answers: list[dict[str, float]], states: list[str], focus: str, target: str, label: str,
                   texts: list[str]) -> list[dict[str, Any]]:
    """The share of the draws in which the target state's probability meets each threshold, with its binomial
    standard error, in the rows ``monte_carlo.threshold_rows`` gives the other types. The output is the target,
    by its name (the state asked about) or as 'P(Target = state)' (any of its states); the value is a
    probability, 0.3 or '30 %'."""
    if not texts:
        return []
    named = {f"P({label} = {s})": s for s in states}
    columns = {name: [a[s] for a in answers] for name, s in named.items()}
    own = f"P({label} = {focus})"
    rows = []
    for text in texts:
        said = mc.parse_threshold(text)
        if said["at"] is not None:
            raise ValueError(f"{text!r}: a Bayesian network has no time axis, so a threshold has no 'at'")
        asked = said["name"].casefold()
        name = own if asked in {label.casefold(), target.casefold()} else next(
            (n for n in named if n.casefold() == asked), None)
        if name is None:
            raise ValueError(f"{text!r}: a Bayesian network's threshold is on its target's probability: "
                             f"{label!r} (the state asked about) or one of {', '.join(named)}")
        value = said["value"] / 100 if said["units"] in ("%", "percent") else mc.in_own_units(
            said["value"], said["units"], "", name)
        if not 0 <= value <= 1:
            raise ValueError(f"{text!r}: a probability is between 0 and 1 (write 0.3, or 30 %)")
        met, share, se = mc.share_meeting(columns[name], said["op"], value)
        row = {"output": name, "op": said["op"], "value": value, "units": "", "met": met,
               "runs": len(columns[name]), "share": share, "se": se}
        rows.append({"asked": text, **row})
    return rows


def _uncertain_tables(
    specs: dict[str, dict[str, ParameterUncertainty]],
    cpts: dict[str, CPTEntry],
    noisy: dict[str, NoisyOrEntry],
    fixed_rows: dict[str, set[int]] | None,
    held: set[str] | None,
) -> dict[str, dict[str, ParameterUncertainty]]:
    """The tables to sample, or why there are none."""
    uncertain = sampled_tables(specs, cpts, noisy, fixed_rows, held)
    if not uncertain and held and any(node in held for node in specs):
        raise ValueError(
            "the only tables given an uncertainty belong to factors that are set, and a set factor's table "
            "no longer counts — so there is nothing left to sample"
        )
    if not uncertain:
        raise ValueError(
            "no probability table has an uncertainty yet — say how many observations one is worth, "
            "e.g. `latris range set Flood --n 20`"
        )
    return uncertain


def _drivers(
    order: list[str], sampled: dict[str, dict[str, list[float]]], focus_values: list[float], labels: dict[str, str]
) -> list[dict[str, Any]]:
    """A table drives the spread as much as its most influential row (rank correlation with the answer)."""
    drivers = []
    for node in order:
        rhos = [r for r in (spearman(v, focus_values) for v in sampled[node].values()) if r is not None]
        rho = max(rhos, key=abs) if rhos else None
        drivers.append({"node": node, "label": labels.get(node, node), "rho": None if rho is None else _r(rho)})
    drivers.sort(key=lambda d: -abs(d["rho"] or 0.0))
    return drivers


def _tables_report(
    cpts: dict[str, CPTEntry],
    noisy: dict[str, NoisyOrEntry],
    uncertain: dict[str, dict[str, ParameterUncertainty]],
    labels: dict[str, str],
) -> list[dict[str, Any]]:
    """Each table: fixed, or the uncertainty it was sampled with and where that came from."""
    out = []
    for node in sorted(cpts, key=lambda k: labels.get(k, k)):
        node_specs = uncertain.get(node)
        if not node_specs:
            out.append({"node": node, "label": labels.get(node, node), "fixed": True})
            continue
        whole = node_specs.get(BN_TABLE)
        first = whole or next(iter(node_specs.values()))
        out.append(
            {
                "node": node,
                "label": labels.get(node, node),
                "fixed": False,
                "n": whole.params["n"] if whole else None,
                "row_overrides": len([c for c in node_specs if c != BN_TABLE]),
                "reason": first.rationale,
                "origin": first.origin,
                "checked": first.checked is not None,
                "noisy_or": node in noisy,
            }
        )
    return out


def describe(p: dict[str, Any]) -> str:
    """'P(Flood = yes | Rain = heavy): 44% (95% of draws 31%–58%)'."""
    labels = p["labels"]
    s = p["focus_state"]
    b = p["by_state"][s]
    given = ", ".join(f"{labels.get(k, k)} = {v}" for k, v in sorted(p["evidence"].items()))
    soft = ", ".join(
        f"{labels.get(k, k)} ~ " + "/".join(f"{st} {q:.0%}" for st, q in d.items())
        for k, d in sorted(p["soft"].items())
    )
    set_ = ", ".join(f"{labels.get(k, k)} set to {v}" for k, v in sorted((p.get("interventions") or {}).items()))
    cond = "; ".join(x for x in (given, soft, set_) if x)
    return (
        f"P({labels.get(p['target'], p['target'])} = {s}{' | ' + cond if cond else ''}): {b['point']:.0%} "
        f"(95% of {p['runs']} draws {b['p2.5']:.0%}–{b['p97.5']:.0%})"
    )
