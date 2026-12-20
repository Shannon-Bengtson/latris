"""CLI integration tests for the `sd` command group."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from tests.conftest import SD_BATHTUB_ROLES

runner = CliRunner()


@pytest.fixture
def diagram(sd_diagram_root, monkeypatch):
    monkeypatch.chdir(sd_diagram_root)
    return sd_diagram_root


@pytest.fixture
def bathtub(sd_bathtub_root, monkeypatch):
    monkeypatch.chdir(sd_bathtub_root)
    return sd_bathtub_root


def _ok(args: list[str]):
    r = runner.invoke(app, ["sd", *args])
    assert r.exit_code == 0, r.stdout
    return r


def test_full_workflow_from_diagram_to_simulation(diagram):
    before = runner.invoke(app, ["check", "structure", "--type", "sd"])
    assert before.exit_code == 1
    assert "unclassified" in before.stdout

    for label, role in SD_BATHTUB_ROLES:
        _ok(["set-role", label, role])
    _ok(["set-initial-value", "Water", "100", "--units", "liter", "--non-negative"])
    _ok(["set-constant", "Inflow Rate", "5", "-u", "liter/year"])
    _ok(["set-constant", "Drain Rate", "0.1", "-u", "1/year", "--origin", "human-elicited"])
    _ok(["set-equation", "Inflow", "inflow_rate", "-u", "liter/year"])
    _ok(["set-equation", "Outflow", "water * drain_rate", "-u", "liter/year"])

    after = runner.invoke(app, ["check", "structure", "--type", "sd"])
    assert after.exit_code == 0 and "complete" in after.stdout


def test_listings(bathtub):
    assert "source_sink" in _ok(["roles"]).stdout
    eqs = _ok(["equations"]).stdout
    assert "water * drain_rate" in eqs and "flow" in eqs
    assert "100" in _ok(["stocks"]).stdout
    assert "1/year" in _ok(["constants"]).stdout
    assert "no tables" in _ok(["tables"]).stdout


def test_equation_errors_are_reported(diagram):
    r = runner.invoke(app, ["sd", "set-equation", "Inflow", "1", "-u", "liter/year"])
    assert r.exit_code != 0
    assert "sd set-role" in r.stdout

    runner.invoke(app, ["sd", "set-role", "Outflow", "flow"])
    r = runner.invoke(app, ["sd", "set-equation", "Outflow", "water * k", "-u", "liter/year"])
    assert r.exit_code != 0
    assert "not a classified SD variable" in r.stdout


def test_check_reports_unit_errors(bathtub):
    _ok(["set-equation", "Inflow", "inflow_rate", "-u", "liter"])
    r = runner.invoke(app, ["check", "structure", "--type", "sd"])
    assert r.exit_code == 1
    assert "flow_units_incompatible" in r.stdout
    flat = "".join(r.stdout.split()).replace("│", "")  # undo rich's table wrapping
    assert "(liter)/year" in flat


def test_table_round_trip(bathtub):
    # Equations have no unit literals: a unit-bearing number is a named, sourced constant.
    _ok(["set-equation", "Outflow", "water * drain_rate * TABLE(water / water)", "-u", "liter/year"])
    r = runner.invoke(app, ["check", "structure", "--type", "sd"])
    assert r.exit_code == 1 and "missing_table" in r.stdout

    _ok(["set-table", "Outflow", "-p", "0:0", "-p", "1:0.2", "--x-units", "dimensionless", "--y-units", "dimensionless"])
    assert "(0, 0), (1, 0.2)" in _ok(["tables"]).stdout
    assert runner.invoke(app, ["check", "structure", "--type", "sd"]).exit_code == 0


def test_set_table_validates_points(bathtub):
    r = runner.invoke(app, ["sd", "set-table", "Outflow", "-p", "0-1", "--x-units", "dimensionless",
                            "--y-units", "dimensionless"])
    assert r.exit_code != 0


def test_simulate_summary(bathtub):
    pytest.importorskip("scipy")
    r = _ok(["simulate", "--final-time", "20", "--saveper", "5", "--no-record"])
    assert "Water" in r.stdout and "56.7668" in r.stdout  # 50 + 50·e^(−2)
    assert "recorded" not in r.stdout


def test_simulate_json_and_record(bathtub):
    pytest.importorskip("scipy")
    r = runner.invoke(app, ["--json", "sd", "simulate", "--final-time", "10", "--saveper", "5", "--method", "adaptive"])
    assert r.exit_code == 0, r.output
    payload = json.loads(r.stdout)["result"]
    assert payload["success"] is True
    assert payload["baseline"]["times"] == [0.0, 5.0, 10.0]
    water = next(i for i, label in payload["baseline"]["labels"].items() if label == "Water")
    assert payload["baseline"]["series"][water][-1] == pytest.approx(50 + 50 * 2.718281828459045**-1, rel=1e-5)
    assert payload["run_id"].startswith("analysis-run_")


def test_simulate_a_run_that_fails(bathtub):
    """A what-if that blows up: the comparison is printed from its typed runs, the failure is named, exit 1."""
    blow_up = ["simulate", "--final-time", "400", "--dt", "1", "--method", "euler", "--set", "Drain Rate=-1000",
               "--no-record"]
    r = runner.invoke(app, ["sd", *blow_up])
    assert r.exit_code == 1, r.output
    assert "Drain Rate: 0.1 1/year → -1000 1/year" in r.stdout and "+inf" in r.stdout
    assert "what-if failed:" in r.stdout and "non-finite" in r.stdout

    as_json = runner.invoke(app, ["--json", "sd", *blow_up])
    assert as_json.exit_code == 1
    baseline, failed = json.loads(as_json.stdout)["result"]["comparison"]["scenarios"]
    assert (baseline["success"], failed["success"]) == (True, False) and "non-finite" in failed["message"]
    assert failed["rationale"] == "" and "reason" not in failed and "rationale" not in baseline


def test_simulate_euler_without_scipy_dependency(bathtub):
    r = _ok(["simulate", "--final-time", "1", "--dt", "1", "--method", "euler", "--no-record"])
    assert "forward-euler" in r.stdout


def test_simulate_incomplete_model_fails(diagram):
    r = runner.invoke(app, ["sd", "simulate", "--no-record"])
    assert r.exit_code != 0
    assert "not ready to simulate" in r.stdout
