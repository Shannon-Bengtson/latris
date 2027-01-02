"""``session show``."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Arg, OpContext, Opt, operation
from latris.operations.specs.session import BASE, EXAMPLE_PRIVATE_SESSION, EXAMPLE_SESSION, SESSION_HELP, STEP
from latris.schema.session_views import SessionShown


class SessionShowInput(BaseModel):
    session: str = Arg(help=SESSION_HELP)
    log: bool = Opt(False, "--log", help="List the commits the session's commands made: its log is the "
                    "project's history, filtered to the session.")


@operation("session.show", cli="session show", route=("GET", BASE + "/{session}"), step=STEP, output=SessionShown,
           examples=[{"session": EXAMPLE_SESSION}, {"session": EXAMPLE_SESSION, "log": True},
                     {"session": EXAMPLE_PRIVATE_SESSION}])
def show(inp: SessionShowInput, ctx: OpContext) -> SessionShown:
    """Show a session: who took part, its activities, and what was said in each.

    While an activity entered privately hasn't been revealed, it says that answers exist and from how many
    participants, not what they say."""
    from latris.operations.sessions.show import show_session

    return show_session(inp.session, log=inp.log, root=ctx.root)
