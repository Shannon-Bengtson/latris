"""``session activity``: add an activity to a session, with its own settings."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from latris.operations import sessions as record
from latris.operations.targets import resolve
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project
from latris.schema import new_id
from latris.schema.sessions import Ask, Scale, Session, SessionActivity

RULES = ("none",)
"""How an activity's answers combine. Only ``none`` (each answer stands alone) until rules are built."""


def _ask(given: dict[str, Any], paths: ProjectPaths) -> Ask:
    """One thing asked, as stored: a thing named in words becomes its ID, and its attribute is held to
    what that kind of thing has (``operations/targets.py``)."""
    if given.get("structure") or given.get("question") is not None:
        return Ask(**given)
    address = resolve(given.get("target"), paths, attribute=given.get("attribute"))
    if address.attribute is None:
        raise ValueError(
            "what is asked about a thing is one attribute of it: say which (its polarity, its description)")
    return Ask(target_id=address.target_id, attribute=address.attribute)


def add_activity(
    session: str,
    title: str,
    *,
    asks: list[dict[str, Any]],
    entry: str = "open",
    attributed: bool = True,
    round: int = 1,  # noqa: A002 - the activity's own word
    form: str = "text",
    scale: dict[str, Any] | None = None,
    options: list[str] | None = None,
    reasons: str = "optional",
    rule: str = "none",
    root: Path | None = None,
) -> tuple[Session, str]:
    """Add an activity to an open session. Each ask is ``{"target": …, "attribute": …}`` (a thing in
    the model and one attribute of it; no target is the model itself), ``{"structure": True}`` or
    ``{"question": …}``. Returns (session, commit_sha); the new activity is the session's last."""
    paths = require_project(root)
    log = record.load_for_writing(paths)
    found = record.find_session(log, session)
    record.require_open(found)
    if rule not in RULES:
        raise ValueError(f"no rule for combining answers is called {rule!r}. The rules: {', '.join(RULES)}.")
    activity = SessionActivity(
        id=new_id("activity"), title=(title or "").strip(), entry=entry, attributed=attributed, round=round,  # type: ignore[arg-type]
        asks=[_ask(a, paths) for a in asks], form=form,  # type: ignore[arg-type]
        scale=Scale(**scale) if scale is not None else None, options=list(options or []),
        reasons=reasons, rule=rule,  # type: ignore[arg-type]
    )
    found.activities.append(activity)
    file = record.save(paths, log)
    sha = record.commit(
        paths, found, subject=f"Added activity to session: {activity.title}",
        body=f"id: {activity.id}\nentry: {activity.entry}\nform: {activity.form}", files=[file],
    )
    return found, sha
