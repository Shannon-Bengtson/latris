"""What the runner saw a step read (#362; docs/engineering/DATA.md → "What a step read: observed, not
guaranteed"). The table there of what is and isn't seen is measured here."""

from __future__ import annotations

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


def writes_file(table):
    (HERE.parent / "side.txt").write_text("left behind", encoding="utf-8")
    return table


def opens_then_raises(table):
    open(EXTRA, encoding="utf-8").close()
    raise RuntimeError("after reading")


def opens_twice(table):
    for _ in range(3):
        open(EXTRA, encoding="utf-8").close()
    return table


def imports_late(table):
    import helper_beside
    return helper_beside.same(table)
'''

HELPER = "def same(table):\n    return table\n"


def _base(base: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How wet is each station?")
    csv = base / "rain.csv"
    csv.write_text(RAIN, encoding="utf-8")
    datasets.upload_dataset(csv, name="rain", root=root)
    paths = ProjectPaths(root)
    paths.data_steps_dir.mkdir(parents=True)
    (paths.data_steps_dir / "reach.py").write_text(STEPS, encoding="utf-8")
    (paths.data_steps_dir / "helper_beside.py").write_text(HELPER, encoding="utf-8")
    (paths.data_dir / "extra.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (paths.data_dir / "numbers.txt").write_text("1 2\n3 4\n", encoding="utf-8")
    pd.DataFrame({"a": [1, 2]}).to_parquet(paths.data_dir / "extra.parquet")
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def _run(root: Path, function: str, **params) -> StepRun:
    name = function.replace("_", "-")
    recipes.create_recipe(name, datasets={"rain": "rain"}, outputs=["out"], root=root, steps=[
        {"name": "out", "run": f"steps/reach.py:{function}", "inputs": {"table": "rain"}, "params": params},
    ])
    outcome, _ = recipes.run(name, root=root)
    return outcome.runs[-1]


def _seen(run: StepRun) -> list[tuple[str, str, str | None]]:
    assert run.observed is not None
    return [(s.kind, s.what, s.mode) for s in run.observed.seen]


def test_a_step_that_reads_only_its_inputs_records_nothing(root: Path) -> None:
    run = _run(root, "only_inputs")
    assert run.succeeded, run.error
    assert run.observed is not None and run.observed.seen == [] and run.observed.more == 0
    assert run.isolated is False


def test_a_step_that_opens_an_undeclared_csv_has_it_in_its_record(root: Path) -> None:
    run = _run(root, "opens_csv")
    assert run.succeeded, run.error
    assert _seen(run) == [("file", "data/extra.csv", "read")]
    # The record on disk says it too, with the sentence a report prints.
    stored = list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl))[-1]
    assert [(s.kind, s.what) for s in stored.observed.seen] == [("file", "data/extra.csv")]
    assert stored.observed.note == OBSERVED_NOTE
    assert "compiled libraries" in OBSERVED_NOTE and "child processes" in OBSERVED_NOTE


@pytest.mark.parametrize(("function", "file"), [
    ("reads_csv_with_pandas", "data/extra.csv"),
    ("loads_with_numpy", "data/numbers.txt"),
])
def test_reads_through_pandas_csv_and_numpy_are_seen(root: Path, function: str, file: str) -> None:
    run = _run(root, function)
    assert run.succeeded, run.error
    assert ("file", file, "read") in _seen(run)


def test_a_parquet_read_through_pyarrow_is_not_seen(root: Path) -> None:
    """DATA.md's table: pyarrow opens the file in compiled code, which raises no audit event. If this
    starts failing, pyarrow has changed and the table (and the note) can say more."""
    run = _run(root, "reads_parquet")
    assert run.succeeded, run.error
    assert not [s for s in run.observed.seen if "extra.parquet" in s.what]


def test_a_started_process_is_seen_and_what_it_read_is_not(root: Path) -> None:
    run = _run(root, "child_reads")
    assert run.succeeded, run.error
    seen = _seen(run)
    assert [kind for kind, _, _ in seen if kind == "process"], seen
    assert any(Path(what).name == Path(sys.executable).name for kind, what, _ in seen if kind == "process"), seen
    assert not [what for kind, what, _ in seen if kind == "file" and what.endswith("extra.csv")]
    # The program is recorded without its arguments: a command line can carry a secret.
    assert not [what for _, what, _ in seen if "sys.argv" in what]


def test_a_network_connection_is_seen(root: Path) -> None:
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        run = _run(root, "connects", port=port)
    assert run.succeeded, run.error
    assert ("network", f"127.0.0.1:{port}", None) in _seen(run)


def test_a_file_opened_for_writing_says_so(root: Path) -> None:
    run = _run(root, "writes_file")
    assert ("file", "data/side.txt", "write") in _seen(run)


def test_a_step_that_raises_still_records_what_it_read(root: Path) -> None:
    run = _run(root, "opens_then_raises")
    assert not run.succeeded and "after reading" in (run.error or "")
    assert _seen(run) == [("file", "data/extra.csv", "read")]


def test_each_thing_is_listed_once(root: Path) -> None:
    assert _seen(_run(root, "opens_twice")) == [("file", "data/extra.csv", "read")]


def test_the_steps_own_code_is_not_a_read(root: Path) -> None:
    """A helper imported while the function runs is code being loaded, not data."""
    run = _run(root, "imports_late")
    assert run.succeeded, run.error
    assert run.observed.seen == []


def test_the_listener_is_gone_after_the_run(root: Path, tmp_path: Path) -> None:
    assert not _observe.is_listening()
    _run(root, "opens_csv")
    assert not _observe.is_listening()
    _run(root, "opens_then_raises")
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
        sys.audit("os.system", '"unclosed.exe -c secret')
        sys.audit("os.system", '"" secret')
    seen = [(s.kind, s.what) for s in observed().seen]
    assert seen == [
        ("process", r"C:\Program Files\Python\python.exe"),
        ("process", "/opt/my tools/run"),
        ("process", "/opt/other tools/go"),
        ("process", "/opt/quoted tools/sh"),
        ("process", "unclosed.exe"),
        ("process", "(a process)"),  # an empty quoted program names none
    ]
    assert not [what for _, what in seen if "secret" in what]


def test_pythons_own_files_and_devices_are_not_reads(tmp_path: Path) -> None:
    import os

    with _observe.listening(tmp_path) as observed:
        sys.audit("open", os.__file__, "r", os.O_RDONLY)
        sys.audit("open", str(Path(os.__file__).parent / "encodings" / "aliases.txt"), "r", os.O_RDONLY)
        sys.audit("open", str(tmp_path / "__pycache__" / "x.bin"), "r", os.O_RDONLY)
        sys.audit("open", str(tmp_path / "helper.py"), "r", os.O_RDONLY)
        if os.name == "posix":
            sys.audit("open", "/dev/null", "w", os.O_WRONLY)
            sys.audit("open", "/proc/cpuinfo", "r", os.O_RDONLY)
    assert observed().seen == []


def test_two_steps_are_never_observed_at_once(tmp_path: Path) -> None:
    with _observe.listening(tmp_path), pytest.raises(RuntimeError), _observe.listening(tmp_path):
        pass
    assert not _observe.is_listening()
