"""Report configuration routes — the persisted Communicate report curation.

GET returns the stored config (defaults if unset); PUT replaces it and commits.
The GUI report store reads/writes through here so the Report's curation is a
git-versioned artifact rather than browser localStorage.
"""

from __future__ import annotations

from fastapi import APIRouter, Query

from latris.operations.report_config import (
    load_report_config,
    save_report_config,
)
from latris.schema.report_config import ReportConfig
from latris.server.deps import Root
from latris.server.routes._envelope import Response, Result

router = APIRouter(prefix="/api/report-config", tags=["report-config"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "communicate.report"


class StoredReportConfig(Response):
    """One model type's report configuration (its defaults when none is saved)."""

    result: ReportConfig


@router.get("")
def get_report_config(root: Root, model_type: str = Query(...)) -> StoredReportConfig:
    """Load the persisted report configuration for one formalism."""
    return StoredReportConfig(result=load_report_config(model_type, root=root))


@router.put("")
def put_report_config(body: ReportConfig, root: Root) -> Result[ReportConfig]:
    """Replace one formalism's report configuration and commit.

    The ``model_type`` carried on the body selects which entry to replace.
    """
    config, sha = save_report_config(body, root=root)
    return Result(result=config, commit_sha=sha)
