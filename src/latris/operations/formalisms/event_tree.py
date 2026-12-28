"""Event tree as a formalism plugin — yes/no headings from one initiating event (``operations/event_tree.py``)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from latris.operations.formalisms import (
    ChatOp,
    ChatTool,
    Formalism,
    ResultKind,
    Verification,
    _risk_mc,
    default_origin,
    live_reader,
    register,
    spec_checked,
    spec_checks,
)


def _structure_claims(p: dict[str, Any]) -> list[str]:
    from latris.operations import event_tree

    return [event_tree.describe(p) + ".", "Headings, in order: " + " → ".join(p["headings"]) + "."]


def _answer_claims(p: dict[str, Any]) -> list[str]:
    fr = p["frequency"]
    claims = []
    for d in p["end_states"]:
        amount = f"{d['frequency']:.3g} per year" if fr else f"probability {d['probability']:.3g}"
        claims.append(f"{d['end_state']}: {amount}, mostly through {d['dominant']['text']} "
                      f"({d['dominant']['share']:.0%}).")
    if not fr:
        claims.append(f"These are probabilities given that {p['initiator']} happens; give it a frequency for "
                      "rates per year.")
    return claims


def _sensitivity_claims(p: dict[str, Any]) -> list[str]:
    fr = p["frequency"]
    claims = []
    weak = sorted({v["heading"] for v in p["values"] if v["weak"]})
    on_top = sorted({h for d in p["end_states"] for r in p["sequences"] if r["n"] == d["dominant"]["n"]
                     for h in r["unverified"]})
    if on_top:
        claims.append(f"Branch probabilities on the dominant sequences that nobody has verified: "
                      f"{', '.join(on_top)} — these move the answer most directly.")
    elif weak:
        claims.append(f"Branch probabilities nobody has verified: {', '.join(weak)}.")
    if fr and fr["weak"]:
        claims.append(f"The frequency of {p['initiator']} scales every result and hasn't been verified.")
    return claims


def _implication_claims(p: dict[str, Any]) -> list[str]:
    return [f"To make {d['end_state']} rarer, look first at sequence #{d['dominant']['n']}: {d['dominant']['text']}."
            for d in p["end_states"]]


def _gap_claims(p: dict[str, Any]) -> list[str]:
    claims = []
    if p["missing"]:
        claims.append("Not quantified — missing: " + "; ".join(p["missing"][:5])
                      + (f" (+{len(p['missing']) - 5} more)." if len(p["missing"]) > 5 else "."))
    if not p["frequency"]:
        claims.append(f"No frequency for {p['initiator']}, so results are conditional probabilities.")
    unsourced = sorted({v["heading"] for v in p["values"] if not v["source"]})
    if unsourced:
        claims.append(f"Branch probabilities with no stated source: {', '.join(unsourced)}.")
    return claims


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──


_READER_ENDS = 6  # end states a reader is shown one by one, the likeliest first


def _reader_end(p: dict[str, Any], d: dict[str, Any]) -> str:
    """How often one end state comes about: out of the times the initiating event happens, and a year."""
    from latris.operations import reader

    said = f"{d['end_state']}: {reader.chance(d['probability'], 'cases of ' + p['initiator'])}"
    if p["frequency"] and d.get("frequency") is not None:
        said += f", which is {reader.frequency(d['frequency'])}"
    return said + "."


def _reader_summary(p: dict[str, Any]) -> str:
    from latris.operations import reader

    if p["problems"]:
        return "The event tree isn't complete yet, so nothing can be said about where its sequences end."
    if not p["quantified"]:
        return (f"{p['initiator']} can end in {p['counts']['end_state']} different ways; how likely each is isn't "
                "worked out until every branch has a probability.")
    likeliest = max(p["end_states"], key=lambda d: d["probability"])
    said = (f"After {p['initiator']}, the likeliest end is {likeliest['end_state']}, in "
            f"{reader.chance(likeliest['probability'], 'cases')}")
    if p["frequency"]:
        said += f"; {p['initiator']} itself is expected {reader.frequency(p['frequency']['per_year'])}"
    return said + "."


def _analysed(root: Path) -> dict[str, Any]:
    """The payload a recorded run of the analysis would hold, worked out now."""
    from latris.operations import event_tree

    return event_tree.analyse(root=root)



def _reader_model_claims(paths, section: str) -> list[str]:
    """Its claims for a section someone deciding reads: the analysis's reader's form, and for sensitivity its own
    claims, which name what nobody has checked and give no figure."""
    claims = live_reader(_analysed, _reader_claims)(paths, section)
    return [*_claims(paths, section), *claims] if section == "sensitivity" else claims

def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    if p["problems"]:
        return
    initiator = p["initiator"]
    out["answer_to_question"].append(_reader_summary(p))
    if p["quantified"]:
        ends = sorted(p["end_states"], key=lambda d: -d["probability"])
        shown = ends[:_READER_ENDS]
        out["answer_to_question"].append(f"Where {initiator} ends, the likeliest first:")
        out["answer_to_question"] += ["  - " + _reader_end(p, d) for d in shown]
        if len(ends) > len(shown):
            out["answer_to_question"].append("  - The other end states are rarer still.")
        for d in shown:
            path = _risk_mc.answers_words(d["dominant"]["text"])
            if path:
                out["implications"].append(
                    f"{d['end_state']} comes mostly by the path where {path}: that is where to act to change how "
                    "often it happens.")
        on_top = sorted({h for d in p["end_states"] for r in p["sequences"] if r["n"] == d["dominant"]["n"]
                         for h in r["unverified"]})
        if on_top:
            one = len(on_top) == 1
            out["open_questions"].append(
                f"How well {'is the chance' if one else 'are the chances'} at {_risk_mc.and_words(on_top)} known? "
                f"Nobody has checked {'it' if one else 'them'}, and {'it lies' if one else 'they lie'} on the "
                "likeliest path to an end.")
        if p["frequency"] and p["frequency"]["weak"]:
            out["open_questions"].append(
                f"How often does {initiator} really happen? Nobody has checked the figure, and every yearly "
                "figure here scales with it.")
        if not p["frequency"]:
            out["assumptions_limitations"].append(
                f"These are out of the times {initiator} happens: with no figure for how often it happens, nothing "
                "is said per year.")
    if p["missing"]:
        named = [_risk_mc.input_words(m) for m in p["missing"][:5]]
        out["open_questions"].append(
            f"What {'is' if len(named) == 1 else 'are'} {_risk_mc.and_words(named)}"
            + (" and the other branches still without a probability" if len(p["missing"]) > 5 else "")
            + f"? Without {'it' if len(named) == 1 else 'them'}, how likely each end is can't be worked out.")


# section → (its claims, whether they need the tree quantified)
_CLAIMS: dict[str, tuple[Callable[[dict[str, Any]], list[str]], bool]] = {
    "structure": (_structure_claims, False),
    "answer": (_answer_claims, True),
    "sensitivity": (_sensitivity_claims, True),
    "implications": (_implication_claims, True),
    "gaps": (_gap_claims, False),
}


def _claims(paths, section: str) -> list[str]:
    """Event-tree claims for one section, from the live analysis."""
    from latris.operations import event_tree

    p = event_tree.analyse(root=paths.root)
    if p["problems"]:
        if section == "structure":
            return [f"The event tree is incomplete: {len(p['problems'])} structure problem(s) "
                    f"(e.g. {p['problems'][0]['label']}: {p['problems'][0]['message']})"]
        return []
    claims, needs_numbers = _CLAIMS.get(section, (None, False))
    if claims is None or (needs_numbers and not p["quantified"]):
        return []
    return claims(p)


def _charts(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("et-endstates", {})] if p.get("quantified") else []


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.event_tree import describe

    out = [describe(p) + ".", ""]
    fr = p.get("frequency")
    if fr:
        out += [f"Initiating event {p['initiator']}: {md.fmt(fr['per_year'])} per year"
                + (f" ({fr['source']})" if fr.get("source") else "") + ".", ""]
    heads = p["headings"]
    rows = []
    for r in p["sequences"][: md.MAX_ROWS * 3]:
        ans = {a["heading"]: a["answer"] for a in r["answers"]}
        rows.append([str(r["n"])] + [ans.get(h, "·") for h in heads] + [r["end_state"], md.fmt(r["probability"])]
                    + ([md.fmt(r["frequency"])] if fr else []))
    if rows:
        out += md.table(["#", *heads, "End state", "Probability"] + (["Per year"] if fr else []), rows)
    if p.get("quantified"):
        rows = [[d["end_state"], md.fmt(d["probability"])] + ([md.fmt(d["frequency"])] if fr else [])
                + [f"#{d['dominant']['n']} ({d['dominant']['text']})"] for d in p["end_states"]]
        out += md.table(["End state", "Probability"] + (["Per year"] if fr else []) + ["Dominant sequence"], rows)
        weak = sorted({v["heading"] for v in p["values"] if v["weak"]})
        if weak:
            out += [f"Branch probabilities nobody has verified: {', '.join(weak)}.", ""]
    return out


def _mermaid(paths) -> str:
    """The tree drawn from its sequences: a question node per branch point, yes/no edges, end states as leaves."""
    from latris.exporters.mermaid import mermaid_text
    from latris.operations.event_tree import analyse

    p = analyse(root=paths.root)
    if p["problems"] or not p["sequences"]:
        return ""
    lines = ["flowchart LR", f'    s0(["{mermaid_text(p["initiator"])}"])']
    questions: dict[tuple, str] = {}  # answers so far → the question node asked there

    def edge(src: str, answer: str | None, dst: str) -> None:
        lines.append(f"    {src} -->|{answer}| {dst}" if answer else f"    {src} --> {dst}")

    for r in p["sequences"]:
        prefix: tuple = ()
        src, via = "s0", None
        for a in r["answers"]:
            node = questions.get(prefix)
            if node is None:
                node = questions[prefix] = f"q{len(questions) + 1}"
                lines.append(f'    {node}{{"{mermaid_text(a["heading"])}?"}}')
                edge(src, via, node)
            src, via = node, a["answer"]
            prefix = prefix + ((a["heading"], a["answer"]),)
        text = mermaid_text(r["end_state"])
        if r["probability"] is not None:
            text += f"<br/>p = {r['probability']:.3g}"
        leaf = f"e{r['n']}"
        lines.append(f'    {leaf}["{text}"]')
        edge(src, via, leaf)
    return "\n".join(lines) + "\n"


def _export(paths, labels: dict[str, str]):  # noqa: ANN001, ANN202
    """Event-tree elements, heading order, sequences, probabilities and frequency as spec entries."""
    from latris.operations import event_tree as et
    from latris.schema.build_spec import (
        SpecETElement,
        SpecETFrequency,
        SpecETProbability,
        SpecETSequence,
        SpecEventTree,
    )
    from latris.schema.event_tree import ET_ELEMENTS

    elements = sorted(
        (SpecETElement(node=labels[eid], type=t) for eid, t in et.get_elements(root=paths.root).items()
         if eid in labels),
        key=lambda e: (ET_ELEMENTS.index(e.type), e.node),
    )
    if not elements:
        return None
    s = et.get_structure(root=paths.root)
    ok = all(h in labels for h in s.headings)
    seqs = [
        SpecETSequence(answers={labels[x.heading]: x.answer for x in q.path}, end_state=labels[q.end_state])
        for q in s.sequences
        if q.end_state in labels and all(x.heading in labels for x in q.path)
    ]
    probs = [
        SpecETProbability(node=labels[p.target_id], p_yes=p.p_yes, given={labels[c.heading]: c.answer for c in p.given},
                          source=p.source_id, origin=p.origin, **spec_checks(p),
                          notes=p.notes)
        for p in et.get_probabilities(root=paths.root).entries
        if p.target_id in labels and all(c.heading in labels for c in p.given)
    ]
    f = next((x for x in et.get_frequencies(root=paths.root).entries if x.target_id in labels), None)
    freq = SpecETFrequency(node=labels[f.target_id], frequency=f.frequency, source=f.source_id, origin=f.origin,
                           **spec_checks(f), notes=f.notes) if f else None
    return SpecEventTree(elements=elements, order=[labels[h] for h in s.headings] if ok else [], sequences=seqs,
                         probabilities=probs, frequency=freq,
                         uncertainty=_risk_mc.spec_export("event_tree", paths, labels))


def _apply(spec_et, verified_by: str, root: Path) -> int:
    """Elements, then the heading order, then sequences, probabilities and the initiating frequency."""
    from latris.operations import event_tree as et_ops

    origin_default = default_origin(verified_by)

    def checked(item: object) -> bool:
        return spec_checked(item, verified_by)

    n = 0
    for e in spec_et.elements:
        et_ops.set_element(e.node, e.type, root=root)
        n += 1
    if spec_et.order:
        et_ops.set_order(spec_et.order, root=root)
        n += 1
    for s in spec_et.sequences:
        et_ops.set_sequence(s.end_state, list(s.answers.items()), root=root)
        n += 1
    for p in spec_et.probabilities:
        et_ops.set_probability(p.node, p.p_yes, given=list(p.given.items()), origin=p.origin or origin_default,
                               source_id=p.source, checked=checked(p), notes=p.notes, root=root)
        n += 1
    if spec_et.frequency:
        f = spec_et.frequency
        et_ops.set_frequency(f.node, f.frequency, origin=f.origin or origin_default, source_id=f.source,
                             checked=checked(f), notes=f.notes, root=root)
        n += 1
    return n + _risk_mc.spec_apply("event_tree", spec_et.uncertainty, verified_by, root)


def _outcome_ids(paths) -> set[str]:
    from latris.operations import event_tree
    from latris.operations.membership import left_out

    out = left_out(paths, "event_tree")  # an end state left out of the tree isn't one of its outcomes
    return {eid for eid, t in event_tree.get_elements(root=paths.root).items() if t == "end_state" and eid not in out}


def _problems(root: Path) -> list:
    from latris.operations import event_tree

    return event_tree.structure_problems(root=root)


def _check(block, known, outcome: str | None) -> list[str]:
    names = ([("event_tree element", x.node) for x in block.elements]
             + [("event_tree order", x) for x in block.order]
             + [("event_tree sequence", x.end_state) for x in block.sequences]
             + [("event_tree sequence", h) for x in block.sequences for h in x.answers]
             + [("event_tree probability", x.node) for x in block.probabilities]
             + [("event_tree probability", h) for x in block.probabilities for h in x.given]
             + ([("event_tree frequency", block.frequency.node)] if block.frequency else []))
    return ([f"{where}: no factor named {n!r}" for where, n in names if not known(n)]
            + _risk_mc.spec_check("event_tree", block.uncertainty, known))


def _run(a, root: Path) -> str:
    from latris.operations import event_tree

    payload = event_tree.analyse(root=root)
    if payload["problems"]:
        raise ValueError(event_tree.describe(payload))
    return event_tree.record(payload, root=root)[1]


def _verify_sequences(paths) -> tuple[str, str]:  # noqa: ANN001
    """The sequences are every way the tree can go, so their probabilities sum to one."""
    from latris.operations import event_tree

    payload = event_tree.analyse(root=paths.root)
    if payload["problems"]:
        n = len(payload["problems"])
        raise ValueError(f"the tree is not complete ({n} gap{'s' if n != 1 else ''} in its own check)")
    if not payload["quantified"]:
        n = len(payload["missing"])
        raise ValueError(f"{n} probabilit{'ies are' if n != 1 else 'y is'} missing or given twice")
    total, n = payload["total_probability"], len(payload["sequences"])
    if abs(total - 1.0) > 1e-9:
        return "failed", f"The {n} sequences' probabilities sum to {total:.9g}, not one."
    return "passed", f"The {n} sequence{'s' if n != 1 else ''}' probabilities sum to one."


def _definition(payload: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="et_analyse")



# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'et-analysis': ('analyse_event_tree',
        'Event tree: after a complete-tree check, every sequence from the initiating event to its end '
        'state with sequence and end-state probabilities and frequencies. Recorded with a chart.'),
}


# How a chat assistant writes this type's build-spec block (latris-app generates each operation).
_CHAT_OPS = (
    ChatOp("formalise.definitions", 'set_et_element', ('elements',),
        'Make a factor the initiating event, a heading (a yes/no question in sequence) or an end '
        'state.'),
    ChatOp("formalise.definitions", 'set_et_order', ('order',),
        'The headings in the order they are asked.'),
    ChatOp("formalise.definitions", 'set_et_sequence', ('sequences',),
        'One path of answers to the headings and the end state it leads to.'),
    ChatOp("formalise.values", 'set_et_probability', ('probabilities',),
        "A heading's probability (optionally given earlier answers), with its source."),
    ChatOp("formalise.values", 'set_et_frequency', ('frequency',),
        "The initiating event's frequency per year, with its source."),
    ChatOp("formalise.ranges", 'set_et_uncertainty', ('uncertainty',),
        'An uncertainty on a probability or the frequency; monte_carlo_event_tree samples it.'),
)


def _mc_target(ent, given: list[tuple[str, str]] | None, paths, sub) -> dict[str, Any]:  # noqa: ANN001
    """What a person's target names that can be uncertain here, with its point value (``RiskSource.target``)."""
    from latris.operations import event_tree as et
    from latris.operations import risk_uncertainty as ru
    from latris.operations._resolve import resolve_entity

    role = et.get_elements(root=paths.root).get(ent.id)
    if role == "initiating_event":
        if given:
            raise ValueError("--given applies to headings, not the initiating event")
        freq = next((f for f in et.get_frequencies(root=paths.root).entries if f.target_id == ent.id), None)
        if freq is None:
            raise ValueError(f"{ent.label} has no frequency yet; set one (`latris et frequency`) first")
        return {"id": ent.id, "label": ent.label, "cell": ru.cell("event_tree", "frequency"), "quantity": "frequency",
                "value": freq.frequency}
    if role != "functional_event":
        raise ValueError(f"{ent.label} is neither a heading nor the initiating event")
    cond = [(resolve_entity(h, sub.entities).id, a) for h, a in (given or [])]
    want = frozenset(cond)
    prob = next((p for p in et.get_probabilities(root=paths.root).entries
                 if p.target_id == ent.id and frozenset((c.heading, c.answer) for c in p.given) == want), None)
    if prob is None:
        where = f" given {', '.join(f'{h}={a}' for h, a in given or [])}" if given else ""
        raise ValueError(f"{ent.label} has no probability{where} yet; set it (`latris et probability`) first")
    return {"id": ent.id, "label": ent.label, "cell": ru.cell("event_tree", "probability", ru.given_key(cond)),
            "quantity": "probability", "value": prob.p_yes}


def _mc_model(paths):  # noqa: ANN001, ANN202
    """The model as a function of its inputs, for the Monte Carlo the risk types share (``RiskSource.model``):
    the predictor's own calculation, so a prediction and a sampled run go through the same code."""
    from latris.operations import risk_uncertainty as ru
    from latris.operations.predictors import event_tree

    p = event_tree.build(paths)
    if p.problems:
        raise ValueError(p.problems[0])
    unit = " (per year)" if p.fkey else " (probability)"

    def evaluate(x: dict[str, float]) -> dict[str, float]:
        return {p.labels[e] + unit: v for e, v in p.evaluate(x).items()}

    point = evaluate(p.point)
    rarest = min(point, key=lambda n: (point[n], n))  # the usual concern: the rare, bad end state
    return ru.Model(dict(p.point), dict(p.input_labels), evaluate, rarest, "frequency" if p.fkey else "probability")


_MC_TOOL = (
    "monte_carlo_event_tree",
    'How sure are the end-state frequencies? Samples every value given an uncertainty, then gives '
    'percentiles, the mean against the point estimate, and which inputs drive the spread (runs, seed, '
    'sampling; target: the end state to headline; thresholds: each "End state < value" gives the share '
    'of runs that meet it). Recorded with a chart.',
)


# An event-tree element → the values it holds (``ModelTypeSpec.values``): the initiating event its frequency,
# a heading its branch probabilities; an end state holds none.
_HELD_BY_ROLE = {"initiating_event": ("frequency",), "functional_event": ("probability",)}


def _held_values(paths: Any, factor_id: str) -> frozenset[str]:
    """Which event-tree values a factor holds, by its element in the tree (``Formalism.held_values``)."""
    from latris.operations import event_tree as et

    return frozenset(_HELD_BY_ROLE.get(et.get_elements(root=paths.root).get(factor_id, ""), ()))


register(Formalism(
    connected_structure=False,  # headings and sequences, not links
    model_type="event_tree",
    held_values=_held_values,
    predictor="latris.operations.predictors.event_tree",
    outcome_role=None,
    outcome_refusal=(
        "An event tree's outcomes are its end states: give the factor the element 'end_state' "
        "(latris et element <factor> end_state)."
    ),
    outcome_ids=_outcome_ids,
    structure_problems=_problems,
    validators={
        "et_elements_classified": ("et_no_initiator", "et_many_initiators", "et_no_end_state"),
        "et_headings_ordered": ("et_heading_unordered", "et_bad_heading"),
        "et_sequences_complete": ("et_no_sequences", "et_duplicate", "et_bad_sequence", "et_overlap",
                                  "et_inconsistent", "et_missing_branch", "et_heading_unused",
                                  "et_end_state_unused"),
    },
    whole_label="(tree)",
    verification={"conservation": Verification(run=_verify_sequences)},
    claims=_claims,
    reader_claims=_reader_model_claims,
    centrality=False,
    own_implications=True,
    sensitivity_fallback="Give every heading its probability to see which values move the result.",
    results=(ResultKind(step="analyse.base_case", tool=ChatTool(*_TOOLS['et-analysis']),
                        kind="et-analysis", title="Event tree: sequences and end states", render=_render,
                        reader_summary=_reader_summary, reader_claims=_reader_claims,
                        analysis="et_analyse", run=_run, definition=_definition, charts=_charts,
                        chart_kinds=("et-endstates",)),
             _risk_mc.result_kind(
                 "event_tree", kind="et-monte-carlo", analysis="et_monte_carlo",
                 title="Event tree: uncertainty (Monte Carlo)", tool=ChatTool(*_MC_TOOL))),
    spec_field="event_tree",
    spec_check=_check,
    spec_apply=_apply,
    spec_export=_export,
    chat_ops=_CHAT_OPS,
    mermaid=lambda paths, entities, edges: _mermaid(paths),
    problem=_risk_mc.problem("event_tree", "latris range set", short="et", noun="Event tree", model=_mc_model,
                             target=_mc_target, hint=("et", "heading or initiating event")),
    range_slot=_risk_mc.range_slot("event_tree"),
    range_options=frozenset({"given"}),
    cli=("latris.cli.et_cmd", "et"),
    routes="latris.server.routes.et",
))
