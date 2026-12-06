"""Checkpoints: where an AI building a model stops and asks the person (``latris checkpoint …``,
``/api/checkpoints``).

``show`` lists the six checkpoints (framing, structure, values, surprise, testing, audience) and the one open
now, with questions built from the model. ``record`` keeps the person's answers, ``skip`` carries on without
them (with a reason the report shows), ``pace just-build`` stops asking for the rest of the model.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from latris.operations.checkpoints import CheckpointReport
from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema import CheckpointId, PersonInput
from latris.schema.person_input import Pace

STEP = "ai"
WHICH = "framing | structure | values | surprise | testing | audience"


@operation("checkpoint.show", cli="checkpoint show", route=("GET", "/api/checkpoints"), step=STEP,
           output=CheckpointReport, examples=[{}])
def show(inp: NoInput, ctx: OpContext) -> CheckpointReport:
    """Every checkpoint's state, and the one to ask the person about now."""
    from latris.operations import checkpoints

    return checkpoints.checkpoint_report(root=ctx.root)


class CheckpointRecordInput(BaseModel):
    checkpoint: CheckpointId = Arg(help=WHICH)
    answers: str = Opt(..., "--answers", "-a", help="What the person said, in their words.")
    question: list[str] = Opt([], "--question", "-q", help="A question you asked (repeatable; default: the "
                                                           "checkpoint's own).")
    via: str | None = Opt(None, "--via", help="How the answers reached you, e.g. 'chat' (default: the agent).")


@operation("checkpoint.record", cli="checkpoint record", route=("POST", "/api/checkpoints/record"), step=STEP,
           mutates=True, output=PersonInput,
           examples=[{"checkpoint": "framing", "answers": "It's for the volunteer coordinators.", "via": "chat"}])
def record(inp: CheckpointRecordInput, ctx: OpContext) -> Done[PersonInput]:
    """Record the person's answers at a checkpoint."""
    from latris.operations import checkpoints

    entry, sha = checkpoints.record_input(inp.checkpoint, inp.answers, questions=inp.question or None, via=inp.via,
                                          root=ctx.root)
    return Done(entry, sha)


class CheckpointSkipInput(BaseModel):
    checkpoint: CheckpointId = Arg(help=WHICH)
    rationale: str = Opt(..., "--rationale", "-r", help="Why you're carrying on without the person.")
    via: str | None = Opt(None, "--via", help="Who decided to carry on, e.g. 'chat' (default: the agent).")


@operation("checkpoint.skip", cli="checkpoint skip", route=("POST", "/api/checkpoints/skip"), step=STEP,
           mutates=True, output=PersonInput,
           examples=[{"checkpoint": "structure", "rationale": "The person asked me to carry on.", "via": "chat"}])
def skip(inp: CheckpointSkipInput, ctx: OpContext) -> Done[PersonInput]:
    """Carry on past a checkpoint without the person; the report says so, and why."""
    from latris.operations import checkpoints

    entry, sha = checkpoints.skip_checkpoint(inp.checkpoint, inp.rationale, via=inp.via, root=ctx.root)
    return Done(entry, sha)


class CheckpointPaceInput(BaseModel):
    value: Literal["just-build", "ask"] = Arg(help="just-build (the person asked you to carry on alone) | ask")


class CheckpointPace(BaseModel):
    pace: Pace


@operation("checkpoint.pace", cli="checkpoint pace", route=("POST", "/api/checkpoints/pace"), step=STEP,
           mutates=True, output=CheckpointPace, examples=[{"value": "just-build"}])
def pace(inp: CheckpointPaceInput, ctx: OpContext) -> Done[CheckpointPace]:
    """Stop asking for the rest of the model (``just-build``), or start again (``ask``)."""
    from latris.operations import checkpoints

    log, sha = checkpoints.set_pace("just_build" if inp.value == "just-build" else "ask", root=ctx.root)
    return Done(CheckpointPace(pace=log.pace), sha)
