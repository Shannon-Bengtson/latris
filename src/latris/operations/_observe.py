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

**While a step runs, what it may not do is stopped** (DATA.md → "What a step read: observed, not
guaranteed"; #395): ``listening`` given the step's name makes the hook raise ``StepStopped`` on the event
itself, so the file isn't read, the process isn't started and the connection isn't made, and the listener
keeps the first reason (``stopped``) for the runner, which fails the step with it even when the step caught
the exception. Allowed: a file opened only to write, or one the step made itself and reads back; a folder;
code being loaded (told by who opened it: the import system, never by the file's name), and the source
of a loaded module of the project's steps read as text; Python's own files and the system's shared data
libraries read for themselves (time zones, public certificates, locale, and the few device and kernel
files that say what the machine is: ``_PSEUDO``); Python pairing two sockets of its own on the loopback
address where the system has no ``socketpair`` (Windows: ``_PAIRING``); and the files of the step's own
inputs, by their exact paths, which aren't noted either. Nothing else is: there is no way to allow a read.

The hook decides that and raises, and does nothing else: it keeps every event for the listener, which
notes them outside it, when the observation is asked for, and drops an event that can't be read. A decision
that can't be made (an event with arguments it can't read) lets the call go ahead. Python doesn't trace a
hook, nor what it calls, so ``_Listener.refusal`` is tested on its own too; the listener's other lines stay
visible to a coverage run. The hook mustn't be marked traceable (``__cantrace__``): coverage on Python 3.14
raises audit events while holding its own lock, and tracing the hook then waits on that lock for ever.
"""

from __future__ import annotations

import collections
import contextlib
import importlib.machinery
import os
import shutil
import site
import socket
import sys
import sysconfig
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from latris.repo.layout import ProjectPaths
from latris.schema.recipes import Observation, Seen

LIMIT = 100  # how many distinct things one step's record lists; the rest are counted

_listener: _Listener | None = None
_installed = False
_install_lock = threading.Lock()

# Opening any of these for writing, or with a mode that can write.
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
# Code files: in a step's own folder, the source of a module loaded now may be read as text (a warning or
# ``inspect`` reading a step's line), besides what the import system loads, wherever it is.
_CODE_SUFFIXES = (*importlib.machinery.all_suffixes(), ".pth")
# Where the import system's own code is: an ``open`` made from there is a module (or its cached bytecode)
# being loaded, not data being read. Told by the frame that opened it, not by the file's name, since a step
# may keep data in a file named ``.py`` or under ``__pycache__``.
_IMPORTING = ("<frozen importlib._bootstrap", "<frozen zipimport")
# Not files in the sense meant: the devices and the kernel's views of the machine that libraries read for
# themselves (how many processors there are, how much memory, what the process may use). Named one by one,
# not as the whole of /dev, /proc and /sys: those also hold what a step may not read, such as this process's
# environment (``/proc/self/environ``), another process's files or a disk. Matched as the path was opened,
# as well as resolved: ``/proc/self`` resolves to this process's number.
_PSEUDO = ("/dev/null", "/dev/zero", "/dev/random", "/dev/urandom",
           "/proc/cpuinfo", "/proc/meminfo", "/proc/stat", "/proc/loadavg", "/proc/sys",
           "/proc/self/status", "/proc/self/stat", "/proc/self/statm", "/proc/self/cgroup",
           "/proc/self/mountinfo",
           "/sys/devices/system/cpu", "/sys/devices/system/node", "/sys/fs/cgroup", "/sys/kernel/mm")

# The system's shared read-only data, which libraries read for themselves: time zones (``zoneinfo``'s own
# path is added where it is read), the local zone, locale data, file types and the public certificates
# (``ssl``'s are added where they are read). Not the whole of ``/etc/ssl`` or ``/etc/pki``: private keys
# are kept there too.
_SHARED = ("/etc/localtime", "/etc/timezone", "/usr/share/zoneinfo", "/usr/lib/zoneinfo", "/usr/share/lib/zoneinfo",
           "/usr/share/locale", "/usr/lib/locale", "/usr/share/i18n", "/etc/mime.types", "/etc/ssl/certs",
           "/etc/ssl/cert.pem", "/etc/pki/tls/certs", "/etc/pki/tls/cert.pem", "/etc/pki/ca-trust/extracted",
           "/etc/ca-certificates", "/usr/share/ca-certificates", "/etc/apache2/mime.types", "/etc/httpd/mime.types",
           "/etc/httpd/conf/mime.types", "/usr/local/etc/mime.types", "/usr/local/etc/httpd/conf/mime.types")

# Each audit event that starts a process, and where in its arguments the program is: the first of them that
# names one. A ``PATH`` argument is the program's path, kept whole (it may have a space in it); a ``COMMAND``
# is a command line, whose program is its first word, or its first quoted part (in double or single quotes). On
# Linux and macOS ``subprocess.Popen`` always names its program first and hands a list. On Windows
# ``subprocess.Popen`` names no program unless the caller gave ``executable``; its second argument is then
# the command line, and ``_winapi.CreateProcess`` (which it calls there) is the same: the application name,
# usually none, then the command line.
_PATH, _COMMAND = "path", "command"
_PROCESS_EVENTS: dict[str, tuple[tuple[int, str], ...]] = {
    "subprocess.Popen": ((0, _PATH), (1, _COMMAND)), "os.system": ((0, _COMMAND),), "os.exec": ((0, _PATH),),
    "os.posix_spawn": ((0, _PATH),), "os.spawn": ((1, _PATH),), "os.startfile": ((0, _PATH),),
    "_winapi.CreateProcess": ((0, _PATH), (1, _COMMAND))}
_FORK_EVENTS = ("os.fork", "os.forkpty")
# Each that reaches for the network, and where its address is.
# None: the host and port are its first two arguments. A step is stopped for every one of them: looking a
# name up asks the network too, and hands the step what it answered.
_NETWORK_EVENTS = {"socket.connect": 1, "socket.sendto": 1, "socket.getaddrinfo": None, "socket.gethostbyname": 0,
                   "socket.gethostbyaddr": 0}
_LOOKUPS = frozenset({"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"})
# Where multiprocessing's own sockets are (a pool started through a fork server connects to one).
_POOL_SOCKET = "pymp-"

# Python's own stand-in for ``socket.socketpair`` where the system has none (Windows): it connects a socket to
# a listener it has just opened on the loopback address, checks the two ends are each other's, and reaches
# nothing else. asyncio's event loop makes such a pair to wake itself, and Zarr reads and writes through one, so
# on Windows a step handed a grid raised a connection where on Linux and macOS (a real ``socketpair``) it raises
# no event at all (latris#481). Told by the code that connected, ``socket.py``'s own function, and the address,
# the loopback one; any other connection from there, or a loopback one from anywhere else, is still stopped.
_PAIRING = frozenset({(os.path.normcase(socket.__file__), "_fallback_socketpair"),
                      (os.path.normcase(socket.__file__), "socketpair")})
_LOOPBACK = frozenset({"127.0.0.1", "::1"})

_O_ACCMODE = getattr(os, "O_ACCMODE", os.O_RDONLY | os.O_WRONLY | os.O_RDWR)


class StepStopped(Exception):
    """Raised on the event a step may not make, so it isn't made; the message says what to do instead."""


# The events the listener reads; the hook keeps no others.
_WANTED = frozenset({"open", *_PROCESS_EVENTS, *_FORK_EVENTS, *_NETWORK_EVENTS})


def _hook(event: str, args: tuple[Any, ...]) -> None:
    # Keeps the event, which the listener reads outside the hook, and, while a step runs, stops one it may not
    # make. Python doesn't trace an audit hook (nor what it calls), so the less that runs in here, the less a
    # coverage run can't see: ``_Listener.refusal`` is tested on its own too. Don't mark it ``__cantrace__``: on
    # Python 3.14 coverage restarts its tracer at the end of a run while holding its own lock, that raises
    # audit events, and tracing this hook then waits on the same lock forever.
    listener = _listener
    if listener is not None and event in _WANTED:
        if event == "socket.connect" and _pairing(sys._getframe(1), args):
            return  # Python pairing two sockets of its own, as the system's socketpair does unseen elsewhere
        # An open by the import system (code being loaded) or by one of Python's own folder walks reads no data.
        loading = event == "open" and (_loading(sys._getframe(1)) or _walking(sys._getframe(1)))
        listener.pending.append((event, args, loading))
        if listener.step is not None:
            refusal = listener.refusal(event, args, loading=loading)
            if refusal is not None:
                raise StepStopped(refusal)


def _import_system_files() -> tuple[str, ...]:
    """The import system's own source files, for a Python run without its frozen modules."""
    out: list[str] = []
    with contextlib.suppress(Exception):
        import importlib._bootstrap_external as external
        import zipimport

        for module in (external, importlib._bootstrap, zipimport):
            if module.__file__:
                out.append(os.path.normcase(os.path.realpath(module.__file__)))
    return tuple(out)


_IMPORT_FILES = _import_system_files()


def _loading(frame: Any) -> bool:
    """Whether *frame*, the code that made an ``open`` event, is the import system's: a module being loaded."""
    name = frame.f_code.co_filename
    return name.startswith(_IMPORTING) or os.path.normcase(name) in _IMPORT_FILES


# The folder walks of Python's own library that open a folder by its name inside another (``dir_fd``): removing
# a temporary folder with folders in it (``shutil.rmtree``), and ``os.fwalk``. Each opens only a folder, to list
# or remove it, and hands no file's data to anyone.
# ``os`` is a frozen module where Python is built so (its code then names ``<frozen os>``, not its file).
_WALKS = frozenset({(os.path.normcase(os.__file__), "_fwalk"), ("<frozen os>", "_fwalk"),
                    (os.path.normcase(shutil.__file__), "_rmtree_safe_fd"),
                    (os.path.normcase(shutil.__file__), "_rmtree_safe_fd_step")})


def _walking(frame: Any) -> bool:
    """Whether *frame*, the code that made an ``open`` event, is one of Python's own folder walks."""
    code = frame.f_code
    return (os.path.normcase(code.co_filename), code.co_name) in _WALKS


def _pairing(frame: Any, args: tuple[Any, ...]) -> bool:
    """Whether a ``socket.connect`` event, made by the code in *frame*, is Python's own stand-in for
    ``socket.socketpair`` connecting the pair it is making (``_PAIRING``): from that function, to the loopback
    address."""
    code = frame.f_code
    if (os.path.normcase(code.co_filename), code.co_name) not in _PAIRING:
        return False
    address = args[1] if len(args) > 1 else None
    return isinstance(address, tuple) and len(address) >= 2 and address[0] in _LOOPBACK


def _install() -> None:
    global _installed
    with _install_lock:
        if not _installed:
            sys.addaudithook(_hook)
            _installed = True


def is_listening() -> bool:
    """Whether a listener is set now (none is, outside ``listening``). For tests: it is how they see that
    the listener was cleared, whatever the block did; ``listening`` itself reads the name directly."""
    return _listener is not None


def _standard_library_zips() -> set[str]:
    """The standard library as one zip (``python313.zip``) where Python itself puts it: beside its library
    folder in its base installation (``lib/`` on Linux and macOS, the installation's own folder on Windows).
    ``sys.path`` names it whether or not it is there, and the import system looks in it: opening it, or failing
    to, is Python's own (latris#372). A zip of that name anywhere else is a file like any other."""
    name = f"python{sys.version_info.major}{sys.version_info.minor}.zip"
    homes = {sys.base_prefix, sys.base_exec_prefix}
    folders = {os.path.normcase(os.path.abspath(os.path.join(home, sub)))
               for home in homes if home for sub in ("", "lib", sys.platlibdir)}
    return {p for p in sys.path if p and os.path.basename(p).lower() == name
            and os.path.normcase(os.path.dirname(os.path.abspath(p))) in folders}


def _pythons_own_folders() -> tuple[str, ...]:
    """Where Python and its installed packages live, and the system's shared data libraries read for
    themselves: reads there are the interpreter's own, or a library's."""
    places: set[str] = set(_SHARED)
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
    with contextlib.suppress(Exception):  # where ssl finds certificates
        import ssl

        found = ssl.get_default_verify_paths()
        places.update(p for p in (found.cafile, found.capath, found.openssl_cafile, found.openssl_capath) if p)
    places.update(p for p in sys.path if p and os.path.basename(p.rstrip("/\\")) in ("site-packages", "dist-packages"))
    places.update(_standard_library_zips())
    out: set[str] = set()
    for place in places:
        if place:
            out.add(os.path.abspath(place))
            out.add(os.path.realpath(place))
    return tuple(sorted(out))


def _state(real: str) -> tuple[int, int, int] | None:
    """A file's identity, last change and size, to tell whether it changed; None when it can't be read."""
    try:
        found = os.stat(real)
    except OSError:
        return None
    return found.st_ino, found.st_mtime_ns, found.st_size


def _loaded_source(real: str) -> bool:
    """Whether *real* is the source file of a module loaded now (a step's file, or a helper it imported):
    code, not data kept in a file named like code."""
    key = os.path.normcase(real)
    for module in list(sys.modules.values()):
        try:
            file = vars(module).get("__file__")
        except TypeError:  # not a module: nothing to compare
            continue
        if isinstance(file, str) and os.path.normcase(os.path.realpath(file)) == key:
            return True
    return False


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
    if text[0] in "\"'":  # a quoted program with a space in it: "…" on Windows or in a shell, '…' in a shell
        quoted, closed, _ = text[1:].partition(text[0])
        if closed:
            return quoted.strip() or None
        text = text[1:]  # no closing quote: read as a plain command line, so no argument comes with it
    words = text.split()
    return words[0] if words else None


def _started(event: str, args: tuple[Any, ...]) -> str | None:
    """The program a process event (one of ``_PROCESS_EVENTS``) starts: the first of its arguments that names
    one, or None."""
    return next((found for index, given_as in _PROCESS_EVENTS[event] if len(args) > index
                 for found in [_program(args[index], given_as)] if found), None)


def _address(value: Any) -> str | None:
    if isinstance(value, tuple) and len(value) >= 2:
        host = _text(value[0])
        return f"{host}:{value[1]}" if host else None
    return _text(value)


class _Listener:
    """Notes what the events say, once each, in the order first seen."""

    def __init__(self, root: Path, *, step: str | None = None, allowed: tuple[Path, ...] = (),
                 store: Path | None = None, writing: tuple[Path, ...] = ()) -> None:
        self._root = os.path.realpath(root)
        self._steps = os.path.realpath(ProjectPaths(root).data_steps_dir)  # the project's step code
        self._own = _pythons_own_folders()
        self.step = step  # the step being run, when what it may not do is stopped; None only observes
        self._allowed = frozenset(os.path.normcase(os.path.realpath(p)) for p in allowed)
        self._store = os.path.realpath(store) if store is not None else None
        # Empty folders the runner made for what is being written while it listens (a lazy grid computed into
        # the store's scratch folder): what is in them is that writing's own, never read from elsewhere.
        self._writing = tuple(os.path.realpath(p) for p in writing)
        # Files the step set out to make (create, or empty) and may read back once it has: each with what it
        # was before (None: not there), since the hook runs before the open, which may yet fail.
        self._made: dict[str, tuple[int, int, int] | None] = {}
        self.stopped: str | None = None  # why the step was stopped, the first time it was
        self.seen: dict[tuple[str, str, str | None, bool], Seen] = {}
        self._beyond: set[tuple[str, str, str | None, bool]] = set()  # seen past the limit: counted, once each
        self.pending: collections.deque[tuple[str, tuple[Any, ...], bool]] = collections.deque()  # kept by the hook

    def _note(self, kind: str, what: str, mode: str | None = None, *, outside: bool = False) -> None:
        key = (kind, what, mode, outside)
        if key in self.seen:
            return
        if len(self.seen) >= LIMIT:
            self._beyond.add(key)
            return
        self.seen[key] = Seen(kind=kind, what=what, mode=mode, outside=outside)  # type: ignore[arg-type]

    def _file(self, path: str, *, loading: bool = False) -> tuple[str, bool] | None:
        """*path* as the record writes it, and whether it is outside the project: inside, its path from the
        project's folder; outside, its file name alone, since the record is committed and a full path would
        put a path of this machine (a user name, a folder's name) into it. None for code being loaded (by
        the import system, *loading*), a code file of the project's steps, one of Python's own files, or a
        device."""
        if loading:
            return None
        absolute = os.path.abspath(path)
        real = os.path.realpath(absolute)
        if absolute.lower().endswith(_CODE_SUFFIXES) and _under(real, (self._steps,)) and _loaded_source(real):
            return None
        if _under(absolute, self._own) or _under(real, self._own) or _under(absolute, _PSEUDO) or _under(real, _PSEUDO):
            return None
        if _under(real, (self._root,)):
            return Path(os.path.relpath(real, self._root)).as_posix(), False
        return (Path(real).name or Path(real).as_posix()), True

    def _made_it(self, key: str, real: str) -> bool:
        """Whether what *real* holds now is the step's own: it set out to make it, and the open did. A file
        that was there and is just as it was (the open to empty it failed, say) still holds what it held."""
        if key not in self._made:
            return False
        before = self._made[key]
        return before is None or before[2] == 0 or _state(real) != before

    def __call__(self) -> Observation:
        return self.observation()

    def refusal(self, event: str, args: tuple[Any, ...], *, loading: bool = False) -> str | None:
        """Why the step may not make this event, or None when it may; the first reason is kept in
        ``stopped``. *loading*: the import system made it (a module being loaded). Called in the hook, so it
        never raises: an event it can't read is let through."""
        try:
            reason = self._refusal(event, args, loading)
        except Exception:  # noqa: BLE001 - a malformed event is no reason to stop a step
            return None
        if reason is not None and self.stopped is None:
            self.stopped = reason
        return reason

    def _refusal(self, event: str, args: tuple[Any, ...], loading: bool = False) -> str | None:
        step = f"Step `{self.step}`"
        handed = "A step reads only what it is handed"
        if event == "open":
            return self._file_refusal(step, handed, args, loading)
        if event in _FORK_EVENTS:
            return (f"{step} started a copy of itself (a process pool, say). Where heavy work runs is the "
                    "runner's choice, not the step's: do the work in the step itself (dask's default threads are "
                    "fine), without starting processes or a cluster.")
        if event in _PROCESS_EVENTS:
            program = _started(event, args)
            return (f"{step} started a process (`{Path(program).name if program else 'a process'}`), and what a "
                    "process reads can't be seen. Where heavy work runs is the runner's choice, not the step's: do "
                    "the work in the step itself (dask's default threads are fine), without starting processes or "
                    "a cluster. Data it fetched goes under `datasets:` at the top of the recipe, passed in as an "
                    "input.")
        if event in _LOOKUPS:
            if not args:
                return None  # an event that doesn't say what: let it go ahead, as any unreadable one
            name = _address(args[:2] if _NETWORK_EVENTS[event] is None else args[0])
            return (f"{step} looked up `{name or 'a name'}` on the network. {handed}: fetch the data before the "
                    "run, add it under `datasets:` at the top of the recipe and pass it in as an input.")
        if event in _NETWORK_EVENTS:
            if len(args) < 2:
                return None  # an event that doesn't say where: let it go ahead, as any unreadable one
            address = _address(args[1])
            if address is not None and _POOL_SOCKET in address:
                return (f"{step} started a process pool. Where heavy work runs is the runner's choice, not the "
                        "step's: do the work in the step itself (dask's default threads are fine), without "
                        "starting processes or a cluster.")
            return (f"{step} connected to `{address or 'the network'}`. {handed}: fetch the data before the run, "
                    "add it under `datasets:` at the top of the recipe and pass it in as an input.")
        return None

    def _file_refusal(self, step: str, handed: str, args: tuple[Any, ...], loading: bool = False) -> str | None:
        path = _text(args[0]) if args else None
        if path is None:
            return None  # a file descriptor: whatever opened it was seen then
        mode, flags = (*args[1:3], None, None)[:2]
        absolute = os.path.abspath(path)
        real = os.path.realpath(absolute)
        key = os.path.normcase(real)
        if isinstance(flags, int):
            reads = flags & _O_ACCMODE != os.O_WRONLY
            empties = bool(flags & os.O_TRUNC)
            creates = bool(flags & os.O_CREAT)
        else:
            reads = isinstance(mode, str) and ("r" in mode or "+" in mode)
            empties = isinstance(mode, str) and "w" in mode
            creates = isinstance(mode, str) and any(letter in mode for letter in "wxa")
        folder_only = isinstance(flags, int) and bool(flags & getattr(os, "O_DIRECTORY", 0))
        if reads and not empties and not loading and not folder_only and not os.path.isabs(path):
            # The event names the file as it was asked for, not the folder a relative name was opened in
            # (``os.open(name, dir_fd=…)``), so which file a relative name reads can't be told: it is stopped,
            # whatever is at that name in the folder the step runs in. Named by its file name alone, as the
            # record names a file outside the project: the record is committed.
            return (f"{step} opened `{Path(path).name or 'a file'}` by a name relative to a folder, so which file "
                    f"it read can't be told. {handed}: add it under `datasets:` at the top of the recipe and pass "
                    "it in as an input. A scratch file goes in a temporary folder (`tempfile`), named in full.")
        if os.path.isdir(real):
            return None  # a folder (removing one opens it; so does a nameless temporary file): no data in it
        exists = os.path.exists(real)
        if empties or (creates and not exists):
            self._made.setdefault(key, _state(real) if exists else None)
        if not reads or empties or not exists:
            return None  # nothing that was there before is read
        if self._its_own(key, real, path, loading):
            return None
        if self._store is not None and _under(real, (self._store,)):
            return (f"{step} opened a stored table that isn't one of its own inputs. {handed}: name the step or "
                    "dataset it needs under the step's `inputs:`.")
        shown = self._file(path)
        assert shown is not None
        return (f"{step} opened `{shown[0]}`. {handed}: add it under `datasets:` at the top of the recipe and "
                "pass it in as an input.")

    def _its_own(self, key: str, real: str, path: str, loading: bool) -> bool:
        """Whether a file that was there before may be read: one the step made, one it was handed, one being
        written for it, or one that isn't data (its code, a library's own files)."""
        return (self._made_it(key, real) or key in self._allowed or _under(real, self._writing)
                or self._file(path, loading=loading) is None)

    def read(self, event: str, args: tuple[Any, ...], loading: bool = False) -> None:
        """Note what one event says. A file the step was handed (``allowed``) isn't noted: reading it, lazily,
        is reading what it was given, not something beyond it."""
        if event == "open":
            path = _text(args[0]) if args else None
            real = os.path.realpath(os.path.abspath(path)) if path is not None else ""
            if path is not None and os.path.normcase(real) not in self._allowed and not _under(real, self._writing):
                shown = self._file(path, loading=loading)
                if shown is not None:
                    mode, flags = (*args[1:3], None, None)[:2]
                    self._note("file", shown[0], _opened_to(mode, flags), outside=shown[1])
        elif event in _PROCESS_EVENTS:
            self._note("process", _started(event, args) or "(a process)")
        elif event in _FORK_EVENTS:
            self._note("process", "(a copy of this process)")
        elif event in _NETWORK_EVENTS:
            place = _NETWORK_EVENTS[event]
            address = _address(args[:2] if place is None else args[place] if len(args) > place else None)
            self._note("network", address or "(an address)")

    def read_pending(self) -> None:
        """Read what the hook kept, in order. An event that can't be read is dropped."""
        while self.pending:
            event, args, loading = self.pending.popleft()
            try:
                self.read(event, args, loading)
            except Exception:  # noqa: BLE001 - a malformed event is no reason to fail the step's run
                continue

    def observation(self) -> Observation:
        self.read_pending()
        return Observation(seen=list(self.seen.values()), more=len(self._beyond))


@contextlib.contextmanager
def listening(root: Path, *, step: str | None = None, allowed: tuple[Path, ...] = (),
              store: Path | None = None, writing: tuple[Path, ...] = ()) -> Iterator[_Listener]:
    """Listen while the block runs; what it yields, called, gives the observation so far. Given the *step*'s
    name, what a step may not do is stopped (``StepStopped``, and the listener's ``stopped`` says why);
    *allowed* are the store objects it may read, by their paths, and *store* the store's folder, so a stored
    table that isn't one of them is named as one. The listener is cleared on the way out, whatever the block
    did. *writing* are empty folders the runner is writing into while it listens: what is in them is
    neither stopped nor noted."""
    global _listener
    if _listener is not None:
        raise RuntimeError("a step is already being observed: steps run one at a time")
    listener = _Listener(root, step=step, allowed=allowed, store=store, writing=writing)
    _install()
    _listener = listener
    try:
        yield listener
    finally:
        _listener = None
