"""A test of the model: a recorded expectation with a criterion that holds or doesn't, and its runs.

A test says what to do to the model (``setup``), what to read (``observe``) and what must be true of it
(``criterion``). It is a thing like any other: it carries the provenance fields (where it came from,
whether a person has confirmed it, why it is what it is), and entries can be about it
(``schema/targets.py``). Running one records a :class:`ModelTestRun`: the outcome, what was measured, and
the fingerprint of the model it ran on, so a test whose model has changed since reads as not run.

The kinds of test and how each runs live in ``operations/test_kinds/``; this module is the shape they
share. Design: ``docs/engineering/MODEL_TESTING.md``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from latris.schema._base import SchemaModel
from latris.schema.common import HumanActor, Provenanced, now_utc
from latris.schema.fingerprint import Fingerprint
from latris.schema.recipes import Setting as Value  # a setting's value, or a cell of a table written in a test

# What a run found. A test that has never run, or not since what it reads changed, is "not-run": that is
# worked out (``operations/model_tests.state``), never stored.
TestOutcome = Literal["passed", "failed", "inconclusive"]
TestState = Literal["passed", "failed", "waived", "inconclusive", "not-run"]
TEST_STATES: tuple[str, ...] = ("passed", "failed", "waived", "inconclusive", "not-run")

Expectation = Literal["increases", "decreases", "unchanged"]


class Change(SchemaModel):
    """One input moved for the test: set ``to`` a value (or a state's name), or moved ``by`` an amount
    relative to the model's own value ("+20%", "-5")."""

    target_id: str
    cell: str | None = None  # which of the factor's parameters, when it holds several
    to: float | str | None = None
    by: str | None = None
    mode: Literal["observe", "set"] | None = None  # a state: seen (evidence) or made so (an intervention)

    @model_validator(mode="after")
    def _one_of(self) -> Change:
        if (self.to is None) == (self.by is None):
            raise ValueError("a change sets an input `to` a value or moves it `by` an amount: give one of them")
        return self


class Sweep(SchemaModel):
    """One input taken across a range, the output read at each point (a monotonic test)."""

    target_id: str
    cell: str | None = None
    low: float
    high: float
    points: int = Field(default=11, ge=3, le=201)

    @model_validator(mode="after")
    def _a_range(self) -> Sweep:
        if self.low >= self.high:
            raise ValueError(f"a range runs from its lower end to its upper: {self.low:g} is not below {self.high:g}")
        return self


class Setup(SchemaModel):
    """What to do to the model before reading it. Nothing: the model as it stands."""

    # The saved scenario (its ID) the test starts from: its values are in place before the test's own
    # changes, and for the reading a change is compared with.
    scenario: str | None = None
    changes: list[Change] = Field(default_factory=list)
    sweep: Sweep | None = None


class Observation(SchemaModel):
    """What the test reads: one output of the model, as one number."""

    target_id: str
    cell: str | None = None  # which of the factor's results, when it has several
    metric: str | None = None  # what number of a time series: final, peak, mean, at:T…
    state: str | None = None  # which state's probability, when the output is a distribution


class Counterpart(SchemaModel):
    """The same question asked of another model type of the project: what to change there and what to
    read (an agreement test). Each type has its own inputs, so each side says its own changes."""

    model_type: str
    changes: list[Change] = Field(default_factory=list)
    observe: Observation


# For a quantity: rmse, mae, bias, r2. For a probability over states: log-loss, brier, accuracy. For an
# interval: coverage (the share of held-out observations inside the model's 90% interval).
DataMeasure = Literal["rmse", "mae", "bias", "r2", "log-loss", "brier", "accuracy", "coverage"]
SplitDesign = Literal["none", "temporal", "holdout", "k-fold", "leave-one-out", "grouped"]


class DataSplit(SchemaModel):
    """Which rows of the dataset the model may learn from, and which are held out to test it."""

    # ``none``: the model's values did not come from this dataset, and every row tests it.
    # ``temporal``: rows after a stated time are held out; the model is fitted on the rows before.
    # ``holdout``: a ``fraction`` of the rows, sampled with ``seed``.
    # ``k-fold``: the rows dealt into ``k`` parts with ``seed``, each held out in turn.
    # ``leave-one-out``: each row held out in turn.
    # ``grouped``: every row of one value of the ``group`` column held out together, each value in turn.
    design: SplitDesign = "none"
    after: float | None = None  # temporal: rows later than this time are held out
    fraction: float | None = Field(default=None, gt=0, lt=1)  # holdout: the share of rows held out
    k: int | None = Field(default=None, ge=2)  # k-fold: how many parts
    seed: int | None = None  # holdout, k-fold: what the rows were sampled with
    group: str | None = None  # grouped: the dataset's column that says which group a row is in
    fit: list[str] = Field(default_factory=list)  # what is fitted on the training rows (factor IDs)
    scale: Literal["linear", "log"] = "linear"  # the scale the fit is made on

    @model_validator(mode="after")
    def _coherent(self) -> DataSplit:
        if self.design == "temporal" and self.after is None:
            raise ValueError("a temporal split says the time after which rows are held out")
        if self.design == "none" and (self.after is not None or self.fit):
            raise ValueError("with no split, nothing is held out and nothing is fitted: the model is tested "
                             "as it stands")
        needs = {"holdout": ("fraction", "seed"), "k-fold": ("k", "seed"), "grouped": ("group",)}
        missing = [name for name in needs.get(self.design, ()) if getattr(self, name) is None]
        if missing:
            raise ValueError(f"a {self.design} split states its {' and '.join(missing)}")
        return self


class DataSetup(SchemaModel):
    """A test against data: the observations, the split and the measure. The test owns its split: the
    version of the dataset it was made on and a hash of the rows held out, so the rows can't change
    quietly under it."""

    dataset_id: str  # the dataset's ID, or a recipe output's reference (operations/data_access.py)
    dataset_fingerprint: Fingerprint  # what the test read when it was written (data_access.py)
    time: str = ""  # the dataset's time column, on the model's clock (none where rows have no time)
    column: str  # the column the observed output is compared with (for time to an event: the event column)
    # the binding the column was read from, when the test named none and the output's factor was bound to a
    # column of this data when the test was written (schema/bindings.py)
    binding_id: str | None = None
    where: dict[str, str] = Field(default_factory=dict)  # only the rows with these values: column → value
    also: dict[str, str] = Field(default_factory=dict)  # other outputs fitted on the training rows: ID → column
    split: DataSplit = Field(default_factory=DataSplit)
    held_out: str  # a hash of the held-out rows (time and value)
    measure: DataMeasure = "rmse"


class Independence(SchemaModel):
    """An independence the model's structure implies, against a dataset: the factor the test reads
    (``observe``) and ``of`` are independent given ``given``. The test records the version of the dataset
    it was written for and which column holds each factor."""

    dataset_id: str  # the dataset's ID, or a recipe output's reference (operations/data_access.py)
    dataset_fingerprint: Fingerprint  # what the test read when it was written (data_access.py)
    of: str  # the other factor
    given: list[str] = Field(default_factory=list)  # the factors held fixed
    columns: dict[str, str]  # factor ID → the dataset's column
    # the factors whose column was read from their binding when the test was written: factor ID → binding ID
    bindings: dict[str, str] = Field(default_factory=dict)
    # ``linear``: the partial correlation of the columns. ``rank``: of their ranks (Spearman), which sees
    # any dependence that only rises or only falls, straight or not.
    measure: Literal["linear", "rank"] = "linear"


Refuter = Literal["placebo", "random-common-cause", "subset", "negative-control"]


class Refutation(SchemaModel):
    """An effect estimate put to a refuter: the effect of ``treatment`` on the factor the test reads
    (``observe``), estimated again from a dataset changed in a way with a known answer. ``placebo``
    shuffles the treatment's column and ``negative-control`` reads an outcome the treatment can't affect
    (``control_column``): the estimate must vanish. ``random-common-cause`` adjusts for a column of noise
    and ``subset`` keeps a random ``share`` of the rows: the estimate must not move. The seed is recorded,
    so a run is the same every time."""

    dataset_id: str  # the dataset's ID, or a recipe output's reference (operations/data_access.py)
    dataset_fingerprint: Fingerprint  # what the test read when it was written (data_access.py)
    treatment: str  # factor ID
    refuter: Refuter
    seed: int = 0
    share: float = Field(default=0.8, gt=0.0, lt=1.0)  # subset: the share of rows kept
    control_column: str | None = None  # negative-control: the outcome the treatment can't affect
    adjust: list[str] | None = None  # the adjustment set, when the person gave one (factor IDs)
    columns: dict[str, str] = Field(default_factory=dict)  # factor ID → column, where the person said

    @model_validator(mode="after")
    def _coherent(self) -> Refutation:
        if (self.refuter == "negative-control") != (self.control_column is not None):
            raise ValueError("a negative-control refutation names the column of an outcome the treatment can't "
                             "affect, and no other refuter does")
        return self


class LibraryCheck(SchemaModel):
    """A result the library model this project started from must reproduce
    (``docs/engineering/REPLICATIONS.md``): which model, which of its checks, and the analysis whose
    recorded result the check reads (none when it reads the model's structure)."""

    library_id: str
    check_id: str
    result_kind: str | None = None  # the analysis, as results are told apart
    analysis_key: str | None = None  # (``analysis_results.analysis_identity``)


# What a step test reads of a column of the step's output, over the rows it reads: its smallest and largest
# value, its mean, median, total and sample standard deviation, the largest size of a value whatever its
# sign (``max-abs``: zero only when every value is zero), how many rows there are, how many have no value,
# and how many different values there are.
StepStatistic = Literal["min", "max", "mean", "median", "sum", "std", "max-abs", "count", "missing", "distinct"]
STEP_STATISTICS: tuple[str, ...] = ("min", "max", "mean", "median", "sum", "std", "max-abs", "count", "missing",
                                    "distinct")


class StepInput(SchemaModel):
    """What a step test hands one data argument of the step: a small table written in the test (``rows``,
    each a row as column → value), a fixture ``file`` of the project (a CSV or Parquet file, or a NetCDF
    file, which hands the step a grid; by its path from the project's folder), or a registered ``dataset``
    (its ID). ``dates`` names the columns of ``rows`` or of a CSV file that are read as dates: neither can
    say so itself."""

    rows: list[dict[str, Value]] | None = None
    file: str | None = None
    dataset: str | None = None
    dates: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_of(self) -> StepInput:
        if sum(x is not None for x in (self.rows, self.file, self.dataset)) != 1:
            raise ValueError("what a step is given is one of: rows written in the test, a fixture file of the "
                             "project, or a registered dataset")
        if self.dates and self.dataset is not None:
            raise ValueError("a registered dataset says its own column types: `dates` is for rows written in "
                             "the test and for a CSV file")
        return self


class _Moved(SchemaModel):
    """One thing a step is given that a test moves: a ``setting`` of the step, or a ``column`` of one of its
    data arguments (``input``)."""

    setting: str | None = None
    input: str | None = None
    column: str | None = None

    @model_validator(mode="after")
    def _one_thing(self) -> _Moved:
        if (self.setting is None) == (self.input is None) or (self.input is None) != (self.column is None):
            raise ValueError("a step test moves a setting of the step, or a column of one of its inputs (the "
                             "input and the column): one of the two")
        return self


class StepChange(_Moved):
    """A setting or an input column changed for the test: set ``to`` a value (a column: every row of it),
    or moved ``by`` an amount relative to what it was ("+20%", "-5": a number, or every value of a column)."""

    to: Value = None
    by: str | None = None


class StepSweep(_Moved):
    """A setting taken across a range of values, or an input column multiplied by each factor of a range,
    the output read at each point (a monotonic test)."""

    low: float
    high: float
    points: int = Field(default=11, ge=3, le=201)

    @model_validator(mode="after")
    def _a_range(self) -> StepSweep:
        if self.low >= self.high:
            raise ValueError(f"a range runs from its lower end to its upper: {self.low:g} is not below {self.high:g}")
        return self


class StepSubject(SchemaModel):
    """A test of a step of a recipe (docs/engineering/DATA.md → "Checks and tests"): what the step is given,
    and what is read from its output as one number.

    ``recipe_id`` and ``step_id`` name the step. ``inputs`` hands each of its data inputs a table. The
    step runs with its own settings as the recipe has them, or with ``params`` alone when the test says its
    own (a test that came with a template does: it holds the template's code, whatever settings the project
    uses it with). ``changes`` and ``sweep`` then move a setting or an input column, as a model test's setup
    moves an input.

    The reading is of ``column`` of the output, over the rows whose columns have the values ``where`` says
    (every row when it says none): the ``statistic`` of those rows, or, with no statistic, the value of the
    one row they must then be (a column's value at a key)."""

    recipe_id: str
    step_id: str
    inputs: dict[str, StepInput] = Field(default_factory=dict)
    params: dict[str, Value] | None = None
    changes: list[StepChange] = Field(default_factory=list)
    sweep: StepSweep | None = None
    column: str
    where: dict[str, str] = Field(default_factory=dict)
    statistic: StepStatistic | None = None
    template: str | None = None  # the template whose test this is, when it came with one

    @model_validator(mode="after")
    def _coherent(self) -> StepSubject:
        for change in self.changes:
            if (change.to is None) == (change.by is None):
                raise ValueError("a change sets a setting or a column `to` a value or moves it `by` an amount: "
                                 "give one of them")
        return self


class Criterion(SchemaModel):
    """What must be true of what was read. Which fields a kind of test uses is the kind's to say."""

    expect: Expectation | None = None  # how the output moves when the inputs change
    # Bounds: on the output, in the model's own units (magnitude), or on the factor it changes by
    # (response-size).
    min: float | None = None
    max: float | None = None
    equals: float | None = None  # the value the output must take, in the model's own units
    tolerance: float | None = None  # how far from ``equals`` still counts: an amount, or
    tolerance_relative: bool = False  # … a fraction of ``equals``
    rank: Literal["above", "below"] | None = None  # the output read against another one
    than: Observation | None = None
    choice: str | None = None  # the option the model must choose, by its label (a ``choice`` test)
    # An agreement test whose two outputs are choices: the two model types must choose the same option.
    same_choice: bool = False
    min_rows: int | None = Field(default=None, ge=1)  # a test against data: fewer held-out rows decide nothing

    @model_validator(mode="after")
    def _coherent(self) -> Criterion:
        if self.min is not None and self.max is not None and self.min > self.max:
            raise ValueError(f"the lower bound ({self.min:g}) is above the upper bound ({self.max:g})")
        if self.tolerance is not None and self.tolerance < 0:
            raise ValueError("a tolerance is not negative")
        if (self.rank is None) != (self.than is None):
            raise ValueError("a ranking names both which way (above or below) and the output it is read against")
        return self


class Retirement(SchemaModel):
    """A test taken off the active list. It stays on the record with its runs."""

    rationale: str
    author: HumanActor
    at: datetime = Field(default_factory=now_utc)


class ModelTest(Provenanced):
    """One test. ``rationale`` (a provenance field) is why the model must behave this way."""

    id: str
    model_type: str  # "" for a test of a step (``subject``): a step belongs to no model type
    kind: str  # one of the kinds in ``operations/test_kinds``
    statement: str
    setup: Setup = Field(default_factory=Setup)
    observe: Observation
    other: Counterpart | None = None  # the other model type's side, when the test holds two types to agree
    data: DataSetup | None = None  # the observations and the split, when the test is against data
    independence: Independence | None = None  # an independence the structure implies, against a dataset
    refutation: Refutation | None = None  # an effect estimate put to a refuter, against a dataset
    library: LibraryCheck | None = None  # the library model's check this test is, when it came with one
    # The step of a recipe the test is of, with what it is given and what is read from its output. ``observe``
    # then names the step (its ID), and ``setup`` is empty.
    subject: StepSubject | None = None
    criterion: Criterion
    author: HumanActor
    agent: str | None = None  # the AI that wrote it, when one did
    at: datetime = Field(default_factory=now_utc)
    retired: Retirement | None = None


class ModelTestRegister(SchemaModel):
    tests: list[ModelTest] = Field(default_factory=list)


# The most points of a time series a run keeps (``RunSeries``): a longer one is thinned before it is written.
SERIES_POINTS = 200


class RunSeries(SchemaModel):
    """The output a run read its number from, over the model's run: what a figure of the run draws.

    At most :data:`SERIES_POINTS` points. A longer series is thinned evenly before it is written, keeping its
    first and last points and the points the number was read at (``operations/test_kinds/thin``), so it is a
    picture of the run and not the whole of it."""

    times: list[float]
    values: list[float]  # in the run's ``units``
    time_units: str | None = None

    @model_validator(mode="after")
    def _one_value_a_time(self) -> RunSeries:
        if not self.times or len(self.times) != len(self.values):
            raise ValueError("a series has a value for each time, and at least one")
        return self


class ModelTestRun(SchemaModel):
    """One run of one test. Never edited and never removed: a failure stays on the record."""

    id: str
    test_id: str
    outcome: TestOutcome
    measured: float | None = None  # what was read, in the model's own units
    baseline: float | None = None  # the same output before the changes, when the test compares the two
    units: str | None = None
    # The time series ``measured`` was read from, and the one ``baseline`` was, when the output read runs over
    # time: None for an output that is a single value, a kind of test that reads more than one output, and
    # every run recorded before runs kept one.
    series: RunSeries | None = None
    baseline_series: RunSeries | None = None
    detail: str = ""  # the outcome in a sentence: what was read against what was required
    # A test against data whose held-out rows the model had already been fitted to outside the test: the
    # outcome stands, and is not out of sample.
    contaminated: bool = False
    # What the test asked when it ran (a hash of its kind, setup, observation and criterion), and the model
    # it ran on (``analysis_results.fingerprint``): the run stands while both are as they were.
    definition: str
    model_fingerprint: str
    commit: str | None = None  # the commit the model was at
    uncommitted_changes: bool = False
    latris_version: str = ""
    author: HumanActor
    agent: str | None = None
    at: datetime = Field(default_factory=now_utc)


__all__ = [
    "TEST_STATES",
    "Change",
    "Criterion",
    "Expectation",
    "ModelTest",
    "ModelTestRegister",
    "ModelTestRun",
    "Observation",
    "Retirement",
    "RunSeries",
    "SERIES_POINTS",
    "STEP_STATISTICS",
    "Setup",
    "StepChange",
    "StepInput",
    "StepStatistic",
    "StepSubject",
    "StepSweep",
    "Sweep",
    "TestOutcome",
    "TestState",
]
