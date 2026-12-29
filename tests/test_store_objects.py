"""The guard on removing a store object (``tests/store_objects.py``): a test removes one through the helper,
and any other deletion of one fails on every system, as Windows would make it fail (#548)."""

from __future__ import annotations

import os
import shutil
import stat
from pathlib import Path

import pytest

from latris.repo import store
from tests import store_objects
from tests.store_objects import HandRemovalError, remove_object


@pytest.fixture
def project(empty_project_root: Path) -> Path:
    return empty_project_root


def test_the_guard_is_on_for_every_test() -> None:
    assert getattr(os.unlink, "__wrapped__", None) is not None
    assert getattr(os.remove, "__wrapped__", None) is not None


@pytest.mark.parametrize("how", ["Path.unlink", "os.remove", "os.unlink"])
def test_a_test_that_deletes_an_object_by_hand_fails_on_every_system(project: Path, how: str) -> None:
    fp = store.put_bytes(project, b"bytes " + how.encode())
    target = store.path(project, fp)
    os.chmod(target, stat.S_IRUSR | stat.S_IWUSR)  # writable, as earlier fixes made it: still refused
    with pytest.raises(HandRemovalError, match=r"store_objects\.remove_object"):
        {"Path.unlink": target.unlink, "os.remove": lambda: os.remove(target),
         "os.unlink": lambda: os.unlink(target)}[how]()
    assert store.has(project, fp)


def test_a_relative_path_is_refused_too(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fp = store.put_bytes(project, b"relative")
    monkeypatch.chdir(project)
    with pytest.raises(HandRemovalError):
        store.path(Path("."), fp).unlink()
    assert store.has(project, fp)


@pytest.mark.skipif(not Path("/proc/self/fd").is_dir(), reason="a folder's descriptor is read through /proc (Linux)")
@pytest.mark.parametrize("how", ["remove", "unlink"])
def test_a_deletion_inside_a_folder_held_open_is_refused_too(project: Path, how: str) -> None:
    fp = store.put_bytes(project, b"by descriptor " + how.encode())
    target = store.path(project, fp)
    folder = os.open(target.parent, os.O_RDONLY)
    try:
        with pytest.raises(HandRemovalError):
            getattr(os, how)(target.name, dir_fd=folder)
    finally:
        os.close(folder)
    assert store.has(project, fp)


def test_removing_a_whole_folder_is_not_by_hand(tmp_path: Path) -> None:
    """A folder's removal isn't a file deleted to play "gone": a ``TemporaryDirectory`` holding a project
    (the fake runner's) ends as always, and so does ``shutil.rmtree`` of a copy of one."""
    import tempfile

    with tempfile.TemporaryDirectory(dir=tmp_path) as held:
        fp = store.put_bytes(Path(held), b"in a temporary folder")
        assert store.has(Path(held), fp)
    assert not Path(held).exists()
    copy = tmp_path / "copy"
    copy.mkdir()
    store.put_bytes(copy, b"in a copy")
    store_objects.writable_tree(copy)  # what Windows needs before shutil.rmtree; the guard doesn't care
    shutil.rmtree(copy)
    assert not copy.exists()


def test_the_helper_removes_an_object_the_store_made_read_only(project: Path) -> None:
    fp = store.put_bytes(project, b"to go")
    assert not os.stat(store.path(project, fp)).st_mode & stat.S_IWUSR
    remove_object(project, fp)
    assert not store.has(project, fp)
    with pytest.raises(store.MissingObjectError):
        remove_object(project, fp)


def test_the_store_removing_its_own_objects_is_not_by_hand(project: Path) -> None:
    fp = store.put_bytes(project, b"x" * 100)
    assert store.trim(project, 0, removable=lambda name, size: True) == [fp]
    assert not store.has(project, fp)


def test_other_files_are_deleted_as_always(project: Path, tmp_path: Path) -> None:
    loose = tmp_path / "objects" / "ab" / ("c" * 62)  # an object's name, outside a store
    loose.parent.mkdir(parents=True)
    loose.write_bytes(b"")
    loose.unlink()
    beside = store.path(project, store.put_bytes(project, b"kept")).parent / "notes.txt"
    beside.write_text("not an object", encoding="utf-8")
    beside.unlink()


def test_is_object_names_only_a_store_object() -> None:
    name = "ab/" + "0" * 62
    assert store_objects.is_object(f"/p/.graph-tooling/store/objects/{name}")
    assert store_objects.is_object(f"C:\\p\\.graph-tooling\\store\\objects\\{name.replace('/', chr(92))}")
    assert not store_objects.is_object(f"/p/.graph-tooling/store/tmp/{name}")
    assert not store_objects.is_object(f"/p/remote/objects/{name}")
    assert not store_objects.is_object("/p/.graph-tooling/store/objects/ab/short")


def test_a_folder_of_read_only_files_is_made_removable(tmp_path: Path) -> None:
    """What ``tests/conftest.py`` does on Windows as a test ends, so pytest's removal of the folder finishes."""
    project = tmp_path / "p"
    (project / "deep").mkdir(parents=True)
    for target in (project / "a", project / "deep" / "b"):
        target.write_bytes(b"read-only")
        os.chmod(target, stat.S_IRUSR)
    (project / "c").write_bytes(b"writable")
    assert store_objects.writable_tree(project) == 2
    assert all(os.stat(f).st_mode & stat.S_IWUSR for f in project.rglob("*") if f.is_file())
    assert store_objects.writable_tree(project) == 0
