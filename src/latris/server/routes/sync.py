"""Sync routes. Those that read local state or ask the control plane (status, the remote, the account's
projects, the members, the report link) are built from the operations' specs (``operations/specs/sync.py``),
as the ``sync`` commands are; a ``SyncError`` from one is a 400 (``server/app.py``).

The rest stay hand-written: signing in (two steps and a code from an email), the account kept in the keyring,
and network sync or a change to the shared project on the control plane (share, clone, push, pull and the
conflict it can leave, members, the report link). Each turns a sync or git failure into a clean 400.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel

from latris.operations import sync as ops
from latris.repo.git import GitError
from latris.server.deps import Root
from latris.server.routes._spec import router as spec_router

router = spec_router("sync")

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "project",
    "set_report_link": "communicate.sharing",
}


def _guard(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except ops.SyncError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    except GitError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


class LoginRequestBody(BaseModel):
    server_url: str
    email: str
    intent: str = "auto"


class LoginVerifyBody(BaseModel):
    server_url: str
    email: str
    code: str
    device_name: str | None = None
    intent: str = "auto"
    first_name: str | None = None
    last_name: str | None = None
    organisation: str | None = None
    country: str | None = None
    role: str | None = None
    industry: str | None = None


class ProfileBody(BaseModel):
    first_name: str | None = None
    last_name: str | None = None
    organisation: str | None = None
    country: str | None = None
    role: str | None = None
    industry: str | None = None


class ShareBody(BaseModel):
    name: str


class AddMemberBody(BaseModel):
    email: str
    role: str = "collaborator"


class UpdateMemberBody(BaseModel):
    role: str


class ResolveBody(BaseModel):
    strategy: str  # "ours" | "theirs"


class CloneBody(BaseModel):
    project_id: str
    dest: str


@router.get("/api/sync/account", tags=["sync"])
def account() -> dict[str, Any]:
    return {"account": ops.current_account()}


@router.post("/api/sync/validate", tags=["sync"])
def validate() -> dict[str, Any]:
    """Re-validate access against the control plane (with offline grace).

    Returns ``{state, allowed, account}`` — ``allowed`` is True for ``valid``
    and ``offline_ok``; the GUI routes to the workspace when allowed, else to
    the login screen. Never raises (validate_access resolves all cases)."""
    result = ops.validate_access()
    allowed = result["state"] in ("valid", "offline_ok")
    return {"state": result["state"], "allowed": allowed, "account": result["account"]}


@router.post("/api/sync/login/request", tags=["sync"])
def login_request(body: LoginRequestBody) -> dict[str, bool]:
    _guard(lambda: ops.login_request_code(body.server_url, body.email, body.intent))
    return {"ok": True}


@router.post("/api/sync/login/verify", tags=["sync"])
def login_verify(body: LoginVerifyBody) -> dict[str, Any]:
    acct = _guard(
        lambda: ops.login_verify(
            body.server_url,
            body.email,
            body.code,
            body.device_name,
            intent=body.intent,
            first_name=body.first_name,
            last_name=body.last_name,
            organisation=body.organisation,
            country=body.country,
            role=body.role,
            industry=body.industry,
        )
    )
    return {"account": acct}


@router.patch("/api/sync/profile", tags=["sync"])
def update_profile(body: ProfileBody) -> dict[str, Any]:
    acct = _guard(
        lambda: ops.update_profile(
            body.first_name,
            body.last_name,
            body.organisation,
            body.country,
            body.role,
            body.industry,
        )
    )
    return {"account": acct}


@router.post("/api/sync/logout", tags=["sync"])
def logout() -> dict[str, bool]:
    ops.logout()
    return {"ok": True}


@router.post("/api/sync/share", tags=["sync"])
def share(body: ShareBody, root: Root) -> dict[str, Any]:
    return {"project": _guard(lambda: ops.share(body.name, root=root))}


@router.post("/api/sync/push", tags=["sync"])
def push(root: Root) -> dict[str, str]:
    return {"head": _guard(lambda: ops.authed_push(root=root))}


@router.post("/api/sync/pull", tags=["sync"])
def pull(root: Root) -> dict[str, Any]:
    return _guard(lambda: ops.authed_pull(root=root))


@router.post("/api/sync/resolve", tags=["sync"])
def resolve(body: ResolveBody, root: Root) -> dict[str, str]:
    return {"head": _guard(lambda: ops.resolve_conflict(body.strategy, root=root))}


@router.post("/api/sync/abort", tags=["sync"])
def abort(root: Root) -> dict[str, bool]:
    _guard(lambda: ops.abort_conflict(root=root))
    return {"ok": True}


@router.post("/api/sync/members", tags=["sync"])
def add_member(body: AddMemberBody, root: Root) -> dict[str, Any]:
    return {"member": _guard(lambda: ops.add_member(body.email, body.role, root=root))}


@router.patch("/api/sync/members/{account_id}", tags=["sync"])
def update_member(account_id: str, body: UpdateMemberBody, root: Root) -> dict[str, Any]:
    return {"member": _guard(lambda: ops.update_member(account_id, body.role, root=root))}


@router.delete("/api/sync/members/{account_id}", tags=["sync"])
def remove_member(account_id: str, root: Root) -> dict[str, Any]:
    return _guard(lambda: ops.remove_member(account_id, root=root))


class ReportLinkBody(BaseModel):
    enabled: bool
    pack: str | None = None


@router.post("/api/sync/report-link", tags=["sync"])
def set_report_link(body: ReportLinkBody, root: Root) -> dict[str, Any]:
    return _guard(lambda: ops.set_report_link(body.enabled, pack=body.pack, root=root))


@router.post("/api/sync/clone", tags=["sync"])
def clone(body: CloneBody) -> dict[str, str]:
    path = _guard(lambda: ops.clone_project(body.project_id, Path(body.dest)))
    return {"path": str(path)}
