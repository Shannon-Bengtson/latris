"""``latris data …``: register a dataset and look at what's registered; recipes and their runs.

``data add`` puts a file's bytes in the project's data store (a CSV, TSV or Parquet table; a NetCDF file or a Zarr
folder, a grid) and commits its registration; data is
prepared by a recipe's steps, never edited in place. ``list``, ``show`` and ``remove`` are built from the
operations' specs (``operations/specs/data/``), as the routes are; ``add`` takes a file on this machine,
which the app uploads instead.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._entry_verbs import print_block
from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit, json_mode
from latris.cli._spec import command

app = typer.Typer(help="Datasets: register a table (CSV, TSV, Parquet), a grid (NetCDF, Zarr) or shapes (GeoPackage, "
                  "GeoJSON, GeoParquet, a zipped shapefile), list, show or remove one.", no_args_is_help=True)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
PLACE = "data"
console = Console()


@app.command("add")
@handle_cli_errors
def add(
    file: Path = typer.Argument(..., help="A CSV, TSV or Parquet file (a table); a NetCDF file or a Zarr folder (a "
                                "grid; needs latris[grid]); or a GeoPackage, GeoJSON or GeoParquet file or a shapefile "
                                "in a .zip (shapes; needs latris[geo]). Its bytes go to the project's data store, "
                                "outside git."),
    name: str = typer.Option(None, "--name", help="Name to refer to it by; default: the file name. A name already "
                                                 "registered gets a new version."),
    description: str = typer.Option("", "--description"),
    location: str = typer.Option(None, "--location", help="Where the file came from (a URL, an archive); default: "
                                                         "its path in the project, or its name."),
    reference: str = typer.Option(None, "--reference", help="The reference it is cited by (its key or ID)."),
) -> None:
    """Register a dataset. Name columns like the factors they measure and analyses find them by name.

    A table that is already a Parquet file (.parquet) is kept as that file, with the column types it has: a
    step that asks for it lazily reads only the columns and row groups it uses. It must be one file holding
    one table: a nested column (a list, a struct) and a folder of parts are refused.

    A NetCDF file or a Zarr folder is registered as a grid: its variables, dimensions, units, calendar and
    coordinate system are read from the file where it follows the CF conventions, and what it doesn't say
    is listed. A folder is stored as a tree: each file an object, and a manifest naming them.

    A GeoPackage, GeoJSON or GeoParquet file, or a shapefile with its parts in one .zip, is registered as
    shapes: its features, their geometry types, its coordinate system, its extent and its attribute columns
    are read from the file, and what it doesn't say (a coordinate system) is listed. Nothing is reprojected."""
    from latris.operations import datasets as data_ops

    ds, sha = data_ops.add_dataset(file, name=name, description=description, location=location,
                                   reference=reference)
    if json_mode():
        emit(ds, human=lambda: None, commit_sha=sha)
        return
    if sha is None:
        console.print(f"[dim]unchanged[/dim]: dataset {escape(ds.name)} already has these bytes "
                      f"({ds.fingerprint[:19]}…)")
        return
    verb = "new version of" if ds.history else "added"
    console.print(f"[green]{verb}[/green] dataset {escape(ds.name)}: {escape(_holds(ds))} · "
                  f"{ds.fingerprint[:19]}… · commit [cyan]{sha[:10]}[/cyan]")
    said = ds.grid or ds.shapes  # what a grid's or shapes' file holds; a table has neither
    for line in said.not_found if said is not None else []:
        console.print(f"  [yellow]not found[/yellow]: {escape(line)}")


def _features(layer: Any) -> str:
    """Shapes in a few words: how many features, counted by their geometry's type."""
    types = ", ".join(f"{count} {name}" for name, count in layer.geometry_types.items())
    return f"shapes: {layer.features} feature{'' if layer.features == 1 else 's'}" + (f" ({types})" if types else "")


def _holds(d: Any) -> str:
    """What a dataset holds, in a few words: a table's rows and columns, a grid's variables and dimensions, or
    the features of shapes and their attributes."""
    if d.shapes is not None:
        attributes = len(d.shapes.columns)
        return f"{_features(d.shapes)}, {attributes} attribute{'' if attributes == 1 else 's'}"
    if d.grid is None:
        return f"{d.rows} rows, {len(d.columns)} columns"
    dims = ", ".join(f"{name} {size}" for name, size in d.grid.dimensions.items()) or "no dimensions"
    return f"a grid of {', '.join(v.name for v in d.grid.variables)} over {dims}"


def _list(items: list[Any]) -> None:
    if not items:
        console.print("[dim](no datasets — `latris data add <file>`)[/dim]")
        return
    t = Table(show_header=True, header_style="bold")
    for col in ("Name", "Kind", "Rows", "Columns", "Fingerprint", "From"):
        t.add_column(col)
    for d in items:
        t.add_row(escape(d.name), d.kind, str(d.rows or "—"), str(len(d.columns)) if d.kind == "table" else "—",
                  d.fingerprint[:19] + "…", escape(d.location))
    console.print(t)


def _show(d: Any) -> None:
    console.print(f"[bold]{escape(d.name)}[/bold] — {escape(_holds(d))} · from {escape(d.location)}")
    console.print(f"[dim]{d.fingerprint} · {d.size} bytes · retrieved {d.retrieved_at:%Y-%m-%d %H:%M} UTC"
                  + (f" · {len(d.history)} earlier version(s)" if d.history else "") + "[/dim]")
    if d.description:
        console.print(escape(d.description))
    if d.grid is not None:
        _grid_info(d.grid)
        print_block(console, d.id)
        return
    if d.shapes is not None:
        _layer(d.shapes)
        console.print(f"[dim]the shapes' own fingerprint: {d.shapes.fingerprint}"
                      + (f" · layer {escape(d.shapes.layer)}" if d.shapes.layer else "") + "[/dim]")
        for line in d.shapes.not_found:
            console.print(f"  [yellow]not found[/yellow]: {escape(line)}")
    t = Table(show_header=True, header_style="bold")
    t.add_column("Attribute" if d.shapes is not None else "Column")
    t.add_column("Type")
    for name, kind in ([(c.name, c.type) for c in d.shapes.columns] if d.shapes is not None
                       else [(c.name, str(c.dtype)) for c in d.columns]):
        t.add_row(escape(name), escape(kind))
    console.print(t)
    print_block(console, d.id)


def _layer(layer: Any) -> None:
    """What a set of shapes holds besides its attributes: its coordinate system and its extent, in its own
    coordinates."""
    code = layer.coordinate_system if layer.coordinate_system and len(layer.coordinate_system) < 40 else None
    said = [f"coordinate system: {layer.coordinate_system_name or 'none named'}" + (f" ({code})" if code else "")]
    if layer.extent:
        said.append("extent (west, south, east, north): " + ", ".join(f"{x:g}" for x in layer.extent)
                    + (", across the antimeridian" if layer.crosses_antimeridian else ""))
    if layer.missing or layer.empty:
        said.append(f"{layer.missing} with no geometry, {layer.empty} with an empty one")
    console.print(escape(" · ".join(said)))


def _grid_info(g: Any) -> None:
    """A registered grid: what its file says, and what it doesn't."""
    said = [f"coordinate system: {g.coordinate_system or 'not known'}"]
    if g.extent:
        said.append("extent (west, south, east, north): " + ", ".join(f"{x:g}" for x in g.extent))
    if g.calendar:
        said.append(f"calendar: {g.calendar}")
    if g.conventions:
        said.append(f"conventions: {g.conventions}")
    console.print(escape(" · ".join(said)))
    console.print(f"[dim]the grid's own fingerprint: {g.fingerprint}[/dim]")
    t = Table(show_header=True, header_style="bold")
    for col in ("Name", "", "Dimensions", "Type", "Units", "Standard name", "From", "To"):
        t.add_column(col, overflow="fold")
    for v in g.variables:
        t.add_row(escape(v.name), "variable", escape(", ".join(v.dimensions)), v.type, escape(v.units or "—"),
                  escape(v.standard_name or "—"), "", "")
    for c in g.coordinates:
        t.add_row(escape(c.name), c.axis or "coordinate", escape(", ".join(c.dimensions)), c.type,
                  escape(c.units or "—"), escape(c.standard_name or "—"),
                  escape(_short(c.minimum)), escape(_short(c.maximum)))
    console.print(t)
    for line in g.not_found:
        console.print(f"  [yellow]not found[/yellow]: {escape(line)}")


def _removed(d: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] dataset {escape(d.name)}"
                  + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


command(app, "data.list", human=_list)
command(app, "data.show", human=_show)
command(app, "data.remove", human=_removed)


# ---------- the store ----------

store_app = typer.Typer(help="The data store: content-addressed objects beside the project, outside git.",
                        no_args_is_help=True)
app.add_typer(store_app, name="store")


def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024  # type: ignore[assignment]
    return f"{n} bytes"  # pragma: no cover


def _store_status(s: Any) -> None:
    console.print(f"[bold]{escape(s.location)}[/bold]: {s.objects} object{'' if s.objects == 1 else 's'}, "
                  f"{_size(s.total_bytes)}")
    if s.limit_bytes is not None:
        over = " [yellow](over: what is left was never pushed, or is in use)[/yellow]" \
            if s.total_bytes > s.limit_bytes else ""
        console.print(f"kept under {_size(s.limit_bytes)} on this machine (LATRIS_STORE_LIMIT){over}")
    if not s.needed:
        console.print("[dim]the current commit refers to no stored objects[/dim]")
        return
    console.print(f"the current commit refers to {len(s.needed)} object{'' if len(s.needed) == 1 else 's'}; "
                  + (f"[yellow]{len(s.missing)} missing here[/yellow] (`latris data pull`)" if s.missing
                     else "all are here"))
    missing = set(s.missing)
    for fp in s.needed:
        console.print(f"  {escape(fp)}  " + ("[yellow]missing[/yellow]" if fp in missing else "here"))


def _store_verify(v: Any) -> None:
    if v.ok:
        console.print(f"[green]ok[/green] — {v.checked} object{'' if v.checked == 1 else 's'} match "
                      "their fingerprints")
        return
    console.print(f"[red]{len(v.problems)} of {v.checked} objects failed[/red]")
    for p in v.problems:
        console.print(f"  {escape(p.fingerprint)} ({p.kind}): {escape(p.message)}")


command(store_app, "data.store.status", human=_store_status)
command(store_app, "data.store.verify", human=_store_verify)


# ---------- the store's remote ----------

remote_app = typer.Typer(help="The data store's remote: where objects are pushed to and pulled from.",
                         no_args_is_help=True)
app.add_typer(remote_app, name="remote")


def _remote_show(r: Any) -> None:
    if r.location is None:
        console.print("[dim](no remote — `latris data remote set <url-or-path>`)[/dim]")
        return
    console.print(f"[bold]{escape(r.location)}[/bold] ({r.kind})")


def _remote_set(r: Any, sha: str | None) -> None:
    console.print(f"[green]remote[/green] {escape(r.location)} ({r.kind})"
                  + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else " · unchanged"))


def _transferred(verb: str, there: str, source: str) -> Any:
    def show(t: Any) -> None:
        n = len(t.copied)
        console.print(f"[green]{verb}[/green] {n} object{'' if n == 1 else 's'} · {t.already_there} already "
                      f"{there} · the commit refers to {t.needed} · remote {escape(t.remote)}")
        for fp in t.missing:
            console.print(f"  [yellow]missing[/yellow] {escape(fp)}: not {source} either")
        for r in t.refused:
            console.print(f"  [red]refused[/red] {escape(r.fingerprint)}: {escape(r.message)}")

    return show


command(remote_app, "data.remote.show", human=_remote_show)
command(remote_app, "data.remote.set", human=_remote_set)
command(app, "data.push", human=_transferred("pushed", "on the remote", "here"))
command(app, "data.pull", human=_transferred("pulled", "here", "on the remote"))
# ---------- recipes ----------

recipe_app = typer.Typer(help="Recipes: steps wired into a graph, run with `latris data run`.",
                         no_args_is_help=True)
app.add_typer(recipe_app, name="recipe")


def _recipes(items: list[Any]) -> None:
    if not items:
        console.print("[dim](no recipes)[/dim]")
        return
    t = Table(show_header=True, header_style="bold")
    for col in ("Recipe", "Steps", "Outputs"):
        t.add_column(col)
    for r in items:
        t.add_row(escape(r.name), str(r.steps), escape(", ".join(r.outputs)) or "—")
    console.print(t)


def _recipe(r: Any) -> None:
    console.print(f"[bold]{escape(r.name)}[/bold] — {len(r.steps)} step{'' if len(r.steps) == 1 else 's'}"
                  + ("" if r.in_order else " [red](the steps form a cycle: listed as written)[/red]"))
    for d in r.datasets:
        console.print(f"  dataset {escape(d.name)}: {escape(d.dataset or 'not registered')} [dim]{d.dataset_id}[/dim]")
    for i, s in enumerate(r.steps, 1):
        console.print(f"{i}. [bold]{escape(s.name)}[/bold]{' (output)' if s.output else ''} — {escape(s.run)}")
        for read in s.reads:
            console.print(f"     {escape(read.argument)} ← {read.kind} {escape(read.source)}")
        for name, value in s.params.items():
            console.print(f"     {escape(name)} = {escape(repr(value))}")
        if s.key:
            console.print(f"     key: {escape(', '.join(s.key))}")
        for c in s.checks:
            settings = ", ".join(f"{name}={value!r}" for name, value in c.params.items())
            console.print(f"     check: {escape(c.check)}" + (f" ({escape(settings)})" if settings else ""))
    console.print(f"[dim]outputs: {escape(', '.join(r.outputs)) or 'none'} · {r.id}[/dim]")


def _recipe_check(c: Any) -> None:
    if c.ok:
        console.print(f"[green]ok[/green] — {escape(c.recipe)}: {c.checked} step{'' if c.checked == 1 else 's'} "
                      "fit their functions")
        return
    console.print(f"[red]{escape(c.recipe)} can't run[/red] — {len(c.problems)} "
                  f"problem{'' if len(c.problems) == 1 else 's'}")
    for p in c.problems:
        console.print(f"  ({p.kind}) {escape(p.message)}")


def _seen(s: Any) -> str:
    said = [s.mode] if s.mode else []
    if getattr(s, "outside", False):
        said.append("outside the project")
    return f"{s.kind} {s.what}" + (f" ({', '.join(said)})" if said else "")


def _made(s: Any) -> str:
    """What a step's run made, in a few words, with its fingerprint when it has one."""
    if s.shapes is not None:
        return f"{_features(s.shapes)}, {len(s.shapes.columns)} attributes · {s.output[:19]}…"
    if s.grid is None:
        return f"{s.rows} rows, {len(s.columns)} columns · {s.output[:19]}…"
    dims = ", ".join(f"{name} {size}" for name, size in s.grid.dimensions.items()) or "no dimensions"
    what = f"a grid of {', '.join(v.name for v in s.grid.variables)} over {dims}"
    if s.lazy:
        return f"{what} · lazy: not computed, so no fingerprint or statistics (mark the step keep to force it)"
    return f"{what} · {s.output[:19]}…"


def _ran(r: Any, sha: str | None) -> None:
    for s in r.steps:
        held = f" · {len(s.checks)} check{'' if len(s.checks) == 1 else 's'} held" if s.checks else ""
        if s.step in r.reused:
            console.print(f"[cyan]reused[/cyan] {escape(s.step)}: {escape(_made(s))} · unchanged since run "
                          f"[dim]{s.id}[/dim]")
            continue
        if s.succeeded:
            console.print(f"[green]ran[/green] {escape(s.step)}: {escape(_made(s))} · {s.duration_seconds}s{held}")
        else:
            console.print(f"[red]failed[/red] {escape(s.step)}: {escape(s.error or '')}")
            for c in s.checks:
                for problem in c.problems:
                    console.print(f"     [red]{escape(c.check)}[/red]: {escape(problem)}")
        if s.observed is not None and s.observed.seen:
            console.print("     [yellow]observed[/yellow] beyond what it was handed: "
                          + escape("; ".join(_seen(x) for x in s.observed.seen))
                          + (f"; and {s.observed.more} more" if s.observed.more else ""))
            console.print(f"     [dim]{escape(s.observed.note)}[/dim]")
    for name in r.charts_reused:
        console.print(f"[cyan]reused[/cyan] {escape(name)}'s own chart: its output and its chart's code are unchanged")
    for d in r.charts:
        if d.succeeded:
            console.print(f"[green]drew[/green] {escape(d.step)}'s own chart ({escape(d.chart)}): "
                          f"`latris data chart {escape(r.recipe)} {escape(d.step)} --own` gives it")
        else:
            console.print(f"[yellow]chart failed[/yellow] {escape(d.step)} ({escape(d.chart)}): "
                          f"{escape(d.error or '')}; the step's output stands")
    if r.fetched:
        console.print(f"[cyan]fetched[/cyan] {len(r.fetched)} object{'' if len(r.fetched) == 1 else 's'} from the "
                      "remote")
    if r.succeeded:
        console.print(f"[green]done[/green] {escape(r.recipe)}: {escape(', '.join(r.outputs))} stored"
                      + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))
    else:
        console.print(f"[red]stopped[/red] {escape(r.recipe)}: the steps before it keep their records, and the "
                      "steps after it didn't run"
                      + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


command(recipe_app, "data.recipe.list", human=_recipes)
command(recipe_app, "data.recipe.show", human=_recipe)
command(recipe_app, "data.recipe.check", human=_recipe_check)
command(app, "data.run", human=_ran)


# ---------- building a recipe ----------

template_app = typer.Typer(help="Step templates: starter steps Latris ships, copied into a project when used.",
                           no_args_is_help=True)
app.add_typer(template_app, name="template")
step_app = typer.Typer(help="A recipe's steps: add, change, rename, remove or show one; try one as a draft first.",
                        no_args_is_help=True)
app.add_typer(step_app, name="step")


def _templates(items: list[Any]) -> None:
    t = Table(show_header=True, header_style="bold")
    for col in ("Template", "Version", "What it does"):
        t.add_column(col, overflow="fold")
    for x in items:
        t.add_row(escape(x.name), str(x.version), escape(x.summary))
    console.print(t)


def _template(x: Any) -> None:
    console.print(f"[bold]{escape(x.name)}[/bold], version {x.version} — runs {escape(x.function)}")
    console.print(f"  data inputs: {escape(', '.join(x.inputs) or 'none')}")
    for s in x.settings:
        kind = f"{s.type}: {', '.join(str(c) for c in s.choices)}" if s.choices else s.type
        console.print(f"  setting {escape(s.name)} ({escape(kind)}), "
                      + ("[yellow]required[/yellow]" if s.required else "optional" if s.default is None
                         else f"default {escape(str(s.default))}")
                      + f": {escape(s.help)}", soft_wrap=True)
    console.print()
    console.print(escape(x.doc), soft_wrap=True)  # the docstring's own line breaks, not the terminal's


def _changed_recipe(r: Any, sha: str | None) -> None:
    _recipe(r)
    if sha:
        console.print(f"commit [cyan]{sha[:10]}[/cyan]")


def _step_line(s: Any) -> str:
    reads = ", ".join(f"{r.argument}←{r.source}" for r in s.reads) or "nothing"
    params = ", ".join(f"{k}={v}" for k, v in s.params.items())
    return (f"[bold]{escape(s.name)}[/bold] runs {escape(s.run)} · reads {escape(reads)}"
            + (f" · settings {escape(params)}" if params else "") + (" · output" if s.output else ""))


def _changed_step(s: Any, sha: str | None) -> None:
    console.print(_step_line(s) + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


def _removed_step(s: Any, sha: str | None) -> None:
    console.print(f"[green]removed[/green] step {escape(s.name)}"
                  + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


def _step_detail(d: Any) -> None:
    console.print(f"{_step_line(d.step)} — in {escape(d.recipe)}")
    console.print(f"  code: {escape(d.code.file)}, {escape(d.code.sentence)}")
    console.print(f"  written: {escape(d.origin)}, " + ("checked by a person" if d.checked else "unchecked"))
    if d.rationale:
        console.print(f"  why: {escape(d.rationale)}")
    if d.code.edit:
        console.print(d.code.edit.rstrip("\n"), markup=False, highlight=False)
    if d.code.status != "missing":
        lines = len(d.code.text.splitlines())
        console.print(f"  the code: {lines} line{'' if lines == 1 else 's'} in {escape(d.code.file)} "
                      "(--json gives its text)")


command(template_app, "data.template.list", human=_templates)
command(template_app, "data.template.show", human=_template)
command(recipe_app, "data.recipe.new", human=_changed_recipe)
command(recipe_app, "data.recipe.add-dataset", human=_changed_recipe)
command(recipe_app, "data.recipe.output", human=_changed_recipe)
command(step_app, "data.step.add", human=_changed_step)
command(step_app, "data.step.set", human=_changed_step)
command(step_app, "data.step.rename", human=_changed_step)
command(step_app, "data.step.remove", human=_removed_step)
command(step_app, "data.step.show", human=_step_detail)


# ---------- seeing a step ----------


def _short(value: Any) -> str:
    """A statistic to four significant figures, as the report writes one (``--json`` has it in full)."""
    from latris.exporters.md import fmt
    from latris.exporters.step_view import number

    return fmt(value) if isinstance(value, float) else number(value)


def _stats_table(columns: list[Any]) -> Table:
    t = Table(show_header=True, header_style="bold")
    for col in ("Column", "Type", "Missing", "Distinct", "Min", "Max", "Mean", "Spread"):
        t.add_column(col, overflow="fold")  # a narrow terminal wraps a number; it never cuts one short
    for c in columns:
        t.add_row(escape(c.name), escape(c.type), str(c.missing), str(c.distinct),
                  *(escape(_short(v)) for v in (c.minimum, c.maximum, c.mean, c.std)))
    return t


def _table_shown(title: str, table: Any) -> None:
    from latris.exporters.step_view import number

    console.print(f"[bold]{escape(title)}[/bold] — {table.rows} rows, {len(table.columns)} columns "
                  f"[green](every row)[/green] [dim]{table.fingerprint[:19]}…[/dim]")
    console.print(_stats_table(table.columns))
    sample = table.sample
    if not sample.rows:
        return
    label = "every row" if sample.complete else "a sample"
    console.print(f"  rows [yellow]({label})[/yellow]: {escape(sample.how)}")
    t = Table(show_header=True, header_style="bold")
    names = [c.name for c in table.columns]
    for name in names:
        t.add_column(escape(name), overflow="fold")
    for row in sample.rows:
        t.add_row(*(escape(number(row.get(name))) for name in names))
    console.print(t)


def _cell_changes(title: str, cells: list[Any], key: list[str]) -> None:
    from latris.exporters.step_view import number

    if not cells:
        return
    console.print(f"[bold]{title}[/bold] [green](every row)[/green]")
    t = Table(show_header=True, header_style="bold")
    for col in (*key, "Column", "Before", "After", "Difference"):
        t.add_column(escape(col), overflow="fold")
    for c in cells:
        t.add_row(*(escape(number(c.key.get(k))) for k in key), escape(c.column),
                  *(escape(number(v)) for v in (c.before, c.after, c.difference)))
    console.print(t)


def _table_change(change: Any, title: str) -> None:
    """A table's change, every count over every row: for a table's view, and for the attributes of shapes."""
    from latris.exporters.step_view import number

    console.print(f"[bold]{title}[/bold] [green](every row)[/green]: {change.rows_before} rows before, "
                  f"{change.rows_after} after · {change.rows_added} added · {change.rows_removed} removed · "
                  f"{change.cells_changed} of {change.cells_compared} cells changed"
                  + (" · the rows are in a different order" if change.row_order_changed else ""))
    _cell_changes("Largest changes", change.largest, change.key)
    _cell_changes("Other changes (no size: to or from a missing value, text, dates)", change.other_changes,
                  change.key)
    t = Table(show_header=True, header_style="bold")
    for col in ("Column", "", "Cells changed", "Missing", "Min", "Max", "Mean"):
        t.add_column(col, overflow="fold")

    def pair(before: Any, after: Any, name: str) -> str:
        was = _short(getattr(before, name, None))
        now = _short(getattr(after, name, None))
        return escape(was if was == now else f"{was} → {now}")

    for c in change.columns:
        what = c.status if c.status != "in_both" else "key" if c.is_key else ""
        t.add_row(escape(c.name), what, number(c.cells_changed),
                  *(pair(c.before, c.after, name) for name in ("missing", "minimum", "maximum", "mean")))
    console.print("[bold]Columns, before → after[/bold] [green](every row)[/green]")
    console.print(t)
    for which, keys, count in (("added", change.added_keys, change.rows_added),
                               ("removed", change.removed_keys, change.rows_removed)):
        if keys:
            shown = "; ".join(", ".join(f"{k}={number(val)}" for k, val in key.items()) for key in keys)
            console.print(f"  rows {which} ({count}; the first {len(keys)}): {escape(shown)}")


def _own_chart(o: Any, recipe: str, step: str) -> None:
    """Where the step's own chart stands, in one line."""
    stale = "" if o.current else " (by an earlier version of the chart: run the recipe to draw it again)"
    if o.state == "made":
        where = "" if o.stored_here else " [yellow]not in the store here: latris data pull[/yellow]"
        console.print(f"  own chart {escape(o.chart)}: drawn {o.drawn_at:%Y-%m-%d %H:%M} UTC, {o.size:,} bytes"
                      f"{escape(stale)}{where} — latris data chart {escape(recipe)} {escape(step)} --own")
    elif o.state == "failed":
        console.print(f"  own chart {escape(o.chart)}: [red]failed[/red]{escape(stale)}: {escape(o.error or '')}")
    else:
        console.print(f"  own chart {escape(o.chart)}: not drawn yet — latris data run {escape(recipe)}")


def _view(v: Any) -> None:

    console.print(f"[bold]{escape(v.step)}[/bold] of {escape(v.recipe)} — run [dim]{v.run_id}[/dim], "
                  f"{v.ran_at.isoformat()}")
    console.print(escape(v.explanation))
    if v.failed_since:
        console.print(f"[red]a newer run of this step failed[/red], so this is the run before it: "
                      f"{escape(v.failed_since)}")
    for c in v.checks:
        settings = ", ".join(f"{k}={val}" for k, val in c.params.items())
        console.print(f"  check {escape(c.check)}" + (f" ({escape(settings)})" if settings else "") + ": "
                      + ("[green]passed[/green]" if c.passed
                         else f"[red]failed[/red]: {escape('; '.join(c.problems))}"))
    if v.own_chart is not None:
        _own_chart(v.own_chart, v.recipe, v.step)
    if v.change is not None:
        _table_change(v.change, "What changed")
    for i in v.inputs:
        if i.table is None:
            console.print(f"[bold]Input {escape(i.argument)}[/bold]: [yellow]{escape(i.unavailable or '')}[/yellow]")
        else:
            _table_shown(f"Input {i.argument} (from {i.kind} {i.source})", i.table)
    _table_shown("Output", v.output)


command(app, "data.view", human=_view)


def _grid_stats(title: str, variables: list[Any]) -> None:
    t = Table(show_header=True, header_style="bold")
    for col in ("Variable", "Units", "Cells", "Missing", "Min", "Max", "Mean", "Std"):
        t.add_column(col, overflow="fold")
    for v in variables:
        t.add_row(escape(f"{v.name} ({', '.join(v.dimensions)}; {v.type})"), escape(v.units or "—"),
                  *(_short(x) for x in (v.cells, v.missing, v.minimum, v.maximum, v.mean, v.std)))
    weighted = [v.name for v in variables if v.area_weighted and v.mean is not None]
    console.print(f"[bold]{escape(title)}[/bold] [green](every cell"
                  + (f"; mean and std of {escape(', '.join(weighted))} weighted by cell area" if weighted else "")
                  + ")[/green]")
    console.print(t)


def _place(where: dict[str, Any]) -> str:
    return ", ".join(f"{name}={_short(value)}" for name, value in where.items()) or "the whole grid"


def _grid(v: Any) -> None:
    console.print(f"[bold]{escape(v.step)}[/bold] of {escape(v.recipe)} — run [dim]{v.run_id}[/dim], "
                  f"{v.ran_at.isoformat()}")
    console.print(escape(v.explanation))
    if v.failed_since:
        console.print(f"[red]a newer run of this step failed[/red], so this is the run before it: "
                      f"{escape(v.failed_since)}")
    change = v.change
    if change is not None:
        console.print(f"[bold]What changed[/bold] [green](every cell)[/green]: {change.level} · "
                      f"{change.cells_changed} of {change.cells_compared} cells changed · "
                      f"{change.beyond_tolerance} by more than the tolerance (relative "
                      f"{change.relative_tolerance:g}, absolute {change.absolute_tolerance:g})"
                      + (f" · {change.other_changes} with no size (to or from a missing value, text, dates)"
                         if change.other_changes else ""))
        console.print(escape(change.explanation))
        if change.largest:
            t = Table(show_header=True, header_style="bold")
            for col in ("Variable", "Where", "Before", "After", "Difference"):
                t.add_column(col, overflow="fold")
            for c in change.largest:
                t.add_row(escape(c.variable), escape(_place(c.where)),
                          *(_short(x) for x in (c.before, c.after, c.difference)))
            console.print("[bold]Largest changes[/bold] [green](every cell)[/green]")
            console.print(t)
    for i in v.inputs:
        if i.grid is None:
            console.print(f"[bold]Input {escape(i.argument)}[/bold]: [yellow]{escape(i.unavailable or '')}[/yellow]")
        else:
            _grid_stats(f"Input {i.argument} (from {i.kind} {i.source}) · {i.grid.fingerprint[:19]}…", i.grid.variables)
    _grid_stats(f"Output · {v.output.fingerprint[:19]}…", v.output.variables)
    if v.slice is not None:
        s = v.slice
        console.print(f"[bold]Slice of {escape(s.variable)}[/bold] at {escape(_place(s.at))} "
                      f"[yellow]({escape(s.how)})[/yellow]")
        t = Table(show_header=True, header_style="bold")
        t.add_column(escape(f"{s.rows or ''} \\ {s.columns}"))
        for label in s.column_values:
            t.add_column(_short(label), justify="right")
        for label, row in zip(s.row_values or [""], s.values, strict=False):
            t.add_row(_short(label), *(_short(x) for x in row))
        console.print(t)
    if v.series is not None:
        s = v.series
        console.print(f"[bold]Series of {escape(s.variable)}[/bold] along {escape(s.along)} at "
                      f"{escape(_place(s.cell))} [yellow]({escape(s.how)})[/yellow]")
        console.print("  " + escape(", ".join(f"{_short(p)}: {_short(x)}"
                                              for p, x in zip(s.points, s.values, strict=True))))


command(app, "data.grid", human=_grid)


def _shapes_shown(title: str, shown: Any) -> None:
    console.print(f"[bold]{escape(title)}[/bold] — {escape(_features(shown.layer))} [green](every feature)[/green] "
                  f"[dim]{shown.fingerprint[:19]}…[/dim]")
    _layer(shown.layer)
    _table_shown("  Attributes", shown.attributes)
    drawing = shown.drawing
    label = "simplified" if drawing.simplified else "a sample" if not drawing.complete else "as stored"
    console.print(f"  drawing [yellow]({label})[/yellow]: {escape(drawing.how)}. The geometries are in --json.")


def _shapes(v: Any) -> None:
    from latris.exporters.step_view import number

    console.print(f"[bold]{escape(v.step)}[/bold] of {escape(v.recipe)} — run [dim]{v.run_id}[/dim], "
                  f"{v.ran_at.isoformat()}")
    console.print(escape(v.explanation))
    if v.failed_since:
        console.print(f"[red]a newer run of this step failed[/red], so this is the run before it: "
                      f"{escape(v.failed_since)}")
    change = v.change
    if change is not None:
        console.print(f"[bold]What changed[/bold] [green](every feature)[/green]: {change.features_before} "
                      f"features before, {change.features_after} after · {change.features_added} added · "
                      f"{change.features_removed} removed · {change.features_changed} changed "
                      f"({change.geometries_changed} in geometry, {change.attributes_changed} in attributes)")
        if change.geometry_changes:
            t = Table(show_header=True, header_style="bold")
            for col in (*change.key, "Geometry before", "Geometry after"):
                t.add_column(escape(col), overflow="fold")
            for g in change.geometry_changes:
                t.add_row(*(escape(number(g.key.get(k))) for k in change.key),
                          escape(f"{g.type_before or 'none'}, {g.points_before} points"),
                          escape(f"{g.type_after or 'none'}, {g.points_after} points"))
            console.print(f"[bold]Geometry changed[/bold] [green](every feature)[/green]: the first "
                          f"{len(change.geometry_changes)} of {change.geometries_changed}")
            console.print(t)
        _table_change(change.attributes, "Attributes: what changed")
    for i in v.inputs:
        if i.shapes is None:
            console.print(f"[bold]Input {escape(i.argument)}[/bold]: [yellow]{escape(i.unavailable or '')}[/yellow]")
        else:
            _shapes_shown(f"Input {i.argument} (from {i.kind} {i.source})", i.shapes)
    _shapes_shown("Output", v.output)


command(app, "data.shapes", human=_shapes)


def _map(m: Any) -> None:
    p = m.preview
    console.print(f"[bold]Map preview[/bold] of {escape(m.step)} of {escape(m.recipe)} ({p.layer})"
                  + (f" — run [dim]{m.run_id}[/dim], {m.ran_at.isoformat()}" if m.run_id else ""))
    if m.failed_since:
        console.print(f"[red]a newer run of this step failed[/red], so this is the run before it: "
                      f"{escape(m.failed_since)}")
    _map_layer(p)


def _map_layer(p: Any) -> None:
    if p.unavailable:
        console.print(f"[yellow]{escape(p.unavailable)}[/yellow]")
        return
    console.print(f"  {escape(p.name)}" + (f" ({escape(p.units)})" if p.units else "")
                  + f" [yellow]({escape(p.how)})[/yellow]")
    if p.bounds is not None:
        b = p.bounds
        console.print(f"  bounds: {b.south:g} to {b.north:g} latitude, {b.west:g} to {b.east:g} longitude")
    if p.range is not None and p.scale is not None:
        console.print(f"  values from {_short(p.range[0])} to {_short(p.range[1])}; suggested scale: {p.scale.kind}"
                      + (f" around {p.scale.centre:g}" if p.scale.centre is not None else ""))
    if p.grid is not None:
        g = p.grid
        console.print(f"  {g.shown[0]} × {g.shown[1]} values of {g.stored[0]} × {g.stored[1]} cells"
                      + (f" at {escape(_place(g.at))}" if g.at else ""))
        if g.time is not None:
            console.print(f"  {g.time.dimension}: {_short(g.time.shown)} shown, of {g.time.count} "
                          f"({_short(g.time.first)} to {_short(g.time.last)})")
    if p.shapes is not None:
        s = p.shapes
        console.print(f"  {s.shown} of {s.of} features in {escape(s.coordinate_system)}, {s.points} points")
    console.print("  The values and the geometry are in --json; the colours are the app's.")


command(app, "data.map", human=_map)


def _map_series(m: Any) -> None:
    s = m.series
    console.print(f"[bold]Series of {escape(s.variable)}[/bold] along {escape(s.along)} at the cell at "
                  f"{s.cell_latitude:g} latitude, {s.cell_longitude:g} longitude — step {escape(m.step)} of "
                  f"{escape(m.recipe)} [yellow]({escape(s.how)})[/yellow]")
    console.print("  " + escape(", ".join(f"{_short(p)}: {_short(x)}"
                                          for p, x in zip(s.points, s.values, strict=True))))


command(app, "data.map-series", human=_map_series)


def _map_dataset(m: Any) -> None:
    console.print(f"[bold]Map preview[/bold] of dataset {escape(m.dataset)} ({m.preview.layer}) — "
                  f"[dim]{m.fingerprint}[/dim]")
    _map_layer(m.preview)


command(app, "data.map-dataset", human=_map_dataset)


def _map_dataset_series(m: Any) -> None:
    s = m.series
    console.print(f"[bold]Series of {escape(s.variable)}[/bold] along {escape(s.along)} at the cell at "
                  f"{s.cell_latitude:g} latitude, {s.cell_longitude:g} longitude — dataset {escape(m.dataset)} "
                  f"[yellow]({escape(s.how)})[/yellow]")
    console.print("  " + escape(", ".join(f"{_short(p)}: {_short(x)}"
                                          for p, x in zip(s.points, s.values, strict=True))))


command(app, "data.map-dataset-series", human=_map_dataset_series)


def _chart(c: Any) -> None:
    from latris.exporters.step_view import number
    from latris.operations.charts import other_label

    chart = c.chart
    if c.own is not None:
        console.print(f"[bold]own chart[/bold] {escape(c.own.chart)} — step {escape(c.step)} of {escape(c.recipe)}, "
                      f"run [dim]{c.run_id}[/dim]")
        console.print(f"[green]{escape(chart.note)}[/green]")
        console.print(f"[dim]a Plotly figure of {c.own.size:,} bytes: --json gives it, for an app to draw "
                      f"(its record: {c.own.chart_run_id})[/dim]")
        return
    console.print(f"[bold]{chart.kind}[/bold] of {escape(', '.join(chart.columns))} — step {escape(c.step)} of "
                  f"{escape(c.recipe)}, run [dim]{c.run_id}[/dim]"
                  + (f" · input {escape(c.input)} beside it" if c.input else ""))
    if c.suggested and c.suggested != chart.kind:
        console.print(f"[dim]suggested for these columns: {c.suggested}[/dim]")
    exact = chart.how == "exact"
    console.print(("[green]" if exact else "[yellow]") + escape(chart.note) + ("[/green]" if exact else "[/yellow]"))
    sides = [s.table for s in chart.series]
    if chart.kind in ("histogram", "bar"):
        t = Table(show_header=True, header_style="bold")
        t.add_column("Bin" if chart.kind == "histogram" else "Category", overflow="fold")
        for side in sides:
            t.add_column(f"Rows ({side})" if len(sides) > 1 else "Rows", justify="right")
        if chart.kind == "histogram":
            edges = chart.edges or []
            labels = [f"{number(a)} to {number(b)}" for a, b in zip(edges, edges[1:], strict=False)]
        else:
            labels = list(chart.categories or [])
        for i, label in enumerate(labels):
            t.add_row(escape(label), *(str((s.counts or [])[i]) for s in chart.series))
        if chart.kind == "bar" and chart.folded:
            t.add_row(other_label(chart.folded), *(str(s.other) for s in chart.series))
        t.add_row("[dim]missing[/dim]", *(str(s.missing) for s in chart.series))
        console.print(t)
    else:
        for s in chart.series:
            what = s.column if chart.kind == "line" else f"{chart.columns[1]} against {chart.columns[0]}"
            console.print(f"  {escape(str(what))}" + (f" ({s.table})" if len(sides) > 1 else "")
                          + f": {s.shown:,} of {s.of:,} points drawn · {s.left_out:,} rows left out")
    console.print("[dim]The figure is Plotly's JSON, in --json.[/dim]")


command(app, "data.chart", human=_chart)


# ---------- draft steps ----------


def _draft_made(d: Any) -> str:
    """What a draft's run made, in a few words: each kind of data says it its own way."""
    if d.shapes is not None:
        return f"{_features(d.shapes)}, {len(d.shapes.columns)} attributes"
    if d.grid is not None:
        dims = ", ".join(f"{name} {size}" for name, size in d.grid.dimensions.items()) or "no dimensions"
        return (f"a grid of {', '.join(v.name for v in d.grid.variables)} over {dims}"
                + ("" if d.grid.computed else " (lazy: not computed)"))
    return f"{d.rows} rows"


def _draft_line(d: Any) -> str:
    what = f"a new version of {escape(d.step.name)}" if d.replaces else f"new step {escape(d.step.name)}"
    state = ("[yellow]not tried[/yellow]" if not d.tried else f"[green]ran[/green]: {escape(_draft_made(d))}"
             if d.succeeded else f"[red]failed[/red]: {escape(d.error or '')}")
    return f"draft [bold]{d.id}[/bold] — {what} in {escape(d.recipe)} · {state} · {escape(d.origin)}"


def _draft_checks(d: Any) -> None:
    for c in d.checks:
        mark = "[green]held[/green]" if c.passed else "[red]failed[/red]"
        console.print(f"  check {escape(c.check)}: {mark}" + "".join(f"\n     {escape(p)}" for p in c.problems))
    if d.observed:
        console.print("  [yellow]observed[/yellow] beyond what it was handed: "
                      + escape("; ".join(_seen(x) for x in d.observed)))


def _tried(t: Any, sha: str | None) -> None:
    d = t.draft
    console.print(_draft_line(d))
    console.print(f"  {_step_line(d.step)}")
    if t.reused or t.ran:
        console.print("  [dim]what it reads: "
                      + escape("; ".join([*(f"{s} reused" for s in t.reused), *(f"{s} run for it" for s in t.ran)]))
                      + "[/dim]")
    _draft_checks(d)
    if t.view is not None:
        console.print()
        _view(t.view)
    elif d.grid is not None:  # a grid and shapes have a view of their own, of a step that is in its recipe
        _grid_stats("Output", d.grid.variables)
    elif d.shapes is not None:
        _layer(d.shapes)
        console.print(_stats_table(d.shapes.columns))
    console.print()
    console.print("Nothing is recorded or committed. Keep it: "
                  f"[bold]latris data step keep {d.id}[/bold] · or discard it: latris data step discard {d.id}")


def _proposed(p: Any, sha: str | None) -> None:
    d = p.draft
    console.print(_draft_line(d))
    console.print(f"  {_step_line(d.step)}")
    console.print(f"  code: {escape(p.code.file)}, {escape(p.code.sentence)}")
    if p.rationale:
        console.print(f"  why: {escape(p.rationale)}")
    console.print(f"  [dim]written by {escape(p.model)}, call {p.interaction_id} (ai/interactions.jsonl)[/dim]")
    console.print()
    how = (f"latris data step combine {escape(d.recipe)} {escape(' '.join(d.combines))} --run {escape(d.step.run)} …"
           if d.combines else f"latris data step try {d.id}")
    console.print(f"Nothing has run it. Read its code, then try it: [bold]{how}[/bold] · or discard it: "
                  f"latris data step discard {d.id}")


def _kept(s: Any, sha: str | None) -> None:
    console.print(f"[green]kept[/green] {_step_line(s)}" + (f" · commit [cyan]{sha[:10]}[/cyan]" if sha else ""))


def _discarded(d: Any, sha: str | None) -> None:
    console.print(f"[green]discarded[/green] draft {d.id} ({escape(d.step.name)} in {escape(d.recipe)})")


def _drafts(items: list[Any]) -> None:
    if not items:
        console.print("[dim](no draft steps)[/dim]")
        return
    for d in items:
        console.print(_draft_line(d))


command(step_app, "data.step.try", human=_tried)
command(step_app, "data.step.propose", human=_proposed)
command(step_app, "data.step.keep", human=_kept)
command(step_app, "data.step.discard", human=_discarded)
command(step_app, "data.step.drafts", human=_drafts)


def _combined(t: Any, sha: str | None) -> None:
    d = t.draft
    console.print(f"draft [bold]{d.id}[/bold] — one step in place of {escape(', '.join(d.combines))} in "
                  f"{escape(d.recipe)} · {escape(d.origin)}")
    console.print(f"  {_step_line(d.step)}")
    if not d.succeeded:
        console.print(f"  [red]failed[/red]: {escape(d.error or '')}")
    elif d.identical:
        console.print(f"  [green]identical[/green]: its output's fingerprint is {escape(d.combines[-1])}'s "
                      f"({d.output})")
    else:
        console.print(f"  [red]not identical[/red] to {escape(d.combines[-1])}'s output: "
                      f"{escape(d.difference or '')}")
    _draft_checks(d)
    console.print()
    if d.succeeded and d.identical:
        console.print("Nothing is recorded or committed. Keep it, replacing those steps: "
                      f"[bold]latris data step keep {d.id}[/bold] · or discard it: latris data step discard {d.id}")
    else:
        console.print("It can't be kept as it is: change it and combine again · or discard it: "
                      f"latris data step discard {d.id}")


command(step_app, "data.step.combine", human=_combined)

# ---------- bindings (`data bind`, `data binding …`): in their own module ----------
from latris.cli import _data_bindings  # noqa: E402

_data_bindings.register(app)

# ---------- the trace from a factor to its data (`data trace`): in its own module ----------
from latris.cli import _data_trace  # noqa: E402

_data_trace.register(app)
