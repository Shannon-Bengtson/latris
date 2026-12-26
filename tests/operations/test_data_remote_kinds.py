"""Fetching on demand and the store's limit, for each kind of data (#379; docs/engineering/DATA.md → "A kind
of data", "No data in git").

A run has what a step reads fetched from the project's remote before the kind opens it, and each kind says
which stored objects that is: one object for a table or a NetCDF file, a manifest and every file it names
for a grid's folder. Making room never removes what a kind still reads from while the run lasts: a grid
opened lazily, the copy a lazily read table is scanned from. The table cases are in ``test_data_remote.py``.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from latris.operations import data_kinds, data_remote, datasets, recipes
from latris.operations.commit import auto_commit
from latris.repo import git, store
from latris.repo.layout import ProjectPaths
from latris.schema.fingerprint import fingerprint_hex

STEPS = '''
def warmer(field, *, by=1.0):
    """Every temperature raised by ``by``. Stays lazy: nothing is computed here."""
    out = field.copy()
    out["tas"] = field["tas"] + by
    out["tas"].attrs = dict(field["tas"].attrs)
    return out


def zonal(field):
    """The mean over longitude, as a table of time and latitude."""
    return field["tas"].mean("lon").to_dataframe().reset_index()


def add(table, *, by=1.0):
    table["tas"] = table["tas"] + by
    return table


def both(first, second):
    """Two grids in, their difference as a table."""
    return (first["tas"] - second["tas"]).mean("lon").to_dataframe().reset_index()


def as_it_is(table):
    return table


def a_site(table: "pyarrow.dataset.Dataset", *, site):
    import pyarrow.dataset as ds

    return table.to_table(filter=ds.field("site") == site).to_pandas()
'''


def field(times: int = 4) -> xr.Dataset:
    """A small temperature field on a latitude–longitude grid, in several chunks so its folder has several
    files."""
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
    """A project with a grid registered from a Zarr folder (a tree), the same grid from a NetCDF file (one
    object) and a table of readings, the steps above, and a folder remote beside it. Nothing has run."""
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How warm is it?")
    field().chunk({"time": 1}).to_zarr(base / "tas.zarr", zarr_format=3, consolidated=False)
    datasets.add_dataset(base / "tas.zarr", name="tas", root=root)
    field().to_netcdf(base / "tas.nc", engine="h5netcdf")
    datasets.add_dataset(base / "tas.nc", name="tas-file", root=root)
    readings = pd.DataFrame({"site": np.tile(np.arange(4), 50), "level": np.arange(200, dtype="float64")})
    readings.to_csv(base / "readings.csv", index=False)
    datasets.add_dataset(base / "readings.csv", name="readings", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "grid.py").write_text(STEPS, encoding="utf-8")
    auto_commit(root, subject="Steps", paths=[steps / "grid.py"])
    data_remote.set_remote("../remote", root=root)
    return root


@pytest.fixture
def root(built_once, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("LATRIS_STORE_LIMIT", raising=False)
    return built_once(_base)


def _clone(root: Path, dest: Path) -> Path:
    """A fresh clone beside the project (so the remote is beside it too): its files, none of its data."""
    git.clone(str(root), dest)
    return dest


def _remote_object(root: Path, fingerprint: str) -> Path:
    hexdigest = fingerprint_hex(fingerprint)
    return root.parent / "remote" / "objects" / hexdigest[:2] / hexdigest[2:]


def _tree(root: Path, manifest: str) -> list[str]:
    return [manifest, *(f.fingerprint for f in store.tree_files(root, manifest))]


def _registered_without_a_copy(root: Path, name: str) -> None:
    """Leave dataset *name* registered as it was before a table had a copy in the store (#438): neither
    field, committed. The copy's object stays in the store, named by nothing."""
    from latris.repo.yaml_io import dump_model, load_model
    from latris.schema import DatasetLibrary

    file = ProjectPaths(root).data_datasets_yaml
    library = load_model(DatasetLibrary, file)
    for dataset in library.entries:
        if dataset.name == name:
            dataset.table_stored_as = dataset.table_fingerprint = None
    dump_model(library, file)
    auto_commit(root, subject=f"Dataset {name} as registered before its table had a copy", paths=[file])


def _recipe(root: Path, steps: list[dict], outputs: list[str], name: str = "warm", **datasets_: str) -> None:
    recipes.create_recipe(name, datasets=datasets_ or {"tas": "tas"}, outputs=outputs, root=root, steps=steps)


# ── What each kind says it needs ───────────────────────────────────────────────────────────────────────


def test_a_grids_folder_is_fetched_whole_when_a_step_reads_it(root: Path, tmp_path: Path) -> None:
    _recipe(root, [{"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "tas"}}], ["zonal"])
    here, _ = recipes.run("warm", root=root)
    assert here.succeeded and here.fetched == []
    tas = datasets.get_dataset("tas", root=root).fingerprint
    files = _tree(root, tas)
    assert len(files) > 4  # a manifest, the metadata and a file for each chunk
    assert data_remote.push(root=root).ok
    clone = _clone(root, tmp_path / "clone")
    assert not store.has(clone, tas)

    there, _ = recipes.run("warm", fresh=True, root=clone)  # nothing was pulled
    assert there.succeeded, there.runs[-1].error
    assert there.fetched[0] == tas and sorted(there.fetched) == sorted(files)  # the manifest, then what it names
    store.verify_tree(clone, tas)
    assert there.outputs == here.outputs


def test_a_netcdf_grid_is_one_object_fetched_when_a_step_reads_it(root: Path, tmp_path: Path) -> None:
    _recipe(root, [{"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "tas"}}], ["zonal"],
            tas="tas-file")
    here, _ = recipes.run("warm", root=root)
    assert data_remote.push(root=root).ok
    clone = _clone(root, tmp_path / "clone")
    there, _ = recipes.run("warm", fresh=True, root=clone)
    assert there.succeeded, there.runs[-1].error
    assert there.fetched == [datasets.get_dataset("tas-file", root=root).fingerprint]
    assert there.outputs == here.outputs


def test_a_reused_grid_output_is_fetched_with_every_file_of_its_folder(root: Path, tmp_path: Path) -> None:
    _recipe(root, [{"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}},
                   {"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "warm"}}], ["warm", "zonal"])
    here, _ = recipes.run("warm", root=root)
    assert here.succeeded
    warm, zonal = (run.stored_as for run in here.runs)
    assert warm is not None and zonal is not None
    assert data_remote.push(root=root).ok
    clone = _clone(root, tmp_path / "clone")

    there, _ = recipes.run("warm", root=clone)
    assert there.succeeded and there.reused == ["warm", "zonal"]
    # Reuse still means the output is in the store, unchanged: the grid's whole folder, and the table.
    assert set(_tree(root, warm)) | {zonal} <= set(there.fetched)
    store.verify_tree(clone, warm)
    store.verify(clone, zonal)
    assert there.outputs == here.outputs


def test_a_grid_output_with_a_file_on_neither_side_is_not_reused_and_its_step_runs_again(
    root: Path, tmp_path: Path
) -> None:
    _recipe(root, [{"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}}], ["warm"])
    here, _ = recipes.run("warm", root=root)
    warm = here.runs[0].stored_as
    assert warm is not None
    assert data_remote.push(root=root).ok
    tas = set(_tree(root, datasets.get_dataset("tas", root=root).fingerprint))
    own = [fp for fp in _tree(root, warm)[1:] if fp not in tas]  # a coordinate's file is the dataset's too
    _remote_object(root, own[-1]).unlink()  # one file of the folder is gone from the remote
    clone = _clone(root, tmp_path / "clone")

    there, _ = recipes.run("warm", root=clone)
    assert there.succeeded and there.reused == []  # the step ran here, from the dataset it fetched
    assert there.outputs == here.outputs
    store.verify_tree(clone, warm)


def test_a_dataset_grid_with_a_file_on_neither_side_stops_the_step_naming_the_dataset(
    root: Path, tmp_path: Path
) -> None:
    _recipe(root, [{"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "tas"}}], ["zonal"])
    tas = datasets.get_dataset("tas", root=root).fingerprint
    assert data_remote.push(root=root).ok
    _remote_object(root, _tree(root, tas)[-1]).unlink()
    clone = _clone(root, tmp_path / "clone")
    run = recipes.run("warm", root=clone)[0].runs[0]
    assert not run.succeeded and "dataset 'tas': its bytes" in (run.error or "")


def test_a_file_of_a_grid_changed_on_the_remote_is_refused_and_no_part_of_it_is_kept(
    root: Path, tmp_path: Path
) -> None:
    _recipe(root, [{"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "tas"}}], ["zonal"])
    tas = datasets.get_dataset("tas", root=root).fingerprint
    assert data_remote.push(root=root).ok
    changed = _tree(root, tas)[-1]
    target = _remote_object(root, changed)
    target.chmod(0o644)
    target.write_bytes(b"not the chunk that was pushed")
    clone = _clone(root, tmp_path / "clone")
    run = recipes.run("warm", root=clone)[0].runs[0]
    assert not run.succeeded and "match" in (run.error or "")
    assert not store.has(clone, changed)


# ── Under a limit ──────────────────────────────────────────────────────────────────────────────────────


def test_under_a_limit_a_grid_still_being_read_keeps_every_file_and_the_results_are_unchanged(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A lazy grid reads the files of the grid it was made from whenever it is computed, steps later. Under
    a limit too small for everything, room is made from what no step still reads, never from those."""
    _recipe(root, [
        {"name": "warm", "run": "steps/grid.py:warmer", "inputs": {"field": "tas"}},  # lazy: handed on, not stored
        {"name": "table", "run": "steps/grid.py:zonal", "inputs": {"field": "other"}},
        {"name": "more", "run": "steps/grid.py:add", "inputs": {"table": "table"}},
        {"name": "most", "run": "steps/grid.py:add", "inputs": {"table": "more"}, "params": {"by": 2.0}},
        {"name": "zonal", "run": "steps/grid.py:zonal", "inputs": {"field": "warm"}},  # computes the lazy grid
    ], ["most", "zonal"], tas="tas", other="tas-file")
    here, _ = recipes.run("warm", root=root)
    assert here.succeeded, here.runs[-1].error
    assert data_remote.push(root=root).ok
    tas = set(_tree(root, datasets.get_dataset("tas", root=root).fingerprint))
    clone = _clone(root, tmp_path / "clone")
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "1")  # everything that may go, goes

    removed: list[str] = []
    real = data_remote.make_room

    def watched(root_: Path, **kw: object) -> list[str]:
        gone = real(root_, **kw)
        removed.extend(gone)
        return gone

    monkeypatch.setattr(data_remote, "make_room", watched)
    seen: list[set[str]] = []
    real_step = recipes._run_step

    def step_seen(running: data_kinds.Running, step, *args: object, **kw: object):
        record = real_step(running, step, *args, **kw)
        seen.append({fp for fp in tas if store.has(clone, fp)})
        return record

    monkeypatch.setattr(recipes, "_run_step", step_seen)
    there, _ = recipes.run("warm", fresh=True, root=clone)
    assert there.succeeded, there.runs[-1].error
    assert there.outputs == here.outputs
    assert removed  # room was made while it ran…
    assert all(held == tas for held in seen)  # …and never from the grid the lazy step still read
    assert not tas & {fp for fp in tas if store.has(clone, fp)}  # once the run ended they could go too


def test_under_a_limit_the_copy_a_lazily_read_table_is_scanned_from_is_kept_while_the_run_lasts(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dataset registered before its table had a copy in the store (#438), asked for as a pyarrow dataset,
    is scanned from a Parquet copy made once a run. Nobody pushed that copy as such, but the remote can hold
    the same bytes (a step that returned the table unchanged stored them): then it could go, and the run
    names it as still in use."""
    _registered_without_a_copy(root, "readings")
    _recipe(root, [{"name": name, "run": "steps/grid.py:a_site", "inputs": {"table": "readings"},
                    "params": {"site": site}} for site, name in enumerate(["first", "second", "third"])],
            ["first", "second", "third"], readings="readings")
    here, _ = recipes.run("warm", root=root)
    assert here.succeeded, here.runs[-1].error
    assert data_remote.push(root=root).ok
    clone = _clone(root, tmp_path / "clone")
    # The remote holds everything this project's store does, the copy included.
    shutil.copytree(ProjectPaths(root).store_objects_dir, root.parent / "remote" / "objects", dirs_exist_ok=True)
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "1")  # everything that may go, goes
    held: list[list[bool]] = []
    real_step = recipes._run_step

    def step_seen(running: data_kinds.Running, step, *args: object, **kw: object):
        record = real_step(running, step, *args, **kw)
        held.append([store.has(clone, fp) for fp in data_kinds.TABLE.in_use(running)])
        return record

    monkeypatch.setattr(recipes, "_run_step", step_seen)
    stored: list[str] = []
    real_store = data_kinds._to_store
    monkeypatch.setattr(data_kinds, "_to_store", lambda *a: stored.append(real_store(*a)) or stored[-1])
    there, _ = recipes.run("warm", fresh=True, root=clone)
    assert there.succeeded, there.runs[-1].error
    assert there.outputs == here.outputs
    assert held == [[True], [True], [True]]  # one copy, there after each step
    copy = [fp for fp in stored if fp not in {run.stored_as for run in there.runs}]
    assert len(copy) == 1  # made once, not again for each step that scans it
    assert not store.has(clone, copy[0])  # the remote holds it, so it went once the run ended


def test_under_a_limit_the_copy_a_dataset_was_registered_with_is_fetched_once_and_kept_while_the_run_lasts(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The copy of a dataset's table made when it was registered (#438) is one of the objects the project
    needs: a push carries it, a step that asks for the dataset lazily has it fetched, and the limit never
    removes it while the run scans it. No table is put in the store for the run."""
    _recipe(root, [{"name": name, "run": "steps/grid.py:a_site", "inputs": {"table": "readings"},
                    "params": {"site": site}} for site, name in enumerate(["first", "second", "third"])],
            ["first", "second", "third"], readings="readings")
    here, _ = recipes.run("warm", root=root)
    assert here.succeeded, here.runs[-1].error
    copy = datasets.get_dataset("readings", root=root).table_stored_as
    assert copy is not None and copy in data_remote.needed_objects(root)
    assert data_remote.push(root=root).ok
    clone = _clone(root, tmp_path / "clone")
    assert not store.has(clone, copy)
    monkeypatch.setenv("LATRIS_STORE_LIMIT", "1")  # everything that may go, goes
    held: list[list[bool]] = []
    real_step = recipes._run_step

    def step_seen(running: data_kinds.Running, step, *args: object, **kw: object):
        record = real_step(running, step, *args, **kw)
        assert list(data_kinds.TABLE.in_use(running)) == [copy]
        held.append([store.has(clone, fp) for fp in data_kinds.TABLE.in_use(running)])
        return record

    monkeypatch.setattr(recipes, "_run_step", step_seen)
    stored: list[str] = []
    real_store = data_kinds._to_store
    monkeypatch.setattr(data_kinds, "_to_store", lambda *a: stored.append(real_store(*a)) or stored[-1])
    there, _ = recipes.run("warm", fresh=True, root=clone)
    assert there.succeeded, there.runs[-1].error
    assert there.outputs == here.outputs
    assert [run.inputs for run in there.runs] == [run.inputs for run in here.runs]
    assert held == [[True], [True], [True]]  # there after each step
    assert there.fetched.count(copy) == 1  # fetched once, though three steps scan it
    assert set(stored) == {run.stored_as for run in there.runs}  # the outputs alone: no table stored to scan
    assert not store.has(clone, copy)  # the remote holds it, so it went once the run ended


def test_a_step_that_reads_a_dataset_whole_does_not_have_its_copy_fetched(root: Path, tmp_path: Path) -> None:
    _recipe(root, [{"name": "more", "run": "steps/grid.py:as_it_is", "inputs": {"table": "readings"}}], ["more"],
            readings="readings")
    registered = datasets.get_dataset("readings", root=root)
    assert data_remote.push(root=root).ok
    clone = _clone(root, tmp_path / "clone")
    there, _ = recipes.run("warm", root=clone)
    assert there.succeeded, there.runs[-1].error
    assert registered.table_stored_as is not None
    assert there.fetched == [registered.fingerprint]  # its bytes, and not the copy only a scan reads


def test_a_copy_on_neither_side_leaves_a_lazy_step_to_read_the_bytes_from_the_remote(
    root: Path, tmp_path: Path
) -> None:
    """The copy is fetched when it can be, never required: with a remote that holds the dataset's bytes and
    not the copy, a lazy step is served the old way, from the bytes it has fetched, with the same record."""
    _recipe(root, [{"name": "first", "run": "steps/grid.py:a_site", "inputs": {"table": "readings"},
                    "params": {"site": 0}}], ["first"], readings="readings")
    here, _ = recipes.run("warm", root=root)
    assert here.succeeded, here.runs[-1].error
    registered = datasets.get_dataset("readings", root=root)
    assert data_remote.push(root=root).ok
    _remote_object(root, registered.table_stored_as).unlink()  # the remote has lost the copy, not the bytes
    clone = _clone(root, tmp_path / "clone")
    there, _ = recipes.run("warm", fresh=True, root=clone)
    assert there.succeeded, there.runs[-1].error
    assert there.fetched == [registered.fingerprint]
    assert [(run.inputs, run.output) for run in there.runs] == [(run.inputs, run.output) for run in here.runs]
    assert there.runs[0].inputs == {"table": registered.table_fingerprint}


def test_a_copy_that_went_missing_is_stored_again_for_the_next_step_that_scans_it(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import os
    import stat

    _recipe(root, [{"name": name, "run": "steps/grid.py:a_site", "inputs": {"table": "readings"},
                    "params": {"site": site}} for site, name in enumerate(["first", "second"])],
            ["first", "second"], readings="readings")
    real_step = recipes._run_step

    def then_lose_the_copy(running: data_kinds.Running, step, *args: object, **kw: object):
        record = real_step(running, step, *args, **kw)
        for fp in data_kinds.TABLE.in_use(running):
            target = store.path(running.paths.root, fp)
            os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)
            target.unlink()
        return record

    monkeypatch.setattr(recipes, "_run_step", then_lose_the_copy)
    outcome, _ = recipes.run("warm", root=root)
    assert outcome.succeeded, outcome.runs[-1].error
    assert [run.rows for run in outcome.runs] == [50, 50]


# ── A kind the runner has never heard of ───────────────────────────────────────────────────────────────


def test_the_runner_asks_the_kind_and_has_what_it_names_fetched(root: Path, tmp_path: Path,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """Which stored objects an input needs is the kind's to say: the runner fetches what it names, whatever
    that is, and knows nothing of tables or grids to do it."""
    _recipe(root, [{"name": "first", "run": "steps/grid.py:a_site", "inputs": {"table": "readings"},
                    "params": {"site": 0}}], ["first"], readings="readings")
    extra = store.put_bytes(root, b"something else this kind of data is read with")
    assert data_remote.push(root=root).ok
    hexdigest = fingerprint_hex(extra)
    target = root.parent / "remote" / "objects" / hexdigest[:2] / hexdigest[2:]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"something else this kind of data is read with")  # nothing refers to it, so no push sent it
    clone = _clone(root, tmp_path / "clone")
    real = data_kinds.TableKind.dataset_stored

    def and_one_more(self: data_kinds.TableKind, running: data_kinds.Running, source: str):
        return (*real(self, running, source), data_kinds.Stored(extra))

    monkeypatch.setattr(data_kinds.TableKind, "dataset_stored", and_one_more)
    there, _ = recipes.run("warm", root=clone)
    assert there.succeeded, there.runs[-1].error
    assert extra in there.fetched and store.has(clone, extra)
