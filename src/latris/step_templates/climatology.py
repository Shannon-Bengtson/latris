"""Step template: the daily climatology of a grid, by month and day over stated baseline years."""

from __future__ import annotations

import typing

TEMPLATE = "climatology"
VERSION = 1

# --- shared: the same in every grid template (tests/step_templates check it) ---

# The calendars in which Latris hands a time coordinate over as dates (docs: "Gridded Data" → "Calendars").
_STANDARD = ("standard", "gregorian", "proleptic_gregorian")


def _grid(value: typing.Any, argument: str) -> None:
    """Refuse anything that isn't a grid (an xarray Dataset)."""
    if not (hasattr(value, "data_vars") and hasattr(value, "dims")):
        raise ValueError(f"Give {argument} as a grid (an xarray Dataset): got a {type(value).__name__}.")


def _times(grid: typing.Any, time: str, argument: str) -> typing.Any:
    """The time coordinate, refused unless it is dates in the standard calendar, each once."""
    if time not in grid.dims or time not in grid.coords:
        raise ValueError(f"{argument} has no time dimension {time!r} with a coordinate (its dimensions: "
                         f"{sorted(map(str, grid.dims))}). Give time: the name of its time dimension.")
    times = grid[time]
    calendar = times.encoding.get("calendar") or times.attrs.get("calendar")
    if times.dtype.kind != "M" or (calendar is not None and str(calendar).lower() not in _STANDARD):
        raise ValueError(f"{argument}'s time coordinate {time!r} isn't dates in the standard calendar (its "
                         f"calendar: {calendar or 'not given'}). This template supports the standard calendar "
                         "only: a 360_day or noleap calendar is refused, not converted.")
    if bool(times.isnull().any()):
        raise ValueError(f"{argument}'s time coordinate {time!r} has a missing date.")
    if bool(times.to_index().duplicated().any()):
        raise ValueError(f"{argument}'s time coordinate {time!r} holds a date more than once.")
    return times


def _variables(grid: typing.Any, variables: typing.Any, time: str) -> list[str]:
    """The variables to work on: those named, or every variable of numbers along time."""
    def numbers_along_time(name: str) -> bool:
        return time in grid[name].dims and grid[name].dtype.kind in "iuf"

    if variables is None:
        names = [str(n) for n in grid.data_vars if numbers_along_time(str(n))]
        if not names:
            raise ValueError(f"The grid has no variable of numbers along {time!r}. Give variables: the names of "
                             "the variables to work on.")
        return names
    if not isinstance(variables, list) or not variables or not all(isinstance(v, str) for v in variables):
        raise ValueError("Give variables as a list of the names of the grid's variables, as in [tas].")
    for name in variables:
        if name not in grid.data_vars:
            raise ValueError(f"The grid has no variable {name!r} (its variables: "
                             f"{sorted(map(str, grid.data_vars))}).")
        if not numbers_along_time(name):
            raise ValueError(f"The variable {name!r} isn't numbers along {time!r}.")
    return list(variables)


# --- end shared ---


def climatology(
    field: typing.Any,
    *,
    first_year: int | None = None,
    last_year: int | None = None,
    variables: list[str] | None = None,
    time: str = "time",
    leap_day: typing.Literal["own", "with-28-february", "remove"] = "own",
) -> typing.Any:
    """The mean of each variable on each calendar day, by month and day, over the baseline years from
    ``first_year`` to ``last_year``, at every cell.

    Choices made: days are matched by month and day, never by day of the year, so 1 March is 1 March in a
    leap year and in any other. What happens to 29 February is ``leap_day``: ``own`` (its own day, the
    mean of the baseline's 29 Februaries; refused when the baseline has none), ``with-28-february``
    (counted as 28 February) or ``remove`` (left out, so the climatology has no 29 February). Every time
    value in the baseline counts once, so values several times a day all count towards their day. A
    missing value is left out of its cell's mean; a cell missing on every baseline date of a day is
    missing. The time coordinate must be dates in the standard calendar: any other calendar is refused,
    not converted. A baseline year with no date in the field is refused, as is a date held twice. Nothing
    is computed here: a lazy field gives a lazy climatology, in one piece along ``month_day``.

    The result has the dimension ``month_day`` in place of time, numbered as the month times 100 plus the
    day (101 for 1 January, 229 for 29 February, 1231 for 31 December), with the coordinates ``month``
    and ``day`` beside it, and the other dimensions as the field has them. It holds the variables worked
    on, each keeping its attributes (its units are the field's), and says its baseline and its
    ``leap_day`` in the attribute ``climatology``. A calendar day the baseline has no date on isn't in it.

    Settings:

    - ``first_year`` (required): the first year of the baseline, as in 1991.
    - ``last_year`` (required): the last year of the baseline, as in 2020; included.
    - ``variables``: the variables to average, as a list; every variable of numbers along time when left out.
    - ``time``: the name of the time dimension.
    - ``leap_day``: what is done with 29 February: its own day, counted as 28 February, or left out.
    """
    if first_year is None:
        raise ValueError("Give first_year: the first year of the baseline, as a whole number.")
    if last_year is None:
        raise ValueError("Give last_year: the last year of the baseline, as a whole number.")
    for name, year in (("first_year", first_year), ("last_year", last_year)):
        if isinstance(year, bool) or not isinstance(year, int):
            raise ValueError(f"Give {name} as a whole number, as in 1991: got {year!r}.")
    if first_year > last_year:
        raise ValueError(f"first_year ({first_year}) can't be after last_year ({last_year}).")
    if leap_day not in ("own", "with-28-february", "remove"):
        raise ValueError(f"Give leap_day as own, with-28-february or remove: got {leap_day!r}.")
    if not isinstance(time, str) or not time:
        raise ValueError("Give time as the name of the time dimension.")
    _grid(field, "field")
    times = _times(field, time, "field")
    names = _variables(field, variables, time)

    years = times.dt.year
    absent = sorted(set(range(first_year, last_year + 1)) - {int(y) for y in years.values})
    if absent:
        raise ValueError(f"The field has no date in the baseline year(s) {absent[:5]}: a climatology over "
                         f"{first_year} to {last_year} needs every one of them.")
    base = field[names].isel({time: ((years >= first_year) & (years <= last_year)).values})
    key = (base[time].dt.month * 100 + base[time].dt.day).rename("month_day")
    if leap_day == "own" and not bool((key == 229).any()):
        raise ValueError(f"The baseline {first_year} to {last_year} has no 29 February to make its own day from: "
                         "give leap_day=with-28-february or leap_day=remove.")
    if leap_day == "with-28-february":
        key = key.where(key != 229, 228)
    elif leap_day == "remove":
        kept = (key != 229).values
        base, key = base.isel({time: kept}), key.isel({time: kept})
    out = base.groupby(key).mean(time, keep_attrs=True)
    if out.chunks:  # a lazy field: one piece along month_day, not one for each calendar day
        out = out.chunk({"month_day": -1})
    out = out.assign_coords(month=("month_day", out["month_day"].values // 100),
                            day=("month_day", out["month_day"].values % 100))
    out.attrs = {**field.attrs, "climatology": f"daily mean by month and day over {first_year} to {last_year}; "
                                               f"29 February: {leap_day}"}
    return out
