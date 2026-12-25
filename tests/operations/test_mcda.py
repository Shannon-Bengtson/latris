"""MCDA: values, ranking, dominance, rank-reversal weights, and the project surfaces."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import mcda
from latris.operations import nodes as node_ops
from latris.operations.checks.structure import structure
from latris.operations.init import init_project

# Choosing a site: cost (lower better, $m), travel time (lower better, min), capacity (higher better, beds).
SCORES = {
    "Site A": {"Cost": 40, "Travel time": 25, "Capacity": 300},
    "Site B": {"Cost": 55, "Travel time": 15, "Capacity": 320},
    "Site C": {"Cost": 60, "Travel time": 30, "Capacity": 250},
}


def test_values_rank_reversal_kernel():
    opts, crits = ["a", "b"], ["x", "y"]
    v = {("a", "x"): 1.0, ("a", "y"): 0.0, ("b", "x"): 0.0, ("b", "y"): 1.0}
    rr = mcda.rank_reversal(v, opts, crits, {"x": 0.6, "y": 0.4})
    assert rr["x"]["down"] == {"weight": pytest.approx(0.5), "option": "b", "tie": False} \
        and rr["x"]["up"] is None
    vals, used, notes = mcda.values({("a", "x"): 5, ("b", "x"): 5}, opts, ["x"], {"x": "higher"}, {"x": None})
    assert notes == ["flat:x"] and vals[("a", "x")] == 1.0
    vals, used, notes = mcda.values({("a", "x"): 12, ("b", "x"): 0}, opts, ["x"], {"x": "lower"}, {"x": (10, 0)})
    assert vals[("a", "x")] == 0.0 and vals[("b", "x")] == 1.0 and "outside:a:x" in notes


@pytest.fixture
def project(tmp_path: Path, git_identity, monkeypatch):
    root = tmp_path / "site"
    init_project(root, statement="Which site should the new hospital go on?")
    for label in [*SCORES, "Cost", "Travel time", "Capacity"]:
        node_ops.add_node(label, root=root)
    monkeypatch.chdir(root)
    return root


def _build(root, *, weights=(50, 30, 20)):
    for o in SCORES:
        mcda.set_element(o, "option", root=root)
    for c, w, d in zip(("Cost", "Travel time", "Capacity"), weights, ("lower", "lower", "higher"), strict=True):
        mcda.set_element(c, "criterion", root=root)
        mcda.set_criterion(c, weight=w, direction=d, root=root)
    for o, row in SCORES.items():
        for c, x in row.items():
            mcda.set_score(o, c, x, root=root)


def test_readiness(project):
    assert {"mcda_too_few_options", "mcda_no_criterion"} <= {
        g.kind for g in structure("mcda", root=project).gaps}
    _build(project)
    assert structure("mcda", root=project).ready


def test_ranking_and_contributions(project):
    _build(project)
    p = mcda.analyse(root=project)
    r = {x["option"]: x for x in p["ranking"]}
    # Local scales: cost 60→40, travel 30→15, capacity 250→320.
    a = 100 * (0.5 * 1 + 0.3 * (5 / 15) + 0.2 * (50 / 70))
    assert r["Site A"]["total"] == pytest.approx(a)
    assert p["ranking"][0]["option"] == "Site A"
    assert p["dominated"] == [{"option": "Site C", "by": "Site A", "by_all": ["Site A", "Site B"]}]
    assert all(w["local_scale"] for w in p["weights"])
    near = mcda.closest_reversal(p)
    assert near and near["option"] == "Site B"
    assert "ranks first" in mcda.describe(p)
    assert p["margin"]["first"] == "Site A" and p["margin"]["unverified_scores"]


def test_stated_scale_and_setter_rules(project):
    _build(project)
    entry, _ = mcda.set_criterion("Cost", worst=100, best=0, root=project)
    assert entry.weight == 50 and entry.direction == "lower"  # untouched fields kept
    p = mcda.analyse(root=project)
    cost = next(w for w in p["weights"] if w["criterion"] == "Cost")
    assert not cost["local_scale"] and cost["worst"] == 100
    with pytest.raises(ValueError, match="best must be"):
        mcda.set_criterion("Capacity", worst=400, best=0, root=project)
    with pytest.raises(ValueError, match="is an option, not a criterion"):
        mcda.set_score("Site A", "Site B", 1, root=project)
    with pytest.raises(ValueError, match="Cost is a criterion, not an option"):
        mcda.set_score("Cost", "Cost", 1, root=project)
    with pytest.raises(ValueError, match="nothing to set"):
        mcda.set_criterion("Cost", root=project)
    from latris.operations.view_roles import set_role

    with pytest.raises(ValueError, match="ranking"):
        set_role("Site A", "mcda", "outcome", root=project)


def test_missing_score_blocks(project):
    _build(project)
    node_ops.add_node("Site D", root=project)
    mcda.set_element("Site D", "option", root=project)
    p = mcda.analyse(root=project)
    assert {x["kind"] for x in p["problems"]} == {"mcda_missing_score"}


SPEC = """
model_type: mcda
factors: [{label: Site A}, {label: Site B}, {label: Cost}, {label: Travel time}]
mcda:
  elements:
    - {node: Site A, type: option}
    - {node: Site B, type: option}
    - {node: Cost, type: criterion}
    - {node: Travel time, type: criterion}
  criteria:
    - {node: Cost, weight: 60, direction: lower, worst: 80, best: 20, units: $m, source: board-workshop}
    - {node: Travel time, weight: 40, direction: lower}
  scores:
    - {option: Site A, criterion: Cost, value: 40, source: quote-a, verified: true}
    - {option: Site A, criterion: Travel time, value: 25}
    - {option: Site B, criterion: Cost, value: 55}
    - {option: Site B, criterion: Travel time, value: 15}
analyses:
  - kind: mcda_analyse
"""


@pytest.fixture
def built(tmp_path: Path, git_identity, monkeypatch):
    from latris.operations.build import build_from_spec, load_spec

    root = tmp_path / "built"
    init_project(root, statement="Which site?")
    monkeypatch.chdir(root)
    return root, build_from_spec(load_spec(SPEC), root=root)


def test_build_spec_and_share_link(built, tmp_path, git_identity):
    from latris.operations.build import build_from_spec
    from latris.operations.share_link import export_spec

    root, result = built
    assert result.analyses and not result.notes
    p = mcda.analyse(root=root)
    cost = next(w for w in p["weights"] if w["criterion"] == "Cost")
    assert cost["weight"] == pytest.approx(0.6) and cost["worst"] == 80
    _, spec = export_spec(model_type="mcda", root=root)
    assert spec.mcda and len(spec.mcda.scores) == 4 and [a.kind for a in spec.analyses] == ["mcda_analyse"]
    copy = tmp_path / "copy"
    init_project(copy, statement="copy")
    build_from_spec(spec, root=copy)
    assert mcda.analyse(root=copy)["ranking"] == p["ranking"]


def test_report_diagram_claims(built):
    from latris.exporters.markdown import render
    from latris.exporters.mermaid import render as mermaid
    from latris.operations.interpret import extract_claims
    from latris.repo.layout import ProjectPaths

    root, _ = built
    md = render(ProjectPaths(root), model_type="mcda", ai=False)
    assert "Multi-criteria decision analysis" in md and "Swing weights" in md
    assert "Multi-criteria decision analysis (additive value model)" in md
    src = mermaid(ProjectPaths(root), model_type="mcda")
    assert 'goal(["Choice"])' in src and "Cost<br/>60%" in src
    from latris.operations import formalisms

    # The type's own claims, as the modeller reads them.
    paths = ProjectPaths(root)
    assert any("ranks first" in c for c in formalisms.claims("mcda", paths, "answer"))
    assert any("Cost (weight 60%)" in c for c in formalisms.claims("mcda", paths, "sensitivity"))
    gaps = extract_claims("evidence_gaps", "mcda", root=root)
    assert any("Weights with no recorded source" in c and "Travel time" in c for c in gaps)
    # The interpretation's sections someone deciding reads say the same in a reader's words (#464).
    answer = extract_claims("answer_to_question", "mcda", root=root)
    assert any(c.startswith("Site B comes first with a score of about 65 out of 100") for c in answer)
    impl = extract_claims("implications", "mcda", root=root)
    assert any("weight on" in c or "No single weight" in c for c in impl)
    sens = extract_claims("sensitivity", "mcda", root=root)
    assert any("weight on Cost rises from about 60% to about 80%" in c for c in sens)
    assert not any("betweenness" in c for c in sens)


def test_routes(built):
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    root, _ = built
    c = TestClient(create_app(project_root=root))
    assert c.get("/api/checks/structure", params={"model_type": "mcda"}).json()[0]["ready"] is True
    r = c.post("/api/mcda/criterion", json={"target": "Travel time", "weight": 10})
    assert r.status_code == 200 and r.json()["result"]["direction"] == "lower"
    assert c.post("/api/mcda/score", json={"option": "Cost", "criterion": "Cost", "value": 1}).status_code == 422
    r = c.post("/api/mcda/analyse", json={"record": False}).json()
    assert r["commit_sha"] is None and r["result"]["ranking"]


def test_cli(project):
    from typer.testing import CliRunner

    from latris.cli.app import app

    runner = CliRunner()
    assert runner.invoke(app, ["check", "structure", "--type", "mcda"]).exit_code == 1
    for o in SCORES:
        assert runner.invoke(app, ["mcda", "element", o, "option"]).exit_code == 0
    for c, w, d in (("Cost", "50", "lower"), ("Travel time", "30", "lower"), ("Capacity", "20", "higher")):
        assert runner.invoke(app, ["mcda", "element", c, "criterion"]).exit_code == 0
        out = runner.invoke(app, ["mcda", "criterion", c, "--weight", w, "--direction", d])
        assert out.exit_code == 0, out.output
    for o, row in SCORES.items():
        for c, x in row.items():
            assert runner.invoke(app, ["mcda", "score", o, c, str(x)]).exit_code == 0
    assert runner.invoke(app, ["check", "structure", "--type", "mcda"]).exit_code == 0
    assert "Site A" in runner.invoke(app, ["mcda", "show"]).output
    out = runner.invoke(app, ["mcda", "analyse"])
    assert out.exit_code == 0, out.output
    assert "ranks first" in out.output and "Dominated" in out.output and "recorded" in out.output


def test_flat_criterion_reversal_is_a_boundary_tie(project):
    """A flat criterion can only tie at 100%, never take the lead — reported as a tie, not a winner."""
    _build(project)
    for o in SCORES:
        mcda.set_score(o, "Capacity", 300, root=project)  # flat: every option identical
    p = mcda.analyse(root=project)
    assert p["flat"] == ["Capacity"]
    cap = next(r for r in p["rank_reversal"] if r["criterion"] == "Capacity")
    side = cap["up"] or cap["down"]
    assert side and side["tie"] is True

    from latris.operations.formalisms.mcda import reversal_lines

    line = next(x for x in reversal_lines(p) if x.startswith("Capacity"))
    assert "ties with" in line and "first" not in line


def test_outside_scale_scores_surfaced(project):
    """Scores beyond a stated scale are clamped and named, not silently swallowed."""
    _build(project)
    mcda.set_criterion("Capacity", worst=0, best=350, root=project)
    mcda.set_score("Site A", "Capacity", 500, root=project)
    p = mcda.analyse(root=project)
    assert p["outside"] == ["Site A on Capacity"]

    from typer.testing import CliRunner

    from latris.cli.app import app

    out = CliRunner().invoke(app, ["mcda", "analyse", "--no-record"])
    assert out.exit_code == 0, out.output
    assert "outside the stated scale" in out.output and "Site A on Capacity" in out.output


def test_report_render_mentions_flat_and_outside(project):
    from latris.operations.formalisms.mcda import _render

    _build(project)
    mcda.set_criterion("Capacity", worst=0, best=350, root=project)
    for o in SCORES:
        mcda.set_score(o, "Capacity", 500, root=project)  # flat, and beyond the stated scale
    p = mcda.analyse(root=project)
    text = "\n".join(_render(p))
    assert "can't separate them" in text
    assert "outside the stated scale" in text and "Site A on Capacity" in text


def test_describe_reports_boundary_tie_as_tie():
    """When the nearest 'reversal' is a boundary tie, describe says so instead of naming a winner."""
    payload = {"problems": [],
               "ranking": [{"option": "a", "total": 100.0}, {"option": "b", "total": 50.0}],
               "rank_reversal": [{"criterion": "y", "weight": 0.1,
                                  "up": {"weight": 1.0, "option": "b", "tie": True}, "down": None}],
               "dominated": []}
    text = mcda.describe(payload)
    assert "only draws level" in text and "b first" not in text


def test_reference_levels_extend_the_scale(project):
    """With ``extend``, a score beyond the scale carries on along the line (MACBETH-style reference levels)."""
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.operations.formalisms.mcda import _render

    vals, _, notes = mcda.values({("a", "x"): 21, ("b", "x"): 5}, ["a", "b"], ["x"], {"x": "lower"}, {"x": (10, 0)},
                                 {"x"})
    assert vals[("a", "x")] == pytest.approx(-1.1) and vals[("b", "x")] == 0.5 and notes == ["extended:a:x"]

    _build(project)
    with pytest.raises(ValueError, match="extend needs a stated scale"):
        mcda.set_criterion("Capacity", extend=True, root=project)
    mcda.set_criterion("Capacity", worst=0, best=350, root=project)
    mcda.set_score("Site A", "Capacity", 500, root=project)
    held = next(r for r in mcda.analyse(root=project)["ranking"] if r["option"] == "Site A")
    runner = CliRunner()
    assert runner.invoke(app, ["mcda", "criterion", "Capacity", "--extend"]).exit_code == 0
    p = mcda.analyse(root=project)
    a = next(r for r in p["ranking"] if r["option"] == "Site A")
    assert p["outside"] == [] and p["extended"] == ["Site A on Capacity"]
    assert held["contributions"]["Capacity"] == pytest.approx(20) and a["contributions"]["Capacity"] == pytest.approx(
        20 * 500 / 350)
    assert a["total"] == pytest.approx(held["total"] + 20 * 150 / 350)
    assert next(w for w in p["weights"] if w["criterion"] == "Capacity")["extend"] is True
    text = "\n".join(_render(p))
    assert "reference levels" in text and "below 0 or above 100" in text
    out = runner.invoke(app, ["mcda", "analyse", "--no-record"])
    assert "Scores beyond a scale whose ends are reference levels" in " ".join(out.output.split())
    assert runner.invoke(app, ["mcda", "criterion", "Capacity", "--hold"]).exit_code == 0
    assert mcda.analyse(root=project)["outside"] == ["Site A on Capacity"]


def test_extend_survives_a_build_spec(project, tmp_path, git_identity):
    from latris.operations.build import build_from_spec
    from latris.operations.share_link import export_spec

    _build(project)
    mcda.set_criterion("Capacity", worst=0, best=350, extend=True, root=project)
    mcda.set_score("Site A", "Capacity", 500, root=project)
    _, spec = export_spec(model_type="mcda", root=project)
    assert [c.node for c in spec.mcda.criteria if c.extend] == ["Capacity"]
    copy = tmp_path / "copy"
    init_project(copy, statement="copy")
    build_from_spec(spec, root=copy)
    assert mcda.analyse(root=copy)["extended"] == ["Site A on Capacity"]


def test_place_switches_kernel():
    # Three options, two criteria; values on 0..1. At weight t on c1 (the rest on c2) the totals are
    # A: t, B: 0.5, C: 0.9 - 0.9t... so with t = 0.8: A 0.8, B 0.5, C 0.18. B and C (places 2 and 3) swap
    # where 0.5 = 0.9(1 - t): t = 4/9.
    v = {("A", "c1"): 1.0, ("A", "c2"): 0.0, ("B", "c1"): 0.5, ("B", "c2"): 0.5, ("C", "c1"): 0.0, ("C", "c2"): 0.9}
    w = {"c1": 0.8, "c2": 0.2}
    found = {s["criterion"]: s for s in mcda.place_switches(v, ["A", "B", "C"], ["c1", "c2"], w)}
    assert (found["c1"]["above"], found["c1"]["below"], found["c1"]["place"]) == ("B", "C", 2)
    assert found["c1"]["down"] == pytest.approx(4 / 9) and found["c1"]["up"] is None
    assert found["c2"]["up"] == pytest.approx(5 / 9) and found["c2"]["down"] is None  # the same point, on c2
    assert mcda.place_switches(v, ["A", "B"], ["c1", "c2"], w) == []  # first place is rank_reversal's


def test_the_second_and_third_swap_where_the_paper_prints(tmp_path: Path, git_identity):
    """Angelis et al. (2017) print the weights at which aflibercept draws level with panitumumab, the
    second and third options (the values are the ones tests/operations/test_replications.py recomputes)."""
    from latris.operations import library

    library.new_project("angelis-colorectal-mcda", tmp_path / "p")
    p = mcda.analyse(root=tmp_path / "p")
    assert [r["option"] for r in p["ranking"]] == ["Cetuximab", "Panitumumab", "Aflibercept with FOLFIRI"]
    at = {s["criterion"]: s["up"] if s["up"] is not None else s["down"] for s in p["place_switches"]}
    assert all((s["above"], s["below"], s["place"]) == ("Panitumumab", "Aflibercept with FOLFIRI", 2)
               for s in p["place_switches"])
    printed = {"Overall survival": 60.4, "Progression-free survival": 47.2, "Grade 4 adverse events": 5.4,
               "ATC level 4 novelty": 26.4, "Phase 3 spill-over": 49.0, "Marketing authorisation spill-over": 24.6}
    for criterion, value in printed.items():
        assert 100 * at[criterion] == pytest.approx(value, abs=0.6), criterion


def test_every_option_that_dominates_is_named(tmp_path: Path, git_identity):
    """The DCLG manual's toaster example: the Kenwood TT825 is dominated by two toasters, and the manual
    names the second."""
    from latris.operations import library

    library.new_project("dclg-toaster-mcda", tmp_path / "p")
    p = mcda.analyse(root=tmp_path / "p")
    (one,) = p["dominated"]
    assert one["option"].startswith("Kenwood TT825") and len(one["by_all"]) == 2
    assert one["by"] == one["by_all"][0] and any("Philips" in name for name in one["by_all"])
