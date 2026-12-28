"""Tests of the model: an expectation with a criterion that holds or doesn't, and the record of each run
(``latris test …``, ``/api/tests``).

The commands work on tests of every kind, so they sit at the Test stage; a test's own step is its kind's.
``test add`` takes what the test changes, reads and holds it to as flat options (``--change 'factor=+20%'``,
``--dataset``, ``--with-type`` …), over the API as the same fields; this module turns them into what
``operations/model_tests.py`` records.
"""

from __future__ import annotations

import copy
import functools
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from latris.operations.provenance_view import Block
from latris.operations.spec import Arg, Done, OpContext, Opt, cli_form, operation
from latris.operations.specs._formalism import AsGiven
from latris.schema import Decision
from latris.schema.model_tests import ModelTest, ModelTestRun, TestState

STEP = "test"
EXAMPLE_TEST = "test_00000000000000000000000001"  # the parity fixture's test, never run
EXAMPLE_FAILED = "test_00000000000000000000000002"  # and one that ran and failed

TYPE_HELP = "Which model type the test is of (default: the project's first)."
EXPECT_HELP = "direction: increases, decreases or unchanged. monotonic: increases or decreases."
MIN_HELP = ("magnitude: the lower bound, in the model's units. response-size: the least factor the output changes "
            "by.")
MAX_HELP = ("magnitude: the upper bound. response-size: the greatest factor (2 is doubling). "
            "implied-independence: how large a partial correlation still counts as none.")
EQUALS_HELP = ("extreme-condition, limiting-case: the value the output must take. published-value: the value the "
               "source reports.")
TOLERANCE_HELP = ("How far from --equals still counts: an amount (0.5) or a share (1%). Left out: equal, allowing "
                  "for arithmetic. agreement: how far apart the two outputs may be.")


def implying_type() -> str:
    """A model type whose structure implies independences, for the examples (from the registry: no type is
    named in shared code)."""
    from latris.operations import formalisms

    return next(f.model_type for f in formalisms.all_formalisms() if f.implies_independences)


# ── The flat options, as what the register records ───────────────────────────────────────────────────


def _named(text: str, option: str) -> tuple[str, str | None, str]:
    """``"Contact rate=+20%"`` or ``"Contact rate|cell=0.5"`` → (factor, cell, value as written)."""
    name, sep, value = (text or "").partition("=")
    if not sep or not name.strip() or not value.strip():
        raise ValueError(f"{option} takes 'factor=value', got {text!r}")
    factor, _, cell = name.partition("|")
    return factor.strip(), cell.strip() or None, value.strip()


def _value(text: str) -> float | str:
    try:
        return float(text)
    except ValueError:
        return text


def _changes(moved: list[str], set_to: list[str], made: list[str], prefix: str = "") -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for text in moved:
        factor, cell, value = _named(text, f"--{prefix}change")
        out.append({"target": factor, "cell": cell, "by": value})
    for text in set_to:
        factor, cell, value = _named(text, f"--{prefix}set")
        out.append({"target": factor, "cell": cell, "to": _value(value)})
    for text in made:
        factor, cell, value = _named(text, f"--{prefix}do")
        out.append({"target": factor, "cell": cell, "to": value, "mode": "set"})
    return out


def _pairs(texts: list[str], option: str, what: str) -> dict[str, str]:
    out = {}
    for text in texts:
        name, sep, value = text.partition("=")
        if not sep or not name.strip() or not value.strip():
            raise ValueError(f"{option} takes '{what}', got {text!r}")
        out[name.strip()] = value.strip()
    return out


def _sweep(text: str | None, points: int | None) -> dict[str, Any] | None:
    """``"Flow=10..500"`` → the input and the two ends of its range."""
    if not text:
        if points:
            raise ValueError("--points says how many points of a range to read: give the range with --across")
        return None
    factor, cell, span = _named(text, "--across")
    low, sep, high = span.partition("..")
    try:
        if not sep:
            raise ValueError
        return {"target": factor, "cell": cell, "low": float(low), "high": float(high), "points": points}
    except ValueError:
        raise ValueError(f"--across takes 'factor=low..high', as in 'Flow=10..500', got {text!r}") from None


def _ranking(above: str | None, below: str | None, observed: dict[str, Any], cell: str | None,
             state: str | None) -> tuple[str | None, dict[str, Any] | None]:
    """The output this one is ranked against: read the same way (metric, state) unless said otherwise."""
    if above and below:
        raise ValueError("an output ranks above another or below it: give --above or --below, not both")
    other = above or below
    if not other:
        if cell or state:
            raise ValueError("--than-cell and --than-state describe the output named by --above or --below")
        return None, None
    return ("above" if above else "below"), {"target": other, "cell": cell, "metric": observed.get("metric"),
                                             "state": state or observed.get("state")}


class TestCriterion(BaseModel):
    """What must be true of the output: the options a test's criterion is written with."""

    expect: str | None = Opt(None, "--expect", help=EXPECT_HELP)
    min: float | None = Opt(None, "--min", help=MIN_HELP)
    max: float | None = Opt(None, "--max", help=MAX_HELP)
    equals: float | None = Opt(None, "--equals", help=EQUALS_HELP)
    tolerance: str | None = Opt(None, "--tolerance", help=TOLERANCE_HELP)
    above: str | None = Opt(None, "--above", help="ordering: the output this one must rank above (a factor's "
                                                  "label or ID).")
    below: str | None = Opt(None, "--below", help="ordering: the output this one must rank below.")
    chooses: str | None = Opt(None, "--chooses", help="choice: the option the model must choose, by its label.")
    than_cell: str | None = Opt(None, "--than-cell", help="Which of that factor's results, when it has several.")
    than_state: str | None = Opt(None, "--than-state", help="Which of its states, when it differs from --state.")


# ── Reading the tests ────────────────────────────────────────────────────────────────────────────────


class TestTypeInput(BaseModel):
    model_type: str | None = Opt(None, "--model-type", "-m", help=TYPE_HELP)


class ValueSchema(AsGiven):
    """The JSON schema of an option's value, or of one of its forms (``anyOf``) or items: only what was given."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["string", "number", "integer", "boolean", "null", "array"] | None = None
    enum: list[str] | None = None
    items: ValueSchema | None = None


class OptionSchema(AsGiven):
    """One option in a kind's schema: its value's JSON schema, its title and description, and what it names
    (``x-input``, from the values an analysis's options use), as `GET /api/analyses` gives an analysis's."""

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True, validate_by_name=True)

    title: str
    description: str
    x_input: str | None = Field(None, alias="x-input")
    type: Literal["string", "number", "integer", "boolean", "null", "array"] | None = None
    enum: list[str] | None = None
    items: ValueSchema | None = None
    any_of: list[ValueSchema] | None = Field(None, alias="anyOf")
    default: str | float | bool | list[str] | None = None


class OptionsRequired(BaseModel):
    required: list[str]


class OneOfOptions(BaseModel):
    """A set of options of which a test gives at least one."""

    model_config = ConfigDict(serialize_by_alias=True, validate_by_name=True)

    any_of: list[OptionsRequired] = Field(alias="anyOf")


class OptionsSchema(AsGiven):
    """A JSON schema of the options a test of a kind takes (``test_schema``), or of a change to one
    (``edit_schema``): the options, the ones required, and the sets of which one is given."""

    model_config = ConfigDict(extra="forbid", serialize_by_alias=True, validate_by_name=True)

    title: str
    description: str
    type: Literal["object"]
    properties: dict[str, OptionSchema]
    required: list[str]
    any_of: list[OptionsRequired] | None = Field(None, alias="anyOf")
    all_of: list[OneOfOptions] | None = Field(None, alias="allOf")


class TestKind(BaseModel):
    kind: str
    title: str
    step: str
    step_name: str
    holds: str
    unable: str | None  # why the model type can't have one; None when it can (or no type was named)
    # JSON schemas of the options of `test add` a test of this kind takes and of `test edit` that apply to it,
    # each option with a title, a description and, where it names something, ``x-input`` (the values an
    # analysis's options use: ``schema/build_spec.py::ANALYSIS_OPTIONS``). None for a kind nobody writes.
    test_schema: OptionsSchema | None
    edit_schema: OptionsSchema | None


class TestKindsInput(TestTypeInput):
    kind: str | None = Arg(None, help="One kind of test, e.g. direction (default: every kind).")


@operation("test.kinds", cli="test kinds", route=("GET", "/api/tests/kinds"), step=STEP, output=list[TestKind],
           examples=[{}, {"kind": "magnitude"}])
def kinds(inp: TestKindsInput, ctx: OpContext) -> list[TestKind]:
    """The kinds of test, by step of the Test stage, whether this model type can have each, and the options a test
    of each takes (``test_schema``, ``edit_schema``)."""
    from latris.operations import test_kinds
    from latris.operations.project import active_model_type
    from latris.schema.workflow import step

    try:
        mt: str | None = active_model_type(inp.model_type, root=ctx.root)
    except ValueError:
        mt = None
    return [TestKind(kind=k.name, title=k.title, step=k.step, step_name=step(k.step).name, holds=str(k.holds),
                     unable=k.unable(mt) if mt else None, test_schema=test_schema(k, mt), edit_schema=edit_schema(k))
            for k in ([test_kinds.kind(inp.kind)] if inp.kind else test_kinds.kinds())]


class ImpliedIndependence(BaseModel):
    """An independence the structure implies: ``factor`` independent of ``of`` given ``given``, in words, each
    factor's label (by ID), and the test that holds it (none until one is written)."""

    factor: str
    of: str
    given: list[str]
    statement: str
    labels: dict[str, str]
    test_id: str | None


@operation("test.implied", cli="test implied", route=("GET", "/api/tests/implied"), step=STEP,
           output=list[ImpliedIndependence], examples=lambda: [{"model_type": implying_type()}])
def implied(inp: TestTypeInput, ctx: OpContext) -> list[ImpliedIndependence]:
    """The independences a causal DAG implies: what there is to test against data, each with the test that
    holds it when there is one. `latris test add-implied` writes a test for each that has none."""
    from latris.operations import model_tests

    return [ImpliedIndependence.model_validate(r)
            for r in model_tests.implied_independences(inp.model_type, root=ctx.root)]


class TestListInput(BaseModel):
    retired: bool = Opt(False, "--retired", help="Include the tests that have been retired.")


class TestView(ModelTest):
    """A test with where it stands (``model_tests.describe``): its step, its state and the words for it, its
    setup and criterion as a reader is shown them, who confirmed it when, its latest run and its waiver's ID."""

    step: str
    state: TestState
    state_words: str
    stale: bool
    runs: int
    setup_words: str
    criterion_words: str
    # Confirmed by a person before its first run, only after, never (an AI's, unconfirmed), or a check Latris makes.
    confirmed: Literal["before", "after", "never", "latris"]
    edited_after_run: bool
    last_run: ModelTestRun | None
    waiver: str | None


class TestDetail(TestView):
    """A test in full: where it stands, every run, and everything recorded about it."""

    runs_history: list[ModelTestRun]
    provenance: Block


class TestList(BaseModel):
    summary: str  # one line: how many passed, failed …; "No tests recorded." when there are none
    tests: list[TestView]


def _all(retired: bool, ctx: OpContext) -> TestList:
    from latris.operations import model_tests

    found = model_tests.standings(include_retired=retired, root=ctx.root)
    return TestList(summary=model_tests.summary(found),
                    tests=[TestView.model_validate(model_tests.describe(s)) for s in found])


@operation("test.list", cli="test list", route=("GET", "/api/tests"), step=STEP, output=TestList,
           examples=[{}, {"retired": True}])
def list_(inp: TestListInput, ctx: OpContext) -> TestList:
    """The tests and where each stands: passed, failed, waived, inconclusive or not run."""
    return _all(inp.retired, ctx)


class TestRef(BaseModel):
    test: str = Arg(help="The test's ID, or the start of it (`latris test list` prints them).")


def _described(test_id: str, ctx: OpContext) -> TestView:
    from latris.operations import model_tests

    return TestView.model_validate(model_tests.describe(model_tests.standing(test_id, root=ctx.root)))


@operation("test.show", cli="test show", route=("GET", "/api/tests/{test}"), step=STEP, output=TestDetail,
           examples=[{"test": EXAMPLE_TEST}, {"test": EXAMPLE_FAILED}])
def show(inp: TestRef, ctx: OpContext) -> TestDetail:
    """One test in full: what it asks, every run (``runs_history``), and everything recorded about it
    (``provenance``)."""
    from latris.operations import model_tests
    from latris.operations import provenance_view as pv
    from latris.repo.project import require_project

    s = model_tests.standing(inp.test, root=ctx.root)
    history = [r for r in model_tests.runs(require_project(ctx.root)) if r.test_id == s.test.id]
    block = pv.block(s.test.id, root=ctx.root)
    return TestDetail.model_validate({**model_tests.describe(s), "runs_history": history, "provenance": block})


# ── Writing them ─────────────────────────────────────────────────────────────────────────────────────


class TestAddInput(TestCriterion):
    """A test, as flat fields (the CLI's options): what it reads (``observe`` …), what it changes (``change``,
    ``set_to``, ``do``, ``from_scenario``, ``across``), its criterion, and what a test of another type, against
    data, of an implied independence or a refutation reads."""

    kind: str = Arg(help="The kind of test, e.g. direction or held-out-fit (`latris test kinds` lists every one).")
    statement: str | None = Arg(None, help="What the test says, in a sentence (written for you when left out).")
    observe: str | None = Opt(None, "--observe", help="The output the test reads: a factor's label or ID "
                                                      "(a test of a step reads --column instead).")
    cell: str | None = Opt(None, "--cell", help="Which of the factor's results, when it has several.")
    metric: str | None = Opt(None, "--metric", help="What number of a time series: final (default), peak, "
                                                    "peak-time, min, mean, total or at:T.")
    state: str | None = Opt(None, "--state", help="Which state's probability, when the output is a distribution.")
    change: list[str] = Opt([], "--change", help="Move an input by an amount: 'factor=+20%' or 'factor=-5' (a "
                                                 "causal loop diagram: 'factor=+' or 'factor=-', up or down). "
                                                 "Repeat for more.")
    set_to: list[str] = Opt([], "--set", help="Set an input to a value, or observe a state: 'factor=0.5', "
                                              "'factor=yes'. Repeat for more.")
    do: list[str] = Opt([], "--do", help="Make a state so (an intervention, not an observation): 'factor=yes'.")
    from_scenario: str | None = Opt(None, "--from-scenario", help="Start from a saved scenario: its values are "
                                                                  "in place before the test's own changes.")
    across: str | None = Opt(None, "--across", help="monotonic: take one input across a range, 'factor=low..high'.")
    points: int | None = Opt(None, "--points", help="How many points of the range to read (default 11).")
    with_type: str | None = Opt(None, "--with-type", help="agreement: the other model type of the project.")
    with_observe: str | None = Opt(None, "--with-observe", help="agreement: the output read in the other type "
                                                                "(the same factor when left out).")
    with_cell: str | None = Opt(None, "--with-cell", help="Which of that factor's results.")
    with_metric: str | None = Opt(None, "--with-metric", help="What number of that output's time series.")
    with_state: str | None = Opt(None, "--with-state", help="Which state's probability of that output.")
    with_change: list[str] = Opt([], "--with-change", help="agreement: move an input of the other type.")
    with_set: list[str] = Opt([], "--with-set", help="agreement: set an input of the other type, or observe a "
                                                     "state there.")
    with_do: list[str] = Opt([], "--with-do", help="agreement: make a state so in the other type.")
    dataset: str | None = Opt(None, "--dataset", help="held-out-fit: the dataset the output is compared with. "
                                                      "implied-independence, refutation: the dataset it is "
                                                      "tested in. Or a recipe's output (<recipe>/<output>).")
    time: str | None = Opt(None, "--time", help="held-out-fit: the dataset's time column, on the model's clock.")
    column: str | None = Opt(None, "--column", help="held-out-fit: the column to compare (named like the output "
                                                    "when left out).")
    hold_out_after: float | None = Opt(None, "--hold-out-after", help="held-out-fit: rows later than this time "
                                                                      "are held out. Left out: every row tests "
                                                                      "the model as it stands.")
    split: Literal["holdout", "k-fold", "leave-one-out", "grouped"] | None = Opt(
        None, "--split", help="held-out-fit: how rows are held out when not by time: holdout (a share, sampled), "
                              "k-fold or leave-one-out (each part or row in turn), grouped (each group in turn).")
    fraction: float | None = Opt(None, "--fraction", help="held-out-fit, --split holdout: the share of rows held "
                                                          "out (0.2 when left out).")
    folds: int | None = Opt(None, "--folds", help="held-out-fit, --split k-fold: how many parts (5 when left out).")
    seed: int | None = Opt(None, "--seed", help="held-out-fit, --split holdout or k-fold: the seed rows are "
                                                "sampled with (1 when left out). refutation: the seed of what is "
                                                "random in it (0 when left out). Recorded on the test.")
    group_by: str | None = Opt(None, "--group-by", help="held-out-fit, --split grouped: the column that says which "
                                                        "group a row is in.")
    where: list[str] = Opt([], "--where", help="held-out-fit: read only the rows with this value, 'column=value' "
                                               "(one arm of a trial). Repeat for more.")
    min_rows: int | None = Opt(None, "--min-rows", help="held-out-fit: with fewer held-out rows than this the test "
                                                        "decides nothing.")
    fit: list[str] = Opt([], "--fit", help="held-out-fit: a constant or a stock's starting value to fit on the "
                                           "training rows. Repeat for more.")
    fit_column: list[str] = Opt([], "--fit-column", help="held-out-fit: another output to fit against, "
                                                         "'Variable=column'. Repeat for more.")
    log_scale: bool = Opt(False, "--log", help="held-out-fit: fit on the log scale (relative errors).")
    measure: Literal["rmse", "mae", "bias", "r2", "log-loss", "brier", "accuracy", "coverage"] | None = Opt(
        None, "--measure", help="held-out-fit: rmse, mae, bias, r2 or coverage for a quantity; log-loss, brier or "
                                "accuracy for a probability. --max holds it below a threshold (--min for r2, "
                                "accuracy and coverage).")
    independent_of: str | None = Opt(None, "--independent-of", help="implied-independence: the factor the one in "
                                                                    "--observe is independent of.")
    given: list[str] = Opt([], "--given", help="implied-independence: a factor held fixed. refutation: a factor "
                                               "adjusted for (the DAG chooses when left out). Repeat for more.")
    dependence: Literal["linear", "rank"] | None = Opt(None, "--dependence", help="implied-independence: linear "
                                                                                 "(default) or rank (any "
                                                                                 "dependence that only rises or "
                                                                                 "only falls).")
    treatment: str | None = Opt(None, "--treatment", help="refutation: the factor whose effect on --observe is "
                                                          "estimated.")
    refuter: Literal["placebo", "random-common-cause", "subset", "negative-control"] | None = Opt(
        None, "--refuter", help="refutation: placebo, random-common-cause, subset or negative-control.")
    share: float | None = Opt(None, "--share", help="refutation: the share of rows a subset keeps (default 0.8).")
    control_column: str | None = Opt(None, "--control-column", help="refutation: negative-control's outcome, a "
                                                                    "column the treatment can't affect.")
    column_for: list[str] = Opt([], "--column-for", help="implied-independence: which column holds a factor, "
                                                         "'factor=column', where it isn't named like it.")
    source: str | None = Opt(None, "--source", help="The reference the criterion comes from (its key, from "
                                                    "`latris ref add`): cited on the test. published-value needs "
                                                    "one.")
    step: str | None = Opt(None, "--step", help="A test of a step of a recipe, not of a model: the step, as "
                                                "<recipe>/<step>. It takes --input, --dates, --column, "
                                                "--where, --statistic, --set, --change and --across.")
    inputs: list[str] = Opt([], "--input", help="A test of a step: what one data input of the step is handed, "
                                                "'ARG=VALUE'. VALUE is rows written here ('[{\"day\": 1, "
                                                "\"rain\": 0.5}]'), a CSV or Parquet file of the project by its "
                                                "path (a NetCDF file hands the step a grid), or dataset:NAME for "
                                                "a registered dataset. Repeat for each input.")
    dates: list[str] = Opt([], "--dates", help="A test of a step: a column of rows written here, or of a CSV "
                                               "file, to read as dates, 'ARG=column'. Repeat for more.")
    statistic: Literal["min", "max", "mean", "median", "sum", "std", "max-abs", "count", "missing",
                       "distinct"] | None = Opt(
        None, "--statistic", help="A test of a step: what is read of --column over the rows --where keeps "
                                  "(max-abs is the largest size whatever the sign). Left out: the value of the "
                                  "one row --where names.")
    rationale: str | None = Opt(None, "--rationale", help="Why the model, or the step, must behave this way.")
    model_type: str | None = Opt(None, "--model-type", "-m", help=TYPE_HELP)


# The fields of ``TestAddInput`` a test of a step takes. Any other that is given is refused (``_of_step``).
_OF_A_STEP = frozenset({
    "kind", "statement", "step", "inputs", "dates", "column", "where", "statistic", "set_to", "change", "across",
    "points", "expect", "min", "max", "equals", "tolerance", "source", "rationale",
})


def _of_step(inp: TestAddInput) -> dict[str, Any] | None:
    """What a test of a step says: the step, what each of its inputs is handed, what is moved, and what is
    read from its output. The same options as a model's test where they mean the same (``--set``,
    ``--change``, ``--across``, ``--column``, ``--where``)."""
    if not inp.step:
        if inp.inputs or inp.dates or inp.statistic:
            raise ValueError("--input, --dates and --statistic describe a test of a step: name the step with "
                             "--step <recipe>/<step>")
        return None
    from latris.operations.recipe_edit import parse_pairs, parse_settings

    # Everything a step test doesn't take is refused, never dropped: whatever else was given, by its option.
    extra = [cli_form(field).get("flags", [f"--{name}"])[0] for name, field in TestAddInput.model_fields.items()
             if name not in _OF_A_STEP and getattr(inp, name) != field.default]
    if extra:
        raise ValueError(f"{extra[0]} describes a test of a model; a test of a step says what the step is given "
                         "(--input) and what is read from its output (--column, --where, --statistic)")
    dates: dict[str, list[str]] = {}
    for text in inp.dates:
        name, sep, column = text.partition("=")
        if not sep or not name.strip() or not column.strip():
            raise ValueError(f"--dates takes 'ARG=column', got {text!r}")
        dates.setdefault(name.strip(), []).append(column.strip())
    handed: dict[str, dict[str, Any]] = {}
    for name, value in parse_pairs(inp.inputs, "--input").items():
        value = value.strip()
        if value.startswith("["):
            said: dict[str, Any] = {"rows": parse_settings([f"rows={value}"])["rows"]}
        elif value.startswith("dataset:"):
            said = {"dataset": value.removeprefix("dataset:").strip()}
        else:
            said = {"file": value}
        handed[name] = {**said, "dates": dates.pop(name, [])}
    if dates:
        raise ValueError(f"--dates names the input {next(iter(dates))!r}, which no --input hands anything")
    changes = [{"name": name, "to": value} for name, value in parse_settings(inp.set_to).items()]
    changes += [{"name": name, "by": value.strip()} for name, value in parse_pairs(inp.change, "--change").items()]
    sweep = None
    if inp.across:
        name, sep, span = inp.across.partition("=")
        low, dots, high = span.partition("..")
        try:
            if not sep or not dots:
                raise ValueError
            sweep = {"name": name.strip(), "low": float(low), "high": float(high), "points": inp.points}
        except ValueError:
            raise ValueError("--across takes 'setting=low..high' or 'input.column=low..high' (the column is "
                             f"multiplied by each factor of the range), got {inp.across!r}") from None
    elif inp.points:
        raise ValueError("--points says how many points of a range to read: give the range with --across")
    return {"step": inp.step, "inputs": handed, "changes": changes, "sweep": sweep, "column": inp.column,
            "where": _pairs(inp.where, "--where", "column=value"), "statistic": inp.statistic}


def _other_side(inp: TestAddInput) -> dict[str, Any] | None:
    """The other model type's side of an agreement test."""
    observe = {"target": inp.with_observe or inp.observe, "cell": inp.with_cell, "metric": inp.with_metric,
               "state": inp.with_state}
    changes = _changes(inp.with_change, inp.with_set, inp.with_do, prefix="with-")
    if not inp.with_type:
        if changes or any(observe.get(k) for k in ("cell", "metric", "state")):
            raise ValueError("the --with-* options describe the other model type: name it with --with-type")
        return None
    return {"model_type": inp.with_type, "observe": observe, "changes": changes}


def _against_data(inp: TestAddInput) -> dict[str, Any] | None:
    """What a test against data reads."""
    said = {"time": inp.time, "column": inp.column, "after": inp.hold_out_after, "fit": inp.fit,
            "also": inp.fit_column, "log": inp.log_scale, "measure": inp.measure, "split": inp.split,
            "fraction": inp.fraction, "k": inp.folds, "group": inp.group_by, "min_rows": inp.min_rows,
            "where": inp.where}
    dataset = None if inp.independent_of or inp.treatment or inp.refuter else inp.dataset
    if not dataset:
        if any(said.values()):
            raise ValueError("--time, --column, --hold-out-after, --split, --fit, --fit-column, --log, --measure "
                             "and --min-rows describe a test against data: name the dataset with --dataset")
        return None
    return {"dataset": dataset, "time": inp.time, "column": inp.column, "after": inp.hold_out_after,
            "where": _pairs(inp.where, "--where", "column=value"), "fit": inp.fit,
            "also": _pairs(inp.fit_column, "--fit-column", "Variable=column"),
            "scale": "log" if inp.log_scale else "linear", "measure": inp.measure, "split": inp.split,
            "fraction": inp.fraction, "k": inp.folds, "seed": inp.seed, "group": inp.group_by,
            "min_rows": inp.min_rows}


def _independent(inp: TestAddInput) -> dict[str, Any] | None:
    """What an implied-independence test reads."""
    if inp.treatment or inp.refuter:
        return None
    if not inp.independent_of:
        if inp.given or inp.column_for or inp.dependence:
            raise ValueError("--given, --column-for and --dependence describe an implied independence: name the "
                             "other factor with --independent-of")
        return None
    return {"dataset": inp.dataset, "of": inp.independent_of, "given": inp.given,
            "columns": _pairs(inp.column_for, "--column-for", "factor=column"), "measure": inp.dependence}


def _refuted(inp: TestAddInput) -> dict[str, Any] | None:
    """What a refutation test reads."""
    if not inp.treatment and not inp.refuter:
        return None
    return {"treatment": inp.treatment, "refuter": inp.refuter, "seed": inp.seed, "share": inp.share,
            "control_column": inp.control_column, "dataset": inp.dataset, "adjust": inp.given or None,
            "columns": _pairs(inp.column_for, "--column-for", "factor=column")}


@operation("test.add", cli="test add", route=("POST", "/api/tests"), step=STEP, mutates=True,
           output=TestView,
           examples=[{"kind": "direction", "observe": "Burnout", "change": ["Workload=+"], "expect": "increases",
                      "rationale": "More hours, more burnout."}])
def add(inp: TestAddInput, ctx: OpContext) -> Done[TestView]:
    """Record a test: what to change, what to read, and what must be true of it.

    Write a test before you have seen the result where you can: an expectation set afterwards proves little,
    and the report says which came first. Nothing is run until `latris test run`.
    """
    from latris.operations import model_tests

    of_step = _of_step(inp)
    if of_step is not None:
        test, sha = model_tests.add_test(
            inp.kind, inp.statement, observe={}, step=of_step, expect=inp.expect, minimum=inp.min, maximum=inp.max,
            equals=inp.equals, tolerance=inp.tolerance, source=inp.source, rationale=inp.rationale, root=ctx.root)
        return Done(_described(test.id, ctx), sha)
    _refuse_what_the_kind_does_not_take(inp)
    observed = {"target": inp.observe, "cell": inp.cell, "metric": inp.metric, "state": inp.state}
    rank, than = _ranking(inp.above, inp.below, observed, inp.than_cell, inp.than_state)
    test, sha = model_tests.add_test(
        inp.kind, inp.statement, observe=observed, changes=_changes(inp.change, inp.set_to, inp.do),
        sweep=_sweep(inp.across, inp.points), scenario=inp.from_scenario, expect=inp.expect, minimum=inp.min,
        maximum=inp.max, equals=inp.equals, tolerance=inp.tolerance, rank=rank, than=than, choice=inp.chooses,
        other=_other_side(inp), independence=_independent(inp), refutation=_refuted(inp), data=_against_data(inp),
        source=inp.source, rationale=inp.rationale, model_type=inp.model_type, root=ctx.root,
    )
    return Done(_described(test.id, ctx), sha)


class TestAddImpliedInput(BaseModel):
    dataset: str = Opt(..., "--dataset", help="The dataset they are tested in, or a recipe's output "
                                                     "(<recipe>/<output>).")
    max: float | None = Opt(None, "--max", help="How large a partial correlation still counts as none.")
    dependence: Literal["linear", "rank"] | None = Opt(None, "--dependence", help="linear (default) or rank.")
    column_for: list[str] = Opt([], "--column-for", help="Which column holds a factor, 'factor=column'.")
    rationale: str | None = Opt(None, "--rationale", help="Why that threshold.")
    model_type: str | None = Opt(None, "--model-type", "-m", help=TYPE_HELP)


class Skipped(BaseModel):
    """What wasn't written, and why: an implied independence no test was written for, or (from `ai apply`) a
    proposed test Latris refused."""

    statement: str
    why: str


class TestsAdded(BaseModel):
    added: list[TestView]
    skipped: list[Skipped]


@operation("test.add-implied", cli="test add-implied", route=("POST", "/api/tests/implied"), step=STEP,
           mutates=True, output=TestsAdded, examples=lambda: [{"dataset": "weather", "max": 0.1, "rationale": "Noise.",
                             "model_type": implying_type()}])
def add_implied(inp: TestAddImpliedInput, ctx: OpContext) -> Done[TestsAdded]:
    """Write a test for each independence the causal DAG implies that has none yet, against one dataset; what
    couldn't be written is listed with why. Run them with `latris test run`."""
    from latris.operations import model_tests

    added, skipped, sha = model_tests.add_implied_tests(
        inp.dataset, maximum=inp.max, measure=inp.dependence,
        columns=_pairs(inp.column_for, "--column-for", "factor=column"), rationale=inp.rationale,
        model_type=inp.model_type, root=ctx.root)
    return Done(TestsAdded(added=[_described(t.id, ctx) for t in added],
                           skipped=[Skipped.model_validate(x) for x in skipped]), sha or None)


class TestEditInput(TestCriterion):
    test: str = Arg(help="The test's ID, or the start of it.")
    statement: str | None = Opt(None, "--statement", help="What the test says, in a sentence.")
    rationale: str | None = Opt(None, "--rationale", help="Why the model must behave this way.")
    clear: list[Literal["min", "max", "tolerance"]] = Opt([], "--clear", help="Drop one part of the criterion: "
                                                                              "min, max or tolerance.")


# ── What each kind takes ─────────────────────────────────────────────────────────────────────────────
# A kind lists the options a test of it is written with (``test_kinds.Options``); these are the ones every test
# takes besides, and how each option reads in a form: its title, and what it names (``x-input``, from the values an
# analysis's options use, ``schema/build_spec.py::ANALYSIS_OPTIONS``; none for a plain number, word or flag).

ADD_REQUIRED = ("rationale",)
ADD_COMMON = ("statement", "source", "model_type")
EDIT_COMMON = ("statement", "rationale")
CLEARS = ("min", "max", "tolerance")  # the parts of a criterion `test edit --clear` drops

OPTION_FORMS: dict[str, tuple[str, str | None]] = {
    "statement": ("Statement", None),
    "rationale": ("Rationale", None),
    "source": ("Source", None),
    "model_type": ("Model type", None),
    "observe": ("Output read", "factor"),
    "cell": ("Which result", None),
    "metric": ("Measure", "metric"),
    "state": ("State", "state"),
    "change": ("Move inputs", "assignments"),
    "set_to": ("Set inputs", "assignments"),
    "do": ("Make so", "assignments"),
    "from_scenario": ("Start from scenario", "scenario"),
    "across": ("Range of one input", None),
    "points": ("Points of the range", None),
    "expect": ("Expected", None),
    "min": ("At least", None),
    "max": ("At most", None),
    "equals": ("Value", None),
    "tolerance": ("Tolerance", None),
    "above": ("Ranks above", "factor"),
    "below": ("Ranks below", "factor"),
    "than_cell": ("Which of its results", None),
    "than_state": ("Its state", "state"),
    "chooses": ("Option chosen", None),
    "with_type": ("Other model type", None),
    "with_observe": ("Output read there", "factor"),
    "with_cell": ("Which result there", None),
    "with_metric": ("Measure there", "metric"),
    "with_state": ("State there", "state"),
    "with_change": ("Move inputs there", "assignments"),
    "with_set": ("Set inputs there", "assignments"),
    "with_do": ("Make so there", "assignments"),
    "dataset": ("Dataset", "dataset"),
    "time": ("Time column", "column"),
    "column": ("Column compared", "column"),
    "hold_out_after": ("Hold out rows after", None),
    "split": ("Split", None),
    "fraction": ("Share held out", None),
    "folds": ("Parts", None),
    "seed": ("Seed", None),
    "group_by": ("Group column", "column"),
    "where": ("Only the rows where", None),
    "min_rows": ("Fewest held-out rows", None),
    "fit": ("Values to fit", "factors"),
    "fit_column": ("Other outputs to fit", None),
    "log_scale": ("Fit on the log scale", None),
    "measure": ("Measure of fit", None),
    "independent_of": ("Independent of", "factor"),
    "given": ("Given", "factors"),
    "dependence": ("Dependence", None),
    "column_for": ("Column of a factor", None),
    "treatment": ("Treatment", "factor"),
    "refuter": ("Refuter", None),
    "share": ("Share kept", None),
    "control_column": ("Negative-control column", "column"),
    "clear": ("Drop", None),
}


@functools.cache
def _full(model: type[BaseModel]) -> dict[str, Any]:
    return model.model_json_schema()


def _properties(model: type[BaseModel], names: tuple[str, ...]) -> dict[str, Any]:
    full = _full(model)
    props: dict[str, Any] = {}
    for name in names:
        prop = copy.deepcopy({k: v for k, v in full["properties"][name].items() if k != "cli"})
        title, named = OPTION_FORMS[name]
        prop["title"] = title
        if named:
            prop["x-input"] = named
        props[name] = prop
    return props


def _schema(title: str, description: str, model: type[BaseModel], names: tuple[str, ...], required: tuple[str, ...],
            one_of: tuple[tuple[str, ...], ...] = ()) -> dict[str, Any]:
    schema: dict[str, Any] = {"title": title, "description": description, "type": "object",
                              "properties": _properties(model, names), "required": list(required)}
    groups = [{"anyOf": [{"required": [x]} for x in group]} for group in one_of]
    if len(groups) == 1:
        schema |= groups[0]
    elif groups:
        schema["allOf"] = groups
    return schema


def add_options(k: Any) -> tuple[str, ...]:
    """Every option of `test add` a test of kind *k* takes (none for a kind nobody writes)."""
    if k.options is None:
        return ()
    return tuple(dict.fromkeys((*ADD_REQUIRED, *k.options.takes(), *ADD_COMMON)))


def test_schema(k: Any, model_type: str | None = None) -> dict[str, Any] | None:
    """The JSON schema of the options of `test add` a test of kind *k* takes; what it requires in *model_type*
    when one is named."""
    if k.options is None:
        return None
    required = tuple(dict.fromkeys((*k.options.required_for(model_type), *ADD_REQUIRED)))
    said = " ".join(x for x in (str(k.holds), k.options.note) if x)
    return _schema(f"A {k.name} test", said, TestAddInput, add_options(k), required, k.options.one_of)


def edit_schema(k: Any) -> dict[str, Any] | None:
    """The JSON schema of the options of `test edit` that apply to a test of kind *k*."""
    if k.options is None:
        return None
    names = tuple(dict.fromkeys((*EDIT_COMMON, *k.options.edits)))
    schema = _schema(f"A change to a {k.name} test", "A changed criterion is a different test: it reads as not run "
                     "until it is run again.", TestEditInput, names, ())
    if "clear" in schema["properties"]:
        parts = [x for x in CLEARS if x in k.options.edits]
        schema["properties"]["clear"]["items"] = {"enum": parts, "type": "string"}
    return schema


def _refuse_what_the_kind_does_not_take(inp: TestAddInput) -> None:
    """An option given that a test of its kind doesn't take is refused, never dropped."""
    from latris.operations import test_kinds

    k = test_kinds.kind(inp.kind)
    if k.options is None:
        return  # nobody writes one: `add_test` says so
    takes = {"kind", *add_options(k)}
    extra = [name for name, field in TestAddInput.model_fields.items()
             if name not in takes and getattr(inp, name) != field.default]
    if extra:
        flag = cli_form(TestAddInput.model_fields[extra[0]]).get("flags", [f"--{extra[0]}"])[0]
        raise ValueError(f"a {k.name} test doesn't take {flag}: `latris test kinds --json` gives the options each "
                         "kind of test takes (its test_schema)")


@operation("test.edit", cli="test edit", route=("PATCH", "/api/tests/{test}"), step=STEP, mutates=True,
           output=TestView, examples=[{"test": EXAMPLE_TEST, "statement": "Burnout rises with workload."},
                                            {"test": EXAMPLE_TEST, "expect": "unchanged", "clear": ["tolerance"]}])
def edit(inp: TestEditInput, ctx: OpContext) -> Done[TestView]:
    """Change a test's statement, its rationale, or what its criterion says.

    A changed criterion is a different test: it reads as not run until it is run again, the record says it was
    edited after a run, and a person's confirmation of it lapses. What a test changes and reads isn't edited:
    write another test.
    """
    from latris.operations import model_tests

    was = model_tests.standing(inp.test, root=ctx.root).test
    rank, than = _ranking(inp.above, inp.below, was.observe.model_dump(), inp.than_cell, inp.than_state)
    given = {"expect": inp.expect, "min": inp.min, "max": inp.max, "equals": inp.equals, "tolerance": inp.tolerance,
             "rank": rank, "than": than, "choice": inp.chooses}
    criterion: dict[str, Any] = {k: v for k, v in given.items() if v is not None}
    criterion |= {part: None for part in inp.clear}
    test, sha = model_tests.edit_test(inp.test, statement=inp.statement, rationale=inp.rationale,
                                      criterion=criterion or None, root=ctx.root)
    return Done(_described(test.id, ctx), sha)


class TestRunInput(BaseModel):
    tests: list[str] = Arg([], help="The tests to run (default: every active test).")
    stale: bool = Opt(False, "--stale", help="Only the tests not run since the model or the test changed.")


class TestsRan(BaseModel):
    ran: list[TestView]  # the tests run, as they stand now
    summary: str  # where every active test stands
    tests: list[TestView]


@operation("test.run", cli="test run", route=("POST", "/api/tests/run"), step=STEP, mutates=True,
           output=TestsRan, examples=[{"tests": [EXAMPLE_TEST]}])
def run(inp: TestRunInput, ctx: OpContext) -> Done[TestsRan]:
    """Run tests and record what happened. A failure stays on the record: change the model and run again, or
    accept it with a reason (`latris test waive`). Exits 0 whatever the outcomes: nothing is refused for a
    failing test.

    A test of a step runs the step's code, so it runs from the command line only: over the API a step test
    that is named is refused, and running every test leaves the step tests as they stand."""
    from latris.operations import model_tests

    # A test of a step runs the project's own step code, which the command line does and a server doesn't
    # (as `data run`: DATA.md → "Where it runs").
    found, sha = model_tests.run_tests(list(inp.tests), stale_only=inp.stale, steps=ctx.surface == "cli",
                                       root=ctx.root)
    every = _all(False, ctx)
    return Done(TestsRan(ran=[TestView.model_validate(model_tests.describe(s)) for s in found],
                         summary=every.summary, tests=every.tests),
                sha or None)


@operation("test.confirm", cli="test confirm", route=("POST", "/api/tests/{test}/confirm"), step=STEP,
           mutates=True, person=True, output=TestView, examples=[{"test": EXAMPLE_TEST}])
def confirm(inp: TestRef, ctx: OpContext) -> Done[TestView]:
    """Confirm a test: a person has read it and agrees the model must behave this way. The same as checking
    anything else (`latris mature review`). An AI proposes tests; only a person confirms one."""
    from latris.operations import model_tests

    ctx.require_person("Confirming a test")
    test, sha = model_tests.confirm_test(inp.test, root=ctx.root)
    return Done(_described(test.id, ctx), sha)


class TestRationaleInput(BaseModel):
    test: str = Arg(help="The test's ID.")
    rationale: str | None = Opt(None, "--rationale", help="Why.")


@operation("test.waive", cli="test waive", route=("POST", "/api/tests/{test}/waive"), step=STEP, mutates=True,
           person=True, output=Decision,
           examples=[{"test": EXAMPLE_FAILED, "rationale": "Burnout lags workload by a season."}])
def waive(inp: TestRationaleInput, ctx: OpContext) -> Done[Decision]:
    """Accept a failed test, with the reason. The failure stays on the record and the report shows the reason
    beside it. A person's call: it is recorded as a decision about the test (the result)."""
    from latris.operations import model_tests

    ctx.require_person("Accepting a failed test")
    decision, sha = model_tests.waive_test(inp.test, inp.rationale or "", root=ctx.root)
    return Done(decision, sha)


@operation("test.retire", cli="test retire", route=("POST", "/api/tests/{test}/retire"), step=STEP,
           mutates=True, output=TestView,
           examples=[{"test": EXAMPLE_TEST, "rationale": "The rota changed."}])
def retire(inp: TestRationaleInput, ctx: OpContext) -> Done[TestView]:
    """Take a test off the active list. It stays on the record with its runs."""
    from latris.operations import model_tests

    test, sha = model_tests.retire_test(inp.test, inp.rationale or "", root=ctx.root)
    return Done(_described(test.id, ctx), sha)


@operation("test.remove", cli="test remove", route=("DELETE", "/api/tests/{test}"), step=STEP, mutates=True,
           output=ModelTest, examples=[{"test": EXAMPLE_TEST}])
def remove(inp: TestRef, ctx: OpContext) -> Done[ModelTest]:
    """Remove a test that has never run (a mistake). One that has run is retired instead."""
    from latris.operations import model_tests

    test, sha = model_tests.remove_test(inp.test, root=ctx.root)
    return Done(test, sha)

