"""Help documentation endpoints.

These routes serve static help topics — no project root required.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from latris.server.help import get_topic, list_topics
from latris.server.routes._envelope import Response

router = APIRouter(prefix="/api/help", tags=["help"])

# Where each route sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "project"


class HelpTopicSummary(Response):
    """A help topic as the list shows it: its title, summary and the workflow place it is about."""

    id: str
    title: str
    summary: str
    place: str


class HelpTopicPage(HelpTopicSummary):
    """A help topic with its text (Markdown)."""

    body: str


class HelpTopics(Response):
    """Every help topic, in reading order."""

    topics: list[HelpTopicSummary]
    count: int


class HelpTopicFound(Response):
    """One help topic."""

    topic: HelpTopicPage


@router.get("/topics")
def get_help_topics() -> HelpTopics:
    topics = list_topics()
    return HelpTopics(topics=topics, count=len(topics))


@router.get("/topics/{topic_id}")
def get_help_topic(topic_id: str) -> HelpTopicFound:
    topic = get_topic(topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail=f"Help topic '{topic_id}' not found")
    return HelpTopicFound(topic=topic.model_dump(mode="json"))
