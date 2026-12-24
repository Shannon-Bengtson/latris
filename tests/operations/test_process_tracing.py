"""Process tracing on theory-of-change links: the update, Van Evera's tests, pathway confidence."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import edges as edge_ops
from latris.operations import nodes as node_ops
from latris.operations import process_tracing as pt
from latris.operations import toc
from latris.operations.init import init_project
from tests.operations.technical_claims import technical_claims

# ── kernel ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("p_true", "p_false", "kind"),
    [(0.9, 0.1, "doubly decisive"), (0.9, 0.6, "hoop"), (0.3, 0.05, "smoking gun"), (0.6, 0.4, "straw in the wind")],
)
def test_van_evera_classification(p_true, p_false, kind):
    assert pt.classify(p_true, p_false) == kind


def test_hoop_failure_sinks_smoking_gun_pass_lifts():
    # Hoop: passing helps little, failing hurts a lot.
    assert pt.posterior(0.5, [pt.likelihood_ratio(0.95, 0.6, True)]) == pytest.approx(0.95 / 1.55)
    assert pt.posterior(0.5, [pt.likelihood_ratio(0.95, 0.6, False)]) == pytest.approx(0.05 / 0.45)
    # Smoking gun: passing lifts a lot, failing hurts little.
    assert pt.posterior(0.5, [pt.likelihood_ratio(0.3, 0.03, True)]) == pytest.approx(10 / 11)
    assert pt.posterior(0.5, [pt.likelihood_ratio(0.3, 0.03, False)]) > 0.4


def test_posterior_is_order_independent_and_matches_bayes():
    r = [pt.likelihood_ratio(0.8, 0.3, True), pt.likelihood_ratio(0.6, 0.2, False)]
    p = pt.posterior(0.3, r)
    assert p == pytest.approx(pt.posterior(0.3, r[::-1]))
    # Direct Bayes: P(H|E1, not E2)
    num = 0.3 * 0.8 * 0.4
    den = num + 0.7 * 0.3 * 0.8
    assert p == pytest.approx(num / den)


@pytest.mark.parametrize(("p", "word"), [
    # ICD 203's seven bands (Analytic Standards, 2015, D.6.e(2)(a)), written out here from the source
    (0.03, "almost no chance"), (0.12, "very unlikely"), (0.30, "unlikely"), (0.50, "roughly even chance"),
    (0.70, "likely"), (0.90, "very likely"), (0.97, "almost certain"),
    # a posterior on a shared edge takes the word nearer an even chance
    (0.05, "very unlikely"), (0.20, "unlikely"), (0.45, "roughly even chance"), (0.55, "roughly even chance"),
    (0.80, "likely"), (0.95, "very likely"),
    # beyond the scale's ends the outermost word stays
    (0.001, "almost no chance"), (0.999, "almost certain"),
])
def test_the_verdict_is_the_default_scales_word(p, word):
    assert pt.verdict(p) == word


def test_the_api_names_exactly_the_scales_words():
    """The response model lists the words a verdict can be: every scale's, no more or fewer (a project
    chooses its scale, #412), and each scale gives all of its own and no other."""
    from typing import get_args

    from latris.operations import reader
    from latris.operations.specs.toc import Verdict

    every = {band.word for s in reader.SCALES.values() for band in s.bands}
    assert sorted(get_args(Verdict)) == sorted(every)
    assert len(get_args(Verdict)) == len(every)
    words = {band.word for band in reader.scale(reader.DEFAULT_SCALE).bands}
    assert {pt.verdict(i / 1000) for i in range(1, 1000)} == words
    assert {pt.verdict(i / 1000, "ipcc") for i in range(0, 1001)} == (
        {band.word for band in reader.scale("ipcc").bands} - {"more likely than not"})  # never the narrowest
    assert {pt.verdict(i / 1000, "counts") for i in range(0, 1001)} == {None}  # the counts scale has no words


def test_the_verdict_words_that_changed():
    """Before, five bands of Latris's own: very unlikely to 5%, unlikely to 25%, uncertain to 75%, likely to
    95%, very likely above. The number is the same; these are the words beside it now."""
    assert pt.verdict(0.50) == "roughly even chance"  # was "uncertain"
    assert pt.verdict(0.30) == "unlikely"  # was "uncertain"
    assert pt.verdict(0.73) == "likely"  # was "uncertain"
    assert pt.verdict(0.22) == "unlikely"  # was "unlikely", and still is
    assert pt.verdict(0.10) == "very unlikely"  # was "unlikely"
    assert pt.verdict(0.90) == "very likely"  # was "likely"
    assert pt.verdict(0.97) == "almost certain"  # was "very likely"
    assert pt.verdict(0.03) == "almost no chance"  # was "very unlikely"


def test_the_verdict_is_the_word_of_the_percentage_shown():
    assert f"{0.804:.0%}" == "80%" and pt.verdict(0.804) == pt.verdict(0.80) == "likely"
    assert f"{0.806:.0%}" == "81%" and pt.verdict(0.806) == "very likely"


def test_a_verdict_can_name_another_scale_and_has_no_word_on_one_without_words():
    """A project may choose the counts scale (#412): its trace then gives the number with no word, rather
    than refusing."""
    assert pt.verdict(0.97, "ipcc") == "extremely likely"
    assert pt.verdict(0.97, "counts") is None
    with pytest.raises(ValueError, match="unknown scale"):
        pt.verdict(0.97, "no-such-scale")


# ── on a project ────────────────────────────────────────────────────


@pytest.fixture
def project(tmp_path: Path, git_identity, monkeypatch):
    root = tmp_path / "pt"
    init_project(root, statement="Does mentoring raise attainment?")
    labels = ["Mentoring", "Engagement", "Attainment"]
    for label in labels:
        node_ops.add_node(label, kind="variable", root=root)
    edge_ops.add_edge("Mentoring", "Engagement", kind="causal", root=root)
    edge_ops.add_edge("Engagement", "Attainment", kind="causal", root=root)
    for label, level in zip(labels, ["activity", "short_term_outcome", "impact"], strict=True):
        toc.set_level(label, level, root=root)
    monkeypatch.chdir(root)
    return root


def test_trace_updates_links_and_pathway(project):
    root = project
    pt.set_prior("Mentoring -> Engagement", 0.6, root=root)
    pt.set_test("Mentoring -> Engagement", "attendance rises", p_if_true=0.9, p_if_false=0.3, found=True, root=root)
    pt.set_test("Engagement -> Attainment", "grades track engagement", p_if_true=0.7, p_if_false=0.2, root=root)
    p, sha = pt.trace(record=False, root=root)
    assert sha is None
    first = next(lk for lk in p["links"] if lk["link"] == "Mentoring → Engagement")
    assert first["posterior"] == pytest.approx(pt.posterior(0.6, [3.0]))
    assert first["tests"][0]["type"] == "hoop"
    second = next(lk for lk in p["links"] if lk["link"] == "Engagement → Attainment")
    assert second["posterior"] == 0.5 and second["pending"][0]["if_found"] > 0.7
    assert p["untested"] == ["Engagement → Attainment"]
    (pw,) = p["pathways"]
    assert pw["confidence"] == pytest.approx(first["posterior"] * 0.5)
    assert pw["weakest"] == "Engagement → Attainment"
    assert p["next_test"]["test"] == "grades track engagement"
    assert "'attendance rises' on Mentoring → Engagement" in p["rests_on_unverified"]


def test_trace_rows_with_found_and_pending_tests_on_one_link(project):
    root = project
    pt.set_test("Mentoring -> Engagement", "b found", p_if_true=0.9, p_if_false=0.3, found=False, root=root)
    pt.set_test("Mentoring -> Engagement", "a pending", p_if_true=0.6, p_if_false=0.1, root=root)
    p, _ = pt.trace(record=False, root=root)
    first = next(lk for lk in p["links"] if lk["link"] == "Mentoring → Engagement")
    assert [t["test"] for t in first["tests"]] == ["a pending", "b found"]  # by name
    assert first["tests"][0]["ratio"] is None and first["tests"][1]["ratio"] == pytest.approx(0.1 / 0.7)
    assert [t["test"] for t in first["pending"]] == ["a pending"]
    assert first["prior"] == pt.DEFAULT_PRIOR and first["prior_source"] is None
    assert first["posterior"] == pytest.approx(pt.posterior(pt.DEFAULT_PRIOR, [0.1 / 0.7]))
    assert p["untested"] == ["Engagement → Attainment"] and p["toc_complete"]
    assert p["next_test"]["link"] == "Mentoring → Engagement" and p["next_test"]["test"] == "a pending"
    assert p["pathways"][0]["weakest"] == "Mentoring → Engagement"


def test_update_test_result_and_record(project):
    root = project
    pt.set_test("Engagement -> Attainment", "g", p_if_true=0.7, p_if_false=0.2, root=root)
    pt.set_test("Engagement -> Attainment", "g", found=False, root=root)
    (t,) = pt.get_tests(root=root).entries
    assert (t.p_if_true, t.found) == (0.7, False)
    p, sha = pt.trace(root=root)
    assert sha and p["run_id"]
    from latris.operations.analysis_results import report_results

    assert any(r.run.result_kind == "toc-process-trace" for r in report_results(root=root))
    pt.remove_test("Engagement -> Attainment", "g", root=root)
    assert not pt.get_tests(root=root).entries


def test_refusals(project):
    root = project
    with pytest.raises(ValueError, match="both probabilities"):
        pt.set_test("Mentoring -> Engagement", "x", p_if_true=0.5, root=root)
    with pytest.raises(ValueError, match="a link"):
        pt.set_prior("Mentoring", 0.5, root=root)
    node_ops.add_node("Funding", kind="variable", root=root)
    edge_ops.add_edge("Funding", "Mentoring", kind="causal", root=root)
    with pytest.raises(ValueError, match="give both ends a level"):
        pt.set_prior("Funding -> Mentoring", 0.5, root=root)


# ── surfaces ────────────────────────────────────────────────────────


SPEC = """
model_type: theory_of_change
outcome: Attainment
factors:
  - label: Mentoring
  - label: Engagement
  - label: Attainment
links:
  - {from: Mentoring, to: Engagement}
  - {from: Engagement, to: Attainment}
toc:
  levels:
    - {node: Mentoring, level: activity}
    - {node: Engagement, level: short_term_outcome}
  priors:
    - {link: Mentoring -> Engagement, prior: 0.6}
  tests:
    - {link: Mentoring -> Engagement, name: attendance rises, p_if_true: 0.9, p_if_false: 0.3, found: true}
    - {link: Engagement -> Attainment, name: grades track engagement, p_if_true: 0.7, p_if_false: 0.2}
analyses:
  - kind: toc_trace
"""


@pytest.fixture
def built(tmp_path: Path, git_identity, monkeypatch):
    from latris.operations.build import build_from_spec, load_spec

    root = tmp_path / "built"
    init_project(root, statement="Does mentoring raise attainment?")
    monkeypatch.chdir(root)
    return root, build_from_spec(load_spec(SPEC), root=root)


def test_build_spec_report_claims_and_share_link(built):
    from latris.exporters.markdown import render
    from latris.operations.interpret import extract_claims
    from latris.operations.share_link import export_spec
    from latris.repo.layout import ProjectPaths

    root, result = built
    assert result.analyses and not result.notes
    assert len(pt.get_tests(root=root).entries) == 2
    md = render(ProjectPaths(root), model_type="theory_of_change", ai=False)
    assert "Theory of change: process tracing" in md and "Bayesian process tracing" in md
    assert "grades track engagement" in md
    answer = technical_claims("answer_to_question", "theory_of_change", root=root)
    assert any(c.startswith("Process tracing puts the pathway") for c in answer)
    # The answer someone deciding reads is the reader's form: a chance as a count with its group (#409).
    worded = extract_claims("answer_to_question", "theory_of_change", root=root)
    assert not any(c.startswith("Process tracing puts the pathway") for c in worded)
    assert any(c.startswith("The pathway ") and " in 100 cases (" in c for c in worded)
    _, spec = export_spec(model_type="theory_of_change", root=root)
    assert [p.link for p in spec.toc.priors] == ["Mentoring -> Engagement"]
    assert {t.name for t in spec.toc.tests} == {"attendance rises", "grades track engagement"}
    assert "toc_trace" in [a.kind for a in spec.analyses]


def test_spec_rejects_bad_links(tmp_path, git_identity):
    from latris.operations.build import build_from_spec, load_spec

    root = tmp_path / "bad"
    init_project(root, statement="Q?")
    bad = SPEC.replace("{link: Mentoring -> Engagement, prior: 0.6}", "{link: Nowhere -> Engagement, prior: 0.6}")
    bad = bad.replace("{link: Engagement -> Attainment,", "{link: Engagement,")
    with pytest.raises(ValueError) as exc:
        build_from_spec(load_spec(bad), root=root)
    assert "no factor named 'Nowhere'" in str(exc.value)
    assert "isn't a link" in str(exc.value)


def test_cli_and_routes(project):
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.server.app import create_app

    runner = CliRunner()
    r = runner.invoke(app, ["toc", "test", "Mentoring -> Engagement", "records", "--if-true", "0.9",
                            "--if-false", "0.1", "--found"])
    assert r.exit_code == 0, r.output
    assert "doubly decisive" in r.output
    r = runner.invoke(app, ["toc", "prior", "Engagement -> Attainment", "0.4"])
    assert r.exit_code == 0, r.output
    r = runner.invoke(app, ["toc", "trace", "--no-record"])
    assert r.exit_code == 0 and "Pathways" in r.output, r.output

    client = TestClient(create_app(project_root=project))
    r = client.post("/api/toc/test", json={"link": "Engagement -> Attainment", "name": "x", "p_if_true": 0.5})
    assert r.status_code == 422
    r = client.post("/api/toc/test", json={"link": "Engagement -> Attainment", "name": "x", "p_if_true": 0.5,
                                           "p_if_false": 0.1, "found": False})
    assert r.status_code == 200 and r.json()["result"]["type"] == "smoking gun"
    r = client.post("/api/toc/test", json={"link": "Engagement -> Attainment", "name": "x", "clear_found": True})
    assert r.json()["result"]["found"] is None
    assert len(client.get("/api/toc/trace").json()["tests"]) == 2
    r = client.post("/api/toc/trace", json={"record": True})
    assert r.json()["commit_sha"] and r.json()["result"]["pathways"]


def test_a_trace_recorded_with_the_old_words_says_so_until_it_is_run_again(project, monkeypatch):
    """The word beside a posterior changed with the scale; the number didn't. A trace recorded before
    keeps its old word, the automatic check that results reproduce names it, and a new trace settles it."""
    from latris.operations import model_tests
    from latris.operations.project import update_selected_models

    update_selected_models(["theory_of_change"], root=project)

    def reproduces():
        model_tests.run_tests(root=project)
        return next(s for s in model_tests.standings(root=project) if s.test.kind == "reproduces")

    pt.set_test("Mentoring -> Engagement", "attendance rises", p_if_true=0.8, p_if_false=0.4, found=True,
                root=project)
    with monkeypatch.context() as before:
        before.setattr(pt, "verdict", lambda p: "uncertain")  # 67%: "uncertain" on the bands used before
        pt.trace(root=project)
    stood = reproduces()
    assert stood.state == "failed"
    assert "verdict was 'uncertain' and is now 'roughly even chance'" in stood.run.detail  # the untested link, at 50%
    pt.trace(root=project)
    assert reproduces().state == "passed"
