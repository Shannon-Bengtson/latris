"""How a test removes an object from a project's data store, and the guard that holds every test to it.

The store makes each object read-only (``latris.repo.store``), and Windows refuses to delete a read-only
file where Linux and macOS allow it. A test that deletes an object by hand to play "the bytes are gone"
passes on the builder's machine and fails at the release, on Windows. So a test removes one with
:func:`remove_object`, which removes it as the store's own removal does, and :func:`guard` (installed for
every run by ``tests/conftest.py``) makes any other deletion of a file under a store's ``objects`` folder
fail, on every system, with a message that names the helper. TESTING.md -> "Every machine".

What counts as "by hand": a file deletion (``Path.unlink``, ``os.remove``, ``os.unlink``) of a store
object made while a test's own code is running, unless the store's module or this one made it. Latris
removing an object through the store (``trim``) is not by hand, and neither is removing a whole folder
(``shutil.rmtree``, a ``TemporaryDirectory`` ending, pytest clearing a test's temporary folder).

Windows also leaves a passing test's temporary folder behind when it holds read-only files: pytest
removes the folder with ``shutil.rmtree(..., ignore_errors=True)``, which neither clears the read-only
flag nor says it failed, so the folders pile up until the disk is full (#481, #548). :func:`writable_tree`
clears the flag first; ``tests/conftest.py`` calls it as a test ends, on Windows.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path
from types import FrameType
from typing import Any

from latris.repo import store
from latris.repo.layout import STATE_DIR_NAME

_HEX = frozenset("0123456789abcdef")
# The modules whose deletions of an object aren't by hand: the store's own, this one, and a whole folder's
# removal (``shutil.rmtree``, a ``TemporaryDirectory`` ending), which is not a file deleted to play "gone".
_ALLOWED = frozenset({store.__name__, __name__, "shutil", "tempfile"})
_GUARDED = ("unlink", "remove")
_REAL: dict[str, Any] = {}


def remove_object(root: Path, fingerprint: str) -> None:
    """Remove the object *fingerprint* from *root*'s store, as the store's own removal does (read-only
    flag cleared first, so Windows allows it). A test uses this, never ``unlink``, to make bytes go."""
    store._remove(store.path(root, fingerprint))


class HandRemovalError(PermissionError):
    """A test deleted a store object by hand: Windows refuses that, so every system refuses it here."""


def is_object(path: str) -> bool:
    """Whether *path* names an object in a project's store (``.graph-tooling/store/objects/<2>/<62>``)."""
    parts = path.replace("\\", "/").split("/")
    if len(parts) < 5:
        return False
    state, folder, objects, prefix, name = parts[-5:]
    return (
        (state, folder, objects) == (STATE_DIR_NAME, "store", "objects")
        and len(prefix) == 2 and len(name) == 62 and _HEX.issuperset(prefix) and _HEX.issuperset(name)
    )


def _full_path(path: Any, dir_fd: int | None) -> str | None:
    """The path being deleted, or None when it can't be told (an open file; a folder by its descriptor
    where there is no ``/proc``, as on macOS and Windows: the guard is held on Linux)."""
    try:
        name = os.fsdecode(path)
    except TypeError:  # an open file descriptor: not a path
        return None
    if dir_fd is None:
        return os.path.abspath(name)
    if len(name) != 62 or not _HEX.issuperset(name):  # only an object's name is looked up: it costs a call
        return None
    try:
        folder = os.readlink(f"/proc/self/fd/{dir_fd}")
    except OSError:
        return None
    return os.path.join(folder, name)


def _by_hand(frame: FrameType | None) -> bool:
    """Whether the deletion being made comes from a test's own code rather than the store or pytest."""
    while frame is not None:
        module = frame.f_globals.get("__name__", "")
        if module in _ALLOWED:
            return False
        if module == "tests" or module.startswith("tests.") or module.startswith("test_") or module == "conftest":
            return True
        frame = frame.f_back
    return False


def _refusing(real: Any) -> Any:
    def guarded(path: Any, *args: Any, dir_fd: int | None = None, **kwargs: Any) -> Any:
        full = _full_path(path, dir_fd)
        if full is not None and is_object(full) and _by_hand(sys._getframe(1)):
            raise HandRemovalError(
                13, "A test removed a data store object by hand, which Windows refuses (the store makes "
                "every object read-only). Remove it with tests.store_objects.remove_object(root, "
                "fingerprint) instead. TESTING.md -> \"Every machine\"", full)
        if dir_fd is None:
            return real(path, *args, **kwargs)
        return real(path, *args, dir_fd=dir_fd, **kwargs)

    guarded.__wrapped__ = real  # type: ignore[attr-defined]
    return guarded


def guard() -> None:
    """Refuse, for the rest of this process, a test's deletion of a store object other than through
    :func:`remove_object`. Calling it again changes nothing."""
    for name in _GUARDED:
        if name not in _REAL:
            _REAL[name] = getattr(os, name)
            guarded = _refusing(_REAL[name])
            setattr(os, name, guarded)
            if _REAL[name] in os.supports_dir_fd:  # so whoever asks still removes inside a folder by its fd
                os.supports_dir_fd.add(guarded)


def writable_tree(folder: Path) -> int:
    """Clear the read-only flag on every file under *folder* (never following a link); return how many
    were cleared. Run on a test's temporary folder before pytest removes it, so Windows can."""
    cleared = 0
    for here, _, files in os.walk(folder):
        for name in files:
            target = os.path.join(here, name)
            try:
                mode = os.lstat(target).st_mode
                if stat.S_ISREG(mode) and not mode & stat.S_IWUSR:
                    os.chmod(target, mode | stat.S_IWUSR)
                    cleared += 1
            except OSError:  # gone meanwhile, or not ours: pytest's removal says nothing either way
                continue
    return cleared
