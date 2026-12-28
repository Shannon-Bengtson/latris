"""Every report pack shows the sections it declares, and no others.

The packs (``exporters/packs.py``) name sections; the Markdown exporter (``exporters/report/``) writes
them. Nothing else ties the two together: a pack that names a section the exporter doesn't have, or a
section the exporter gains that no list names, renders without an error and without the section. These
tests hold them together, and hold the report to what the packs declare for a project with something in
every section (``latris.testing.build_full_report``).

What each section must show is written here (``SHOWS``), not read back from the exporter, so the report
isn't checked against itself. The app's other formats (hosted page, Word) are written from this Markdown
and held to it there, so what holds here holds for them.
"""

from __future__ import annotations

import pytest
from markdown_it import MarkdownIt

from latris.exporters import markdown, report
from latris.exporters.packs import ALL_SECTIONS, PACKS, PART_CHUNKS
from latris.exporters.report import structure
from latris.exporters.report.context import READER_PACKS
from latris.repo.layout import ProjectPaths
from latris.testing import FULL_REPORT_FINDINGS
from tests.exporters import full_report

# What a reader sees when a section is in the report: its heading, at whatever level the pack gives it.
# Two sections have none of their own: the foundation opens the report with the question, and a reader
# pack files the interpretation's prose under other headings.
SHOWS = {
    "foundation": "What drives urban air quality and its health effects?",
    "structure": "Model Structure",
    "history": "Model History",
    "diagram": "Diagram",
    "results": "Results",
    "testing": "Model testing",
    "predictions": "Tests against outcomes",
    "modelling_approach": "Modelling Approach",
    "methods": "Methods and foundations",
    "nodes": "Nodes",
    "edges": "Edges",
    "evidence": "Evidence",
    "assumptions": "Assumptions",
    "decisions": "Decisions",
    "signoffs": "Sign-offs",
    "sessions": "Sessions",
    "person_input": "What the person reviewed",
    "questions": "Open questions",
    "exclusions": "Exclusions",
    "challenges": "Challenges",
    "contested": "Contested links",
    "references": "References",
    "elicitations": "Elicitation Sessions",
    "datasets": "Datasets",
    "analyses": "Analysis Runs",
    "findings": "Findings",
    "interpretation": "says, in a sentence.",
    "milestones": "Milestones",
}
NO_HEADING = {"foundation", "interpretation"}  # found in the text instead


# One worker runs this file and test_report_structure.py, so the project they share is built once in a run.
pytestmark = pytest.mark.xdist_group(full_report.GROUP)


@pytest.fixture
def paths(built_once) -> ProjectPaths:
    return ProjectPaths(built_once(full_report.build))


def _has(text: str, section: str) -> bool:
    if section in NO_HEADING:
        return SHOWS[section] in text
    tokens = MarkdownIt("commonmark").parse(text)
    headings = {tokens[i + 1].content for i, t in enumerate(tokens) if t.type == "heading_open"}
    return SHOWS[section] in headings


# ── the declarations agree with each other ─────────────────────────────


def test_the_exporter_writes_exactly_the_sections_the_packs_can_name() -> None:
    written = [name for name, _ in report.SECTIONS]
    assert len(written) == len(set(written))
    assert set(written) == set(ALL_SECTIONS), "a section is in one of report.SECTIONS and packs.ALL_SECTIONS only"
    assert set(SHOWS) == set(ALL_SECTIONS), "say in SHOWS what the new section shows"


@pytest.mark.parametrize("name", sorted(PACKS))
def test_a_pack_names_only_sections_that_exist_and_places_each_one(name: str) -> None:
    pack = PACKS[name]
    assert pack.name == name
    assert len(pack.sections) == len(set(pack.sections))
    assert not set(pack.sections) - set(ALL_SECTIONS), "a section the exporter doesn't write is silently left out"
    placed = [chunk for _, chunks in structure.parts(pack) for chunk in chunks]
    assert len(placed) == len(set(placed)), "a section placed in two major sections is written twice"
    assert set(placed) == set(ALL_SECTIONS) | set(PART_CHUNKS), "the pack's own order lost or invented a chunk"
    assert [h for h, _ in structure.parts(pack)] == [h for h, _ in structure.parts()], "a pack moves no major section"
    for (_, own), (_, base) in zip(structure.parts(pack), structure.parts(), strict=True):
        assert set(own) == set(base), "a pack orders a major section's chunks; it never moves one to another"


# ── the report shows what the pack declares ────────────────────────────


def test_the_full_report_has_something_in_every_section(paths: ProjectPaths) -> None:
    """Each section, asked for alone, is written: otherwise the tests below pass on a section that is empty."""
    empty = [s for s in ALL_SECTIONS if not _has(markdown.render(paths, sections=[s], ai=False), s)]
    assert not empty, f"build_full_report records nothing for {empty}"
    assert all(_has(markdown.render(paths, ai=False), s) for s in ALL_SECTIONS)


def test_each_pack_shows_its_sections_and_no_others(paths: ProjectPaths) -> None:
    wrong = []
    for name, pack in PACKS.items():
        text = markdown.render(paths, pack=name, ai=False)
        for section in ALL_SECTIONS:
            if _has(text, section) != (section in pack.sections):
                wrong.append(f"{name}: {section} is {'missing' if section in pack.sections else 'shown'}")
    assert not wrong, wrong


def test_a_reader_pack_shows_the_findings_a_person_stands_behind(paths: ProjectPaths) -> None:
    """Packs for people outside the work leave out a finding nobody has checked; the others show them all."""
    for name, pack in PACKS.items():
        if "findings" not in pack.sections:
            continue
        text = markdown.render(paths, pack=name, ai=False)
        for statement, _, rung in FULL_REPORT_FINDINGS:
            reader_only_proposed = name in READER_PACKS and rung == "proposed"
            assert (statement in text) != reader_only_proposed, f"{name}: {statement!r} ({rung})"


def test_a_reader_pack_names_things_and_never_shows_an_id(paths: ProjectPaths) -> None:
    for name in PACKS:
        if name not in READER_PACKS:
            continue
        text = markdown.render(paths, pack=name, ai=False)
        assert "edge_" not in text and "entity_" not in text and "finding_" not in text, name
