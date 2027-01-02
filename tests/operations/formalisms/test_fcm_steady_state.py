"""The FCM steady-state analysis plugin: its report section, claims, and rerun from a build spec."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import edges as edge_ops
from latris.operations import formalisms
from latris.operations import nodes as node_ops
from latris.operations import view_attributes as va
from latris.operations.analysis import fcm_steady_state
from latris.operations.analysis_results import get_result
from latris.operations.init import init_project


@pytest.fixture
def town(tmp_path: Path, git_identity, monkeypatch):
    root = tmp_path / "town"
    init_project(root, statement="What drives congestion?")
    for n in ("Fuel price", "Driving", "Congestion", "Bus use"):
        node_ops.add_node(n, root=root)
    for a, b, w in (("Fuel price", "Driving", -0.7), ("Driving", "Congestion", 0.9), ("Fuel price", "Bus use", 0.5),
                    ("Bus use", "Driving", -0.4)):
        edge, _ = edge_ops.add_edge(a, b, root=root)
        va.set_view_attribute(edge.id, "fcm", "weight", str(w), root=root)
    monkeypatch.chdir(root)
    return root


def _kind():
    mt, r = formalisms.result_kind("fcm-inference")
    assert mt == "fcm"
    return r


def _claims(p):
    out = {k: [] for k in ("answer_to_question", "confidence_assessment", "assumptions_limitations")}
    _kind().claims(p, out)
    return out


def test_render_and_claims_for_a_settled_scenario(town):
    p = fcm_steady_state(clamp={"Fuel price": 0.9}, root=town)
    assert p["converged"] and p["baseline_converged"]
    text = "\n".join(_kind().render(p))
    assert text.startswith("Fuzzy cognitive map with Fuel price held at 0.9: most active")
    # A scenario is stated against the baseline: each factor's level with nothing held, and the difference.
    assert "| Factor | Activation (0–1) | Baseline | Change | Scenario |" in text
    assert "| Fuel price | 0.9 | 0.5 | +0.4 | held |" in text
    assert ("Against the baseline (the same run with nothing held), Driving falls by 0.0657, Bus use rises by "
            "0.0485, Congestion falls by 0.0145.") in text
    assert "hadn't settled" not in text
    out = _claims(p)
    against = next(line for line in text.splitlines() if line.startswith("Against the baseline"))
    assert out["answer_to_question"] == [text.splitlines()[0], against]
    assert out["confidence_assessment"] == []
    assert "relative (0–1)" in out["assumptions_limitations"][0]


def test_a_scenarios_changes_are_its_levels_less_the_run_with_nothing_held(town):
    base = {a["label"]: a["activation"] for a in fcm_steady_state(root=town)["activations"]}
    p = fcm_steady_state(clamp={"Fuel price": 0.9}, root=town)
    for a in p["activations"]:
        assert a["baseline"] == base[a["label"]]
        assert a["change"] == pytest.approx(a["activation"] - a["baseline"], abs=1.01e-4)
    # Dearer fuel: less driving and congestion, more bus use.
    change = {a["label"]: a["change"] for a in p["activations"]}
    assert change["Driving"] < 0 and change["Congestion"] < 0 and change["Bus use"] > 0
    steps, series = p["trajectory"]["steps"], p["trajectory"]["series"]
    assert steps == list(range(p["iterations"] + 1))
    assert [s["label"] for s in series] == [a["label"] for a in p["activations"]]
    assert [s["values"][-1] for s in series] == [a["activation"] for a in p["activations"]]
    assert next(s for s in series if s["label"] == "Fuel price")["values"] == [0.9] * len(steps)


def test_a_run_with_no_clamp_has_no_baseline_and_reads_as_levels(town):
    p = fcm_steady_state(root=town)
    assert p["baseline_converged"] is None and p["baseline_iterations"] is None
    assert all(a["baseline"] is None and a["change"] is None for a in p["activations"])
    text = "\n".join(_kind().render(p))
    assert "| Factor | Activation (0–1) | Scenario |" in text and "baseline" not in text.lower()
    assert len(_claims(p)["answer_to_question"]) == 1
    assert p["trajectory"]["steps"][-1] == p["iterations"]


def test_a_result_recorded_before_the_baseline_still_renders(town):
    p = fcm_steady_state(clamp={"Fuel price": 0.9}, root=town)
    old = {k: v for k, v in p.items() if k not in ("baseline_converged", "baseline_iterations", "trajectory")}
    old["activations"] = [{k: v for k, v in a.items() if k not in ("baseline", "change")} for a in p["activations"]]
    text = "\n".join(_kind().render(old))
    assert "| Factor | Activation (0–1) | Scenario |" in text and "| Fuel price | 0.9 | held |" in text
    assert len(_claims(old)["answer_to_question"]) == 1
    assert _kind().reader_summary(old).startswith("Where the map settles with Fuel price held at 0.9, ")


def test_a_change_smaller_than_the_stopping_threshold_is_not_called_a_move(town):
    p = fcm_steady_state(clamp={"Fuel price": 0.9}, root=town)
    for a in p["activations"]:
        if a["label"] == "Congestion":
            a["change"] = 0.0004  # under the default threshold of 0.001
    text = "\n".join(_kind().render(p))
    assert "Driving falls by 0.0657, Bus use rises by 0.0485." in text and "Congestion falls" not in text
    row = next(line for line in text.splitlines() if line.startswith("| Congestion |"))
    assert row.endswith("| +0.0004 |  |")  # the table still gives the number
    still = {**p, "activations": [{**a, "change": 0.0} for a in p["activations"]]}
    assert "no free factor moves by as much as the threshold" in "\n".join(_kind().render(still))
    assert "no factor that was left free moves by more than the run can tell apart" in _kind().reader_summary(still)


def test_with_a_threshold_of_zero_a_factor_that_did_not_change_is_not_said_to_fall(town):
    """Nothing is smaller than a threshold of zero, so the threshold lets every change through: a change of
    exactly none is still not a move, in the report or for the reader."""
    from latris.operations import nodes as node_ops

    node_ops.add_node("Rainfall", root=town)  # no link reaches it: holding the fuel price can't move it
    p = fcm_steady_state(clamp={"Fuel price": 0.9}, settings={"convergence_threshold": 0.0}, root=town)
    assert p["settings"]["convergence_threshold"] == 0.0 and not p["converged"]
    change = {a["label"]: a["change"] for a in p["activations"]}
    assert change["Rainfall"] == 0.0 and change["Driving"] < 0
    text = "\n".join(_kind().render(p))
    against = next(line for line in text.splitlines() if line.startswith("Against the baseline"))
    assert "Driving falls by" in against and "Rainfall" not in against and "by 0," not in against
    assert "Rainfall" not in _claims(p)["answer_to_question"][1]
    out = {k: [] for k in ("answer_to_question", "confidence_assessment", "assumptions_limitations")}
    _kind().reader_claims(p, out)
    assert "Rainfall" not in _kind().reader_summary(p)
    assert "Rainfall" not in out["answer_to_question"][1]
    assert out["answer_to_question"][1].endswith(
        "The other 1 left free moves by less than the run can tell apart, or not at all.")
    # With every free factor unchanged, nothing is said to move.
    still = {**p, "activations": [{**a, "change": 0.0} for a in p["activations"]]}
    assert "no free factor moves" in "\n".join(_kind().render(still))
    assert "rises" not in _kind().reader_summary(still) and "falls" not in _kind().reader_summary(still)


def test_the_reader_is_told_a_scenario_as_change_from_the_baseline(town):
    p = fcm_steady_state(clamp={"Fuel price": 0.9}, root=town)
    summary = _kind().reader_summary(p)
    assert summary == ("Where the map settles with Fuel price held at 0.9, Driving falls by about 0.066 (to about "
                       "0.29 on a scale from 0 to 1) and Bus use rises by about 0.048 (to about 0.61), compared "
                       "with where the map settles with nothing held.")
    out = {k: [] for k in ("answer_to_question", "confidence_assessment", "assumptions_limitations")}
    _kind().reader_claims(p, out)
    assert out["answer_to_question"][0] == summary
    assert out["answer_to_question"][1].startswith("From the largest change to the smallest: Driving falls by ")
    assert out["confidence_assessment"] == []
    assert any("how far a factor's level moved" in line for line in out["assumptions_limitations"])


def test_a_baseline_that_does_not_settle_is_said(town):
    p = fcm_steady_state(clamp={"Fuel price": 1.0}, settings={"max_iterations": 1}, root=town)
    assert not p["baseline_converged"] and p["baseline_iterations"] == 1
    assert "The baseline (the run with nothing held) hadn't settled" in "\n".join(_kind().render(p))
    assert any("The baseline" in line for line in _claims(p)["confidence_assessment"])
    out = {k: [] for k in ("answer_to_question", "confidence_assessment", "assumptions_limitations")}
    _kind().reader_claims(p, out)
    assert any(line.startswith("With nothing held the map never settled either") for line in out["confidence_assessment"])
    assert "compared with where the map stood, with nothing held, when that run stopped" in _kind().reader_summary(p)
    # The scenario settled and the baseline did not: only the baseline is said not to have.
    half = {**p, "converged": True}
    assert "It hadn't settled when the run stopped" not in "\n".join(_kind().render(half))
    assert len(_claims(half)["confidence_assessment"]) == 1


def test_a_map_that_does_not_settle_says_so(town):
    # A step transfer with one iteration can't be called settled.
    p = fcm_steady_state(clamp={"Fuel price": 1.0}, settings={"transfer_function": "step", "max_iterations": 1},
                         root=town)
    assert not p["converged"]
    text = "\n".join(_kind().render(p))
    assert "not settled after 1 steps" in text
    assert "It hadn't settled when the run stopped" in text
    out = _claims(p)
    assert "didn't settle to a steady state" in out["confidence_assessment"][0]


def test_definition_reruns_the_same_scenario(town):
    p = fcm_steady_state(clamp={"Fuel price": 0.2}, initial={"Driving": 0.5},
                         settings={"transfer_function": "tanh", "lambda_steepness": 2.0, "max_iterations": 50},
                         root=town)
    a = _kind().definition(p)
    assert a.kind == "fcm_infer" and a.clamp == {"Fuel price": 0.2} and a.initial == {"Driving": 0.5}
    assert (a.transfer_function, a.lambda_steepness, a.max_iterations) == ("tanh", 2.0, 50)
    run_id = _kind().run(a, town)
    run, payload = get_result(run_id, root=town)
    assert run.result_kind == "fcm-inference"
    assert payload["activations"] == p["activations"] and payload["clamp"] == {"Fuel price": 0.2}


def test_activations_outside_zero_to_one_are_refused(town):
    with pytest.raises(ValueError, match="activations run from 0 to 1"):
        fcm_steady_state(clamp={"Fuel price": 1.5}, root=town)
