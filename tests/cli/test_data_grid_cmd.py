"""``latris data add`` for a grid, ``data run`` on one and ``data grid`` (#370), as a person reads them."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr
from typer.testing import CliRunner

from latris.cli import data_cmd
from latris.cli.app import app

runner = CliRunner()

STEPS = '''
def warmer(field, *, by=1.0):
    out = field.copy()
    out["tas"] = field["tas"] + by
    return out


def spiked(field):
    out = field.load().copy(deep=True)
    out["tas"][1, 0, 2] += 40.0
    return out
'''


@pytest.fixture
def project(empty_project_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(empty_project_root)
    # Wide enough that no line or table cell wraps. Set on the console itself: it is made when the CLI is
    # imported, and COLUMNS set here would come too late to change it.
    monkeypatch.setattr(data_cmd.console, "width", 200)
    grid = xr.Dataset(
        {"tas": (("time", "lat", "lon"), 280.0 + np.arange(18.0).reshape(3, 2, 3))},
        coords={"time": pd.date_range("2001-01-01", periods=3),
                "lat": ("lat", [-20.0, 20.0], {"units": "degrees_north"}),
                "lon": ("lon", [0.0, 120.0, 240.0], {"units": "degrees_east"})})
    grid.to_netcdf(tmp_path / "tas.nc", engine="h5netcdf")
    steps = empty_project_root / "data" / "steps"
    steps.mkdir(parents=True)
    (steps / "grid.py").write_text(STEPS, encoding="utf-8")
    return empty_project_root


def _ok(*args: str) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, result.output
    return result.output


def test_a_grid_is_registered_run_and_looked_at_from_the_command_line(project: Path, tmp_path: Path) -> None:
    added = _ok("data", "add", str(tmp_path / "tas.nc"), "--name", "tas")
    assert "added dataset tas: a grid of tas over time 3, lat 2, lon 3" in added
    assert "not found: variable tas has no units" in added and "no Conventions attribute" in added
    shown = _ok("data", "show", "tas")
    assert "coordinate system: latitude_longitude" in shown and "extent (west, south, east, north): 0, -20, 240, 20" in shown
    assert "latitude" in shown and "degrees_north" in shown and "not found" in shown
    listed = json.loads(_ok("--json", "data", "list"))["result"]
    assert [(d["name"], d["kind"], d["format"], d["grid"]["dimensions"]) for d in listed] == [
        ("tas", "grid", "netcdf", {"time": 3, "lat": 2, "lon": 3})]
    assert "grid" in _ok("data", "list")

    _ok("data", "recipe", "new", "heat")
    _ok("data", "recipe", "add-dataset", "heat", "tas")
    kept = json.loads(_ok("--json", "data", "step", "add", "heat", "warm", "--run", "steps/grid.py:warmer",
                          "--input", "field=tas", "--keep"))["result"]
    assert kept["keep"] is True
    _ok("data", "step", "add", "heat", "passed", "--run", "steps/grid.py:warmer", "--input", "field=warm")
    _ok("data", "step", "add", "heat", "spike", "--run", "steps/grid.py:spiked", "--input", "field=passed")
    _ok("data", "recipe", "output", "heat", "spike")
    ran = _ok("data", "run", "heat")
    assert "ran warm: a grid of tas over time 3, lat 2, lon 3 · sha256:" in ran
    assert "ran passed: a grid of tas over time 3, lat 2, lon 3 · lazy: not computed" in ran and "mark the step keep" in ran
    assert "reused warm" in _ok("data", "run", "heat") and "reused passed" in _ok("data", "run", "heat")

    view = _ok("data", "grid", "heat", "warm")
    assert "What changed (every cell): different · 18 of 18 cells changed" in view
    assert "Largest changes" in view and "mean and std of tas weighted by cell area" in view and "Slice of tas at time=2001-01-0" in view
    assert "Series of tas along time" in view
    answer = json.loads(_ok("--json", "data", "grid", "heat", "warm", "--at", "time=2001-01-03", "--at", "lon=100"))["result"]
    assert answer["slice"]["at"] == {"time": "2001-01-03"} and answer["series"]["cell"]["lon"] == 120.0
    assert answer["change"]["largest"][0]["difference"] == 1.0

    for args, said in ((("data", "grid", "heat", "passed"), "lazy grid that was never computed"),
                       (("data", "grid", "heat", "warm", "--at", "time"), "isn't written name=value"),
                       (("data", "preview", "tas"), None)):
        result = runner.invoke(app, list(args))
        assert result.exit_code != 0
        assert said is None or said in " ".join(result.output.split())
    _ok("data", "step", "set", "heat", "passed", "--keep")
    assert "ran passed: a grid of tas" in _ok("data", "run", "heat")
    assert "Output" in _ok("data", "grid", "heat", "passed")
