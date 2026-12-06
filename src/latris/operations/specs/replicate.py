"""Replications: textbook models rebuilt in Latris, and what the library model a project started from says
differently now (``latris replicate …``, ``/api/replicate``).

``replicate check`` and ``replicate build`` stay hand-written (``cli/replicate_cmd.py``), with no route:
each builds whole projects into folders on this machine, outside the open project, and checking every
replication runs each one's analyses (minutes, not a request). The app starts a project from one through
``/api/library``.
"""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Done, NoInput, OpContext, Opt, operation
from latris.schema.replication import Replication

STEP = "project"


@operation("replicate.list", cli="replicate list", route=("GET", "/api/replicate"), step=STEP,
           output=list[Replication], needs_project=False, examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[Replication]:
    """List the replications that ship with Latris.

    Each with its model type, source and the results it must reproduce. Works outside a project."""
    from latris.operations.replications import list_replications

    return list_replications()


class ChangedInput(BaseModel):
    ask: bool = Opt(False, "--ask", help="Raise an open question about each change not yet asked about.")


class SourceChangeView(BaseModel):
    """One thing the library model says differently now, and the question it would raise."""

    import_id: str
    source: str
    item: str
    what: str
    statement: str


class Changed(BaseModel):
    """What changed in the source, and the questions raised about it (with ``ask``)."""

    changes: list[SourceChangeView]
    questions: list[str]
    asked: bool  # whether questions were asked for (``ask``)


@operation("replicate.changed", cli="replicate changed", route=("POST", "/api/replicate/changed"), step=STEP,
           mutates=True, output=Changed, examples=[{}, {"ask": True}])
def changed(inp: ChangedInput, ctx: OpContext) -> Done[Changed]:
    """What the library model this project started from says differently now.

    A corrected value, an erratum. Nothing in the project is changed. With ``ask``, each difference becomes
    an open question, raised by Latris: take the change or keep yours, and close the question with which (the
    commit, if any was raised).
    """
    from dataclasses import asdict

    from latris.operations import imports

    changes = [SourceChangeView(**asdict(c), statement=c.statement) for c in imports.source_changes(root=ctx.root)]
    raised, sha = imports.ask_about_changes(root=ctx.root) if inp.ask else ([], None)
    return Done(Changed(changes=changes, questions=[q.id for q in raised], asked=inp.ask), sha)
