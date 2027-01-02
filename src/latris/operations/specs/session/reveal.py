"""``session reveal``."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, OpContext, operation
from latris.operations.specs.session import (
    ACTIVITY_HELP,
    BASE,
    EXAMPLE_PRIVATE_ACTIVITY,
    EXAMPLE_PRIVATE_SESSION,
    SESSION_HELP,
    STEP,
)
from latris.schema.sessions import Session


class SessionRevealInput(BaseModel):
    session: str = Arg(help=SESSION_HELP)
    activity: str = Arg(help=ACTIVITY_HELP)


@operation("session.reveal", cli="session reveal", route=("POST", BASE + "/{session}/activities/{activity}/reveal"),
           step=STEP, mutates=True, person=True, output=Session,
           examples=[{"session": EXAMPLE_PRIVATE_SESSION, "activity": EXAMPLE_PRIVATE_ACTIVITY}])
def reveal(inp: SessionRevealInput, ctx: OpContext) -> Done[Session]:
    """Reveal an activity's answers, entered privately until now.

    Until then `session show` says that answers exist and from how many participants, not what they say."""
    from latris.operations.sessions.reveal import reveal as reveal_activity

    ctx.require_person("Revealing a session's answers")
    session, sha = reveal_activity(inp.session, inp.activity, root=ctx.root)
    return Done(session, sha)
