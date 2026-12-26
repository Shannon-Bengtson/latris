"""Bindings: one statement of which data measures a factor (``operations/bindings.py``;
docs/engineering/DATA.md → "Binding outputs to factors", "Trust"; #368).

What is here: making, changing and removing one and what is refused; a binding as a target, and its
acceptance (a sign-off) lapsing when the binding, the step that makes the output or anything upstream of it
changes; the four readers (effect estimation, SD calibration, BN learning, the tests against data) reading it
when no column is named and saying so; and what ``check integrity`` reports.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from latris.cli.app import app as cli
from latris.operations import bindings, evidence, maturity, provenance, recipe_edit, recipes, targets
from latris.operations import provenance_view as pv
from latris.operations._resolve import ResolveError
from latris.operations.checks import integrity
from latris.operations.commit import auto_commit
from latris.operations.datasets import add_dataset, remove_dataset
from latris.operations.edges import add_edge
from latris.operations.errors import NotFoundError
from latris.operations.nodes import add_node, remove_node
from latris.operations.references import add_reference
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema.bindings import BindingRegister
from latris.schema.provenance import Evidence
from latris.schema.recipes import Recipe

CODE = '''
def cleaned(table, *, least=0.0):
    """Keep the rows with at least this much exercise."""
    return table[table["exercise_hours"] >= least]


def scored(table):
    table = table.copy()
    table["score"] = table["heart"]
    return table
'''
TRUE_EFFECT = 2.0


def _survey(n: int = 800, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    age = rng.uniform(20, 80, n)
    exercise = 10 - 0.1 * age + rng.normal(0, 1, n)
    heart = 50 + TRUE_EFFECT * exercise - 0.5 * age + rng.normal(0, 2, n)
    return pd.DataFrame({"Age": age, "exercise_hours": exercise, "heart": heart})


def _build(base: Path) -> Path:
    """Age → Exercise → Heart health, Age → Heart health; a survey whose columns aren't named like the last
    two; and a recipe of two steps over it (``cleaned`` then ``scored``, the output), run once."""
    from latris.operations.init import init_project

    root = base / "heart"
    init_project(root, statement="How much does exercise improve heart health?")
    for label in ("Age", "Exercise", "Heart health"):
        add_node(label, kind="variable", root=root)
    for a, b in (("Age", "Exercise"), ("Age", "Heart health"), ("Exercise", "Heart health")):
        add_edge(a, b, kind="causal", root=root)
    csv = base / "survey.csv"
    _survey().to_csv(csv, index=False)
    add_dataset(csv, name="survey", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "prep.py").write_text(CODE, encoding="utf-8")
    auto_commit(root, subject="Steps", paths=[steps / "prep.py"])
    recipes.create_recipe("prep", datasets={"survey": "survey"}, outputs=["scored"], root=root, steps=[
        {"name": "cleaned", "run": "steps/prep.py:cleaned", "inputs": {"table": "survey"}, "params": {"least": 0.0}},
        {"name": "scored", "run": "steps/prep.py:scored", "inputs": {"table": "cleaned"}},
    ])
    assert recipes.run("prep", root=root)[0].succeeded
    return root


@pytest.fixture
def project(built_once, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = built_once(_build)
    monkeypatch.chdir(root)
    return root


def _bind(root: Path, factor: str = "Heart health", data: str = "prep/scored", column: str = "score", **kw):
    return bindings.bind(factor, data, column, root=root, **kw)[0]


def _rewrite(root: Path, old: str, new: str) -> None:
    path = ProjectPaths(root).data_steps_dir / "prep.py"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")


def _edit_recipe(root: Path, step: str, **changes: object) -> None:
    """Change a step in its recipe's file by hand, as an editor would: no operation runs."""
    file = ProjectPaths(root).data_recipe("prep")
    recipe = load_model(Recipe, file)
    steps = [s.model_copy(update=changes) if s.name == step else s for s in recipe.steps]
    dump_model(recipe.model_copy(update={"steps": steps}), file)


def _change(root: Path, binding_id: str, **fields: object) -> None:
    """Change a binding in its file by hand, as an editor would: no operation runs."""
    file = ProjectPaths(root).data_bindings_yaml
    register = load_model(BindingRegister, file)
    changed = [b.model_copy(update=fields) if b.id == binding_id else b for b in register.bindings]
    dump_model(BindingRegister(bindings=changed), file)


# ── Making, changing, removing ─────────────────────────────────────────────────────────────────────────


def test_a_binding_stores_what_it_reads_by_reference_and_is_committed(project: Path) -> None:
    made, sha = bindings.bind("Heart health", "prep/scored", "score", units="points", root=project)
    recipe = recipes.get_recipe("prep", project)
    step = next(s for s in recipe.steps if s.name == "scored")

    assert made.id.startswith("binding_") and sha
    assert (made.dataset_id, made.column, made.units) == (f"{recipe.id}/{step.id}", "score", "points")
    assert made.origin == "human-direct" and made.checked is None and made.attribute is None
    stored = load_model(BindingRegister, ProjectPaths(project).data_bindings_yaml).bindings
    assert stored == [made]
    (shown,) = bindings.list_bindings(root=project)
    assert shown["statement"] == "Heart health: column score of prep/scored (points)"
    assert (shown["factor"], shown["dataset"], shown["rung"], shown["accepted"], shown["column_present"]) == (
        "Heart health", "prep/scored", "proposed", False, True)


def test_a_dataset_can_be_bound_as_well_as_an_output(project: Path) -> None:
    made = _bind(project, "Exercise", "survey", "exercise_hours")
    assert made.dataset_id.startswith("dataset_")
    assert bindings.get_binding(made.id, root=project)["dataset"] == "survey"


def test_what_a_binding_cannot_say_is_refused_and_nothing_is_written(project: Path) -> None:
    with pytest.raises(ResolveError, match="a binding is of a factor of the model"):
        _bind(project, "Nobody")
    with pytest.raises(ValueError, match="no dataset or recipe output named 'prep/nothing'"):
        _bind(project, data="prep/nothing")
    with pytest.raises(ValueError, match="isn't an output of recipe 'prep'"):
        _bind(project, data="prep/cleaned", column="heart")
    with pytest.raises(ValueError, match=r"prep/scored has no column 'scores' \(its columns: Age, exercise_hours, "
                                         "heart, score"):
        _bind(project, column="scores")
    with pytest.raises(ValueError, match="names the column|no column ''"):
        _bind(project, column=" ")
    with pytest.raises(ValueError, match="not its description"):
        _bind(project, attribute="description")
    assert bindings.list_bindings(root=project) == []
    assert not ProjectPaths(project).data_bindings_yaml.exists()


def test_an_output_never_run_has_no_columns_to_bind(project: Path) -> None:
    recipes.create_recipe("later", datasets={"survey": "survey"}, outputs=["again"], root=project, steps=[
        {"name": "again", "run": "steps/prep.py:scored", "inputs": {"table": "survey"}}])
    with pytest.raises(ValueError, match="has no successful run yet.*latris data run later"):
        _bind(project, data="later/again")


def test_binding_a_bound_factor_changes_its_binding_in_place(project: Path) -> None:
    """latris#474, the founder's answer: one command moves a factor to another column; the binding keeps its
    ID and what was recorded about it, and is no longer checked or accepted."""
    add_reference("lee2019", "Heart health scores", authors=["Lee, A"], year=2019, root=project)
    first = _bind(project, units="points")
    other = _bind(project, "Exercise", "survey", "exercise_hours")
    evidence.add_evidence(first.id, "column", "lee2019", root=project)
    provenance.add_entry("decision", "Use the survey's score.", rationale="The only one measured.",
                         target=first.id, root=project)
    _accept(project, first.id)

    changed, sha = bindings.bind("heart health", "prep/scored", "heart", root=project)

    paths = ProjectPaths(project)
    assert sha and changed.id == first.id  # the same binding
    assert (changed.dataset_id, changed.column, changed.units) == (first.dataset_id, "heart", "")
    assert changed.checked is None  # the check was of the other column
    assert bindings.load(paths) == [changed, other]  # in its place, and nothing else touched
    assert not _standing(project, first.id) and maturity.rung(first.id, root=project) == "proposed"
    (signoff,) = maturity.Ladder(paths).about(first.id)
    assert signoff.closed is None  # kept as a record, no longer standing
    block = pv.block(first.id, root=project)
    assert block.name == "Heart health: column heart of prep/scored"
    assert {"decision", "evidence"} <= set(block.entries)  # what was said about it is still about it
    assert len([e for e in provenance.load_entries(paths, Evidence).entries if e.target_id == first.id]) == 1
    message = git.log_text(project, "%B", limit=1)
    assert "Binding changed: Heart health: column heart of prep/scored" in message
    assert f"id: {first.id}" in message and "was: Heart health: column score of prep/scored (points)" in message

    moved, _ = bindings.bind("Heart health", "survey", "heart", root=project)  # to other data, too
    assert moved.id == first.id and moved.dataset_id.startswith("dataset_")


def test_a_changed_binding_can_be_checked_in_the_same_call_and_units_alone_are_a_change(project: Path) -> None:
    first = _bind(project)
    maturity.mark_checked(first.id, root=project)

    changed, _ = bindings.bind("Heart health", "prep/scored", "score", units="points", checked=True, root=project)

    assert changed.id == first.id and changed.units == "points"
    assert changed.checked is not None and maturity.rung(first.id, root=project) == "checked"


def test_binding_a_factor_to_what_it_is_bound_to_already_changes_nothing_and_says_so(project: Path) -> None:
    first = _bind(project, units="points")
    _accept(project, first.id)
    head, stored = git.head_sha(project), bindings.load(ProjectPaths(project))

    with pytest.raises(ValueError, match=rf"Heart health: column score of prep/scored \(points\) is the binding "
                                         rf"already \({first.id}\): nothing to change"):
        _bind(project, units=" points ")

    assert git.head_sha(project) == head and bindings.load(ProjectPaths(project)) == stored
    assert [b.id for b in stored] == [first.id]
    assert _standing(project, first.id)  # still accepted: nothing was rewritten


def test_a_change_that_cannot_be_made_leaves_the_binding_as_it_was(project: Path) -> None:
    first = _bind(project)
    _accept(project, first.id)
    stored = bindings.load(ProjectPaths(project))

    with pytest.raises(ValueError, match="has no column 'scores'"):
        _bind(project, column="scores")
    with pytest.raises(ValueError, match="no dataset or recipe output named 'prep/nothing'"):
        _bind(project, data="prep/nothing")

    assert bindings.load(ProjectPaths(project)) == stored and _standing(project, first.id)


def test_each_of_a_factors_values_has_its_own_binding_and_changing_one_leaves_the_other(growth: Path) -> None:
    whole = bindings.bind("Population", "counts", "pop", root=growth)[0]
    value = bindings.bind("Population", "counts", "pop", attribute="sd:initial_value", root=growth)[0]
    assert value.id != whole.id  # the factor is bound: its value still gets a binding of its own

    changed = bindings.bind("Population", "named", "Population", attribute="sd:initial_value", root=growth)[0]

    assert changed.id == value.id and (changed.column, changed.attribute) == ("Population", "sd:initial_value")
    assert bindings.load(ProjectPaths(growth)) == [whole, changed]


def test_removing_a_binding_by_its_id_or_its_factor_takes_its_evidence_and_keeps_what_was_argued(
    project: Path,
) -> None:
    add_reference("lee2019", "Heart health scores", authors=["Lee, A"], year=2019, root=project)
    made = _bind(project)
    evidence.add_evidence(made.id, "column", "lee2019", root=project)
    provenance.add_entry("decision", "Use the survey's score.", rationale="The only one measured.",
                         target=made.id, root=project)

    with pytest.raises(NotFoundError, match="no binding's ID starts with"):
        bindings.remove_binding("Age", root=project)
    removed, _ = bindings.remove_binding("heart health", root=project)

    paths = ProjectPaths(project)
    assert removed.id == made.id and bindings.load(paths) == []
    assert [e for e in provenance.load_entries(paths, Evidence).entries if e.target_id == made.id] == []
    assert [d.target_id for d in provenance.list_entries("decision", root=project)] == [made.id]


# ── Units ──────────────────────────────────────────────────────────────────────────────────────────────

SD_SPEC = """
model_type: sd
factors: [{label: Population}, {label: Growth}, {label: Growth rate}]
links:
  - {from: Growth, to: Population, kind: flow}
  - {from: Population, to: Growth}
  - {from: Growth rate, to: Growth}
sd:
  settings: {time_units: year, initial_time: 0, final_time: 10, dt: 0.01, saveper: 1, integration_method: rk4}
  roles:
    - {node: Population, role: stock}
    - {node: Growth, role: flow}
    - {node: Growth rate, role: constant}
  stocks: [{node: Population, value: 40, units: kiloperson}]
  constants: [{node: Growth rate, value: 0.1, units: 1/year}]
  equations: [{node: Growth, expression: growth_rate * population, units: kiloperson/year}]
"""
RATE, START = 0.3, 50.0


def _build_growth(base: Path) -> Path:
    """A population that grows, in thousands of people, and counts of it under a column not named like it."""
    from latris.operations.build import build_from_spec, load_spec
    from latris.operations.init import init_project

    root = base / "growth"
    init_project(root, statement="How fast does it grow?")
    build_from_spec(load_spec(SD_SPEC), root=root)
    t = np.arange(0, 11)
    noisy = START * np.exp(RATE * t) * np.exp(np.random.default_rng(4).normal(0, 0.05, len(t)))
    for name, df in (("counts", pd.DataFrame({"year": t, "pop": noisy})),
                     ("named", pd.DataFrame({"year": t, "Population": noisy, "other": noisy * 2}))):
        csv = base / f"{name}.csv"
        df.to_csv(csv, index=False)
        add_dataset(csv, name=name, root=root)
    return root


@pytest.fixture
def growth(built_once, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = built_once(_build_growth)
    monkeypatch.chdir(root)
    return root


def test_a_value_the_factor_does_not_hold_is_refused_naming_both_and_nothing_is_stored(project: Path) -> None:
    """latris#479: Heart health holds no system dynamics value, so a column can't measure its constant."""
    for attribute in ("sd:constant", "bn:cpt", "weight"):
        with pytest.raises(ValueError, match=rf"Heart health holds no '{attribute}': no model type of this "
                                             r"project holds a value of it yet"):
            _bind(project, attribute=attribute)
    assert bindings.load(ProjectPaths(project)) == []
    assert _bind(project).attribute is None  # the factor itself is still bound


def test_the_command_refuses_a_value_the_factor_does_not_hold_with_exit_2(project: Path) -> None:
    refused = CliRunner().invoke(cli, ["data", "bind", "Heart health", "prep/scored", "--column", "score",
                                       "--attribute", "sd:constant"])
    assert refused.exit_code == 2, refused.output
    assert "Heart health holds no 'sd:constant'" in " ".join(refused.output.split())
    assert bindings.load(ProjectPaths(project)) == []


def test_a_value_the_factor_holds_is_bound_and_one_of_another_type_names_the_types_that_hold_it(
    growth: Path,
) -> None:
    held = bindings.bind("Population", "counts", "pop", attribute="sd:initial_value", root=growth)[0]
    assert held.attribute == "sd:initial_value"
    # The type holds the factor, and not that value of it: a stock has an initial value, not a constant.
    with pytest.raises(ValueError, match=r"Population holds no 'sd:constant': in sd it holds sd:initial_value\."):
        bindings.bind("Population", "counts", "pop", attribute="sd:constant", root=growth)
    rate = bindings.bind("Growth rate", "counts", "pop", attribute="sd:constant", root=growth)[0]
    with pytest.raises(ValueError, match=r"Growth holds no 'sd:initial_value': in sd it holds sd:equations\."):
        bindings.bind("Growth", "counts", "pop", attribute="sd:initial_value", root=growth)
    with pytest.raises(ValueError, match=r"Population holds no 'bn:cpt': the model types that hold it here: sd\."):
        bindings.bind("Population", "counts", "pop", attribute="bn:cpt", root=growth)
    assert bindings.load(ProjectPaths(growth)) == [held, rate]


def test_units_that_cannot_be_read_as_the_factors_are_refused_naming_both(growth: Path) -> None:
    with pytest.raises(ValueError, match=r"Population is in kiloperson, and a column in kg can't be read as it"):
        bindings.bind("Population", "counts", "pop", units="kg", root=growth)
    assert bindings.list_bindings(root=growth) == []

    same = bindings.bind("Population", "counts", "pop", units="kiloperson", root=growth)[0]
    assert same.units == "kiloperson"
    bindings.remove_binding(same.id, root=growth)
    scaled = bindings.bind("Population", "counts", "pop", units="person", root=growth)[0]  # converts: accepted
    assert scaled.units == "person"
    bindings.remove_binding(scaled.id, root=growth)
    assert bindings.bind("Population", "counts", "pop", root=growth)[0].units == ""  # none given: nothing to check


def test_a_binding_of_one_value_is_held_to_its_own_model_types_units(
    growth: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A factor two model types hold in units that don't convert: a column in one type's units is the
    factor's, and is not the value the other type holds."""
    from latris.operations import thresholds

    held = {"sd": "kiloperson", "eq": "kg"}
    asked: list[list[str] | None] = []

    def units(paths, factor_id, model_types=None):  # noqa: ANN001, ANN202
        asked.append(model_types)
        return {t: u for t, u in held.items() if model_types is None or t in model_types}

    monkeypatch.setattr(thresholds, "factor_units", units)

    with pytest.raises(ValueError, match=r"Population \(sd:initial_value\) is in kiloperson, and a column in kg "
                                         "can't be read as it"):
        bindings.bind("Population", "counts", "pop", units="kg", attribute="sd:initial_value", root=growth)
    assert asked == [["sd"]] and bindings.list_bindings(root=growth) == []

    of_value = bindings.bind("Population", "counts", "pop", units="person", attribute="sd:initial_value",
                             root=growth)[0]
    of_factor = bindings.bind("Population", "counts", "pop", units="kg", root=growth)[0]  # the factor: either type's
    assert (of_value.attribute, of_factor.attribute) == ("sd:initial_value", None)
    assert asked[-1] is None
    # A value's binding is its own: the analyses read the factor's.
    assert list(bindings.bound(ProjectPaths(growth), of_factor.dataset_id).values()) == [of_factor]


# ── A target, and its acceptance ───────────────────────────────────────────────────────────────────────


def test_a_binding_is_a_target_found_by_its_id_and_every_kind_of_entry_can_be_about_it(project: Path) -> None:
    made = _bind(project)
    for typed in (made.id, made.id[:14], f"binding:{made.id}"):
        found = targets.resolve(typed, project)
        assert (found.kind, found.target_id) == ("binding", made.id), typed
    assert targets.name_of(made.id, ProjectPaths(project)) == "Heart health: column score of prep/scored"
    assert targets.resolve(made.id, project, attribute="column").attribute == "column"
    with pytest.raises(ValueError, match="has no attribute 'definition'"):
        targets.resolve(made.id, project, attribute="definition")

    provenance.add_entry("challenge", "The score is self-reported.", target=made.id, root=project)
    provenance.add_entry("assumption", "The score tracks heart health.", target=made.id, attribute="column",
                         root=project)
    block = pv.block(made.id, root=project)
    assert block.kind == "binding" and block.rung == "proposed"
    assert set(block.entries) == {"challenge", "assumption"}


def _accept(root: Path, binding_id: str) -> None:
    maturity.mark_checked(binding_id, root=root)
    maturity.approve(binding_id, root=root)
    assert maturity.rung(binding_id, root=root) == "signed-off"
    assert bindings.get_binding(binding_id, root=root)["accepted"] is True


def _standing(root: Path, binding_id: str) -> bool:
    return bindings.get_binding(binding_id, root=root)["accepted"]


def test_acceptance_lapses_when_the_binding_changes(project: Path) -> None:
    made = _bind(project)
    _accept(project, made.id)

    _change(project, made.id, column="heart")  # in its file, as an editor would

    assert not _standing(project, made.id) and maturity.rung(made.id, root=project) == "checked"
    paths = ProjectPaths(project)
    (signoff,) = maturity.Ladder(paths).about(made.id)
    assert signoff.closed is None  # kept as a record, no longer standing


@pytest.mark.parametrize("change", ["the output step's code", "an upstream step's code", "an upstream step's setting",
                                    "what the output step reads", "the dataset's bytes", "no longer an output"])
def test_acceptance_lapses_when_the_step_or_anything_upstream_of_it_changes(
    project: Path, tmp_path: Path, change: str,
) -> None:
    made = _bind(project)
    _accept(project, made.id)

    if change == "the output step's code":
        _rewrite(project, 'table["score"] = table["heart"]', 'table["score"] = table["heart"] * 1.0')
    elif change == "an upstream step's code":
        _rewrite(project, ">= least", "> least")
    elif change == "an upstream step's setting":
        recipe_edit.set_step("prep", "cleaned", params={"least": 2.0}, root=project)
    elif change == "what the output step reads":
        _edit_recipe(project, "scored", inputs={"table": "survey"})
    elif change == "the dataset's bytes":
        csv = tmp_path / "survey.csv"
        _survey(seed=8).to_csv(csv, index=False)
        add_dataset(csv, name="survey", root=project)
    else:
        file = ProjectPaths(project).data_recipe("prep")
        dump_model(load_model(Recipe, file).model_copy(update={"outputs": []}), file)

    assert not _standing(project, made.id), change
    assert maturity.rung(made.id, root=project) == "checked"  # the check of the binding itself is still there


def test_what_changes_nothing_upstream_leaves_the_acceptance_standing(project: Path, tmp_path: Path) -> None:
    made = _bind(project)
    _accept(project, made.id)

    recipe_edit.rename_step("prep", "cleaned", "kept", root=project)  # a step's name isn't what it does
    _edit_recipe(project, "scored", rationale="Scores as the survey gives them.")
    other = tmp_path / "other.csv"
    other.write_text("a,b\n1,2\n", encoding="utf-8")
    add_dataset(other, name="other", root=project)  # data nothing upstream reads
    add_node("Sleep", kind="variable", root=project)  # the model changing isn't the data changing

    assert _standing(project, made.id)


def test_a_binding_to_a_dataset_is_accepted_until_the_dataset_gets_new_bytes(project: Path, tmp_path: Path) -> None:
    made = _bind(project, "Exercise", "survey", "exercise_hours")
    _accept(project, made.id)
    _rewrite(project, ">= least", "> least")  # a recipe's step is nothing a dataset is made from
    assert _standing(project, made.id)

    csv = tmp_path / "survey.csv"
    _survey(seed=9).to_csv(csv, index=False)
    add_dataset(csv, name="survey", root=project)
    assert not _standing(project, made.id)


def test_upstream_names_the_step_every_step_behind_it_and_their_datasets(project: Path) -> None:
    made = _bind(project)
    paths = ProjectPaths(project)
    recipe = recipes.get_recipe("prep", project)
    cleaned, scored = recipe.steps
    survey = recipe.datasets["survey"]

    state = bindings.upstream(paths, made)

    assert state["output"] is True and list(state["steps"]) == [scored.id, cleaned.id]
    assert state["steps"][scored.id]["inputs"] == {"table": cleaned.id}
    assert state["steps"][cleaned.id]["inputs"] == {"table": survey}
    assert list(state["datasets"]) == [survey] and state["datasets"][survey].startswith("sha256:")


def test_a_ladder_read_at_another_commit_reads_the_binding_and_its_steps_there(project: Path) -> None:
    from latris.repo import git

    made = _bind(project)
    _accept(project, made.id)
    then = git.head_sha(project)
    _rewrite(project, ">= least", "> least")
    auto_commit(project, subject="Strictly more", paths=[ProjectPaths(project).data_steps_dir / "prep.py"])

    paths = ProjectPaths(project)
    (now,) = bindings.load(paths)
    (was,) = bindings.load(paths, ref=then)
    assert maturity.Ladder(paths).rung(now) == "checked"
    assert maturity.Ladder(paths, ref=then).rung(was) == "signed-off"


# ── The readers ────────────────────────────────────────────────────────────────────────────────────────


def test_effect_estimation_reads_a_bound_column_and_says_so(project: Path) -> None:
    from latris.operations import estimation as est

    with pytest.raises(est.EstimationError, match="no column for Exercise"):
        est.estimate("Exercise", "Heart health", "prep/scored", root=project)
    exercise = _bind(project, "Exercise", "prep/scored", "exercise_hours", units="hours")
    heart = _bind(project)

    bound = est.estimate("Exercise", "Heart health", "prep/scored", root=project)
    named = est.estimate("Exercise", "Heart health", "prep/scored",
                         columns={"Exercise": "exercise_hours", "Heart health": "score"}, root=project)

    assert bound["columns"] == {"Exercise": "exercise_hours", "Age": "Age", "Heart health": "score"}
    assert bound["bindings"] == [
        {"id": exercise.id, "factor_id": exercise.factor_id, "factor": "Exercise", "column": "exercise_hours",
         "units": "hours"},
        {"id": heart.id, "factor_id": heart.factor_id, "factor": "Heart health", "column": "score", "units": ""}]
    assert named["bindings"] == [] and named["effect"] == bound["effect"]
    # Worked without Latris: the coefficient of exercise in heart ~ exercise + age, on the rows the recipe kept.
    kept = _survey()
    kept = kept[kept["exercise_hours"] >= 0.0]
    design = np.column_stack([np.ones(len(kept)), kept["exercise_hours"], kept["Age"]])
    slope = np.linalg.lstsq(design, kept["heart"].to_numpy(), rcond=None)[0][1]
    assert bound["effect"]["estimate"] == pytest.approx(slope, rel=1e-9)
    assert abs(slope - TRUE_EFFECT) < 0.2

    _, run_id = est.record(bound, root=project)
    from latris.operations.analysis_results import report_results

    (result,) = [r for r in report_results(root=project) if r.run.id == run_id]
    assert result.run.hyperparameters["bindings"] == {"Exercise": exercise.id, "Heart health": heart.id}
    assert result.payload["bindings"] == bound["bindings"]


def test_a_column_named_explicitly_wins_and_a_binding_to_other_data_is_not_read(project: Path) -> None:
    from latris.operations import estimation as est

    _bind(project, "Exercise", "prep/scored", "exercise_hours")
    _bind(project)  # Heart health → score

    said = est.estimate("Exercise", "Heart health", "prep/scored", columns={"Heart health": "heart"}, root=project)
    assert said["columns"]["Heart health"] == "heart"
    assert [b["factor"] for b in said["bindings"]] == ["Exercise"]  # the one still read from its binding

    # The survey itself is other data: the bindings to the recipe's output say nothing about its columns.
    with pytest.raises(est.EstimationError, match="no column for Exercise"):
        est.estimate("Exercise", "Heart health", "survey", root=project)


def test_a_bound_column_the_data_no_longer_has_stops_the_analysis(project: Path) -> None:
    from latris.operations import estimation as est

    _bind(project, "Exercise", "prep/scored", "exercise_hours")
    _bind(project)
    _rewrite(project, 'table["score"] = table["heart"]', 'table["points"] = table["heart"]')
    assert recipes.run("prep", root=project)[0].succeeded

    with pytest.raises(est.EstimationError, match="Heart health is bound to column 'score', which the data no "
                                                  "longer has"):
        est.estimate("Exercise", "Heart health", "prep/scored", root=project)


def test_sd_calibration_observes_a_bound_variable_and_says_so(growth: Path) -> None:
    from latris.operations import sd_calibration as cal

    with pytest.raises(cal.CalibrationError, match="no dataset column is named like a model variable"):
        cal.calibrate("counts", time="year", fit=["Growth rate", "Population"], scale="log", root=growth)
    made = bindings.bind("Population", "counts", "pop", units="kiloperson", root=growth)[0]

    bound = cal.calibrate("counts", time="year", fit=["Growth rate", "Population"], scale="log", root=growth)
    named = cal.calibrate("counts", time="year", fit=["Growth rate", "Population"], scale="log",
                          columns={"Population": "pop"}, root=growth)

    assert [(s["variable"], s["column"]) for s in bound["series"]] == [("Population", "pop")]
    assert bound["bindings"] == [{"id": made.id, "factor_id": made.factor_id, "factor": "Population",
                                  "column": "pop", "units": "kiloperson"}]
    assert named["bindings"] == [] and named["parameters"] == bound["parameters"]
    rate = next(q for q in bound["parameters"] if q["name"] == "Growth rate")
    assert rate["ci_low"] < RATE < rate["ci_high"]
    assert not [w for w in bound["warnings"] if "not converted" in w]

    _, run_id = cal.record(bound, root=growth)
    from latris.operations.analysis_results import report_results

    (result,) = [r for r in report_results(root=growth) if r.run.id == run_id]
    assert result.run.hyperparameters["bindings"] == {"Population": made.id}


def test_sd_calibration_reads_a_bound_column_ahead_of_one_named_like_the_variable_and_as_it_is(growth: Path) -> None:
    from latris.operations import sd_calibration as cal

    bindings.bind("Population", "named", "other", units="person", root=growth)

    p = cal.calibrate("named", time="year", fit=["Growth rate", "Population"], scale="log", root=growth)

    assert [(s["variable"], s["column"]) for s in p["series"]] == [("Population", "other")]
    # `other` is twice the population: read as it is, never converted, and the answer says so.
    start = next(q for q in p["parameters"] if q["name"] == "Population")
    assert start["estimate"] == pytest.approx(2 * START, rel=0.15)
    assert [w for w in p["warnings"] if "not converted" in w] == ["Population is in kiloperson and its bound column other in person: the column is compared as it is, "
            "not converted"]


def _bn(tmp_path: Path) -> tuple[Path, str, str]:
    """A → B, both two-valued, and cases under columns not named like them."""
    import csv

    from latris.operations import bn as bn_ops
    from latris.operations.init import init_project

    root = tmp_path / "net"
    init_project(root, statement="BN learning from bound columns")
    a, _ = add_node("A", kind="variable", root=root)
    b, _ = add_node("B", kind="variable", root=root)
    add_edge(a.id, b.id, kind="causal", root=root)
    bn_ops.set_state_space("A", ["a0", "a1"], root=root)
    bn_ops.set_state_space("B", ["b0", "b1"], root=root)
    rows = [("a0", "b0")] * 480 + [("a0", "b1")] * 120 + [("a1", "b0")] * 100 + [("a1", "b1")] * 300
    path = tmp_path / "cases.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["cause", "effect"])
        w.writerows(rows)
    add_dataset(path, name="cases", root=root)
    return root, a.id, b.id


def test_bn_learning_reads_bound_columns_and_says_so(tmp_path: Path, git_identity) -> None:
    pytest.importorskip("pgmpy")
    from latris.operations import analysis_runs, bn_learn
    from latris.operations import bn as bn_ops

    root, a_id, b_id = _bn(tmp_path)
    with pytest.raises(ValueError, match="dataset is missing a column for: A, B"):
        bn_learn.learn_cpts("cases", estimator="mle", root=root)
    a = bindings.bind("A", "cases", "cause", root=root)[0]
    b = bindings.bind("B", "cases", "effect", root=root)[0]

    proposal = bn_learn.learn_cpts("cases", estimator="mle", root=root)
    _, run_id = bn_learn.apply_learned(proposal, root=root)

    assert [(x["id"], x["factor"], x["column"]) for x in proposal.bindings] == [(a.id, "A", "cause"),
                                                                              (b.id, "B", "effect")]
    cpts = {e.target_id: e for e in bn_ops.get_cpts(root=root).entries}
    assert cpts[a_id].rows[0].p[0] == pytest.approx(0.6, abs=1e-9)  # P(A=a0) = 600 / 1000
    by_parent = {r.parent_states[a_id]: r for r in cpts[b_id].rows}
    assert by_parent["a0"].p[0] == pytest.approx(0.8, abs=1e-9)  # 480 / 600
    assert by_parent["a1"].p[0] == pytest.approx(0.25, abs=1e-9)  # 100 / 400
    run = next(r for r in analysis_runs.list_runs(root=root) if r.id == run_id)
    assert run.hyperparameters["bindings"] == {"A": a.id, "B": b.id}


def test_a_bn_test_against_data_reads_bound_columns(tmp_path: Path, git_identity) -> None:
    pytest.importorskip("pgmpy")
    from latris.operations import bn_learn, model_tests

    root, _, b_id = _bn(tmp_path)
    bindings.bind("A", "cases", "cause", root=root)
    made = bindings.bind("B", "cases", "effect", root=root)[0]
    bn_learn.apply_learned(bn_learn.learn_cpts("cases", estimator="mle", root=root), root=root)

    test, _ = model_tests.add_test("held-out-fit", observe={"target": "B"}, model_type="bn", maximum=0.7,
                                   data={"dataset": "cases"}, rationale="The network should tell B from A.",
                                   root=root)

    assert (test.data.column, test.data.binding_id) == ("effect", made.id)
    standing = next(s for s in model_tests.run_tests(root=root)[0] if s.test.id == test.id)
    assert standing.run is not None and standing.state == "passed", standing


def test_an_sd_test_against_data_takes_its_column_from_the_binding_unless_one_is_named(growth: Path) -> None:
    from latris.operations import model_tests

    made = bindings.bind("Population", "counts", "pop", root=growth)[0]
    why = "The model should follow the counts."

    bound, _ = model_tests.add_test("held-out-fit", observe={"target": "Population"}, maximum=1e9, rationale=why,
                                    data={"dataset": "counts", "time": "year"}, root=growth)
    named, _ = model_tests.add_test("held-out-fit", observe={"target": "Population"}, maximum=1e9, rationale=why,
                                    data={"dataset": "counts", "time": "year", "column": "pop", "after": 5},
                                    root=growth)

    assert (bound.data.column, bound.data.binding_id) == ("pop", made.id)
    assert (named.data.column, named.data.binding_id) == ("pop", None)


def test_an_implied_independence_test_reads_bound_columns_and_records_which(project: Path) -> None:
    from latris.operations import model_tests

    add_node("Sleep", kind="variable", root=project)
    add_edge("Age", "Sleep", kind="causal", root=project)
    exercise = _bind(project, "Exercise", "prep/scored", "exercise_hours")
    sleep = _bind(project, "Sleep", "prep/scored", "heart")  # any column: what is read is the point here

    test, _ = model_tests.add_test(
        "implied-independence", observe={"target": "Sleep"}, maximum=0.9, model_type="dag",
        independence={"dataset": "prep/scored", "of": "Exercise", "given": ["Age"], "columns": {"Sleep": "score"}},
        rationale="Sleep and exercise share only age.", root=project)

    age = next(f for f, c in test.independence.columns.items() if c == "Age")
    assert test.independence.columns == {sleep.factor_id: "score", exercise.factor_id: "exercise_hours", age: "Age"}
    assert test.independence.bindings == {exercise.factor_id: exercise.id}  # Sleep's column was named: not its binding


def test_the_diff_shows_a_binding_made_changed_and_removed(project: Path) -> None:
    from latris.diff.semantic import diff_commits
    from latris.repo import git

    start = git.head_sha(project)
    made = _bind(project)
    bound = git.head_sha(project)
    _change(project, made.id, column="heart", units="points")
    auto_commit(project, subject="Another column", paths=[ProjectPaths(project).data_bindings_yaml])
    maturity.mark_checked(made.id, root=project)
    changed = git.head_sha(project)
    bindings.remove_binding(made.id, root=project)

    def kinds(base: str, head: str) -> list[tuple[str, str | None]]:
        return [(e.kind, e.target_id) for e in diff_commits(project, base, head) if e.kind.startswith("binding_")]

    assert kinds(start, bound) == [("binding_added", made.id)]
    assert kinds(bound, changed) == [("binding_changed", made.id), ("binding_check_changed", made.id)]
    (event,) = [e for e in diff_commits(project, bound, changed) if e.kind == "binding_changed"]
    assert event.details["changed"] == ["its column", "its units"]
    assert kinds(changed, git.head_sha(project)) == [("binding_removed", made.id)]


# ── check integrity ────────────────────────────────────────────────────────────────────────────────────


def _problems(root: Path) -> list[tuple[str, str, list[str]]]:
    return [(p.severity, p.kind, p.ids) for p in integrity.check_integrity(root=root).problems
            if p.kind.startswith("binding_")]


def test_integrity_reports_a_binding_to_a_column_the_output_no_longer_has(project: Path) -> None:
    made = _bind(project)
    assert _problems(project) == []

    _rewrite(project, 'table["score"] = table["heart"]', 'table["points"] = table["heart"]')
    assert _problems(project) == []  # nothing has run the changed step: the output still has the column
    assert recipes.run("prep", root=project)[0].succeeded

    assert _problems(project) == [("error", "binding_column_missing", [made.id])]
    (problem,) = [p for p in integrity.check_integrity(root=project).problems if p.kind == "binding_column_missing"]
    assert "column 'score' of prep/scored, which no longer has it" in problem.message and "points" in problem.message
    assert bindings.get_binding(made.id, root=project)["column_present"] is False


def test_integrity_reports_a_binding_whose_data_or_factor_is_gone(project: Path, tmp_path: Path) -> None:
    extra = tmp_path / "extra.csv"
    extra.write_text("sleep\n7\n8\n", encoding="utf-8")
    add_dataset(extra, name="extra", root=project)
    add_node("Sleep", kind="variable", root=project)
    on_data = _bind(project, "Sleep", "extra", "sleep")
    on_output = _bind(project)

    remove_dataset("extra", root=project)
    file = ProjectPaths(project).data_recipe("prep")
    dump_model(load_model(Recipe, file).model_copy(update={"outputs": []}), file)
    assert _problems(project) == [("warning", "binding_data_removed", [on_data.id]),
                                  ("warning", "binding_data_removed", [on_output.id])]

    remove_node("Sleep", root=project)
    assert ("warning", "binding_factor_removed", [on_data.id]) in _problems(project)
    assert bindings.get_binding(on_data.id, root=project)["factor"] is None  # kept, and listed for what it is


# ── The commands ───────────────────────────────────────────────────────────────────────────────────────


def test_the_commands_bind_list_and_remove(project: Path) -> None:
    runner = CliRunner()

    done = runner.invoke(cli, ["data", "bind", "Heart health", "prep/scored", "--column", "score", "--units", "points"])
    assert done.exit_code == 0, done.output
    assert "bound Heart health: column score of prep/scored (points)" in " ".join(done.output.split())
    (made,) = bindings.load(ProjectPaths(project))

    listed = runner.invoke(cli, ["data", "binding", "list"])
    assert listed.exit_code == 0 and "Heart health: column score of prep/scored (points)" in listed.output
    assert "(proposed)" in listed.output

    refused = runner.invoke(cli, ["data", "bind", "Heart health", "prep/scored", "--column", "nothing"])
    assert refused.exit_code != 0 and "has no column 'nothing'" in " ".join(refused.output.split())

    changed = runner.invoke(cli, ["data", "bind", "Heart health", "prep/scored", "--column", "heart"])
    assert changed.exit_code == 0, changed.output
    said = " ".join(changed.output.split())
    assert f"changed the binding to Heart health: column heart of prep/scored ({made.id})" in said
    assert "no longer checked" in said and "bound Heart health" not in said
    assert [b.id for b in bindings.load(ProjectPaths(project))] == [made.id]
    same = runner.invoke(cli, ["data", "bind", "Heart health", "prep/scored", "--column", "heart"])
    assert same.exit_code == 2 and "nothing to change" in " ".join(same.output.split())
    back = runner.invoke(cli, ["--json", "data", "bind", "Heart health", "prep/scored", "--column", "score",
                               "--units", "points"])
    assert back.exit_code == 0, back.output
    assert '"changed": true' in back.output

    shown = runner.invoke(cli, ["provenance", made.id])
    assert shown.exit_code == 0 and "Heart health: column score of prep/scored (points)" in shown.output

    removed = runner.invoke(cli, ["data", "binding", "remove", "Heart health"])
    assert removed.exit_code == 0 and made.id in removed.output
    assert "no bindings" in runner.invoke(cli, ["data", "binding", "list"]).output


# ── Which values each factor holds, by model type (latris#513) ─────────────────────────────────────────

BN_SPEC = """
model_type: bn
factors: [{label: Rain}, {label: Sprinkler}, {label: Wet}, {label: Slippery}, {label: Season}, {label: Puddle}]
links:
  - {from: Rain, to: Wet}
  - {from: Sprinkler, to: Wet}
  - {from: Wet, to: Slippery}
bn:
  states:
    - {node: Rain, states: [yes, no]}
    - {node: Sprinkler, states: [yes, no]}
    - {node: Wet, states: [yes, no]}
    - {node: Slippery, states: [yes, no]}
  tables:
    - {node: Rain, probabilities: [0.2, 0.8]}
    - {node: Sprinkler, probabilities: [0.3, 0.7]}
    - {node: Slippery, parents: [Wet], probabilities: [0.7, 0.3, 0.1, 0.9]}
  noisy_or:
    - {node: Wet, active: 'yes', leak: 0.05, causes: [{parent: Rain, active_state: 'yes', probability: 0.9},
                                                     {parent: Sprinkler, active_state: 'yes', probability: 0.8}]}
"""
EQ_SPEC = """
model_type: equation_model
outcome: Discharge
factors: [{label: Depth}, {label: Velocity}, {label: Discharge}, {label: Weather}, {label: Flow area}]
equation_model:
  values:
    - {node: Depth, role: input, value: 1.2, units: m}
    - {node: Velocity, role: parameter, value: 0.9, units: m/s}
  formulas:
    - {node: Discharge, role: output, expression: velocity * depth, units: m**2/s}
"""
FCM_SPEC = """
model_type: fcm
factors: [{label: Fuel price}, {label: Driving}, {label: Congestion}, {label: Mood}]
links:
  - {from: Fuel price, to: Driving, weight: -0.6}
  - {from: Driving, to: Congestion, weight: 0.8}
  - {from: Congestion, to: Mood}
"""


def _build_typed(base: Path, name: str, spec: str) -> Path:
    from latris.operations.build import build_from_spec, load_spec
    from latris.operations.init import init_project

    root = base / name
    init_project(root, statement="Which values does each factor hold?")
    build_from_spec(load_spec(spec), root=root)
    csv = base / f"{name}.csv"
    pd.DataFrame({"year": [2020, 2021, 2022], "level": [0.2, 0.4, 0.6]}).to_csv(csv, index=False)
    add_dataset(csv, name="levels", root=root)
    return root


def _build_bn(base: Path) -> Path:
    """Rain and a sprinkler wet the grass (a Noisy-OR), wet grass is slippery; a puddle has states and no table
    yet; the season has no states."""
    from latris.operations import bn as bn_ops

    root = _build_typed(base, "bn", BN_SPEC)
    bn_ops.set_state_space("Puddle", ["yes", "no"], root=root)
    return root


def _build_eq(base: Path) -> Path:
    """Discharge from depth (an input) and velocity (a parameter); the flow area is computed and has no formula
    yet; the weather has no role."""
    from latris.operations import equation_model as eq

    root = _build_typed(base, "eq", EQ_SPEC)
    eq.set_role("Flow area", "computed", root=root)
    return root


def _build_fcm(base: Path) -> Path:
    """Fuel price → Driving → Congestion, weighted; Congestion → Mood has no weight."""
    return _build_typed(base, "fcm", FCM_SPEC)


def _check_held(root: Path, held: list[tuple[str, str, str, str]], outside: tuple[str, str]) -> None:
    """Each (factor, a value it holds, one of the same type it doesn't, what the refusal says it holds) binds
    the first and is refused the second; a factor the type doesn't hold at all is refused as held by none."""
    bound = []
    for factor, value, other, says in held:
        bound.append(bindings.bind(factor, "levels", "level", attribute=value, root=root)[0])
        assert bound[-1].attribute == value
        model_type = value.partition(":")[0]
        with pytest.raises(ValueError, match=rf"{factor} holds no '{other}': in {model_type} it holds {says}\."):
            bindings.bind(factor, "levels", "level", attribute=other, root=root)
    factor, value = outside
    with pytest.raises(ValueError, match=rf"{factor} holds no '{value}': no model type of this project holds a "
                                         r"value of it yet"):
        bindings.bind(factor, "levels", "level", attribute=value, root=root)
    assert bindings.load(ProjectPaths(root)) == bound


def test_a_bayesian_network_factor_holds_its_states_and_its_table_or_its_noisy_or(
    built_once, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = built_once(_build_bn)
    monkeypatch.chdir(root)
    _check_held(root, [("Rain", "bn:cpt", "bn:noisy_or", "bn:cpt, bn:state_space"),
                       ("Rain", "bn:state_space", "bn:noisy_or", "bn:cpt, bn:state_space"),
                       ("Wet", "bn:noisy_or", "bn:cpt", "bn:noisy_or, bn:state_space"),
                       # A factor with states and no table yet holds the table it is still to get.
                       ("Puddle", "bn:cpt", "bn:noisy_or", "bn:cpt, bn:state_space")], ("Season", "bn:cpt"))


def test_an_equation_model_quantity_holds_a_value_or_a_formula_by_its_role(
    built_once, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = built_once(_build_eq)
    monkeypatch.chdir(root)
    _check_held(root, [("Depth", "equation_model:value", "equation_model:formula", "equation_model:value"),
                       ("Velocity", "equation_model:value", "equation_model:formula", "equation_model:value"),
                       ("Discharge", "equation_model:formula", "equation_model:value", "equation_model:formula"),
                       # A computed quantity with no formula yet holds the formula it is still to get.
                       ("Flow area", "equation_model:formula", "equation_model:value", "equation_model:formula")],
                ("Weather", "equation_model:value"))


def test_a_fuzzy_cognitive_map_factor_holds_a_clamp_and_a_start_and_never_a_weight(
    built_once, monkeypatch: pytest.MonkeyPatch,
) -> None:
    root = built_once(_build_fcm)
    monkeypatch.chdir(root)
    _check_held(root, [("Driving", "fcm:clamp", "fcm:weight", "fcm:clamp, fcm:initial"),
                       ("Fuel price", "fcm:initial", "fcm:settings", "fcm:clamp, fcm:initial")],
                ("Mood", "fcm:clamp"))
    # ``weight`` alone names the map's link weight; a binding is of a factor, so a factor is refused it.
    with pytest.raises(ValueError, match=r"Driving holds no 'weight': in fcm it holds fcm:clamp, fcm:initial\."):
        bindings.bind("Driving", "levels", "level", attribute="weight", root=root)
