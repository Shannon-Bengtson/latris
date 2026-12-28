"""Sign-offs follow one rule everywhere (PROVENANCE.md → "What a sign-off covers").

A thing a person made carries its own check and sign-off, which lapse only when that thing changes. A
thing that is computed loses its sign-off when anything it was computed from changes. This file walks
the registry of target kinds (``schema/targets.py``): the doc's table names every kind and says which it
is; for each made kind, the things around it change and its check and sign-off stand; for each computed
kind, something it was computed from changes and its sign-off lapses. A new kind of target is held to
the rule by being registered, or this file says what is missing.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from latris.operations import (
    analysis_results,
    bindings,
    maturity,
    model_tests,
    provenance,
    reader,
    recipe_edit,
    sd_scenarios,
    thresholds,
)
from latris.operations import project as project_ops
from latris.operations import provenance_view as pv
from latris.operations.analysis_runs import record_run
from latris.operations.datasets import add_dataset
from latris.operations.edges import add_edge
from latris.operations.findings import record_new_finding
from latris.operations.lineage import create_milestone
from latris.operations.mappings import map_to_view
from latris.operations.nodes import add_node, rename_node
from latris.operations.references import add_reference, update_reference
from latris.operations.targets import Address
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model, load_raw
from latris.schema import LineageNode, ProjectFoundation
from latris.schema.ids import new_id
from latris.schema.model_tests import ModelTestRegister
from latris.schema.project import DEFAULT_PROBABILITY_SCALE
from latris.schema.sd import SDScenario, SDScenarioSet
from latris.schema.targets import TARGET_KINDS
from tests.operations import test_bindings as bound
from tests.operations.test_every_entry_every_target import _every_kind

REPO = Path(__file__).resolve().parents[2]
MADE = [k.name for k in TARGET_KINDS if not k.computed]
COMPUTED = [k.name for k in TARGET_KINDS if k.computed]


# ── The doc says which every kind is ───────────────────────────────────────────────────────────────────


def _doc_table() -> dict[str, str]:
    """PROVENANCE.md's table of kinds: what the doc calls each (the registry's words) → made or computed."""
    text = (REPO / "docs" / "engineering" / "PROVENANCE.md").read_text(encoding="utf-8")
    section = text.split("### What a sign-off covers")[1].split("\n### ")[0]
    rows = re.findall(r"^\| ([^|]+?) \| \*\*(made|computed)\*\* \|", section, flags=re.MULTILINE)
    assert len(rows) == len(dict(rows)), "a kind is in the table twice"
    return dict(rows)


def test_the_doc_says_for_every_registered_kind_whether_it_is_made_or_computed() -> None:
    table = _doc_table()
    registered = {k.words: "computed" if k.computed else "made" for k in TARGET_KINDS}
    missing = sorted(set(registered) - set(table))
    assert not missing, (
        f"PROVENANCE.md → \"What a sign-off covers\" doesn't name: {', '.join(missing)}. Add a row saying "
        "whether it is made or computed and what a sign-off about it covers")
    assert table == registered, "the doc's table and schema/targets.py disagree"


def test_the_rule_is_stated_once_and_the_data_doc_points_to_it() -> None:
    data = (REPO / "docs" / "engineering" / "DATA.md").read_text(encoding="utf-8")
    trust = data.split("\n## Trust")[1].split("\n## ")[0]
    assert "PROVENANCE.md#what-a-sign-off-covers" in trust


# ── A made thing: what is around it changes, and its check and sign-off stand ──────────────────────────


def _named(root: Path, kind: str, target_id: str):
    return maturity.thing_at(Address(kind, target_id), ProjectPaths(root))


def _everything_else_changes(base: Path, root: Path, things: dict) -> None:
    """Change the project around the fixture's one thing of each kind, touching none of them: a
    neighbour of every kind is added or changed, in the same files."""
    paths = ProjectPaths(root)
    add_node("Turnover", root=root)
    add_edge("Burnout", "Turnover", root=root)
    rename_node("Burnout", "Exhaustion", root=root)  # the other end of the link, the factor the threshold is on
    record_new_finding("Turnover follows exhaustion.", "structure", "cld", root=root)
    map_to_view("Exhaustion", "fcm", l3_id="fcmnode.exhaustion", root=root)
    create_milestone("Second draft", root=root)
    update_reference("cited2020", year=2021, root=root)
    add_reference("jones2024", "Another source", authors=["Jones, A"], year=2024, root=root)
    scores = base / "scores-again.csv"
    scores.write_text("burnout\n2\n4\n5\n", encoding="utf-8")
    add_dataset(scores, name="Scores", root=root)  # new bytes for the other dataset
    record_run(purpose="other", algorithm="a second hand count", library_version="1", root=root)
    held = sd_scenarios.load(paths)
    held.scenarios.append(SDScenario(id=new_id("scenario"), name="Day shifts", overrides=[]))
    dump_model(SDScenarioSet(scenarios=held.scenarios), sd_scenarios.path(paths))
    register = load_model(ModelTestRegister, paths.tests_yaml)
    other = register.tests[0].model_copy(update={"id": new_id("test"), "statement": "Workload stays below eighty"})
    dump_model(ModelTestRegister(tests=[*register.tests, other]), paths.tests_yaml)
    git.add(root, [sd_scenarios.path(paths), paths.tests_yaml])
    git.commit(root, "Another scenario and another test")
    thresholds.add_threshold("Workload", "above", 50, description="The union's line.", root=root)
    # Another step in the same recipe, its code in a file of its own: a step's code is its file.
    (paths.data_steps_dir / "trim.py").write_text(
        "def short_weeks(table, *, under=30):\n    return table[table['hours'] < under]\n", encoding="utf-8")
    git.add(root, [paths.data_steps_dir / "trim.py"])
    git.commit(root, "Another step's code")
    recipe_edit.add_step("Tidy", "short", run="steps/trim.py:short_weeks", inputs={"table": "survey"}, root=root)
    bindings.bind("Exhaustion", "Scores", "burnout", units="points", root=root)


def _checked_signed_then_changed(base: Path) -> tuple[Path, dict]:
    root, things = _every_kind(base)
    for kind in MADE:
        name, target_id = things[kind]
        maturity.mark_checked(name, how="code" if kind == "step" else None, root=root)
        maturity.approve(name, root=root)
        assert maturity.rung(name, root=root) == "signed-off", kind
    before = {kind: _named(root, kind, things[kind][1]).model_dump(mode="json") for kind in MADE}
    _everything_else_changes(base, root, things)
    after = {kind: _named(root, kind, things[kind][1]).model_dump(mode="json") for kind in MADE}
    assert after == before, "the changes were meant to leave the fixture's own things as they were"
    return root, things


def test_every_made_kind_is_walked() -> None:
    assert set(MADE) | set(COMPUTED) == {k.name for k in TARGET_KINDS}
    assert set(COMPUTED) == set(LAPSES), "each computed kind needs a test that changes what it was computed from"


@pytest.mark.parametrize("kind", MADE)
def test_a_made_things_check_and_signoff_stand_when_everything_around_it_changes(built_once, kind: str) -> None:
    root, things = built_once(_checked_signed_then_changed)
    _, target_id = things[kind]
    thing = _named(root, kind, target_id)
    ladder = maturity.Ladder(ProjectPaths(root))

    assert ladder.check_stands(thing), f"a {kind}'s check was cleared by a change to something else"
    assert ladder.rung(thing) == "signed-off", f"a {kind}'s sign-off lapsed on a change to something else"
    (signoff,) = pv.block(target_id, root=root).entries["signoff"]
    assert "given for an earlier state" not in signoff.statement


# ── A computed thing: what it was computed from changes, and its sign-off lapses ───────────────────────


def _lapsed(root: Path, target: str | None) -> bool:
    (signoff,) = pv.block(target, root=root).entries["signoff"]
    return "given for an earlier state" in signoff.statement


PROJECT_RESTS_ON = ["a factor", "the binding", "a step's code", "an upstream step's setting", "the dataset's bytes"]


def _change_under_the_project(root: Path, tmp_path: Path, change: str, binding_id: str) -> None:
    if change == "a factor":
        add_node("Sleep", kind="variable", root=root)
    elif change == "the binding":
        bindings.bind("Heart health", "prep/scored", "heart", root=root)
    elif change == "a step's code":
        bound._rewrite(root, 'table["score"] = table["heart"]', 'table["score"] = table["heart"] * 1.0')
    elif change == "an upstream step's setting":
        recipe_edit.set_step("prep", "cleaned", params={"least": 2.0}, root=root)
    else:
        csv = tmp_path / "survey.csv"
        bound._survey(seed=8).to_csv(csv, index=False)
        add_dataset(csv, name="survey", root=root)


@pytest.mark.parametrize("change", PROJECT_RESTS_ON)
def test_a_signoff_about_the_project_lapses_when_what_a_bound_factor_rests_on_changes(
    built_once, tmp_path: Path, change: str,
) -> None:
    root = built_once(bound._build)
    made = bound._bind(root)
    provenance.record_signoff(role="Lead", root=root)
    ladder = maturity.Ladder(ProjectPaths(root))
    assert ladder.project_rung() == "signed-off" and not _lapsed(root, None)

    _change_under_the_project(root, tmp_path, change, made.id)

    assert maturity.Ladder(ProjectPaths(root)).project_rung() == "proposed", change
    assert _lapsed(root, None)


def test_data_no_factor_is_bound_to_is_not_what_the_project_rests_on(built_once, tmp_path: Path) -> None:
    root = built_once(bound._build)
    bound._bind(root, "Exercise", "survey", "exercise_hours")  # bound to the dataset, not to the recipe's output
    provenance.record_signoff(role="Lead", root=root)

    bound._rewrite(root, ">= least", "> least")  # a step no bound factor rests on
    other = tmp_path / "other.csv"
    other.write_text("a,b\n1,2\n", encoding="utf-8")
    add_dataset(other, name="other", root=root)  # data nothing is bound to
    maturity.mark_checked("Exercise", root=root)  # a check is not a change to what the model says

    assert maturity.Ladder(ProjectPaths(root)).project_rung() == "signed-off"
    assert not _lapsed(root, None)


def test_a_version_is_the_whole_model_there_and_lapses_the_same_way(built_once, tmp_path: Path) -> None:
    root = built_once(bound._build)
    bound._bind(root)
    create_milestone("First draft", root=root)  # a project's version is recorded with its first milestone
    version = load_model(LineageNode, ProjectPaths(root).lineage_node_yaml)
    maturity.approve(version.id, root=root)
    assert maturity.rung(version.id, root=root) == "signed-off"

    _change_under_the_project(root, tmp_path, "the dataset's bytes", "")

    assert maturity.rung(version.id, root=root) != "signed-off"
    assert _lapsed(root, version.id)


def _a_result_signed_off(root: Path) -> str:
    pytest.importorskip("scipy")
    from latris.operations import sd as sd_ops

    settings = {"final_time": 10, "dt": 0.25, "saveper": 1, "method": "euler"}
    _, run_id = sd_ops.record_simulation(sd_ops.simulate(**settings, root=root), root=root)
    maturity.mark_checked(run_id, root=root)
    assert maturity.approve(run_id, root=root)[0] == "signed-off"
    return run_id


def test_a_signoff_about_a_result_does_not_stand_while_the_result_is_out_of_date(sd_bathtub_root: Path) -> None:
    from latris.operations import sd as sd_ops

    root = sd_bathtub_root
    run_id = _a_result_signed_off(root)
    assert maturity.rung(run_id, root=root) == "signed-off" and not _lapsed(root, run_id)

    values = {f: f.read_bytes() for f in (root / "views").rglob("*.yaml")}
    sd_ops.set_constant("Inflow Rate", 7, "liter/year", root=root)  # the model it was computed from

    (run, _, out_of_date), = [r for r in analysis_results.list_results(root=root) if r[0].id == run_id]
    assert out_of_date
    # Its record hasn't changed, and the check of the numbers is the person's own: only the sign-off lapses.
    assert maturity.rung(run_id, root=root) == "checked"
    assert _lapsed(root, run_id)
    from latris.exporters import markdown

    assert "given for an earlier state" in markdown.render(ProjectPaths(root), pack="audit", ai=False)

    # Signing it off while it is out of date is refused, in both commands, and nothing is written (#522).
    for sign in (lambda: maturity.approve(run_id, role="Lead", root=root),
                 lambda: provenance.record_signoff(target_id=run_id, role="Lead", root=root)):
        with pytest.raises(ValueError, match="out of date.*Run the analysis again"):
            sign()
    assert maturity.rung(run_id, root=root) == "checked"
    assert maturity.Ladder(ProjectPaths(root)).standing(run) == []
    assert len(maturity.Ladder(ProjectPaths(root)).about(run_id)) == 1

    # The model back as it was: the result is what the model gives again, and the first sign-off stands.
    for file, was in values.items():
        file.write_bytes(was)
    assert not analysis_results.is_stale(run, ProjectPaths(root))
    assert [s.role for s in maturity.Ladder(ProjectPaths(root)).standing(run)] == ["Reviewer"]
    assert maturity.rung(run_id, root=root) == "signed-off"


def _the_binding_lapses(root: Path, tmp_path: Path) -> bool:
    made = bound._bind(root)
    bound._accept(root, made.id)
    _change_under_the_project(root, tmp_path, "an upstream step's setting", made.id)
    return not bound._standing(root, made.id) and _lapsed(root, made.id)


# One case per computed kind: ``test_every_made_kind_is_walked`` fails for a computed kind with none.
LAPSES = {
    "project": test_a_signoff_about_the_project_lapses_when_what_a_bound_factor_rests_on_changes,
    "version": test_a_version_is_the_whole_model_there_and_lapses_the_same_way,
    "result": test_a_signoff_about_a_result_does_not_stand_while_the_result_is_out_of_date,
    "binding": _the_binding_lapses,
}


def test_a_signoff_about_a_binding_lapses_when_anything_its_column_is_made_from_changes(
    built_once, tmp_path: Path,
) -> None:
    assert _the_binding_lapses(built_once(bound._build), tmp_path)


# ── A sign-off given before bound data was covered ─────────────────────────────────────────────────────


def _as_it_was_hashed(root: Path) -> str:
    """The project's fingerprint as it was taken before bound data was covered: the map and ``views/``."""
    paths = ProjectPaths(root)
    files = [paths.conceptual_yaml, *sorted(f for f in (root / "views").rglob("*.yaml") if f.is_file())]
    content = {f.relative_to(root).as_posix(): maturity._without_provenance(load_raw(f)) for f in files if f.exists()}
    return maturity._digest(content)


def test_an_earlier_signoff_about_the_project_or_a_version_is_read_as_given_for_an_earlier_state(built_once) -> None:
    """A sign-off given before the project's own text was covered (#520) was of the map and the views alone:
    it is read as given for an earlier state, in a project with no bindings too, once."""
    root = built_once(bound._build)
    paths = ProjectPaths(root)
    create_milestone("First draft", root=root)  # a project's version is recorded with its first milestone
    version = load_model(LineageNode, paths.lineage_node_yaml)
    assert maturity.project_fingerprint(paths) != _as_it_was_hashed(root)

    earlier = provenance.new_signoff(paths, target_id=None, role="Lead", statement="Model",
                                     fingerprint=_as_it_was_hashed(root))
    provenance.append(paths, earlier)
    of_the_version = provenance.new_signoff(paths, target_id=version.id, role="Lead", statement="Version",
                                            fingerprint=_as_it_was_hashed(root))
    provenance.append(paths, of_the_version)

    assert maturity.Ladder(paths).project_rung() == "proposed"
    assert _lapsed(root, None)
    assert maturity.Ladder(paths).rung(version) != "signed-off"
    assert _lapsed(root, version.id)


# ── The project's own text and its decision thresholds (the founder, 2026-12-26; #520) ─────────────────


def _threshold_moved(root: Path) -> None:
    paths = ProjectPaths(root)
    foundation = load_model(ProjectFoundation, paths.project_yaml)
    moved = foundation.decision_thresholds[0].model_copy(update={"value": 7.5})
    dump_model(foundation.model_copy(update={"decision_thresholds": [moved]}), paths.project_yaml)
    git.add(root, [paths.project_yaml])
    git.commit(root, "The threshold moved")


# Each is a change to the project's own text; the fixture has one threshold, on Exercise.
PROJECT_TEXT_CHANGES = {
    "the question": lambda root: project_ops.set_question(root, "Does exercise protect the heart in old age?"),
    "the boundary": lambda root: project_ops.set_foundation_field("boundary", "Adults over 60.", root=root),
    "the background": lambda root: project_ops.set_foundation_field("background", "A cohort.", root=root),
    "the audience": lambda root: project_ops.set_foundation_field("audience", "Clinicians.", root=root),
    "the probability-word scale": lambda root: project_ops.set_foundation_field(
        "probability_scale", next(s for s in reader.SCALES if s != DEFAULT_PROBABILITY_SCALE), root=root),
    "the model types chosen": lambda root: project_ops.select_model_types(["dag"], root=root),
    "a threshold added": lambda root: thresholds.add_threshold("Heart health", "below", 2, root=root),
    "a threshold's number": _threshold_moved,
    "a threshold removed": lambda root: thresholds.remove_threshold(
        load_model(ProjectFoundation, ProjectPaths(root).project_yaml).decision_thresholds[0].id, root=root),
}

# Each changes what a sign-off about the whole model doesn't cover.
NOT_PROJECT_TEXT = {
    "the project's name": lambda root: project_ops.set_foundation_field("name", "Hearts", root=root),
    "a threshold checked": lambda root: maturity.mark_checked(
        load_model(ProjectFoundation, ProjectPaths(root).project_yaml).decision_thresholds[0].id, root=root),
    "a finding": lambda root: record_new_finding("Exercise matters.", "structure", "cld", root=root),
    "a source": lambda root: add_reference("smith2025", "A study", authors=["Smith, B"], year=2025, root=root),
}


def _signed_off_with_a_threshold(base: Path) -> Path:
    root = bound._build(base)
    thresholds.add_threshold("Exercise", "above", 3, root=root)
    provenance.record_signoff(role="Lead", root=root)
    assert maturity.Ladder(ProjectPaths(root)).project_rung() == "signed-off"
    return root


@pytest.mark.parametrize("change", sorted(PROJECT_TEXT_CHANGES))
def test_a_signoff_about_the_project_lapses_when_its_own_text_or_a_threshold_changes(built_once, change: str) -> None:
    root = built_once(_signed_off_with_a_threshold)
    PROJECT_TEXT_CHANGES[change](root)
    assert maturity.Ladder(ProjectPaths(root)).project_rung() == "proposed", change
    assert _lapsed(root, None), change


@pytest.mark.parametrize("change", sorted(NOT_PROJECT_TEXT))
def test_a_signoff_about_the_project_stands_when_what_it_does_not_cover_changes(built_once, change: str) -> None:
    root = built_once(_signed_off_with_a_threshold)
    NOT_PROJECT_TEXT[change](root)
    assert maturity.Ladder(ProjectPaths(root)).project_rung() == "signed-off", change
    assert not _lapsed(root, None), change


def test_a_signoff_about_the_project_stands_when_a_test_is_added_or_changed(built_once) -> None:
    """Tests are not covered: a sign-off records how they stood (``Signoff.tests``), and adding one makes
    the model better checked, not different."""
    root, _ = built_once(_every_kind)
    paths = ProjectPaths(root)
    provenance.record_signoff(role="Lead", root=root)
    assert maturity.Ladder(paths).project_rung() == "signed-off"

    register = load_model(ModelTestRegister, paths.tests_yaml)
    changed = register.tests[0].model_copy(update={"statement": "Workload stays below ninety"})
    other = register.tests[0].model_copy(update={"id": new_id("test"), "statement": "Workload stays below eighty"})
    dump_model(ModelTestRegister(tests=[changed, *register.tests[1:], other]), paths.tests_yaml)
    git.add(root, [paths.tests_yaml])
    git.commit(root, "A test changed and another added")

    assert maturity.Ladder(paths).project_rung() == "signed-off"
    assert not _lapsed(root, None)


def test_a_field_left_at_its_default_moves_no_fingerprint(built_once) -> None:
    """Writing out a field at its default (as a later schema might, or a person by hand) is no change."""
    root = built_once(_signed_off_with_a_threshold)
    paths = ProjectPaths(root)
    before = maturity.project_fingerprint(paths)
    raw = load_raw(paths.project_yaml)
    raw["probability_scale"] = DEFAULT_PROBABILITY_SCALE
    raw["audience"] = ""
    paths.project_yaml.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    assert maturity.project_fingerprint(paths) == before


def test_the_project_fingerprint_at_a_commit_reads_the_project_text_there(built_once) -> None:
    root = built_once(_signed_off_with_a_threshold)
    paths = ProjectPaths(root)
    then = git.head_sha(root)
    here = maturity.project_fingerprint(paths)
    assert maturity.project_fingerprint(paths, ref=then) == here

    project_ops.set_foundation_field("boundary", "Adults over 60.", root=root)

    assert maturity.project_fingerprint(paths, ref=then) == here
    assert maturity.project_fingerprint(paths) != here
    assert maturity.project_fingerprint(paths, ref=git.head_sha(root)) == maturity.project_fingerprint(paths)


def test_the_project_fingerprint_at_a_commit_reads_the_bound_data_there(built_once) -> None:
    root = built_once(bound._build)
    paths = ProjectPaths(root)
    bound._bind(root)
    then = git.head_sha(root)
    here = maturity.project_fingerprint(paths)
    assert maturity.project_fingerprint(paths, ref=then) == here

    recipe_edit.set_step("prep", "cleaned", params={"least": 2.0}, root=root)

    assert maturity.project_fingerprint(paths, ref=then) == here
    assert maturity.project_fingerprint(paths) != here
    assert maturity.project_fingerprint(paths, ref=git.head_sha(root)) == maturity.project_fingerprint(paths)


def test_a_test_s_signoff_is_about_the_test_and_its_run_says_when_the_model_moved(built_once) -> None:
    """A test is made: a sign-off about it covers what it holds the model to. That its latest run was of
    an earlier model is said of the run (``Standing.stale``), not by lapsing the sign-off."""
    root, things = built_once(_checked_signed_then_changed)
    _, test_id = things["test"]
    assert maturity.rung(test_id, root=root) == "signed-off"
    assert model_tests.standing(test_id, root=root).state == "not-run"
