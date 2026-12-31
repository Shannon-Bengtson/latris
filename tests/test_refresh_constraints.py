"""``scripts/refresh_constraints.py``, run against a made-up index (#545).

The index is a folder of small wheels this file writes, and the project a ``pyproject.toml`` with ranges
over them; nothing is fetched. The script's resolver (uv) is the real one: what is tested is what the
weekly refresh runs. Held here: a refresh pins the newest version each range allows, for every Python and
system at once (a version only newer Pythons can use, a package only Windows needs); ``--check`` says what
would move and changes nothing; ``--keep`` pins what is new and moves nothing else; and a failure leaves
the file as it was and says why; and ``--without`` leaves out the line of a package the project pins
itself, keeps what that package needs, and is remembered by the file.
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import os
import zipfile
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "refresh_constraints", Path(__file__).resolve().parents[1] / "scripts" / "refresh_constraints.py")
assert _spec and _spec.loader
refresh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(refresh)

DAY = dt.date(2026, 12, 29)
LATER = dt.date(2027, 1, 5)


def wheel(index: Path, name: str, version: str, *, requires: tuple[str, ...] = (), python: str = "") -> None:
    """A wheel with nothing in it but what a resolver reads: its name, version and requirements."""
    info = f"{name}-{version}.dist-info"
    metadata = [f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"]
    metadata += [f"Requires-Python: {python}\n"] if python else []
    metadata += [f"Requires-Dist: {req}\n" for req in requires]
    index.mkdir(exist_ok=True)
    with zipfile.ZipFile(index / f"{name}-{version}-py3-none-any.whl", "w") as zf:
        zf.writestr(f"{info}/METADATA", "".join(metadata))
        zf.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        zf.writestr(f"{info}/RECORD", "")


def pyproject(project: Path, *, dependencies: str = '"alpha>=1,<3"') -> None:
    project.mkdir(exist_ok=True)
    (project / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["builder>=1"]\n'
        '[project]\nname = "made-up"\nversion = "1"\nrequires-python = ">=3.11"\n'
        f"dependencies = [{dependencies}]\n"
        '[project.optional-dependencies]\ndev = ["beta>=1"]\nunused = ["delta"]\n', encoding="utf-8")


@pytest.fixture
def made_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # noqa: ANN201
    """A project, an index, and the script run on them: ``run("--check")`` gives the exit code."""
    if refresh.find_uv() is None:
        # CI's test job installs uv for this test and says so (ci.yml, LATRIS_TEST_NEEDS_UV), so there a
        # missing uv is a failure. Anywhere else the suite runs without uv (a person's machine, another
        # workflow), the script can't run either, and these are skipped.
        assert not os.environ.get("LATRIS_TEST_NEEDS_UV"), "uv isn't installed, so the refresh script can't be tested"
        pytest.skip("uv isn't installed (`pip install uv`)")
    index, project = tmp_path / "index", tmp_path / "project"
    wheel(index, "alpha", "1.0")
    wheel(index, "alpha", "1.5")
    wheel(index, "alpha", "2.0", python=">=3.12")  # newest in range, for newer Pythons only
    wheel(index, "alpha", "3.0")                   # outside the project's range
    wheel(index, "beta", "1.0")
    wheel(index, "beta", "1.1", requires=("gamma>=1; sys_platform == 'win32'",))
    wheel(index, "gamma", "1.0")
    wheel(index, "delta", "1.0")
    wheel(index, "builder", "1.0")
    wheel(index, "builder", "1.1", requires=("helper",))  # what builds the project, and what that needs
    wheel(index, "helper", "1.0")
    wheel(index, "tool", "0.1")
    wheel(index, "tool", "0.2")
    pyproject(project)
    monkeypatch.setattr(refresh, "today", lambda: DAY)
    monkeypatch.setenv("UV_NO_CACHE", "1")

    def run(*args: str) -> int:
        return refresh.main(["--project", str(project), "--no-index", "--find-links", str(index), *args])

    run.index, run.project = index, project  # type: ignore[attr-defined]
    run.file = project / ".github" / "ci-constraints.txt"  # type: ignore[attr-defined]
    return run


def pins(path: Path) -> list[str]:
    return list(refresh.parse(path.read_text(encoding="utf-8")).pins)


def test_a_refresh_pins_the_newest_each_range_allows_for_every_python_and_system(made_up, capsys) -> None:  # noqa: ANN001
    assert made_up("--extra", "dev", "--also", "tool") == 0
    assert pins(made_up.file) == [
        "alpha==1.5 ; python_full_version < '3.12'",
        "alpha==2.0 ; python_full_version >= '3.12'",
        "beta==1.1",
        "builder==1.1",
        "gamma==1.0 ; sys_platform == 'win32'",
        "helper==1.0",
        "tool==0.2",
    ]
    found = refresh.parse(made_up.file.read_text(encoding="utf-8"))
    assert (found.refreshed, found.extras, found.also) == (DAY, ("dev",), ("tool",))
    said = capsys.readouterr().out
    assert "6 package(s) moved (7 pins)" in said
    assert "- beta: new, 1.1" in said
    assert "- alpha: new, 1.5 (where python_full_version < '3.12'), 2.0 (where python_full_version >= '3.12')" in said


def test_check_says_the_file_is_current_and_changes_nothing(made_up, capsys) -> None:  # noqa: ANN001
    made_up("--extra", "dev")
    before = made_up.file.read_bytes()
    capsys.readouterr()
    assert made_up("--check") == 0
    assert "is the newest the ranges allow (6 pins, refreshed 2026-12-29)" in capsys.readouterr().out
    assert made_up.file.read_bytes() == before


def test_check_lists_what_would_move_and_a_refresh_moves_it(made_up, capsys, monkeypatch) -> None:  # noqa: ANN001
    made_up("--extra", "dev", "--also", "tool")
    before = made_up.file.read_bytes()
    wheel(made_up.index, "beta", "1.2")  # a release, with no Windows-only need any more
    monkeypatch.setattr(refresh, "today", lambda: LATER)
    capsys.readouterr()

    assert made_up("--check") == 1
    said = capsys.readouterr().out
    assert "would move 2 package(s)" in said
    assert "- beta: 1.1 -> 1.2" in said
    assert "- gamma: no longer installed (was 1.0 (where sys_platform == 'win32'))" in said
    assert made_up.file.read_bytes() == before

    # The extras and the tool are read from the file.
    assert made_up() == 0
    assert "- beta: 1.1 -> 1.2" in capsys.readouterr().out
    assert "beta==1.2" in pins(made_up.file) and "tool==0.2" in pins(made_up.file)
    assert not any(pin.startswith("gamma") for pin in pins(made_up.file))
    assert refresh.parse(made_up.file.read_text(encoding="utf-8")).refreshed == LATER
    assert made_up("--check") == 0


def test_a_refresh_with_nothing_to_move_leaves_the_file_and_its_day(made_up, capsys, monkeypatch) -> None:  # noqa: ANN001
    made_up("--extra", "dev")
    before = made_up.file.read_bytes()
    monkeypatch.setattr(refresh, "today", lambda: LATER)
    capsys.readouterr()
    assert made_up() == 0
    assert "nothing to move" in capsys.readouterr().out
    assert made_up.file.read_bytes() == before


def test_keep_pins_a_new_dependency_and_moves_nothing_else(made_up, capsys, monkeypatch) -> None:  # noqa: ANN001
    made_up("--extra", "dev")
    wheel(made_up.index, "beta", "1.2")
    pyproject(made_up.project, dependencies='"alpha>=1,<3", "delta>=1"')
    monkeypatch.setattr(refresh, "today", lambda: LATER)
    capsys.readouterr()

    assert made_up("--keep") == 0
    assert capsys.readouterr().out.splitlines()[1:] == ["- delta: new, 1.0"]
    assert "delta==1.0" in pins(made_up.file)
    assert "beta==1.1" in pins(made_up.file)  # 1.2 is out, and it stays
    # The day is when the newest versions were last asked for, which --keep doesn't do.
    assert refresh.parse(made_up.file.read_text(encoding="utf-8")).refreshed == DAY
    assert made_up("--check") == 1  # and the check still says beta would move


def test_keep_moves_a_pin_its_range_no_longer_allows(made_up) -> None:  # noqa: ANN001
    made_up("--extra", "dev")
    pyproject(made_up.project, dependencies='"alpha>=1,<1.5"')
    assert made_up("--keep") == 0
    assert pins(made_up.file)[0] == "alpha==1.0"
    assert "beta==1.1" in pins(made_up.file)


def test_ranges_nothing_satisfies_leave_the_file_and_say_why(made_up, capsys) -> None:  # noqa: ANN001
    made_up("--extra", "dev")
    before = made_up.file.read_bytes()
    pyproject(made_up.project, dependencies='"alpha>=1,<3", "epsilon"')
    capsys.readouterr()
    for args in ((), ("--check",), ("--keep",)):
        assert made_up(*args) == 2
        said = capsys.readouterr()
        assert "the versions couldn't be resolved" in said.err and "epsilon" in said.err
        assert said.out == ""
        assert made_up.file.read_bytes() == before


def test_check_without_a_file_says_to_write_it(made_up, capsys) -> None:  # noqa: ANN001
    assert made_up("--check", "--extra", "dev") == 2
    assert "isn't there: run this without --check" in capsys.readouterr().err
    assert not made_up.file.exists()


def test_another_file_and_project_are_named(made_up, tmp_path: Path) -> None:  # noqa: ANN001
    elsewhere = tmp_path / "elsewhere" / "pins.txt"
    assert made_up("--file", str(elsewhere), "--extra", "unused") == 0
    assert "delta==1.0" in pins(elsewhere) and "beta==1.1" not in pins(elsewhere)
    assert "builder==1.1" in pins(elsewhere)  # whatever the extras, the project is built to be installed
    assert not made_up.file.exists()


def test_a_package_the_project_pins_itself_is_left_out_and_what_it_needs_is_kept(made_up, capsys, monkeypatch) -> None:  # noqa: ANN001
    """A project that names ``core==1.0`` and follows core's releases: the file holds what core needs and
    no line for core, so the change that moves the project to ``core==1.1`` installs with the same file."""
    wheel(made_up.index, "core", "1.0", requires=("gamma>=1",))
    wheel(made_up.index, "core", "1.1", requires=("gamma>=1",))
    pyproject(made_up.project, dependencies='"alpha>=1,<3", "core==1.0"')
    assert made_up("--extra", "dev", "--without", "core") == 0
    assert "- core" not in capsys.readouterr().out
    found = refresh.parse(made_up.file.read_text(encoding="utf-8"))
    assert found.without == ("core",)
    assert "# without: core\n" in made_up.file.read_text(encoding="utf-8")
    assert not any(refresh.name_of(pin) == "core" for pin in found.pins)
    assert "gamma==1.0" in found.pins  # what core needs, on every system now, is pinned all the same

    # Left out, it would have been a line: the option is what keeps it away.
    assert made_up("--file", str(made_up.project / "with.txt"), "--extra", "dev") == 0
    assert "core==1.0" in pins(made_up.project / "with.txt")

    # The file remembers the name: a check, a later refresh and --keep all leave the line out.
    before = made_up.file.read_bytes()
    assert made_up("--check") == 0
    pyproject(made_up.project, dependencies='"alpha>=1,<3", "core==1.1"')  # the project moved to core's release
    assert made_up("--check") == 0  # and the file has nothing to say about it
    assert made_up("--keep") == 0
    assert made_up.file.read_bytes() == before
    wheel(made_up.index, "gamma", "1.1")
    monkeypatch.setattr(refresh, "today", lambda: LATER)
    assert made_up() == 0
    later = refresh.parse(made_up.file.read_text(encoding="utf-8"))
    assert later.without == ("core",) and "gamma==1.1" in later.pins
    assert not any(refresh.name_of(pin) == "core" for pin in later.pins)


def test_leaving_a_package_out_of_a_file_that_had_it_rewrites_the_file(made_up, capsys) -> None:  # noqa: ANN001
    assert made_up("--extra", "dev") == 0
    assert "beta==1.1" in pins(made_up.file)
    capsys.readouterr()
    assert made_up("--keep", "--without", "beta") == 0
    assert "- beta: no longer installed (was 1.1)" in capsys.readouterr().out
    found = refresh.parse(made_up.file.read_text(encoding="utf-8"))
    assert found.without == ("beta",) and not any(pin.startswith("beta") for pin in found.pins)
    assert "gamma==1.0 ; sys_platform == 'win32'" in found.pins


def test_without_uv_it_says_what_is_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys) -> None:  # noqa: ANN001
    pyproject(tmp_path)
    monkeypatch.setattr(refresh, "find_uv", lambda: None)
    assert refresh.main(["--project", str(tmp_path)]) == 2
    assert "uv isn't installed" in capsys.readouterr().err
    assert not (tmp_path / ".github").exists()


def test_what_moved_is_said_a_line_per_package() -> None:
    old = ("a==1", "b==1 ; python_full_version < '3.12'", "b==2 ; python_full_version >= '3.12'", "c==1", "D_d==1")
    new = ("a==1", "b==2", "d-d==1.1", "e==5")
    assert refresh.moved(old, new) == [
        "b: 1 (where python_full_version < '3.12'), 2 (where python_full_version >= '3.12') -> 2",
        "c: no longer installed (was 1)",
        "d-d: 1 -> 1.1",
        "e: new, 5",
    ]
    assert refresh.moved(old, old) == []


def test_a_file_someone_edited_by_hand_is_refused(tmp_path: Path, capsys) -> None:  # noqa: ANN001
    pyproject(tmp_path)
    path = tmp_path / "pins.txt"
    path.write_text("# refreshed: 2026-12-29\n# extras: dev\nalpha>=1\n", encoding="utf-8")
    assert refresh.main(["--project", str(tmp_path), "--file", str(path), "--check"]) == 2
    assert "not a pinned version: 'alpha>=1'" in capsys.readouterr().err
    path.write_text("# refreshed: yesterday\nalpha==1\n", encoding="utf-8")
    assert refresh.main(["--project", str(tmp_path), "--file", str(path), "--check"]) == 2
    assert "isn't a date" in capsys.readouterr().err


def test_the_file_reads_back_as_it_was_written() -> None:
    found = refresh.Constraints(DAY, ("server", "dev"), ("uv",), ("a==1", "b==2 ; sys_platform == 'win32'"))
    assert refresh.parse(refresh.render(found)) == found
    assert refresh.parse(refresh.render(found._replace(also=()))).also == ()
    left_out = found._replace(without=("latris",))
    assert refresh.parse(refresh.render(left_out)) == left_out
    assert "# without:" not in refresh.render(found)  # a file that leaves nothing out reads as it always did


def test_the_oldest_python_is_read_from_the_project(tmp_path: Path) -> None:
    pyproject(tmp_path)
    assert refresh.oldest_python(tmp_path) == "3.11"
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "x"\nrequires-python = "<4"\n', encoding="utf-8")
    with pytest.raises(refresh.Problem, match="no oldest version"):
        refresh.oldest_python(tmp_path)
    with pytest.raises(refresh.Problem, match="requires-python"):
        refresh.oldest_python(tmp_path / "missing")
