"""``latris import``: a model from a file in another tool's format, as one commit.

Built from the operation's spec (``operations/specs/import.py``), as the route is, plus FILE: the file (or -
for stdin) the model is read from, read here because a route has no file to read. This module holds that,
and how a person reads the result.
"""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._errors import handle_cli_errors
from latris.cli._spec import build_with_file
from latris.operations.spec import OPERATIONS, load_group

console = Console()

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "composite"  # what it carries out: the spec's CARRIES (operations/specs/import.py)


def _imported(result: Any) -> None:
    from latris.cli.build_cmd import _built

    console.print(f"[bold]{escape(result.source)}[/bold] ({result.format})")
    _built(result.built or result.preview)
    for item in result.left_out:
        console.print(f"[yellow]not taken:[/yellow] {escape(item)}")


def _import_command() -> Any:
    load_group("import")
    return handle_cli_errors(build_with_file(
        OPERATIONS["import"], human=_imported, module=__name__, field="text", name_field="name",
        file=typer.Argument(None, metavar="FILE", help="The file to read; '-' reads stdin.")))


import_ = _import_command()
