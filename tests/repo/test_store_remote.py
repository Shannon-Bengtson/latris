"""A remote for the data store: a folder, or a URL through fsspec (``repo/store_remote.py``; #361)."""

from __future__ import annotations

import hashlib
import os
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


# ── Arrival, checked: what landed is read back, and a publication that fails leaves nothing ───────────────


def _landed_changed(monkeypatch: pytest.MonkeyPatch, remote: store_remote.Remote) -> None:
    """Make what is read back from the remote's temporary file differ from what was sent, as a place that
    damaged the bytes on the way in would."""
    if isinstance(remote, store_remote._FolderRemote):
        real = store_remote._blocks
        monkeypatch.setattr(store_remote, "_blocks", lambda path: (chunk[::-1] for chunk in real(path)))
    else:
        real_blocks = remote._blocks
        monkeypatch.setattr(remote, "_blocks", lambda path: (chunk[::-1] for chunk in real_blocks(path)))


def _everything_at(remote: store_remote.Remote, tmp_path: Path) -> list[str]:
    """Every file the remote's place holds, objects and temporary files alike."""
    if isinstance(remote, store_remote._FolderRemote):
        return _files(tmp_path / "remote") if (tmp_path / "remote").exists() else []
    return sorted(remote._fs.find(remote._base)) if remote._fs.exists(remote._base) else []


def test_bytes_damaged_on_the_way_in_are_refused_and_nothing_is_kept(
    remote: store_remote.Remote, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = b"sent whole, landed changed"
    fp = _sha(data)
    _landed_changed(monkeypatch, remote)
    with pytest.raises(store.CorruptObjectError, match="arrived on the remote changed") as refused:
        remote.write(fp, iter([data]))
    assert refused.value.fingerprint == fp
    monkeypatch.undo()
    assert not remote.has(fp)
    assert _everything_at(remote, tmp_path) == []


def test_a_write_cut_short_leaves_no_file_of_any_kind(remote: store_remote.Remote, tmp_path: Path) -> None:
    def cut() -> Iterator[bytes]:
        yield b"half"
        raise ConnectionError("the line dropped")

    with pytest.raises(ConnectionError):
        remote.write(_sha(b"half and half"), cut())
    assert _everything_at(remote, tmp_path) == []


def test_a_refused_object_leaves_no_file_of_any_kind(remote: store_remote.Remote, tmp_path: Path) -> None:
    with pytest.raises(store.CorruptObjectError):
        remote.write(_sha(b"what it should be"), iter([b"something else"]))
    assert _everything_at(remote, tmp_path) == []


def _half_a_move(remote: store_remote.Remote, data: bytes, open_=None):
    """A move that copies the first five bytes under the target's name and then stops, as a filesystem
    whose move is a copy and a delete can."""

    def half_a_move(source: str, target: str, **_kw: object) -> None:
        with (open_ or remote._fs.open)(target, "wb") as out:
            out.write(data[:5])
        raise OSError("the copy stopped")

    return half_a_move


def _touched(monkeypatch: pytest.MonkeyPatch, remote: store_remote.Remote) -> tuple[list[str], list[str]]:
    """From here on: every path removed from the remote's place, and every path opened there for writing."""
    removed: list[str] = []
    written: list[str] = []
    real_rm, real_open = remote._fs.rm, remote._fs.open

    def open_(path: str, mode: str = "rb", **kw: object):
        if "w" in mode or "a" in mode or "+" in mode:
            written.append(path)
        return real_open(path, mode, **kw)

    monkeypatch.setattr(remote._fs, "rm", lambda path, **kw: (removed.append(path), real_rm(path, **kw))[1])
    monkeypatch.setattr(remote._fs, "open", open_)
    return removed, written


def _under_a_name(paths: list[str]) -> list[str]:
    return [path for path in paths if "/objects/" in path]


def test_a_move_that_fails_part_way_leaves_a_part_that_is_not_the_object_and_the_next_write_replaces_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not every filesystem moves in one step. One that copies, then deletes, can stop with part of the
    object under its fingerprint. Nothing under the name is then removed or written in place: either
    could destroy an object another writer had just published. The move's error is raised; the part
    doesn't pass for the object, because the sender tells ``has`` the object's length; and the next write
    moves the whole object onto it."""
    pytest.importorskip("fsspec")
    remote = store_remote.open_remote("memory://remote-move-fails", tmp_path)
    data = b"whole object"
    fp = _sha(data)
    real_open = remote._fs.open
    removed, written = _touched(monkeypatch, remote)
    monkeypatch.setattr(remote._fs, "mv", _half_a_move(remote, data, real_open))
    with pytest.raises(store_remote.RemoteError, match="the copy stopped"):
        remote.write(fp, iter([data]))
    monkeypatch.undo()
    assert not _under_a_name(removed) and not _under_a_name(written)  # only the failed move touched the name
    assert _everything_at(remote, tmp_path) == [remote._object(fp)]  # the part is there; no temporary file is
    assert b"".join(remote.read(fp)) == data[:5]
    assert remote.has(fp) and not remote.has(fp, len(data))  # and it isn't taken for the object
    removed, written = _touched(monkeypatch, remote)
    remote.write(fp, iter([data]))  # sent again: the whole object is moved onto the part
    monkeypatch.undo()
    assert not _under_a_name(removed) and not _under_a_name(written)
    assert remote.has(fp, len(data)) and b"".join(remote.read(fp)) == data
    assert _everything_at(remote, tmp_path) == [remote._object(fp)]
    remote._fs.rm(remote._base, recursive=True)


def test_an_object_published_at_any_moment_of_a_failed_move_is_never_touched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second review's windows, all three rounds of them. The move fails leaving part of the object;
    another writer then publishes the whole object, either before the look at what is under the name or
    right after it. In neither case is the name removed or opened for writing afterwards, so the other
    writer's object is intact: there is no clean-up and no mending in place that could stop part-way."""
    pytest.importorskip("fsspec")
    for when in ("before the look", "after the look"):
        remote = store_remote.open_remote(f"memory://remote-published-{when.split()[0]}", tmp_path)
        data = b"published by another writer, " + when.encode()
        fp = _sha(data)
        real_open, real_hash = remote._fs.open, remote._hash_at
        removed, written = _touched(monkeypatch, remote)
        monkeypatch.setattr(remote._fs, "mv", _half_a_move(remote, data, real_open))
        looks: list[str | None] = []

        def look(
            path: str,
            when: str = when,
            data: bytes = data,
            real_open=real_open,
            real_hash=real_hash,
            looks: list = looks,
        ) -> str | None:
            def publish() -> None:
                with real_open(path, "wb") as out:  # the other writer isn't in trouble: its object lands whole
                    out.write(data)

            if when == "before the look":
                publish()
            found = real_hash(path)
            looks.append(found)
            if when == "after the look":
                publish()
            return found

        monkeypatch.setattr(remote, "_hash_at", look)
        if when == "before the look":
            remote.write(fp, iter([data]))  # the object asked for is there: nothing to refuse
        else:
            with pytest.raises(store_remote.RemoteError, match="the copy stopped"):
                remote.write(fp, iter([data]))
        monkeypatch.undo()
        assert len(looks) == 1, when
        assert not _under_a_name(removed) and not _under_a_name(written), when
        assert remote.has(fp, len(data)) and b"".join(remote.read(fp)) == data, when
        assert _everything_at(remote, tmp_path) == [remote._object(fp)], when
        remote._fs.rm(remote._base, recursive=True)


def test_a_part_that_cannot_be_replaced_is_said_in_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fsspec")
    remote = store_remote.open_remote("memory://remote-part-stays", tmp_path)
    data = b"whole object"
    fp = _sha(data)
    remote._fs.makedirs(remote._object(fp).rsplit("/", 1)[0], exist_ok=True)
    with remote._fs.open(remote._object(fp), "wb") as out:  # part of the object, left by an earlier failure
        out.write(data[:5])

    def refused(*_a: object, **_kw: object) -> None:
        raise OSError("the place is read-only")

    monkeypatch.setattr(remote._fs, "mv", refused)
    removed, written = _touched(monkeypatch, remote)
    with pytest.raises(store_remote.RemoteError, match="holds part of the object.*the place is read-only"):
        remote.write(fp, iter([data]))
    monkeypatch.undo()
    assert not _under_a_name(removed) and not _under_a_name(written)
    assert _everything_at(remote, tmp_path) == [remote._object(fp)]
    assert b"".join(remote.read(fp)) == data[:5]
    remote._fs.rm(remote._base, recursive=True)


def test_a_file_of_another_length_under_an_objects_name_is_not_the_object(remote: store_remote.Remote) -> None:
    """On either kind of remote: ``has`` told the object's length doesn't take a part for the whole, and a
    write replaces the part with the object. Without the length, ``has`` says only that something is there."""
    data = b"the whole object, of a known length"
    fp = _sha(data)
    assert not remote.has(fp) and not remote.has(fp, len(data))
    if isinstance(remote, store_remote._FolderRemote):
        remote._object(fp).parent.mkdir(parents=True)
        remote._object(fp).write_bytes(data[:7])
    else:
        remote._fs.makedirs(remote._object(fp).rsplit("/", 1)[0], exist_ok=True)
        with remote._fs.open(remote._object(fp), "wb") as out:
            out.write(data[:7])
    assert remote.has(fp) and not remote.has(fp, len(data))
    remote.write(fp, iter([data]))
    assert remote.has(fp, len(data)) and b"".join(remote.read(fp)) == data
    remote.write(fp, iter([data]))  # and again changes nothing
    assert b"".join(remote.read(fp)) == data


def test_nothing_in_the_remote_module_removes_or_writes_in_place_under_an_objects_name() -> None:
    """Held in the code as well as by the cases above: the module removes only temporary files, and opens
    only temporary files for writing. An object's name is given by a move and by nothing else."""
    import ast
    import inspect

    calls = [
        node
        for node in ast.walk(ast.parse(inspect.getsource(store_remote)))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute | ast.Name)
    ]

    def name(call: ast.Call) -> str:
        return call.func.attr if isinstance(call.func, ast.Attribute) else call.func.id

    removals = [c for c in calls if name(c) in {"rm", "unlink", "remove", "rmtree", "rm_file"}]
    assert removals, "the module removes its temporary files somewhere"
    for call in removals:
        target = call.args[0] if call.args else call.func.value
        assert ast.unparse(target) == "tmp", f"line {call.lineno} removes {ast.unparse(target)!r}, not a temporary file"

    def writes_a_file(call: ast.Call) -> bool:
        modes = [
            a.value
            for a in call.args
            if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value and set(a.value) <= set("rwabt+x")
        ]
        return any(set(m) & set("wa+x") for m in modes)

    writes = [c for c in calls if ("open" in name(c) or name(c) == "_do") and writes_a_file(c)]
    assert writes, "the module writes its temporary files somewhere"
    for call in writes:
        opened = [ast.unparse(a) for a in call.args]
        assert "tmp" in opened or "fd" in opened, f"line {call.lineno} opens {opened} for writing, not a temporary file"
        assert "target" not in opened


def test_a_failed_move_never_removes_an_object_another_writer_published(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A remote is shared. Two pushes can both find an object absent; when one's move then fails after the
    other's has put the whole object in place, that object is the one asked for and must stay."""
    pytest.importorskip("fsspec")
    remote = store_remote.open_remote("memory://remote-two-writers", tmp_path)
    data = b"published by the other writer first"
    fp = _sha(data)

    def beaten_to_it(source: str, target: str, **_kw: object) -> None:
        with remote._fs.open(target, "wb") as out:  # the other writer's move lands, whole
            out.write(data)
        raise FileExistsError("the target is already there")

    monkeypatch.setattr(remote._fs, "mv", beaten_to_it)
    remote.write(fp, iter([data]))  # the object is there and is the one asked for: nothing to refuse
    monkeypatch.undo()
    assert remote.has(fp) and b"".join(remote.read(fp)) == data
    assert _everything_at(remote, tmp_path) == [remote._object(fp)]  # and no temporary file of ours
    remote._fs.rm(remote._base, recursive=True)


def test_a_failed_move_that_cannot_be_looked_into_raises_the_moves_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("fsspec")
    remote = store_remote.open_remote("memory://remote-unreachable", tmp_path)
    data = b"whole object"

    def gone(*_a: object, **_kw: object) -> None:
        raise OSError("the place stopped answering")

    monkeypatch.setattr(remote._fs, "mv", gone)
    real_exists = remote._fs.exists
    monkeypatch.setattr(remote._fs, "exists", lambda path, **kw: gone() if "/objects/" in path else real_exists(path))
    with pytest.raises(store_remote.RemoteError, match="the place stopped answering"):
        remote.write(_sha(data), iter([data]))
    monkeypatch.undo()
    remote._fs.rm(remote._base, recursive=True)


def test_an_interrupted_move_is_passed_on_and_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ctrl-C during the move stops the push, even when the move had done its work: an interruption is
    never answered as if the write had simply succeeded. The temporary copy is cleared either way."""
    pytest.importorskip("fsspec")
    remote = store_remote.open_remote("memory://remote-interrupted", tmp_path)
    data = b"whole object"
    fp = _sha(data)
    real_mv = remote._fs.mv

    def interrupted_before(*_a: object, **_kw: object) -> None:
        raise KeyboardInterrupt

    def interrupted_after(source: str, target: str, **kw: object) -> None:
        real_mv(source, target, **kw)
        raise KeyboardInterrupt

    monkeypatch.setattr(remote._fs, "mv", interrupted_before)
    with pytest.raises(KeyboardInterrupt):
        remote.write(fp, iter([data]))
    assert _everything_at(remote, tmp_path) == []  # nothing under the name, and no temporary file
    monkeypatch.setattr(remote._fs, "mv", interrupted_after)
    with pytest.raises(KeyboardInterrupt):
        remote.write(fp, iter([data]))
    monkeypatch.undo()
    assert _everything_at(remote, tmp_path) == [remote._object(fp)]  # the move had published it
    assert b"".join(remote.read(fp)) == data
    remote._fs.rm(remote._base, recursive=True)


# ── A folder remote's failures are said as the remote's (#427) ─────────────────────────────────────────

FULL = OSError(28, "No space left on device")


def _raise(exc: BaseException):
    def fail(*_a: object, **_kw: object) -> None:
        raise exc

    return fail


class _FailingFile:
    """A file whose *failing* call raises, and is otherwise the real one."""

    def __init__(self, real, failing: str) -> None:
        self._real, self._failing = real, failing

    def __getattr__(self, name: str):
        return _raise(FULL) if name == self._failing else getattr(self._real, name)


def _break_writing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    real = os.fdopen
    monkeypatch.setattr(store_remote.os, "fdopen", lambda fd, mode: _FailingFile(real(fd, mode), "write"))


def _break_opening(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(store_remote.os, "fdopen", _raise(FULL))


def _break_closing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The file closes, and then says a write it had put off failed, as a network folder can."""
    real = os.fdopen

    class _Closing(_FailingFile):
        def close(self) -> None:
            self._real.close()
            raise FULL

    monkeypatch.setattr(store_remote.os, "fdopen", lambda fd, mode: _Closing(real(fd, mode), ""))


def _break_flushing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(store_remote.os, "fsync", _raise(FULL))


def _break_reading_back(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(store_remote, "_blocks", _raise(FULL))


def _break_making_the_objects_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "remote" / "objects").mkdir(parents=True)
    real = Path.mkdir

    def mkdir(self: Path, *a: object, **kw: object) -> None:
        if self.parent.name == "objects":
            raise FULL
        real(self, *a, **kw)

    monkeypatch.setattr(Path, "mkdir", mkdir)


def _break_the_move(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(store_remote, "atomic_replace", _raise(PermissionError(13, "the file is locked")))


def _break_the_temporary_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(store_remote.tempfile, "mkstemp", _raise(FULL))


@pytest.mark.parametrize("break_", [
    _break_the_temporary_folder, _break_opening, _break_writing, _break_flushing, _break_closing,
    _break_reading_back, _break_making_the_objects_folder, _break_the_move,
])
def test_every_failure_of_a_folder_remote_during_a_write_is_the_remotes_and_nothing_is_left(
    break_, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = store_remote.open_remote("remote", tmp_path)
    data = b"station,date,rain\n" * 100
    break_(monkeypatch, tmp_path)
    with pytest.raises(store_remote.RemoteError, match="the remote 'remote'") as failed:
        remote.write(_sha(data), iter([data]))
    monkeypatch.undo()
    assert isinstance(failed.value.__cause__, OSError)  # the system's own error is chained, not lost
    assert str(failed.value.__cause__) in str(failed.value)
    assert _files(tmp_path / "remote") == []  # nothing under the object's name, and no temporary copy
    assert not remote.has(_sha(data))
    remote.write(_sha(data), iter([data]))  # and the remote takes the object once it can
    assert b"".join(remote.read(_sha(data))) == data


def test_a_failed_write_to_a_folder_remote_leaves_what_was_under_the_name_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = store_remote.open_remote("remote", tmp_path)
    data = b"x" * 500
    remote.write(_sha(data), iter([data]))
    target = tmp_path / "remote" / "objects" / _sha(data)[7:9] / _sha(data)[9:]
    target.chmod(0o644)
    target.write_bytes(data[:100])  # part of the object, left there by a move that failed elsewhere
    before = _files(tmp_path / "remote")
    _break_the_move(monkeypatch, tmp_path)
    with pytest.raises(store_remote.RemoteError, match="wasn't kept there"):
        remote.write(_sha(data), iter([data]))
    assert _files(tmp_path / "remote") == before and target.read_bytes() == data[:100]


@pytest.mark.parametrize("fails", ["opening", "part-way"])
def test_a_folder_remote_that_cannot_be_read_says_so_as_the_remote(
    fails: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = store_remote.open_remote("remote", tmp_path)
    data = b"y" * 300
    remote.write(_sha(data), iter([data]))

    def part_way(path: Path) -> Iterator[bytes]:
        yield data[:100]
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(store_remote, "_blocks", part_way if fails == "part-way" else _raise(OSError(13, "denied")))
    chunks = remote.read(_sha(data))
    with pytest.raises(store_remote.RemoteError, match="can't read the remote 'remote'") as failed:
        b"".join(chunks)
    assert isinstance(failed.value.__cause__, OSError)


def test_an_interruption_and_the_senders_own_error_pass_through_a_folder_remote_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = store_remote.open_remote("remote", tmp_path)
    data = b"z" * 300
    senders = OSError(5, "the local disk failed while the object was being read")

    def cut() -> Iterator[bytes]:
        yield data[:100]
        raise senders

    with pytest.raises(OSError) as passed:
        remote.write(_sha(data), cut())
    assert passed.value is senders and not isinstance(passed.value, store_remote.RemoteError)
    assert _files(tmp_path / "remote") == []

    monkeypatch.setattr(store_remote, "atomic_replace", _raise(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        remote.write(_sha(data), iter([data]))
    assert _files(tmp_path / "remote") == []

    def interrupted() -> Iterator[bytes]:
        yield data[:100]
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        remote.write(_sha(data), interrupted())
    assert _files(tmp_path / "remote") == []


def test_what_closing_says_never_hides_the_senders_error_or_an_interruption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    remote = store_remote.open_remote("remote", tmp_path)
    data = b"w" * 300
    _break_closing(monkeypatch, tmp_path)
    senders = OSError(5, "the local disk failed")

    def cut(with_: BaseException) -> Iterator[bytes]:
        yield data[:100]
        raise with_

    with pytest.raises(OSError) as passed:
        remote.write(_sha(data), cut(senders))
    assert passed.value is senders
    with pytest.raises(KeyboardInterrupt):
        remote.write(_sha(data), cut(KeyboardInterrupt()))
    monkeypatch.undo()
    assert _files(tmp_path / "remote") == []
