"""What the runner saw a step read (#362), and the rule that stops a step reading what it wasn't handed
(#395; docs/engineering/DATA.md → "What a step read: observed, not guaranteed"). The table there of what is
and isn't seen is measured here."""

from __future__ import annotations

import hashlib
import os
import socket
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from latris.operations import _observe, recipes
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import iter_jsonl
from latris.schema import StepRun
from latris.schema.recipes import OBSERVED_NOTE

RAIN = "station,day,rain\na,1,2.0\na,2,\nb,1,5.5\nb,2,1.0\n"

STEPS = '''
"""Steps that read what they were handed, and steps that reach for more."""
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
EXTRA = HERE.parent / "extra.csv"


def only_inputs(table):
    """Reads nothing but the table it is handed (pandas does plenty of its own work on the way)."""
    out = table.groupby("station", as_index=False)["rain"].sum()
    out["when"] = pd.Timestamp("2026-01-01", tz="Australia/Sydney").tz_convert("UTC").tz_localize(None)
    return out


def opens_csv(table):
    with open(EXTRA, encoding="utf-8") as handle:
        handle.read()
    return table


def reads_csv_with_pandas(table):
    extra = pd.read_csv(EXTRA)
    table["extra"] = len(extra)
    return table


def loads_with_numpy(table):
    np.loadtxt(HERE.parent / "numbers.txt", encoding="utf-8")
    return table


def reads_parquet(table):
    pd.read_parquet(HERE.parent / "extra.parquet")
    return table


def child_reads(table):
    subprocess.run([sys.executable, "-c", "import sys; open(sys.argv[1]).read()", str(EXTRA)], check=True)
    return table


def connects(table, *, port):
    import socket
    with socket.socket() as s:
        s.settimeout(5)
        s.connect(("127.0.0.1", port))
    return table


def opens_beside_a_folder(table):
    import os
    folder = os.open(HERE.parent, os.O_RDONLY)
    try:
        os.close(os.open("extra.csv", os.O_RDONLY, dir_fd=folder))
    finally:
        os.close(folder)
    return table


def opens_beside_a_folder_by_a_name_it_made(table):
    import os
    Path("extra.csv").write_text("mine", encoding="utf-8")  # made where the step runs: its own
    folder = os.open(HERE.parent, os.O_RDONLY)
    try:
        os.close(os.open("extra.csv", os.O_RDONLY, dir_fd=folder))  # the project's, not its own
    finally:
        os.close(folder)
    return table


def opens_a_relative_path(table, *, name):
    open(name, encoding="utf-8").close()
    return table


def pairs_sockets(table):
    import socket
    left, right = socket.socketpair()
    left.close()
    right.close()
    return table


def starts_an_event_loop(table):
    import asyncio
    loop = asyncio.new_event_loop()
    loop.close()
    return table


def looks_up(table):
    import socket
    socket.getaddrinfo("localhost", 80)
    return table


def writes_file(table):
    (HERE.parent / "side.txt").write_text("left behind", encoding="utf-8")
    return table


def writes_then_raises(table):
    (HERE.parent / "side.txt").write_text("left behind", encoding="utf-8")
    raise RuntimeError("after writing")


def swallows(table):
    try:
        open(EXTRA, encoding="utf-8").close()
    except Exception:
        pass
    return table


def opens_to_change(table):
    with open(EXTRA, "r+", encoding="utf-8") as handle:
        handle.read()
    return table


def scratch(table):
    import os
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "inner" / "deeper").mkdir(parents=True)  # removing folders in it opens each by name
        (Path(folder) / "inner" / "deeper" / "part.csv").write_text("a,1", encoding="utf-8")
        for _ in (os.fwalk(folder) if hasattr(os, "fwalk") else os.walk(folder)):  # no os.fwalk on Windows
            pass
        place = Path(folder) / "scratch.csv"
        table.to_csv(place, index=False)
        back = pd.read_csv(place)
    with tempfile.NamedTemporaryFile("w+", suffix=".txt", encoding="utf-8") as handle:
        handle.write("x")
        handle.seek(0)
        handle.read()
    return back


def ordinary_work(table):
    """pandas and numpy as a step uses them, a time-zone conversion included."""
    out = table.copy()
    out["when"] = pd.date_range("2026-01-01", periods=len(out), freq="D", tz="UTC").tz_convert("Australia/Sydney")
    out["when"] = out["when"].dt.tz_localize(None)
    out["z"] = (out["rain"] - np.nanmean(out["rain"])) / np.nanstd(out["rain"])
    out = out.pivot_table(index="station", values="rain", aggfunc="sum").reset_index()
    return out


def with_xarray(table):
    import xarray as xr
    grid = xr.Dataset.from_dataframe(table.set_index(["station", "day"]))
    grid = grid.assign_coords(time=("day", pd.date_range("2026-01-01", periods=grid.sizes["day"], tz="UTC")
                                    .tz_convert("Europe/Paris").tz_localize(None)))
    return grid["rain"].mean("day").to_dataframe().reset_index()


def starts_a_pool(table, *, method):
    import multiprocessing
    with multiprocessing.get_context(method).Pool(2) as pool:
        pool.map(abs, [1, -2])
    return table


def opens_object(table, *, place):
    open(place, "rb").close()
    return table


def opens_twice(table):
    for _ in range(3):
        open(EXTRA, encoding="utf-8").close()
    return table


def reads_own_source(table):
    import inspect
    import linecache
    linecache.clearcache()  # read the file now, as a warning quoting this step's line does
    assert "def only_inputs" in inspect.getsource(only_inputs)
    return table


def reads_data_beside(table):
    open(Path(__file__).parent / "numbers_beside.py", encoding="utf-8").read()
    return table


def imports_late(table):
    import helper_beside
    return helper_beside.same(table)
'''

HELPER = "def same(table):\n    return table\n"

# A library that starts a process while it loads (to find a shared library, say): imported at the top of a
# step's file, so it loads before the runner listens.
LOADS_A_PROCESS = (
    "import subprocess, sys\n"
    "subprocess.run([sys.executable, '-c', 'pass'], check=True)\n"
)
TOP_IMPORT = "import loads_a_process  # noqa: F401\n\n\ndef uses_it(table):\n    return table\n"


def _base(base: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How wet is each station?")
    csv = base / "rain.csv"
    csv.write_text(RAIN, encoding="utf-8")
    datasets.add_dataset(csv, name="rain", root=root)
    paths = ProjectPaths(root)
    paths.data_steps_dir.mkdir(parents=True)
    (paths.data_steps_dir / "reach.py").write_text(STEPS, encoding="utf-8")
    (paths.data_steps_dir / "helper_beside.py").write_text(HELPER, encoding="utf-8")
    (paths.data_steps_dir / "numbers_beside.py").write_text("1,2\n3,4\n", encoding="utf-8")  # data, named as code
    (paths.data_steps_dir / "loads_a_process.py").write_text(LOADS_A_PROCESS, encoding="utf-8")
    (paths.data_steps_dir / "top_import.py").write_text(TOP_IMPORT, encoding="utf-8")
    (paths.data_dir / "extra.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (paths.data_dir / "numbers.txt").write_text("1 2\n3 4\n", encoding="utf-8")
    pd.DataFrame({"a": [1, 2]}).to_parquet(paths.data_dir / "extra.parquet")
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def _run(root: Path, function: str, *, file: str = "reach.py", **params) -> StepRun:
    name = function.replace("_", "-")
    if params:  # one recipe per set of settings
        name += "-" + hashlib.sha256(repr(sorted(params.items())).encode("utf-8")).hexdigest()[:8]
    recipes.create_recipe(name, datasets={"rain": "rain"}, outputs=["out"], root=root, steps=[
        {"name": "out", "run": f"steps/{file}:{function}", "inputs": {"table": "rain"}, "params": params},
    ])
    outcome, _ = recipes.run(name, root=root)
    return outcome.runs[-1]


TELLS = "A step reads only what it is handed: add it under `datasets:` at the top of the recipe"


def _seen(run: StepRun) -> list[tuple[str, str, str | None]]:
    assert run.observed is not None
    return [(s.kind, s.what, s.mode) for s in run.observed.seen]


def test_a_step_that_reads_only_its_inputs_records_nothing(root: Path) -> None:
    run = _run(root, "only_inputs")
    assert run.succeeded, run.error
    assert run.observed is not None and run.observed.seen == [] and run.observed.more == 0
    assert run.isolated is False


def test_a_step_that_opens_an_undeclared_csv_is_stopped_and_told_what_to_do(root: Path) -> None:
    run = _run(root, "opens_csv")
    assert not run.succeeded
    assert run.error == f"Step `out` opened `data/extra.csv`. {TELLS} and pass it in as an input."
    assert run.output is None and run.stored_as is None
    assert _seen(run) == [("file", "data/extra.csv", "read")]
    # The record on disk says it too, with the sentence a report prints.
    stored = list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl))[-1]
    assert stored.error == run.error
    assert [(s.kind, s.what) for s in stored.observed.seen] == [("file", "data/extra.csv")]
    assert stored.observed.note == OBSERVED_NOTE
    assert "compiled libraries" in OBSERVED_NOTE and "child processes" in OBSERVED_NOTE


@pytest.mark.parametrize(("function", "file"), [
    ("reads_csv_with_pandas", "data/extra.csv"),
    ("loads_with_numpy", "data/numbers.txt"),
])
def test_reads_through_pandas_csv_and_numpy_are_seen_and_stopped(root: Path, function: str, file: str) -> None:
    run = _run(root, function)
    assert not run.succeeded
    assert run.error == f"Step `out` opened `{file}`. {TELLS} and pass it in as an input."
    assert ("file", file, "read") in _seen(run)


def test_a_step_that_catches_the_stop_is_stopped_all_the_same(root: Path) -> None:
    run = _run(root, "swallows")
    assert not run.succeeded and run.output is None
    assert run.error.startswith("Step `out` opened `data/extra.csv`.")


def test_opening_a_file_to_read_and_change_it_is_a_read(root: Path) -> None:
    run = _run(root, "opens_to_change")
    assert not run.succeeded and run.error.startswith("Step `out` opened `data/extra.csv`.")


@pytest.mark.parametrize("walk", ["fwalk", "walk"])
def test_a_scratch_file_the_step_wrote_may_be_read_back(root: Path, walk: str, monkeypatch) -> None:
    """``walk``: the step walks its folder with ``os.walk``, as it does on Windows, where there is no
    ``os.fwalk`` (#441)."""
    if walk == "walk":
        monkeypatch.delattr(os, "fwalk", raising=False)
    elif not hasattr(os, "fwalk"):
        pytest.skip("no os.fwalk here")
    run = _run(root, "scratch")
    assert run.succeeded, run.error


def test_ordinary_pandas_and_numpy_work_runs(root: Path) -> None:
    run = _run(root, "ordinary_work")
    assert run.succeeded, run.error


def test_ordinary_xarray_work_runs(root: Path) -> None:
    pytest.importorskip("xarray")
    run = _run(root, "with_xarray")
    assert run.succeeded, run.error


def test_a_parquet_read_through_pyarrow_is_not_seen(root: Path) -> None:
    """DATA.md's table: pyarrow opens the file in compiled code, which raises no audit event, so the rule
    can't stop it. If this starts failing, pyarrow has changed and the table (and the note) can say more."""
    run = _run(root, "reads_parquet")
    assert run.succeeded, run.error
    assert not [s for s in run.observed.seen if "extra.parquet" in s.what]


@pytest.mark.parametrize("suffix", [".shp", ".gpkg", ".geojson"])
def test_shapes_read_through_pyogrio_are_not_seen(tmp_path: Path, suffix: str) -> None:
    """DATA.md's table (latris#372): pyogrio reads a file through GDAL, in compiled code, which raises no
    audit event, so the rule can't stop it, whatever the format. If this starts failing, the table can say
    more."""
    gpd = pytest.importorskip("geopandas")
    pyogrio = pytest.importorskip("pyogrio")
    shapely = pytest.importorskip("shapely")

    place = tmp_path / f"extra{suffix}"
    gpd.GeoDataFrame({"a": [1]}, geometry=[shapely.box(0, 0, 1, 1)], crs="EPSG:4326").to_file(place)
    with _observe.listening(tmp_path / "project", step="reads_shapes") as observed:
        assert len(pyogrio.read_dataframe(place)) == 1
    assert observed().seen == []


def test_a_started_process_is_stopped_before_it_reads(root: Path) -> None:
    run = _run(root, "child_reads")
    assert not run.succeeded
    assert run.error.startswith(f"Step `out` started a process (`{Path(sys.executable).name}`)")
    assert "Where heavy work runs is the runner's choice, not the step's" in run.error
    seen = _seen(run)
    assert any(Path(what).name == Path(sys.executable).name for kind, what, _ in seen if kind == "process"), seen
    assert not [what for kind, what, _ in seen if kind == "file" and what.endswith("extra.csv")]
    # The program is recorded without its arguments: a command line can carry a secret.
    assert not [what for _, what, _ in seen if "sys.argv" in what] and "sys.argv" not in run.error


def test_a_network_connection_is_stopped(root: Path) -> None:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        run = _run(root, "connects", port=port)
    assert not run.succeeded
    assert run.error == (f"Step `out` connected to `127.0.0.1:{port}`. A step reads only what it is handed: fetch "
                         "the data before the run, add it under `datasets:` at the top of the recipe and pass it in "
                         "as an input.")
    assert ("network", f"127.0.0.1:{port}", None) in _seen(run)


# Windows has no socketpair of its own, and Python makes one there by connecting to a listener on the loopback
# address; asyncio's event loop makes one to wake itself, and Zarr reads a grid through such a loop (#481).
FALLBACK = getattr(socket, "_fallback_socketpair", None)


@pytest.mark.skipif(FALLBACK is None, reason="this Python has no stand-in socketpair to try")
@pytest.mark.parametrize("function", ["pairs_sockets", "starts_an_event_loop"])
def test_python_pairing_sockets_of_its_own_is_no_connection(root: Path, monkeypatch, function: str) -> None:
    """What Windows does: ``socket.socketpair`` is Python's stand-in, which connects to its own listener."""
    monkeypatch.setattr(socket, "socketpair", FALLBACK)
    run = _run(root, function)
    assert run.succeeded, run.error
    assert not [what for kind, what, _ in _seen(run) if kind == "network"]


def test_a_connection_is_told_from_a_pairing_by_the_code_that_made_it_and_where_to() -> None:
    from types import SimpleNamespace

    def frame(filename: str, name: str) -> SimpleNamespace:
        return SimpleNamespace(f_code=SimpleNamespace(co_filename=filename, co_name=name))

    pairing = frame(socket.__file__, "_fallback_socketpair")
    assert _observe._pairing(pairing, (None, ("127.0.0.1", 50123)))
    assert _observe._pairing(frame(socket.__file__, "socketpair"), (None, ("::1", 50123, 0, 0)))
    assert not _observe._pairing(pairing, (None, ("192.0.2.1", 50123)))  # somewhere else, from there too
    assert not _observe._pairing(pairing, (None, "/run/some.sock"))
    assert not _observe._pairing(pairing, (None,))
    assert not _observe._pairing(frame(socket.__file__, "create_connection"), (None, ("127.0.0.1", 80)))
    assert not _observe._pairing(frame("/project/data/steps/socket.py", "_fallback_socketpair"),
                                 (None, ("127.0.0.1", 80)))  # a step's own function of that name


def _pool_methods() -> list[str]:
    """The ways of starting a pool the rule can see (DATA.md's table): a fork, and a fork server, where the
    platform has them; Windows's spawn. A spawn on Linux or macOS raises no event."""
    import multiprocessing

    have = multiprocessing.get_all_start_methods()
    wanted = ["spawn"] if os.name == "nt" else ["fork", "forkserver"]
    return [method for method in wanted if method in have]


@pytest.mark.parametrize("method", _pool_methods())
def test_a_step_that_starts_a_process_pool_is_stopped(root: Path, method: str) -> None:
    run = _run(root, "starts_a_pool", method=method)
    assert not run.succeeded
    assert "Where heavy work runs is the runner's choice, not the step's" in run.error, run.error
    assert "dask's default threads are fine" in run.error


def test_a_file_opened_for_writing_is_not_stopped(root: Path) -> None:
    run = _run(root, "writes_file")
    assert run.succeeded, run.error
    assert ("file", "data/side.txt", "write") in _seen(run)


def test_a_step_that_raises_still_records_what_it_did(root: Path) -> None:
    run = _run(root, "writes_then_raises")
    assert not run.succeeded and run.error == "RuntimeError: after writing"
    assert _seen(run) == [("file", "data/side.txt", "write")]


def test_a_stopped_step_is_listed_once(root: Path) -> None:
    run = _run(root, "opens_twice")
    assert not run.succeeded and _seen(run) == [("file", "data/extra.csv", "read")]


def test_a_file_opened_again_is_listed_once(tmp_path: Path) -> None:
    """Observing alone (nothing stopped), the same read made three times is one entry."""
    place = tmp_path / "extra.csv"
    place.write_text("a\n1\n", encoding="utf-8")
    with _observe.listening(tmp_path) as observed:
        for _ in range(3):
            open(place, encoding="utf-8").close()  # noqa: SIM115 - each open is the event under test
    assert [(s.kind, s.what, s.mode) for s in observed().seen] == [("file", "extra.csv", "read")]


def test_python_s_own_standard_library_zip_is_python_s_own(tmp_path: Path, monkeypatch) -> None:
    """``sys.path`` names the standard library as one zip (``python313.zip``) beside Python's library folder,
    whether or not it is there, and the import system looks in it: that open is Python's own, never a step's
    read (latris#372, where it showed in a step's record as a file outside the project). A zip of the same
    name anywhere else is a file like any other, noted and stopped."""
    name = f"python{sys.version_info.major}{sys.version_info.minor}.zip"
    home = tmp_path / "python"
    own, same_name = home / "lib" / name, tmp_path / "project" / "data" / name
    for archive in (own, same_name):
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.write_bytes(b"PK")
    monkeypatch.setattr(sys, "base_prefix", str(home))
    monkeypatch.setattr(sys, "base_exec_prefix", str(home))
    monkeypatch.setattr(sys, "path", [*sys.path, str(own), str(same_name)])
    with _observe.listening(tmp_path / "project") as observed:
        open(own, "rb").close()  # noqa: SIM115 - each open is the event under test
        open(same_name, "rb").close()  # noqa: SIM115
    assert [s.what for s in observed().seen] == [f"data/{name}"]
    with _observe.listening(tmp_path / "project", step="peeks") as listener:
        open(own, "rb").close()  # noqa: SIM115
        with pytest.raises(_observe.StepStopped):
            open(same_name, "rb").close()  # noqa: SIM115
    assert listener.stopped is not None and name in listener.stopped


def test_a_file_read_inside_a_child_process_is_not_seen(tmp_path: Path) -> None:
    """DATA.md's measured table: "a file read inside a child process | no". Observed alone, so the child runs."""
    place = tmp_path / "extra.csv"
    place.write_text("a\n1\n", encoding="utf-8")
    with _observe.listening(tmp_path) as observed:
        subprocess.run([sys.executable, "-c", "import sys; open(sys.argv[1]).read()", str(place)], check=True)
    seen = [(s.kind, s.what) for s in observed().seen]
    assert any(kind == "process" for kind, _ in seen), seen
    assert not [what for kind, what in seen if kind == "file" and what.endswith("extra.csv")], seen


def test_the_steps_before_a_stopped_step_keep_their_records(root: Path) -> None:
    recipes.create_recipe("two", datasets={"rain": "rain"}, outputs=["second"], root=root, steps=[
        {"name": "first", "run": "steps/reach.py:only_inputs", "inputs": {"table": "rain"}},
        {"name": "second", "run": "steps/reach.py:opens_csv", "inputs": {"table": "first"}},
        {"name": "third", "run": "steps/reach.py:only_inputs", "inputs": {"table": "second"}},
    ])
    outcome, _ = recipes.run("two", output=None, fresh=True, root=root)
    assert [(r.step, r.succeeded) for r in outcome.runs] == [("first", True), ("second", False)]
    assert outcome.runs[0].stored_as and outcome.runs[1].error.startswith("Step `second` opened `data/extra.csv`.")
    stored = [r for r in iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl) if r.recipe == "two"]
    assert [(r.step, r.succeeded) for r in stored] == [("first", True), ("second", False)]


def test_a_library_that_starts_a_process_while_its_module_loads_is_not_stopped(root: Path) -> None:
    """The listener is on only while the step's function runs: its file's imports have loaded by then."""
    run = _run(root, "uses_it", file="top_import.py")
    assert run.succeeded, run.error
    assert run.observed.seen == []


def test_a_store_object_that_is_not_the_steps_own_input_is_stopped(root: Path) -> None:
    from latris.repo import store

    first = _run(root, "only_inputs")
    assert first.succeeded, first.error
    place = str(store.path(root, first.stored_as))
    # Handed the dataset, it opens another step's stored table: stopped.
    run = _run(root, "opens_object", place=place)
    assert not run.succeeded
    assert run.error == ("Step `out` opened a stored table that isn't one of its own inputs. A step reads only "
                         "what it is handed: name the step or dataset it needs under the step's `inputs:`.")
    # Handed that step's output, it may open the output's own object (a table handed over lazily is read so).
    recipes.create_recipe("own-object", datasets={"rain": "rain"}, outputs=["out"], root=root, steps=[
        {"name": "first", "run": "steps/reach.py:only_inputs", "inputs": {"table": "rain"}},
        {"name": "out", "run": "steps/reach.py:opens_object", "inputs": {"table": "first"},
         "params": {"place": place}},
    ])
    outcome, _ = recipes.run("own-object", root=root)
    assert outcome.runs[0].stored_as == first.stored_as  # the same table, so the same object
    assert outcome.runs[-1].succeeded, outcome.runs[-1].error
    # Reading what it was handed isn't a read beyond it: the record lists nothing.
    assert outcome.runs[-1].observed is not None and outcome.runs[-1].observed.seen == []


def test_a_dataset_the_step_is_handed_may_be_opened_and_no_other(root: Path, tmp_path: Path) -> None:
    from latris.operations import datasets

    paths = ProjectPaths(root)
    other_csv = tmp_path / "snow.csv"
    other_csv.write_text("station,depth\nA,1\n", encoding="utf-8")
    datasets.add_dataset(other_csv, name="snow", root=root)
    own = str(recipes._dataset_file(paths, "rain"))
    other = str(recipes._dataset_file(paths, "snow"))
    assert own != other and ".graph-tooling/store/" in Path(own).as_posix()  # each is its object in the store
    # Handed `rain`, it opens `rain`'s own object (a table read lazily is read so): it runs, and nothing is noted.
    run = _run(root, "opens_object", place=own)
    assert run.succeeded, run.error
    assert run.observed is not None and run.observed.seen == []
    # Handed `rain`, it opens `snow`'s object, which the recipe doesn't hand it: stopped, as for any stored table.
    run = _run(root, "opens_object", place=other)
    assert not run.succeeded
    assert run.error == ("Step `out` opened a stored table that isn't one of its own inputs. A step reads only "
                         "what it is handed: name the step or dataset it needs under the step's `inputs:`.")


def test_a_step_may_read_its_own_source_but_not_data_named_as_code_beside_it(root: Path) -> None:
    run = _run(root, "reads_own_source")
    assert run.succeeded, run.error
    assert run.observed is not None and run.observed.seen == []
    run = _run(root, "reads_data_beside")
    assert not run.succeeded
    assert run.error == f"Step `out` opened `data/steps/numbers_beside.py`. {TELLS} and pass it in as an input."


def test_the_steps_own_code_is_not_a_read(root: Path) -> None:
    """A helper imported while the function runs is code being loaded, not data."""
    run = _run(root, "imports_late")
    assert run.succeeded, run.error
    assert run.observed.seen == []


def test_the_listener_is_gone_after_the_run(root: Path, tmp_path: Path) -> None:
    assert not _observe.is_listening()
    _run(root, "opens_csv")
    assert not _observe.is_listening()
    _run(root, "writes_then_raises")
    assert not _observe.is_listening()
    # And nothing opened afterwards reaches a later step's record.
    (tmp_path / "later.txt").write_text("x", encoding="utf-8")
    (tmp_path / "later.txt").read_text(encoding="utf-8")
    assert _run(root, "only_inputs").observed.seen == []


def test_one_hook_serves_every_run(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Python can't remove an audit hook, so the runner adds one for the process and no more."""
    _run(root, "opens_csv")
    added: list[object] = []
    monkeypatch.setattr(sys, "addaudithook", added.append)
    _run(root, "opens_twice")
    assert added == []


def test_coverage_can_stop_after_a_step_was_observed(tmp_path: Path) -> None:
    """Coverage stopping one tracer and resuming another (as pytest-cov does at the end of a worker) raises
    audit events while it holds its own lock. A hook that let itself be traced waited on that lock forever on
    Python 3.14 with ``COVERAGE_CORE=sysmon``, and CI's coverage job ran out of time at 99%."""
    script = (
        "import pathlib, sys, coverage\n"
        "from latris.operations import _observe\n"
        "outer = coverage.Coverage(data_file=None, include=['*_observe.py']); outer.start()\n"
        "inner = coverage.Coverage(data_file=None, include=['*_observe.py']); inner.start()\n"
        "with _observe.listening(pathlib.Path(sys.argv[1])) as seen:\n"
        "    (pathlib.Path(sys.argv[1]) / 'x.txt').write_text('x', encoding='utf-8')\n"
        "inner.stop(); outer.stop()\n"
        "print([s.what for s in seen().seen])\n"
    )
    env = {**os.environ, "COVERAGE_CORE": "sysmon"}
    env.pop("COVERAGE_PROCESS_START", None)
    done = subprocess.run([sys.executable, "-c", script, str(tmp_path)], env=env, capture_output=True, text=True,
                          encoding="utf-8", timeout=60, check=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "['x.txt']"


def test_listening_clears_itself_when_the_block_raises(tmp_path: Path) -> None:
    with pytest.raises(ZeroDivisionError), _observe.listening(tmp_path):
        assert _observe.is_listening()
        1 / 0  # noqa: B018
    assert not _observe.is_listening()


def test_a_file_outside_the_project_is_written_by_its_name_alone(tmp_path: Path) -> None:
    # The founder's answer on #422: the record is committed, so no path of the machine goes into it.
    outside = tmp_path / "elsewhere" / "notes.txt"
    outside.parent.mkdir()
    outside.write_text("x", encoding="utf-8")
    project = tmp_path / "proj"
    project.mkdir()
    (project / "notes.txt").write_text("y", encoding="utf-8")
    with _observe.listening(project) as observed:
        outside.read_text(encoding="utf-8")
        (project / "notes.txt").read_text(encoding="utf-8")
    seen = observed().seen
    assert [(s.kind, s.what, s.mode, s.outside) for s in seen] == [
        ("file", "notes.txt", "read", True), ("file", "notes.txt", "read", False)]
    assert all(tmp_path.name not in s.what and "elsewhere" not in s.what for s in seen)


def test_two_files_outside_the_project_with_one_name_are_one_entry(tmp_path: Path) -> None:
    # Accepted on #422: they can't be told apart in the record.
    project = tmp_path / "proj"
    project.mkdir()
    for folder in ("a", "b"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "x.csv").write_text("1", encoding="utf-8")
    with _observe.listening(project) as observed:
        for folder in ("a", "b"):
            (tmp_path / folder / "x.csv").read_text(encoding="utf-8")
    assert [(s.what, s.outside) for s in observed().seen] == [("x.csv", True)]


def test_beyond_the_limit_things_are_counted_not_listed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_observe, "LIMIT", 3)
    for i in range(5):
        (tmp_path / f"f{i}.txt").write_text("x", encoding="utf-8")
    with _observe.listening(tmp_path) as observed:
        for i in range(5):
            (tmp_path / f"f{i}.txt").read_text(encoding="utf-8")
    seen = observed()
    assert len(seen.seen) == 3 and seen.more == 2


def test_beyond_the_limit_each_thing_is_still_counted_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_observe, "LIMIT", 1)
    for name in ("first", "again", "other"):
        (tmp_path / f"{name}.txt").write_text("x", encoding="utf-8")
    with _observe.listening(tmp_path) as observed:
        (tmp_path / "first.txt").read_text(encoding="utf-8")
        for _ in range(10):
            (tmp_path / "again.txt").read_text(encoding="utf-8")
        (tmp_path / "other.txt").read_text(encoding="utf-8")
        (tmp_path / "first.txt").read_text(encoding="utf-8")  # listed already: not one more
    seen = observed()
    assert [s.what for s in seen.seen] == ["first.txt"] and seen.more == 2


def test_a_hook_that_cannot_read_an_event_drops_it(tmp_path: Path) -> None:
    """Raising inside an audit hook would stop the call it was told about."""
    with _observe.listening(tmp_path) as observed:
        sys.audit("open")  # no arguments at all
        sys.audit("socket.connect", None)
        sys.audit("subprocess.Popen")
    assert [s.kind for s in observed().seen] == ["network", "process"]


def test_events_are_read_as_what_they_say(tmp_path: Path) -> None:
    """The events themselves, raised by hand: nothing is opened, started or connected to."""
    with _observe.listening(tmp_path) as observed:
        sys.audit("open", str(tmp_path / "a.txt").encode(), "r", None)  # a path in bytes, a mode and no flags
        sys.audit("open", tmp_path / "b.txt", "a+", None)
        sys.audit("open", 7, "r", 0)  # a file descriptor is no path
        sys.audit("os.system", "curl --user me:secret https://example.org")
        sys.audit("os.fork")
        sys.audit("os.spawn", 0, "/usr/bin/convert", ["convert", "a.png"], None)
        sys.audit("socket.getaddrinfo", "example.org", 443, 0, 0, 0)
        sys.audit("socket.connect", None, "/run/some.sock")
        sys.audit("import", "json", None, None, None, None)  # not something a record lists
    assert [(s.kind, s.what, s.mode) for s in observed().seen] == [
        ("file", "a.txt", "read"),
        ("file", "b.txt", "write"),
        ("process", "curl", None),
        ("process", "(a copy of this process)", None),
        ("process", "/usr/bin/convert", None),
        ("network", "example.org:443", None),
        ("network", "/run/some.sock", None),
    ]


def test_a_process_started_on_windows_is_named_by_its_command_line(tmp_path: Path) -> None:
    """On Windows ``subprocess.Popen``'s event names no program unless the caller gave ``executable``, and
    its arguments are one command line (#441). Raised by hand, so every machine checks it."""
    with _observe.listening(tmp_path) as observed:
        sys.audit("subprocess.Popen", None, r'"C:\Program Files\Python\python.exe" -c "secret"', None, None)
        sys.audit("subprocess.Popen", None, r"C:\py\python.exe -c secret", None, None)
        sys.audit("subprocess.Popen", r"C:\tools\given.exe", "given.exe --password secret", None, None)
        sys.audit("subprocess.Popen", None, "", None, None)
    assert [(s.kind, s.what) for s in observed().seen] == [
        ("process", r"C:\Program Files\Python\python.exe"),
        ("process", r"C:\py\python.exe"),
        ("process", r"C:\tools\given.exe"),
        ("process", "(a process)"),
    ]


def test_a_program_path_with_a_space_is_kept_whole_and_no_argument_comes_with_it(tmp_path: Path) -> None:
    """A path argument is the program's path whatever it holds; a command line gives only its program,
    even when its opening quote is never closed (#441's second review)."""
    with _observe.listening(tmp_path) as observed:
        sys.audit("subprocess.Popen", r"C:\Program Files\Python\python.exe", "python.exe -c secret", None, None)
        sys.audit("subprocess.Popen", "/opt/my tools/run", ["/opt/my tools/run", "--token", "secret"], None, None)
        sys.audit("os.exec", "/opt/other tools/go", ["go", "secret"], None)
        sys.audit("os.system", '"/opt/quoted tools/sh" -c "echo secret"')
        sys.audit("os.system", "'/opt/single quoted/sh' -c 'echo secret'")
        sys.audit("os.system", '"unclosed.exe -c secret')
        sys.audit("os.system", '"" secret')
    seen = [(s.kind, s.what) for s in observed().seen]
    assert seen == [
        ("process", r"C:\Program Files\Python\python.exe"),
        ("process", "/opt/my tools/run"),
        ("process", "/opt/other tools/go"),
        ("process", "/opt/quoted tools/sh"),
        ("process", "/opt/single quoted/sh"),
        ("process", "unclosed.exe"),
        ("process", "(a process)"),  # an empty quoted program names none
    ]
    assert not [what for _, what in seen if "secret" in what]


@pytest.mark.skipif(os.name == "nt", reason="Linux and macOS: Windows hands a command line (the test above)")
def test_a_program_path_given_as_one_string_is_kept_whole(tmp_path: Path) -> None:
    """``subprocess.Popen("/opt/my tools/run")`` names a program, not a command line: on Linux and macOS
    Python's own event gives it first, whole, with the arguments as a list (#441's second review)."""
    place = tmp_path / "my tools" / "run"
    with _observe.listening(tmp_path) as observed, pytest.raises(OSError):
        subprocess.Popen(str(place))  # no such program: the event comes first, then the error
    assert [(s.kind, s.what) for s in observed().seen] == [("process", str(place))]


def test_pythons_own_files_and_devices_are_not_reads(tmp_path: Path) -> None:
    import os

    with _observe.listening(tmp_path) as observed:
        sys.audit("open", os.__file__, "r", os.O_RDONLY)
        sys.audit("open", str(Path(os.__file__).parent / "encodings" / "aliases.txt"), "r", os.O_RDONLY)
        if os.name == "posix":
            sys.audit("open", "/dev/null", "w", os.O_WRONLY)
            sys.audit("open", "/proc/cpuinfo", "r", os.O_RDONLY)
    assert observed().seen == []


def test_a_module_the_import_system_loads_is_not_a_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Code being loaded is told by who opened it (the import system), not by the file's name."""
    import importlib

    name = f"loaded_{os.getpid()}_{id(tmp_path)}"
    (tmp_path / "lib").mkdir()
    (tmp_path / "lib" / f"{name}.py").write_text("X = 1\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path / "lib"))
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    with _stopping(tmp_path) as observed:
        importlib.import_module(name)
    try:
        assert observed.stopped is None
        assert observed().seen == [], observed().seen
    finally:
        sys.modules.pop(name, None)


def test_data_in_a_code_file_or_a_bytecode_folder_is_a_read(tmp_path: Path) -> None:
    """Named like code, but opened by the step rather than loaded: stopped, as any file it wasn't handed."""
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "secret.py").write_text("a,b\n1,2\n", encoding="utf-8")
    (tmp_path / "__pycache__").mkdir()
    (tmp_path / "__pycache__" / "table.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    for place, shown in ((tmp_path / "data" / "secret.py", "data/secret.py"),
                         (tmp_path / "__pycache__" / "table.csv", "__pycache__/table.csv")):
        with _stopping(tmp_path), pytest.raises(_observe.StepStopped) as stopped:
            open(place, encoding="utf-8").close()  # noqa: SIM115 - the open is the event under test
        assert str(stopped.value).startswith(f"Step `s` opened `{shown}`.")
    with _observe.listening(tmp_path) as observed:
        open(tmp_path / "data" / "secret.py", encoding="utf-8").close()  # noqa: SIM115
    assert [(s.kind, s.what) for s in observed().seen] == [("file", "data/secret.py")]


def test_data_in_a_code_file_of_the_steps_folder_is_a_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the source of a module that is loaded is code: a `.py` file of data beside the steps is a read."""
    import types

    steps = ProjectPaths(tmp_path).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "secret.py").write_text("a,b\n1,2\n", encoding="utf-8")
    (steps / "code.py").write_text("x = 1\n", encoding="utf-8")
    with _stopping(tmp_path), pytest.raises(_observe.StepStopped) as stopped:
        open(steps / "secret.py", encoding="utf-8").close()  # noqa: SIM115 - the open is the event under test
    assert str(stopped.value).startswith("Step `s` opened `data/steps/secret.py`.")
    code = types.ModuleType("code_loaded_for_this_test")
    code.__file__ = str(steps / "code.py")
    monkeypatch.setitem(sys.modules, code.__name__, code)
    with _stopping(tmp_path) as observed:
        open(steps / "code.py", encoding="utf-8").close()  # noqa: SIM115 - a warning quoting a line reads so
    assert observed.stopped is None and observed().seen == []


def test_a_file_the_step_failed_to_empty_is_still_a_read(tmp_path: Path) -> None:
    """The hook hears an open before it is made: an open to empty a file that fails (a file it may not
    write) leaves the file as it was, and reading it after is reading what was there."""
    (tmp_path / "there.csv").write_text("a\n1\n", encoding="utf-8")
    with _stopping(tmp_path), pytest.raises(_observe.StepStopped) as stopped:
        sys.audit("open", str(tmp_path / "there.csv"), "w", None)  # heard; the open itself never happens
        open(tmp_path / "there.csv", encoding="utf-8").close()  # noqa: SIM115 - the open is the event under test
    assert str(stopped.value).startswith("Step `s` opened `there.csv`.")
    # Emptied for real, what it holds is the step's own.
    with _stopping(tmp_path) as observed:
        (tmp_path / "there.csv").write_text("b\n2\n", encoding="utf-8")
        assert (tmp_path / "there.csv").read_text(encoding="utf-8") == "b\n2\n"
    assert observed.stopped is None


def test_only_public_certificates_are_shared_data(tmp_path: Path) -> None:
    """Private keys live beside certificates: only the certificate folders are the system's shared data."""
    listener = _observe._Listener(tmp_path, step="s")
    for place in ("/etc/ssl/private/server.key", "/etc/pki/tls/private/server.key", "/etc/ssl/openssl.cnf"):
        assert listener._file(place) is not None, place
    for place in ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"):
        assert listener._file(place) is None, place


def test_two_steps_are_never_observed_at_once(tmp_path: Path) -> None:
    with _observe.listening(tmp_path), pytest.raises(RuntimeError), _observe.listening(tmp_path):
        pass
    assert not _observe.is_listening()


def _stopping(root: Path, **kwargs):
    return _observe.listening(root, step="s", **kwargs)


def test_what_a_step_may_not_do_is_stopped_on_the_event(tmp_path: Path) -> None:
    """The events themselves, raised by hand: the hook raises on them, so the call they announce isn't made."""
    (tmp_path / "there.csv").write_text("a\n1\n", encoding="utf-8")
    cases = [
        (("open", str(tmp_path / "there.csv"), "r", os.O_RDONLY), "Step `s` opened `there.csv`."),
        (("open", str(tmp_path / "there.csv"), "a+", None), "Step `s` opened `there.csv`."),
        (("subprocess.Popen", ["/usr/bin/curl", "--user", "me:secret"], None, None, None), "(`curl`)"),
        (("os.system", "curl --user me:secret https://example.org"), "(`curl`)"),
        (("os.posix_spawn", "/usr/bin/convert", [], None), "(`convert`)"),
        (("os.spawn", 0, "/usr/bin/convert", [], None), "(`convert`)"),
        (("_winapi.CreateProcess", None, "convert.exe a.png", None), "(`convert.exe`)"),
        # Windows's shape (#441): no program given, so it is the command line's first (quoted) part.
        (("subprocess.Popen", None, '"C:/Program Files/Python/python.exe" -c "secret"', None, None), "(`python.exe`)"),
        (("_winapi.CreateProcess", None, '"C:/Program Files/Python/python.exe" -c secret', None), "(`python.exe`)"),
        (("os.fork",), "started a copy of itself (a process pool, say)"),
        (("socket.connect", None, ("example.org", 443)), "connected to `example.org:443`"),
        (("socket.sendto", None, ("10.0.0.1", 53)), "connected to `10.0.0.1:53`"),
        (("socket.connect", None, "/tmp/pymp-abc/listener-x"), "started a process pool"),
    ]
    for event, says in cases:
        with _stopping(tmp_path) as observed, pytest.raises(_observe.StepStopped) as stopped:
            sys.audit(*event)
        assert says in str(stopped.value), (event, str(stopped.value))
        assert observed.stopped == str(stopped.value)
        assert "secret" not in str(stopped.value)


def test_what_a_step_may_do_is_not_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import types

    (tmp_path / "there.csv").write_text("a\n1\n", encoding="utf-8")
    steps = ProjectPaths(tmp_path).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "helper.py").write_text("x = 1\n", encoding="utf-8")
    helper = types.ModuleType("helper_loaded_for_this_test")
    helper.__file__ = str(steps / "helper.py")
    monkeypatch.setitem(sys.modules, helper.__name__, helper)  # a step's helper, loaded
    with _stopping(tmp_path) as observed:
        sys.audit("open", str(tmp_path / "new.csv"), "w", None)  # writing
        sys.audit("open", str(tmp_path / "new.csv"), "r", None)  # and reading back what it wrote
        sys.audit("open", str(tmp_path / "there.csv"), "a", None)  # appending reads nothing
        sys.audit("open", str(tmp_path / "missing.csv"), "r", None)  # nothing there to read
        sys.audit("open", str(steps / "helper.py"), "r", None)  # a step's code, read as text (a warning's line)
        sys.audit("open", os.__file__, "r", os.O_RDONLY)  # Python's own
        sys.audit("open", 7, "r", 0)  # a file descriptor
        sys.audit("open", str(tmp_path), None, os.O_RDONLY)  # a folder
        sys.audit("open")  # an event that can't be read lets the call go ahead
        sys.audit("socket.connect")
        sys.audit("import", "json", None, None, None, None)
    assert observed.stopped is None


@pytest.mark.parametrize(("event", "args", "name"), [
    ("socket.getaddrinfo", ("example.org", 443, 0, 0, 0), "example.org:443"),
    ("socket.gethostbyname", ("example.org",), "example.org"),
    ("socket.gethostbyaddr", ("192.0.2.1",), "192.0.2.1"),
])
def test_looking_a_name_up_is_reaching_for_the_network(tmp_path: Path, event: str, args: tuple, name: str) -> None:
    """A look-up asks the network, and hands the step what it answered: stopped like a connection."""
    with _stopping(tmp_path) as observed, pytest.raises(_observe.StepStopped):
        sys.audit(event, *args)
    assert observed.stopped == (f"Step `s` looked up `{name}` on the network. A step reads only what it is handed: "
                                "fetch the data before the run, add it under `datasets:` at the top of the recipe and "
                                "pass it in as an input.")


def test_a_relative_name_is_stopped_whatever_is_at_it_where_the_step_runs(tmp_path: Path,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """The open event names a file as it was asked for, not the folder a relative name was opened in
    (``dir_fd``), so which file a relative name reads can't be told: a read by one is stopped, even of a file
    the step made where it runs. Writing by one, emptying, and opening a folder by its flags are not reads."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "here.csv").write_text("a\n1\n", encoding="utf-8")
    relative = ("Step `s` opened `{}` by a name relative to a folder, so which file it read can't be told. A step "
                "reads only what it is handed: add it under `datasets:` at the top of the recipe and pass it in as "
                "an input. A scratch file goes in a temporary folder (`tempfile`), named in full.")
    for name, mode, flags in (("here.csv", "r", None), ("elsewhere.csv", None, os.O_RDONLY),
                              ("made.csv", "r", None)):
        with _stopping(tmp_path) as observed:
            sys.audit("open", "made.csv", None, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)  # writing is not stopped
            sys.audit("open", "made.csv", "w+", None)  # nor emptying it to read back
            if hasattr(os, "O_DIRECTORY"):
                sys.audit("open", "sub", None, os.O_RDONLY | os.O_DIRECTORY)  # only a folder can be opened so
            with pytest.raises(_observe.StepStopped):
                sys.audit("open", name, mode, flags)
        assert observed.stopped == relative.format(name)


def test_a_relative_name_is_named_by_its_file_name_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The record is committed: a relative name's folders (a user's name, say) aren't put in it."""
    monkeypatch.chdir(tmp_path)
    with _stopping(tmp_path) as observed, pytest.raises(_observe.StepStopped):
        sys.audit("open", "../../Users/someone/private/missing.csv", "r", None)
    assert observed.stopped is not None
    assert "`missing.csv`" in observed.stopped and "someone" not in observed.stopped


def test_a_stopped_relative_name_leaves_its_folders_out_of_the_record(root: Path) -> None:
    run = _run(root, "opens_a_relative_path", name="../../someone/private/missing.csv")
    assert not run.succeeded
    assert run.error is not None and run.error.startswith("Step `out` opened `missing.csv` by a name relative")
    stored = list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl))[-1]  # its settings hold the name
    assert stored.error == run.error and "someone" not in (stored.error or "")
    assert stored.observed is not None and all("someone" not in seen.what for seen in stored.observed.seen)


@pytest.mark.skipif(os.open not in os.supports_dir_fd, reason="this system's os.open takes no folder")
@pytest.mark.parametrize("function", ["opens_beside_a_folder", "opens_beside_a_folder_by_a_name_it_made"])
def test_a_file_opened_in_a_folder_the_step_opened_is_stopped(root: Path, function: str, tmp_path: Path,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    """Whether or not the same name is a file the step made where it runs: the open reads the project's."""
    monkeypatch.chdir(tmp_path)  # where the step makes its own `extra.csv`
    run = _run(root, function)
    assert not run.succeeded
    assert run.error is not None
    assert run.error.startswith("Step `out` opened `extra.csv` by a name relative to a folder"), run.error


def test_a_step_that_looks_a_name_up_is_stopped(root: Path) -> None:
    run = _run(root, "looks_up")
    assert not run.succeeded
    assert run.error is not None and run.error.startswith("Step `out` looked up `localhost:80` on the network."), \
        run.error


def test_a_file_appended_to_and_read_back_is_still_a_read(tmp_path: Path) -> None:
    """Only what the step made itself (created, or emptied) may be read back: appending to a file that was
    there is no way round the rule."""
    (tmp_path / "there.csv").write_text("a\n1\n", encoding="utf-8")
    with _stopping(tmp_path), pytest.raises(_observe.StepStopped):
        sys.audit("open", str(tmp_path / "there.csv"), "a", None)
        sys.audit("open", str(tmp_path / "there.csv"), "r", None)


def test_flags_say_what_an_open_reads(tmp_path: Path) -> None:
    (tmp_path / "there.csv").write_text("a\n1\n", encoding="utf-8")
    there = str(tmp_path / "there.csv")
    with _stopping(tmp_path) as observed:
        sys.audit("open", there, None, os.O_WRONLY | os.O_APPEND)
        sys.audit("open", str(tmp_path / "made.bin"), None, os.O_RDWR | os.O_CREAT | os.O_EXCL)
        sys.audit("open", str(tmp_path / "made.bin"), None, os.O_RDONLY)
    assert observed.stopped is None
    with _stopping(tmp_path), pytest.raises(_observe.StepStopped):
        sys.audit("open", there, None, os.O_RDWR)


def test_systems_shared_data_is_not_stopped(tmp_path: Path) -> None:
    import ssl
    import zoneinfo

    places = [Path(p) / "UTC" for p in zoneinfo.TZPATH]
    found = ssl.get_default_verify_paths()
    places += [Path(p) for p in (found.cafile, found.openssl_cafile) if p]
    if os.name != "nt":  # the Unix places; on Windows a name like `\\etc\\localtime` has no drive, so isn't absolute
        places += [Path("/etc/localtime"), Path("/usr/share/locale/locale.alias"), Path("/etc/mime.types")]
    with _stopping(tmp_path) as observed:
        for place in places:
            sys.audit("open", str(place), "r", os.O_RDONLY)
    assert observed.stopped is None


@pytest.mark.skipif(not Path("/proc/self/environ").exists(), reason="a Linux kernel view")
def test_the_processs_own_kernel_files_are_stopped(tmp_path: Path) -> None:
    """Only the few device and kernel files that say what the machine is are let through, not all of /proc:
    this process's environment is data a step wasn't handed."""
    for place in ("/proc/self/environ", "/proc/self/cmdline"):
        with _stopping(tmp_path), pytest.raises(_observe.StepStopped) as stopped:
            sys.audit("open", place, "r", os.O_RDONLY)
        assert str(stopped.value).startswith("Step `s` opened `")
    with _stopping(tmp_path) as observed:
        for place in ("/proc/cpuinfo", "/proc/self/status", "/sys/fs/cgroup/cpu.max", "/dev/null"):
            sys.audit("open", place, "r", os.O_RDONLY)
    assert observed.stopped is None


def test_only_the_steps_own_store_objects_may_be_opened(tmp_path: Path) -> None:
    store = tmp_path / ".graph-tooling" / "store" / "objects"
    store.mkdir(parents=True)
    own, other = store / "aa11", store / "bb22"
    for place in (own, other):
        place.write_bytes(b"x")
    with _stopping(tmp_path, allowed=(own,), store=store.parent) as observed:
        sys.audit("open", str(own), "rb", os.O_RDONLY)
    assert observed.stopped is None and observed().seen == []
    with _stopping(tmp_path, allowed=(own,), store=store.parent), pytest.raises(_observe.StepStopped) as stopped:
        sys.audit("open", str(other), "rb", os.O_RDONLY)
    assert "a stored table that isn't one of its own inputs" in str(stopped.value)


def test_the_first_reason_is_kept(tmp_path: Path) -> None:
    (tmp_path / "a.csv").write_text("1", encoding="utf-8")
    with _stopping(tmp_path) as observed:
        for event in (("open", str(tmp_path / "a.csv"), "r", None), ("os.fork",)):
            with pytest.raises(_observe.StepStopped):
                sys.audit(*event)
    assert observed.stopped.startswith("Step `s` opened `a.csv`.")


def test_a_reason_that_cannot_be_worked_out_lets_the_call_go_ahead(tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*_args):
        raise ValueError("can't tell")

    with _stopping(tmp_path) as observed:
        monkeypatch.setattr(observed, "_refusal", broken)
        sys.audit("os.fork")
    assert observed.stopped is None


def test_observing_alone_stops_nothing(tmp_path: Path) -> None:
    (tmp_path / "a.csv").write_text("1", encoding="utf-8")
    with _observe.listening(tmp_path) as observed:
        sys.audit("open", str(tmp_path / "a.csv"), "r", None)
        sys.audit("os.fork")
    assert observed.stopped is None and len(observed().seen) == 2
