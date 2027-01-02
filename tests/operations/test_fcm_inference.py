"""Tests for FCM inference engine."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from latris.operations.fcm_inference import change_from_baseline, fcm_infer, trajectory
from latris.schema.settings import FCMSettings


@dataclass
class E:
    """Minimal edge for testing."""

    id: str
    from_id: str
    to_id: str


class TestFCMInference:
    def test_empty_graph(self):
        result = fcm_infer([], {}, [])
        assert result.converged is True
        assert result.iterations == 0
        assert result.activations == {}

    def test_single_node_no_edges(self):
        result = fcm_infer([], {}, ["a"])
        assert result.converged is True
        assert "a" in result.activations
        assert result.activations["a"] == pytest.approx(0.5, abs=0.01)

    def test_single_positive_edge(self):
        """a → b with weight 0.8: b should activate higher than default."""
        edges = [E("e1", "a", "b")]
        weights = {"e1": 0.8}
        result = fcm_infer(edges, weights, ["a", "b"])
        assert result.converged is True
        # b receives positive influence from a (default 0.5), so b > 0.5
        assert result.activations["b"] > 0.5

    def test_single_negative_edge(self):
        """a → b with weight -0.8: b should deactivate below default."""
        edges = [E("e1", "a", "b")]
        weights = {"e1": -0.8}
        result = fcm_infer(edges, weights, ["a", "b"])
        assert result.converged is True
        # b receives negative influence, so b < 0.5
        assert result.activations["b"] < 0.5

    def test_triangle_converges(self):
        """Triangle with all positive weights should converge."""
        edges = [E("e1", "a", "b"), E("e2", "b", "c"), E("e3", "c", "a")]
        weights = {"e1": 0.5, "e2": 0.5, "e3": 0.5}
        result = fcm_infer(edges, weights, ["a", "b", "c"])
        assert result.converged is True
        # All should settle above 0.5 (mutual reinforcement)
        for val in result.activations.values():
            assert val > 0.5

    def test_clamped_node(self):
        """Clamping a → 1.0 forces it high; b should respond."""
        edges = [E("e1", "a", "b")]
        weights = {"e1": 0.9}
        result = fcm_infer(
            edges,
            weights,
            ["a", "b"],
            clamped={"a": 1.0},
        )
        assert result.converged is True
        assert result.activations["a"] == pytest.approx(1.0)
        # b should be significantly activated
        assert result.activations["b"] > 0.6

    def test_clamped_node_zero(self):
        """Clamping a → 0.0 forces it low; b should respond."""
        edges = [E("e1", "a", "b")]
        weights = {"e1": 0.9}
        result = fcm_infer(
            edges,
            weights,
            ["a", "b"],
            clamped={"a": 0.0},
        )
        assert result.activations["a"] == pytest.approx(0.0)
        # b receives near-zero influence → settles near sigmoid(0) = 0.5
        assert result.activations["b"] == pytest.approx(0.5, abs=0.05)

    def test_initial_activations(self):
        """Custom initial activations should be used."""
        result = fcm_infer([], {}, ["a", "b"], initial_activations={"a": 0.9, "b": 0.1})
        assert result.converged is True
        assert result.history[0]["a"] == pytest.approx(0.9)
        assert result.history[0]["b"] == pytest.approx(0.1)

    def test_history_recorded(self):
        """History should include initial state + iteration states."""
        edges = [E("e1", "a", "b")]
        weights = {"e1": 0.5}
        result = fcm_infer(edges, weights, ["a", "b"])
        assert len(result.history) >= 2  # at least initial + 1 iteration
        assert "a" in result.history[0]
        assert "b" in result.history[0]

    def test_max_iterations_reached(self):
        """With max_iterations=1, should stop after one iteration."""
        edges = [E("e1", "a", "b"), E("e2", "b", "a")]
        weights = {"e1": 0.9, "e2": 0.9}
        settings = FCMSettings(max_iterations=1, convergence_threshold=0.0001)
        result = fcm_infer(edges, weights, ["a", "b"], settings=settings)
        assert result.iterations == 1
        # May or may not have converged in 1 iteration

    def test_non_convergence_detected(self):
        """With very strict threshold and few iterations, non-convergence flagged."""
        edges = [E("e1", "a", "b"), E("e2", "b", "a")]
        weights = {"e1": 0.99, "e2": -0.99}
        settings = FCMSettings(
            max_iterations=3,
            convergence_threshold=1e-10,
            lambda_steepness=5.0,
        )
        result = fcm_infer(edges, weights, ["a", "b"], settings=settings)
        assert result.iterations == 3
        assert result.converged is False

    def test_tanh_transfer_function(self):
        edges = [E("e1", "a", "b")]
        weights = {"e1": 0.8}
        settings = FCMSettings(transfer_function="tanh")
        result = fcm_infer(edges, weights, ["a", "b"], settings=settings)
        assert result.converged is True
        assert 0.0 <= result.activations["b"] <= 1.0

    def test_step_transfer_function(self):
        edges = [E("e1", "a", "b")]
        weights = {"e1": 0.8}
        settings = FCMSettings(transfer_function="step")
        result = fcm_infer(edges, weights, ["a", "b"], settings=settings)
        assert result.converged is True
        # Step function outputs 0 or 1
        assert result.activations["b"] in (0.0, 1.0)

    def test_lambda_steepness_affects_result(self):
        """Higher lambda → more extreme activations."""
        edges = [E("e1", "a", "b")]
        weights = {"e1": 0.8}
        result_low = fcm_infer(edges, weights, ["a", "b"], settings=FCMSettings(lambda_steepness=0.5))
        result_high = fcm_infer(edges, weights, ["a", "b"], settings=FCMSettings(lambda_steepness=5.0))
        # Higher lambda should push b further from 0.5
        assert abs(result_high.activations["b"] - 0.5) > abs(result_low.activations["b"] - 0.5)

    def test_missing_weight_edge_ignored(self):
        """Edges without weights in the weights dict are treated as zero weight."""
        edges = [E("e1", "a", "b"), E("e2", "b", "c")]
        weights = {"e1": 0.8}  # e2 missing
        result = fcm_infer(edges, weights, ["a", "b", "c"])
        assert result.converged is True
        # c should not be influenced by b (missing weight = 0)
        assert result.activations["c"] == pytest.approx(0.5, abs=0.05)

    def test_activations_in_valid_range(self):
        """All activations should be in [0, 1] regardless of inputs."""
        edges = [
            E("e1", "a", "b"),
            E("e2", "b", "c"),
            E("e3", "c", "a"),
            E("e4", "a", "c"),
        ]
        weights = {"e1": 1.0, "e2": -1.0, "e3": 0.5, "e4": -0.5}
        result = fcm_infer(edges, weights, ["a", "b", "c"], settings=FCMSettings(lambda_steepness=10.0))
        for val in result.activations.values():
            assert 0.0 <= val <= 1.0


def test_memory_rule_adds_each_factors_own_level():
    """A ← f(A + A·W) (Stylios & Groumpos): a factor with no inputs keeps climbing towards f's fixed point."""
    import math

    edges, weights = [E("e1", "a", "b")], {"e1": 0.5}
    kosko = fcm_infer(edges, weights, ["a", "b"], settings=FCMSettings(convergence_threshold=1e-9))
    memory = fcm_infer(edges, weights, ["a", "b"], settings=FCMSettings(memory=True, convergence_threshold=1e-9,
                                                                        max_iterations=500))
    assert kosko.activations["a"] == pytest.approx(0.5)  # f(0): nothing feeds a
    a = 0.5
    for _ in range(500):
        a = 1 / (1 + math.exp(-a))
    assert memory.converged and memory.activations["a"] == pytest.approx(a, abs=1e-8)  # a = f(a) ≈ 0.659
    assert memory.activations["b"] == pytest.approx(1 / (1 + math.exp(-(memory.activations["b"] + 0.5 * a))), abs=1e-8)
    assert memory.activations["b"] > kosko.activations["b"]


def test_a_tighter_threshold_takes_more_steps():
    edges = [E("e1", "a", "b"), E("e2", "b", "c"), E("e3", "c", "a")]
    weights = {"e1": 0.9, "e2": 0.9, "e3": 0.9}
    loose = fcm_infer(edges, weights, ["a", "b", "c"], settings=FCMSettings(convergence_threshold=0.01))
    tight = fcm_infer(edges, weights, ["a", "b", "c"], settings=FCMSettings(convergence_threshold=1e-8))
    assert loose.converged and tight.converged and tight.iterations > loose.iterations


def test_the_sigmoid_saturates_where_the_exponential_would_overflow():
    """A very negative input makes e^(−λx) overflow; the sigmoid's value there is 0, not an error (#177).
    The other tail needs no guard: e^(−λx) underflows to 0 and the value is 1."""
    from latris.operations.fcm_inference import _sigmoid

    assert _sigmoid(-1000.0, 1.0) == 0.0
    assert _sigmoid(1000.0, -1.0) == 0.0
    assert _sigmoid(1000.0, 1.0) == 1.0
    assert _sigmoid(0.0, 5.0) == 0.5
    assert _sigmoid(1.0, 2.0) == pytest.approx(1 / (1 + 2.718281828459045 ** -2))


# ── a scenario against the baseline, and the run step by step ────────


def test_change_from_baseline_is_the_scenario_less_the_run_with_nothing_held():
    edges = [E("e1", "a", "b"), E("e2", "b", "c")]
    weights = {"e1": 0.8, "e2": -0.6}
    baseline = fcm_infer(edges, weights, ["a", "b", "c"])
    scenario = fcm_infer(edges, weights, ["a", "b", "c"], clamped={"a": 1.0})
    change = change_from_baseline(scenario, baseline)
    assert change == {i: scenario.activations[i] - baseline.activations[i] for i in "abc"}
    # a is held above where it settles, b follows it up, and c, which b pushes down, falls.
    assert change["a"] > 0 and change["b"] > 0 and change["c"] < 0
    assert change_from_baseline(baseline, baseline) == {"a": 0.0, "b": 0.0, "c": 0.0}


def test_trajectory_is_the_run_step_by_step():
    result = fcm_infer([E("e1", "a", "b")], {"e1": 0.8}, ["a", "b"], initial_activations={"a": 0.2})
    steps, levels = trajectory(result)
    assert steps == list(range(result.iterations + 1))
    assert levels["a"][0] == 0.2 and levels["b"][0] == 0.5
    assert {i: v[-1] for i, v in levels.items()} == result.activations
    assert levels["b"] == [state["b"] for state in result.history]
    assert trajectory(fcm_infer([], {}, [])) == ([], {})


def test_a_long_trajectory_is_thinned_keeping_its_first_and_last_steps():
    # No change is smaller than a threshold of zero, so the run goes its full 300 steps: 301 states.
    edges = [E("e1", "a", "b"), E("e2", "b", "a")]
    settings = FCMSettings(convergence_threshold=0.0, max_iterations=300)
    result = fcm_infer(edges, {"e1": 0.9, "e2": -0.9}, ["a", "b"], initial_activations={"a": 1.0, "b": 0.0},
                       settings=settings)
    assert not result.converged and len(result.history) == 301
    steps, levels = trajectory(result)
    assert len(steps) <= 200 and steps[0] == 0 and steps[-1] == 300 and steps == sorted(set(steps))
    assert all(levels[i] == [result.history[s][i] for s in steps] for i in "ab")
    few, _ = trajectory(result, most=5)
    assert few == [0, 75, 150, 225, 300]


def _tank_spec() -> dict:
    import json
    from pathlib import Path

    import latris

    spec = Path(latris.__file__).parent / "replications" / "tank-process-fcm" / "spec.json"
    return json.loads(spec.read_text(encoding="utf-8"))


def _tank(clamp: dict[str, float], steps: int = 600) -> dict[str, float]:
    """The tank-process map iterated here, without Latris: Kosko's rule, a sigmoid, the spec's own weights
    and starting values, with ``clamp`` held at every step."""
    import math

    spec = _tank_spec()
    names = [f["label"] for f in spec["factors"]]
    w = {(e["from"], e["to"]): (-1 if e["polarity"] == "-" else 1) * abs(e["weight"]) for e in spec["links"]}
    a = {**spec["analyses"][0]["initial"], **clamp}
    for _ in range(steps):
        a = {j: clamp[j] if j in clamp else 1 / (1 + math.exp(-sum(a[i] * w.get((i, j), 0.0) for i in names)))
             for j in names}
    return a


def test_a_scenario_on_the_tank_process_map_is_stated_against_the_baseline(tmp_path, git_identity, monkeypatch):
    """`latris fcm infer --clamp` gives each factor's baseline level, scenario level and the difference, as
    iterated independently here; a run with no clamp reports no change."""
    import json

    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.operations.library import new_project

    root = tmp_path / "tank"
    new_project("tank-process-fcm", root)
    monkeypatch.chdir(root)
    runner = CliRunner()
    initial = _tank_spec()["analyses"][0]["initial"]
    start = [x for name, v in initial.items() for x in ("--initial", f"{name}={v}")]
    assert runner.invoke(app, ["fcm", "set-settings", "--max-iterations", "600", "--threshold", "1e-9"]).exit_code == 0

    clamp = {"Valve 1": 1.0}
    done = runner.invoke(app, ["--json", "fcm", "infer", "--clamp", "Valve 1=1.0", "--no-record", *start])
    assert done.exit_code == 0, done.stdout
    result = json.loads(done.stdout)["result"]
    baseline, scenario = _tank({}), _tank(clamp)
    assert result["converged"] and result["baseline_converged"] and result["baseline_iterations"] > 1
    rows = {a["variable"]: a for a in result["activations"]}
    assert set(rows) == set(baseline)
    for name, row in rows.items():
        assert row["baseline"] == pytest.approx(baseline[name], abs=5.1e-5)
        assert row["activation"] == pytest.approx(scenario[name], abs=5.1e-5)
        assert row["change"] == pytest.approx(scenario[name] - baseline[name], abs=5.1e-5)
        assert row["clamped"] is (name == "Valve 1")
    # Valve 1 is held open, above where it settles; what it feeds moves, and not everything does.
    assert rows["Valve 1"]["activation"] == 1.0 and rows["Valve 1"]["change"] > 0.2
    assert sum(1 for r in rows.values() if not r["clamped"] and abs(r["change"]) > 0.001) >= 2
    # The run itself, step by step: it starts where it was told to and ends at the levels reported.
    steps, series = result["trajectory"]["steps"], {s["variable"]: s["values"] for s in result["trajectory"]["series"]}
    assert steps[0] == 0 and steps[-1] == result["iterations"] and len(steps) <= 200
    for name, values in series.items():
        assert len(values) == len(steps)
        assert values[0] == (1.0 if name == "Valve 1" else round(initial[name], 4))
        assert values[-1] == rows[name]["activation"]

    plain = runner.invoke(app, ["--json", "fcm", "infer", "--no-record", *start])
    assert plain.exit_code == 0, plain.stdout
    alone = json.loads(plain.stdout)["result"]
    assert alone["baseline_converged"] is None and alone["baseline_iterations"] is None
    assert all(a["baseline"] is None and a["change"] is None for a in alone["activations"])
    # The baseline a scenario is read against is this very run.
    assert {a["variable"]: a["activation"] for a in alone["activations"]} == {n: r["baseline"] for n, r in rows.items()}
    assert alone["trajectory"]["steps"][-1] == alone["iterations"] == result["baseline_iterations"]
