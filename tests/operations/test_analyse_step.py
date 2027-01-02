"""One command per step of Analyse, and one for ranges, for every type (``operations/analyse_step.py``,
``operations/ranges.py``, ``latris range``, ``latris analyse uncertainty|sensitivity``; latris#151)."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import analyse_step, formalisms, ranges
from latris.testing import build_example


def test_every_sensitivity_kind_says_its_methods_and_no_type_offers_one_twice():
    for mt in analyse_step.model_types("sensitivity"):
        kinds = analyse_step._kinds("sensitivity", mt)
        assert all(k.methods for k in kinds), mt
        offered = [m for k in kinds for m in k.methods]
        assert len(offered) == len(set(offered)), (mt, offered)
        assert sum(k.without_method for k in kinds) <= 1, mt  # at most one runs when no method is named


def test_each_type_has_one_uncertainty_analysis():
    for mt in analyse_step.model_types("uncertainty"):
        assert len(analyse_step._kinds("uncertainty", mt)) == 1, mt


def test_picking_a_method():
    assert analyse_step.pick("sensitivity", "fault_tree", "tornado").kind == "ft-tornado"
    assert analyse_step.pick("sensitivity", "fault_tree", "morris").kind == "ft-gsa"
    # the one of its several that declares it runs when no method is named (it was once its only one)
    assert analyse_step.pick("sensitivity", "equation_model").kind == "eq-sweep"
    assert analyse_step.pick("sensitivity", "equation_model", "sweep").kind == "eq-sweep"
    assert analyse_step.pick("sensitivity", "equation_model", "tornado").kind == "eq-tornado"
    assert analyse_step.pick("sensitivity", "equation_model", "sobol").kind == "eq-gsa"
    with pytest.raises(ValueError, match=r"say which method \(--method\): sobol, morris, tornado"):
        analyse_step.pick("sensitivity", "fault_tree")
    with pytest.raises(ValueError, match="no method 'sweep'.*offers sobol, morris, tornado"):
        analyse_step.pick("sensitivity", "fault_tree", "sweep")
    with pytest.raises(ValueError, match="no uncertainty analysis for a"):
        analyse_step.pick("uncertainty", "mcda")
    with pytest.raises(ValueError, match="the steps here are"):
        analyse_step.pick("structural", "fault_tree")


def test_only_types_whose_uncertainty_analysis_samples_them_together_take_correlations():
    assert ranges.correlates("decision_tree") and ranges.correlates("markov")
    assert not ranges.correlates("fault_tree") and not ranges.correlates("sd")


def _fault_tree(base: Path) -> Path:
    return build_example("fault_tree", base / "ft")


def _decision_tree(base: Path) -> Path:
    return build_example("decision_tree", base / "dt")


@pytest.fixture
def ft(built_once) -> Path:
    return built_once(_fault_tree)


@pytest.fixture
def dt(built_once) -> Path:
    return built_once(_decision_tree)


def test_analyse_runs_the_types_own_analysis(ft):
    from latris.operations.analysis_results import list_results

    before = len(list_results(root=ft))
    out = analyse_step.analyse("uncertainty", options_given={"runs": 200}, record=False, root=ft)
    assert out["model_type"] == "fault_tree" and out["result_kind"] == "ft-monte-carlo"  # the project's type
    assert out["run_id"] is None and out["result"]["runs"] == 200
    assert len(list_results(root=ft)) == before  # nothing recorded

    out = analyse_step.analyse("sensitivity", method="tornado", root=ft)
    assert out["result_kind"] == "ft-tornado" and out["run_id"] and out["commit_sha"]
    assert out["result"]["parameters"][0]["label"] == "Control fault"
    assert any("Control fault" in line for line in analyse_step.render(out))

    with pytest.raises(ValueError, match=r"metric doesn't apply to a Fault Tree sensitivity analysis \(ft-tornado\); "
                                         r"it takes output"):
        analyse_step.analyse("sensitivity", method="tornado", options_given={"metric": "peak"}, root=ft)


def test_range_commands(dt, monkeypatch):
    from typer.testing import CliRunner

    from latris.cli.app import app

    monkeypatch.chdir(dt)
    run = CliRunner().invoke
    r = run(app, ["--json", "range", "list"])
    assert r.exit_code == 0 and "Launched, high demand" in r.output and "normal" in r.output, r.output

    r = run(app, ["range", "correlate", "Launched, high demand", "Launched, low demand", "0.6",
                  "--rationale", "one finance model"])
    assert r.exit_code == 0, r.output
    data = ranges.list_ranges("decision_tree", root=dt)
    assert [(c["a_label"], c["b_label"], c["rho"]) for c in data["correlations"]] == [
        ("Launched, high demand", "Launched, low demand", 0.6)]

    r = run(app, ["range", "set", "Launched, high demand", "normal", "--mean", "500", "--sd", "100", "--row", "x"])
    assert r.exit_code != 0 and "--row doesn't apply to a Decision Tree range" in r.output, r.output

    r = run(app, ["range", "clear", "Launched, low demand"])  # takes its correlation with it
    assert r.exit_code == 0, r.output
    assert ranges.list_ranges("decision_tree", root=dt)["correlations"] == []

    r = run(app, ["--json", "analyse", "uncertainty", "--runs", "100", "--no-record"])
    assert r.exit_code == 0 and '"result_kind": "dt-psa"' in r.output, r.output
    r = run(app, ["analyse", "sensitivity", "-m", "tornado", "--no-record"])
    assert r.exit_code == 0 and "dt-tornado" in r.output, r.output

    r = run(app, ["range", "set", "Demand if launched", "--n", "50"])  # n alone: a Dirichlet
    assert r.exit_code == 0 and "dirichlet(n=50)" in r.output, r.output


def test_a_correlation_is_refused_where_the_analysis_samples_independently(ft):
    with pytest.raises(ValueError, match="samples its inputs independently; correlations are for decision_tree, "
                                         "markov"):
        ranges.set_correlation("fault_tree", "Control fault", "Pump A fails", 0.5, root=ft)


def test_routes(dt):
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    client = TestClient(create_app(project_root=dt))
    listed = client.get("/api/ranges").json()
    assert listed["model_type"] == "decision_tree" and listed["correlates"]
    assert {r["label"] for r in listed["ranges"]} >= {"Launched, high demand", "Launched, low demand"}

    res = client.post("/api/ranges", json={"target": "Launched, high demand", "distribution": "normal",
                                           "mean": 500, "sd": 80, "rationale": "narrower"})
    assert res.status_code == 200 and res.json()["result"]["params"]["sd"] == 80
    res = client.post("/api/ranges/correlation", json={"target": "Launched, high demand",
                                                       "other": "Launched, low demand", "rho": 0.4})
    assert res.status_code == 200 and res.json()["commit_sha"]
    assert client.post("/api/ranges/correlation", json={"target": "Launched, high demand",
                                                        "other": "Launched, low demand", "rho": 1.5}).status_code == 422
    assert client.post("/api/ranges/correlation/remove", json={"target": "Launched, high demand",
                                                               "other": "Launched, low demand"}).status_code == 200
    assert client.post("/api/ranges/clear", json={"target": "Launched, high demand"}).status_code == 200
    assert client.post("/api/ranges/clear", json={"target": "Launched, high demand"}).status_code == 422

    res = client.post("/api/analysis/uncertainty", json={"options": {"runs": 100}, "record": False})
    assert res.status_code == 200 and res.json()["result"]["result_kind"] == "dt-psa"
    assert res.json()["commit_sha"] is None
    res = client.post("/api/analysis/sensitivity", json={"method": "tornado"})
    assert res.status_code == 200 and res.json()["result"]["run_id"] and res.json()["commit_sha"]
    assert client.post("/api/analysis/sensitivity", json={}).status_code == 422  # several methods: say which
    assert client.post("/api/analysis/uncertainty", json={"model_type": "mcda"}).status_code == 422


def test_ranges_are_for_the_types_that_declare_where_a_value_is():
    typed = ranges._types()
    assert all(formalisms.get(t).range_slot is not None for t in typed)
    with pytest.raises(ValueError, match="ranges are for"):
        ranges.list_ranges("mcda")
