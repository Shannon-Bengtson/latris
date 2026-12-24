"""The reports for outside readers word results in their reader's form (#409).

The client and publication packs show each result's reader's form where the results are and its technical form in
the appendix; the workshop pack shows the reader's form throughout; the audit and review packs keep the technical
form. A report that words results for a reader and uses one of the project's probability words defines that scale
in its appendix. The interpretation's sections someone deciding reads take the reader's claims, and their prompts
say to write from them as worded.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from latris.exporters import markdown
from latris.exporters.packs import APPENDIX, PACKS
from latris.exporters.report import structure
from latris.exporters.report.scale import HEADING, uses_a_word
from latris.operations import reader
from latris.repo.layout import ProjectPaths

# Lauritzen & Spiegelhalter's Table 1, as the library's asia model records it: bronchitis given a visit to Asia
# and dyspnoea, in its reader's form (tests/operations/test_reader_claims.py holds the wording to the payload).
WORDED = ("Where Visit to Asia is yes and Dyspnoea is yes, Bronchitis is yes in about 81 in 100 cases like this "
          "(81%, very likely).")
# The same result in its technical form: the table of its posteriors.
TABLE = "| Node | State | Prior | Posterior |"


def _asia(base: Path) -> Path:
    from latris.operations.library import new_project

    root = base / "asia"
    new_project("asia", root)
    return root


def _sd_only(base: Path) -> Path:
    """A project whose results word no probability: a stock-and-flow model's simulation."""
    from latris.operations.library import new_project

    root = base / "bathtub"
    new_project("bass-diffusion", root)
    return root


@pytest.fixture
def asia(built_once) -> Path:
    return built_once(_asia)


def _render(root: Path, pack: str) -> str:
    return markdown.render(ProjectPaths(root), pack=pack, ai=False)


def _split(report: str) -> tuple[str, str]:
    above, appendix = report.split(f"\n## {APPENDIX}\n", 1)
    return above, appendix


def _part(text: str, heading: str) -> str:
    return text.split(f"\n### {heading}\n", 1)[1].split("\n### ", 1)[0]


# ── where each form goes ─────────────────────────────────────────────


@pytest.mark.parametrize("pack", ["client", "publication"])
def test_a_reader_pack_words_the_results_and_keeps_the_tables_for_its_appendix(asia: Path, pack: str) -> None:
    above, appendix = _split(_render(asia, pack))
    shows = _part(above, "Results")
    assert WORDED in shows and TABLE not in above
    kept = _part(appendix, "Results for the modeller")
    assert TABLE in kept and WORDED not in kept
    if pack == "client":
        assert WORDED in above.split("\n## What the analysis shows\n", 1)[1].split("\n## ", 1)[0]


def test_the_workshop_pack_words_the_results_throughout(asia: Path) -> None:
    report = _render(asia, "workshop")
    results = report.split("\n### Results\n", 1)[1].split("\n## ", 1)[0]
    assert WORDED in results
    assert TABLE not in report and "Results for the modeller" not in report


@pytest.mark.parametrize("pack", ["audit", "review"])
def test_the_audit_and_review_packs_keep_the_technical_form(asia: Path, pack: str) -> None:
    report = _render(asia, pack)
    assert TABLE in report and WORDED not in report
    assert f"## {HEADING}" not in report and "Results for the modeller" not in report


def test_a_result_with_no_reader_form_yet_is_shown_as_it_was() -> None:
    """A kind without a reader's form keeps its technical form where it is, in every pack."""
    from latris.exporters.results import _reader_summary

    assert _reader_summary("dt-analysis", {"anything": 1}) is None


# ── the scale, defined in the appendix ───────────────────────────────


def _bands_and_source(text: str, scale_id: str) -> None:
    scale = reader.scale(scale_id)
    for band in scale.bands:
        assert re.search(rf"\| {re.escape(band.word)} \| {band.low}(–{band.high})?% \|", text), band
    assert scale.edges in text and scale.reference in text


@pytest.mark.parametrize("pack", ["client", "publication"])
def test_a_report_using_a_probability_word_defines_the_scale_in_its_appendix(asia: Path, pack: str) -> None:
    report = _render(asia, pack)
    above, appendix = _split(report)
    assert uses_a_word(above.split("\n"), reader.scale("icd203"))
    assert f"## {HEADING}" not in above
    _bands_and_source(_part(appendix, HEADING), "icd203")
    assert report.count(f"### {HEADING}\n") == 1


def test_the_definition_is_of_the_projects_own_scale(asia: Path) -> None:
    from latris.operations.project import set_foundation_field

    set_foundation_field("probability_scale", "ipcc", root=asia)
    _, appendix = _split(_render(asia, "client"))
    defined = _part(appendix, HEADING)
    _bands_and_source(defined, "ipcc")
    assert reader.scale("icd203").reference not in defined


def test_a_project_on_counts_defines_no_scale(asia: Path) -> None:
    from latris.operations.project import set_foundation_field

    set_foundation_field("probability_scale", "counts", root=asia)
    for pack in ("client", "publication", "workshop"):
        report = _render(asia, pack)
        assert HEADING not in report
        assert "in 100 cases like this (81%)" in report  # still worded, as a count with no word


def test_a_report_with_no_probability_word_defines_no_scale(tmp_path: Path, git_identity: None) -> None:
    root = _sd_only(tmp_path)
    for pack in ("client", "publication", "workshop"):
        report = _render(root, pack)
        assert not uses_a_word(report.split("\n"), reader.scale("icd203")), pack
        assert HEADING not in report


def test_the_workshop_pack_defines_the_scale_at_its_end(asia: Path) -> None:
    """In its appendix, as every pack's is now that each is laid out under the major sections (#480)."""
    report = _render(asia, "workshop")
    defined = report.split(f"\n## {APPENDIX}\n", 1)[1].split(f"\n### {HEADING}\n", 1)[1].split("\n---\n", 1)[0]
    _bands_and_source(defined, "icd203")


def test_every_pack_that_words_results_places_the_scale_in_its_appendix() -> None:
    from latris.exporters.packs import SCALE_CHUNK

    for name, pack in PACKS.items():
        appendix = dict(structure.parts(pack)).get(APPENDIX, ())
        if pack.results_form == "reader_then_technical":
            assert SCALE_CHUNK in appendix and "results_detail" in appendix, name
        # One structure for every pack: the scale's place is the appendix whether or not a pack defines one.
        assert SCALE_CHUNK in appendix, name


def test_a_word_is_found_only_as_a_whole_word() -> None:
    scale = reader.scale("icd203")
    assert uses_a_word(["Very likely so."], scale) and uses_a_word(["it is unlikely"], scale)
    assert not uses_a_word(["likelyhood", "a likely-looking link", "certainly"], scale)
    assert not uses_a_word(["likely"], reader.scale("counts"))


# ── the interpretation ───────────────────────────────────────────────


def test_the_sections_someone_deciding_reads_take_the_readers_claims(asia: Path) -> None:
    from latris.operations.interpret import extract_claims
    from latris.operations.interpret_registry import INTERPRET_SECTION_REGISTRY
    from latris.operations.result_claims import claims_by_section

    reading = {name for name, spec in INTERPRET_SECTION_REGISTRY.items() if spec.reader_form}
    assert reading == {"answer_to_question", "confidence_assessment", "sensitivity", "implications",
                       "key_findings"}
    answer = extract_claims("answer_to_question", "bn", root=asia)
    assert any(c.startswith(WORDED) for c in answer)
    assert not any("P(" in c for c in answer)
    technical = claims_by_section("bn", ProjectPaths(asia))["answer_to_question"]
    assert technical and not set(technical) & set(answer)
    # A section for the modeller keeps the technical claims of every result.
    for section in set(INTERPRET_SECTION_REGISTRY) - reading:
        technical_here = claims_by_section("bn", ProjectPaths(asia)).get(section, [])
        assert set(technical_here) <= set(extract_claims(section, "bn", root=asia)), section


def test_prose_written_from_the_technical_claims_is_out_of_date(asia: Path) -> None:
    from latris.operations.interpret import extract_claims, initialise_sections, load_interpretation, update_prose
    from latris.operations.result_claims import claims_by_section

    initialise_sections(root=asia)
    section = next(s for s in load_interpretation(root=asia).sections if s.section_type == "answer_to_question")
    before = [c for c in extract_claims("answer_to_question", section.model_type, root=asia)
              if c not in claims_by_section("bn", ProjectPaths(asia), for_reader=True).get("answer_to_question", [])]
    before += claims_by_section("bn", ProjectPaths(asia))["answer_to_question"]
    written, _ = update_prose(section.id, "Bronchitis is the likely cause.", written_against=before, root=asia)
    assert written.is_stale(extract_claims("answer_to_question", section.model_type, root=asia))
    assert "_Out of date: the model has changed since this was written" in _render(asia, "client")


def test_a_word_only_in_the_appendix_defines_no_scale(asia: Path) -> None:
    """A chunk the pack places in its appendix is left out of the scan even when a section above begins it, as
    the Results section begins the results kept for the modeller (``rep.begin("results_detail")``): each
    ``begin`` starts a chunk of its own."""
    from types import SimpleNamespace

    from latris.exporters.packs import SCALE_CHUNK
    from latris.exporters.report.assemble import _define_scale

    out: list[str] = []
    starts: list[tuple[str, int]] = []
    rep = SimpleNamespace(out=out, paths=ProjectPaths(asia), parted=True,
                          begin=lambda name: starts.append((name, len(out))))
    rep.begin("results")
    out += ["## Results", "", "Bronchitis is yes in about 81 in 100 cases.", ""]
    rep.begin("results_detail")  # begun inside the Results section, placed in the appendix
    out += ["## Results for the modeller", "", "It is very likely.", ""]
    _define_scale(rep, starts, PACKS["client"])
    assert SCALE_CHUNK not in dict(starts) and f"## {HEADING}" not in out

    out.append("Bronchitis is likely.")  # the same word, now in a chunk above the appendix
    starts.append(("interpretation", len(out) - 1))
    _define_scale(rep, starts, PACKS["client"])
    assert SCALE_CHUNK in dict(starts) and f"## {HEADING}" in out
