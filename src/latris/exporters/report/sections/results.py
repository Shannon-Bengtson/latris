"""The sections about what the model gives: results, tests, analyses, findings and the interpretation."""

from __future__ import annotations

from latris.exporters._format import actor_name as _actor_name
from latris.exporters.report.context import INTERPRETATION_REST, READER_PACKS, ReportContext, md_escape, recorded_about
from latris.exporters.report.interpretation import render_interpretation, render_reader_interpretation
from latris.schema import (
    FINDING_CATEGORIES,
)
from latris.schema.ids import id_timestamp
from latris.schema.maturity import RUNG_WORDS


def section_results(rep: ReportContext) -> None:
    # ---------- Results (recorded simulations, uncertainty runs, queries) ----------
    if rep.include("results"):
        from latris.exporters.results import render_results, render_results_for_reader

        model_types = [rep.model_type] if rep.model_type else None
        detail: list[str] = []
        if rep.results_form != "technical" or rep.detail_last:
            # The reader's form where the results are; the technical form kept for the appendix when the
            # pack has one for it (``PackConfig.results_form``).
            lines, detail = render_results_for_reader(
                rep.paths, model_types=model_types, chart_markers=rep.chart_markers, show_ids=rep.show_ids,
                reader_form=rep.results_form != "technical", technical_kept=rep.results_form != "reader",
            )
            if rep.results_form == "reader":
                detail = []
        else:
            lines = render_results(
                rep.paths,
                model_types=model_types,
                chart_markers=rep.chart_markers,
                show_ids=rep.show_ids,
                current_only=rep.reader,
            )
        rep.out.extend(lines)
        if lines or detail:
            from latris.operations.analysis_results import report_results

            shown = [r.run for r in report_results(model_types=model_types, root=rep.paths.root)
                     if not (rep.reader and r.stale)]
            recorded_about(rep, shown, "result", "What is recorded about these results")
        # A scenario's block sits where its results are; with none run yet, under its own heading. Its
        # reason is already said where the scenario is described, so only one that something has been
        # said about, or that a person has checked, gets a block.
        from latris.operations import provenance_view as pv
        from latris.operations.scenarios import saved

        scenarios = [s for held_by, s in saved(rep.paths) if rep.model_type in (None, held_by)]
        said_about = {b.target_id for b in pv.blocks(scenarios, "scenario", root=rep.paths.root) if b.entries}
        scenarios = [s for s in scenarios if s.id in said_about or s.checked is not None]
        at = len(rep.out)
        recorded_about(rep, scenarios, "scenario", "What is recorded about each scenario")
        if len(rep.out) > at and not lines:
            rep.out[at:at] = ["## Scenarios", ""]
        if detail:
            # The results only a modeller reads: the pack's parts place them in its appendix.
            rep.begin("results_detail")
            rep.out.extend(detail)


def section_testing(rep: ReportContext) -> None:
    """Model testing: always there when the pack has it, and it says so when nothing was tested."""
    if not rep.include("testing"):
        return
    from latris.exporters.testing import render_testing

    open_challenges = sum(1 for c in rep.challenges if c.stands)
    standing = sum(1 for s in rep.signoffs if s.stands)
    reviews = ("People's judgement of the model is recorded apart from its tests: "
               f"{open_challenges} open challenge{'s' if open_challenges != 1 else ''} and "
               f"{standing} sign-off{'s' if standing != 1 else ''}.")
    lines, tests = render_testing(
        rep.paths, model_type=rep.model_type,
        model_types=[rep.model_type] if rep.model_type else list(rep.foundation.selected_model_types),
        analysis_runs=rep.analysis_runs, outcomes=len(rep.predictions), reviews=reviews, reader=rep.reader,
        show_ids=rep.show_ids,
    )
    rep.out.extend(lines)
    recorded_about(rep, tests, "test", "What is recorded about each test")


def section_analyses(rep: ReportContext) -> None:
    if rep.include("analyses"):
        rep.out.append("## Analysis Runs")
        rep.out.append("")
        if not rep.analysis_runs:
            rep.out.append("_None._")
        else:
            rep.out.append("| Purpose | Algorithm | Run by | Date | Summary |")
            rep.out.append("|---------|-----------|--------|------|---------|")
            for r in rep.analysis_runs:
                rep.out.append(
                    f"| {r.purpose} | {md_escape(r.algorithm)} | "
                    f"{_actor_name(r.author)} | "
                    f"{id_timestamp(r.id).date().isoformat()} | "
                    f"{md_escape(r.output_summary)} |"
                )
        rep.out.append("")
        # A run the Results section shows has its block there; the others have theirs here.
        recorded_about(
            rep, [r for r in rep.analysis_runs if not r.result_kind], "result", "What is recorded about each run"
        )


def section_findings(rep: ReportContext) -> None:
    if rep.include("findings"):
        # Client/publication packs only show findings a person stands behind (checked, or signed off).
        rung = {f.id: rep.ladder.rung(f) for f in rep.all_findings}
        visible = list(rep.all_findings)
        if rep.pack == "client" or rep.pack == "publication":
            visible = [f for f in rep.all_findings if rung[f.id] != "proposed"]
        if rep.reader and not visible:
            return  # a reader pack carries no empty section (drafts wait for approval)

        rep.out.append("## Findings")
        rep.out.append("")
        waiting = sum(1 for f in rep.all_findings if f not in visible)
        if not visible and waiting:
            rep.out.append(
                f"_{waiting} draft finding{'s are' if waiting != 1 else ' is'} not shown here "
                f"until a person checks {'them' if waiting != 1 else 'it'}._"
            )
        elif not visible:
            rep.out.append("_No findings recorded._")
        else:
            from latris.operations import test_state

            failing = test_state.finding_notes(visible, rep.paths)
            for cat in FINDING_CATEGORIES:
                cat_findings = [f for f in visible if f.category == cat]
                if not cat_findings:
                    continue
                rep.out.append(f"### {cat.title()}")
                rep.out.append("")
                for f in cat_findings:
                    draft_marker = " _(proposed)_" if rung[f.id] == "proposed" else ""
                    date_str = id_timestamp(f.id).date().isoformat()
                    rep.out.append(
                        f"- **{md_escape(f.statement)}**{draft_marker}  "
                        f"_({f.model_type}, {RUNG_WORDS[rung[f.id]]}, {date_str})_"
                    )
                    if f.detail:
                        for line in f.detail.splitlines():
                            rep.out.append(f"  {md_escape(line)}")
                    for line in failing.get(f.id, []):
                        rep.out.append(f"  - **{md_escape(line)}**")
                rep.out.append("")
        rep.out.append("")
        recorded_about(rep, visible, "finding", "What is recorded about each finding")


def _unreviewed_links(rep: ReportContext) -> str:
    """One sentence counting the links an AI proposed that no person has reviewed, or "" when there are
    none. A reader's report says it once, where it says how sure the answer is; the appendix marks each
    link."""
    links = rep.substrate.edges
    waiting = sum(1 for e in links if e.origin == "ai-proposed" and rep.ladder.rung(e) == "proposed")
    if not waiting:
        return ""
    if len(links) == 1:
        return "The model's one link was proposed by an AI and has not been reviewed by a person."
    was = "was proposed by an AI and has" if waiting == 1 else "were proposed by an AI and have"
    return f"{waiting} of {len(links)} links {was} not been reviewed by a person."


def section_interpretation(rep: ReportContext) -> None:
    if rep.include("interpretation"):
        if rep.parted:
            from latris.exporters.packs import get_pack

            opening = get_pack(rep.pack).opening if rep.pack else ()
            chunks = render_reader_interpretation(
                rep.paths, model_type=rep.model_type, opening=opening,
                how_sure=_unreviewed_links(rep) if rep.detail_last else "",
            )
            for i, name in enumerate(("interpretation", "interpretation_analysis", "interpretation_confidence")):
                if i:
                    rep.begin(name)
                rep.out.extend(chunks.get(name, []))
            return
        reader = rep.pack in READER_PACKS
        lines = render_interpretation(rep.paths, model_type=rep.model_type, answer_first=reader)
        if reader and INTERPRETATION_REST in lines:
            # Reader packs: the answer stands alone as its own section, and
            # the rest of the interpretation follows the diagram.
            cut = lines.index(INTERPRETATION_REST)
            rep.out.extend(lines[:cut])
            rep.begin("interpretation_rest")
            rep.out.extend(lines[cut + 1 :])
        else:
            rep.out.extend(line for line in lines if line != INTERPRETATION_REST)
