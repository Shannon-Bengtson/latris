"""Ranges on Markov values that hold for some cycles only (latris#118): `range set --from-cycle/--to-cycle
[--clock]`, sampled in the PSA and the global sensitivity analysis, offered by the predictor, and carried by a
build spec.

The expected values are worked by hand on a two-cycle model counted at the start of each cycle, with no
discounting: everyone starts Healthy (cost c₁ and utility 1 in cycle 1); a share 1 − p₁ is still Healthy in
cycle 2, where its cost is c₂. So cost = c₁ + c₂(1 − p₁) and outcome = 1 + (1 − p₁), with p₁ the probability of
Healthy → Dead in cycle 1 alone. The value for every cycle (here 0.2) acts only in cycle 2 and changes nothing.
"""

from __future__ import annotations

import pytest

from latris.operations import markov, psa, ranges
from latris.repo.project import require_project
from tests.operations import test_markov as MK

mk_project = MK.project


def _timed(root):
    """Healthy → Dead 0.2 in every cycle but 0.5 in cycle 1; Healthy costs 100 (every cycle) and 100 in cycle 2
    (a value of its own for that cycle); two yearly cycles counted at the start, no discounting."""
    for s in ("Healthy", "Dead"):
        markov.set_element(s, "state", root=root)
    markov.set_transition("Healthy -> Dead", 0.2, root=root)
    markov.set_transition("Healthy -> Dead", 0.5, to_cycle=1, root=root)
    markov.set_reward("Healthy", cost=100, utility=1, root=root)
    markov.set_reward("Healthy", cost=100, from_cycle=2, to_cycle=2, root=root)
    markov.set_start("Healthy", 1, root=root)
    markov.set_settings(num_cycles=2, discount_rate=0, half_cycle_correction=False, count_at="start", root=root)


def test_cells_name_the_cycles():
    span = psa.span_of(3, 5, None)
    assert span == (3, 5, "model") and psa.with_cycles("transition", span) == "transition@cycles3-5"
    assert psa.with_cycles("cost", psa.span_of(None, 2, "state")) == "cost@state1-2"
    assert psa.with_cycles("cost", psa.span_of(4, None, "model")) == "cost@cycles4-"
    for q in ("transition@cycles3-5", "cost@state1-2", "cost@cycles4-", "leaving"):
        base, span = psa.cycles_of(q)
        assert psa.with_cycles(base, span) == q
    assert psa.span_of(None, None, None) is None
    with pytest.raises(ValueError, match="--clock says how"):
        psa.span_of(None, None, "state")
    with pytest.raises(ValueError, match="--clock says how"):  # either clock: it only says how the cycles count
        psa.span_of(None, None, "model")


def test_a_timed_transition_is_sampled(mk_project):
    _timed(mk_project)
    point = markov.analyse(root=mk_project)["results"][0]
    assert point["cost"] == pytest.approx(150) and point["outcome"] == pytest.approx(1.5)
    e, _ = ranges.set_range("markov", "Healthy -> Dead", "uniform", {"min": 0.4, "max": 0.6}, to_cycle=1,
                            root=mk_project)
    assert e.parameter_cell_id == "markov:transition@cycles1-1"
    p = psa.run("markov", runs=2000, root=mk_project)
    (s,) = p["strategies"]
    # cost = 100 + 100(1 − p₁), p₁ ~ U(0.4, 0.6): mean 150, from 140 to 160; outcome 2 − p₁.
    assert s["cost"]["mean"] == pytest.approx(150, abs=0.1)
    assert (s["cost"]["min"], s["cost"]["max"]) == (pytest.approx(140, abs=0.1), pytest.approx(160, abs=0.1))
    assert s["outcome"]["mean"] == pytest.approx(1.5, abs=0.001)
    (d,) = p["drivers"]
    assert d["input"] == "P(Healthy → Dead), cycle 1" and d["spearman"] == pytest.approx(-1)
    assert "P(Healthy → Dead), cycle 1" not in p["fixed"]
    assert "P(Healthy → Dead)" in p["fixed"]  # the value for every cycle has no range: held


def test_a_timed_cost_is_sampled_and_listed(mk_project):
    _timed(mk_project)
    ranges.set_range("markov", "Healthy", "uniform", {"min": 50, "max": 150}, quantity="cost", from_cycle=2,
                     to_cycle=2, root=mk_project)
    p = psa.run("markov", runs=2000, root=mk_project)
    (s,) = p["strategies"]
    # cost = 100 + c₂ · 0.5, c₂ ~ U(50, 150): mean 150, from 125 to 175.
    assert s["cost"]["mean"] == pytest.approx(150, abs=0.1)
    assert (s["cost"]["min"], s["cost"]["max"]) == (pytest.approx(125, abs=0.1), pytest.approx(175, abs=0.1))
    assert "Healthy cost, cycle 2" not in p["fixed"] and "P(Healthy → Dead), cycle 1" in p["fixed"]
    listed = ranges.list_ranges("markov", root=mk_project)["ranges"]
    assert [r["parameter_cell_id"] for r in listed] == ["markov:cost@cycles2-2"]
    ranges.clear_range("markov", "Healthy", quantity="cost", from_cycle=2, to_cycle=2, root=mk_project)
    assert ranges.list_ranges("markov", root=mk_project)["ranges"] == []


def test_a_dirichlet_over_the_ways_out_for_some_cycles(mk_project):
    _timed(mk_project)
    ranges.set_range("markov", "Healthy", "dirichlet", {"n": 200}, quantity="leaving", to_cycle=1, root=mk_project)
    p = psa.run("markov", runs=2000, root=mk_project)
    (s,) = p["strategies"]
    # p₁ ~ Beta(100, 100) (the Dirichlet over leaving and staying): cost mean 150, sd 100·sd(p₁) ≈ 3.5.
    assert s["cost"]["mean"] == pytest.approx(150, abs=0.2)
    assert 140 < s["cost"]["p5"] < 147 and 153 < s["cost"]["p95"] < 160
    assert [d["input"] for d in p["drivers"]] == ["P(Healthy → Dead), cycle 1"]
    assert "P(Healthy → Dead), cycle 1" not in p["fixed"]
    with pytest.raises(ValueError, match="keep one"):  # the same value in two ranges
        ranges.set_range("markov", "Healthy -> Dead", "uniform", {"min": 0.4, "max": 0.6}, to_cycle=1,
                         root=mk_project)
        psa.run("markov", runs=50, root=mk_project)


def test_the_global_sensitivity_analysis_varies_timed_values(mk_project):
    from latris.operations import formalisms

    _timed(mk_project)
    ranges.set_range("markov", "Healthy -> Dead", "uniform", {"min": 0.4, "max": 0.6}, to_cycle=1,
                     root=mk_project)
    ranges.set_range("markov", "Healthy", "uniform", {"min": 50, "max": 150}, quantity="cost", from_cycle=2,
                     to_cycle=2, root=mk_project)
    prob = formalisms.get("markov").problem.build(require_project(mk_project), {})
    assert sorted(prob.labels.values()) == ["Healthy cost, cycle 2", "P(Healthy → Dead), cycle 1"]
    keys = {prob.labels[k]: k for k in prob.keys}
    out = prob.evaluate({keys["P(Healthy → Dead), cycle 1"]: 0.4, keys["Healthy cost, cycle 2"]: 60})
    assert out["Base case outcome"] == pytest.approx(1.6)  # 1 + (1 − 0.4)
    # cost = 100 + 60 · 0.6
    assert out["Base case cost"] == pytest.approx(136)


def test_refusals(mk_project):
    _timed(mk_project)
    with pytest.raises(ValueError, match="no transition probability for exactly cycles 1–3"):
        ranges.set_range("markov", "Healthy -> Dead", "uniform", {"min": 0.4, "max": 0.6}, to_cycle=3,
                         root=mk_project)
    with pytest.raises(ValueError, match="no utility for exactly cycle 2"):
        ranges.set_range("markov", "Healthy", "beta", {"mean": 0.9, "sd": 0.05}, quantity="utility", from_cycle=2,
                         to_cycle=2, root=mk_project)
    with pytest.raises(ValueError, match="--clock says how"):
        ranges.set_range("markov", "Healthy -> Dead", "uniform", {"min": 0.1, "max": 0.3}, clock="state",
                         root=mk_project)
    with pytest.raises(ValueError, match="--clock says how"):
        ranges.set_range("markov", "Healthy -> Dead", "uniform", {"min": 0.1, "max": 0.3}, clock="model",
                         root=mk_project)
    markov.set_hazard("Healthy -> Dead", "exponential", 0.1, root=mk_project)
    with pytest.raises(ValueError, match="a hazard holds for every cycle"):
        ranges.set_range("markov", "Healthy -> Dead", "lognormal", {"mean": 0.1, "sd": 0.01}, quantity="rate",
                         to_cycle=1, root=mk_project)


def test_by_time_in_the_state(mk_project):
    _timed(mk_project)
    markov.set_transition("Healthy -> Dead", 0.5, to_cycle=1, clock="state", root=mk_project)
    markov.remove_transition("Healthy -> Dead", to_cycle=1, root=mk_project)
    with pytest.raises(ValueError, match="no transition probability for exactly cycle 1\\b"):
        ranges.set_range("markov", "Healthy -> Dead", "uniform", {"min": 0.4, "max": 0.6}, to_cycle=1,
                         root=mk_project)
    e, _ = ranges.set_range("markov", "Healthy -> Dead", "uniform", {"min": 0.4, "max": 0.6}, to_cycle=1,
                            clock="state", root=mk_project)
    assert e.parameter_cell_id == "markov:transition@state1-1"
    p = psa.run("markov", runs=500, root=mk_project)
    assert p["drivers"][0]["input"] == "P(Healthy → Dead), cycle 1 in the state"
    assert p["strategies"][0]["cost"]["mean"] == pytest.approx(150, abs=0.2)


def test_one_strategys_own_timed_value(mk_project):
    MK._full(mk_project)
    markov.set_transition("Healthy -> Sick", 0.03, strategy="New drug", to_cycle=2, root=mk_project)
    markov.set_reward("Healthy", cost=2500, strategy="New drug", to_cycle=2, root=mk_project)
    with pytest.raises(ValueError, match="for Standard care for exactly cycles 1–2"):
        ranges.set_range("markov", "Healthy -> Sick", "beta", {"mean": 0.03, "sd": 0.01}, strategy="Standard care",
                         to_cycle=2, root=mk_project)
    ranges.set_range("markov", "Healthy -> Sick", "beta", {"mean": 0.03, "sd": 0.01}, strategy="New drug",
                     to_cycle=2, root=mk_project)
    ranges.set_range("markov", "Healthy", "gamma", {"mean": 2500, "sd": 300}, quantity="cost", strategy="New drug",
                     to_cycle=2, root=mk_project)
    p = psa.run("markov", runs=500, root=mk_project)
    spread = {s["strategy"]: s["cost"]["p95"] - s["cost"]["p5"] for s in p["strategies"]}
    assert spread["Standard care"] == pytest.approx(0) and spread["New drug"] > 100
    assert {d["input"] for d in p["drivers"]} == {"P(Healthy → Sick), cycles 1–2 under New drug",
                                                  "Healthy cost, cycles 1–2 under New drug"}


def test_one_strategys_dirichlet_over_its_own_and_shared_timed_ways_out(mk_project):
    """Under New drug, Healthy's ways out for cycles 1–2 are its own Healthy → Sick and the shared Healthy → Dead:
    a draw replaces its own, makes the shared one its own for those cycles, and leaves every other value alone."""
    from latris.operations import markov_psa

    MK._full(mk_project)
    markov.set_transition("Healthy -> Sick", 0.08, to_cycle=2, root=mk_project)
    markov.set_transition("Healthy -> Dead", 0.02, to_cycle=2, root=mk_project)
    markov.set_transition("Healthy -> Sick", 0.03, strategy="New drug", to_cycle=2, root=mk_project)
    ranges.set_range("markov", "Healthy", "dirichlet", {"n": 200}, quantity="leaving", strategy="New drug",
                     to_cycle=2, root=mk_project)
    m = markov.load(root=mk_project)
    drug, usual = (next(s for s in m.strategies if m.labels[s] == n) for n in ("New drug", "Standard care"))
    edge = {f"{m.labels[a]} -> {m.labels[b]}": e for e, (a, b) in m.edges.items()}
    scalar, sets, _, _, leaving, apply = markov_psa.inputs(m, ranges.entries("markov", require_project(mk_project)))
    (key,) = sets
    assert not scalar and leaving[key] == [edge["Healthy -> Dead"], edge["Healthy -> Sick"]]  # by where they go
    assert sets[key][1] == pytest.approx([0.02, 0.03, 0.95])  # the points: shared Dead, its own Sick, staying
    mm = apply({key: [0.04, 0.05, 0.91]})
    for cycle in (1, 2):
        assert mm.prob(edge["Healthy -> Dead"], drug, cycle).probability == pytest.approx(0.04)
        assert mm.prob(edge["Healthy -> Sick"], drug, cycle).probability == pytest.approx(0.05)
        # Standard care keeps the shared values for those cycles
        assert mm.prob(edge["Healthy -> Dead"], usual, cycle).probability == pytest.approx(0.02)
        assert mm.prob(edge["Healthy -> Sick"], usual, cycle).probability == pytest.approx(0.08)
    # after cycle 2 New drug's values for every cycle hold again: its own Sick, the shared Dead
    assert mm.prob(edge["Healthy -> Sick"], drug, 3).probability == pytest.approx(0.06)
    assert mm.prob(edge["Healthy -> Dead"], drug, 3).probability == pytest.approx(0.01)
    assert len(mm.timed_transitions[(edge["Healthy -> Sick"], drug)]) == 1  # its own replaced, not added to
    # the model itself is unchanged
    assert m.prob(edge["Healthy -> Dead"], drug, 1).probability == pytest.approx(0.02)
    assert m.prob(edge["Healthy -> Sick"], drug, 1).probability == pytest.approx(0.03)
    assert (edge["Healthy -> Dead"], drug) not in m.timed_transitions
    p = psa.run("markov", runs=300, root=mk_project)
    spread = {s["strategy"]: s["cost"]["p95"] - s["cost"]["p5"] for s in p["strategies"]}
    assert spread["Standard care"] == pytest.approx(0) and spread["New drug"] > 0
    assert {d["input"] for d in p["drivers"]} == {"P(Healthy → Dead), cycles 1–2 under New drug",
                                                  "P(Healthy → Sick), cycles 1–2 under New drug"}


def test_the_predictor_offers_and_replaces_timed_values(mk_project):
    from latris.operations.predictors.markov import MarkovPredictor

    _timed(mk_project)
    m = markov.load(root=mk_project)
    pred = MarkovPredictor(m)
    offered = {c.label: c for c in pred.inputs()}
    t, c = offered["P(Healthy → Dead), cycle 1"], offered["Healthy cost, cycle 2"]
    assert (t.cell, t.value) == ("markov:transition@cycles1-1", 0.5)
    assert (c.cell, c.value) == ("markov:cost@cycles2-2", 100)
    mm = pred.apply({f"{t.target_id}|{t.cell}": 0.3, f"{c.target_id}|{c.cell}": 40})
    cost, outcome, _ = markov.totals(mm, None)
    assert cost == pytest.approx(100 + 40 * 0.7) and outcome == pytest.approx(1.7)
    assert markov.totals(m, None)[:2] == (pytest.approx(150), pytest.approx(1.5))  # the model itself unchanged


def test_build_spec_round_trip(mk_project, tmp_path, git_identity):
    from latris.operations.build import build_from_spec
    from latris.operations.init import init_project
    from latris.operations.share_link import export_spec

    _timed(mk_project)
    ranges.set_range("markov", "Healthy -> Dead", "uniform", {"min": 0.4, "max": 0.6}, to_cycle=1,
                     root=mk_project)
    ranges.set_range("markov", "Healthy", "uniform", {"min": 50, "max": 150}, quantity="cost", from_cycle=2,
                     to_cycle=2, root=mk_project)
    ranges.set_correlation("markov", "Healthy -> Dead", "Healthy", 0.4, to_cycle=1, other_quantity="cost",
                           other_from_cycle=2, other_to_cycle=2, root=mk_project)
    _, spec = export_spec(model_type="markov", root=mk_project)
    got = {(r.target, r.quantity, r.from_cycle, r.to_cycle, r.clock) for r in spec.markov.ranges}
    assert got == {("Healthy -> Dead", "transition", 1, 1, "model"), ("Healthy", "cost", 2, 2, "model")}
    (c,) = spec.markov.correlations
    assert (c.to_cycle, c.other_from_cycle, c.other_to_cycle) == (1, 2, 2)
    other = tmp_path / "again"
    init_project(other, statement="Again?")
    build_from_spec(spec, root=other)
    assert {r.parameter_cell_id for r in ranges.entries("markov", require_project(other))} == {
        "markov:transition@cycles1-1", "markov:cost@cycles2-2"}
    assert len(ranges.correlations("markov", paths=require_project(other))) == 1


def test_cli_and_route(mk_project):
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.server.app import create_app

    _timed(mk_project)
    r = CliRunner().invoke(app, ["range", "set", "-t", "markov", "Healthy -> Dead", "uniform", "--min", "0.4", "--max",
                                 "0.6", "--to-cycle", "1"])
    assert r.exit_code == 0, r.output
    client = TestClient(create_app(project_root=mk_project))
    res = client.post("/api/ranges", json={"model_type": "markov", "target": "Healthy", "quantity": "cost",
                                           "distribution": "uniform", "min": 50, "max": 150, "from_cycle": 2,
                                           "to_cycle": 2})
    assert res.status_code == 200, res.text
    assert res.json()["result"]["parameter_cell_id"] == "markov:cost@cycles2-2"
    r = CliRunner().invoke(app, ["range", "correlate", "-t", "markov", "Healthy -> Dead", "Healthy", "0.3",
                                 "--to-cycle", "1", "--other-quantity", "cost", "--other-from-cycle", "2",
                                 "--other-to-cycle", "2"])
    assert r.exit_code == 0, r.output
    r = CliRunner().invoke(app, ["range", "clear", "-t", "markov", "Healthy -> Dead", "--to-cycle", "1"])
    assert r.exit_code == 0, r.output
    assert [x["parameter_cell_id"] for x in ranges.list_ranges("markov", root=mk_project)["ranges"]] == [
        "markov:cost@cycles2-2"]


def test_other_types_refuse_cycles(mk_project):
    from latris.operations.ranges import RangeOptions, slot

    with pytest.raises(ValueError, match="--from-cycle doesn't apply"):
        slot("decision_tree", "x", RangeOptions(from_cycle=2), root=mk_project)
