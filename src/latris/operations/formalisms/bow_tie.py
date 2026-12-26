"""Bow-tie as a formalism plugin — threats, barriers and consequences (``operations/bow_tie.py``)."""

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


def _sensitivity(p: dict[str, Any]) -> list[str]:
    """The barriers ranked by how much they buy (RAW), for a quantified bow-tie."""
    ranked = [b for b in p["barriers"] if b["raw"] is not None][:5]
    if not ranked:  # nothing reaches the top event (or its consequences): there is no ratio to rank by
        if p["frequency"]["top"] == 0:
            return [f"At the threat frequencies given nothing reaches {p['top']}, so no barrier can be ranked by "
                    "how much it buys."]
        return []
    claims = ["Barriers by how much they buy (RAW: how many times more often their side's outcome would happen if "
              "the barrier always failed):"]
    claims += [f"  - {b['barrier']} ({b['side']}): {b['raw']:.3g}" + (" (value not verified)" if b["weak"] else "")
               for b in ranked]
    weak = [b["barrier"] for b in ranked[:3] if b["weak"]]
    if weak:
        claims.append(f"The barriers that matter most whose failure probability nobody has verified: "
                      f"{', '.join(weak)}.")
    return claims


def _claims(paths, section: str) -> list[str]:
    """Bow-tie claims for one section, from the live analysis."""
    from latris.operations import bow_tie

    p = bow_tie.analyse(root=paths.root)
    if p["problems"]:
        if section == "structure":
            return [f"The bow-tie is incomplete: {len(p['problems'])} structure problem(s) "
                    f"(e.g. {p['problems'][0]['label']}: {p['problems'][0]['message']})"]
        return []
    f = bow_tie.flags(p)
    claims: list[str] = []
    if section == "structure":
        claims.append(bow_tie.describe(p) + ".")
        if p["hazard"]:
            claims.append(f"Hazard: {p['hazard']}; top event: {p['top']}.")
        if p["outside_inputs"]:
            claims.append(f"Left out of the bow-tie (no bow-tie role): {', '.join(p['outside_inputs'][:5])}.")
    elif section == "answer":
        if f["unprotected"]:
            claims.append(f"Lines with no effective barrier: {', '.join(f['unprotected'])}.")
        if f["single_barrier"]:
            claims.append(f"Lines resting on a single effective barrier: {', '.join(f['single_barrier'])}.")
        if not f["unprotected"] and not f["single_barrier"]:
            claims.append("Every line has at least two effective barriers.")
        if p["quantified"]:
            fr = p["frequency"]
            claims.append(f"Estimated frequency of {p['top']}: {fr['top']:.3g} per year (layer of protection; "
                          "barriers assumed independent).")
            claims.append("Consequences per year: " + "; ".join(f"{c} {v:.3g}" for c, v in fr["consequences"].items())
                          + ".")
            claims += _target_claims(fr)
    elif section == "sensitivity" and p["quantified"]:
        claims += _sensitivity(p) + _reliance_claims(p)
    elif section == "implications":
        if f["unprotected"] or f["single_barrier"]:
            claims.append("Where another independent barrier would help most: "
                          + ", ".join(f["unprotected"] + f["single_barrier"]) + ".")
        if f["shared"]:
            claims.append(f"Barriers on more than one line — one failure defeats every line they guard: "
                          f"{', '.join(f['shared'])}.")
        if f["uncontrolled_escalation"]:
            claims.append(f"Escalation factors with no control: {', '.join(f['uncontrolled_escalation'])}.")
        if f["not_in_place"]:
            claims.append(f"Barriers degraded or not in place: {', '.join(f['not_in_place'])}.")
        if f["no_owner"]:
            claims.append(f"Barriers nobody owns: {', '.join(f['no_owner'])}.")
    elif section == "gaps":
        if p["missing"]:
            claims.append(f"Not quantified — missing: {', '.join(p['missing'][:6])}"
                          + (f" (+{len(p['missing']) - 6} more)." if len(p["missing"]) > 6 else "."))
        unsourced = [b["barrier"] for b in p["barriers"] if b["pfd"] is not None and not b["source"]]
        if unsourced:
            claims.append(f"Failure probabilities with no stated source: {', '.join(unsourced[:5])}.")
    return claims


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.bow_tie import describe, flags

    out = [describe(p) + ".", ""]
    if p.get("quantified"):
        fr = p["frequency"]
        cons = "; ".join(f"{c} {md.fmt(v)}" for c, v in fr["consequences"].items())
        out += [f"Top-event frequency: **{md.fmt(fr['top'])} per year** (layer of protection, barriers assumed "
                f"independent); consequences per year: {cons}.", ""]
        out += _render_lopa(p, fr)
    rows = [[ln["side"], ln["from"] + " → " + ln["to"], " → ".join(ln["barriers"]) or "—", str(ln["effective"])]
            for ln in sorted(p["lines"], key=lambda ln: (ln["effective"], ln["side"]))[: md.MAX_ROWS * 2]]
    if rows:
        out += md.table(["Side", "Line", "Barriers", "Effective"], rows)
    f = flags(p)
    notes = [(f["unprotected"], "No effective barrier"), (f["single_barrier"], "Resting on one barrier"),
             (f["shared"], "Barriers on more than one line (one failure takes them all)"),
             (f["uncontrolled_escalation"], "Escalation factors with no control"),
             (f["not_in_place"], "Barriers degraded or not in place"), (f["no_owner"], "Barriers with no owner")]
    out += [f"- **{title}:** {', '.join(items)}" for items, title in notes if items]
    if any(items for items, _ in notes):
        out.append("")
    if p.get("quantified"):
        rows = [[b["barrier"], b["side"], md.fmt(b["pfd"]), md.fmt(b["raw"]),
                 (b["origin"] or "—") + (f" ({b['source']})" if b["source"] else "")
                 + ("; not verified" if b["weak"] else "")]
                for b in p["barriers"] if b["side"] != "escalation control"][:md.MAX_ROWS]
        out += ["*RAW*: how many times more often the top event (prevention) or its consequences (mitigation) "
                "would happen if the barrier always failed.", ""]
        out += md.table(["Barrier", "Side", "Failure probability", "RAW", "Where it came from"], rows)
    return out


def _target_claims(fr: dict[str, Any]) -> list[str]:
    """Each consequence's frequency against its target, and what a further layer would need."""
    claims = []
    for t in fr.get("targets") or []:
        if t["met"]:
            claims.append(f"{t['consequence']} meets its target: {t['frequency']:.3g} against "
                          f"{t['target']:.3g} per year.")
        else:
            claims.append(f"{t['consequence']} does not meet its target: {t['frequency']:.3g} against "
                          f"{t['target']:.3g} per year. A further independent layer would need a "
                          f"probability of failure on demand of {t['required_pfd']:.3g} or less.")
    return claims


def _reliance_claims(p: dict[str, Any]) -> list[str]:
    """How much rests on the prevention barriers, and the threat that contributes most."""
    fr = p["frequency"]
    claims: list[str] = []
    if fr["top"] <= 0:
        return claims
    if fr.get("without_prevention"):
        claims.append(f"With no credit for the prevention barriers {p['top']} would happen "
                      f"{fr['without_prevention']['top']:.3g} times a year, "
                      f"{fr['without_prevention']['top'] / fr['top']:.3g} times as often: that is how much "
                      "rests on them.")
    ranked = sorted((fr.get("contributions") or {}).items(), key=lambda kv: -kv[1]["top"])
    if len(ranked) > 1:
        name, c = ranked[0]
        claims.append(f"The threat that contributes most to {p['top']}: {name} "
                      f"({c['top']:.3g} per year, {c['top'] / fr['top']:.0%}).")
    return claims


def _analysed(root: Path) -> dict[str, Any]:
    """The payload a recorded run of the analysis would hold, worked out now."""
    from latris.operations import bow_tie

    return bow_tie.analyse(root=root)


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──


def _reader_summary(p: dict[str, Any]) -> str:
    from latris.operations import reader

    if p["problems"]:
        return "The bow-tie isn't complete yet, so nothing can be said about how often its top event happens."
    if p["quantified"]:
        fr = p["frequency"]
        cons = [f"{c}, {reader.frequency(v)}" for c, v in fr["consequences"].items()]
        return (f"{p['top']} is expected {reader.frequency(fr['top'])}, with the barriers as they are"
                + (f"; its consequences: {_risk_mc.and_words(cons)}" if cons else "") + ".")
    thin = _reader_lines(p, 0) + _reader_lines(p, 1)
    return (f"How often {p['top']} happens isn't worked out until every threat has a frequency and every barrier a "
            "failure probability" + (f"; meanwhile, the thinnest lines are {_risk_mc.and_words(thin)}" if thin
                                     else "") + ".")


def _reader_lines(p: dict[str, Any], effective: int) -> list[str]:
    """The lines with this many effective barriers, in words: "the line from Corrosion to Loss of containment"."""
    return [f"the line from {ln['from']} to {ln['to']}" for ln in p["lines"] if ln["effective"] == effective]


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    if p["problems"]:
        return
    out["answer_to_question"].append(_reader_summary(p))
    _reader_flags(p, out)
    if not p["quantified"]:
        if p["missing"]:
            named = [_risk_mc.input_words(m) for m in p["missing"][:5]]
            out["open_questions"].append(
                f"What is {_risk_mc.and_words(named)}"
                + (" and the rest still missing" if len(p["missing"]) > 5 else "")
                + f"? Without {'it' if len(named) == 1 else 'them'}, how often {p['top']} happens can't be worked "
                "out.")
        return
    _reader_frequencies(p, out)
    _reader_barriers(p, out)
    out["assumptions_limitations"].append(
        "The barriers are taken to fail independently of one another: a cause they share would make every figure "
        "here higher.")


_live_reader = live_reader(_analysed, _reader_claims)


def _reader_model_claims(paths, section: str) -> list[str]:
    """Its claims for a section someone deciding reads: the analysis's reader's form, and the two things only
    the model's own claims say: that every line has two barriers, and which barriers nobody owns."""
    from latris.operations import bow_tie

    claims = _live_reader(paths, section)
    if section not in ("answer", "implications"):
        return claims
    p = _analysed(paths.root)
    if p["problems"]:
        return claims
    f = bow_tie.flags(p)
    if section == "answer" and not f["unprotected"] and not f["single_barrier"]:
        claims.append("Every line has at least two effective barriers.")
    if section == "implications" and f["no_owner"]:
        claims.append(f"Nobody is named as owning {_risk_mc.and_words(f['no_owner'])}.")
    return claims

def _reader_flags(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    """The thin lines, shared barriers, uncontrolled escalation and barriers not in place, in words."""
    from latris.operations import bow_tie

    f = bow_tie.flags(p)
    f = {**f, "unprotected": _reader_lines(p, 0), "single_barrier": _reader_lines(p, 1),
         "uncontrolled_escalation": [f"{e['factor']}, which weakens {e['degrades']}" for e in p["escalation"]
                                     if not e["controls"]]}
    if f["unprotected"]:
        out["answer_to_question"].append(
            f"Nothing effective stands in the way on {_risk_mc.and_words(f['unprotected'])}.")
    if f["single_barrier"]:
        out["answer_to_question"].append(
            f"A single effective barrier is all that stands in the way on {_risk_mc.and_words(f['single_barrier'])}.")
    if f["unprotected"] or f["single_barrier"]:
        out["implications"].append(
            "Another independent barrier would help most on "
            f"{_risk_mc.and_words(f['unprotected'] + f['single_barrier'])}.")
    if f["shared"]:
        out["implications"].append(
            f"{_risk_mc.and_words(f['shared'])} {'guards' if len(f['shared']) == 1 else 'each guard'} more than one "
            "line, so one failure there opens every line it is on.")
    if f["uncontrolled_escalation"]:
        out["implications"].append(
            f"Nothing controls what weakens a barrier here: {_risk_mc.and_words(f['uncontrolled_escalation'])}.")
    if f["not_in_place"]:
        out["implications"].append(f"Not fully in place yet: {_risk_mc.and_words(f['not_in_place'])}.")


def _reader_frequencies(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    """Each target against its result, how much rests on the prevention barriers, the largest threat."""
    from latris.operations import reader

    top, fr = p["top"], p["frequency"]
    for t in fr.get("targets") or []:
        said = (f"{t['consequence']} is expected {reader.frequency(t['frequency'])}, against a target of "
                f"{reader.frequency(t['target'])}: ")
        if t["met"]:
            out["answer_to_question"].append(said + "the target is met.")
        else:
            out["answer_to_question"].append(said + "the target is not met.")
            out["implications"].append(
                f"To meet the target for {t['consequence']}, a further independent barrier would have to fail no "
                f"more than {reader.count(t['required_pfd'], 'times it is needed')}.")
    if fr["top"] > 0 and fr.get("without_prevention"):
        out["sensitivity"].append(
            f"Without the prevention barriers, {top} would be expected "
            f"{reader.frequency(fr['without_prevention']['top'])} rather than {reader.frequency(fr['top'])}: that is "
            "how much rests on them.")
    ranked = sorted((fr.get("contributions") or {}).items(), key=lambda kv: -kv[1]["top"])
    if fr["top"] > 0 and len(ranked) > 1:
        name, c = ranked[0]
        out["sensitivity"].append(f"{name} accounts for {reader.percent(c['top'] / fr['top'])} of how often {top} "
                                  "happens, more than any other threat.")


def _reader_barriers(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    """The barriers that buy most (RAW), and those of them nobody has checked."""
    from latris.operations import reader

    top = p["top"]
    ranked_barriers = [b for b in p["barriers"] if b["raw"] is not None and b["raw"] > 1][:3]
    for b in ranked_barriers:
        what = top if b["side"] == "prevention" else f"the consequences of {top}"
        times = (f"more than {reader.MOST_TIMES:,} times" if b["raw"] > reader.MOST_TIMES
                 else f"{reader.rounded(b['raw'])} times")
        out["sensitivity"].append(
            f"If {b['barrier']} always failed, {what} would happen {times} as often"
            + (": its failure probability hasn't been checked." if b["weak"] else "."))
    weak = [b["barrier"] for b in ranked_barriers if b["weak"]]
    if weak:
        one = len(weak) == 1
        out["open_questions"].append(
            f"How well {'is' if one else 'are'} the failure {'probability' if one else 'probabilities'} of "
            f"{_risk_mc.and_words(weak)} known? Nobody has checked {'it' if one else 'them'}, and "
            f"{'it is' if one else 'they are'} what the result leans on most.")


def _render_lopa(p: dict[str, Any], fr: dict[str, Any]) -> list[str]:
    """Each threat's contribution, the frequencies without the prevention barriers, and the targets."""
    from latris.exporters import md

    out: list[str] = []
    if fr.get("contributions"):
        cons = list(fr["consequences"])
        rows = [[name, md.fmt(fr["threats"][name]), md.fmt(c["top"]), *[md.fmt(c["consequences"][k]) for k in cons]]
                for name, c in list(fr["contributions"].items())[:md.MAX_ROWS]]
        out += ["Each threat's own contribution, per year:", ""]
        out += md.table(["Threat", "Frequency", f"To {p['top']}", *cons], rows)
    if bare := fr.get("without_prevention"):
        cons_text = "; ".join(f"{c} {md.fmt(v)}" for c, v in bare["consequences"].items())
        out += [f"With no credit for the prevention barriers: {p['top']} {md.fmt(bare['top'])} per year"
                + (f"; consequences per year: {cons_text}" if cons_text else "") + ".", ""]
    if fr.get("targets"):
        rows = [[t["consequence"], md.fmt(t["target"]), md.fmt(t["frequency"]), "met" if t["met"] else "**not met**",
                 "—" if t["met"] else md.fmt(t["required_pfd"]),
                 (t["origin"] or "—") + (f" ({t['source']})" if t["source"] else "")
                 + ("" if t["checked"] else "; not verified")] for t in fr["targets"]]
        out += md.table(["Consequence", "Target per year", "Result per year", "", "Failure probability a further "
                         "layer would need", "Where the target came from"], rows)
    return out


def _mermaid(paths, entities, edges) -> str:
    """Threats on the left, the top event in the middle, consequences on the right; barriers as boxes."""
    from latris.exporters.mermaid import mermaid_text
    from latris.operations.bow_tie import EDGE_KINDS, get_barriers, get_elements

    el = get_elements(root=paths.root)
    members = [e for e in entities if e.id in el]
    if not members:
        return ""
    barriers = {b.target_id: b for b in get_barriers(root=paths.root).entries}
    alias = {e.id: f"n{i}" for i, e in enumerate(members)}
    shapes = {"hazard": ('[/"', '"/]'), "top_event": ('(("', '"))'), "threat": ('(["', '"])'),
              "consequence": ('(["', '"])'), "barrier": ('["', '"]'), "escalation_factor": ('>"', '"]')}
    lines = ["flowchart LR"]
    for e in members:
        text = mermaid_text(e.label)
        b = barriers.get(e.id)
        if b and b.status != "in_place":
            text += f"<br/>{b.status.replace('_', ' ')}"
        if b and b.pfd is not None:
            text += f"<br/>pfd {b.pfd:g}"
        a, z = shapes[el[e.id]]
        lines.append(f"    {alias[e.id]}{a}{text}{z}")
    for ed in edges:
        if ed.kind in EDGE_KINDS and ed.from_id in alias and ed.to_id in alias:
            arrow = "-.->" if el[ed.from_id] in ("escalation_factor", "hazard") else "-->"
            lines.append(f"    {alias[ed.from_id]} {arrow} {alias[ed.to_id]}")
    weak = [alias[e.id] for e in members if (b := barriers.get(e.id)) and b.status != "in_place"]
    if weak:
        lines.append(f"    style {','.join(weak)} stroke:#c0392b,stroke-dasharray:4 3")
    return "\n".join(lines) + "\n"


def _export(paths, labels: dict[str, str]):  # noqa: ANN001, ANN202
    """Bow-tie elements, barriers and threat frequencies as spec entries."""
    from latris.operations import bow_tie as bt
    from latris.schema.bow_tie import BT_ELEMENTS
    from latris.schema.build_spec import SpecBowTie, SpecBTBarrier, SpecBTElement, SpecBTFrequency, SpecBTTarget

    elements = sorted(
        (SpecBTElement(node=labels[eid], type=t) for eid, t in bt.get_elements(root=paths.root).items()
         if eid in labels),
        key=lambda e: (BT_ELEMENTS.index(e.type), e.node),
    )
    if not elements:
        return None
    barriers = [
        SpecBTBarrier(node=labels[b.target_id], type=b.barrier_type, status=b.status, owner=b.owner, pfd=b.pfd,
                      source=b.source_id, origin=b.origin, **spec_checks(b), notes=b.notes)
        for b in bt.get_barriers(root=paths.root).entries if b.target_id in labels
    ]
    freqs = [
        SpecBTFrequency(node=labels[f.target_id], frequency=f.frequency, source=f.source_id, origin=f.origin,
                        **spec_checks(f), notes=f.notes)
        for f in bt.get_frequencies(root=paths.root).entries if f.target_id in labels
    ]
    targets = [
        SpecBTTarget(node=labels[t.target_id], frequency=t.frequency, source=t.source_id, origin=t.origin,
                     **spec_checks(t), notes=t.notes)
        for t in bt.get_targets(root=paths.root).entries if t.target_id in labels
    ]
    return SpecBowTie(elements=elements, barriers=barriers, frequencies=freqs, targets=targets,
                      uncertainty=_risk_mc.spec_export("bow_tie", paths, labels))


def _apply(spec_bt, verified_by: str, root: Path) -> int:
    """Elements first (barrier values, frequencies and targets need them), then barriers, frequencies, targets."""
    from latris.operations import bow_tie as bt_ops

    origin_default = default_origin(verified_by)

    def checked(item: object) -> bool:
        return spec_checked(item, verified_by)

    n = 0
    for e in spec_bt.elements:
        bt_ops.set_element(e.node, e.type, root=root)
        n += 1
    for b in spec_bt.barriers:
        bt_ops.set_barrier(
            b.node, barrier_type=b.type, status=b.status, owner=b.owner, pfd=b.pfd, notes=b.notes,
            origin=b.origin or origin_default, source_id=b.source, checked=checked(b), root=root,
        )
        n += 1
    for f in spec_bt.frequencies:
        bt_ops.set_frequency(f.node, f.frequency, origin=f.origin or origin_default, source_id=f.source,
                             checked=checked(f), notes=f.notes, root=root)
        n += 1
    for t in spec_bt.targets:
        bt_ops.set_target(t.node, t.frequency, origin=t.origin or origin_default, source_id=t.source,
                          checked=checked(t), notes=t.notes, root=root)
        n += 1
    return n + _risk_mc.spec_apply("bow_tie", spec_bt.uncertainty, verified_by, root)


def _outcome_ids(paths) -> set[str]:
    from latris.operations import bow_tie
    from latris.operations.membership import left_out

    out = left_out(paths, "bow_tie")  # a top event left out of the bow-tie isn't its outcome
    return {eid for eid, t in bow_tie.get_elements(root=paths.root).items() if t == "top_event" and eid not in out}


def _set_outcome(target: str, root: Path) -> Any:
    from latris.operations import bow_tie

    return bow_tie.set_element(target, "top_event", root=root)


def _problems(root: Path) -> list:
    from latris.operations import bow_tie

    return bow_tie.structure_problems(root=root)


def _check(block, known, outcome: str | None) -> list[str]:
    problems = []
    for where, nodes in (("bowtie element", [x.node for x in block.elements]),
                         ("bowtie barrier", [x.node for x in block.barriers]),
                         ("bowtie frequency", [x.node for x in block.frequencies]),
                         ("bowtie target", [x.node for x in block.targets])):
        for n in nodes:
            if not known(n):
                problems.append(f"{where}: no factor named {n!r}")
    for e in block.elements:
        if outcome and e.node.casefold() == outcome.casefold() and e.type != "top_event":
            problems.append(f"bowtie element: {e.node!r} is the outcome, so it is the top event, not {e.type}")
    return problems + _risk_mc.spec_check("bowtie", block.uncertainty, known)


def _run(a, root: Path) -> str:
    from latris.operations import bow_tie

    payload = bow_tie.analyse(root=root)
    if payload["problems"]:
        raise ValueError(bow_tie.describe(payload))
    return bow_tie.record(payload, root=root)[1]


def _definition(payload: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="bowtie_analyse")



# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'bt-analysis': ('analyse_bow_tie',
        'Bow-tie: each prevention and mitigation line with its barriers, lines resting on one barrier or '
        'none, shared barriers, uncontrolled escalation factors, and the top-event frequency from threat '
        'frequencies and barrier failure probabilities. Recorded with a chart.'),
}


# How a chat assistant writes this type's build-spec block (latris-app generates each operation).
_CHAT_OPS = (
    ChatOp("formalise.definitions", 'set_bowtie_element', ('elements',),
        'Make a factor the hazard, the top event, a threat, a consequence, a barrier or an escalation '
        'factor.'),
    ChatOp("formalise.definitions", 'set_bowtie_barrier', ('barriers',),
        "A barrier's type, status, owner and probability of failure on demand, and its source."),
    ChatOp("formalise.values", 'set_bowtie_frequency', ('frequencies',),
        "A threat's frequency per year, with its source."),
    ChatOp("formalise.values", 'set_bowtie_target', ('targets',),
        'The frequency per year a consequence must stay below, with who set it; the analysis then says '
        'whether it is met and what a further layer would need.'),
    ChatOp("formalise.ranges", 'set_bowtie_uncertainty', ('uncertainty',),
        'An uncertainty on a frequency or failure probability; monte_carlo_bow_tie samples it.'),
)


def _mc_target(ent, given: list[tuple[str, str]] | None, paths, _sub) -> dict[str, Any]:  # noqa: ANN001
    """What a person's target names that can be uncertain here, with its point value (``RiskSource.target``)."""
    from latris.operations import bow_tie as bt
    from latris.operations import risk_uncertainty as ru

    if given:
        raise ValueError("--given applies to event-tree headings only")
    role = bt.get_elements(root=paths.root).get(ent.id)
    if role == "barrier":
        barrier = next((b for b in bt.get_barriers(root=paths.root).entries if b.target_id == ent.id), None)
        if barrier is None or barrier.pfd is None:
            raise ValueError(f"{ent.label} has no failure probability yet; set one (`latris bowtie barrier "
                             "--pfd`) first")
        if not bt.credited(barrier.status):  # degraded or not in place: no credit (bow_tie.credited)
            raise ValueError(f"{ent.label} is {barrier.status.replace('_', ' ')}, so it always fails; it has "
                             "nothing uncertain")
        return {"id": ent.id, "label": ent.label, "cell": ru.cell("bow_tie", "pfd"), "quantity": "probability",
                "value": barrier.pfd}
    if role == "threat":
        freq = next((f for f in bt.get_frequencies(root=paths.root).entries if f.target_id == ent.id), None)
        if freq is None:
            raise ValueError(f"{ent.label} has no frequency yet; set one (`latris bowtie frequency`) first")
        return {"id": ent.id, "label": ent.label, "cell": ru.cell("bow_tie", "frequency"),
                "quantity": "frequency", "value": freq.frequency}
    raise ValueError(f"{ent.label} is neither a barrier nor a threat; only their numbers can be uncertain")


def _mc_model(paths):  # noqa: ANN001, ANN202
    """The model as a function of its inputs, for the Monte Carlo the risk types share (``RiskSource.model``):
    the predictor's own calculation, so a prediction and a sampled run go through the same code."""
    from latris.operations import risk_uncertainty as ru
    from latris.operations.predictors import bow_tie

    p = bow_tie.build(paths)
    if p.problems:
        raise ValueError(p.problems[0])
    top: str = p.bt.top  # type: ignore[assignment]  # a complete bow-tie has one
    names = {e: f"{p.labels[e]} (per year)" for e in [top, *(ln.end for ln in p.bt.right)]}

    def evaluate(x: dict[str, float]) -> dict[str, float]:
        return {names[e]: v for e, v in p.evaluate(x).items()}

    return ru.Model(dict(p.point), ru.labels(p), evaluate, names[top], "frequency")


_MC_TOOL = (
    "monte_carlo_bow_tie",
    "How sure are the bow-tie's frequencies? Samples every frequency and failure probability given an "
    'uncertainty, then gives percentiles, the mean against the point estimate, and which inputs drive the'
    ' spread (runs, seed, sampling; target; thresholds: each "Output < value" gives the share '
    'of runs that meet it). Recorded with a chart.',
)


# A bow-tie element → the values it holds (``ModelTypeSpec.values``): a barrier its details and its failure
# probability on demand, a threat its frequency, a consequence its target frequency; the hazard, the top
# event and an escalation factor hold none.
_HELD_BY_ROLE = {"barrier": ("barrier", "pfd"), "threat": ("frequency",), "consequence": ("target",)}


def _held_values(paths: Any, factor_id: str) -> frozenset[str]:
    """Which bow-tie values a factor holds, by its element in the diagram (``Formalism.held_values``)."""
    from latris.operations import bow_tie as bt

    return frozenset(_HELD_BY_ROLE.get(bt.get_elements(root=paths.root).get(factor_id, ""), ()))


register(Formalism(
    model_type="bow_tie",
    held_values=_held_values,
    predictor="latris.operations.predictors.bow_tie",
    outcome_role="top_event",
    outcome_refusal=(
        "A bow-tie's outcome of interest is its top event: give the factor the element 'top_event' "
        "(latris bowtie element <factor> top_event)."
    ),
    outcome_ids=_outcome_ids,
    set_outcome=_set_outcome,
    structure_problems=_problems,
    validators={
        "bt_elements_classified": ("bt_no_top", "bt_many_tops", "bt_many_hazards", "bt_no_threat",
                                   "bt_no_consequence"),
        "bt_links_valid": ("bt_bad_link", "bt_cycle", "bt_hazard_unlinked"),
        "bt_lines_complete": ("bt_threat_unlinked", "bt_consequence_unlinked", "bt_barrier_off_line",
                              "bt_escalation_unlinked"),
    },
    whole_label="(bow-tie)",
    claims=_claims,
    reader_claims=_reader_model_claims,
    centrality=False,
    own_implications=True,
    sensitivity_fallback=("Give every threat a frequency and every barrier a failure probability to rank the "
                          "barriers by how much they buy."),
    results=(ResultKind(step="analyse.base_case", tool=ChatTool(*_TOOLS['bt-analysis']),
                        kind="bt-analysis", title="Bow-tie: lines, barriers and frequencies", render=_render,
                        reader_summary=_reader_summary, reader_claims=_reader_claims,
                        analysis="bowtie_analyse", run=_run, definition=_definition,
                        charts=lambda p: [("bt-lines", {})] if p.get("lines") else [], chart_kinds=("bt-lines",)),
             _risk_mc.result_kind(
                 "bow_tie", kind="bt-monte-carlo", analysis="bowtie_monte_carlo",
                 title="Bow-tie: uncertainty (Monte Carlo)", tool=ChatTool(*_MC_TOOL))),
    spec_field="bowtie",
    spec_check=_check,
    spec_apply=_apply,
    spec_export=_export,
    chat_ops=_CHAT_OPS,
    mermaid=_mermaid,
    problem=_risk_mc.problem("bow_tie", "latris range set", short="bt", noun="Bow-tie", model=_mc_model,
                             target=_mc_target, hint=("bowtie", "barrier or threat")),
    range_slot=_risk_mc.range_slot("bow_tie"),
    cli=("latris.cli.bowtie_cmd", "bowtie"),
    routes="latris.server.routes.bowtie",
))
