"""Chart summaries of a table (docs/engineering/DATA.md → "Seeing each step").

A chart is worked out in two parts. First the table is boiled down to the numbers a chart needs, and each
of the four kinds says how far those numbers are the whole table:

- **histogram** of a numeric column: bin edges by one stated rule (``_edges``: numpy's ``auto``, at most
  ``MAX_BINS``), counts over every row, exact; missing values counted apart;
- **bar** of any column: counts over every row of each value, the ``MAX_BARS`` largest, and the rest as
  one "other (n categories)", exact;
- **line** of one or more numeric columns against a time or ordered column: every point up to
  ``LINE_POINTS`` a series, beyond that **thinned** by keeping the lowest and highest point of each stretch,
  so a peak or a dip survives;
- **scatter** of two numeric columns: every row up to ``SCATTER_POINTS``, beyond that a reproducible
  random **sample** (seed ``SEED``).

Then a Plotly figure is built from those numbers alone and kept as Plotly's JSON text (``Chart.figure``), which an
app shows with Plotly's browser library. A figure is data, not a picture: it carries no colours of its own
(an empty template), except that an input drawn beside an output is grey, and a note on the chart says
whether it is exact, thinned or sampled. The numbers stay beside the figure (``Chart.series``), for the
command line's summary and the chat.

**Input and output together** are summarised on the same bin edges, categories and axes and drawn in one
figure, the input in grey, so they can be compared honestly.

``chart_table`` charts any table; ``chart_step`` charts a step's stored output (and its input) from its
newest successful run, reading the run's record and the stored tables like ``step_view`` and running nothing.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from latris.operations.step_charts import OwnChart
from latris.schema._base import SchemaModel

if TYPE_CHECKING:
    import numpy as np
    import pandas as pd

ChartKind = Literal["histogram", "bar", "line", "scatter"]
Side = Literal["input", "output"]
How = Literal["exact", "thinned", "sampled"]
KINDS: tuple[ChartKind, ...] = ("histogram", "bar", "line", "scatter")

MAX_BINS = 50
MAX_BARS = 30
LINE_POINTS = 2000  # points of one series a line keeps before it is thinned
SCATTER_POINTS = 5000  # rows a scatter keeps before it is sampled
SEED = 0  # the scatter sample's, so a second run gives the same one

INPUT_COLOUR = "#999999"  # the one colour a figure sets: an input drawn beside an output is grey

Cell = bool | int | float | str | None


class _Shown(SchemaModel):
    """A response-only shape: strict, and its fields with a default are always sent."""


class ChartSeries(_Shown):
    """One table's numbers on a chart. ``rows`` is the table's rows, ``missing`` those with a missing value
    in a charted column and ``left_out`` every row not charted (missing, or an infinite number).

    A histogram's ``counts`` are per bin of ``Chart.edges`` and a bar's per ``Chart.categories``, with
    ``other`` the rows in the categories folded into "other". A line's series is one ``column`` against the
    chart's first, and a scatter's the chart's two columns: ``x`` and ``y`` are the points kept, ``shown`` of
    the ``of`` points there were."""

    table: Side
    rows: int
    missing: int
    left_out: int
    counts: list[int] | None = None
    other: int | None = None
    column: str | None = None
    x: list[Cell] | None = None
    y: list[Cell] | None = None
    shown: int | None = None
    of: int | None = None


class Chart(_Shown):
    """A chart of a table: its kind, the columns as charted (a line's and a scatter's x first), whether it is
    exact, thinned or sampled (``how``, and ``note`` in words, as the figure says it), ``rule`` saying how the
    numbers were boiled down, the numbers (``series``, the input's first when it is drawn), and the Plotly
    figure built from them alone (``figure``, Plotly's JSON as text, which ``plotly.io.from_json`` and
    a browser's ``JSON.parse`` read as they are).

    ``edges`` are a histogram's bin edges; ``categories`` a bar's categories in order, ``folded`` how many
    more are in "other"; ``cap`` how many points a line's series or a scatter keeps before thinning or
    sampling.

    A step's own chart (``data chart --own``) has ``kind`` ``own``: ``figure`` is what the step's chart function
    drew, as stored, and there are no ``columns`` or ``series``, since Latris boiled nothing down (``how`` is
    ``exact``: nothing was thinned or sampled by Latris; what the function itself left out, only it knows).
    ``note`` says which function drew it and when."""

    kind: ChartKind | Literal["own"]
    columns: list[str]
    how: How
    note: str
    rule: str
    edges: list[float] | None = None
    categories: list[str] | None = None
    folded: int | None = None
    cap: int | None = None
    series: list[ChartSeries]
    figure: str


class StepChart(_Shown):
    """A chart of what a step made in its newest successful run: the kind suggested for the columns asked for
    (``suggested``) beside the kind drawn, and the input drawn with it (``input``, its argument), if any.
    Asked for the step's own chart (``data chart --own``), ``chart`` is the figure its chart function drew of
    that run, in the same place and the same Plotly JSON, so whatever draws a standard chart draws it; and
    ``own`` says which drawing it is (``operations/step_charts.py``). ``own`` is None for a standard chart."""

    recipe: str
    step: str
    run_id: str
    ran_at: datetime
    suggested: ChartKind | None = None
    input: str | None = None
    chart: Chart
    own: OwnChart | None = None


# ── Column types ────────────────────────────────────────────────────────────────────────────────────────


def _is_number(column: pd.Series) -> bool:
    import pandas as pd

    # Complex numbers aren't numbers a chart can draw: a float of one keeps only its real part.
    return bool(pd.api.types.is_numeric_dtype(column) and not pd.api.types.is_bool_dtype(column)
                and not pd.api.types.is_complex_dtype(column))


def _is_ordered(column: pd.Series) -> bool:
    """A category whose values have an order (pandas' ordered ``Categorical``)."""
    import pandas as pd

    return bool(isinstance(column.dtype, pd.CategoricalDtype) and column.dtype.ordered)


def _is_time(column: pd.Series) -> bool:
    import pandas as pd

    return bool(pd.api.types.is_datetime64_any_dtype(column))


def _type_word(column: pd.Series) -> str:
    import pandas as pd

    if _is_number(column):
        return "a number"
    if _is_time(column):
        return "a time"
    if pd.api.types.is_complex_dtype(column):
        return "complex numbers"
    return "an ordered category" if _is_ordered(column) else "a category"


def suggest(table: pd.DataFrame, columns: list[str], *, where: str = "the table") -> ChartKind | None:
    """The kind of chart for *columns* of *table*: one number, a histogram; one column of anything else, a
    bar; a time and one or more numbers, a line; two numbers, a scatter. None when no kind fits."""
    _require_columns(table, columns, where)
    if len(columns) == 1:
        return "histogram" if _is_number(table[columns[0]]) else "bar"
    times = [c for c in columns if _is_time(table[c])]
    numbers = [c for c in columns if _is_number(table[c])]
    if len(times) == 1 and len(numbers) == len(columns) - 1:
        return "line"
    if len(columns) == 2 and len(numbers) == 2:
        return "scatter"
    return None


def _require_columns(table: pd.DataFrame, columns: list[str], where: str) -> None:
    if not columns:
        raise ValueError("name a column to chart")
    if len(set(columns)) != len(columns):
        raise ValueError(f"a column is named twice: {', '.join(columns)}")
    absent = [c for c in columns if c not in table.columns]
    if absent:
        raise ValueError(f"{where} has no column {', '.join(repr(c) for c in absent)} "
                         f"(its columns: {', '.join(str(c) for c in table.columns)})")


# ── Values as JSON holds them ───────────────────────────────────────────────────────────────────────────


def _cells(values: pd.Series) -> list[Cell]:
    """A column's values as JSON holds them (``step_view``'s rule: a date is its ISO text)."""
    from latris.operations.step_view import _cell

    return [_cell(v) for v in values.tolist()]


def _category(value: Any) -> tuple[str, str]:
    """A value as a bar counts it: what kind of value it is and its JSON form as text. The kind keeps apart
    values whose text is the same (the number 1 and the text "1", a date and its ISO text)."""
    import numpy as np
    import pandas as pd

    from latris.operations.step_view import _cell

    if isinstance(value, bool | np.bool_):
        kind = "true or false"
    elif isinstance(value, int | float | np.integer | np.floating):
        kind = "number"
    elif isinstance(value, pd.Timestamp | pd.Timedelta | np.datetime64 | np.timedelta64):
        kind = "time"
    elif isinstance(value, str):
        kind = "text"
    else:
        kind = type(value).__name__
    return kind, str(_cell(value))


def other_label(folded: int) -> str:
    """The name of a bar's "other" category, which holds the *folded* smaller categories."""
    return f"other ({folded} categories)"


def _labels(keys: list[tuple[str, str]], every: list[tuple[str, str]], reserved: Sequence[str] = ()) -> list[str]:
    """Each category's name on the chart, every one different, and none of them a name in *reserved* (the
    "other" category's): its text, and its kind beside it when another value in the column has the same text.
    A name that is still taken (a text that reads like another value's name with its kind, or like "other")
    gets its kind beside it, and then a number."""
    texts: dict[str, int] = {}
    for _, text in every:
        texts[text] = texts.get(text, 0) + 1
    first = [text if texts[text] == 1 else f"{text} ({kind})" for kind, text in keys]
    taken: dict[str, int] = {name: 1 for name in reserved}
    for label in first:
        taken[label] = taken.get(label, 0) + 1
    used = set(reserved)
    out: list[str] = []
    for (kind, text), label in zip(keys, first, strict=True):
        if label == text and taken[label] > 1:  # a plain text that reads like another name: it says its kind
            label = f"{text} ({kind})"
        name, n = label, 2
        while name in used:
            name, n = f"{label} [{n}]", n + 1
        used.add(name)
        out.append(name)
    return out


def _finite(column: pd.Series) -> tuple[np.ndarray, int]:
    """A numeric column's finite values as floats, and how many were missing."""
    import numpy as np

    missing = int(column.isna().sum())
    values = column.dropna().to_numpy(dtype="float64", na_value=np.nan)
    return values[np.isfinite(values)], missing


# ── The four kinds ──────────────────────────────────────────────────────────────────────────────────────


def _edges(values: np.ndarray) -> np.ndarray:
    """Bin edges over *values*: numpy's ``auto`` rule (the larger of Sturges' and Freedman–Diaconis' bin
    counts), and ``MAX_BINS`` equal bins when that gives more."""
    import numpy as np

    if values.size == 0:
        return np.array([], dtype="float64")
    edges = np.histogram_bin_edges(values, bins="auto")
    if len(edges) - 1 > MAX_BINS:
        edges = np.linspace(float(values.min()), float(values.max()), MAX_BINS + 1)
    return edges


EDGES_RULE = (f"bins by numpy's 'auto' rule (the larger of Sturges' and Freedman–Diaconis' bin counts), at most "
              f"{MAX_BINS} equal ones; over the values of every table drawn")


def histogram(output: pd.DataFrame, column: str, *, input: pd.DataFrame | None = None) -> Chart:  # noqa: A002
    """A histogram of numeric *column*: counts over every row, on edges shared with *input* when it is
    drawn."""
    import numpy as np

    tables = _tables(output, input, [column])
    for side, table in tables:
        if not _is_number(table[column]):
            raise ValueError(f"a histogram needs a number; column {column!r} of the {side} is "
                             f"{_type_word(table[column])}")
    values = {side: _finite(table[column]) for side, table in tables}
    edges = _edges(np.concatenate([v for v, _ in values.values()]))
    series = []
    for side, table in tables:
        finite, missing = values[side]
        counts = np.histogram(finite, edges)[0] if len(edges) else np.array([], dtype="int64")
        series.append(ChartSeries(table=side, rows=len(table), missing=missing, left_out=len(table) - finite.size,
                                  counts=[int(c) for c in counts]))
    note = "Exact: counts over every row" + _left_out_words(series)
    chart = Chart(kind="histogram", columns=[column], how="exact", note=note, rule=EDGES_RULE,
                  edges=[float(e) for e in edges], series=series, figure="")
    return _with_figure(chart)


def bar(output: pd.DataFrame, column: str, *, input: pd.DataFrame | None = None) -> Chart:  # noqa: A002
    """A bar chart of *column*'s values: counts over every row, the ``MAX_BARS`` largest and the rest as one
    "other". With *input*, both are counted on the same categories."""
    tables = _tables(output, input, [column])
    counted: dict[str, dict[tuple[str, str], int]] = {side: _value_counts(table[column]) for side, table in tables}
    seen: dict[tuple[str, str], tuple[int, int]] = {}
    for rank, side in enumerate(("output", "input")):
        for value, count in counted.get(side, {}).items():
            before = seen.get(value, (0, 0))
            seen[value] = (before[0] + (count if rank == 0 else 0), before[1] + (count if rank == 1 else 0))
    order = sorted(seen, key=lambda v: (-seen[v][0], -seen[v][1], v[1], v[0]))
    shown, folded = order[:MAX_BARS], order[MAX_BARS:]
    series = []
    for side, table in tables:
        counts = counted[side]
        missing = int(table[column].isna().sum())
        series.append(ChartSeries(table=side, rows=len(table), missing=missing, left_out=missing,
                                  counts=[counts.get(v, 0) for v in shown],
                                  other=sum(counts.get(v, 0) for v in folded)))
    note = "Exact: counts over every row" + (f"; {len(folded)} smaller categories as one 'other'" if folded else "")
    rule = (f"each value's rows, the {MAX_BARS} largest by the output's count (then the input's, then the value) "
            "and the rest as one 'other'; a missing value is counted apart, and two values with the same text "
            "(a number and a text) are named with their kind")
    chart = Chart(kind="bar", columns=[column], how="exact", note=note + _left_out_words(series), rule=rule,
                  categories=_labels(shown, order, [other_label(len(folded))] if folded else []),
                  folded=len(folded), series=series, figure="")
    return _with_figure(chart)


def _value_counts(column: pd.Series) -> dict[tuple[str, str], int]:
    counts: dict[tuple[str, str], int] = {}
    present = column.dropna()
    if present.dtype == object:
        # Values of several types: pandas would count 1, 1.0 and True as one value, as Python's equality has it.
        for value in present.tolist():
            key = _category(value)
            counts[key] = counts.get(key, 0) + 1
        return counts
    for value, count in present.value_counts(sort=False).items():
        name = _category(value)
        counts[name] = counts.get(name, 0) + int(count)
    return counts


def line(output: pd.DataFrame, x: str, columns: list[str], *, input: pd.DataFrame | None = None) -> Chart:  # noqa: A002
    """A line of each of *columns* (numbers) against *x* (a time or another ordered column), in *x*'s order,
    every point up to ``LINE_POINTS`` a series and thinned beyond it."""
    import numpy as np

    if not columns:
        raise ValueError(f"a line needs one or more numbers to draw against {x!r}")
    tables = _tables(output, input, [x, *columns])
    for side, table in tables:
        for name in columns:
            if not _is_number(table[name]):
                raise ValueError(f"a line draws numbers; column {name!r} of the {side} is {_type_word(table[name])}")
        if not (_is_time(table[x]) or _is_number(table[x]) or _is_ordered(table[x])):
            raise ValueError(f"a line needs a time, a number or an ordered category to draw against; column {x!r} "
                             f"of the {side} is {_type_word(table[x])}")
    if len({_type_word(table[x]) for _, table in tables}) > 1:
        raise ValueError(f"the input and the output can't share an axis: column {x!r} is "
                         + " and ".join(f"{_type_word(table[x])} in the {side}" for side, table in tables))
    series = []
    thinned = False
    for side, table in tables:
        ordered = table[[x, *columns]].dropna(subset=[x])
        if _is_number(ordered[x]):
            keep = np.isfinite(ordered[x].to_numpy(dtype="float64"))
            ordered = ordered[keep]
        ordered = ordered.sort_values(x, kind="stable")
        for name in columns:
            values = ordered[name].to_numpy(dtype="float64", na_value=np.nan)
            present = np.isfinite(values)
            xs, ys = ordered[x][present], values[present]
            kept = _thin(ys)
            thinned = thinned or kept.size < ys.size
            missing = int(table[x].isna().sum() + (table[name].isna() & table[x].notna()).sum())
            series.append(ChartSeries(table=side, rows=len(table), missing=missing, left_out=len(table) - ys.size,
                                      column=name, x=_cells(xs.iloc[kept]), y=[float(v) for v in ys[kept]],
                                      shown=int(kept.size), of=int(ys.size)))
    if thinned:
        both = len({s.table for s in series}) > 1
        each = "; ".join(f"{s.column}" + (f" ({s.table})" if both else "")
                         + (f" {s.shown:,} of {s.of:,} points" if (s.shown or 0) < (s.of or 0) else " every point")
                         for s in series)
        note = (f"Thinned: a series of more than {LINE_POINTS:,} points keeps each stretch's lowest and highest "
                f"points, so peaks and dips survive: {each}")
    else:
        note = "Exact: every point"
    rule = (f"in the order of {x!r}; a series of more than {LINE_POINTS:,} points is cut into {LINE_POINTS // 2:,} "
            "equal stretches of rows, and each keeps its lowest and highest point")
    chart = Chart(kind="line", columns=[x, *columns], how="thinned" if thinned else "exact",
                  note=note + _left_out_words(series), rule=rule, cap=LINE_POINTS, series=series, figure="")
    # An ordered category is drawn in its own order, every category in place, whichever side has it.
    order = _category_order(tables, x)
    return _with_figure(chart, x_order=order)


def _category_order(tables: Sequence[tuple[str, pd.DataFrame]], x: str) -> list[str] | None:
    """The order of an ordered category *x* over every table, as the figure's axis shows it; None otherwise.

    Each table's categories keep their own order, and a category one table lacks takes its place from the
    other (input ``low, high`` and output ``low, medium, high`` give ``low, medium, high``). Two tables that
    put the same categories in opposite orders can't share an axis, so that is refused."""
    if not all(_is_ordered(t[x]) for _, t in tables):
        return None
    orders = [(side, [str(c) for c in _cells(t[x].cat.categories.to_series())]) for side, t in tables]
    seen: list[str] = []
    after: dict[str, set[str]] = {}
    for _, order in orders:
        for i, text in enumerate(order):
            if text not in seen:
                seen.append(text)
            after.setdefault(text, set()).update(order[i + 1:])
    merged: list[str] = []
    left = list(seen)
    while left:
        # The first category, in order of first appearance, that no remaining category must come before.
        nxt = next((c for c in left if not any(c in after[o] for o in left if o != c)), None)
        if nxt is None:
            (a, first), (b, second) = orders[0], orders[1]
            clash = next((u, v) for i, u in enumerate(first) for v in first[i + 1:]
                         if v in second and u in second and second.index(v) < second.index(u))
            raise ValueError(f"column {x!r} orders its categories differently in the {a} ({clash[0]!r} before "
                             f"{clash[1]!r}) and the {b} ({clash[1]!r} before {clash[0]!r}), so they can't share "
                             "an axis")
        merged.append(nxt)
        left.remove(nxt)
    return merged


def _thin(values: np.ndarray) -> np.ndarray:
    """The positions of *values* a line keeps: all of them up to ``LINE_POINTS``; otherwise, of each of
    ``LINE_POINTS // 2`` equal stretches, its lowest and its highest, in order."""
    import numpy as np

    if values.size <= LINE_POINTS:
        return np.arange(values.size)
    kept: list[int] = []
    for stretch in np.array_split(np.arange(values.size), LINE_POINTS // 2):
        part = values[stretch]
        low, high = int(stretch[int(np.argmin(part))]), int(stretch[int(np.argmax(part))])
        kept.extend(sorted({low, high}))
    return np.array(kept, dtype="int64")


def scatter(output: pd.DataFrame, x: str, y: str, *, input: pd.DataFrame | None = None) -> Chart:  # noqa: A002
    """A scatter of numbers *y* against *x*: every row up to ``SCATTER_POINTS``, otherwise a reproducible
    random sample of that many."""
    import numpy as np

    tables = _tables(output, input, [x, y])
    for side, table in tables:
        for name in (x, y):
            if not _is_number(table[name]):
                raise ValueError(f"a scatter needs two numbers; column {name!r} of the {side} is "
                                 f"{_type_word(table[name])}")
    series = []
    sampled = False
    for side, table in tables:
        xs = table[x].to_numpy(dtype="float64", na_value=np.nan)
        ys = table[y].to_numpy(dtype="float64", na_value=np.nan)
        both = np.isfinite(xs) & np.isfinite(ys)
        xs, ys = xs[both], ys[both]
        if xs.size > SCATTER_POINTS:
            sampled = True
            kept = np.sort(np.random.default_rng(SEED).choice(xs.size, SCATTER_POINTS, replace=False))
        else:
            kept = np.arange(xs.size)
        missing = int((table[x].isna() | table[y].isna()).sum())
        series.append(ChartSeries(table=side, rows=len(table), missing=missing, left_out=len(table) - xs.size,
                                  x=[float(v) for v in xs[kept]], y=[float(v) for v in ys[kept]],
                                  shown=int(kept.size), of=int(xs.size)))
    if sampled:
        note = "; ".join((f"Sample of {s.shown:,} of {s.of:,} rows" if (s.shown or 0) < (s.of or 0)
                          else f"Every row, {s.of:,}") + (f" ({s.table})" if len(series) > 1 else "")
                         for s in series)
    else:
        note = "Exact: every row"
    rule = (f"every row with both numbers, up to {SCATTER_POINTS:,}; beyond that a random sample of "
            f"{SCATTER_POINTS:,} (seed {SEED}, so the same rows each time), in the table's order")
    chart = Chart(kind="scatter", columns=[x, y], how="sampled" if sampled else "exact",
                  note=note + _left_out_words(series), rule=rule, cap=SCATTER_POINTS, series=series, figure="")
    return _with_figure(chart)


def _tables(output: pd.DataFrame, input: pd.DataFrame | None, columns: list[str]) -> list[tuple[Side, pd.DataFrame]]:  # noqa: A002
    _require_columns(output, columns, "the output")
    if input is None:
        return [("output", output)]
    _require_columns(input, columns, "the input")
    return [("input", input), ("output", output)]


def _left_out_words(series: list[ChartSeries]) -> str:
    out = [f"{s.left_out:,} row{'' if s.left_out == 1 else 's'}" + (f" of the {s.table}" if len(series) > 1 else "")
           for s in series if s.left_out and s.column is None]
    by_column = [f"{s.left_out:,} of {s.column}" + (f" ({s.table})" if len({t.table for t in series}) > 1 else "")
                 for s in series if s.left_out and s.column is not None]
    words = out + by_column
    return f"; left out, missing or not finite: {', '.join(words)}" if words else ""


# ── One chart from columns ──────────────────────────────────────────────────────────────────────────────


def chart_table(table: pd.DataFrame, columns: list[str], *, kind: ChartKind | None = None,
                input: pd.DataFrame | None = None, where: str = "the table",  # noqa: A002
                ) -> tuple[Chart, ChartKind | None]:
    """A chart of *columns* of any *table* (and *input* beside it), of *kind* or the suggested one; and the
    suggested kind. ``ValueError`` in words when no kind fits, or the one asked for doesn't, or plotly isn't
    installed."""
    _require_plotly()
    suggested = suggest(table, columns, where=where)
    chosen = kind or suggested
    if chosen is None:
        described = ", ".join(f"{c!r} ({_type_word(table[c])})" for c in columns)
        raise ValueError(f"no chart is suggested for {described}: one number gives a histogram, one category a "
                         "bar, a time and numbers a line, two numbers a scatter. Ask for a kind with --kind")
    if chosen not in KINDS:
        raise ValueError(f"{chosen!r} is no kind of chart (the kinds: {', '.join(KINDS)})")
    if chosen in ("histogram", "bar") and len(columns) != 1:
        raise ValueError(f"a {chosen} is of one column; {len(columns)} were named")
    if chosen == "scatter" and len(columns) != 2:
        raise ValueError(f"a scatter is of two columns; {len(columns)} were named")
    if chosen == "line" and len(columns) < 2:
        raise ValueError("a line needs a time or ordered column and one or more numbers")
    if chosen == "histogram":
        return histogram(table, columns[0], input=input), suggested
    if chosen == "bar":
        return bar(table, columns[0], input=input), suggested
    if chosen == "scatter":
        return scatter(table, columns[0], columns[1], input=input), suggested
    times = [c for c in columns if _is_time(table[c])]
    x = times[0] if len(times) == 1 else columns[0]
    return line(table, x, [c for c in columns if c != x], input=input), suggested


def chart_step(recipe: str, step: str, columns: list[str], *, kind: ChartKind | None = None,
               with_input: bool = False, root: Path | None = None) -> StepChart:
    """A chart of *columns* of what *step* of *recipe* made in its newest successful run; with *with_input*,
    its input drawn beside it (the step must read one table, which must be the one the run read). Reads the
    run's record and the stored tables; runs nothing."""
    from latris.operations import recipes, step_view
    from latris.repo.project import require_project

    paths = require_project(root)
    found = recipes.get_recipe(recipe, paths.root)
    wanted = step_view._step(found, step)
    runs = recipes.list_runs(root=paths.root)
    run, _ = step_view._newest_run(runs, found, wanted)
    recipes._require_table_libraries()
    _require_plotly()
    try:
        output = step_view._plain(step_view._stored(paths, run.stored_as or ""))
    except (LookupError, ValueError) as exc:
        raise ValueError(f"the output of step {wanted.name!r} can't be charted: {exc}. Run the recipe again "
                         f"(latris data run {found.name})") from None
    before = None
    argument = None
    if with_input:
        if len(run.inputs) != 1:
            raise ValueError(f"step {wanted.name!r} reads {len(run.inputs)} tables; an input is drawn beside the "
                             "output only for a step that reads one")
        [(argument, fingerprint)] = run.inputs.items()
        source = wanted.inputs.get(argument)
        if source is None:
            raise ValueError(f"the recipe no longer says where {argument!r} comes from")
        table, why = step_view._input_table(paths, found, runs, source, fingerprint)
        if table is None:
            raise ValueError(f"the input {argument!r} can't be drawn: {why}")
        before = step_view._plain(table)
    chart, suggested = chart_table(output, columns, kind=kind, input=before, where="the output")
    return StepChart(recipe=found.name, step=wanted.name, run_id=run.id, ran_at=run.started_at,
                     suggested=suggested, input=argument, chart=chart)


def own_step_chart(recipe: str, step: str, *, root: Path | None = None) -> StepChart:
    """*step*'s own chart, as its chart function drew it of the step's run as the project stands (the run a
    ``data run`` would reuse now; the step's newest successful run when the step would run again), in the
    answer a standard chart has (``Chart.kind`` is ``own``). Reads the records and the stored figure; runs
    nothing.
    Refused, saying why, when there is no such figure: no chart named, not drawn yet, or the drawing failed."""
    from latris.operations import recipes, step_charts, step_view  # noqa: F811
    from latris.repo.project import require_project

    paths = require_project(root)
    found = recipes.get_recipe(recipe, paths.root)
    wanted = step_view._step(found, step)
    run, _ = step_view._newest_run(recipes.list_runs(root=paths.root), found, wanted)
    # The run the recipe would reuse now, where there is one: it is the newest run unless the step's code or
    # data went back to what an earlier run had, and it says which of the drawings the last run left standing.
    standing = recipes.standing_run(found, wanted, paths)
    if standing is not None and not (standing.output and standing.output_type in (None, "table")):
        standing = None
    run = standing or run
    drawing, figure = step_charts.own_chart(paths, found, wanted, run, standing=standing is not None)
    assert drawing.size is not None
    note = f"drawn by the step's own chart, {drawing.chart}, on {drawing.started_at:%Y-%m-%d %H:%M} UTC"
    chart = Chart(kind="own", columns=[], how="exact", note=note,
                  rule="The step's own chart function drew this figure; Latris boiled nothing down.", series=[],
                  figure=figure)
    return StepChart(recipe=found.name, step=wanted.name, run_id=run.id, ran_at=run.started_at, chart=chart,
                     own=step_charts.OwnChart(chart=drawing.chart, chart_run_id=drawing.id,
                                              drawn_at=drawing.started_at, size=drawing.size))


def _require_plotly() -> None:
    import importlib.util

    if importlib.util.find_spec("plotly") is None:
        raise ValueError("a chart needs plotly, which isn't installed here: pip install 'latris[data]'")


# ── The figure ──────────────────────────────────────────────────────────────────────────────────────────


def _with_figure(chart: Chart, *, x_order: list[str] | None = None) -> Chart:
    """*chart* with its Plotly figure, built from its numbers alone. A figure plotly can't build is refused
    saying so, with plotly's own reason, rather than failing with whatever plotly raised."""
    try:
        figure = _figure(chart, x_order)
    except Exception as exc:  # anything plotly raises, a warning made an error included
        import plotly

        raise ValueError(f"the {chart.kind} of {', '.join(chart.columns)} was worked out, but plotly "
                         f"{plotly.__version__} couldn't build its figure: {type(exc).__name__}: {exc}") from exc
    return chart.model_copy(update={"figure": figure})


def _figure(chart: Chart, x_order: list[str] | None = None) -> str:
    """Plotly's JSON for *chart*'s figure."""
    import plotly.graph_objects as go

    together = len({s.table for s in chart.series}) > 1
    traces: list[Any] = []
    for s in chart.series:
        grey = {"color": INPUT_COLOUR} if s.table == "input" else {}
        name = s.table if together else (s.column or chart.columns[-1])
        if chart.kind == "histogram":
            edges = chart.edges or []
            centres = [(a + b) / 2 for a, b in zip(edges, edges[1:], strict=False)]
            widths = [b - a for a, b in zip(edges, edges[1:], strict=False)]
            traces.append(go.Bar(x=centres, y=s.counts, width=widths, name=name, marker=grey,
                                 opacity=0.6 if together else None))
        elif chart.kind == "bar":
            labels = [*(chart.categories or []), *([other_label(chart.folded)] if chart.folded else [])]
            counts = [*(s.counts or []), *([s.other] if chart.folded else [])]
            traces.append(go.Bar(x=labels, y=counts, name=name, marker=grey))
        elif chart.kind == "line":
            label = f"{s.column} ({s.table})" if len({t.table for t in chart.series}) > 1 else s.column
            # Against an ordered category the axis is the categories' names, as the axis lists them.
            xs = s.x if x_order is None else [str(v) for v in s.x or []]
            traces.append(go.Scatter(x=xs, y=s.y, mode="lines", name=label, line=grey))
        else:
            traces.append(go.Scatter(x=s.x, y=s.y, mode="markers", name=name, marker=grey))
    if x_order is not None:
        # Every category on the axis, in its order, though no point falls in it: an invisible trace holds them.
        traces.append(go.Scatter(x=list(x_order), y=[None] * len(x_order), mode="markers", showlegend=False,
                                 hoverinfo="skip", marker={"opacity": 0}, name="categories"))
    figure = go.Figure(traces)
    x_title, y_title = _axis_titles(chart)
    figure.update_layout(
        template=go.layout.Template(),  # no look of its own: an app gives it one
        xaxis={"title": {"text": x_title}}, yaxis={"title": {"text": y_title}},
        showlegend=together or (chart.kind == "line" and len(chart.columns) > 2),
        annotations=[{"text": chart.note, "xref": "paper", "yref": "paper", "x": 0, "y": 1.08,
                      "xanchor": "left", "showarrow": False}],
    )
    if chart.kind == "histogram":
        figure.update_layout(bargap=0, barmode="overlay")
    elif chart.kind == "bar" and together:
        figure.update_layout(barmode="group")
    if x_order is not None:
        figure.update_xaxes(type="category", categoryorder="array", categoryarray=x_order)
    return figure.to_json()


def _axis_titles(chart: Chart) -> tuple[str, str]:
    if chart.kind == "histogram":
        return chart.columns[0], "rows"
    if chart.kind == "bar":
        return chart.columns[0], "rows"
    if chart.kind == "line":
        return chart.columns[0], ", ".join(chart.columns[1:])
    return chart.columns[0], chart.columns[1]
