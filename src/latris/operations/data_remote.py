"""The data store's remote: naming it, and pushing and pulling the objects a project needs
(docs/engineering/DATA.md → "No data in git").

A project cloned elsewhere has its files and none of its data. ``pull`` fetches from the remote every
object the project refers to and doesn't hold; ``push`` sends every one the remote lacks. Both check an
object's fingerprint as it arrives and keep nothing that fails (``repo/store.py``, ``repo/store_remote.py``).

**Which objects a project needs** is ``needed_objects``: every fingerprint the project's files, as checked
out, refer to. Each kind of file that refers to stored objects adds one function to ``REFERRERS``; nothing
else has to change for ``push``, ``pull`` and ``data store status`` to cover it. Nothing refers to an object
yet: recipes' run records (#358) and datasets' registrations (#363) will.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from latris.operations.commit import auto_commit
from latris.repo import store, store_remote
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, load_model
from latris.schema.data_remote import DataRemote, is_url, validate_location
from latris.schema.fingerprint import validate_fingerprint

# What refers to stored objects: each function takes the project's root and gives the fingerprints its
# kind of file names. Recipes and datasets add theirs here.
REFERRERS: list[Callable[[Path], Iterable[str]]] = []


def needed_objects(root: Path) -> list[str]:
    """Every object the project, as checked out, refers to: fingerprints, each once, in order."""
    found: set[str] = set()
    for referrer in REFERRERS:
        found.update(validate_fingerprint(fp) for fp in referrer(root))
    return sorted(found)


def missing_objects(root: Path) -> list[str]:
    """The objects the project refers to that the local store doesn't hold."""
    return [fp for fp in needed_objects(root) if not store.has(root, fp)]


# ── The remote's name ──────────────────────────────────────────────────────────────────────────────────


def get_remote(*, root: Path | None = None) -> DataRemote | None:
    """The project's remote, or ``None`` when none is set."""
    path = require_project(root).data_remote_yaml
    return load_model(DataRemote, path) if path.exists() else None


def kind_of(location: str) -> Literal["folder", "url"]:
    """``"url"`` or ``"folder"``."""
    return "url" if is_url(location) else "folder"


def set_remote(location: str, *, root: Path | None = None) -> tuple[DataRemote, str | None]:
    """Name the project's remote and commit it. Returns the remote and the commit (``None`` when it was
    already this one). The place is not opened here: ``push`` and ``pull`` say when it can't be reached."""
    paths = require_project(root)
    # Checked here first so that a refusal is in words and doesn't repeat what was typed: a URL refused
    # for carrying a credential mustn't be echoed into a terminal or a log.
    remote = DataRemote(location=validate_location(location))
    if get_remote(root=paths.root) == remote:
        return remote, None
    dump_model(remote, paths.data_remote_yaml)
    sha = auto_commit(paths.root, subject=f"Set the data store's remote ({kind_of(remote.location)})",
                      paths=[paths.data_remote_yaml])
    return remote, sha


def _open(root: Path) -> store_remote.Remote:
    remote = get_remote(root=root)
    if remote is None:
        raise ValueError("no remote is set for the data store: `latris data remote set <url-or-path>`")
    return store_remote.open_remote(remote.location, root)


# ── Push and pull ──────────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Refusal:
    """An object that wasn't copied because its bytes aren't the ones its fingerprint names."""

    fingerprint: str
    message: str


@dataclass
class Transfer:
    """What a push or a pull did. ``needed`` is how many objects the project refers to; ``copied`` the
    ones that arrived now; ``already_there`` how many the destination held; ``missing`` the ones the
    side they were to come from doesn't hold; ``refused`` the ones that failed their check."""

    remote: str
    needed: int = 0
    copied: list[str] = field(default_factory=list)
    already_there: int = 0
    missing: list[str] = field(default_factory=list)
    refused: list[Refusal] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing and not self.refused


def push(*, root: Path | None = None) -> Transfer:
    """Copy to the remote every object the project refers to that the remote lacks.

    An object the local store lacks too is ``missing``; one whose bytes here no longer match its
    fingerprint, or that arrived changed, is ``refused`` and not kept on the remote."""
    base = require_project(root).root
    remote = _open(base)
    needed = needed_objects(base)
    done = Transfer(remote=remote.location, needed=len(needed))
    for fp in needed:
        if remote.has(fp):
            done.already_there += 1
        elif not store.has(base, fp):
            done.missing.append(fp)
        else:
            try:
                remote.write(fp, store.chunks(base, fp))
            except store.CorruptObjectError as exc:
                done.refused.append(Refusal(fp, exc.problem))
            else:
                done.copied.append(fp)
    return done


def pull(*, root: Path | None = None) -> Transfer:
    """Copy from the remote every object the project refers to that the local store lacks.

    An object the remote lacks too is ``missing``; one whose bytes on the remote don't match its
    fingerprint is ``refused``, and nothing of it is kept here."""
    base = require_project(root).root
    remote = _open(base)
    needed = needed_objects(base)
    done = Transfer(remote=remote.location, needed=len(needed))
    for fp in needed:
        if store.has(base, fp):
            done.already_there += 1
        elif not remote.has(fp):
            done.missing.append(fp)
        else:
            try:
                store.receive(base, fp, remote.read(fp))
            except store.CorruptObjectError:
                done.refused.append(Refusal(fp, "its content on the remote doesn't match its fingerprint; "
                                                "nothing of it was kept here"))
            else:
                done.copied.append(fp)
    return done
