"""The store's remote, and pushing to and pulling from it (``latris data remote …``, ``data push``, ``data pull``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, operation

if TYPE_CHECKING:
    from latris.operations import data_remote

from latris.operations.specs.data import STEP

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
