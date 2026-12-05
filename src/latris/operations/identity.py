"""Who is acting: a person, or an AI agent driving the CLI on a person's behalf (see ``cli/_agent.py`` for
how an agent is recognised and what it changes). The rules live here so every surface applies them the
same way: an operation asks ``require_person`` (through its ``OpContext``) before it records a person's
judgement, whether the CLI or a route called it."""

from __future__ import annotations

import os

from latris.operations.commit import FOR_PERSON_ENV

AGENT_ENV = "LATRIS_AGENT"


def detected_agent() -> str | None:
    """The name of the AI agent running this process, or None for a person."""
    explicit = os.environ.get(AGENT_ENV, "").strip()
    if explicit:
        return None if explicit.lower() in {"none", "0", "false", "no"} else explicit
    named = os.environ.get("AI_AGENT", "").strip()
    if named:
        return named
    if os.environ.get("CLAUDECODE", "").strip() == "1":
        return "claude-code"
    return None


def default_by(value: str | None, agent: str | None = None, *, detect: bool = True) -> str:
    """Resolve a ``--by`` / ``--verified-by`` left unset: ``ai`` under an agent, else ``human``."""
    if value is not None:
        return value
    if agent is None and detect:
        agent = detected_agent()
    return "ai" if agent else "human"


def require_person(confirmed: bool, action: str, agent: str | None = None, *, detect: bool = True) -> None:
    """Refuse an action that records a person's judgement when an agent runs it, unless the agent says the
    person reviewed it themselves and asked for it (``--confirmed-by-person``)."""
    if agent is None and detect:
        agent = detected_agent()
    if agent is None:
        return
    if not confirmed:
        raise ValueError(
            f"{action} records a person's judgement, and this command is being run by an AI agent ({agent}). "
            "If the person reviewed it themselves and asked you to record it, re-run with "
            "--confirmed-by-person (the commit notes that you recorded it for them). Otherwise leave it "
            "for them to do."
        )
    os.environ[FOR_PERSON_ENV] = "1"
