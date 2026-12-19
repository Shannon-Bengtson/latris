"""A remote for the data store: a folder, or a URL through fsspec (``repo/store_remote.py``; #361)."""

from __future__ import annotations

import hashlib
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from latris.repo import store, store_remote
from latris.schema.fingerprint import fingerprint_hex


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _files(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


@pytest.fixture(params=["folder", "url"])
def remote(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[store_remote.Remote]:
    """Each kind of remote, empty: a folder, and a URL (fsspec's in-memory filesystem: no network)."""
    if request.param == "folder":
        yield store_remote.open_remote("remote", tmp_path)
        return
    fsspec = pytest.importorskip("fsspec")
    location = f"memory://remote-{abs(hash(request.node.name))}"
    yield store_remote.open_remote(location, tmp_path)
    memory = fsspec.filesystem("memory")
    if memory.exists(location):
        memory.rm(location, recursive=True)


def test_an_object_round_trips(remote: store_remote.Remote) -> None:
    data = b"station,date,rain\nA,2020-01-01,3.2\n"
    fp = _sha(data)
    assert not remote.has(fp)
    remote.write(fp, iter([data[:10], data[10:]]))
    assert remote.has(fp)
    assert b"".join(remote.read(fp)) == data


def test_reading_an_object_the_remote_lacks(remote: store_remote.Remote) -> None:
    with pytest.raises(store.MissingObjectError):
        remote.read(_sha(b"never sent"))


def test_bytes_that_are_not_the_object_are_refused_and_nothing_is_kept(remote: store_remote.Remote) -> None:
    fp = _sha(b"what it should be")
    with pytest.raises(store.CorruptObjectError) as refused:
        remote.write(fp, iter([b"something else"]))
    assert refused.value.fingerprint == fp
    assert "something else" not in str(refused.value)
    assert not remote.has(fp)


def test_a_write_cut_short_leaves_no_object(remote: store_remote.Remote) -> None:
    fp = _sha(b"first half, second half")

    def cut() -> Iterator[bytes]:
        yield b"first half, "
        raise ConnectionError("the line dropped")

    with pytest.raises(ConnectionError):
        remote.write(fp, cut())
    assert not remote.has(fp)
    remote.write(fp, iter([b"first half, second half"]))  # and it can be sent again
    assert remote.has(fp)


def test_a_folder_remote_is_laid_out_as_the_store_is(tmp_path: Path) -> None:
    data = b"abc"
    fp = _sha(data)
    hexdigest = fingerprint_hex(fp)
    store_remote.open_remote("shared/data", tmp_path).write(fp, iter([data]))
    # Nothing but the object: no partial file is left beside it.
    assert _files(tmp_path / "shared" / "data") == [f"objects/{hexdigest[:2]}/{hexdigest[2:]}"]


def test_a_folder_remote_cut_short_leaves_no_file_at_all(tmp_path: Path) -> None:
    def cut() -> Iterator[bytes]:
        yield b"half"
        raise ConnectionError

    with pytest.raises(ConnectionError):
        store_remote.open_remote("remote", tmp_path).write(_sha(b"half and half"), cut())
    assert _files(tmp_path / "remote") == []


def test_a_relative_folder_is_read_from_the_project_and_an_absolute_one_as_given(tmp_path: Path) -> None:
    fp = _sha(b"x")
    store_remote.open_remote("../beside", tmp_path / "proj").write(fp, iter([b"x"]))
    assert store_remote.open_remote(str(tmp_path / "beside"), tmp_path / "elsewhere").has(fp)


def test_a_url_without_the_filesystem_library_says_what_to_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(sys.modules, "fsspec", None)  # as if it weren't installed
    with pytest.raises(store_remote.RemoteError, match=r'pip install "latris\[remote\]"'):
        store_remote.open_remote("s3://bucket/project", tmp_path)
    store_remote.open_remote("a-folder", tmp_path)  # a folder needs nothing


def test_a_url_no_filesystem_knows_is_refused_by_name(tmp_path: Path) -> None:
    pytest.importorskip("fsspec")
    with pytest.raises(store_remote.RemoteError, match="nosuchplace://bucket"):
        store_remote.open_remote("nosuchplace://bucket/x", tmp_path)


def test_a_url_with_a_pattern_character_is_refused(tmp_path: Path) -> None:
    pytest.importorskip("fsspec")
    with pytest.raises(store_remote.RemoteError, match="pattern"):
        store_remote.open_remote("memory://data[2024]/x", tmp_path)
