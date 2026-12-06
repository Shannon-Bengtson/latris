"""``latris view …``: a model type's view, its model-specific attributes and its factors' roles. Built from
the operations' specs (``operations/specs/view.py``), as the routes are; this module holds how a person
reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console

from latris.cli._spec import command

app = typer.Typer(help="View projection and model-specific attributes.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "*": "build.structure",
    "view_role": "formalise.definitions",
}
console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _projected(v: Any, sha: str | None) -> None:
    console.print(f"Projected {v.kind} view: {len(v.entity_ids)} entities, {len(v.edge_ids)} edges")


def _auto(created: Any, sha: str | None) -> None:
    console.print(f"Auto-projected: {len(created)} new mappings created")


def _set(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {r.model_type} {r.attribute} = {r.value} on [cyan]{r.target_id}[/cyan]"
                  + _sha(sha))


def _attributes(store: dict[str, Any]) -> None:
    entries = store.get("entries", [])
    if not entries:
        console.print("[dim](none set)[/dim]")
    for e in entries:
        why = f" — {e['rationale']}" if e.get("rationale") else ""
        console.print(f"[cyan]{e['target_id']}[/cyan] {e.get('value')}{why}", highlight=False)


def _role(r: Any, sha: str | None) -> None:
    console.print(f"[green]set[/green] {r.model_type} role = {r.role} on [cyan]{r.target_id}[/cyan]" + _sha(sha))


command(app, "view.project", human=_projected)
command(app, "view.auto-project", human=_auto)
command(app, "view.set", human=_set)
command(app, "view.attributes", human=_attributes)
command(app, "view.role", human=_role)
