"""Influence and dependence by a cross-impact matrix (Godet's MICMAC): the kernel against maps worked by
hand, where the powers stop (a stable ranking, a map that never settles, a map without feedback), and the
result on a project (report section, claims, command, route, build spec)."""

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
from latris.operations import influence as inf
from latris.operations import nodes as node_ops
from latris.operations.analysis_results import get_result
from latris.operations.formalisms import influence as for_types
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.server.app import create_app
from tests.properties import PROPERTY

# A three-factor loop (Demand → Staff → Service → Demand) feeding Complaints, and Weather tied to nothing.
FACTORS = ["Demand", "Staff", "Service", "Complaints", "Weather"]
LOOP = [("Demand", "Staff"), ("Staff", "Service"), ("Service", "Demand"), ("Service", "Complaints"),
        ("Demand", "Complaints")]
CHAIN = [("A", "B"), ("B", "C"), ("A", "C")]  # no feedback: its longest chain is two links


def _by(p: dict) -> dict:
    return {r["id"]: r for r in p["by_factor"]}


def test_direct_figures_are_row_and_column_sums() -> None:
    p = inf.influence_dependence(FACTORS, LOOP, power=1)
    by = _by(p)
    assert {k: (r["direct_influence"], r["direct_dependence"]) for k, r in by.items()} == {
        "Demand": (2, 1), "Staff": (1, 1), "Service": (2, 1), "Complaints": (0, 2), "Weather": (0, 0)}
    assert (p["factors"], p["links"], p["mean_direct"], p["power"], p["settled"]) == (5, 5, 1.0, 1, None)
    # Above the mean of 1 on influence only, on dependence only, on neither.
    assert {k: r["direct_class"] for k, r in by.items()} == {
        "Demand": "influential", "Staff": "autonomous", "Service": "influential", "Complaints": "dependent",
        "Weather": "autonomous"}
    assert all(r["class"] == r["direct_class"] and not r["moved"] for r in by.values())
    assert by["Demand"]["influence"] == pytest.approx(0.4) and by["Complaints"]["dependence"] == pytest.approx(0.4)


def test_the_power_counts_chains_of_that_many_links() -> None:
    # Two links: Demand→Staff→Service; Staff→Service→Demand, →Complaints; Service→Demand→Staff, →Complaints.
    by = _by(inf.influence_dependence(FACTORS, LOOP, power=2))
    assert {k: (r["influence"], r["dependence"]) for k, r in by.items()} == {
        "Demand": (0.2, 0.2), "Staff": (0.4, 0.2), "Service": (0.4, 0.2), "Complaints": (0.0, 0.4),
        "Weather": (0.0, 0.0)}
    assert (by["Demand"]["class"], by["Staff"]["class"]) == ("autonomous", "influential")
    assert by["Demand"]["moved"] and by["Staff"]["moved"] and not by["Service"]["moved"]


def test_high_on_both_is_a_relay() -> None:
    p = inf.influence_dependence(["A", "B", "C", "D"], [("A", "B"), ("B", "A"), ("A", "C"), ("D", "A")], power=1)
    assert _by(p)["A"]["direct_class"] == "relay"
    assert p["classes"] == {"influential": 0, "relay": 1, "dependent": 0, "autonomous": 3}
    assert [inf.classify(3, 1, 4, 2), inf.classify(3, 3, 4, 2), inf.classify(1, 3, 4, 2), inf.classify(2, 2, 4, 2)] == [
        "influential", "relay", "dependent", "autonomous"]  # at the mean is not above it


def test_a_loop_of_three_never_settles_and_says_so() -> None:
    """Round a three-factor loop the order repeats every three powers, so no two powers running agree."""
    p = inf.influence_dependence(FACTORS, LOOP)
    assert (p["settled"], p["power"], p["cap"], p["longest_chain"]) == (False, inf.CAP, inf.CAP, None)
    assert p["by_factor"] == inf.influence_dependence(FACTORS, LOOP, power=2)["by_factor"]  # 20 = 2 mod 3
    assert "had not settled by power 20" in inf.how_far(p)
    assert inf.influence_dependence(FACTORS, LOOP, cap=4)["power"] == 4


def test_it_stops_where_the_ranking_is_stable() -> None:
    links = [*LOOP, ("Staff", "Demand")]  # a loop of two beside the loop of three: the order can settle
    p = inf.influence_dependence(FACTORS, links)
    k = p["power"]
    assert p["settled"] is True and 1 < k < inf.CAP and p["longest_chain"] is None
    at, before = (inf.influence_dependence(FACTORS, links, power=n) for n in (k, k - 1))
    assert p["by_factor"] == at["by_factor"]
    for figure in ("influence", "dependence"):
        order = [inf.ranking([round(r[figure] * 10**6) for r in q["by_factor"]]) for q in (at, before)]
        assert order[0] == order[1]
    assert f"stable at power {k}" in inf.how_far(p)


def test_a_map_without_feedback_counts_every_chain() -> None:
    """Its powers run out at the longest chain, so the default is the sum of them: A→B, A→C, A→B→C; B→C."""
    p = inf.influence_dependence(["A", "B", "C"], CHAIN)
    assert (p["power"], p["longest_chain"], p["settled"]) == (2, 2, None)
    assert {k: (r["influence"], r["dependence"], r["class"]) for k, r in _by(p).items()} == {
        "A": (0.75, 0.0, "influential"), "B": (0.25, 0.25, "autonomous"), "C": (0.0, 0.75, "dependent")}
    assert "no feedback" in inf.how_far(p) and "of any length (the longest has 2)" in inf.how_far(p)
    assert _by(inf.influence_dependence(["A", "B", "C"], CHAIN, power=2))["A"]["influence"] == 1.0  # A→B→C alone
    with pytest.raises(ValueError, match="no chain in the map has 9 links: the longest has 2"):
        inf.influence_dependence(["A", "B", "C"], CHAIN, power=9)
    assert not inf.has_feedback(inf.direct_matrix(["A", "B", "C"], CHAIN))
    assert inf.has_feedback(inf.direct_matrix(FACTORS, LOOP))


def test_what_is_and_is_not_a_link() -> None:
    m = inf.direct_matrix(["A", "B"], [("A", "B"), ("A", "B"), ("A", "A"), ("A", "Z")])
    assert m == [[0, 1], [0, 0]]  # twice counts once; a link to itself or out of the map is not counted
    assert inf.multiply([[0, 1], [1, 0]], [[0, 1], [1, 0]]) == [[1, 0], [0, 1]]
    assert inf.ranking([5, 9, 5, 0]) == (1, 0, 1, 2)
    for ids, links in ((["A"], []), (["A", "B"], []), ([], [])):
        with pytest.raises(ValueError, match="two factors or more with a link"):
            inf.influence_dependence(ids, links)
    with pytest.raises(ValueError, match="1 .direct only. or more"):
        inf.influence_dependence(["A", "B"], [("A", "B")], power=0)


def test_big_powers_stay_exact() -> None:
    """Chain counts outgrow a float; the classes are compared as whole numbers."""
    ids = [str(i) for i in range(12)]
    links = [(a, b) for a in ids for b in ids if a != b and (a, b) != ("0", "1")]
    p = inf.influence_dependence(ids, links, power=60)
    assert sum(r["influence"] for r in p["by_factor"]) == pytest.approx(1.0, abs=1e-4)
    assert _by(p)["0"]["class"] in ("dependent", "autonomous") and _by(p)["1"]["class"] in ("influential", "autonomous")


@PROPERTY
@given(st.integers(2, 7).flatmap(lambda n: st.tuples(st.just(n), st.sets(
    st.tuples(st.integers(0, n - 1), st.integers(0, n - 1)).filter(lambda e: e[0] != e[1]), min_size=1))),
    st.sampled_from([None, 1, 2, 3]))
def test_rules_that_hold_for_every_map(shape, power) -> None:
    n, edges = shape
    ids = [str(i) for i in range(n)]
    links = [(str(a), str(b)) for a, b in edges]
    try:
        p = inf.influence_dependence(ids, links, power=power)
    except ValueError as e:  # a power the map has no chain of
        assert power and "no chain in the map has" in str(e)
        return
    rows = p["by_factor"]
    assert sum(r["direct_influence"] for r in rows) == sum(r["direct_dependence"] for r in rows) == len(edges)
    assert sum(r["influence"] for r in rows) == pytest.approx(1.0, abs=1e-5)
    assert sum(r["dependence"] for r in rows) == pytest.approx(1.0, abs=1e-5)
    assert sum(p["classes"].values()) == n and all(r["moved"] == (r["class"] != r["direct_class"]) for r in rows)
    # Nothing that sends nothing is influential, and nothing that receives nothing depends.
    assert all(r["class"] in ("dependent", "autonomous") for r in rows if not r["direct_influence"])
    assert all(r["class"] in ("influential", "autonomous") for r in rows if not r["direct_dependence"])
    if power == 1:
        assert all(r["class"] == r["direct_class"] for r in rows)
    if power is None:
        assert (p["longest_chain"] is None) == inf.has_feedback(inf.direct_matrix(ids, links))
        assert p["power"] <= max(inf.CAP, n)


# ── on a project ──────────────────────────────────────────────────────────────────────────────────────


@pytest.fixture
def clinic(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "clinic"
    init_project(root, statement="Why do complaints rise?")
    update_selected_models(["cld"], root=root)
    for n in FACTORS:
        node_ops.add_node(n, root=root)
    for a, b in LOOP:
        edge_ops.add_edge(a, b, root=root)
    monkeypatch.chdir(root)
    return root


def test_every_whole_map_type_has_the_result_and_no_other() -> None:
    assert for_types.model_types() == list(formalisms.whole_map_types()) and for_types.model_types()
    for mt in for_types.model_types():
        owner, kind = formalisms.result_kind(inf.kind(mt))
        assert (owner, kind.step, kind.tool.name, kind.chart_kinds) == (
            mt, "analyse.structural", f"influence_{mt}", ("influence-plane",))
    assert not [k for mt, k in formalisms._owned() if k.kind.endswith("-influence") and mt not in for_types.model_types()]


def test_the_result_names_factors_most_influential_first(clinic: Path) -> None:
    p = inf.analyse("cld", power=1, root=clinic)
    assert [r["label"] for r in p["by_factor"]] == ["Demand", "Service", "Staff", "Weather", "Complaints"]
    assert p["model_type"] == "cld"
    with pytest.raises(ValueError, match="read from a whole map"):
        for_types.analyse("mcda", root=clinic)


def test_it_is_recorded_rendered_and_rerun_from_a_spec(clinic: Path) -> None:
    _, kind = formalisms.result_kind("cld-influence")
    _, run_id = inf.record(inf.analyse("cld", power=2, root=clinic), root=clinic)
    run, payload = get_result(run_id, root=clinic)
    assert payload is not None and run.result_kind == "cld-influence"
    assert run.output_summary.startswith("Influence and dependence of 5 factors: 2 influential, 0 relay, 1 dependent, "
                                         "2 autonomous; the indirect figures count chains of 2 links")
    assert "2 factor(s) change class once indirect links count" in run.output_summary
    text = "\n".join(kind.render(payload))
    assert "| influential | Service, Staff |" in text and "| relay | none |" in text
    assert "| Staff | 1 | 1 | autonomous | 40.0% | 20.0% | influential (changed) |" in text
    assert kind.charts(payload) == [("influence-plane", {})]
    out: dict[str, list[str]] = {"key_findings": [], "assumptions_limitations": []}
    kind.claims(payload, out)
    assert out["key_findings"] == [text.splitlines()[0]] and out["assumptions_limitations"] == []
    definition = kind.definition(payload)
    assert (definition.kind, definition.power) == ("cld_influence", 2)
    assert get_result(kind.run(definition, clinic), root=clinic)[1] == payload


def test_an_unsettled_ranking_is_a_stated_limitation(clinic: Path) -> None:
    _, kind = formalisms.result_kind("cld-influence")
    p = inf.analyse("cld", root=clinic)
    out: dict[str, list[str]] = {"key_findings": [], "assumptions_limitations": []}
    kind.claims(p, out)
    assert "had not settled by power 20" in out["assumptions_limitations"][0]
    assert kind.definition(p).power is None  # rerun the same way: until it settles


def test_the_command_and_the_route(clinic: Path) -> None:
    runner = CliRunner()
    shown = runner.invoke(app, ["analyse", "influence", "--power", "2", "--no-record"])
    assert shown.exit_code == 0, shown.output
    assert "influential" in shown.output and "power 2, as asked" in shown.output and "recorded" not in shown.output
    unsettled = runner.invoke(app, ["analyse", "influence"])
    assert "had not settled by power 20" in unsettled.output and "recorded" in unsettled.output
    client = TestClient(create_app(project_root=clinic))
    body = client.post("/api/analysis/influence", json={"power": 2}).json()
    result = body["result"]
    assert body["commit_sha"] and result["run_id"] and result["result_kind"] == "cld-influence"
    assert result["classes"] == {"influential": 2, "relay": 0, "dependent": 1, "autonomous": 2}
    assert result["by_factor"][0] == {
        "variable": "Service", "direct_influence": 2, "direct_dependence": 1, "direct_class": "influential",
        "influence": 0.4, "dependence": 0.2, "factor_class": "influential", "moved": False}
    assert client.post("/api/analysis/influence", json={"model_type": "mcda"}).status_code == 422


def test_a_project_with_no_type_is_refused_not_read_as_one(tmp_path: Path, git_identity, monkeypatch) -> None:
    root = tmp_path / "bare"
    init_project(root, statement="A map and nothing more")
    monkeypatch.chdir(root)
    result = CliRunner().invoke(app, ["analyse", "influence"])
    assert result.exit_code != 0 and "no model type yet" in result.output


def test_the_foundations_entry_names_its_types_in_a_process_that_loaded_nothing_else() -> None:
    """``operations/influence.py`` is told its types by the model types as they load. An entry that asks
    before anything loaded them would say it applies to nothing."""
    import subprocess
    import sys

    code = ("from latris.operations import foundations; "
            "print(next(f.applies_to for f in foundations.FOUNDATIONS if f.id == 'influence-dependence'))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert all(mt in out for mt in for_types.model_types()) and for_types.model_types()
