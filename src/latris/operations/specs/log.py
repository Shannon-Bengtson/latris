"""The project's history, semantically (``latris log``, ``GET /api/history/log``). ``latris status`` and
``latris diff`` (``specs/status.py``, ``specs/diff.py``) say what changed."""

from __future__ import annotations

from pydantic import BaseModel, Field

from latris.operations.spec import OpContext, Opt, operation


class LogInput(BaseModel):
    limit: int = Opt(20, "--limit", "-n", help="Number of commits to show (most recent first).", ge=1)


class LogEntry(BaseModel):
    sha: str
    subject: str
    date: str = Field(description="When it was made (ISO 8601).")
    author: str


@operation("log", cli="log", route=("GET", "/api/history/log"), step="versions", output=list[LogEntry],
           examples=[{}, {"limit": 2}])
def log(inp: LogInput, ctx: OpContext) -> list[LogEntry]:
    """Show the project's semantic commit history (most recent first)."""
    from latris.diff.semantic import read_log
    from latris.repo.project import require_project

    return [LogEntry(**c) for c in read_log(require_project(ctx.root).root, limit=inp.limit)]
