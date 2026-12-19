"""A remote for the data store: a place objects are pushed to and pulled from
(docs/engineering/DATA.md → "No data in git").

A remote holds objects the way the local store does, ``objects/<first 2 hex>/<remaining 62 hex>`` under
its place, so a folder remote can be read by eye and copied with any tool. Two kinds:

- **a folder** (a path; read from the project's root when relative), with no dependency;
- **a URL** (``s3://…``, ``gs://…``, ``https://…``, ``memory://…``), through ``fsspec``, the optional extra
  ``remote``. Without it a URL is refused with what to install. Credentials are the filesystem library's
  business (the environment, its own configuration): none is read from the project.

Both keep the store's promises on arrival: an object is written under a temporary name, read back and
hashed there, and moved to its name only when it is whole and is the object it claims to be. So a remote
never holds a partial object under a fingerprint, and one that arrived changed is refused, never kept.
A folder's move is one step. A filesystem library's may be a copy and a delete; when that fails, what is
under the object's name is hashed: bytes that are the object stay (another copy of the project may have
pushed it at the same moment); otherwise the whole object is written over the name from the checked
temporary copy, and only if that fails too is what is there removed. No filesystem library offers "remove
this only if it is still what I read", so in that last case an object another writer publishes in the
same instant can be removed with it; the next push sends it again, and a pull meanwhile reports it missing,
never wrong. If the place can't be reached at all the move's error is raised, and a pull of what was left
refuses it by its hash.
An object read *from* a remote is checked by the local store as it arrives (``store.receive``).

This module reads and writes the remote's place only. The local store's folder is ``repo/store.py``'s.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import secrets
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Protocol

from latris.repo.store import CorruptObjectError, MissingObjectError, StoreError
from latris.repo.yaml_io import atomic_replace
from latris.schema.data_remote import is_url
from latris.schema.fingerprint import fingerprint_hex

_BLOCK = 1024 * 1024  # bytes read at a time
INSTALL_HINT = 'pip install "latris[remote]"'


class RemoteError(StoreError):
    """The remote can't be reached or used; the message says why and what to do."""


class Remote(Protocol):
    """A place that holds objects by fingerprint."""

    location: str

    def has(self, fingerprint: str) -> bool:
        """Whether the remote holds the object."""

    def read(self, fingerprint: str) -> Iterator[bytes]:
        """The object's bytes, a block at a time; ``MissingObjectError`` when the remote lacks it.
        Not checked here: the store checks them as they arrive."""

    def write(self, fingerprint: str, chunks: Iterator[bytes]) -> None:
        """Put the object there, checked on arrival; ``CorruptObjectError`` (and nothing kept) when what
        arrived isn't the object."""


def open_remote(location: str, root: Path) -> Remote:
    """The remote at *location*: a URL through ``fsspec``, anything else a folder (from *root* when relative)."""
    if is_url(location):
        return _FilesystemRemote(location)
    folder = Path(location).expanduser()
    return _FolderRemote(location, folder if folder.is_absolute() else root / folder)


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

    def has(self, fingerprint: str) -> bool:
        return self._object(fingerprint).is_file()

    def read(self, fingerprint: str) -> Iterator[bytes]:
        target = self._object(fingerprint)
        if not target.is_file():
            raise MissingObjectError(fingerprint)
        return _blocks(target)

    def write(self, fingerprint: str, chunks: Iterator[bytes]) -> None:
        target = self._object(fingerprint)
        tmp_dir = self._folder / "tmp"
        try:
            tmp_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=tmp_dir, prefix="put-", suffix=".part")
        except OSError as exc:
            raise RemoteError(f"can't write to the remote {self.location!r}: {exc}") from exc
        tmp = Path(tmp_name)
        try:
            sent = hashlib.sha256()
            with os.fdopen(fd, "wb") as out:
                for chunk in chunks:
                    sent.update(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            landed = hashlib.sha256()
            for chunk in _blocks(tmp):
                landed.update(chunk)
            _arrived(fingerprint, sent.hexdigest(), landed.hexdigest())
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                atomic_replace(tmp, target)
        finally:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()


def _blocks(path: Path) -> Iterator[bytes]:
    with open(path, "rb") as fh:
        while chunk := fh.read(_BLOCK):
            yield chunk


class _FilesystemRemote:
    """A URL remote, through ``fsspec``."""

    def __init__(self, location: str) -> None:
        self.location = location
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
            self._fs, base = fsspec.core.url_to_fs(location)
        except (ImportError, ValueError) as exc:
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
            raise RemoteError(f"can't {what} the remote {self.location!r}: {exc}") from exc

    def has(self, fingerprint: str) -> bool:
        return bool(self._do("read", self._fs.isfile, self._object(fingerprint)))

    def _settle_failed_move(self, fingerprint: str, target: str, tmp: str) -> bool:
        """After a move into *target* failed: put the object right there, and say whether it now is.

        Not every filesystem moves in one step: one that copies and then deletes can stop with part of
        the object under its name. And the remote is shared: another copy of the project may publish the
        same object at any moment. So nothing is removed while it can be helped. What is under the name
        is hashed, and bytes that are the object are kept, whoever put them there. Otherwise the whole
        object is written over the name from the temporary copy, which was checked: writing an object's
        own bytes can't harm one another writer publishes meanwhile. Only when that fails too, and what
        is under the name still isn't the object, is it removed, since a partial object left under a
        fingerprint would be taken as there by every later push."""
        expected = fingerprint_hex(fingerprint)
        try:
            if self._hash_at(target) == expected:
                return True
            with contextlib.suppress(Exception):
                if self._fs.exists(tmp):
                    out = self._fs.open(target, "wb")
                    try:
                        for chunk in self._blocks(tmp):
                            out.write(chunk)
                    finally:
                        out.close()
            if self._hash_at(target) == expected:
                return True
            if self._fs.exists(target):
                self._fs.rm(target)
        except Exception:  # noqa: BLE001 - the place can't be reached to look or to mend: the move's error stands
            return False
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
            out = self._do("write to", self._fs.open, tmp, "wb")
            try:
                for chunk in chunks:
                    sent.update(chunk)
                    self._do("write to", out.write, chunk)
            finally:
                self._do("write to", out.close)
            landed = hashlib.sha256()
            for chunk in self._blocks(tmp):
                landed.update(chunk)
            _arrived(fingerprint, sent.hexdigest(), landed.hexdigest())
            if not self.has(fingerprint):
                self._do("write to", self._fs.makedirs, target.rsplit("/", 1)[0], exist_ok=True)
                try:
                    self._do("write to", self._fs.mv, tmp, target)
                except BaseException:
                    if not self._settle_failed_move(fingerprint, target, tmp):
                        raise
        finally:
            with contextlib.suppress(Exception):
                if self._fs.exists(tmp):
                    self._fs.rm(tmp)
