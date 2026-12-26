"""Markov cohort model as a formalism plugin — costs and outcomes over time (``operations/markov.py``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations import ranges as rg
from latris.operations.formalisms import (
    ChatOp,
    ChatTool,
    Formalism,
    ResultKind,
    Verification,
    _psa,
    default_origin,
    live_reader,
    register,
    spec_checked,
    spec_checks,
)
from latris.operations.uncertainty_problem import (
    Problem,
    first_parts,
    ignored_correlations,
    set_groups,
)
from latris.schema.common import PROVENANCE_FIELDS


def _units(p: dict[str, Any]) -> tuple[str | None, str]:
    s = p["settings"]
    return s["cost_units"], s["outcome_units"] or "outcome units"


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.markov import describe, horizon, money

    cu, ou = _units(p)
    s = p["settings"]
    out = [describe(p) + ".", ""]
    out += [f"{horizon(s)}; discounting "
            f"{s['discount_rate']:.1%} for costs, "
            f"{(s['outcome_discount_rate'] if s['outcome_discount_rate'] is not None else s['discount_rate']):.1%} "
            f"for outcomes; " + ("half-cycle correction on" if s["half_cycle_correction"] else
                                 "half-cycle correction off, the cohort counted at the "
                                 + ("end" if s.get("count_at") == "end" else "start") + " of each cycle") + ".", ""]
    rows = [[r["strategy"], money(r["cost"], cu), f"{r['outcome']:.3f}", money(r["cost_undiscounted"], cu),
             f"{r['outcome_undiscounted']:.3f}"] for r in p["results"]]
    out += md.table(["Strategy", "Cost (discounted)", f"{ou} (discounted)", "Cost (undiscounted)",
                   f"{ou} (undiscounted)"], rows)
    if p.get("incremental"):
        rows = [[r["strategy"], money(r["cost"], cu), f"{r['outcome']:.3f}", r["status"],
                 (money(r["icer"], cu) + f" per {ou} vs {r['versus']}") if r["icer"] is not None
                 else (f"by {r['versus']}" if r["status"] == "dominated" else "—")] for r in p["incremental"]]
        out += ["Incremental analysis, cheapest first. A strategy is *dominated* when another costs no more and "
                "achieves at least as much; *extendedly dominated* when a mix of its neighbours would beat it.", ""]
        out += md.table(["Strategy", "Cost", ou, "Status", "ICER"], rows)
        if p.get("choice"):
            out += [f"At a willingness to pay of {money(s['wtp'], cu)} per {ou}, {p['choice']} has the highest net "
                    "monetary benefit.", ""]
    rows = [[st, *(f"{r['time_in_state'][st]:.2f}" for r in p["results"])] for st in p["states"]]
    out += [f"Expected time in each state ({s['time_units']}, undiscounted):", ""]
    out += md.table(["State", *(r["strategy"] for r in p["results"])], rows)
    gaps = []
    if p["missing_cost"]:
        gaps.append(f"no cost for {', '.join(p['missing_cost'])} (counted as 0)")
    if p["missing_utility"]:
        gaps.append(f"no utility for {', '.join(p['missing_utility'])} (counted as 0)")
    if gaps:
        out += ["Note: " + "; ".join(gaps) + ".", ""]
    return out


def _charts(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = [("markov-trace", {})]
    if p.get("incremental"):
        out.append(("markov-ce", {}))
    return out


def _claims(paths, section: str) -> list[str]:
    from latris.operations import markov
    from latris.operations.markov import horizon, money

    p = markov.analyse(root=paths.root)
    if p["problems"]:
        return [f"The Markov model is incomplete: {len(p['problems'])} structure problem(s) (e.g. "
                f"{p['problems'][0]['label']}: {p['problems'][0]['message']})"] if section == "structure" else []
    cu, ou = _units(p)
    s = p["settings"]
    claims: list[str] = []
    inc = p.get("incremental", [])
    if section == "structure":
        claims.append(f"A cohort model of {len(p['states'])} states ({', '.join(p['states'])}) over "
                      f"{horizon(s)}, comparing "
                      f"{', '.join(p['strategies'])}.")
    elif section == "answer":
        claims.append(markov.describe(p) + ".")
    elif section == "sensitivity":
        for r in inc:
            if r["icer"] is not None:
                claims.append(f"{r['strategy']} is worth choosing over {r['versus']} only if a unit of {ou} is worth "
                              f"more than {money(r['icer'], cu)} — its ICER is the threshold.")
        if p["unverified_transitions"]:
            claims.append(f"Transition probabilities not verified: {', '.join(p['unverified_transitions'][:6])}.")
    elif section == "implications":
        dominated = [r for r in inc if r["status"] != "frontier"]
        if dominated:
            claims.append("Never cost-effective, whatever the willingness to pay: "
                          + ", ".join(f"{r['strategy']} ({r['status']})" for r in dominated) + ".")
        if p.get("choice"):
            claims.append(f"At {money(s['wtp'], cu)} per {ou}, choose {p['choice']}.")
        elif inc and s["wtp"] is None:
            claims.append("Set a willingness to pay (`latris markov set-settings --wtp`) to name the strategy to "
                          "choose.")
    elif section == "gaps":
        if p["missing_cost"] or p["missing_utility"]:
            claims.append("States counted as costing nothing or worth nothing because no value is recorded: "
                          + ", ".join(sorted(set(p["missing_cost"]) | set(p["missing_utility"]))) + ".")
        if p["unsourced_transitions"]:
            claims.append(f"Transitions with no source: {', '.join(p['unsourced_transitions'][:6])}.")
    return claims


def _mermaid(paths, entities, edges) -> str:
    from latris.exporters.mermaid import mermaid_text
    from latris.operations import markov

    m = markov.load(root=paths.root)
    if m.problems or not m.states:
        return ""
    alias = {st: f"s{i}" for i, st in enumerate(m.states)}
    leaving = {a for a, _ in m.edges.values()}
    lines = ["flowchart LR"]
    for st in m.states:
        text = mermaid_text(m.labels[st])
        lines.append(f'    {alias[st]}(["{text}"])' if st in leaving else f'    {alias[st]}[["{text}"]]')
    for e, (a, b) in m.edges.items():
        base = m.prob(e, None)
        label = "hazard" if (e, None) in m.hazards else f"{base.probability:.3g}" if base else "by strategy"
        lines.append(f'    {alias[a]} -->|"{label}"| {alias[b]}')
    return "\n".join(lines) + "\n"


def _problems(root: Path) -> list:
    from latris.operations import markov

    return markov.structure_problems(root=root)


def _check(block, known, outcome: str | None) -> list[str]:
    from latris.operations.build import split_link

    problems = [f"markov element: no factor named {x.node!r}" for x in block.elements if not known(x.node)]
    for t in [*block.transitions, *block.hazards]:
        ends = split_link(t.link)
        if ends is None:
            problems.append(f"markov transition {t.link!r}: write it as 'From state -> To state'")
        else:
            problems += [f"markov transition: no factor named {n!r}" for n in ends if not known(n)]
    names = [x.state for x in block.rewards] + [x.state for x in block.start]
    names += [x.strategy for x in [*block.transitions, *block.hazards, *block.rewards] if x.strategy]
    problems += [f"markov: no factor named {n!r}" for n in names if not known(n)]
    return (problems + _psa.spec_check("markov", block.ranges, known)
            + _psa.spec_check_correlations("markov", block.correlations, known))


def _apply(block, verified_by: str, root: Path) -> int:
    from latris.operations import markov

    n = 0
    for e in block.elements:
        markov.set_element(e.node, e.type, root=root)
        n += 1
    if block.settings:
        markov.set_settings(root=root, **block.settings.model_dump(exclude_none=True))
        n += 1
    for t in block.transitions:
        markov.set_transition(t.link, t.probability, strategy=t.strategy, from_cycle=t.from_cycle,
                              to_cycle=t.to_cycle, clock=t.clock,
                              origin=t.origin or default_origin(verified_by), source_id=t.source,
                              checked=spec_checked(t, verified_by), notes=t.notes, root=root)
        n += 1
    for r in block.rewards:
        fields = {k: v for k, v in (("cost", r.cost), ("utility", r.utility), ("notes", r.notes)) if v is not None}
        markov.set_reward(r.state, strategy=r.strategy, from_cycle=r.from_cycle, to_cycle=r.to_cycle, clock=r.clock,
                          **fields,
                          origin=r.origin or default_origin(verified_by),
                          source_id=r.source, checked=spec_checked(r, verified_by), root=root)
        n += 1
    for h in block.hazards:
        markov.set_hazard(h.link, h.distribution, h.rate, shape=h.shape, hazard_ratio=h.hazard_ratio, clock=h.clock,
                          strategy=h.strategy,
                          origin=h.origin or default_origin(verified_by), source_id=h.source,
                          checked=spec_checked(h, verified_by), notes=h.notes, root=root)
        n += 1
    for s in block.start:
        markov.set_start(s.state, s.proportion, root=root)
        n += 1
    n += _psa.spec_apply("markov", block.ranges, verified_by, root)
    return n + _psa.spec_apply_correlations("markov", block.correlations, verified_by, root)


def _export(paths, labels: dict[str, str]):
    from latris.operations import markov
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate
    from latris.schema.build_spec import (
        SpecMarkov,
        SpecMarkovElement,
        SpecMarkovHazard,
        SpecMarkovReward,
        SpecMarkovSettings,
        SpecMarkovStart,
        SpecMarkovTransition,
    )

    roles = markov.get_elements(root=paths.root)
    elements = sorted((SpecMarkovElement(node=labels[k], type=v) for k, v in roles.items() if k in labels),
                      key=lambda x: (x.type, x.node))
    if not elements:
        return None
    ends = {e.id: (e.from_id, e.to_id) for e in load_model(Substrate, paths.conceptual_yaml).edges}
    trans = [SpecMarkovTransition(link=f"{labels[ends[t.target_id][0]]} -> {labels[ends[t.target_id][1]]}",
                                  probability=t.probability, strategy=labels.get(t.strategy) if t.strategy else None,
                                  from_cycle=t.from_cycle, to_cycle=t.to_cycle, clock=t.clock, notes=t.notes,
                                  source=t.source_id,
                                  origin=t.origin,
                                  **spec_checks(t))
             for t in markov.get_transitions(root=paths.root).entries
             if t.target_id in ends and all(x in labels for x in ends[t.target_id])]
    rewards = [SpecMarkovReward(state=labels[r.target_id], strategy=labels.get(r.strategy) if r.strategy else None,
                                from_cycle=r.from_cycle, to_cycle=r.to_cycle, clock=r.clock, cost=r.cost,
                                utility=r.utility,
                                notes=r.notes, source=r.source_id, origin=r.origin,
                                **spec_checks(r))
               for r in markov.get_rewards(root=paths.root).entries if r.target_id in labels]
    hazards = [SpecMarkovHazard(link=f"{labels[ends[h.target_id][0]]} -> {labels[ends[h.target_id][1]]}",
                                distribution=h.distribution, rate=h.rate, shape=h.shape,
                                hazard_ratio=h.hazard_ratio, clock=h.clock,
                                strategy=labels.get(h.strategy) if h.strategy else None, notes=h.notes,
                                source=h.source_id, origin=h.origin, **spec_checks(h))
               for h in markov.get_hazards(root=paths.root).entries
               if h.target_id in ends and all(x in labels for x in ends[h.target_id])]
    start = [SpecMarkovStart(state=labels[s.target_id], proportion=s.proportion)
             for s in markov.get_start(root=paths.root).entries if s.target_id in labels]
    st = markov.get_settings(root=paths.root)
    settings = SpecMarkovSettings(**st.model_dump(exclude={"model_type", *PROVENANCE_FIELDS}))
    return SpecMarkov(elements=elements, settings=settings, transitions=trans, hazards=hazards, rewards=rewards,
                      start=start,
                      ranges=_psa.spec_export("markov", paths, labels),
                      correlations=_psa.spec_export_correlations("markov", paths, labels))


def _run(a, root: Path) -> str:
    from latris.operations import markov

    payload = markov.analyse(root=root)
    if payload["problems"]:
        raise ValueError(markov.describe(payload))
    return markov.record(payload, root=root)[1]


def _definition(payload: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="markov_analyse")



# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'markov-analysis': ('analyse_markov',
        'Run the Markov cohort model: state occupancy per cycle, discounted costs and outcomes per '
        'strategy, and the incremental analysis (ICERs, dominance, the strategy to choose at the '
        'willingness to pay). Recorded with charts.'),
}


# How a chat assistant writes this type's build-spec block (latris-app generates each operation).
_CHAT_OPS = (
    ChatOp("formalise.definitions", 'set_markov_settings', ('settings',),
        'Cycles, cycle length, discount rates, half-cycle correction, willingness to pay, and cost '
        'and outcome units.'),
    ChatOp("formalise.definitions", 'set_markov_element', ('elements',),
        'Make a factor a health state (or other state) or a strategy.'),
    ChatOp("formalise.values", 'set_markov_transition', ('transitions',),
        "The probability per cycle of moving 'From -> To' (optionally for one strategy)."),
    ChatOp("formalise.values", 'set_markov_hazard', ('hazards',),
        "A transition's probability from a survival distribution, cycle by cycle: exponential (rate), Weibull "
        "(rate, shape) or Gompertz (rate, shape), by time since the start or time in the from-state (clock "
        "'state', a tunnel state); optionally for one strategy, which may give only a hazard_ratio on the "
        "shared hazard (proportional hazards)."),
    ChatOp("formalise.values", 'set_markov_reward', ('rewards',),
        "A state's cost and utility per cycle (optionally for one strategy)."),
    ChatOp("formalise.values", 'set_markov_start', ('start',),
        'The share of the cohort starting in a state.'),
    ChatOp("formalise.ranges", 'set_markov_correlation', ('correlations',),
        'Two ranged values that move together (e.g. two rates from one cohort): rank correlation rho, -0.99 to '
        '0.99, each end with its quantity and strategy where needed. The PSA samples them together.'),
    ChatOp("formalise.ranges", 'set_markov_range', ('ranges',),
        "How uncertain an input is, for probabilistic sensitivity analysis: a transition ('From -> To'), a "
        "state's cost or utility (quantity), or a state's transitions out as a Dirichlet (quantity 'leaving'); "
        'optionally for one strategy. Beta (probabilities, utilities) and gamma (costs) take a mean and sd.'),
)

# ── its uncertainty problem (operations/uncertainty_problem.py) ──


def _problem(paths, opts) -> Problem:
    """``opts["rescaled"]``, a list, if given, gets one entry for each evaluation in which a strategy's
    sampled transitions out of a state summed past 1 and were rescaled."""
    from latris.operations import markov
    from latris.operations import markov_psa as psa

    m = markov.load(root=paths.root)
    if m.problems:
        raise ValueError("the Markov model is incomplete; run `latris check structure --type markov`")
    scalar, sets, labels, points, _leaving, apply = psa.inputs(m, rg.entries("markov", paths))
    s = m.settings
    strategies = m.strategy_names()
    names = [m.labels[x] if x else markov.BASE_CASE for x in strategies]
    ou = s.outcome_units or "outcome"
    point = {n: markov.totals(m, x)[:2] for n, x in zip(names, strategies, strict=True)}
    pair = None
    if len(names) > 1 and s.wtp is not None:
        nmb = {n: s.wtp * o - c for n, (c, o) in point.items()}
        a, b = sorted(nmb, key=lambda n: -nmb[n])[:2]
        pair = (a, b, f"net monetary benefit of {a} over {b}")

    def evaluate(x: dict[str, Any]) -> dict[str, float]:
        mi = apply(first_parts(x, sets))
        out: dict[str, float] = {}
        rescaled = False
        for n, st in zip(names, strategies, strict=True):
            c, o, r = markov.totals(mi, st, rescale=True)
            out[f"{n} cost"], out[f"{n} {ou}"] = c, o
            rescaled = rescaled or r
        if rescaled and "rescaled" in opts:
            opts["rescaled"].append(1)
        if pair:
            a, b, label = pair
            out[label] = (s.wtp * out[f"{a} {ou}"] - out[f"{a} cost"]) - (s.wtp * out[f"{b} {ou}"] - out[f"{b} cost"])
        return out

    keys = sorted([*scalar, *sets], key=lambda k: labels[k])
    primary = pair[2] if pair else f"{names[0]} {ou}"
    return Problem(keys, {k: labels[k] for k in keys}, {**scalar, **{k: e for k, (e, _) in sets.items()}},
                   {k: points[k] for k in keys}, evaluate, primary, [], ignored_correlations("markov", paths, labels),
                   units=s.cost_units if pair else ou, groups=set_groups(sets),
                   correlations=rg.correlations("markov", paths=paths))


def _psa_money(p: dict[str, Any], x: float) -> str:
    from latris.operations.markov_psa import money

    return money(x, p["cost_units"])


def _psa_table(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.markov_psa import money

    cu, ou = p["cost_units"], p["outcome_units"] or "outcome"
    rows = [[s["strategy"], money(s["cost"]["mean"], cu),
             f"{money(s['cost']['p5'], cu)} – {money(s['cost']['p95'], cu)}",
             f"{s['outcome']['mean']:.3f}", f"{s['outcome']['p5']:.3f} – {s['outcome']['p95']:.3f}"]
            for s in p["strategies"]]
    out = md.table(["Strategy", "Mean cost", "Cost, 90% of runs", f"Mean {ou}", f"{ou}, 90% of runs"], rows)
    if p["incremental"]:
        rows = [[r["strategy"], r["status"],
                 (money(r["icer"], cu) + f" per {ou} vs {r['versus']}") if r["icer"] is not None
                 else (f"by {r['versus']}" if r["status"] == "dominated" else "—")] for r in p["incremental"]]
        out += ["Incremental analysis on the probabilistic means:", ""]
        out += md.table(["Strategy", "Status", "ICER"], rows)
    c = p["ceac"]
    if len(c["strategies"]) > 1:
        picks = sorted({0, len(c["wtp"]) // 4, len(c["wtp"]) // 2, 3 * len(c["wtp"]) // 4, len(c["wtp"]) - 1})
        rows = [[money(c["wtp"][i], cu), *(f"{c['p'][j][i]:.0%}" for j in range(len(c["strategies"]))),
                 c["frontier"][i], money(c["evpi"][i], cu)] for i in picks]
        out += [f"Probability each strategy is the most cost-effective, by willingness to pay per {ou} (the "
                "acceptability curve), the strategy with the highest expected net benefit, and the EVPI per "
                "person:", ""]
        out += md.table([f"Willingness to pay per {ou}", *c["strategies"], "Choose", "EVPI"], rows)
    if p["rescaled_runs"]:
        out += [f"In {p['rescaled_runs']} run(s) the sampled probabilities of leaving a state summed to more "
                "than 1 and were scaled down to 1; a Dirichlet on the state avoids this.", ""]
    return out


def _psa_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.markov_psa import money

    if not p.get("choice"):
        return
    if p["p_cost_effective"] < 0.8:
        out["confidence_assessment"].append(
            f"{p['choice']} is the most cost-effective at the willingness to pay in only "
            f"{p['p_cost_effective']:.0%} of the runs.")
    if p["evpi"] > 0:
        out["implications"].append(f"Further research is worth at most {money(p['evpi'], p['cost_units'])} per person "
                                      "affected by the decision (the EVPI at the willingness to pay).")


def _analysed(root: Path) -> dict[str, Any]:
    """The payload a recorded run of the analysis would hold, worked out now."""
    from latris.operations import markov

    return markov.analyse(root=root)


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──


def _about(x: float) -> tuple[str, str]:
    from latris.operations import reader

    text = reader.rounded(x)
    return ("" if float(text.replace(",", "")) == x else "about "), text


def _reader_money(x: float, units: str | None) -> str:
    """A cost as a reader is shown it: rounded, a currency of a symbol or two before the number."""
    about, text = _about(x)
    return about + _with_currency(text, units)


def _reader_given_money(x: float, units: str | None) -> str:
    """An amount someone set (a willingness to pay), as they gave it: never rounded."""
    from latris.operations import reader

    return _with_currency(reader.given(x), units)


def _with_currency(text: str, units: str | None) -> str:
    if units and len(units) <= 2:
        sign, text = ("-", text[1:]) if text.startswith("-") else ("", text)
        return f"{sign}{units}{text}"
    return text + (f" {units}" if units else "")


def _reader_amount(x: float, units: str | None) -> str:
    about, text = _about(x)
    return f"{about}{text} {units or 'outcome units'}"


def _reader_horizon(s: dict[str, Any]) -> str:
    from latris.operations import reader

    n, length, unit = s["num_cycles"], s["cycle_length"], str(s["time_units"])
    if length == 1:
        return f"{reader.whole(n)} {unit if n != 1 or not unit.endswith('s') else unit[:-1]}"
    return f"{reader.whole(n)} cycles of {reader.given(length)} {unit}"


def _reader_summary(p: dict[str, Any]) -> str:
    if p["problems"]:
        return "The Markov model is incomplete, so it gives no result yet."
    s = p["settings"]
    cu, ou = s["cost_units"], s["outcome_units"] or "outcome units"
    if p.get("choice") and s.get("wtp") is not None:
        r = next(r for r in p["results"] if r["strategy"] == p["choice"])
        return (f"At {_reader_given_money(s['wtp'], cu)} per {ou}, {p['choice']} is the better choice: over "
                f"{_reader_horizon(s)} it costs {_reader_money(r['cost'], cu)} and gives "
                f"{_reader_amount(r['outcome'], ou)} per person.")
    first = p["results"][0]
    return (f"Over {_reader_horizon(s)}, {first['strategy']} costs {_reader_money(first['cost'], cu)} and gives "
            f"{_reader_amount(first['outcome'], ou)} per person.")


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader
    from latris.operations.formalisms._psa import reader_list

    out["answer_to_question"].append(_reader_summary(p))
    if p["problems"]:
        return
    s = p["settings"]
    cu, ou = s["cost_units"], s["outcome_units"] or "outcome units"
    for r in p["results"]:
        out["answer_to_question"].append(f"{r['strategy']}: costs {_reader_money(r['cost'], cu)} and gives "
                                         f"{_reader_amount(r['outcome'], ou)} per person.")
    if len(p["results"]) > 1 and len({reader.rounded(r["outcome"]) for r in p["results"]}) == 1:
        out["answer_to_question"].append(f"The strategies give nearly the same {ou}; what separates them is cost.")
    for r in p.get("incremental", []):
        if r["icer"] is not None:
            out["answer_to_question"].append(f"Each extra {ou} {r['strategy']} gives over {r['versus']} costs "
                                             f"{_reader_money(r['icer'], cu)}.")
        elif r["status"] == "dominated":
            out["answer_to_question"].append(f"{r['strategy']} is ruled out: {r['versus']} costs less and gives more.")
        elif r["status"] != "frontier":
            out["answer_to_question"].append(f"{r['strategy']} is ruled out: a mix of the other strategies gives more "
                                             "for the money.")
    rc, ro = s["discount_rate"], s["outcome_discount_rate"]
    if rc or ro:
        def rate(x: float) -> str:
            return f"{reader.given(round(x * 100, 10))}%"  # set by a person; the product's own noise is taken off
        out["assumptions_limitations"].append(
            f"Costs and outcomes are discounted by {rate(rc)} a year." if ro is None or ro == rc else
            f"Costs are discounted by {rate(rc)} a year and outcomes by {rate(ro)}.")
    if p["unverified_transitions"]:
        out["open_questions"].append(f"The chances of moving between these states haven't been checked: "
                                     f"{reader_list(p['unverified_transitions'])}.")
    if p.get("unsourced_transitions"):
        out["open_questions"].append(f"These chances of moving between states have no source: "
                                     f"{reader_list(p['unsourced_transitions'])}.")
    if p.get("missing_cost"):
        out["open_questions"].append(f"No cost is given for {reader_list(p['missing_cost'])}.")
    if p.get("missing_utility"):
        out["open_questions"].append(f"No {ou} weight is given for {reader_list(p['missing_utility'])}.")


_live_reader = live_reader(_analysed, _reader_claims)


def _reader_model_claims(paths, section: str) -> list[str]:
    """Its claims for a section someone deciding reads: the analysis's reader's form; for sensitivity the price
    at which each choice turns, which that form says only as what an extra unit costs; and for implications
    what to choose, which it doesn't say."""
    from latris.operations.formalisms._psa import reader_list

    if section not in ("sensitivity", "implications"):
        return _live_reader(paths, section)
    p = _analysed(paths.root)
    if p["problems"]:
        return []
    s = p["settings"]
    cu, ou = s["cost_units"], s["outcome_units"] or "outcome units"
    inc = p.get("incremental", [])
    if section == "implications":
        out = []
        ruled_out = [r["strategy"] for r in inc if r["status"] != "frontier"]
        if ruled_out:
            out.append(f"{reader_list(ruled_out)} {'is' if len(ruled_out) == 1 else 'are'} never the best value, "
                       f"whatever each {ou} is worth.")
        if p.get("choice"):
            out.append(f"If each {ou} is worth {_reader_given_money(s['wtp'], cu)}, choose {p['choice']}.")
        elif inc and s["wtp"] is None:
            out.append(f"Which strategy to choose depends on what each {ou} is worth to whoever decides; once that "
                       "is set, the model names it.")
        return out
    claims = [f"{r['strategy']} is worth choosing over {r['versus']} only if each extra {ou} is worth more than "
              f"{_reader_money(r['icer'], cu)}." for r in p.get("incremental", []) if r["icer"] is not None]
    if p["unverified_transitions"]:
        claims.append(f"The chances of moving between these states haven't been checked: "
                      f"{reader_list(p['unverified_transitions'])}.")
    return claims

def _reader_psa_summary(p: dict[str, Any]) -> str:
    from latris.operations import reader

    cu, ou = p["cost_units"], p["outcome_units"] or "outcome units"
    if not p.get("choice"):
        return f"Over {reader.whole(p['runs'])} runs of the uncertain inputs, no strategy is the most cost-effective."
    return (f"Over {reader.whole(p['runs'])} runs of the uncertain inputs, at "
            f"{_reader_given_money(p['wtp'], cu)} per {ou}, {p['choice']} is the most "
            f"cost-effective in {reader.chance(p['p_cost_effective'], 'runs')}.")


def _reader_psa_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    if not p.get("choice"):
        return
    if p["p_cost_effective"] < 0.8:
        out["confidence_assessment"].append(
            f"The choice isn't settled: {p['choice']} is the most cost-effective in only "
            f"{reader.chance(p['p_cost_effective'], 'runs')}.")
    if p["evpi"] > 0:
        out["implications"].append(f"Removing all of this uncertainty before deciding is worth at most "
                                   f"{_reader_money(p['evpi'], p['cost_units'])} per person affected.")


_PSA = _psa.result_kind(
    "markov", kind="markov-psa", analysis="markov_psa",
    title="Markov cohort model: probabilistic sensitivity analysis",
    tool=ChatTool(
        "psa_markov",
        "How sure is the cost-effectiveness? Samples every transition, cost and utility given a range, reruns the "
        "cohort for each sample, and gives each strategy's spread of cost and outcome, the probabilistic ICERs, "
        "the probability each strategy is cost-effective at each willingness to pay (acceptability curve), the "
        "EVPI and which inputs drive the decision (runs, seed, sampling; thresholds: each 'Strategy cost < value' "
        "or 'Strategy QALY > value' gives the share of the runs that meet it). Recorded with a chart."),
    parts=_psa.Parts(_psa_table, _psa_money, _psa_claims, per=" per person", reader_summary=_reader_psa_summary,
                     reader_claims=_reader_psa_claims, reader_money=lambda p, x: _reader_money(x, p["cost_units"])),
    charts=lambda p: [("markov-ceac", {})] if len(p["ceac"]["strategies"]) > 1 else [],
    chart_kinds=("markov-ceac",))


# What a Markov state holds of the type's values (``ModelTypeSpec.values``): its costs and utilities (its
# reward) and its share of the starting cohort, and its leaving once a transition leaves it. A strategy holds
# none; a transition, a hazard and a hazard's rate, shape and ratio are a link's, and a binding is of a factor.
_HELD_BY_STATE = ("reward", "cost", "utility", "start")


def _held_values(paths: Any, factor_id: str) -> frozenset[str]:
    """Which Markov values a factor holds: a state its reward, cost, utility and start, and its leaving when a
    transition leaves it (``Formalism.held_values``)."""
    from latris.operations import markov

    if markov.get_elements(root=paths.root).get(factor_id) != "state":
        return frozenset()
    m = markov.load(root=paths.root)
    leaves = any(a == factor_id for a, _ in m.edges.values())
    return frozenset((*_HELD_BY_STATE, *(("leaving",) if leaves else ())))


register(Formalism(
    model_type="markov",
    held_values=_held_values,
    predictor="latris.operations.predictors.markov",
    data_tester="latris.operations.markov_data_test",
    outcome_role=None,
    outcome_refusal=("A Markov model's results are each strategy's costs and outcomes, not one outcome factor: give "
                     "factors the element 'state' or 'strategy' (latris markov element <factor> state)."),
    outcome_ids=lambda paths: set(),
    structure_problems=_problems,
    validators={
        "mk_states": ("mk_too_few_states", "mk_no_start", "mk_start_sum"),
        "mk_transitions": ("mk_no_transitions", "mk_bad_transition", "mk_prob_sum", "mk_overlap",
                           "mk_state_time_limit", "mk_transition_left_out"),
    },
    verification={
        "conservation": Verification(
            kinds=("mk_prob_sum", "mk_start_sum"),
            passed="The starting cohort sums to one, and no state's transition probabilities exceed one."),
    },
    claims=_claims,
    reader_claims=_reader_model_claims,
    centrality=False,
    own_implications=True,
    sensitivity_fallback="Complete the model to see the thresholds at which the choice changes.",
    results=(ResultKind(step="analyse.options", tool=ChatTool(*_TOOLS['markov-analysis']),
                        kind="markov-analysis", title="Markov cohort model: costs, outcomes and cost-effectiveness",
                        render=_render, analysis="markov_analyse", run=_run, definition=_definition,
                        charts=_charts, chart_kinds=("markov-trace", "markov-ce"),
                        reader_summary=_reader_summary, reader_claims=_reader_claims),
             _PSA),
    spec_field="markov",
    spec_check=_check,
    spec_apply=_apply,
    spec_export=_export,
    chat_ops=_CHAT_OPS,
    mermaid=_mermaid,
    problem=_psa.problem(
        _problem, "latris range set", short="markov", noun="Markov cohort model",
        module="latris.operations.markov_psa",
        algorithm="Monte Carlo through the cohort model; incremental analysis on the means; cost-effectiveness "
                  "acceptability curve and EVPI over a willingness-to-pay grid; Spearman rank correlation"),
    range_slot=_psa.range_slot("markov"),
    range_options=frozenset({"quantity", "strategy", "from_cycle", "to_cycle", "clock"}),
    cli=("latris.cli.markov_cmd", "markov"),
    routes="latris.server.routes.markov",
))
