"""Test CLI — record what the model must do, run it, and keep the record of what happened."""

from __future__ import annotations

from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from latris.cli._agent import CONFIRMED_BY_PERSON, require_person
from latris.cli._errors import handle_cli_errors
from latris.cli._output import emit

app = typer.Typer(
    help="Tests of the model: an expectation with a criterion that holds or doesn't, and the record of each run.",
    no_args_is_help=True,
)

# Where each command sits in the workflow (schema/workflow.py; rules in docs/engineering/WORKFLOW_STRUCTURE.md).
# The commands work on tests of every kind, so they sit at the stage; a test's own step is its kind's.
PLACE = "test"
console = Console()

_TYPE = typer.Option(None, "--model-type", "-m", help="Which model type the test is of (default: the project's first).")
_STATE_STYLE = {"passed": "green", "failed": "red", "waived": "yellow", "inconclusive": "yellow", "not-run": "dim"}


def _sha(sha: str) -> str:
    return f"commit [cyan]{sha[:10]}[/cyan]"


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


def _changes(moved: list[str], set_to: list[str], made: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for text in moved:
        factor, cell, value = _named(text, "--change")
        out.append({"target": factor, "cell": cell, "by": value})
    for text in set_to:
        factor, cell, value = _named(text, "--set")
        out.append({"target": factor, "cell": cell, "to": _value(value)})
    for text in made:
        factor, cell, value = _named(text, "--do")
        out.append({"target": factor, "cell": cell, "to": value, "mode": "set"})
    return out


def _other_side(model_type: str | None, observe: dict[str, Any],
                changes: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The other model type's side of an agreement test, from the --with-* options."""
    if not model_type:
        if changes or any(observe.get(k) for k in ("cell", "metric", "state")):
            raise ValueError("the --with-* options describe the other model type: name it with --with-type")
        return None
    return {"model_type": model_type, "observe": observe, "changes": changes}


def _against_data(dataset: str | None, said: dict[str, Any]) -> dict[str, Any] | None:
    """What a test against data reads, from the --dataset options."""
    if not dataset:
        if any(v for k, v in said.items() if k != "seed"):  # --seed is a refutation's too
            raise ValueError("--time, --column, --hold-out-after, --split, --fit, --fit-column, --log, --measure and "
                             "--min-rows describe a test against data: name the dataset with --dataset")
        return None
    also = {}
    for text in said["also"]:
        name, sep, col = text.partition("=")
        if not sep or not name.strip() or not col.strip():
            raise ValueError(f"--fit-column takes 'Variable=column', got {text!r}")
        also[name.strip()] = col.strip()
    where = {}
    for text in said["where"]:
        name, sep, value = text.partition("=")
        if not sep or not name.strip():
            raise ValueError(f"--where takes 'column=value', got {text!r}")
        where[name.strip()] = value.strip()
    return {"dataset": dataset, "time": said["time"], "column": said["column"], "after": said["after"],
            "where": where,
            "fit": said["fit"], "also": also, "scale": "log" if said["log"] else "linear",
            "measure": said["measure"], **{k: said[k] for k in ("split", "fraction", "k", "seed", "group", "min_rows")}}


def _columns_for(column_for: list[str]) -> dict[str, str]:
    columns = {}
    for text in column_for:
        name, sep, col = text.partition("=")
        if not sep or not name.strip() or not col.strip():
            raise ValueError(f"--column-for takes 'factor=column', got {text!r}")
        columns[name.strip()] = col.strip()
    return columns


def _independent(of: str | None, dataset: str | None, given: list[str], column_for: list[str],
                 dependence: str | None = None) -> dict[str, Any] | None:
    """What an implied-independence test reads, from --independent-of, --given and --column-for."""
    if not of:
        if given or column_for or dependence:
            raise ValueError("--given, --column-for and --dependence describe an implied independence: name the "
                             "other factor with --independent-of")
        return None
    return {"dataset": dataset, "of": of, "given": given, "columns": _columns_for(column_for),
            "measure": dependence}


def _refuted(said: dict[str, Any], dataset: str | None, given: list[str],
             column_for: list[str]) -> dict[str, Any] | None:
    """What a refutation test reads, from --treatment, --refuter and what goes with them."""
    if not said["treatment"] and not said["refuter"]:
        return None
    return {**said, "dataset": dataset, "adjust": given or None, "columns": _columns_for(column_for)}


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


_EXPECT = typer.Option(None, "--expect", help="direction: increases, decreases or unchanged. monotonic: increases "
                                                "or decreases.")
_MIN = typer.Option(None, "--min", help="magnitude: the lower bound, in the model's units. response-size: the least "
                                        "factor the output changes by.")
_MAX = typer.Option(None, "--max", help="magnitude: the upper bound. response-size: the greatest factor (2 is "
                                        "doubling). implied-independence: how large a partial correlation "
                                        "still counts as none.")
_EQUALS = typer.Option(None, "--equals", help="extreme-condition, limiting-case: the value the output must take. "
                                              "published-value: the value the source reports.")
_TOLERANCE = typer.Option(None, "--tolerance", help="How far from --equals still counts: an amount (0.5) or a share "
                                                    "(1%). Left out: equal, allowing for arithmetic. agreement: "
                                                    "how far apart the two outputs may be.")
_ABOVE = typer.Option(None, "--above", help="ordering: the output this one must rank above (a factor's label or ID).")
_CHOOSES = typer.Option(None, "--chooses", help="choice: the option the model must choose, by its label.")
_BELOW = typer.Option(None, "--below", help="ordering: the output this one must rank below.")
_THAN_CELL = typer.Option(None, "--than-cell", help="Which of that factor's results, when it has several.")
_THAN_STATE = typer.Option(None, "--than-state", help="Which of its states, when it differs from --state.")


def _state(d: dict[str, Any]) -> str:
    return f"[{_STATE_STYLE[d['state']]}]{escape(d['state_words'])}[/]"


def _print_one(d: dict[str, Any]) -> None:
    console.print(f"[bold]{escape(d['statement'])}[/bold]  [dim]{d['id']}[/dim]")
    console.print(f"  {d['kind']} test of {d['model_type']} · {_state(d)}"
                  + (" · retired" if d["retired"] else ""))
    if d["setup_words"]:
        console.print(f"  Setup      {escape(d['setup_words'])}")
    console.print(f"  Criterion  {escape(d['criterion_words'])}")
    console.print(f"  Why        {escape(d['rationale'])}")
    if d["edited_after_run"]:
        console.print("  [yellow]Edited after it had run[/yellow]: its earlier runs were of the test as it was.")
    run = d["last_run"]
    if run:
        console.print(f"  Last run   {run['outcome']}, {run['at'][:10]}: {escape(run['detail'])}")


@app.command("kinds")
@handle_cli_errors
def kinds(model_type: str = _TYPE) -> None:
    """List the kinds of test, by step of the Test stage, and whether this model type can have each."""
    from latris.operations import test_kinds
    from latris.operations.project import active_model_type
    from latris.schema.workflow import step

    try:
        mt: str | None = active_model_type(model_type)
    except ValueError:
        mt = None
    rows = [{"kind": k.name, "step": k.step, "step_name": step(k.step).name, "holds": k.holds,
             "unable": k.unable(mt) if mt else None} for k in test_kinds.kinds()]

    def human() -> None:
        t = Table(show_header=True, header_style="bold")
        for c in ("Kind", "Step", "What it holds the model to"):
            t.add_column(c)
        for r in rows:
            t.add_row(r["kind"], r["step_name"], escape(str(r["holds"])))
        console.print(t)
        said = {str(r["unable"]) for r in rows if r["unable"]}
        for why in sorted(said):
            console.print(f"[yellow]![/yellow] {escape(why)}")

    emit(rows, human=human)


def _add_implied(dataset: str | None, said: dict[str, Any], model_type: str | None) -> None:
    from latris.operations import model_tests

    if not dataset:
        raise ValueError("--add writes a test for each implied independence against a dataset: name it "
                         "(--dataset)")
    added, skipped, sha = model_tests.add_implied_tests(dataset, model_type=model_type, **said)
    result = {"added": [model_tests.describe(model_tests.standing(t.id)) for t in added], "skipped": skipped}

    def human() -> None:
        for d in result["added"]:
            _print_one(d)
        for s in skipped:
            console.print(f"[yellow]![/yellow] not written: {escape(s['statement'])}: {escape(s['why'])}")
        console.print(f"{len(added)} added, {len(skipped)} skipped"
                      + (f" · {_sha(sha)} · run them with `latris test run`" if sha else ""))

    emit(result, human=human, commit_sha=sha)


@app.command("implied")
@handle_cli_errors
def implied(
    add_all: bool = typer.Option(False, "--add", help="Write a test for each independence that has none yet."),
    dataset: str = typer.Option(None, "--dataset", help="With --add: the dataset they are tested in."),
    maximum: float = typer.Option(None, "--max", help="With --add: how large a partial correlation still counts "
                                                      "as none."),
    dependence: str = typer.Option(None, "--dependence", help="With --add: linear (default) or rank."),
    column_for: list[str] = typer.Option([], "--column-for", help="With --add: which column holds a factor, "
                                                                  "'factor=column'."),
    rationale: str = typer.Option(None, "--rationale", help="With --add: why that threshold."),
    model_type: str = _TYPE,
) -> None:
    """List the independences a causal DAG implies: what there is to test against data. With --add, write
    a test for each one that has none."""
    from latris.operations import model_tests

    if add_all:
        _add_implied(dataset, {"maximum": maximum, "measure": dependence, "columns": _columns_for(column_for),
                               "rationale": rationale}, model_type)
        return
    rows = model_tests.implied_independences(model_type)

    def human() -> None:
        if not rows:
            console.print("The structure implies no independences: every pair of linked factors is joined "
                          "directly.")
            return
        for r in rows:
            mark = f"[dim]tested by {r['test_id']}[/dim]" if r["test_id"] else "[yellow]not tested[/yellow]"
            console.print(f"{escape(r['statement'])}  {mark}")
        console.print("[dim]Test one against a dataset: latris test add implied-independence --observe A "
                      "--independent-of B --given C --dataset D --max X --rationale \"...\"\n"
                      "Or every untested one: latris test implied --add --dataset D --max X --rationale "
                      "\"...\"[/dim]")

    emit(rows, human=human)


@app.command("add")
@handle_cli_errors
def add(
    kind: str = typer.Argument(..., help="The kind of test: direction, monotonic, magnitude, response-size, "
                                         "extreme-condition, limiting-case, ordering, published-value, "
                                         "agreement, held-out-fit, implied-independence or refutation "
                                         "(`latris test kinds`)."),
    statement: str = typer.Argument(None, help="What the test says, in a sentence (written for you when left out)."),
    observe: str = typer.Option(..., "--observe", help="The output the test reads: a factor's label or ID."),
    cell: str = typer.Option(None, "--cell", help="Which of the factor's results, when it has several."),
    metric: str = typer.Option(None, "--metric", help="What number of a time series: final (default), peak, "
                                                      "peak-time, min, mean, total or at:T."),
    state: str = typer.Option(None, "--state", help="Which state's probability, when the output is a distribution."),
    change: list[str] = typer.Option([], "--change", help="Move an input by an amount: 'factor=+20%' or 'factor=-5' (a "
                                                          "causal loop diagram: 'factor=+' or 'factor=-', up or "
                                                          "down). "
                                                          "Repeat for more."),
    set_to: list[str] = typer.Option([], "--set", help="Set an input to a value, or observe a state: "
                                                       "'factor=0.5', 'factor=yes'. Repeat for more."),
    do: list[str] = typer.Option([], "--do", help="Make a state so (an intervention, not an observation): "
                                                  "'factor=yes'."),
    from_scenario: str = typer.Option(None, "--from-scenario", help="Start from a saved scenario: its values are "
                                      "in place before the test's own changes."),
    across: str = typer.Option(None, "--across", help="monotonic: take one input across a range, "
                                                       "'factor=low..high'."),
    points: int = typer.Option(None, "--points", help="How many points of the range to read (default 11)."),
    expect: str = _EXPECT,
    minimum: float = _MIN,
    maximum: float = _MAX,
    equals: float = _EQUALS,
    tolerance: str = _TOLERANCE,
    above: str = _ABOVE,
    below: str = _BELOW,
    chooses: str = _CHOOSES,
    than_cell: str = _THAN_CELL,
    than_state: str = _THAN_STATE,
    with_type: str = typer.Option(None, "--with-type", help="agreement: the other model type of the project."),
    with_observe: str = typer.Option(None, "--with-observe", help="agreement: the output read in the other type "
                                                                  "(the same factor when left out)."),
    with_cell: str = typer.Option(None, "--with-cell", help="Which of that factor's results."),
    with_metric: str = typer.Option(None, "--with-metric", help="What number of that output's time series."),
    with_state: str = typer.Option(None, "--with-state", help="Which state's probability of that output."),
    with_change: list[str] = typer.Option([], "--with-change", help="agreement: move an input of the other type."),
    with_set: list[str] = typer.Option([], "--with-set", help="agreement: set an input of the other type, or "
                                                              "observe a state there."),
    with_do: list[str] = typer.Option([], "--with-do", help="agreement: make a state so in the other type."),
    dataset: str = typer.Option(None, "--dataset", help="held-out-fit: the dataset the output is compared with. "
                                                        "implied-independence: the dataset it is tested in."),
    time: str = typer.Option(None, "--time", help="held-out-fit: the dataset's time column, on the model's clock."),
    column: str = typer.Option(None, "--column", help="held-out-fit: the column to compare (named like the "
                                                      "output when left out)."),
    hold_out_after: float = typer.Option(None, "--hold-out-after", help="held-out-fit: rows later than this time "
                                                                        "are held out. Left out: every row tests "
                                                                        "the model as it stands."),
    split: str = typer.Option(None, "--split", help="held-out-fit: how rows are held out when not by time: holdout "
                                                    "(a share, sampled), k-fold or leave-one-out (each part or row "
                                                    "in turn), grouped (each group in turn)."),
    fraction: float = typer.Option(None, "--fraction", help="held-out-fit, --split holdout: the share of rows held "
                                                            "out (0.2 when left out)."),
    folds: int = typer.Option(None, "--folds", help="held-out-fit, --split k-fold: how many parts (5 when left out)."),
    seed: int = typer.Option(None, "--seed", help="held-out-fit, --split holdout or k-fold: the seed rows are "
                                                  "sampled with (1 when left out). refutation: the seed of what "
                                                  "is random in it (0 when left out). Recorded on the test."),
    group_by: str = typer.Option(None, "--group-by", help="held-out-fit, --split grouped: the column that says "
                                                          "which group a row is in."),
    where: list[str] = typer.Option([], "--where", help="held-out-fit: read only the rows with this value, "
                                                        "'column=value' (one arm of a trial). Repeat for more."),
    min_rows: int = typer.Option(None, "--min-rows", help="held-out-fit: with fewer held-out rows than this the "
                                                          "test decides nothing."),
    fit: list[str] = typer.Option([], "--fit", help="held-out-fit: a constant or a stock's starting value to fit "
                                                    "on the training rows. Repeat for more."),
    fit_column: list[str] = typer.Option([], "--fit-column", help="held-out-fit: another output to fit against, "
                                                                  "'Variable=column'. Repeat for more."),
    log_scale: bool = typer.Option(False, "--log", help="held-out-fit: fit on the log scale (relative errors)."),
    measure: str = typer.Option(None, "--measure", help="held-out-fit: rmse, mae, bias, r2 or coverage for a "
                                                        "quantity; log-loss, brier or accuracy for a probability. "
                                                        "--max holds it below a threshold (--min for r2, accuracy "
                                                        "and coverage)."),
    independent_of: str = typer.Option(None, "--independent-of", help="implied-independence: the factor the one "
                                                                      "in --observe is independent of."),
    given: list[str] = typer.Option([], "--given", help="implied-independence: a factor held fixed. refutation: "
                                                        "a factor adjusted for (the DAG chooses when left "
                                                        "out). Repeat for more."),
    dependence: str = typer.Option(None, "--dependence", help="implied-independence: linear (default) or rank "
                                                              "(any dependence that only rises or only falls)."),
    treatment: str = typer.Option(None, "--treatment", help="refutation: the factor whose effect on --observe is "
                                                            "estimated."),
    refuter: str = typer.Option(None, "--refuter", help="refutation: placebo, random-common-cause, subset or "
                                                        "negative-control."),
    share: float = typer.Option(None, "--share", help="refutation: the share of rows a subset keeps (default "
                                                      "0.8)."),
    control_column: str = typer.Option(None, "--control-column", help="refutation: negative-control's outcome, a "
                                                                      "column the treatment can't affect."),
    column_for: list[str] = typer.Option([], "--column-for", help="implied-independence: which column holds a "
                                                                  "factor, 'factor=column', where it isn't "
                                                                  "named like it."),
    source: str = typer.Option(None, "--source", help="The reference the criterion comes from (its key, from "
                                                      "`latris ref add`): cited on the test. published-value "
                                                      "needs one."),
    rationale: str = typer.Option(None, "--rationale", help="Why the model must behave this way."),
    model_type: str = _TYPE,
) -> None:
    """Record a test: what to change, what to read, and what must be true of it.

    Write a test before you have seen the result where you can: an expectation set afterwards proves
    little, and the report says which came first. Nothing is run until `latris test run`.
    """
    from latris.operations import model_tests

    observed = {"target": observe, "cell": cell, "metric": metric, "state": state}
    rank, than = _ranking(above, below, observed, than_cell, than_state)
    test, sha = model_tests.add_test(
        kind, statement, observe=observed, changes=_changes(change, set_to, do), sweep=_sweep(across, points),
        scenario=from_scenario,
        expect=expect, minimum=minimum, maximum=maximum, equals=equals, tolerance=tolerance, rank=rank, than=than,
        choice=chooses,
        other=_other_side(with_type, {"target": with_observe or observe, "cell": with_cell, "metric": with_metric,
                                      "state": with_state}, _changes(with_change, with_set, with_do)),
        independence=None if treatment or refuter else _independent(independent_of, dataset, given, column_for,
                                                                    dependence),
        refutation=_refuted({"treatment": treatment, "refuter": refuter, "seed": seed, "share": share,
                             "control_column": control_column}, dataset, given, column_for),
        data=_against_data(None if independent_of or treatment or refuter else dataset, {
            "time": time, "column": column, "after": hold_out_after, "fit": fit, "also": fit_column,
            "log": log_scale, "measure": measure, "split": split, "fraction": fraction, "k": folds, "seed": seed,
            "group": group_by, "min_rows": min_rows, "where": where}),
        source=source, rationale=rationale, model_type=model_type,
    )
    d = model_tests.describe(model_tests.standing(test.id))

    def human() -> None:
        _print_one(d)
        console.print(f"added · {_sha(sha)} · run it with `latris test run {test.id}`")

    emit(d, human=human, commit_sha=sha)


@app.command("edit")
@handle_cli_errors
def edit(
    test_id: str = typer.Argument(..., help="The test's ID, or the start of it."),
    statement: str = typer.Option(None, "--statement", help="What the test says, in a sentence."),
    rationale: str = typer.Option(None, "--rationale", help="Why the model must behave this way."),
    expect: str = _EXPECT,
    minimum: float = _MIN,
    maximum: float = _MAX,
    equals: float = _EQUALS,
    tolerance: str = _TOLERANCE,
    above: str = _ABOVE,
    below: str = _BELOW,
    chooses: str = _CHOOSES,
    than_cell: str = _THAN_CELL,
    than_state: str = _THAN_STATE,
    clear: list[str] = typer.Option([], "--clear", help="Drop one part of the criterion: min, max or tolerance."),
) -> None:
    """Change a test's statement, its rationale, or what its criterion says.

    A changed criterion is a different test: it reads as not run until it is run again, the record says
    it was edited after a run, and a person's confirmation of it lapses. What a test changes and reads
    isn't edited: write another test.
    """
    from latris.operations import model_tests

    was = model_tests.standing(test_id).test
    rank, than = _ranking(above, below, was.observe.model_dump(), than_cell, than_state)
    given = {"expect": expect, "min": minimum, "max": maximum, "equals": equals, "tolerance": tolerance,
             "rank": rank, "than": than, "choice": chooses}
    criterion: dict[str, Any] = {k: v for k, v in given.items() if v is not None}
    for part in clear:
        if part not in ("min", "max", "tolerance"):
            raise ValueError(f"--clear takes min, max or tolerance, got {part!r}")
        criterion[part] = None
    test, sha = model_tests.edit_test(test_id, statement=statement, rationale=rationale, criterion=criterion or None)
    d = model_tests.describe(model_tests.standing(test.id))

    def human() -> None:
        _print_one(d)
        console.print(f"edited · {_sha(sha)}")

    emit(d, human=human, commit_sha=sha)


@app.command("list")
@handle_cli_errors
def list_cmd(
    retired: bool = typer.Option(False, "--retired", help="Include the tests that have been retired."),
) -> None:
    """List the tests and where each stands: passed, failed, waived, inconclusive or not run."""
    from latris.operations import model_tests

    found = model_tests.standings(include_retired=retired)
    rows = [model_tests.describe(s) for s in found]

    def human() -> None:
        console.print(model_tests.summary(found))
        if not rows:
            console.print("[dim]Record one with `latris test add` (`latris test kinds` lists the kinds).[/dim]")
            return
        t = Table(show_header=True, header_style="bold")
        for c in ("ID", "Kind", "Test", "Criterion", "State"):
            t.add_column(c)
        for d in rows:
            marks = (" [dim](retired)[/dim]" if d["retired"] else "") + (
                " [dim](AI-proposed, not confirmed)[/dim]" if d["confirmed"] == "never" else "")
            t.add_row(d["id"], d["kind"], escape(d["statement"]) + marks, escape(d["criterion_words"]),
                      _state(d))
        console.print(t)

    emit(rows, human=human)


@app.command("show")
@handle_cli_errors
def show(
    test: str = typer.Argument(..., help="The test's ID, or the start of it (`latris test list` prints them)."),
) -> None:
    """Show one test in full: what it asks, every run, and everything recorded about it."""
    from latris.operations import model_tests
    from latris.operations import provenance_view as pv
    from latris.repo.project import require_project

    s = model_tests.standing(test)
    d = model_tests.describe(s)
    history = [r.model_dump(mode="json") for r in model_tests.runs(require_project(None)) if r.test_id == s.test.id]
    block = pv.block(s.test.id)

    def human() -> None:
        _print_one(d)
        if d["retired"]:
            console.print(f"  Retired    {d['retired']['at'][:10]} by {escape(d['retired']['author']['name'])}: "
                          f"{escape(d['retired']['rationale'])}")
        if history:
            console.print("  Runs")
            for r in history:
                at = f"commit {r['commit'][:10]}" if r["commit"] else "no commit"
                console.print(f"    {r['at'][:10]}  {r['outcome']:<12} {escape(r['detail'])} [dim]({at})[/dim]")
        console.print()
        for line in pv.block_lines(block):
            console.print(escape(line))

    emit({**d, "runs_history": history, "provenance": block.model_dump(mode="json")}, human=human)


@app.command("run")
@handle_cli_errors
def run(
    tests: list[str] = typer.Argument(None, help="The tests to run (default: every active test)."),
    stale: bool = typer.Option(False, "--stale", help="Only the tests not run since the model or the test changed."),
) -> None:
    """Run tests and record what happened. A failure stays on the record: change the model and run again,
    or accept it with a reason (`latris test waive`). Exits 0 whatever the outcomes: nothing is refused
    for a failing test."""
    from latris.operations import model_tests

    found, sha = model_tests.run_tests(list(tests or []), stale_only=stale)
    rows = [model_tests.describe(s) for s in found]

    def human() -> None:
        if not rows:
            console.print("Nothing to run." + (" Every test has run on the model as it is." if stale else
                                               " No tests recorded: `latris test add` records one."))
            return
        for d in rows:
            console.print(f"{_state(d)}  {escape(d['statement'])}  [dim]{d['id']}[/dim]")
            console.print(f"    {escape(d['last_run']['detail'])}")
        console.print(model_tests.summary(model_tests.standings()) + (f" · {_sha(sha)}" if sha else ""))

    emit(rows, human=human, commit_sha=sha)


@app.command("confirm")
@handle_cli_errors
def confirm(
    test: str = typer.Argument(..., help="The test's ID."),
    confirmed_by_person: bool = CONFIRMED_BY_PERSON,
) -> None:
    """Confirm a test: a person has read it and agrees the model must behave this way. The same as
    checking anything else (`latris mature review`). An AI proposes tests; only a person confirms one."""
    from latris.operations import model_tests

    require_person(confirmed_by_person, "Confirming a test")
    confirmed, sha = model_tests.confirm_test(test)

    def human() -> None:
        console.print(f"confirmed: {escape(confirmed.statement)} · {_sha(sha)}")

    emit(confirmed, human=human, commit_sha=sha)


@app.command("waive")
@handle_cli_errors
def waive(
    test: str = typer.Argument(..., help="The test's ID."),
    rationale: str = typer.Option(None, "--rationale", help="Why the failure is accepted."),
    confirmed_by_person: bool = CONFIRMED_BY_PERSON,
) -> None:
    """Accept a failed test, with the reason. The failure stays on the record and the report shows the
    reason beside it. A person's call: it is recorded as a decision about the test."""
    from latris.operations import model_tests

    require_person(confirmed_by_person, "Accepting a failed test")
    decision, sha = model_tests.waive_test(test, rationale)

    def human() -> None:
        console.print(f"accepted, as decision [cyan]{decision.id}[/cyan] · {_sha(sha)}")

    emit(decision, human=human, commit_sha=sha)


@app.command("retire")
@handle_cli_errors
def retire(
    test: str = typer.Argument(..., help="The test's ID."),
    rationale: str = typer.Option(None, "--rationale", help="Why the test no longer applies."),
) -> None:
    """Take a test off the active list. It stays on the record with its runs."""
    from latris.operations import model_tests

    retired, sha = model_tests.retire_test(test, rationale)

    def human() -> None:
        console.print(f"retired: {escape(retired.statement)} · {_sha(sha)}")

    emit(retired, human=human, commit_sha=sha)


@app.command("remove")
@handle_cli_errors
def remove(test: str = typer.Argument(..., help="The test's ID.")) -> None:
    """Remove a test that has never run (a mistake). One that has run is retired instead."""
    from latris.operations import model_tests

    removed, sha = model_tests.remove_test(test)

    def human() -> None:
        console.print(f"removed: {escape(removed.statement)} · {_sha(sha)}")

    emit(removed, human=human, commit_sha=sha)
