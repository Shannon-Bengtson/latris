"""What isn't committed yet, semantically (``latris status``, ``GET /api/history/status``)."""

from __future__ import annotations

from latris.operations.spec import NoInput, OpContext, operation
from latris.operations.specs.diff import Changes, changes


@operation("status", cli="status", route=("GET", "/api/history/status"), step="versions", output=Changes,
           examples=[{}])
def status(inp: NoInput, ctx: OpContext) -> Changes:
    """Summarise uncommitted changes against HEAD, semantically."""
    return changes(None, ctx)
