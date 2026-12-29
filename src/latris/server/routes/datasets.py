"""Dataset endpoints. Listing, showing and removing one are built from the operations' specs
(``operations/specs/data/``), as the ``data`` commands are; an upload, a column's metadata, a page of rows
and a column's statistics are written here. The rows and statistics are read from the store
(``operations/data_access.py``); nothing here changes a dataset's bytes."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, Query, UploadFile
from pydantic import BaseModel

from latris.operations import data_access
from latris.operations import datasets as ds_ops
from latris.schema.datasets import ColumnDtype, Dataset
from latris.server.deps import Root
from latris.server.routes._envelope import Response, Result
from latris.server.routes._spec import router as spec_router

# The data workspace: an upload, column metadata, a page of rows and a column's statistics.
workspace = APIRouter(prefix="/api/datasets", tags=["datasets"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "data"


# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------


class UpdateColumnRequest(BaseModel):
    """Either or both: a field left out is left as it is (null clears it)."""

    role: str | None = None
    description: str | None = None


# ---------------------------------------------------------------------------
# Response bodies
# ---------------------------------------------------------------------------


class DataPage(Response):
    """A page of a dataset's rows, each a list of cell values in column order (None for a missing value)."""

    columns: list[str]
    rows: list[list[Any]]  # cell values as read from the dataset's bytes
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
    """Register an uploaded file: a CSV, TSV or Parquet file (a table), a NetCDF file (a grid) or a GeoPackage,
    GeoJSON or GeoParquet file or a shapefile in a .zip (shapes); a grid and shapes where their libraries are installed
    (without them the answer says what to install). Its bytes go to the store. It is named
    after the file the person chose (never the temporary copy), which is also where it came from, and a
    refusal of what the file holds names that file too; a second
    upload of the same file name gets a number, and one given the name of a dataset already registered is a
    new version of it."""
    chosen = _chosen_name(file.filename)
    if not (name and name.strip()):
        name = ds_ops.free_name(Path(chosen).stem, root)
    # The copy is written under the chosen file's own name, in a folder of its own: what Latris says about
    # the file (a refusal of what it holds, its readers' words) names the file the person chose (#541).
    with tempfile.TemporaryDirectory(prefix="latris-upload-", ignore_cleanup_errors=True) as folder:
        path = Path(folder) / chosen
        path.write_bytes(await file.read())
        dataset, sha = ds_ops.add_dataset(path, name=name, description=description, location=chosen, root=root)
    return Result(result=dataset, commit_sha=sha)


def _chosen_name(filename: str | None) -> str:
    """The name of the file the person chose, without any folder its name came with (a browser may send one);
    ``upload.csv`` when it has none."""
    chosen = Path((filename or "").replace("\\", "/")).name
    return chosen if chosen not in ("", ".", "..") else "upload.csv"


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
    return DataPage(**data_access.preview(dataset_id, offset=offset, limit=limit, root=root))


@workspace.get("/{dataset_id}/stats/{column_name}")
def column_stats(
    dataset_id: str,
    column_name: str,
    root: Root,
) -> NumericDatasetColumnStats | DatasetColumnStats:
    stats = data_access.column_stats(dataset_id, column_name, root=root)
    return NumericDatasetColumnStats(**stats) if "infinite" in stats else DatasetColumnStats(**stats)


router = APIRouter()
router.include_router(spec_router("data"))
router.include_router(workspace)
