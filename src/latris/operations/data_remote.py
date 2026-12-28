"""The data store's remote: naming it, and pushing and pulling the objects a project needs
(docs/engineering/DATA.md → "No data in git").

A project cloned elsewhere has its files and none of its data. ``pull`` fetches from the remote every
object the project refers to and doesn't hold; ``push`` sends every one the remote lacks. Both check an
object's fingerprint as it arrives and keep nothing that fails (``repo/store.py``, ``repo/store_remote.py``).

**Which objects a project needs** is ``needed_objects``: every fingerprint the current commit refers to.
It is read from the commit, never from the working files, so an edit nobody has committed sends no data
anywhere. Each kind of file that refers to stored objects adds one function to ``REFERRERS``, which reads
the commit through a ``Committed``; nothing else has to change for ``push``, ``pull`` and ``data store
status`` to cover it. Two do: recipes' run records (``data/runs.jsonl``), each naming the object its step's
output is stored as (``_step_outputs``), and datasets' registrations (``data/datasets.yaml``), each naming
its bytes, the copy of its table when it has one, and the earlier bytes in its history (``_dataset_bytes``).

**An object is also fetched when a step reads it** (``ensure``): a run asks here for the objects each step
reads (a registered dataset's bytes, an earlier step's output; for a tree, its manifest and then every file
the manifest names), and one the local store lacks comes from the remote, checked as it arrives. Which
objects those are is each kind of data's to say (``operations/data_kinds.py``). So a machine with little
disk needn't pull everything. Only a run calls it (``operations/recipes.py``): nothing reached through a
route makes the server reach a remote (#403). The remote is opened as ``push`` and ``pull`` open it
(``data_remote_shared.open_for``), so a shared project's is reached with the member's credential; when none
can be had (nobody signed in), that is a remote that can't be used, said as ``RemoteError`` in the service's
own words.

**And the local store can be kept under a size**
(``store_limit``, the ``LATRIS_STORE_LIMIT`` setting of the machine, never of the project): past it,
``make_room`` removes the objects used longest ago, and only ones the remote holds (read and hashed
there first), so nothing is removed that couldn't be fetched again. An object that was never pushed is never removed.

**Trees.** A folder is stored as a tree: a manifest object listing the folder's files, each an object
(``repo/store.py``). A grid a step made is one, and so is a dataset registered from a Zarr folder. The
commit names the manifest; the files it lists are needed too, and are read from the manifest once it is in
the local store (``TREES`` says which fingerprints are manifests). So a pull fetches the manifests first and
then what they list.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from latris.operations import data_remote_shared, sync
from latris.operations.commit import auto_commit
from latris.repo import git, store, store_remote
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.repo.yaml_io import dump_model, iter_jsonl_text, load_model, load_model_from_string
from latris.schema.data_remote import DataRemote, is_url, validate_location
from latris.schema.datasets import DatasetLibrary
from latris.schema.fingerprint import fingerprint_hex, validate_fingerprint
from latris.schema.recipes import ChartRun, StepRun


@dataclass(frozen=True)
class Committed:
    """The project's files as the current commit holds them: what a referrer reads."""

    root: Path

    def read_text(self, path: str) -> str | None:
        """The text of the file at *path* (from the project's root, with forward slashes) in the current
        commit, or ``None`` when the commit has no such file."""
        if not git.list_files(self.root, "HEAD", [path]):
            return None
        return git.show_file(self.root, "HEAD", path)

    def files(self, *paths: str) -> list[str]:
        """The files the current commit holds under *paths* (folders or files), from the project's root."""
        return git.list_files(self.root, "HEAD", list(paths))


def _step_outputs(commit: Committed) -> Iterable[str]:
    """The object each step's run record names as its output (``data/runs.jsonl``; ``operations/recipes.py``):
    what reusing the step, viewing it and the steps after it read. A run that failed stored nothing."""
    paths = ProjectPaths(commit.root)
    text = commit.read_text(paths.data_runs_jsonl.relative_to(paths.root).as_posix())
    if text is None:
        return []
    return [run.stored_as for run in iter_jsonl_text(StepRun, text) if run.stored_as]


def _dataset_bytes(commit: Committed) -> Iterable[str]:
    """The bytes each registered dataset names (``data/datasets.yaml``; ``operations/datasets.py``): its
    current ones, which every analysis reads, the copy of a table that a step asking for it lazily scans
    (``Dataset.table_stored_as``), and the earlier bytes in its history, which runs recorded before a new
    version read."""
    paths = ProjectPaths(commit.root)
    text = commit.read_text(paths.data_datasets_yaml.relative_to(paths.root).as_posix())
    if text is None:
        return []
    library = load_model_from_string(DatasetLibrary, text)
    return [fp for d in library.entries
            for fp in (d.fingerprint, *([d.table_stored_as] if d.table_stored_as else []),
                       *(h.fingerprint for h in d.history))]


def _chart_figures(commit: Committed) -> Iterable[str]:
    """The figure each drawing of a step's own chart names (``data/charts.jsonl``; ``operations/step_charts.py``):
    what ``data chart --own`` shows and a later run reuses. A drawing that failed stored nothing."""
    paths = ProjectPaths(commit.root)
    text = commit.read_text(paths.data_charts_jsonl.relative_to(paths.root).as_posix())
    if text is None:
        return []
    return [d.figure for d in iter_jsonl_text(ChartRun, text) if d.figure]


# What refers to stored objects: each function reads the current commit and gives the fingerprints its
# kind of file names.
REFERRERS: list[Callable[[Committed], Iterable[str]]] = [_step_outputs, _dataset_bytes, _chart_figures]


def _step_trees(commit: Committed) -> Iterable[str]:
    """The run records' outputs that are trees: each grid a step made, stored as a Zarr folder."""
    paths = ProjectPaths(commit.root)
    text = commit.read_text(paths.data_runs_jsonl.relative_to(paths.root).as_posix())
    if text is None:
        return []
    return [run.stored_as for run in iter_jsonl_text(StepRun, text) if run.stored_as and run.output_type == "grid"]


def _dataset_trees(commit: Committed) -> Iterable[str]:
    """The registered datasets whose bytes are a tree: a Zarr folder's, now or in its history. A dataset's
    earlier bytes are taken as a tree when the object is a manifest (its format then isn't recorded)."""
    paths = ProjectPaths(commit.root)
    text = commit.read_text(paths.data_datasets_yaml.relative_to(paths.root).as_posix())
    if text is None:
        return []
    library = load_model_from_string(DatasetLibrary, text)
    # Every dataset's history, whatever it is now: a grid's bytes may have been replaced by a table's.
    return [fp for d in library.entries
            for fp in ((d.fingerprint,) if d.kind == "grid" and d.format == "zarr" else ())
            + tuple(h.fingerprint for h in d.history)]


# Which of the fingerprints the commit names are a tree's manifest: the files it lists are needed too.
TREES: list[Callable[[Committed], Iterable[str]]] = [_step_trees, _dataset_trees]


def needed_objects(root: Path) -> list[str]:
    """Every object the current commit refers to: fingerprints, each once, in order. A tree's files are
    among them once its manifest is in the local store to say what they are."""
    commit = Committed(root)
    found: set[str] = set()
    for referrer in REFERRERS:
        found.update(validate_fingerprint(fp) for fp in referrer(commit))
    for referrer in TREES:
        for manifest in referrer(commit):
            if store.has(root, manifest):
                with contextlib.suppress(store.StoreError):  # not a manifest: an object like any other
                    found.update(f.fingerprint for f in store.tree_files(root, manifest))
    return sorted(found)


def missing_objects(root: Path) -> list[str]:
    """The objects the current commit refers to that the local store doesn't hold."""
    return [fp for fp in needed_objects(root) if not store.has(root, fp)]


# ── The remote's name ──────────────────────────────────────────────────────────────────────────────────


def get_remote(*, root: Path | None = None) -> DataRemote | None:
    """The project's remote, or ``None`` when none is set."""
    path = require_project(root).data_remote_yaml
    if not path.exists():
        return None
    try:
        return load_model(DataRemote, path)
    except ValidationError as exc:
        # Said without the file's value: a place written there by hand may carry a key, and this is printed.
        problems = "; ".join(str(e.get("msg", "")).removeprefix("Value error, ") for e in exc.errors())
        raise ValueError(
            f"data/remote.yaml doesn't name a remote that can be used: {problems}. Name it again with "
            "`latris data remote set <url-or-path>`"
        ) from None
    except ValueError:
        # Not YAML at all (or not text): the parser's own message quotes the line it stopped at, which
        # may be the place with a key in it. Nothing of the file is repeated.
        raise ValueError(
            "data/remote.yaml can't be read: it isn't valid YAML. Name the remote again with "
            "`latris data remote set <url-or-path>`"
        ) from None


def kind_of(location: str) -> Literal["folder", "url"]:
    """``"url"`` or ``"folder"``."""
    return "url" if is_url(location) else "folder"


def set_remote(location: str, *, root: Path | None = None) -> tuple[DataRemote, str | None]:
    """Name the project's remote and commit it. Returns the remote and the commit (``None`` only when the
    current commit already names this one and the file on disk is that commit's). A file that was edited by
    hand, never committed, or can't be read is written again and committed. The place is not opened here:
    ``push`` and ``pull`` say when it can't be reached."""
    paths = require_project(root)
    # Checked here first so that a refusal is in words and doesn't repeat what was typed: a URL refused
    # for carrying a credential mustn't be echoed into a terminal or a log.
    remote = DataRemote(location=validate_location(location))
    dump_model(remote, paths.data_remote_yaml)
    rel = paths.data_remote_yaml.relative_to(paths.root).as_posix()
    committed = Committed(paths.root).read_text(rel)
    written = paths.data_remote_yaml.read_text(encoding="utf-8")
    if committed is not None and committed.replace("\r\n", "\n") == written.replace("\r\n", "\n"):
        return remote, None
    sha = auto_commit(paths.root, subject=f"Set the data store's remote ({kind_of(remote.location)})",
                      paths=[paths.data_remote_yaml])
    return remote, sha


def _open(root: Path) -> store_remote.Remote:
    remote = get_remote(root=root)
    if remote is None:
        raise ValueError("no remote is set for the data store: `latris data remote set <url-or-path>`")
    # A shared project whose remote is the collaboration service's is reached with a credential the
    # service gives the signed-in member; every other remote as the environment reaches it.
    return data_remote_shared.open_for(root, remote.location)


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
    """Copy to the remote every object the current commit refers to that the remote lacks.

    An object the local store lacks too is ``missing``; one whose bytes here no longer match its
    fingerprint, or that arrived changed, is ``refused`` and not kept on the remote. An object that
    isn't here counts as already there only when what the remote holds under its name is read and is
    the object."""
    base = require_project(root).root
    remote = _open(base)
    needed = needed_objects(base)
    done = Transfer(remote=remote.location, needed=len(needed))
    for fp in needed:
        if not store.has(base, fp):
            # Nothing here to send, and no length to tell the remote: a file under the object's name
            # may be part of it, left by a move that failed. So it is read and hashed (nothing is
            # kept), and the push says the object is there only when it is.
            if remote.has(fp) and _is_the_object(remote, fp):
                done.already_there += 1
            else:
                done.missing.append(fp)
        elif remote.has(fp, store.size(base, fp)):
            # The remote was told the object's length: a file of another length under the object's name
            # is part of the object, left by a move that failed, and is sent again (repo/store_remote.py).
            done.already_there += 1
        else:
            try:
                remote.write(fp, store.chunks(base, fp))
            except store.CorruptObjectError as exc:
                done.refused.append(Refusal(fp, exc.problem))
            else:
                done.copied.append(fp)
    return done


def _is_the_object(remote: store_remote.Remote, fingerprint: str) -> bool:
    """Whether the bytes the remote holds under the object's name are the object: read and hashed, none kept."""
    digest = hashlib.sha256()
    for chunk in remote.read(fingerprint):
        digest.update(chunk)
    return digest.hexdigest() == fingerprint_hex(fingerprint)


def pull(*, root: Path | None = None) -> Transfer:
    """Copy from the remote every object the current commit refers to that the local store lacks.

    An object the remote lacks too is ``missing``; one whose bytes on the remote don't match its
    fingerprint is ``refused``, and nothing of it is kept here. A tree's manifest is fetched first, and the
    files it lists after it."""
    base = require_project(root).root
    remote = _open(base)
    done = Transfer(remote=remote.location)
    seen: set[str] = set()
    while True:
        needed = [fp for fp in needed_objects(base) if fp not in seen]
        if not needed:
            break
        seen.update(needed)
        done.needed += len(needed)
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


# ── Fetching an object when it is read, and keeping the local store under a size ───────────────────────

STORE_LIMIT_ENV = "LATRIS_STORE_LIMIT"
_UNITS = {"": 1, "B": 1, "KB": 1000, "MB": 1000**2, "GB": 1000**3, "TB": 1000**4,
          "KIB": 1024, "MIB": 1024**2, "GIB": 1024**3, "TIB": 1024**4}
_LIMIT = re.compile(r"(\d+(?:\.\d+)?)\s*([A-Za-z]*)")


def store_limit() -> int | None:
    """The size the local store is kept under, in bytes, or ``None`` when no limit is set.

    It is this machine's setting, the environment variable ``LATRIS_STORE_LIMIT``, never the project's:
    a number of bytes, or a number with a unit (``500MB``, ``20GB``, ``1.5TB`` in thousands; ``KiB``,
    ``MiB``, ``GiB``, ``TiB`` in 1024s). Anything else is refused in words."""
    raw = os.environ.get(STORE_LIMIT_ENV, "").strip()
    if not raw:
        return None
    match = _LIMIT.fullmatch(raw)
    unit = _UNITS.get(match.group(2).upper()) if match else None
    if match is None or unit is None:
        raise ValueError(
            f"{STORE_LIMIT_ENV} is {raw!r}, which isn't a size: give a number of bytes, or a number with "
            "a unit, such as 500MB or 20GB (KB, MB, GB, TB; or KiB, MiB, GiB, TiB)"
        )
    return int(Fraction(match.group(1)) * unit)  # exact: a number of bytes is never rounded through a float


def _remote_or_none(root: Path) -> store_remote.Remote | None:
    """The project's remote, opened as ``push`` and ``pull`` open it (a shared project's with a credential
    from the collaboration service), or ``None`` when none is set. A remote that is named and can't be
    used is a ``RemoteError``, as one that can't be reached is."""
    try:
        remote = get_remote(root=root)
        return None if remote is None else data_remote_shared.open_for(root, remote.location)
    except ValueError as exc:
        raise store_remote.RemoteError(str(exc)) from exc


@contextlib.contextmanager
def _no_credential_is_a_remote_that_fails() -> Iterator[None]:
    """A shared project's remote asks the collaboration service for its credential when it is first used.
    Having none (nobody signed in, not a member) is a remote that can't be used now: the same
    ``RemoteError`` as one that can't be reached, in the service's words, which say what to do."""
    try:
        yield
    except sync.SyncError as exc:
        raise store_remote.RemoteError(str(exc)) from exc


def ensure(root: Path, fingerprints: Collection[str], *, trees: Collection[str] = (),
           keep: Collection[str] = ()) -> list[str]:
    """Have each of these objects in the local store, to be read now; return the ones fetched.

    *trees* are manifests: each is had first, and then every file it names, so a grid's whole folder is
    here before it is opened. One the store holds is marked as used. One it lacks is fetched from the
    project's remote and checked against its fingerprint as it arrives (nothing of a changed or
    part-arrived object is kept: ``CorruptObjectError``). With no remote set, or when the remote lacks it
    too, the read fails as it always did, naming the object (``MissingObjectError``). When anything was
    fetched and a limit is set (``store_limit``), room is made afterwards, keeping all of these objects
    and those in *keep* (what the run still reads from)."""
    fetched: list[str] = []
    wanted: list[str] = []
    remote: list[store_remote.Remote] = []  # opened once, and only when something has to be fetched

    def have(fp: str) -> None:
        wanted.append(fp)
        if store.has(root, fp):
            store.use(root, fp)
            return
        if not remote:
            opened = _remote_or_none(root)
            if opened is None:
                raise store.MissingObjectError(fp)
            remote.append(opened)
        with _no_credential_is_a_remote_that_fails():
            if not remote[0].has(fp):
                raise store.MissingObjectError(fp)
            store.receive(root, fp, remote[0].read(fp))
        fetched.append(fp)

    try:
        for fp in fingerprints:
            have(fp)
        for manifest in trees:
            have(manifest)
            for file in store.tree_files(root, manifest):
                have(file.fingerprint)
    finally:
        # Also when one couldn't be had: what did arrive counts towards the limit all the same.
        if fetched:
            make_room(root, keep=[*wanted, *keep])
    return fetched


def make_room(root: Path, *, keep: Collection[str] = ()) -> list[str]:
    """Bring the local store under its limit (``store_limit``); return the objects removed.

    The objects used longest ago go first. Never one in *keep* (what the step running reads), and never
    one the remote doesn't hold: before an object is removed here, what the remote holds under its name
    is read and hashed, and it goes only when that is the object. So one that hasn't been pushed, one
    whose copy on the remote is a part or has changed, and any object when no remote is set or it can't
    be reached now, stays, and the store may remain over its limit. With no limit set nothing is
    removed."""
    limit = store_limit()
    if limit is None or store.status(root).total_bytes <= limit:
        return []
    try:
        remote = _remote_or_none(root)
    except store_remote.RemoteError:
        return []
    if remote is None:
        return []

    def held_whole(fingerprint: str, size: int) -> bool:
        # The length is asked first because it is cheap; it proves nothing. What the remote holds under
        # the name is then read and hashed, and the copy here goes only when that is the object.
        try:
            with _no_credential_is_a_remote_that_fails():
                return remote.has(fingerprint, size) and _is_the_object(remote, fingerprint)
        except store.StoreError:
            return False

    return store.trim(root, limit, keep=frozenset(keep), removable=held_whole)
