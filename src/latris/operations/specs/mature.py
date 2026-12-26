"""The ladder: put a thing back to proposed, mark it checked, sign it off (``latris mature …``,
``/api/maturity``).

One ladder for everything (``operations/maturity.py``; docs/engineering/PROVENANCE.md → "One ladder"):
``review`` records your check, ``approve`` writes a sign-off, ``propose`` clears the check and withdraws a
sign-off that stands.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.schema import Maturity

STEP = "review"
TARGET_HELP = "Entity/edge/finding/mapping/milestone/lineage-node ID or label; a step of a recipe as <recipe>/<step>."
ATTRIBUTE_HELP = ("One value the factor or link holds, in place of the factor or link itself, named as its model "
                  "type names it (e.g. sd:constant, bn:cpt, polarity). The value's check is its own.")


class MatureTarget(BaseModel):
    target: str = Arg(help=TARGET_HELP)
    attribute: str | None = Opt(None, "--attribute", "-a", help=ATTRIBUTE_HELP)


class MaturityMoved(BaseModel):
    """The thing named (and the value of it, where one was) and the rung it is on now."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    target: str
    attribute: str | None = None
    level: Maturity


@operation("mature.propose", cli="mature propose", route=("POST", "/api/maturity/propose"), step=STEP,
           mutates=True, output=MaturityMoved, examples=[{"target": "Workload"}])
def propose(inp: MatureTarget, ctx: OpContext) -> Done[MaturityMoved]:
    """Put the target back to proposed: clear its check, and withdraw a sign-off about it that stands.

    With --attribute, one value the factor or link holds (sd:constant): only that value's check is cleared."""
    from latris.operations import maturity

    level, sha = maturity.propose(inp.target, attribute=inp.attribute, root=ctx.root)
    return Done(MaturityMoved(target=inp.target, attribute=_named(inp.attribute), level=level), sha)


def _named(attribute: str | None) -> str | None:
    return attribute.strip() if attribute and attribute.strip() else None


class MatureReviewInput(BaseModel):
    target: str = Arg(help=TARGET_HELP)
    attribute: str | None = Opt(None, "--attribute", "-a", help=ATTRIBUTE_HELP)
    how: str | None = Opt(None, "--how", help="For a step of a recipe (<recipe>/<step>), how you reviewed it: "
                                                "`code` (you read its code) or `behaviour` (you looked at what "
                                                "a run of it did). Nothing else takes it.")


@operation("mature.review", cli="mature review", route=("POST", "/api/maturity/review"), step=STEP,
           mutates=True, person=True, output=MaturityMoved,
           examples=[{"target": "Workload"}])
def review(inp: MatureReviewInput, ctx: OpContext) -> Done[MaturityMoved]:
    """Mark the target checked: you have looked at it and it is right as recorded.

    With --attribute, one value the factor or link holds is checked in place of the factor or link itself
    (latris mature review "Growth rate" --attribute sd:constant): the value carries its own check, so the
    factor's is left as it is. `latris provenance <factor> --attribute <value>` shows it.

    A step of a recipe is named <recipe>/<step>, and its check is a review of its definition: its code,
    settings, docstring, checks and key. Say how you reviewed it with --how: code (you read it) or behaviour
    (you looked at what a run of it did, which needs a successful run of the step as it is now). A change
    to any part of the definition clears the review, an edit to the code's file included; a different
    environment doesn't, and `latris provenance <recipe>/<step>` says when the latest run used other versions
    than the run it was reviewed with."""
    from latris.operations import maturity

    ctx.require_person("Marking something checked")
    level, sha = maturity.mark_checked(inp.target, attribute=inp.attribute, how=inp.how, root=ctx.root)
    return Done(MaturityMoved(target=inp.target, attribute=_named(inp.attribute), level=level), sha)


class MatureApproveInput(BaseModel):
    target: str = Arg(help=TARGET_HELP)
    role: str = Opt("Reviewer", "--role", "-r", help="Your role in signing it off.")
    statement: str = Opt("Model", "--statement", "-s", help="What the sign-off covers.")
    rationale: str | None = Opt(None, "--rationale", help="The signer's notes.")


@operation("mature.approve", cli="mature approve", route=("POST", "/api/maturity/approve"), step=STEP,
           mutates=True, person=True, output=MaturityMoved,
           examples=[{"target": "Workload", "role": "Lead", "rationale": "Matches the rota data."}])
def approve(inp: MatureApproveInput, ctx: OpContext) -> Done[MaturityMoved]:
    """Sign the target off: a sign-off with your name and role. It stands until what it covers changes."""
    from latris.operations import maturity

    ctx.require_person("Signing something off")
    level, sha = maturity.approve(inp.target, role=inp.role, scope=inp.statement, notes=inp.rationale,
                                  root=ctx.root)
    return Done(MaturityMoved(target=inp.target, level=level), sha)
