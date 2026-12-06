"""Dataset endpoints. Listing, showing and removing one are built from the operations' specs
(``operations/specs/data.py``), as the ``data`` commands are; the data workspace (an upload, operations,
columns, versions, preview) is written here."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, Query, UploadFile
from pydantic import BaseModel

from latris.operations import datasets as ds_ops
from latris.schema.data_actions import DataAction, DataActionLog
from latris.schema.data_versions import DatasetVersion
from latris.schema.datasets import ColumnDtype, Dataset
from latris.server.deps import Root
from latris.server.routes._envelope import Response, Result
from latris.server.routes._spec import router as spec_router

# The data workspace: an upload, cleaning and reshaping, column metadata, previews and versions.
workspace = APIRouter(prefix="/api/datasets", tags=["datasets"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "data"


# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------


class ApplyOperationRequest(BaseModel):
    kind: str
    params: dict


class UpdateColumnRequest(BaseModel):
    """Either or both: a field left out is left as it is (null clears it)."""

    role: str | None = None
    description: str | None = None


class CreateVersionRequest(BaseModel):
    name: str
    description: str = ""


# ---------------------------------------------------------------------------
# Response bodies
# ---------------------------------------------------------------------------


class DataPage(Response):
    """A page of a dataset's rows, each a list of cell values in column order (None for a missing value)."""

    columns: list[str]
    rows: list[list[Any]]  # cell values as read from the file
    total_rows: int  # in the whole dataset
    offset: int
    limit: int


class DatasetColumnStats(Response):
    """Summary statistics for one column of a dataset."""

    name: str
    dtype: ColumnDtype
    count: int  # values present
    nulls: int  # values missing
    total: int  # rows
    unique: int  # distinct values present


class NumericDatasetColumnStats(DatasetColumnStats):
    """Summary statistics for a numeric column: also its range, mean and spread, over its finite values."""

    infinite: int  # values that are ±infinity, left out of the figures below
    min: float | None  # None when there is no finite value
    max: float | None
    mean: float | None
    std: float | None  # None with fewer than two finite values


# ---------------------------------------------------------------------------
# Registering one (an upload: a file on the caller's machine, which a spec's inputs can't carry)
# ---------------------------------------------------------------------------


@workspace.post("/upload", status_code=201)
async def upload_dataset(
    root: Root,
    file: UploadFile = File(...),
    name: str | None = Form(None),
    description: str = Form(""),
) -> Result[Dataset]:
    """Register an uploaded CSV/TSV. It is named after the file the person chose (never the temporary copy);
    a second upload of the same file name gets a number."""
    if not (name and name.strip()):
        name = ds_ops.free_name(Path(file.filename or "upload.csv").stem, root)
    suffix = Path(file.filename or "upload.csv").suffix
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix, dir=tempfile.gettempdir()) as tmp:
        tmp.write(await file.read())
        tmp_path = Path(tmp.name)
    try:
        dataset, sha = ds_ops.upload_dataset(tmp_path, name=name, description=description, root=root)
    finally:
        tmp_path.unlink(missing_ok=True)
    return Result(result=dataset, commit_sha=sha)


# ---------------------------------------------------------------------------
# Data operations
# ---------------------------------------------------------------------------


@workspace.post("/{dataset_id}/operations")
def apply_operation(
    dataset_id: str,
    body: ApplyOperationRequest,
    root: Root,
) -> Result[DataAction]:
    action, sha = ds_ops.apply_operation(
        dataset_id,
        body.kind,
        body.params,
        root=root,
    )
    return Result(result=action, commit_sha=sha)


# ---------------------------------------------------------------------------
# Column metadata
# ---------------------------------------------------------------------------


@workspace.patch("/{dataset_id}/columns/{column_name}")
def update_column(
    dataset_id: str,
    column_name: str,
    body: UpdateColumnRequest,
    root: Root,
) -> Result[Dataset]:
    kwargs: dict[str, Any] = {k: getattr(body, k) for k in body.model_fields_set}

    dataset, sha = ds_ops.update_column_metadata(
        dataset_id,
        column_name,
        **kwargs,
        root=root,
    )
    return Result(result=dataset, commit_sha=sha)


# ---------------------------------------------------------------------------
# Preview and stats
# ---------------------------------------------------------------------------


@workspace.get("/{dataset_id}/preview")
def preview_data(
    dataset_id: str,
    root: Root,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=10000),
) -> DataPage:
    return DataPage(**ds_ops.preview_data(dataset_id, offset=offset, limit=limit, root=root))


@workspace.get("/{dataset_id}/stats/{column_name}")
def column_stats(
    dataset_id: str,
    column_name: str,
    root: Root,
) -> NumericDatasetColumnStats | DatasetColumnStats:
    stats = ds_ops.column_stats(dataset_id, column_name, root=root)
    return NumericDatasetColumnStats(**stats) if "infinite" in stats else DatasetColumnStats(**stats)


# ---------------------------------------------------------------------------
# Action log
# ---------------------------------------------------------------------------


@workspace.get("/{dataset_id}/actions", response_model=DataActionLog)
def get_actions(dataset_id: str, root: Root) -> dict[str, Any]:
    log = ds_ops.get_action_log(dataset_id, root=root)
    return log.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Versioning
# ---------------------------------------------------------------------------


@workspace.post("/{dataset_id}/versions", status_code=201)
def create_version(
    dataset_id: str,
    body: CreateVersionRequest,
    root: Root,
) -> Result[DatasetVersion]:
    version, sha = ds_ops.version_dataset(
        dataset_id,
        body.name,
        description=body.description,
        root=root,
    )
    return Result(result=version, commit_sha=sha)


@workspace.get("/{dataset_id}/versions")
def list_versions(dataset_id: str, root: Root) -> list[DatasetVersion]:
    return ds_ops.list_versions(dataset_id, root=root)


@workspace.post("/{dataset_id}/versions/{version_id}/restore")
def restore_version(
    dataset_id: str,
    version_id: str,
    root: Root,
) -> Result[Dataset]:
    dataset, sha = ds_ops.restore_version(
        dataset_id,
        version_id,
        root=root,
    )
    return Result(result=dataset, commit_sha=sha)


router = APIRouter()
router.include_router(spec_router("data"))
router.include_router(workspace)
