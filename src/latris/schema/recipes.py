"""Recipes, steps and the record of a step's run (docs/engineering/DATA.md → "The recipe", "Running a recipe").

A **recipe** is a committed file, ``data/recipes/<name>.yaml``: the datasets it starts from, the steps it
wires into a graph, and the steps whose results it keeps. A **step** names a plain Python function in the
project (``data/steps/``), where each of the function's data inputs comes from, and its settings. A
**step run** is what one run of one step did, appended to ``data/runs.jsonl`` and never edited.

A step can list **checks**: conditions held on every run's output (``StepCheck``; DATA.md → "Checks and
tests"). A step run records each one's result, and what the runner saw the step read that it wasn't handed
(``Observation``; DATA.md → "What a step read: observed, not guaranteed").

A step run records its four identities (DATA.md → "What ran: four identities"): the data (``inputs``), the
settings (``params``), the code (``CodeIdentity``) and the environment (``Environment``), and the step's
``fingerprint`` over them all with the runner's rules (``operations/step_identity.py``). A stored result is
reused only when the whole fingerprint matches. A step makes a table or a grid (``schema/grids.py``).

A step can name **its own chart** (``Step.chart``): a function of the project that draws its input and
output as a Plotly figure. Each drawing has a record of its own (``ChartRun``), appended to
``data/charts.jsonl`` and never edited, so a step's records mean what they always did (DATA.md → "A step's
own chart"; decided in #537).
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import ClassVar, Literal

from pydantic import Field, field_validator, model_validator
from typing_extensions import TypeAliasType

from latris.schema._base import SchemaModel
from latris.schema.common import Check, HumanActor, Provenanced, now_utc
from latris.schema.fingerprint import Fingerprint
from latris.schema.grids import GridSummary
from latris.schema.ids import validate_id
from latris.schema.shapes import ShapesLayer

# A name a recipe gives something: the recipe itself (its file is named for it), a step, a dataset's local
# name. Safe as a file name on every platform, and never a path.
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
# ``<file under data/>:<function>``: a forward-slash path to a Python file, and a Python name.
_RUN = re.compile(r"(?P<file>[^:\\]+\.py):(?P<function>[A-Za-z_][A-Za-z0-9_]*)")

# A setting's value: anything a YAML file holds. Written exactly as given, and recorded exactly as run.
Setting = TypeAliasType(  # type: ignore[misc]
    "Setting", "bool | int | float | str | None | list[Setting] | dict[str, Setting]",
)

DataType = Literal["table", "grid", "shapes"]  # what a step produced

# The checks Latris has by name (``operations/step_checks.py`` says what each holds a table to).
BUILT_IN_CHECKS = ("no-new-missing", "rows-unchanged", "key-unique", "columns-present", "in-range")

# The sentence a report prints beside what the runner observed (DATA.md → "What a step read: observed, not guaranteed").
OBSERVED_NOTE = (
    "This lists what the runner saw the step open, start or connect to while its function ran, beyond its "
    "own code and Python's own files. It is what was seen, not everything the step read: reads made "
    "through compiled libraries (Parquet through pyarrow, HDF5) and inside child processes aren't seen."
)


# The sentence a report prints beside a run's code identity (DATA.md → "What ran: four identities").
CODE_NOTE = (
    "The code identity covers the step's file, its checks' files and every file of the project they import, "
    "directly or through others, found by reading their imports. It doesn't cover code loaded dynamically (by "
    "a name worked out while the step runs) or compiled libraries; installed packages are covered by their "
    "versions, in the environment."
)


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


def valid_name(value: str, what: str) -> str:
    """*value* when it can name a recipe, a step or a dataset in a recipe; ``ValueError`` saying why not."""
    if not isinstance(value, str) or not _NAME.fullmatch(value) or ".." in value:
        raise ValueError(
            f"{what} {value!r} can't be used as a name: use letters, digits, '_', '-' and '.', "
            "starting with a letter, a digit or '_'"
        )
    return value


def split_run(run: str) -> tuple[str, str]:
    """``steps/clean.py:tidy`` as (``steps/clean.py``, ``tidy``); ``ValueError`` when it isn't written so."""
    match = _RUN.fullmatch(run) if isinstance(run, str) else None
    if match is None or any(part in ("", ".", "..") for part in match["file"].split("/")):
        raise ValueError(
            f"run {run!r} isn't '<file>:<function>': name a Python file under data/steps/ and a function in it, "
            "as in 'steps/clean.py:tidy'"
        )
    return match["file"], match["function"]


class StepCheck(_Base):
    """One check a step lists: a condition held on every run's output.

    Either ``check`` names a built-in one (``BUILT_IN_CHECKS``) or ``run`` names a function of the project,
    written as a step's is (``steps/checks.py:no_negative_totals``), that takes the output and returns a
    list of problems, empty when it holds. ``params`` are the check's settings, written exactly."""

    check: str | None = None
    run: str | None = None
    params: dict[str, Setting] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _one_of_them(self) -> StepCheck:
        if (self.check is None) == (self.run is None):
            raise ValueError("a check has either 'check' (a built-in one: "
                             f"{', '.join(BUILT_IN_CHECKS)}) or 'run' (a function, as 'steps/checks.py:name'), "
                             "and not both")
        if self.check is not None and self.check not in BUILT_IN_CHECKS:
            raise ValueError(f"there is no built-in check {self.check!r} (there are: {', '.join(BUILT_IN_CHECKS)}); "
                             "a check of your own is a function, named under 'run'")
        if self.run is not None:
            split_run(self.run)
        return self

    @property
    def name(self) -> str:
        """What the check is called in a record and a message: its built-in name, or its function as written."""
        return self.check if self.check is not None else str(self.run)

    @property
    def file(self) -> str | None:
        """A function check's file, from ``data/``; None for a built-in one."""
        return split_run(self.run)[0] if self.run is not None else None

    @property
    def function(self) -> str | None:
        return split_run(self.run)[1] if self.run is not None else None


class Review(Check):
    """A person's check of a step: a review of its **definition** (DATA.md → "Trust").

    ``how`` says how it was made: by reading the step's ``code``, or by its ``behaviour`` (looking at what a
    run of it did). ``definition`` is the fingerprint of what was reviewed: the step's code, settings,
    docstring, checks and key (``operations/step_review.py`` defines it). The review stands while the
    step's definition still has that fingerprint, so a change to any of them clears it, an edit to the
    code in an editor included. ``run_id`` names the run of the step the review was made with, when there
    was one: its record holds the versions the step was reviewed under, so a later run under other
    versions can be said to be that, without clearing the review."""

    how: Literal["code", "behaviour"] | None = None
    definition: Fingerprint | None = None
    run_id: str | None = None

    @field_validator("run_id")
    @classmethod
    def _of_a_run(cls, value: str | None) -> str | None:
        return None if value is None else validate_id(value, kind="data-run")


class Step(Provenanced):
    """One step of a recipe: a function, what it reads and its settings.

    ``inputs`` maps each data argument of the function to where it comes from: a dataset's local name in
    the recipe, or another step's name. ``params`` are the function's settings (its keyword-only
    parameters), written exactly. ``key`` names the columns that identify a row of its output, for a view
    of what changed (#364). ``keep`` marks a step whose result a full run stores though it is no output.
    ``chart`` names the step's own chart, written as ``run`` is (``steps/charts.py:levels``): a function
    that takes the step's output and returns a Plotly figure (DATA.md → "A step's own chart"). It is a way
    of looking at the step, no part of what a review of it or a sign-off about it covers, and a recipe's
    file leaves it out for a step that names none.
    ``checks`` are conditions held on every run's output: one that fails marks that output as failed.
    It carries the provenance fields like every authored thing: who or what wrote it, and whether a person
    has checked it. Its check is a ``Review``: of its definition, and it says how it was made."""

    id: str
    name: str
    run: str
    checked: Review | None = None
    inputs: dict[str, str] = Field(default_factory=dict)
    params: dict[str, Setting] = Field(default_factory=dict)
    key: list[str] = Field(default_factory=list)
    keep: bool = False
    checks: list[StepCheck] = Field(default_factory=list)
    chart: str | None = None

    OMIT_WHEN_DEFAULT: ClassVar[tuple[str, ...]] = ("chart",)

    @field_validator("id")
    @classmethod
    def _step_id(cls, value: str) -> str:
        return validate_id(value, kind="step")

    @field_validator("name")
    @classmethod
    def _step_name(cls, value: str) -> str:
        return valid_name(value, "step")

    @field_validator("run")
    @classmethod
    def _file_and_function(cls, value: str) -> str:
        split_run(value)
        return value

    @field_validator("chart")
    @classmethod
    def _chart_file_and_function(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                split_run(value)
            except ValueError:
                raise ValueError(f"chart {value!r} isn't '<file>:<function>': name a Python file under "
                                 "data/steps/ and a function in it, as in 'steps/charts.py:levels'") from None
        return value

    @property
    def file(self) -> str:
        """The step's file, from ``data/``."""
        return split_run(self.run)[0]

    @property
    def function(self) -> str:
        return split_run(self.run)[1]


class Recipe(_Base):
    """A recipe: datasets, steps wired into a graph, and the steps whose results it keeps.

    ``datasets`` gives each dataset the recipe reads a local name (what a step's ``inputs`` say) and holds
    its ID. ``outputs`` are step names. Whether the wiring fits the functions is not a matter for this
    model: ``latris data recipe check`` says (``operations/recipes.py``)."""

    id: str
    name: str
    datasets: dict[str, str] = Field(default_factory=dict)
    steps: list[Step] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _recipe_id(cls, value: str) -> str:
        return validate_id(value, kind="recipe")

    @field_validator("name")
    @classmethod
    def _recipe_name(cls, value: str) -> str:
        return valid_name(value, "recipe")

    @field_validator("datasets")
    @classmethod
    def _dataset_names(cls, value: dict[str, str]) -> dict[str, str]:
        for local, dataset_id in value.items():
            valid_name(local, "dataset name")
            validate_id(dataset_id, kind="dataset")
        return value


class ColumnSummary(_Base):
    """One column of a step's output, summarised over every row.

    ``type`` is the column's type as a table's fingerprint names it (``operations/_table_identity.py``).
    ``minimum`` and ``maximum`` are numbers for a numeric column, ISO dates and times for a date column and
    text for a text column; ``mean`` and ``std`` (the sample standard deviation) are given for numbers
    only. A statistic that doesn't apply, or that no value gives, is None."""

    name: str
    type: str
    missing: int
    distinct: int
    minimum: float | str | None = None
    maximum: float | str | None = None
    mean: float | None = None
    std: float | None = None


class ShapesSummary(ShapesLayer):
    """The shapes a step returned: what the layer holds (``ShapesLayer``) and each attribute column's
    statistics over every feature (``columns``; the geometry isn't one of them)."""

    columns: list[ColumnSummary] = Field(default_factory=list)


class CheckResult(_Base):
    """What one check found on one run's output: the check as the step listed it (``check`` is its built-in
    name or its function as written, ``params`` its settings), whether it held, and each problem in words
    when it didn't."""

    check: str
    params: dict[str, Setting] = Field(default_factory=dict)
    passed: bool
    problems: list[str] = Field(default_factory=list)


class Seen(_Base):
    """One thing the runner saw a step do that it wasn't handed: a ``file`` it opened (``what`` is its path
    from the project's folder when it is inside it, and its file name alone, with ``outside`` True, when it
    isn't, so no path of the machine is committed; ``mode`` says whether it was opened to ``read`` or to
    ``write``), a ``process`` it started (``what`` is the program) or a ``network`` connection it made
    (``what`` is the address)."""

    kind: Literal["file", "process", "network"]
    what: str
    mode: Literal["read", "write"] | None = None
    outside: bool = False


class Observation(_Base):
    """What the runner observed while a step's function ran: each thing seen, once, in the order first
    seen (``more`` counts those beyond the ones listed), and the sentence a report prints with it. Evidence,
    not a guarantee: ``note`` says what can't be seen."""

    seen: list[Seen] = Field(default_factory=list)
    more: int = 0
    note: str = OBSERVED_NOTE


class CodeIdentity(_Base):
    """The code a step ran: each file of the project it ran, by its path from ``data/`` and the fingerprint
    of its text (line endings read as ``\\n``); the project's ``commit`` when it ran ("" before a first
    commit) and whether any of those files was ``uncommitted`` (changed since, or not in git). ``note``
    says, for a report, what this doesn't cover."""

    files: dict[str, Fingerprint] = Field(default_factory=dict)
    commit: str = ""
    uncommitted: bool = False
    note: str = CODE_NOTE


class Environment(_Base):
    """Where a step ran: the Python version and implementation, the platform (operating system and
    machine), and every installed distribution with its version, by its normalised name."""

    python: str
    implementation: str
    platform: str
    packages: dict[str, str] = Field(default_factory=dict)


class StepRun(_Base):
    """What one run of one step did. Appended to ``data/runs.jsonl``; never edited.

    ``inputs`` holds the fingerprint of each data argument as the step was handed it, and ``params`` its
    settings. A run whose function returned a table says what it produced: the output's fingerprint (of the
    table, defined in ``operations/_table_identity.py``), the object the store holds it as (``stored_as``,
    the fingerprint of its Parquet bytes), its type, rows, columns and each column's statistics. A step
    that raised has ``error`` and no output.

    A run whose function returned a grid has ``output_type`` ``grid`` and describes it in ``grid``. Its
    ``output`` is the grid's fingerprint (``operations/_grid_identity.py``) and ``stored_as`` its tree in the
    store, as Zarr. ``lazy`` is True for a grid that was never computed for its own sake (a dask-backed one
    from a step that is neither an output nor marked ``keep``): it has no ``output``, nothing stored and no
    statistics, and a step that reads it records, as that input's fingerprint, the ``fingerprint`` of the run
    that made it.

    A run whose function returned shapes (a ``geopandas.GeoDataFrame``) has ``output_type`` ``shapes`` and
    describes them in ``shapes``: the layer and each attribute column's statistics. Its ``output`` is the
    shapes' fingerprint (``operations/_shapes_identity.py``) and ``stored_as`` their object in the store, as
    GeoParquet.

    ``checks`` holds the result of each check the step lists. When one failed the output is a failed one:
    ``succeeded`` is False and ``error`` names the checks, though the output is still described (so it can
    be looked at), and nothing reads it.

    ``observed`` is what the runner saw the step read beyond what it was handed (None when whatever wrote
    the record didn't listen). ``isolated`` is True only when whatever ran the step did so with nothing but
    the recipe's declared data present and no network; Latris's own runner never sets it.

    ``fingerprint`` is the step's identity: its data (``inputs``), settings (``params`` and its checks), code
    (``code``) and environment (``environment``), with the version of the runner's rules (``rules``);
    ``operations/step_identity.py`` defines it. A later run reuses this run's output only when the whole
    fingerprint matches. They are None when whatever wrote the record didn't establish them (a step whose
    inputs couldn't be read, or another writer that couldn't tell), and a record with no fingerprint is
    never reused."""

    id: str
    step_id: str
    step: str  # the step's name when it ran
    recipe_id: str
    recipe: str  # the recipe's name when it ran
    recipe_commit: str  # the project's commit the recipe was read at ("" before a first commit)
    inputs: dict[str, Fingerprint] = Field(default_factory=dict)
    params: dict[str, Setting] = Field(default_factory=dict)
    succeeded: bool
    error: str | None = None
    output: Fingerprint | None = None
    stored_as: Fingerprint | None = None
    output_type: DataType | None = None
    rows: int | None = None
    columns: list[ColumnSummary] = Field(default_factory=list)
    grid: GridSummary | None = None
    lazy: bool = False
    shapes: ShapesSummary | None = None
    checks: list[CheckResult] = Field(default_factory=list)
    observed: Observation | None = None
    isolated: bool = False
    fingerprint: Fingerprint | None = None
    code: CodeIdentity | None = None
    environment: Environment | None = None
    rules: int | None = None
    author: HumanActor
    started_at: datetime = Field(default_factory=now_utc)
    duration_seconds: float

    @property
    def failed_checks(self) -> list[CheckResult]:
        """The checks that didn't hold on this run's output."""
        return [c for c in self.checks if not c.passed]

    @field_validator("id")
    @classmethod
    def _run_id(cls, value: str) -> str:
        return validate_id(value, kind="data-run")

    @field_validator("step_id")
    @classmethod
    def _of_a_step(cls, value: str) -> str:
        return validate_id(value, kind="step")

    @field_validator("recipe_id")
    @classmethod
    def _of_a_recipe(cls, value: str) -> str:
        return validate_id(value, kind="recipe")


class ChartRun(_Base):
    """One drawing of a step's own chart (``Step.chart``). Appended to ``data/charts.jsonl``; never edited.

    ``run_id`` is the run of the step whose output it drew, ``output`` that output's fingerprint and
    ``inputs`` the fingerprints of what the step was handed. ``chart`` is the function as the recipe named
    it, ``code`` its code (its file and every project file it imports, as a step's is), and ``fingerprint``
    the drawing's identity over them all (``operations/step_charts.py``): a later run draws again only when
    it differs, and reusing a drawing appends nothing. ``figure`` is the object the store holds the
    figure's Plotly JSON as, and ``size`` its bytes. A drawing that failed (the function raised, returned
    no figure, made one over the size cap, or did what the read rule stops) has ``error`` and no figure;
    the step's own record is untouched by it. ``observed`` is what the runner saw the function read, as for
    a step.

    Who made it, where and when are said as a run's record says them: ``author``, ``environment`` (which is
    no part of the drawing's identity: another machine reuses the figure), ``recipe_commit``, ``started_at``
    and ``duration_seconds``."""

    id: str
    step_id: str
    step: str  # the step's name when it was drawn
    recipe_id: str
    recipe: str  # the recipe's name when it was drawn
    recipe_commit: str  # the project's commit the recipe was read at ("" before a first commit)
    run_id: str
    chart: str
    inputs: dict[str, Fingerprint] = Field(default_factory=dict)
    output: Fingerprint
    succeeded: bool
    error: str | None = None
    figure: Fingerprint | None = None
    size: int | None = None
    observed: Observation | None = None
    fingerprint: Fingerprint
    code: CodeIdentity
    environment: Environment
    rules: int
    author: HumanActor
    started_at: datetime = Field(default_factory=now_utc)
    duration_seconds: float

    @field_validator("id")
    @classmethod
    def _chart_run_id(cls, value: str) -> str:
        return validate_id(value, kind="chart-run")

    @field_validator("run_id")
    @classmethod
    def _of_a_run(cls, value: str) -> str:
        return validate_id(value, kind="data-run")

    @field_validator("step_id")
    @classmethod
    def _of_a_step(cls, value: str) -> str:
        return validate_id(value, kind="step")

    @field_validator("recipe_id")
    @classmethod
    def _of_a_recipe(cls, value: str) -> str:
        return validate_id(value, kind="recipe")


class Combination(_Base):
    """What a combined draft replaces (``data step combine``; DATA.md → "Combining steps"): the recipe's
    consecutive ``steps``, by ID and in order (the last is the draft's ``replaces``), with their ``names``.
    ``output`` is the fingerprint of the last one's output on the same inputs when the draft was tried, and
    ``difference`` the first place the draft's output differs from it, in words (None when they are
    identical, or nothing has run the draft yet). ``basis`` is the fingerprint of what the steps replaced were
    compared as (the recipe, their code and what it imports, and the datasets they read), as a draft's
    ``basis`` is of what the draft was tried against: when it changes, the draft is discarded. A combined
    draft is kept only when its output's fingerprint is ``output``."""

    steps: list[str]
    names: list[str]
    output: Fingerprint | None = None
    difference: str | None = None
    basis: Fingerprint | None = None


class DraftStep(_Base):
    """A step tried before it joins its recipe (DATA.md → "Seeing each step": "A draft step").

    ``step`` is the step as it was tried: a new one, or one of the recipe's (``replaces`` is its ID) with new
    settings or code. ``run`` is what it did, recorded here and nowhere else: a draft's run isn't appended to
    ``data/runs.jsonl``. A draft an AI wrote from a description (``data step propose``) has no run (None)
    until a person tries it; its ``tried_at`` is when it was written. ``basis`` is the fingerprint of what it
    was tried against (the recipe, the code of the step and of every step it needs, and the datasets they
    read): when that changes, the draft is discarded. ``copied`` lists the files under ``data/`` copied in for
    it (a template's, or the code a proposal wrote), which go with it when it is discarded and are committed
    with it when it is kept. ``written`` holds the fingerprint of each file a proposal wrote for it, so that
    file goes with it only while nobody has edited it. A draft is kept in ``.graph-tooling/drafts/``, on this
    machine only, and never committed. ``combines`` is set on a draft that replaces several consecutive steps
    of the recipe with one (``Combination``). ``code`` is the step's code as it was sent with the try, by a
    client of a server whose host runs steps: each file's path from ``data/`` and its text. The project's file
    is written from it only when the draft is kept, and ``basis`` covers it."""

    id: str
    recipe_id: str
    recipe: str  # the recipe's name when it was tried
    step: Step
    replaces: str | None = None
    basis: Fingerprint
    copied: list[str] = Field(default_factory=list)
    written: dict[str, Fingerprint] = Field(default_factory=dict)
    run: StepRun | None = None
    combines: Combination | None = None
    code: dict[str, str] = Field(default_factory=dict)
    tried_at: datetime = Field(default_factory=now_utc)

    @field_validator("id")
    @classmethod
    def _draft_id(cls, value: str) -> str:
        return validate_id(value, kind="draft")
