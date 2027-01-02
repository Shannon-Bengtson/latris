"""A recipe run handed to a runner a host supplies (docs/engineering/DATA.md → "Where it runs").

A server that hosts Latris for other people runs no step code in its own process. Whoever hosts it can
supply a **runner** (``operations/recipe_runner.py``): it is handed a ``RunRequest``, answers with a run id,
and can then be asked for the run's ``RunState`` and, once it has finished, its ``RunResults``.

**A request is self-contained.** It holds the recipe, the text of every code file its steps use, each
dataset they read named by the fingerprint of its bytes, and the steps whose tables are asked for; for a
draft step (DATA.md → "A draft step"), the draft. A run of a recipe also names the steps whose own chart it
asks for, and holds each chart function's code beside its step's. Nothing in it names a folder, a machine or
a project, so where the run happens is the runner's business: the same machine, another one, or many workers.

``SubmittedRun`` is the server's own note of a run it handed over: a file under ``.graph-tooling/runs/``, on
that machine only and never committed. It is what the results are checked against when they come back.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, ClassVar, Literal

from pydantic import Field, SerializerFunctionWrapHandler, field_validator, model_serializer, model_validator

from latris.schema._base import SchemaModel
from latris.schema.common import HumanActor, now_utc
from latris.schema.datasets import DatasetKind
from latris.schema.fingerprint import Fingerprint
from latris.schema.ids import validate_id
from latris.schema.recipes import ChartRun, DraftStep, Recipe, Step, StepRun, split_run

# What a runner may call a run: safe as a file name on every platform, and never a path.
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")
# How a dataset's bytes are read (a file name's ending, as `csv`): a request's input is written under it.
_FORMAT = re.compile(r"[a-z0-9]{1,16}")

# Where a run stands. ``finished`` means the runner ran it to its end: a step of it may still have failed,
# which its record says. ``failed`` means the run itself couldn't be carried out, or its results were refused.
RunStateName = Literal["queued", "running", "finished", "failed", "cancelled"]
ENDED = ("finished", "failed", "cancelled")


class _Base(SchemaModel):
    """Shared base for this module's models (strict; see ``schema._base``)."""


def valid_run_id(value: str) -> str:
    """*value* when a runner may call a run that; ``ValueError`` saying why not."""
    if not isinstance(value, str) or not _RUN_ID.fullmatch(value):
        raise ValueError(f"run id {value!r} can't be used: letters, digits, '_' and '-', at most 100, "
                         "starting with a letter or a digit")
    return value


def valid_code_path(value: str) -> str:
    """*value* when it is a code file's path from ``data/``: a Python file under ``steps/``, written with
    forward slashes and no ``.`` or ``..`` part; ``ValueError`` otherwise."""
    parts = value.split("/") if isinstance(value, str) else []
    if (len(parts) < 2 or parts[0] != "steps" or "\\" in value or ":" in value or not value.endswith(".py")
            or any(part in ("", ".", "..") for part in parts)):
        raise ValueError(f"code file {value!r} isn't a Python file under steps/, as 'steps/clean.py' is")
    return value


class RunInput(_Base):
    """One dataset a run reads: the registered dataset it is (``dataset_id``), the ``fingerprint`` of its
    bytes (the object holding them in the project's store), by which the runner is given them, their
    ``format`` (``csv``, ``tsv``, ``zarr``), which says how they are read, and their ``kind`` (a table, a
    grid). A dataset whose bytes are a folder (a Zarr grid) is a tree in the store: ``fingerprint`` names its
    manifest, and ``objects`` every other object the runner is given of it, each file the manifest lists.

    A table that some step of the run asks for lazily (DATA.md → "A large table, lazily") also carries the
    copy of its table its registration names, when it has one: ``table_stored_as`` is that Parquet object and
    ``table_fingerprint`` the table's fingerprint, as ``Dataset`` names them, so the step is handed a scan of
    the copy wherever it runs. The copy is among ``objects`` too, unless it is the dataset's own object (a
    Parquet file's). Both fields or neither; while unset they are left out of the request as it is written,
    so a request with no copy reads as it always did."""

    # Left out of the request as written while unset (``_written``), as ``Dataset`` leaves them out of its file.
    OMIT_WHEN_DEFAULT: ClassVar[tuple[str, ...]] = ("table_stored_as", "table_fingerprint")

    dataset_id: str
    fingerprint: Fingerprint
    format: str
    kind: DatasetKind = "table"
    objects: list[Fingerprint] = Field(default_factory=list)
    table_stored_as: Fingerprint | None = None
    table_fingerprint: Fingerprint | None = None

    @field_validator("dataset_id")
    @classmethod
    def _a_dataset(cls, value: str) -> str:
        return validate_id(value, kind="dataset")

    @field_validator("format")
    @classmethod
    def _a_format(cls, value: str) -> str:
        if not _FORMAT.fullmatch(value):
            raise ValueError(f"format {value!r} isn't a file name's ending, as 'csv' is")
        return value

    @model_validator(mode="after")
    def _a_copy(self) -> RunInput:
        if (self.table_stored_as is None) != (self.table_fingerprint is None):
            raise ValueError("a table's copy is named by both 'table_stored_as' and 'table_fingerprint', or neither")
        if self.table_stored_as is not None:
            if self.kind != "table":
                raise ValueError(f"only a table has a copy of its table: this input is a {self.kind}")
            if self.table_stored_as != self.fingerprint and self.table_stored_as not in self.objects:
                raise ValueError("the copy 'table_stored_as' names isn't among the objects the runner is given")
        return self

    @model_serializer(mode="wrap")
    def _written(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        for name in self.OMIT_WHEN_DEFAULT:
            if getattr(self, name) is None:
                data.pop(name, None)
        return data


class RunRequest(_Base):
    """One run of a recipe, whole: everything a runner needs and nothing about where it runs.

    ``recipe`` is the recipe as committed. ``draft`` is a draft step to try on it (None: a run of the
    recipe), and ``replaces`` the ID of the recipe's step the draft is a new version of (None: a new step);
    ``to_run`` is the recipe the run follows, the draft in it. ``code`` holds each code file the run's steps
    use (their own, their checks', and every project file those import), by its path from ``data/``, as
    text; ``uncommitted`` names those that differed from ``recipe_commit`` when the request was made.
    ``inputs`` gives each dataset the run reads, by the name the recipe gives it. ``outputs`` are the steps
    whose tables are asked for: nothing else of the run is kept. ``author`` is the person who asked.

    ``charts`` are the steps whose own chart (``Step.chart``) the run is asked to draw, each after its step
    (none: no chart is drawn, as for a try). Each names a chart, and ``code`` then holds that chart's file
    too (and every project file it imports). While empty it is left out of the request as it is written, so
    a request that asks for no chart reads as it always did."""

    # Left out of the request as written while empty (``_written``).
    OMIT_WHEN_EMPTY: ClassVar[tuple[str, ...]] = ("charts",)

    recipe: Recipe
    draft: Step | None = None
    replaces: str | None = None
    code: dict[str, str] = Field(default_factory=dict)
    uncommitted: list[str] = Field(default_factory=list)
    inputs: dict[str, RunInput] = Field(default_factory=dict)
    outputs: list[str]
    charts: list[str] = Field(default_factory=list)
    recipe_commit: str = ""
    author: HumanActor
    requested_at: datetime = Field(default_factory=now_utc)

    @field_validator("code")
    @classmethod
    def _code_paths(cls, value: dict[str, str]) -> dict[str, str]:
        for path in value:
            valid_code_path(path)
        return value

    @model_validator(mode="after")
    def _whole(self) -> RunRequest:
        if self.replaces is not None:
            if self.draft is None:
                raise ValueError("'replaces' names the step a draft is a new version of: there is no draft")
            if self.replaces not in {s.id for s in self.recipe.steps}:
                raise ValueError(f"'replaces' is {self.replaces}, which is no step of recipe {self.recipe.name!r}")
        names = {s.name for s in self.to_run.steps}
        if not self.outputs:
            raise ValueError("a run request asks for at least one step's table (outputs)")
        unknown = [name for name in self.outputs if name not in names]
        if unknown:
            raise ValueError(f"outputs {unknown} name no step of recipe {self.recipe.name!r}")
        for name, item in self.inputs.items():
            if self.recipe.datasets.get(name) != item.dataset_id:
                raise ValueError(f"input {name!r} isn't a dataset of recipe {self.recipe.name!r} under that name")
        stray = [path for path in self.uncommitted if path not in self.code]
        if stray:
            raise ValueError(f"'uncommitted' names code files the request doesn't hold: {stray}")
        by_name = {s.name: s for s in self.to_run.steps}
        if len(set(self.charts)) != len(self.charts):
            raise ValueError("'charts' names a step twice")
        for name in self.charts:
            step = by_name.get(name)
            if step is None or step.chart is None:
                raise ValueError(f"'charts' names {name!r}, which is no step of recipe {self.recipe.name!r} with "
                                 "a chart of its own")
            if split_run(step.chart)[0] not in self.code:
                raise ValueError(f"'charts' names {name!r}, and the request doesn't hold its chart's code "
                                 f"({split_run(step.chart)[0]})")
        return self

    @model_serializer(mode="wrap")
    def _written(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        for name in self.OMIT_WHEN_EMPTY:
            if not getattr(self, name):
                data.pop(name, None)
        return data

    @property
    def to_run(self) -> Recipe:
        """The recipe the run follows: ``recipe`` with the draft in place of the step it replaces, or added
        at the end; ``recipe`` itself when there is no draft."""
        if self.draft is None:
            return self.recipe
        if self.replaces is None:
            steps = [*self.recipe.steps, self.draft]
        else:
            steps = [self.draft if s.id == self.replaces else s for s in self.recipe.steps]
        return self.recipe.model_copy(update={"steps": steps})


class RunState(_Base):
    """Where a run stands, as its runner says: ``queued`` (``place`` is its place in the queue, 1 the next to
    start, when the runner can tell), ``running`` (``step`` is the step at work, when it can tell),
    ``finished``, ``failed`` (``error`` says why, in words) or ``cancelled``."""

    run_id: str
    state: RunStateName
    place: int | None = None
    step: str | None = None
    error: str | None = None

    @field_validator("run_id")
    @classmethod
    def _run_id(cls, value: str) -> str:
        return valid_run_id(value)


class RunResults(_Base):
    """What a finished run made: the record of each step it ran, in the order they ran (the last one failed
    when the run stopped at it), and for each step whose table was asked for, the fingerprint of the object
    that holds it (its record's ``stored_as``), by which its bytes are then asked for.

    ``isolated`` is the runner saying how the whole run happened: True only when nothing but the recipe's
    declared data was present and there was no network. Every record of the run says the same.

    ``charts`` are the drawings of the steps' own charts the request asked for (``RunRequest.charts``), each
    as a run here records one (``ChartRun``): its ``run_id`` is the id of its step's record in ``steps``, and
    a drawing that succeeded names its ``figure``, whose bytes are then asked for as an output's are. A
    runner that draws no chart gives none."""

    run_id: str
    isolated: bool
    steps: list[StepRun]
    outputs: dict[str, Fingerprint] = Field(default_factory=dict)
    charts: list[ChartRun] = Field(default_factory=list)

    @field_validator("run_id")
    @classmethod
    def _run_id(cls, value: str) -> str:
        return valid_run_id(value)


class ComparedRun(_Base):
    """The second run of a combine (DATA.md → "Combining steps"): the steps a combined draft replaces, run as
    they are by the same runner, so the draft's output can be compared with theirs.

    ``run_id`` is the runner's id for it and ``request`` what was handed over: the recipe as it stands, asked
    for the last of those steps' output. ``steps`` are the steps the draft replaces, by ID and in order, with
    their ``names``; ``basis`` is the fingerprint of what they were compared as (``Combination.basis``)."""

    run_id: str
    request: RunRequest
    steps: list[str]
    names: list[str]
    basis: Fingerprint

    @field_validator("run_id")
    @classmethod
    def _run_id(cls, value: str) -> str:
        return valid_run_id(value)


class RefusedChart(_Base):
    """A drawing of a step's own chart that a runner returned and the server didn't take: the ``step`` its
    line named, and ``error``, why it was refused. Nothing of it is stored; the step's record stands."""

    step: str
    error: str


class SubmittedRun(_Base):
    """The server's note of a run it handed to the runner, kept until a day after it ends.

    ``kind`` is ``run`` (a run of the recipe), ``try`` (a draft step tried) or ``combine`` (a draft tried in
    place of consecutive steps, and those steps run as they are beside it: ``compared`` is that second run,
    and the note's state is of the two together). ``request`` is what was handed over.
    ``state``, ``place``, ``step`` and ``error`` are the run's state as last known. ``settled_at`` is
    when the run ended for the server: its results were checked and stored, or refused (``state`` is then
    ``failed`` and ``error`` says what was wrong with them), or the runner said it failed or was cancelled.

    Once a run of the recipe is settled, ``steps`` are its records as stored (appended to ``data/runs.jsonl``
    and committed as ``commit_sha``) and ``outputs`` the fingerprint of each output's table; ``charts`` are
    the drawings of the steps' own charts it took, as stored (appended to ``data/charts.jsonl`` in the same
    commit), and ``charts_refused`` the drawings the runner returned that didn't pass their checks, each with
    why (they are stored nowhere else, and a try's or a combine's are all refused: it asks for none). Once a try is,
    ``draft`` is the draft it made (a try of a draft that was already there, in place, carries that draft from
    the start, and once settled it is the same draft with its run), ``view`` its view
    (``operations/step_view.StepView``, as JSON) and ``ran``
    the steps run for it. ``basis``, ``copied``, ``sample`` and ``listed`` are a try's own: what it was tried
    against, the template files copied in for it, and how much of each table its view shows. ``code`` is a
    try's too: the step's code as it was sent with the try (each file's path from ``data/`` and its text),
    which the project doesn't hold until the draft is kept."""

    run_id: str
    kind: Literal["run", "try", "combine"]
    request: RunRequest
    submitted_at: datetime = Field(default_factory=now_utc)
    state: RunStateName = "queued"
    place: int | None = None
    step: str | None = None
    error: str | None = None
    settled_at: datetime | None = None
    isolated: bool = False
    steps: list[StepRun] = Field(default_factory=list)
    outputs: dict[str, Fingerprint] = Field(default_factory=dict)
    charts: list[ChartRun] = Field(default_factory=list)
    charts_refused: list[RefusedChart] = Field(default_factory=list)
    commit_sha: str | None = None
    basis: Fingerprint | None = None
    copied: list[str] = Field(default_factory=list)
    code: dict[str, str] = Field(default_factory=dict)
    sample: int = 10
    listed: int = 10
    draft: DraftStep | None = None
    view: dict[str, Any] | None = None
    ran: list[str] = Field(default_factory=list)
    compared: ComparedRun | None = None

    @field_validator("run_id")
    @classmethod
    def _run_id(cls, value: str) -> str:
        return valid_run_id(value)

    @model_validator(mode="after")
    def _two_runs(self) -> SubmittedRun:
        if (self.kind == "combine") != (self.compared is not None):
            raise ValueError("a combine, and only a combine, has the run it is compared with ('compared')")
        return self

    @property
    def settled(self) -> bool:
        return self.settled_at is not None
