"""Network measures of a map: each measure against a map worked by hand, how each treats direction, sign,
weights and unconnected parts, what drives a factor and the shortest path; and the result on a project
(report section with its definitions, claims, commands, routes, build spec)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import edges as edge_ops
from latris.operations import formalisms
from latris.operations import network_measures as nm
from latris.operations import nodes as node_ops
from latris.operations import view_attributes as va
from latris.operations.analysis_results import get_result
from latris.operations.formalisms import network_measures as for_types
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.server.app import create_app
from tests.properties import PROPERTY

# Two loops of three joined by one link (C → D), and G tied to nothing.
IDS = list("ABCDEFG")
LINKS = [("A", "B"), ("B", "C"), ("C", "A"), ("C", "D"), ("D", "E"), ("E", "F"), ("F", "D")]


def _by(p: dict) -> dict:
    return {r["id"]: r for r in p["by_factor"]}


def test_degrees_reach_and_outcomes_follow_direction() -> None:
    by = _by(nm.measures(IDS, LINKS, outcomes={"E", "A"}))
    assert (by["C"]["in_degree"], by["C"]["out_degree"]) == (1, 2)
    assert (by["D"]["in_degree"], by["D"]["out_degree"]) == (2, 1)
    # The first loop reaches the second and not the other way round.
    assert (by["A"]["reach"], by["A"]["reached_by"]) == (5, 2) and (by["E"]["reach"], by["E"]["reached_by"]) == (2, 5)
    assert (by["B"]["outcomes_reached"], by["D"]["outcomes_reached"]) == (2, 1)
    assert (by["A"]["outcomes_reached"], by["E"]["outcomes_reached"]) == (1, 0)  # itself is not counted
    assert by["G"] == {**by["G"], "in_degree": 0, "out_degree": 0, "reach": 0, "reached_by": 0, "closeness": 0.0,
                       "betweenness": 0.0, "eigenvector": 0.0, "part": 2}


def test_betweenness_is_the_share_of_shortest_directed_paths() -> None:
    by = _by(nm.measures(IDS, LINKS))
    # Through C: A→D, A→E, A→F, B→D, B→E, B→F and B→A: 7 of the (N − 1)(N − 2) = 30 ordered pairs.
    assert by["C"]["betweenness"] == pytest.approx(7 / 30, abs=1e-6)
    assert by["D"]["betweenness"] == pytest.approx(7 / 30, abs=1e-6)  # A, B, C → E, F (6) and F → E
    assert by["A"]["betweenness"] == pytest.approx(1 / 30, abs=1e-6)  # C → B alone
    # Two shortest paths share the credit: A→B→D and A→C→D give B and C half each, of (4 − 1)(4 − 2) = 6.
    diamond = _by(nm.measures(list("ABCD"), [("A", "B"), ("A", "C"), ("B", "D"), ("C", "D")]))
    assert diamond["B"]["betweenness"] == diamond["C"]["betweenness"] == pytest.approx(0.5 / 6, abs=1e-6)


def test_closeness_scales_by_the_share_of_the_map_reached() -> None:
    by = _by(nm.measures(IDS, LINKS))
    # C reaches 5 of 6 others in 1 + 1 + 2 + 2 + 3 = 9 steps: (5/6) × (5/9).
    assert by["C"]["closeness"] == pytest.approx(5 / 6 * 5 / 9, abs=1e-6)
    # D reaches 2 in 1 + 2 = 3 steps: (2/6) × (2/3): less than C, though each of its steps is as short.
    assert by["D"]["closeness"] == pytest.approx(2 / 6 * 2 / 3, abs=1e-6)
    assert nm.closeness({}, 5) == 0.0 and nm.closeness({"x": 1}, 1) == 0.0


def test_eigenvector_centrality_ignores_direction_and_is_scaled_in_each_part() -> None:
    by = _by(nm.measures(IDS, LINKS))
    # Two triangles joined at C–D: the joined pair scores 1, the others 1/√2.
    assert by["C"]["eigenvector"] == by["D"]["eigenvector"] == pytest.approx(1.0)
    assert by["A"]["eigenvector"] == pytest.approx(2 ** -0.5, abs=1e-5)
    # A second part has its own highest at 1, however small it is.
    two = _by(nm.measures([*IDS, "H"], [*LINKS, ("G", "H")]))
    assert (two["G"]["eigenvector"], two["H"]["eigenvector"], two["G"]["part"]) == (1.0, 1.0, 2)
    # A chain would alternate under plain power iteration; here it settles: the middle of three is highest.
    chain = _by(nm.measures(list("ABC"), [("A", "B"), ("B", "C")]))
    assert chain["B"]["eigenvector"] == 1.0 and chain["A"]["eigenvector"] == pytest.approx(2 ** -0.5, abs=1e-5)
    # Reversing every link changes nothing: direction is not read.
    back = _by(nm.measures(IDS, [(b, a) for a, b in LINKS]))
    assert {k: r["eigenvector"] for k, r in back.items()} == {k: r["eigenvector"] for k, r in by.items()}


def test_communities_are_the_two_loops_and_never_span_parts() -> None:
    p = nm.measures(IDS, LINKS)
    by = _by(p)
    assert [by[i]["community"] for i in IDS] == [1, 1, 1, 2, 2, 2, 3]
    # 7 links; each loop holds 3 with 7 link-ends: 2 × (3/7 − (7/14)²).
    assert (p["communities"], p["parts"]) == (3, 2) and p["modularity"] == pytest.approx(2 * (3 / 7 - 0.25), abs=1e-6)
    groups, q = nm.communities(list("AB"), {"A": set(), "B": set()})
    assert groups == [["A"], ["B"]] and q == 0.0


def test_weights_enter_the_weighted_degrees_alone_by_their_size() -> None:
    weights = {("A", "B"): -0.6, ("B", "C"): 0.4, ("C", "A"): None}
    p = nm.measures(list("ABC"), [("A", "B"), ("B", "C"), ("C", "A")], weights=weights)
    by = _by(p)
    assert (by["B"]["weighted_in"], by["B"]["weighted_out"]) == (0.6, 0.4)  # −0.6 adds 0.6
    assert (by["A"]["weighted_in"], by["C"]["weighted_out"]) == (0.0, 0.0) and p["unweighted"] == [("C", "A")]
    plain = _by(nm.measures(list("ABC"), [("A", "B"), ("B", "C"), ("C", "A")]))
    assert plain["B"]["weighted_in"] is None
    for measure in ("betweenness", "closeness", "eigenvector", "community"):
        assert [by[i][measure] for i in "ABC"] == [plain[i][measure] for i in "ABC"]


def test_what_is_not_a_link() -> None:
    p = nm.measures(list("AB"), [("A", "B"), ("A", "B"), ("A", "A"), ("A", "Z")])
    assert p["links"] == 1 and _by(p)["A"]["out_degree"] == 1


def test_what_drives_a_factor_upstream() -> None:
    found = nm.drivers(IDS, LINKS, "D")
    assert [(d["id"], d["steps"], d["next"]) for d in found] == [
        ("C", 1, "D"), ("F", 1, "D"), ("B", 2, "C"), ("E", 2, "F"), ("A", 3, "B")]
    assert [d["id"] for d in nm.drivers(IDS, LINKS, "D", steps=2)] == ["C", "F", "B", "E"]
    assert nm.drivers(IDS, LINKS, "G") == []
    diamond = nm.drivers(list("ABCD"), [("A", "B"), ("A", "C"), ("B", "D"), ("C", "D")], "D")
    assert diamond[-1] == {"id": "A", "steps": 2, "shortest_chains": 2, "next": "B"}
    with pytest.raises(ValueError, match="steps is 1 or more"):
        nm.drivers(IDS, LINKS, "D", steps=0)


def test_the_shortest_directed_path() -> None:
    assert nm.shortest_path(IDS, LINKS, "A", "F") == {"path": list("ABCDEF"), "steps": 5, "shortest_chains": 1}
    assert nm.shortest_path(IDS, LINKS, "F", "A") is None  # the link between the loops runs one way
    assert nm.shortest_path(IDS, LINKS, "A", "A") is None
    diamond = nm.shortest_path(list("ABCD"), [("A", "B"), ("A", "C"), ("B", "D"), ("C", "D")], "A", "D")
    assert diamond == {"path": ["A", "B", "D"], "steps": 2, "shortest_chains": 2}


@PROPERTY
@given(st.integers(1, 7).flatmap(lambda n: st.tuples(st.just(n), st.sets(
    st.tuples(st.integers(0, n - 1), st.integers(0, n - 1)).filter(lambda e: e[0] != e[1])))))
def test_rules_that_hold_for_every_map(shape) -> None:
    n, edges = shape
    ids = [str(i) for i in range(n)]
    links = [(str(a), str(b)) for a, b in edges]
    p = nm.measures(ids, links)
    rows = p["by_factor"]
    assert sum(r["in_degree"] for r in rows) == sum(r["out_degree"] for r in rows) == len(edges)
    assert all(0 <= r[m] <= 1 + 1e-9 for r in rows for m in ("betweenness", "closeness", "eigenvector"))
    assert all(r["reach"] >= r["out_degree"] and r["reached_by"] >= r["in_degree"] for r in rows)
    assert {r["part"] for r in rows} == set(range(1, p["parts"] + 1))
    assert {r["community"] for r in rows} == set(range(1, p["communities"] + 1))
    assert -0.5 <= p["modularity"] <= 1
    by = _by(p)
    home: dict[int, set[int]] = {}
    for r in rows:
        home.setdefault(r["community"], set()).add(r["part"])
        assert (r["eigenvector"] == 0) == (r["in_degree"] + r["out_degree"] == 0)
    assert all(len(v) == 1 for v in home.values())  # a community never spans parts
    for a, b in links:
        assert by[a]["part"] == by[b]["part"]
        assert any(d["id"] == a and d["steps"] == 1 for d in nm.drivers(ids, links, b))
        assert nm.shortest_path(ids, links, a, b)["steps"] == 1
    for r in rows:  # upstream and downstream agree
        assert len(nm.drivers(ids, links, r["id"])) == r["reached_by"]


# ── on a project ──────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def clinic(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "clinic"
    init_project(root, statement="Why do complaints rise?")
    update_selected_models(["cld", "fcm"], root=root)
    for n in ("Demand", "Staff", "Service", "Complaints", "Weather"):
        node_ops.add_node(n, root=root)
    for a, b, w in (("Demand", "Staff", 0.5), ("Staff", "Service", 0.8), ("Service", "Demand", -0.3),
                    ("Service", "Complaints", -0.9)):
        edge, _ = edge_ops.add_edge(a, b, root=root)
        va.set_view_attribute(edge.id, "fcm", "weight", str(w), root=root)
    monkeypatch.chdir(root)
    return root


def test_every_whole_map_type_has_the_result() -> None:
    assert for_types.model_types() == list(formalisms.whole_map_types()) and for_types.model_types()
    for mt in for_types.model_types():
        owner, kind = formalisms.result_kind(nm.kind(mt))
        assert (owner, kind.step, kind.tool.name) == (mt, "analyse.structural", f"network_{mt}")


def test_weighted_degrees_only_where_the_links_carry_numbers(clinic: Path) -> None:
    fcm, cld = for_types.analyse("fcm", root=clinic), for_types.analyse("cld", root=clinic)
    by = {r["label"]: r for r in fcm["by_factor"]}
    assert fcm["weighted"] and (by["Service"]["weighted_in"], by["Service"]["weighted_out"]) == (0.8, 1.2)
    assert "weighted degree" in fcm["definitions"]
    assert not cld["weighted"] and "weighted degree" not in cld["definitions"]  # a sign is not a weight
    assert all(r["weighted_in"] is None for r in cld["by_factor"])
    assert set(cld["definitions"]) == {"degree", "betweenness", "closeness", "eigenvector", "reach", "community"}
    edge_ops.add_edge("Weather", "Demand", root=clinic)
    assert for_types.analyse("fcm", root=clinic)["unweighted"] == ["Weather -> Demand"]
    with pytest.raises(ValueError, match="read from a whole map"):
        for_types.analyse("mcda", root=clinic)


def test_it_is_recorded_rendered_with_its_definitions_and_rerun_from_a_spec(clinic: Path) -> None:
    _, kind = formalisms.result_kind("fcm-network")
    _, run_id = nm.record(for_types.analyse("fcm", root=clinic), root=clinic)
    run, payload = get_result(run_id, root=clinic)
    assert payload is not None and run.result_kind == "fcm-network"
    assert run.output_summary.startswith("Network measures of 5 factors and 4 links: 2 connected part(s)")
    assert "most paths run through Service" in run.output_summary
    text = "\n".join(kind.render(payload))
    assert "| Factor | In | Out | Weight in | Weight out | Betweenness | Closeness | Eigenvector |" in text
    assert "How each measure is computed here:" in text
    for said in ("a link counts once whatever its sign", "a weight of −0.6 adds 0.6", "compare within a part, not across",
                 "A pair with no directed path adds nothing", "never spans unconnected parts"):
        assert said in text, said
    out: dict[str, list[str]] = {"key_findings": [], "assumptions_limitations": []}
    kind.claims(payload, out)
    assert out["key_findings"] == [text.splitlines()[0]]
    assert "2 unconnected parts" in out["assumptions_limitations"][0]
    definition = kind.definition(payload)
    assert definition.kind == "fcm_network"
    assert get_result(kind.run(definition, clinic), root=clinic)[1] == payload


def test_the_commands_and_the_routes(clinic: Path) -> None:
    runner = CliRunner()
    shown = runner.invoke(app, ["analyse", "network", "--type", "fcm", "--no-record"])
    assert shown.exit_code == 0, shown.output
    assert "Service" in shown.output and "betweenness:" in shown.output and "recorded" not in shown.output
    assert "recorded" in runner.invoke(app, ["analyse", "network"]).output
    up = runner.invoke(app, ["analyse", "drivers", "Complaints", "--steps", "2"])
    assert up.exit_code == 0 and "Service" in up.output and "Staff" in up.output and "Demand" not in up.output
    assert "nothing drives Weather" in runner.invoke(app, ["analyse", "drivers", "Weather"]).output
    path = runner.invoke(app, ["analyse", "shortest-path", "Demand", "Complaints"])
    assert "Demand → Staff → Service → Complaints" in path.output and "3 link(s)" in path.output
    assert "no chain of directed links" in runner.invoke(app, ["analyse", "shortest-path", "Complaints", "Demand"]).output

    client = TestClient(create_app(project_root=clinic))
    body = client.post("/api/analysis/network", json={"model_type": "cld"}).json()
    result = body["result"]
    assert body["commit_sha"] and result["run_id"] and result["result_kind"] == "cld-network"
    assert result["by_factor"][0]["variable"] == "Service" and result["weighted"] is False
    drivers = client.get("/api/analysis/drivers/Complaints").json()
    assert [(d["label"], d["steps"], d["next_label"]) for d in drivers["drivers"]] == [
        ("Service", 1, "Complaints"), ("Staff", 2, "Service"), ("Demand", 3, "Staff")]
    found = client.get("/api/analysis/shortest-path", params={"from_node": "Staff", "to_node": "Demand"}).json()
    assert (found["found"], found["labels"], found["steps"]) == (True, ["Staff", "Service", "Demand"], 2)
    none = client.get("/api/analysis/shortest-path", params={"from_node": "Weather", "to_node": "Demand"}).json()
    assert (none["found"], none["node_ids"], none["steps"]) == (False, [], None)
