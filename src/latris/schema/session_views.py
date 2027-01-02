"""What a screen is shown of a session: response shapes, never stored (``schema/sessions.py`` is the record).

They are apart from the record because they hold contributions, which are provenance entries, and the
entries import the record's answer forms. ``operations/sessions/`` builds them."""

from __future__ import annotations

from datetime import date

from pydantic import Field

from latris.schema._base import SchemaModel
from latris.schema.provenance import Contribution
from latris.schema.sessions import Session


class ActivityAnswers(SchemaModel):
    """The answers given in one activity, as a screen shows them. While a private-then-reveal activity
    isn't revealed (``hidden``), that answers exist and from how many participants, and nothing of what
    they say: ``contributions`` is empty."""

    session_id: str
    activity_id: str
    hidden: bool
    answered: int  # how many answers stand
    participants: int  # from how many participants (the group counts as none)
    contributions: list[Contribution] = Field(default_factory=list)


class SessionLine(SchemaModel):
    """One session in the list."""

    id: str
    title: str
    dates: list[date]
    protocol: str
    phase: str
    people: str
    participants: int
    activities: int
    answered: int  # the answers that stand, over all its activities


class LogLine(SchemaModel):
    """One commit a session command made."""

    sha: str
    author: str
    at: str  # ISO 8601, as git holds it
    subject: str


class SessionShown(SchemaModel):
    """A session as a screen shows it: the record, each activity's answers (only that they exist while
    an activity isn't revealed), and its log when asked for."""

    session: Session
    answers: list[ActivityAnswers] = Field(default_factory=list)
    # What each thing the session names by ID is called now: the targets its activities ask about, and
    # the two ends of a link given as an answer.
    names: dict[str, str] = Field(default_factory=dict)
    log: list[LogLine] | None = None
