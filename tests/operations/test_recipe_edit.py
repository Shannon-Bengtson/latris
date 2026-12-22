"""Building a recipe by command (#360): templates, a new recipe, its datasets, steps and outputs, each change
held to the recipe check, who made it, and where a step's code came from."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import recipe_edit, recipes
from latris.operations.errors import NotFoundError
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.step_templates import sort_rows as sort_rows_module


@pytest.fixture
def root(tmp_path: Path, git_identity) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = tmp_path / "proj"
    init_project(root, statement="Who works longest?")
    csv = tmp_path / "roster.csv"
    csv.write_text("id,team,hours\n1,red,40\n2,red,55\n3,blue,60\n", encoding="utf-8")
    datasets.upload_dataset(csv, name="roster", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "mine.py").write_text("def keep(table, *, above=0):\n    return table[table['hours'] > above]\n",
                                   encoding="utf-8")
    recipe_edit.new_recipe("weekly", root=root)
    recipe_edit.add_dataset("weekly", "roster", root=root)
    return root


def _last_commit(root: Path) -> str:
    return git.run_git(["log", "-1", "--format=%s%n%b"], cwd=root).stdout


# ── Templates ──


def test_templates_are_listed_with_their_version_and_signature() -> None:
    names = [t.name for t in recipe_edit.list_templates()]
    assert "lag" in names and "sort_rows" in names and names == sorted(names)
    t = recipe_edit.get_template("sort_rows")
    assert (t.name, t.version, t.function) == ("sort_rows", sort_rows_module.VERSION, "sort_rows")
    assert t.inputs == ["table"] and "by" in [s.name for s in t.settings]
    assert t.doc and t.summary.endswith(".")
    with pytest.raises(NotFoundError, match="templates: .*lag"):
        recipe_edit.get_template("no-such")


# ── Settings from the command line ──


def test_settings_are_read_as_yaml_reads_a_value() -> None:
    assert recipe_edit.parse_settings(["periods=3", "by=[station, day]", "gaps=refuse", "flag=true", "x='3'",
                                       "rate=0.5", "empty=", "null=null"]) == {
        "periods": 3, "by": ["station", "day"], "gaps": "refuse", "flag": True, "x": "3", "rate": 0.5, "empty": None,
        "null": None}
    assert recipe_edit.parse_settings(['edits=[{key: 2, column: hours, value: 50, rationale: "typo"}]']) == {
        "edits": [{"key": 2, "column": "hours", "value": 50, "rationale": "typo"}]}
    with pytest.raises(ValueError, match="isn't NAME=VALUE"):
        recipe_edit.parse_settings(["periods"])
    with pytest.raises(ValueError, match="given twice"):
        recipe_edit.parse_pairs(["a=1", "a=2"], "input")


# ── Building ──


def test_a_new_recipe_and_a_dataset(root: Path) -> None:
    recipe = recipes.get_recipe("weekly", root)
    assert recipe.steps == [] and recipe.outputs == [] and list(recipe.datasets) == ["roster"]
    with pytest.raises(ValueError, match="already exists"):
        recipe_edit.new_recipe("Weekly", root=root)
    with pytest.raises(ValueError, match="already reads 'roster'"):
        recipe_edit.add_dataset("weekly", "roster", as_="people", root=root)
    with pytest.raises(ValueError, match="not found"):
        recipe_edit.add_dataset("weekly", "nothing", root=root)


def test_a_step_from_a_template_copies_its_file_once(root: Path) -> None:
    paths = ProjectPaths(root)
    step, sha = recipe_edit.add_step("weekly", "sorted", template="sort_rows", inputs={"table": "roster"},
                                     params={"by": ["hours"]}, root=root)
    copy = paths.data_steps_dir / "sort_rows.py"
    assert step.run == "steps/sort_rows.py:sort_rows" and step.params == {"by": ["hours"]}
    assert copy.read_text(encoding="utf-8") == Path(sort_rows_module.__file__).read_text(encoding="utf-8")
    assert sha and "sort_rows.py" in git.run_git(["show", "--name-only", "--format=", sha], cwd=root).stdout
    copy.write_text(copy.read_text(encoding="utf-8") + "\n# the project's own line\n", encoding="utf-8")
    recipe_edit.add_step("weekly", "sorted_again", template="sort_rows", inputs={"table": "sorted"}, root=root)
    assert copy.read_text(encoding="utf-8").endswith("# the project's own line\n")  # not copied over
    assert [s.name for s in recipes.get_recipe("weekly", root).steps] == ["sorted", "sorted_again"]


def test_a_step_from_the_projects_own_code(root: Path) -> None:
    step, _ = recipe_edit.add_step("weekly", "long", run="mine.py:keep", inputs={"table": "roster"},
                                   params={"above": 50}, root=root)
    assert step.run == "steps/mine.py:keep"
    recipe_edit.set_output("weekly", "long", root=root)
    recipe, problems = recipes.check("weekly", root)
    assert problems == [] and recipe.outputs == ["long"]
    assert recipes.run("weekly", root=root)[0].succeeded


@pytest.mark.parametrize(("kwargs", "kind"), [
    ({"run": "steps/mine.py:keep", "inputs": {"tabel": "roster"}}, "unknown_parameter"),
    ({"run": "steps/mine.py:keep", "inputs": {"table": "nobody"}}, "unknown_name"),
    ({"run": "steps/mine.py:keep", "inputs": {"table": "roster"}, "params": {"abve": 1}}, "unknown_parameter"),
    ({"run": "steps/missing.py:keep", "inputs": {"table": "roster"}}, "step_file"),
    ({"template": "lag", "inputs": {"tabel": "roster"}}, "missing_parameter"),
])
def test_a_change_that_adds_a_problem_is_refused_and_nothing_is_kept(root: Path, kwargs, kind) -> None:
    paths = ProjectPaths(root)
    before = paths.data_recipe("weekly").read_text(encoding="utf-8")
    head = git.run_git(["rev-parse", "HEAD"], cwd=root).stdout
    with pytest.raises(recipes.RecipeError) as refused:
        recipe_edit.add_step("weekly", "bad", root=root, **kwargs)
    assert kind in {p.kind for p in refused.value.problems}
    assert paths.data_recipe("weekly").read_text(encoding="utf-8") == before
    assert git.run_git(["rev-parse", "HEAD"], cwd=root).stdout == head
    assert not (paths.data_steps_dir / "lag.py").exists()  # a refused template step leaves no copy


def test_a_step_needs_its_code_once(root: Path) -> None:
    with pytest.raises(ValueError, match="--template NAME .* or --run"):
        recipe_edit.add_step("weekly", "x", inputs={"table": "roster"}, root=root)
    with pytest.raises(ValueError, match="and not both"):
        recipe_edit.add_step("weekly", "x", template="lag", run="steps/mine.py:keep", root=root)


def test_set_rename_output_and_remove(root: Path) -> None:
    recipe_edit.add_step("weekly", "long", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    recipe_edit.add_step("weekly", "longer", run="steps/mine.py:keep", inputs={"table": "long"},
                         params={"above": 50}, root=root)
    recipe_edit.set_output("weekly", "longer", root=root)

    step, _ = recipe_edit.set_step("weekly", "longer", params={"above": 55}, key=["id"], root=root)
    assert step.params == {"above": 55} and step.key == ["id"]
    step, _ = recipe_edit.set_step("weekly", "longer", unset=["above"], root=root)
    assert step.params == {}
    with pytest.raises(ValueError, match="no setting 'above'"):
        recipe_edit.set_step("weekly", "longer", unset=["above"], root=root)
    with pytest.raises(recipes.RecipeError):
        recipe_edit.set_step("weekly", "longer", params={"abve": 1}, root=root)

    recipe_edit.rename_step("weekly", "long", "over40", root=root)
    recipe = recipes.get_recipe("weekly", root)
    assert [s.name for s in recipe.steps] == ["over40", "longer"]
    assert recipe.steps[1].inputs == {"table": "over40"}
    with pytest.raises(ValueError, match="already has dataset 'roster'"):
        recipe_edit.rename_step("weekly", "over40", "roster", root=root)

    with pytest.raises(ValueError, match="is read by 'longer'"):
        recipe_edit.remove_step("weekly", "over40", root=root)
    recipe_edit.remove_step("weekly", "longer", root=root)
    recipe = recipes.get_recipe("weekly", root)
    assert [s.name for s in recipe.steps] == ["over40"] and recipe.outputs == []
    recipe_edit.set_output("weekly", "over40", root=root)
    with pytest.raises(ValueError, match="already an output"):
        recipe_edit.set_output("weekly", "over40", root=root)
    assert recipe_edit.set_output("weekly", "over40", remove=True, root=root)[0].outputs == []
    assert "Recipe weekly: no longer keep over40" in _last_commit(root)


def test_a_step_and_a_dataset_never_share_a_name(root: Path) -> None:
    """An input that names a step or a dataset must mean one thing, whichever came first, in any case."""
    with pytest.raises(ValueError, match="already has dataset 'roster'"):
        recipe_edit.add_step("weekly", "Roster", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    recipe_edit.add_step("weekly", "long", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    with pytest.raises(ValueError, match="already has step 'long'"):
        recipe_edit.add_dataset("weekly", "roster", as_="LONG", root=root)
    with pytest.raises(ValueError, match="already has step 'long'"):
        recipe_edit.add_step("weekly", "long", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    assert recipe_edit.rename_step("weekly", "long", "Long", root=root)[0].name == "Long"  # its own name is free


def test_a_change_is_refused_while_anything_is_wrong_with_the_recipe(root: Path) -> None:
    """Every change is held to the whole check (bar "no outputs yet"), not only to what it adds."""
    from latris.repo.yaml_io import dump_model

    recipe_edit.add_step("weekly", "long", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    paths = ProjectPaths(root)
    broken = recipes.get_recipe("weekly", root)
    broken.steps[0].params["abve"] = 1  # written by hand
    dump_model(broken, paths.data_recipe("weekly"))
    with pytest.raises(recipes.RecipeError, match="abve"):
        recipe_edit.set_output("weekly", "long", root=root)
    recipe_edit.set_step("weekly", "long", unset=["abve"], root=root)  # the change that mends it goes through
    recipe_edit.set_output("weekly", "long", root=root)


def test_who_made_it(root: Path) -> None:
    by_person, _ = recipe_edit.add_step("weekly", "long", run="steps/mine.py:keep", inputs={"table": "roster"},
                                        root=root)
    assert by_person.origin == "human-direct" and "Provenance: human-authored" in _last_commit(root)
    by_ai, _ = recipe_edit.add_step("weekly", "longer", run="steps/mine.py:keep", inputs={"table": "long"},
                                    ai=True, root=root)
    assert by_ai.origin == "ai-proposed" and by_ai.checked is None
    assert "Provenance: ai-proposed" in _last_commit(root)
    changed, _ = recipe_edit.set_step("weekly", "long", params={"above": 1}, ai=True, root=root)
    assert changed.origin == "ai-proposed" and changed.checked is None


def test_an_agents_rename_leaves_each_step_it_changed_unchecked(root: Path) -> None:
    from latris.repo.yaml_io import dump_model
    from latris.schema.common import Check

    recipe_edit.add_step("weekly", "long", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    recipe_edit.add_step("weekly", "longer", run="steps/mine.py:keep", inputs={"table": "long"}, root=root)
    recipe_edit.add_step("weekly", "apart", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    paths = ProjectPaths(root)
    recipe = recipes.get_recipe("weekly", root)
    for step in recipe.steps:  # a person checked every step
        step.checked = Check.model_validate({"author": {"name": "Ana"}})
    dump_model(recipe, paths.data_recipe("weekly"))

    recipe_edit.rename_step("weekly", "long", "over_zero", ai=True, root=root)
    after = {s.name: s for s in recipes.get_recipe("weekly", root).steps}
    for name in ("over_zero", "longer"):  # the renamed step, and the one whose input now names it
        assert (after[name].origin, after[name].checked) == ("ai-proposed", None)
    assert after["apart"].origin == "human-direct" and after["apart"].checked is not None
    assert "Provenance: ai-proposed" in _last_commit(root)

    recipe_edit.set_step("weekly", "apart", params={"above": 1}, root=root)  # a person's change
    apart = recipes.get_recipe("weekly", root).steps[2]
    assert apart.origin == "human-direct" and apart.checked is None  # their own change still needs a check


# ── Where a step's code came from ──


def test_code_origin(root: Path) -> None:
    paths = ProjectPaths(root)
    recipe_edit.add_step("weekly", "lagged", template="lag", inputs={"table": "roster"},
                         params={"column": "hours", "order": "id"}, root=root)
    recipe_edit.add_step("weekly", "long", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    code = recipe_edit.show_step("weekly", "lagged", root=root)[2]
    shipped = recipe_edit.get_template("lag").version
    assert (code.template, code.status, code.version) == ("lag", "unmodified", shipped)
    assert code.sentence == f"from template `lag`, version {shipped}, unmodified" and code.edit == ""
    assert recipe_edit.show_step("weekly", "long", root=root)[2].status == "own"

    lag = paths.data_steps_dir / "lag.py"
    lag.write_text(lag.read_text(encoding="utf-8").replace("steps earlier", "steps before", 1), encoding="utf-8")
    code = recipe_edit.show_step("weekly", "lagged", root=root)[2]
    assert code.status == "edited" and code.sentence.startswith(f"edited from template `lag`, version {shipped}")
    assert "-" in code.edit and "+" in code.edit and "steps before" in code.edit

    assert f"VERSION = {shipped}\n" in lag.read_text(encoding="utf-8")
    lag.write_text(lag.read_text(encoding="utf-8").replace(f"VERSION = {shipped}\n", f"VERSION = {shipped - 1}\n"),
                   encoding="utf-8")
    code = recipe_edit.show_step("weekly", "lagged", root=root)[2]
    assert (code.status, code.version) == ("other-version", shipped - 1)
    lag.unlink()
    assert recipe_edit.show_step("weekly", "lagged", root=root)[2].status == "missing"


def test_a_windows_checkout_of_a_template_is_unmodified(root: Path) -> None:
    paths = ProjectPaths(root)
    recipe_edit.add_step("weekly", "lagged", template="lag", inputs={"table": "roster"},
                         params={"column": "hours", "order": "id"}, root=root)
    lag = paths.data_steps_dir / "lag.py"
    lag.write_bytes(lag.read_bytes().replace(b"\n", b"\r\n"))
    assert recipe_edit.show_step("weekly", "lagged", root=root)[2].status == "unmodified"
