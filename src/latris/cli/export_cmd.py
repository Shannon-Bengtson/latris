from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape

from latris.cli._errors import handle_cli_errors
from latris.cli._output import json_mode
from latris.cli._spec import command
from latris.exporters import dot as dot_exporter
from latris.exporters import markdown as md_exporter
from latris.operations import sync as sync_ops
from latris.repo.project import require_project

app = typer.Typer(help="Export the project to Markdown, Graphviz DOT, a build spec or another tool's format.",
                  no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = {
    "export_md": "communicate.report",
    "export_dot": "communicate.diagram",
    "spec": "communicate.sharing",
}
err = Console(stderr=True)
console = Console()


def _emit(text: str) -> None:
    """Write exporter output to stdout without rich markup processing.

    Rich interprets ``[...]`` as style tags, which mangles DOT attrs and any
    Markdown containing brackets. Go straight to stdout instead.
    """
    sys.stdout.write(text)
    if not text.endswith("\n"):
        sys.stdout.write("\n")


@app.command("md")
@handle_cli_errors
def export_md(
    output: str = typer.Option(
        None,
        "--output",
        "-o",
        help="Write to file instead of stdout. Relative paths resolve to the project root.",
    ),
    model_type: str = typer.Option(
        None,
        "--model-type",
        "-m",
        help="Scope the report to one formalism (e.g. cld, dag, fcm). Omit for the whole project.",
    ),
    pack: str = typer.Option(
        None,
        "--pack",
        "-p",
        help=(
            "Report pack: client (board/funder, no IDs), publication (paper, no IDs), review (a reviewer), "
            "workshop (a stakeholder session), audit (everything). Omit for the full report. "
            "`latris capabilities` describes each."
        ),
    ),
    report_url: str = typer.Option(
        None,
        "--report-url",
        help="Link to the hosted copy of this report, shown in the footer. Defaults to the shared link, if any.",
    ),
    no_ai: bool = typer.Option(
        False,
        "--no-ai",
        help="Write the narrative preamble without an AI call (fast, deterministic, no credentials).",
    ),
    no_link: bool = typer.Option(
        False,
        "--no-link",
        help="Leave out the link to the full figure in the Latris app (made fresh on every export, offline).",
    ),
) -> None:
    """Render the project as a Markdown report (stdout by default).

    Under the diagram, the report links to the full Latris figure and the
    hosted report (the same link `latris link` prints), made fresh on
    every export so it's never out of date.
    """
    paths = require_project()
    if report_url is None:
        report_url = sync_ops.report_url(root=paths.root)
    if output is None:
        _emit(md_exporter.render(
            paths, pack=pack, model_type=model_type, report_url=report_url, ai=not no_ai, app_link=not no_link,
        ))
        if not report_url and not no_link and not json_mode():
            Console(stderr=True).print(f"[dim]{_LINK_HINT}[/dim]")
        return
    target = Path(output)
    if not target.is_absolute():
        target = paths.root / target
    md_exporter.write(
        paths, target, pack=pack, model_type=model_type, report_url=report_url, ai=not no_ai, app_link=not no_link,
    )
    console.print(f"[green]wrote[/green] {target.as_posix()}")
    if not report_url and not no_link and not json_mode():
        console.print(f"[dim]{_LINK_HINT}[/dim]")


# Agents relay what tools print: say where the polished version is, at the moment of output.
_LINK_HINT = (
    "For the person: under the diagram, the report links to this model in the Latris app — the full "
    "figure (loops, evidence), a report they can share, and Word once they save it. The link is made "
    "fresh on every export (no network needed); `latris link` prints it on its own."
)


@app.command("dot")
@handle_cli_errors
def export_dot(
    view: str = typer.Option(
        "system_map",
        "--view",
        "-v",
        help="system_map | cld | dag  (cld labels edges with polarity)",
    ),
    output: str = typer.Option(
        None,
        "--output",
        "-o",
        help="Write to file instead of stdout. Relative paths resolve to the project root.",
    ),
) -> None:
    """Render the model map as Graphviz DOT (pipe to `dot -Tpng` for an image)."""
    if view not in ("system_map", "cld", "dag"):
        raise typer.BadParameter("view must be one of: system_map, cld, dag")

    paths = require_project()
    if output is None:
        _emit(dot_exporter.render(paths, view=view))  # type: ignore[arg-type]
        return
    target = Path(output)
    if not target.is_absolute():
        target = paths.root / target
    dot_exporter.write(paths, target, view=view)  # type: ignore[arg-type]
    console.print(f"[green]wrote[/green] {target.as_posix()}")


def _spec(spec: Any) -> None:
    import json

    _emit(json.dumps(spec.model_dump(mode="json"), indent=1, ensure_ascii=False))


# `export md` and `export dot` print a document or write it to a file, so they stay commands of their own;
# `export spec` is built from its operation's spec (operations/specs/export.py), as its route is.
command(app, "export.spec", human=_spec)


def _model(exported: Any) -> None:
    """The file on stdout (so it can be redirected), what it leaves out on stderr."""
    _emit(exported.text)
    for item in exported.left_out:
        err.print(f"[yellow]not in the file:[/yellow] {escape(item)}", soft_wrap=True)


def _formats(formats: Any) -> None:
    for f in formats:
        does = " and ".join(w for w, on in (("import", f.reads), ("export", f.writes)) if on)
        console.print(f"[cyan]{f.id}[/cyan]  {escape(f.title)} · {f.model_type or 'the model map'} · {does}\n"
                      f"  {escape(f.carries)}")


# `export model` and `export formats`: a model in another tool's format (operations/specs/export.py).
command(app, "export.model", human=_model)
command(app, "export.formats", human=_formats)


def _sections(structure: Any) -> None:
    for major in structure.major_sections:
        console.print(f"[bold]{escape(major.name)}[/bold]" + ("" if major.heading else "  [dim](no heading)[/dim]"))
        for s in major.sections:
            cannot = "" if s.applies else "  [yellow](not for this model type)[/yellow]"
            console.print(f"  [cyan]{s.id}[/cyan]  {escape(s.label)} · {', '.join(s.packs) or 'no pack'}{cannot}\n"
                          f"    {escape(s.description)}", soft_wrap=True)
    console.print()
    for pack in structure.packs:
        console.print(f"[cyan]{pack.name}[/cyan]  for {escape(pack.audience)}", soft_wrap=True)


# `export sections`: the report's one structure, as an app lists it (operations/specs/export.py).
command(app, "export.sections", human=_sections)
