"""Tests of a step: the Test stage's kinds applied to a step of a recipe
(docs/engineering/DATA.md → "Checks and tests"; docs/engineering/MODEL_TESTING.md → "Tests of a step").

A step turns inputs into outputs, as a model does. A step test says what the step is given (a small table
written in the test, a fixture file of the project, or a registered dataset, for each of its data
arguments), what is read from its output as one number (a column's value at a key, or a column's
statistic), and a criterion. A fixture file that is NetCDF hands the step a grid, and of a grid the step
makes the test reads a variable where it reads a table's column: at the cells whose coordinates have the
values given, or a statistic over them (latris#507). A GeoJSON file or a GeoPackage hands it shapes, read as a
dataset of shapes is (latris#372). It is a test like any other (``ModelTest`` with a
``subject``), kept in the same register under the same rules; this module is what differs: what a step
test may say, how it runs, how it reads, and what its run stands on.

- **The kinds** are the behaviour kinds that need nothing but an input and an output: ``direction``,
  ``monotonic``, ``magnitude``, ``extreme-condition`` and ``limiting-case``. Any other is refused with why
  (``why_not``).
- **A run stands while the step's definition is as it was**: its code, settings, checks and key, as a
  person's review of a step reads them (``operations/step_review.definition``), and the bytes of a fixture
  file or the version of a dataset the test hands it.
- **Running one runs the project's code**, so it happens only where a recipe may run: the command line.
  ``model_tests.run_tests`` runs them only when told it may (``steps=True``, which the command alone
  passes); a route, a build or any other caller leaves step tests as they stand. The
  step's function runs as the runner runs it (``operations/_observe.py``): a step that opens a file,
  connects or starts a process is stopped, and the run is inconclusive.
- **A template's own tests come with it** (``step_templates/_tests.yaml``): ``for_template`` writes them as
  tests of the step a template was copied in for. They hold the template's code with their own settings,
  whatever settings the project gives the step. A fixture file one of them names ships beside them
  (``step_templates/_fixtures/``) and is copied into the project with the step (``template_fixtures``).
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from latris.operations.errors import NotFoundError
from latris.operations.test_kinds import Measured, behaviour
from latris.repo.layout import STATE_DIR_NAME, ProjectPaths, contained_path
from latris.schema.model_tests import (
    STEP_STATISTICS,
    ModelTest,
    Observation,
    StepChange,
    StepInput,
    StepSubject,
    StepSweep,
)
from latris.schema.recipes import Recipe, Step

if TYPE_CHECKING:
    import pandas as pd

number = behaviour.number

# The kinds a step can have a test of.
KINDS = ("direction", "monotonic", "magnitude", "extreme-condition", "limiting-case")

_WHY_NOT = {
    "response-size": "it holds how far a model's output moves to a factor; of a step, say the bounds the output "
                     "must lie within (magnitude) or the way it moves (direction)",
    "ordering": "it ranks two outputs of a model; a step test reads one number of one output",
    "choice": "it reads the option a model chooses, and a step chooses none",
}

_STATISTIC_WORDS = {
    "min": "the smallest {column}", "max": "the largest {column}", "mean": "the mean of {column}",
    "median": "the median of {column}", "sum": "the total of {column}",
    "std": "the standard deviation of {column}", "max-abs": "the largest size of {column}, whatever its sign",
    "count": "the number of rows", "missing": "the number of rows with no {column}",
    "distinct": "the number of different values of {column}",
}
_TABLE_FILES = (".csv", ".parquet")
_GRID_FILES = (".nc", ".nc4", ".netcdf", ".cdf")  # NetCDF, as ``operations/_grids.py`` names it
_SHAPES_FILES = (".geojson", ".gpkg")  # shapes, as ``operations/_shapes.py`` names them
_FILE_TYPES = _TABLE_FILES + _GRID_FILES + _SHAPES_FILES
_FIXTURES = "_fixtures"  # in ``step_templates``: the fixture files the templates' own tests name
_ROWS_SHOWN = 200  # rows written in a test: more belong in a fixture file


def why_not(kind: str) -> str | None:
    """Why a step can't have a test of this kind; None when it can."""
    if kind in KINDS:
        return None
    why = _WHY_NOT.get(kind, "it is a test of a model: it reads what a model type computes or declares, and a "
                             "step has no model type")
    return (f"a step has no {kind} test: {why}. The kinds a step can have: {', '.join(KINDS)}")


# ── finding the step ─────────────────────────────────────────────────────────────────────────────────


def _recipes(paths: ProjectPaths) -> list[Recipe]:
    from latris.repo.yaml_io import load_model

    if not paths.data_recipes_dir.is_dir():
        return []
    return [load_model(Recipe, file) for file in sorted(paths.data_recipes_dir.glob("*.yaml"))]


def named_step(paths: ProjectPaths, ref: str) -> tuple[Recipe, Step]:
    """The step a person names as ``<recipe>/<step>`` (or by its ID)."""
    ref = (ref or "").strip()
    recipes = _recipes(paths)
    for recipe in recipes:
        for step in recipe.steps:
            if ref in (step.id, f"{recipe.name}/{step.name}"):
                return recipe, step
    loose = [(r, s) for r in recipes for s in r.steps if f"{r.name}/{s.name}".lower() == ref.lower()]
    if len(loose) == 1:
        return loose[0]
    known = ", ".join(f"{r.name}/{s.name}" for r in recipes for s in r.steps)
    raise NotFoundError(f"no step {ref!r}: name it as <recipe>/<step>"
                        + (f" (steps: {known})" if known else " (the project has no recipe yet)"))


def find(paths: ProjectPaths, subject: StepSubject) -> tuple[Recipe, Step] | None:
    """The step a test is of, as it is now; None when it or its recipe has been removed."""
    for recipe in _recipes(paths):
        if recipe.id == subject.recipe_id:
            return next(((recipe, s) for s in recipe.steps if s.id == subject.step_id), None)
    return None


# ── what a caller named, as a subject ────────────────────────────────────────────────────────────────


def _fixture(paths: ProjectPaths, file: str) -> Path:
    """A fixture file of the project by its path from the project's folder; refused when it is outside the
    project, in Latris's own folder, missing, or of a type no table, grid or shapes are read from."""
    rel = Path(file)
    if rel.is_absolute() or STATE_DIR_NAME in rel.parts:
        raise ValueError(f"a fixture file is named by its path from the project's folder, outside "
                         f"{STATE_DIR_NAME}/: got {file!r}")
    try:
        found = contained_path(paths.root, paths.root / rel)
    except ValueError:
        raise ValueError(f"a fixture file is a file of the project: {file!r} is outside its folder") from None
    if found.suffix.lower() not in _FILE_TYPES:
        raise ValueError(f"a fixture file is a CSV or Parquet file (a table), a NetCDF file (a grid) or a GeoJSON "
                         f"file or GeoPackage (shapes) ({', '.join(_FILE_TYPES)}): got {file!r}")
    if not found.is_file():
        raise ValueError(f"there is no file {file!r} in the project")
    return found


def _handed_one(paths: ProjectPaths, argument: str, said: dict[str, Any]) -> StepInput:
    dates = [str(c) for c in said.get("dates") or []]
    if said.get("dataset"):
        from latris.operations import data_access

        source = data_access.resolve(str(said["dataset"]), paths)
        if source.dataset is None:
            raise ValueError(f"{argument}: a step test is given a registered dataset, a fixture file or rows "
                             f"written in it; {said['dataset']!r} is a recipe's output")
        return StepInput(dataset=source.dataset.id, dates=dates)
    if said.get("file"):
        rel = Path(str(said["file"])).as_posix()
        suffix = _fixture(paths, rel).suffix.lower()
        if suffix in _GRID_FILES + _SHAPES_FILES and dates:
            raise ValueError(f"{argument}: a NetCDF, GeoJSON or GeoPackage file says its own types: `dates` is for "
                             "rows written in the test and for a CSV file")
        return StepInput(file=rel, dates=dates)
    rows = said.get("rows")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) and r for r in rows):
        raise ValueError(f"{argument}: rows written in a test are a list of rows, each a column → value "
                         "mapping, as in [{\"day\": 1, \"rain\": 0.5}]")
    if len(rows) > _ROWS_SHOWN:
        raise ValueError(f"{argument}: {len(rows)} rows are too many to write in a test (at most {_ROWS_SHOWN}): "
                         "put them in a fixture file of the project")
    return StepInput(rows=[{str(k): v for k, v in row.items()} for row in rows], dates=dates)


def _input(name: str, contract: Any, option: str) -> dict[str, str]:
    """``periods`` (a setting) or ``rainfall.mm`` (a column of a data argument), as the fields that say so."""
    name = (name or "").strip()
    if name in contract.settings:
        return {"setting": name}
    argument, dot, column = name.partition(".")
    if dot and argument in contract.data and column:
        return {"input": argument, "column": column}
    settings, data = ", ".join(contract.settings) or "none", ", ".join(contract.data) or "none"
    raise ValueError(f"{option} names a setting of the step (it has: {settings}) or a column of one of its "
                     f"inputs as input.column (its inputs: {data}); got {name!r}")


def _moves(said: dict[str, Any], contract: Any) -> tuple[list[StepChange], StepSweep | None]:
    """The changes and the range a caller named, as the step's settings and input columns."""
    changes = []
    for change in said.get("changes") or []:
        to, by = change.get("to"), change.get("by")
        if (to is None) == (by is None):
            raise ValueError("a change sets a setting or a column `to` a value or moves it `by` an amount: give "
                             "one of them")
        if by is not None:
            behaviour._amount(str(by))
        changes.append(StepChange(**_input(change.get("name", ""), contract, "a change"), to=to, by=by))
    across = said.get("sweep")
    if not across:
        return changes, None
    if across.get("low") is None or across.get("high") is None:
        raise ValueError("a range has two ends: say where it starts and where it stops")
    return changes, StepSweep(**_input(across.get("name", ""), contract, "a range"), low=across["low"],
                              high=across["high"], **({"points": across["points"]} if across.get("points") else {}))


def _handed(paths: ProjectPaths, step: Step, contract: Any, said: dict[str, Any]) -> dict[str, StepInput]:
    """What each data input of the step is handed, every one the step needs being given."""
    inputs = {str(k): _handed_one(paths, str(k), v) for k, v in (said.get("inputs") or {}).items()}
    unknown = sorted(set(inputs) - set(contract.data))
    if unknown:
        raise ValueError(f"step {step.name!r} has no input {unknown[0]!r} (its inputs: "
                         f"{', '.join(contract.data) or 'none'})")
    missing = [a for a, required in contract.data.items() if a not in inputs and (required or a in step.inputs)]
    if missing:
        raise ValueError(f"say what the step is given for {', '.join(missing)}: rows written in the test, a "
                         "fixture file of the project or a registered dataset (--input)")
    return inputs


def subject_from(paths: ProjectPaths, said: dict[str, Any],
                 of: tuple[Recipe, Step] | None = None) -> tuple[StepSubject, Observation]:
    """A step test's subject from what a caller named: ``{step, inputs, changes, sweep, column, where,
    statistic, params, template}``. ``step`` is ``<recipe>/<step>``; ``inputs`` maps each data input of
    the step to ``{rows | file | dataset, dates}``; each of ``changes`` is ``{name, to | by}`` and ``sweep``
    ``{name, low, high, points}``, where ``name`` is a setting or ``input.column``. *of* is the step
    itself, when the caller holds it (one being added, not yet in its recipe's file)."""
    from latris.operations import recipes

    recipe, step = of or named_step(paths, str(said.get("step") or ""))
    contract = recipes._read_contract(paths, step)
    inputs = _handed(paths, step, contract, said)
    column = str(said.get("column") or "").strip()
    statistic = said.get("statistic") or None
    if statistic is not None and statistic not in STEP_STATISTICS:
        raise ValueError(f"there is no statistic {statistic!r}; a step test reads one of: "
                         f"{', '.join(STEP_STATISTICS)}")
    if not column and statistic != "count":
        raise ValueError("say which column of the step's output the test reads (--column)")
    params = said.get("params")
    for name in params or {}:
        if name not in contract.settings:
            raise ValueError(f"step {step.name!r} has no setting {name!r} (it has: "
                             f"{', '.join(contract.settings) or 'none'})")
    changes, sweep = _moves(said, contract)
    subject = StepSubject(
        recipe_id=recipe.id, step_id=step.id, inputs=inputs, params=dict(params) if params is not None else None,
        changes=changes, sweep=sweep, column=column, statistic=statistic,
        where={str(k): str(v) for k, v in (said.get("where") or {}).items()},
        template=said.get("template") or None,
    )
    return subject, Observation(target_id=step.id)


# ── what a test may say ──────────────────────────────────────────────────────────────────────────────


def prepare(test: ModelTest, paths: ProjectPaths) -> None:
    """Refuse a step test its kind can't hold as written (``ValueError``, in words a person can act on)."""
    subject, c, a = test.subject, test.criterion, test.kind.replace("-", " ")
    assert subject is not None
    refused = why_not(test.kind)
    if refused:
        raise ValueError(refused)
    uses = {"direction": ("expect",), "monotonic": ("expect",), "magnitude": ("min", "max")}.get(
        test.kind, ("equals", "tolerance"))
    for said, what in behaviour._SAYS.items():
        if getattr(c, said) is not None and said not in uses:
            raise ValueError(f"a {a} test has no use for {what}: `latris test kinds` says what each kind holds")
    if (test.kind == "monotonic") != (subject.sweep is not None):
        raise ValueError("a monotonic test takes one setting, or one input column scaled, across a range: say "
                         "which, and from what to what" if test.kind == "monotonic"
                         else f"a {a} test doesn't take anything across a range: a monotonic test does")
    if test.kind == "direction":
        if c.expect is None:
            raise ValueError("a direction test says what the output should do: increases, decreases or unchanged")
        if not subject.changes:
            raise ValueError("a direction test changes a setting of the step or a column of one of its inputs: "
                             "say which, and to what")
    elif test.kind == "monotonic":
        if c.expect not in behaviour._ONLY:
            raise ValueError("a monotonic test says which way the output goes across the range: increases or "
                             "decreases")
    elif test.kind == "magnitude":
        if c.min is None and c.max is None:
            raise ValueError("a magnitude test holds an output within bounds: give a lower bound, an upper bound "
                             "or both")
    else:
        if c.equals is None:
            raise ValueError(f"a {a} test says the value the output must take")
        if c.tolerance_relative and c.equals == 0:
            raise ValueError("a tolerance that is a share of zero allows nothing: give it as an amount")


# ── how a test reads ─────────────────────────────────────────────────────────────────────────────────


def _moved_name(x: StepChange | StepSweep) -> str:
    return x.setting if x.setting is not None else f"{x.input}.{x.column}"


def _handed_words(argument: str, given: StepInput) -> str:
    if given.rows is not None:
        n = len(given.rows)
        return f"{argument}: {n} row{'' if n == 1 else 's'} written in the test"
    if given.file is not None:
        return f"{argument}: the file {given.file}"
    return f"{argument}: a registered dataset"


def reading_words(subject: StepSubject) -> str:
    """What a step test reads, for a reader: "the largest size of anomaly, whatever its sign"."""
    at = " and ".join(f"{column} is {value}" for column, value in subject.where.items())
    if subject.statistic is None:
        return f"{subject.column} where {at}" if at else subject.column
    said = _STATISTIC_WORDS[subject.statistic].format(column=subject.column)
    return f"{said} over the rows where {at}" if at else said


def words(test: ModelTest, names: dict[str, str]) -> tuple[str, str]:
    """The setup and the criterion as a reader is shown them."""
    subject, c = test.subject, test.criterion
    assert subject is not None
    setup = [f"the step {names.get(subject.step_id, '(since removed)')} given "
             + "; ".join(_handed_words(a, g) for a, g in subject.inputs.items())]
    if subject.params is not None:
        setup.append("its settings " + (", ".join(f"{k} = {v!r}" for k, v in subject.params.items()) or "left out"))
    if subject.sweep is not None:
        s = subject.sweep
        setup.append(f"{_moved_name(s)} " + ("from" if s.setting is not None else "multiplied by")
                     + f" {number(s.low)} to {number(s.high)}")
    for change in subject.changes:
        setup.append(f"{_moved_name(change)} {change.by}" if change.by is not None
                     else f"{_moved_name(change)} = {change.to!r}" if isinstance(change.to, str)
                     else f"{_moved_name(change)} = {change.to}")
    read = reading_words(subject)
    if test.kind == "direction":
        criterion = f"{read} {c.expect}"
    elif test.kind == "monotonic":
        criterion = f"{read} {behaviour._ONLY.get(c.expect or '', '')}"
    elif test.kind == "magnitude":
        criterion = f"{read} is {behaviour._bounds(test)}"
    else:
        want = number(c.equals) if c.equals is not None else ""
        criterion = f"{read} is {want}{behaviour._tolerance(test)}"
    return ", ".join(setup), criterion


# ── what a run stands on ─────────────────────────────────────────────────────────────────────────────


def fingerprint(test: ModelTest, paths: ProjectPaths) -> str:
    """What a run of a step test ran on: the step's definition (its code, settings, checks and key) and the
    data the test hands it from outside itself (a fixture file's bytes, a dataset's version). A change to
    any of them makes an earlier run one of something else."""
    from latris.operations import step_review

    subject = test.subject
    assert subject is not None
    found = find(paths, subject)
    if found is None:
        return "step:removed"
    parts = [f"step:{step_review.definition(paths, found[1])}"]
    for argument, given in sorted(subject.inputs.items()):
        if given.file is not None:
            file = paths.root / given.file
            parts.append(f"{argument}:" + (hashlib.sha256(file.read_bytes()).hexdigest()[:16] if file.is_file()
                                           else "missing"))
        elif given.dataset is not None:
            from latris.operations import data_access

            parts.append(f"{argument}:{data_access.current_fingerprint(given.dataset, paths) or 'missing'}")
    return "&".join(parts)


# ── running ──────────────────────────────────────────────────────────────────────────────────────────


def _grid_file(file: Path) -> Any:
    """The grid a NetCDF fixture file holds, read whole and as a step is handed one (``_grids.open_grid``
    says how times are read): a fixture is small, and a step may open no file while it runs."""
    from latris.operations import _grid_identity, _grids

    grid = _grids.open_grid(file, "netcdf")
    try:
        return _grid_identity.as_grid(grid.load())
    finally:
        grid.close()


def _shapes_file(file: Path) -> Any:
    """The shapes a GeoJSON or GeoPackage fixture file holds, read as a step is handed shapes
    (``_shapes.read``: one layer, in the coordinate system the file gives)."""
    from latris.operations import _shapes

    fmt = _shapes.format_of(file)
    assert fmt is not None  # the suffix is one of ``_SHAPES_FILES``
    return _shapes.read_file(file, fmt)[0]


def _given(paths: ProjectPaths, argument: str, given: StepInput) -> Any:
    """What a test hands one data input of the step: a table, the grid of a NetCDF fixture file, or the
    shapes of a GeoJSON or GeoPackage one."""
    if given.file is not None and Path(given.file).suffix.lower() in _GRID_FILES:
        return _grid_file(_fixture(paths, given.file))
    if given.file is not None and Path(given.file).suffix.lower() in _SHAPES_FILES:
        return _shapes_file(_fixture(paths, given.file))
    return _table(paths, argument, given)


def _table(paths: ProjectPaths, argument: str, given: StepInput) -> pd.DataFrame:
    import pandas as pd

    from latris.operations._table_identity import as_table

    if given.dataset is not None:
        from latris.operations import data_access

        return as_table(data_access.load(given.dataset, paths).table).copy(deep=True)
    if given.rows is not None:
        table = pd.DataFrame(given.rows)
    else:
        assert given.file is not None
        file = _fixture(paths, given.file)
        table = pd.read_parquet(file) if file.suffix.lower() == ".parquet" else pd.read_csv(file)
    for column in given.dates:
        if column not in table.columns:
            raise ValueError(f"{argument} has no column {column!r} to read as dates")
        table[column] = pd.to_datetime(table[column])
    return as_table(table)


def _scaled(value: Any, by: str, what: str) -> Any:
    amount, relative = behaviour._amount(by)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{what} is moved by an amount only when it is a number: it is {value!r}")
    moved = value * (1 + amount) if relative else value + amount
    return int(moved) if isinstance(value, int) and float(moved).is_integer() else moved


def _is_grid(data: Any) -> bool:
    from latris.operations import _grid_identity

    return bool(_grid_identity.is_grid(data))


def _column(tables: dict[str, Any], x: StepChange | StepSweep) -> Any:
    """What the step is given for the input *x* names, which must hold the column (a grid: the variable)."""
    table = tables.get(x.input or "")
    if table is not None and _is_grid(table):
        if x.column not in table.data_vars:
            raise ValueError(f"what the step is given for {x.input} has no variable {x.column!r}")
        return table
    if table is None or x.column not in table.columns:
        raise ValueError(f"what the step is given for {x.input} has no column {x.column!r}")
    return table


def _numeric(table: Any, column: str | None, what: str) -> None:
    import pandas as pd

    if _is_grid(table):
        if table[column].dtype.kind not in "iuf":
            raise ValueError(f"{what} isn't a variable of numbers, so it can't be moved by an amount")
        return
    if not pd.api.types.is_numeric_dtype(table[column]) or pd.api.types.is_bool_dtype(table[column]):
        raise ValueError(f"{what} isn't a column of numbers, so it can't be moved by an amount")


def _set(table: Any, column: str | None, to: Any) -> None:
    """Every value of *column* set to *to*: a table's column, or a grid's variable at every cell."""
    if _is_grid(table):
        import numpy as np

        table[column] = table[column].copy(data=np.full(table[column].shape, to))
    else:
        table[column] = to


@dataclass
class _Runner:
    """One step test's step, loaded, with what it is given: reads the output as one number, as often as the
    test needs."""

    paths: ProjectPaths
    test: ModelTest
    step: Step
    function: Any
    tables: dict[str, Any]

    @property
    def subject(self) -> StepSubject:
        assert self.test.subject is not None
        return self.test.subject

    def _params(self) -> dict[str, Any]:
        return dict(self.step.params if self.subject.params is None else self.subject.params)

    def read(self, *, changed: bool = True, at: float | None = None) -> float:
        """The reading with the test's changes in place (or without them), and its range at *at*."""
        params = self._params()
        tables = {a: t.copy(deep=True) for a, t in self.tables.items()}
        for change in self.subject.changes if changed else ():
            name = _moved_name(change)
            if change.setting is not None:
                params[change.setting] = change.to if change.by is None else _scaled(
                    params.get(change.setting), change.by, f"the setting {name}")
            else:
                table = _column(tables, change)
                if change.by is None:
                    _set(table, change.column, change.to)
                else:
                    _numeric(table, change.column, name)
                    amount, relative = behaviour._amount(change.by)
                    table[change.column] = table[change.column] * (1 + amount) if relative \
                        else table[change.column] + amount
        sweep = self.subject.sweep
        if sweep is not None and at is not None:
            if sweep.setting is not None:
                params[sweep.setting] = int(at) if self._whole(sweep) else at
            else:
                table = _column(tables, sweep)
                _numeric(table, sweep.column, _moved_name(sweep))
                table[sweep.column] = table[sweep.column] * at
        return _reading(self.subject, self._call(params, tables))

    def _whole(self, sweep: StepSweep) -> bool:
        """Whether a setting takes whole numbers across its range: it is one in the recipe (or isn't set
        there), and both ends are whole."""
        now = self._params().get(sweep.setting or "")
        return (now is None or (isinstance(now, int) and not isinstance(now, bool))) \
            and float(sweep.low).is_integer() and float(sweep.high).is_integer()

    def points(self) -> list[float]:
        sweep = self.subject.sweep
        assert sweep is not None
        if sweep.setting is not None and self._whole(sweep):
            every = list(range(int(sweep.low), int(sweep.high) + 1))
            if len(every) <= sweep.points:
                return [float(x) for x in every]
            picked = sorted({every[round(i * (len(every) - 1) / (sweep.points - 1))] for i in range(sweep.points)})
            return [float(x) for x in picked]
        step = (sweep.high - sweep.low) / (sweep.points - 1)
        return [sweep.low + i * step for i in range(sweep.points - 1)] + [sweep.high]

    def _call(self, params: dict[str, Any], tables: dict[str, Any]) -> Any:
        """Run the step's function as the runner does: observed, and stopped at what a step may not do."""
        import inspect

        from latris.operations import _grid_identity, _observe, data_kinds
        from latris.operations._table_identity import as_table
        from latris.repo import store

        positional = [n for n, p in inspect.signature(self.function).parameters.items()
                      if p.kind is p.POSITIONAL_ONLY]
        args = [tables[n] for n in positional if n in tables]
        kwargs = {n: t for n, t in tables.items() if n not in positional}
        with _observe.listening(self.paths.root, step=self.step.name,
                                store=self.paths.root / store.location()) as observed:
            try:
                returned = self.function(*args, **kwargs, **params)
            except Exception as exc:
                if observed.stopped is None:
                    raise ValueError(f"the step raised {type(exc).__name__}: {exc}") from exc
        if observed.stopped is not None:
            raise ValueError(observed.stopped)
        kind = data_kinds.of_returned(returned).name
        if kind not in _READS:
            raise ValueError(f"a step test reads a table or a grid, and the step returned {kind}")
        try:
            return _grid_identity.as_grid(returned) if kind == "grid" else as_table(returned)
        except Exception as exc:  # noqa: BLE001 - whatever isn't a table or a grid, in the words the runner uses
            raise ValueError(f"the step's output can't be read: {exc}") from exc


def _matches(column: Any, text: str) -> Any:
    """Which rows of *column* hold the value a person wrote as *text*."""
    import pandas as pd

    try:
        if pd.api.types.is_bool_dtype(column):
            return column == {"true": True, "false": False}[text.strip().lower()]
        if pd.api.types.is_numeric_dtype(column):
            return column == float(text)
        if pd.api.types.is_datetime64_any_dtype(column):
            return column == pd.Timestamp(text)
    except (KeyError, ValueError):
        return column.astype(str) == text
    return column.astype(str) == text


def _reading(subject: StepSubject, output: Any) -> float:
    """The one number a step test reads from the step's output: a table's, or a grid's."""
    return _READS["grid" if _is_grid(output) else "table"](subject, output)


def _table_reading(subject: StepSubject, table: Any) -> float:
    rows = table
    for column, text in subject.where.items():
        if column not in rows.columns:
            raise ValueError(f"the step's output has no column {column!r} (it has: {', '.join(table.columns)})")
        rows = rows[_matches(rows[column], text)]
    if subject.statistic == "count":
        return float(len(rows))
    if subject.column not in rows.columns:
        raise ValueError(f"the step's output has no column {subject.column!r} (it has: "
                         f"{', '.join(table.columns)})")
    return _number(subject, rows[subject.column], "column", "row")


def _grid_reading(subject: StepSubject, grid: Any) -> float:
    """A grid's variable (``column``) at the cells whose coordinates have the values ``where`` gives: the
    statistic over every one of those cells, or the value of the one cell they must then be."""
    import pandas as pd

    variables = ", ".join(sorted(map(str, grid.data_vars)))
    if subject.column not in grid.data_vars:
        raise ValueError(f"the step's output is a grid with no variable {subject.column!r} (it has: {variables}): "
                         "a test of a grid reads one of its variables (--column)")
    cells = grid[subject.column]
    for coordinate, text in subject.where.items():
        if coordinate not in cells.coords or cells[coordinate].ndim != 1:
            along = ", ".join(sorted(str(c) for c in cells.coords if cells[c].ndim == 1))
            raise ValueError(f"the variable {subject.column!r} of the step's output has no coordinate "
                             f"{coordinate!r} along one of its dimensions (it has: {along or 'none'})")
        dimension = cells[coordinate].dims[0]
        cells = cells.isel({dimension: _matches(pd.Series(cells[coordinate].values), text).to_numpy()})
    return _number(subject, pd.Series(cells.values.ravel()), "variable", "cell")


def _number(subject: StepSubject, values: Any, column: str, row: str) -> float:
    """The statistic of *values* (a column over the rows read, a variable over the cells read), or the one
    value they must be when the test names none. *column* and *row* are the words for them."""
    import pandas as pd

    if subject.statistic == "count":
        return float(len(values))
    if subject.statistic == "missing":
        return float(values.isna().sum())
    if subject.statistic == "distinct":
        return float(values.nunique(dropna=True))
    if not (pd.api.types.is_numeric_dtype(values) or pd.api.types.is_bool_dtype(values)):
        raise ValueError(f"the {column} {subject.column!r} of the step's output isn't a number, so a test can't "
                         f"hold it to one (count, missing and distinct read any {column})")
    if subject.statistic is None:
        if len(values) != 1:
            at = ", ".join(f"{k} = {v}" for k, v in subject.where.items()) or "no key given"
            if row == "cell":
                raise ValueError(f"{len(values)} cells of the step's output match ({at}): a value is read at one "
                                 "cell. Give every coordinate of the cell (--where), or read a statistic of "
                                 "the variable (--statistic)")
            raise ValueError(f"{len(values)} rows of the step's output match ({at}): a value at a key is one row. "
                             "Name the row's key in full (--where), or read a statistic of the column "
                             "(--statistic)")
        value = values.iloc[0]
        if pd.isna(value):
            raise ValueError(f"the {column} {subject.column!r} has no value in that {row}")
        return float(value)
    present = values.dropna().astype(float)
    if present.empty:
        raise ValueError(f"the {column} {subject.column!r} has no value in the {row}s read, so it has no "
                         f"{subject.statistic}")
    found = {"min": present.min, "max": present.max, "mean": present.mean, "median": present.median,
             "sum": present.sum, "std": lambda: present.std(ddof=1),
             "max-abs": lambda: present.abs().max()}[subject.statistic]()
    if not math.isfinite(float(found)):
        raise ValueError(f"the {subject.statistic} of {subject.column!r} isn't a number over these {row}s")
    return float(found)


_READS = {"table": _table_reading, "grid": _grid_reading}  # the kinds of output a step test reads


def _runner(test: ModelTest, paths: ProjectPaths, load: Any) -> _Runner:
    subject = test.subject
    assert subject is not None
    found = find(paths, subject)
    if found is None:
        raise ValueError("the step the test is of has been removed from its recipe")
    step = found[1]
    try:
        function = load(step)
    except Exception as exc:  # noqa: BLE001 - whatever a project's file raises while loading
        raise ValueError(f"data/{step.file} couldn't be loaded ({type(exc).__name__}: {exc})") from exc
    return _Runner(paths, test, step, function, {a: _given(paths, a, g) for a, g in subject.inputs.items()})


def run(test: ModelTest, paths: ProjectPaths) -> Measured:
    """Run one step test: the step's function on what the test hands it, read as one number, held to the
    criterion. A step that can't be run (it was removed, it raised, it did what a step may not, its output
    has no such column) leaves the test inconclusive, and the detail says why."""
    from latris.operations import recipes

    try:
        prepare(test, paths)
        recipes._require_table_libraries()
        with recipes._step_code(paths) as load:
            return _held(test, _runner(test, paths, load))
    except (ValueError, LookupError, ImportError, OSError) as exc:
        return behaviour._could_not_run(exc)


def _held(test: ModelTest, runner: _Runner) -> Measured:
    c = test.criterion
    if test.kind == "direction":
        before, after = runner.read(changed=False), runner.read(changed=True)
        moved = behaviour._moved(before, after)
        went = (f"did not change (it stayed at {number(after)})" if moved == "unchanged"
                else f"{behaviour._MOVED[moved]} from {number(before)} to {number(after)}")
        held = moved == c.expect
        return Measured("passed" if held else "failed",
                        f"It {went}" + ("." if held else f"; the test expects that it {c.expect}."), after, before)
    if test.kind == "monotonic":
        return _monotonic(test, runner)
    got = runner.read()
    if test.kind == "magnitude":
        held = (c.min is None or got >= c.min) and (c.max is None or got <= c.max)
        return Measured("passed" if held else "failed",
                        f"It is {number(got)}" + ("." if held else f"; the test requires {behaviour._bounds(test)}."),
                        got)
    assert c.equals is not None
    held = abs(got - c.equals) <= behaviour._allowed(test)
    return Measured("passed" if held else "failed", f"It is {number(got)}" + (
        "." if held else f"; the test requires {number(c.equals)}{behaviour._tolerance(test)}."), got)


def _monotonic(test: ModelTest, runner: _Runner) -> Measured:
    sweep, expect = runner.subject.sweep, test.criterion.expect
    assert sweep is not None and expect is not None
    curve = [(x, runner.read(at=x)) for x in runner.points()]
    name = _moved_name(sweep) + ("" if sweep.setting is not None else " (multiplied by)")
    (x0, first), (x1, last) = curve[0], curve[-1]
    span = f"as {name} went from {number(x0)} to {number(x1)}"
    only = behaviour._ONLY[expect]
    against = next(((a, b) for a, b in zip(curve, curve[1:], strict=False)
                    if behaviour._moved(a[1], b[1]) not in ("unchanged", expect)), None)
    if against is not None:
        (xa, ya), (xb, yb) = against
        went = "fell" if expect == "increases" else "rose"
        return Measured("failed", f"It {went} from {number(ya)} to {number(yb)} between {name} = {number(xa)} and "
                                  f"{number(xb)}; the test expects that it {only}.", last, first)
    if behaviour._moved(first, last) == "unchanged":
        return Measured("failed", f"It did not change {span} (it stayed at {number(last)}); the test expects that "
                                  f"it {only}.", last, first)
    went = "rose" if expect == "increases" else "fell"
    return Measured("passed", f"It {went} from {number(first)} to {number(last)} {span}, read at {len(curve)} "
                              "points.", last, first)


# ── which steps have tests ───────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Coverage:
    """Which steps of the project's recipes have a test, and which recipe outputs rest on one that has none."""

    steps: int  # every step of every recipe
    tested: int  # those with at least one active test
    # (``<recipe>/<output>``, the names of the steps it rests on that have no test), for each output that
    # rests on one: the output's own step and every step upstream of it.
    untested_outputs: tuple[tuple[str, tuple[str, ...]], ...]

    @property
    def line(self) -> str:
        """"2 of 5 steps have tests." for a reader; nothing when the project has no steps."""
        if not self.steps:
            return ""
        if not self.tested:
            return f"None of the {self.steps} step{'s' if self.steps != 1 else ''} of the project's recipes has a test."
        return (f"{self.tested} of the {self.steps} step{'s' if self.steps != 1 else ''} of the project's recipes "
                f"{'has' if self.tested == 1 else 'have'} tests.")

    @property
    def lines(self) -> list[str]:
        """A line for each recipe output that rests on a step with no test."""
        return [f"The recipe output {output} rests on {'a step' if len(steps) == 1 else 'steps'} with no test: "
                f"{', '.join(steps)}." for output, steps in self.untested_outputs]


def coverage(paths: ProjectPaths, tests: list[ModelTest]) -> Coverage:
    """How the project's steps are covered by *tests* (the active ones)."""
    from latris.operations import recipes

    tested = {t.subject.step_id for t in tests if t.subject is not None and t.retired is None}
    every = _recipes(paths)
    steps = [s for r in every for s in r.steps]
    untested: list[tuple[str, tuple[str, ...]]] = []
    for recipe in every:
        for output in recipe.outputs:
            try:
                rests_on = recipes.needed(recipe, [output])
            except (KeyError, ValueError):  # a recipe whose wiring is broken: `data recipe check` says so
                continue
            bare = tuple(s.name for s in rests_on if s.id not in tested)
            if bare:
                untested.append((f"{recipe.name}/{output}", bare))
    return Coverage(len(steps), sum(1 for s in steps if s.id in tested), tuple(untested))


# ── a template's own tests ───────────────────────────────────────────────────────────────────────────


def template_tests(template: str) -> list[dict[str, Any]]:
    """The tests Latris ships with a template (``step_templates/_tests.yaml``): each ``{kind, statement,
    rationale, inputs, params, column, where, statistic, changes, sweep, expect, min, max, equals,
    tolerance}``."""
    return list(_shipped().get(template) or [])


def template_fixtures(template: str) -> dict[str, bytes]:
    """The fixture files the tests of *template* name, each by its path from a project's folder with the
    bytes Latris ships for it (``step_templates/_fixtures/``, under the file's own name): what is copied
    into a project with the step, beside its tests, so that a test runs on bytes the project holds."""
    from importlib import resources

    shipped = resources.files("latris.step_templates").joinpath(_FIXTURES)
    files: dict[str, bytes] = {}
    for test in template_tests(template):
        for given in (test.get("inputs") or {}).values():
            if given.get("file"):
                rel = Path(str(given["file"])).as_posix()
                files[rel] = shipped.joinpath(Path(rel).name).read_bytes()
    return files


def _shipped() -> dict[str, list[dict[str, Any]]]:
    from importlib import resources

    from latris.repo.yaml_io import load_raw_text

    text = resources.files("latris.step_templates").joinpath("_tests.yaml").read_text(encoding="utf-8")
    return load_raw_text(text) or {}


__all__ = [
    "KINDS",
    "Coverage",
    "coverage",
    "find",
    "fingerprint",
    "named_step",
    "prepare",
    "reading_words",
    "run",
    "subject_from",
    "template_fixtures",
    "template_tests",
    "why_not",
    "words",
]
