"""Test routes — the tests of the model, their runs and where each stands. Mirrors the `test` CLI."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from latris.operations import model_tests, test_kinds
from latris.operations import provenance_view as pv
from latris.repo.project import require_project
from latris.schema.workflow import step
from latris.server.deps import Root

router = APIRouter(prefix="/api/tests", tags=["tests"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "test"


class ObserveRequest(BaseModel):
    """The output a test reads: a factor by its label or ID."""

    target: str
    cell: str | None = None
    metric: str | None = None
    state: str | None = None


class ChangeRequest(BaseModel):
    """One input moved for the test: set ``to`` a value or a state, or moved ``by`` an amount ("+20%")."""

    target: str
    cell: str | None = None
    to: float | str | None = None
    by: str | None = None
    mode: Literal["observe", "set"] | None = None


class SweepRequest(BaseModel):
    """One input taken across a range (a monotonic test)."""

    target: str
    cell: str | None = None
    low: float
    high: float
    points: int | None = None


class OtherRequest(BaseModel):
    """The other model type's side of an agreement test: what to change there and what to read."""

    model_type: str
    observe: ObserveRequest
    changes: list[ChangeRequest] = Field(default_factory=list)


class DataRequest(BaseModel):
    """What a test against data reads: the dataset, the split and the measure."""

    dataset: str
    time: str
    column: str | None = None
    after: float | None = None  # rows later than this time are held out
    fit: list[str] = Field(default_factory=list)
    also: dict[str, str] = Field(default_factory=dict)
    scale: Literal["linear", "log"] = "linear"
    measure: Literal["rmse", "mae", "bias", "r2", "log-loss", "brier", "accuracy", "coverage"] | None = None
    # How rows are held out when not by time; with it, the share (holdout), the parts (k-fold), the seed
    # rows are sampled with, and the column of groups (grouped).
    split: Literal["holdout", "k-fold", "leave-one-out", "grouped"] | None = None
    fraction: float | None = None
    k: int | None = None
    seed: int | None = None
    group: str | None = None
    min_rows: int | None = None  # with fewer held-out rows the test decides nothing
    where: dict[str, str] = Field(default_factory=dict)  # only the rows with these values: column → value


class IndependenceRequest(BaseModel):
    """What an implied-independence test reads: the factor in ``observe`` and ``of`` are held independent
    given ``given``, in a dataset."""

    dataset: str
    of: str
    given: list[str] = Field(default_factory=list)
    columns: dict[str, str] = Field(default_factory=dict)  # factor → column, where it isn't named like it
    measure: Literal["linear", "rank"] = "linear"


class RefutationRequest(BaseModel):
    """What a refutation test reads: the effect of ``treatment`` on the factor in ``observe``, estimated
    again from the dataset under a refuter."""

    dataset: str
    treatment: str
    refuter: Literal["placebo", "random-common-cause", "subset", "negative-control"]
    seed: int | None = None
    share: float | None = None  # subset: the share of rows kept
    control_column: str | None = None  # negative-control: an outcome the treatment can't affect
    adjust: list[str] | None = None
    columns: dict[str, str] = Field(default_factory=dict)


class ImpliedRequest(BaseModel):
    """A test for each implied independence that has none: one dataset, one threshold, one rationale."""

    dataset: str
    max: float | None = None
    measure: Literal["linear", "rank"] = "linear"
    columns: dict[str, str] = Field(default_factory=dict)
    rationale: str | None = None
    model_type: str | None = None


class TestRequest(BaseModel):
    kind: str
    statement: str | None = None
    observe: ObserveRequest
    changes: list[ChangeRequest] = Field(default_factory=list)
    sweep: SweepRequest | None = None
    scenario: str | None = None  # a saved scenario (name or ID) the test starts from
    expect: str | None = None
    min: float | None = None
    max: float | None = None
    equals: float | None = None
    tolerance: float | str | None = None  # an amount, or a share of the value as "1%"
    rank: Literal["above", "below"] | None = None
    than: ObserveRequest | None = None
    choice: str | None = None  # the option the model must choose (a choice test)
    other: OtherRequest | None = None
    data: DataRequest | None = None
    independence: IndependenceRequest | None = None
    refutation: RefutationRequest | None = None
    source: str | None = None  # a reference's key: where the criterion comes from, cited on the test
    rationale: str | None = None
    model_type: str | None = None


class EditRequest(BaseModel):
    """What to change. In ``criterion``, a key set to null is cleared and one left out is kept."""

    statement: str | None = None
    rationale: str | None = None
    criterion: dict[str, Any] | None = None


class RunRequest(BaseModel):
    tests: list[str] = Field(default_factory=list)  # none: every active test
    stale_only: bool = False


class RationaleRequest(BaseModel):
    rationale: str | None = None


def _all(root: Root, retired: bool) -> dict[str, Any]:
    found = model_tests.standings(include_retired=retired, root=root)
    return {"summary": model_tests.summary(found), "tests": [model_tests.describe(s) for s in found]}


@router.get("/implied")
def list_implied(root: Root, model_type: str | None = None) -> dict[str, Any]:
    """The independences the model's structure implies (a causal DAG), each with the test that holds it
    against data when there is one."""
    return {"result": model_tests.implied_independences(model_type, root=root)}


@router.post("/implied", status_code=201)
def add_implied(body: ImpliedRequest, root: Root) -> dict[str, Any]:
    """Write a test for each implied independence that has none yet; what couldn't be written is listed
    with why."""
    added, skipped, sha = model_tests.add_implied_tests(
        body.dataset, maximum=body.max, measure=body.measure, columns=body.columns, rationale=body.rationale,
        model_type=body.model_type, root=root)
    return {"result": {"added": [model_tests.describe(model_tests.standing(t.id, root=root)) for t in added],
                       "skipped": skipped}, "commit_sha": sha}


@router.get("/kinds")
def list_kinds(root: Root, model_type: str | None = None) -> dict[str, Any]:
    """The kinds of test, by step of the Test stage; ``unable`` says why ``model_type`` can't have one."""
    return {"result": [
        {"kind": k.name, "title": k.title, "step": k.step, "step_name": step(k.step).name, "holds": k.holds,
         "unable": k.unable(model_type) if model_type else None}
        for k in test_kinds.kinds()
    ]}


@router.get("")
def list_tests(root: Root, retired: bool = False) -> dict[str, Any]:
    """Every test with where it stands, and the summary line ("No tests recorded." when there are none)."""
    return {"result": _all(root, retired)}


@router.post("", status_code=201)
def add_test(body: TestRequest, root: Root) -> dict[str, Any]:
    test, sha = model_tests.add_test(
        body.kind, body.statement, observe=body.observe.model_dump(),
        changes=[c.model_dump() for c in body.changes], sweep=body.sweep.model_dump() if body.sweep else None,
        scenario=body.scenario,
        expect=body.expect, minimum=body.min, maximum=body.max, equals=body.equals, tolerance=body.tolerance,
        other=body.other.model_dump() if body.other else None, data=body.data.model_dump() if body.data else None,
        independence=body.independence.model_dump() if body.independence else None,
        refutation=body.refutation.model_dump() if body.refutation else None,
        choice=body.choice, source=body.source, rank=body.rank, than=body.than.model_dump() if body.than else None,
        rationale=body.rationale, model_type=body.model_type, root=root,
    )
    return {"result": model_tests.describe(model_tests.standing(test.id, root=root)), "commit_sha": sha}


@router.post("/run")
def run_tests(body: RunRequest, root: Root) -> dict[str, Any]:
    found, sha = model_tests.run_tests(body.tests, stale_only=body.stale_only, root=root)
    return {"result": {"ran": [model_tests.describe(s) for s in found], **_all(root, False)}, "commit_sha": sha}


@router.get("/{test_id}")
def get_test(test_id: str, root: Root) -> dict[str, Any]:
    """One test in full: what it asks, every run, and everything recorded about it."""
    s = model_tests.standing(test_id, root=root)
    history = [r.model_dump(mode="json") for r in model_tests.runs(require_project(root)) if r.test_id == s.test.id]
    block = pv.block(s.test.id, root=root)
    return {"result": {**model_tests.describe(s), "runs_history": history,
                       "provenance": block.model_dump(mode="json")}}


@router.patch("/{test_id}")
def edit_test(test_id: str, body: EditRequest, root: Root) -> dict[str, Any]:
    test, sha = model_tests.edit_test(test_id, statement=body.statement, rationale=body.rationale,
                                      criterion=body.criterion, root=root)
    return {"result": model_tests.describe(model_tests.standing(test.id, root=root)), "commit_sha": sha}


@router.post("/{test_id}/confirm")
def confirm_test(test_id: str, root: Root) -> dict[str, Any]:
    test, sha = model_tests.confirm_test(test_id, root=root)
    return {"result": model_tests.describe(model_tests.standing(test.id, root=root)), "commit_sha": sha}


@router.post("/{test_id}/waive")
def waive_test(test_id: str, body: RationaleRequest, root: Root) -> dict[str, Any]:
    decision, sha = model_tests.waive_test(test_id, body.rationale or "", root=root)
    return {"result": decision.model_dump(mode="json"), "commit_sha": sha}


@router.post("/{test_id}/retire")
def retire_test(test_id: str, body: RationaleRequest, root: Root) -> dict[str, Any]:
    test, sha = model_tests.retire_test(test_id, body.rationale or "", root=root)
    return {"result": model_tests.describe(model_tests.standing(test.id, root=root)), "commit_sha": sha}


@router.delete("/{test_id}")
def remove_test(test_id: str, root: Root) -> dict[str, Any]:
    test, sha = model_tests.remove_test(test_id, root=root)
    return {"result": test.model_dump(mode="json"), "commit_sha": sha}
