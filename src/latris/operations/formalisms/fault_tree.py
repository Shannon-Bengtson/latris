"""Fault tree as a formalism plugin — gates down to basic events (``operations/fault_tree.py``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import (
    ChatOp,
    ChatTool,
    Formalism,
    ResultKind,
    _risk_mc,
    default_origin,
    live_reader,
    register,
    spec_checked,
    spec_checks,
)


def _claims(paths, section: str) -> list[str]:
    """Fault-tree claims for one section, from the live analysis."""
    from latris.operations import fault_tree

    p = fault_tree.analyse(root=paths.root)
    claims: list[str] = []
    if p["problems"]:
        if section == "structure":
            claims.append(f"The fault tree is incomplete: {len(p['problems'])} structure problem(s) "
                          f"(e.g. {p['problems'][0]['label']}: {p['problems'][0]['message']})")
        return claims
    if p["error"]:
        return [p["error"]] if section == "structure" else []
    imp = p["importance"]
    if section == "structure":
        c = p["counts"]
        claims.append(f"Fault tree for {p['top']}: {c['intermediate_event']} intermediate event(s), "
                      f"{c['basic_event']} basic and {c['undeveloped_event']} undeveloped event(s).")
        claims.append(fault_tree.describe(p) + ".")
        if p["outside_inputs"]:
            claims.append(f"Left out of the tree (no fault-tree type): {', '.join(p['outside_inputs'][:5])}.")
    elif section == "answer":
        if p["quantified"]:
            claims.append(f"Probability of {p['top']}: {p['probability']['exact']:.3g} (exact, assuming the basic "
                          "events are independent).")
            top = p["cut_sets"][:3]
            if top:
                claims.append("Most likely ways it happens: " + "; ".join(
                    f"{' AND '.join(c['events'])} ({c['probability']:.3g})" for c in top) + ".")
        else:
            claims.append(f"{p['top']} can happen in {p['cut_sets_total']} minimal way(s); it isn't quantified "
                          f"until every basic event has a probability.")
        if p["single_points"]:
            claims.append(f"Single points of failure — one event alone causes {p['top']}: "
                          f"{', '.join(p['single_points'])}.")
    elif section == "sensitivity" and imp:
        claims.append("Basic events by importance (Fussell–Vesely: the share of the top-event probability that "
                      "needs the event):")
        claims += [f"  - {i['event']}: {i['fussell_vesely']:.2f}" + (" (value not verified)" if i["weak"] else "")
                   for i in imp[:5]]
        weak = [i["event"] for i in imp[:3] if i["weak"]]
        if weak:
            claims.append(f"The most important values nobody has verified yet: {', '.join(weak)} — check these first.")
    elif section == "implications":
        if p["single_points"]:
            claims.append(f"Redundancy or a barrier at a single point of failure removes a whole way {p['top']} "
                          f"happens: {', '.join(p['single_points'])}.")
        if imp:
            claims.append("Largest reductions in the top-event probability if these events could not happen "
                          "(Fussell–Vesely):")
            claims += [f"  - {i['event']} ({i['fussell_vesely']:.0%} of the probability)" for i in imp[:3]]
    elif section == "gaps":
        if p["missing_probabilities"]:
            claims.append(f"Basic events without a probability: {', '.join(p['missing_probabilities'][:5])}"
                          + (f" (+{len(p['missing_probabilities']) - 5} more)." if len(p["missing_probabilities"]) > 5
                             else "."))
        unsourced = [i["event"] for i in imp if not i["source"]]
        if unsourced:
            claims.append(f"Probabilities with no stated source: {', '.join(unsourced[:5])}.")
    return claims


def _analysed(root: Path) -> dict[str, Any]:
    """The payload a recorded run of the analysis would hold, worked out now."""
    from latris.operations import fault_tree

    return fault_tree.analyse(root=root)


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──


def _reader_summary(p: dict[str, Any]) -> str:
    from latris.operations import reader

    if p["problems"]:
        return "The fault tree isn't complete yet, so nothing can be said about how likely its top event is."
    if p["error"]:
        return f"The fault tree couldn't be worked through: {p['error']}"
    if p["quantified"]:
        return f"{p['top']} happens in {reader.chance(p['probability']['exact'], 'cases')}."
    return (f"{p['top']} can come about in {p['cut_sets_total']} distinct ways; how likely it is isn't worked out "
            "until every basic event has a probability.")


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader

    if p["problems"] or p["error"]:
        return
    top = p["top"]
    out["answer_to_question"].append(_reader_summary(p))
    if p["quantified"]:
        for c in p["cut_sets"][:3]:
            if c["probability"] is None:
                continue
            how = (f"{c['events'][0]} alone" if len(c["events"]) == 1
                   else f"{_risk_mc.and_words(c['events'])} all together")
            out["answer_to_question"].append(f"One way it happens, {how}: {reader.chance(c['probability'], 'cases')}.")
    if p["single_points"]:
        out["answer_to_question"].append(
            f"Any one of these alone brings about {top}: {_risk_mc.and_words(p['single_points'])}.")
        out["implications"].append(
            f"A second, independent safeguard against {_risk_mc.and_words(p['single_points'])} would close a whole "
            f"way {top} comes about." if len(p["single_points"]) == 1 else
            f"A second, independent safeguard against any one of {_risk_mc.and_words(p['single_points'])} would "
            f"close a whole way {top} comes about.")
    important = [i for i in p["importance"][:3] if i["fussell_vesely"] > 0]
    for i in important:
        out["sensitivity"].append(
            f"{i['event']} is part of the ways that make up {reader.percent(i['fussell_vesely'])} of the chance of "
            f"{top}" + (": its probability hasn't been checked." if i["weak"] else "."))
    if important:
        first = important[0]
        out["implications"].append(
            f"Preventing {first['event']} would take away {reader.percent(first['fussell_vesely'])} of the chance "
            f"of {top}.")
    weak = [i["event"] for i in important if i["weak"]]
    if weak:
        out["open_questions"].append(
            f"How well {'is the probability' if len(weak) == 1 else 'are the probabilities'} of "
            f"{_risk_mc.and_words(weak)} known? Nobody has checked {'it' if len(weak) == 1 else 'them'}, and "
            f"{'it matters' if len(weak) == 1 else 'they matter'} most to the chance of {top}.")
    if p["missing_probabilities"]:
        missing = p["missing_probabilities"]
        named = (_risk_mc.and_words(missing) if len(missing) <= 5
                 else ", ".join(missing[:5]) + " and the other basic events still without one")
        out["open_questions"].append(
            f"What {'is the probability' if len(missing) == 1 else 'are the probabilities'} of {named}? Without "
            f"{'it' if len(missing) == 1 else 'them'}, how likely {top} is can't be worked out.")
    if p["quantified"]:
        out["assumptions_limitations"].append(
            f"The chance of {top} assumes its basic events happen independently of one another: a cause they "
            "share would make it higher.")


def _charts(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("ft-importance", {})] if p.get("importance") else []


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.fault_tree import describe

    out = [describe(p) + ".", ""]
    if p.get("quantified"):
        pr = p["probability"]
        out += [f"Top-event probability: **{md.fmt(pr['exact'])}** (exact, assuming independent basic events); "
                f"rare-event approximation {md.fmt(pr['rare_event'])}, min-cut upper bound "
                f"{md.fmt(pr['min_cut_upper_bound'])}.", ""]
    if p.get("cut_sets"):
        rows = [[" AND ".join(c["events"]), str(c["order"]), md.fmt(c["probability"])]
                for c in p["cut_sets"][:md.MAX_ROWS]]
        out += md.table(["Minimal cut set", "Order", "Probability"], rows)
        if p["cut_sets_total"] > md.MAX_ROWS:
            out += [f"_…and {p['cut_sets_total'] - md.MAX_ROWS} more cut set(s)._", ""]
    if p.get("importance"):
        rows = [
            [i["event"], md.fmt(i["probability"]), f"{i['fussell_vesely']:.3f}", md.fmt(i["birnbaum"]),
             md.fmt(i["raw"]) if i["raw"] is not None else "—",
             i["origin"] + (f" ({i['source']})" if i["source"] else "") + ("; not verified" if i["weak"] else "")]
            for i in p["importance"][:md.MAX_ROWS]
        ]
        out += ["Importance, most first. *Fussell–Vesely*: the share of the top-event probability that needs the "
                "event; *Birnbaum*: how far the top-event probability moves between the event surely happening "
                "and surely not; *RAW*: how many times likelier the top event is if the event happens.", ""]
        out += md.table(["Basic event", "Probability", "Fussell–Vesely", "Birnbaum", "RAW", "Where it came from"],
                      rows)
    if p.get("outside_inputs"):
        out += ["Left out of the tree (inputs from factors that have no fault-tree type): "
                + "; ".join(p["outside_inputs"]) + ".", ""]
    return out


def _mermaid(paths, entities, edges) -> str:
    """Top event at the top; each gated event names its gate; leaves show their probability."""
    from latris.exporters.mermaid import mermaid_text
    from latris.operations.fault_tree import EDGE_KINDS, get_events, get_gates, get_probabilities

    events = get_events(root=paths.root)
    members = [e for e in entities if e.id in events]
    if not members:
        return ""
    gates = {g.target_id: g for g in get_gates(root=paths.root).entries}
    probs = {p.target_id: p.probability for p in get_probabilities(root=paths.root).entries}
    alias = {e.id: f"n{i}" for i, e in enumerate(members)}
    lines = ["flowchart TB"]
    for e in members:
        text = mermaid_text(e.label)
        g = gates.get(e.id)
        if g:
            text += f"<br/>{'VOTE ' + str(g.k) if g.gate == 'vote' else g.gate.upper()}"
        if e.id in probs:
            text += f"<br/>p = {probs[e.id]:.3g}"
        shape = ('(["', '"])') if events[e.id] == "basic_event" else (
            ('{{"', '"}}') if events[e.id] == "undeveloped_event" else ('["', '"]'))
        lines.append(f"    {alias[e.id]}{shape[0]}{text}{shape[1]}")
    for ed in edges:
        if ed.kind in EDGE_KINDS and ed.from_id in alias and ed.to_id in alias:
            lines.append(f"    {alias[ed.to_id]} --- {alias[ed.from_id]}")
    return "\n".join(lines) + "\n"


def _export(paths, labels: dict[str, str]):  # noqa: ANN001, ANN202
    """Fault-tree event types, gates and probabilities as spec entries."""
    from latris.operations import fault_tree as ft
    from latris.schema.build_spec import SpecFT, SpecFTEvent, SpecFTGate, SpecFTProbability
    from latris.schema.fault_tree import FT_EVENT_TYPES

    events = sorted(
        (SpecFTEvent(node=labels[eid], type=t) for eid, t in ft.get_events(root=paths.root).items() if eid in labels),
        key=lambda e: (FT_EVENT_TYPES.index(e.type), e.node),
    )
    if not events:
        return None
    gates = [SpecFTGate(node=labels[g.target_id], gate=g.gate, k=g.k)
             for g in ft.get_gates(root=paths.root).entries if g.target_id in labels]
    probs = [
        SpecFTProbability(node=labels[p.target_id], probability=p.probability, source=p.source_id, origin=p.origin,
                          **spec_checks(p), notes=p.notes)
        for p in ft.get_probabilities(root=paths.root).entries if p.target_id in labels
    ]
    return SpecFT(events=events, gates=gates, probabilities=probs,
                  uncertainty=_risk_mc.spec_export("fault_tree", paths, labels))


def _apply(spec_ft, verified_by: str, root: Path) -> int:
    """Event types first (gates and probabilities need them), then gates, then probabilities."""
    from latris.operations import fault_tree as ft_ops

    origin_default = default_origin(verified_by)
    n = 0
    for e in spec_ft.events:
        ft_ops.set_event(e.node, e.type, root=root)
        n += 1
    for g in spec_ft.gates:
        ft_ops.set_gate(g.node, g.gate, k=g.k, root=root)
        n += 1
    for p in spec_ft.probabilities:
        ft_ops.set_probability(
            p.node, p.probability, origin=p.origin or origin_default, source_id=p.source,
            checked=spec_checked(p, verified_by),
            notes=p.notes, root=root,
        )
        n += 1
    return n + _risk_mc.spec_apply("fault_tree", spec_ft.uncertainty, verified_by, root)


def _outcome_ids(paths) -> set[str]:
    from latris.operations import fault_tree
    from latris.operations.membership import left_out

    out = left_out(paths, "fault_tree")  # a top event left out of the tree isn't its outcome
    return {eid for eid, t in fault_tree.get_events(root=paths.root).items() if t == "top_event" and eid not in out}


def _set_outcome(target: str, root: Path) -> Any:
    from latris.operations import fault_tree

    return fault_tree.set_event(target, "top_event", root=root)


def _problems(root: Path) -> list:
    from latris.operations import fault_tree

    return fault_tree.structure_problems(root=root)


def _check(block, known, outcome: str | None) -> list[str]:
    problems = []
    for where, nodes in (("ft event", [x.node for x in block.events]),
                         ("ft gate", [x.node for x in block.gates]),
                         ("ft probability", [x.node for x in block.probabilities])):
        for n in nodes:
            if not known(n):
                problems.append(f"{where}: no factor named {n!r}")
    for g in block.gates:
        if (g.gate == "vote") != (g.k is not None):
            problems.append(f"ft gate {g.node!r}: k goes with a vote gate, and only with one")
    for e in block.events:
        if outcome and e.node.casefold() == outcome.casefold() and e.type != "top_event":
            problems.append(f"ft event: {e.node!r} is the outcome, so it is the top event, not {e.type}")
    return problems + _risk_mc.spec_check("ft", block.uncertainty, known)


def _run(a, root: Path) -> str:
    from latris.operations import fault_tree

    payload = fault_tree.analyse(max_order=a.max_order, root=root)
    if payload["problems"] or payload["error"]:
        raise ValueError(fault_tree.describe(payload))
    return fault_tree.record(payload, root=root)[1]


def _definition(payload: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="ft_analyse", max_order=payload.get("max_order"))



# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'ft-analysis': ('analyse_fault_tree',
        'Fault tree: minimal cut sets (up to max_order), single points of failure, the top-event '
        "probability and each event's importance (Fussell-Vesely, Birnbaum, RAW), flagging important "
        'values nobody has verified. Recorded with a chart.'),
}


# How a chat assistant writes this type's build-spec block (latris-app generates each operation).
_CHAT_OPS = (
    ChatOp("formalise.definitions", 'set_ft_event', ('events',),
        'Make a factor a top, intermediate, basic or undeveloped event (link inputs to the event they '
        "feed with kind 'logical')."),
    ChatOp("formalise.definitions", 'set_ft_gate', ('gates',),
        "The gate combining an event's inputs: and, or, or vote (k out of n)."),
    ChatOp("formalise.values", 'set_ft_probability', ('probabilities',),
        "A basic event's probability, with its source."),
    ChatOp("formalise.ranges", 'set_ft_uncertainty', ('uncertainty',),
        'An uncertainty on a probability: a distribution and its parameters, with the reason; '
        'monte_carlo_fault_tree samples it.'),
)


def _mc_target(ent, given: list[tuple[str, str]] | None, paths, _sub) -> dict[str, Any]:  # noqa: ANN001
    """What a person's target names that can be uncertain here, with its point value (``RiskSource.target``)."""
    from latris.operations import fault_tree as ft
    from latris.operations import risk_uncertainty as ru

    if given:
        raise ValueError("--given applies to event-tree headings only")
    if ft.get_events(root=paths.root).get(ent.id) not in ("basic_event", "undeveloped_event"):
        raise ValueError(f"{ent.label} isn't a basic or undeveloped event; only those have probabilities")
    cur = next((p for p in ft.get_probabilities(root=paths.root).entries if p.target_id == ent.id), None)
    if cur is None:
        raise ValueError(f"{ent.label} has no probability yet; set one (`latris ft probability`) first")
    return {"id": ent.id, "label": ent.label, "cell": ru.cell("fault_tree", "probability"),
            "quantity": "probability", "value": cur.probability}


def _mc_model(paths):  # noqa: ANN001, ANN202
    """The model as a function of its inputs, for the Monte Carlo the risk types share (``RiskSource.model``):
    the predictor's own calculation, so a prediction and a sampled run go through the same code."""
    from latris.operations import risk_uncertainty as ru
    from latris.operations.predictors import fault_tree

    p = fault_tree.build(paths)
    if p.incomplete:
        raise ValueError(p.problems[0])
    if p.missing:
        raise ValueError(f"no probability yet for {', '.join(p.missing)}; Monte Carlo needs every basic event's value")
    top_id: str = p.top  # type: ignore[assignment]  # a complete tree has one
    top = p.labels[top_id]

    def evaluate(x: dict[str, float]) -> dict[str, float]:
        return {top: p.evaluate(x)[top_id]}

    return ru.Model(dict(p.point), ru.labels(p), evaluate, top, "probability")


_MC_TOOL = (
    "monte_carlo_fault_tree",
    'How sure is the top-event probability? Samples every probability given an uncertainty, then gives '
    'percentiles, the mean against the point estimate, and which inputs drive the spread (runs, seed, '
    'sampling; target: the output to headline; thresholds: each "Output < value" gives the share '
    'of runs that meet it). Recorded with a chart.',
)


# A fault-tree event's type → the values it holds (``ModelTypeSpec.values``): a top or intermediate event its
# gate, a basic or undeveloped event its probability.
_HELD_BY_ROLE = {"top_event": ("gate",), "intermediate_event": ("gate",), "basic_event": ("probability",),
                 "undeveloped_event": ("probability",)}


def _held_values(paths: Any, factor_id: str) -> frozenset[str]:
    """Which fault-tree values a factor holds, by its type in the tree (``Formalism.held_values``)."""
    from latris.operations import fault_tree as ft

    return frozenset(_HELD_BY_ROLE.get(ft.get_events(root=paths.root).get(factor_id, ""), ()))


register(Formalism(
    model_type="fault_tree",
    held_values=_held_values,
    predictor="latris.operations.predictors.fault_tree",
    outcome_role="top_event",
    outcome_refusal=(
        "A fault tree's outcome of interest is its top event: give the factor the type 'top_event' "
        "(latris ft event <factor> top_event)."
    ),
    outcome_ids=_outcome_ids,
    set_outcome=_set_outcome,
    structure_problems=_problems,
    validators={
        "ft_events_classified": ("ft_no_top", "ft_many_tops"),
        "ft_gates_complete": ("ft_no_gate", "ft_no_inputs", "ft_vote_k", "ft_leaf_has_inputs",
                              "ft_input_left_out"),
        "ft_tree_connected": ("ft_cycle", "ft_not_in_tree"),
    },
    whole_label="(tree)",
    claims=_claims,
    reader_claims=live_reader(_analysed, _reader_claims),
    centrality=False,
    own_implications=True,
    sensitivity_fallback="Give every basic event a probability to rank the events by importance.",
    results=(ResultKind(step="analyse.base_case", tool=ChatTool(*_TOOLS['ft-analysis']),
                        kind="ft-analysis", title="Fault tree: cut sets, probability and importance", render=_render,
                        analysis="ft_analyse", run=_run, definition=_definition, charts=_charts,
                        reader_summary=_reader_summary, reader_claims=_reader_claims,
                        chart_kinds=("ft-importance",)),
             _risk_mc.result_kind(
                 "fault_tree", kind="ft-monte-carlo", analysis="ft_monte_carlo",
                 title="Fault tree: uncertainty (Monte Carlo)", tool=ChatTool(*_MC_TOOL))),
    spec_field="ft",
    spec_check=_check,
    spec_apply=_apply,
    spec_export=_export,
    chat_ops=_CHAT_OPS,
    mermaid=_mermaid,
    problem=_risk_mc.problem("fault_tree", "latris range set", short="ft", noun="Fault tree", model=_mc_model,
                             target=_mc_target, hint=("ft", "event")),
    range_slot=_risk_mc.range_slot("fault_tree"),
    cli=("latris.cli.ft_cmd", "ft"),
    routes="latris.server.routes.ft",
))
