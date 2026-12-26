"""Step template: the anomaly of a grid from its daily climatology, matched by month and day."""

from __future__ import annotations

import typing

TEMPLATE = "anomaly"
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


_CHOICES = ("29-february", "28-february", "missing")


def _matched_days(times: typing.Any, have: set[int], leap_day: str) -> tuple[typing.Any, typing.Any]:
    """Each date's day of the climatology (its month times 100 plus its day), and which dates are a
    29 February; a date whose day the climatology (*have*) lacks is refused."""
    key = times.dt.month * 100 + times.dt.day
    leap = key == 229
    if leap_day == "29-february" and bool(leap.any()) and 229 not in have:
        raise ValueError("The field has a 29 February and the climatology none: give leap_day=28-february or "
                         "leap_day=missing.")
    if leap_day == "28-february":
        key = key.where(~leap, 228)
    elif leap_day == "missing" and bool(leap.any()):
        # A 29 February's anomaly is masked below, so it needs no day of the climatology: it is given a day
        # the climatology holds only so that the lookup finds one.
        if not have:
            raise ValueError("The climatology holds no day.")
        key = key.where(~leap, min(have))
    lacking = sorted({int(k) for k in key.values} - have)
    if lacking:
        days = ", ".join(f"{k // 100:02d}-{k % 100:02d}" for k in lacking[:5])
        raise ValueError(f"The climatology has no day for {len(lacking)} calendar day(s) of the field "
                         f"(month-day: {days}).")
    return key, leap


def anomaly(
    field: typing.Any,
    climatology: typing.Any,
    *,
    variables: list[str] | None = None,
    time: str = "time",
    leap_day: typing.Literal["29-february", "28-february", "missing"] = "29-february",
) -> typing.Any:
    """Each variable of the field minus its climatology on the same calendar day, matched by month and day,
    at every cell.

    Choices made: a date is matched to the climatology's day of the same month and day (its ``month_day``,
    the month times 100 plus the day, as the ``climatology`` template makes it), never by day of the
    year, so 1 March is matched to 1 March in a leap year and in any other. What a 29 February is matched
    to is ``leap_day``: ``29-february`` (the climatology's own 29 February; refused when it has none),
    ``28-february`` (the climatology's 28 February) or ``missing`` (its anomaly is missing). Any other
    date whose day the climatology lacks is refused, never left missing. The field and the climatology
    must have the same other dimensions with the same coordinates, and the climatology every variable
    worked on; anything else is refused, never aligned. The time coordinate must be dates in the standard
    calendar. A missing value, in the field or the climatology, gives a missing anomaly.

    The result is the field with each variable worked on replaced by its anomaly, on the field's
    dimensions in the field's order, keeping the variable's attributes (an anomaly is in the field's
    units); the field's other variables are as they were. Nothing is computed here: a lazy field gives a
    lazy anomaly.

    Settings:

    - ``variables``: the variables to take the anomaly of, as a list; every variable of numbers
      along time when left out.
    - ``time``: the name of the field's time dimension.
    - ``leap_day``: what a 29 February is matched to: the climatology's 29 February, its 28 February, or
      nothing (missing).
    """
    if leap_day not in _CHOICES:
        raise ValueError(f"Give leap_day as 29-february, 28-february or missing: got {leap_day!r}.")
    if not isinstance(time, str) or not time:
        raise ValueError("Give time as the name of the field's time dimension.")
    _grid(field, "field")
    _grid(climatology, "climatology")
    times = _times(field, time, "field")
    names = _variables(field, variables, time)
    if "month_day" not in climatology.dims or "month_day" not in climatology.coords:
        raise ValueError("climatology has no dimension month_day: give a daily climatology by month and day, "
                         "as the climatology template makes it.")
    for name in names:
        if name not in climatology.data_vars:
            raise ValueError(f"climatology has no variable {name!r} (its variables: "
                             f"{sorted(map(str, climatology.data_vars))}).")
        ours = [d for d in field[name].dims if d != time]
        theirs = [d for d in climatology[name].dims if d != "month_day"]
        if sorted(map(str, ours)) != sorted(map(str, theirs)):
            raise ValueError(f"{name!r} is on {ours} besides time in the field and on {theirs} besides month_day "
                             "in the climatology: they must be the same.")
        for d in ours:
            if field.sizes[d] != climatology.sizes[d] or (d in field.coords) != (d in climatology.coords) or (
                    d in field.coords and not field[d].equals(climatology[d])):
                raise ValueError(f"The field and the climatology differ along {d!r}: they must have the same "
                                 "coordinates there, and neither is aligned to the other.")

    key, leap = _matched_days(times, {int(k) for k in climatology["month_day"].values}, leap_day)

    out = field.copy()
    for name in names:
        matched = climatology[name].sel(month_day=key)
        matched = matched.drop_vars([c for c in ("month_day", "month", "day") if c in matched.coords])
        difference = field[name] - matched
        if leap_day == "missing":
            difference = difference.where(~leap)
        difference = difference.transpose(*field[name].dims)
        difference.attrs = dict(field[name].attrs)
        out[name] = difference
    return out
