"""Sign-offs: a named person, in a role, accepts the model or a part of it (``latris signoff …``,
``/api/provenance/signoffs``)."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.operations.specs._entries import entry_verbs, rationale_opt, target_opt
from latris.schema.provenance import Signoff

BASE = "/api/provenance/signoffs"
STEP = "review"


class SignoffAddInput(BaseModel):
    statement: str | None = Arg(None, help="What the sign-off covers (default: the thing named, or the model).")
    role: str = Opt(..., "--role", help="The signer's role (e.g. 'Senior reviewer').")
    target: str | None = target_opt()
    rationale: str | None = rationale_opt("The signer's notes.")


@operation("signoff.add", cli="signoff add", route=("POST", BASE), step=STEP, mutates=True, person=True,
           output=Signoff, examples=[{"role": "Senior reviewer", "target": "Workload", "rationale": "Reads well."}])
def add(inp: SignoffAddInput, ctx: OpContext) -> Done[Signoff]:
    """Record a sign-off about the model, or about one thing in it. It stands while that thing is as it was
    when signed."""
    from latris.operations import provenance

    ctx.require_person("A sign-off")
    entry, sha = provenance.record_signoff(target_id=inp.target, role=inp.role, scope=inp.statement,
                                           notes=inp.rationale, root=ctx.root)
    return Done(entry, sha)


entry_verbs("signoff", BASE, STEP)
