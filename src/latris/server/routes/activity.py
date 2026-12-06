"""Recent project activity — ``git log``, with IDs in subjects replaced by names."""

from __future__ import annotations

from fastapi import APIRouter, Query

from latris.operations.activity import recent_activity
from latris.server.deps import Root
from latris.server.routes._envelope import Response

router = APIRouter(prefix="/api/activity", tags=["activity"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "versions"


class ActivityEntry(Response):
    """One recent commit, its subject with IDs put in words."""

    sha: str
    author_name: str
    author_email: str
    timestamp: str  # ISO 8601, as git writes it
    subject: str


class Activity(Response):
    """The project's most recent commits, newest first."""

    entries: list[ActivityEntry]


@router.get("")
def activity(root: Root, limit: int = Query(default=20, ge=1, le=50)) -> Activity:
    return Activity(entries=recent_activity(root, limit=limit))
