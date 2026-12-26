"""A view of a step that made a grid (#370; docs/engineering/DATA.md → "Seeing each step")."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from latris.operations import datasets, grid_view, recipes
from latris.operations.errors import NotFoundError
from latris.repo.layout import ProjectPaths

STEPS = '''
def spike(field, *, at_time, at_lat, at_lon, by):
    """Raise one cell by ``by``; everything else is as it was."""
    out = field.load().copy(deep=True)
    out["tas"].loc[dict(time=at_time, lat=at_lat, lon=at_lon)] += by
    return out


def same(field):
    return field


def north_first(field):
    return field.sortby("lat", ascending=False)


def monthly(field):
    return field.isel(time=slice(0, 2))


def blend(field, other):
    return (field + other) / 2


def as_table(field):
    return field["tas"].mean(["lat", "lon"]).to_dataframe().reset_index()


def beside_table(field, means):
    return field.load() + 0.0 * len(means)


def three(field, other, third):
    return (field + other + third) / 3
'''


def field() -> xr.Dataset:
    """Six days on a 4 × 8 latitude–longitude grid: the value says where and when it is."""
    time, lat, lon = np.meshgrid(np.arange(6.0), np.arange(4.0), np.arange(8.0), indexing="ij")
    return xr.Dataset(
        {"tas": (("time", "lat", "lon"), 100 * time + 10 * lat + lon, {"units": "K"})},
        coords={"time": pd.date_range("2001-01-01", periods=6),
                "lat": ("lat", [-45.0, -15.0, 15.0, 45.0], {"units": "degrees_north"}),
                "lon": ("lon", np.arange(0.0, 360.0, 45.0), {"units": "degrees_east"})},
        attrs={"Conventions": "CF-1.8"},
    )


def _base(base: Path) -> Path:
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How warm is it?")
    field().to_netcdf(base / "tas.nc", engine="h5netcdf")
    datasets.add_dataset(base / "tas.nc", name="tas", root=root)
    (base / "means.csv").write_text("site,value\na,1\nb,2\n", encoding="utf-8")
    datasets.add_dataset(base / "means.csv", name="means", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "grid.py").write_text(STEPS, encoding="utf-8")
    recipes.create_recipe("heat", datasets={"tas": "tas", "means": "means"},
                          outputs=["spiked", "turned", "short", "blended", "table", "weighed", "listed", "twice",
                                   "thrice"],
                          root=root, steps=[
        {"name": "spiked", "run": "steps/grid.py:spike", "inputs": {"field": "tas"},
         "params": {"at_time": "2001-01-04", "at_lat": 15.0, "at_lon": 225.0, "by": 50.0}},
        {"name": "passed", "run": "steps/grid.py:same", "inputs": {"field": "tas"}},
        {"name": "turned", "run": "steps/grid.py:north_first", "inputs": {"field": "passed"}},
        {"name": "short", "run": "steps/grid.py:monthly", "inputs": {"field": "spiked"}},
        {"name": "blended", "run": "steps/grid.py:blend", "inputs": {"field": "tas", "other": "spiked"}},
        {"name": "table", "run": "steps/grid.py:as_table", "inputs": {"field": "tas"}},
        {"name": "weighed", "run": "steps/grid.py:beside_table", "inputs": {"field": "tas", "means": "table"}},
        {"name": "listed", "run": "steps/grid.py:beside_table", "inputs": {"field": "tas", "means": "means"}},
        {"name": "twice", "run": "steps/grid.py:blend", "inputs": {"field": "tas", "other": "tas"}},
        {"name": "thrice", "run": "steps/grid.py:three", "inputs": {"field": "tas", "other": "spiked", "third": "spiked"}},
    ])
    outcome, _ = recipes.run("heat", root=root)
    assert outcome.succeeded, [r.error for r in outcome.runs]
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def test_the_change_is_over_every_cell_and_the_view_opens_where_it_is_largest(root: Path) -> None:
    view = grid_view.view_grid("heat", "spiked", root=root)
    assert (view.comparison, view.variable) == ("change", "tas")
    change = view.change
    assert change is not None and change.against == "field"
    assert (change.level, change.cells_compared, change.cells_changed, change.beyond_tolerance) == ("different", 192, 1, 1)
    assert [c.model_dump() for c in change.largest] == [
        {"variable": "tas", "where": {"time": "2001-01-04", "lat": 15.0, "lon": 225.0}, "before": 325.0,
         "after": 375.0, "difference": 50.0}]
    # Statistics of the output are the run's own, over every cell; of the input, worked out the same way.
    out = view.output.variables[0]
    assert (out.cells, out.missing, out.minimum, out.maximum, out.area_weighted) == (192, 0, 0.0, 537.0, True)
    before = view.inputs[0].grid
    assert before is not None and before.variables[0].maximum == 537.0
    assert before.variables[0].mean is not None and out.mean is not None and out.mean > before.variables[0].mean
    assert view.inputs[0].kind == "dataset" and view.inputs[0].unavailable is None
    # Nothing was chosen, so the slice is of the day of the largest change and the series at its cell.
    assert view.slice is not None and view.slice.at == {"time": "2001-01-04"}
    assert (view.slice.rows, view.slice.columns, view.slice.coarsened, view.slice.how) == ("lat", "lon", False, "every cell")
    assert view.slice.row_values == [-45.0, -15.0, 15.0, 45.0] and view.slice.column_values[5] == 225.0
    assert view.slice.values[2][5] == 375.0 and view.slice.values[0][0] == 300.0
    assert view.series is not None and view.series.cell == {"lat": 15.0, "lon": 225.0} and view.series.along == "time"
    assert view.series.values == [25.0, 125.0, 225.0, 375.0, 425.0, 525.0] and not view.series.thinned
    assert view.series.points[0] == "2001-01-01"
    assert "change.largest" in view.whole_grid and view.sampled == ["slice", "series"]


def test_a_place_is_chosen_by_the_nearest_coordinate_value(root: Path) -> None:
    view = grid_view.view_grid("heat", "spiked", at={"time": "2001-01-02T10:00", "lat": "-20", "lon": "100"}, root=root)
    assert view.slice is not None and view.slice.at == {"time": "2001-01-02"}
    assert view.slice.values[1][2] == 100 + 10 + 2
    assert view.series is not None and view.series.cell == {"lat": -15.0, "lon": 90.0}
    assert view.series.values == [12.0, 112.0, 212.0, 312.0, 412.0, 512.0]
    with pytest.raises(ValueError, match="no dimension 'height'"):
        grid_view.view_grid("heat", "spiked", at={"height": "2"}, root=root)
    with pytest.raises(ValueError, match="'soon' isn't a value along time"):
        grid_view.view_grid("heat", "spiked", at={"time": "soon"}, root=root)
    with pytest.raises(ValueError, match="no variable 'pr'"):
        grid_view.view_grid("heat", "spiked", variable="pr", root=root)
    with pytest.raises(ValueError, match="isn't written name=value"):
        grid_view.parse_at(["time"])
    assert grid_view.parse_at(["time=2001-01-02", " lat = -20 "]) == {"time": "2001-01-02", "lat": "-20"}


def test_a_slice_larger_than_asked_is_coarsened_and_says_so(root: Path) -> None:
    view = grid_view.view_grid("heat", "spiked", cells=4, at={"time": "2001-01-01"}, root=root)
    cut = view.slice
    assert cut is not None and cut.coarsened and "mean of up to 1 × 2 cells (lat × lon)" in cut.how
    assert cut.column_values == [0.0, 90.0, 180.0, 270.0] and len(cut.values) == 4
    day = field()["tas"].isel(time=0).values
    assert cut.values == day.reshape(4, 4, 2).mean(axis=2).tolist()
    # Coarsening changes no count and no statistic.
    assert view.change is not None and view.change.cells_changed == 1 and view.output.variables[0].maximum == 537.0
    with pytest.raises(ValueError, match="cells is 0"):
        grid_view.view_grid("heat", "spiked", cells=0, root=root)


def test_a_coordinate_in_another_order_is_equivalent_and_an_unkept_lazy_input_is_said(root: Path) -> None:
    view = grid_view.view_grid("heat", "turned", root=root)
    # What it read was a lazy grid nobody kept: there is nothing stored to set the output against.
    assert view.comparison == "output_only" and view.change is None
    assert "lazy grid that was never computed" in (view.inputs[0].unavailable or "")
    assert view.slice is not None and view.slice.row_values == [45.0, 15.0, -15.0, -45.0]
    with pytest.raises(ValueError, match="lazy grid that was never computed.*--keep"):
        grid_view.view_grid("heat", "passed", root=root)


def test_grids_that_do_not_share_their_coordinates_are_not_called_a_change(root: Path) -> None:
    view = grid_view.view_grid("heat", "short", root=root)
    assert view.comparison == "side_by_side" and view.change is None
    assert "dimension time has 6 values in the first and 2 in the second" in view.explanation
    assert view.inputs[0].kind == "step" and view.inputs[0].grid is not None
    two = grid_view.view_grid("heat", "blended", root=root)
    assert two.comparison == "side_by_side" and "reads 2 grids" in two.explanation and len(two.inputs) == 2


def _register_tas_again(root: Path, folder: Path) -> None:
    changed = field()
    changed["tas"][0, 0, 0] += 1.0
    changed.to_netcdf(folder / "tas.nc", engine="h5netcdf")
    datasets.add_dataset(folder / "tas.nc", name="tas", root=root)


def test_two_grids_stay_side_by_side_when_one_can_no_longer_be_shown(root: Path, tmp_path: Path) -> None:
    _register_tas_again(root, tmp_path)
    view = grid_view.view_grid("heat", "blended", root=root)
    # It read tas and spiked: a change against spiked alone would be against one of two, as if it read one.
    assert view.comparison == "side_by_side" and view.change is None
    assert "The step read 2 inputs that are or may be grids" in view.explanation and "Shown: other." in view.explanation
    assert "dataset 'tas' has changed since this run" in view.explanation
    shown = {i.argument: i for i in view.inputs}
    assert shown["field"].grid is None and shown["other"].grid is not None
    # Three grids, one of them not shown: the count is of all three.
    three_read = grid_view.view_grid("heat", "thrice", root=root)
    assert three_read.comparison == "side_by_side" and three_read.change is None
    assert "The step read 3 inputs that are or may be grids" in three_read.explanation
    assert "Shown: other, third." in three_read.explanation


def test_two_grids_neither_of_which_can_be_shown_are_still_not_one(root: Path, tmp_path: Path) -> None:
    _register_tas_again(root, tmp_path)
    view = grid_view.view_grid("heat", "twice", root=root)
    assert view.comparison == "side_by_side" and view.change is None
    assert "The step read 2 inputs that are or may be grids" in view.explanation and "Shown: none." in view.explanation
    assert all(i.grid is None for i in view.inputs)


def test_a_table_beside_a_grid_does_not_stand_in_the_way_of_the_change(root: Path) -> None:
    view = grid_view.view_grid("heat", "weighed", root=root)
    assert view.comparison == "change" and view.change is not None and view.change.against == "field"
    assert view.change.level == "identical"
    assert "Not shown: means: step 'table' made a table" in view.explanation
    beside_dataset = grid_view.view_grid("heat", "listed", root=root)
    assert beside_dataset.comparison == "change" and beside_dataset.change is not None
    assert "Not shown: means: dataset 'means' is a table." in beside_dataset.explanation


def test_a_dataset_registered_again_since_the_run_may_have_been_a_grid(root: Path, tmp_path: Path) -> None:
    # What the run read under that name can't be known now, so it isn't taken to be a table.
    (tmp_path / "means.csv").write_text("site,value\na,1\nb,3\n", encoding="utf-8")
    datasets.add_dataset(tmp_path / "means.csv", name="means", root=root)
    view = grid_view.view_grid("heat", "listed", root=root)
    assert view.comparison == "side_by_side" and view.change is None
    assert "dataset 'means' is a table (registered again since this run)" in view.explanation


def test_a_table_step_and_a_step_that_is_not_there_are_said(root: Path) -> None:
    with pytest.raises(ValueError, match="makes a table, not a grid: latris data view heat table"):
        grid_view.view_grid("heat", "table", root=root)
    with pytest.raises(NotFoundError):
        grid_view.view_grid("heat", "nothing", root=root)
    # And the other way round: a table's view and a chart of a grid step say where to look.
    from latris.operations import charts, step_view

    with pytest.raises(ValueError, match="makes a grid, not a table: latris data grid heat spiked"):
        step_view.view_step("heat", "spiked", root=root)
    with pytest.raises(ValueError, match="makes a grid, not a table"):
        charts.chart_step("heat", "spiked", ["tas"], root=root)
    shown = step_view.view_step("heat", "table", root=root)
    assert shown.comparison == "output_only" and "is a grid" in (shown.inputs[0].unavailable or "")
