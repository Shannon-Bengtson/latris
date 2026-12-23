"""Probabilistic sensitivity analysis, shared by the decision-tree and Markov plugins (``operations/psa``).

One result kind per type, its report section, claims and chart; build-spec ``ranges`` handling. Each plugin
adds :func:`result_kind` to its results and calls the spec helpers from its own check, apply and export.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from latris.operations import ranges
from latris.operations.formalisms import ChatTool, ResultKind, default_origin, spec_checked, spec_checks


@dataclass(frozen=True)
class Parts:
    """What is one type's own in the report of its probabilistic sensitivity analysis."""

    table: Callable[[dict[str, Any]], list[str]]  # payload → its results, after the summary sentence
    money: Callable[[dict[str, Any], float], str]  # (payload, a value of the decision) → as the type writes it
    claims: Callable[[dict[str, Any], dict[str, list[str]]], None]  # its own claims about the decision
    per: str = ""  # what a value of information is per (" per person" for a cohort)
    # The reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form"): payload → the summary for
    # someone who has to decide; (payload, claims) → its own reader's claims about the decision; (payload, a
    # value of the decision) → that value as a reader is shown it, rounded.
    reader_summary: Callable[[dict[str, Any]], str] | None = None
    reader_claims: Callable[[dict[str, Any], dict[str, list[str]]], None] | None = None
    reader_money: Callable[[dict[str, Any], float], str] | None = None


def _g(x: float | None) -> str:
    return "—" if x is None else f"{x:,.4g}"


def _drivers(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.monte_carlo import driver_table

    return driver_table(p["drivers"], f"What drives the {md.esc(p['driver_target'])}: each uncertain input's range "
                        "and its rank correlation with it.", g=_g)


def _evppi(p: dict[str, Any], parts: Parts) -> list[str]:
    from latris.exporters import md

    rows = p.get("evppi") or []
    if not rows:
        return []
    out = [f"What knowing each input exactly before choosing would be worth{parts.per}, the rest still uncertain "
           f"(partial EVPI; all of them together: {parts.money(p, p['evpi'])}):", ""]
    out += md.table(["Input", "Partial EVPI"],
                    [[r["input"], parts.money(p, r["evppi"])] for r in rows[:md.MAX_ROWS]])
    return out


def _footer(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md

    out = []
    if p.get("correlations"):
        out += ["Sampled together: " + "; ".join(
            f"{md.esc(c['a'])} and {md.esc(c['b'])} (rank correlation {c['rho']:+.2g}"
            + (f": {md.esc(c['reason'])}" if c["reason"] else "") + ")" for c in p["correlations"]) + ".", ""]
    if p["fixed"]:
        out += ["Held at their point value (no range given): " + md.esc(", ".join(p["fixed"][:md.MAX_ROWS * 2]))
                + ".", ""]
    others = "The other inputs are" if p.get("correlations") else "Inputs are"
    out += [f"{p['runs']} runs, {'Latin hypercube' if p['sampling'] == 'lhs' else 'random'} sampling, seed "
            f"{p['seed']}. {others} sampled independently, each once per run.", ""]
    return out


def _render(p: dict[str, Any], parts: Parts) -> list[str]:
    from latris.exporters import md
    from latris.operations import psa
    from latris.operations.monte_carlo import threshold_table

    return [md.esc(psa.describe(p)) + ".", "", *parts.table(p), *threshold_table(p.get("thresholds") or []),
            *_evppi(p, parts), *_drivers(p), *_footer(p)]


def _claims(p: dict[str, Any], out: dict[str, list[str]], parts: Parts) -> None:
    from latris.operations import psa
    from latris.operations.monte_carlo import threshold_claims

    out["sensitivity"].append(psa.describe(p) + ".")
    threshold_claims(p.get("thresholds") or [], out)
    weak = [d["input"] for d in p["drivers"][:3] if d["weak"] and d["spearman"] and abs(d["spearman"]) >= 0.3]
    if weak:
        out["open_questions"].append(f"The ranges driving most of the uncertainty in the {p['driver_target']} "
                                     f"haven't been checked: {', '.join(weak)}.")
    parts.claims(p, out)
    worth = [r for r in p.get("evppi") or [] if r["evppi"] > 0]
    if worth:
        m = parts.money
        out["implications"].append(
            f"Of the uncertain inputs, learning {worth[0]['input']} is worth most: up to {m(p, worth[0]['evppi'])}"
            f"{parts.per}" + (f"; next {worth[1]['input']} ({m(p, worth[1]['evppi'])})" if len(worth) > 1 else "")
            + ". A study of anything else costing more than its partial EVPI isn't worth doing.")
    elif p.get("evppi") and p["evpi"] > 0:
        out["implications"].append(
            "No single input is worth learning on its own at this number of runs: each one's partial EVPI is "
            "within sampling noise of zero.")
    if p["fixed"]:
        out["assumptions_limitations"].append(
            f"The PSA treats {len(p['fixed'])} input(s) as exact (no range given), so the uncertainty it shows is "
            "a lower bound on the real uncertainty.")


# Each ``P(…)`` in a name, wherever it is: a group of inputs learnt together is their names joined by " and ".
# A label may hold one level of parentheses of its own ("Court (refused)").
_PART = r"(?:[^()]|\([^()]*\))"
_PROBABILITY = re.compile(rf"P\((?P<what>{_PART}+?) = (?P<state>{_PART}+)\)")
_TRANSITION = re.compile(rf"P\((?P<start>{_PART}+?) → (?P<end>{_PART}+)\)")
_OPS = {"<": "less than", "<=": "at most", ">": "more than", ">=": "at least"}


def reader_input(name: str) -> str:
    """An input's name as a reader is shown it, without the notation: "P(Demand = High)" is "the chance that
    Demand is High", "P(Healthy → Sick) under New drug" is "the chance of going from Healthy to Sick each
    cycle under New drug"; any other name as it is."""
    name = _TRANSITION.sub(lambda m: f"the chance of going from {m['start']} to {m['end']} each cycle", name)
    return _PROBABILITY.sub(lambda m: f"the chance that {m['what']} is {m['state']}", name)


def reader_list(names: list[str], *, most: int = 3) -> str:
    """Names joined for a sentence: the first ``most`` of them, then "and others" when there are more (a count
    of the rest would be a number the result doesn't hold)."""
    shown = [reader_input(n) for n in names[:most]]
    more = len(names) - len(shown)
    gap = "; " if any("," in n for n in shown) else ", "
    last = "; and " if gap == "; " else " and "
    if more:
        return gap.join(shown) + f"{last}others"
    return shown[0] if len(shown) == 1 else gap.join(shown[:-1]) + last + shown[-1]


def _reader_threshold(row: dict[str, Any]) -> str:
    from latris.operations import reader

    value = reader.rounded(row["value"])
    said = f"{value} {row['units']}" if row.get("units") else value
    return (f"{row['output']} is {_OPS.get(row['op'], row['op'])} {said} in "
            f"{reader.chance(row['share'], 'runs')}")


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]], parts: Parts) -> None:
    if parts.reader_summary:
        out["sensitivity"].append(parts.reader_summary(p))
    for row in p.get("thresholds") or []:
        out["answer_to_question"].append(f"Across the sampled runs, {_reader_threshold(row)}.")
    weak = [d["input"] for d in p["drivers"][:3] if d["weak"] and d["spearman"] and abs(d["spearman"]) >= 0.3]
    if weak:
        out["open_questions"].append(f"The ranges behind most of the uncertainty haven't been checked: "
                                     f"{reader_list(weak)}.")
    if parts.reader_claims:
        parts.reader_claims(p, out)
    money = parts.reader_money or parts.money
    worth = [r for r in p.get("evppi") or [] if r["evppi"] > 0]
    if worth:
        out["implications"].append(
            f"Of the uncertain inputs, learning {reader_input(worth[0]['input'])} is worth most: up to "
            f"{money(p, worth[0]['evppi'])}{parts.per}. A study costing more than what learning an input is worth "
            "isn't worth doing.")
    elif p.get("evppi") and p["evpi"] > 0:
        out["implications"].append("No single input is worth learning on its own at this number of runs.")
    if p["fixed"]:
        out["assumptions_limitations"].append(
            "Some inputs have no range and are held at one value, so the real uncertainty is larger than shown.")


def result_kind(model_type: str, *, kind: str, analysis: str, title: str, tool: ChatTool, parts: Parts,
                charts: Callable[[dict[str, Any]], list[tuple[str, dict[str, Any]]]],
                chart_kinds: tuple[str, ...]) -> ResultKind:
    """The type's probabilistic sensitivity analysis as a result. ``kind`` and ``analysis`` are what its runs
    and specs are recorded under, so each type names its own, with the parts of the report that are its."""

    def run(a, root: Path) -> str:
        from latris.operations import psa

        return psa.record(psa.run(model_type, runs=a.runs, seed=a.seed, sampling=a.sampling,
                                  thresholds=a.thresholds or None, root=root), root=root)[1]

    def definition(p: dict[str, Any]):
        from latris.operations.threshold_results import asked_texts
        from latris.schema.build_spec import make_analysis

        return make_analysis(kind=analysis, runs=p["runs"], seed=p["seed"], sampling=p["sampling"],
                             thresholds=asked_texts(p))

    return ResultKind(step="analyse.uncertainty", tool=tool, kind=kind, title=title,
                      render=lambda p: _render(p, parts), analysis=analysis, run=run, definition=definition,
                      claims=lambda p, out: _claims(p, out, parts), charts=charts, chart_kinds=chart_kinds,
                      reader_summary=parts.reader_summary,
                      reader_claims=(lambda p, out: _reader_claims(p, out, parts)) if parts.reader_summary else None)


def problem(build, ranges_how: str, *, short: str, noun: str, module: str,  # noqa: ANN001, ANN201
            algorithm: str):
    """The type's uncertainty problem, with what the analysis reads from its own module
    (``operations/<type>_psa.py``: ``psa``, ``target``, ``summary``, ``metrics``), imported when first used.
    ``algorithm`` is how a recorded run names its method."""
    import importlib

    from latris.operations.psa import PsaSource

    def lazy(name: str):  # noqa: ANN202
        return lambda *args, **kw: getattr(importlib.import_module(module), name)(*args, **kw)

    return PsaSource(build, ranges_how, correlated=True, short=short, noun=noun, psa=lazy("psa"),
                     target=lazy("target"), summary=lazy("summary"), metrics=lazy("metrics"),
                     algorithm=algorithm)


# ── build spec ───────────────────────────────────────────────────────


def spec_check(where: str, entries, known) -> list[str]:
    from latris.operations.build import split_link

    problems = []
    for r in entries:
        ends = split_link(r.target)
        names = list(ends) if ends else [r.target]
        if r.strategy:
            names.append(r.strategy)
        problems += [f"{where} range: no factor named {n!r}" for n in names if not known(n)]
    return problems


def spec_check_correlations(where: str, entries, known) -> list[str]:
    from latris.operations.build import split_link

    problems = []
    for c in entries:
        names = []
        for t in (c.target, c.other):
            ends = split_link(t)
            names += list(ends) if ends else [t]
        names += [x for x in (c.strategy, c.other_strategy) if x]
        problems += [f"{where} correlation: no factor named {n!r}" for n in names if not known(n)]
    return problems


def spec_apply_correlations(model_type: str, entries, verified_by: str, root: Path) -> int:

    for c in entries:
        ranges.set_correlation(model_type, c.target, c.other, c.rho, quantity=c.quantity,
                            other_quantity=c.other_quantity, strategy=c.strategy, other_strategy=c.other_strategy,
                            **_cycles(c), **_cycles(c, "other_"), rationale=c.rationale, source_id=c.source,
                            origin=c.origin or default_origin(verified_by),
                            checked=spec_checked(c, verified_by), root=root)
    return len(entries)


def _cycles(item, prefix: str = "") -> dict[str, Any]:
    """The cycles a spec item's value holds for, as the range options name them (nothing for every cycle)."""
    a, b = getattr(item, f"{prefix}from_cycle"), getattr(item, f"{prefix}to_cycle")
    if a is None and b is None:
        return {}
    return {f"{prefix}from_cycle": a, f"{prefix}to_cycle": b, f"{prefix}clock": getattr(item, f"{prefix}clock")}


def _spec_cycles(span, prefix: str = "") -> dict[str, Any]:
    """A stored span (``psa.cycles_of``) as a spec item's fields."""
    if span is None:
        return {}
    return {f"{prefix}from_cycle": span[0], f"{prefix}to_cycle": span[1], f"{prefix}clock": span[2]}


def spec_export_correlations(model_type: str, paths, labels: dict[str, str]) -> list:
    from latris.operations import psa
    from latris.operations import uncertainty as unc
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate
    from latris.schema.build_spec import SpecPsaCorrelation

    ends = {e.id: (e.from_id, e.to_id) for e in load_model(Substrate, paths.conceptual_yaml).edges}

    def name(key: str) -> tuple[str, str, str | None, Any] | None:
        target, cell = key.split("|", 1)
        quantity, sid = psa.describe_cell(cell)
        quantity, span = psa.cycles_of(quantity)
        if target in ends:
            a, b = ends[target]
            if a not in labels or b not in labels:
                return None
            label = f"{labels[a]} -> {labels[b]}"
        elif target in labels:
            label = labels[target]
        else:
            return None
        if sid and sid not in labels:
            return None
        return label, quantity, labels[sid] if sid else None, span

    out = []
    for c in unc.load(paths).correlations:
        if f"|{model_type}:" not in c.a:
            continue
        a, b = name(c.a), name(c.b)
        if a and b:
            out.append(SpecPsaCorrelation(target=a[0], quantity=a[1], strategy=a[2], other=b[0],
                                          other_quantity=b[1], other_strategy=b[2], **_spec_cycles(a[3]),
                                          **_spec_cycles(b[3], "other_"), rho=c.rho, rationale=c.rationale,
                                          source=c.source_id, origin=c.origin,
                                          **spec_checks(c)))
    return sorted(out, key=lambda c: (c.target, c.other))


def spec_apply(model_type: str, entries, verified_by: str, root: Path) -> int:

    for r in entries:
        ranges.set_range(model_type, r.target, r.distribution, dict(r.params), quantity=r.quantity,
                      strategy=r.strategy, **_cycles(r), rationale=r.rationale, source_id=r.source,
                      origin=r.origin or default_origin(verified_by),
                      checked=spec_checked(r, verified_by), root=root)
    return len(entries)


def spec_export(model_type: str, paths, labels: dict[str, str]) -> list:
    from latris.operations import psa
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate
    from latris.schema.build_spec import SpecPsaRange

    ends = {e.id: (e.from_id, e.to_id) for e in load_model(Substrate, paths.conceptual_yaml).edges}
    out = []
    for e in ranges.entries(model_type, paths):
        quantity, sid = psa.describe_cell(e.parameter_cell_id or "")
        quantity, span = psa.cycles_of(quantity)
        if e.target_id in ends:
            a, b = ends[e.target_id]
            if a not in labels or b not in labels:
                continue
            target = f"{labels[a]} -> {labels[b]}"
        elif e.target_id in labels:
            target = labels[e.target_id]
        else:
            continue
        if sid and sid not in labels:
            continue
        out.append(SpecPsaRange(target=target, quantity=quantity, strategy=labels[sid] if sid else None,
                                **_spec_cycles(span), distribution=e.distribution, params=dict(e.params),  # type: ignore[arg-type]
                                rationale=e.rationale, source=e.source_id, origin=e.origin,
                                **spec_checks(e)))
    return sorted(out, key=lambda r: (r.target, r.quantity or "", r.strategy or "", r.from_cycle or 0,
                                      r.clock))


def range_slot(model_type: str):  # noqa: ANN201
    """A decision tree's or Markov model's ranged values (``operations/ranges.py``): a payoff, a branch's value
    or probability, a chance node's or a state's set of probabilities, a cost, a utility, a hazard's rate; a
    Markov value for some cycles only, by its cycles."""
    from latris.operations.ranges import InputSlot

    def resolve(paths, target: str, o) -> InputSlot:  # noqa: ANN001
        from latris.operations import psa

        # The cycles a value holds for, where the type reads them (only a Markov model's values have cycles).
        span = {k: v for k in ("from_cycle", "to_cycle", "clock") if (v := getattr(o, k)) is not None}
        t = psa.psa_source(model_type).target(target, o.quantity, o.strategy, paths, **span)
        bounded = t["bounded"]
        return InputSlot(t["id"], t["label"], t["cell"], t["value"],
                         probability_set=t["quantity"] in ("probabilities", "leaving"),
                         bound=lambda d, p: psa._bounded(d, p, bounded and d != "dirichlet"))

    return resolve
