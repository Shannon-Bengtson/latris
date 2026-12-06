"""Lineage routes: built from the operations' specs (``operations/specs/version.py``), as the ``version``
commands are, and the per-version sync routes.

The sync routes (refresh, publish, get the latest, add to the workspace, reconcile) stay hand-written: each
fetches from or pushes to the project's remote with the signed-in account's credentials, a network sync that
can take a while. A sync or git failure there comes back as a 400 with its reason.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel

from latris.operations import sync as sync_ops
from latris.operations.specs import version as version_spec
from latris.repo.git import GitError
from latris.server.deps import Root
from latris.server.routes._envelope import Response
from latris.server.routes._spec import router as spec_router
from latris.server.watch import mark_own_mutation

router = spec_router("version")

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "versions"


def _guard_sync(fn: Any) -> Any:
    """Sync and git transport failures as clean 400s (as routes/sync does)."""
    try:
        return fn()
    except (sync_ops.SyncError, GitError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


class VersionQueryRequest(BaseModel):
    version_query: str


class AddToWorkspaceRequest(BaseModel):
    branch: str


class ReconcileRequest(BaseModel):
    version_query: str
    keep: str  # "mine" | "theirs"


class RefreshedSyncState(version_spec.SyncState, Response):
    """A version's sync state against the shared copy, from the last fetch."""


class RefreshedGhost(version_spec.Ghost, Response):
    """A version a collaborator published that isn't here yet."""


class RefreshedSyncStates(Response):
    """Each version's sync state (by version ID), the versions collaborators published that you don't have
    (``ghosts``), and whether the project is shared."""

    sync_state: dict[str, RefreshedSyncState]
    ghosts: list[RefreshedGhost]
    shared: bool


class Published(Response):
    """The version published: its ID, its branch and the commit now shared."""

    version_id: str
    branch: str
    head: str


class GotLatest(Response):
    """A version brought up to its shared copy; ``conflict`` (and no ``head``) when the merge into the working
    tree conflicted."""

    branch: str
    version_id: str
    status: Literal["ok", "conflict"]
    head: str | None = None


class AddedToWorkspace(Response):
    """A collaborator's version now here: its branch, and its ID (none when the branch has no version file)."""

    branch: str
    version_id: str | None


class Reconciled(Response):
    """A diverged version resolved: the line kept, its commit, and where the other line was archived."""

    version_id: str
    branch: str
    head: str
    keep: Literal["mine", "theirs"]
    archived_version_id: str
    archived_branch: str


@router.post("/api/lineage/sync/refresh", tags=["lineage"])
def sync_refresh(root: Root) -> RefreshedSyncStates:
    """Fetch remote refs (network) and return fresh per-version sync state."""
    return _guard_sync(lambda: sync_ops.authed_refresh_sync(root=root))


@router.post("/api/lineage/publish", tags=["lineage"])
def publish(body: VersionQueryRequest, root: Root) -> Published:
    result = _guard_sync(lambda: sync_ops.authed_publish_version(body.version_query, root=root))
    mark_own_mutation()
    return result


# A conflict sends no head (rather than a null one).
@router.post("/api/lineage/get-latest", tags=["lineage"], response_model=GotLatest, response_model_exclude_unset=True)
def get_latest(body: VersionQueryRequest, root: Root) -> dict[str, Any]:
    result = _guard_sync(lambda: sync_ops.authed_get_latest(body.version_query, root=root))
    mark_own_mutation()
    return result


@router.post("/api/lineage/add-to-workspace", tags=["lineage"])
def add_to_workspace(body: AddToWorkspaceRequest, root: Root) -> AddedToWorkspace:
    result = _guard_sync(lambda: sync_ops.authed_add_to_workspace(body.branch, root=root))
    mark_own_mutation()
    return result


@router.post("/api/lineage/reconcile", tags=["lineage"])
def reconcile(body: ReconcileRequest, root: Root) -> Reconciled:
    result = _guard_sync(lambda: sync_ops.authed_reconcile(body.version_query, body.keep, root=root))
    mark_own_mutation()
    return result
