"""A view of what a step did, for grids (docs/engineering/DATA.md → "Seeing each step").

``view_grid`` reads the newest successful run of a step that made a grid, and the grid that run stored, and
says:

- **the output**: its dimensions, coordinates and variables, with each variable's statistics over every
  cell, the mean and spread weighted by cell area on a latitude–longitude grid (the run's own record);
- **a slice** of one variable across its two horizontal dimensions, every other dimension fixed at a chosen
  place (a time), coarsened to fit a screen and labelled so;
- **the series** of that variable at one cell, along time;
- **the change**, when the step reads one grid that shares the output's dimensions and coordinates: whether
  the two are identical, equivalent or different, how many cells changed, and the largest changes with where
  they are. Otherwise what it read is listed beside the output, and it isn't called a change.

**Exact and sampled are kept apart.** Statistics, counts and the list of largest changes are over every
cell. The slice and the series are what a screen can hold: ``GridView.whole_grid`` and ``GridView.sampled``
name which parts are which. A rare, local change a coarsened slice would average away is in the list of
largest changes, and with nothing chosen the slice and the series open there.

Nothing here runs a step's code or imports a step's file: a view reads records and stored grids, so a
server can give one.
"""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from latris.operations import _grid_identity as identity
from latris.schema._base import SchemaModel
from latris.schema.datasets import KIND_SAID
from latris.schema.grids import GridVariableSummary

if TYPE_CHECKING:

    from latris.repo.layout import ProjectPaths
    from latris.schema.recipes import Recipe, Step, StepRun

CELLS = 60  # the most values a slice has along each side, unless asked otherwise
MOST_CELLS = 400  # the most that can be asked for
LISTED = 10  # changes listed, unless asked otherwise
MOST = 1000  # the most that can be asked for
POINTS = 2000  # the most points a series has

Cell = bool | int | float | str | None
Comparison = Literal["change", "side_by_side", "output_only"]
Level = Literal["identical", "equivalent", "different"]


class _Shown(SchemaModel):
    """A response-only shape: strict, and its fields with a default are always sent."""


class GridShown(_Shown):
    """A grid: its fingerprint, each dimension's length, its coordinates by name and its variables, each
    with its statistics over every cell."""

    fingerprint: str
    dimensions: dict[str, int]
    coordinates: list[str]
    variables: list[GridVariableSummary]


class GridSlice(_Shown):
    """One variable across two of its dimensions, every other one fixed ``at`` a place.

    ``values`` has a row for each of ``row_values`` (along the dimension ``rows``, None for a variable of one
    dimension) and a column for each of ``column_values`` (along ``columns``). ``coarsened`` is True when
    each value is the mean of a block of cells, and ``how`` says of how many; a coarsened row or column is
    labelled with the middle of its block."""

    variable: str
    at: dict[str, Cell]
    rows: str | None
    columns: str
    row_values: list[Cell]
    column_values: list[Cell]
    values: list[list[float | None]]
    coarsened: bool
    how: str


class GridSeries(_Shown):
    """One variable at one ``cell``, ``along`` a dimension (time, where the grid has it): each place along
    it and the value there. ``thinned`` is True when only every few of them are given, and ``how`` says so."""

    variable: str
    cell: dict[str, Cell]
    along: str
    points: list[Cell]
    values: list[float | None]
    thinned: bool
    how: str


class GridCellChange(_Shown):
    """One cell that changed: the variable, where (each dimension's coordinate value), its value before
    and after, and their difference (None when one is missing)."""

    variable: str
    where: dict[str, Cell]
    before: float | None
    after: float | None
    difference: float | None


class GridChange(_Shown):
    """The output set against the one grid the step read (``against``, the argument). ``level`` is
    ``identical``, ``equivalent`` (every value within the tolerance) or ``different``; ``aligned`` says what
    was lined up first. The counts are over every cell of every variable; ``largest`` are the largest
    differences between two numbers, largest first; ``other_changes`` counts the changes that have no size:
    to or from a missing value, and any change of text or a date."""

    against: str
    level: Level
    explanation: str
    relative_tolerance: float
    absolute_tolerance: float
    aligned: list[str]
    cells_compared: int
    cells_changed: int
    beyond_tolerance: int
    other_changes: int
    largest: list[GridCellChange]


class GridInput(_Shown):
    """What the step read under one argument: where it came from, its fingerprint as the run recorded it,
    and the grid when it is one and is still there to show (``unavailable`` says why not)."""

    argument: str
    source: str
    kind: Literal["dataset", "step"]
    fingerprint: str
    unavailable: str | None = None
    grid: GridShown | None = None


class GridView(_Shown):
    """What a step that made a grid did in its newest successful run (``run_id``).

    ``comparison`` says what is shown beside the output: ``change`` (the one grid it read, cell by cell),
    ``side_by_side`` (what it read, listed, not matched) or ``output_only``; ``explanation`` says why.
    ``variable`` is the one the slice and the series show. ``whole_grid`` names the parts computed over every
    cell and ``sampled`` the parts cut down for a screen."""

    recipe: str
    step: str
    step_id: str
    run_id: str
    ran_at: datetime
    recipe_commit: str
    comparison: Comparison
    explanation: str
    failed_since: str | None = None
    variable: str
    output: GridShown
    slice: GridSlice | None = None
    series: GridSeries | None = None
    inputs: list[GridInput] = Field(default_factory=list)
    change: GridChange | None = None
    whole_grid: list[str]
    sampled: list[str]


_WHOLE = ["output.variables", "inputs[].grid.variables"]
_WHOLE_CHANGE = ["change.level", "change.cells_compared", "change.cells_changed", "change.beyond_tolerance",
                 "change.other_changes", "change.largest"]
_SAMPLED = ["slice", "series"]


# ── Choosing a place ───────────────────────────────────────────────────────────────────────────────────


def parse_at(pairs: list[str]) -> dict[str, str]:
    """``["time=2001-01-02", "lat=-30"]`` as a mapping; ``ValueError`` for one not written ``name=value``."""
    out: dict[str, str] = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep or not name.strip() or not value.strip():
            raise ValueError(f"at {pair!r} isn't written name=value: name a dimension and a value along it, "
                             "as in time=2001-01-02")
        out[name.strip()] = value.strip()
    return out


def _index(grid: Any, dim: str, text: str) -> int:
    """Where along *dim* the value *text* names is: the nearest coordinate value for a number or a date,
    the same text for text, or a position (from 0) where the dimension has no coordinate."""
    import numpy as np

    size = grid.sizes[dim]
    if dim not in grid.coords or grid[dim].ndim != 1:
        try:
            index = int(text)
        except ValueError:
            raise ValueError(f"dimension {dim} has no coordinate, so a place along it is a position from 0 to "
                             f"{size - 1}, not {text!r}") from None
        if not 0 <= index < size:
            raise ValueError(f"dimension {dim} has positions 0 to {size - 1}, not {index}")
        return index
    values = np.asarray(grid[dim].values)
    try:
        if values.dtype.kind == "M":
            gaps = np.abs((values - np.datetime64(text)).astype("timedelta64[ns]").astype("float64"))
            gaps[np.isnat(values)] = np.inf
        elif values.dtype.kind in "iuf":
            gaps = np.abs(values.astype("float64") - float(text))
            gaps[np.isnan(gaps)] = np.inf
        else:
            found = [i for i, v in enumerate(values.tolist()) if str(v) == text]
            if not found:
                raise ValueError("no such value")
            return found[0]
    except ValueError:
        raise ValueError(f"{text!r} isn't a value along {dim} (it runs from {identity.cell(values[0])} to "
                         f"{identity.cell(values[-1])})") from None
    if not np.isfinite(gaps).any():
        raise ValueError(f"coordinate {dim} holds no value to be near")
    return int(np.argmin(gaps))


def _horizontal(grid: Any, dims: tuple[str, ...]) -> tuple[str | None, str | None]:
    """The two dimensions a slice lies across (rows, columns): latitude and longitude where the grid says
    which they are, otherwise the variable's last two."""
    from latris.operations._grids import axes

    found = axes(grid)
    lat, lon = found.get("latitude"), found.get("longitude")
    if lat in dims and lon in dims:
        return lat, lon
    if len(dims) >= 2:
        return dims[-2], dims[-1]
    return (None, dims[0]) if dims else (None, None)


def _along(grid: Any, dims: tuple[str, ...], across: tuple[str | None, str | None]) -> str | None:
    from latris.operations._grids import axes

    time = axes(grid).get("time")
    if time in dims and time not in across:
        return time
    return next((d for d in dims if d not in across), None)


def _numbers(values: Any) -> list[Any]:
    """Numbers as JSON holds them, row by row: a missing or infinite one is None."""
    import numpy as np

    array = np.asarray(values, dtype="float64")
    if array.ndim > 1:
        return [_numbers(row) for row in array]
    return [float(v) if math.isfinite(v) else None for v in array.tolist()]


def _block_means(values: Any, axis: int, size: int) -> Any:
    """The mean of each block of *size* along *axis*, missing values left out (a block of none is missing)."""
    import warnings

    import numpy as np

    if size == 1:
        return values
    moved = np.moveaxis(values, axis, 0)
    blocks = [moved[i:i + size] for i in range(0, moved.shape[0], size)]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # a block with no values: its mean is missing
        out = np.stack([np.nanmean(block, axis=0) for block in blocks])
    return np.moveaxis(out, 0, axis)


def _labels(grid: Any, dim: str, size: int) -> list[Any]:
    """What each block of *size* along *dim* is called: its one value, or the middle one of a block."""
    count = grid.sizes[dim]
    middles = [min(start + (min(size, count - start) - 1) // 2, count - 1) for start in range(0, count, size)]
    return [identity.label(grid, dim, i) for i in middles]


def _slice(grid: Any, name: str, fixed: dict[str, int], cells: int) -> GridSlice | None:
    import numpy as np

    variable = grid[name]
    rows, columns = _horizontal(grid, tuple(str(d) for d in variable.dims))
    if columns is None or variable.dtype.kind not in "iufb":
        return None
    held = {d: i for d, i in fixed.items() if d in variable.dims and d not in (rows, columns)}
    order = [d for d in (rows, columns) if d is not None]
    values = np.asarray(variable.isel(held).transpose(*order).values, dtype="float64")
    by = [max(1, math.ceil(grid.sizes[d] / cells)) for d in order]
    for axis, size in enumerate(by):
        values = _block_means(values, axis, size)
    coarsened = any(size > 1 for size in by)
    how = ("every cell" if not coarsened else
           f"coarsened: each value is the mean of up to {' × '.join(str(s) for s in by)} cells "
           f"({' × '.join(order)}); no count or statistic is worked out from it")
    return GridSlice(
        variable=name, at={d: identity.label(grid, d, i) for d, i in held.items()}, rows=rows, columns=columns,
        row_values=_labels(grid, rows, by[0]) if rows is not None else [],
        column_values=_labels(grid, columns, by[-1]),
        values=_numbers(values) if rows is not None else [_numbers(values)], coarsened=coarsened, how=how,
    )


def _series(grid: Any, name: str, fixed: dict[str, int]) -> GridSeries | None:
    import numpy as np

    variable = grid[name]
    dims = tuple(str(d) for d in variable.dims)
    along = _along(grid, dims, _horizontal(grid, dims))
    if along is None or variable.dtype.kind not in "iufb":
        return None
    held = {d: fixed.get(d, 0) for d in dims if d != along}
    values = np.asarray(variable.isel(held).values, dtype="float64")
    every = max(1, math.ceil(values.size / POINTS))
    places = list(range(0, values.size, every))
    how = (f"every value along {along} ({values.size})" if every == 1
           else f"thinned: every {every}th of {values.size} values along {along}")
    return GridSeries(
        variable=name, cell={d: identity.label(grid, d, i) for d, i in held.items()}, along=along,
        points=[identity.label(grid, along, i) for i in places], values=_numbers(values[places]),
        thinned=every > 1, how=how,
    )


# ── Finding the run and its grids ──────────────────────────────────────────────────────────────────────


def _shown(summary: Any, fingerprint: str) -> GridShown:
    return GridShown(fingerprint=fingerprint, dimensions=dict(summary.dimensions),
                     coordinates=list(summary.coordinates), variables=list(summary.variables))


def _newest(runs: list[StepRun], recipe: Recipe, step: Step) -> tuple[StepRun, str | None]:
    from latris.operations import step_view

    own = [r for r in runs if r.step_id == step.id]
    done = [r for r in own if r.succeeded and r.stored_as and r.output and r.output_type == "grid"]
    last = own[-1] if own else None
    if last is not None and last.succeeded:
        step_view.shown_elsewhere(recipe, step, last, "grid")
    if last is not None and last.succeeded and last.lazy:
        raise ValueError(
            f"step {step.name!r} of recipe {recipe.name!r} returned a lazy grid that was never computed, so there "
            "is nothing stored to show: it is neither an output of the recipe nor marked keep. Mark it keep "
            f"(latris data step set {recipe.name} {step.name} --keep) or make it an output, and run the recipe")
    if not done:
        raise ValueError(
            f"step {step.name!r} of recipe {recipe.name!r} has no run to show"
            + (f" (its last run failed: {last.error})" if last is not None else "")
            + f": run the recipe first (latris data run {recipe.name})")
    newest = done[-1]
    later = own[own.index(newest) + 1:]
    return newest, (later[-1].error or "it failed") if later and not later[-1].succeeded else None


def _input(
    paths: ProjectPaths, recipe: Recipe, runs: list[StepRun], argument: str, source: str | None, fingerprint: str,
    opened: Any, ran_at: datetime,
) -> tuple[GridInput, Any | None, bool]:
    """What the run read under *argument*, as it was then; the grid itself when it is one and is there; and
    whether what it read may have been a grid (False only when it is known to be another kind of data, a
    table or shapes: a step's record says so, or a dataset registered no later than the run *ran_at* is)."""
    from latris.operations import _grids
    from latris.operations import datasets as dataset_ops
    from latris.repo import store

    names = {s.name for s in recipe.steps}
    if source is None or (source not in recipe.datasets and source not in names):
        return GridInput(argument=argument, source=source or "", kind="step", fingerprint=fingerprint,
                         unavailable=f"the recipe no longer says where {argument!r} comes from"), None, True
    kind: Literal["dataset", "step"] = "dataset" if source in recipe.datasets else "step"

    def gone(why: str, may_be_grid: bool = True) -> tuple[GridInput, None, bool]:
        return (GridInput(argument=argument, source=source, kind=kind, fingerprint=fingerprint, unavailable=why),
                None, may_be_grid)

    try:
        if kind == "dataset":
            dataset = dataset_ops.get_dataset(recipe.datasets[source], root=paths.root)
            if dataset.kind != "grid":
                # Registered again since the run, it may have held a grid when the run read it.
                return gone(f"dataset {source!r} is {KIND_SAID[dataset.kind]}"
                            + (" (registered again since this run)" if dataset.retrieved_at > ran_at else ""),
                            dataset.retrieved_at > ran_at)
            if dataset.grid is None:
                return gone(f"dataset {source!r} says nothing of the grid it holds")
            if dataset.grid.fingerprint != fingerprint:
                return gone(f"dataset {source!r} has changed since this run, so the grid the step read isn't "
                            "there to compare; run the recipe again")
            grid, _ = opened.enter_context(_grids.from_store(paths.root, dataset.fingerprint, fmt=dataset.format))
            return GridInput(argument=argument, source=source, kind=kind, fingerprint=fingerprint,
                             grid=_shown(_grids.summarise(grid), fingerprint)), grid, True
        made = [r for r in runs if r.recipe_id == recipe.id and r.step == source and r.succeeded
                and fingerprint in (r.output, r.fingerprint if r.lazy else None)]
        if not made:
            return gone(f"no record of step {source!r} producing what this run read")
        record = made[-1]
        if record.lazy or record.stored_as is None:
            return gone(f"step {source!r} handed on a lazy grid that was never computed, so it isn't stored",
                        record.output_type in (None, "grid"))
        if record.output_type != "grid" or record.grid is None:
            return gone(f"step {source!r} made {KIND_SAID[record.output_type or 'table']}",
                        record.output_type == "grid")
        grid, _ = opened.enter_context(_grids.from_store(paths.root, record.stored_as))
        return GridInput(argument=argument, source=source, kind=kind, fingerprint=fingerprint,
                         grid=_shown(record.grid, fingerprint)), grid, True
    except (store.StoreError, OSError, ValueError, LookupError) as exc:
        return gone(f"{source!r} can't be read ({exc})")


def view_grid(
    recipe: str, step: str, *, variable: str | None = None, at: dict[str, str] | None = None, cells: int = CELLS,
    listed: int = LISTED, root: Path | None = None,
) -> GridView:
    """What *step* of *recipe* did in its newest successful run, for a step that made a grid (the module's
    docstring says what that is).

    *variable* is the one the slice and the series show (default: the first by name). *at* fixes dimensions
    at the coordinate value nearest the one given (``{"time": "2001-01-02", "lat": "-30"}``): the slice is
    taken there, and the series at that cell; what it leaves open is the place of the largest change when
    there is one, otherwise the first place along the dimension (the middle cell, for the series). *cells*
    is the most values the slice has along a side and *listed* how many changes to list; neither changes a
    count or a statistic. ``NotFoundError`` for a recipe or step that isn't there; ``ValueError`` when the
    step made no grid to show, or a name or a place isn't the grid's."""
    import contextlib

    from latris.operations import _grids, recipes, step_view
    from latris.repo import store
    from latris.repo.project import require_project

    if not 1 <= cells <= MOST_CELLS:
        raise ValueError(f"cells is {cells}: give a number from 1 to {MOST_CELLS}")
    if not 0 <= listed <= MOST:
        raise ValueError(f"listed is {listed}: give a number from 0 to {MOST}")
    paths = require_project(root)
    found = recipes.get_recipe(recipe, paths.root)
    wanted = step_view._step(found, step)
    runs = recipes.list_runs(root=paths.root)
    run, failed_since = _newest(runs, found, wanted)
    step_view.shown_elsewhere(found, wanted, run, "grid")
    assert run.grid is not None
    _grids.require_grid_libraries()
    with contextlib.ExitStack() as opened:
        try:
            output, _ = opened.enter_context(_grids.from_store(paths.root, run.stored_as or ""))
        except (store.StoreError, OSError, ValueError) as exc:
            raise ValueError(f"the output of step {wanted.name!r} can't be shown: {exc}. Run the recipe again "
                             f"(latris data run {found.name})") from None
        names = sorted(str(n) for n in output.data_vars)
        if variable is not None and variable not in names:
            raise ValueError(f"the grid has no variable {variable!r} (it has: {', '.join(names)})")
        chosen = at or {}
        for dim in chosen:
            if dim not in output.sizes:
                raise ValueError(f"the grid has no dimension {dim!r} (it has: {', '.join(map(str, output.sizes))})")
        fixed = {dim: _index(output, dim, text) for dim, text in chosen.items()}

        inputs: list[GridInput] = []
        grids: dict[str, Any] = {}
        unseen: list[str] = []  # can't be shown, and may have been grids
        for argument, fingerprint in run.inputs.items():
            shown, grid, may_be_grid = _input(paths, found, runs, argument, wanted.inputs.get(argument),
                                              fingerprint, opened, run.started_at)
            inputs.append(shown)
            if grid is not None:
                grids[argument] = grid
            elif may_be_grid:
                unseen.append(argument)
        comparison, explanation, change = _compare(wanted.name, inputs, grids, unseen, output, run.output or "",
                                                   listed)
        shown_variable, slice_at, series_at = _places(output, variable or None, names, change, fixed)
        return GridView(
            recipe=found.name, step=wanted.name, step_id=wanted.id, run_id=run.id, ran_at=run.started_at,
            recipe_commit=run.recipe_commit, comparison=comparison, explanation=explanation,
            failed_since=failed_since, variable=shown_variable, output=_shown(run.grid, run.output or ""),
            slice=_slice(output, shown_variable, slice_at, cells), series=_series(output, shown_variable, series_at),
            inputs=inputs, change=change,
            whole_grid=[*_WHOLE, *(_WHOLE_CHANGE if change is not None else [])], sampled=list(_SAMPLED),
        )


def _places(output: Any, variable: str | None, names: list[str], change: GridChange | None,
            fixed: dict[str, int]) -> tuple[str, dict[str, int], dict[str, int]]:
    """The variable shown, and where the slice and the series are taken: what was chosen, then the place of
    the largest change, then the first place along each dimension (the middle cell, for the series)."""
    shown = variable if variable is not None else names[0]
    opens_at: dict[str, int] = {}
    if change is not None:
        if variable is None and change.largest:
            shown = change.largest[0].variable
        first = next((c for c in change.largest if c.variable == shown), None)
        if first is not None:
            opens_at = {dim: _index(output, dim, str(value)) for dim, value in first.where.items()
                        if value is not None}
    dims = tuple(str(d) for d in output[shown].dims)
    middle = {d: output.sizes[d] // 2 for d in _horizontal(output, dims) if d is not None}
    return shown, {**{d: 0 for d in dims}, **opens_at, **fixed}, {**middle, **opens_at, **fixed}


def _compare(step: str, inputs: list[GridInput], grids: dict[str, Any], unseen: list[str], output: Any,
             fingerprint: str, listed: int) -> tuple[Comparison, str, GridChange | None]:
    """Which comparison the view makes, why in words, and the change when it is one. *unseen* names the
    arguments that can't be shown and may have been grids. A change is worked out only for a step that read
    one grid, whether or not the others can be shown."""
    if not inputs:
        return "output_only", "The step reads nothing, so there is nothing to set its output against.", None
    hidden = "; ".join(f"{i.argument}: {i.unavailable}" for i in inputs if i.grid is None)
    read = len(grids) + len(unseen)
    if not grids and read <= 1:
        return "output_only", f"No grid the step read can be shown ({hidden}).", None
    if read > 1 and not unseen:
        return ("side_by_side", f"The step reads {read} grids, and a change is worked out against one: what "
                "it read is listed beside its output, cells not matched."
                + (f" Not shown: {hidden}." if hidden else ""), None)
    if read > 1:
        shown = ", ".join(grids) or "none"
        return ("side_by_side", f"The step read {read} inputs that are or may be grids, and a change is worked out "
                f"for a step that read one grid, so what it read is listed beside its output, cells not matched. "
                f"Shown: {shown}. Not shown: {hidden}.", None)
    argument, grid = next(iter(grids.items()))
    before = next(i for i in inputs if i.argument == argument)
    said = identity.compare(grid, output, listed=listed, fingerprints=(before.fingerprint, fingerprint))
    if said.structure:
        return ("side_by_side", f"The grid step {step!r} read ({argument}) and its output don't share their "
                f"dimensions and coordinates, so cells aren't matched: {'; '.join(said.structure)}.", None)
    change = GridChange(
        against=argument, level=said.level, explanation=said.explanation,  # type: ignore[arg-type]
        relative_tolerance=said.relative_tolerance, absolute_tolerance=said.absolute_tolerance,
        aligned=said.aligned, cells_compared=said.cells_compared, cells_changed=said.cells_changed,
        beyond_tolerance=said.beyond_tolerance, other_changes=said.other_changes,
        largest=[GridCellChange(variable=d.variable, where=d.where, before=d.before, after=d.after,
                                difference=d.difference) for d in said.largest],
    )
    return ("change", f"The grid the step read ({argument}) and its output share their dimensions and "
            "coordinates, so each cell is set against the same cell; every count is over the whole grid."
            + (f" Not shown: {hidden}." if hidden else ""), change)
