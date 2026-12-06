"""Sync: the project's remote, its sharing state and who it is shared with (``latris sync …``, ``/api/sync``).

These read local state, or ask the control plane (the account's projects, the report link). What signs in,
or pushes, pulls, fetches, shares, clones, or changes membership or the report link on the control plane,
stays hand-written (``cli/sync_cmd.py``, ``server/routes/sync.py``): signing in takes two steps and a code
from an email, and the rest is network sync or changes the shared project for everyone in it.
"""

from __future__ import annotations

from typing import Any, cast

from pydantic import BaseModel, ConfigDict
from typing_extensions import TypedDict

from latris.operations.spec import Arg, NoInput, OpContext, Opt, operation
from latris.schema.membership import MemberRecord

STEP = "project"
SHARING_STEP = "communicate.sharing"

REMOTE_HELP = "Remote name."


class ControlPlaneObject(BaseModel):
    """Something the control plane sent, passed on as it came: the fields named here, and any others it has."""

    # The control plane is a separate service that adds fields of its own; passing them on keeps a newer one
    # working with this library.
    model_config = ConfigDict(extra="allow")


class Account(ControlPlaneObject):
    """The signed-in account, as the control plane describes it."""

    id: str
    email: str
    display_name: str


class SyncStatus(TypedDict):
    """The project's sync state: its branch and remote, and the sign-in and sharing state."""

    remote: str
    url: str | None  # None when there is no such remote
    branch: str
    uncommitted: bool
    ahead: int | None  # None when the branch has no upstream; as of the last fetch
    behind: int | None
    logged_in: bool
    account: Account | None
    server_url: str | None
    project_id: str | None  # the shared project's ID, None when it isn't shared
    shared: bool
    has_conflict: bool


class StatusInput(BaseModel):
    remote: str = Opt("origin", "--remote", "-r", help=REMOTE_HELP)


@operation("sync.status", cli="sync status", route=("GET", "/api/sync/status"), step=STEP,
           output=SyncStatus, examples=[{}])
def status(inp: StatusInput, ctx: OpContext) -> SyncStatus:
    """Show local sync state (branch, remote, ahead/behind).

    The branch, the remote and how far ahead or behind it is (since the last fetch), uncommitted changes, a
    merge conflict, whether you are signed in and whether the project is shared. Nothing is fetched."""
    from latris.operations.sync import sync_status

    return cast(SyncStatus, sync_status(remote=inp.remote, root=ctx.root))


class RemoteInput(BaseModel):
    url: str | None = Arg(None, help="Remote URL. Omit to show the current remote.")
    name: str = Opt("origin", "--name", "-n", help=REMOTE_HELP)


class Remote(BaseModel):
    """A remote and its URL (None when there is no such remote)."""

    name: str
    url: str | None


@operation("sync.remote", cli="sync remote", route=("POST", "/api/sync/remote"), step=STEP, output=Remote,
           examples=[{}, {"url": "https://git.example.org/volunteers.git", "name": "mirror"}])
def remote(inp: RemoteInput, ctx: OpContext) -> Remote:
    """Set or show the sync remote's URL (git configuration: nothing is committed)."""
    from latris.operations.sync import remote_url, set_remote

    if inp.url is not None:
        set_remote(inp.url, name=inp.name, root=ctx.root)
    return Remote(name=inp.name, url=remote_url(name=inp.name, root=ctx.root))


class Projects(BaseModel):
    """The shared projects the signed-in account can open."""

    projects: list[dict[str, Any]]


@operation("sync.projects", cli="sync projects", route=("GET", "/api/sync/projects"), step=STEP,
           output=Projects, needs_project=False, examples=[{}])
def projects(inp: NoInput, ctx: OpContext) -> Projects:
    """List the shared projects this account can open (and clone with `latris sync clone`).

    Asks the control plane; needs `latris sync login` first."""
    from latris.operations.sync import list_remote_projects

    return Projects(projects=list_remote_projects())


class Members(BaseModel):
    """Who the project is shared with, as last recorded here (``provenance/members.yaml``)."""

    members: list[MemberRecord]


@operation("sync.members", cli="sync members", route=("GET", "/api/sync/members"), step=STEP, output=Members,
           examples=[{}])
def members(inp: NoInput, ctx: OpContext) -> Members:
    """List who the shared project is shared with, and their roles.

    As last recorded in the project: the control plane is the authority, and changing a member refreshes the
    record."""
    from latris.operations.sync import read_members

    return Members(members=read_members(root=ctx.root))


class ReportLink(BaseModel):
    """The project's public report link (None when it is off or the project isn't shared) and the pack it
    shows (None when the control plane wasn't asked)."""

    report_url: str | None
    report_pack: str | None


@operation("sync.report-link", cli="sync report-link", route=("GET", "/api/sync/report-link"),
           step=SHARING_STEP, output=ReportLink, examples=[{}])
def report_link(inp: NoInput, ctx: OpContext) -> ReportLink:
    """Show the shared project's public report link.

    Asks the control plane when signed in (and records the link here); otherwise answers what was last
    recorded. `latris sync link on|off` turns it on or off."""
    from latris.operations.sync import get_report_link

    return ReportLink(**get_report_link(root=ctx.root))
