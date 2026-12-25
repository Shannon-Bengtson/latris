"""Markov cohort model: the trace, discounting, half-cycle correction, incremental analysis, surfaces."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from latris.operations import edges as edge_ops
from latris.operations import markov, ranges
from latris.operations import nodes as node_ops
from latris.operations.checks.structure import structure
from latris.operations.init import init_project


def test_incremental_dominance_and_extended_dominance():
    rows = markov.incremental([
        {"strategy": "A", "cost": 0, "outcome": 0}, {"strategy": "B", "cost": 100, "outcome": 1.0},
        {"strategy": "C", "cost": 300, "outcome": 1.5}, {"strategy": "D", "cost": 400, "outcome": 2.0},
        {"strategy": "E", "cost": 350, "outcome": 0.9},
    ])
    by = {r["strategy"]: r for r in rows}
    assert by["E"]["status"] == "dominated" and by["E"]["versus"] == "B"
    assert by["C"]["status"] == "extendedly dominated"
    assert by["B"]["icer"] == pytest.approx(100)
    assert by["D"]["icer"] == pytest.approx(300) and by["D"]["versus"] == "B"


def _build_project(base: Path):
    root = base / "cohort"
    init_project(root, statement="Is the new drug worth its cost?")
    for n in ("Healthy", "Sick", "Dead", "Standard care", "New drug"):
        node_ops.add_node(n, root=root)
    for a, b in (("Healthy", "Sick"), ("Healthy", "Dead"), ("Sick", "Dead")):
        edge_ops.add_edge(a, b, root=root)
    return root


@pytest.fixture
def project(built_once, monkeypatch):
    root = built_once(_build_project)
    monkeypatch.chdir(root)
    return root


def _tiny(root):
    """Healthy → Dead at 0.5 per cycle; Healthy costs 100 and is worth 1 a year; two yearly cycles."""
    for s in ("Healthy", "Dead"):
        markov.set_element(s, "state", root=root)
    markov.set_transition("Healthy -> Dead", 0.5, root=root)
    markov.set_reward("Healthy", cost=100, utility=1, root=root)
    markov.set_start("Healthy", 1, root=root)
    markov.set_settings(num_cycles=2, discount_rate=0, half_cycle_correction=False, root=root)


def test_trace_by_hand(project):
    _tiny(project)
    r = markov.analyse(root=project)["results"][0]
    assert r["strategy"] == "Base case"
    assert r["cost"] == pytest.approx(150) and r["outcome"] == pytest.approx(1.5)
    assert r["final"] == {"Healthy": pytest.approx(0.25), "Dead": pytest.approx(0.75)}
    markov.set_settings(half_cycle_correction=True, root=project)
    r = markov.analyse(root=project)["results"][0]
    assert r["cost"] == pytest.approx(112.5) and r["outcome"] == pytest.approx(1.125)
    markov.set_settings(half_cycle_correction=False, discount_rate=0.1, outcome_discount_rate=0.0, root=project)
    r = markov.analyse(root=project)["results"][0]
    assert r["cost"] == pytest.approx(100 + 50 / 1.1) and r["outcome"] == pytest.approx(1.5)
    markov.set_settings(time_units="months", root=project)
    r = markov.analyse(root=project)["results"][0]
    assert r["outcome"] == pytest.approx(1.5 / 12)  # utility accrues per year


def _full(root):
    for s in ("Healthy", "Sick", "Dead"):
        markov.set_element(s, "state", root=root)
    for s in ("Standard care", "New drug"):
        markov.set_element(s, "strategy", root=root)
    markov.set_transition("Healthy -> Sick", 0.10, source_id="registry", root=root)
    markov.set_transition("Healthy -> Sick", 0.06, strategy="New drug", source_id="trial", root=root)
    markov.set_transition("Healthy -> Dead", 0.01, root=root)
    markov.set_transition("Sick -> Dead", 0.20, root=root)
    markov.set_reward("Healthy", cost=500, utility=0.95, root=root)
    markov.set_reward("Healthy", cost=1500, strategy="New drug", root=root)  # drug cost while healthy
    markov.set_reward("Sick", cost=3000, utility=0.6, root=root)
    markov.set_reward("Dead", cost=0, utility=0, root=root)
    markov.set_start("Healthy", 1, root=root)
    markov.set_settings(num_cycles=30, wtp=20000, cost_units="£", outcome_units="QALY", root=root)


def test_readiness_and_problems(project):
    assert {"mk_too_few_states", "mk_no_start"} <= {g.kind for g in structure("markov", root=project).gaps}
    _full(project)
    assert structure("markov", root=project).ready
    markov.set_transition("Healthy -> Dead", 0.95, root=project)
    assert {p.kind for p in markov.structure_problems(root=project)} == {"mk_prob_sum"}


def test_cost_effectiveness(project):
    _full(project)
    p = markov.analyse(root=project)
    res = {r["strategy"]: r for r in p["results"]}
    assert res["New drug"]["cost"] > res["Standard care"]["cost"]
    assert res["New drug"]["outcome"] > res["Standard care"]["outcome"]
    inc = {r["strategy"]: r for r in p["incremental"]}
    icer = ((res["New drug"]["cost"] - res["Standard care"]["cost"])
            / (res["New drug"]["outcome"] - res["Standard care"]["outcome"]))
    assert inc["New drug"]["icer"] == pytest.approx(icer) and inc["New drug"]["versus"] == "Standard care"
    nmb = {k: 20000 * res[k]["outcome"] - res[k]["cost"] for k in res}
    assert p["choice"] == max(nmb, key=nmb.get)
    assert "ICER of New drug vs Standard care" in markov.describe(p)


def test_setter_rules(project):
    _full(project)
    with pytest.raises(ValueError, match="between two states"):
        node_ops.add_node("Clinic", root=project)
        edge_ops.add_edge("Clinic", "Sick", root=project)
        markov.set_transition("Clinic -> Sick", 0.1, root=project)
    with pytest.raises(ValueError, match="not a strategy"):
        markov.set_transition("Healthy -> Sick", 0.1, strategy="Sick", root=project)
    with pytest.raises(ValueError, match="nothing to set"):
        markov.set_reward("Sick", root=project)
    from latris.operations.view_roles import set_role

    with pytest.raises(ValueError, match="costs and outcomes"):
        set_role("Sick", "markov", "outcome", root=project)


SPEC = """
model_type: markov
factors: [{label: Well}, {label: Ill}, {label: Dead}, {label: Usual care}, {label: Screening}]
links:
  - {from: Well, to: Ill}
  - {from: Ill, to: Dead}
markov:
  elements:
    - {node: Well, type: state}
    - {node: Ill, type: state}
    - {node: Dead, type: state}
    - {node: Usual care, type: strategy}
    - {node: Screening, type: strategy}
  settings: {num_cycles: 20, wtp: 30000, cost_units: £, outcome_units: QALY}
  transitions:
    - {link: Well -> Ill, probability: 0.05, source: cohort-study, verified: true}
    - {link: Well -> Ill, probability: 0.04, strategy: Screening}
    - {link: Ill -> Dead, probability: 0.15}
  rewards:
    - {state: Well, utility: 1, cost: 0}
    - {state: Well, strategy: Screening, cost: 200}
    - {state: Ill, utility: 0.5, cost: 5000}
    - {state: Dead, utility: 0, cost: 0}
  start: [{state: Well, proportion: 1}]
analyses:
  - kind: markov_analyse
"""


@pytest.fixture
def built(tmp_path: Path, git_identity, monkeypatch):
    from latris.operations.build import build_from_spec, load_spec

    root = tmp_path / "built"
    init_project(root, statement="Screen?")
    monkeypatch.chdir(root)
    return root, build_from_spec(load_spec(SPEC), root=root)


def test_build_spec_share_link_report(built, tmp_path, git_identity):
    from latris.exporters.markdown import render
    from latris.exporters.mermaid import render as mermaid
    from latris.operations.build import build_from_spec
    from latris.operations.interpret import extract_claims
    from latris.operations.share_link import export_spec
    from latris.repo.layout import ProjectPaths

    root, result = built
    assert result.analyses and not result.notes
    p = markov.analyse(root=root)
    assert {r["strategy"] for r in p["results"]} == {"Usual care", "Screening"} and p["choice"]
    _, spec = export_spec(model_type="markov", root=root)
    assert spec.markov and spec.markov.settings.wtp == 30000 and len(spec.markov.transitions) == 3
    copy = tmp_path / "copy"
    init_project(copy, statement="copy")
    build_from_spec(spec, root=copy)
    assert markov.analyse(root=copy)["results"] == p["results"]
    md = render(ProjectPaths(root), model_type="markov", ai=False)
    assert "Markov cohort model: costs, outcomes and cost-effectiveness" in md and "Incremental analysis" in md
    assert "Briggs" in md
    src = mermaid(ProjectPaths(root), model_type="markov")
    assert '[["Dead"]]' in src and '|"0.05"|' in src
    from latris.operations import formalisms

    # The type's own claims, as the modeller reads them; the reader's sections word them (#464).
    paths = ProjectPaths(root)
    sens = formalisms.claims("markov", paths, "sensitivity")
    assert any("ICER is the threshold" in c for c in sens) or any("Never" in c for c in
                                                                  formalisms.claims("markov", paths, "implications"))
    sens = extract_claims("sensitivity", "markov", root=root)
    assert not any("ICER" in c for c in sens)
    assert any("only if each extra" in c for c in sens) or any("never the best value" in c for c in
                                                               extract_claims("implications", "markov", root=root))
    assert any("choose" in c for c in formalisms.claims("markov", paths, "answer"))
    answer = extract_claims("answer_to_question", "markov", root=root)
    assert any("Screening is the better choice" in c for c in answer)


def test_routes_and_cli(built):
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.server.app import create_app

    root, _ = built
    c = TestClient(create_app(project_root=root))
    assert c.get("/api/checks/structure", params={"model_type": "markov"}).json()[0]["ready"] is True
    m = c.get("/api/markov/model").json()
    assert "state" in m["elements"].values() and m["transitions"] and m["start"]
    assert c.post("/api/markov/settings", json={"time_units": "fortnights"}).status_code == 422
    r = c.post("/api/markov/analyse", json={"record": False}).json()
    assert r["commit_sha"] is None and r["result"]["choice"]
    runner = CliRunner()
    assert "Transitions per cycle" in runner.invoke(app, ["markov", "show"]).output
    out = runner.invoke(app, ["markov", "analyse"])
    assert out.exit_code == 0 and "Discounted per person" in out.output and "recorded" in out.output
    assert runner.invoke(app, ["check", "structure", "--type", "markov"]).exit_code == 0


def test_the_horizon_reads_as_a_person_would_say_it():
    from latris.operations.markov import horizon

    assert horizon({"num_cycles": 30, "cycle_length": 1, "time_units": "years"}) == "30 cycles of 1 year"
    assert horizon({"num_cycles": 12, "cycle_length": 3, "time_units": "months"}) == "12 cycles of 3 months"
    assert horizon({"num_cycles": 1, "cycle_length": 0.5, "time_units": "years"}) == "1 cycle of 0.5 years"


# ── Values for some cycles only, and counting at each cycle's end (#38, #89) ─────────────────────────────────────


def test_count_at_end_by_hand(project):
    """Healthy → Dead at 0.5: counted at each cycle's end, cycles 1–2 hold 0.5 and 0.25 of the cohort."""
    _tiny(project)
    markov.set_settings(count_at="end", discount_rate=0.1, outcome_discount_rate=0.0, root=project)
    r = markov.analyse(root=project)["results"][0]
    assert r["cost"] == pytest.approx(100 * 0.5 / 1.1 + 100 * 0.25 / 1.1**2)
    assert r["outcome"] == pytest.approx(0.75)
    with pytest.raises(ValueError, match="half-cycle correction"):
        markov.set_settings(half_cycle_correction=True, root=project)  # count_at 'end' is for a model without it
    markov.set_settings(half_cycle_correction=True, count_at="start", root=project)


def test_values_for_some_cycles_by_hand(project):
    """0.5 in cycle 1, then 0.2: the cohort holds 1, 0.5, 0.4; a cost of 300 in cycle 1, then 100."""
    _tiny(project)
    markov.set_transition("Healthy -> Dead", 0.2, root=project)
    entry, _ = markov.set_transition("Healthy -> Dead", 0.5, to_cycle=1, root=project)
    assert entry.timed and entry.cycles_text() == "cycle 1"
    markov.set_reward("Healthy", cost=300, to_cycle=1, root=project)
    r = markov.analyse(root=project)["results"][0]
    assert r["trace"]["states"] == ["Dead", "Healthy"]
    assert r["trace"]["rows"] == [[0.0, pytest.approx(1.0)], [pytest.approx(0.5), pytest.approx(0.5)],
                                  [pytest.approx(0.6), pytest.approx(0.4)]]
    assert r["cost"] == pytest.approx(300 * 1 + 100 * 0.5)  # counted at each cycle's start, no discounting
    m = markov.load(root=project)
    assert m.time_varying and m.breakpoints() == [1, 2]
    assert len(markov.get_transitions(root=project).entries) == 2  # the timed value sits beside the other


def test_most_specific_value_wins(project):
    """In a cycle: the strategy's timed value, its all-cycles value, the shared timed value, the shared one."""
    _full(project)
    markov.set_transition("Healthy -> Sick", 0.30, from_cycle=3, root=project)  # shared, from cycle 3
    markov.set_transition("Healthy -> Sick", 0.02, strategy="New drug", to_cycle=2, root=project)
    m = markov.load(root=project)
    ids = {m.labels[k]: k for k in m.labels}
    edge = next(e for e, (a, b) in m.edges.items() if (m.labels[a], m.labels[b]) == ("Healthy", "Sick"))
    drug, care = ids["New drug"], ids["Standard care"]
    assert [m.prob(edge, drug, c).probability for c in (1, 2, 3, 9)] == [0.02, 0.02, 0.06, 0.06]
    assert [m.prob(edge, care, c).probability for c in (1, 2, 3, 9)] == [0.10, 0.10, 0.30, 0.30]
    assert m.prob(edge, care).probability == 0.10  # without a cycle: the value for every cycle


def test_overlapping_values_are_a_problem(project):
    _full(project)
    markov.set_transition("Healthy -> Sick", 0.2, from_cycle=1, to_cycle=5, root=project)
    markov.set_transition("Healthy -> Sick", 0.3, from_cycle=4, to_cycle=8, root=project)
    assert "mk_overlap" in {p.kind for p in markov.structure_problems(root=project)}
    with pytest.raises(ValueError, match="before from_cycle"):
        markov.set_transition("Healthy -> Sick", 0.3, from_cycle=4, to_cycle=2, root=project)


def test_leaving_sums_are_checked_in_every_cycle(project):
    _full(project)
    markov.set_transition("Healthy -> Sick", 0.2, from_cycle=4, to_cycle=8, root=project)
    markov.set_transition("Healthy -> Dead", 0.95, from_cycle=3, to_cycle=3, root=project)
    problems = markov.structure_problems(root=project)
    assert {p.kind for p in problems} == {"mk_prob_sum"} and len(problems) == 2  # under each strategy
    assert all("in cycle 3" in p.message for p in problems)


def test_time_varying_spec_round_trip_psa_and_cli(built, tmp_path, git_identity):
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.operations import psa
    from latris.operations.build import build_from_spec
    from latris.operations.share_link import export_spec

    root, _ = built
    runner = CliRunner()
    out = runner.invoke(app, ["markov", "transition", "Well -> Ill", "0.02", "--strategy", "Screening",
                              "--to-cycle", "3"])
    assert out.exit_code == 0 and "cycles 1–3" in out.output
    assert runner.invoke(app, ["markov", "reward", "Well", "--strategy", "Screening", "--cost", "900",
                               "--to-cycle", "1"]).exit_code == 0
    assert runner.invoke(app, ["markov", "set-settings", "--no-half-cycle", "--count-at", "end"]).exit_code == 0
    show = runner.invoke(app, ["markov", "show"]).output
    assert "Values for some cycles only" in show and "cycle 1" in show
    p = markov.analyse(root=root)
    _, spec = export_spec(model_type="markov", root=root)
    assert {(t.to_cycle, t.probability) for t in spec.markov.transitions if t.to_cycle} == {(3, 0.02)}
    assert spec.markov.settings.count_at == "end"
    copy = tmp_path / "copy"
    init_project(copy, statement="copy")
    build_from_spec(spec, root=copy)
    assert markov.analyse(root=copy)["results"] == p["results"]  # the timed values travel with the spec
    from latris.operations import uncertainty  # noqa: F401  (ranges on the every-cycle values still sample)

    markov.set_settings(num_cycles=10, root=root)
    ranges.set_range("markov", "Ill -> Dead", "beta", {"mean": 0.15, "sd": 0.03}, root=root)
    run = psa.run("markov", runs=20, seed=1, root=root)
    assert run["strategies"]  # draws run the timed values too (they stay fixed)
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    c = TestClient(create_app(project_root=root))
    r = c.post("/api/markov/transition", json={"link": "Ill -> Dead", "probability": 0.3, "from_cycle": 5})
    assert r.status_code == 200 and r.json()["result"]["from_cycle"] == 5


# ── Survival-distribution hazards and tunnel states (#97) ─────────────────────────────────────────────────────


def _two_states(root, cycles=20):
    for s in ("Healthy", "Dead"):
        markov.set_element(s, "state", root=root)
    markov.set_reward("Healthy", cost=100, utility=1, root=root)
    markov.set_start("Healthy", 1, root=root)
    markov.set_settings(num_cycles=cycles, discount_rate=0.03, half_cycle_correction=False, root=root)


def test_hazard_probabilities_by_hand(project):
    """Each cycle's probability is 1 − exp(−(H(t) − H(t − 1))) for the distribution's cumulative hazard."""
    import math

    _two_states(project)
    for dist, rate, shape, H in (("exponential", 0.1, None, lambda t: 0.1 * t),
                                 ("weibull", 0.02, 1.5, lambda t: 0.02 * t ** 1.5),
                                 ("gompertz", 0.01, 0.2, lambda t: 0.01 / 0.2 * math.expm1(0.2 * t))):
        markov.set_hazard("Healthy -> Dead", dist, rate, shape=shape, root=project)
        r = markov.analyse(root=project)["results"][0]
        alive = [math.exp(-H(t)) for t in range(21)]  # survival: the product of each cycle's 1 − p
        assert [row[1] for row in r["trace"]["rows"]] == pytest.approx(alive, rel=1e-9), dist
    with pytest.raises(ValueError, match="needs a shape"):
        markov.set_hazard("Healthy -> Dead", "weibull", 0.1, root=project)
    with pytest.raises(ValueError, match="no shape"):
        markov.set_hazard("Healthy -> Dead", "exponential", 0.1, shape=2, root=project)


def test_hazard_replaces_the_every_cycle_value_but_not_a_timed_one(project):
    _two_states(project, cycles=4)
    markov.set_transition("Healthy -> Dead", 0.9, root=project)  # replaced by the hazard
    markov.set_hazard("Healthy -> Dead", "exponential", 0.2, root=project)
    markov.set_transition("Healthy -> Dead", 0.5, from_cycle=2, to_cycle=2, root=project)  # still holds in cycle 2
    m = markov.load(root=project)
    edge = next(iter(m.edges))
    ps = [m.prob(edge, None, c).probability for c in (1, 2, 3)]
    assert ps == [pytest.approx(1 - math.exp(-0.2)), 0.5, pytest.approx(1 - math.exp(-0.2))]
    markov.remove_hazard("Healthy -> Dead", root=project)
    assert markov.load(root=project).prob(edge, None, 1).probability == 0.9


def test_time_in_the_state_equals_time_since_the_start_when_nobody_re_enters(project):
    """The cohort starts in Healthy and never comes back: its time there is the model's time."""
    _two_states(project)
    markov.set_hazard("Healthy -> Dead", "weibull", 0.02, shape=1.5, root=project)
    by_model = markov.analyse(root=project)["results"][0]
    markov.set_hazard("Healthy -> Dead", "weibull", 0.02, shape=1.5, clock="state", root=project)
    m = markov.load(root=project)
    assert m.tunnel(next(s for s in m.states if m.labels[s] == "Healthy")) == 20  # one sub-state per cycle
    by_state = markov.analyse(root=project)["results"][0]
    assert by_state["cost"] == pytest.approx(by_model["cost"], rel=1e-12)
    np.testing.assert_allclose(by_state["trace"]["rows"], by_model["trace"]["rows"], rtol=1e-12, atol=1e-15)


def _sick_by_hand(cycles: int, first_year_death: float, later_death: float, cost_first: float, cost_later: float):
    """Well → Sick at 0.2 a cycle; the sick die at ``first_year_death`` in their first cycle sick and
    ``later_death`` after; costs likewise. Tunnel sub-states written out by hand: Sick-1, Sick-2+."""
    import numpy as np

    x = np.array([1.0, 0, 0, 0])  # Well, Sick-1, Sick-2+, Dead
    P = np.array([[0.8, 0.2, 0, 0], [0, 0, 1 - first_year_death, first_year_death],
                  [0, 0, 1 - later_death, later_death], [0, 0, 0, 1]])
    cost = np.array([0, cost_first, cost_later, 0])
    total, rows = 0.0, [x]
    for _ in range(cycles):
        total += x @ cost  # counted at each cycle's start, undiscounted
        x = x @ P
        rows.append(x)
    return total, [[r[3], r[0], r[1] + r[2]] for r in rows]  # Dead, Well (Healthy), Sick: the model's order


def test_tunnel_state_matches_sub_states_written_by_hand(project):
    for s in ("Healthy", "Sick", "Dead"):  # Healthy plays Well; its link to Dead stays at 0
        markov.set_element(s, "state", root=project)
    markov.set_transition("Healthy -> Sick", 0.2, root=project)
    markov.set_transition("Sick -> Dead", 0.5, to_cycle=1, clock="state", root=project)  # the first cycle sick
    markov.set_transition("Sick -> Dead", 0.1, root=project)
    markov.set_reward("Sick", cost=1000, to_cycle=1, clock="state", root=project)
    markov.set_reward("Sick", cost=200, root=project)
    markov.set_start("Healthy", 1, root=project)
    markov.set_settings(num_cycles=10, discount_rate=0, half_cycle_correction=False, root=project)
    m = markov.load(root=project)
    assert not m.problems and m.tunnel(next(s for s in m.states if m.labels[s] == "Sick")) == 2
    r = markov.analyse(root=project)["results"][0]
    cost, rows = _sick_by_hand(10, 0.5, 0.1, 1000, 200)
    assert r["trace"]["states"] == ["Dead", "Healthy", "Sick"]
    np.testing.assert_allclose(r["trace"]["rows"], rows, rtol=1e-12, atol=1e-15)
    assert r["cost"] == pytest.approx(cost, rel=1e-12)
    assert sum(r["time_in_state"].values()) == pytest.approx(10)  # sub-states add up to their state


def test_state_time_limit_repeats_the_last_cycle(project):
    _two_states(project, cycles=10)
    markov.set_hazard("Healthy -> Dead", "weibull", 0.02, shape=2.0, clock="state", root=project)
    markov.set_settings(state_time_limit=3, root=project)
    m = markov.load(root=project)
    healthy = next(s for s in m.states if m.labels[s] == "Healthy")
    assert m.tunnel(healthy) == 3
    r = markov.analyse(root=project)["results"][0]
    h = lambda t: 0.02 * t ** 2  # noqa: E731
    p = [1 - math.exp(-(h(k) - h(k - 1))) for k in (1, 2, 3)]
    alive, expected = 1.0, [1.0]
    for cycle in range(1, 11):
        alive *= 1 - p[min(cycle, 3) - 1]  # from the third cycle on, the third cycle's probability
        expected.append(alive)
    assert [row[1] for row in r["trace"]["rows"]] == pytest.approx(expected, rel=1e-12)


def test_clocks_cannot_mix_and_hazards_travel_in_specs(built, tmp_path, git_identity):
    from latris.operations.build import build_from_spec
    from latris.operations.share_link import export_spec

    root, _ = built
    markov.set_transition("Ill -> Dead", 0.3, to_cycle=2, root=root)
    markov.set_transition("Ill -> Dead", 0.4, from_cycle=3, clock="state", root=root)
    assert "mk_overlap" in {p.kind for p in markov.structure_problems(root=root)}
    markov.set_transition("Ill -> Dead", 0.3, to_cycle=2, clock="state", root=root)
    store = markov.get_transitions(root=root)
    store.entries = [e for e in store.entries if not (e.timed and e.clock == "model")]
    from latris.operations.markov import _store
    from latris.repo.layout import ProjectPaths

    _store.save(ProjectPaths(root), "transition", store, subject="drop the model-clock value")
    markov.set_hazard("Well -> Ill", "gompertz", 0.01, shape=0.1, strategy="Screening", root=root)
    markov.set_settings(state_time_limit=12, root=root)
    p = markov.analyse(root=root)
    assert not p["problems"]
    _, spec = export_spec(model_type="markov", root=root)
    assert [(h.distribution, h.strategy) for h in spec.markov.hazards] == [("gompertz", "Screening")]
    assert {t.clock for t in spec.markov.transitions if t.from_cycle or t.to_cycle} == {"state"}
    assert spec.markov.settings.state_time_limit == 12
    copy = tmp_path / "copy"
    init_project(copy, statement="copy")
    build_from_spec(spec, root=copy)
    assert markov.analyse(root=copy)["results"] == p["results"]


def test_hazard_cli_and_route(built):
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.server.app import create_app

    root, _ = built
    runner = CliRunner()
    out = runner.invoke(app, ["markov", "hazard", "Well -> Ill", "weibull", "--rate", "0.01", "--shape", "1.3"])
    assert out.exit_code == 0 and "weibull hazard" in out.output
    assert "Hazards" in runner.invoke(app, ["markov", "show"]).output
    assert runner.invoke(app, ["markov", "transition", "Ill -> Dead", "0.4", "--to-cycle", "1", "--clock",
                               "state"]).exit_code == 0
    assert runner.invoke(app, ["markov", "set-settings", "--state-time-limit", "15"]).exit_code == 0
    assert runner.invoke(app, ["markov", "remove-hazard", "Well -> Ill"]).exit_code == 0
    c = TestClient(create_app(project_root=root))
    r = c.post("/api/markov/hazard", json={"link": "Well -> Ill", "distribution": "exponential", "rate": 0.05})
    assert r.status_code == 200 and r.json()["result"]["distribution"] == "exponential"
    assert c.get("/api/markov/model").json()["hazards"]
    assert c.post("/api/markov/hazard/remove", json={"link": "Well -> Ill"}).status_code == 200
    assert c.post("/api/markov/hazard", json={"link": "Well -> Ill", "distribution": "weibull",
                                               "rate": 0.05}).status_code == 422


# ── Hazard ratios and ranges on hazards (#51) ─────────────────────────────────────────────────────────────────


def _two_arms(root, cycles=10):
    _two_states(root, cycles)
    for s in ("Standard care", "New drug"):
        markov.set_element(s, "strategy", root=root)
    markov.set_hazard("Healthy -> Dead", "weibull", 0.02, shape=1.5, root=root)
    markov.set_hazard("Healthy -> Dead", hazard_ratio=0.5, strategy="New drug", root=root)


def test_a_hazard_ratio_scales_the_shared_hazard(project):
    _two_arms(project)
    by = {r["strategy"]: r for r in markov.analyse(root=project)["results"]}
    for name, hr in (("Standard care", 1.0), ("New drug", 0.5)):
        alive = [math.exp(-hr * 0.02 * t ** 1.5) for t in range(11)]
        assert [row[1] for row in by[name]["trace"]["rows"]] == pytest.approx(alive, rel=1e-12), name
    m = markov.load(root=project)
    edge = next(iter(m.edges))
    drug = next(s for s in m.strategies if m.labels[s] == "New drug")
    base, ratio = m.hazard(edge, drug)
    assert base.distribution == "weibull" and ratio == 0.5
    assert "hazard ratio 0.5" in m.hazards[(edge, drug)].describe()


def test_a_hazard_ratio_needs_a_strategy_and_a_shared_hazard(project):
    _two_states(project)
    for s in ("Standard care", "New drug"):
        markov.set_element(s, "strategy", root=project)
    with pytest.raises(ValueError, match="strateg"):
        markov.set_hazard("Healthy -> Dead", hazard_ratio=0.5, root=project)
    with pytest.raises(ValueError):
        markov.set_hazard("Healthy -> Dead", "weibull", 0.02, shape=1.5, hazard_ratio=-1, strategy="New drug",
                          root=project)
    markov.set_hazard("Healthy -> Dead", hazard_ratio=0.5, strategy="New drug", root=project)
    assert "mk_bad_transition" in {p.kind for p in markov.structure_problems(root=project)}  # no shared one


def test_hazard_parameters_take_ranges_and_vary_in_the_psa(project):
    from latris.operations import psa
    from latris.operations.predictors.markov import MarkovPredictor

    _two_arms(project)
    markov.set_settings(wtp=1000, root=project)
    ranges.set_range("markov", "Healthy -> Dead", "lognormal", {"mean": 0.02, "sd": 0.004}, quantity="rate",
                  root=project)
    ranges.set_range("markov", "Healthy -> Dead", "lognormal", {"mean": 1.5, "sd": 0.1}, quantity="shape",
                  root=project)
    ranges.set_range("markov", "Healthy -> Dead", "lognormal", {"mean": 0.5, "sd": 0.1}, quantity="hazard_ratio",
                  strategy="New drug", root=project)
    ranges.set_correlation("markov", "Healthy -> Dead", "Healthy -> Dead", -0.5, quantity="rate",
                        other_quantity="shape", root=project)
    with pytest.raises(ValueError):  # the standard arm has no ratio of its own
        ranges.set_range("markov", "Healthy -> Dead", "lognormal", {"mean": 0.5, "sd": 0.1}, quantity="hazard_ratio",
                      strategy="Standard care", root=project)
    out = psa.run("markov", runs=200, seed=3, root=project)
    spread = {s["strategy"]: s["outcome"]["p95"] - s["outcome"]["p5"] for s in out["strategies"]}
    assert all(v > 0.01 for v in spread.values()), spread
    # The predictor applies a draw on a hazard as the engine would: a new ratio, a new trace.
    m = markov.load(root=project)
    pred = MarkovPredictor(m)
    keys = {c.cell: c for c in pred.inputs() if c.cell and c.cell.startswith("markov:hazard_ratio")}
    (cell, cand), = keys.items()
    mm = pred.apply({f"{cand.target_id}|{cell}": 0.25})
    drug = next(s for s in m.strategies if m.labels[s] == "New drug")
    assert mm.hazard(cand.target_id, drug)[1] == 0.25


def test_hazard_ratio_cli(project):
    from typer.testing import CliRunner

    from latris.cli.app import app

    _two_arms(project)
    runner = CliRunner()
    out = runner.invoke(app, ["markov", "hazard", "Healthy -> Dead", "--hazard-ratio", "0.4", "--strategy",
                              "New drug"])
    assert out.exit_code == 0, out.output
    assert "hazard ratio 0.4" in runner.invoke(app, ["markov", "show"]).output
    out = runner.invoke(app, ["range", "set", "--type", "markov", "Healthy -> Dead", "lognormal", "--quantity", "rate",
                              "--mean", "0.02", "--sd", "0.004"])
    assert out.exit_code == 0, out.output


# ── Review of the hazards and timed values (#108) ─────────────────────────────────────────────────────────────


def test_a_sampled_hazard_value_the_hazard_cannot_take_is_refused(project):
    """A normal range on a Weibull shape reaches 0 and below: the PSA says so instead of dividing by zero."""
    from latris.operations import psa
    from latris.operations.predictors.markov import MarkovPredictor

    _two_states(project)
    markov.set_hazard("Healthy -> Dead", "weibull", 0.02, shape=1.2, root=project)
    ranges.set_range("markov", "Healthy -> Dead", "normal", {"mean": 1.2, "sd": 2}, quantity="shape", root=project)
    with pytest.raises(ValueError, match="hazard shape can't be .*must be above 0"):
        psa.run("markov", runs=200, seed=1, root=project)
    pred = MarkovPredictor(markov.load(root=project))
    rate = next(c for c in pred.inputs() if c.cell == "markov:rate")
    with pytest.raises(ValueError, match="hazard rate can't be -0.5"):  # not clipped to a probability of 0
        pred.apply({f"{rate.target_id}|{rate.cell}": -0.5})


def test_a_steep_hazard_overflows_to_certainty_not_a_crash(project):
    _two_states(project, cycles=200)
    markov.set_hazard("Healthy -> Dead", "gompertz", 0.01, shape=5, root=project)
    r = markov.analyse(root=project)["results"][0]
    assert r["final"]["Dead"] == pytest.approx(1.0)
    markov.set_hazard("Healthy -> Dead", "weibull", 0.01, shape=400, root=project)
    assert markov.analyse(root=project)["results"][0]["final"]["Dead"] == pytest.approx(1.0)


def test_overlapping_values_show_in_readiness(project):
    _two_states(project)
    markov.set_transition("Healthy -> Dead", 0.1, from_cycle=1, to_cycle=5, root=project)
    markov.set_transition("Healthy -> Dead", 0.2, from_cycle=4, to_cycle=8, root=project)
    r = structure("markov", root=project)
    assert not r.ready and "mk_overlap" in {g.kind for g in r.gaps}
    assert markov.analyse(root=project)["problems"]


def _three_states(root, cycles=1):
    for s in ("Healthy", "Sick", "Dead"):
        markov.set_element(s, "state", root=root)
    markov.set_start("Healthy", 1, root=root)
    markov.set_settings(num_cycles=cycles, discount_rate=0, half_cycle_correction=False, root=root)


def test_hazards_out_of_one_state_compete(project):
    """Two hazards of rate λ each: 1 − exp(−2λ) leave, half by each way; one by one they would sum past it."""
    _three_states(project)
    for rate in (0.5, 2.0):
        markov.set_hazard("Healthy -> Sick", "exponential", rate, root=project)
        markov.set_hazard("Healthy -> Dead", "exponential", rate, root=project)
        r = markov.analyse(root=project)
        assert not r["problems"]
        final = r["results"][0]["final"]
        assert final["Healthy"] == pytest.approx(math.exp(-2 * rate), rel=1e-12)
        assert final["Sick"] == pytest.approx(final["Dead"]) == pytest.approx((1 - math.exp(-2 * rate)) / 2)
    # Unequal hazards share the leavers in proportion; a fixed probability beside a hazard is taken as given.
    markov.set_hazard("Healthy -> Sick", "exponential", 0.3, root=project)
    markov.set_hazard("Healthy -> Dead", "weibull", 0.1, shape=2.0, root=project)
    final = markov.analyse(root=project)["results"][0]["final"]
    assert final["Sick"] == pytest.approx((1 - math.exp(-0.4)) * 0.75)
    markov.remove_hazard("Healthy -> Dead", root=project)
    markov.set_transition("Healthy -> Dead", 0.2, root=project)
    final = markov.analyse(root=project)["results"][0]["final"]
    assert final["Sick"] == pytest.approx(1 - math.exp(-0.3)) and final["Dead"] == pytest.approx(0.2)


def test_competing_hazards_with_one_unbounded(project):
    _three_states(project, cycles=3)
    markov.set_hazard("Healthy -> Sick", "exponential", 0.3, root=project)
    markov.set_hazard("Healthy -> Dead", "gompertz", 1.0, shape=400, root=project)
    final = markov.analyse(root=project)["results"][0]["final"]
    assert final["Healthy"] == pytest.approx(0.0, abs=1e-12) and final["Dead"] > 0.99


def test_gap_lists_count_timed_values_and_hazards(project):
    _three_states(project, cycles=5)
    markov.set_hazard("Healthy -> Sick", "exponential", 0.3, root=project)
    markov.set_transition("Sick -> Dead", 0.2, from_cycle=1, to_cycle=3, root=project)
    markov.set_reward("Healthy", cost=10, from_cycle=1, root=project)
    r = markov.analyse(root=project)
    assert r["unverified_transitions"] == r["unsourced_transitions"] == ["Healthy → Sick", "Sick → Dead"]
    assert r["missing_cost"] == ["Dead", "Sick"] and "Healthy" in r["missing_utility"]
    markov.set_hazard("Healthy -> Sick", "exponential", 0.3, checked=True, root=project)
    assert markov.analyse(root=project)["unverified_transitions"] == ["Sick → Dead"]


def test_a_value_past_the_state_time_limit_is_a_problem(project):
    _three_states(project, cycles=10)
    markov.set_transition("Healthy -> Sick", 0.1, root=project)
    markov.set_transition("Sick -> Dead", 0.5, from_cycle=4, clock="state", root=project)
    assert not markov.structure_problems(root=project)
    markov.set_settings(state_time_limit=2, root=project)
    (p,) = markov.structure_problems(root=project)
    assert p.kind == "mk_state_time_limit" and "never be used" in p.message and "limit 4" in p.message
    assert not structure("markov", root=project).ready
    markov.set_settings(state_time_limit=4, root=project)
    assert not markov.structure_problems(root=project)
    # A value that stops after the limit would be held for ever in the last cycle told apart.
    markov.set_reward("Sick", cost=50, to_cycle=6, clock="state", root=project)
    (p,) = markov.structure_problems(root=project)
    assert "held for ever" in p.message and "limit 7" in p.message


def test_timed_values_can_be_removed(project):
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.server.app import create_app

    _three_states(project, cycles=5)
    markov.set_transition("Healthy -> Sick", 0.1, root=project)
    markov.set_transition("Healthy -> Sick", 0.3, from_cycle=2, to_cycle=3, root=project)
    markov.set_reward("Sick", cost=50, utility=0.5, to_cycle=2, root=project)
    markov.set_reward("Sick", cost=5, root=project)
    with pytest.raises(ValueError, match="no transition probability for cycle 9; it has one for: every cycle, "
                                         "cycles 2–3"):
        markov.remove_transition("Healthy -> Sick", from_cycle=9, to_cycle=9, root=project)
    markov.remove_transition("Healthy -> Sick", from_cycle=2, to_cycle=3, root=project)
    assert [t.probability for t in markov.get_transitions(root=project).entries] == [0.1]
    with pytest.raises(ValueError, match="Dead has no cost or utility for every cycle"):
        markov.remove_reward("Dead", root=project)
    markov.remove_reward("Sick", to_cycle=2, root=project)
    assert [r.cost for r in markov.get_rewards(root=project).entries] == [5]

    runner = CliRunner()
    assert runner.invoke(app, ["markov", "transition", "Sick -> Dead", "0.2", "--from-cycle", "2"]).exit_code == 0
    out = runner.invoke(app, ["markov", "remove-transition", "Sick -> Dead", "--from-cycle", "2"])
    assert out.exit_code == 0 and "removed" in out.output, out.output
    assert runner.invoke(app, ["markov", "transition", "Sick -> Dead"]).exit_code != 0  # no probability
    out = runner.invoke(app, ["markov", "remove-reward", "Sick"])
    assert out.exit_code == 0 and "removed" in out.output, out.output
    assert not markov.get_rewards(root=project).entries

    c = TestClient(create_app(project_root=project))
    markov.set_transition("Sick -> Dead", 0.2, from_cycle=2, clock="state", root=project)
    markov.set_reward("Sick", cost=1, strategy=None, from_cycle=3, root=project)
    assert c.post("/api/markov/transition/remove", json={"link": "Sick -> Dead", "from_cycle": 2}).status_code == 422
    r = c.post("/api/markov/transition/remove", json={"link": "Sick -> Dead", "from_cycle": 2, "clock": "state"})
    assert r.status_code == 200 and r.json()["commit_sha"]
    assert c.post("/api/markov/reward/remove", json={"state": "Sick", "from_cycle": 3}).status_code == 200
    assert c.post("/api/markov/reward/remove", json={"state": "Sick"}).status_code == 422


def test_show_json_lists_hazards(project):
    import json

    from typer.testing import CliRunner

    from latris.cli.app import app

    _two_arms(project)
    markov.set_hazard("Healthy -> Dead", hazard_ratio=0.5, strategy="New drug", root=project)
    data = json.loads(CliRunner().invoke(app, ["--json", "markov", "show"]).output)
    res = data["result"]
    by = {res["labels"][h["strategy"]] if h["strategy"] else "all": h for h in res["hazards"]}
    assert by["all"]["distribution"] == "weibull" and by["all"]["shape"] == 1.5
    assert by["New drug"]["hazard_ratio"] == 0.5 and by["New drug"]["distribution"] is None
