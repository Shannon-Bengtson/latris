"""A grid's registration and a grid step's record round-trip through their files (#370)."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from latris.repo.yaml_io import dump_jsonl_append, dump_model, iter_jsonl, load_model
from latris.schema import (
    Dataset,
    DatasetLibrary,
    GridCoordinate,
    GridInfo,
    GridSummary,
    GridVariable,
    GridVariableSummary,
    HumanActor,
    StepRun,
    new_id,
)
from latris.schema.fingerprint import fingerprint_of


def _info() -> GridInfo:
    return GridInfo(
        dimensions={"time": 3, "lat": 2},
        variables=[GridVariable(name="tas", dimensions=["time", "lat"], type="float32", units="K",
                                standard_name="air_temperature")],
        coordinates=[GridCoordinate(name="time", dimensions=["time"], type="float64", units="days since 2000-01-01",
                                    axis="time", calendar="360_day", minimum=0.0, maximum=60.0),
                     GridCoordinate(name="lat", dimensions=["lat"], type="float64", units="degrees_north",
                                    axis="latitude", minimum=-10.0, maximum=10.0)],
        calendar="360_day", coordinate_system=None, extent=None, conventions="CF-1.8",
        not_found=["no longitude"], fingerprint=fingerprint_of(b"grid"), rules="latris-grid/1",
    )


def test_a_grid_dataset_round_trips(tmp_path: Path) -> None:
    dataset = Dataset(id=new_id("dataset"), name="tas", description="", kind="grid", format="zarr",
                      source_type="file", location="tas.zarr", fingerprint=fingerprint_of(b"manifest"), size=10,
                      grid=_info(), files=7)
    library = DatasetLibrary(entries=[dataset])
    dump_model(library, tmp_path / "datasets.yaml")
    assert load_model(DatasetLibrary, tmp_path / "datasets.yaml") == library
    # A table's registration, written before grids existed, still reads: the new fields are optional.
    table = Dataset(id=new_id("dataset"), name="rain", description="", source_type="file", location="rain.csv",
                    fingerprint=fingerprint_of(b"csv"), size=3)
    assert (table.kind, table.format, table.grid, table.files) == ("table", "csv", None, None)


def test_a_grid_run_and_a_lazy_one_round_trip(tmp_path: Path) -> None:
    summary = GridSummary(dimensions={"time": 3, "lat": 2}, coordinates=["lat", "time"], variables=[
        GridVariableSummary(name="tas", dimensions=["time", "lat"], type="float32", units="K", cells=6, missing=1,
                            minimum=270.0, maximum=280.5, mean=275.25, std=3.5, area_weighted=True)])
    common = dict(step_id=new_id("step"), step="warm", recipe_id=new_id("recipe"), recipe="heat", recipe_commit="",
                  succeeded=True, author=HumanActor(name="Ana", email="ana@example.org"), duration_seconds=0.1,
                  output_type="grid")
    stored = StepRun(id=new_id("data-run"), output=fingerprint_of(b"grid"), stored_as=fingerprint_of(b"tree"),
                     grid=summary, **common)
    lazy = StepRun(id=new_id("data-run"), lazy=True, fingerprint=fingerprint_of(b"run"),
                   grid=GridSummary(dimensions={"time": 3}, variables=[
                       GridVariableSummary(name="tas", dimensions=["time"], type="float32")], computed=False),
                   **common)
    for run in (stored, lazy):
        dump_jsonl_append(run, tmp_path / "runs.jsonl")
    assert list(iter_jsonl(StepRun, tmp_path / "runs.jsonl")) == [stored, lazy]
    assert (lazy.output, lazy.stored_as, lazy.grid.variables[0].mean) == (None, None, None)  # type: ignore[union-attr]


def test_what_is_not_one_is_refused() -> None:
    with pytest.raises(ValidationError):
        GridCoordinate(name="x", type="float64", axis="sideways")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        GridInfo(fingerprint="not-a-fingerprint", rules="latris-grid/1")
    with pytest.raises(ValidationError):
        Dataset(id=new_id("dataset"), name="s", description="", kind="shapes", source_type="file",  # type: ignore[arg-type]
                location="s", fingerprint=fingerprint_of(b"s"), size=1)
