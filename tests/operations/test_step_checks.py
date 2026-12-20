"""Step checks (#362; docs/engineering/DATA.md → "Checks and tests"): each built-in one holding and
failing, a check of the project's own, and what a failed check does to a run."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from latris.operations import recipes, step_checks
from latris.repo import store
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import iter_jsonl, load_model
from latris.schema import Recipe, StepRun, new_id
from latris.schema.recipes import BUILT_IN_CHECKS, Step, StepCheck

# ── The built-in checks, on tables worked by hand ──────────────────────────────────────────────────────


def _step(checks: list[dict], *, inputs: dict[str, str] | None = None, key: list[str] | None = None) -> Step:
    return Step(id=new_id("step"), name="s", run="steps/x.py:f", inputs=inputs if inputs is not None else {"table": "d"},
                key=key or [], checks=checks, origin="human-direct")


def _problems(table: pd.DataFrame, check: dict, *, before: dict[str, pd.DataFrame] | None = None,
              key: list[str] | None = None) -> list[str]:
    before = before if before is not None else {"table": table}
    step = _step([check], inputs={name: "d" for name in before}, key=key)
    assert step_checks.settings_problems(step.checks[0], step) == []
    return step_checks.run_built_in(step.checks[0], table, {n: step_checks.facts_of(t) for n, t in before.items()}, step)


BEFORE = pd.DataFrame({"station": ["a", "a", "b"], "rain": [2.0, None, 5.5], "day": [1, 2, 1]})


def test_no_new_missing_holds_when_nothing_became_missing() -> None:
    after = BEFORE.assign(rain=BEFORE["rain"].fillna(0.0))
    assert _problems(after, {"check": "no-new-missing"}, before={"table": BEFORE}) == []
    assert _problems(BEFORE.copy(), {"check": "no-new-missing"}, before={"table": BEFORE}) == []  # 1 before, 1 after


def test_no_new_missing_fails_when_a_column_gained_missing_values() -> None:
    after = BEFORE.assign(day=pd.array([1, None, None], dtype="Int64"))
    problems = _problems(after, {"check": "no-new-missing"}, before={"table": BEFORE})
    assert problems == ["column 'day' has 2 missing values; the input 'table' had 0"]


def test_no_new_missing_reads_a_named_new_column_as_having_had_none() -> None:
    """A join that found no match leaves a new column missing: named, it is held to none."""
    after = BEFORE.assign(mean=[1.0, None, 2.0])
    assert _problems(after, {"check": "no-new-missing"}, before={"table": BEFORE}) == []  # not in the input: not held
    named = {"check": "no-new-missing", "params": {"columns": ["mean"]}}
    assert _problems(after, named, before={"table": BEFORE}) == ["column 'mean' has 1 missing value; the input 'table' had 0"]
    gone = {"check": "no-new-missing", "params": {"columns": ["snow"]}}
    assert _problems(after, gone, before={"table": BEFORE}) == ["the output has no column 'snow'"]


def test_no_new_missing_compares_with_the_input_named() -> None:
    other = pd.DataFrame({"rain": [None, None, None]})
    check = {"check": "no-new-missing", "params": {"against": "other"}}
    assert _problems(BEFORE, check, before={"table": BEFORE.assign(rain=1.0), "other": other}) == []
    check = {"check": "no-new-missing", "params": {"against": "table"}}
    assert _problems(BEFORE, check, before={"table": BEFORE.assign(rain=1.0), "other": other}) == [
        "column 'rain' has 1 missing value; the input 'table' had 0"]


def test_rows_unchanged_holds_and_fails() -> None:
    assert _problems(BEFORE.sort_values("rain"), {"check": "rows-unchanged"}, before={"table": BEFORE}) == []
    assert _problems(BEFORE.head(2), {"check": "rows-unchanged"}, before={"table": BEFORE}) == [
        "the output has 2 rows; the input 'table' had 3"]
    doubled = pd.concat([BEFORE, BEFORE])
    assert _problems(doubled, {"check": "rows-unchanged"}, before={"table": BEFORE}) == [
        "the output has 6 rows; the input 'table' had 3"]


def test_key_unique_holds_and_fails_on_the_steps_key_or_its_own_columns() -> None:
    assert _problems(BEFORE, {"check": "key-unique"}, key=["station", "day"]) == []
    problems = _problems(BEFORE, {"check": "key-unique"}, key=["station"])
    assert problems == ["1 row repeats a key (station) another row has: station='a'"]
    # The check's own columns win over the step's key.
    assert _problems(BEFORE, {"check": "key-unique", "params": {"columns": ["station", "day"]}}, key=["station"]) == []
    assert _problems(BEFORE, {"check": "key-unique", "params": {"columns": ["nowhere"]}}) == [
        "the output has no column 'nowhere'"]


def test_key_unique_counts_every_repeat() -> None:
    table = pd.DataFrame({"k": [1, 1, 1, 2, 2, 3]})
    assert _problems(table, {"check": "key-unique", "params": {"columns": ["k"]}}) == [
        "3 rows repeat a key (k) another row has: k=1; k=2"]


def test_columns_present_holds_and_fails() -> None:
    assert _problems(BEFORE, {"check": "columns-present", "params": {"columns": ["rain", "day"]}}) == []
    assert _problems(BEFORE, {"check": "columns-present", "params": {"columns": ["rain", "snow"]}}) == [
        "the output has no column 'snow' (it has: station, rain, day)"]


def test_in_range_holds_with_the_bounds_allowed_and_missing_values_left_out() -> None:
    table = pd.DataFrame({"share": [0.0, 0.25, None, 1.0]})
    assert _problems(table, {"check": "in-range", "params": {"column": "share", "minimum": 0, "maximum": 1}}) == []
    assert _problems(table, {"check": "in-range", "params": {"column": "share", "minimum": 0}}) == []


def test_in_range_fails_below_and_above() -> None:
    table = pd.DataFrame({"share": [-0.5, 0.25, 1.5, 3.0]})
    problems = _problems(table, {"check": "in-range", "params": {"column": "share", "minimum": 0, "maximum": 1}})
    assert problems == ["1 value of 'share' is below 0; the lowest is -0.5",
                        "2 values of 'share' are above 1; the highest is 3.0"]
    assert _problems(table, {"check": "in-range", "params": {"column": "share", "maximum": 3}}) == []


def test_in_range_refuses_a_column_that_has_no_range() -> None:
    table = pd.DataFrame({"name": ["a", "b"], "flag": [True, False]})
    for column in ("name", "flag"):
        problems = _problems(table, {"check": "in-range", "params": {"column": column, "minimum": 0}})
        assert len(problems) == 1 and "isn't numeric" in problems[0]
    assert _problems(table, {"check": "in-range", "params": {"column": "gone", "minimum": 0}}) == [
        "the output has no column 'gone'"]


def test_every_built_in_check_is_tested_here() -> None:
    source = Path(__file__).read_text(encoding="utf-8")
    assert all(f'"check": "{name}"' in source for name in BUILT_IN_CHECKS)


# ── How a step lists one ───────────────────────────────────────────────────────────────────────────────


def test_a_check_is_a_built_in_one_or_a_function_and_not_both() -> None:
    assert StepCheck(check="key-unique").name == "key-unique"
    assert StepCheck(run="steps/checks.py:positive").name == "steps/checks.py:positive"
    for wrong in ({}, {"check": "key-unique", "run": "steps/checks.py:positive"}, {"check": "no-such-check"},
                  {"run": "not a function"}):
        with pytest.raises(ValueError):
            StepCheck(**wrong)


@pytest.mark.parametrize(("check", "says"), [
    ({"check": "rows-unchanged", "params": {"tolerance": 1}}, "has no setting 'tolerance'"),
    ({"check": "rows-unchanged", "params": {"against": "nobody"}}, "is no input of the step"),
    ({"check": "key-unique"}, "give the step a key"),
    ({"check": "key-unique", "params": {"columns": []}}, "list of column names"),
    ({"check": "no-new-missing", "params": {"columns": 3}}, "list of column names"),
    ({"check": "columns-present"}, "needs columns"),
    ({"check": "in-range", "params": {"minimum": 0}}, "needs column"),
    ({"check": "in-range", "params": {"column": "x"}}, "needs minimum, maximum or both"),
    ({"check": "in-range", "params": {"column": "x", "minimum": "low"}}, "needs minimum as a number"),
    ({"check": "in-range", "params": {"column": "x", "minimum": True}}, "needs minimum as a number"),
    ({"check": "in-range", "params": {"column": "x", "maximum": 10 ** 400}}, "needs maximum as a number"),
    ({"check": "in-range", "params": {"column": "x", "maximum": float("inf")}}, "needs maximum as a number"),
    ({"check": "in-range", "params": {"column": "x", "minimum": 2, "maximum": 1}}, "above maximum"),
])
def test_settings_that_cannot_run_are_named(check: dict, says: str) -> None:
    step = _step([check])
    problems = step_checks.settings_problems(step.checks[0], step)
    assert len(problems) == 1 and says in problems[0], problems


def test_a_comparing_check_needs_to_know_which_input_when_there_are_several() -> None:
    step = _step([{"check": "rows-unchanged"}], inputs={"table": "d", "totals": "e"})
    assert "say which" in step_checks.settings_problems(step.checks[0], step)[0]
    none = _step([{"check": "rows-unchanged"}], inputs={})
    assert "the step has none" in step_checks.settings_problems(none.checks[0], none)[0]


# ── In a recipe, and in a run ──────────────────────────────────────────────────────────────────────────

RAIN = "station,day,rain\na,1,2.0\na,2,\nb,1,5.5\nb,2,1.0\n"

STEPS = '''
"""Steps for the rain table, and checks of the project's own."""


def fill(table, *, value=0.0):
    table["rain"] = table["rain"].fillna(value)
    return table


def same(table):
    return table


def totals(table):
    return table.groupby("station", as_index=False)["rain"].sum()


def drop_all_rain(table):
    table["rain"] = float("nan")
    return table


def no_negative_rain(output):
    """Rain is never negative."""
    low = output[output["rain"] < 0]
    return [f"{len(low)} rows have negative rain"] if len(low) else []


def at_most(output, *, column, limit):
    over = int((output[column] > limit).sum())
    return [f"{over} values of {column} are over {limit}"] if over else []


def raises(output):
    raise KeyError("snow")


def forgets_to_return(output):
    len(output)


def spoils(output):
    output["rain"] = -1.0
    return []


def two_tables(output, other):
    return []


def a_spare_table(output, other=None):
    return []


def no_table():
    return []


def returns_a_tuple(output):
    return ()


def returns_numbers(output):
    return [3]


async def waits(output):
    return []
'''


def _base(base: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How wet is each station?")
    csv = base / "rain.csv"
    csv.write_text(RAIN, encoding="utf-8")
    datasets.upload_dataset(csv, name="rain", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "rain.py").write_text(STEPS, encoding="utf-8")
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def _recipe(root: Path, first_checks: list[dict], *, function: str = "fill", name: str = "wet") -> Recipe:
    """filled → totals; the checks are on the first step."""
    recipe, _ = recipes.create_recipe(name, datasets={"rain": "rain"}, outputs=["totals"], root=root, steps=[
        {"name": "filled", "run": f"steps/rain.py:{function}", "inputs": {"table": "rain"},
         "key": ["station", "day"], "checks": first_checks},
        {"name": "totals", "run": "steps/rain.py:totals", "inputs": {"table": "filled"}},
    ])
    return recipe


ALL_HOLD = [
    {"check": "no-new-missing"},
    {"check": "rows-unchanged"},
    {"check": "key-unique"},
    {"check": "columns-present", "params": {"columns": ["station", "day", "rain"]}},
    {"check": "in-range", "params": {"column": "rain", "minimum": 0}},
    {"run": "steps/rain.py:no_negative_rain"},
    {"run": "steps/rain.py:at_most", "params": {"column": "rain", "limit": 100}},
]


def test_a_recipe_file_holds_its_checks_and_reads_back(root: Path) -> None:
    recipe = _recipe(root, ALL_HOLD)
    back = load_model(Recipe, ProjectPaths(root).data_recipe("wet"))
    assert back == recipe
    assert [c.name for c in back.steps[0].checks] == [
        "no-new-missing", "rows-unchanged", "key-unique", "columns-present", "in-range",
        "steps/rain.py:no_negative_rain", "steps/rain.py:at_most"]
    assert back.steps[1].checks == []
    assert recipes.check("wet", root)[1] == []


def test_a_run_records_each_checks_result(root: Path) -> None:
    _recipe(root, ALL_HOLD)
    outcome, _ = recipes.run("wet", root=root)
    assert outcome.succeeded and [r.step for r in outcome.runs] == ["filled", "totals"]
    filled = outcome.runs[0]
    assert [(c.check, c.passed, c.problems) for c in filled.checks] == [(c["check"] if "check" in c else c["run"], True, [])
                                                                        for c in ALL_HOLD]
    assert filled.checks[4].params == {"column": "rain", "minimum": 0}
    assert filled.failed_checks == [] and outcome.runs[1].checks == []
    stored = list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl))
    assert stored == outcome.runs


def test_a_failed_check_marks_the_output_failed_and_stops_the_run(root: Path) -> None:
    _recipe(root, [{"check": "rows-unchanged"}, {"check": "no-new-missing"},
                   {"check": "in-range", "params": {"column": "rain", "minimum": 0}}], function="drop_all_rain")
    outcome, sha = recipes.run("wet", root=root)
    assert not outcome.succeeded and outcome.outputs == {}
    assert [r.step for r in outcome.runs] == ["filled"]  # the step downstream didn't run
    run = outcome.runs[0]
    assert not run.succeeded
    assert run.error == "1 check failed on the output: no-new-missing"
    assert [(c.check, c.passed) for c in run.checks] == [("rows-unchanged", True), ("no-new-missing", False),
                                                         ("in-range", True)]
    assert run.failed_checks[0].problems == ["column 'rain' has 4 missing values; the input 'table' had 1"]
    # The output is still described and kept, so it can be looked at.
    assert run.output is not None and run.rows == 4 and store.has(root, run.stored_as)
    assert sha  # the record is committed
    assert list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl)) == [run]


def test_once_the_step_is_right_the_run_goes_on(root: Path) -> None:
    """Until the step or the check changes: here the step does."""
    _recipe(root, [{"check": "no-new-missing"}], function="drop_all_rain")
    assert not recipes.run("wet", root=root)[0].succeeded
    path = ProjectPaths(root).data_recipe("wet")
    path.write_text(path.read_text(encoding="utf-8").replace("drop_all_rain", "fill"), encoding="utf-8")
    outcome, _ = recipes.run("wet", root=root)
    assert outcome.succeeded and set(outcome.outputs) == {"totals"}


def test_a_check_compares_with_the_input_as_it_was_handed_over(root: Path) -> None:
    """``fill`` changes the table it is handed; the input still had one missing value."""
    _recipe(root, [{"check": "no-new-missing"}])
    outcome, _ = recipes.run("wet", root=root)
    assert outcome.succeeded


@pytest.mark.parametrize(("check", "says"), [
    ({"run": "steps/rain.py:at_most", "params": {"column": "rain", "limit": 1}}, ["2 values of rain are over 1"]),
    ({"run": "steps/rain.py:raises"}, ["the check raised KeyError: 'snow'"]),
    ({"run": "steps/rain.py:forgets_to_return"}, None),
    ({"run": "steps/rain.py:returns_a_tuple"},
     ["the check returned a tuple, not a list of problems in words (an empty list when it holds)"]),
    ({"run": "steps/rain.py:returns_numbers"},
     ["the check returned a list that isn't all text, not a list of problems in words (an empty list when it holds)"]),
])
def test_a_check_of_the_projects_own_fails_with_what_it_says(root: Path, check: dict, says: list[str] | None) -> None:
    _recipe(root, [check])
    outcome, _ = recipes.run("wet", root=root)
    run = outcome.runs[-1]
    assert not outcome.succeeded and run.step == "filled"
    assert run.error == f"1 check failed on the output: {check['run']}"
    if says is None:
        assert "returned nothing, not a list of problems" in run.checks[0].problems[0]
    else:
        assert run.checks[0].problems == says


def test_a_check_cannot_change_what_is_stored(root: Path) -> None:
    _recipe(root, [{"run": "steps/rain.py:spoils"}, {"run": "steps/rain.py:no_negative_rain"}])
    outcome, _ = recipes.run("wet", root=root)
    assert outcome.succeeded
    stored = pd.read_parquet(store.path(root, outcome.runs[0].stored_as))
    assert stored["rain"].tolist() == [2.0, 0.0, 5.5, 1.0]


@pytest.mark.parametrize(("check", "says"), [
    ({"check": "in-range", "params": {"column": "rain"}}, "check 'in-range' needs minimum, maximum or both"),
    ({"run": "steps/rain.py:nowhere"}, "defines no function nowhere"),
    ({"run": "steps/missing.py:f"}, "there is no file data/steps/missing.py"),
    ({"run": "steps/rain.py:waits"}, "is async"),
    ({"run": "steps/rain.py:two_tables"}, "must take the step's output as its one ordinary parameter"),
    ({"run": "steps/rain.py:a_spare_table"}, "must take the step's output as its one ordinary parameter"),
    ({"run": "steps/rain.py:no_table"}, "must take the step's output as its one ordinary parameter"),
    ({"check": "in-range", "params": {"column": "rain", "maximum": 10 ** 400}}, "needs maximum as a number"),
    ({"run": "steps/rain.py:at_most", "params": {"column": "rain"}}, "needs the setting 'limit'"),
    ({"run": "steps/rain.py:no_negative_rain", "params": {"limit": 1}}, "setting 'limit' names no keyword-only parameter"),
    ({"run": "elsewhere/outside.py:f"}, "isn't under data/steps/"),
])
def test_a_check_that_cannot_run_refuses_the_recipe_before_anything_runs(root: Path, check: dict, says: str) -> None:
    _recipe(root, [check])
    _, problems = recipes.check("wet", root)
    assert [p.kind for p in problems] == ["check"] and problems[0].step == "filled"
    assert says in problems[0].message and problems[0].message.startswith("step 'filled': check ")
    with pytest.raises(recipes.RecipeError):
        recipes.run("wet", root=root)
    assert not ProjectPaths(root).data_runs_jsonl.exists()


def test_checking_a_recipe_imports_no_check(root: Path) -> None:
    steps = ProjectPaths(root).data_steps_dir
    (steps / "loud.py").write_text("raise SystemExit('imported')\n\ndef quiet(output):\n    return []\n", encoding="utf-8")
    _recipe(root, [{"run": "steps/loud.py:quiet"}])
    assert recipes.check("wet", root)[1] == []
