"""Stage gates: can the model move from one stage to the next, and what is left?

A gate composes the checks (``operations/checks``: facts about the files and the structure) with what the
stage before it should have left: a question, a connected map, values, recorded results, tests, an
interpretation (``stages.py``, one function per gate; ``communicate.py``, what's left before the model is
ready to share). Each gate is named by the stage it leads into (``gate("communicate")``). Its items say what
is left, each with a fix; an item that blocks turns the gate red, and every gate after a red one is red too
(``gates()``).

Nothing reads gates but surfaces and checkpoints: gates read checks and the interpretation, never the
other way round.
"""

from __future__ import annotations

from pathlib import Path

from latris.operations.gates.item import Area, Gate, GateItem, Light, light_of
from latris.repo.project import require_project

__all__ = ["Area", "Gate", "GateBlockedError", "GateItem", "Light", "enforce", "gate", "gates", "light_of", "stages"]


def stages() -> list[str]:
    """The stages a gate leads into, in order."""
    from latris.operations.gates.stages import GATES

    return list(GATES)


def gate(to_stage: str, *, model_type: str | None = None, root: Path | None = None) -> Gate:
    """The gate into ``to_stage`` on its own (not held red by an earlier one): for ``model_type``, or the
    project's selected model types."""
    from latris.operations.gates.stages import GATES

    if to_stage not in GATES:
        raise ValueError(f"No gate leads into {to_stage!r}; the gates lead into {', '.join(GATES)}.")
    return GATES[to_stage](require_project(root), model_type)


def gates(*, root: Path | None = None) -> list[Gate]:
    """Every gate, in stage order. A red gate holds every gate after it red."""
    from latris.operations.gates.stages import GATES

    paths = require_project(root)
    out: list[Gate] = []
    for to_stage, assess in GATES.items():
        if out and out[-1].light == "red":
            prev = out[-1]
            out.append(Gate(prev.to_stage, to_stage, "red", "Blocked by an earlier stage.", [GateItem(
                "blocked", f"The gate into {prev.to_stage} is closed: {prev.summary}",
                fix="Complete the earlier stages first.", command="latris gate", area="model",
            )]))
        else:
            out.append(assess(paths, None))
    return out


class GateBlockedError(ValueError):
    """A stage refused because the gate into it has an item that blocks."""

    def __init__(self, g: Gate) -> None:
        blocking = [i for i in g.items if i.blocks]
        super().__init__(
            f"The gate into {g.to_stage} is closed: "
            + "; ".join(f"{i.message}{f' ({i.fix})' if i.fix else ''}" for i in blocking)
        )
        self.gate = g
        self.items = blocking


def enforce(to_stage: str, *, model_type: str | None = None, root: Path | None = None) -> None:
    """Refuse (``GateBlockedError``) while the gate into ``to_stage`` has an item that blocks."""
    g = gate(to_stage, model_type=model_type, root=root)
    if any(i.blocks for i in g.items):
        raise GateBlockedError(g)
