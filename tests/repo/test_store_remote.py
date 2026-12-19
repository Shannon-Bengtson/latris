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


def _half_a_move(remote: store_remote.Remote, data: bytes):
    def half_a_move(source: str, target: str, **_kw: object) -> None:
        with remote._fs.open(target, "wb") as out:
            out.write(data[:5])
        raise OSError("the copy stopped")

    return half_a_move


def test_a_move_that_fails_part_way_leaves_no_partial_object_under_its_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Not every filesystem moves in one step. One that copies, then deletes, can stop with part of the
    object already under its fingerprint; that part must not stay, or a later push would take it as there.
    The whole object is written over it from the checked temporary copy."""
    pytest.importorskip("fsspec")
    remote = store_remote.open_remote("memory://remote-move-fails", tmp_path)
    data = b"whole object"
    fp = _sha(data)
    monkeypatch.setattr(remote._fs, "mv", _half_a_move(remote, data))
    remote.write(fp, iter([data]))
    monkeypatch.undo()
    assert b"".join(remote.read(fp)) == data
    assert _everything_at(remote, tmp_path) == [remote._object(fp)]
    remote._fs.rm(remote._base, recursive=True)


def _mending_fails(monkeypatch: pytest.MonkeyPatch, remote: store_remote.Remote, data: bytes) -> None:
    """Make the move stop part-way and the write that would mend it fail too ("no room left")."""
    monkeypatch.setattr(remote._fs, "mv", _half_a_move(remote, data))
    real_open = remote._fs.open
    moved = []

    def no_room(path: str, mode: str = "rb", **kw: object):
        # The first write under the object's name is the failing move's own; the next is the mending.
        if mode == "wb" and "/objects/" in path:
            moved.append(path)
            if len(moved) > 1:
                raise OSError("no room left")
        return real_open(path, mode, **kw)

    monkeypatch.setattr(remote._fs, "open", no_room)


def _removals(monkeypatch: pytest.MonkeyPatch, remote: store_remote.Remote) -> list[str]:
    """Every path removed from the remote's place from here on."""
    removed: list[str] = []
    real_rm = remote._fs.rm
    monkeypatch.setattr(remote._fs, "rm", lambda path, **kw: (removed.append(path), real_rm(path, **kw))[1])
    return removed


def test_a_move_and_its_mending_both_failing_remove_nothing_and_the_part_left_is_not_the_object(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second review's findings, together. When the move fails and the mending write fails too, what
    is under the object's name is left: removing it could take away an object another writer had just
    published. The part left doesn't pass for the object, because the sender tells ``has`` the object's
    length, and the next write puts the whole object over it."""
    pytest.importorskip("fsspec")
    remote = store_remote.open_remote("memory://remote-mend-fails", tmp_path)
    data = b"whole object"
    fp = _sha(data)
    _mending_fails(monkeypatch, remote, data)
    removed = _removals(monkeypatch, remote)
    with pytest.raises(store_remote.RemoteError, match="the copy stopped"):
        remote.write(fp, iter([data]))
    monkeypatch.undo()
    assert not [path for path in removed if "/objects/" in path]  # nothing under an object's name was removed
    assert _everything_at(remote, tmp_path) == [remote._object(fp)]  # the part is there; no temporary file is
    assert b"".join(remote.read(fp)) == data[:5]
    assert not remote.has(fp, len(data))  # and it isn't taken for the object
    remote.write(fp, iter([data]))  # sent again, the whole object is written over the part
    assert remote.has(fp, len(data)) and b"".join(remote.read(fp)) == data
    assert _everything_at(remote, tmp_path) == [remote._object(fp)]
    remote._fs.rm(remote._base, recursive=True)


def test_an_object_published_after_the_last_look_at_a_failed_mending_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window the second review named: the move failed, the mending failed, the last hash found part
    of the object, and only then did another writer publish the whole object. Nothing is removed after
    that look, so the other writer's object is still there."""
    pytest.importorskip("fsspec")
    remote = store_remote.open_remote("memory://remote-published-after-the-last-look", tmp_path)
    data = b"published after the first writer's last look"
    fp = _sha(data)
    other_writers_open = remote._fs.open  # the other writer isn't out of room
    _mending_fails(monkeypatch, remote, data)
    removed = _removals(monkeypatch, remote)
    real_hash = remote._hash_at
    looks: list[str | None] = []

    def hashed_then_published(path: str) -> str | None:
        found = real_hash(path)
        looks.append(found)
        if len(looks) == 2:  # the look after the failed mending: right after it, the other writer's lands
            with other_writers_open(path, "wb") as out:
                out.write(data)
        return found

    monkeypatch.setattr(remote, "_hash_at", hashed_then_published)
    with pytest.raises(store_remote.RemoteError, match="the copy stopped"):
        remote.write(fp, iter([data]))
    monkeypatch.undo()
    assert len(looks) == 2 and fp.removeprefix("sha256:") not in looks  # both looks saw part of the object
    assert not [path for path in removed if "/objects/" in path]
    assert remote.has(fp, len(data)) and b"".join(remote.read(fp)) == data
    remote._fs.rm(remote._base, recursive=True)


def test_a_part_that_cannot_be_written_over_is_said_in_words(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("fsspec")
    remote = store_remote.open_remote("memory://remote-part-stays", tmp_path)
    data = b"whole object"
    fp = _sha(data)
    remote._fs.makedirs(remote._object(fp).rsplit("/", 1)[0], exist_ok=True)
    with remote._fs.open(remote._object(fp), "wb") as out:  # part of the object, left by an earlier failure
        out.write(data[:5])
    real_open = remote._fs.open

    def read_only_objects(path: str, mode: str = "rb", **kw: object):
        if mode == "wb" and "/objects/" in path:
            raise OSError("no room left")
        return real_open(path, mode, **kw)

    monkeypatch.setattr(remote._fs, "open", read_only_objects)
    removed = _removals(monkeypatch, remote)
    with pytest.raises(store_remote.RemoteError, match="holds part of the object"):
        remote.write(fp, iter([data]))
    monkeypatch.undo()
    assert not [path for path in removed if "/objects/" in path]
    assert _everything_at(remote, tmp_path) == [remote._object(fp)]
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


def test_no_path_in_the_remote_module_removes_under_an_objects_name() -> None:
    """Held in the code as well as by the cases above: the only removals in the module are of temporary
    files. A removal under an object's name is what could take away another writer's object."""
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(store_remote))
    removals = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"rm", "unlink", "remove", "rmtree", "rm_file"}
    ]
    assert removals, "the module removes its temporary files somewhere"
    for call in removals:
        target = call.args[0] if call.args else call.func.value
        assert ast.unparse(target) == "tmp", f"line {call.lineno} removes {ast.unparse(target)!r}, not a temporary file"


def test_an_object_published_while_a_failed_move_is_being_mended_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The review's window: the failed move left part of the object, it was hashed and found wrong, and
    only then did another writer publish the whole object. Mending writes the object's own bytes over the
    name, so the other writer's object is never taken away."""
    pytest.importorskip("fsspec")
    remote = store_remote.open_remote("memory://remote-published-meanwhile", tmp_path)
    data = b"published while the first writer was mending"
    fp = _sha(data)
    monkeypatch.setattr(remote._fs, "mv", _half_a_move(remote, data))
    real_hash = remote._hash_at
    seen: list[str | None] = []
    removed: list[str] = []

    def hashed_then_published(path: str) -> str | None:
        found = real_hash(path)
        if not seen:  # right after the first look finds a partial object, the other writer's lands
            with remote._fs.open(path, "wb") as out:
                out.write(data)
        seen.append(found)
        return found

    real_rm = remote._fs.rm
    monkeypatch.setattr(remote, "_hash_at", hashed_then_published)
    monkeypatch.setattr(remote._fs, "rm", lambda path, **kw: (removed.append(path), real_rm(path, **kw))[1])
    remote.write(fp, iter([data]))
    monkeypatch.undo()
    assert seen[0] != fp.removeprefix("sha256:")  # the first look did see a partial object
    assert not [path for path in removed if "/objects/" in path]  # nothing under an object's name was removed
    assert b"".join(remote.read(fp)) == data
    assert _everything_at(remote, tmp_path) == [remote._object(fp)]
    remote._fs.rm(remote._base, recursive=True)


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
