"""Challenges: someone disputes a thing, or one claim about it. Open one, discuss it, close it
(``latris challenge …``, ``/api/challenges``)."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, OpContext, operation
from latris.operations.specs._entries import add_entry_op, entry_verbs, example_id
from latris.schema import Challenge

BASE = "/api/challenges"
STEP = "review"

add_entry_op("challenge", BASE, STEP, statement_help="The argument against the target.",
             rationale_help="Why it is worth raising.",
             doc="Open a challenge against the model, a thing in it, or one claim about that thing.",
             examples=[{"statement": "Workload doesn't drive burnout here.", "target": "Workload -> Burnout"}])


class ChallengeTurnInput(BaseModel):
    challenge: str = Arg(help="Challenge ID or prefix.")
    message: str = Arg(help="Your turn in the conversation.")


@operation("challenge.turn", cli="challenge turn", route=("POST", f"{BASE}/{{challenge}}/turns"), step=STEP,
           mutates=True, output=Challenge,
           examples=lambda: [{"challenge": example_id("challenge"), "message": "The logs disagree."}])
def turn(inp: ChallengeTurnInput, ctx: OpContext) -> Done[Challenge]:
    """Append a conversation turn to an open challenge."""
    from latris.operations import challenges

    ch, sha = challenges.add_turn(inp.challenge, inp.message, root=ctx.root)
    return Done(ch, sha)


entry_verbs("challenge", BASE, STEP)
