"""What changed, semantically (``latris diff``, ``GET /api/history/diff``): in the working tree, in one
commit, or between two."""

from __future__ import annotations

from pydantic import BaseModel

from latris.diff.semantic import SemanticEvent
from latris.operations.spec import Arg, OpContext, operation


class DiffInput(BaseModel):
    revrange: str | None = Arg(None, help="Blank = working tree vs HEAD. Single SHA = just that commit. 'A..B' = "
                                          "range from A to B.")


class Changes(BaseModel):
    of: str  # what was compared: "working tree vs HEAD", "commit <sha>", "<a>..<b>"
    events: list[SemanticEvent]


def changes(revrange: str | None, ctx: OpContext) -> Changes:
    """The semantic changes ``revrange`` names (``latris diff``'s argument); none: the working tree's."""
    from latris.diff.semantic import diff_commits, diff_working_tree
    from latris.repo.project import require_project

    root = require_project(ctx.root).root
    if revrange is None:
        return Changes(of="working tree vs HEAD", events=diff_working_tree(root))
    if ".." in revrange:
        base, head = revrange.split("..", 1)
        return Changes(of=f"{base}..{head}", events=diff_commits(root, base, head))
    return Changes(of=f"commit {revrange}", events=diff_commits(root, f"{revrange}^", revrange))


@operation("diff", cli="diff", route=("GET", "/api/history/diff"), step="versions", output=Changes,
           examples=[{}, {"revrange": "HEAD"}, {"revrange": "HEAD~3..HEAD"}])
def diff(inp: DiffInput, ctx: OpContext) -> Changes:
    """Show semantic changes, optionally for a commit or range."""
    return changes(inp.revrange, ctx)
