"""The trace from a factor back to its data (``latris data trace``, ``/api/data/trace``). Part of the
``data`` group: ``specs/data/__init__.py`` imports this module. What it reads and says is ``operations/data_trace.py``.
"""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.data_trace import FactorTrace
from latris.operations.spec import Arg, OpContext, operation

TRACE = "/api/data/trace"
STEP = "data"


class TraceInput(BaseModel):
    factor: str = Arg(help="The factor to trace: its label or ID.")


@operation("data.trace", cli="data trace", route=("GET", f"{TRACE}/{{factor}}"), step=STEP, output=FactorTrace,
           examples=[{"factor": "Burnout"}, {"factor": "Workload"}])
def trace(inp: TraceInput, ctx: OpContext) -> FactorTrace:
    """Trace a factor back to its data: the output and column it is bound to and whether that is accepted
    and by whom; each step that leads to it, with its docstring's first line, where its code came from, who
    wrote it, its review, checks and tests, and how its latest run was recorded; and the datasets at the top,
    with where each came from and its fingerprint. A factor with no binding rests on judgement alone.
    `concerns` names what in the chain is unreviewed, untested, never run, or whose latest run failed.
    Reads files; runs nothing."""
    from latris.operations import data_trace

    return data_trace.trace(inp.factor, root=ctx.root)
