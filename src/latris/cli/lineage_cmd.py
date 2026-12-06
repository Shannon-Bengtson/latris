"""``latris version …``: the version tree. Built from the operations' specs (``operations/specs/version.py``),
as the routes are; this module holds how a person reads them, and the per-version sync commands (publish, get
the latest, add, reconcile), which push to and fetch from the remote and stay hand-written."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._errors import handle_cli_errors
from latris.cli._spec import command
from latris.operations import lineage as ops
from latris.operations import sync as sync_ops
from latris.operations.maturity import RUNG_WORDS

console = Console()

app = typer.Typer(help="Version tree: milestones, alternatives, switch.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "versions"


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _milestone(m: dict[str, Any], sha: str | None) -> None:
    console.print(f"[green]milestone[/green] [cyan]{m['id']}[/cyan] '{escape(m['name'])}' "
                  f"({RUNG_WORDS[m['maturity']]}){_sha(sha)}")


def _made(word: str) -> Any:
    def show(v: dict[str, Any]) -> None:
        console.print(f"[green]{word}[/green] [cyan]{v['id']}[/cyan] '{escape(v['name'])}' on branch {v['branch']}")
    return show


def _switched(v: dict[str, Any], sha: str | None) -> None:
    console.print(f"[green]switched to[/green] '{escape(v['name'])}'"
                  + (f" (unsaved changes saved{_sha(sha)})" if sha else ""))


def _current(v: dict[str, Any]) -> None:
    console.print(f"[bold]{escape(v['name'])}[/bold] ({v['relationship']}, {RUNG_WORDS[v['maturity']]}) "
                  f"[dim]{v['id']}[/dim]")


def _tree(data: dict[str, Any]) -> None:
    nodes, current_id, milestones = data["nodes"], data["current_version_id"], data["milestones"]
    if not nodes:
        console.print("[dim](no lineage data)[/dim]")
        return
    # Parents come from the edges (git topology); a root has no incoming edge.
    parent_of: dict[str, str | None] = {n["id"]: None for n in nodes}
    for e in data.get("edges", []):
        parent_of[e["target"]] = e["source"]
    by_parent: dict[str | None, list[dict[str, Any]]] = {}
    for n in nodes:
        by_parent.setdefault(parent_of.get(n["id"]), []).append(n)

    def subtree(parent_id: str | None, indent: int = 0) -> None:
        for n in by_parent.get(parent_id, []):
            marker = " [bold cyan]← current[/bold cyan]" if n["id"] == current_id else ""
            prefix = "  " * indent + ("├─ " if indent > 0 else "")
            console.print(f"{prefix}[bold]{escape(n['name'])}[/bold] ({n['relationship']}, "
                          f"{RUNG_WORDS[n['maturity']]}){marker}")
            for m in milestones.get(n["id"], []):
                console.print(f"{'  ' * (indent + 1)}  ◆ [dim]{escape(m['name'])} ({RUNG_WORDS[m['maturity']]})[/dim]")
            subtree(n["id"], indent + 1)

    subtree(None)


def _preferred(p: Any, sha: str | None) -> None:
    console.print(f"[green]preferred[/green] → [cyan]{p.version_id}[/cyan]{_sha(sha)}")


def _updated(v: dict[str, Any], sha: str | None) -> None:
    if not sha:
        console.print("[dim]no changes[/dim]")
        return
    console.print(f"[green]updated version[/green] '{escape(v['name'])}' ({RUNG_WORDS[v['maturity']]}){_sha(sha)}")


def _compared(events: list[Any]) -> None:
    if not events:
        console.print("No changes.")
        return
    for change in ("added", "changed", "removed"):
        group = [e for e in events if e.change == change]
        if group:
            console.print(f"[bold]{change.capitalize()} ({len(group)})[/bold]")
            for e in group:
                console.print(f"  · {e.summary}", markup=False, highlight=False)


_STATE_WORDS = {
    "local_only": "[dim]local only[/dim]",
    "in_sync": "[green]in sync[/green]",
    "unpublished": "[yellow]unpublished changes[/yellow]",
    "updates": "[cyan]updates available[/cyan]",
    "diverged": "[red]diverged — reconcile[/red]",
}


def _sync_states(info: Any) -> None:
    if not info.shared:
        console.print("[dim](project not shared — all versions are local)[/dim]")
    for v in info.versions:
        console.print(f"  [bold]{escape(v.name)}[/bold] — {_STATE_WORDS.get(v.state, v.state)}")
    for g in info.ghosts:
        console.print(f"  [dim]{escape(str(g['name']))} — published by a collaborator (not in your workspace)[/dim]")


def _preview(events: list[dict[str, Any]]) -> None:
    if not events:
        console.print("[dim](no differences)[/dim]")
    for e in events:
        console.print(f"  {e.get('summary') or e.get('kind', '')}", markup=False, highlight=False)


command(app, "version.tree", human=_tree)
command(app, "version.current", human=_current)
command(app, "version.milestone", human=_milestone)
command(app, "version.alternative", human=_made("created alternative"))
command(app, "version.restore", human=_made("restored"))
command(app, "version.switch", human=_switched)
command(app, "version.preferred", human=_preferred)
command(app, "version.update", human=_updated)
command(app, "version.compare", human=_compared)
command(app, "version.sync-status", human=_sync_states)
command(app, "version.reconcile-preview", human=_preview)


# -- Per-version sync: publish / get latest / add / reconcile -----------------
# Hand-written: each pushes to or fetches from the project's remote (a network sync that can take a while,
# and that the app runs with the signed-in account's credentials: server/routes/lineage.py).


@app.command("publish")
@handle_cli_errors
def publish(
    version_query: str = typer.Argument(..., help="Version ID, name, or 'main'."),
) -> None:
    """Publish a version so collaborators can see it."""
    result = sync_ops.publish_version(version_query)
    console.print(
        f"[green]published[/green] '{result['branch']}' · commit [cyan]{result['head'][:10]}[/cyan]"
    )


@app.command("get-latest")
@handle_cli_errors
def get_latest(
    version_query: str = typer.Argument(..., help="Version ID, name, or 'main'."),
) -> None:
    """Bring a published version up to date with the shared copy."""
    result = sync_ops.get_latest(version_query)
    if result.get("status") == "conflict":
        console.print("[yellow]conflict[/yellow] — coordinate with collaborators, then resolve.")
    else:
        console.print(f"[green]up to date[/green] on '{result['branch']}'")


@app.command("add")
@handle_cli_errors
def add(
    branch: str = typer.Argument(..., help="Branch of the remote-only version to add."),
) -> None:
    """Add a collaborator's published version to your workspace."""
    result = sync_ops.add_to_workspace(branch)
    console.print(f"[green]added[/green] '{result['branch']}' to your workspace")


@app.command("reconcile")
@handle_cli_errors
def reconcile(
    version_query: str = typer.Argument(..., help="Version ID, name, or 'main'."),
    keep: str = typer.Option(..., "--keep", help="Which line to keep: mine | theirs."),
) -> None:
    """Resolve a diverged version: keep one line, archive the other."""
    result = ops.reconcile(version_query, keep)
    console.print(
        f"[green]reconciled[/green] '{result['branch']}' (kept {result['keep']}); "
        f"the other line is archived as [cyan]{result['archived_version_id']}[/cyan]"
    )
