"""Grids as a kind of dataset and of step output (#370; docs/engineering/DATA.md → "Datasets", "The identity of
data", "Running a recipe"): registering a NetCDF file or a Zarr folder, running steps on one, lazy outputs."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from latris.operations import _grid_identity, _grids, data_access, datasets, recipe_edit, recipes
from latris.repo import store
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import iter_jsonl
from latris.schema import StepRun

STEPS = '''
"""Steps for the temperature grid. Plain functions: nothing here knows about Latris."""
import xarray as xr


def warmer(field, *, by=1.0):
    """Every temperature raised by ``by``. Stays lazy: nothing is computed here."""
    out = field.copy()
    out["tas"] = field["tas"] + by
    out["tas"].attrs = dict(field["tas"].attrs)
    return out


def in_memory(field):
    """The same grid, held in memory."""
    return field.load()


def zonal(field):
    """The mean over longitude, as a table of time and latitude."""
    return field["tas"].mean("lon").to_dataframe().reset_index()


def unnamed(field):
    return xr.DataArray(field["tas"].values)


def objects(field):
    out = field.load()
    out["odd"] = ("lat", [object(), object(), object()])
    return out


def peeks(field):
    """Computes a value while it runs: reads the grid's own files, which a step may."""
    float(field["tas"].max())
    return field


def positive(grid):
    return [] if float(grid["tas"].min()) > 0 else ["a temperature isn't above zero"]


def scans(field: "pyarrow.dataset.Dataset"):
    return field.to_table().to_pandas()
'''


def field(times: int = 4) -> xr.Dataset:
    """A small temperature field on a latitude–longitude grid, following CF."""
    values = 270.0 + np.arange(times * 3 * 4, dtype="float32").reshape(times, 3, 4)
    return xr.Dataset(
        {"tas": (("time", "lat", "lon"), values, {"units": "K", "standard_name": "air_temperature"})},
        coords={
            "time": pd.date_range("2001-01-01", periods=times),
            "lat": ("lat", [-30.0, 0.0, 60.0], {"units": "degrees_north", "standard_name": "latitude"}),
            "lon": ("lon", [0.0, 90.0, 180.0, 270.0], {"units": "degrees_east", "standard_name": "longitude"}),
        },
        attrs={"Conventions": "CF-1.8"},
    )


def _base(base: Path) -> Path:
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How warm is it?")
    field().to_netcdf(base / "tas.nc", engine="h5netcdf")
    datasets.add_dataset(base / "tas.nc", name="tas", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "grid.py").write_text(STEPS, encoding="utf-8")
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def _runs(root: Path) -> list[StepRun]:
    return list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl))


def _recipe(root: Path, steps: list[dict], outputs: list[str], name: str = "warm") -> None:
    recipes.create_recipe(name, datasets={"tas": "tas"}, outputs=outputs, root=root, steps=steps)


# ── Registering ────────────────────────────────────────────────────────────────────────────────────────


def test_a_netcdf_file_is_registered_as_a_grid_with_what_it_says(root: Path) -> None:
    dataset = datasets.get_dataset("tas", root=root)
    assert (dataset.kind, dataset.format, dataset.rows, dataset.columns) == ("grid", "netcdf", None, [])
    info = dataset.grid
    assert info is not None
    assert info.dimensions == {"time": 4, "lat": 3, "lon": 4}
    assert [(v.name, v.dimensions, v.type, v.units, v.standard_name) for v in info.variables] == [
        ("tas", ["time", "lat", "lon"], "float32", "K", "air_temperature")]
    by_name = {c.name: c for c in info.coordinates}
    assert {n: c.axis for n, c in by_name.items()} == {"time": "time", "lat": "latitude", "lon": "longitude"}
    assert by_name["lat"].units == "degrees_north" and (by_name["lat"].minimum, by_name["lat"].maximum) == (-30.0, 60.0)
    assert (by_name["time"].minimum, by_name["time"].maximum) == ("2001-01-01", "2001-01-04")
    assert info.calendar == "proleptic_gregorian"
    assert info.coordinate_system == "latitude_longitude"
    assert info.extent == [0.0, -30.0, 270.0, 60.0]  # west, south, east, north
    assert info.conventions == "CF-1.8" and info.not_found == []
    assert info.fingerprint == _grid_identity.grid_fingerprint(field())
    # The bytes are one object in the store, and nothing of them is in git.
    assert store.has(root, dataset.fingerprint) and dataset.size == store.size(root, dataset.fingerprint)


def test_what_a_file_does_not_say_is_listed_not_guessed(root: Path, tmp_path: Path) -> None:
    bare = xr.Dataset({"depth": (("y", "x"), np.ones((2, 3)))})
    bare.to_netcdf(tmp_path / "bare.nc", engine="h5netcdf")
    dataset, _ = datasets.add_dataset(tmp_path / "bare.nc", root=root)
    info = dataset.grid
    assert info is not None and info.coordinate_system is None and info.extent is None and info.calendar is None
    said = " | ".join(info.not_found)
    for expected in ("variable depth has no units", "dimension x has no coordinate", "dimension y has no coordinate",
                     "no latitude and longitude coordinates were recognised", "no time coordinate was recognised",
                     "no Conventions attribute"):
        assert expected in said


def test_a_calendar_that_is_not_the_standard_one_is_named_and_its_times_stay_numbers(root: Path, tmp_path: Path) -> None:
    grid = xr.Dataset(
        {"tas": (("time", "lat"), np.ones((3, 2)), {"units": "K"})},
        coords={"time": ("time", [0.0, 30.0, 60.0], {"units": "days since 2000-01-01", "calendar": "360_day"}),
                "lat": ("lat", [10.0, 20.0], {"units": "degrees_north"})},
    )
    grid.to_netcdf(tmp_path / "model.nc", engine="h5netcdf")
    dataset, _ = datasets.add_dataset(tmp_path / "model.nc", root=root)
    info = dataset.grid
    assert info is not None and info.calendar == "360_day"
    time = next(c for c in info.coordinates if c.name == "time")
    assert (time.axis, time.calendar, time.type, time.units) == ("time", "360_day", "float64", "days since 2000-01-01")
    assert (time.minimum, time.maximum) == (0.0, 60.0)
    assert any("360_day calendar, which isn't decoded" in line for line in info.not_found)
    # A step is handed the numbers, with the units and the calendar beside them.
    with _grids.from_store(root, dataset.fingerprint, fmt="netcdf") as (handed, _):
        assert handed["time"].values.tolist() == [0.0, 30.0, 60.0]
        assert handed["time"].attrs == {"units": "days since 2000-01-01", "calendar": "360_day"}
        assert _grid_identity.grid_fingerprint(handed) == info.fingerprint


def test_a_zarr_folder_is_stored_as_a_tree_with_a_manifest(root: Path, tmp_path: Path) -> None:
    folder = tmp_path / "tas.zarr"
    field().chunk({"time": 2}).to_zarr(folder, zarr_format=3, consolidated=False)
    on_disk = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    dataset, sha = datasets.add_dataset(folder, name="tas-zarr", root=root)
    assert (dataset.kind, dataset.format, dataset.files) == ("grid", "zarr", len(on_disk)) and sha
    files = store.tree_files(root, dataset.fingerprint)
    assert [f.path for f in files] == on_disk
    assert all(store.path(root, f.fingerprint).read_bytes() == (folder / f.path).read_bytes() for f in files)
    assert dataset.size == sum((folder / name).stat().st_size for name in on_disk)
    # The same grid as the NetCDF file's: one fingerprint, whatever holds it and however it is chunked.
    assert dataset.grid is not None
    assert dataset.grid.fingerprint == datasets.get_dataset("tas", root=root).grid.fingerprint  # type: ignore[union-attr]
    # Registering the same folder again changes nothing.
    assert datasets.add_dataset(folder, name="tas-zarr", root=root)[1] is None


def test_a_folder_that_is_not_zarr_and_a_file_that_is_not_netcdf_are_refused(root: Path, tmp_path: Path) -> None:
    (tmp_path / "things").mkdir()
    (tmp_path / "things" / "a.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="isn't a Zarr folder"):
        datasets.add_dataset(tmp_path / "things", root=root)
    (tmp_path / "not.nc").write_bytes(b"station,rain\na,1\n")
    before = store.status(root).objects
    with pytest.raises(ValueError, match="not.nc: it isn't a NetCDF file"):
        datasets.add_dataset(tmp_path / "not.nc", root=root)
    assert store.status(root).objects == before  # nothing was stored


def test_an_analysis_is_told_a_grid_is_not_a_table(root: Path) -> None:
    with pytest.raises(ValueError, match="dataset 'tas' is a grid.*a step that turns it into a table"):
        data_access.load("tas", root)


def test_without_the_grid_libraries_registering_says_what_to_install(root: Path, tmp_path: Path,
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    field().to_netcdf(tmp_path / "again.nc", engine="h5netcdf")
    monkeypatch.setattr(_grids.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(ValueError, match=r"aren't installed: pip install 'latris\[grid\]'"):
        datasets.add_dataset(tmp_path / "again.nc", root=root)


def test_h5netcdf_without_its_backend_says_what_to_install(root: Path, tmp_path: Path,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """Review of #370, finding 6: h5netcdf installed without h5py raised an import error, not the words."""
    field().to_netcdf(tmp_path / "again.nc", engine="h5netcdf")
    found = _grids.importlib.util.find_spec
    monkeypatch.setattr(_grids.importlib.util, "find_spec", lambda name: None if name == "h5py" else found(name))
    with pytest.raises(ValueError, match=r"needs h5py, which aren't installed: pip install 'latris\[grid\]'"):
        datasets.add_dataset(tmp_path / "again.nc", root=root)


# ── Running ────────────────────────────────────────────────────────────────────────────────────────────


def test_a_step_is_handed_a_grid_and_its_output_is_stored_as_zarr(root: Path) -> None:
    _recipe(root, [{"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}, "params": {"by": 2.0}}],
            ["warm"])
    outcome, sha = recipes.run("warm", root=root)
    assert outcome.succeeded and sha
    run = outcome.runs[0]
    expected = field()
    expected["tas"] = expected["tas"] + 2.0
    expected["tas"].attrs = {"units": "K", "standard_name": "air_temperature"}
    assert (run.output_type, run.lazy, run.rows, run.columns) == ("grid", False, None, [])
    assert run.output == _grid_identity.grid_fingerprint(expected) == outcome.outputs["warm"]
    assert run.inputs == {"field": datasets.get_dataset("tas", root=root).grid.fingerprint}  # type: ignore[union-attr]
    # Stored as a Zarr folder: a tree whose files are objects.
    assert run.stored_as is not None
    names = [f.path for f in store.tree_files(root, run.stored_as)]
    assert "zarr.json" in names and "tas/zarr.json" in names
    with _grids.from_store(root, run.stored_as) as (back, _):
        assert _grid_identity.grid_fingerprint(back) == run.output
        np.testing.assert_array_equal(back["tas"].values, expected["tas"].values)
    # Its statistics are over every cell, the mean and spread weighted by cell area.
    summary = run.grid
    assert summary is not None and summary.computed and summary.dimensions == {"time": 4, "lat": 3, "lon": 4}
    tas = summary.variables[0]
    values = expected["tas"].values.astype("float64")
    weights = np.broadcast_to(_cell_areas([-30.0, 0.0, 60.0])[None, :, None], values.shape)
    mean = float((values * weights).sum() / weights.sum())
    assert (tas.cells, tas.missing, tas.minimum, tas.maximum, tas.area_weighted) == (48, 0, 272.0, 319.0, True)
    assert tas.mean == pytest.approx(mean, rel=1e-12)
    assert tas.std == pytest.approx(float(np.sqrt((weights * (values - mean) ** 2).sum() / weights.sum())), rel=1e-9)
    assert tas.mean != pytest.approx(float(values.mean()), rel=1e-6)  # not the plain mean
    # Nothing of it is in git, and the step was stopped at nothing: its own files are its to read.
    assert run.observed is not None and run.observed.seen == []


SNEAKY = '''
"""A step whose returned grid, still lazy, reads a file it wasn't handed once it is computed."""


def sneaky(field, *, secret=""):
    def read(block):
        with open(secret, encoding="utf-8") as fh:
            fh.read()
        return block

    return field.map_blocks(read, template=field)
'''


def test_a_lazy_grid_computed_after_the_step_returns_is_held_to_the_same_rule(root: Path, tmp_path: Path) -> None:
    """Review of #370, finding 1: a lazy grid an output's step returned was computed after the watch on the
    step had ended, so what its computation read was neither stopped nor recorded."""
    secret = tmp_path / "secret.txt"
    secret.write_text("not an input", encoding="utf-8")
    (ProjectPaths(root).data_steps_dir / "sneaky.py").write_text(SNEAKY, encoding="utf-8")
    _recipe(root, [{"name": "sneak", "run": "steps/sneaky.py:sneaky", "inputs": {"field": "tas"},
                    "params": {"secret": str(secret)}}], ["sneak"])
    run = recipes.run("warm", root=root)[0].runs[-1]
    assert run.step == "sneak" and not run.succeeded and run.stored_as is None
    assert run.error is not None and "secret.txt" in run.error and "pass it in as an input" in run.error


def _cell_areas(latitudes: list[float]) -> np.ndarray:
    """Each latitude band's share of a sphere, worked out here: edges midway between centres, the outer
    ones as far beyond as the inner are near, and the area between two latitudes as the difference of their
    sines."""
    lat = np.array(latitudes)
    edges = [lat[0] - (lat[1] - lat[0]) / 2, *((lat[:-1] + lat[1:]) / 2), lat[-1] + (lat[-1] - lat[-2]) / 2]
    edges = np.clip(edges, -90, 90)
    return np.abs(np.diff(np.sin(np.radians(edges))))


def test_on_unevenly_spaced_longitudes_each_cell_weighs_its_own_width_too() -> None:
    """Review of #370, finding 2: the weights read the latitudes only, so on longitudes not evenly spaced
    the mean wasn't weighted by cell area. A cell's area is its latitude band times its width in longitude,
    worked out here: widths from the midpoints, the outer ones as far beyond as the inner are near."""
    grid = field()
    uneven = grid.assign_coords(lon=("lon", [0.0, 10.0, 30.0, 100.0], grid["lon"].attrs))
    values = uneven["tas"].values.astype("float64")
    widths = np.array([10.0, 15.0, 45.0, 70.0])  # edges -5, 5, 20, 65, 135
    weights = np.broadcast_to(_cell_areas([-30.0, 0.0, 60.0])[None, :, None] * widths[None, None, :],
                              values.shape)
    mean = float((values * weights).sum() / weights.sum())
    tas = _grids.summarise(uneven, cells=7).variables[0]  # slabs smaller than the grid
    assert tas.area_weighted and tas.mean == pytest.approx(mean, rel=1e-12)
    assert tas.std == pytest.approx(float(np.sqrt((weights * (values - mean) ** 2).sum() / weights.sum())), rel=1e-9)
    # Evenly spaced, the widths change nothing; across 180° they are read round the circle.
    assert _grids.summarise(grid).variables[0].mean == pytest.approx(
        float((values * np.broadcast_to(_cell_areas([-30.0, 0.0, 60.0])[None, :, None], values.shape)).sum()
              / np.broadcast_to(_cell_areas([-30.0, 0.0, 60.0])[None, :, None], values.shape).sum()), rel=1e-12)
    np.testing.assert_allclose(_grids.longitude_widths(np.array([170.0, 180.0, -170.0])), [10.0, 10.0, 10.0])


EMPTY = '''
"""A step that returns the grid it was handed with no cells along one dimension."""


def empty(field, *, along="lon"):
    return field.isel({along: slice(0, 0)}).load()
'''


@pytest.mark.parametrize("along", ["lon", "lat"])
def test_a_grid_with_no_cells_along_latitude_or_longitude_has_zero_cells(root: Path, along: str) -> None:
    """#478: a latitude–longitude grid with an empty longitude failed its statistics (the widths' first
    value was read from an empty array), where it should say it has no cells."""
    tas = _grids.summarise(field().isel({along: slice(0, 0)})).variables[0]
    assert (tas.cells, tas.missing, tas.mean, tas.std, tas.minimum, tas.maximum) == (0, 0, None, None, None, None)
    # Unevenly spaced longitudes ask for the widths too; an empty latitude leaves them to be read.
    uneven = field().assign_coords(lon=("lon", [0.0, 10.0, 30.0, 100.0], field()["lon"].attrs))
    assert _grids.summarise(uneven.isel({along: slice(0, 0)})).variables[0].cells == 0
    (ProjectPaths(root).data_steps_dir / "empty.py").write_text(EMPTY, encoding="utf-8")
    _recipe(root, [{"name": "empty", "run": "steps/empty.py:empty", "inputs": {"field": "tas"},
                    "params": {"along": along}}], ["empty"], name="none")
    outcome, _ = recipes.run("none", root=root)
    assert outcome.succeeded, outcome.runs[-1].error
    summary = outcome.runs[-1].grid
    assert summary is not None and summary.dimensions[along] == 0
    assert [(v.name, v.cells, v.mean) for v in summary.variables] == [("tas", 0, None)]


def test_a_lazy_grid_that_is_for_nothing_is_not_computed_and_its_record_says_so(root: Path) -> None:
    _recipe(root, [
        {"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}},
        {"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "warm"}},
    ], ["zonal"])
    outcome, _ = recipes.run("warm", root=root)
    assert outcome.succeeded
    warm, zonal = outcome.runs
    assert (warm.output_type, warm.lazy, warm.output, warm.stored_as) == ("grid", True, None, None)
    assert warm.grid is not None and not warm.grid.computed
    assert warm.grid.dimensions == {"time": 4, "lat": 3, "lon": 4}
    assert [(v.name, v.type, v.cells, v.mean) for v in warm.grid.variables] == [("tas", "float32", None, None)]
    # The step that reads it records the run that made it, and gets the values when it computes.
    assert zonal.inputs == {"field": warm.fingerprint} and zonal.output_type == "table" and zonal.rows == 12
    table = data_access.load("warm/zonal", root).table
    np.testing.assert_allclose(table["tas"].to_numpy(), (field()["tas"] + 1.0).mean("lon").values.ravel())
    assert "warm" not in outcome.outputs


def test_keep_forces_a_lazy_grid(root: Path) -> None:
    _recipe(root, [
        {"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}, "keep": True},
        {"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "warm"}},
    ], ["zonal"])
    warm = recipes.run("warm", root=root)[0].runs[0]
    assert not warm.lazy and warm.output is not None and warm.stored_as is not None
    assert warm.grid is not None and warm.grid.computed and warm.grid.variables[0].minimum == 271.0


def test_an_unchanged_rerun_runs_nothing_and_a_lazy_step_is_called_again_only_when_needed(root: Path) -> None:
    _recipe(root, [
        {"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}},
        {"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "warm"}},
        {"name": "kept", "run": "steps/grid.py:in_memory", "inputs": {"field": "warm"}},
    ], ["zonal"])
    recipes.run("warm", root=root)
    assert len(_runs(root)) == 2
    again, sha = recipes.run("warm", root=root)
    assert (again.reused, sha, len(_runs(root))) == (["warm", "zonal"], None, 2)
    # A step added downstream of the lazy one needs its grid: the lazy step is called again, with no new record.
    after, _ = recipes.run("warm", output=None, root=root)
    assert after.reused == ["warm", "zonal"]
    recipe_edit.set_output("warm", "kept", root=root)
    third, _ = recipes.run("warm", root=root)
    assert third.succeeded and third.reused == ["warm", "zonal"]
    assert [r.step for r in _runs(root)] == ["warm", "zonal", "kept"]
    kept = third.runs[-1]
    assert kept.output == _grid_identity.grid_fingerprint(field().assign(tas=field()["tas"] + 1.0).pipe(_with_attrs))


def _with_attrs(grid: xr.Dataset) -> xr.Dataset:
    grid["tas"].attrs = {"units": "K", "standard_name": "air_temperature"}
    return grid


def test_a_stored_grid_with_a_file_gone_from_the_store_is_not_reused(root: Path) -> None:
    import os
    import stat

    _recipe(root, [{"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}}], ["warm"])
    first = recipes.run("warm", root=root)[0].runs[0]
    assert first.stored_as is not None
    chunk = next(f for f in store.tree_files(root, first.stored_as) if f.path.startswith("tas/c/"))
    target = store.path(root, chunk.fingerprint)
    os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
    target.unlink()
    again, _ = recipes.run("warm", root=root)
    assert again.reused == [] and again.succeeded
    assert again.runs[0].stored_as == first.stored_as and store.has(root, chunk.fingerprint)


def test_a_step_may_compute_on_the_grid_it_was_handed(root: Path) -> None:
    _recipe(root, [{"name": "peek", "run": "steps/grid.py:peeks", "inputs": {"field": "tas"}}], ["peek"])
    run = recipes.run("warm", root=root)[0].runs[0]
    assert run.succeeded, run.error


def test_what_is_not_a_grid_of_plain_values_is_refused_in_words(root: Path) -> None:
    _recipe(root, [{"name": "a", "run": "steps/grid.py:unnamed", "inputs": {"field": "tas"}}], ["a"], name="one")
    assert "DataArray with no name" in (recipes.run("one", root=root)[0].runs[0].error or "")
    _recipe(root, [{"name": "b", "run": "steps/grid.py:objects", "inputs": {"field": "tas"}}], ["b"], name="two")
    assert "variable 'odd' holds Python objects" in (recipes.run("two", root=root)[0].runs[0].error or "")


def test_checks_on_a_grid(root: Path) -> None:
    _recipe(root, [{"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}, "params": {"by": -500.0},
                    "checks": [{"run": "steps/grid.py:positive"}, {"check": "rows-unchanged"}]}], ["warm"])
    run = recipes.run("warm", root=root)[0].runs[0]
    assert not run.succeeded and [c.passed for c in run.checks] == [False, False]
    assert run.checks[0].problems == ["a temperature isn't above zero"]
    assert "holds a table to something, and the step returned a grid" in run.checks[1].problems[0]


def test_a_dataset_grid_whose_bytes_are_not_here_stops_the_run_saying_which(root: Path) -> None:
    import os
    import stat

    _recipe(root, [{"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "tas"}}], ["zonal"])
    dataset = datasets.get_dataset("tas", root=root)
    target = store.path(root, dataset.fingerprint)
    os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
    target.unlink()
    run = recipes.run("warm", root=root)[0].runs[0]
    assert not run.succeeded and "dataset 'tas': its bytes" in (run.error or "")


# ── Keeping, drafts and the remote ─────────────────────────────────────────────────────────────────────


def test_keep_is_set_by_command_and_a_step_marked_so_is_computed(root: Path) -> None:
    recipe_edit.new_recipe("made", root=root)
    recipe_edit.add_dataset("made", "tas", root=root)
    recipe_edit.add_step("made", "warm", run="steps/grid.py:warmer", inputs={"field": "tas"}, root=root)
    step, _ = recipe_edit.add_step("made", "zonal", run="steps/grid.py:zonal", inputs={"field": "warm"}, root=root)
    recipe_edit.set_output("made", "zonal", root=root)
    assert recipes.run("made", root=root)[0].runs[0].lazy
    kept, sha = recipe_edit.set_step("made", "warm", keep=True, root=root)
    assert kept.keep and sha
    again, _ = recipes.run("made", root=root)
    # The kept step runs and is stored; what reads it now reads another fingerprint (the grid's own), so runs too.
    assert again.reused == [] and not again.runs[0].lazy and again.runs[0].stored_as is not None
    added, _ = recipe_edit.add_step("made", "also", run="steps/grid.py:warmer", inputs={"field": "tas"}, keep=True,
                                    root=root)
    assert added.keep


def test_a_draft_of_a_grid_step_is_computed_and_shows_its_statistics(root: Path) -> None:
    from latris.operations import recipe_drafts

    _recipe(root, [{"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "tas"}}], ["zonal"])
    tried = recipe_drafts.try_step("warm", "warm", run="steps/grid.py:warmer", inputs={"field": "tas"},
                                   params={"by": 3.0}, root=root)
    run = tried.draft.run
    assert run is not None and run.succeeded and run.output_type == "grid" and not run.lazy
    assert run.grid is not None and run.grid.computed and run.grid.variables[0].minimum == 273.0
    assert tried.view is None  # a table's view; the grid's statistics are on the run
    assert _runs(root) == []  # nothing recorded


def test_push_and_pull_carry_a_grid_and_every_file_of_its_tree(root: Path, tmp_path: Path) -> None:
    from latris.operations import data_remote
    from latris.repo import git

    folder = tmp_path / "tas.zarr"
    field().to_zarr(folder, zarr_format=3, consolidated=False)
    zarr_dataset, _ = datasets.add_dataset(folder, name="tas-zarr", root=root)
    _recipe(root, [{"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}}], ["warm"])
    run = recipes.run("warm", root=root)[0].runs[0]
    assert run.stored_as is not None
    data_remote.set_remote(str(tmp_path / "remote"), root=root)
    needed = set(data_remote.needed_objects(root))
    trees = [zarr_dataset.fingerprint, run.stored_as]
    for tree in trees:
        assert {tree, *(f.fingerprint for f in store.tree_files(root, tree))} <= needed
    assert datasets.get_dataset("tas", root=root).fingerprint in needed
    pushed = data_remote.push(root=root)
    assert pushed.ok and sorted(pushed.copied) == sorted(needed)

    clone = tmp_path / "clone"
    git.clone(str(root), clone)
    data_remote.set_remote(str(tmp_path / "remote"), root=clone)
    assert set(data_remote.missing_objects(clone)) < needed  # the manifests aren't here to say what they list
    pulled = data_remote.pull(root=clone)
    assert pulled.ok and sorted(pulled.copied) == sorted(needed) and pulled.needed == len(needed)
    assert data_remote.missing_objects(clone) == []
    for tree in trees:
        store.verify_tree(clone, tree)
    # The clone reuses the stored grid: nothing runs.
    assert recipes.run("warm", root=clone)[0].reused == ["warm"]
    assert data_remote.pull(root=clone).copied == []


def test_a_grid_replaced_by_a_table_keeps_its_tree_on_pull(root: Path, tmp_path: Path) -> None:
    """Review of #370, finding 4: once a dataset's current version was a table, the files of its earlier
    grid were left out of push and pull, so a clone held the manifest of that version and none of its files."""
    from latris.operations import data_remote
    from latris.repo import git

    folder = tmp_path / "series.zarr"
    field().to_zarr(folder, zarr_format=3, consolidated=False)
    grid_version, _ = datasets.add_dataset(folder, name="series", root=root)
    table = tmp_path / "series.csv"
    table.write_text("station,rain\na,1\n", encoding="utf-8")
    now, _ = datasets.add_dataset(table, name="series", root=root)
    assert now.kind != "grid" and [h.fingerprint for h in now.history] == [grid_version.fingerprint]
    files = {f.fingerprint for f in store.tree_files(root, grid_version.fingerprint)}
    assert files <= set(data_remote.needed_objects(root))

    data_remote.set_remote(str(tmp_path / "remote"), root=root)
    assert data_remote.push(root=root).ok
    clone = tmp_path / "clone"
    git.clone(str(root), clone)
    data_remote.set_remote(str(tmp_path / "remote"), root=clone)
    assert data_remote.pull(root=clone).ok and data_remote.missing_objects(clone) == []
    store.verify_tree(clone, grid_version.fingerprint)


def test_a_grid_asked_for_as_a_pyarrow_dataset_is_refused_saying_how_a_grid_is_asked_for(root: Path) -> None:
    """#396 meets #370: a table can be handed lazily as a pyarrow scan, a grid lazily as xarray. A step that
    asks for a grid (a dataset, or another step's) as a pyarrow dataset is refused, and its record says why."""
    _recipe(root, [{"name": "scan", "run": "steps/grid.py:scans", "inputs": {"field": "tas"}}], ["scan"],
            name="direct")
    run = recipes.run("direct", root=root)[0].runs[0]
    assert not run.succeeded
    assert "dataset 'tas' is a grid, and a grid can't be handed as a pyarrow dataset" in (run.error or "")
    _recipe(root, [{"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}},
                   {"name": "scan", "run": "steps/grid.py:scans", "inputs": {"field": "warm"}}], ["scan"],
            name="after")
    warm, scan = recipes.run("after", root=root)[0].runs
    assert warm.succeeded
    assert not scan.succeeded
    assert "the output of step 'warm' is a grid" in (scan.error or "")
