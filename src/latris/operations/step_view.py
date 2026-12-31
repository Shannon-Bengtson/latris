"""A view of what a step did, for tables (docs/engineering/DATA.md → "Seeing each step").

``view_step`` reads the newest successful run of a step from ``data/runs.jsonl`` and the table that run
stored, and says:

- **the output**: its columns and types, how many rows, each column's statistics, and a sample of rows;
- **the change**, when the step reads one table and has a ``key`` that identifies a row in both: rows added
  and removed, cells changed (how many, per column), each column's statistics before and after, and the
  largest changes with their keys;
- otherwise the input and the output **side by side**, which is not called a change: a sorted table has the
  same shape and every row has moved.

**Exact and sampled are kept apart.** Counts, statistics and the lists of changes are computed over every
row. Only the rows shown (``TableSample``) are a sample, and they say so. ``StepView.whole_table`` and
``StepView.sampled`` name which parts are which.

Nothing here runs a step's code or imports a step's file: a view reads records and stored tables, so a
server can give one. The models are what the command prints as JSON and the route answers.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import Field

from latris.schema._base import SchemaModel
from latris.schema.recipes import CheckResult, ColumnSummary

if TYPE_CHECKING:
    import numpy as np
    import pandas as pd

    from latris.repo.layout import ProjectPaths
    from latris.schema.recipes import Recipe, Step, StepRun

SAMPLE_ROWS = 10  # rows shown of each table, unless asked otherwise
LISTED = 10  # changes listed, unless asked otherwise
MOST = 1000  # the most of either that can be asked for
_NAMED = 5  # duplicated keys named in a refusal

# One value of a table as JSON holds it: a missing value is None, a date or a duration its ISO text, and an
# infinite number the text "inf" or "-inf" (JSON has no infinity, and it isn't a missing value).
Cell = bool | int | float | str | None

Comparison = Literal["change", "side_by_side", "output_only"]


class _Shown(SchemaModel):
    """A response-only shape: strict, and its fields with a default are always sent."""


class TableSample(_Shown):
    """Some rows of a table, for a person to look at. Never what a count or a statistic is computed from.

    ``rows`` are the first ``shown`` of the table's ``of`` rows, in the table's order; ``complete`` is True
    when that is every row."""

    sampled: Literal[True] = True
    how: str
    shown: int
    of: int
    complete: bool
    rows: list[dict[str, Cell]]


class StepTable(_Shown):
    """A table: its fingerprint, how many rows, each column's type and statistics over every row, and a
    sample of its rows."""

    fingerprint: str
    rows: int
    columns: list[ColumnSummary]
    sample: TableSample


class InputView(_Shown):
    """One table the step read: the function's argument, the dataset or step it came from, its fingerprint
    as the run recorded it, and the table. ``table`` is None when the table as the run read it can't be
    shown, and ``unavailable`` says why."""

    argument: str
    source: str
    kind: Literal["dataset", "step"]
    fingerprint: str
    table: StepTable | None = None
    unavailable: str | None = None


class ColumnChange(_Shown):
    """What happened to one column. ``cells_changed`` counts, over the rows in both tables, the cells whose
    value differs (None for a column only one table has; a key column is 0, rows being matched on it).
    ``before`` and ``after`` are the column's statistics over every row of the input and of the output."""

    name: str
    status: Literal["in_both", "added", "removed"]
    is_key: bool
    type_before: str | None = None
    type_after: str | None = None
    cells_changed: int | None = None
    before: ColumnSummary | None = None
    after: ColumnSummary | None = None


class CellChange(_Shown):
    """One changed cell: the key of its row, its column, and its value before and after. ``difference`` is
    after less before for two numbers (None when either is missing, isn't a number, or is infinite)."""

    key: dict[str, Cell]
    column: str
    before: Cell
    after: Cell
    difference: int | float | None = None


class TableChange(_Shown):
    """What a step changed in a table, rows matched by ``key``. Every count is over the whole table.

    ``largest`` lists the changes between two numbers, the largest absolute difference first, and
    ``other_changes`` the first changes that have no size (to or from a missing value, text, dates), in the
    output's row order; each holds at most ``listed`` and ``cells_changed`` is how many there are in all.
    ``added_keys`` and ``removed_keys`` are the first ``listed`` of each, in their table's order."""

    input: str  # the argument the change is against
    key: list[str]
    rows_before: int
    rows_after: int
    rows_matched: int
    rows_added: int
    rows_removed: int
    row_order_changed: bool  # the rows in both are in a different order
    cells_compared: int
    cells_changed: int
    columns: list[ColumnChange]
    listed: int
    largest: list[CellChange]
    other_changes: list[CellChange]
    added_keys: list[dict[str, Cell]]
    removed_keys: list[dict[str, Cell]]


class StepOwnChart(_Shown):
    """The step's own chart (``Step.chart``): the drawing ``latris data chart <recipe> <step> --own`` gives,
    chosen as that command chooses it (of the run the recipe would reuse now, or else of the step's newest
    successful run; ``run_drawn``). Read from the drawings' records (``data/charts.jsonl``);
    nothing is drawn and no figure is read. ``run_id`` is the run of the step whose output it is of.

    ``chart`` is the function as the recipe names it. ``state`` is ``made`` (a figure is stored: ``figure``
    is its fingerprint and ``size`` its bytes of Plotly JSON), ``failed`` (``error`` says why; the step's
    output still stands) or ``not_drawn`` (no drawing of that run's output yet: run the recipe).
    ``current`` is True when the drawing was made by the chart's code as it is now, of that run's output and
    inputs, and the recipe would reuse that run; False when the chart was changed since and the recipe not
    run again, or the step would run again. ``stored_here`` says whether the figure is in this project's
    store (it may have to be fetched first: ``latris data pull``)."""

    chart: str
    run_id: str
    state: Literal["made", "failed", "not_drawn"]
    current: bool = False
    chart_run_id: str | None = None
    drawn_at: datetime | None = None
    figure: str | None = None
    size: int | None = None
    stored_here: bool = False
    error: str | None = None


class StepView(_Shown):
    """What a step did in its newest successful run (``run_id``).

    ``comparison`` says what is shown beside the output: ``change`` (rows matched by the step's key),
    ``side_by_side`` (the inputs beside the output, not matched) or ``output_only``; ``explanation`` says why, in
    words. ``failed_since`` holds the error of a newer run of the step that failed, when there is one: the
    view is then of the run before it. ``checks`` holds what each check the step listed found on this run's
    output, as the run's record has it (none for a step that lists no check). ``whole_table`` names the
    parts computed over every row and ``sampled`` the parts that are a sample. ``own_chart`` is where the
    step's own chart stands (what ``latris data chart --own`` gives): None when the step names none, and in a
    draft's view, whose run draws none that is kept."""

    recipe: str
    step: str
    step_id: str
    run_id: str
    ran_at: datetime
    recipe_commit: str
    key: list[str]
    comparison: Comparison
    explanation: str
    failed_since: str | None = None
    checks: list[CheckResult] = Field(default_factory=list)
    output: StepTable
    inputs: list[InputView] = Field(default_factory=list)
    change: TableChange | None = None
    own_chart: StepOwnChart | None = None
    whole_table: list[str]
    sampled: list[str]


class KeyNotUniqueError(ValueError):
    """A step's key names more than one row of its output. ``duplicates`` are the first few such keys, each
    with how many rows have it."""

    def __init__(self, message: str, duplicates: list[tuple[dict[str, Cell], int]]) -> None:
        self.duplicates = duplicates
        super().__init__(message)


# ── Values as JSON holds them ──────────────────────────────────────────────────────────────────────────


def _cell(value: Any) -> Cell:
    import math

    import numpy as np
    import pandas as pd

    if value is None or value is pd.NA or value is pd.NaT:
        return None
    if isinstance(value, bool | np.bool_):
        return bool(value)
    if isinstance(value, int | np.integer):
        return int(value)
    if isinstance(value, float | np.floating):
        number = float(value)
        if math.isnan(number):
            return None
        return number if math.isfinite(number) else ("inf" if number > 0 else "-inf")
    if isinstance(value, pd.Timestamp | pd.Timedelta):
        return value.isoformat()
    return value if isinstance(value, str) else str(value)


def _values(column: pd.Series) -> list[Any]:
    """The column's values as Python objects, a missing one as it comes (``_cell`` makes it None)."""
    return column.astype(object).tolist()


def _rows(table: pd.DataFrame) -> list[dict[str, Cell]]:
    columns = {name: [_cell(v) for v in _values(table[name])] for name in table.columns}
    return [{name: values[i] for name, values in columns.items()} for i in range(len(table))]


def _plain(table: pd.DataFrame) -> pd.DataFrame:
    """*table* with each category column as a column of its values: a category is its value."""
    import pandas as pd

    from latris.operations._table_identity import _category_values

    out = table.copy(deep=False)
    for name in table.columns:
        if isinstance(table[name].dtype, pd.CategoricalDtype):
            out[name] = _category_values(table[name]).set_axis(table.index)
    return out


def _table_view(table: pd.DataFrame, fingerprint: str, sample: int) -> StepTable:
    from latris.operations.recipes import summarise

    shown = min(sample, len(table))
    every = shown == len(table)
    how = (f"every row ({len(table)})" if every
           else f"the first {shown} of {len(table)} rows, in the table's order")
    return StepTable(
        fingerprint=fingerprint, rows=len(table), columns=summarise(table),
        sample=TableSample(how=how, shown=shown, of=len(table), complete=every,
                           rows=_rows(_plain(table.head(shown)))),
    )


# ── Finding the run and its tables ─────────────────────────────────────────────────────────────────────


def _step(recipe: Recipe, name: str) -> Step:
    from latris.operations.errors import NotFoundError

    for match in (lambda s: s.id == name, lambda s: s.name == name):
        found = [s for s in recipe.steps if match(s)]
        if found:
            return found[0]
    names = ", ".join(s.name for s in recipe.steps) or "none"
    raise NotFoundError(f"recipe {recipe.name!r} has no step {name!r} (steps: {names})")


def shown_elsewhere(recipe: Recipe, step: Step, run: StepRun, here: str) -> None:
    """Refuse (``ValueError``) to show *run* in the view of the kind of data called *here* when it made
    another kind, naming the command that shows it. Each kind of data has a view of its own."""
    from latris.operations import data_kinds

    made, wanted = data_kinds.of_record(run), data_kinds.of(here)
    if made is not wanted:
        raise ValueError(f"step {step.name!r} of recipe {recipe.name!r} makes {made.said}, not {wanted.said}: "
                         f"latris {made.view} {recipe.name} {step.name}")


def _newest_run(runs: list[StepRun], recipe: Recipe, step: Step) -> tuple[StepRun, str | None]:
    """The newest successful run of *step*, and the error of a failed run after it (None: none failed since)."""
    own = [r for r in runs if r.step_id == step.id]
    if own and own[-1].succeeded:
        shown_elsewhere(recipe, step, own[-1], "table")
    done = [r for r in own if r.succeeded and r.stored_as and r.output and r.output_type in (None, "table")]
    if not done:
        raise ValueError(
            f"step {step.name!r} of recipe {recipe.name!r} has no run to show"
            + (f" (its last run failed: {own[-1].error})" if own else "")
            + f": run the recipe first (latris data run {recipe.name})"
        )
    newest = done[-1]
    later = own[own.index(newest) + 1:]
    return newest, (later[-1].error or "it failed") if later and not later[-1].succeeded else None


def _stored(paths: ProjectPaths, stored_as: str) -> pd.DataFrame:
    """A stored table; ``LookupError`` or ``ValueError`` in words when the store can't give it."""
    from latris.operations.recipes import _from_store
    from latris.repo import store

    try:
        return _from_store(paths.root, stored_as)
    except store.MissingObjectError:
        raise LookupError(f"the data store doesn't hold it ({stored_as}): it was stored on another "
                          "machine, or removed to keep the store under its limit (`latris data pull` "
                          "fetches what the project's remote holds)") from None
    except store.CorruptObjectError:
        raise ValueError(f"its bytes in the data store no longer match their fingerprint ({stored_as})") from None


def _input_table(paths: ProjectPaths, recipe: Recipe, runs: list[StepRun], source: str,
                 fingerprint: str, *, ran_at: datetime | None = None) -> tuple[pd.DataFrame | None, str | None]:
    """The table a run read from *source*, as it was then (its fingerprint is *fingerprint*); or why it
    can't be shown. An input that is another kind of data (a grid, shapes) isn't a table's to show: the
    reason names its kind and the command that shows it. *ran_at*, when the run's time is known, says
    whether a dataset of another kind was registered again since the run."""
    from latris.operations import data_kinds
    from latris.operations._table_identity import TableTypeError, table_fingerprint
    from latris.operations.recipes import _dataset_table

    if source in recipe.datasets:
        from latris.operations import datasets as dataset_ops

        try:
            registered = dataset_ops.get_dataset(recipe.datasets[source], root=paths.root)
        except (LookupError, OSError, ValueError) as exc:
            return None, f"dataset {source!r} can't be read ({exc})"
        kind = data_kinds.of(registered.kind)
        if kind is not data_kinds.of("table"):
            again = ran_at is not None and registered.retrieved_at > ran_at
            return None, (f"dataset {source!r} is {kind.said}"
                          + (" (registered again since this run)" if again else "")
                          + f", which a table's view doesn't show: latris data show {registered.name}")
        try:
            table = _dataset_table(paths, recipe.datasets[source])
            now = table_fingerprint(table)
        except (LookupError, OSError, ValueError, TableTypeError) as exc:
            return None, f"dataset {source!r} can't be read ({exc})"
        if now != fingerprint:
            return None, (f"dataset {source!r} has changed since this run, so the table the step read isn't "
                          "there to compare; run the recipe again")
        return table, None
    made = [r for r in runs if r.recipe_id == recipe.id and r.succeeded and r.step == source
            and fingerprint in (r.output, r.fingerprint if r.lazy else None)]
    if not made:
        return None, f"no record of step {source!r} producing the table this run read"
    record = next((r for r in reversed(made) if r.stored_as or r.lazy), made[-1])
    kind = data_kinds.of_record(record)
    if record.lazy:
        return None, (f"step {source!r} handed on {kind.not_stored or kind.said}, so nothing of it is "
                      f"stored: mark it keep (latris data step set {recipe.name} {source} --keep) and run the "
                      f"recipe, then latris {kind.view} {recipe.name} {source} shows it")
    if kind is not data_kinds.of("table"):
        return None, (f"step {source!r} made {kind.said}, which a table's view doesn't show: "
                      f"latris {kind.view} {recipe.name} {source}")
    if not record.stored_as:
        return None, f"no record of step {source!r} producing the table this run read"
    try:
        return _stored(paths, record.stored_as), None
    except (LookupError, ValueError) as exc:
        return None, f"the output of step {source!r} that this run read can't be shown: {exc}"


# ── The change ─────────────────────────────────────────────────────────────────────────────────────────


def _key_text(key: dict[str, Cell]) -> str:
    return ", ".join(f"{name}={'(missing)' if value is None else repr(value)}" for name, value in key.items())


def _duplicates(table: pd.DataFrame, key: list[str]) -> list[tuple[dict[str, Cell], int]]:
    """The first few keys more than one row of *table* has, each with how many rows have it. A missing key
    value counts as a value: two rows with none have the same key."""
    twice = table.duplicated(subset=key, keep=False).to_numpy()
    if not twice.any():
        return []
    counts = table.loc[twice, key].groupby(key, dropna=False, sort=False).size().head(_NAMED)
    keys = counts.index.to_frame(index=False)
    keys.columns = key
    return list(zip(_rows(keys), (int(n) for n in counts.to_numpy()), strict=True))


def _named(duplicates: list[tuple[dict[str, Cell], int]]) -> str:
    return "; ".join(f"{_key_text(key)} ({count} rows)" for key, count in duplicates)


def _base_type(kind: str) -> str:
    return kind.removeprefix("category[").removesuffix("]")


def _is_number(kind: str) -> bool:
    return _base_type(kind).startswith(("int", "uint", "float"))


def _missing(column: pd.Series) -> np.ndarray:
    """Which rows hold no value; in a float column ``NaN`` is one (as a table's fingerprint has it)."""
    import numpy as np
    from pandas.api import types as t

    missing = column.isna().to_numpy(dtype=bool)
    if t.is_float_dtype(column.dtype):
        missing = missing | np.isnan(column.to_numpy(dtype="float64", na_value=np.nan))
    return missing


def _exact(column: pd.Series, kind: str, missing: np.ndarray) -> np.ndarray:
    """A number or true/false column's values at their own type, a missing one as zero."""
    import numpy as np

    out = np.zeros(len(column), dtype=np.dtype(kind))
    out[~missing] = column[~missing].to_numpy(dtype=np.dtype(kind))
    return out


def _differs(before: pd.Series, after: pd.Series, kind_before: str, kind_after: str) -> np.ndarray:
    """Which rows of two aligned columns hold a different value. Missing equals missing; a value never
    equals a missing one. Two numbers of one type are compared exactly at that type, anything else as the
    Python values (so 1 equals 1.0, and never the text "1")."""
    import numpy as np

    gone_before, gone_after = _missing(before), _missing(after)
    both = ~gone_before & ~gone_after
    changed = gone_before != gone_after
    if not both.any():
        return changed
    simple = kind_before == kind_after and (_is_number(kind_before) or kind_before == "bool")
    if simple:
        differs = _exact(before, kind_before, gone_before) != _exact(after, kind_after, gone_after)
    else:
        left = np.asarray(_values(before), dtype=object)[both]
        right = np.asarray(_values(after), dtype=object)[both]
        differs = np.zeros(len(before), dtype=bool)
        differs[both] = np.fromiter((_unequal(x, y) for x, y in zip(left, right, strict=True)),
                                    dtype=bool, count=len(left))
    return changed | (both & differs)


def _unequal(x: Any, y: Any) -> bool:
    try:
        return bool(x != y)
    except (TypeError, ValueError):  # two values that can't be compared aren't the same value
        return True


def _is_whole(kind: str) -> bool:
    return _base_type(kind).startswith(("int", "uint"))


def _largest_of(before: pd.Series, after: pd.Series, differs: np.ndarray, kind_before: str, kind_after: str,
                listed: int) -> tuple[list[tuple[int | float, int]], np.ndarray]:
    """Of one column's changed cells (*differs*, over two aligned columns): the (size, row) of its *listed*
    largest changes between two numbers, largest first and the earlier row first among equals; and the rows
    of its first *listed* changes that have no size.

    A size is the absolute difference as ``_difference`` gives it, so the ranking and the differences
    shown agree: exact for two whole numbers, however large (never through a float, where 2**60 + 1 and
    2**60 + 2 are one number), and float arithmetic otherwise."""
    import heapq

    import numpy as np

    if not (_is_number(kind_before) and _is_number(kind_after)):
        return [], np.flatnonzero(differs)[:listed]
    rows = np.flatnonzero(differs & ~(_missing(before) | _missing(after)))
    if _is_whole(kind_before) and _is_whole(kind_after):
        was, now = _values(before.iloc[rows]), _values(after.iloc[rows])
        sizes: list[int | float] = [abs(int(y) - int(x)) for x, y in zip(was, now, strict=True)]
    else:
        with np.errstate(invalid="ignore", over="ignore"):
            sizes = np.abs(after.iloc[rows].to_numpy(dtype="float64")
                           - before.iloc[rows].to_numpy(dtype="float64")).tolist()
    sized = [(size, row) for size, row in zip(sizes, rows.tolist(), strict=True) if size == size]  # not NaN
    best = heapq.nsmallest(listed, sized, key=lambda pair: (-pair[0], pair[1]))
    has_size = np.zeros(len(differs), dtype=bool)
    has_size[[row for _, row in sized]] = True
    return best, np.flatnonzero(differs & ~has_size)[:listed]


def _difference(before: Any, after: Any) -> int | float | None:
    """After less before, exactly for two whole numbers; None when the result isn't a finite number."""
    import math

    import numpy as np

    if isinstance(before, bool | np.bool_) or isinstance(after, bool | np.bool_):
        return None
    if isinstance(before, int | np.integer) and isinstance(after, int | np.integer):
        return int(after) - int(before)
    if isinstance(before, int | float | np.number) and isinstance(after, int | float | np.number):
        with np.errstate(invalid="ignore", over="ignore"):
            out = float(after) - float(before)
        return out if math.isfinite(out) else None
    return None


def _hold_key_to_output(output: pd.DataFrame, key: list[str]) -> None:
    """Refuse a key that doesn't identify a row of the step's output, which is what a step's key says it
    does: a column the output doesn't have (``ValueError``), or more than one row with one key
    (``KeyNotUniqueError``, naming them)."""
    absent = [name for name in key if name not in output.columns]
    if absent:
        raise ValueError(f"the key names {_quoted(absent)}, which the step's output doesn't have (its columns: "
                         f"{', '.join(map(str, output.columns))}); correct the step's key")
    duplicates = _duplicates(output, key)
    if duplicates:
        raise KeyNotUniqueError(
            f"the key ({', '.join(key)}) doesn't identify a row of the step's output: more than one row has "
            f"{_named(duplicates)}. Give the step a key that names one row, or take its key out to see "
            "input and output side by side", duplicates)


def _unmatchable(before: pd.DataFrame, after: pd.DataFrame, key: list[str]) -> str | None:
    """Why *key* (which identifies a row of the output) can't match the input's rows to the output's, in
    words; None when it can."""
    from latris.operations._table_identity import column_type

    absent = [name for name in key if name not in before.columns]
    if absent:
        return f"the input has no column {_quoted(absent)}, so the key can't match its rows to the output's"
    kinds = [(name, _base_type(column_type(before[name])), _base_type(column_type(after[name]))) for name in key]
    other = [f"{name} ({was} in the input, {now} in the output)" for name, was, now in kinds if was != now]
    if other:
        return f"the key's type differs between input and output: {'; '.join(other)}"
    duplicates = _duplicates(before, key)
    if duplicates:
        return (f"the key ({', '.join(key)}) doesn't identify a row of the input: more than one row has "
                f"{_named(duplicates)}")
    return None


def _quoted(names: list[str]) -> str:
    return ", ".join(repr(n) for n in names)


def _match(before: pd.DataFrame, after: pd.DataFrame,
           key: list[str]) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Row positions: (in the input, in the output) of the rows in both, in the output's order; of the rows
    only the output has; of the rows only the input has. A missing key value matches a missing one."""
    import numpy as np
    import pandas as pd

    def keys(table: pd.DataFrame, position: str) -> pd.DataFrame:
        out = pd.DataFrame({f"k{i}": _for_matching(table[name]) for i, name in enumerate(key)})
        out[position] = np.arange(len(table))
        return out

    merged = keys(before, "b").merge(keys(after, "a"), on=[f"k{i}" for i in range(len(key))], how="outer",
                                     indicator=True)
    in_both = merged[merged["_merge"] == "both"].sort_values("a")
    added = merged.loc[merged["_merge"] == "right_only", "a"].to_numpy(dtype="int64")
    removed = merged.loc[merged["_merge"] == "left_only", "b"].to_numpy(dtype="int64")
    return (in_both["b"].to_numpy(dtype="int64"), in_both["a"].to_numpy(dtype="int64"),
            np.sort(added), np.sort(removed))


def _for_matching(column: pd.Series) -> pd.Series:
    """A key column in one form whatever holds it, so equal keys match: text as Python text, anything else
    as it is. The index is dropped: rows are matched by position."""
    from pandas.api import types as t

    plain = column.reset_index(drop=True)
    if t.is_string_dtype(plain.dtype) or t.is_object_dtype(plain.dtype):
        return plain.astype(object).where(plain.notna(), None)
    return plain


def _change(argument: str, before: pd.DataFrame, after: pd.DataFrame, key: list[str], listed: int) -> TableChange:
    """What changed between two tables whose rows *key* matches (``_unmatchable`` said it can)."""
    return _changed(argument, before, after, key, listed)[0]


def _changed(argument: str, before: pd.DataFrame, after: pd.DataFrame, key: list[str],
             listed: int) -> tuple[TableChange, np.ndarray, np.ndarray, np.ndarray]:
    """``_change``, with the rows it matched: their positions in the input and in the output (in the output's
    order), and for each whether any of its cells differs. For a view of another kind of data that has a
    table in it (the attributes of shapes), so that both count the same rows."""
    import numpy as np

    from latris.operations._table_identity import column_type
    from latris.operations.recipes import summarise

    stats_before = {c.name: c for c in summarise(before)}
    stats_after = {c.name: c for c in summarise(after)}
    types_before = {name: column_type(before[name]) for name in before.columns}
    types_after = {name: column_type(after[name]) for name in after.columns}
    before, after = _plain(before), _plain(after)
    in_before, in_after, added, removed = _match(before, after, key)
    was = before.iloc[in_before].reset_index(drop=True)
    now = after.iloc[in_after].reset_index(drop=True)
    row_keys = now[key]

    columns: list[ColumnChange] = []
    sized: list[tuple[int | float, int, int, str]] = []  # (-size, row, column's place, column)
    unsized: list[tuple[int, int, str]] = []  # (row, column's place, column)
    total = compared = 0
    rows_changed = np.zeros(len(now), dtype=bool)
    for place, name in enumerate(after.columns):
        kind_after = types_after[name]
        if name not in before.columns:
            columns.append(ColumnChange(name=name, status="added", is_key=False, type_after=kind_after,
                                        after=stats_after[name]))
            continue
        kind_before = types_before[name]
        entry = ColumnChange(name=name, status="in_both", is_key=name in key, type_before=kind_before,
                             type_after=kind_after, cells_changed=0, before=stats_before[name],
                             after=stats_after[name])
        columns.append(entry)
        if name in key:
            continue
        compared += len(now)
        differs = _differs(was[name], now[name], kind_before, kind_after)
        entry.cells_changed = int(differs.sum())
        total += entry.cells_changed
        rows_changed |= differs
        if not entry.cells_changed or not listed:
            continue
        best, without = _largest_of(was[name], now[name], differs, kind_before, kind_after, listed)
        sized.extend((-size, row, place, name) for size, row in best)
        unsized.extend((int(row), place, name) for row in without)
    for name in before.columns:
        if name not in after.columns:
            columns.append(ColumnChange(name=name, status="removed", is_key=False,
                                        type_before=types_before[name], before=stats_before[name]))

    def cell_change(row: int, name: str) -> CellChange:
        old = was[name].iloc[[row]].astype(object).iloc[0]
        new = now[name].iloc[[row]].astype(object).iloc[0]
        return CellChange(key=_rows(row_keys.iloc[[row]])[0], column=name, before=_cell(old), after=_cell(new),
                          difference=None if _cell(old) is None or _cell(new) is None else _difference(old, new))

    order_changed = bool(len(in_before) > 1 and (np.diff(in_before) < 0).any())
    change = TableChange(
        input=argument, key=key, rows_before=len(before), rows_after=len(after), rows_matched=len(in_after),
        rows_added=len(added), rows_removed=len(removed), row_order_changed=order_changed,
        cells_compared=compared, cells_changed=total, columns=columns, listed=listed,
        largest=[cell_change(row, name) for _, row, _, name in sorted(sized)[:listed]],
        other_changes=[cell_change(row, name) for row, _, name in sorted(unsized)[:listed]],
        added_keys=_rows(after.iloc[added[:listed]][key]),
        removed_keys=_rows(before.iloc[removed[:listed]][key]),
    )
    return change, in_before, in_after, rows_changed


# ── The view ───────────────────────────────────────────────────────────────────────────────────────────

_WHOLE = ["output.rows", "output.columns", "inputs[].table.rows", "inputs[].table.columns"]
_WHOLE_CHANGE = ["change.rows_before", "change.rows_after", "change.rows_matched", "change.rows_added",
                 "change.rows_removed", "change.row_order_changed", "change.cells_compared", "change.cells_changed",
                 "change.columns", "change.largest", "change.other_changes", "change.added_keys",
                 "change.removed_keys"]
_SAMPLED = ["output.sample", "inputs[].table.sample"]


def view_step(recipe: str, step: str, *, sample: int = SAMPLE_ROWS, listed: int = LISTED,
              root: Path | None = None) -> StepView:
    """What *step* of *recipe* did in its newest successful run (the module's docstring says what that is).

    *sample* is how many rows of each table to show and *listed* how many changes to list; neither changes
    a count or a statistic. ``NotFoundError`` for a recipe or step that isn't there; ``ValueError`` when the
    step has no run to show, its stored output can't be read, or its key doesn't fit its output
    (``KeyNotUniqueError`` names the duplicates)."""
    from latris.operations import recipes
    from latris.repo.project import require_project

    for name, value in (("sample", sample), ("listed", listed)):
        if not 0 <= value <= MOST:
            raise ValueError(f"{name} is {value}: give a number from 0 to {MOST}")
    paths = require_project(root)
    found = recipes.get_recipe(recipe, paths.root)
    wanted = _step(found, step)
    runs = recipes.list_runs(root=paths.root)
    run, failed_since = _newest_run(runs, found, wanted)
    recipes._require_table_libraries()
    try:
        output = _stored(paths, run.stored_as or "")
    except (LookupError, ValueError) as exc:
        raise ValueError(f"the output of step {wanted.name!r} can't be shown: {exc}. Run the recipe again "
                         f"(latris data run {found.name})") from None

    tables: dict[str, tuple[pd.DataFrame | None, str | None]] = {}
    for argument, fingerprint in run.inputs.items():
        source = wanted.inputs.get(argument)
        if source is None or (source not in found.datasets and source not in {s.name for s in found.steps}):
            tables[argument] = (None, f"the recipe no longer says where {argument!r} comes from")
        else:
            tables[argument] = _input_table(paths, found, runs, source, fingerprint, ran_at=run.started_at)
    return view_of_run(found, wanted, run, output, tables, failed_since=failed_since, sample=sample, listed=listed,
                       own_chart=own_chart_of(paths, found, wanted, run))


def run_drawn(paths: ProjectPaths, recipe: Recipe, step: Step, newest: StepRun) -> tuple[StepRun, bool]:
    """The run of *step* whose drawing its own chart is given from, and whether it is the run the recipe
    would reuse now (``recipes.standing_run``): that run where there is one, otherwise *newest*, the step's
    newest successful run (the step would run again). The standing run need not be the newest: a step whose
    code or data went back to what it was is reused from an earlier run, and it says which of the drawings
    the last run left standing. ``data chart --own`` and the step's view both choose by it, so they name one
    drawing. It is here, not in ``step_charts``, which ``recipes`` imports."""
    from latris.operations import recipes

    standing = recipes.standing_run(recipe, step, paths)
    if standing is not None and not (standing.output and standing.output_type in (None, "table")):
        standing = None
    return standing or newest, standing is not None


def own_chart_of(paths: ProjectPaths, recipe: Recipe, step: Step, newest: StepRun) -> StepOwnChart | None:
    """Where *step*'s own chart stands, *newest* being its newest successful run: the drawing ``data chart
    --own`` gives, chosen the same way (``run_drawn``). None when the step names no chart."""
    from latris.operations import step_charts
    from latris.repo import store

    if step.chart is None:
        return None
    run, standing = run_drawn(paths, recipe, step, newest)
    drawing, current = step_charts.drawing_of(paths, step, run, by_identity=standing)
    if drawing is None:
        return StepOwnChart(chart=step.chart, run_id=run.id, state="not_drawn")
    made = drawing.succeeded and drawing.figure is not None
    return StepOwnChart(
        chart=step.chart, run_id=run.id, state="made" if made else "failed", current=current, chart_run_id=drawing.id,
        drawn_at=drawing.started_at, figure=drawing.figure if made else None, size=drawing.size if made else None,
        stored_here=made and store.has(paths.root, drawing.figure or ""),
        error=None if made else drawing.error,
    )


def view_of_run(
    recipe: Recipe, step: Step, run: StepRun, output: pd.DataFrame,
    inputs: Mapping[str, tuple[pd.DataFrame | None, str | None]], *, failed_since: str | None = None,
    sample: int = SAMPLE_ROWS, listed: int = LISTED, own_chart: StepOwnChart | None = None,
) -> StepView:
    """The view of *run* of *step*, its *output* in hand and each input's table as it was handed (by argument:
    the table, or None and why it can't be shown). ``view_step`` reads them from the record and the store;
    a draft step (``operations/recipe_drafts.py``) has them from the run it has just made. *own_chart* is
    where the step's own chart stands (``own_chart_of``)."""
    tables: dict[str, pd.DataFrame] = {}
    shown: list[InputView] = []
    for argument, fingerprint in run.inputs.items():
        source = step.inputs.get(argument, "")
        table, why = inputs.get(argument, (None, f"the table handed to {argument!r} isn't there"))
        if table is not None:
            tables[argument] = table
        shown.append(InputView(
            argument=argument, source=source, kind="dataset" if source in recipe.datasets else "step",
            fingerprint=fingerprint, unavailable=why,
            table=None if table is None else _table_view(table, fingerprint, sample),
        ))

    key = list(step.key)
    comparison, explanation, change = _compare(step.name, key, shown, tables, output, listed)
    return StepView(
        recipe=recipe.name, step=step.name, step_id=step.id, run_id=run.id, ran_at=run.started_at,
        recipe_commit=run.recipe_commit, key=key, comparison=comparison, explanation=explanation,
        failed_since=failed_since, checks=list(run.checks),
        output=_table_view(output, run.output or "", sample), inputs=shown, change=change, own_chart=own_chart,
        whole_table=[*_WHOLE, *(_WHOLE_CHANGE if change is not None else [])], sampled=list(_SAMPLED),
    )


def _compare(step: str, key: list[str], inputs: list[InputView], tables: dict[str, pd.DataFrame],
             output: pd.DataFrame, listed: int) -> tuple[Comparison, str, TableChange | None]:
    """Which comparison the view makes, why in words, and the change when it is one."""
    if key:
        _hold_key_to_output(_plain(output), key)
    if not inputs:
        return "output_only", "The step reads no table, so there is nothing to set its output against.", None
    hidden = "; ".join(i.unavailable or "" for i in inputs if i.table is None)
    if len(hidden) and len(tables) == 0:
        return "output_only", f"What the step read can't be shown: {hidden}.", None
    if len(inputs) > 1:
        return ("side_by_side",
                f"The step reads {len(inputs)} tables, and a change is worked out against one: its inputs and "
                "its output are side by side, rows not matched." + (f" Not shown: {hidden}." if hidden else ""), None)
    only = inputs[0]
    if not key:
        return ("side_by_side",
                f"Step {step!r} has no key, so nothing says which row of the input is which row of the output: "
                "they are side by side, and this is not a view of what changed. Give the step a key (the "
                "columns that identify a row) to see rows added, rows removed and cells changed.", None)
    why = _unmatchable(_plain(tables[only.argument]), _plain(output), key)
    if why is not None:
        return "side_by_side", f"Input and output are side by side, rows not matched: {why}.", None
    return ("change", f"Rows of the input ({only.argument}) and of the output are matched by "
                      f"{', '.join(key)}; every count is over the whole table.",
            _change(only.argument, tables[only.argument], output, key, listed))
