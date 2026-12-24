"""The client report opens with what the person deciding needs: the answer, how sure, what would change
it, and what to do, in that order, ahead of everything else under Summary (``packs.DECISION_OPENING``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.exporters import markdown as md_exporter
from latris.exporters.packs import DECISION_OPENING, PACKS
from latris.operations import edges as edge_ops
from latris.operations import nodes as node_ops
from latris.operations.init import init_project
from latris.operations.interpret import save_interpretation
from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY
from latris.operations.project import update_selected_models
from latris.repo.layout import ProjectPaths
from latris.schema.interpretation import InterpretationStore, InterpretSection

HEADINGS = ["The answer", "How sure we are", "What would change it", "What to do"]
PROSE = {
    "answer_to_question": "Volunteers leave because of workload.",
    "confidence_assessment": "Moderately sure: one source, no data.",
    "sensitivity": "A second source against the workload link would change it.",
    "implications": "Cap the weekly hours.",
    "key_findings": "Burnout feeds back on workload.",
    "assumptions_limitations": "Volunteers are assumed unpaid.",
}


def _build_project(base: Path) -> Path:
    root = base / "vol"
    init_project(root, statement="Why do volunteers leave?")
    update_selected_models(["cld"], root=root)
    a, _ = node_ops.add_node("Workload", kind="variable", root=root)
    b, _ = node_ops.add_node("Burnout", kind="state", root=root)
    edge_ops.add_edge(a.id, b.id, kind="causal", root=root)
    return root


@pytest.fixture
def project(built_once) -> Path:
    return built_once(_build_project)


def _write(project: Path, *kinds: str, claims_only: tuple[str, ...] = (), models: tuple[str, ...] = ("cld",)) -> None:
    sections = [
        InterpretSection(id=f"s{i}{m}", section_type=kind, model_type=m, prose=PROSE[kind] if len(models) == 1
                         else f"{PROSE[kind]} ({m})", generation_state="edited")
        for i, kind in enumerate(kinds) for m in models
    ]
    sections += [
        InterpretSection(id=f"c{i}", section_type=kind, model_type="cld", claims=[f"Claim about {kind}"],
                         generation_state="claims_only")
        for i, kind in enumerate(claims_only)
    ]
    save_interpretation(InterpretationStore(sections=sections), root=project)


def _client(project: Path) -> str:
    return md_exporter.render(ProjectPaths(project), pack="client", ai=False)


def _part(out: str, heading: str) -> str:
    return out.split(f"\n## {heading}\n", 1)[1].split("\n## ", 1)[0]


def _headings(text: str, level: int) -> list[str]:
    mark = "#" * level + " "
    return [line[len(mark):] for line in text.splitlines() if line.startswith(mark)]


def test_the_opening_is_the_four_interpretation_sections_the_task_names() -> None:
    assert [(kind, heading) for kind, heading, _ in DECISION_OPENING] == [
        ("answer_to_question", "The answer"),
        ("confidence_assessment", "How sure we are"),
        ("sensitivity", "What would change it"),
        ("implications", "What to do"),
    ]
    assert all(kind in INTERPRET_SECTION_REGISTRY for kind, _, _ in DECISION_OPENING)
    assert PACKS["client"].opening == DECISION_OPENING
    # Every unwritten line is its own plain sentence.
    notes = [note for _, _, note in DECISION_OPENING]
    assert len(set(notes)) == 4 and all(note.endswith("has been written for this model yet.") or
                                        note.endswith("has not been written for this model yet.") for note in notes)


def test_client_report_opens_with_the_answer_how_sure_what_would_change_it_and_what_to_do(project: Path) -> None:
    # Stored in another order than the one they are read in.
    _write(project, "key_findings", "implications", "sensitivity", "assumptions_limitations",
           "confidence_assessment", "answer_to_question")
    summary = _part(_client(project), "Summary")
    sections = _headings(summary, 3)
    # The four come first under Summary, in reading order, ahead of the model's size and the findings.
    assert sections[:4] == HEADINGS
    assert "Model Structure" in sections[4:]
    for kind, heading in zip(("answer_to_question", "confidence_assessment", "sensitivity", "implications"),
                             HEADINGS, strict=True):
        body = summary.split(f"### {heading}\n", 1)[1].split("\n### ", 1)[0]
        assert PROSE[kind] in body
        assert "has been written for this model yet" not in body
        assert "has not been written for this model yet" not in body
    # Nothing comes between the Summary heading and the answer.
    assert summary.lstrip().startswith("### The answer")
    # One note on who wrote the interpretation, after the opening.
    assert summary.count("_The interpretation in this report was written or edited by a person.") == 1
    assert summary.index("### What to do") < summary.index("_The interpretation in this report")
    assert summary.index("_The interpretation in this report") < summary.index("### Model Structure")


def test_none_of_the_four_is_printed_a_second_time(project: Path) -> None:
    _write(project, "answer_to_question", "confidence_assessment", "sensitivity", "implications", "key_findings",
           "assumptions_limitations")
    out = _client(project)
    for kind in ("answer_to_question", "confidence_assessment", "sensitivity", "implications"):
        assert out.count(PROSE[kind]) == 1
    for heading in HEADINGS:
        assert out.count(f"### {heading}\n") == 1
    # Not under their own names further down either; the sections outside the opening stay where they were.
    for kind, _, _ in DECISION_OPENING:
        assert INTERPRET_SECTION_REGISTRY[kind].display_name not in out
    assert "### Key Findings" in _part(out, "What the analysis shows")
    assert "### Assumptions & Limitations" in _part(out, "How confident we are")
    assert PROSE["key_findings"] not in _part(out, "Summary")


@pytest.mark.parametrize("missing", ["answer_to_question", "confidence_assessment", "sensitivity", "implications"])
def test_an_unwritten_part_keeps_its_heading_and_says_so_in_one_line(project: Path, missing: str) -> None:
    kinds = [kind for kind, _, _ in DECISION_OPENING if kind != missing]
    # The missing one has claims but no prose: claims are not shown in place of what nobody wrote.
    _write(project, *kinds, claims_only=(missing,))
    out = _client(project)
    summary = _part(out, "Summary")
    assert _headings(summary, 3)[:4] == HEADINGS
    heading, note = next((heading, note) for kind, heading, note in DECISION_OPENING if kind == missing)
    body = summary.split(f"### {heading}\n", 1)[1].split("\n### ", 1)[0]
    # (The last part is followed by the report's one line on who wrote the interpretation.)
    lines = [line for line in body.splitlines() if line.strip() and "The interpretation in this report" not in line]
    assert lines == [f"_{note}_"]
    assert f"Claim about {missing}" not in out
    for kind in kinds:
        assert out.count(PROSE[kind]) == 1
    assert sum(out.count(n) for _, _, n in DECISION_OPENING) == 1


def test_a_part_with_no_section_at_all_says_so_too(project: Path) -> None:
    _write(project, "answer_to_question")
    summary = _part(_client(project), "Summary")
    assert _headings(summary, 3)[:4] == HEADINGS
    assert PROSE["answer_to_question"] in summary
    assert "_No recommendation has been written for this model yet._" in summary
    assert sum(summary.count(n) for _, _, n in DECISION_OPENING) == 3


def test_a_part_written_for_several_model_types_is_one_part_with_a_paragraph_each(project: Path) -> None:
    _write(project, "answer_to_question", "implications", models=("cld", "dag"))
    out = _client(project)
    assert out.count("### The answer\n") == 1 and out.count("### What to do\n") == 1
    answer = out.split("### The answer\n", 1)[1].split("\n### ", 1)[0]
    assert "**Causal Loop Diagram**" in answer and "**Directed Acyclic Graph**" in answer
    assert "(cld)" in answer and "(dag)" in answer


def test_with_nothing_written_the_report_says_so_once_and_shows_no_empty_opening(project: Path) -> None:
    _write(project, claims_only=("answer_to_question", "implications"))
    out = _client(project)
    assert out.count("_The interpretation hasn't been written up yet._") == 1
    assert not set(HEADINGS) & set(_headings(out, 3))
    assert "Claim about" not in out


def test_the_other_packs_keep_their_interpretation_as_it_was(project: Path) -> None:
    _write(project, "answer_to_question", "confidence_assessment", "sensitivity", "implications")
    publication = md_exporter.render(ProjectPaths(project), pack="publication", ai=False)
    assert not set(HEADINGS) & set(_headings(publication, 3))
    assert "### Answer to Modelling Question" in _part(publication, "Summary")
    assert "### Confidence Assessment" in _part(publication, "How confident we are")
    analysis = _part(publication, "What the analysis shows")
    assert "### Sensitivity & Robustness" in analysis and "### Implications & Interventions" in analysis
    for pack in ("review", "audit"):
        out = md_exporter.render(ProjectPaths(project), pack=pack, ai=False)
        assert "The answer" not in _headings(out, 2) + _headings(out, 3)
        assert "### Answer to Modelling Question" in out
    assert all(not config.opening for name, config in PACKS.items() if name != "client")


def test_a_client_report_of_chosen_sections_keeps_its_opening(project: Path) -> None:
    """Sections chosen from the client pack are written as the pack writes them (#480): the opening under
    its own headings, and a section left out gone with its heading, not marked as unwritten."""
    _write(project, "answer_to_question")
    out = md_exporter.render(ProjectPaths(project), pack="client", sections=["interpretation"], ai=False)
    assert _headings(out, 2) == ["Summary"]
    assert _headings(out, 3)[:4] == ["The answer", "How sure we are", "What would change it", "What to do"]
    assert "Answer to Modelling Question" not in out
    out = md_exporter.render(ProjectPaths(project), pack="client", sections=["answer_to_question"], ai=False)
    assert _headings(out, 3) == ["The answer"]
