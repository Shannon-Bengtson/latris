"""The store: content-addressed objects beside the project, outside git (docs/engineering/DATA.md → "No data in git").

The one module that reads or writes the store's folder (ARCHITECTURE.md → "The chokepoint files").
An object is named by its fingerprint (``schema/fingerprint.py``), the SHA-256 of its bytes, and lives at
``.graph-tooling/store/objects/<first 2 hex>/<remaining 62 hex>`` (``repo/layout.py``). So:

- the same bytes are kept once: putting them again writes nothing;
- a name never points at changed bytes: a write is spelled out in ``store/tmp/``, hashed as it goes, and
  renamed into place only when it is whole; once there the object is read-only;
- a file larger than memory can be put: hashing and copying stream in blocks.

Changed bytes are never served quietly: ``verify`` re-hashes an object, and a failure names the object and
never returns its bytes. The store's folder is in the project's ``.gitignore`` (``latris init`` writes the
line; the first write here adds it to a project that lacks it), so nothing in it reaches a commit.

A recipe's run keeps each step's output here (``operations/recipes.py``), and a dataset's bytes are here
(``operations/datasets.py``; read through ``operations/data_access.py``). Remotes are #361.

The store can be kept under a size: ``trim`` removes objects, the least recently used first (``use`` marks
one as just used; an object's modification time is that mark, since its bytes never change), and only
those its caller says can be had again. The store itself never decides that an object can go.

**A folder is stored as a tree** (a Zarr folder, a grid a step made): each of its files is an object, and
one more object, the tree's **manifest**, lists each file's path in the folder with its fingerprint and size.
The manifest's fingerprint names the tree (``put_tree``). A tree is read through ``opened_tree``, which sets
the folder out again for as long as it is being read: links to the objects where the system allows them,
copies where it doesn't.

Objects travel to and from a remote through ``repo/store_remote.py``, which reads and writes the remote's
folder and comes here for this one's: ``chunks`` streams an object out, and ``receive`` takes one in only
when what arrived has the fingerprint it was asked for.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import shutil
import stat
import tempfile
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from latris.repo.layout import STORE_GITIGNORE_LINE, ProjectPaths
from latris.repo.yaml_io import atomic_replace
from latris.schema.fingerprint import fingerprint_from_hex, fingerprint_hex, is_fingerprint

_BLOCK = 1024 * 1024  # bytes read at a time while hashing or copying
_HEX = frozenset("0123456789abcdef")


class StoreError(Exception):
    """Something about the store went wrong; the message says what and which object."""


class MissingObjectError(StoreError, LookupError):
    """The store has no object with this fingerprint."""

    def __init__(self, fingerprint: str) -> None:
        self.fingerprint = fingerprint
        super().__init__(f"the store has no object {fingerprint}")


class CorruptObjectError(StoreError):
    """An object's bytes don't match its fingerprint. Carries the fingerprint, never the bytes."""

    def __init__(self, fingerprint: str, problem: str) -> None:
        self.fingerprint = fingerprint
        self.problem = problem
        super().__init__(f"store object {fingerprint} failed verification: {problem}")


@dataclass(frozen=True)
class StoreStatus:
    objects: int
    total_bytes: int


PROBLEM_KINDS = ("hash_mismatch", "stray_file")


@dataclass(frozen=True)
class Problem:
    """An object that failed verification: which one (as found on disk), its kind (one of
    ``PROBLEM_KINDS``) and what is wrong, in words."""

    fingerprint: str
    kind: str
    message: str


@dataclass(frozen=True)
class Verification:
    checked: int
    problems: list[Problem]

    @property
    def ok(self) -> bool:
        return not self.problems


def location() -> str:
    """The store's folder, from a project's root (``.graph-tooling/store``)."""
    paths = ProjectPaths(Path("."))
    return paths.store_dir.relative_to(paths.root).as_posix()


# ── Writing ────────────────────────────────────────────────────────────────────────────────────────────


def put_bytes(root: Path, data: bytes) -> str:
    """Store *data*; return its fingerprint. Putting the same bytes twice writes once."""
    return _put(root, _chunks_of(data))


def put_file(root: Path, source: Path) -> str:
    """Store a copy of the file at *source*, streaming it; return its fingerprint."""
    with open(source, "rb") as fh:
        return _put(root, _chunks_from(fh))


def _chunks_of(data: bytes) -> Iterator[bytes]:
    view = memoryview(data)
    for start in range(0, len(view), _BLOCK):
        yield bytes(view[start:start + _BLOCK])


def _chunks_from(fh: BinaryIO) -> Iterator[bytes]:
    while chunk := fh.read(_BLOCK):
        yield chunk


def receive(root: Path, fingerprint: str, chunks: Iterator[bytes]) -> None:
    """Store the object *fingerprint* from *chunks* (its bytes, as they arrive from elsewhere).

    What arrived is hashed as it is written; when it isn't the object asked for, nothing is kept and
    ``CorruptObjectError`` names the object."""
    _put(root, chunks, expected=fingerprint_hex(fingerprint))


def _put(root: Path, chunks: Iterator[bytes], *, expected: str | None = None) -> str:
    paths = ProjectPaths(root)
    _ensure_ignored(paths)
    paths.store_tmp_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    fd, tmp_name = tempfile.mkstemp(dir=paths.store_tmp_dir, prefix="put-", suffix=".part")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out:
            for chunk in chunks:
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        hexdigest = digest.hexdigest()
        if expected is not None and hexdigest != expected:
            raise CorruptObjectError(fingerprint_from_hex(expected), "what arrived doesn't match its fingerprint")
        target = paths.store_object(hexdigest)
        if target.exists():
            _mark_used(target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(tmp, stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)
            try:
                atomic_replace(tmp, target)
            except PermissionError:
                # Another writer put the same bytes first (Windows refuses to replace a read-only file).
                if not target.exists():
                    raise
        return fingerprint_from_hex(hexdigest)
    finally:
        _remove(tmp)


def _remove(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        if path.exists():
            os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
        path.unlink()


def _ensure_ignored(paths: ProjectPaths) -> None:
    """Add the store's line to the project's ``.gitignore`` when it isn't there, before any object is written."""
    gitignore = paths.gitignore
    text = gitignore.read_text(encoding="utf-8") if gitignore.exists() else ""
    if STORE_GITIGNORE_LINE in (line.strip() for line in text.splitlines()):
        return
    sep = "" if not text or text.endswith("\n") else "\n"
    with open(gitignore, "a", encoding="utf-8", newline="") as fh:
        fh.write(f"{sep}\n# latris: the data store keeps its objects outside git.\n{STORE_GITIGNORE_LINE}\n")


# ── Reading ────────────────────────────────────────────────────────────────────────────────────────────


def _object_path(root: Path, fingerprint: str) -> Path:
    return ProjectPaths(root).store_object(fingerprint_hex(fingerprint))


def has(root: Path, fingerprint: str) -> bool:
    """Whether the store holds an object with this fingerprint."""
    return _object_path(root, fingerprint).is_file()


def size(root: Path, fingerprint: str) -> int:
    """The object's size in bytes."""
    path = _object_path(root, fingerprint)
    if not path.is_file():
        raise MissingObjectError(fingerprint)
    return path.stat().st_size


def path(root: Path, fingerprint: str) -> Path:
    """A path to read the object from. Read it, never write it: the file is read-only and is the object itself.

    This doesn't re-hash the bytes; ``verify`` does.
    """
    target = _object_path(root, fingerprint)
    if not target.is_file():
        raise MissingObjectError(fingerprint)
    return target


def chunks(root: Path, fingerprint: str) -> Iterator[bytes]:
    """The object's bytes, a block at a time (to send it elsewhere without holding it in memory).

    This doesn't re-hash the bytes; whoever receives them does."""
    target = path(root, fingerprint)

    def read() -> Iterator[bytes]:
        with open(target, "rb") as fh:
            yield from _chunks_from(fh)

    return read()


# ── Keeping the store under a size ─────────────────────────────────────────────────────────────────────


def _mark_used(target: Path) -> None:
    with contextlib.suppress(OSError):  # a store that can't be marked (read-only media) still reads
        os.utime(target)


def use(root: Path, fingerprint: str) -> None:
    """Mark the object as used just now, so ``trim`` removes it after those used longer ago."""
    _mark_used(path(root, fingerprint))


def trim(
    root: Path, limit: int, *, keep: Collection[str] = (), removable: Callable[[str, int], bool],
) -> list[str]:
    """Remove objects until the store holds *limit* bytes or fewer; return the fingerprints removed.

    The least recently used go first. One in *keep* is never removed, nor one *removable* (handed the
    fingerprint and the object's size) doesn't answer for: the caller says which objects can be had
    again, and is asked only about those that would go. A file that isn't an object is left where it
    is, and so is an object the system won't remove. The store may stay over the limit when what is left
    can't go."""
    held: list[tuple[int, str, Path, int]] = []
    total = 0
    for name, file in _entries(root):
        try:
            info = file.stat()
        except FileNotFoundError:  # another run removed it meanwhile
            continue
        total += info.st_size
        if not is_fingerprint(name):
            continue
        held.append((info.st_mtime_ns, name, file, info.st_size))
    removed: list[str] = []
    for _, name, file, size in sorted(held):
        if total <= limit:
            break
        if name in keep or not removable(name, size):
            continue
        try:
            _remove(file)
        except OSError:  # held open, or not ours to remove: it stays, and the next one is tried
            continue
        total -= size
        removed.append(name)
    return removed

# ── Trees: a folder as objects ─────────────────────────────────────────────────────────────────────────

_TREE = "latris-tree"  # the key a manifest starts with, holding the version of its layout
_MANIFEST_START = b'{"files":'  # how every manifest begins: its keys are written sorted
_STALE = 24 * 60 * 60  # seconds after which a folder set out for reading and never removed is swept


@dataclass(frozen=True)
class TreeFile:
    """One file of a tree: its path in the folder (forward slashes), its object and its size in bytes."""

    path: str
    fingerprint: str
    size: int


def put_tree(root: Path, folder: Path) -> str:
    """Store every file under *folder* and a manifest listing them; return the manifest's fingerprint, which
    names the tree. The same files at the same paths give the same tree, whatever order they are found in."""
    folder = Path(folder)
    if not folder.is_dir():
        raise StoreError(f"{folder.name} isn't a folder, so it can't be stored as a tree")
    files: dict[str, dict[str, object]] = {}
    for file in sorted(p for p in folder.rglob("*") if p.is_file()):
        fingerprint = put_file(root, file)
        files[file.relative_to(folder).as_posix()] = {"object": fingerprint, "size": size(root, fingerprint)}
    manifest = json.dumps({_TREE: 1, "files": files}, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return put_bytes(root, manifest.encode("utf-8"))


def tree_files(root: Path, fingerprint: str) -> list[TreeFile]:
    """The files of the tree *fingerprint* names, by path. ``MissingObjectError`` when the manifest isn't
    here; ``CorruptObjectError`` when the object isn't a tree's manifest."""
    target = path(root, fingerprint)
    try:
        with open(target, "rb") as fh:  # told by its first bytes, so a large object that isn't one is never read whole
            if fh.read(len(_MANIFEST_START)) != _MANIFEST_START:
                raise ValueError("not a manifest")
        manifest = json.loads(target.read_bytes().decode("utf-8"))
        if manifest[_TREE] != 1:
            raise ValueError("another layout")
        return [_tree_file(name, entry) for name, entry in sorted(manifest["files"].items())]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise CorruptObjectError(fingerprint, "it isn't the manifest of a stored folder") from None


def _tree_file(name: str, entry: Any) -> TreeFile:
    """One entry of a manifest, or ``ValueError``: an entry that names no object, a size that isn't a count
    or a path that leaves the folder makes the whole manifest corrupt, never an entry left out, so a tree
    that verifies holds every file its manifest names."""
    if not isinstance(entry, dict) or set(entry) != {"object", "size"}:
        raise ValueError(f"an entry that isn't an object and a size: {name!r}")
    fingerprint, size_of = entry["object"], entry["size"]
    if not isinstance(fingerprint, str) or not is_fingerprint(fingerprint):
        raise ValueError(f"an entry that names no object: {name!r}")
    if isinstance(size_of, bool) or not isinstance(size_of, int) or size_of < 0:
        raise ValueError(f"an entry whose size isn't a count of bytes: {name!r}")
    _inside(name)
    return TreeFile(name, fingerprint, size_of)


def _inside(name: str) -> bool:
    """Whether a manifest's path stays inside the folder: a manifest that arrived from a remote mustn't
    place a file anywhere else."""
    parts = name.split("/")
    if not name or name.startswith("/") or "\\" in name or ":" in name or any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"a path that leaves the folder: {name!r}")
    return True


def tree_size(root: Path, fingerprint: str) -> int:
    """The total size in bytes of a tree's files."""
    return sum(f.size for f in tree_files(root, fingerprint))


def verify_tree(root: Path, fingerprint: str) -> None:
    """Re-hash the manifest and every file of the tree; raise as ``verify`` does for the first that fails
    (``MissingObjectError`` for one that isn't here)."""
    verify(root, fingerprint)
    for file in tree_files(root, fingerprint):
        verify(root, file.fingerprint)


@contextlib.contextmanager
def opened_tree(root: Path, fingerprint: str) -> Iterator[tuple[Path, tuple[Path, ...]]]:
    """Set the tree out as a folder to read, for as long as the block lasts: the folder, and the path of
    each file in it. Read them, never write them.

    Each file is a link to its object where the system allows one (nothing is copied), and a copy where it
    doesn't. This doesn't re-hash the objects; ``verify_tree`` does. The folder is removed afterwards, and
    one a stopped process left behind is removed a day later."""
    files = tree_files(root, fingerprint)
    tmp = ProjectPaths(root).store_tmp_dir
    tmp.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=tmp, prefix="tree-"))
    _sweep(tmp, folder)
    try:
        placed: list[Path] = []
        for file in files:
            source = path(root, file.fingerprint)
            target = folder.joinpath(*file.path.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.symlink(source, target)
            except (OSError, NotImplementedError):  # no links here (Windows without the right): a copy
                shutil.copyfile(source, target)
            placed.append(target)
        yield folder, tuple(placed)
    finally:
        _remove_folder(folder)


def _remove_folder(folder: Path) -> None:
    """Remove a folder set out for reading: its links (never what they point at) or its copies."""
    for file in sorted((p for p in folder.rglob("*")), reverse=True):
        with contextlib.suppress(OSError):
            if file.is_symlink() or file.is_file():
                if not file.is_symlink():
                    os.chmod(file, stat.S_IRUSR | stat.S_IWUSR)
                file.unlink()
            else:
                file.rmdir()
    with contextlib.suppress(OSError):
        folder.rmdir()


def _sweep(tmp: Path, newest: Path) -> None:
    """Remove the folders set out for reading that are a day older than *newest*, the one just made (its
    time on the filesystem is the "now" here, so nothing reads the clock)."""
    with contextlib.suppress(OSError):
        cutoff = newest.stat().st_mtime - _STALE
        for old in tmp.glob("tree-*"):
            with contextlib.suppress(OSError):
                if old != newest and old.is_dir() and old.stat().st_mtime < cutoff:
                    _remove_folder(old)


@contextlib.contextmanager
def scratch_folder(root: Path) -> Iterator[Path]:
    """An empty folder beside the objects to write a folder into before it is stored (``put_tree``); removed
    afterwards, with whatever is in it."""
    paths = ProjectPaths(root)
    _ensure_ignored(paths)
    paths.store_tmp_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=paths.store_tmp_dir, prefix="write-"))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


# ── Checking ───────────────────────────────────────────────────────────────────────────────────────────


def verify(root: Path, fingerprint: str) -> None:
    """Re-hash the object and compare it with its fingerprint; raise ``CorruptObjectError`` when they differ."""
    target = path(root, fingerprint)
    actual = _hash_file(target)
    if actual != fingerprint_hex(fingerprint):
        raise CorruptObjectError(fingerprint, "its content no longer matches its fingerprint")


def _hash_file(target: Path) -> str:
    digest = hashlib.sha256()
    with open(target, "rb") as fh:
        for chunk in _chunks_from(fh):
            digest.update(chunk)
    return digest.hexdigest()


def _entries(root: Path) -> Iterator[tuple[str, Path]]:
    """Every file under ``objects/``, as the fingerprint its place names (or its place, when that is no
    fingerprint) and its path, in order."""
    objects = ProjectPaths(root).store_objects_dir
    if not objects.is_dir():
        return
    for file in sorted(p for p in objects.rglob("*") if p.is_file()):
        rel = file.relative_to(objects).parts
        hexdigest = "".join(rel)
        if len(rel) == 2 and len(rel[0]) == 2 and len(hexdigest) == 64 and set(hexdigest) <= _HEX:
            yield fingerprint_from_hex(hexdigest), file
        else:
            yield "/".join(rel), file


def status(root: Path) -> StoreStatus:
    """How many objects the store holds and their total size. A write still under way isn't counted."""
    count = total = 0
    for _, file in _entries(root):
        count += 1
        total += file.stat().st_size
    return StoreStatus(objects=count, total_bytes=total)


def verify_all(root: Path) -> Verification:
    """Re-hash every object. Each one that fails is named with why; no object's bytes are returned."""
    checked = 0
    problems: list[Problem] = []
    for name, file in _entries(root):
        checked += 1
        if not is_fingerprint(name):
            problems.append(Problem(name, "stray_file", "its place in the store isn't a fingerprint"))
            continue
        if _hash_file(file) != fingerprint_hex(name):
            problems.append(Problem(name, "hash_mismatch", "its content no longer matches its fingerprint"))
    return Verification(checked=checked, problems=problems)
