"""A remote for the data store: a place objects are pushed to and pulled from
(docs/engineering/DATA.md → "No data in git").

A remote holds objects the way the local store does, ``objects/<first 2 hex>/<remaining 62 hex>`` under
its place, so a folder remote can be read by eye and copied with any tool. Two kinds:

- **a folder** (a path; read from the project's root when relative), with no dependency;
- **a URL** (``s3://…``, ``gs://…``, ``https://…``, ``memory://…``), through ``fsspec``, the optional extra
  ``remote``. Without it a URL is refused with what to install. Credentials are the filesystem library's
  business (the environment, its own configuration): none is read from the project.

A caller that holds a credential for the place hands it over as *options*, which go to the filesystem
library and nowhere else: not to disk, not into the environment, and never into a message (``_do`` takes
their values out of whatever the library says). One that lapses is a ``RenewedRemote``: it asks its
caller for a new one shortly before the old one ends, and opens the place again with it. Who gives the
credential is not this module's business (``operations/data_remote_shared.py``: the collaboration
service, for a shared project).

Both keep the store's promises on arrival: an object is written under a temporary name, read back and
hashed there, and moved to its name only when it is whole and is the object it claims to be. One that
arrived changed is refused, never kept.

**An object's name is only ever given by a move, and nothing under it is removed or written in place.**
A remote is shared: another copy of the project may publish the same object at any moment, and no
filesystem library offers "do this only if the name still holds what I read". A removal could take away
an object someone else had just put there, and so could writing over the name in place, if that write
stopped part-way. So the one thing done to an object's name is the filesystem's own move of the checked
temporary copy onto it: one step for a folder and for most places, and where it isn't (a library whose
move is a copy and a delete) the only publication the place has. When a move fails, what is under the
name is hashed: bytes that are the object stand, whoever put them there; otherwise the move's error is
raised and part of the object may be left under its name. It doesn't pass for the object: the sender
tells ``has`` the object's length, a file of another length under the name doesn't count, and the next
``write`` moves the whole object onto it. A pull of what was left refuses it by its hash.
An object read *from* a remote is checked by the local store as it arrives (``store.receive``).

This module reads and writes the remote's place only. The local store's folder is ``repo/store.py``'s.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
import tempfile
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from latris.repo.store import CorruptObjectError, MissingObjectError, StoreError
from latris.repo.yaml_io import atomic_replace
from latris.schema.common import now_utc
from latris.schema.data_remote import is_url
from latris.schema.fingerprint import fingerprint_hex

_BLOCK = 1024 * 1024  # bytes read at a time
INSTALL_HINT = 'pip install "latris[remote]"'
_SECRET_LENGTH = 8  # the shortest credential value kept out of messages


class RemoteError(StoreError):
    """The remote can't be reached or used; the message says why and what to do."""


class Remote(Protocol):
    """A place that holds objects by fingerprint."""

    location: str

    def has(self, fingerprint: str, size: int | None = None) -> bool:
        """Whether the remote holds the object. With *size*, the object's length in bytes, a file of
        another length under the object's name doesn't count: it is part of the object, left by a write
        that failed where it couldn't be put right. Whoever has the object knows its length and gives it."""

    def read(self, fingerprint: str) -> Iterator[bytes]:
        """The object's bytes, a block at a time; ``MissingObjectError`` when the remote lacks it.
        Not checked here: the store checks them as they arrive."""

    def write(self, fingerprint: str, chunks: Iterator[bytes]) -> None:
        """Put the object there, checked on arrival; ``CorruptObjectError`` (and nothing kept) when what
        arrived isn't the object."""


def open_remote(location: str, root: Path, options: Mapping[str, str] | None = None) -> Remote:
    """The remote at *location*: a URL through ``fsspec``, anything else a folder (from *root* when relative).

    *options* is a credential for the place, as the filesystem library takes it (its own option names).
    A folder needs none and ignores them."""
    if is_url(location):
        return _FilesystemRemote(location, options)
    folder = Path(location).expanduser()
    return _FolderRemote(location, folder if folder.is_absolute() else root / folder)


@dataclass(frozen=True)
class Access:
    """A credential for a remote's place that lapses: what the filesystem library is given (*options*,
    under its own option names) and when it stops working. Held in memory only; its values aren't shown."""

    options: Mapping[str, str] = field(repr=False)
    expires_at: datetime


# A credential this close to its end is replaced before the next object is looked for, read or written,
# so one object's transfer doesn't begin on a credential about to stop.
RENEW_BEFORE = timedelta(minutes=5)


class RenewedRemote:
    """A remote reached with a credential that lapses. *access* gives a fresh one each time it is called
    (and raises, in words, when none can be had). It is asked when the remote is first used, and again
    whenever the one held is within ``RENEW_BEFORE`` of its end; the place is then opened anew with it."""

    def __init__(self, location: str, root: Path, access: Callable[[], Access]) -> None:
        self.location = location
        self._root = root
        self._access = access
        self._held: Access | None = None
        self._remote: Remote | None = None

    def _current(self) -> Remote:
        if self._remote is None or self._held is None or now_utc() >= self._held.expires_at - RENEW_BEFORE:
            self._held = self._access()
            self._remote = open_remote(self.location, self._root, self._held.options)
        return self._remote

    def has(self, fingerprint: str, size: int | None = None) -> bool:
        return self._current().has(fingerprint, size)

    def read(self, fingerprint: str) -> Iterator[bytes]:
        return self._current().read(fingerprint)

    def write(self, fingerprint: str, chunks: Iterator[bytes]) -> None:
        self._current().write(fingerprint, chunks)


def _place(hexdigest: str) -> tuple[str, str, str]:
    return ("objects", hexdigest[:2], hexdigest[2:])


def _arrived(fingerprint: str, sent: str, landed: str) -> None:
    """Refuse an object whose bytes, as sent or as they landed, aren't the ones its fingerprint names."""
    expected = fingerprint_hex(fingerprint)
    if sent != expected:
        raise CorruptObjectError(fingerprint, "its content here no longer matches its fingerprint, so it wasn't sent")
    if landed != expected:
        raise CorruptObjectError(fingerprint, "it arrived on the remote changed, and wasn't kept there")


class _FolderRemote:
    def __init__(self, location: str, folder: Path) -> None:
        self.location = location
        self._folder = folder

    def _object(self, fingerprint: str) -> Path:
        return self._folder.joinpath(*_place(fingerprint_hex(fingerprint)))

    def has(self, fingerprint: str, size: int | None = None) -> bool:
        target = self._object(fingerprint)
        try:
            return target.is_file() and (size is None or target.stat().st_size == size)
        except OSError:
            return False

    def _failed(self, what: str, exc: OSError) -> RemoteError:
        return RemoteError(f"can't {what} the remote {self.location!r}: {exc}")

    def read(self, fingerprint: str) -> Iterator[bytes]:
        target = self._object(fingerprint)
        if not target.is_file():
            raise MissingObjectError(fingerprint)
        return self._read(target)

    def _read(self, path: Path) -> Iterator[bytes]:
        """The file's bytes, a block at a time; a failure of the folder is said as the remote's."""
        try:
            yield from _blocks(path)
        except OSError as exc:
            raise self._failed("read", exc) from exc

    def write(self, fingerprint: str, chunks: Iterator[bytes]) -> None:
        """Every failure of the folder is a ``RemoteError`` naming the remote, and the object isn't kept.
        What the source of *chunks* raises, and an interruption, pass through as they are."""
        target = self._object(fingerprint)
        tmp_dir = self._folder / "tmp"
        try:
            tmp_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=tmp_dir, prefix="put-", suffix=".part")
        except OSError as exc:
            raise self._failed("write to", exc) from exc
        tmp = Path(tmp_name)
        try:
            sent = hashlib.sha256()
            size = 0
            try:
                out = os.fdopen(fd, "wb")
            except OSError as exc:
                with contextlib.suppress(OSError):
                    os.close(fd)
                raise self._failed("write to", exc) from exc
            try:
                for chunk in chunks:  # what the source raises is the source's, and passes through
                    sent.update(chunk)
                    size += len(chunk)
                    try:
                        out.write(chunk)
                    except OSError as exc:
                        raise self._failed("write to", exc) from exc
                try:
                    out.flush()
                    os.fsync(out.fileno())
                except OSError as exc:
                    raise self._failed("write to", exc) from exc
            except BaseException:  # failing already: what closing says is not what went wrong
                with contextlib.suppress(OSError):
                    out.close()
                raise
            try:
                out.close()  # a filesystem may report a write it put off only here
            except OSError as exc:
                raise self._failed("write to", exc) from exc
            landed = hashlib.sha256()
            for chunk in self._read(tmp):
                landed.update(chunk)
            _arrived(fingerprint, sent.hexdigest(), landed.hexdigest())
            if not self.has(fingerprint, size):  # absent, or a file of another length: replaced in one step
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    atomic_replace(tmp, target)
                except OSError as exc:
                    raise RemoteError(
                        f"can't write to the remote {self.location!r}: {exc}. The object {fingerprint} "
                        "wasn't kept there; push again when the remote can be written to"
                    ) from exc
        finally:
            with contextlib.suppress(OSError):
                tmp.unlink()


def _blocks(path: Path) -> Iterator[bytes]:
    with open(path, "rb") as fh:
        while chunk := fh.read(_BLOCK):
            yield chunk


class _FilesystemRemote:
    """A URL remote, through ``fsspec``."""

    def __init__(self, location: str, options: Mapping[str, str] | None = None) -> None:
        self.location = location
        # A credential's values, so that nothing the library says about a failure repeats one. A value
        # too short to be a key or a signature (an account's name, a region) is left: taking a few
        # letters out of every message would only garble it.
        self._secrets = [str(v) for v in (options or {}).values() if len(str(v)) >= _SECRET_LENGTH]
        try:
            import fsspec
        except ImportError as exc:
            raise RemoteError(
                f"the remote {location!r} is a URL, which needs the filesystem library fsspec: {INSTALL_HINT} "
                "(and the fsspec package for that kind of place, such as s3fs or gcsfs). A folder remote "
                "needs nothing"
            ) from exc
        if any(ch in location for ch in "*[]"):
            raise RemoteError(
                f"the remote {location!r} has a character the filesystem library reads as a pattern "
                "(*, [ or ]); name a place without one"
            )
        try:
            if options:
                # Not kept among the filesystems the library remembers: one opened with a credential
                # would go on being handed out, credential and all, after it lapsed.
                self._fs, base = fsspec.core.url_to_fs(location, skip_instance_cache=True, **options)
            else:
                self._fs, base = fsspec.core.url_to_fs(location)
        except (ImportError, ValueError) as exc:
            if self._secrets:
                raise RemoteError(f"can't open the remote {location!r}: {self._said(exc)}") from None
            raise RemoteError(f"can't open the remote {location!r}: {exc}") from exc
        self._base = str(base).rstrip("/")

    def _object(self, fingerprint: str) -> str:
        return "/".join((self._base, *_place(fingerprint_hex(fingerprint))))

    def _do(self, what: str, fn: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except (StoreError, FileNotFoundError):
            raise
        except Exception as exc:  # noqa: BLE001 - every filesystem raises its own; say which remote and what
            if self._secrets:
                # The library's own error isn't chained: its message, or the request it quotes, may
                # carry the credential, and a traceback prints the chain.
                raise RemoteError(f"can't {what} the remote {self.location!r}: {self._said(exc)}") from None
            raise RemoteError(f"can't {what} the remote {self.location!r}: {exc}") from exc

    def _said(self, exc: BaseException) -> str:
        """What *exc* says, with every value of the credential taken out."""
        message = str(exc)
        for secret in self._secrets:
            message = message.replace(secret, "(credential)")
        return message

    def has(self, fingerprint: str, size: int | None = None) -> bool:
        target = self._object(fingerprint)
        if not self._do("read", self._fs.isfile, target):
            return False
        return size is None or int(self._do("read", self._fs.size, target)) == size

    def _is_the_object(self, fingerprint: str, target: str) -> bool:
        """After a move onto *target* failed: whether what is under the name is the object all the same
        (another copy of the project published it first, or the move did its work before it failed).
        Only looks. What is there is never removed and never written over in place: either could destroy
        an object another writer had just published (the module's docstring says what happens to a part
        left there)."""
        try:
            return self._hash_at(target) == fingerprint_hex(fingerprint)
        except Exception:  # noqa: BLE001 - the place can't be reached to look: the move's error stands
            return False

    def _hash_at(self, path: str) -> str | None:
        """The SHA-256 of the file at *path* on the remote, or ``None`` when there is none."""
        if not self._fs.exists(path):
            return None
        digest = hashlib.sha256()
        for chunk in self._blocks(path):
            digest.update(chunk)
        return digest.hexdigest()

    def read(self, fingerprint: str) -> Iterator[bytes]:
        if not self.has(fingerprint):
            raise MissingObjectError(fingerprint)
        return self._blocks(self._object(fingerprint))

    def _blocks(self, path: str) -> Iterator[bytes]:
        fh = self._do("read", self._fs.open, path, "rb")
        try:
            while chunk := self._do("read", fh.read, _BLOCK):
                yield chunk
        finally:
            fh.close()

    def write(self, fingerprint: str, chunks: Iterator[bytes]) -> None:
        target = self._object(fingerprint)
        tmp = f"{self._base}/tmp/put-{secrets.token_hex(8)}.part"
        try:
            self._do("write to", self._fs.makedirs, f"{self._base}/tmp", exist_ok=True)
            sent = hashlib.sha256()
            size = 0
            out = self._do("write to", self._fs.open, tmp, "wb")
            try:
                for chunk in chunks:
                    sent.update(chunk)
                    size += len(chunk)
                    self._do("write to", out.write, chunk)
            finally:
                self._do("write to", out.close)
            landed = hashlib.sha256()
            for chunk in self._blocks(tmp):
                landed.update(chunk)
            _arrived(fingerprint, sent.hexdigest(), landed.hexdigest())
            if self.has(fingerprint, size):
                return
            part = self.has(fingerprint)  # something of another length is under the name: part of the object
            self._do("write to", self._fs.makedirs, target.rsplit("/", 1)[0], exist_ok=True)
            try:
                self._do("write to", self._fs.mv, tmp, target)
            except Exception as exc:  # an interruption (Ctrl-C) is not looked into: it is passed on
                if self._is_the_object(fingerprint, target):
                    return
                if part:
                    raise RemoteError(
                        f"the remote {self.location!r} holds part of the object {fingerprint} under its name, "
                        f"left by a write that failed, and the whole object couldn't be moved onto it ({exc}); "
                        "push again when the remote can be written to"
                    ) from exc
                raise
        finally:
            with contextlib.suppress(Exception):
                if self._fs.exists(tmp):
                    self._fs.rm(tmp)
