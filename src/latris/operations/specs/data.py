"""Datasets: what is registered and what it holds (``latris data …``, ``/api/datasets``).

Registering one is ``latris data add <file>`` on the command line and an upload in the app
(``server/routes/datasets.py``): a file on the caller's machine is not an input a route can take. The data
workspace's cleaning and reshaping routes are there too.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, operation
from latris.schema import Dataset

if TYPE_CHECKING:
    from latris.operations import data_remote

BASE = "/api/datasets"
STEP = "data"


@operation("data.list", cli="data list", route=("GET", BASE), step=STEP, output=list[Dataset], examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[Dataset]:
    """List registered datasets."""
    from latris.operations import datasets

    return datasets.list_datasets(root=ctx.root)


class DatasetInput(BaseModel):
    dataset: str = Arg(help="Dataset name or ID.")


@operation("data.show", cli="data show", route=("GET", f"{BASE}/{{dataset}}"), step=STEP, output=Dataset,
           examples=[{"dataset": "roster"}])
def show(inp: DatasetInput, ctx: OpContext) -> Dataset:
    """Show a dataset's columns and types."""
    from latris.operations import datasets

    return datasets.get_dataset(inp.dataset, root=ctx.root)


@operation("data.remove", cli="data remove", route=("DELETE", f"{BASE}/{{dataset}}"), step=STEP, mutates=True,
           output=Dataset, examples=[{"dataset": "roster"}])
def remove(inp: DatasetInput, ctx: OpContext) -> Done[Dataset]:
    """Remove a dataset, its action log and its versions, and the evidence that cites it or is about it."""
    from latris.operations import datasets

    ds, sha = datasets.remove_dataset(inp.dataset, root=ctx.root)
    return Done(ds, sha)


# ── The store (docs/engineering/DATA.md → "No data in git") ────────────────────────────────────────────

STORE = "/api/data/store"


class StoreStatus(BaseModel):
    """The project's local store: how many objects it holds and their total size, which objects the
    current commit refers to (``needed``, their fingerprints), and which of those aren't here (``missing``;
    `data pull` fetches them)."""

    location: str  # the store's folder, from the project's root
    objects: int
    total_bytes: int
    needed: list[str]
    missing: list[str]


class StoreProblem(BaseModel):
    """An object that failed verification. A stray file's path in the store stands in for its fingerprint."""

    fingerprint: str  # the object, as its place in the store names it
    kind: Literal["hash_mismatch", "stray_file"]
    message: str


class StoreVerification(BaseModel):
    """Every object re-hashed against its fingerprint, shaped as ``check integrity`` is: ``ok`` when every
    object is sound, how many were ``checked``, and the ``problems``, never an object's bytes."""

    ok: bool
    checked: int
    problems: list[StoreProblem]


@operation("data.store.status", cli="data store status", route=("GET", STORE), step=STEP, output=StoreStatus,
           examples=[{}])
def store_status(inp: NoInput, ctx: OpContext) -> StoreStatus:
    """How many objects the data store holds and their total size; which objects the current commit
    refers to, and which of those are missing here."""
    from latris.operations import data_remote
    from latris.repo import store
    from latris.repo.project import require_project

    paths = require_project(ctx.root)
    st = store.status(paths.root)
    return StoreStatus(location=store.location(), objects=st.objects, total_bytes=st.total_bytes,
                       needed=data_remote.needed_objects(paths.root),
                       missing=data_remote.missing_objects(paths.root))


@operation("data.store.verify", cli="data store verify", route=("GET", f"{STORE}/verify"), step=STEP,
           output=StoreVerification, fails_when=lambda r: 0 if r.ok else 1, examples=[{}])
def store_verify(inp: NoInput, ctx: OpContext) -> StoreVerification:
    """Re-hash every object in the data store against its fingerprint; name each that doesn't match.

    Exits non-zero when any fails."""
    from latris.repo import store
    from latris.repo.project import require_project

    root = require_project(ctx.root).root
    v = store.verify_all(root)
    problems = [StoreProblem(fingerprint=p.fingerprint, kind=p.kind, message=p.message) for p in v.problems]
    return StoreVerification(ok=v.ok, checked=v.checked, problems=problems)


# ── The store's remote: push and pull (docs/engineering/DATA.md → "No data in git") ────────────────────

REMOTE = "/api/data/remote"


class StoreRemote(BaseModel):
    """Where the project's stored objects are pushed to and pulled from: a folder or a URL, never a
    credential. ``location`` and ``kind`` are ``None`` when no remote is set."""

    location: str | None
    kind: Literal["folder", "url"] | None


class StoreRemoteInput(BaseModel):
    location: str = Arg(help="A folder's path (read from the project's root when relative), or a URL a "
                             "filesystem library reaches, such as s3://bucket/project. Never a credential.",
                        metavar="URL-OR-PATH")


class TransferRefusal(BaseModel):
    """An object that wasn't copied because its bytes aren't the ones its fingerprint names."""

    fingerprint: str
    message: str


class Transfer(BaseModel):
    """What a push or a pull did: how many objects the current commit refers to (``needed``), the ones that
    arrived now (``copied``), how many the destination already held (``already_there``), the ones the side
    they were to come from doesn't hold (``missing``), and the ones that failed their check (``refused``).
    ``ok`` when nothing is missing or refused."""

    ok: bool
    remote: str
    needed: int
    copied: list[str]
    already_there: int
    missing: list[str]
    refused: list[TransferRefusal]


def _transfer(done: data_remote.Transfer) -> Transfer:
    return Transfer(ok=done.ok, remote=done.remote, needed=done.needed, copied=done.copied,
                    already_there=done.already_there, missing=done.missing,
                    refused=[TransferRefusal(fingerprint=r.fingerprint, message=r.message) for r in done.refused])


@operation("data.remote.show", cli="data remote show", route=("GET", REMOTE), step=STEP, output=StoreRemote,
           examples=[{}])
def remote_show(inp: NoInput, ctx: OpContext) -> StoreRemote:
    """Show the data store's remote: where `data push` sends objects and `data pull` fetches them from."""
    from latris.operations import data_remote

    remote = data_remote.get_remote(root=ctx.root)
    if remote is None:
        return StoreRemote(location=None, kind=None)
    return StoreRemote(location=remote.location, kind=data_remote.kind_of(remote.location))


# The three below are commands only (``route=None``): each makes the machine it runs on read or write a
# folder or a URL the caller names. On the command line that is the person's own machine. Whether a
# server should do it for whoever calls its API is a decision (#403); ``tests/test_operation_parity.py``
# lists them with that reason.
@operation("data.remote.set", cli="data remote set", route=None, step=STEP, mutates=True,
           output=StoreRemote, examples=[{"location": "../volunteers-data"}])
def remote_set(inp: StoreRemoteInput, ctx: OpContext) -> Done[StoreRemote]:
    """Name the data store's remote, in a committed file: a folder, or a URL a filesystem library reaches.

    A place, never a credential: a URL with a user name, password, query or fragment is refused. Keys come
    from the environment or the filesystem library's own configuration."""
    from latris.operations import data_remote

    remote, sha = data_remote.set_remote(inp.location, root=ctx.root)
    return Done(StoreRemote(location=remote.location, kind=data_remote.kind_of(remote.location)), sha)


@operation("data.push", cli="data push", route=None, step=STEP, output=Transfer,
           fails_when=lambda r: 0 if r.ok else 1, examples=[{}])
def push(inp: NoInput, ctx: OpContext) -> Transfer:
    """Copy to the remote every object the current commit refers to that the remote lacks.

    Each object is checked against its fingerprint on arrival, and one that fails isn't kept. Exits
    non-zero when an object is missing here too, or one was refused."""
    from latris.operations import data_remote

    return _transfer(data_remote.push(root=ctx.root))


@operation("data.pull", cli="data pull", route=None, step=STEP, output=Transfer,
           fails_when=lambda r: 0 if r.ok else 1, examples=[{}])
def pull(inp: NoInput, ctx: OpContext) -> Transfer:
    """Copy from the remote every object the current commit refers to that the local store lacks.

    Each object is checked against its fingerprint on arrival, and one that fails isn't kept. Exits
    non-zero when the remote lacks an object, or one was refused."""
    from latris.operations import data_remote

    return _transfer(data_remote.pull(root=ctx.root))
