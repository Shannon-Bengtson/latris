"""The checks a step can list by name (docs/engineering/DATA.md → "Checks and tests").

A check is a condition held on every run's output. Each one here takes the output table, what the step's
inputs were before the step had them (a step may change the tables it is handed, so the facts a check
compares with are taken first) and its settings, and returns the problems it found, in words: none when
it holds.

- ``no-new-missing``: no column has more missing values in the output than it had in the input. Settings:
  ``against`` (which input, by its argument's name; not needed when the step has one) and ``columns``
  (default: every column both have; a named column the input lacks is held to none missing).
- ``rows-unchanged``: the output has as many rows as the input. Setting: ``against``.
- ``key-unique``: no two rows have the same values in the key columns. Setting: ``columns`` (default: the
  step's ``key``).
- ``columns-present``: the output has every column named. Setting: ``columns``.
- ``in-range``: every value of a numeric column that isn't missing is within the bounds, themselves
  allowed. Settings: ``column``, and ``minimum``, ``maximum`` or both.

``settings_problems`` says what is wrong with how a step lists one, without any data: a recipe is refused
for it before anything runs. A check of the project's own is a function instead (``StepCheck.run``), run
by ``operations/recipes.py``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from latris.schema.recipes import BUILT_IN_CHECKS, Step, StepCheck

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow.dataset as pads

SHOWN = 5  # how many offending values, keys or columns a problem names before it counts the rest


@dataclass(frozen=True)
class InputFacts:
    """What a check compares the output with: an input's rows and each column's missing values, taken
    before the step was handed the table."""

    rows: int
    missing: dict[str, int]


def facts_of(table: pd.DataFrame) -> InputFacts:
    return InputFacts(rows=len(table), missing={str(name): int(table[name].isna().sum()) for name in table.columns})


def facts_of_scan(dataset: pads.Dataset) -> InputFacts:
    """``facts_of`` for a table handed lazily, counted from its scan a batch at a time, so the whole table
    is never held at once. A missing value is what pandas would call one once the table is read: a null,
    and a NaN in a column of floating-point numbers."""
    import pyarrow as pa
    import pyarrow.compute as pc

    rows = 0
    missing = {str(name): 0 for name in dataset.schema.names}
    for batch in dataset.to_batches():
        rows += batch.num_rows
        for name, column in zip(batch.schema.names, batch.columns, strict=True):
            nan_too = pa.types.is_floating(column.type)
            missing[str(name)] += int(pc.sum(pc.is_null(column, nan_is_null=nan_too)).as_py() or 0)
    return InputFacts(rows=rows, missing=missing)


def compared(step: Step) -> set[str]:
    """The inputs, by argument name, that one of the step's built-in checks compares its output with."""
    return {str(against) for check in step.checks
            if check.check is not None and "against" in _SETTINGS[check.check]
            for against in [_against(check, step)[0]] if against is not None}


_SETTINGS: dict[str, tuple[str, ...]] = {
    "no-new-missing": ("against", "columns"),
    "rows-unchanged": ("against",),
    "key-unique": ("columns",),
    "columns-present": ("columns",),
    "in-range": ("column", "minimum", "maximum"),
}
assert set(_SETTINGS) == set(BUILT_IN_CHECKS)


def _names(value: Any) -> list[str] | None:
    """*value* as a list of column names; None when it isn't one (a single name counts as a list of one)."""
    if isinstance(value, str) and value:
        return [value]
    if isinstance(value, list) and value and all(isinstance(v, str) and v for v in value):
        return list(value)
    return None


def _number(value: Any) -> bool:
    """Whether *value* is a number a column's values can be compared with: not true or false, not infinite or
    NaN, and not a whole number too large to be a float (a YAML file can hold one)."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _against(check: StepCheck, step: Step) -> tuple[str | None, str | None]:
    """The input a comparing check reads, by its argument's name, and what is wrong when it can't be told."""
    given = check.params.get("against")
    if given is None:
        if len(step.inputs) == 1:
            return next(iter(step.inputs)), None
        if not step.inputs:
            return None, "compares the output with an input, and the step has none"
        return None, ("compares the output with an input, and the step has several: say which under params, "
                      f"as against: <one of {', '.join(step.inputs)}>")
    if not isinstance(given, str) or given not in step.inputs:
        return None, f"against {given!r} is no input of the step (its inputs: {', '.join(step.inputs) or 'none'})"
    return given, None


def settings_problems(check: StepCheck, step: Step) -> list[str]:
    """What is wrong with how *step* lists the built-in *check*, each as the end of a sentence that starts
    with the check's name; none when it can run."""
    assert check.check is not None
    allowed = _SETTINGS[check.check]
    out = [f"has no setting {name!r} (its settings: {', '.join(allowed)})" for name in check.params
           if name not in allowed]
    params = check.params
    if "against" in allowed:
        _, wrong = _against(check, step)
        if wrong:
            out.append(wrong)
    if check.check == "no-new-missing" and "columns" in params and _names(params["columns"]) is None:
        out.append("needs columns as a list of column names, when it is given")
    if check.check == "key-unique":
        if "columns" in params and _names(params["columns"]) is None:
            out.append("needs columns as a list of column names, when it is given")
        elif "columns" not in params and not step.key:
            out.append("needs the columns that identify a row: give the step a key, or the check its columns")
    if check.check == "columns-present" and _names(params.get("columns")) is None:
        out.append("needs columns: the list of column names the output must have")
    if check.check == "in-range":
        if not isinstance(params.get("column"), str) or not params.get("column"):
            out.append("needs column: the name of the column to hold within the bounds")
        bounds: dict[str, Any] = {n: params[n] for n in ("minimum", "maximum") if params.get(n) is not None}
        if not bounds:
            out.append("needs minimum, maximum or both")
        for name, value in bounds.items():
            if not _number(value):
                out.append(f"needs {name} as a number, not {value!r}")
        if len(bounds) == 2 and all(_number(v) for v in bounds.values()) and bounds["minimum"] > bounds["maximum"]:
            out.append(f"has minimum {bounds['minimum']!r} above maximum {bounds['maximum']!r}")
    return out


def _some(values: list[str]) -> str:
    shown = ", ".join(values[:SHOWN])
    return shown if len(values) <= SHOWN else f"{shown} and {len(values) - SHOWN} more"


def _absent(table: pd.DataFrame, columns: list[str]) -> list[str]:
    return [name for name in columns if name not in table.columns]


def _no_new_missing(table: pd.DataFrame, inputs: Mapping[str, InputFacts], step: Step, check: StepCheck) -> list[str]:
    against, _ = _against(check, step)
    before = inputs[str(against)]
    named = _names(check.params.get("columns"))
    columns = named if named is not None else [str(c) for c in table.columns if str(c) in before.missing]
    out = [f"the output has no column {name!r}" for name in _absent(table, columns)]
    for name in columns:
        if name in table.columns:
            now, was = int(table[name].isna().sum()), before.missing.get(name, 0)
            if now > was:
                out.append(f"column {name!r} has {now} missing value{'' if now == 1 else 's'}; "
                           f"the input {against!r} had {was}")
    return out


def _rows_unchanged(table: pd.DataFrame, inputs: Mapping[str, InputFacts], step: Step, check: StepCheck) -> list[str]:
    against, _ = _against(check, step)
    before = inputs[str(against)].rows
    if len(table) == before:
        return []
    return [f"the output has {len(table)} row{'' if len(table) == 1 else 's'}; the input {against!r} had {before}"]


def _key_unique(table: pd.DataFrame, inputs: Mapping[str, InputFacts], step: Step, check: StepCheck) -> list[str]:
    columns = _names(check.params.get("columns")) or list(step.key)
    absent = _absent(table, columns)
    if absent:
        return [f"the output has no column {name!r}" for name in absent]
    again = table[table.duplicated(subset=columns, keep="first")]
    if again.empty:
        return []
    keys = again[columns].drop_duplicates()
    examples = [", ".join(f"{name}={row[i]!r}" for i, name in enumerate(columns))
                for row in keys.head(SHOWN).itertuples(index=False, name=None)]
    more = "" if len(keys) <= SHOWN else f" and {len(keys) - SHOWN} more"
    return [f"{len(again)} row{'' if len(again) == 1 else 's'} repeat{'s' if len(again) == 1 else ''} a key "
            f"({', '.join(columns)}) another row has: {'; '.join(examples)}{more}"]


def _columns_present(table: pd.DataFrame, inputs: Mapping[str, InputFacts], step: Step, check: StepCheck) -> list[str]:
    absent = _absent(table, _names(check.params.get("columns")) or [])
    if not absent:
        return []
    return [f"the output has no column{'' if len(absent) == 1 else 's'} {_some([repr(a) for a in absent])} "
            f"(it has: {_some([str(c) for c in table.columns])})"]


def _in_range(table: pd.DataFrame, inputs: Mapping[str, InputFacts], step: Step, check: StepCheck) -> list[str]:
    import pandas as pd

    name = str(check.params["column"])
    if name not in table.columns:
        return [f"the output has no column {name!r}"]
    column = table[name]
    if pd.api.types.is_bool_dtype(column.dtype) or not pd.api.types.is_numeric_dtype(column.dtype):
        return [f"column {name!r} isn't numeric ({column.dtype}), so it has no range to hold"]
    values = column.dropna()
    out: list[str] = []
    low: Any = check.params.get("minimum")
    high: Any = check.params.get("maximum")
    if low is not None:
        under = values[values < low]
        if len(under):
            out.append(f"{len(under)} value{'' if len(under) == 1 else 's'} of {name!r} "
                       f"{'is' if len(under) == 1 else 'are'} below {low!r}; the lowest is {under.min().item()!r}")
    if high is not None:
        over = values[values > high]
        if len(over):
            out.append(f"{len(over)} value{'' if len(over) == 1 else 's'} of {name!r} "
                       f"{'is' if len(over) == 1 else 'are'} above {high!r}; the highest is {over.max().item()!r}")
    return out


_CHECKS: dict[str, Callable[[Any, Mapping[str, InputFacts], Step, StepCheck], list[str]]] = {
    "no-new-missing": _no_new_missing,
    "rows-unchanged": _rows_unchanged,
    "key-unique": _key_unique,
    "columns-present": _columns_present,
    "in-range": _in_range,
}
assert set(_CHECKS) == set(BUILT_IN_CHECKS)


def run_built_in(check: StepCheck, table: pd.DataFrame, inputs: Mapping[str, InputFacts], step: Step) -> list[str]:
    """The problems the built-in *check* finds on *table*, the output of *step*; none when it holds. The
    check's settings must have passed ``settings_problems``."""
    assert check.check is not None
    return _CHECKS[check.check](table, inputs, step, check)
