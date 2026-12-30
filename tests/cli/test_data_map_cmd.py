"""`latris data map-dataset` and `map-dataset-series` as a person reads them (docs/engineering/DATA.md → "Map
previews"). What a preview holds is tested in ``tests/operations/test_map_preview.py``, whose project this uses."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli import data_cmd
from latris.cli.app import app
from latris.operations import datasets
from tests.operations.test_map_preview import _base


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def test_a_datasets_map_reads_to_a_person_as_a_steps_does(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(root)
    monkeypatch.setattr(data_cmd.console, "width", 200)  # wide enough that no line wraps
    runner = CliRunner()
    shown = runner.invoke(app, ["data", "map-dataset", "tas", "--at", "time=2001-01-02"])
    assert shown.exit_code == 0, shown.output
    assert "Map preview of dataset tas (grid)" in shown.output and datasets.get_dataset("tas", root).fingerprint in shown.output
    assert "4 × 8 values of 4 × 8 cells" in shown.output and "2001-01-02 shown, of 3" in shown.output
    series = runner.invoke(app, ["data", "map-dataset-series", "tas", "--latitude", "14", "--longitude", "-136"])
    assert series.exit_code == 0, series.output
    assert "Series of tas along time at the cell at 15 latitude, -135 longitude — dataset tas" in series.output
    refused = runner.invoke(app, ["data", "map-dataset-series", "areas", "--latitude", "0", "--longitude", "0"])
    assert refused.exit_code != 0 and "not a grid" in refused.output
