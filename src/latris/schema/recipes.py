"""Recipes, steps and the record of a step's run (docs/engineering/DATA.md → "The recipe", "Running a recipe").

A **recipe** is a committed file, ``data/recipes/<name>.yaml``: the datasets it starts from, the steps it
wires into a graph, and the steps whose results it keeps. A **step** names a plain Python function in the
project (``data/steps/``), where each of the function's data inputs comes from, and its settings. A
**step run** is what one run of one step did, appended to ``data/runs.jsonl`` and never edited.

Only tables are run so far; the fingerprints of code and environment, and reuse of stored results, are #359.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator
from typing_extensions import TypeAliasType

from latris.schema._base import SchemaModel
from latris.schema.common import HumanActor, Provenanced, now_utc
from latris.schema.fingerprint import Fingerprint
from latris.schema.ids import validate_id

# A name a recipe gives something: the recipe itself (its file is named for it), a step, a dataset's local
# name. Safe as a file name on every platform, and never a path.
_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}")
# ``<file under data/>:<function>``: a forward-slash path to a Python file, and a Python name.
_RUN = re.compile(r"(?P<file>[^:\\]+\.py):(?P<function>[A-Za-z_][A-Za-z0-9_]*)")

# A setting's value: anything a YAML file holds. Written exactly as given, and recorded exactly as run.
Setting = TypeAliasType(  # type: ignore[misc]
    "Setting", "bool | int | float | str | None | list[Setting] | dict[str, Setting]",
)

DataType = Literal["table"]  # what a step produced; grids and shapes come with #370 and #371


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


class Step(Provenanced):
    """One step of a recipe: a function, what it reads and its settings.

    ``inputs`` maps each data argument of the function to where it comes from: a dataset's local name in
    the recipe, or another step's name. ``params`` are the function's settings (its keyword-only
    parameters), written exactly. ``key`` names the columns that identify a row of its output, for a view
    of what changed (#364). ``keep`` marks a step whose result a full run stores though it is no output.
    It carries the provenance fields like every authored thing: who or what wrote it, and whether a person
    has checked it."""

    id: str
    name: str
    run: str
    inputs: dict[str, str] = Field(default_factory=dict)
    params: dict[str, Setting] = Field(default_factory=dict)
    key: list[str] = Field(default_factory=list)
    keep: bool = False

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


class StepRun(_Base):
    """What one run of one step did. Appended to ``data/runs.jsonl``; never edited.

    ``inputs`` holds the fingerprint of each data argument as the step was handed it, and ``params`` its
    settings. A run that succeeded says what it produced: the output's fingerprint (of the table, defined
    in ``operations/_table_identity.py``), the object the store holds it as (``stored_as``, the fingerprint
    of its Parquet bytes), its type, rows, columns and each column's statistics. One that failed has
    ``error`` and no output."""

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
    author: HumanActor
    started_at: datetime = Field(default_factory=now_utc)
    duration_seconds: float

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
