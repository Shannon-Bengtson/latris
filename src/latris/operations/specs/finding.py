"""Findings: what an analysis showed, or what a person concluded from it, recorded for the report
(``latris finding …``, ``/api/findings``). A finding moves on the ladder with ``latris mature`` and
``POST /api/maturity``, as any other thing does.

A finding here carries ``maturity`` (the rung it is on, worked out in ``operations/maturity.py``) and
``failed_tests`` (failed or unaccepted tests of an output it is about)."""

from __future__ import annotations

from pydantic import BaseModel

from latris.operations.spec import Arg, Done, NoInput, OpContext, Opt, operation
from latris.schema import Maturity
from latris.schema.findings import Finding, FindingCategory

STEP = "interpret.findings"

# A finding the parity fixture records with this ID, so the examples can name it.
EXAMPLE_FINDING = "finding_" + "0" * 25 + "5"

CATEGORY_HELP = "structure | dynamics | sensitivity | inference | diagnostics | recommendations"


class FindingView(Finding):
    maturity: Maturity
    failed_tests: list[str] = []


def _views(findings: list[Finding], ctx: OpContext) -> list[FindingView]:
    from latris.operations import test_state
    from latris.operations.maturity import Ladder
    from latris.repo.project import require_project

    paths = require_project(ctx.root)
    ladder = Ladder(paths)
    failing = test_state.finding_notes(findings, paths)
    return [FindingView(**f.model_dump(), maturity=ladder.rung(f), failed_tests=failing.get(f.id, []))
            for f in findings]


class AddInput(BaseModel):
    statement: str = Arg(help="The finding, in one sentence.")
    category: FindingCategory = Opt("structure", "--category", "-c", help=CATEGORY_HELP)
    model_type: str | None = Opt(None, "--model-type", "-m", help="Model type the finding is about (default: the "
                                                                  "project's first).")
    detail: str = Opt("", "--detail", help="Supporting detail or reasoning.")
    targets: list[str] = Opt([], "--target", "-t", help="Factor or link the finding concerns (ID, label, or a link "
                                                        "as 'From -> To'). Repeatable.")


@operation("finding.add", cli="finding add", route=("POST", "/api/findings"), step=STEP, mutates=True,
           output=FindingView, examples=[{"statement": "Workload and burnout feed each other.",
                                          "targets": ["Workload -> Burnout"]}])
def add(inp: AddInput, ctx: OpContext) -> Done[FindingView]:
    """Record a finding by hand — e.g. what a loop analysis showed.

    Findings appear in the report's findings section.
    """
    from latris.operations.findings import record_new_finding

    finding, sha = record_new_finding(inp.statement, inp.category, inp.model_type, detail=inp.detail,
                                      target_ids=inp.targets, root=ctx.root)
    return Done(_views([finding], ctx)[0], sha)


class ListInput(BaseModel):
    category: FindingCategory | None = Opt(None, "--category", "-c", help="Only this category.")
    model_type: str | None = Opt(None, "--model-type", "-m", help="Only this model type.")
    maturity: Maturity | None = Opt(None, "--maturity", help="Only findings on this rung: proposed, checked or "
                                                             "signed-off.")
    target: str | None = Opt(None, "--target", "-t", help="Only findings about this factor or link (ID, label, or "
                                                          "'From -> To').")
    limit: int | None = Opt(None, "--limit", "-n", help="At most this many.")


class Findings(BaseModel):
    findings: list[FindingView]
    count: int


@operation("finding.list", cli="finding list", route=("GET", "/api/findings"), step=STEP, output=Findings,
           examples=[{}, {"category": "structure", "maturity": "proposed"}])
def list_(inp: ListInput, ctx: OpContext) -> Findings:
    """List findings, newest first, with optional filters."""
    from latris.operations.findings import list_findings
    from latris.operations.targets import resolve

    target_id = resolve(inp.target, ctx.root).target_id if inp.target else None
    found = list_findings(category=inp.category, model_type=inp.model_type, maturity=inp.maturity,
                          target_id=target_id, limit=inp.limit, root=ctx.root)
    return Findings(findings=_views(found, ctx), count=len(found))


class StaleFindings(BaseModel):
    active: int  # findings not signed off, each checked
    stale: list[FindingView]


# Declared before ``finding.show``, so ``/api/findings/stale`` is not read as a finding's ID.
@operation("finding.check-stale", cli="finding check-stale", route=("GET", "/api/findings/stale"), step="checks",
           output=StaleFindings, examples=[{}])
def check_stale(inp: NoInput, ctx: OpContext) -> StaleFindings:
    """Check every finding that isn't signed off for staleness: the model changed under it (a factor or link it
    is about was removed, or a link it rests on is no longer causal)."""
    from latris.operations.findings import check_staleness, list_findings

    active = [f for rung in ("proposed", "checked") for f in list_findings(maturity=rung, root=ctx.root)]
    stale = [f for f in active if check_staleness(f, root=ctx.root)]
    return StaleFindings(active=len(active), stale=_views(stale, ctx))


class FindingInput(BaseModel):
    finding_id: str = Arg(help="Finding ID or prefix.", metavar="FINDING")


class FindingShown(FindingView):
    stale: bool  # the model changed under it since it was recorded


@operation("finding.show", cli="finding show", route=("GET", "/api/findings/{finding_id}"), step=STEP,
           output=FindingShown, examples=[{"finding_id": EXAMPLE_FINDING}])
def show(inp: FindingInput, ctx: OpContext) -> FindingShown:
    """Show a single finding in detail."""
    from latris.operations.findings import check_staleness, get_finding

    f = get_finding(inp.finding_id, root=ctx.root)
    return FindingShown(**_views([f], ctx)[0].model_dump(), stale=check_staleness(f, root=ctx.root))


class EditInput(FindingInput):
    statement: str | None = Opt(None, "--statement", help="What it says now.")
    detail: str | None = Opt(None, "--detail", help="Supporting detail or reasoning.")
    category: FindingCategory | None = Opt(None, "--category", "-c", help=CATEGORY_HELP)


@operation("finding.edit", cli="finding edit", route=("PATCH", "/api/findings/{finding_id}"), step=STEP,
           mutates=True, output=FindingView,
           examples=[{"finding_id": EXAMPLE_FINDING, "statement": "Burnout drives the leaving."}])
def edit(inp: EditInput, ctx: OpContext) -> Done[FindingView]:
    """Change what a finding says; what you leave out stays. A checked or signed-off one goes back to proposed:
    the check was of what it said before."""
    from latris.operations.findings import edit_finding

    updated, sha = edit_finding(inp.finding_id, statement=inp.statement, detail=inp.detail, category=inp.category,
                                root=ctx.root)
    return Done(_views([updated], ctx)[0], sha)


@operation("finding.remove", cli="finding remove", route=("DELETE", "/api/findings/{finding_id}"), step=STEP,
           mutates=True, output=Finding, examples=[{"finding_id": EXAMPLE_FINDING}])
def remove(inp: FindingInput, ctx: OpContext) -> Done[Finding]:
    """Remove a finding (and any other finding's pointer to it)."""
    from latris.operations.findings import remove_finding

    removed, sha = remove_finding(inp.finding_id, root=ctx.root)
    return Done(removed, sha)
