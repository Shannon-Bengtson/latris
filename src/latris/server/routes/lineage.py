"""Lineage routes: built from the operations' specs (``operations/specs/version.py``), as the ``version``
commands are, and the per-version sync routes.

The sync routes (refresh, publish, get the latest, add to the workspace, reconcile) stay hand-written: each
fetches from or pushes to the project's remote with the signed-in account's credentials, a network sync that
can take a while. A sync or git failure there comes back as a 400 with its reason.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel

from latris.operations import sync as sync_ops
from latris.repo.git import GitError
from latris.server.deps import Root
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


@router.post("/api/lineage/sync/refresh", tags=["lineage"])
def sync_refresh(root: Root) -> dict[str, Any]:
    """Fetch remote refs (network) and return fresh per-version sync state."""
    return _guard_sync(lambda: sync_ops.authed_refresh_sync(root=root))


@router.post("/api/lineage/publish", tags=["lineage"])
def publish(body: VersionQueryRequest, root: Root) -> dict[str, Any]:
    result = _guard_sync(lambda: sync_ops.authed_publish_version(body.version_query, root=root))
    mark_own_mutation()
    return result


@router.post("/api/lineage/get-latest", tags=["lineage"])
def get_latest(body: VersionQueryRequest, root: Root) -> dict[str, Any]:
    result = _guard_sync(lambda: sync_ops.authed_get_latest(body.version_query, root=root))
    mark_own_mutation()
    return result


@router.post("/api/lineage/add-to-workspace", tags=["lineage"])
def add_to_workspace(body: AddToWorkspaceRequest, root: Root) -> dict[str, Any]:
    result = _guard_sync(lambda: sync_ops.authed_add_to_workspace(body.branch, root=root))
    mark_own_mutation()
    return result


@router.post("/api/lineage/reconcile", tags=["lineage"])
def reconcile(body: ReconcileRequest, root: Root) -> dict[str, Any]:
    result = _guard_sync(lambda: sync_ops.authed_reconcile(body.version_query, body.keep, root=root))
    mark_own_mutation()
    return result
