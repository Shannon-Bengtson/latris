"""Markdown report exporter — a scannable draft a colleague can comment on.

Pulls from every YAML in the project and renders one long Markdown document
organised by concern: model (nodes/edges), evidence, provenance, challenges,
references. Hand-intended as the starting point for a written deliverable.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from latris.exporters._format import BADGE_TEXT as _BADGE_TEXT
from latris.exporters._format import BADGE_URL as _BADGE_URL
from latris.exporters._scope import view_member_ids
from latris.exporters.report.context import (
    READER_PACKS,
    ReportContext,
    demote,
    links_in_words,
    load_attr_lookup,
    names_of_targets,
)
from latris.exporters.report.sections.evidence import (
    section_contested,
    section_datasets,
    section_evidence,
    section_references,
)
from latris.exporters.report.sections.model import (
    section_diagram,
    section_edges,
    section_foundation,
    section_history,
    section_methods,
    section_milestones,
    section_modelling_approach,
    section_nodes,
    section_structure,
)
from latris.exporters.report.sections.provenance import (
    section_assumptions,
    section_challenges,
    section_decisions,
    section_exclusions,
    section_person_input,
    section_predictions,
    section_questions,
    section_sessions,
    section_signoffs,
)
from latris.exporters.report.sections.results import (
    section_analyses,
    section_findings,
    section_interpretation,
    section_results,
    section_testing,
)
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import iter_jsonl, load_model, load_model_or_default
from latris.schema import (
    AnalysisRun,
    AssumptionLog,
    ChallengeLog,
    DatasetLibrary,
    DecisionLog,
    EvidenceLog,
    ExclusionLog,
    MilestoneLog,
    PredictionLog,
    ProjectFoundation,
    QuestionLog,
    ReferenceLibrary,
    SignoffLog,
    Substrate,
)


def render(
    paths: ProjectPaths,
    *,
    pack: str | None = None,
    sections: list[str] | None = None,
    model_type: str | None = None,
    report_url: str | None = None,
    ai: bool = True,
    app_link: bool = False,
    chart_markers: bool = False,
) -> str:
    """Render the project as Markdown, optionally filtered by pack or sections.

    A report is laid out under the major sections of ``structure.py``, whatever it holds. ``pack`` says how
    it is written (for whom: the wording, the IDs, what opens it) and, alone, what it holds. ``sections``
    says what it holds: the pack's manner with those sections, or the technical form with no pack. Their
    order changes nothing, and a name that is no section is refused. With neither, every section is written
    in turn with no major sections, as it always was.

    When ``model_type`` is given the report is scoped to that formalism: the
    substrate is filtered to the view's members and findings/interpretation are
    filtered to that model type. ``model_type=None`` renders the whole model
    map. ``report_url`` adds a link to the hosted
    copy of this report in the footer. ``ai=False`` writes the narrative
    preamble without attempting an AI call. ``chart_markers=True`` puts a
    fenced ``latris-chart`` block before each result for the app to draw.
    """
    from latris.exporters.packs import get_pack
    from latris.exporters.report import structure
    from latris.operations.maturity import Ladder

    config = get_pack(pack) if pack else None
    included = interpretation_only = None
    named = sections or (config.sections if config else None)
    if named:
        included, interpretation_only = structure.to_write(structure.resolve(named))
    foundation = load_model(ProjectFoundation, paths.project_yaml)
    substrate = load_model(Substrate, paths.conceptual_yaml)
    members = view_member_ids(paths, model_type)
    if members is not None:
        substrate.entities = [e for e in substrate.entities if e.id in members]
        substrate.edges = [e for e in substrate.edges if e.id in members]
    descriptions, confidence, polarity = load_attr_lookup(paths)
    evidence = load_model(EvidenceLog, paths.evidence_yaml)
    references = load_model(ReferenceLibrary, paths.references_yaml).entries
    assumptions = load_model(AssumptionLog, paths.assumptions_yaml).entries
    decisions = load_model(DecisionLog, paths.decisions_yaml).entries
    signoffs = load_model(SignoffLog, paths.signoffs_yaml).entries
    from latris.operations import sessions as session_record

    sessions = session_record.load(paths).entries
    session_answers: dict[str, int] = {}
    for said in session_record.contributions(paths):
        if said.stands:
            session_answers[said.session_id] = session_answers.get(said.session_id, 0) + 1
    questions = load_model(QuestionLog, paths.questions_yaml).entries
    exclusions = load_model(ExclusionLog, paths.exclusions_yaml).entries
    predictions = load_model(PredictionLog, paths.predictions_yaml).entries
    challenges = load_model(ChallengeLog, paths.challenges_yaml).entries
    datasets = load_model(DatasetLibrary, paths.data_datasets_yaml).entries
    from latris.schema.findings import Finding

    analysis_runs = list(iter_jsonl(AnalysisRun, paths.analysis_runs_jsonl))
    all_findings = list(iter_jsonl(Finding, paths.findings_jsonl))
    if model_type is not None:
        all_findings = [f for f in all_findings if f.model_type == model_type]
    milestones = (
        load_model_or_default(MilestoneLog, paths.milestones_yaml)
    ).entries

    labels = {n.id: n.label for n in substrate.entities}
    # Edges read as "A → B" wherever they're named (evidence, challenges).
    for e in substrate.edges:
        labels.setdefault(e.id, f"{labels.get(e.from_id, e.from_id)} → {labels.get(e.to_id, e.to_id)}")

    out: list[str] = []
    # Packs written for people outside the modelling work hide internal IDs;
    # the rest keep them so a reader can act on a row with the CLI.
    show_ids = pack not in READER_PACKS

    def _include(section: str) -> bool:
        return included is None or section in included

    # Each section's lines start at a marker; the report is regrouped under
    # its major sections at the end (the answer first, the record last).
    starts: list[tuple[str, int]] = []

    def _begin(section: str) -> None:
        starts.append((section, len(out)))

    narrative = None
    if _include("foundation") or _include("structure") or _include("history"):
        from latris.exporters.narrative import build_narrative

        narrative = build_narrative(paths, model_type=model_type, ai=ai)

    parted = included is not None
    rep = ReportContext(
        out=out, include=_include, begin=_begin,
        all_findings=all_findings,
        analysis_runs=analysis_runs,
        app_link=app_link,
        assumptions=assumptions,
        challenges=challenges,
        chart_markers=chart_markers,
        confidence=confidence,
        datasets=datasets,
        decisions=decisions,
        descriptions=descriptions,
        evidence=evidence,
        exclusions=exclusions,
        foundation=foundation,
        labels=labels,
        target_names=names_of_targets(paths, labels),
        milestones=milestones,
        model_type=model_type,
        narrative=narrative,
        pack=pack,
        paths=paths,
        polarity=polarity,
        predictions=predictions,
        questions=questions,
        references=references,
        report_url=report_url,
        sessions=sessions,
        session_answers=session_answers,
        show_ids=show_ids,
        signoffs=signoffs,
        ladder=Ladder(paths),
        substrate=substrate,
        reader=pack in READER_PACKS,
        parted=parted,
        interpretation_only=interpretation_only,
        detail_last=bool(config and config.modeller_detail_last),
        results_form=config.results_form if config else "technical",
    )
    for name, section in SECTIONS:
        _begin(name)
        section(rep)
    if rep.results_form != "technical":
        _define_scale(rep, starts, config)

    if rep.parted:
        out = _in_parts(out, starts, structure.parts(config))
    if rep.detail_last:
        out = links_in_words(out, [(rep.labels.get(e.from_id, e.from_id), rep.labels.get(e.to_id, e.to_id))
                                   for e in substrate.edges], tuple(n.label for n in substrate.entities))

    # ---------- Footer badge ----------
    out.append("---")
    out.append("")
    if report_url:
        out.append(f"View this report online: {report_url}")
        out.append("")
    out.append(f"*{_BADGE_TEXT} — {_BADGE_URL}*")
    out.append("")

    return "\n".join(out)


def _define_scale(rep: ReportContext, starts: list[tuple[str, int]], config) -> None:
    """The project's scale of probability words, defined as a section of its own (``SCALE_CHUNK``), when the
    report's text outside its appendix uses one of the scale's words; nothing otherwise, nor on a scale with no
    words (``counts``)."""
    from latris.exporters.packs import APPENDIX, SCALE_CHUNK
    from latris.exporters.report import structure
    from latris.exporters.report.scale import scale_lines, uses_a_word
    from latris.operations import reader

    scale = reader.scale(reader.for_project(rep.paths.root))
    if not scale.bands:
        return
    appendix = {name for heading, names in structure.parts(config) if heading == APPENDIX
                for name in names}
    bounds = [*(i for _, i in starts[1:]), len(rep.out)]
    head = rep.out[: starts[0][1]] if starts else []
    outside = head + [line for (name, start), end in zip(starts, bounds, strict=True) if name not in appendix
                      for line in rep.out[start:end]]
    if uses_a_word(outside, scale):
        rep.begin(SCALE_CHUNK)
        rep.out.extend(scale_lines(scale))


SECTIONS: tuple[tuple[str, Callable[[ReportContext], None]], ...] = (
    ("foundation", section_foundation),
    ("structure", section_structure),
    ("history", section_history),
    ("diagram", section_diagram),
    ("results", section_results),
    ("testing", section_testing),
    ("predictions", section_predictions),
    ("modelling_approach", section_modelling_approach),
    ("methods", section_methods),
    ("nodes", section_nodes),
    ("edges", section_edges),
    ("contested", section_contested),
    ("evidence", section_evidence),
    ("assumptions", section_assumptions),
    ("decisions", section_decisions),
    ("signoffs", section_signoffs),
    ("sessions", section_sessions),
    ("person_input", section_person_input),
    ("questions", section_questions),
    ("exclusions", section_exclusions),
    ("challenges", section_challenges),
    ("references", section_references),
    ("datasets", section_datasets),
    ("analyses", section_analyses),
    ("findings", section_findings),
    ("interpretation", section_interpretation),
    ("milestones", section_milestones),
)


def _in_parts(
    out: list[str], starts: list[tuple[str, int]], parts: tuple[tuple[str | None, tuple[str, ...]], ...]
) -> list[str]:
    """Regroup rendered sections under the major sections (``structure.parts``): a ``##`` for each, every
    section a level below.

    A major section with nothing in it gets no heading; the untitled opening (``None``) keeps its levels.
    """
    bounds = [*(i for _, i in starts[1:]), len(out)]
    chunks = {key: out[start:end] for (key, start), end in zip(starts, bounds, strict=True)}
    result = out[: starts[0][1]] if starts else list(out)
    placed: set[str] = set()
    for heading, names in parts:
        placed.update(names)
        lines = [line for name in names for line in chunks.get(name, [])]
        if heading is None:
            result += lines
        elif any(line.strip() for line in lines):
            result += [f"## {heading}", "", *demote(lines)]
    # Anything the structure doesn't place still reaches the report, at the end.
    for name, _ in starts:
        if name not in placed:
            result += demote(chunks[name])
    return result


def write(
    paths: ProjectPaths,
    target: Path,
    *,
    pack: str | None = None,
    model_type: str | None = None,
    report_url: str | None = None,
    ai: bool = True,
    app_link: bool = False,
) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    text = render(paths, pack=pack, model_type=model_type, report_url=report_url, ai=ai, app_link=app_link)
    target.write_text(text, encoding="utf-8", newline="")
    return target
