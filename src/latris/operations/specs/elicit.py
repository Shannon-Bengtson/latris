"""Expert elicitation sessions: start one, add the experts' rounds, aggregate and finalise it
(``latris elicit …``, ``/api/elicitations``)."""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, field_validator

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema import ElicitationIndexEntry, ElicitationSession

STEP = "references"
EXAMPLE_SESSION = "elicitation_01000000000000000000000001"  # the parity fixture's session (an open one)
Protocol = Literal["delphi", "shelf", "idea", "cooke", "ahp", "direct", "workshop", "other"]
SESSION_HELP = "Session ID (or an ID prefix)."


class TargetAttributeInput(BaseModel):
    target_id: str
    attribute: str


def _targets(value: Any) -> Any:
    """'target_id/attribute' text (the CLI's form) as a target; one given as an object passes through."""
    if not isinstance(value, list):
        return value
    out = []
    for item in value:
        if isinstance(item, str):
            target_id, slash, attribute = item.partition("/")
            if not slash or not target_id or not attribute:
                raise ValueError(f"invalid target {item!r}: expected 'target_id/attribute'")
            item = {"target_id": target_id, "attribute": attribute}
        out.append(item)
    return out


class ElicitStartInput(BaseModel):
    protocol: Protocol = Opt(..., "--protocol", "-p", help="The protocol the session follows.")
    facilitator: str = Opt(..., "--facilitator", "-f", help="Facilitator name.")
    experts: list[str] = Opt([], "--expert", "-e", help="Expert name (repeatable).")
    targets: list[TargetAttributeInput] = Opt([], "--target", "-t",
                                              help="Target as 'target_id/attribute' (repeatable).")
    held_at: date | None = Opt(None, "--date", help="Session date (YYYY-MM-DD; default today).")

    _text = field_validator("targets", mode="before")(classmethod(lambda cls, v: _targets(v)))


@operation("elicit.start", cli="elicit start", route=("POST", "/api/elicitations"), step=STEP, mutates=True,
           output=ElicitationSession,
           examples=[{"protocol": "delphi", "facilitator": "Alice", "experts": ["Dr A", "Dr B"],
                      "held_at": "2026-01-02"}])
def start(inp: ElicitStartInput, ctx: OpContext) -> Done[ElicitationSession]:
    """Start a new elicitation session."""
    from latris.operations import elicitation

    session, sha = elicitation.start_session(inp.protocol, inp.facilitator, inp.experts,
                                             [(t.target_id, t.attribute) for t in inp.targets],
                                             held_at=inp.held_at, root=ctx.root)
    return Done(session, sha)


class ElicitRoundInput(BaseModel):
    session_id: str = Arg(help=SESSION_HELP)
    expert: str = Opt(..., "--expert", "-e", help="Expert name.")
    input: str = Opt(..., "--input", "-i", help="Expert's raw input.")
    rationale: str | None = Opt(None, "--rationale", "-r", help="Expert's rationale.")
    round: int = Opt(1, "--round", "-n", help="Round number.", ge=1)


@operation("elicit.round", cli="elicit round", route=("POST", "/api/elicitations/{session_id}/round"),
           step=STEP, mutates=True, output=ElicitationSession,
           examples=[{"session_id": EXAMPLE_SESSION, "expert": "Dr A", "input": "high", "rationale": "data",
                      "round": 2}])
def round_(inp: ElicitRoundInput, ctx: OpContext) -> Done[ElicitationSession]:
    """Add an expert response to a session."""
    from latris.operations import elicitation

    session, sha = elicitation.add_round(inp.session_id, inp.expert, inp.input, rationale=inp.rationale,
                                         round_num=inp.round, root=ctx.root)
    return Done(session, sha)


class ElicitAggregateInput(BaseModel):
    session_id: str = Arg(help=SESSION_HELP)
    result: dict[str, Any] | str = Opt(..., "--result", "-r",
                                       help="Aggregated result: JSON, or text (kept as {\"value\": text}).")
    confidence: str | None = Opt(None, "--confidence", "-c", help="Confidence summary.")

    @field_validator("result", mode="before")
    @classmethod
    def _parsed(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            return {"value": value}
        return parsed if isinstance(parsed, dict) else {"value": parsed}


@operation("elicit.aggregate", cli="elicit aggregate", route=("POST", "/api/elicitations/{session_id}/aggregate"),
           step=STEP, mutates=True, output=ElicitationSession,
           examples=[{"session_id": EXAMPLE_SESSION, "result": "high", "confidence": "both agree"}])
def aggregate(inp: ElicitAggregateInput, ctx: OpContext) -> Done[ElicitationSession]:
    """Set the aggregated result for a session."""
    from latris.operations import elicitation

    result = inp.result if isinstance(inp.result, dict) else {"value": inp.result}
    session, sha = elicitation.aggregate_session(inp.session_id, result, confidence_summary=inp.confidence,
                                                 root=ctx.root)
    return Done(session, sha)


class ElicitSessionInput(BaseModel):
    session_id: str = Arg(help=SESSION_HELP)


@operation("elicit.finalise", cli="elicit finalise", route=("POST", "/api/elicitations/{session_id}/finalise"),
           step="formalise.values", mutates=True, output=ElicitationSession,
           examples=[{"session_id": EXAMPLE_SESSION}])
def finalise(inp: ElicitSessionInput, ctx: OpContext) -> Done[ElicitationSession]:
    """Finalise a session: its targets' values are marked as elicited, from this session, and checked."""
    from latris.operations import elicitation

    session, sha = elicitation.finalise_session(inp.session_id, root=ctx.root)
    return Done(session, sha)


@operation("elicit.list", cli="elicit list", route=("GET", "/api/elicitations"), step=STEP,
           output=list[ElicitationIndexEntry], examples=[{}])
def list_(inp: NoInput, ctx: OpContext) -> list[ElicitationIndexEntry]:
    """List all elicitation sessions."""
    from latris.operations import elicitation

    return elicitation.list_sessions(root=ctx.root)


@operation("elicit.show", cli="elicit show", route=("GET", "/api/elicitations/{session_id}"), step=STEP,
           output=ElicitationSession, examples=[{"session_id": EXAMPLE_SESSION}])
def show(inp: ElicitSessionInput, ctx: OpContext) -> ElicitationSession:
    """Show a single elicitation session."""
    from latris.operations import elicitation

    return elicitation.get_session(inp.session_id, root=ctx.root)
