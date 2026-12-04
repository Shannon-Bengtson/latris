"""Provenance endpoints: a thing's block, the register, and the verbs every kind of entry shares.

``GET /api/provenance`` is what an editor draws one panel from, for every kind of thing: with
``target`` (or ``model=true``) the block for that thing, with neither the register of every entry.
``/api/provenance/entries`` adds, lists, shows, edits, closes and removes an entry of any kind, under
the names the command line uses. The per-kind POST routes below them are the older spelling, kept
while the app moves over.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from latris.operations import provenance as prov_ops
from latris.operations import provenance_view as view
from latris.server.deps import Root

router = APIRouter(prefix="/api/provenance", tags=["provenance"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "evidence",
    "add_prediction": "test.outcomes",  # a claim to check against an outcome that has not arrived yet
    "record_signoff": "review",
}


class AssumptionRequest(BaseModel):
    statement: str
    rationale: str | None = None
    target_id: str | None = None


class DecisionRequest(BaseModel):
    statement: str
    rationale: str
    target_id: str | None = None


class SignoffRequest(BaseModel):
    role: str = "Reviewer"
    statement: str | None = None
    target_id: str | None = None
    rationale: str | None = None


class SessionRequest(BaseModel):
    held_at: date
    attendees: list[str]
    notes: str | None = None
    notes_file: str | None = None


class QuestionRequest(BaseModel):
    statement: str
    target_id: str | None = None


class ExclusionRequest(BaseModel):
    statement: str
    rationale: str


class PredictionRequest(BaseModel):
    statement: str
    horizon: str


class EntryRequest(BaseModel):
    """A new assumption, decision, exclusion, question or challenge."""

    kind: str
    statement: str
    rationale: str | None = None
    target: str | None = None
    attribute: str | None = None


class EditEntryRequest(BaseModel):
    """What to change; anything left out stays. ``target: ""`` moves it to the model as a whole."""

    statement: str | None = None
    rationale: str | None = None
    target: str | None = None
    attribute: str | None = None


class CloseEntryRequest(BaseModel):
    outcome: str | None = None  # needed when the kind has more than one
    rationale: str


@router.get("")
def provenance(
    root: Root,
    target: str | None = None,
    attribute: str | None = None,
    model: bool = False,
    kind: str | None = None,
    open: bool = False,  # noqa: A002 - the query parameter's name, as on the command line
) -> dict[str, Any]:
    """Everything recorded about ``target`` (the model as a whole with ``model=true``) as one block; with
    neither, the register: every entry (of one ``kind``; only those that stand with ``open``)."""
    if target is None and not model:
        entries = view.register(kind, standing_only=open, root=root)
        return {"result": [e.model_dump(mode="json") for e in entries]}
    return {"result": view.block(target, attribute=attribute, root=root).model_dump(mode="json")}


@router.get("/entries")
def list_entries(
    root: Root,
    kind: str | None = None,
    target: str | None = None,
    attribute: str | None = None,
    open: bool = False,  # noqa: A002
) -> dict[str, Any]:
    entries = prov_ops.list_entries(kind, target=target, attribute=attribute, standing_only=open, root=root)
    return {"result": [e.model_dump(mode="json") for e in entries]}


@router.post("/entries", status_code=201)
def add_entry(body: EntryRequest, root: Root) -> dict[str, Any]:
    entry, sha = prov_ops.add_entry(
        body.kind, body.statement, rationale=body.rationale, target=body.target, attribute=body.attribute, root=root
    )
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.get("/entries/{entry_id}")
def show_entry(entry_id: str, root: Root) -> dict[str, Any]:
    return {"result": view.view(prov_ops.get_entry(entry_id, root=root), root=root).model_dump(mode="json")}


@router.patch("/entries/{entry_id}")
def edit_entry(entry_id: str, body: EditEntryRequest, root: Root) -> dict[str, Any]:
    entry, sha = prov_ops.edit_entry(
        entry_id, statement=body.statement, rationale=body.rationale, target=body.target, attribute=body.attribute,
        root=root,
    )
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.post("/entries/{entry_id}/close")
def close_entry(entry_id: str, body: CloseEntryRequest, root: Root) -> dict[str, Any]:
    entry, sha = prov_ops.close_entry(entry_id, outcome=body.outcome, rationale=body.rationale, root=root)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.delete("/entries/{entry_id}")
def remove_entry(entry_id: str, root: Root) -> dict[str, Any]:
    entry, sha = prov_ops.remove_entry(entry_id, root=root)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.post("/assumptions", status_code=201)
def add_assumption(body: AssumptionRequest, root: Root) -> dict[str, Any]:
    entry, sha = prov_ops.add_assumption(body.statement, body.rationale, target_id=body.target_id, root=root)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.post("/decisions", status_code=201)
def log_decision(body: DecisionRequest, root: Root) -> dict[str, Any]:
    entry, sha = prov_ops.log_decision(body.statement, body.rationale, target_id=body.target_id, root=root)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.post("/signoffs", status_code=201)
def record_signoff(body: SignoffRequest, root: Root) -> dict[str, Any]:
    entry, sha = prov_ops.record_signoff(
        role=body.role,
        scope=body.statement,
        target_id=body.target_id,
        notes=body.rationale,
        root=root,
    )
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.post("/sessions", status_code=201)
def record_session(body: SessionRequest, root: Root) -> dict[str, Any]:
    entry, sha = prov_ops.record_session(
        body.held_at,
        body.attendees,
        notes=body.notes,
        notes_file=body.notes_file,
        root=root,
    )
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.post("/questions", status_code=201)
def add_question(body: QuestionRequest, root: Root) -> dict[str, Any]:
    entry, sha = prov_ops.add_question(body.statement, target_id=body.target_id, root=root)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.post("/exclusions", status_code=201)
def add_exclusion(body: ExclusionRequest, root: Root) -> dict[str, Any]:
    entry, sha = prov_ops.add_exclusion(body.statement, body.rationale, root=root)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}


@router.post("/predictions", status_code=201)
def add_prediction(body: PredictionRequest, root: Root) -> dict[str, Any]:
    entry, sha = prov_ops.add_prediction(body.statement, body.horizon, root=root)
    return {"result": entry.model_dump(mode="json"), "commit_sha": sha}
