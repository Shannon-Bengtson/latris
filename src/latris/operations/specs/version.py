"""The version tree: milestones, alternatives, switching, comparing (``latris version …``, ``/api/lineage``).

Publishing a version, getting the latest, adding a collaborator's version and reconciling a diverged one push
to or fetch from the project's remote with the signed-in account's credentials: those stay hand-written
(``cli/lineage_cmd.py``, ``server/routes/lineage.py``), as the rest of the network sync does.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from latris.diff.semantic import SemanticEvent
from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema import Maturity
from latris.schema.common import HumanActor
from latris.schema.lineage import LineageNode, Milestone

STEP = "versions"

EXAMPLE_MILESTONE = "Parity baseline"  # made by the parity fixture (tests/test_operation_parity.py::_lineage)
EXAMPLE_VERSION = "Parity option"

VERSION_HELP = "Version ID, name, or 'main'."


class VersionView(LineageNode):
    """A version as a reader gets it: its fields and the rung it is on."""

    maturity: Maturity


class NewVersion(VersionView):
    """A version just made, with the branch it lives on."""

    branch: str


class MilestoneView(Milestone):
    """A milestone as a reader gets it: its fields and the rung it is on."""

    maturity: Maturity


class VersionEdge(BaseModel):
    """A link in the version tree: the version another was made from (``source``) and it (``target``)."""

    source: str
    target: str


class SyncState(BaseModel):
    """A version's sync state against the shared copy, from the last fetch."""

    published: bool
    ahead: int
    behind: int
    state: Literal["local_only", "in_sync", "unpublished", "updates", "diverged"]


class Ghost(BaseModel):
    """A version a collaborator published that isn't here yet (no ID or author when its branch has no
    readable version file)."""

    branch: str
    version_id: str | None
    name: str
    maturity: Maturity
    author: HumanActor | None


class VersionTree(BaseModel):
    """The version tree: each version with its rung, the links between them, the current version's milestones
    (by version ID), which version is current and which preferred, each version's project-level entry counts
    by kind, and each version's sync state."""

    nodes: list[VersionView]
    edges: list[VersionEdge]
    milestones: dict[str, list[MilestoneView]]
    current_version_id: str | None
    preferred_version_id: str | None
    current_branch: str
    annotations: dict[str, dict[str, int]]
    sync_state: dict[str, SyncState]
    ghosts: list[Ghost]
    shared: bool


def _described(node: Any, ctx: OpContext) -> dict[str, Any]:
    """A version or a milestone as a reader gets it: its fields and its rung (a tree's node already is)."""
    from latris.operations.maturity import describe

    return node if isinstance(node, dict) else describe(node, root=ctx.root)


def _version(node: Any, ctx: OpContext) -> VersionView:
    return VersionView.model_validate(_described(node, ctx))


class TreeInput(BaseModel):
    include_archived: bool = Opt(False, "--include-archived",
                                 help="Show versions a reconcile retired, too.")


@operation("version.tree", cli="version tree", route=("GET", "/api/lineage/tree"), step=STEP,
           output=VersionTree, examples=[{}, {"include_archived": True}])
def tree(inp: TreeInput, ctx: OpContext) -> VersionTree:
    """Show the version tree.

    Each version with its rung, the links between them, the current version's milestones, which version is
    current and which preferred, and each version's sync state."""
    from latris.operations.lineage import get_lineage_tree

    return VersionTree.model_validate(get_lineage_tree(ctx.root, include_archived=inp.include_archived))


@operation("version.current", cli="version current", route=("GET", "/api/lineage/current"), step=STEP,
           output=VersionView, examples=[{}])
def current(inp: NoInput, ctx: OpContext) -> VersionView:
    """The version you are on, with its rung."""
    from latris.operations.lineage import ensure_root_lineage

    return _version(ensure_root_lineage(ctx.root), ctx)


class MilestoneInput(BaseModel):
    name: str = Arg(help="Name for this milestone.")
    maturity: Maturity = Opt("proposed", "--maturity", "-m", help="proposed | checked | signed-off.")
    notes: str | None = Opt(None, "--notes", "-n", help="Optional notes.")


@operation("version.milestone", cli="version milestone", route=("POST", "/api/lineage/milestone"), step=STEP,
           mutates=True, person=True, output=MilestoneView, examples=[{"name": "Draft one", "notes": "First cut."}])
def milestone(inp: MilestoneInput, ctx: OpContext) -> Done[MilestoneView]:
    """Mark the current state as a named milestone."""
    from latris.operations.lineage import create_milestone

    if inp.maturity != "proposed":
        ctx.require_person("Marking a milestone checked or signed off")
    made, sha = create_milestone(inp.name, maturity=inp.maturity, notes=inp.notes, root=ctx.root)
    return Done(MilestoneView.model_validate(_described(made, ctx)), sha)


def _new_version(made: tuple[Any, str], ctx: OpContext) -> Done[NewVersion]:
    """A version just made: its fields, its rung and its branch, and the commit that wrote it."""
    from latris.repo import git
    from latris.repo.project import require_project

    node, branch = made
    return Done(NewVersion.model_validate({**_described(node, ctx), "branch": branch}),
                git.head_sha(require_project(ctx.root).root))


class AlternativeInput(BaseModel):
    name: str = Arg(help="Name for the new version.")
    from_milestone: str | None = Opt(None, "--from", "-f", help="Start from a milestone (ID or name).")
    notes: str | None = Opt(None, "--notes", "-n", help="Optional notes.")


@operation("version.alternative", cli="version alternative", route=("POST", "/api/lineage/alternative"),
           step=STEP, mutates=True, output=NewVersion,
           examples=[{"name": "Shorter rota"}, {"name": "From the baseline", "from_milestone": EXAMPLE_MILESTONE}])
def alternative(inp: AlternativeInput, ctx: OpContext) -> Done[NewVersion]:
    """Create a new version as an alternative from the current state (or a milestone's), and switch to it."""
    from latris.operations.lineage import create_alternative

    return _new_version(create_alternative(inp.name, from_milestone=inp.from_milestone, notes=inp.notes,
                                           root=ctx.root), ctx)


class RestoreInput(BaseModel):
    milestone_query: str = Arg(help="Milestone to restore from (ID or name).", metavar="MILESTONE")
    name: str = Arg(help="Name for the new version.")
    notes: str | None = Opt(None, "--notes", "-n", help="Optional notes.")


@operation("version.restore", cli="version restore", route=("POST", "/api/lineage/restore"), step=STEP,
           mutates=True, output=NewVersion,
           examples=[{"milestone_query": EXAMPLE_MILESTONE, "name": "Back to the baseline"}])
def restore(inp: RestoreInput, ctx: OpContext) -> Done[NewVersion]:
    """Create a new version from a milestone's state, and switch to it."""
    from latris.operations.lineage import restore_milestone

    return _new_version(restore_milestone(inp.milestone_query, inp.name, notes=inp.notes, root=ctx.root), ctx)


class VersionInput(BaseModel):
    version_query: str = Arg(help=VERSION_HELP, metavar="VERSION")


@operation("version.switch", cli="version switch", route=("POST", "/api/lineage/switch"), step=STEP,
           mutates=True, output=VersionView, examples=[{"version_query": EXAMPLE_VERSION}])
def switch(inp: VersionInput, ctx: OpContext) -> Done[VersionView]:
    """Switch to a different version. Unsaved changes are saved first (the commit, if one was made)."""
    from latris.operations.lineage import switch_to

    node, saved = switch_to(inp.version_query, root=ctx.root)
    return Done(_version(node, ctx), saved)


class Preferred(BaseModel):
    """The version now preferred."""

    version_id: str


@operation("version.preferred", cli="version preferred", route=("POST", "/api/lineage/preferred"), step=STEP,
           mutates=True, output=Preferred, examples=[{"version_query": EXAMPLE_VERSION}])
def preferred(inp: VersionInput, ctx: OpContext) -> Done[Preferred]:
    """Tag a version as the preferred (canonical) model."""
    from latris.operations.lineage import set_preferred

    version_id, sha = set_preferred(inp.version_query, root=ctx.root)
    return Done(Preferred(version_id=version_id), sha)


class VersionUpdateInput(BaseModel):
    name: str | None = Opt(None, "--name", help="New version name.")
    maturity: Maturity | None = Opt(None, "--maturity", "-m", help="proposed | checked | signed-off.")
    notes: str | None = Opt(None, "--notes", "-n", help="New notes.")


@operation("version.update", cli="version update", route=("PATCH", "/api/lineage/version"), step=STEP,
           mutates=True, person=True, output=VersionView,
           examples=[{"notes": "Kept for the committee."}, {"name": "Original", "notes": "As first built."}])
def update(inp: VersionUpdateInput, ctx: OpContext) -> Done[VersionView]:
    """Update the current version's name or notes, or move it on the ladder.

    No commit when nothing changes."""
    from latris.operations.lineage import update_version

    if inp.maturity not in (None, "proposed"):
        ctx.require_person("Marking a version checked or signed off")
    node, sha = update_version(name=inp.name, maturity=inp.maturity, notes=inp.notes, root=ctx.root)
    return Done(_version(node, ctx), sha or None)


class CompareInput(BaseModel):
    a: str = Arg(help="From: a version (id, name or branch) or a model checkpoint (id or name).")
    b: str = Arg(help="To: a version or a model checkpoint.")


@operation("version.compare", cli="version compare", route=("GET", "/api/lineage/compare"), step=STEP,
           output=list[SemanticEvent],
           examples=[{"a": EXAMPLE_MILESTONE, "b": "main"}, {"a": "main", "b": EXAMPLE_VERSION}])
def compare(inp: CompareInput, ctx: OpContext) -> list[SemanticEvent]:
    """What changed from A to B: factors and links added, changed and removed, and the rest of the record.

    Each change names the factor or link it is about (``target_id``) and whether it was added, removed or
    changed (``change``)."""
    from latris.operations.lineage import compare_versions

    return list(compare_versions(inp.a, inp.b, root=ctx.root))


class VersionSync(BaseModel):
    """One version's sync state, from the last fetch."""

    version_id: str
    name: str
    published: bool
    ahead: int
    behind: int
    state: Literal["local_only", "in_sync", "unpublished", "updates", "diverged"]


class SyncStates(BaseModel):
    """Each version's sync state, the versions collaborators published that you don't have (``ghosts``),
    and whether the project is shared."""

    versions: list[VersionSync]
    ghosts: list[Ghost]
    shared: bool


@operation("version.sync-status", cli="version sync-status", route=("GET", "/api/lineage/sync-status"),
           step=STEP, output=SyncStates, examples=[{}])
def sync_status(inp: NoInput, ctx: OpContext) -> SyncStates:
    """Show each version's sync state (published / local / ahead / behind).

    Local only, in sync, unpublished changes, updates available or diverged, from the last fetch: nothing is
    fetched."""
    from latris.operations.lineage import get_lineage_tree
    from latris.operations.sync import version_sync_states

    info = version_sync_states(root=ctx.root)
    versions = [VersionSync(version_id=n["id"], name=n["name"], **info["sync_state"][n["id"]])
                for n in get_lineage_tree(ctx.root)["nodes"] if n["id"] in info["sync_state"]]
    return SyncStates(versions=versions, ghosts=[Ghost.model_validate(g) for g in info["ghosts"]],
                      shared=info["shared"])


@operation("version.reconcile-preview", cli="version reconcile-preview",
           route=("POST", "/api/lineage/reconcile/preview"), step=STEP, output=list[SemanticEvent],
           examples=[{"version_query": "main"}])
def reconcile_preview(inp: VersionInput, ctx: OpContext) -> list[SemanticEvent]:
    """What changed on the shared copy of a diverged version, from the last fetch."""
    from latris.operations.lineage import reconcile_preview as preview

    return [SemanticEvent(**event) for event in preview(inp.version_query, root=ctx.root)]
