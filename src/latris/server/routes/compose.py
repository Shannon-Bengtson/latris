"""Compose endpoints — suggest nodes/edges from data, apply staged selections."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from latris.operations import compose as compose_ops
from latris.schema import EntityKind
from latris.server.deps import Root
from latris.server.routes._envelope import Response

router = APIRouter(prefix="/api/compose", tags=["compose"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "build.structure"


# ---------------------------------------------------------------------------
# Request / response bodies
# ---------------------------------------------------------------------------


class SuggestEdgesRequest(BaseModel):
    node_labels: list[str]
    threshold: float = 0.3
    method: str = "pearson"


class ComposeNodeDef(BaseModel):
    label: str
    kind: str = "concept"
    origin: str = "human-direct"
    source_detail: str = ""
    description: str = ""
    # Data provenance (for DataLink creation)
    dataset_id: str | None = None
    column_name: str | None = None


class ComposeEdgeDef(BaseModel):
    from_label: str
    to_label: str
    kind: str | None = None  # None: the project's default (its model types decide)
    origin: str = "human-direct"
    source_detail: str = ""
    description: str = ""
    # Data provenance (for DataLink creation)
    dataset_id: str | None = None
    from_column: str | None = None
    to_column: str | None = None
    statistic: str | None = None
    stat_value: str | None = None


class ApplyRequest(BaseModel):
    nodes: list[ComposeNodeDef] = []
    edges: list[ComposeEdgeDef] = []


class SuggestedColumnStats(Response):
    """A column's summary: its type, how many values it has and how many distinct, and (numeric columns only)
    its mean and range."""

    dtype: str
    nonNull: int
    unique: int
    mean: float | None = None
    min: float | None = None
    max: float | None = None


class NodeSuggestion(Response):
    """A factor a dataset's column could be (columns already a factor, and index or ID columns, left out)."""

    id: str
    label: str
    kind: EntityKind
    description: str
    source: Literal["data"]
    sourceDetail: str
    datasetId: str
    columnName: str
    stats: SuggestedColumnStats | None  # none when the data couldn't be read


class EdgeSuggestion(Response):
    """A link two factors' columns suggest: their correlation in a dataset, above the threshold."""

    id: str
    fromLabel: str
    toLabel: str
    kind: Literal["association"]
    source: Literal["data"]
    sourceDetail: str
    description: str
    coefficient: float
    pValue: float
    rationale: str
    datasetId: str
    fromColumn: str
    toColumn: str
    statistic: str
    statValue: str


class Remapped(Response):
    """A kind given that isn't a model map kind, and the kind it was stored as."""

    label: str  # the factor, or the link as "From → To"
    from_: str = Field(alias="from")
    to: str


class CompositionApplied(Response):
    """What the selections made: the new factors' and links' IDs, the commit, and any kinds remapped."""

    created_ids: list[str]
    commit_sha: str
    remapped: list[Remapped]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


# A column without a numeric summary sends no mean, min or max (rather than null ones).
@router.get("/suggest-nodes", response_model=list[NodeSuggestion], response_model_exclude_unset=True)
def suggest_nodes(root: Root) -> list[dict[str, Any]]:
    """Return candidate entities extracted from dataset column metadata."""
    return compose_ops.suggest_nodes_from_data(root=root)


@router.post("/suggest-edges", response_model=list[EdgeSuggestion])
def suggest_edges(body: SuggestEdgesRequest, root: Root) -> list[dict[str, Any]]:
    """Return candidate edges from pairwise correlations in loaded datasets."""
    return compose_ops.suggest_edges_from_correlations(
        node_labels=body.node_labels,
        threshold=body.threshold,
        method=body.method,
        root=root,
    )


@router.post("/apply")
def apply_selections(body: ApplyRequest, root: Root) -> CompositionApplied:
    """Commit staged Compose selections to the substrate in a single commit."""
    created_ids, sha, remapped = compose_ops.apply_compose_selections(
        nodes=[n.model_dump() for n in body.nodes],
        edges=[e.model_dump() for e in body.edges],
        root=root,
    )
    return CompositionApplied.model_validate({"created_ids": created_ids, "commit_sha": sha, "remapped": remapped})
