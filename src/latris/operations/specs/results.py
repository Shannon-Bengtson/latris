"""Recorded results: what reports show from simulations, queries and sensitivity runs, and leaving one out of
them (``latris results …``, ``/api/results``)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from latris.operations.spec import Arg, Done, OpContext, Opt, operation
from latris.operations.specs.analyse import EXAMPLE_EXTERNAL as EXAMPLE_RUN  # a result the parity fixture records
from latris.schema import AnalysisRun


class ListInput(BaseModel):
    all: bool = Opt(False, "--all", help="Include results reports don't show (older or hidden).")


class ResultRow(BaseModel):
    run: AnalysisRun
    date: str  # when it was recorded ("" for a run whose id holds no time)
    model_type: str
    heading: str  # what reports call it (its summary for a result reports don't show)
    in_reports: bool
    hidden: bool
    out_of_date: bool


class Results(BaseModel):
    results: list[ResultRow]
    count: int


def _date(run_id: str) -> str:
    from latris.schema import id_timestamp

    try:
        return id_timestamp(run_id).isoformat(timespec="seconds")
    except ValueError:  # not a ULID-based id: no date to show
        return ""


@operation("results.list", cli="results list", route=("GET", "/api/results"), step="analyse", output=Results,
           examples=[{}, {"all": True}])
def list_(inp: ListInput, ctx: OpContext) -> Results:
    """Results reports show: the latest run of each analysis (--all for every recorded result). Each names its
    model type and the heading reports give it."""
    from latris.exporters.results import result_heading
    from latris.operations import analysis_results as ar

    shown = {r.run.id: r for r in ar.report_results(root=ctx.root)}
    rows = []
    for run, hidden, stale in ar.list_results(root=ctx.root):
        res = shown.get(run.id)
        if res is None and not inp.all:
            continue
        try:
            heading = result_heading(run.result_kind, res.payload) if res else run.output_summary
        except (KeyError, TypeError, ValueError, IndexError):
            heading = run.output_summary
        rows.append(ResultRow(run=run, date=_date(run.id), heading=heading, in_reports=res is not None,
                              hidden=hidden, out_of_date=stale,
                              model_type=ar.KIND_MODEL_TYPE.get(run.result_kind or "", run.target_view or "")))
    return Results(results=rows, count=len(rows))


class RunInput(BaseModel):
    run_id: str = Arg(help="Run ID or a prefix of it.", metavar="RUN")


class ResultShown(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)  # every field is sent

    run: AnalysisRun
    result: dict[str, Any] | None  # its payload
    report: str  # its section of the report (Markdown)
    claims: dict[str, Any]  # the claims it supports, for interpretation
    # Its reader's form (operations/reader.py): the summary and claims worded for someone who has to decide
    # something. None and {} for a kind that has no reader's form yet.
    reader_summary: str | None = None
    reader_claims: dict[str, list[str]] = {}


@operation("results.show", cli="results show", route=("GET", "/api/results/{run_id}"), step="analyse",
           output=ResultShown, examples=[{"run_id": EXAMPLE_RUN}])
def show(inp: RunInput, ctx: OpContext) -> ResultShown:
    """Show one recorded result in full: its run, its payload, its section of the report and the claims it
    supports, with the reader's form of its summary and claims beside them, worded on the project's scale of
    probability words."""
    from latris.exporters.results import render_result
    from latris.operations import analysis_results as ar
    from latris.operations import reader
    from latris.operations.result_claims import claims_for, reader_for

    run, payload = ar.get_result(inp.run_id, root=ctx.root)
    if payload is None:
        return ResultShown(run=run, result=None, report="", claims={})
    stale = next((r.stale for r in ar.report_results(include_hidden=True, root=ctx.root) if r.run.id == run.id),
                 False)
    with reader.using(reader.for_project(ctx.root)):  # worded on the project's scale, as it stands now
        summary, reader_claims = reader_for(run.result_kind or "", payload)
        return ResultShown(run=run, result=payload, report="\n".join(render_result(run, payload, stale=stale)),
                           claims=claims_for(run.result_kind or "", payload), reader_summary=summary,
                           reader_claims=reader_claims)


class ResultHidden(BaseModel):
    run_id: str
    result_kind: str
    hidden: bool


def _set_hidden(inp: RunInput, hidden: bool, ctx: OpContext) -> Done[ResultHidden]:
    from latris.operations import analysis_results as ar

    run, sha = ar.set_hidden(inp.run_id, hidden, root=ctx.root)
    return Done(ResultHidden(run_id=run.id, result_kind=run.result_kind or "", hidden=hidden), sha)


@operation("results.hide", cli="results hide", route=("POST", "/api/results/{run_id}/hide"),
           step="communicate.report", mutates=True, output=ResultHidden, examples=[{"run_id": EXAMPLE_RUN}])
def hide(inp: RunInput, ctx: OpContext) -> Done[ResultHidden]:
    """Leave a result out of reports (it stays in the run log)."""
    return _set_hidden(inp, True, ctx)


@operation("results.unhide", cli="results unhide", route=("POST", "/api/results/{run_id}/unhide"),
           step="communicate.report", mutates=True, output=ResultHidden, examples=[{"run_id": EXAMPLE_RUN}])
def unhide(inp: RunInput, ctx: OpContext) -> Done[ResultHidden]:
    """Show a hidden result in reports again."""
    return _set_hidden(inp, False, ctx)
