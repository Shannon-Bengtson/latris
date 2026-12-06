"""The model library: textbook models that ship with Latris, to browse and to start a project from.

Browsing needs no project. Loading builds the model into the open project, which must hold no model yet.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter

from latris.operations import library as ops
from latris.operations.library import LibraryEntry, LibraryLoad
from latris.schema.provenance import Question
from latris.schema.replication import LibraryOrigin, ReplicationBasis, ReplicationChecked
from latris.server.deps import Root
from latris.server.routes._envelope import Response, Result

router = APIRouter(prefix="/api/library", tags=["library"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "project"


class Library(Response):
    """Every model in the library."""

    models: list[LibraryEntry]
    count: int


class Loaded(Response):
    """The library model the open project started from (None when it didn't start from one)."""

    origin: LibraryOrigin | None


class LibraryChange(Response):
    """One thing the library model a project started from says differently now, and the question it raises."""

    import_id: str
    source: str  # the model it was taken from
    item: str  # what changed: "factor: Smoking"
    what: Literal["changed", "added", "removed"]
    statement: str


class LibraryChanges(Response):
    """What the library model the open project started from says differently now."""

    changes: list[LibraryChange]
    count: int


class LibraryModelCheck(Response):
    """One result a library model must reproduce (without how it is measured)."""

    id: str
    claim: str
    expected: float | bool | list[list[str]] | str  # a string for a sign: +, - or ambiguous
    abs_tol: float
    rel_tol: float
    basis: ReplicationBasis
    where: str
    checked: ReplicationChecked


class LibraryModel(Response):
    """One library model, with the results it must reproduce."""

    model: LibraryEntry
    checks: list[LibraryModelCheck]


class LibraryLoaded(Response):
    """A library model built into the open project, and how its results compare with the original."""

    loaded: LibraryLoad


@router.get("")
def list_library() -> Library:
    models = ops.list_library()
    return Library(models=models, count=len(models))


@router.get("/loaded")
def loaded(root: Root) -> Loaded:
    """The library model the open project started from; ``origin`` is null if it didn't start from one."""
    return Loaded(origin=ops.origin(root))


@router.get("/changes")
def changes(root: Root) -> LibraryChanges:
    """What the library model the open project started from says differently now."""
    from latris.operations import imports

    found = [{**asdict(c), "statement": c.statement} for c in imports.source_changes(root=root)]
    return LibraryChanges(changes=found, count=len(found))


@router.post("/changes/ask")
def ask_about_changes(root: Root) -> Result[list[Question]]:
    """Raise an open question about each change not yet asked about; nothing else is changed."""
    from latris.operations import imports

    raised, sha = imports.ask_about_changes(root=root)
    return Result(result=raised, commit_sha=sha)


@router.get("/{model_id}")
def get_model(model_id: str) -> LibraryModel:
    """One model, with the results it must reproduce."""
    checks = [c.model_dump(mode="json", exclude={"measure"}) for c in ops.get_checks(model_id)]
    return LibraryModel(model=ops.get_entry(model_id), checks=checks)


@router.post("/{model_id}/load")
def load(model_id: str, root: Root) -> LibraryLoaded:
    """Build the model into the open project (refused once it has factors) and run its analyses."""
    return LibraryLoaded(loaded=ops.load_into_project(model_id, root=root))
