"""The report's one structure (#480): every section has exactly one place, every layout follows it, and
what a caller chooses is checked against it.

A new section fails here until ``exporters/report/structure.py`` places it; a new interpretation section
until ``INTERPRETATION_CHUNK`` does.
"""

from __future__ import annotations

import pytest

from latris.exporters import markdown, report
from latris.exporters.packs import ALL_SECTIONS, ANALYSIS, APPENDIX, CONFIDENCE, PACKS, PART_CHUNKS, SUMMARY, THE_MODEL
from latris.exporters.report import structure
from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY
from latris.repo.layout import ProjectPaths
from tests.exporters import full_report

MAJORS = [SUMMARY, THE_MODEL, ANALYSIS, CONFIDENCE, APPENDIX]


# One worker runs this file and test_pack_coverage.py, so the project they share is built once in a run.
pytestmark = pytest.mark.xdist_group(full_report.GROUP)


@pytest.fixture
def paths(built_once) -> ProjectPaths:
    return ProjectPaths(built_once(full_report.build))


def _headings(text: str, level: int) -> list[str]:
    mark = "#" * level + " "
    return [line[len(mark):] for line in text.splitlines() if line.startswith(mark)]


# ── every section has exactly one place ────────────────────────────────


def test_every_section_the_exporter_writes_is_placed_exactly_once() -> None:
    own = {name for name, _ in report.SECTIONS} - {structure.INTERPRETATION}
    assert set(structure.SECTION_INFO) == own, "a section without a label and a line on what it holds"
    chunks = [c for major in structure.MAJOR_SECTIONS for c in major.chunks]
    assert len(chunks) == len(set(chunks)), "a chunk placed under two major sections is written twice"
    assert set(chunks) == set(ALL_SECTIONS) | set(PART_CHUNKS), "a section or chunk with no major section"
    assert set(structure.CHUNK_OF) == set(PART_CHUNKS) - {c for c in PART_CHUNKS if c.startswith("interpretation")}
    assert set(structure.CHUNK_OF.values()) <= own


def test_every_interpretation_section_is_placed_exactly_once() -> None:
    assert set(structure.INTERPRETATION_CHUNK) == set(INTERPRET_SECTION_REGISTRY), "place the new section"
    assert set(structure.INTERPRETATION_CHUNK.values()) == {
        "interpretation", "interpretation_analysis", "interpretation_confidence"}
    assert set(structure.FORMER_NAMES.values()) == set(INTERPRET_SECTION_REGISTRY)


@pytest.mark.parametrize("pack", [None, *sorted(PACKS)])
def test_the_listing_holds_every_section_once_whatever_the_pack(pack: str | None) -> None:
    listed = [s.id for major in structure.listing(pack=pack) for s in major.sections]
    assert len(listed) == len(set(listed))
    assert set(listed) == set(structure.SECTION_INFO) | set(INTERPRET_SECTION_REGISTRY)
    majors = structure.listing(pack=pack)
    assert [m.heading for m in majors] == [None, *MAJORS]
    assert all(s.label and s.description for m in majors for s in m.sections)


def test_the_listing_says_which_packs_hold_a_section_and_what_it_was_called() -> None:
    by_id = {s.id: s for major in structure.listing() for s in major.sections}
    assert by_id["signoffs"].packs == ("audit",)
    assert by_id["foundation"].packs == tuple(PACKS)
    assert by_id["answer_to_question"].packs == ("client", "audit", "review", "publication")
    assert by_id["answer_to_question"].former_ids == ("interp_answer",) and by_id["nodes"].former_ids == ()
    for name, pack in PACKS.items():
        assert {s for s, info in by_id.items() if name in info.packs} == structure.pack_sections(pack)


def test_a_packs_listing_is_laid_out_as_its_report_is() -> None:
    """The client pack opens with four of the interpretation's sections under its own headings; the plain
    structure lists each where a report without that opening writes it."""
    def where(pack: str | None) -> dict[str, tuple[str, str]]:
        return {s.id: (major.name, s.label) for major in structure.listing(pack=pack) for s in major.sections}

    assert where(None)["confidence_assessment"] == (CONFIDENCE, "Confidence Assessment")
    assert where("client")["confidence_assessment"] == (SUMMARY, "How sure we are")
    assert where("publication")["confidence_assessment"] == (CONFIDENCE, "Confidence Assessment")
    appendix = [s.id for s in structure.listing(pack="publication")[-1].sections]
    assert appendix.index("methods") < appendix.index("edges"), "the publication pack's own order"
    appendix = [s.id for s in structure.listing()[-1].sections]
    assert appendix.index("edges") < appendix.index("methods")


def test_a_section_that_cannot_apply_to_a_model_type_is_marked(monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace

    spec = INTERPRET_SECTION_REGISTRY["sensitivity"]
    monkeypatch.setitem(INTERPRET_SECTION_REGISTRY, "sensitivity", replace(spec, applicable_model_types=("sd",)))
    applies = {s.id: s.applies for major in structure.listing(model_type="cld") for s in major.sections}
    assert applies["sensitivity"] is False and applies["key_findings"] and applies["nodes"]
    assert all(s.applies for major in structure.listing(model_type="sd") for s in major.sections)
    assert all(s.applies for major in structure.listing() for s in major.sections)


# ── what a caller chooses ──────────────────────────────────────────────


def test_an_unknown_section_is_refused_by_name_with_the_ones_there_are(paths: ProjectPaths) -> None:
    with pytest.raises(ValueError, match="Unknown report section: resultz") as refused:
        markdown.render(paths, sections=["nodes", "resultz"], ai=False)
    assert all(section in str(refused.value) for section in structure.section_ids())
    with pytest.raises(ValueError, match="Unknown report sections: a, b"):
        markdown.render(paths, pack="client", sections=["b", "a", "a"], ai=False)


def test_the_whole_interpretation_and_a_former_name_are_read_as_the_sections_they_mean() -> None:
    assert structure.resolve(["interpretation"]) == frozenset(INTERPRET_SECTION_REGISTRY)
    assert structure.resolve(["interp_answer", "interp_confidence", "interp_assumptions", "nodes"]) == {
        "answer_to_question", "confidence_assessment", "assumptions_limitations", "nodes"}
    assert structure.resolve(structure.FORMER_NAMES) == frozenset(INTERPRET_SECTION_REGISTRY)


def test_chosen_sections_are_laid_out_under_the_major_sections_in_the_reports_order(paths: ProjectPaths) -> None:
    chosen = ["references", "nodes", "results", "answer_to_question", "testing", "diagram"]
    out = markdown.render(paths, sections=chosen, ai=False)
    assert _headings(out, 2) == MAJORS
    assert _headings(out, 3)[0] == "Answer to Modelling Question"
    sections = [h for h in _headings(out, 3) if h in {"Diagram", "Results", "Model testing", "Nodes", "References"}]
    assert sections == ["Diagram", "Results", "Model testing", "Nodes", "References"]
    # The order they are named in changes nothing.
    assert markdown.render(paths, sections=chosen[::-1], ai=False) == out
    # A major section with nothing in it has no heading.
    assert _headings(markdown.render(paths, sections=["nodes", "diagram"], ai=False), 2) == [THE_MODEL, APPENDIX]


def test_one_interpretation_section_can_be_chosen_alone(paths: ProjectPaths) -> None:
    out = markdown.render(paths, sections=["confidence_assessment"], ai=False)
    assert _headings(out, 2) == [CONFIDENCE] and _headings(out, 3) == ["Confidence Assessment"]
    assert "_State: " in out, "with no pack a section is written as a modeller checks it"


@pytest.mark.parametrize("pack", sorted(PACKS))
def test_a_pack_with_every_one_of_its_sections_named_is_the_pack(paths: ProjectPaths, pack: str) -> None:
    whole = markdown.render(paths, pack=pack, ai=False)
    assert markdown.render(paths, pack=pack, sections=sorted(structure.pack_sections(PACKS[pack])), ai=False) == whole
    assert markdown.render(paths, pack=pack, sections=list(PACKS[pack].sections), ai=False) == whole
    assert [h for h in _headings(whole, 2) if h in MAJORS] == [h for h in MAJORS if h in _headings(whole, 2)]
    assert set(_headings(whole, 2)) <= set(MAJORS), "every pack is laid out under the major sections alone"


def test_leaving_one_section_out_of_the_client_report_keeps_the_rest_of_it(paths: ProjectPaths) -> None:
    whole = markdown.render(paths, pack="client", ai=False)
    kept = sorted(structure.pack_sections(PACKS["client"]) - {"evidence"})
    out = markdown.render(paths, pack="client", sections=kept, ai=False)
    assert "### Evidence" in whole and "### Evidence" not in out
    assert _headings(out, 2) == _headings(whole, 2)
    assert [h for h in _headings(whole, 3) if h != "Evidence"] == _headings(out, 3)
    # The opening, the wording for a reader and the appendix are the pack's still.
    assert _headings(out, 3)[:4] == ["The answer", "How sure we are", "What would change it", "What to do"]
    assert "Results for the modeller" in out.split(f"\n## {APPENDIX}\n", 1)[1]
    assert "node_" not in out and "edge_" not in out and "node_" in markdown.render(paths, pack="audit", ai=False)


def test_a_section_from_outside_the_pack_is_added_where_the_structure_places_it(paths: ProjectPaths) -> None:
    kept = [*structure.pack_sections(PACKS["client"]), "signoffs"]
    out = markdown.render(paths, pack="client", sections=kept, ai=False)
    appendix = _headings(out.split(f"\n## {APPENDIX}\n", 1)[1], 3)
    assert appendix.index("Decisions") < appendix.index("Sign-offs") < appendix.index("References")


def test_a_report_with_no_pack_and_no_sections_is_as_it_was(paths: ProjectPaths) -> None:
    out = markdown.render(paths, ai=False)
    assert not set(MAJORS) & set(_headings(out, 2))
    assert {"Results", "Interpretation", "Nodes"} <= set(_headings(out, 2))


def test_a_saved_selection_with_the_old_keys_still_makes_its_report(paths: ProjectPaths) -> None:
    """``communicate/report_config.yaml`` as an app wrote it before it read the structure: its
    ``interp_…`` keys are the interpretation's sections, and the report holds them."""
    from latris.operations.report_config import load_report_config

    paths.report_config_yaml.parent.mkdir(parents=True, exist_ok=True)
    paths.report_config_yaml.write_text(OLD_REPORT_CONFIG, encoding="utf-8")
    config = load_report_config("cld", root=paths.root)
    assert config.selected_sections == ["foundation", "nodes", "interp_answer", "interp_implications",
                                        "interp_confidence"]
    out = markdown.render(paths, sections=config.selected_sections, model_type="cld", ai=False)
    assert _headings(out, 2) == [SUMMARY, ANALYSIS, CONFIDENCE, APPENDIX]
    assert _headings(out, 3) == ["Answer to Modelling Question", "Implications & Interventions",
                                 "Confidence Assessment", "Nodes"]
    preset = config.saved_presets[0]
    assert structure.resolve(preset.sections) == {"foundation", "key_findings", "evidence_gaps"}


OLD_REPORT_CONFIG = """\
configs:
- model_type: cld
  selected_sections:
  - foundation
  - nodes
  - interp_answer
  - interp_implications
  - interp_confidence
  section_order:
  - interp_answer
  - foundation
  - nodes
  voice: executive
  depth: summary
  saved_presets:
  - name: Board
    sections:
    - foundation
    - interp_key_findings
    - interp_evidence_gaps
    voice: formal
    depth: standard
"""
