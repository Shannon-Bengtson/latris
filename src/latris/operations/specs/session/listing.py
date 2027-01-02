"""``session list``."""

from __future__ import annotations

from latris.operations.spec import NoInput, OpContext, operation
from latris.operations.specs.session import BASE, STEP
from latris.schema.session_views import SessionLine


@operation("session.list", cli="session list", route=("GET", BASE), step=STEP, output=list[SessionLine],
           examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[SessionLine]:
    """List the sessions: each one's dates, whether it is open, and how much was said in it."""
    from latris.operations.sessions.listing import list_sessions

    return list_sessions(root=ctx.root)
