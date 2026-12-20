"""``latris build``: a whole model from one spec, as one commit.

Built from the operation's spec (``operations/specs/build.py``), as the route is, plus ``--spec``: the file
(or - for stdin) the spec is read from, read here because a route has no file to read. This module holds that,
and how a person reads the result.
"""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._errors import handle_cli_errors
from latris.cli._spec import build_with_file
from latris.operations.build import BuildPreview
from latris.operations.spec import OPERATIONS, load_group

console = Console()

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "composite"  # what it carries out: the spec's CARRIES (operations/specs/build.py)


def _built(result: Any) -> None:
    if isinstance(result, BuildPreview):
        console.print(_describe_preview(result))
        return
    from latris.cli.checkpoint_cmd import checkpoint_text

    checkpoint = getattr(result, "checkpoint", None)
    reused = result.reused_factors or result.reused_links or result.reused_sources
    console.print(
        f"[green]built[/green] {result.factors} factors, {len(result.links)} links, "
        + (f"(reused {result.reused_factors} factors, {result.reused_links} links, {result.reused_sources} "
           "sources already here), " if reused else "")
        + f"{result.sources} sources, {result.citations} citations, {result.assumptions} assumptions, "
        f"{result.questions} questions"
        + (f", {result.parameters} parameters" if result.parameters else "")
        + (f", {len(result.analyses)} analyses run" if result.analyses else "")
        + (f", {result.thresholds} decision threshold(s)" if result.thresholds else "")
        + (f", {len(result.tests)} tests recorded" if result.tests else "")
        + (f", {len(result.carried)} result(s) carried as the sender's" if result.carried else "")
        + f" · commit [cyan]{result.commit_sha[:10]}[/cyan]"
        + (f"\n{escape(result.tests_summary)}" if result.tests_summary else "")
        + "".join(f"\n{escape(n)}" for n in result.info)
        + "".join(f"\n[yellow]note:[/yellow] {escape(n)}" for n in result.notes)
        + (f"\n\n{checkpoint_text(checkpoint)}" if checkpoint else "")
    )


def _describe_preview(p: BuildPreview) -> str:
    if not p.ok:
        return "[red]can't build:[/red]\n" + "\n".join(f"- {escape(x)}" for x in p.problems)
    r = p.result
    assert r is not None
    head = (f"[green]would build[/green] {r.factors} factors, {len(r.links)} links, {r.sources} sources, "
            f"{r.citations} citations; reuse {r.reused_factors} factors, {r.reused_links} links, "
            f"{r.reused_sources} sources")
    runs = f"\nwould run: {', '.join(p.analyses)}" if p.analyses else ""
    changes = "".join(f"\n  {escape(c.summary)}" for c in p.changes) or "\nnothing in the model would change"
    return head + runs + changes


def _build_command() -> Any:
    """``latris build``: the operation's command, plus ``--spec`` (a YAML or JSON file, or - for stdin)."""
    load_group("build")
    op = OPERATIONS["build"]
    return handle_cli_errors(build_with_file(
        op, human=_built, module=__name__, field="text",
        file=typer.Option(None, "--spec", help="YAML or JSON file describing the model; '-' reads stdin.")))


build = _build_command()
