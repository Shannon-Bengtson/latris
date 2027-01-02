"""``session close``."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, OpContext, operation
from latris.operations.specs.session import BASE, EXAMPLE_SESSION, SESSION_HELP, STEP
from latris.schema.sessions import Session


class SessionCloseInput(BaseModel):
    session: str = Arg(help=SESSION_HELP)


@operation("session.close", cli="session close", route=("POST", BASE + "/{session}/close"), step=STEP,
           mutates=True, person=True, output=Session, examples=[{"session": EXAMPLE_SESSION}])
def close(inp: SessionCloseInput, ctx: OpContext) -> Done[Session]:
    """Close a session: nothing more is recorded in it, and what was said stays on record.

    An activity whose answers are still to be revealed has to be revealed first."""
    from latris.operations.sessions.close import close_session

    ctx.require_person("Closing a session")
    session, sha = close_session(inp.session, root=ctx.root)
    return Done(session, sha)
