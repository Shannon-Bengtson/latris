"""What the model types' own groups share (``ach``, ``ft``, ``mcda`` …): ``<group> analyse``, which runs the
type's analysis and, unless asked not to, records it for the report."""

from __future__ import annotations

import importlib
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, SerializerFunctionWrapHandler, model_serializer

from latris.operations.spec import Done, OpContext, Opt, operation


class AsGiven(BaseModel):
    """A payload read from the dict an analysis builds: a key the dict left out stays out when it is written
    back, rather than coming back as its default (``null``), so describing the payload doesn't change it."""

    @model_serializer(mode="wrap")
    def _as_given(self, handler: SerializerFunctionWrapHandler):  # no return type: the schema stays the model's
        data = handler(self)
        absent = {f.alias or name for name, f in type(self).model_fields.items()
                  if name not in self.model_fields_set and not f.is_required()}
        return {k: v for k, v in data.items() if k not in absent}


class AnalyseProblem(BaseModel):
    """A structure problem that stops the analysis: the thing it is about (its label), its code and what to do."""

    label: str
    kind: str
    message: str


class AnalysePayload(AsGiven):
    """What every model type's analysis gives: its structure ``problems`` (the rest is empty or absent while
    there are any), and the ``run_id`` of the recorded result once it is recorded."""

    problems: list[AnalyseProblem]
    run_id: str | None = None


class DatasetUsed(BaseModel):
    """What a fit or estimate read (``operations/data_access.py``): a dataset, or a recipe's output. ``id`` is
    its reference (a dataset's ID, or ``<recipe ID>/<step ID>``), ``name`` how a person names it, ``location``
    where it came from, and ``fingerprint`` what was read (``sha256:<64 hex>``)."""

    id: str
    name: str
    location: str
    fingerprint: str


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
    output: type[AnalysePayload],
    doc: str,
    inputs: type[AnalyseInput] = AnalyseInput,
    options: Callable[[Any], dict[str, Any]] = lambda _inp: {},
    recordable: Callable[[dict[str, Any]], bool] = _no_problems,
    examples: list[dict[str, Any]] | None = None,
) -> None:
    """Declare ``<group>.analyse``: ``operations/<module>.analyse`` with ``options(inputs)``, recorded with its
    ``record`` when asked and ``recordable(payload)``. Gives the payload (with ``run_id`` once recorded), which
    ``output`` describes."""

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
              step=_main_step(model_type), mutates=True, output=output,
              examples=examples if examples is not None else [{"record": False}])(analyse)
