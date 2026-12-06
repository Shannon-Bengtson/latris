"""Declared analyses, for surfaces that generate their run controls (the editor's analysis forms).

``GET /api/analyses`` lists a model type's analyses with each one's option schema (see
``capabilities.analysis_catalog``), ``GET /api/analyses/choices`` the project's values for those options,
and ``POST /api/analyses/run`` runs and records one from the options filled in.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query

from latris.operations import analysis_inputs
from latris.operations.capabilities import analysis_catalog
from latris.server.deps import Root
from latris.server.routes._envelope import Response, Result

router = APIRouter(prefix="/api/analyses", tags=["analyses"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "analyse"


class AnalysisTool(Response):
    """The chat tool that runs an analysis: its name and description."""

    name: str
    description: str


class AnalysisMethod(Response):
    """The method an analysis stands on (from the foundations registry): what it is, its citation, what it is
    used for and its limits."""

    id: str
    method: str
    citation: str
    used_for: str
    limits: str | None


class DeclaredAnalysis(Response):
    """An analysis a model type declares: the result kind and its title, the analysis that runs it and the JSON
    schema of its options, its workflow step, chart kinds, whether it needs a dataset, its chat tool and the
    method it stands on."""

    model_type: str
    kind: str
    title: str
    analysis: str
    step: str
    analysis_schema: dict[str, Any]  # a JSON schema, each option marked with ``x-input``
    chart_kinds: list[str]
    needs_dataset: bool
    tool: AnalysisTool | None
    method: AnalysisMethod | None


class DeclaredAnalyses(Response):
    """A model type's analyses."""

    analyses: list[DeclaredAnalysis]


class ChoiceFactor(Response):
    """A factor an option can name."""

    id: str
    label: str


class ChoiceDataset(Response):
    """A registered dataset and its columns."""

    name: str
    columns: list[str]


class AnalysisChoices(Response):
    """What a model type's analysis options choose from: its factors, each factor's states (by label), its saved
    scenarios and the registered datasets."""

    factors: list[ChoiceFactor]
    states: dict[str, list[str]]
    scenarios: list[str]
    datasets: list[ChoiceDataset]


class AnalysisRecorded(Response):
    """The recorded run of an analysis."""

    run_id: str


@router.get("")
def list_analyses(model_type: str = Query(...)) -> DeclaredAnalyses:
    """The analyses ``model_type`` declares: result kind, title, the analysis kind and its options' schema
    (each option described and marked ``x-input``), chart kinds, whether it needs a dataset."""
    return DeclaredAnalyses.model_validate({"analyses": analysis_catalog(model_type)})


@router.get("/choices")
def choices(root: Root, model_type: str = Query(...)) -> AnalysisChoices:
    """The factors, states, saved scenarios and datasets ``model_type``'s analysis options choose from."""
    return AnalysisChoices.model_validate(analysis_inputs.choices(model_type, root=root))


_EXAMPLE = {"kind": "dag_estimate", "treatment": "Smoking", "outcome": "Cancer", "dataset": "survey"}


@router.post("/run")
def run(root: Root, options: dict[str, Any] = Body(..., examples=[_EXAMPLE])) -> Result[AnalysisRecorded]:
    """Run and record one analysis: ``kind`` plus its options, as in a build spec's ``analyses``. The result
    is recorded, so it shows in the report and the results list; ``run_id`` names it."""
    return Result(result=AnalysisRecorded(run_id=analysis_inputs.run(options, root=root)), commit_sha=None)
