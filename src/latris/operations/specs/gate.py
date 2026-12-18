"""The gates: can the model move on to the next stage, and what is left? (``latris gate``, ``GET /api/gates``)."""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Any

from pydantic import BaseModel, ConfigDict, with_config

from latris.operations.checkpoints import Checkpoint
from latris.operations.gates import Gate
from latris.operations.spec import Arg, OpContext, Opt, operation


@with_config(ConfigDict(json_schema_serialization_defaults_required=True))  # every field is sent
@dataclass
class AskedGate(Gate):
    """A gate named on its own while an AI agent runs the CLI, with the checkpoint the person may still have a
    say at (never on the server: the app is used by a person)."""

    checkpoint: Checkpoint | None = None


class GateInput(BaseModel):
    stage: str | None = Arg(None, help="The stage the gate leads into (build, formalise, analyse, test, interpret, "
                                       "communicate). Default: every gate, in order.")
    model_type: str | None = Opt(None, "--model-type", "-m",
                                 help="With a stage: the model type to check (default: every model type the "
                                      "project is).")


def _fails(result: Any) -> int:
    """Every gate: 1 while one is red. One gate: 1 while anything is left."""
    if isinstance(result, list):
        return int(any(g.light == "red" for g in result))
    return int(bool(result.items))


@operation("gate", cli="gate", route=("GET", "/api/gates"), step="checks", output=list[Gate] | AskedGate,
           fails_when=_fails, examples=[{}, {"stage": "communicate"}, {"stage": "build"}])
def gate(inp: GateInput, ctx: OpContext) -> list[Gate] | Gate:
    """Can the model move on? Each gate's light (green: nothing left; yellow: items left, none blocking; red: one
    blocks, or an earlier gate is red) and what is left, each with how to fix it.

    `latris gate communicate` is the handover check: is the model ready to hand to a board? A gate named
    exits 1 while anything is left; with no stage, every gate, exiting 1 while one is red. Over the API, a
    stage named answers that gate on its own (not held red by an earlier one); none, every gate in order.
    """
    from latris.operations import checkpoints, gates

    if inp.stage is None:
        return gates.gates(root=ctx.root)
    found = gates.gate(inp.stage, model_type=inp.model_type, root=ctx.root)
    checkpoint = checkpoints.open_for_agent(ctx.agent, root=ctx.root)  # the person may still have a say
    if checkpoint is None:
        return found
    return AskedGate(**{f.name: getattr(found, f.name) for f in fields(found) if f.init}, checkpoint=checkpoint)
