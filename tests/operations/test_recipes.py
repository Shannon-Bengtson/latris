"""Recipes and the runner, for tables (#358; docs/engineering/DATA.md → "The recipe", "Running a recipe")."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

from latris.operations import recipes
from latris.operations._table_identity import table_fingerprint
from latris.operations.errors import NotFoundError
from latris.repo import store
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import iter_jsonl, load_model
from latris.schema import Recipe, StepRun, new_id

RAIN = "station,day,rain\na,1,2.0\na,2,\nb,1,5.5\nb,2,1.0\n"
# The objects registering RAIN puts in the store: its bytes, and the Parquet copy of its table (#438).
REGISTERED = 2

STEPS = '''
"""Steps for the rain table. Plain functions: nothing here knows about Latris."""


def fill(table, *, value=0.0):
    """Missing rain becomes ``value``."""
    table["rain"] = table["rain"].fillna(value)
    return table


def totals(table):
    """Total rain per station."""
    return table.groupby("station")["rain"].sum().to_frame("total")


def share(table, totals, *, how):
    """Each day's share of its station's total."""
    out = table.merge(totals, on="station", how=how)
    out["share"] = out["rain"] / out["total"]
    return out


def scale(table, factor=1.0, *, column):
    table[column] = table[column] * factor
    return table


def broken(table):
    raise KeyError("no column 'snow'")


def not_a_table(table):
    return table["rain"].sum()
'''


def _base(base: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="How wet is each station?")
    csv = base / "rain.csv"
    csv.write_text(RAIN, encoding="utf-8")
    datasets.add_dataset(csv, name="rain", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "rain.py").write_text(STEPS, encoding="utf-8")
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_base)


def _three(root: Path, name: str = "wet") -> Recipe:
    """filled → totals, and filled + totals → shared: a branch and a join. Written out of order on purpose."""
    recipe, _ = recipes.create_recipe(name, datasets={"rain": "rain"}, outputs=["shared"], root=root, steps=[
        {"name": "shared", "run": "steps/rain.py:share", "inputs": {"table": "filled", "totals": "totals"},
         "params": {"how": "left"}, "key": ["station", "day"]},
        {"name": "filled", "run": "steps/rain.py:fill", "inputs": {"table": "rain"}},
        {"name": "totals", "run": "steps/rain.py:totals", "inputs": {"table": "filled"}},
    ])
    return recipe


def _stored(root: Path, run: StepRun) -> pd.DataFrame:
    assert run.stored_as is not None
    store.verify(root, run.stored_as)
    return pd.read_parquet(store.path(root, run.stored_as))


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", check=True).stdout


# ── Recipes as files ───────────────────────────────────────────────────────────────────────────────────


def test_a_recipe_is_one_committed_file_named_for_it(root: Path) -> None:
    recipe = _three(root)
    file = ProjectPaths(root).data_recipe("wet")
    assert file == root / "data" / "recipes" / "wet.yaml"
    assert load_model(Recipe, file) == recipe
    assert recipe.datasets == {"rain": next(iter(recipe.datasets.values()))}
    assert recipe.datasets["rain"].startswith("dataset_")
    assert all(s.id.startswith("step_") and s.origin == "human-direct" for s in recipe.steps)
    tracked = _git(root, "ls-files", "data").split()
    assert "data/recipes/wet.yaml" in tracked and "data/steps/rain.py" in tracked
    assert _git(root, "status", "--short") == ""
    assert [r.name for r in recipes.list_recipes(root)] == ["wet"]
    assert recipes.get_recipe("wet", root) == recipes.get_recipe(recipe.id, root) == recipe
    with pytest.raises(NotFoundError, match="no recipe 'dry'"):
        recipes.get_recipe("dry", root)
    with pytest.raises(ValueError, match="already exists"):
        _three(root)


def test_steps_are_ordered_by_what_they_read(root: Path) -> None:
    recipe = _three(root)
    assert [s.name for s in recipe.steps] == ["shared", "filled", "totals"]  # as written
    assert [s.name for s in recipes.ordered(recipe) or []] == ["filled", "totals", "shared"]
    assert recipes.reads(recipe, recipe.steps[0]) == ["filled", "totals"]
    assert [s.name for s in recipes.needed(recipe, ["totals"])] == ["filled", "totals"]


# ── Refusals, before anything runs ─────────────────────────────────────────────────────────────────────


def _refused(root: Path, steps: list[dict], outputs: list[str] | None = None, datasets: dict | None = None,
             ) -> list[tuple[str | None, str]]:
    """The problems of a recipe with these steps, as (step, kind); and it runs nothing and records nothing."""
    name = f"r{len(recipes.list_recipes(root))}"
    recipes.create_recipe(name, datasets={"rain": "rain"} if datasets is None else datasets,
                          outputs=[steps[-1]["name"]] if outputs is None else outputs, steps=steps, root=root)
    _, problems = recipes.check(name, root)
    assert problems, "expected a refusal"
    with pytest.raises(recipes.RecipeError) as refused:
        recipes.run(name, root=root)
    assert [p.message for p in refused.value.problems] == [p.message for p in problems]
    assert all(p.message in str(refused.value) for p in problems)
    assert not ProjectPaths(root).data_runs_jsonl.exists()
    assert store.status(root).objects == REGISTERED  # what registering the dataset stored, alone
    for p in problems:
        assert p.kind in recipes.PROBLEM_KINDS
        if p.step is not None:
            assert f"step {p.step!r}" in p.message or f"name {p.step!r}" in p.message or f"{p.step!r} names" in p.message
    return [(p.step, p.kind) for p in problems]


def _fill(**changes) -> dict:
    return {"name": "filled", "run": "steps/rain.py:fill", "inputs": {"table": "rain"}, **changes}


def test_an_input_that_names_no_parameter(root: Path) -> None:
    assert _refused(root, [_fill(inputs={"table": "rain", "tabel": "rain"})]) == [("filled", "unknown_parameter")]
    _, (problem,) = recipes.check("r0", root)
    assert problem.message == ("step 'filled': input 'tabel' names no parameter of fill() in data/steps/rain.py; "
                               "its data inputs are: table")


def test_a_setting_that_names_no_parameter(root: Path) -> None:
    assert _refused(root, [_fill(params={"valu": 1.0})]) == [("filled", "unknown_parameter")]
    _, (problem,) = recipes.check("r0", root)
    assert "setting 'valu' names no parameter" in problem.message and "its settings are: value" in problem.message


def test_a_required_input_or_setting_that_is_missing(root: Path) -> None:
    assert _refused(root, [_fill(inputs={})]) == [("filled", "missing_parameter")]
    _, (problem,) = recipes.check("r0", root)
    assert "needs data for 'table'; add it under inputs" in problem.message
    steps = [_fill(), {"name": "totals", "run": "steps/rain.py:totals", "inputs": {"table": "filled"}},
             {"name": "shared", "run": "steps/rain.py:share", "inputs": {"table": "filled", "totals": "totals"}}]
    assert _refused(root, steps) == [("shared", "missing_parameter")]
    _, (problem,) = recipes.check("r1", root)
    assert "needs the setting 'how'; add it under params" in problem.message


def test_a_parameter_with_a_default_may_be_left_out(root: Path) -> None:
    recipes.create_recipe("ok", datasets={"rain": "rain"}, outputs=["scaled"], root=root, steps=[
        {"name": "scaled", "run": "steps/rain.py:scale", "inputs": {"table": "rain"}, "params": {"column": "rain"}}])
    assert recipes.check("ok", root)[1] == []


def test_a_setting_given_as_data_or_data_given_as_a_setting(root: Path) -> None:
    kinds = _refused(root, [_fill(inputs={"table": "rain", "value": "rain"})])
    assert kinds == [("filled", "wrong_kind")]
    kinds = _refused(root, [{"name": "scaled", "run": "steps/rain.py:scale", "inputs": {"table": "rain"},
                             "params": {"column": "rain", "factor": 2.0}}])
    assert kinds == [("scaled", "wrong_kind")]
    _, (problem,) = recipes.check("r1", root)
    assert "setting 'factor' is a data input of scale()" in problem.message


def test_a_name_that_refers_to_nothing(root: Path) -> None:
    assert _refused(root, [_fill(inputs={"table": "rainfall"})]) == [("filled", "unknown_name")]
    _, (problem,) = recipes.check("r0", root)
    assert "input 'table' reads 'rainfall', which is neither a dataset of the recipe (rain) nor one of its steps" \
        in problem.message
    assert _refused(root, [_fill()], outputs=["filed"]) == [(None, "unknown_name")]
    assert _refused(root, [_fill()], outputs=[]) == [(None, "no_outputs")]


def test_a_dataset_that_is_not_registered(root: Path) -> None:
    from latris.operations import datasets

    _three(root)
    datasets.remove_dataset("rain", root=root)
    _, problems = recipes.check("wet", root)
    assert [(p.step, p.kind) for p in problems] == [(None, "unknown_name")]
    assert "dataset 'rain' is dataset_" in problems[0].message and "isn't registered" in problems[0].message


def test_a_step_name_used_twice(root: Path) -> None:
    assert _refused(root, [_fill(), _fill(params={"value": 1.0})]) == [("filled", "duplicate_step")]
    _, (problem,) = recipes.check("r0", root)
    assert problem.message.startswith("step name 'filled' is used 2 times")


def test_a_step_named_like_a_dataset(root: Path) -> None:
    assert ("rain", "ambiguous_name") in _refused(root, [_fill(name="rain")])


def test_steps_that_form_a_cycle(root: Path) -> None:
    steps = [_fill(name="a", inputs={"table": "c"}), _fill(name="b", inputs={"table": "a"}),
             _fill(name="c", inputs={"table": "b"}), _fill(name="after", inputs={"table": "c"})]
    assert _refused(root, steps) == [(None, "cycle")]
    _, (problem,) = recipes.check("r0", root)
    assert problem.message.startswith("steps a, b, c form a cycle")  # not the step that only reads the cycle
    assert recipes.ordered(recipes.get_recipe("r0", root)) is None
    assert _refused(root, [_fill(inputs={"table": "filled"})]) == [(None, "cycle")]  # a step that reads itself


def test_a_file_or_a_function_that_is_not_there(root: Path) -> None:
    assert _refused(root, [_fill(run="steps/missing.py:fill")]) == [("filled", "step_file")]
    assert _refused(root, [_fill(run="steps/rain.py:fil")]) == [("filled", "step_file")]
    _, (problem,) = recipes.check("r1", root)
    assert "defines no function fil (it defines: fill, totals, share, scale, broken, not_a_table)" in problem.message
    assert _refused(root, [_fill(run="files/rain.py:fill")]) == [("filled", "step_file")]
    _, (problem,) = recipes.check("r2", root)
    assert "isn't under data/steps/" in problem.message
    steps = ProjectPaths(root).data_steps_dir
    (steps / "bad.py").write_text("def fill(table:\n    return table\n", encoding="utf-8")
    (steps / "later.py").write_text("async def fill(table):\n    return table\n", encoding="utf-8")
    assert _refused(root, [_fill(run="steps/bad.py:fill")]) == [("filled", "step_file")]
    _, (problem,) = recipes.check("r3", root)
    assert "isn't valid Python (line 1)" in problem.message
    assert _refused(root, [_fill(run="steps/later.py:fill")]) == [("filled", "step_file")]


def test_every_problem_is_said_at_once(root: Path) -> None:
    kinds = _refused(root, outputs=["nowhere"], steps=[
        _fill(inputs={"tabel": "rainfall"}, params={"valu": 0}),
        {"name": "shared", "run": "steps/rain.py:share", "inputs": {"table": "filled"}},
    ])
    assert kinds == [
        (None, "unknown_name"),  # the output
        ("filled", "unknown_name"), ("filled", "unknown_parameter"), ("filled", "unknown_parameter"),
        ("filled", "missing_parameter"),
        ("shared", "missing_parameter"), ("shared", "missing_parameter"),
    ]


def test_check_reads_a_step_file_and_never_runs_it(root: Path) -> None:
    marker = root.parent / "ran.txt"
    code = f"open({str(marker)!r}, 'w', encoding='utf-8').write('ran')\n\n\ndef fill(table, *, value=0.0):\n    return table\n"
    (ProjectPaths(root).data_steps_dir / "loud.py").write_text(code, encoding="utf-8")
    recipes.create_recipe("loud", datasets={"rain": "rain"}, outputs=["filled"], steps=[_fill(run="steps/loud.py:fill")],
                          root=root)
    assert recipes.check("loud", root)[1] == []
    assert not marker.exists()
    recipes.run("loud", root=root)
    assert marker.read_text(encoding="utf-8") == "ran"


def test_a_loaded_function_is_held_to_the_same_wiring(root: Path) -> None:
    """A decorator can make the function that runs take something other than the file's text says."""
    code = ("def swap(fn):\n    def other(frame, *, value=0.0):\n        return fn(frame, value=value)\n"
            "    return other\n\n\n@swap\ndef fill(table, *, value=0.0):\n    return table\n")
    (ProjectPaths(root).data_steps_dir / "wrapped.py").write_text(code, encoding="utf-8")
    recipes.create_recipe("wrapped", datasets={"rain": "rain"}, outputs=["filled"], root=root,
                          steps=[_fill(run="steps/wrapped.py:fill")])
    assert recipes.check("wrapped", root)[1] == []  # the text fits
    with pytest.raises(recipes.RecipeError, match="input 'table' names no parameter of fill"):
        recipes.run("wrapped", root=root)
    assert not ProjectPaths(root).data_runs_jsonl.exists()


def test_a_file_that_cannot_be_loaded_refuses_the_run(root: Path) -> None:
    code = "import a_module_nobody_has\n\n\ndef fill(table):\n    return table\n"
    (ProjectPaths(root).data_steps_dir / "needs.py").write_text(code, encoding="utf-8")
    recipes.create_recipe("needs", datasets={"rain": "rain"}, outputs=["filled"], root=root,
                          steps=[_fill(run="steps/needs.py:fill")])
    with pytest.raises(recipes.RecipeError, match="couldn't be loaded .ModuleNotFoundError"):
        recipes.run("needs", root=root)
    assert not ProjectPaths(root).data_runs_jsonl.exists()


# ── Running ────────────────────────────────────────────────────────────────────────────────────────────


def test_three_steps_with_a_branch_and_a_join(root: Path) -> None:
    recipe = _three(root)
    head = _git(root, "rev-parse", "HEAD").strip()
    outcome, sha = recipes.run("wet", root=root)
    assert outcome.succeeded and [r.step for r in outcome.runs] == ["filled", "totals", "shared"]
    filled, totals, shared = outcome.runs

    # Worked without Latris: the missing reading is 0, so a totals 2.0 and b 6.5.
    raw = pd.DataFrame({"station": ["a", "a", "b", "b"], "day": [1, 2, 1, 2], "rain": [2.0, None, 5.5, 1.0]})
    want_filled = raw.assign(rain=[2.0, 0.0, 5.5, 1.0])
    want_totals = pd.DataFrame({"station": ["a", "b"], "total": [2.0, 6.5]})
    want_shared = want_filled.assign(total=[2.0, 2.0, 6.5, 6.5], share=[1.0, 0.0, 5.5 / 6.5, 1.0 / 6.5])
    for run, want in ((filled, want_filled), (totals, want_totals), (shared, want_shared)):
        pd.testing.assert_frame_equal(_stored(root, run), want, check_dtype=False)
        assert run.output == table_fingerprint(want) and run.output_type == "table"
        assert run.rows == len(want) and [c.name for c in run.columns] == list(want.columns)

    # Each record says what the step was handed: the dataset's table, then the outputs before it.
    assert filled.inputs == {"table": table_fingerprint(raw)}
    assert totals.inputs == {"table": filled.output}
    assert shared.inputs == {"table": filled.output, "totals": totals.output}
    assert shared.params == {"how": "left"} and filled.params == {}
    by_name = {s.name: s for s in recipe.steps}
    for run in outcome.runs:
        assert run.id.startswith("data-run_") and run.step_id == by_name[run.step].id
        assert (run.recipe_id, run.recipe, run.recipe_commit) == (recipe.id, "wet", head)
        assert run.author.name and run.duration_seconds >= 0 and run.error is None
    assert outcome.outputs == {"shared": shared.output}

    # The records are appended and committed; the tables are in the store, outside git.
    paths = ProjectPaths(root)
    assert list(iter_jsonl(StepRun, paths.data_runs_jsonl)) == outcome.runs == recipes.list_runs(root=root)
    assert sha == _git(root, "rev-parse", "HEAD").strip() != head
    assert _git(root, "show", "--name-only", "--format=", "HEAD").split() == ["data/runs.jsonl"]
    assert _git(root, "status", "--short", "--ignored").split() == ["!!", ".graph-tooling/"] or \
        ".graph-tooling" in _git(root, "status", "--short", "--ignored")
    assert not list(paths.data_steps_dir.rglob("__pycache__"))
    assert store.status(root).objects == REGISTERED + 3 and store.verify_all(root).ok


def test_the_statistics_of_each_column(root: Path) -> None:
    _three(root)
    outcome, _ = recipes.run("wet", root=root)
    columns = {c.name: c for c in outcome.runs[-1].columns}
    assert columns["station"].model_dump() == {"name": "station", "type": "string", "missing": 0, "distinct": 2,
                                               "minimum": "a", "maximum": "b", "mean": None, "std": None}
    rain = columns["rain"]  # 2.0, 0.0, 5.5, 1.0
    assert (rain.type, rain.missing, rain.distinct, rain.minimum, rain.maximum) == ("float64", 0, 4, 0.0, 5.5)
    assert rain.mean == pytest.approx(8.5 / 4)
    mean = 8.5 / 4
    assert rain.std == pytest.approx((sum((x - mean) ** 2 for x in (2.0, 0.0, 5.5, 1.0)) / 3) ** 0.5)
    assert columns["day"].type == "int64" and columns["day"].mean == 1.5

    table = pd.DataFrame({"when": pd.to_datetime(["2020-03-01", None, "2019-12-31"]), "wet": [True, False, True],
                          "gap": [float("nan")] * 3, "big": [1.0, float("inf"), 2.0]})
    summary = {c.name: c for c in recipes.summarise(table)}
    assert (summary["when"].minimum, summary["when"].maximum) == ("2019-12-31T00:00:00", "2020-03-01T00:00:00")
    assert summary["when"].missing == 1 and summary["wet"].mean == pytest.approx(2 / 3)
    assert (summary["gap"].missing, summary["gap"].distinct, summary["gap"].mean) == (3, 0, None)
    assert summary["big"].maximum is None and summary["big"].minimum == 1.0  # what JSON can't hold isn't written


def test_one_function_under_two_names(root: Path) -> None:
    recipes.create_recipe("twice", datasets={"rain": "rain"}, outputs=["doubled", "tenfold"], root=root, steps=[
        _fill(),
        {"name": "doubled", "run": "steps/rain.py:scale", "inputs": {"table": "filled"},
         "params": {"column": "rain"}},
        {"name": "tenfold", "run": "steps/rain.py:scale", "inputs": {"table": "filled", "factor": "filled"},
         "params": {"column": "rain"}},
    ])
    # tenfold wires a table where scale() wants a number: its own run fails, and doubled's record stands.
    outcome, _ = recipes.run("twice", output="doubled", root=root)
    assert [r.step for r in outcome.runs] == ["filled", "doubled"] and outcome.succeeded

    recipes.create_recipe("two", datasets={"rain": "rain"}, outputs=["once", "again"], root=root, steps=[
        _fill(),
        {"name": "once", "run": "steps/rain.py:fill", "inputs": {"table": "filled"}, "params": {"value": 9.0}},
        {"name": "again", "run": "steps/rain.py:scale", "inputs": {"table": "once"}, "params": {"column": "rain"}},
        {"name": "half", "run": "steps/rain.py:scale", "inputs": {"table": "once"}, "params": {"column": "day"}},
    ])
    outcome, _ = recipes.run("two", root=root)
    assert [r.step for r in outcome.runs] == ["filled", "once", "again"]  # half isn't needed by an output
    steps = {s.name: s for s in recipes.get_recipe("two", root).steps}
    assert steps["filled"].id != steps["once"].id and steps["again"].function == steps["half"].function
    filled, once, again = outcome.runs
    assert filled.step_id == steps["filled"].id and once.step_id == steps["once"].id
    assert once.output == filled.output  # nothing was missing any more
    assert again.output == once.output  # scaled by the default, 1.0
    assert set(outcome.outputs) == {"once", "again"}


def test_a_step_that_changes_its_input_changes_nobody_elses(root: Path) -> None:
    """fill() writes into the table it is handed. The dataset and the other reader see the table as it was."""
    recipes.create_recipe("apart", datasets={"rain": "rain"}, outputs=["nines", "raw_totals"], root=root, steps=[
        {"name": "nines", "run": "steps/rain.py:fill", "inputs": {"table": "rain"}, "params": {"value": 9.0}},
        {"name": "raw_totals", "run": "steps/rain.py:totals", "inputs": {"table": "rain"}},
    ])
    outcome, _ = recipes.run("apart", root=root)
    nines, raw_totals = outcome.runs
    assert nines.inputs == raw_totals.inputs
    assert _stored(root, raw_totals)["total"].tolist() == [2.0, 6.5]  # not 11.0


def test_a_failed_step_is_recorded_and_stops_the_run(root: Path) -> None:
    recipes.create_recipe("fails", datasets={"rain": "rain"}, outputs=["after"], root=root, steps=[
        _fill(),
        {"name": "snow", "run": "steps/rain.py:broken", "inputs": {"table": "filled"}},
        {"name": "after", "run": "steps/rain.py:totals", "inputs": {"table": "snow"}},
    ])
    outcome, sha = recipes.run("fails", root=root)
    assert not outcome.succeeded and [(r.step, r.succeeded) for r in outcome.runs] == [("filled", True), ("snow", False)]
    failed = outcome.runs[-1]
    assert failed.error == "KeyError: \"no column 'snow'\""
    assert (failed.output, failed.stored_as, failed.output_type, failed.rows, failed.columns) == (None, None, None, None, [])
    assert failed.inputs == {"table": outcome.runs[0].output} and failed.duration_seconds >= 0
    assert outcome.outputs == {}
    # Both records are kept, and committed.
    assert list(iter_jsonl(StepRun, ProjectPaths(root).data_runs_jsonl)) == outcome.runs
    assert sha and "stopped at snow" in _git(root, "log", "-1", "--format=%s")
    assert store.status(root).objects == REGISTERED + 1  # the dataset, and one output


def test_a_step_that_returns_no_table_fails(root: Path) -> None:
    recipes.create_recipe("sum", datasets={"rain": "rain"}, outputs=["total"], root=root, steps=[
        {"name": "total", "run": "steps/rain.py:not_a_table", "inputs": {"table": "rain"}}])
    outcome, _ = recipes.run("sum", root=root)
    assert not outcome.succeeded
    assert outcome.runs[0].error == "TableTypeError: it returned a float64, not a table (a pandas DataFrame)"


def test_a_table_that_does_not_survive_the_store_fails_its_step(root: Path) -> None:
    """Parquet doesn't keep a category of numbers with a missing value: the step fails, naming the column."""
    code = ("import pandas as pd\n\n\ndef grade(table):\n"
            "    table['grade'] = pd.Categorical([1, None, 3, 1])\n    return table\n")
    (ProjectPaths(root).data_steps_dir / "grades.py").write_text(code, encoding="utf-8")
    recipes.create_recipe("graded", datasets={"rain": "rain"}, outputs=["graded"], root=root, steps=[
        {"name": "graded", "run": "steps/grades.py:grade", "inputs": {"table": "rain"}}])
    outcome, _ = recipes.run("graded", root=root)
    assert not outcome.succeeded and outcome.runs[0].output is None
    assert outcome.runs[0].error is not None
    assert "doesn't read back from the store as it was written: grade (category[int64] comes back as float64)" \
        in outcome.runs[0].error
    (ProjectPaths(root).data_steps_dir / "grades.py").write_text(
        code.replace("[1, None, 3, 1]", "[True, None, False, True]"), encoding="utf-8")
    outcome, _ = recipes.run("graded", root=root)
    assert "grade (category[bool] comes back as Python objects (object))" in (outcome.runs[0].error or "")


def test_a_step_file_named_like_a_module_python_already_has_is_refused(root: Path, monkeypatch) -> None:
    """``data/steps/`` is importable while a recipe runs. A helper there named like a module that is
    installed, or already loaded, can't be told from it: nothing runs until the file is renamed."""
    import types

    steps = ProjectPaths(root).data_steps_dir
    (steps / "amounts.py").write_text("FACTOR = 2.0\n", encoding="utf-8")
    (steps / "uses.py").write_text(
        "from amounts import FACTOR\n\n\ndef grow(table):\n    table['rain'] = table['rain'] * FACTOR\n    return table\n",
        encoding="utf-8")
    recipes.create_recipe("grown", datasets={"rain": "rain"}, outputs=["grown"], root=root, steps=[
        {"name": "grown", "run": "steps/uses.py:grow", "inputs": {"table": "rain"}}])
    assert recipes.check("grown", root)[1] == []

    other = types.ModuleType("amounts")
    other.FACTOR = 1000.0  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "amounts", other)  # loaded from somewhere else, before the run
    _, problems = recipes.check("grown", root)
    assert [(p.step, p.kind) for p in problems] == [(None, "step_file")]
    assert "data/steps/ has a file or folder named amounts, the name of a module Python already has here" \
        in problems[0].message
    with pytest.raises(recipes.RecipeError, match="a file or folder named amounts"):
        recipes.run("grown", root=root)
    assert not ProjectPaths(root).data_runs_jsonl.exists() and sys.modules["amounts"] is other

    monkeypatch.delitem(sys.modules, "amounts")
    (steps / "json.py").write_text("WRONG = True\n", encoding="utf-8")  # an installed module's name
    _, problems = recipes.check("grown", root)
    assert [p.kind for p in problems] == ["step_file"] and "a file or folder named json" in problems[0].message
    (steps / "json.py").unlink()
    outcome, _ = recipes.run("grown", root=root)
    assert outcome.succeeded and _stored(root, outcome.runs[0])["rain"].tolist()[0] == 4.0


@pytest.mark.parametrize("with_init", [False, True])
def test_a_helper_folder_named_like_a_package_python_already_has_is_refused(
    root: Path, monkeypatch, tmp_path: Path, with_init: bool,
) -> None:
    """The same for a folder of helpers, with or without an ``__init__.py`` (a folder needs none to be
    imported): ``from helpers.amounts import FACTOR`` would get a ``helpers`` that is loaded already, or
    installed, and not the one beside the step."""
    import types

    steps = ProjectPaths(root).data_steps_dir
    (steps / "helpers").mkdir()
    (steps / "helpers" / "amounts.py").write_text("FACTOR = 2.0\n", encoding="utf-8")
    if with_init:
        (steps / "helpers" / "__init__.py").write_text("", encoding="utf-8")
    marker = root.parent / "ran.txt"
    (steps / "uses.py").write_text(
        "from helpers.amounts import FACTOR\n\n\ndef grow(table):\n"
        f"    open({str(marker)!r}, 'w', encoding='utf-8').write('ran')\n"
        "    table['rain'] = table['rain'] * FACTOR\n    return table\n", encoding="utf-8")
    recipes.create_recipe("grown", datasets={"rain": "rain"}, outputs=["grown"], root=root, steps=[
        {"name": "grown", "run": "steps/uses.py:grow", "inputs": {"table": "rain"}}])
    assert recipes.check("grown", root)[1] == []

    def refused() -> None:
        _, problems = recipes.check("grown", root)
        assert [(p.step, p.kind) for p in problems] == [(None, "step_file")]
        assert "a file or folder named helpers" in problems[0].message
        with pytest.raises(recipes.RecipeError, match="a file or folder named helpers"):
            recipes.run("grown", root=root)
        assert not marker.exists() and not ProjectPaths(root).data_runs_jsonl.exists()

    # Loaded already, from somewhere else: the package, and then only a module inside it.
    other = types.ModuleType("helpers")
    other.__path__ = [str(tmp_path / "elsewhere")]  # type: ignore[attr-defined]
    inner = types.ModuleType("helpers.amounts")
    inner.FACTOR = 1000.0  # type: ignore[attr-defined]
    with monkeypatch.context() as loaded:
        loaded.setitem(sys.modules, "helpers", other)
        loaded.setitem(sys.modules, "helpers.amounts", inner)
        refused()
        assert sys.modules["helpers"] is other and sys.modules["helpers.amounts"] is inner
    with monkeypatch.context() as loaded:
        loaded.setitem(sys.modules, "helpers.amounts", inner)
        refused()

    # Installed, and not loaded: a regular package, and a folder with no __init__.py, on Python's path.
    for kind in ("regular", "namespace"):
        site = tmp_path / kind
        (site / "helpers").mkdir(parents=True)
        (site / "helpers" / "amounts.py").write_text("FACTOR = 1000.0\n", encoding="utf-8")
        if kind == "regular":
            (site / "helpers" / "__init__.py").write_text("", encoding="utf-8")
        with monkeypatch.context() as installed:
            installed.syspath_prepend(str(site))
            refused()
        for name in [m for m in sys.modules if m == "helpers" or m.startswith("helpers.")]:
            del sys.modules[name]

    # With nothing else called helpers, the folder beside the step is the one imported, and forgotten after.
    outcome, _ = recipes.run("grown", root=root)
    assert outcome.succeeded and _stored(root, outcome.runs[0])["rain"].tolist()[0] == 4.0
    assert marker.exists() and not [m for m in sys.modules if m == "helpers" or m.startswith("helpers.")]
    second, _ = recipes.run("grown", root=root)
    assert second.runs[0].output == outcome.runs[0].output


def test_the_same_recipe_run_twice_gives_the_same_fingerprints(root: Path) -> None:
    _three(root)
    first, _ = recipes.run("wet", root=root)
    second, _ = recipes.run("wet", root=root, fresh=True)  # run again, not reused
    assert second.reused == []
    assert [r.fingerprint for r in second.runs] == [r.fingerprint for r in first.runs]
    assert [r.output for r in second.runs] == [r.output for r in first.runs]
    assert [r.inputs for r in second.runs] == [r.inputs for r in first.runs]
    assert [r.columns for r in second.runs] == [r.columns for r in first.runs]
    assert {r.id for r in first.runs}.isdisjoint(r.id for r in second.runs)
    assert len(recipes.list_runs(recipe="wet", root=root)) == 6  # appended, never replaced
    assert store.status(root).objects == REGISTERED + 3  # the dataset, and the same tables are the same objects


def test_only_what_an_output_needs_is_run(root: Path) -> None:
    recipes.create_recipe("some", datasets={"rain": "rain"}, outputs=["filled", "totals"], root=root, steps=[
        _fill(), {"name": "totals", "run": "steps/rain.py:totals", "inputs": {"table": "filled"}}])
    outcome, _ = recipes.run("some", output="filled", root=root)
    assert [r.step for r in outcome.runs] == ["filled"] and set(outcome.outputs) == {"filled"}
    with pytest.raises(ValueError, match="'shared' isn't an output of recipe 'some' .outputs: filled, totals."):
        recipes.run("some", output="shared", root=root)


def test_a_step_file_can_import_a_file_beside_it_and_is_read_afresh_each_run(root: Path) -> None:
    steps = ProjectPaths(root).data_steps_dir
    (steps / "amounts.py").write_text("FACTOR = 2.0\n", encoding="utf-8")
    (steps / "uses.py").write_text(
        "from amounts import FACTOR\n\n\ndef grow(table):\n    table['rain'] = table['rain'] * FACTOR\n    return table\n",
        encoding="utf-8")
    recipes.create_recipe("grown", datasets={"rain": "rain"}, outputs=["grown"], root=root, steps=[
        {"name": "grown", "run": "steps/uses.py:grow", "inputs": {"table": "rain"}}])
    path_before, modules_before = list(sys.path), set(sys.modules)
    first, _ = recipes.run("grown", root=root)
    assert _stored(root, first.runs[0])["rain"].tolist()[0] == 4.0
    assert sys.path == path_before and "amounts" not in sys.modules
    assert not [m for m in set(sys.modules) - modules_before if m.startswith("latris_step_")]
    (steps / "amounts.py").write_text("FACTOR = 10.0\n", encoding="utf-8")
    second, _ = recipes.run("grown", root=root)
    assert _stored(root, second.runs[0])["rain"].tolist()[0] == 20.0
    assert second.runs[0].output != first.runs[0].output


def test_a_changed_setting_changes_the_output(root: Path) -> None:
    for name, value in (("zero", 0.0), ("one", 1.0)):
        recipes.create_recipe(name, datasets={"rain": "rain"}, outputs=["filled"], root=root,
                              steps=[_fill(params={"value": value})])
    zero, _ = recipes.run("zero", root=root)
    one, _ = recipes.run("one", root=root)
    assert zero.runs[0].inputs == one.runs[0].inputs and zero.runs[0].output != one.runs[0].output
    assert one.runs[0].params == {"value": 1.0}


def test_changed_bytes_in_the_store_are_never_used(root: Path) -> None:
    import os
    import stat

    _three(root)
    first, _ = recipes.run("wet", root=root)
    obj = store.path(root, first.runs[0].stored_as)  # type: ignore[arg-type]
    os.chmod(obj, stat.S_IRUSR | stat.S_IWUSR)
    obj.write_bytes(b"not the table")
    # The step runs again and puts the same bytes; the store keeps what is there, and reading it back
    # finds it changed: the step fails, saying which object, and nothing downstream is handed it.
    second, _ = recipes.run("wet", root=root)
    assert [r.succeeded for r in second.runs] == [False]
    assert "failed verification" in (second.runs[0].error or "") and first.runs[0].stored_as in second.runs[0].error  # type: ignore[operator]


def test_a_recipe_with_an_id_of_another_kind_is_not_read(root: Path) -> None:
    file = ProjectPaths(root).data_recipe("odd")
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(f"id: {new_id('node')}\nname: odd\n", encoding="utf-8")
    with pytest.raises(ValueError, match="expected ID kind 'recipe'"):
        recipes.list_recipes(root)
