"""Seeing a step: its table, a chart of it, the grid or the shapes it made (``latris data view|chart|grid|shapes``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel

from latris.operations.charts import ChartKind, StepChart
from latris.operations.grid_view import CELLS, MOST_CELLS, GridView
from latris.operations.shapes_view import DRAWN, MOST_DRAWN, ShapesView
from latris.operations.spec import Arg, OpContext, Opt, operation
from latris.operations.step_view import LISTED, MOST, SAMPLE_ROWS, StepView

if TYPE_CHECKING:
    pass

from latris.operations.specs.data import (
    EXAMPLE_CHART_COLUMN,
    EXAMPLE_GRID_RECIPE,
    EXAMPLE_GRID_STEP,
    EXAMPLE_KEYED_STEP,
    EXAMPLE_RECIPE,
    EXAMPLE_SHAPES_RECIPE,
    EXAMPLE_SHAPES_STEP,
    EXAMPLE_STEP,
    STEP,
)
from latris.operations.specs.data.recipes import RECIPES

# ── Seeing a step (docs/engineering/DATA.md → "Seeing each step") ──────────────────────────────────────



class ViewInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")
    sample: int = Opt(SAMPLE_ROWS, "--sample", ge=0, le=MOST,
                      help="How many rows of each table to show. A sample: no count or statistic is worked "
                      "out from it.")
    listed: int = Opt(LISTED, "--listed", ge=0, le=MOST,
                      help="How many of the largest changes, and of the added and removed rows, to list.")
    html: str | None = Opt(None, "--html", help="Also write the view to this file as one self-contained "
                           "page (command line only).")


@operation("data.view", cli="data view", route=("GET", f"{RECIPES}/{{recipe}}/steps/{{step}}/view"), step=STEP,
           output=StepView, examples=[{"recipe": EXAMPLE_RECIPE, "step": EXAMPLE_STEP},
                                      {"recipe": EXAMPLE_RECIPE, "step": EXAMPLE_KEYED_STEP}])
def view(inp: ViewInput, ctx: OpContext) -> StepView:
    """Show what a step did in its newest successful run: its output, and what it changed.

    The output: its columns and types, how many rows, each column's statistics, and a sample of rows. When
    the step reads one table and has a key that identifies a row in both, the change: rows added and
    removed, cells changed per column, each column's statistics before and after, and the largest changes
    with their keys. Without a key, input and output are side by side and it is not called a change. Counts,
    statistics and the lists of changes are over the whole table; only the rows shown are a sample, and are
    labelled so. A key that names more than one row of the output is refused, naming the duplicates.
    When a newer run of the step failed, the view is of the run before it and says so. Reads the run's
    record and the stored tables; runs no step."""
    from pathlib import Path

    from latris.operations import step_view

    if inp.html is not None and ctx.surface == "server":
        raise ValueError("html is for the command line; the view is the response")
    shown = step_view.view_step(inp.recipe, inp.step, sample=inp.sample, listed=inp.listed, root=ctx.root)
    if inp.html is not None:
        from latris.exporters.step_view import to_html

        Path(inp.html).write_text(to_html(shown), encoding="utf-8", newline="\n")
    return shown


# ── Charting a step (docs/engineering/DATA.md → "Seeing each step") ─────────────────────────────────────



class ChartInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")
    columns: list[str] = Arg([], help="The columns to chart: one for a histogram or a bar; a time (or another "
                             "ordered column) and one or more numbers for a line; two numbers for a scatter. "
                             "None with --own.")
    kind: ChartKind | None = Opt(None, "--kind", help="histogram | bar | line | scatter (default: the one "
                                 "suggested for the columns' types).")
    input: bool = Opt(False, "--input", help="Draw the step's input beside its output, on the same bins, "
                      "categories or axes (a step that reads one table).")
    own: bool = Opt(False, "--own", help="Give the step's own chart instead, as its chart function drew it of "
                    "the step as it stands: the figure stored, or why the drawing failed.")


@operation("data.chart", cli="data chart", route=("GET", f"{RECIPES}/{{recipe}}/steps/{{step}}/chart"), step=STEP,
           output=StepChart, examples=[{"recipe": EXAMPLE_RECIPE, "step": EXAMPLE_KEYED_STEP,
                                        "columns": [EXAMPLE_CHART_COLUMN], "input": True}])
def chart(inp: ChartInput, ctx: OpContext) -> StepChart:
    """Chart columns of what a step made in its newest successful run, as a Plotly figure with its numbers.

    One number gives a histogram, one category a bar, a time and numbers a line, two numbers a scatter;
    --kind asks for another where it fits. Histogram and bar counts are over every row (exact); a line of
    more than 2,000 points a series is thinned, keeping each stretch's lowest and highest points; a scatter
    of more than 5,000 rows is a reproducible sample. The figure says which. With --input, the step's input
    is drawn beside its output in grey, on the same bins, categories or axes. The figure is Plotly's JSON,
    with no colours of its own: an app shows it. Reads the run's record and the stored tables; runs no step.

    With --own, the step's own chart: the figure its chart function (the step's chart, a function under
    data/steps/) drew of the step as it stands, when the recipe ran, as Plotly's JSON; or why that drawing
    failed. That is the figure the last run drew or reused: after the chart or the data goes back to what it
    was, the earlier figure again. Reads the records and the stored figure; runs no function."""
    from latris.operations import charts

    if inp.own:
        if inp.columns or inp.kind is not None or inp.input:
            raise ValueError("--own gives the step's own chart, as drawn: name no columns, --kind or --input with it")
        return charts.own_step_chart(inp.recipe, inp.step, root=ctx.root)
    if not inp.columns:
        raise ValueError("name the columns to chart (or --own, for the step's own chart)")
    return charts.chart_step(inp.recipe, inp.step, inp.columns, kind=inp.kind, with_input=inp.input,
                             root=ctx.root)


# ── Seeing a step that made a grid (docs/engineering/DATA.md → "Seeing each step") ─────────────────────



class GridInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")
    variable: str | None = Opt(None, "--variable", help="The variable the slice and the series show (default: "
                               "the one with the largest change, else the first by name).")
    at: list[str] = Opt([], "--at", help="A place along a dimension, as name=value (repeatable): the slice is "
                        "taken there and the series at that cell, at the coordinate value nearest the one "
                        "given (time=2001-01-02, lat=-30). Default: where the largest change is, else the "
                        "first time and the middle cell.")
    cells: int = Opt(CELLS, "--cells", ge=1, le=MOST_CELLS,
                     help="The most values the slice has along a side; a larger grid is coarsened to fit, and "
                     "says so. No count or statistic is worked out from the slice.")
    listed: int = Opt(LISTED, "--listed", ge=0, le=MOST, help="How many of the largest changes to list.")


@operation("data.grid", cli="data grid", route=("GET", f"{RECIPES}/{{recipe}}/steps/{{step}}/grid"), step=STEP,
           output=GridView, examples=[{"recipe": EXAMPLE_GRID_RECIPE, "step": EXAMPLE_GRID_STEP}])
def grid(inp: GridInput, ctx: OpContext) -> GridView:
    """Show the grid a step made in its newest successful run: its statistics, a slice, a series, and what changed.

    The output: its dimensions, coordinates and variables, with each variable's statistics over every cell
    (the mean and spread weighted by cell area on a latitude-longitude grid). A slice of one variable across
    latitude and longitude at one time, coarsened to fit and labelled so, and the series at one cell. When
    the step reads one grid with the output's dimensions and coordinates, the change: whether the two are
    identical, equivalent (every value within the tolerance) or different, how many cells changed, and the
    largest changes with where they are; the slice and the series open there unless --at says where.
    Statistics, counts and the largest changes are over the whole grid; only the slice and the series are
    cut down. A step whose grid was lazy and never computed has nothing to show: mark it keep. Reads the
    run's record and the stored grids; runs no step. Needs latris[grid]."""
    from latris.operations import grid_view

    return grid_view.view_grid(inp.recipe, inp.step, variable=inp.variable, at=grid_view.parse_at(inp.at),
                               cells=inp.cells, listed=inp.listed, root=ctx.root)


# ── Seeing a step that made shapes (docs/engineering/DATA.md → "Seeing each step") ─────────────────────



class ShapesInput(BaseModel):
    recipe: str = Arg(help="Recipe name or ID.")
    step: str = Arg(help="Step name or ID.")
    sample: int = Opt(SAMPLE_ROWS, "--sample", ge=0, le=MOST,
                      help="How many rows of the attributes to show. A sample: no count or statistic is worked "
                      "out from it.")
    listed: int = Opt(LISTED, "--listed", ge=0, le=MOST,
                      help="How many of the changes (geometries changed, largest attribute changes, features "
                      "added and removed) to list.")
    drawn: int = Opt(DRAWN, "--drawn", ge=0, le=MOST_DRAWN,
                     help="How many features' geometries to give for drawing: the first of the layer, simplified "
                     "to fit a screen and labelled so. Nothing is counted or measured from them.")


@operation("data.shapes", cli="data shapes", route=("GET", f"{RECIPES}/{{recipe}}/steps/{{step}}/shapes"), step=STEP,
           output=ShapesView, examples=[{"recipe": EXAMPLE_SHAPES_RECIPE, "step": EXAMPLE_SHAPES_STEP}])
def shapes(inp: ShapesInput, ctx: OpContext) -> ShapesView:
    """Show the shapes a step made in its newest successful run: the layer, its attributes, a drawing, and what changed.

    The layer: how many features, counted by their geometry's type, the coordinate system and the extent, in
    the layer's own coordinates. The attributes, as `data view` shows a table: each column's statistics and
    a sample of rows. A drawing: the geometries of the first features, simplified to fit a screen and
    labelled so (in --json). When the step reads one set of shapes and a key says which feature is which
    (the step's key, or a column named id that both have), the change: features added and removed, features
    whose geometry changed, and what changed in their attributes. Without one, what it read and its output
    are side by side and it is not called a change. Counts, statistics and the change are over every
    feature; only the rows shown and the drawing are a sample. Nothing is reprojected: a step that changed
    the coordinate system is said to have. Reads the run's record and the stored shapes; runs no step. Needs
    latris[geo]."""
    from latris.operations import shapes_view

    return shapes_view.view_shapes(inp.recipe, inp.step, sample=inp.sample, listed=inp.listed, drawn=inp.drawn,
                                   root=ctx.root)
