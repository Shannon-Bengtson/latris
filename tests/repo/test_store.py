"""The data store: content-addressed objects beside the project, outside git (``repo/store.py``; #355)."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

import pytest

from latris.operations.commit import auto_commit
from latris.repo import git, store
from latris.repo.layout import STORE_GITIGNORE_LINE, ProjectPaths
from latris.schema.fingerprint import fingerprint_hex
from tests.store_objects import remove_object


@pytest.fixture
def project(empty_project_root: Path) -> Path:
    return empty_project_root


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _writable(path: Path) -> None:
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


def test_bytes_round_trip(project: Path) -> None:
    data = b"station,date,rain\nA,2020-01-01,3.2\n"
    fp = store.put_bytes(project, data)
    assert fp == _sha(data)
    assert store.has(project, fp)
    assert store.size(project, fp) == len(data)
    assert store.path(project, fp).read_bytes() == data
    store.verify(project, fp)


def test_a_file_round_trips_and_lives_where_the_layout_says(project: Path, tmp_path: Path) -> None:
    src = tmp_path / "rain.csv"
    src.write_bytes(b"x\n" * 1000)
    fp = store.put_file(project, src)
    hexdigest = fingerprint_hex(fp)
    expected = project / ".graph-tooling" / "store" / "objects" / hexdigest[:2] / hexdigest[2:]
    assert store.path(project, fp) == ProjectPaths(project).store_object(hexdigest) == expected
    assert expected.read_bytes() == src.read_bytes()


def test_a_file_larger_than_a_block_is_hashed_as_it_streams(project: Path, tmp_path: Path,
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "_BLOCK", 7)  # many blocks, so the hash spans block boundaries
    data = bytes(range(256)) * 40
    src = tmp_path / "big.bin"
    src.write_bytes(data)
    assert store.put_file(project, src) == _sha(data)
    assert store.put_bytes(project, data) == _sha(data)
    assert store.path(project, _sha(data)).read_bytes() == data


def test_the_empty_object(project: Path) -> None:
    fp = store.put_bytes(project, b"")
    assert fp == _sha(b"") and store.size(project, fp) == 0


def test_the_same_bytes_are_stored_once(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fp = store.put_bytes(project, b"same")
    renames: list[object] = []
    real = store.atomic_replace
    monkeypatch.setattr(store, "atomic_replace", lambda a, b: (renames.append(b), real(a, b)))
    assert store.put_bytes(project, b"same") == fp
    assert renames == []
    assert store.status(project).objects == 1
    assert list(ProjectPaths(project).store_tmp_dir.iterdir()) == []


def test_an_object_is_read_only_once_written(project: Path) -> None:
    obj = store.path(project, store.put_bytes(project, b"frozen"))
    assert not os.access(obj, os.W_OK) or os.geteuid() == 0  # root writes anything
    assert not obj.stat().st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)


def test_a_corrupted_object_fails_verify_and_is_named_without_its_bytes(project: Path) -> None:
    secret = b"confidential-content-0123456789"
    fp = store.put_bytes(project, secret)
    good = store.put_bytes(project, b"untouched")
    obj = store.path(project, fp)
    _writable(obj)
    obj.write_bytes(b"tampered-content")

    with pytest.raises(store.CorruptObjectError) as raised:
        store.verify(project, fp)
    assert raised.value.fingerprint == fp
    assert fp in str(raised.value)
    assert b"tampered" not in str(raised.value).encode() and b"confidential" not in str(raised.value).encode()

    v = store.verify_all(project)
    assert v.checked == 2
    assert [(p.fingerprint, p.kind) for p in v.problems] == [(fp, "hash_mismatch")]
    assert not v.ok
    assert "tampered" not in repr(v) and "confidential" not in repr(v)
    store.verify(project, good)


def test_a_stray_file_in_the_objects_folder_fails_verify(project: Path) -> None:
    store.put_bytes(project, b"one")
    stray = ProjectPaths(project).store_objects_dir / "zz" / "not-an-object"
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b"?")
    v = store.verify_all(project)
    assert v.checked == 2
    assert [(p.fingerprint, p.kind) for p in v.problems] == [("zz/not-an-object", "stray_file")]


def test_an_interrupted_write_leaves_no_object(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_: object) -> None:
        raise OSError("disk went away")

    monkeypatch.setattr(store, "atomic_replace", fail)
    with pytest.raises(OSError, match="disk went away"):
        store.put_bytes(project, b"half")
    assert not store.has(project, _sha(b"half"))
    assert store.status(project).objects == 0
    assert list(ProjectPaths(project).store_tmp_dir.iterdir()) == []


def test_a_write_cut_off_while_reading_leaves_no_object(project: Path, tmp_path: Path,
                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "_BLOCK", 4)
    calls = {"n": 0}

    def chunks(fh):  # noqa: ANN001, ANN202
        for chunk in iter(lambda: fh.read(4), b""):
            calls["n"] += 1
            if calls["n"] == 3:
                raise KeyboardInterrupt
            yield chunk

    monkeypatch.setattr(store, "_chunks_from", chunks)
    src = tmp_path / "f.bin"
    src.write_bytes(b"0123456789abcdef")
    with pytest.raises(KeyboardInterrupt):
        store.put_file(project, src)
    assert store.status(project).objects == 0
    assert list(ProjectPaths(project).store_tmp_dir.iterdir()) == []


def test_a_leftover_partial_write_is_not_an_object(project: Path) -> None:
    store.put_bytes(project, b"real")
    (ProjectPaths(project).store_tmp_dir / "put-killed.part").write_bytes(b"partial")
    assert store.status(project).objects == 1
    assert store.verify_all(project).problems == []


def test_status_counts_objects_and_bytes(project: Path) -> None:
    assert store.status(project) == store.StoreStatus(objects=0, total_bytes=0)
    store.put_bytes(project, b"abc")
    store.put_bytes(project, b"defgh")
    store.put_bytes(project, b"abc")
    assert store.status(project) == store.StoreStatus(objects=2, total_bytes=8)


def test_a_missing_object_is_named(project: Path) -> None:
    fp = _sha(b"never stored")
    assert not store.has(project, fp)
    with pytest.raises(store.MissingObjectError, match=fp):
        store.path(project, fp)
    with pytest.raises(store.MissingObjectError):
        store.size(project, fp)
    with pytest.raises(store.MissingObjectError):
        store.verify(project, fp)


def test_a_name_that_is_not_a_fingerprint_is_refused(project: Path) -> None:
    for bad in ("abc", "sha256:XYZ", "md5:" + "0" * 32, "sha256:" + "0" * 63):
        with pytest.raises(ValueError, match="not a fingerprint"):
            store.has(project, bad)


def test_init_ignores_the_store(project: Path) -> None:
    lines = ProjectPaths(project).gitignore.read_text(encoding="utf-8").splitlines()
    assert STORE_GITIGNORE_LINE in lines


def test_nothing_in_the_store_is_tracked_after_init_and_a_commit(project: Path) -> None:
    store.put_bytes(project, b"data that must stay out of git")
    (project / "notes.txt").write_text("a change to commit\n", encoding="utf-8")
    sha = auto_commit(project, subject="test: a commit with the store full")
    assert sha
    tracked = git.list_files(project, "HEAD", ["."])
    assert "notes.txt" in tracked
    assert not [t for t in tracked if t.startswith(".graph-tooling/store")]
    assert not git.is_dirty(project)  # the .gitignore line was there already, and nothing else shows


def test_the_first_write_ignores_the_store_in_a_project_without_the_line(project: Path) -> None:
    gitignore = ProjectPaths(project).gitignore
    before = [ln for ln in gitignore.read_text(encoding="utf-8").splitlines() if ln.strip() != STORE_GITIGNORE_LINE]
    gitignore.write_text("\n".join(before), encoding="utf-8")  # no line, and no newline at the end
    store.put_bytes(project, b"x")
    lines = gitignore.read_text(encoding="utf-8").splitlines()
    assert lines[: len(before)] == before
    assert lines.count(STORE_GITIGNORE_LINE) == 1
    store.put_bytes(project, b"y")
    assert gitignore.read_text(encoding="utf-8").splitlines().count(STORE_GITIGNORE_LINE) == 1


def test_the_store_folder_is_touched_by_the_store_alone() -> None:
    """A seventh chokepoint: only ``repo/store.py`` reads or writes the store's folder (ARCHITECTURE.md)."""
    import ast

    src = Path(store.__file__).resolve().parents[1]
    names = {"store_dir", "store_objects_dir", "store_tmp_dir", "store_object"}
    found = []
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src).as_posix()
        if rel in ("repo/store.py", "repo/layout.py"):
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Attribute) and node.attr in names:
                found.append(f"{rel}:{node.lineno} .{node.attr}")
            elif isinstance(node, ast.ImportFrom):
                found += [f"{rel}:{node.lineno} import {a.name}" for a in node.names if a.name in names]
    assert found == [], "read and write the store through repo/store.py:\n" + "\n".join(found)


def test_the_problem_kinds_are_the_ones_the_response_allows() -> None:
    from typing import get_args

    from latris.operations.specs.data.store import StoreProblem

    assert set(get_args(StoreProblem.model_fields["kind"].annotation)) == set(store.PROBLEM_KINDS)


def test_receive_keeps_only_the_object_asked_for(project: Path) -> None:
    data = b"sent from elsewhere"
    store.receive(project, _sha(data), iter([data[:4], data[4:]]))
    assert store.path(project, _sha(data)).read_bytes() == data

    wanted = _sha(b"what was asked for")
    with pytest.raises(store.CorruptObjectError) as refused:
        store.receive(project, wanted, iter([b"something else"]))
    assert refused.value.fingerprint == wanted and "something else" not in str(refused.value)
    assert not store.has(project, wanted) and not store.has(project, _sha(b"something else"))
    assert list(ProjectPaths(project).store_tmp_dir.iterdir()) == []


def test_chunks_stream_an_object_out(project: Path) -> None:
    data = b"y" * (3 * 1024 * 1024 + 17)
    fp = store.put_bytes(project, data)
    parts = list(store.chunks(project, fp))
    assert len(parts) == 4 and b"".join(parts) == data
    with pytest.raises(store.MissingObjectError):
        store.chunks(project, _sha(b"absent"))


# ── Kept under a size: the least recently used go first, and only what the caller answers for (#379) ───


def _used_at(project: Path, fingerprint: str, when: int) -> None:
    os.utime(store.path(project, fingerprint), (when, when))


def _three(project: Path) -> list[str]:
    """Three objects of 100 bytes, used in order: the first longest ago."""
    fingerprints = [store.put_bytes(project, bytes([i]) * 100) for i in range(3)]
    for when, fp in enumerate(fingerprints, start=1_000):
        _used_at(project, fp, when)
    return fingerprints


def test_trim_removes_the_least_recently_used_until_the_store_fits(project: Path) -> None:
    a, b, c = _three(project)
    assert store.trim(project, 250, removable=lambda fp, size: True) == [a]
    assert [store.has(project, fp) for fp in (a, b, c)] == [False, True, True]
    assert store.status(project).total_bytes == 200
    assert store.trim(project, 250, removable=lambda fp, size: True) == []  # it fits: nothing more goes
    assert store.trim(project, 0, removable=lambda fp, size: True) == [b, c]
    assert store.status(project).objects == 0


def test_using_an_object_puts_it_last_in_line(project: Path) -> None:
    a, b, c = _three(project)
    store.use(project, a)
    assert store.trim(project, 100, removable=lambda fp, size: True) == [b, c]
    assert store.has(project, a)


def test_putting_bytes_the_store_already_holds_counts_as_using_them(project: Path) -> None:
    a, b, c = _three(project)
    assert store.put_bytes(project, bytes([0]) * 100) == a
    assert store.trim(project, 200, removable=lambda fp, size: True) == [b]


def test_trim_never_removes_what_is_kept_or_what_the_caller_does_not_answer_for(project: Path) -> None:
    a, b, c = _three(project)
    asked: list[tuple[str, int]] = []

    def only_c(fingerprint: str, size: int) -> bool:
        asked.append((fingerprint, size))
        return fingerprint == c

    assert store.trim(project, 0, keep={c}, removable=lambda fp, size: True) == [a, b]
    a, b, c = _three(project)
    assert store.trim(project, 0, keep={a}, removable=only_c) == [c]  # over the limit still: the rest can't go
    assert asked == [(b, 100), (c, 100)]  # the kept one isn't asked about
    assert store.has(project, a) and store.has(project, b)


def test_trim_asks_about_no_more_objects_than_have_to_go(project: Path) -> None:
    a, b, c = _three(project)
    asked: list[str] = []
    store.trim(project, 200, removable=lambda fp, size: asked.append(fp) or True)
    assert asked == [a]


def test_trim_leaves_a_file_that_is_not_an_object_and_counts_its_size(project: Path) -> None:
    a, b, c = _three(project)
    stray = ProjectPaths(project).store_objects_dir / "notes.txt"
    stray.write_bytes(b"x" * 100)
    assert store.trim(project, 200, removable=lambda fp, size: True) == [a, b]  # 400 held: two must go
    assert stray.exists()


def test_using_an_object_the_store_lacks_names_it(project: Path) -> None:
    with pytest.raises(store.MissingObjectError, match="sha256:"):
        store.use(project, _sha(b"never stored"))


def test_trim_passes_over_an_object_the_system_will_not_remove(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a, b, c = _three(project)
    real = store._remove

    def held_open(path: Path) -> None:
        if path == store.path(project, a):
            raise PermissionError(13, "the file is in use")
        real(path)

    monkeypatch.setattr(store, "_remove", held_open)
    assert store.trim(project, 100, removable=lambda fp, size: True) == [b, c]
    assert store.has(project, a)

# ── Trees: a folder as objects (#370) ──────────────────────────────────────────────────────────────────


def _folder(base: Path) -> Path:
    folder = base / "field.zarr"
    (folder / "tas" / "c" / "0").mkdir(parents=True)
    (folder / "zarr.json").write_bytes(b'{"zarr_format": 3}')
    (folder / "tas" / "zarr.json").write_bytes(b'{"shape": [2]}')
    (folder / "tas" / "c" / "0" / "0").write_bytes(b"\x00\x01chunk")
    (folder / "tas" / "c" / "0" / "1").write_bytes(b"\x00\x01chunk")  # the same bytes as its neighbour
    return folder


def test_a_folder_is_stored_as_a_manifest_naming_each_file(project: Path, tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    tree = store.put_tree(project, folder)
    files = store.tree_files(project, tree)
    assert [(f.path, f.fingerprint, f.size) for f in files] == [
        ("tas/c/0/0", _sha(b"\x00\x01chunk"), 7), ("tas/c/0/1", _sha(b"\x00\x01chunk"), 7),
        ("tas/zarr.json", _sha(b'{"shape": [2]}'), 14), ("zarr.json", _sha(b'{"zarr_format": 3}'), 18)]
    assert store.tree_size(project, tree) == 46
    # Three different files and the manifest: the two equal chunks are one object.
    assert store.status(project).objects == 4
    assert store.put_tree(project, folder) == tree  # the same folder, the same name
    store.verify_tree(project, tree)
    (folder / "tas" / "c" / "0" / "1").write_bytes(b"other")
    assert store.put_tree(project, folder) != tree


def test_a_tree_is_set_out_as_a_folder_while_it_is_read_and_removed_after(project: Path, tmp_path: Path) -> None:
    folder = _folder(tmp_path)
    tree = store.put_tree(project, folder)
    with store.opened_tree(project, tree) as (out, files):
        assert out.parent == ProjectPaths(project).store_tmp_dir
        found = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
        assert found == sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
        assert sorted(f.relative_to(out).as_posix() for f in files) == found
        assert all((out / name).read_bytes() == (folder / name).read_bytes() for name in found)
    assert not out.exists() and list(ProjectPaths(project).store_tmp_dir.iterdir()) == []
    store.verify_tree(project, tree)  # removing the folder set out took nothing from the objects
    assert all(store.path(project, f.fingerprint).exists() for f in store.tree_files(project, tree))


def test_a_tree_with_a_file_gone_or_changed_fails_verification(project: Path, tmp_path: Path) -> None:
    tree = store.put_tree(project, _folder(tmp_path))
    chunk = store.path(project, _sha(b"\x00\x01chunk"))
    _writable(chunk)
    chunk.write_bytes(b"changed")
    with pytest.raises(store.CorruptObjectError):
        store.verify_tree(project, tree)
    remove_object(project, _sha(b"\x00\x01chunk"))
    with pytest.raises(store.MissingObjectError):
        store.verify_tree(project, tree)


def test_an_object_that_is_no_manifest_is_not_read_as_a_tree(project: Path) -> None:
    for data in (b"station,rain\na,1\n", b'{"files": 3}', b'{"files":{"../out":{"object":"' + _sha(b"x").encode()
                 + b'","size":1}},"latris-tree":1}', b'{"files":{},"latris-tree":2}'):
        with pytest.raises(store.CorruptObjectError, match="isn't the manifest of a stored folder"):
            store.tree_files(project, store.put_bytes(project, data))
    with pytest.raises(store.StoreError, match="isn't a folder"):
        store.put_tree(project, project / "nothing-here")


def test_a_manifest_with_one_bad_entry_is_corrupt_and_never_verifies_without_it(project: Path) -> None:
    """Review of #370, finding 5: an entry with no object, a size that isn't a count or extra keys made the
    manifest skip it, so ``verify_tree`` passed without checking every file named."""
    good = store.put_bytes(project, b"x")
    for entry in ('{"object":"not-a-fingerprint","size":1}', '{"object":3,"size":1}',
                  f'{{"object":"{good}","size":"1"}}', f'{{"object":"{good}","size":-1}}',
                  f'{{"object":"{good}","size":true}}', f'{{"object":"{good}"}}',
                  f'{{"object":"{good}","size":1,"more":1}}', '"x"'):
        manifest = ('{"files":{"a":{"object":"' + good + '","size":1},"b":' + entry + '},"latris-tree":1}')
        tree = store.put_bytes(project, manifest.encode())
        with pytest.raises(store.CorruptObjectError, match="isn't the manifest of a stored folder"):
            store.tree_files(project, tree)
        with pytest.raises(store.CorruptObjectError):
            store.verify_tree(project, tree)


def test_a_scratch_folder_is_beside_the_objects_and_removed_after(project: Path) -> None:
    with store.scratch_folder(project) as folder:
        assert folder.is_dir() and folder.parent == ProjectPaths(project).store_tmp_dir
        (folder / "x").write_bytes(b"x")
    assert not folder.exists()


def test_a_folder_left_set_out_by_a_stopped_process_is_swept_a_day_later(project: Path, tmp_path: Path) -> None:
    tree = store.put_tree(project, _folder(tmp_path))
    tmp = ProjectPaths(project).store_tmp_dir
    left, recent = tmp / "tree-left", tmp / "tree-recent"
    for folder in (left, recent):
        folder.mkdir(parents=True)
        (folder / "zarr.json").symlink_to(store.path(project, _sha(b'{"zarr_format": 3}')))
    two_days = 2 * 24 * 60 * 60
    os.utime(left, (left.stat().st_atime - two_days, left.stat().st_mtime - two_days))
    with store.opened_tree(project, tree):
        assert not left.exists() and recent.exists()
    store.verify_tree(project, tree)  # the link went, not the object it pointed at
