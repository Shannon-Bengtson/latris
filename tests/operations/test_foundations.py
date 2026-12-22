"""Tests for the methods-and-foundations registry (operations/foundations.py)."""

from __future__ import annotations

import pytest

from latris.operations.foundations import FOUNDATIONS, foundations_for_report
from latris.repo.project import require_project
from latris.schema.model_types import MODEL_TYPE_REGISTRY


def test_ids_are_unique():
    ids = [f.id for f in FOUNDATIONS]
    assert len(ids) == len(set(ids))


def test_applies_to_entries_are_registered_model_types_or_wildcard():
    for f in FOUNDATIONS:
        for mt in f.applies_to:
            assert mt == "*" or mt in MODEL_TYPE_REGISTRY, f"{f.id}: unknown model type {mt!r}"


def test_fields_are_non_empty():
    for f in FOUNDATIONS:
        assert f.id.strip()
        assert f.applies_to
        assert f.method.strip()
        assert f.citation.strip()
        assert f.used_for.strip()
        assert f.limits is None or f.limits.strip()


def test_registry_has_the_expected_shape():
    by_id = {f.id: f for f in FOUNDATIONS}
    assert set(by_id) >= {
        "cld-loop-analysis", "dag-identification", "bn-exact-inference", "bn-parameter-learning",
        "fcm-steady-state", "sd-simulation", "sd-uncertainty", "sd-sensitivity", "sd-loop-dominance",
        "evidence-source-check",
    }
    assert by_id["evidence-source-check"].applies_to == ("*",)


def test_empty_project_selects_nothing(empty_project_root):
    assert foundations_for_report(require_project(empty_project_root)) == []


def test_evidence_entry_included_when_references_exist(empty_project_root):
    from latris.operations import references as ref_ops

    ref_ops.add_reference("ster2000", "Business Dynamics",
                          authors=["Sterman, John"], year=2000, root=empty_project_root)
    selected = foundations_for_report(require_project(empty_project_root))
    assert [f.id for f in selected] == ["evidence-source-check"]


def test_every_scale_of_probability_words_is_listed_with_its_reference():
    from latris.operations import reader

    by_id = {f.id: f for f in FOUNDATIONS}
    for scale in reader.SCALES.values():
        entry = by_id[f"probability-words-{scale.id}"]
        assert entry.citation == scale.reference and scale.name in entry.method
        assert scale.definition in entry.used_for and entry.limits == scale.edges
        assert entry.applies_to == ("*",)
    assert "Directive 203" in by_id["probability-words-icd203"].citation
    assert "Mastrandrea" in by_id["probability-words-ipcc"].citation


def test_a_report_cites_a_scale_only_when_it_shows_a_result_worded_with_it(empty_project_root):
    from latris.operations import edges, nodes, references, toc
    from latris.operations import process_tracing as pt

    root = empty_project_root
    references.add_reference("ster2000", "Business Dynamics", authors=["Sterman, John"], year=2000, root=root)
    scales = lambda: [f.id for f in foundations_for_report(require_project(root))  # noqa: E731
                      if f.id.startswith("probability-words-")]
    assert scales() == []  # references alone bring the evidence entry, and no scale
    for label, level in (("Mentoring", "activity"), ("Attainment", "impact")):
        nodes.add_node(label, kind="variable", root=root)
        toc.set_level(label, level, root=root)
    edges.add_edge("Mentoring", "Attainment", kind="causal", root=root)
    assert scales() == []  # a theory of change with no trace recorded
    pt.set_test("Mentoring -> Attainment", "grades rise", p_if_true=0.9, p_if_false=0.3, found=True, root=root)
    pt.trace(root=root)
    assert scales() == ["probability-words-icd203"]


def _traced_project(root):
    from latris.operations import edges, nodes, toc
    from latris.operations import process_tracing as pt

    for label, level in (("Mentoring", "activity"), ("Attainment", "impact")):
        nodes.add_node(label, kind="variable", root=root)
        toc.set_level(label, level, root=root)
    edges.add_edge("Mentoring", "Attainment", kind="causal", root=root)
    pt.set_prior("Mentoring -> Attainment", 0.9, root=root)


def test_a_trace_recorded_with_other_words_is_shown_and_cited_with_the_projects_scale(empty_project_root,
                                                                                     monkeypatch):
    """A report words a recorded trace on the project's scale when it is made (#412), whatever words it was
    recorded with: one from before the scale ("uncertain", or "likely" for 90%, which ICD 203 calls very
    likely) is shown with ICD 203's word and cites it, without being run again."""
    from latris.exporters.results import render_results
    from latris.operations import process_tracing as pt
    from latris.operations.foundations import render_methods_section

    root = empty_project_root
    _traced_project(root)
    with monkeypatch.context() as before:
        before.setattr(pt, "verdict", lambda p, scale=None: "likely")  # what 90% read on the bands used before
        payload, _ = pt.trace(root=root)
    assert payload["links"][0]["posterior"] == pytest.approx(0.9) and payload["links"][0]["verdict"] == "likely"
    paths = require_project(root)
    shown = "\n".join(render_results(paths))
    assert "| very likely |" in shown and "| likely |" not in shown
    assert [f.id for f in foundations_for_report(paths) if f.id.startswith("probability-words-")] == [
        "probability-words-icd203"]
    assert "Directive 203" in "\n".join(render_methods_section(paths))


def test_a_report_cites_the_scale_the_project_chose(empty_project_root):
    """On the IPCC's scale the trace's word is the IPCC's and the report cites the IPCC's guidance, not ICD
    203; on the counts scale there is no word, and no scale is cited for it (#412)."""
    from latris.exporters.results import render_results
    from latris.operations import process_tracing as pt
    from latris.operations.foundations import render_methods_section
    from latris.operations.project import set_foundation_field

    root = empty_project_root
    _traced_project(root)
    pt.trace(root=root)
    paths = require_project(root)
    scales = lambda: [f.id for f in foundations_for_report(paths)  # noqa: E731
                      if f.id.startswith("probability-words-")]
    set_foundation_field("probability_scale", "ipcc", root=root)
    assert scales() == ["probability-words-ipcc"]
    methods = "\n".join(render_methods_section(paths))
    assert "Mastrandrea" in methods and "Directive 203" not in methods
    assert "| very likely |" in "\n".join(render_results(paths))  # 90% is very likely on the IPCC's scale too
    set_foundation_field("probability_scale", "counts", root=root)
    assert scales() == []
    shown = "\n".join(render_results(paths))
    assert "| 90% | — |" in shown and "very likely" not in shown
