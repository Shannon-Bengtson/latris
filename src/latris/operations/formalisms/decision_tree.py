"""Decision tree as a formalism plugin — the best choice under uncertainty (``operations/decision_tree.py``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations import ranges as rg
from latris.operations.formalisms import (
    ChatOp,
    ChatTool,
    Formalism,
    ResultKind,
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


def threshold_lines(p: dict[str, Any]) -> list[str]:
    out = []
    for x in p["thresholds"]:
        moves = []
        if x["down"]:
            moves.append(f"falls below {x['down']['p']:.3g} ({x['down']['option']} best)")
        if x["up"]:
            moves.append(f"rises above {x['up']['p']:.3g} ({x['up']['option']} best)")
        out.append(f"P({x['uncertainty']} = {x['state']}) = {x['p']:.3g}: the best choice changes if it "
                   + (" or ".join(moves) if moves else "— never, anywhere from 0 to 1"))
    return out


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.decision_tree import describe, fmt

    u = p["units"]
    out = [describe(p) + ".", ""]
    if p.get("options"):
        out += md.table([f"{p['root']} — option", f"Expected value ({p['objective']})", ""],
                      [[o["option"], fmt(o["ev"], u), "best" if o["best"] else ""] for o in p["options"]])
    if len(p["strategy"]) > 1:
        out += ["Optimal strategy: " + "; then ".join(f"at {s['decision']}, {s['choose']}" for s in p["strategy"])
                + ".", ""]
    ev = p["evpi"]
    if ev["per_uncertainty"]:
        rows = [[x["uncertainty"], ", ".join(f"{s} {q:.3g}" for s, q in x["states"].items()),
                 fmt(x["evpi"], u), "; ".join(f"{s}: {d['choice']}" for s, d in x["by_state"].items())]
                for x in sorted(ev["per_uncertainty"], key=lambda x: -x["evpi"])]
        out += ["Expected value of perfect information — the most it is worth paying to know each uncertainty "
                "before choosing:", ""]
        out += md.table(["Uncertainty", "States", "EVPI", "Best choice if known"], rows)
        if ev["all"]:
            out += [f"Knowing everything before choosing would be worth up to {fmt(ev['all']['evpi'], u)} "
                    "(treating the uncertainties as independent).", ""]
        out += [f"Not priced: {s}." for s in ev["skipped"]]
    if p["thresholds"]:
        out += [""] + [f"- {line}" for line in threshold_lines(p)] + [""]
    if p["unverified_on_path"]:
        out += [f"Values on the optimal path nobody has verified: {', '.join(p['unverified_on_path'])}.", ""]
    return out


def _charts(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("dt-ev", {})] if p.get("options") else []


def _claims(paths, section: str) -> list[str]:
    from latris.operations import decision_tree as dt

    p = dt.analyse(root=paths.root)
    if p["problems"]:
        return [f"The decision tree is incomplete: {len(p['problems'])} structure problem(s) (e.g. "
                f"{p['problems'][0]['label']}: {p['problems'][0]['message']})"] if section == "structure" else []
    u = p["units"]
    claims: list[str] = []
    if section == "structure":
        claims.append(f"A decision tree from {p['root']}, choosing to {p['objective']} expected value"
                      + (f" in {u}" if u else "") + ".")
    elif section == "answer":
        claims.append(dt.describe(p) + ".")
        if p.get("options"):
            claims.append("Expected values: " + "; ".join(f"{o['option']} {dt.fmt(o['ev'], u)}"
                                                         for o in p["options"]) + ".")
    elif section == "sensitivity":
        claims += threshold_lines(p)
        if p["unverified_on_path"]:
            claims.append(f"The best strategy rests on unverified values: {', '.join(p['unverified_on_path'])}.")
    elif section == "implications":
        for x in sorted(p["evpi"]["per_uncertainty"], key=lambda x: -x["evpi"]):
            if x["evpi"] > 0:
                claims.append(f"Finding out {x['uncertainty']} before choosing is worth up to {dt.fmt(x['evpi'], u)}; "
                              "research costing more than that isn't worth it.")
        if not claims and p["evpi"]["per_uncertainty"]:
            claims.append("No information about the uncertainties would change the choice; decide now.")
    elif section == "gaps":
        claims += [f"Not priced: {s}." for s in p["evpi"]["skipped"]]
    return claims


def _analysed(root: Path) -> dict[str, Any]:
    """The payload a recorded run of the analysis would hold, worked out now."""
    from latris.operations import decision_tree as dt

    return dt.analyse(root=root)


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──


def _figures_shown(text: str) -> int:
    """How many significant figures a number as written shows: "1,020" three, "0.0102" three, "4.60" three.
    A whole number's trailing zeros aren't counted ("1,000" shows one)."""
    digits = text.replace(",", "").replace("-", "")
    if "." in digits:
        return len(digits.replace(".", "").lstrip("0"))
    return len(digits.lstrip("0").rstrip("0"))


def _reader_value(x: float, units: str | None, *, low: float | None = None, high: float | None = None) -> str:
    """A value of the decision as a reader is shown it: rounded (to tell ``low`` and ``high`` apart when they
    are given, at most three figures), "about" when that changed it, with its units."""
    from latris.operations import reader

    text = reader.rounded(x)
    if low is not None and high is not None and low != high:
        finer = reader.rounded(x, low=low, high=high)
        if _figures_shown(finer) <= 3:
            text = finer
    about = "" if float(text.replace(",", "")) == x else "about "
    return f"{about}{text}" + (f" {units}" if units else "")


def _reader_money(p: dict[str, Any], x: float) -> str:
    return _reader_value(x, p.get("units"))


def _reader_summary(p: dict[str, Any]) -> str:
    if p["problems"]:
        return "The decision tree is incomplete, so it gives no best choice yet."
    if not p.get("best"):
        return "The decision tree has no choice to make."
    u, options = p["units"], p["options"]
    others = [o for o in options if o["option"] != p["best"]]
    # Rounded to tell apart the two values shown, not the ends of every option's (a third option far off
    # would let two close ones read alike).
    lo, hi = sorted((p["ev"], others[0]["ev"])) if others else (p["ev"], p["ev"])
    line = f"The best first choice is {p['best']}: on average it comes to {_reader_value(p['ev'], u, low=lo, high=hi)}"
    if others:
        line += f", against {_reader_value(others[0]['ev'], u, low=lo, high=hi)} for {others[0]['option']}"
    return line + "."


def _reader_threshold_line(x: dict[str, Any]) -> str:
    """A threshold claim in the reader's form: the chance now and the chance at which the best choice
    changes, each as a count with its group, its percentage and the scale's word (``reader.chance``)."""
    from latris.operations import reader
    from latris.operations.formalisms._psa import reader_input

    name = reader_input(f"P({x['uncertainty']} = {x['state']})")
    moves = []
    if x["down"]:
        moves.append(f"falls below {reader.chance(x['down']['p'], 'cases')}, which makes {x['down']['option']} best")
    if x["up"]:
        moves.append(f"rises above {reader.chance(x['up']['p'], 'cases')}, which makes {x['up']['option']} best")
    if not moves:
        return f"No value of {name} would change the best choice (it is {reader.chance(x['p'], 'cases')} now)."
    return f"The best choice changes if {name}, now {reader.chance(x['p'], 'cases')}, {', or '.join(moves)}."


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.formalisms._psa import reader_list

    out["answer_to_question"].append(_reader_summary(p))
    if p["problems"] or not p.get("best"):
        return
    u = p["units"]
    for step in p["strategy"][1:]:
        out["answer_to_question"].append(f"Then, at {step['decision']}, choose {step['choose']}.")
    if p["thresholds"]:
        out["sensitivity"] += [_reader_threshold_line(x) for x in p["thresholds"]]
    worth = sorted((x for x in p["evpi"]["per_uncertainty"] if x["evpi"] > 0), key=lambda x: -x["evpi"])
    for x in worth:
        out["implications"].append(f"Finding out {x['uncertainty']} before choosing is worth up to "
                                   f"{_reader_value(x['evpi'], u)}; research costing more than that isn't worth it.")
    if not worth and p["evpi"]["per_uncertainty"]:
        out["implications"].append("No information about the uncertainties would change the choice: decide now.")
    if p["unverified_on_path"]:
        out["open_questions"].append(f"The best choice rests on values nobody has checked: "
                                     f"{reader_list(p['unverified_on_path'])}.")
    if p["evpi"]["skipped"]:
        out["assumptions_limitations"].append(
            "Some uncertainties weren't priced, so what finding them out is worth isn't known.")


_live_reader = live_reader(_analysed, _reader_claims)


def _reader_model_claims(paths, section: str) -> list[str]:
    """Its claims for a section someone deciding reads: the analysis's reader's form, and for sensitivity also
    the values the best choice rests on that nobody has checked."""
    from latris.operations.formalisms._psa import reader_list

    claims = _live_reader(paths, section)
    if section == "sensitivity":
        p = _analysed(paths.root)
        if not p["problems"] and p.get("best") and p["unverified_on_path"]:
            claims.append(f"The best choice rests on values nobody has checked: "
                          f"{reader_list(p['unverified_on_path'])}.")
    return claims

def _reader_psa_summary(p: dict[str, Any]) -> str:
    from latris.operations import reader

    best = next((o for o in p["outputs"] if o["output"] == p["best"]), None)
    if best is None:
        return f"Over {reader.whole(p['runs'])} runs of the uncertain inputs, no option came out best."
    mean, low, high = best["mean"], best["p5"], best["p95"]
    if not low < high:
        said = _reader_value(mean, p["units"])
    elif low <= mean <= high:
        said = reader.spread(mean, low, high, level=0.90, units=p["units"] or None, draws="runs")
    else:
        # A skewed spread of runs (many at nothing, a rare large payoff): the expected value is still the
        # mean, which the reader is told lies outside where most runs fall, never the median in its place.
        said = (f"{_reader_value(mean, p['units'])}, pulled outside where most runs fall by a few far from the "
                f"rest; {reader.between(low, high, level=0.90, draws='runs')}")
    return (f"Over {reader.whole(p['runs'])} runs of the uncertain inputs, {p['best']} has the best expected value "
            f"({said}) and comes out best in {reader.chance(best['p_best'], 'runs')}.")


def _reader_psa_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    rival = next((o for o in p["outputs"] if o["output"] == p.get("rival")), None)
    if p["p_best"] < 0.8 and rival is not None:
        out["confidence_assessment"].append(f"The best choice isn't settled: {rival['output']} comes out best in "
                                            f"{reader.chance(rival['p_best'], 'runs')}.")
    if p["evpi"] > 0:
        out["implications"].append(f"Removing all of this uncertainty before choosing is worth at most "
                                   f"{_reader_money(p, p['evpi'])}; research costing more isn't worth it.")


def _mermaid(paths, entities, edges) -> str:
    from latris.exporters.mermaid import mermaid_text
    from latris.operations import decision_tree as dt

    p = dt.analyse(root=paths.root)
    if p["problems"]:
        return ""
    lines = ["flowchart LR"]
    chosen: list[int] = []
    counter = [0]

    def walk(d: dict[str, Any]) -> str:
        nid = f"n{counter[0]}"
        counter[0] += 1
        text = mermaid_text(d["node"])
        if d["type"] == "decision":
            lines.append(f'    {nid}["{text}<br/>EV {d["ev"]:,.4g}"]')
        elif d["type"] == "chance":
            lines.append(f'    {nid}(("{text}<br/>EV {d["ev"]:,.4g}"))')
        else:
            lines.append(f'    {nid}>"{text}<br/>{d["payoff"]:,.4g}"]')
        for b in d.get("branches", []):
            child = walk(b["to"])
            label = mermaid_text(b["label"]) + (f" {b['probability']:.3g}" if b["probability"] is not None else "")
            if b["chosen"]:
                chosen.append(sum(1 for ln in lines if " --> " in ln))
            lines.append(f'    {nid} -->|"{label}"| {child}')
        return nid

    walk(p["tree"])
    if chosen:
        lines.append(f"    linkStyle {','.join(map(str, chosen))} stroke-width:3px")
    return "\n".join(lines) + "\n"


def _problems(root: Path) -> list:
    from latris.operations import decision_tree as dt

    return dt.structure_problems(root=root)


def _check(block, known, outcome: str | None) -> list[str]:
    from latris.operations.build import split_link

    problems = [f"dt node: no factor named {x.node!r}" for x in block.elements if not known(x.node)]
    problems += [f"dt payoff: no factor named {x.node!r}" for x in block.payoffs if not known(x.node)]
    problems += [f"dt share-chance: no factor named {x.node!r}" for x in block.uncertainties if not known(x.node)]
    for b in block.branches:
        ends = split_link(b.link)
        if ends is None:
            problems.append(f"dt branch {b.link!r}: write it as 'Parent -> Child'")
        else:
            problems += [f"dt branch: no factor named {n!r}" for n in ends if not known(n)]
    return (problems + _psa.spec_check("dt", block.ranges, known)
            + _psa.spec_check_correlations("dt", block.correlations, known))


def _apply(block, verified_by: str, root: Path) -> int:
    from latris.operations import decision_tree as dt

    n = 0
    if block.objective or block.units:
        dt.set_settings(objective=block.objective, units=block.units, root=root)
        n += 1
    for x in block.elements:
        dt.set_element(x.node, x.type, root=root)
        n += 1
    for x in block.uncertainties:
        dt.set_uncertainty(x.node, x.name, root=root)
        n += 1
    for b in block.branches:
        fields = {k: v for k, v in (("label", b.label), ("probability", b.probability), ("value", b.value),
                                    ("notes", b.notes)) if v is not None}
        dt.set_branch(b.link, **fields, origin=b.origin or default_origin(verified_by), source_id=b.source,
                      checked=spec_checked(b, verified_by), root=root)
        n += 1
    for x in block.payoffs:
        dt.set_payoff(x.node, x.value, origin=x.origin or default_origin(verified_by), source_id=x.source,
                      checked=spec_checked(x, verified_by), notes=x.notes, root=root)
        n += 1
    n += _psa.spec_apply("decision_tree", block.ranges, verified_by, root)
    return n + _psa.spec_apply_correlations("decision_tree", block.correlations, verified_by, root)


def _export(paths, labels: dict[str, str]):
    from latris.operations import decision_tree as dt
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate
    from latris.schema.build_spec import SpecDT, SpecDTBranch, SpecDTNode, SpecDTPayoff, SpecDTUncertainty

    nodes = sorted((SpecDTNode(node=labels[k], type=v) for k, v in dt.get_elements(root=paths.root).items()
                    if k in labels), key=lambda x: (x.type, x.node))
    if not nodes:
        return None
    sub = load_model(Substrate, paths.conceptual_yaml)
    ends = {e.id: (e.from_id, e.to_id) for e in sub.edges}
    branches = [SpecDTBranch(link=f"{labels[ends[b.target_id][0]]} -> {labels[ends[b.target_id][1]]}", label=b.label,
                             probability=b.probability, value=b.value, notes=b.notes, source=b.source_id,
                             origin=b.origin, **spec_checks(b))
                for b in dt.get_branches(root=paths.root).entries
                if b.target_id in ends and all(x in labels for x in ends[b.target_id])]
    payoffs = [SpecDTPayoff(node=labels[x.target_id], value=x.value, notes=x.notes, source=x.source_id,
                            origin=x.origin, **spec_checks(x))
               for x in dt.get_payoffs(root=paths.root).entries if x.target_id in labels]
    unc = [SpecDTUncertainty(node=labels[x.target_id], name=x.uncertainty)
           for x in dt.get_chances(root=paths.root).entries if x.target_id in labels]
    s = dt.get_settings(root=paths.root)
    return SpecDT(objective=s.objective, units=s.units, elements=nodes, branches=branches, payoffs=payoffs,
                  uncertainties=unc, ranges=_psa.spec_export("decision_tree", paths, labels),
                  correlations=_psa.spec_export_correlations("decision_tree", paths, labels))


def _run(a, root: Path) -> str:
    from latris.operations import decision_tree as dt

    payload = dt.analyse(root=root)
    if payload["problems"]:
        raise ValueError(dt.describe(payload))
    return dt.record(payload, root=root)[1]


def _definition(payload: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="dt_analyse")



# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'dt-analysis': ('analyse_decision_tree',
        'Roll back the decision tree: the best strategy by expected value, what perfect information on '
        'each uncertainty is worth (EVPI), and the probabilities at which the best choice changes. '
        'Recorded with a chart.'),
}


# How a chat assistant writes this type's build-spec block (latris-app generates each operation).
_CHAT_OPS = (
    ChatOp("formalise.definitions", 'set_dt_settings', ('objective', 'units'),
        'Whether the tree maximises or minimises, and the units of its payoffs.'),
    ChatOp("formalise.definitions", 'set_dt_element', ('elements',),
        'Make a factor a decision, chance or terminal node.'),
    ChatOp("formalise.values", 'set_dt_branch', ('branches',),
        "A branch from a node to its child ('Parent -> Child'): its label, and its probability under "
        'a chance node or value.'),
    ChatOp("formalise.values", 'set_dt_payoff', ('payoffs',),
        "A terminal node's payoff."),
    ChatOp("formalise.definitions", 'set_dt_uncertainty', ('uncertainties',),
        'Name the uncertainty a chance node resolves; chance nodes with the same name are the same '
        'uncertainty under different choices (for the value of information).'),
    ChatOp("formalise.ranges", 'set_dt_correlation', ('correlations',),
        'Two ranged values that move together (two estimates from one study): rank correlation rho, '
        '-0.99 to 0.99. The probabilistic sensitivity analysis samples them together.'),
    ChatOp("formalise.ranges", 'set_dt_range', ('ranges',),
        "How uncertain an input is, for probabilistic sensitivity analysis: a terminal node's payoff, a "
        "branch's value or probability ('Parent -> Child'), or a chance node's branch probabilities as a "
        'Dirichlet worth n observations. Beta and gamma take a mean and sd.'),
)

# ── its uncertainty problem (operations/uncertainty_problem.py) ──


def _problem(paths, _opts) -> Problem:
    from latris.operations import decision_tree as dt
    from latris.operations import decision_tree_psa as psa

    t = dt.load_tree(root=paths.root)
    if t.problems:
        raise ValueError("the decision tree is incomplete; run `latris check structure --type decision_tree`")
    scalar, sets, labels, points, apply = psa.inputs(t, rg.entries("decision_tree", paths))
    point = psa.options(t, dt.rollback(t)[0])
    order = sorted(point, key=lambda o: (-t.sign * point[o], list(point).index(o)))
    gap = f"advantage of {order[0]} over {order[1]}" if len(order) > 1 else None

    def evaluate(x: dict[str, Any]) -> dict[str, float]:
        opts = psa.options(t, dt.rollback(apply(first_parts(x, sets)))[0])
        out = {f"{o} (expected value)": v for o, v in opts.items()}
        if gap:
            out[gap] = t.sign * (opts[order[0]] - opts[order[1]])
        return out

    keys = sorted([*scalar, *sets], key=lambda k: labels[k])
    return Problem(keys, {k: labels[k] for k in keys}, {**scalar, **{k: e for k, (e, _) in sets.items()}},
                   {k: points[k] for k in keys}, evaluate, gap or f"{order[0]} (expected value)",
                   psa.fixed(t, set(scalar)), ignored_correlations("decision_tree", paths, labels),
                   units=t.settings.units, groups=set_groups(sets),
                   correlations=rg.correlations("decision_tree", paths=paths))


def _psa_money(p: dict[str, Any], x: float) -> str:
    from latris.operations.decision_tree import fmt

    return fmt(x, p["units"])


def _psa_table(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.decision_tree import fmt

    u = p["units"]
    rows = [[o["output"], fmt(o["point"], u), fmt(o["mean"], u), fmt(o["p5"], u), fmt(o["p95"], u),
             f"{o['p_best']:.0%}"] for o in p["outputs"]]
    out = md.table([f"{p['decision']} — option", "Point estimate", "Mean", "5th pct", "95th pct", "Best in"], rows)
    return [*out, f"Expected value of perfect information on the parameters: {fmt(p['evpi'], u)} — the most it is "
            "worth to remove all of this uncertainty before choosing.", ""]


def _psa_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.decision_tree import fmt

    if p["p_best"] < 0.8 and p["rival"]:
        out["confidence_assessment"].append(
            f"The best choice is not settled by the evidence: {p['rival']} comes out best in "
            f"{next(o['p_best'] for o in p['outputs'] if o['output'] == p['rival']):.0%} of the runs.")
    if p["evpi"] > 0:
        out["implications"].append(f"Research that removes the parameter uncertainty is worth at most "
                                      f"{fmt(p['evpi'], p['units'])}; anything costing more isn't.")


_PSA = _psa.result_kind(
    "decision_tree", kind="dt-psa", analysis="dt_psa", title="Decision tree: probabilistic sensitivity analysis",
    tool=ChatTool(
        "psa_decision_tree",
        "How sure is the best choice? Samples every payoff, branch value and probability given a range, rolls "
        "the tree back for each sample, and gives each option's spread of expected value, how often each is "
        "best, the value of removing the parameter uncertainty (EVPI) and which inputs drive the choice (runs, "
        "seed, sampling; thresholds: each 'Option < value' gives the share of the runs in which its expected "
        "value meets it). Recorded with a chart."),
    parts=_psa.Parts(_psa_table, _psa_money, _psa_claims, reader_summary=_reader_psa_summary,
                     reader_claims=_reader_psa_claims, reader_money=_reader_money),
    charts=lambda p: [("mc-strip", {})] if p.get("outputs") else [], chart_kinds=("mc-strip",))


# A decision-tree node → the values it holds (``ModelTypeSpec.values``): a terminal node its payoff, a chance
# node the uncertainty it resolves and its branches' probabilities as a set; a decision node holds none. A
# branch, its probability and its value are a link's, and a binding is of a factor.
_HELD_BY_ROLE = {"terminal": ("payoff",), "chance": ("chance", "probabilities")}


def _held_values(paths: Any, factor_id: str) -> frozenset[str]:
    """Which decision-tree values a factor holds, by its node type (``Formalism.held_values``)."""
    from latris.operations import decision_tree as dt

    return frozenset(_HELD_BY_ROLE.get(dt.get_elements(root=paths.root).get(factor_id, ""), ()))


register(Formalism(
    model_type="decision_tree",
    held_values=_held_values,
    predictor="latris.operations.predictors.decision_tree",
    outcome_role=None,
    outcome_refusal=("A decision tree's result is the best choice and its expected value, not one outcome factor: "
                     "give factors the type 'decision', 'chance' or 'terminal' (latris dt element <factor> decision)."),
    outcome_ids=lambda paths: set(),
    structure_problems=_problems,
    validators={
        "dt_structure": ("dt_no_root", "dt_many_roots", "dt_not_tree", "dt_cycle", "dt_no_decision"),
        "dt_nodes_complete": ("dt_dead_end", "dt_terminal_has_children", "dt_no_payoff"),
        "dt_probabilities_complete": ("dt_no_probability", "dt_probabilities_sum"),
    },
    whole_label="(tree)",
    claims=_claims,
    reader_claims=_reader_model_claims,
    centrality=False,
    own_implications=True,
    sensitivity_fallback="Complete the probabilities and payoffs to see what would change the choice.",
    results=(ResultKind(step="analyse.options", tool=ChatTool(*_TOOLS['dt-analysis']),
                        kind="dt-analysis", title="Decision tree: best choice and the value of information",
                        render=_render, analysis="dt_analyse", run=_run, definition=_definition, charts=_charts,
                        chart_kinds=("dt-ev",), reader_summary=_reader_summary, reader_claims=_reader_claims),
             _PSA),
    spec_field="decision_tree",
    spec_check=_check,
    spec_apply=_apply,
    spec_export=_export,
    chat_ops=_CHAT_OPS,
    mermaid=_mermaid,
    problem=_psa.problem(
        _problem, "latris range set", short="dt", noun="Decision tree",
        module="latris.operations.decision_tree_psa",
        algorithm="Monte Carlo rollback of the decision tree; EVPI over the parameters; Spearman rank correlation"),
    range_slot=_psa.range_slot("decision_tree"),
    range_options=frozenset({"quantity"}),
    cli=("latris.cli.dt_cmd", "dt"),
    routes="latris.server.routes.dt",
))
