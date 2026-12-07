"""A fuzzy cognitive map's structural indices (Özesmi & Özesmi 2004): the kernel against the formulas
worked by hand, and the result on a project (report section, claims, command, route, build spec)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import edges as edge_ops
from latris.operations import formalisms
from latris.operations import nodes as node_ops
from latris.operations import view_attributes as va
from latris.operations.analysis_results import get_result
from latris.operations.fcm_indices import fcm_indices, hierarchy_index, project_indices, record, role
from latris.operations.init import init_project
from latris.server.app import create_app

# From → to, weight. Outdegrees: Fuel price 1.2, Driving 0.9, Bus use 0.4, Congestion 0.
LINKS = (("Fuel price", "Driving", -0.7), ("Driving", "Congestion", 0.9), ("Fuel price", "Bus use", 0.5),
         ("Bus use", "Driving", -0.4))
FACTORS = ("Fuel price", "Driving", "Congestion", "Bus use")


def _kernel(links=LINKS, factors=FACTORS, weights=None):
    named = [(f"{a}>{b}", a, b) for a, b, _ in links]
    given = {f"{a}>{b}": w for a, b, w in links} if weights is None else weights
    return fcm_indices(list(factors), named, given)


def test_degrees_are_sums_of_absolute_weights() -> None:
    by = {f["id"]: f for f in _kernel()["by_factor"]}
    assert (by["Fuel price"]["outdegree"], by["Fuel price"]["indegree"]) == pytest.approx((1.2, 0.0))
    assert (by["Driving"]["outdegree"], by["Driving"]["indegree"]) == pytest.approx((0.9, 1.1))
    assert (by["Congestion"]["outdegree"], by["Congestion"]["indegree"]) == pytest.approx((0.0, 0.9))
    assert by["Bus use"]["centrality"] == pytest.approx(0.4 + 0.5)
    assert {k: v["role"] for k, v in by.items()} == {
        "Fuel price": "transmitter", "Driving": "ordinary", "Congestion": "receiver", "Bus use": "ordinary"}


def test_the_map_level_indices() -> None:
    p = _kernel()
    assert (p["factors"], p["connections"]) == (4, 4)
    assert p["density"] == pytest.approx(4 / (4 * 3))
    assert p["connections_per_factor"] == pytest.approx(1.0)
    assert (p["transmitters"], p["receivers"], p["ordinary"], p["unconnected"]) == (1, 1, 2, 0)
    assert p["complexity"] == pytest.approx(1.0)
    # mean outdegree 0.625; squared deviations 0.330625 + 0.075625 + 0.390625 + 0.050625 = 0.8475
    assert p["hierarchy"] == pytest.approx(12 / (3 * 4 * 5) * 0.8475)


@pytest.mark.parametrize("n", [2, 3, 7, 20])
def test_the_hierarchy_index_runs_from_democratic_to_hierarchical(n: int) -> None:
    assert hierarchy_index([0.5] * n) == pytest.approx(0.0)
    assert hierarchy_index([float(i) for i in range(n)]) == pytest.approx(1.0)  # outdegrees 0 … N − 1


def test_edges_of_the_definitions() -> None:
    assert hierarchy_index([]) is None and hierarchy_index([1.0]) is None
    assert [role(1, 0), role(0, 1), role(1, 1), role(0, 0)] == ["transmitter", "receiver", "ordinary", "unconnected"]
    empty = fcm_indices([], [], {})
    assert (empty["density"], empty["connections_per_factor"], empty["complexity"], empty["hierarchy"]) == (
        None, None, None, None)
    # No transmitter (a two-factor loop): complexity has no value.
    loop = _kernel(links=(("A", "B", 0.5), ("B", "A", -0.5)), factors=("A", "B"))
    assert loop["complexity"] is None and loop["ordinary"] == 2 and loop["density"] == pytest.approx(1.0)


def test_a_link_with_no_weight_is_counted_and_adds_no_degree() -> None:
    p = _kernel(weights={"Fuel price>Driving": -0.7})
    assert p["connections"] == 4 and len(p["unweighted"]) == 3
    by = {f["id"]: f for f in p["by_factor"]}
    assert by["Fuel price"]["outdegree"] == pytest.approx(0.7) and by["Bus use"]["role"] == "unconnected"
    assert p["unconnected"] == 2
    # A link to a factor outside the map isn't the map's.
    assert fcm_indices(["A"], [("x", "A", "Z")], {"x": 1.0})["connections"] == 0


# ── on a project ──────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def town(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "town"
    init_project(root, statement="What drives congestion?")
    for n in FACTORS:
        node_ops.add_node(n, root=root)
    for a, b, w in LINKS:
        edge, _ = edge_ops.add_edge(a, b, root=root)
        va.set_view_attribute(edge.id, "fcm", "weight", str(w), root=root)
    monkeypatch.chdir(root)
    return root


def test_the_result_names_factors_most_central_first(town: Path) -> None:
    p = project_indices(town)
    assert [f["label"] for f in p["by_factor"]] == ["Driving", "Fuel price", "Congestion", "Bus use"]  # a tie keeps the map's order
    assert p["hierarchy"] == pytest.approx(0.1695) and p["unweighted"] == []
    edge_ops.add_edge("Congestion", "Bus use", root=town)
    assert project_indices(town)["unweighted"] == ["Congestion -> Bus use"]


def test_it_is_recorded_rendered_and_rerun_from_a_spec(town: Path) -> None:
    model_type, kind = formalisms.result_kind("fcm-indices")
    assert (model_type, kind.step, kind.tool.name) == ("fcm", "analyse.base_case", "fcm_indices")
    _, run_id = record(project_indices(town), root=town)
    run, payload = get_result(run_id, root=town)
    assert payload is not None and run.result_kind == "fcm-indices" and run.output_summary.startswith("Fuzzy cognitive map structure: 4 factors, 4")
    text = "\n".join(kind.render(payload))
    assert "| Density, C / (N(N − 1)) | 0.3333 |" in text and "| Complexity, R / T | 1 |" in text
    assert "| Fuel price | 1.2 | 0 | 1.2 | transmitter |" in text
    assert "no weight" not in text
    out: dict[str, list[str]] = {"key_findings": [], "assumptions_limitations": []}
    kind.claims(payload, out)
    assert out["key_findings"] == [text.splitlines()[0]] and out["assumptions_limitations"] == []
    definition = kind.definition(payload)
    assert definition.kind == "fcm_indices"
    assert get_result(kind.run(definition, town), root=town)[1] == payload


def test_unweighted_links_are_said_in_the_report_and_the_claims(town: Path) -> None:
    edge_ops.add_edge("Congestion", "Bus use", root=town)
    _, kind = formalisms.result_kind("fcm-indices")
    p = project_indices(town)
    text = "\n".join(kind.render(p))
    assert "1 link(s) have no weight" in text and "Congestion -> Bus use" in text
    out: dict[str, list[str]] = {"key_findings": [], "assumptions_limitations": []}
    kind.claims(p, out)
    assert "have no weight" in out["assumptions_limitations"][0]


def test_the_command_and_the_route(town: Path) -> None:
    runner = CliRunner()
    shown = runner.invoke(app, ["fcm", "indices", "--no-record"])
    assert shown.exit_code == 0, shown.output
    assert "density 0.333" in shown.output and "transmitter" in shown.output and "recorded" not in shown.output
    assert "recorded" in runner.invoke(app, ["fcm", "indices"]).output
    body = TestClient(create_app(project_root=town)).post("/api/fcm/indices", json={}).json()
    result = body["result"]
    assert body["commit_sha"] and result["run_id"]
    assert (result["transmitters"], result["receivers"], result["ordinary"]) == (1, 1, 2)
    assert result["by_factor"][0] == {"variable": "Driving", "outdegree": 0.9, "indegree": pytest.approx(1.1),
                                      "centrality": pytest.approx(2.0), "role": "ordinary"}
