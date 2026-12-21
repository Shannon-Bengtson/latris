"""``latris evidence …``: built from the operations' specs (``operations/specs/evidence.py``), as the routes
are; this module holds how a person reads them."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._entry_verbs import add_shared_verbs
from latris.cli._spec import command

app = typer.Typer(
    help="Evidence: attach a citation to a claim (`add`), record whether the source supports it (`check`), "
    "detach it (`remove`).",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "references"
console = Console()


def _sha(sha: str | None) -> str:
    return f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""


def _on(link: Any) -> str:
    return f"{escape((link.target_id or 'model')[:15])}…/{escape(link.attribute or '')}"


def _added(link: Any, sha: str | None) -> None:
    source = link.bibkey or f"data from {link.dataset_id}"
    console.print(f"[green]attached[/green] {escape(source)} → {_on(link)}{_sha(sha)}")


def _checked(link: Any, sha: str | None) -> None:
    console.print(f"[green]checked[/green] {escape(link.bibkey or '')} on {_on(link)}: {link.support_verdict}"
                  f"{_sha(sha)}")


def _removed(link: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] {escape(link.bibkey or link.dataset_id or link.id)} from {_on(link)}"
                  f"{_sha(sha)}")


command(app, "evidence.add", human=_added)
command(app, "evidence.check", human=_checked)
command(app, "evidence.remove", human=_removed)
add_shared_verbs(app, "evidence", console)
