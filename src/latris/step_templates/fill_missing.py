"""Step template ``fill_missing``: fill missing values from the nearest earlier (or later) row of the group.

Shipped by Latris (``latris.step_templates``); it imports nothing from Latris, so a copy in a project
runs with pandas alone.
"""

from __future__ import annotations

import numbers
import typing

import pandas as pd

TEMPLATE = "fill_missing"
VERSION = 2

_Column = str  # a setting that names a column of the table

_METHODS = ("forward", "backward")


def fill_missing(
    table,
    *,
    column: _Column | None = None,
    order: _Column | None = None,
    by: _Column | list[_Column] | None = None,
    method: typing.Literal["forward", "backward"] | None = None,
    limit: int | None = None,
    every: float | str | None = None,
    gaps: typing.Literal["refuse", "by-position"] = "refuse",
    into: str | None = None,
    overwrite: bool = False,
):
    """Fill each missing value of ``column`` with the nearest value present before it (or after it) in its group.

    - ``method`` (required): ``"forward"`` carries the last value present forward to later rows;
      ``"backward"`` carries the next value present back to earlier rows.
    - Rows are put in sequence by ``order`` (required) within each group of ``by`` (optional: one
      column or a list). A value is never carried from another group: a missing value with none
      before it (forward) or after it (backward) in its group stays missing.
    - ``limit`` (optional) is how far a value may be carried, in steps. Without it, a value is carried
      any distance within its group.
    - With ``every`` (the spacing of ``order``: a number, or a pandas offset such as ``"1D"`` for
      dates), a step is ``every``: with ``limit``, a value is carried at most ``limit × every``, and a
      gap in the group counts towards that distance. Rows are never added for a gap.
    - Without ``every``, a step is one row of the group. A group whose ``order`` isn't evenly spaced
      is refused; ``gaps="by-position"`` says counting rows is intended and accepts it.
    - Only missing values are filled; values present are never changed.
    - The filled values go in the column ``into``; without it, ``column`` itself is filled in the
      output. Another column already in the table is refused as ``into`` unless ``overwrite=True``.
    - Two rows with the same group and ``order``, or a row with no value there, are refused.
    - The input is not changed; the output has its rows in the same order, with its index.

    Settings:

    - ``column`` (required): the column whose missing values to fill.
    - ``order`` (required): the column that puts the rows in sequence: a date or a number.
    - ``by``: the column, or columns, naming a group (such as a station); a value never comes from another
      group.
    - ``method`` (required): ``forward`` carries the last value present to later rows; ``backward`` carries the
      next one to earlier rows.
    - ``limit``: how far a value may be carried, in steps; any distance within its group when not given.
    - ``every``: the spacing of ``order``: a number, or a pandas offset such as ``1D`` for dates; without it a
      step is one row of the group.
    - ``gaps``: without ``every``, what to do with a group that isn't evenly spaced: ``refuse`` it, or
      ``by-position`` to count rows all the same.
    - ``into``: the name of the column the result goes in; ``column`` itself is filled when not given.
    - ``overwrite``: true to write over another column that already has the result's name.
    """
    name = TEMPLATE
    if column is None:
        raise ValueError(f"{name}: give column=, the column whose missing values to fill")
    if method not in _METHODS:
        raise ValueError(f"{name}: give method=, one of {list(_METHODS)} (got {method!r})")
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, numbers.Integral) or limit < 1):
        raise ValueError(f"{name}: limit= must be a whole number of steps, 1 or more, or not given (got {limit!r})")
    groups = _check(table, [column], order, by, every, gaps, name)
    _refuse_existing(table, column if into is None else into, column, overwrite, name)
    sign = 1 if method == "forward" else -1
    if limit is None:
        keys = [*groups, order]
        work = table[[*keys, column]].reset_index(drop=True)
        ordered = work.sort_values(keys, kind="mergesort")
        if sign < 0:
            ordered = ordered.iloc[::-1]
        carried = _by_group(ordered, groups, column).ffill()
        filled = carried.sort_index().set_axis(table.index)
    else:
        filled = table[column].reset_index(drop=True)
        for k in range(1, int(limit) + 1):
            nearer = _back(table, column, order, groups, every, sign * k).reset_index(drop=True)
            filled = filled.where(filled.notna(), nearer)
        filled = filled.set_axis(table.index)
    result = table.copy()
    result[into if into is not None else column] = filled
    return result


# --- shared: the same in every order-dependent template (tests/step_templates check it) ---

_GAPS = ("refuse", "by-position")


def _as_list(by, name):
    """``by`` as a list of column names: none, one, or several (a list or a tuple of them)."""
    if by is None:
        return []
    if isinstance(by, (list, tuple)):
        return list(by)
    if pd.api.types.is_scalar(by):
        return [by]
    raise ValueError(f"{name}: by= must be a column's name or a list of them (got {by!r})")


def _check(table, columns, order, by, every, gaps, name):
    """Refuse a table or settings the template can't answer correctly; return the group columns."""
    if not isinstance(table, pd.DataFrame):
        raise ValueError(f"{name}: the data must be a pandas DataFrame, got {type(table).__name__}")
    if order is None:
        raise ValueError(f"{name}: give order=, the column that puts the rows in sequence (a date or a number)")
    groups = _as_list(by, name)
    for col in [*columns, order, *groups]:
        if col not in table.columns:
            raise ValueError(f"{name}: there is no column {col!r}; the columns are {list(table.columns)}")
    keys = [*groups, order]
    for col in columns:
        if col in keys:
            raise ValueError(f"{name}: {col!r} is the order or a group column; give another column")
    if len(set(keys)) != len(keys):
        raise ValueError(f"{name}: order= and by= name the same column twice: {keys}")
    if gaps not in _GAPS:
        raise ValueError(f"{name}: gaps= must be one of {list(_GAPS)} (got {gaps!r})")
    if every is not None and gaps != "refuse":
        raise ValueError(f"{name}: gaps= applies only without every=: with every=, a missing step is always a gap")
    blank = table[keys].isna().any(axis=1)
    if blank.any():
        raise ValueError(f"{name}: {int(blank.sum())} row(s) have no value in {keys}; every row needs one")
    twice = table.duplicated(subset=keys, keep=False)
    if twice.any():
        example = table.loc[twice, keys].iloc[0].to_dict()
        raise ValueError(f"{name}: {int(twice.sum())} rows share their {keys} (one is {example}); each must be one row")
    if every is not None:
        _check_finite(table[order], order, name)
        wide = _wide(table[order])
        _tolerance(wide, _step(wide, every, 1, order, name), name)
        _check_anchored(table[order], every, order, name)
    elif gaps == "refuse":
        _check_even(table, order, groups, name)
    return groups


def _step(values, every, count, order, name):
    """``count × every`` in the units of the ``order`` column, refusing an ``every`` that doesn't fit it."""
    if pd.api.types.is_datetime64_any_dtype(values):
        try:
            offset = pd.tseries.frequencies.to_offset(every)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"{name}: every= must be a pandas offset for the date column {order!r}, such as '1D' "
                f"or '1MS' (got {every!r})"
            ) from exc
        if offset.n <= 0:
            raise ValueError(f"{name}: every= must be a positive spacing (got {every!r})")
        return offset * count
    if pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(values):
        if isinstance(every, bool) or not isinstance(every, numbers.Real) or not 0 < every < float("inf"):
            raise ValueError(
                f"{name}: every= must be a positive, finite number for the number column {order!r} (got {every!r})"
            )
        return every * count
    raise ValueError(f"{name}: every= needs an order column of dates or numbers; {order!r} holds {values.dtype}")


def _check_finite(values, order, name):
    """Refuse an ``order`` column holding infinity: nothing is a step from it, and beside it every
    other spacing looks like none."""
    if pd.api.types.is_float_dtype(values) and values.isin([float("inf"), float("-inf")]).any():
        raise ValueError(
            f"{name}: {order!r} holds an infinite value, which nothing can be a step from; remove those "
            "rows, or give gaps='by-position' to count rows"
        )


def _check_anchored(values, every, order, name):
    """Refuse dates that don't sit where ``every`` steps to: with every='1MS' (month starts), a step
    back from 15 February is 1 February, never 15 January, so every row would follow a gap."""
    if not pd.api.types.is_datetime64_any_dtype(values):
        return
    offset = pd.tseries.frequencies.to_offset(every)
    off = values[~values.map(offset.is_on_offset)]
    if len(off):
        raise ValueError(
            f"{name}: {len(off)} date(s) in {order!r} don't fall on every={every!r} (the first is "
            f"{off.iloc[0]}), so no row would be a step from another; give a spacing the dates sit on, "
            "or gaps='by-position' to count rows"
        )


def _check_even(table, order, groups, name):
    """Refuse a group whose ``order`` isn't evenly spaced (only asked when ``every`` isn't given)."""
    values = table[order]
    numeric = pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(values)
    if not (numeric or pd.api.types.is_datetime64_any_dtype(values)):
        raise ValueError(
            f"{name}: {order!r} holds {values.dtype}, so its spacing can't be checked; give "
            "gaps='by-position' to count rows"
        )
    _check_finite(values, order, name)
    if pd.api.types.is_integer_dtype(values) and len(values):
        # Whole numbers so far apart that subtracting them wraps round can't have their spacing
        # checked: -2**63, -1 and 2**63 - 2 would pass for evenly spaced.
        low, high = int(values.min()), int(values.max())
        if high >= 2**62 or low <= -(2**62):
            raise ValueError(
                f"{name}: the numbers in {order!r} reach {high if high >= 2**62 else low}, too large for their "
                "spacing to be checked; subtract a starting value from the column, give every= (the spacing), "
                "or gaps='by-position' to count rows"
            )
    ordered = table[[*groups, order]].reset_index(drop=True)  # by position: a table's index may repeat
    ordered[order] = values = _wide(ordered[order])
    ordered = ordered.sort_values([*groups, order], kind="mergesort")
    keys = [ordered[g] for g in groups] if groups else [pd.Series(0, index=ordered.index)]
    if pd.api.types.is_integer_dtype(values):
        # Whole numbers are subtracted as whole numbers: as floating-point numbers, those past 2**53
        # lose their last digits and uneven spacing would pass for even.
        grouped = _by_group(ordered, groups, order)
        steps = (ordered[order] - grouped.shift(1, fill_value=0))[grouped.cumcount() > 0]
        spread = steps.groupby([k[steps.index] for k in keys], sort=False).agg(lambda s: s.max() - s.min())
        uneven = spread[spread != 0]
    else:
        try:
            steps = _by_group(ordered, groups, order).diff()
            spread = steps.groupby(keys, sort=False).agg(lambda s: s.max() - s.min())
        except OverflowError as exc:
            # Dates further apart than a length of time can be held in (about 292 years, for dates
            # kept to the nanosecond).
            raise ValueError(
                f"{name}: the dates in {order!r} are too far apart for their spacing to be checked; give "
                "every= (the spacing), or gaps='by-position' to count rows"
            ) from exc
        tolerance = _tolerance(values, steps.abs().min() if numeric else None, name)
        wide = spread.notna() & (spread != spread * 0) if tolerance is None else spread > tolerance
        uneven = spread[wide]
    if len(uneven):
        where = f" in group {uneven.index[0]!r}" if groups else ""
        raise ValueError(
            f"{name}: the rows{where} aren't evenly spaced in {order!r}, so a step of one row would span "
            "different lengths; give every= (the spacing, such as every='1D' or every=1) so that a "
            "missing one is a gap, or gaps='by-position' to count rows whatever their spacing"
        )


def _back(table, column, order, groups, every, count):
    """``column``'s value ``count`` steps earlier in each row's group (later when negative), in the
    table's row order and with its index; missing where the group has no such row."""
    if count == 0:
        # The row itself. Not looked up: adding nothing isn't always nothing (15 January plus no
        # month-starts is 1 February), and a row is always its own.
        return table[column].copy()
    keys = [*groups, order]
    work = table[[*keys, column]].reset_index(drop=True)
    work[order] = _wide(work[order])
    if every is None:
        ordered = work.sort_values(keys, kind="mergesort")
        values = _by_group(ordered, groups, column).shift(count).sort_index()
    else:
        one = _step(work[order], every, 1, order, "")
        earlier = work.copy()
        whole = _whole(work[order], one)
        if whole is None:
            earlier[order] = _add(earlier[order], _step(work[order], every, count, order, ""))
            # A date whose step on is past what dates hold is no row's earlier step. Nor is a whole
            # number in a floating-point column that a step takes to 2**53 or past it: such a column
            # holds none that large (they would not be matched exactly), and up there two times can
            # round to one.
            reached = earlier[order].notna()
            if pd.api.types.is_float_dtype(earlier[order]) and _tolerance(work[order], one, "") is None:
                reached &= earlier[order].abs() < 2**53
            earlier = earlier[reached]
        else:
            # Whole numbers stepping by a whole number are stepped exactly, whatever their size. A
            # time whose step on is past what the column's type holds is no row's earlier step:
            # adding would wrap round (2**62 + 2**62 is -2**63) onto another row's time, so those
            # rows are left out before the step is added.
            kind = earlier[order].dtype
            low, high = (0, 2**64 - 1) if kind == "uint64" else (-(2**63), 2**63 - 1)
            step = whole * count
            bound = high - step if step > 0 else low - step  # the last time a step from which still fits
            if not low <= bound <= high:
                earlier = earlier.iloc[:0]  # no time is within a step of the end
            else:
                bound = kind.type(bound)  # compared in the column's own type
                earlier = earlier[earlier[order] <= bound if step > 0 else earlier[order] >= bound]
            # Added as unsigned 64-bit numbers, which go round at 2**64: a step may be larger than a
            # signed number holds (from -2**63 to 2**63 - 1 is 2**64 - 1), and since the result fits
            # the column's type, going round and back gives exactly it.
            moved = earlier[order].to_numpy().astype("uint64") + step % 2**64
            earlier[order] = moved.astype(kind)
        tolerance = _tolerance(work[order], one, "")
        if tolerance is None:
            values = work[keys].merge(earlier, on=keys, how="left", validate="one_to_one")[column]
        else:
            # Numbers with fractions: 0.2 + 0.1 isn't exactly 0.3, so match the nearest row within
            # the tolerance instead of exactly.
            # merge_asof gives one row for each row on its left, in the left's order, so the
            # rows are put back by position; no helper column is added that a column of the
            # table could share a name with.
            left = work[keys].astype({order: "float64"}).sort_values(order, kind="mergesort")
            earlier = earlier.astype({order: "float64"})
            matched = pd.merge_asof(
                left,
                earlier.sort_values(order, kind="mergesort"),
                on=order,
                by=groups or None,
                tolerance=tolerance,
                direction="nearest",
            )
            values = matched[column].set_axis(left.index).sort_index()
    return values.set_axis(table.index)


def _add(times, step):
    """``times`` a ``step`` on. For dates, a missing date where the step passes the end of what the
    column's dates hold (dates kept to the nanosecond end in 2262): no row is there, which is an answer
    and not an error."""
    try:
        return times + step
    except (OverflowError, pd.errors.OutOfBoundsDatetime):
        if not pd.api.types.is_datetime64_any_dtype(times):
            raise

    def one(time):
        try:
            return (time + step).as_unit(times.dt.unit)
        except (OverflowError, pd.errors.OutOfBoundsDatetime):
            return pd.NaT

    return times.map(one).astype(times.dtype)


def _wide(values):
    """The ``order`` values at full width, for stepping: a narrow number type (float32, int8) can't hold
    a value plus a step, so 1,000,000 + 0.01 would stay 1,000,000 and 127 + 1 would wrap to -128. Dates
    and other types are returned as they are; the table's own column is never changed."""
    if pd.api.types.is_bool_dtype(values):
        return values
    if pd.api.types.is_float_dtype(values):
        return values.astype("float64")
    if pd.api.types.is_integer_dtype(values):
        # uint64 stays unsigned (half its range doesn't fit int64); pandas' own whole-number types
        # (Int64, UInt64) become numpy's, taken through ``view`` so that the type is the one pandas
        # can match rows on.
        kind = "uint64" if str(values.dtype).lower() == "uint64" else "int64"
        return pd.Series(values.to_numpy(dtype=kind).view(kind), index=values.index, name=values.name)
    return values


def _whole(values, step):
    """``step`` as a whole number when ``values`` are whole numbers (an integer column) and the step
    is one too: those are stepped and matched exactly, whatever their size. ``None`` otherwise."""
    if not pd.api.types.is_integer_dtype(values) or isinstance(step, bool) or not isinstance(step, numbers.Real):
        return None
    if isinstance(step, numbers.Integral):
        return int(step)
    step = float(step)
    return int(step) if step - step == 0 and step.is_integer() else None  # not for NaN or infinity


def _tolerance(values, step, name):
    """How far apart two values of the ``order`` column may be and still count as the same step, for
    one step of size ``step``.

    ``None`` (they must be equal) for dates and for whole numbers stepping by a whole number, which
    are exact: an integer column at any size, a column of floating-point numbers that are all whole
    below 2**53 (past it they can't hold every whole number). For numbers with fractions: a billionth
    of the largest value, so that rounding (0.2 + 0.1 is 0.30000000000000004) doesn't make a gap, and
    never more than a thousandth of the step, so
    that a missing step is never taken for one that is there however large the values are. Values
    so large beside the step that floating-point numbers can't tell one step from the next within
    that are refused."""
    if pd.api.types.is_datetime64_any_dtype(values) or step is None or pd.isna(step):
        return None
    if _whole(values, step) is not None:
        return None
    step = abs(float(step))
    # The largest size, from the two ends as floating-point numbers: the size of -2**63 doesn't fit
    # an int64, so taking sizes first would wrap it round.
    ends = [abs(float(end)) for end in (values.min(), values.max()) if not pd.isna(end)]
    largest = max(step, *ends)
    if bool((values % 1 == 0).all()) and step.is_integer() and largest < 2**53:
        return None
    limit = step * 1e-3
    if largest * 8 * 2.0**-52 > limit:
        raise ValueError(
            f"{name}: the order values reach {largest:g}, too large for steps of {step:g} to be told apart "
            "as floating-point numbers; subtract a starting value from the order column, or use whole "
            "numbers or dates"
        )
    return min(largest * 1e-9, limit)


def _same_step(expected, actual, tolerance):
    """Whether each ``expected`` value of ``order`` is ``actual`` (within ``tolerance``, when there is one)."""
    if tolerance is None:
        return expected == actual
    return (expected - actual).abs() <= tolerance


def _by_group(frame, groups, column):
    """``frame[column]`` grouped by the group columns, as one group when there are none."""
    keys = groups if groups else [pd.Series(0, index=frame.index)]
    return frame.groupby(keys, sort=False)[column]


def _gap_before(table, order, groups, every):
    """For each row (in the table's order), whether the step before it in its group is missing.

    Without ``every`` there are no gaps (a step is a row). A group's first row has none before it.
    """
    if every is None:
        return pd.Series(False, index=table.index)
    keys = [*groups, order]
    work = table[keys].reset_index(drop=True)
    work[order] = _wide(work[order])
    ordered = work.sort_values(keys, kind="mergesort")
    step = _step(work[order], every, 1, order, "")
    whole = _whole(work[order], step)
    if whole is not None:
        # Whole numbers: how far each row is past the one before it, exactly. Taken as unsigned
        # 64-bit numbers, which go round at 2**64, so the true distance (rows are in order, so it is
        # between 1 and 2**64 - 1) comes out whatever the column's type and however far apart they are.
        grouped = _by_group(ordered, groups, order)
        before = grouped.shift(1, fill_value=0).to_numpy().astype("uint64")
        apart = pd.Series(ordered[order].to_numpy().astype("uint64") - before, index=ordered.index)
        gap = (grouped.cumcount() > 0) & (apart != whole if whole < 2**64 else True)
        return gap.sort_index().set_axis(table.index)
    previous = _by_group(ordered, groups, order).shift(1)
    expected = _add(previous, step)
    gap = previous.notna() & ~_same_step(expected, ordered[order], _tolerance(work[order], step, ""))
    return gap.sort_index().set_axis(table.index)


def _numeric(table, column, name):
    """Refuse a column that doesn't hold numbers."""
    values = table[column]
    if not pd.api.types.is_numeric_dtype(values) or pd.api.types.is_bool_dtype(values):
        raise ValueError(f"{name}: {column!r} holds {values.dtype}, not numbers; convert it to numbers first")


def _refuse_existing(table, into, column, overwrite, name):
    """Refuse to replace a column already in the table, other than ``column`` itself, unless ``overwrite``."""
    if not isinstance(overwrite, bool):
        raise ValueError(f"{name}: overwrite= must be True or False (got {overwrite!r})")
    if into != column and into in table.columns and not overwrite:
        raise ValueError(
            f"{name}: the table already has a column {into!r}; give another into=, or overwrite=True to replace it"
        )


# --- end shared ---
