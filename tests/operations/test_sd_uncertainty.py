"""Uncertainty ranges, sampling, Monte Carlo bands and one-at-a-time sensitivity.

Numerical checks use the bathtub's closed form: W(t) = I/k + (W0 − I/k)·e^(−k·t).
"""

from __future__ import annotations

import math

import pytest

from latris.operations import _sampling, ranges, sd_montecarlo, uncertainty
from latris.operations import analysis_results as ar
from latris.operations import sd as sd_ops
from latris.schema.attributes import ParameterUncertainty
from tests.operations.technical_claims import technical_claims

pytest.importorskip("scipy")

SETTINGS = {"final_time": 10, "dt": 0.25, "saveper": 1, "method": "adaptive"}


def _exact(t, inflow=5.0, k=0.1, initial=100.0):
    eq = inflow / k
    return eq + (initial - eq) * math.exp(-k * t)


def _spec(distribution, **params):
    return ParameterUncertainty(target_id="x", distribution=distribution, params=params)


# ── schema + sampling ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("distribution", "params", "match"),
    [
        ("triangular", {"min": 1, "max": 3}, "missing mode"),
        ("uniform", {"min": 3, "max": 1}, "min must be less"),
        ("normal", {"mean": 1, "sd": -1}, "sd must be positive"),
        ("lognormal", {"mean": -1, "sd": 1}, "positive mean"),
        ("gamma", {"shape": 1, "scale": 1, "mode": 2}, "unexpected mode"),
    ],
)
def test_distribution_parameters_are_validated(distribution, params, match):
    with pytest.raises(ValueError, match=match):
        _spec(distribution, **params)


def test_latin_hypercube_hits_every_stratum_once():
    n = 50
    draws = _sampling.sample({"x": _spec("uniform", min=0, max=1)}, n, seed=7)
    bins = sorted(int(d["x"] * n) for d in draws)
    assert bins == list(range(n))


def test_seed_determines_samples():
    specs = {"a": _spec("normal", mean=0, sd=1), "b": _spec("triangular", min=0, mode=1, max=4)}
    assert _sampling.sample(specs, 20, seed=3) == _sampling.sample(specs, 20, seed=3)
    assert _sampling.sample(specs, 20, seed=3) != _sampling.sample(specs, 20, seed=4)


def test_truncation_keeps_draws_in_bounds():
    draws = _sampling.sample({"x": _spec("normal", mean=0, sd=1, min=-0.5, max=2)}, 500, seed=1, method="random")
    assert all(-0.5 <= d["x"] <= 2 for d in draws)


@pytest.mark.parametrize(
    "spec",
    [_spec("uniform", min=2, max=5), _spec("triangular", min=0, mode=1, max=4),
     _spec("normal", mean=3, sd=2), _spec("lognormal", mean=2, sd=0.5), _spec("normal", mean=0, sd=1, min=-1)],
)
def test_pure_python_inverse_matches_scipy(spec, monkeypatch):
    with_scipy = _sampling.Sampler(spec)
    monkeypatch.setattr(_sampling, "_scipy_dist", lambda _spec: None)
    pure = _sampling.Sampler(spec)
    for u in (0.01, 0.05, 0.3, 0.5, 0.77, 0.95, 0.99):
        assert pure.ppf(u) == pytest.approx(with_scipy.ppf(u), rel=1e-6, abs=1e-9)


def test_percentile_and_spearman():
    assert _sampling.percentile([1, 2, 3, 4], 50) == 2.5
    assert _sampling.percentile([1, 2, 3, 4], 0) == 1 and _sampling.percentile([1, 2, 3, 4], 100) == 4
    assert _sampling.spearman([1, 2, 3, 4], [10, 20, 30, 45]) == pytest.approx(1.0)
    assert _sampling.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert _sampling.spearman([1, 1, 1, 1], [1, 2, 3, 4]) is None


# ── store ────────────────────────────────────────────────────────────


def test_set_uncertainty_checks_target_and_value(sd_bathtub_root):
    root = sd_bathtub_root
    with pytest.raises(ValueError, match="lies outside"):
        ranges.set_range("sd", "Drain Rate", "uniform", {"min": 0.5, "max": 1}, root=root)
    with pytest.raises(ValueError):
        ranges.set_range("sd", "Inflow", "uniform", {"min": 1, "max": 9}, root=root)  # a flow
    entry, _ = ranges.set_range("sd",
        "Drain Rate", "uniform", {"min": 0.05, "max": 0.2}, rationale="plumber's estimate", origin="ai-proposed",
        root=root,
    )
    assert entry.parameter_cell_id == "sd:constant" and entry.origin == "ai-proposed"
    ranges.set_range("sd", "Water", "triangular", {"min": 80, "mode": 100, "max": 110}, root=root)
    assert set(ranges.by_target("sd", sd_ops.require_project(root))) == {
        e.target_id for e in uncertainty.load(sd_ops.require_project(root)).entries
    }
    ranges.clear_range("sd", "Water", root=root)
    assert len(uncertainty.load(sd_ops.require_project(root)).entries) == 1


def test_a_beta_or_gamma_takes_a_mean_and_sd(sd_bathtub_root):
    """As a decision tree's or Markov model's ranges already do (``psa``): converted by the method of
    moments, with the mean and sd as given kept in the reason."""
    entry, _ = ranges.set_range("sd", "Drain Rate", "gamma", {"mean": 0.1, "sd": 0.02}, rationale="guess",
                                           root=sd_bathtub_root)
    assert entry.params == pytest.approx({"shape": 25.0, "scale": 0.004})
    assert entry.rationale == "mean 0.1, sd 0.02; guess"
    dist = _sampling._scipy_dist(entry)
    assert dist.mean() == pytest.approx(0.1) and dist.std() == pytest.approx(0.02)

    # A beta on a range other than 0 to 1 takes its mean and sd on that range.
    params, reason = _sampling.from_mean_sd("beta", {"mean": 30, "sd": 10, "min": 0, "max": 100})
    assert params == pytest.approx({"min": 0, "max": 100, "alpha": 6.0, "beta": 14.0}) and reason == "mean 30, sd 10"
    scaled = _sampling._scipy_dist(_spec("beta", **params))
    assert scaled.mean() == pytest.approx(30) and scaled.std() == pytest.approx(10)

    # Its own parameters, and every other distribution, pass through untouched.
    assert _sampling.from_mean_sd("beta", {"alpha": 2, "beta": 5}, "r") == ({"alpha": 2, "beta": 5}, "r")
    assert _sampling.from_mean_sd("normal", {"mean": 1, "sd": 2}) == ({"mean": 1, "sd": 2}, "")
    with pytest.raises(ValueError, match="standard deviation below"):
        _sampling.from_mean_sd("beta", {"mean": 0.5, "sd": 0.6})


def test_the_schema_says_what_each_distribution_takes():
    from latris.schema.attributes import PARAMS_HELP
    from latris.schema.build_spec import SpecEquationUncertainty, SpecRiskUncertainty, SpecUncertainty

    for words in ("triangular: min, mode, max", "beta: alpha, beta", "gamma: shape, scale", "mean and sd"):
        assert words in PARAMS_HELP
    for model in (SpecUncertainty, SpecEquationUncertainty, SpecRiskUncertainty):
        assert model.model_fields["params"].description == PARAMS_HELP


# ── Monte Carlo ──────────────────────────────────────────────────────


def test_monte_carlo_bands_match_closed_form(sd_bathtub_root):
    root = sd_bathtub_root
    with pytest.raises(ValueError, match="no uncertain values"):
        sd_ops.run_monte_carlo(runs=10, settings=SETTINGS, root=root)
    ranges.set_range("sd", "Drain Rate", "uniform", {"min": 0.05, "max": 0.2}, root=root)
    payload = sd_ops.run_monte_carlo(runs=200, seed=11, settings=SETTINGS, root=root)
    water = payload["variables"][0]
    assert payload["labels"][water] == "Water" and payload["succeeded"] == 200
    # W(10) falls monotonically as k rises, so its median is W at the median k (0.125).
    assert payload["end"][water]["p50"] == pytest.approx(_exact(10, k=0.125), rel=5e-3)
    assert payload["end"][water]["p0"] >= _exact(10, k=0.2) - 1e-6
    assert payload["end"][water]["p100"] <= _exact(10, k=0.05) + 1e-6
    assert payload["end"][water]["baseline"] == pytest.approx(_exact(10), rel=1e-5)
    for t in range(len(payload["times"])):
        column = [payload["bands"][water]["series"][f"{p:g}"][t] for p in _sampling.PERCENTILES]
        assert column == sorted(column)
    assert payload["influence"][water][0]["rho"] == pytest.approx(-1.0)

    again = sd_ops.run_monte_carlo(runs=200, seed=11, settings=SETTINGS, root=root)
    assert again["end"] == payload["end"]


def test_a_threshold_is_the_share_of_runs_that_meet_it(sd_bathtub_root):
    root = sd_bathtub_root
    ranges.set_range("sd", "Drain Rate", "uniform", {"min": 0.05, "max": 0.2}, root=root)
    # W(t) falls as k rises, so W(t) < W(t; k*) exactly when k > k*: a share (0.2 − k*) / 0.15 of the range.
    half, third = _exact(10, k=0.125), _exact(5, k=0.15)
    payload = sd_ops.run_monte_carlo(runs=200, seed=11, settings=SETTINGS, root=root, thresholds=[
        f"Water < {half!r}", f"Water > {half!r} liter at 10", f"Water <= {third!r} at 5",
        f"water < {half / 1000!r} m**3"])
    below, above, earlier, converted = payload["thresholds"]
    water = payload["variables"][0]
    assert (below["variable"], below["op"], below["at"], below["runs"]) == (water, "<", 10, 200)
    assert below["share"] == pytest.approx(0.5, abs=0.01)  # Latin hypercube: one draw per 1/200 of the range
    assert below["se"] == pytest.approx(math.sqrt(below["share"] * (1 - below["share"]) / 200), rel=1e-5)
    assert below["met"] + above["met"] == 200 and above["share"] == pytest.approx(0.5, abs=0.01)
    assert earlier["at"] == 5 and earlier["share"] == pytest.approx(1 / 3, abs=0.01)
    # A value in other units of the same dimension is converted to the stock's own.
    assert converted["value"] == pytest.approx(half) and converted["met"] == below["met"]
    assert sd_montecarlo.describe_threshold(payload, below).startswith(f"Water < {half:g} liter at 10 ")
    assert "of runs (" in sd_montecarlo.describe_threshold(payload, below)

    # No threshold, no key: a result recorded before thresholds existed reads the same.
    assert "thresholds" not in sd_ops.run_monte_carlo(runs=20, settings=SETTINGS, root=root)
    # A variable only a threshold names is followed too.
    flows = sd_ops.run_monte_carlo(runs=20, settings=SETTINGS, thresholds=["Outflow > 0"], root=root)
    assert [flows["labels"][v] for v in flows["variables"]] == ["Water", "Outflow"]
    assert flows["thresholds"][0]["share"] == 1.0 and flows["thresholds"][0]["se"] == 0.0


@pytest.mark.parametrize(("threshold", "message"), [
    ("Water below 30", "a threshold reads 'Variable < value"),
    ("Level < 30", "'Level' is not a stock, flow or auxiliary"),
    ("Water < 30 at 25", "the run covers 0 to 10"),
    ("Water < 30 second", "a threshold in second can't be compared"),
])
def test_a_threshold_that_cannot_be_read_is_refused(sd_bathtub_root, threshold, message):
    ranges.set_range("sd", "Drain Rate", "uniform", {"min": 0.05, "max": 0.2}, root=sd_bathtub_root)
    with pytest.raises(ValueError, match=message):
        sd_ops.run_monte_carlo(runs=20, settings=SETTINGS, thresholds=[threshold], root=sd_bathtub_root)


def test_a_threshold_is_recorded_reported_and_run_again(sd_bathtub_root, monkeypatch):
    from latris.exporters.markdown import render
    from latris.operations import analyse_step, analysis_replay
    from latris.repo.layout import ProjectPaths

    root = sd_bathtub_root
    monkeypatch.chdir(root)
    ranges.set_range("sd", "Drain Rate", "uniform", {"min": 0.05, "max": 0.2}, root=root)
    out = analyse_step.analyse("uncertainty", model_type="sd", root=root, options_given={
        "runs": 40, "seed": 3, "thresholds": ["Water < 60 at 10"], "settings": SETTINGS})
    [row] = out["result"]["thresholds"]
    run, _ = ar.get_result(out["run_id"], root=root)
    assert "Water < 60 liter at 10" in run.output_summary and run.hyperparameters["thresholds"] == ["Water < 60 at 10"]
    # The same analysis with another threshold is another result, not a newer run of this one.
    other = analyse_step.analyse("uncertainty", model_type="sd", root=root, options_given={
        "runs": 40, "seed": 3, "thresholds": ["Water < 70 at 10"], "settings": SETTINGS})
    assert len(ar.report_results(root=root)) == 2 and other["run_id"] != out["run_id"]

    report = render(ProjectPaths(root), model_type="sd", ai=False)
    assert "The share of the runs that meet each threshold" in report
    assert f"| Water < 60 liter | 10 years | {row['met']} of 40 | **{row['share']:.0%}** ± " in report
    claims = technical_claims("answer_to_question", "sd", root=root)
    assert any(c.startswith("Across the sampled runs, Water < 60 liter at 10 ") for c in claims)
    from latris.operations.interpret import extract_claims

    worded = [c for s in ("answer_to_question", "confidence_assessment", "sensitivity", "implications")
              for c in extract_claims(s, "sd", root=root)]
    # The sections someone deciding reads have the threshold in the reader's form only (#409).
    assert any(c.startswith("Water is below 60 liter after 10 years in ") and "in 100 runs" in c for c in worded)
    assert not any(c.startswith("Across the sampled runs, Water < 60") for c in worded)

    # Its definition carries the threshold, so running it again asks the same question.
    definition = next(a for a in analysis_replay.definitions(root=root)
                      if getattr(a, "thresholds", None) == ["Water < 60 at 10"])
    _, again = analysis_replay.compute(definition, root=root)
    assert again["thresholds"] == out["result"]["thresholds"]


def test_monte_carlo_is_recorded_and_goes_stale_with_its_ranges(sd_bathtub_root):
    root = sd_bathtub_root
    ranges.set_range("sd", "Drain Rate", "uniform", {"min": 0.05, "max": 0.2}, root=root)
    payload = sd_ops.run_monte_carlo(runs=20, settings=SETTINGS, root=root)
    _, run_id = sd_ops.record_monte_carlo(payload, root=root)
    shown = ar.report_results(root=root)
    assert [r.run.id for r in shown] == [run_id] and not shown[0].stale
    assert shown[0].run.seed == 1234
    ranges.set_range("sd", "Drain Rate", "uniform", {"min": 0.05, "max": 0.3}, root=root)
    assert ar.report_results(root=root)[0].stale


def test_monte_carlo_time_guard(sd_bathtub_root):
    ranges.set_range("sd", "Drain Rate", "uniform", {"min": 0.05, "max": 0.2}, root=sd_bathtub_root)
    with pytest.raises(ValueError, match="would take about"):
        sd_ops.run_monte_carlo(runs=1000, max_seconds=0.0001, settings=SETTINGS, root=sd_bathtub_root)


def _bathtub_model(root):
    from latris.operations.sd import compile_project

    ranges.set_range("sd", "Drain Rate", "uniform", {"min": 0.05, "max": 0.2}, root=root)
    return compile_project(**SETTINGS, root=root), ranges.by_target("sd", sd_ops.require_project(root))


def test_monte_carlo_refusals_and_failed_draws(sd_bathtub_root, monkeypatch):
    """The run-count bounds, a failed baseline, and draws that fail or break the model."""
    import dataclasses

    from latris.operations import sd_montecarlo as mc
    from latris.operations._sd_eval import EquationError

    model, specs = _bathtub_model(sd_bathtub_root)
    for runs in (1, mc.MAX_RUNS + 1):
        with pytest.raises(ValueError, match="runs must be between 2 and"):
            mc.monte_carlo(model, specs, runs=runs)

    real = mc.simulate
    calls = {"n": 0}

    def flaky(m):
        calls["n"] += 1
        if calls["n"] == 1:
            return real(m)  # the baseline
        if calls["n"] % 3 == 0:
            raise EquationError("division by zero in Outflow")
        res = real(m)
        return dataclasses.replace(res, success=False, message="step size too small") if calls["n"] % 3 == 1 else res

    monkeypatch.setattr(mc, "simulate", flaky)
    with pytest.raises(ValueError, match=r"only \d+ of 12 runs succeeded.*First error: "):
        mc.monte_carlo(model, specs, runs=12)
    calls["n"] = 0
    payload = mc.monte_carlo(model, specs, runs=4)  # 2 of 4 succeed: enough
    assert (payload["succeeded"], payload["failed"]) == (2, 2)
    assert payload["failure_examples"] == ["division by zero in Outflow", "step size too small"]

    monkeypatch.setattr(mc, "simulate", lambda m: dataclasses.replace(real(m), success=False, message="diverged"))
    with pytest.raises(ValueError, match="the baseline run failed before sampling: diverged"):
        mc.monte_carlo(model, specs, runs=10)


def test_monte_carlo_payload_shape(sd_bathtub_root):
    from latris.operations import sd_montecarlo as mc

    model, specs = _bathtub_model(sd_bathtub_root)
    p = mc.monte_carlo(model, specs, runs=20, seed=3)
    (param,) = p["parameters"]
    assert param["label"] == "Drain Rate" and param["attribute"] == "constant" and param["distribution"] == "uniform"
    assert 0.05 <= param["sampled"]["min"] <= param["sampled"]["mean"] <= param["sampled"]["max"] <= 0.2
    assert p["skipped_parameters"] == [] and p["scenario"] is None and p["runs"] == p["succeeded"] == 20
    water = p["variables"][0]
    assert set(p["bands"][water]) == {"percentiles", "series", "mean", "baseline"}
    assert set(p["end"][water]) == {*(f"p{x:g}" for x in _sampling.PERCENTILES), "mean", "baseline"}
    assert [r["label"] for r in p["influence"][water]] == ["Drain Rate"]


# ── one-at-a-time sensitivity ────────────────────────────────────────


def test_tornado_ranks_by_swing_with_closed_form_values(sd_bathtub_root):
    root = sd_bathtub_root
    ranges.set_range("sd", "Drain Rate", "uniform", {"min": 0.05, "max": 0.2}, root=root)
    payload = sd_ops.run_sensitivity("Water", metric="final", settings=SETTINGS, root=root)
    rows = {r["label"]: r for r in payload["parameters"]}
    assert [r["label"] for r in payload["parameters"]][0] == "Drain Rate"

    drain = rows["Drain Rate"]
    assert drain["range_source"].startswith("uniform")
    assert drain["low"] == pytest.approx(0.0575) and drain["high"] == pytest.approx(0.1925)
    assert drain["result_low"] == pytest.approx(_exact(10, k=0.0575), rel=1e-4)
    assert drain["result_high"] == pytest.approx(_exact(10, k=0.1925), rel=1e-4)

    inflow = rows["Inflow Rate"]
    assert inflow["range_source"] == "±10%"
    assert inflow["swing"] == pytest.approx(_exact(10, inflow=5.5) - _exact(10, inflow=4.5), rel=1e-4)
    assert all(r["weak"] for r in payload["parameters"])  # nothing is checked in the fixture
    assert payload["baseline"] == pytest.approx(_exact(10), rel=1e-5)


def test_tornado_metrics(sd_bathtub_root):
    root = sd_bathtub_root
    peak_time = sd_ops.run_sensitivity("Water", metric="peak-time", settings=SETTINGS, root=root)
    assert peak_time["baseline"] == 0 and peak_time["units"] == "years"  # draining from 100 L: peak at t=0
    at5 = sd_ops.run_sensitivity("Water", metric="at:5", settings=SETTINGS, root=root)
    assert at5["baseline"] == pytest.approx(_exact(5), rel=1e-4)
    with pytest.raises(ValueError, match="outside the simulated time"):
        sd_ops.run_sensitivity("Water", metric="at:50", settings=SETTINGS, root=root)
    with pytest.raises(ValueError, match="unknown metric"):
        sd_ops.run_sensitivity("Water", metric="median", settings=SETTINGS, root=root)
