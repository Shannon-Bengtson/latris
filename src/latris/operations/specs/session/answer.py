"""``session answer``."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.operations.specs._entries import attribute_opt, rationale_opt, target_opt
from latris.operations.specs.session import (
    ACTIVITY_HELP,
    BASE,
    EXAMPLE_ACTIVITY,
    EXAMPLE_PARTICIPANT,
    EXAMPLE_SESSION,
    SESSION_HELP,
    STEP,
)
from latris.schema.provenance import Contribution
from latris.schema.sessions import Answer


class SessionAnswerInput(BaseModel):
    session: str = Arg(help=SESSION_HELP)
    activity: str = Arg(help=ACTIVITY_HELP)
    answer: Answer | str = Arg(
        help="The answer, in the form the activity asks for: words; a number; a probability (0.3); quantiles "
             "(0.05=10,0.5=20,0.95=40); a point with its interval as low,value,high (10,20,40); a rating; one of "
             "the options; a signed link ('Workload -> Burnout +'); a link weight ('Workload -> Burnout 0.6').")
    participant: str | None = Opt(None, "--participant", "-p", help="Who said it: a participant's name or label. "
                                  "Left out for the group's answer, where answers aren't attributed.")
    statement: str | None = Opt(None, "--statement", "-s", help="Their words, beside the answer.")
    rationale: str | None = rationale_opt("Their reasons.")
    target: str | None = target_opt(" Needed only when the activity asks about more than one thing.")
    attribute: str | None = attribute_opt()
    structure: bool = Opt(False, "--structure", help="It answers the activity's ask about the model's structure.")
    question: str | None = Opt(None, "--question", help="The question of the activity's that it answers.")


@operation("session.answer", cli="session answer", route=("POST", BASE + "/{session}/activities/{activity}/answers"),
           step=STEP, mutates=True, output=Contribution,
           examples=[{"session": EXAMPLE_SESSION, "activity": EXAMPLE_ACTIVITY, "answer": "0.4",
                      "participant": EXAMPLE_PARTICIPANT, "statement": "Less than half, I think.",
                      "rationale": "Last winter's rota."}])
def answer(inp: SessionAnswerInput, ctx: OpContext) -> Done[Contribution]:
    """Record what a participant, or the group, said in an activity.

    The answer is held to the activity: its form, what it asks about, its participants, and its reasons where
    they are required. Answering the same thing again supersedes the earlier answer, which stays on record.
    An answer an AI agent relays is recorded as relayed and stays unchecked until a person confirms it; an
    agent is never a participant."""
    from latris.operations.sessions.answer import record_answer

    given = inp.answer if isinstance(inp.answer, str) else inp.answer.model_dump()
    entry, sha = record_answer(
        inp.session, inp.activity, given, by=inp.participant, statement=inp.statement, rationale=inp.rationale,
        target=inp.target, attribute=inp.attribute, structure=inp.structure, question=inp.question,
        agent=ctx.agent, root=ctx.root,
    )
    return Done(entry, sha)
