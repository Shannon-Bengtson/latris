"""The sections about the model itself: its question, structure, history, diagrams, factors, links and milestones."""

from __future__ import annotations

from latris.exporters._format import actor_name as _actor_name
from latris.exporters.report.context import (
    MECHANISM_EDGE_KINDS,
    POLICY_EDGE_KINDS,
    ReportContext,
    app_url,
    md_escape,
    md_table,
    recorded_about,
    stamp,
)
from latris.exporters.report.diagrams import diagram_blocks
from latris.repo import git as git_repo
from latris.repo.layout import ProjectPaths
from latris.schema.maturity import RUNG_WORDS


def section_foundation(rep: ReportContext) -> None:
    # ---------- Header + Narrative Preamble ----------
    if rep.include("foundation"):
        rep.out.append(f"# {rep.narrative.title}")
        rep.out.append("")
        rep.out.append(rep.narrative.purpose)
        # The context the model was built in: who it's for, the situation
        # behind the question, and what's in scope.
        if rep.foundation.audience.strip():
            rep.out.append("")
            rep.out.append(f"**Prepared for:** {rep.foundation.audience.strip()}")
        if rep.foundation.background.strip():
            rep.out.append("")
            rep.out.append(f"**Background.** {rep.foundation.background.strip()}")
        if rep.narrative.boundary:
            rep.out.append("")
            rep.out.append(rep.narrative.boundary)
        rep.out.append("")
        try:
            head_ts = git_repo.commit_timestamp(
                git_repo.head_sha(rep.paths.root),
                rep.paths.root,
            )
            rep.out.append(f"_Last updated {stamp(head_ts)}_")
        except git_repo.GitError:
            pass
        rep.out.append("")
        _decision_thresholds(rep)
        # Pre-modelling intuition (foundation.predictions) — surfaced near
        # the top so readers can compare the person's own expectation with
        # the model's answer (a parted pack places it beside the answer).
        if rep.parted:
            rep.begin("intuition")
        if rep.foundation.predictions.strip():
            rep.out.append("## Pre-modelling intuition")
            rep.out.append("")
            rep.out.append(
                "_What the person who asked for this model expected the answer to be, in their own "
                "words. Compare it with the answer in this report._"
            )
            rep.out.append("")
            rep.out.append(rep.foundation.predictions.strip())
            rep.out.append("")


NO_THRESHOLD_SUPPORT = "No source or reasoning is recorded for this threshold."


def _decision_thresholds(rep: ReportContext) -> None:
    """The numbers the decision turns on, each in a sentence with what the person says it is and what it
    rests on. A pack for a reader names its sources, assumptions, decisions and open questions; the record
    lists every entry about it, in the words ``latris provenance`` uses. A threshold with nothing about it
    says so."""
    thresholds = list(rep.foundation.decision_thresholds)
    if not thresholds:
        return
    from latris.operations import provenance_view as pv
    from latris.operations.thresholds import words

    labels = {e.id: e.label for e in rep.substrate.entities}
    rep.out += ["## What the decision turns on", ""]
    blocks = pv.blocks(thresholds, "threshold", root=rep.paths.root)
    for t, block in zip(thresholds, blocks, strict=True):
        said = f"- **{md_escape(words(t, labels.get(t.factor_id)))}.**"
        if t.description.strip():
            said += f" {md_escape(t.description.strip())}"
        rep.out.append(said)
        standing = {kind: [v for v in block.entries.get(kind, []) if v.stands]
                    for kind in ("evidence", "assumption", "decision", "question")}
        if not any(standing[kind] for kind in ("evidence", "assumption", "decision")):
            rep.out.append(f"  - {NO_THRESHOLD_SUPPORT}")
        if rep.reader:
            for kind, heading in (("evidence", "Sources"), ("assumption", "Assumptions"),
                                  ("decision", "Decisions"), ("question", "Open questions")):
                if standing[kind]:
                    rep.out.append(f"  - {heading}: " + "; ".join(
                        md_escape(pv.entry_words(v, tracking=False)) for v in standing[kind]))
    rep.out.append("")
    if not rep.reader:
        recorded_about(rep, thresholds, "threshold", "What is recorded about each decision threshold")


def section_structure(rep: ReportContext) -> None:
    # Model structure (AI prose or mechanical fallback)
    if rep.include("structure") and rep.narrative.structure_description:
        rep.out.append("## Model Structure\n")
        rep.out.append(rep.narrative.structure_description)
        rep.out.append("")


def section_history(rep: ReportContext) -> None:
    # Model history — the change log (AI prose or mechanical fallback)
    if rep.include("history") and rep.narrative.history_summary:
        rep.out.append("## Model History\n")
        rep.out.append(rep.narrative.history_summary)
        rep.out.append("")


def section_diagram(rep: ReportContext) -> None:
    # ---------- Diagram (Mermaid sketch) ----------
    if rep.include("diagram"):

        def _emit_legend(legend: list[str]) -> None:
            rep.out.append("Feedback loops:")
            rep.out.append("")
            rep.out.extend(f"- {line}" for line in legend)
            rep.out.append("")

        def _emit_diagram(source: str, legend: list[str]) -> None:
            rep.out.append("```mermaid")
            rep.out.append(source.rstrip("\n"))
            rep.out.append("```")
            rep.out.append("")
            if legend:
                _emit_legend(legend)

        blocks = diagram_blocks(rep.paths, rep.model_type)
        if blocks:
            rep.out.append("## Diagram")
            rep.out.append("")
            for block in blocks:
                if block.heading:
                    rep.out.append(f"### {block.heading}")
                    rep.out.append("")
                _emit_diagram(block.source, block.plain_legend if rep.detail_last else block.legend)
        drew = bool(blocks)
        if drew:
            link = app_url(rep.paths, rep.model_type) if rep.app_link and not rep.report_url else None
            if link:
                rep.out.append(
                    f"**[Open the interactive report]({link})** — the full figure, result charts and "
                    "interpretation in the Latris app. This link is the shareable report; the model travels "
                    "inside it."
                )
                rep.out.append("")
        if rep.detail_last:
            # How many routes each loop takes is a modeller's count: the pack's parts place it in its appendix.
            rep.begin("diagram_detail")
            counted = [b for b in blocks if b.legend != b.plain_legend]
            if counted:
                rep.out += ["## Feedback loops and their routes", ""]
            for block in counted:
                if block.heading:
                    rep.out += [f"### {block.heading}", ""]
                rep.out += [*(f"- {line}" for line in block.legend), ""]


def section_modelling_approach(rep: ReportContext) -> None:
    if rep.include("modelling_approach"):
        rep.out.extend(_render_modelling_approach(rep.paths))


def section_methods(rep: ReportContext) -> None:
    # Methods and foundations — generated from the foundations registry so the
    # methods cited here match what the scoped Results section actually shows.
    if rep.include("methods"):
        from latris.operations.foundations import render_methods_section

        rep.out.extend(render_methods_section(rep.paths, model_type=rep.model_type))


def section_nodes(rep: ReportContext) -> None:
    # ---------- Nodes ----------
    if rep.include("nodes"):
        rep.out.append("## Nodes")
        rep.out.append("")
        if not rep.substrate.entities:
            rep.out.append("_No nodes yet._")
        else:
            rows = []
            for n in rep.substrate.entities:
                desc = rep.descriptions.get((n.id, "description"))
                rows.append(
                    ([f"`{n.id}`"] if rep.show_ids else [])
                    + [n.kind, md_escape(n.label), md_escape(desc.value) if desc else ""]
                )
            rep.out.extend(md_table((["ID"] if rep.show_ids else []) + ["Kind", "Label", "Description"], rows))
        rep.out.append("")
        recorded_about(rep, rep.substrate.entities, "factor", "What is recorded about each factor")


def section_edges(rep: ReportContext) -> None:
    # ---------- Edges ----------
    if rep.include("edges"):
        rep.out.append("## Edges")
        rep.out.append("")
        if not rep.substrate.edges:
            rep.out.append("_No edges yet._")
        else:
            # Split by edge kind so policy / governance / definitional edges
            # don't visually inflate the mechanisms. See
            # schema/substrate.py:27-34 — these kinds look like causal
            # arrows in prose but represent policy or identity links and
            # are excluded from loop / centrality analysis.
            mechanism_edges = [e for e in rep.substrate.edges if e.kind in MECHANISM_EDGE_KINDS]
            policy_edges = [e for e in rep.substrate.edges if e.kind in POLICY_EDGE_KINDS]
            other_edges = [
                e for e in rep.substrate.edges
                if e.kind not in MECHANISM_EDGE_KINDS and e.kind not in POLICY_EDGE_KINDS
            ]

            def _emit_edge_table(edges_list) -> None:
                rows = []
                for e in edges_list:
                    src = rep.labels.get(e.from_id, e.from_id)
                    dst = rep.labels.get(e.to_id, e.to_id)
                    pol = rep.polarity.get((e.id, "polarity"))
                    why = getattr(pol, "rationale", None) if pol else None
                    conf = rep.confidence.get((e.id, "confidence"))
                    desc = rep.descriptions.get((e.id, "description"))
                    # Agents often set both to the same causal story; say it once.
                    desc_txt = desc.value if desc and desc.value.strip() != (why or "").strip() else ""
                    rows.append(
                        ([f"`{e.id}`"] if rep.show_ids else [])
                        + [
                            e.kind,
                            f"{md_escape(src)} → {md_escape(dst)}",
                            pol.value if pol else "",
                            md_escape(why) if why else "",
                            conf.value if conf else "",
                            md_escape(desc_txt),
                        ]
                    )
                headers = ["Kind", "From → To", "Polarity", "Why", "Confidence", "Description"]
                rep.out.extend(md_table((["ID"] if rep.show_ids else []) + headers, rows))

            if mechanism_edges:
                rep.out.append("### Mechanisms")
                rep.out.append("")
                _emit_edge_table(mechanism_edges)
                rep.out.append("")
            if policy_edges:
                rep.out.append("### Policy regime")
                rep.out.append("")
                if not rep.reader:
                    rep.out.append(
                    "_Decision-rule, governance, and definitional edges. "
                    "These describe how decision-makers respond to outcomes or "
                    "how variables are identity-related; they are "
                    "**excluded from loop and centrality analysis** "
                    "because they are not feedback-bearing mechanisms._"
                    )
                    rep.out.append("")
                _emit_edge_table(policy_edges)
                rep.out.append("")
            if other_edges:
                rep.out.append("### Other")
                rep.out.append("")
                _emit_edge_table(other_edges)
                rep.out.append("")
            recorded_about(rep, rep.substrate.edges, "link", "What is recorded about each link")


def section_milestones(rep: ReportContext) -> None:
    if rep.include("milestones"):
        rep.out.append("## Milestones")
        rep.out.append("")
        if not rep.milestones:
            rep.out.append("_None._")
        else:
            milestone_dates = git_repo.commit_timestamp_many(
                [m.commit_sha for m in rep.milestones], rep.paths.root
            )
            for m in rep.milestones:
                notes = f" — _{m.notes}_" if m.notes else ""
                date = milestone_dates.get(m.commit_sha)
                date_str = date.date().isoformat() if date else "—"
                rep.out.append(
                    f"- **{md_escape(m.name)}** ({RUNG_WORDS[rep.ladder.rung(m)]}) — "
                    f"by {_actor_name(m.author)}, "
                    f"{date_str}{notes}"
                )
        rep.out.append("")
        recorded_about(rep, list(rep.milestones), "milestone", "What is recorded about each milestone")


def _render_modelling_approach(paths: ProjectPaths) -> list[str]:
    """Render the 'Modelling Approach' section from the decisions that chose each model type: why
    each selected formalism was chosen. Empty list if no choices recorded."""
    from latris.operations.project import current_model_choices
    from latris.schema.model_types import get_model_type

    choices = current_model_choices(root=paths.root)
    if not choices:
        return []

    out: list[str] = ["## Modelling Approach", ""]
    if len(choices) > 1:
        out.append(
            "This question was modelled with more than one formalism to triangulate "
            "the answer; each choice is justified below."
        )
        out.append("")
    for mt_id, choice in choices.items():
        try:
            name = get_model_type(mt_id).display_name
        except ValueError:
            name = mt_id.upper()
        out.append(f"### {md_escape(name)}")
        out.append("")
        if choice.rationale.strip():
            out.append(md_escape(choice.rationale.strip()))
        else:
            out.append("_No rationale recorded for this choice._")
        out.append("")
    return out
