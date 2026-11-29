from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console

from latris.cli._errors import _fail, handle_cli_errors
from latris.cli._output import emit
from latris.operations.init import ProjectAlreadyExistsError, init_project

console = Console()


@handle_cli_errors
def init(
    name: str = typer.Argument(..., help="Project directory to create (relative or absolute)."),
    question: str = typer.Option(
        "",
        "--question",
        "-q",
        help="Modelling question this project is organised around. Not needed with --from.",
    ),
    from_library: str = typer.Option(
        "",
        "--from",
        help="Start from a model in the library, analyses run (ids: `latris replicate list`).",
    ),
    project_name: str = typer.Option(
        "",
        "--name",
        help="Display name for the project. Defaults to the directory basename.",
    ),
) -> None:
    """Scaffold a new latris project and initialise git."""
    root = Path(name).resolve() if Path(name).is_absolute() else (Path.cwd() / name).resolve()
    display_name = project_name or root.name
    if from_library:
        if question:
            raise typer.BadParameter(
                "a library model brings its own question; leave --question out", param_hint="--from"
            )
        _init_from_library(from_library, root, display_name)
        return
    if not question:
        raise typer.BadParameter("give the modelling question, or --from to start from a library model",
                                 param_hint="--question")

    try:
        paths = init_project(
            root,
            statement=question,
            name=display_name,
        )
    except ProjectAlreadyExistsError as exc:
        raise _fail("error", exc, 1) from None

    emit(
        {"root": paths.root.as_posix(), "name": display_name, "question": question},
        human=lambda: console.print(f"[green]initialised[/green] project at [bold]{paths.root.as_posix()}[/bold]"),
    )


def _init_from_library(model_id: str, root: Path, name: str) -> None:
    from latris.operations import library

    try:
        loaded = library.new_project(model_id, root, name=name)
    except ProjectAlreadyExistsError as exc:
        raise _fail("error", exc, 1) from None

    def human() -> None:
        ok = sum(o.passed for o in loaded.outcomes)
        console.print(f"[green]initialised[/green] project at [bold]{loaded.root}[/bold] from {loaded.title}",
                      highlight=False)
        console.print(
            f"{ok} of {len(loaded.outcomes)} results reproduce the original. "
            f"Next: cd {root} && latris results list, or latris export md for the report.",
            markup=False, highlight=False,
        )

    emit(loaded, human=human)


# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "project"
