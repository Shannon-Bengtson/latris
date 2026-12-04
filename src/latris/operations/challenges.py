"""Challenge workflow — attack a model element, resolve to a terminal state.

Challenges are stored in ``provenance/challenges.yaml`` (written through
``operations/provenance.py``) and evolve through two states:
``open`` (default on creation) and one of six terminal states on resolution.
The presence of an open ``Challenge`` for a target surfaces in the GUI as a
``has_challenges`` derived badge — see ``operations/maturity.py``.
"""

from __future__ import annotations

from pathlib import Path
from typing import get_args

from latris.operations import provenance as _entries
from latris.operations._actor import author as _author
from latris.operations.commit import auto_commit
from latris.repo.project import require_project
from latris.schema import (
    Challenge,
    ChallengeState,
    ConversationTurn,
)

TERMINAL_STATES: tuple[ChallengeState, ...] = tuple(s for s in get_args(ChallengeState) if s != "open")

_MIN_PREFIX = 4


def _resolve_challenge(query: str, entries: list[Challenge]) -> Challenge:
    exact = [c for c in entries if c.id == query]
    if len(exact) == 1:
        return exact[0]
    if "_" in query or len(query) >= _MIN_PREFIX:
        prefix = [c for c in entries if c.id.startswith(query)]
        if len(prefix) == 1:
            return prefix[0]
        if len(prefix) > 1:
            raise ValueError(f"challenge prefix {query!r} is ambiguous (matches: {', '.join(c.id for c in prefix)})")
    raise ValueError(f"no challenge matches {query!r}")


def list_challenges(root: Path | None = None) -> list[Challenge]:
    paths = require_project(root)
    return list(_entries.load_entries(paths, Challenge).entries)


def get_challenge(query: str, root: Path | None = None) -> Challenge:
    paths = require_project(root)
    log = _entries.load_entries(paths, Challenge)
    return _resolve_challenge(query, log.entries)


def open_challenge(
    target: str | None,
    argument: str,
    *,
    attribute: str | None = None,
    root: Path | None = None,
) -> tuple[Challenge, str]:
    return _entries.add_entry("challenge", argument, target=target, attribute=attribute, root=root)


def resolve_challenge(
    query: str,
    state: ChallengeState,
    *,
    rationale: str | None = None,
    root: Path | None = None,
) -> tuple[Challenge, str]:
    """Close a challenge by what happened to the thing challenged. The app's route gives a rationale
    when the person wrote one; ``latris challenge close`` always does."""
    if state == "open":
        raise ValueError(f"cannot resolve to 'open' — pass one of: {', '.join(TERMINAL_STATES)}")
    if state not in get_args(ChallengeState):
        raise ValueError(f"unknown state {state!r}. Valid terminal states: {', '.join(TERMINAL_STATES)}")
    return _entries.close_entry(  # type: ignore[return-value]
        query, outcome=state, rationale=rationale, kind="challenge", rationale_required=False, root=root
    )


def add_turn(
    query: str,
    message: str,
    *,
    root: Path | None = None,
) -> tuple[Challenge, str]:
    paths = require_project(root)
    log = _entries.load_entries(paths, Challenge)
    challenge = _resolve_challenge(query, log.entries)
    if challenge.state != "open":
        raise ValueError(
            f"challenge {challenge.id} is closed ({challenge.state!r}) — "
            "cannot add conversation turns to a resolved challenge"
        )

    turn = ConversationTurn(speaker=_author(paths.root), message=message)
    challenge.conversation.append(turn)
    _entries.save_entries(paths, Challenge, log)

    sha = auto_commit(
        paths.root,
        subject=f"Added turn to challenge {challenge.id[:20]}…",
        body=f"turn #{len(challenge.conversation)}",
        paths=[paths.challenges_yaml],
    )
    return challenge, sha
