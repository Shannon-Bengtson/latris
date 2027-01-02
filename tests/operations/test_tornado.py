"""One-at-a-time sensitivity on a type's uncertainty problem (``operations/tornado.py``; latris#151)."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import formalisms, tornado
from latris.operations.uncertainty_problem import Problem
from latris.repo.layout import ProjectPaths
from latris.schema.attributes import ParameterUncertainty
from latris.testing import build_example
from tests.operations.technical_claims import technical_claims


def _spec(lo: float, hi: float) -> ParameterUncertainty:
    return ParameterUncertainty(target_id="x", distribution="uniform", params={"min": lo, "max": hi})


def test_each_input_swings_alone_over_its_central_ninety_percent():
    specs = {"a": _spec(0, 10), "b": _spec(0, 1)}
    prob = Problem(["a", "b"], {"a": "A", "b": "B"}, specs, {"a": 5.0, "b": 0.5},
                   lambda x: {"y": 3 * x["a"] + x["b"]}, "y")
    p = tornado.swing(prob)
    a, b = p["parameters"]
    assert (a["label"], a["low"], a["high"]) == ("A", 0.5, 9.5)
    assert (a["result_low"], a["result_high"], a["swing"]) == (2.0, 29.0, 27.0)  # B held at 0.5
    assert b["swing"] == pytest.approx(0.9) and p["baseline"] == 15.5 and p["runs"] == 5
    assert a["weak"]  # nobody checked the range


def test_a_set_of_probabilities_is_held_and_named():
    specs = {"a": _spec(0, 1), "s": ParameterUncertainty(target_id="s", distribution="dirichlet", params={"n": 10})}
    prob = Problem(["a", "s"], {"a": "A", "s": "S"}, specs, {"a": 0.5, "s": None},
                   lambda x: {"y": x["a"] + x["s"][0][0]}, "y", groups={"s": [[5.0, 5.0]]})
    p = tornado.swing(prob)
    assert [r["label"] for r in p["parameters"]] == ["A"] and p["held"] == ["S"]


def test_its_types_are_those_with_a_problem_and_no_tornado_of_their_own():
    types = tornado.model_types()
    assert types and all(formalisms.get(t).problem is not None for t in types)
    own = [f.model_type for f in formalisms.all_formalisms()
           if any(r.step == "analyse.sensitivity" and "tornado" in r.methods for r in f.results)]
    assert own and not set(types) & set(own)
    # Another analysis of its own at the step isn't a tornado: the equation model's sweep leaves it this one.
    swept = [f.model_type for f in formalisms.all_formalisms()
             if any(r.step == "analyse.sensitivity" and "tornado" not in r.methods for r in f.results)]
    assert swept and set(swept) <= set(types)


def _fault_tree(base: Path) -> Path:
    return build_example("fault_tree", base / "ft")


@pytest.fixture
def ft(built_once) -> Path:
    return built_once(_fault_tree)


def test_surfaces(ft, monkeypatch):
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.exporters.markdown import render
    from latris.operations.build import build_from_spec
    from latris.operations.formalisms import for_analysis
    from latris.operations.foundations import foundation_for_result
    from latris.operations.init import init_project
    from latris.operations.share_link import export_spec
    from latris.server.app import create_app

    root = ft
    monkeypatch.chdir(root)
    r = CliRunner().invoke(app, ["analyse", "sensitivity", "--method", "tornado"])
    assert r.exit_code == 0, r.output
    assert "ft-tornado" in r.output and "Control fault" in r.output

    md = render(ProjectPaths(root), model_type="fault_tree", ai=False, chart_markers=True)
    assert "Fault Tree: tornado of Loss of cooling" in md and "One-at-a-time sensitivity on the ranges" in md
    assert any(c.startswith("Loss of cooling:") for c in technical_claims("sensitivity", "fault_tree", root=root))
    assert foundation_for_result("ft-tornado", "fault_tree").id == "tornado"

    _, spec = export_spec(model_type="fault_tree", root=root)
    (a,) = [x for x in spec.analyses if x.kind == "ft_tornado"]
    assert a.output == "Loss of cooling"
    assert for_analysis("ft_tornado").run(a, root)
    other = root.parent / "rebuilt"
    init_project(other, statement="Q?")
    assert any(x.startswith("analysis-run") for x in build_from_spec(spec, root=other).analyses)

    client = TestClient(create_app(project_root=root))
    res = client.post("/api/analysis/sensitivity", json={"method": "tornado", "record": False})
    assert res.status_code == 200 and res.json()["commit_sha"] is None
    assert res.json()["result"]["result"]["parameters"][0]["label"] == "Control fault"
    assert client.post("/api/analysis/sensitivity", json={"model_type": "mcda", "method": "tornado"}).status_code == 422
