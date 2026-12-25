"""`--json` output for the analysis and quantitative commands — what agents (and the
hosted MCP server's named tools) read instead of rich tables."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import edges as edge_ops
from latris.operations import nodes as node_ops
from latris.operations import view_attributes as va
from latris.operations.init import init_project
from latris.operations.project import select_model_types

runner = CliRunner()


def _json(*args: str) -> dict:
    r = runner.invoke(app, ["--json", *args])
    assert r.exit_code == 0, r.stdout
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.fixture
def loop(tmp_path: Path, git_identity, monkeypatch) -> Path:
    """Workload -> Burnout -> Departures -> Workload, all '+'."""
    root = tmp_path / "p"
    init_project(root, statement="Why do people leave?")
    select_model_types(["dag"], root=root)  # the one type here that accepts all four analyses below
    ids = [node_ops.add_node(n, kind="variable", root=root)[0].id for n in ("Workload", "Burnout", "Departures")]
    for a, b in zip(ids, ids[1:] + ids[:1], strict=True):
        edge, _ = edge_ops.add_edge(a, b, kind="causal", root=root)
        va.set_view_attribute(edge.id, "cld", "polarity", "+", root=root)
    monkeypatch.chdir(root)
    return root


def test_graph_analyses(loop: Path) -> None:
    loops = _json("analyse", "loops")["result"]["loops"]
    assert loops[0]["classification"] == "R" and set(loops[0]["labels"]) == {"Workload", "Burnout", "Departures"}
    effects = _json("analyse", "propagate", "Workload")["result"]["effects"]
    assert {e["label"]: e["effect"] for e in effects}["Departures"] == "+"
    paths = _json("analyse", "paths", "Workload", "Departures")["result"]["paths"]
    assert [n["label"] for n in paths[0]["nodes"]] == ["Workload", "Burnout", "Departures"]
    assert "blanket" in _json("analyse", "blanket", "Burnout")["result"]


def test_dag_identification(tmp_path: Path, git_identity, monkeypatch) -> None:
    root = tmp_path / "dag"
    init_project(root, statement="Does training cut turnover?")
    select_model_types(["dag"], root=root)
    n = {x: node_ops.add_node(x, kind="variable", root=root)[0].id for x in ("Size", "Training", "Turnover")}
    for a, b in (("Size", "Training"), ("Size", "Turnover"), ("Training", "Turnover")):
        edge_ops.add_edge(n[a], n[b], kind="causal", root=root)
    monkeypatch.chdir(root)
    assert _json("analyse", "adjustment-sets", "Training", "Turnover")["result"]["labels"] == [["Size"]]
    sep = _json("analyse", "d-sep", "Training", "Turnover", "--given", "Size")["result"]
    assert sep["d_separated"] is False and sep["given"] == ["Size"]


def test_fcm(loop: Path) -> None:
    _json("fcm", "set-weight", "Workload→Burnout", "0.8")
    weights = _json("fcm", "weights")["result"]
    assert {w["link"]: w["weight"] for w in weights}["Workload -> Burnout"] == 0.8
    run = _json("fcm", "infer", "--clamp", "Workload=1.0")["result"]
    assert {a["variable"]: a["clamped"] for a in run["activations"]}["Workload"] is True


def test_bn(tmp_path: Path, git_identity, monkeypatch) -> None:
    pytest.importorskip("pgmpy")
    root = tmp_path / "bn"
    init_project(root, statement="Will it be wet?")
    rain = node_ops.add_node("Rain", kind="variable", root=root)[0]
    wet = node_ops.add_node("Wet", kind="variable", root=root)[0]
    edge_ops.add_edge(rain.id, wet.id, kind="causal", root=root)
    monkeypatch.chdir(root)

    not_ready = runner.invoke(app, ["--json", "check", "structure", "--type", "bn"])
    assert not_ready.exit_code == 1 and json.loads(not_ready.stdout.strip().splitlines()[-1])["result"][0]["ready"] is False
    _json("bn", "set-state-space", "Rain", "yes,no")
    _json("bn", "set-state-space", "Wet", "yes,no")
    _json("bn", "set-cpt", "Rain", "--probs", "0.2,0.8")
    assert "commit_sha" in _json("bn", "set-cpt", "Wet", "--parents", "Rain", "--probs", "0.9,0.1,0.1,0.9")
    assert _json("check", "structure", "--type", "bn")["result"][0]["ready"] is True
    assert _json("bn", "state-spaces")["result"]["state_spaces"][0]["states"] == ["yes", "no"]
    cpts = {c["label"]: c for c in _json("bn", "cpts")["result"]["cpts"]}
    assert cpts["Wet"]["rows"][0]["parent_states"] == {rain.id: "yes"} and cpts["Wet"]["parent_labels"] == ["Rain"]
    post = _json("bn", "query", "-e", "Rain=yes", "-q", "Wet")["result"]
    assert post["evidence"] == {rain.id: "yes"} and post["marginals"][wet.id]["yes"] == pytest.approx(0.9)
    assert post["labels"][wet.id] == "Wet" and post["run_id"]
    assert _json("bn", "marginals")["result"]["marginals"][rain.id]["yes"] == pytest.approx(0.2)
    sens = _json("analyse", "sensitivity", "--type", "bn", "-m", "tornado", "--target", "Wet", "--state", "yes",
                 "--no-record")["result"]
    assert sens["result_kind"] == "bn-sensitivity" and sens["result"]["findings"]

    # Queries are recorded: the latest of each (query, evidence) shows in reports, with its priors.
    _json("bn", "query", "-e", "Rain=yes", "-q", "Wet")
    shown = _json("results", "list")["result"]["results"]
    assert sorted(r["run"]["result_kind"] for r in shown) == ["bn-query", "bn-query"]  # the query + the prior marginals
    from latris.operations import analysis_results as ar

    query = next(r for r in ar.report_results(root=root) if r.payload["evidence"])
    wet = next(k for k, v in query.payload["labels"].items() if v == "Wet")
    assert query.payload["priors"][wet]["yes"] == pytest.approx(0.2 * 0.9 + 0.8 * 0.1)
    assert not query.stale
    _json("bn", "set-cpt", "Rain", "--probs", "0.3,0.7")
    assert all(r.stale for r in ar.report_results(root=root))


def test_sd(sd_bathtub_root, monkeypatch) -> None:
    monkeypatch.chdir(sd_bathtub_root)
    assert _json("check", "structure", "--type", "sd")["result"][0]["ready"] is True
    assert {r["label"]: r["value"] for r in _json("sd", "roles")["result"]["roles"]}["Water"] == "stock"
    assert _json("sd", "stocks")["result"]["stocks"][0]["initial_value"] == 100
    assert any(e["expression"] == "water * drain_rate" for e in _json("sd", "equations")["result"]["equations"])
    assert _json("sd", "constants")["result"]["count"] and _json("sd", "tables")["result"]["tables"] == []
    assert "commit_sha" in _json("sd", "set-constant", "Drain Rate", "0.2", "-u", "1/year")
    run = _json("sd", "simulate", "--final-time", "10", "--no-record", "--max-points", "50")["result"]
    water = next(k for k, label in run["baseline"]["labels"].items() if label == "Water")
    assert run["success"] and run["baseline"]["series"][water][0] == 100 and len(run["baseline"]["times"]) <= 60


def test_interpretation_sections(loop: Path) -> None:
    from latris.operations.project import update_selected_models

    update_selected_models(["cld"])
    made = _json("interpret", "initialise")["result"]["sections"]
    assert any(s["claims"] for s in made)
    listed = _json("interpret", "list")["result"]["sections"]
    assert {s["section_type"] for s in listed} == {s["section_type"] for s in made}
    assert all(s["title"] for s in listed)
