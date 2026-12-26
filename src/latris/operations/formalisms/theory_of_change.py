"""Theory of Change as a formalism plugin — results chains from activities to impact (``operations/toc.py``)."""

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


def _claims(paths, section: str) -> list[str]:
    """Theory-of-change claims for one section, from the live pathway analysis."""
    from latris.operations import toc

    payload, _ = toc.pathways(record=False, root=paths.root)
    pws, on = payload["pathways"], [lk for lk in payload["links"] if lk["on_pathway"]]
    by_status = {s: sum(1 for p in pws if p["status"] == s) for s in ("checked", "cited", "untested", "contested")}
    claims: list[str] = []
    if section == "structure":
        counts = ", ".join(f"{n} {toc.LEVEL_NAMES[lvl].lower()}" for lvl, n in payload["counts"].items() if n)
        if counts:
            claims.append(f"Results chain by level: {counts}.")
        claims.append(toc.describe(payload) + ".")
        leaps = [lk["label"] for lk in on if lk["leap"]]
        if leaps:
            claims.append(f"Links that skip levels, leaving the steps between unstated: {', '.join(leaps[:5])}.")
        if payload["problems"]:
            claims.append(
                f"The results chain is incomplete: {len(payload['problems'])} structure problem(s) "
                f"(e.g. {payload['problems'][0]['label']}: {payload['problems'][0]['message']})"
            )
    elif section == "answer":
        if not pws:
            claims.append("No pathway yet runs from an activity to an impact, so the theory doesn't say how the "
                          "intervention would reach its goal.")
        else:
            claims.append(
                f"Of {len(pws)} pathway(s) from activity to impact, {by_status['checked']} rest entirely on links "
                f"checked against a source; {by_status['cited']} have a link whose sources aren't checked yet, "
                f"{by_status['untested']} a link with no source and {by_status['contested']} a contested link."
            )
            best = [p for p in pws if p["status"] == "checked"]
            if best:
                claims.append(f"Best-supported pathway: {' → '.join(best[0]['path'])}.")
    elif section == "gaps":
        untested = [lk["label"] for lk in on if lk["status"] == "untested"]
        contested = [lk["label"] for lk in on if lk["status"] == "contested"]
        no_assumption = [lk["label"] for lk in on if not lk["assumptions"]]
        if untested:
            claims.append(f"Links on a pathway with no source: {', '.join(untested[:5])}"
                          + (f" (+{len(untested) - 5} more)." if len(untested) > 5 else "."))
        if contested:
            claims.append(f"Links on a pathway with a source against them: {', '.join(contested[:5])}.")
        if no_assumption:
            claims.append(f"{len(no_assumption)} of {len(on)} link(s) on a pathway have no stated assumption "
                          "about why the step should happen.")
    elif section == "implications":
        weak: dict[str, int] = {}
        for p in pws:
            for name in p["weak_links"]:
                weak[name] = weak.get(name, 0) + 1
        status = {lk["label"]: lk["status"] for lk in on}
        if weak:
            rank = {"contested": 0, "untested": 1, "cited": 2}
            top = sorted(weak.items(), key=lambda kv: (-kv[1], rank.get(status.get(kv[0], ""), 3), kv[0]))[:3]
            claims.append("Links to test first — not yet checked, and on the most pathways:")
            claims += [f"  - {name} ({status.get(name, '?')}; on {n} pathway(s))" for name, n in top]
        elif pws:
            claims.append("Every link on a pathway has been checked against a source.")
    return claims


def _render(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.toc import describe

    out = [describe(p) + ".", ""]
    if p.get("problems"):
        out += [f"The results chain is incomplete ({len(p['problems'])} structure problem(s)):", ""]
        out += [f"- {md.esc(x['label'])}: {md.esc(x['message'])}" for x in p["problems"][:md.MAX_ROWS]]
        out.append("")
    order = {"contested": 0, "untested": 1, "cited": 2, "checked": 3}
    pws = sorted(p["pathways"], key=lambda x: order.get(x["status"], 9))
    if pws:
        rows = [[" → ".join(x["path"]), x["status"], ", ".join(x["weak_links"]) or "—"]
                for x in pws[:md.MAX_ROWS]]
        out += md.table(["Pathway", "Weakest link", "Links not yet checked"], rows)
        if len(pws) > md.MAX_ROWS:
            out += [f"_…and {len(pws) - md.MAX_ROWS} more pathway(s)._", ""]
    on = [lk for lk in p["links"] if lk["on_pathway"]]
    if on:
        rows = [
            [lk["label"], lk["status"], str(lk["sources_for"]), str(lk["sources_for_checked"]),
             str(lk["sources_against"]), str(lk["assumptions"]), "skips levels" if lk["leap"] else ""]
            for lk in sorted(on, key=lambda lk: order.get(lk["status"], 9))[: md.MAX_ROWS * 2]
        ]
        out += ["Each link on a pathway, weakest first. *Checked*: a source was read and found to support it; "
                "*cited*: it has a source not yet checked; *untested*: no source; *contested*: a source argues "
                "against it.", ""]
        out += md.table(["Link", "Evidence", "Sources for", "Checked", "Against", "Assumptions", "Note"], rows)
    return out


# ── the pathways' reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──

# A pathway or a link by its evidence, as a reader is told it: best first.
_EVIDENCE_ORDER = ("checked", "cited", "untested", "contested")
_PATHWAY_WORDS = {
    "checked": "rests entirely on links that a source was read and found to support",
    "cited": "has links whose sources nobody has checked yet",
    "untested": "has links that no source supports yet",
    "contested": "has a link that a source argues against",
}


def _reader_pathways(p: dict[str, Any]) -> str:
    pws = p["pathways"]
    if not pws:
        return ("No pathway yet runs from an activity to the impact, so the theory doesn't yet say how the work "
                "would reach its goal.")
    best = min(pws, key=lambda x: _EVIDENCE_ORDER.index(x["status"]) if x["status"] in _EVIDENCE_ORDER else 9)
    lead = "The best-supported pathway" if len(pws) > 1 else "The one pathway"
    said = f"{lead}, {' → '.join(best['path'])}, {_PATHWAY_WORDS.get(best['status'], 'has links not yet checked')}."
    if best["status"] != "checked":
        said += " No pathway from activity to impact rests entirely on checked evidence yet."
    return said


def _reader_claims_pathways(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations.formalisms._risk_mc import and_words

    out["answer_to_question"].append(_reader_pathways(p))
    order = {s: i for i, s in enumerate(_EVIDENCE_ORDER)}
    pws = sorted(p["pathways"], key=lambda x: order.get(x["status"], 9))
    if len(pws) > 1:
        out["answer_to_question"] += [f"{' → '.join(x['path'])} {_PATHWAY_WORDS.get(x['status'], '')}."
                                      for x in pws[1:5]]
    on = [lk for lk in p["links"] if lk["on_pathway"]]
    contested = [lk["label"] for lk in on if lk["status"] == "contested"]
    if contested:
        out["confidence_assessment"].append(f"A source argues against {and_words(contested[:5])}.")
    for lk in [lk for lk in on if lk["status"] == "untested"][:5]:
        out["open_questions"].append(f"What shows that {lk['from']} leads to {lk['to']}? No source supports it yet.")
    cited = [lk["label"] for lk in on if lk["status"] == "cited"]
    if cited:
        out["open_questions"].append(f"Do the sources really support {and_words(cited[:5])}? Nobody has checked "
                                     f"{'it' if len(cited) == 1 else 'them'} yet.")
    for name in p.get("unreached_impacts") or []:
        out["open_questions"].append(f"How would the work reach {name}? No pathway leads to it.")
    leaps = [lk["label"] for lk in on if lk["leap"]]
    if leaps:
        out["assumptions_limitations"].append(
            f"Some links skip a level, leaving the steps between unstated: {and_words(leaps[:5])}.")
    bare = [lk["label"] for lk in on if not lk["assumptions"]]
    if bare:
        out["assumptions_limitations"].append(
            f"Nothing says why these steps should happen: {and_words(bare[:5])}"
            + (", among others" if len(bare) > 5 else "") + ".")


def _export(paths, labels: dict[str, str]):  # noqa: ANN001, ANN202
    """Theory-of-change levels as spec entries, inputs first."""
    from latris.operations import process_tracing as pt
    from latris.operations import toc
    from latris.repo.yaml_io import load_model
    from latris.schema import Substrate
    from latris.schema.build_spec import SpecToC, SpecToCLevel, SpecToCPrior, SpecToCTest

    levels = toc.get_levels(root=paths.root)
    entries = sorted(
        (SpecToCLevel(node=labels[eid], level=lvl) for eid, lvl in levels.items() if eid in labels),
        key=lambda e: (toc.LEVELS.index(e.level), e.node),
    )
    if not entries:
        return None
    sub = load_model(Substrate, paths.conceptual_yaml)
    link = {e.id: f"{labels[e.from_id]} -> {labels[e.to_id]}" for e in sub.edges
            if e.from_id in labels and e.to_id in labels}
    priors = [SpecToCPrior(link=link[p.target_id], prior=p.prior, notes=p.notes, source=p.source_id,
                           origin=p.origin, **spec_checks(p))
              for p in pt.get_priors(root=paths.root).entries if p.target_id in link]
    tests = [SpecToCTest(link=link[t.target_id], name=t.name, p_if_true=t.p_if_true, p_if_false=t.p_if_false,
                         found=t.found, description=t.description, notes=t.notes, source=t.source_id,
                         origin=t.origin, **spec_checks(t))
             for t in pt.get_tests(root=paths.root).entries if t.target_id in link]
    return SpecToC(levels=entries, priors=priors, tests=tests)


def _groups(paths) -> tuple[list[str], dict[str, str], dict[str, str]]:
    from latris.operations.toc import LEVEL_NAMES, LEVELS, get_levels

    return list(LEVELS), dict(LEVEL_NAMES), get_levels(root=paths.root)


def _outcome_ids(paths) -> set[str]:
    from latris.operations import toc
    from latris.operations.membership import left_out

    out = left_out(paths, "theory_of_change")  # an impact left out of the theory of change isn't its outcome
    return {eid for eid, lvl in toc.get_levels(root=paths.root).items() if lvl == "impact" and eid not in out}


def _set_outcome(target: str, root: Path) -> Any:
    from latris.operations import toc

    return toc.set_level(target, "impact", root=root)


def _problems(root: Path) -> list:
    from latris.operations import toc

    return toc.structure_problems(root=root)


def _ends(link: str) -> list[str]:
    return [x.strip() for x in link.split("->", 1)] if "->" in link else [link]


def _check(block, known, outcome: str | None) -> list[str]:
    problems = []
    for where, link in [("toc prior", x.link) for x in block.priors] + [("toc test", x.link) for x in block.tests]:
        ends = _ends(link)
        if len(ends) != 2:
            problems.append(f"{where}: {link!r} isn't a link; write it 'From -> To'")
        problems += [f"{where}: no factor named {n!r}" for n in ends if len(ends) == 2 and not known(n)]
    seen = set()
    for t in block.tests:
        key = (t.link.replace(" ", "").casefold(), t.name.strip())
        if key in seen:
            problems.append(f"toc test: {t.name!r} on {t.link!r} is given twice")
        seen.add(key)
    for lv in block.levels:
        if not known(lv.node):
            problems.append(f"toc level: no factor named {lv.node!r}")
        if outcome and lv.node.casefold() == outcome.casefold() and lv.level != "impact":
            problems.append(f"toc level: {lv.node!r} is the outcome, so its level is impact, not {lv.level}")
    return problems


def _apply(block, verified_by: str, root: Path) -> int:
    from latris.operations import process_tracing as pt
    from latris.operations import toc

    for lv in block.levels:
        toc.set_level(lv.node, lv.level, root=root)
    for p in block.priors:
        pt.set_prior(p.link, p.prior, origin=p.origin or default_origin(verified_by), source_id=p.source,
                     checked=spec_checked(p, verified_by), notes=p.notes, root=root)
    for t in block.tests:
        pt.set_test(t.link, t.name, p_if_true=t.p_if_true, p_if_false=t.p_if_false, found=t.found,
                    description=t.description, notes=t.notes, origin=t.origin or default_origin(verified_by),
                    source_id=t.source, checked=spec_checked(t, verified_by), root=root)
    return len(block.levels) + len(block.priors) + len(block.tests)


def _run(a, root: Path) -> str:
    from latris.operations import toc

    return toc.pathways(root=root)[0]["run_id"]


def _definition(payload: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="toc_check")


def _pct(x: float) -> str:
    return f"{x:.0%}"


def _verdict(lk: dict[str, Any]) -> str | None:
    """A link's word, on the scale in force when the result is read (the project's), not the one it was
    recorded with: changing the project's scale changes the words without re-running the trace."""
    from latris.operations.process_tracing import verdict

    return verdict(lk["posterior"])


def _render_trace(p: dict[str, Any]) -> list[str]:
    from latris.exporters import md
    from latris.operations.process_tracing import describe

    out = [md.esc(describe(p)) + ".", ""]
    if p["pathways"]:
        rows = [[" → ".join(x["path"]), _pct(x["confidence"]), f"{x['weakest']} ({_pct(x['weakest_posterior'])})"]
                for x in p["pathways"][:md.MAX_ROWS]]
        out += ["How believable each pathway is, all its links together (the product of their posteriors, "
                "treating the links as independent):", ""]
        out += md.table(["Pathway", "Confidence", "Weakest link"], rows)
    rows = []
    for lk in p["links"]:
        done = [t for t in lk["tests"] if t["found"] is not None]
        tests = "; ".join(f"{t['test']} ({t['type']}, {'passed' if t['found'] else 'failed'}, ×{t['ratio']:.2g})"
                          for t in done) or "—"
        rows.append([lk["link"], _pct(lk["prior"]), tests, _pct(lk["posterior"]), _verdict(lk) or "—"])
    if rows:
        out += ["Each link: its prior, the tests carried out (type, result, and the factor each multiplied the "
                "odds by) and the posterior.", ""]
        out += md.table(["Link", "Prior", "Tests", "Posterior", "Verdict"], rows[: md.MAX_ROWS * 2])
    pending = [(lk["link"], t) for lk in p["links"] for t in lk["pending"]]
    if pending:
        rows = [[name, t["test"], t["type"], _pct(t["if_found"]), _pct(t["if_not_found"])]
                for name, t in sorted(pending, key=lambda c: -abs(c[1]["if_found"] - c[1]["if_not_found"]))]
        out += ["Tests not yet carried out, most informative first — the link's posterior if the evidence is "
                "found, and if it isn't:", ""]
        out += md.table(["Link", "Test", "Type", "If found", "If not found"], rows[:md.MAX_ROWS])
    if p["rests_on_unverified"]:
        out += ["Tests whose judgements nobody has verified: " + md.esc(", ".join(p["rests_on_unverified"])) + ".", ""]
    return out


def _charts_pathways(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("toc-evidence", {})] if any(x.get("on_pathway") for x in p.get("links") or []) else []


def _charts_trace(p: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [("trace-dumbbell", {})] if p.get("links") else []


def _claims_trace(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    for pw in p["pathways"][:3]:
        out["answer_to_question"].append(
            f"Process tracing puts the pathway {' → '.join(pw['path'])} at {_pct(pw['confidence'])}: its weakest "
            f"link is {pw['weakest']} ({_pct(pw['weakest_posterior'])})."
        )
    for lk in p["links"]:
        done = [t for t in lk["tests"] if t["found"] is not None]
        if done:
            said = _verdict(lk)
            # "likely (73%, from 50% …)"; on a scale with no words, "73% (from 50% …)"
            lead = f"{said} ({_pct(lk['posterior'])}, " if said else f"{_pct(lk['posterior'])} ("
            out["confidence_assessment"].append(
                f"{lk['link']}: {lead}from {_pct(lk['prior'])} before "
                f"{len(done)} test(s): " + ", ".join(f"{t['type']} {'passed' if t['found'] else 'failed'}"
                                                      for t in done) + ")."
            )
    if p["untested"]:
        out["open_questions"].append("Links on a pathway with no process-tracing test carried out: "
                                     + ", ".join(p["untested"][:5]) + ".")
    if p["next_test"]:
        n = p["next_test"]
        out["open_questions"].append(
            f"The most informative test still to run is '{n['test']}' ({n['type']}) on {n['link']}: it would move "
            f"the link to {_pct(n['if_found'])} if found, {_pct(n['if_not_found'])} if not."
        )
    if p["rests_on_unverified"]:
        out["open_questions"].append("Process-tracing judgements nobody has verified: "
                                     + ", ".join(p["rests_on_unverified"][:5]) + ".")


# ── the reader's form (docs/engineering/REPORT-SURFACE.md → "The reader's form") ──


def _reader_pathway(pw: dict[str, Any]) -> str:
    from latris.operations import reader

    held = reader.chance(pw["confidence"], "cases")
    return (f"The pathway {' → '.join(pw['path'])} holds with a chance of {held}. Its "
            f"weakest link, {pw['weakest']}, holds with a chance of {reader.chance(pw['weakest_posterior'], 'cases')}.")


def _reader_summary_trace(p: dict[str, Any]) -> str:
    from latris.operations import reader

    if not p["pathways"]:
        return "No pathway from activity to impact could be traced."
    best = p["pathways"][0]
    return (f"The most credible pathway, {' → '.join(best['path'])}, holds with a chance of "
            f"{reader.chance(best['confidence'], 'cases')}, after the tests carried out so far.")


def _reader_test(t: dict[str, Any]) -> str:
    named = "" if t["test"] == t["type"] else f" ({t['test']})"
    return f"a {t['type']} test that {'passed' if t['found'] else 'failed'}{named}"


def _reader_claims_trace(p: dict[str, Any], out: dict[str, list[str]]) -> None:
    from latris.operations import reader
    from latris.operations.formalisms._psa import reader_list

    out["answer_to_question"] += [_reader_pathway(pw) for pw in p["pathways"][:3]]
    for lk in p["links"]:
        done = [t for t in lk["tests"] if t["found"] is not None]
        if done:
            tests = "; ".join(_reader_test(t) for t in done)
            out["confidence_assessment"].append(
                f"That {lk['link']} holds: {reader.chance(lk['posterior'], 'cases')}. The tests took it "
                f"{reader.change(lk['prior'], lk['posterior'], 'cases')}: {tests}.")
    if p["untested"]:
        out["open_questions"].append(f"Links on a pathway that no test has been carried out on: "
                                     f"{reader_list(p['untested'], most=5)}.")
    if p["next_test"]:
        n = p["next_test"]
        out["open_questions"].append(
            f"The most informative test still to run is '{n['test']}' ({n['type']}) on {n['link']}: if found, the "
            f"link would hold with a chance of {reader.chance(n['if_found'], 'cases')}; if not, "
            f"{reader.chance(n['if_not_found'], 'cases')}.")
    if p["rests_on_unverified"]:
        out["open_questions"].append(f"Judgements in the tests that nobody has checked: "
                                     f"{reader_list(p['rests_on_unverified'], most=5)}.")


def _run_trace(a, root: Path) -> str:
    from latris.operations import process_tracing as pt

    return pt.trace(root=root)[0]["run_id"]


def _definition_trace(payload: dict[str, Any]):
    from latris.schema.build_spec import make_analysis

    return make_analysis(kind="toc_trace")


def _fingerprint(paths) -> list[Path]:
    # The pathway check reads each link's sources, checks, assumptions and confidence.
    return [paths.evidence_yaml, paths.assumptions_yaml, paths.confidence_yaml]



# How a chat assistant runs each analysis (latris-app generates the tool from the manifest).
_TOOLS = {
    'toc-pathways': ('check_theory_of_change',
        'Theory of change: each pathway from activity to impact with the evidence and assumptions behind '
        'every step, by its weakest link (untested, cited, supported or contested). Recorded with a '
        'chart.'),
    'toc-process-trace': ('trace_theory_of_change',
        "Process tracing on the theory of change: each link's posterior confidence from its prior and "
        "evidence tests (hoop, smoking gun, doubly decisive, straw in the wind), and each pathway's "
        'confidence. Recorded with a chart.'),
}


# How a chat assistant writes this type's build-spec block (latris-app generates each operation).
_CHAT_OPS = (
    ChatOp("formalise.definitions", 'set_toc_level', ('levels',),
        'Place a factor on the results chain: input, activity, output, short_term_outcome, '
        'long_term_outcome or impact.'),
    ChatOp("formalise.values", 'set_toc_prior', ('priors',),
        'Process tracing: the prior confidence that a link holds, before the evidence tests.'),
    ChatOp("formalise.values", 'set_toc_test', ('tests',),
        'Process tracing: an evidence test on a link: how likely the evidence is if the link holds '
        "(p_if_true) and if it doesn't (p_if_false), which makes it a hoop, smoking-gun, "
        'doubly-decisive or straw-in-the-wind test, and whether it was found.'),
)

def _analysis_links(edges: list[Any], paths: Any) -> tuple[list[Any], dict[str, str]]:
    """The links a theory of change reads for its own check (``toc.load_analysis``): its causal links. Its
    links carry no sign."""
    from latris.operations.graph_analysis import causal_edges

    return causal_edges(edges), {}


register(Formalism(
    model_type="theory_of_change",
    # Drivers and paths read the results chain as the type's own check does; the rest mean nothing in a
    # chain that runs one way and leaves its context out on purpose (latris#512).
    graph_analyses=("drivers", "paths"),
    analysis_links=_analysis_links,
    outcome_role="impact",
    outcome_refusal=(
        "A theory of change's outcome of interest is its impact: give the factor the level 'impact' "
        "(latris toc level <factor> impact). Outcomes along the way are short_term_outcome or long_term_outcome."
    ),
    outcome_ids=_outcome_ids,
    set_outcome=_set_outcome,
    structure_problems=_problems,
    validators={
        "toc_levels_complete": ("toc_no_level",),
        "toc_links_forward": ("toc_backward_link",),
        "toc_pathways_complete": ("toc_no_activity", "toc_no_impact", "toc_dead_end", "toc_unreached_impact"),
    },
    claims=_claims,
    centrality=True,
    own_implications=True,
    results=(ResultKind(step="analyse.structural", tool=ChatTool(*_TOOLS['toc-pathways']),
                        kind="toc-pathways", title="Theory of change: pathways and their evidence", render=_render,
                        analysis="toc_check", run=_run, definition=_definition,
                        reader_summary=_reader_pathways, reader_claims=_reader_claims_pathways,
                        charts=_charts_pathways, chart_kinds=("toc-evidence",)),
             ResultKind(step="analyse.base_case", tool=ChatTool(*_TOOLS['toc-process-trace']),
                        kind="toc-process-trace", title="Theory of change: process tracing", render=_render_trace,
                        analysis="toc_trace", run=_run_trace, definition=_definition_trace, claims=_claims_trace,
                        reader_summary=_reader_summary_trace, reader_claims=_reader_claims_trace,
                        charts=_charts_trace, chart_kinds=("trace-dumbbell",))),
    fingerprint_files=_fingerprint,
    spec_field="toc",
    spec_check=_check,
    spec_apply=_apply,
    spec_export=_export,
    chat_ops=_CHAT_OPS,
    mermaid_groups=_groups,
    cli=("latris.cli.toc_cmd", "toc"),
    routes="latris.server.routes.toc",
))
