"""Cross-layer signal that this process just committed a change.

Lives at the package root (alongside :mod:`latris.perf`) so
``operations/commit.py`` can fire it from ``auto_commit`` without
importing from the ``server/`` layer. :func:`mark_own_mutation` is called
after every real commit; whoever wants to hear of one registers a
listener with :func:`on_own_mutation`. The server registers the one that
announces the commit to every connected client (``server/watch.py``);
outside a server, nobody listens and the call only stamps the time.

Nothing is suppressed because of it: every client hears about every
change, and tells its own by the revision its response named
(ARCHITECTURE.md → "Communication").
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

SUPPRESS_SECONDS = 2.0
"""How long :func:`is_suppressed` says a commit was recent. Nothing in the server drops a notice on it."""

_last_own_mutation: float = 0.0

_listeners: list[Callable[[], None]] = []


def on_own_mutation(listener: Callable[[], None]) -> None:
    """Call *listener* (with no arguments, in the committing thread) after every :func:`mark_own_mutation`."""
    if listener not in _listeners:
        _listeners.append(listener)


def mark_own_mutation() -> None:
    """Say this process just committed. Called by ``auto_commit`` on a real commit, and by the sync routes."""
    global _last_own_mutation  # noqa: PLW0603
    _last_own_mutation = time.monotonic()
    for listener in list(_listeners):
        try:
            listener()
        except Exception:  # noqa: BLE001 — a notice that fails must never fail the commit it is about
            logging.getLogger("latris.server").warning("announcing a commit failed", exc_info=True)


def is_suppressed() -> bool:
    """True within :data:`SUPPRESS_SECONDS` of the last :func:`mark_own_mutation`."""
    return (time.monotonic() - _last_own_mutation) < SUPPRESS_SECONDS
