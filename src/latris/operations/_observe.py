"""What the runner saw a step read (docs/engineering/DATA.md → "What a step read: observed, not guaranteed").

While a step's function runs, the runner listens to Python's audit events (``sys.addaudithook``) and notes
each file opened, process started and network connection made, other than code being loaded and Python's
own files (its library, its installed packages, the time zone database its ``zoneinfo`` reads). What it
notes is evidence and no more: a read made through a compiled library (Parquet through pyarrow, HDF5) or
inside a child process raises no event here, so it isn't seen. DATA.md keeps the table of what is and
isn't, as measured; ``tests/operations/test_observe.py`` measures it.

**Python can't take an audit hook away once added.** So one hook is added to the process, the first time a
step is observed, and it does nothing unless a listener is set: ``listening`` sets one for the length of a
``with`` and clears it on the way out, whatever happened inside. One listener at a time: a run is one
writer of one project (``operations/write_lock``), and steps run one after another.

A hook that raises would stop the very call it was told about, so the hook does no more than keep the
events the listener reads; the listener reads them outside it, when the observation is asked for, and drops
an event that can't be read. Python doesn't trace a hook, so this also keeps the listener's own lines
visible to a coverage run. The hook mustn't be marked traceable (``__cantrace__``): coverage on Python 3.14
raises audit events while holding its own lock, and tracing the hook then waits on that lock for ever.
"""

from __future__ import annotations

import collections
import contextlib
import importlib.machinery
import os
import site
import sys
import sysconfig
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from latris.schema.recipes import Observation, Seen

LIMIT = 100  # how many distinct things one step's record lists; the rest are counted

_listener: _Listener | None = None
_installed = False
_install_lock = threading.Lock()

# Opening any of these for writing, or with a mode that can write.
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
# Files that are code being loaded, wherever they are: the step's own file, a helper beside it, a package
# installed for development outside Python's folders.
_CODE_SUFFIXES = (*importlib.machinery.all_suffixes(), ".pth")
# Not files in the sense meant: devices and the kernel's own views (a library asking how many processors
# there are reads one).
_PSEUDO = ("/dev", "/proc", "/sys")

# Each audit event that starts a process, and where in its arguments the program is: the first of them that
# names one. A ``PATH`` argument is the program's path, kept whole (it may have a space in it); a ``COMMAND``
# is a command line, whose program is its first word, or its first quoted part. On Windows
# ``subprocess.Popen`` names no program unless the caller gave ``executable``; its second argument is then
# the command line.
_PATH, _COMMAND = "path", "command"
_PROCESS_EVENTS: dict[str, tuple[tuple[int, str], ...]] = {
    "subprocess.Popen": ((0, _PATH), (1, _COMMAND)), "os.system": ((0, _COMMAND),), "os.exec": ((0, _PATH),),
    "os.posix_spawn": ((0, _PATH),), "os.spawn": ((1, _PATH),), "os.startfile": ((0, _PATH),)}
_FORK_EVENTS = ("os.fork", "os.forkpty")
# Each that reaches for the network, and where its address is.
_NETWORK_EVENTS = {"socket.connect": 1, "socket.sendto": 1, "socket.getaddrinfo": None}


# The events the listener reads; the hook keeps no others.
_WANTED = frozenset({"open", *_PROCESS_EVENTS, *_FORK_EVENTS, *_NETWORK_EVENTS})


def _hook(event: str, args: tuple[Any, ...]) -> None:
    # Only keeps the event; the listener reads it outside the hook. Python doesn't trace an audit hook, so the
    # less that runs in here, the less a coverage run can't see. Don't mark it ``__cantrace__``: on Python 3.14
    # coverage restarts its tracer at the end of a run while holding its own lock, that raises audit events,
    # and tracing this hook then waits on the same lock forever.
    listener = _listener
    if listener is not None and event in _WANTED:
        listener.pending.append((event, args))


def _install() -> None:
    global _installed
    with _install_lock:
        if not _installed:
            sys.addaudithook(_hook)
            _installed = True


def is_listening() -> bool:
    """Whether a listener is set now (none is, outside ``listening``)."""
    return _listener is not None


def _pythons_own_folders() -> tuple[str, ...]:
    """Where Python and its installed packages live: reads there are the interpreter's own."""
    places: set[str] = set()
    for key in ("stdlib", "platstdlib", "purelib", "platlib"):
        with contextlib.suppress(KeyError):
            places.add(sysconfig.get_path(key))
    with contextlib.suppress(Exception):
        places.update(site.getsitepackages())
    with contextlib.suppress(Exception):
        places.add(site.getusersitepackages())
    places.add(os.path.dirname(os.__file__))
    with contextlib.suppress(Exception):  # where Python's zoneinfo looks up a time zone
        import zoneinfo

        places.update(zoneinfo.TZPATH)
    places.update(p for p in sys.path if p and os.path.basename(p.rstrip("/\\")) in ("site-packages", "dist-packages"))
    out: set[str] = set()
    for place in places:
        if place:
            out.add(os.path.abspath(place))
            out.add(os.path.realpath(place))
    return tuple(sorted(out))


def _under(path: str, folders: tuple[str, ...]) -> bool:
    """Whether *path* is one of *folders* or inside one (compared as the platform compares file names)."""
    path = os.path.normcase(path)
    return any(path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)
               for folder in map(os.path.normcase, folders))


def _text(value: Any) -> str | None:
    """A path, a program or a host as text; None for what isn't one (a file descriptor, None)."""
    if isinstance(value, bytes):
        return os.fsdecode(value)
    if isinstance(value, str):
        return value
    if isinstance(value, os.PathLike):
        return _text(os.fspath(value))
    return None


def _opened_to(mode: Any, flags: Any) -> str:
    if isinstance(flags, int):
        return "write" if flags & _WRITE_FLAGS else "read"
    return "write" if isinstance(mode, str) and any(letter in mode for letter in "wax+") else "read"


def _program(value: Any, given_as: str = _COMMAND) -> str | None:
    """The program a process event names, without its arguments: a command line can carry a password, and
    the record is committed. *given_as* says whether *value* is a path (kept whole) or a command line; the
    first item of an argument list is the program, whole."""
    if isinstance(value, list | tuple):
        value, given_as = (value[0] if value else None), _PATH
    text = _text(value)
    if not text or not text.strip():
        return None
    text = text.strip()
    if given_as == _PATH:
        return text
    if text.startswith('"'):  # a quoted program, as a Windows command line writes one with a space in it
        quoted, closed, _ = text[1:].partition('"')
        if closed:
            return quoted.strip() or None
        text = text[1:]  # no closing quote: read as a plain command line, so no argument comes with it
    words = text.split()
    return words[0] if words else None


def _address(value: Any) -> str | None:
    if isinstance(value, tuple) and len(value) >= 2:
        host = _text(value[0])
        return f"{host}:{value[1]}" if host else None
    return _text(value)


class _Listener:
    """Notes what the events say, once each, in the order first seen."""

    def __init__(self, root: Path) -> None:
        self._root = os.path.realpath(root)
        self._own = _pythons_own_folders()
        self.seen: dict[tuple[str, str, str | None, bool], Seen] = {}
        self._beyond: set[tuple[str, str, str | None, bool]] = set()  # seen past the limit: counted, once each
        self.pending: collections.deque[tuple[str, tuple[Any, ...]]] = collections.deque()  # kept by the hook

    def _note(self, kind: str, what: str, mode: str | None = None, *, outside: bool = False) -> None:
        key = (kind, what, mode, outside)
        if key in self.seen:
            return
        if len(self.seen) >= LIMIT:
            self._beyond.add(key)
            return
        self.seen[key] = Seen(kind=kind, what=what, mode=mode, outside=outside)  # type: ignore[arg-type]

    def _file(self, path: str) -> tuple[str, bool] | None:
        """*path* as the record writes it, and whether it is outside the project: inside, its path from the
        project's folder; outside, its file name alone, since the record is committed and a full path would
        put a path of this machine (a user name, a folder's name) into it. None for code being loaded, one
        of Python's own files, or a device."""
        absolute = os.path.abspath(path)
        if absolute.lower().endswith(_CODE_SUFFIXES) or "__pycache__" in Path(absolute).parts:
            return None
        real = os.path.realpath(absolute)
        if _under(absolute, self._own) or _under(real, self._own) or _under(real, _PSEUDO):
            return None
        if _under(real, (self._root,)):
            return Path(os.path.relpath(real, self._root)).as_posix(), False
        return (Path(real).name or Path(real).as_posix()), True

    def __call__(self, event: str, args: tuple[Any, ...]) -> None:
        if event == "open":
            path = _text(args[0]) if args else None
            if path is not None:
                shown = self._file(path)
                if shown is not None:
                    mode, flags = (*args[1:3], None, None)[:2]
                    self._note("file", shown[0], _opened_to(mode, flags), outside=shown[1])
        elif event in _PROCESS_EVENTS:
            program = next((found for index, given_as in _PROCESS_EVENTS[event] if len(args) > index
                            for found in [_program(args[index], given_as)] if found), None)
            self._note("process", program or "(a process)")
        elif event in _FORK_EVENTS:
            self._note("process", "(a copy of this process)")
        elif event in _NETWORK_EVENTS:
            place = _NETWORK_EVENTS[event]
            address = _address(args[:2] if place is None else args[place] if len(args) > place else None)
            self._note("network", address or "(an address)")

    def read_pending(self) -> None:
        """Read what the hook kept, in order. An event that can't be read is dropped."""
        while self.pending:
            event, args = self.pending.popleft()
            try:
                self(event, args)
            except Exception:  # noqa: BLE001 - a malformed event is no reason to fail the step's run
                continue

    def observation(self) -> Observation:
        self.read_pending()
        return Observation(seen=list(self.seen.values()), more=len(self._beyond))


@contextlib.contextmanager
def listening(root: Path) -> Iterator[Callable[[], Observation]]:
    """Listen while the block runs; what it yields gives the observation so far. The listener is cleared
    on the way out, whatever the block did."""
    global _listener
    if _listener is not None:
        raise RuntimeError("a step is already being observed: steps run one at a time")
    listener = _Listener(root)
    _install()
    _listener = listener
    try:
        yield listener.observation
    finally:
        _listener = None
