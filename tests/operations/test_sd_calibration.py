"""System dynamics calibration: least squares recovers known values, protects elicited ones, records and applies."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from latris.operations import sd as sd_ops
from latris.operations import sd_calibration as cal
from latris.operations.build import build_from_spec, load_spec
from latris.operations.datasets import upload_dataset
from latris.operations.init import init_project

RATE, START = 0.3, 50.0  # the truth the data are drawn from

SPEC = """
model_type: sd
factors: [{label: Population}, {label: Growth}, {label: Growth rate}, {label: Rate multiplier}]
links:
  - {from: Growth, to: Population, kind: flow}
  - {from: Population, to: Growth}
  - {from: Growth rate, to: Growth}
  - {from: Rate multiplier, to: Growth}
sd:
  settings: {time_units: year, initial_time: 0, final_time: 10, dt: 0.01, saveper: 1, integration_method: rk4}
  roles:
    - {node: Population, role: stock}
    - {node: Growth, role: flow}
    - {node: Growth rate, role: constant}
    - {node: Rate multiplier, role: constant}
  stocks: [{node: Population, value: 40, units: dimensionless}]
  constants:
    - {node: Growth rate, value: 0.1, units: 1/year}
    - {node: Rate multiplier, value: 1, units: dimensionless}
  equations: [{node: Growth, expression: growth_rate * rate_multiplier * population, units: 1/year}]
"""


def _build_project(base: Path):
    root = base / "growth"
    init_project(root, statement="How fast does it grow?")
    build_from_spec(load_spec(SPEC), root=root)
    rng = np.random.default_rng(4)
    t = np.arange(0, 11)
    noisy = START * np.exp(RATE * t) * np.exp(rng.normal(0, 0.05, len(t)))
    for name, df in (("counts", pd.DataFrame({"year": t, "Population": noisy})),
                     ("renamed", pd.DataFrame({"year": t, "pop": noisy})),
                     ("late", pd.DataFrame({"year": t + 5, "Population": noisy})),
                     ("zeros", pd.DataFrame({"year": t, "Population": np.r_[0.0, noisy[1:]]}))):
        csv = base / f"{name}.csv"
        df.to_csv(csv, index=False)
        upload_dataset(csv, name=name, root=root)
    return root


@pytest.fixture
def project(built_once, monkeypatch):
    root = built_once(_build_project)
    monkeypatch.chdir(root)
    return root


def _q(p, name):
    return next(q for q in p["parameters"] if q["name"] == name)


def test_recovers_the_values_the_data_came_from(project):
    p = cal.calibrate("counts", time="year", fit=["Growth rate", "Population"], scale="log", root=project)
    rate, start = _q(p, "Growth rate"), _q(p, "Population")
    assert rate["kind"] == "constant" and start["kind"] == "initial" and rate["start"] == 0.1
    assert rate["ci_low"] < RATE < rate["ci_high"] and start["ci_low"] < START < start["ci_high"]
    assert p["n"] == 11 and p["dof"] == 9 and p["converged"] and not p["warnings"]
    (s,) = p["series"]
    assert s["variable"] == "Population" and s["column"] == "Population" and s["r2"] > 0.99
    assert s["rmse"] == pytest.approx(math.sqrt(p["sse"] / 11))
    assert "Calibrated to counts" in cal.describe(p) and "log scale" in cal.describe(p)
    linear = cal.calibrate("counts", time="year", fit=["Growth rate", "Population"], root=project)
    assert linear["scale"] == "linear" and _q(linear, "Growth rate")["ci_low"] < RATE < _q(linear, "Growth rate")[
        "ci_high"]


def test_columns_by_name_or_mapped(project):
    p = cal.calibrate("renamed", time="year", fit=["Growth rate"], columns={"Population": "pop"}, root=project)
    assert p["series"][0]["column"] == "pop"
    with pytest.raises(cal.CalibrationError, match="no dataset column is named like a model variable"):
        cal.calibrate("renamed", time="year", fit=["Growth rate"], root=project)


def test_confounded_values_are_flagged(project):
    """Rate × multiplier is all the data see: the two can't be told apart."""
    p = cal.calibrate("counts", time="year", fit=["Growth rate", "Rate multiplier"], scale="log", root=project)
    assert any("barely tell them apart" in w or "can't all be told apart" in w for w in p["warnings"])
    product = _q(p, "Growth rate")["estimate"] * _q(p, "Rate multiplier")["estimate"]
    alone = cal.calibrate("counts", time="year", fit=["Growth rate"], scale="log", root=project)
    assert product == pytest.approx(_q(alone, "Growth rate")["estimate"], rel=1e-3)  # what the data do pin down


def test_refusals(project):
    for kw, match in (
        ({"fit": []}, "say which constants"),
        ({"fit": ["Growth"]}, "neither a constant nor a stock"),
        ({"fit": ["Growth rate", "Growth rate"]}, "listed twice"),
        ({"fit": ["Growth rate"], "scale": "cube"}, "scale"),
        ({"fit": ["Growth rate"], "time": "when"}, "no column 'when'"),
        ({"fit": ["Growth rate"], "columns": {"Population": "nope"}}, "no column 'nope'"),
    ):
        with pytest.raises(cal.CalibrationError, match=match):
            cal.calibrate("counts", **({"time": "year"} | kw), root=project)
    with pytest.raises(cal.CalibrationError, match="outside the run"):
        cal.calibrate("late", time="year", fit=["Growth rate"], root=project)
    with pytest.raises(cal.CalibrationError, match="zero or less"):
        cal.calibrate("zeros", time="year", fit=["Growth rate"], scale="log", root=project)
    sd_ops.set_constant("Growth rate", 0.1, "1/year", origin="human-elicited", root=project)
    with pytest.raises(cal.CalibrationError, match="elicited, so the fit leaves it alone"):
        cal.calibrate("counts", time="year", fit=["Growth rate"], root=project)


def test_record_apply_and_provenance(project):
    from latris.operations.analysis_results import report_results

    p = cal.calibrate("counts", time="year", fit=["Growth rate", "Population"], scale="log", root=project)
    sha, run_id = cal.record(p, root=project)
    assert sha and any(r.run.result_kind == "sd-calibration" for r in report_results(root=project))
    cal.apply_fit(p, run_id, root=project)
    rate = next(e for e in sd_ops.get_constants(root=project).entries if e.value == _q(p, "Growth rate")["estimate"])
    assert rate.origin == "data-derived" and rate.source_id == run_id and rate.units == "1/year"
    stock = next(e for e in sd_ops.get_stocks(root=project).entries)
    assert stock.initial_value == pytest.approx(_q(p, "Population")["estimate"]) and stock.origin == "data-derived"


def test_spec_report_cli_and_route(project):
    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.exporters.markdown import render
    from latris.operations.analysis_results import report_results
    from latris.operations.formalisms import for_analysis
    from latris.repo.layout import ProjectPaths
    from latris.schema.build_spec import make_analysis
    from latris.server.app import create_app

    a = make_analysis(kind="sd_calibrate", dataset="counts", time="year", fit=["Growth rate"], scale="log")
    assert for_analysis("sd_calibrate").run(a, project)
    md = render(ProjectPaths(project), model_type="sd", ai=False)
    assert "System dynamics: calibration to data" in md and "Growth rate" in md and "RMS error" in md
    (run,) = [r for r in report_results(root=project) if r.run.result_kind == "sd-calibration"]
    back = for_analysis("sd_calibrate").definition(run.payload)
    assert (back.dataset, back.fit, back.scale) == ("counts", ["Growth rate"], "log")

    r = CliRunner().invoke(app, ["sd", "calibrate", "counts", "--time", "year", "--fit", "Growth rate", "--fit",
                                 "Population", "--log", "--apply"])
    assert r.exit_code == 0, r.output
    assert "Calibrated to counts" in r.output and "applied" in r.output and "(start)" in r.output
    assert all(e.origin == "data-derived" for e in sd_ops.get_stocks(root=project).entries)
    bad = CliRunner().invoke(app, ["sd", "calibrate", "counts", "--time", "year", "--fit", "Growth rate",
                                   "--apply", "--no-record"])
    assert bad.exit_code != 0

    c = TestClient(create_app(project_root=project))
    res = c.post("/api/sd/calibrate", json={"dataset": "counts", "time": "year", "fit": ["Growth rate"],
                                            "log": True, "record": False})
    assert res.status_code == 200 and res.json()["commit_sha"] is None
    assert res.json()["result"]["parameters"][0]["name"] == "Growth rate"
    assert c.post("/api/sd/calibrate", json={"dataset": "counts", "time": "year", "fit": ["Growth"]}).status_code == 422
    assert c.post("/api/sd/calibrate", json={"dataset": "counts", "time": "year", "fit": ["Growth rate"],
                                             "scale": "log"}).status_code == 422  # a field it doesn't take


# ── Edge cases found in review (#109) ─────────────────────────────────────────────────────────────────────────


def test_a_value_that_starts_at_zero_can_leave_it(project):
    sd_ops.set_constant("Growth rate", 0.0, "1/year", root=project)
    p = cal.calibrate("counts", time="year", fit=["Growth rate", "Population"], scale="log", root=project)
    rate = _q(p, "Growth rate")
    assert rate["start"] == 0 and rate["ci_low"] < RATE < rate["ci_high"]
    assert not any("stopped at zero" in w for w in p["warnings"])


def test_empty_and_unsorted_data(project, tmp_path):
    t = np.arange(0, 11)
    y = START * np.exp(RATE * t)
    frames = {"empty": pd.DataFrame({"year": t, "Population": [np.nan] * len(t)}),
              "shuffled": pd.DataFrame({"year": t, "Population": y}).sample(frac=1, random_state=2),
              "sorted": pd.DataFrame({"year": t, "Population": y})}
    for name, df in frames.items():
        csv = tmp_path / f"{name}.csv"
        df.to_csv(csv, index=False)
        upload_dataset(csv, name=name, root=project)
    with pytest.raises(cal.CalibrationError, match="'Population' has no observations"):
        cal.calibrate("empty", time="year", fit=["Growth rate"], root=project)
    a = cal.calibrate("shuffled", time="year", fit=["Growth rate", "Population"], scale="log", root=project)
    b = cal.calibrate("sorted", time="year", fit=["Growth rate", "Population"], scale="log", root=project)
    assert not any("apart" in w for w in a["warnings"])
    assert [pt["time"] for pt in a["series"][0]["points"]] == list(map(float, t))
    assert _q(a, "Growth rate")["estimate"] == pytest.approx(_q(b, "Growth rate")["estimate"], rel=1e-9)


def test_run_calibrates_records_and_applies_in_one_call(project):
    with pytest.raises(cal.CalibrationError, match="must be recorded"):
        cal.run("counts", time="year", fit=["Growth rate"], record_it=False, apply=True, root=project)
    p, sha = cal.run("counts", time="year", fit=["Growth rate"], record_it=False, root=project)
    assert sha is None and "run_id" not in p
    p, sha = cal.run("counts", time="year", fit=["Growth rate"], scale="log", apply=True, root=project)
    assert sha and p["run_id"] and len(p["applied"]) == 1
    rate = next(e for e in sd_ops.get_constants(root=project).entries if e.source_id == p["run_id"])
    assert rate.value == _q(p, "Growth rate")["estimate"] and rate.origin == "data-derived"


def test_applying_the_fit_doesnt_make_it_out_of_date(project):
    """#119: writing the estimates into the model changes the parameter files, but not what the fit read."""
    from latris.operations.analysis_replay import definitions
    from latris.operations.analysis_results import is_stale
    from latris.operations.analysis_runs import iter_runs
    from latris.repo.project import require_project

    p, _ = cal.run("counts", time="year", fit=["Growth rate", "Population"], scale="log", apply=True, root=project)
    run = next(r for r in iter_runs(root=project) if r.id == p["run_id"])
    paths = require_project(project)
    assert not is_stale(run, paths)
    assert [a.kind for a in definitions(root=project)] == ["sd_calibrate"]  # a spec replays it
    # Editing a fitted value by hand doesn't age it either; a value it held fixed does.
    sd_ops.set_constant("Growth rate", 0.3, "1/year", root=project)
    assert not is_stale(run, paths)
    sd_ops.set_constant("Rate multiplier", 2, "dimensionless", root=project)
    assert is_stale(run, paths)


def test_a_singular_fit_answers_null_not_nan(project, monkeypatch):
    """When the fit is singular its values have no standard error: the CLI's --json and the route send null,
    which JSON can carry, not NaN, which it can't (#190)."""
    import json

    from fastapi.testclient import TestClient
    from typer.testing import CliRunner

    from latris.cli.app import app
    from latris.server.app import create_app

    def singular(_a):
        raise np.linalg.LinAlgError("singular matrix")

    monkeypatch.setattr(np.linalg, "inv", singular)

    def strict(text: str):
        return json.loads(text, parse_constant=lambda c: pytest.fail(f"{c} in the JSON"))

    r = CliRunner().invoke(app, ["--json", "sd", "calibrate", "counts", "--time", "year", "--fit", "Growth rate",
                                 "--log", "--no-record"])
    assert r.exit_code == 0, r.output
    (q,) = strict(r.output)["result"]["parameters"]
    assert q["estimate"] > 0 and (q["se"], q["ci_low"], q["ci_high"]) == (None, None, None)
    human = CliRunner().invoke(app, ["sd", "calibrate", "counts", "--time", "year", "--fit", "Growth rate", "--log",
                                     "--no-record"])
    assert human.exit_code == 0 and "singular" in human.output, human.output

    res = TestClient(create_app(project_root=project)).post(
        "/api/sd/calibrate", json={"dataset": "counts", "time": "year", "fit": ["Growth rate"], "log": True,
                                   "record": False})
    assert res.status_code == 200, res.text
    assert strict(res.text)["result"]["parameters"][0]["se"] is None
