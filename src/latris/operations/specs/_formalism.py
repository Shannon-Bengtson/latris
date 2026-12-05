"""What the model types' own groups share (``ach``, ``ft``, ``mcda`` …): ``<group> analyse``, which runs the
type's analysis and, unless asked not to, records it for the report."""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel

from latris.operations.spec import Done, OpContext, Opt, operation


class AnalyseInput(BaseModel):
    record: bool = Opt(True, "--record/--no-record", help="Record the result for reports (--no-record shows it "
                                                         "without).")


def _no_problems(payload: dict[str, Any]) -> bool:
    return not payload["problems"]


def _main_step(model_type: str) -> str:
    """The step of the type's own main analysis (base case for a fault tree, option comparison for MCDA)."""
    from latris.operations import formalisms

    f = formalisms.get(model_type)
    if f is None or not f.results:
        raise ValueError(f"{model_type!r} has no analysis of its own to place `analyse` by")
    return f.results[0].step


def analyse_op(
    group: str,
    module: str,
    *,
    model_type: str,
    doc: str,
    inputs: type[AnalyseInput] = AnalyseInput,
    options: Callable[[Any], dict[str, Any]] = lambda _inp: {},
    recordable: Callable[[dict[str, Any]], bool] = _no_problems,
    examples: list[dict[str, Any]] | None = None,
) -> None:
    """Declare ``<group>.analyse``: ``operations/<module>.analyse`` with ``options(inputs)``, recorded with its
    ``record`` when asked and ``recordable(payload)``. Gives the payload (with ``run_id`` once recorded)."""

    def analyse(inp: AnalyseInput, ctx: OpContext) -> Done[dict[str, Any]]:
        ops = importlib.import_module(f"latris.operations.{module}")
        payload = ops.analyse(root=ctx.root, **options(inp))
        sha = None
        if inp.record and recordable(payload):
            sha, payload["run_id"] = ops.record(payload, root=ctx.root)
        return Done(payload, sha)

    analyse.__annotations__ = {"inp": inputs, "ctx": OpContext, "return": Done[dict[str, Any]]}
    analyse.__doc__ = doc
    operation(f"{group}.analyse", cli=f"{group} analyse", route=("POST", f"/api/{group}/analyse"),
              step=_main_step(model_type), mutates=True, output=dict[str, Any],
              examples=examples if examples is not None else [{"record": False}])(analyse)
