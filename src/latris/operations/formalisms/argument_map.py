"""Argument map as a formalism plugin — does the conclusion stand? (``operations/argument_map.py``)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations.formalisms import (
    ChatOp,
    ChatTool,
    Formalism,
    ResultKind,
    default_origin,
    register,
    spec_checked,
    spec_checks,
)

BASIS = {"checked": "a checked source", "cited": "a source not yet checked", "none": "no source",
          "contested": "a source against it", "accepted": "accepted by a person", "rejected": "rejected by a person"}
_STATUS = {"in": "stands", "out": "defeated", "undecided": "undecided"}


def _objection_state(o: dict[str, Any]) -> str:
    """How an objection stands in the report: answered by a claim, dismissed by a person's rejection alone
    (with the reason they gave, or that they gave none), or unanswered."""
    if o["challenged"]:
        return "inference challenged"
    if o.get("dismissed"):
        who = "a rejection proposed by AI" if o.get("origin") == "ai-proposed" else "a person's rejection"
        why = f": {o['rationale']}" if o.get("rationale") else ", with no reason given"
        return f"**dismissed** by {who}, not answered by a claim{why}"
    return "answered" if o["answered"] else "**unanswered**"


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.argument_map import describe

    out = [md.esc(describe(p)) + ".", ""]
    if p.get("question"):
        out += [f"The question: {md.esc(p['question'])}", ""]
    if p["reasons"]:
        rows = [[r["claim"], " + ".join(r["premises"]), r["status"], r["qualifier"] or "—",
                 r["warrant"] or "—"] for r in p["reasons"][:md.MAX_ROWS]]
        out += ["Reasons offered (premises joined by + only work together):", ""]
        out += md.table(["For", "Because", "Holds?", "Qualifier", "Warrant"], rows)
    if p["objections"]:
        rows = [[o["objection"], o["against"], _STATUS[o["status"]], _objection_state(o)]
                for o in p["objections"][:md.MAX_ROWS]]
        out += md.table(["Objection", "Against", "Its status", ""], rows)
    if p.get("answers"):
        rows = [[a["objection"], a["against"], _STATUS[a["status"]]] for a in p["answers"][:md.MAX_ROWS]]
        out += ["Answers to objections:", ""]
        out += md.table(["Answer", "To the objection", "Its status"], rows)
    if p["status"] == "in":
        parts = [f"{len(v)} with {BASIS[k]}" for k, v in p["rests_on"].items() if v and k != "rejected"]
        out += ["The conclusion rests on premises taken as given: " + "; ".join(parts) + ".", ""]
        gone = p["rests_on"].get("rejected", [])
        if gone:
            out += ["It also rests on a person's rejection of "
                    + ("an objection" if len(gone) == 1 else f"{len(gone)} objections")
                    + " that nothing in the map answers: " + md.esc(", ".join(gone[:md.MAX_ROWS])) + ".", ""]
        unsourced = p["rests_on"].get("none", []) + p["rests_on"].get("cited", [])
        if unsourced:
            out += ["Without a checked source: " + md.esc(", ".join(unsourced[:md.MAX_ROWS])) + ".", ""]
    if p["linchpins"]:
        withdrawn = (" (or, for an objection a person rejected, that rejection withdrawn)"
                     if any(x["basis"] == "rejected" for x in p["linchpins"]) else "")
        out += [f"Linchpins — if any one were rejected{withdrawn}, the conclusion would no longer stand: "
                + "; ".join(f"{md.esc(x['claim'])} ({BASIS.get(x['basis'], x['basis'])})" for x in p["linchpins"])
                + ".", ""]
    if p["challenged"]:
        out += ["Inferences under an open challenge (counted for nothing until resolved): "
                + md.esc(", ".join(p["challenged"])) + ".", ""]
    if p["outside"]:
        out += ["Claims that don't bear on the conclusion: " + md.esc(", ".join(p["outside"][:md.MAX_ROWS])) + ".",
                ""]
    out += ["Each claim stands when every objection to it is defeated and a reason for it holds (or it is a premise "
            "taken as given); it is defeated when an objection stands or every reason fails (grounded labelling, "
            "Dung 1995).", ""]
    return out


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──

# What a premise taken as given rests on, as a reader is told it.
_READER_BASIS = {"checked": "a source that was checked", "cited": "a source nobody has checked yet",
                 "none": "no source", "contested": "a source that argues against it",
                 "accepted": "a person's word", "rejected": "a person setting it aside"}


def _reader_list(names: list[str], most: int = 4) -> str:
    from latris.operations.formalisms._risk_mc import and_words

    quoted = [f"“{n}”" for n in names]
    return and_words(quoted) if len(quoted) <= most else ", ".join(quoted[:most]) + ", among others"


def _defeated_by(p: dict[str, Any], claim: str) -> list[str]:
    """The objections that stand against ``claim``."""
    return [o["objection"] for o in p["objections"] if o["against"] == claim and o["status"] == "in"]


def _reader_reason(p: dict[str, Any], r: dict[str, Any]) -> str:
    because = _reader_list(r["premises"])
    if r["status"] == "holds":
        return f"It follows from {because}, which {'holds' if len(r['premises']) == 1 else 'all hold'}."
    out = [c["claim"] for c in p["claims"] if c["claim"] in r["premises"] and c["status"] == "out"]
    if r["status"] != "fails" or not out:
        unsettled = [c["claim"] for c in p["claims"] if c["claim"] in r["premises"] and c["status"] != "in"]
        return (f"It would follow from {because}, but "
                + (f"{_reader_list(unsettled)} {'isn' if len(unsettled) == 1 else 'aren'}'t settled."
                   if unsettled else "that step isn't settled."))
    why = "; ".join(f"“{c}” is defeated by {_reader_list(_defeated_by(p, c))}" if _defeated_by(p, c)
                    else f"“{c}” is rejected" for c in out)
    return f"The case that it follows from {because} doesn't hold: {why}."


def _reader_summary(p: dict[str, Any]) -> str:
    if p["problems"]:
        return "The argument map is incomplete, so it can't yet say whether its conclusion stands."
    c = f"“{p['conclusion']}”"
    if p["status"] == "in":
        held = [r for r in p["reasons"] if r["claim"] == p["conclusion"] and r["status"] == "holds"]
        because = f": it follows from {_reader_list(held[0]['premises'])}" if held else ""
        return f"The conclusion {c} stands{because}."
    if p["status"] == "out":
        top = next(x for x in p["claims"] if x["claim"] == p["conclusion"])
        direct = _defeated_by(p, p["conclusion"])
        if top["basis"] == "rejected":
            why = "a person rejected it"
        elif direct:
            why = f"it is defeated by {_reader_list(direct)}, which nothing in the map answers"
        else:
            why = "none of the reasons offered for it holds"
        return f"The conclusion {c} doesn't stand: {why}."
    open_ = [x["claim"] for x in p["claims"] if x["status"] not in ("in", "out") and x["claim"] != p["conclusion"]]
    on = f": it depends on {_reader_list(open_)}, which the map leaves unsettled" if open_ else ""
    return f"Whether the conclusion {c} stands can't be settled from the map{on}."


def _reader_claims(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    out["answer_to_question"].append(_reader_summary(p))
    if p["problems"]:
        return
    if p.get("question"):
        out["answer_to_question"].append(f"The question it answers: {p['question']}")
    mine = [r for r in p["reasons"] if r["claim"] == p["conclusion"]]
    first_held = next((r for r in mine if r["status"] == "holds"), None) if p["status"] == "in" else None
    for r in mine:
        if r is not first_held:  # the summary already gives the first reason that holds
            out["answer_to_question"].append(_reader_reason(p, r))
    for x in p["linchpins"]:
        if x["basis"] == "rejected":
            out["sensitivity"].append(f"It turns on a person setting aside the objection “{x['claim']}”, which "
                                      "nothing in the map answers.")
        else:
            basis = _READER_BASIS.get(x["basis"], "no source")
            out["sensitivity"].append(f"It turns on “{x['claim']}” (resting on {basis}): if that were given up, "
                                      "the conclusion would no longer stand.")
    if p["status"] == "in" and not p["linchpins"]:
        out["sensitivity"].append("No single premise, given up, would stop the conclusion standing.")
    for o in p["unanswered"]:
        out["open_questions"].append(f"Can “{o['objection']}” be answered? It stands against “{o['against']}”, "
                                     "and nothing in the map answers it.")
    if p["status"] == "in":
        unsourced = p["rests_on"].get("none", []) + p["rests_on"].get("cited", [])
        if unsourced:
            out["open_questions"].append(f"What source shows {_reader_list(unsourced)}? The conclusion rests on "
                                         f"{'it' if len(unsourced) == 1 else 'them'}, and nobody has checked one.")
        given = [f"“{c}” ({_READER_BASIS[k]})" for k, v in p["rests_on"].items() if k not in ("rejected",) for c in v]
        if given:
            from latris.operations.formalisms._risk_mc import and_words

            out["assumptions_limitations"].append(
                "The conclusion rests on these being taken as given: " + and_words(given[:6])
                + (", among others" if len(given) > 6 else "") + ".")
    if p["challenged"]:
        out["open_questions"].append(f"Do these steps of the argument hold? Each is challenged and counts for "
                                     f"nothing until that is settled: {_reader_list(p['challenged'])}.")


def _decisive(root: Path, p: dict[str, Any]) -> list[dict[str, Any]]:
    """The unanswered objections whose answer would change the conclusion's status: with the objection
    defeated, the conclusion labels differently. One that only defeats a reason the conclusion can do without
    is not among them."""
    from latris.operations import argument_map as am

    m = am.load(root=root) if p["unanswered"] else None
    top = m.conclusion if m else None
    if m is None or top is None:
        return []
    ids = {lb: c for c, lb in m.labels.items()}
    return [o for o in p["unanswered"] if am.label(m, frozenset({ids[o["objection"]]}))[top] != p["status"]]


def _claims(paths, section: str) -> list[str]:
    from latris.operations import argument_map as am

    p = am.analyse(root=paths.root)
    if p["problems"]:
        return [f"The argument map is incomplete: {len(p['problems'])} structure problem(s) (e.g. "
                f"{p['problems'][0]['label']}: {p['problems'][0]['message']})"] if section == "structure" else []
    claims: list[str] = []
    if section == "structure":
        claims.append(f"An argument for {p['conclusion']}: {len(p['reasons'])} reason(s) and {len(p['objections'])} "
                      f"objection(s) over {len(p['claims'])} claims.")
    elif section == "answer":
        claims.append(am.describe(p) + ".")
    elif section == "sensitivity":
        for x in p["linchpins"]:
            if x["basis"] == "rejected":
                claims.append(f"The conclusion turns on a person's rejection of the objection '{x['claim']}': "
                              "nothing in the map answers it.")
            else:
                claims.append(f"The conclusion turns on {x['claim']} ({BASIS.get(x['basis'], x['basis'])}).")
        if p["status"] == "in" and not p["linchpins"]:
            claims.append("No single premise, rejected, would stop the conclusion standing.")
        for o in _decisive(paths.root, p):
            claims.append(f"Answering the objection '{o['objection']}' (against {o['against']}) would change the "
                          "outcome.")
    elif section == "implications":
        weak = [x["claim"] for x in p["linchpins"] if x["basis"] in ("none", "cited")]
        if weak:
            claims.append(f"Find or check sources for the linchpins first: {', '.join(weak)}.")
        gone = [x["claim"] for x in p["linchpins"] if x["basis"] == "rejected"]
        if gone:
            claims.append("Answer these objections with a claim, rather than a rejection, before relying on the "
                          f"conclusion: {', '.join(gone)}.")
        if p["unanswered"]:
            claims.append("Answer the open objection(s) before relying on the conclusion: "
                          + "; ".join(o["objection"] for o in p["unanswered"]) + ".")
        if p["challenged"]:
            claims.append(f"Resolve the challenges to these inferences: {', '.join(p['challenged'])}.")
    elif section == "gaps":
        if p["no_warrant"]:
            claims.append(f"{len(p['no_warrant'])} reason(s) don't say why the premise bears on the claim (no "
                          f"warrant): {', '.join(p['no_warrant'][:4])}.")
        unsourced = p["rests_on"].get("none", [])
        if unsourced:
            claims.append(f"Premises asserted with no source: {', '.join(unsourced[:6])}.")
        gone = p["rests_on"].get("rejected", [])
        if gone:
            claims.append(f"Objections dismissed by a person's rejection, with no claim answering them: "
                          f"{', '.join(gone[:6])}.")
        if p["unverified_links"]:
            claims.append(f"{p['unverified_links']} link(s) not reviewed by a person"
                          + (f" ({p['ai_links']} proposed by AI)." if p["ai_links"] else "."))
    return claims


def _mermaid(paths, entities, edges) -> str:
    from latris.exporters.mermaid import mermaid_text
    from latris.operations import argument_map as am

    m = am.load(root=paths.root)
    if m.problems:
        return ""
    lab = am.label(m)
    alias = {c: f"a{i}" for i, c in enumerate(m.claims)}
    lines = ["flowchart BT"]
    for c in m.claims:
        text = mermaid_text(m.labels[c])
        shape = f'(["{text}"])' if c == m.conclusion else f'["{text}"]'
        lines.append(f"    {alias[c]}{shape}:::{lab[c]}")
    for ln in m.links:
        arrow = "-.->" if ln.relation == "attacks" else "-->"
        tag = "attacks" if ln.relation == "attacks" else (ln.entry.reason or "")
        lines.append(f"    {alias[ln.premise]} {arrow}" + (f'|"{mermaid_text(tag)}"|' if tag else "")
                     + f" {alias[ln.claim]}")
    lines += ["    classDef in stroke-width:2px", "    classDef out stroke-dasharray:4 3,opacity:0.6",
              "    classDef undecided stroke-dasharray:2 2"]
    return "\n".join(lines) + "\n"


def _problems(root: Path) -> list:
    from latris.operations import argument_map as am

    return am.structure_problems(root=root)


def _check(block, known, outcome: str | None) -> list[str]:
    from latris.operations.build import split_link

    problems = [f"argument element: no factor named {x.node!r}" for x in block.elements if not known(x.node)]
    problems += [f"argument claim: no factor named {x.node!r}" for x in block.claims if not known(x.node)]
    for ln in block.links:
        ends = split_link(ln.link)
        if ends is None:
            problems.append(f"argument link {ln.link!r}: write it as 'Premise -> Claim'")
        else:
            problems += [f"argument link: no factor named {n!r}" for n in ends if not known(n)]
    return problems


def _apply(block, verified_by: str, root: Path) -> int:
    from latris.operations import argument_map as am

    n = 0
    for e in block.elements:
        am.set_element(e.node, e.type, root=root)
        n += 1
    for ln in block.links:
        am.set_link(ln.link, relation=ln.relation, reason=ln.reason, warrant=ln.warrant, qualifier=ln.qualifier,
                    notes=ln.notes, origin=ln.origin or default_origin(verified_by), source_id=ln.source,
                    checked=spec_checked(ln, verified_by), root=root)
        n += 1
    for c in block.claims:
        am.set_claim(c.node, assessment=c.assessment, rationale=c.rationale,
                     origin=c.origin or default_origin(verified_by), source_id=c.source,
                     checked=spec_checked(c, verified_by), root=root)
        n += 1
    return n


def _export(paths, labels: dict[str, str]):
    from latris.operations import argument_map as am
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate
    from latris.schema.build_spec import SpecArgumentClaim, SpecArgumentElement, SpecArgumentLink, SpecArgumentMap

    elements = sorted((SpecArgumentElement(node=labels[k], type=v) for k, v in am.get_elements(root=paths.root).items()
                       if k in labels), key=lambda e: (e.type, e.node))
    if not elements:
        return None
    ends = {e.id: (e.from_id, e.to_id) for e in load_model(Substrate, paths.conceptual_yaml).edges}
    links = [SpecArgumentLink(link=f"{labels[ends[x.target_id][0]]} -> {labels[ends[x.target_id][1]]}",
                              relation=x.relation, reason=x.reason, warrant=x.warrant, qualifier=x.qualifier,
                              notes=x.notes, source=x.source_id, origin=x.origin,
                              **spec_checks(x))
             for x in am.get_links(root=paths.root).entries
             if x.target_id in ends and all(e in labels for e in ends[x.target_id])]
    claims = [SpecArgumentClaim(node=labels[x.target_id], assessment=x.assessment, rationale=x.rationale,
                                source=x.source_id, origin=x.origin, **spec_checks(x))
              for x in am.get_claims(root=paths.root).entries if x.target_id in labels]
    return SpecArgumentMap(elements=elements, links=links, claims=claims)


def _run(a, root: Path) -> str:
    from latris.operations import argument_map as am

    payload = am.analyse(root=root)
    if payload["problems"]:
        raise ValueError(am.describe(payload))
    return am.record(payload, root=root)[1]


def _definition(payload: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="argument_analyse")


def _outcome_ids(paths) -> set[str]:
    from latris.operations import argument_map as am
    from latris.operations.membership import left_out

    out = left_out(paths, "argument_map")  # a conclusion left out of the map isn't its outcome
    return {k for k, v in am.get_elements(root=paths.root).items() if v == "conclusion" and k not in out}


def _set_outcome(target: str, root: Path):
    from latris.operations import argument_map as am

    return am.set_element(target, "conclusion", root=root)


# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    "argument-analysis": ("analyse_argument_map",
        "Evaluate the argument map: whether the conclusion stands, is defeated or is undecided, the reasons it "
        "stands on, unanswered objections, the linchpin premises (with whether their sources are checked), "
        "and premises asserted with no source."),
}


# How a chat assistant writes this type's build-spec block (latris-app generates each operation).
_CHAT_OPS = (
    ChatOp("formalise.definitions", "set_argument_element", ("elements",),
           "Make a factor the conclusion (what is argued for), a claim (a premise, objection or rebuttal) or "
           "the question the conclusion answers."),
    ChatOp("formalise.definitions", "set_argument_link", ("links",),
           "How a premise bears on a claim ('Premise -> Claim'): supports or attacks; a reason name shared by "
           "premises that only work together; the warrant (why it bears) and qualifier (certainly, probably, "
           "possibly)."),
    ChatOp("formalise.values", "set_argument_claim", ("claims",),
           "A person's assessment of a claim taken as given: accepted or rejected, with the rationale."),
)

register(Formalism(
    model_type="argument_map",
    outcome_role="conclusion",
    outcome_refusal="An argument map's outcome is its conclusion: `latris argument element <factor> conclusion`.",
    outcome_ids=_outcome_ids,
    set_outcome=_set_outcome,
    structure_problems=_problems,
    validators={
        "am_structure": ("am_no_conclusion", "am_many_conclusions", "am_many_questions", "am_conclusion_not_top"),
        "am_conclusion_argued": ("am_no_reasons",),
    },
    whole_label="(map)",
    claims=_claims,
    centrality=False,
    own_implications=True,
    sensitivity_fallback="Link reasons and objections to the conclusion to see what it turns on.",
    results=(ResultKind(step="analyse.base_case", tool=ChatTool(*_TOOLS["argument-analysis"]),
                        kind="argument-analysis", title="Argument map: does the conclusion stand?",
                        render=_render, analysis="argument_analyse", run=_run, definition=_definition,
                        reader_summary=_reader_summary, reader_claims=_reader_claims),),
    # The evaluation reads each claim's citations (checked or not) and the open challenges on links.
    fingerprint_files=lambda paths: [paths.evidence_yaml, paths.challenges_yaml],
    spec_field="argument_map",
    spec_check=_check,
    spec_apply=_apply,
    spec_export=_export,
    chat_ops=_CHAT_OPS,
    mermaid=_mermaid,
    diagram_direction="TB",
    cli=("latris.cli.argument_cmd", "argument"),
    routes="latris.server.routes.argument",
))
