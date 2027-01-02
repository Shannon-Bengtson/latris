"""Every kind of entry on every kind of target.

The guard that turns "remember to support provenance on the new thing" into a registry entry: for each
kind of entry (``schema/provenance.py::ENTRY_KINDS``) and each kind of target
(``schema/targets.py::TARGET_KINDS``), in one small project, the entry is added by the name a person
types, resolves to the thing, appears in its block, appears beside it in the report, shows in the
semantic diff naming it, and is kept or removed with it as the rule says. A new kind of target gets all
of this by being registered, or this file names what is missing.

Where today's code falls short the gap is listed with its reason, and the lists only shrink. Two parts
of the rule wait for the build spec to carry the whole block: surviving a build-spec round trip and a
share link (Shannon-Bengtson/latris#170).

Design: docs/engineering/PROVENANCE.md → "Guards".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.diff.semantic import diff_commits
from latris.exporters import markdown
from latris.exporters.report.context import md_escape
from latris.operations import (
    analysis_results,
    bindings,
    evidence,
    model_tests,
    provenance,
    recipe_edit,
    recipes,
    sd_scenarios,
    targets,
    thresholds,
)
from latris.operations import provenance_view as pv
from latris.operations.analysis_runs import record_run
from latris.operations.checks import integrity
from latris.operations.datasets import add_dataset, remove_dataset
from latris.operations.edges import add_edge, remove_edge
from latris.operations.findings import record_new_finding
from latris.operations.init import init_project
from latris.operations.lineage import create_milestone
from latris.operations.mappings import map_to_view
from latris.operations.nodes import add_node, remove_node
from latris.operations.references import add_reference, remove_reference
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import dump_model, load_model
from latris.schema import LineageNode
from latris.schema.common import HumanActor
from latris.schema.ids import new_id
from latris.schema.model_tests import Criterion, ModelTest, ModelTestRegister, Observation
from latris.schema.provenance import ENTRY_KINDS
from latris.schema.sd import SDOverride, SDScenario, SDScenarioSet
from latris.schema.targets import TARGET_KINDS

ENTRIES = [k.name for k in ENTRY_KINDS]
KINDS = [k.name for k in TARGET_KINDS]

# A kind of target the report has no place for, so its block can't sit beside it there. This list only
# shrinks.
NOT_IN_THE_REPORT = {
    "project": "what is said about the model as a whole is the report's own lists (Assumptions, Decisions, ...)",
    "mapping": "the report draws a view's factors, not the mapping that put each one there",
    "version": "the report is of one version, and names it in its heading",
}

# How each kind of thing is taken out of a project, for the kinds that can be. The others are never
# removed (a finding is superseded, a result and a milestone are history, a version is the project).
REMOVERS = {
    "factor": lambda name, root: remove_node(name, root=root),
    "link": lambda name, root: remove_edge(name, root=root),
    "source": lambda name, root: remove_reference(name, root=root),
    "dataset": lambda name, root: remove_dataset(name, root=root),
    "scenario": lambda name, root: sd_scenarios.remove_scenario(name, root=root),
    "test": lambda name, root: model_tests.remove_test(name, root=root),
    "threshold": lambda name, root: thresholds.remove_threshold(name, root=root),
    "step": lambda name, root: recipe_edit.remove_step(*name.split("/"), root=root),
    "binding": lambda name, root: bindings.remove_binding(name, root=root),
}


def _every_kind(base: Path) -> tuple[Path, dict[str, tuple[str | None, str | None]]]:
    """A project holding one thing of every kind, and for each kind: (what a person types, its ID)."""
    root = base / "demo"
    init_project(root, statement="Why are nurses leaving?")
    workload, _ = add_node("Workload", root=root)
    add_node("Burnout", root=root)
    link, _ = add_edge("Workload", "Burnout", root=root)
    finding, _ = record_new_finding("Burnout follows workload.", "structure", "cld", root=root)
    map_to_view("Workload", "fcm", l3_id="fcmnode.workload", root=root)
    milestone, _ = create_milestone("First draft", root=root)
    version = load_model(LineageNode, ProjectPaths(root).lineage_node_yaml)
    source, _ = add_reference("smith2023", "Workload and burnout", authors=["Smith, J", "Lee, K"], year=2023, root=root)
    add_reference("cited2020", "A source to cite", authors=["Okafor, M"], year=2020, root=root)
    csv = base / "survey.csv"
    csv.write_text("hours,burnout\n40,2\n55,4\n", encoding="utf-8")
    dataset, _ = add_dataset(csv, name="Survey", description="Staff survey, 2023.", root=root)
    scenario = SDScenario(id=new_id("scenario"), name="Night shifts", overrides=[
        SDOverride(target_id=workload.id, attribute="constant", value=60, units="hours")])
    dump_model(SDScenarioSet(scenarios=[scenario]), sd_scenarios.path(ProjectPaths(root)))
    test = ModelTest(
        id=new_id("test"), model_type="sd", kind="magnitude", statement="Burnout stays below ten",
        observe=Observation(target_id=workload.id), criterion=Criterion(max=10), rationale="The scale ends at ten.",
        author=HumanActor(name="Test Runner"))
    ProjectPaths(root).tests_dir.mkdir()
    dump_model(ModelTestRegister(tests=[test]), ProjectPaths(root).tests_yaml)
    git.add(root, [sd_scenarios.path(ProjectPaths(root)), ProjectPaths(root).tests_yaml])
    git.commit(root, "A scenario and a test")
    threshold, _ = thresholds.add_threshold("Burnout", "below", 4, description="The board's line.", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "tidy.py").write_text("def long_weeks(table, *, over=48):\n    return table[table['hours'] > over]\n",
                                   encoding="utf-8")
    git.add(root, [steps / "tidy.py"])
    git.commit(root, "A step's code")
    recipe, _ = recipes.create_recipe("Tidy", datasets={"survey": "Survey"}, outputs=["long"], root=root, steps=[
        {"name": "long", "run": "steps/tidy.py:long_weeks", "inputs": {"table": "survey"}}])
    scores = base / "scores.csv"  # its own dataset: removing the survey mustn't leave the binding reading nothing
    scores.write_text("burnout\n2\n4\n", encoding="utf-8")
    add_dataset(scores, name="Scores", description="Burnout scores.", root=root)
    binding, _ = bindings.bind("Burnout", "Scores", "burnout", root=root)
    # Last, and of the model as it now is: a result that is out of date can't be signed off (#522).
    run, _ = record_run(purpose="other", algorithm="hand count", library_version="1", target_view="cld",
                        model_fingerprint=analysis_results.fingerprint(ProjectPaths(root), "cld"), root=root)
    things = {
        "project": (None, None),
        "factor": ("Workload", workload.id),
        "link": ("Workload -> Burnout", link.id),
        "finding": (finding.id, finding.id),
        "mapping": ("fcmnode.workload", "fcmnode.workload"),
        "milestone": (milestone.id, milestone.id),
        "version": (version.id, version.id),
        "source": ("smith2023", source.id),
        "dataset": ("survey", dataset.id),
        "result": (run.id[:-4], run.id),
        "scenario": ("night shifts", scenario.id),
        "test": (test.id, test.id),
        "threshold": (threshold.id[:-4], threshold.id),
        "step": ("tidy/long", recipe.steps[0].id),
        "binding": (binding.id[:-4], binding.id),
    }
    assert set(things) == set(KINDS), "the fixture needs one thing of every kind in schema/targets.py"
    return root, things


@pytest.fixture
def project(built_once) -> tuple[Path, dict[str, tuple[str | None, str | None]]]:
    return built_once(_every_kind)


def _attribute(kind: str) -> str | None:
    """The claim a citation on this kind of thing supports: the first it has. None when it has none."""
    return next(iter(targets.target_kind(kind).attributes), None)


def _takes(entry: str, kind: str) -> bool:
    """Evidence supports a claim, so it needs a kind of thing that has one to name; a contribution answers
    what a session's activity asks, which is one attribute of a thing. Everything else goes on anything."""
    return entry not in ("evidence", "contribution") or _attribute(kind) is not None


def _add(entry: str, kind: str, name: str | None, root: Path):
    said = f"A {entry} about the {kind}."
    if entry == "evidence":
        return evidence.add_evidence(name, _attribute(kind), "cited2020", notes=said, root=root)[0], said
    if entry == "signoff":
        return provenance.record_signoff(target_id=name, role="Reviewer", notes=said, root=root)[0], "Reviewer"
    if entry == "contribution":  # said in a session, in an activity that asks about the thing
        from latris.operations import sessions
        from latris.operations.sessions.activity import add_activity
        from latris.operations.sessions.answer import record_answer
        from latris.operations.sessions.start import start_session

        if not sessions.load(ProjectPaths(root)).entries:
            start_session("Guard", participants=[{"name": "Ana"}], root=root)
        add_activity("Guard", f"About the {kind}", asks=[{"target": name, "attribute": _attribute(kind)}], root=root)
        return record_answer("Guard", f"About the {kind}", said, by="Ana", rationale="Because.", root=root)[0], said
    return provenance.add_entry(entry, said, rationale="Because.", target=name, root=root)[0], said


PAIRS = [(e, k) for e in ENTRIES for k in KINDS]


def test_evidence_needs_a_claim_and_nothing_else_is_left_out() -> None:
    left_out = {(e, k) for e, k in PAIRS if not _takes(e, k)}
    assert {e for e, _ in left_out} == {"evidence", "contribution"}
    assert {k for _, k in left_out} == {k.name for k in TARGET_KINDS if not k.attributes}


@pytest.mark.parametrize(("entry", "kind"), [p for p in PAIRS if _takes(*p)])
def test_an_entry_goes_on_a_thing_of_every_kind(project, entry: str, kind: str) -> None:
    root, things = project
    name, target_id = things[kind]
    before = git.head_sha(root)

    made, said = _add(entry, kind, name, root)

    # It resolved to the thing, and is stored as its ID.
    assert made.target_id == target_id
    assert integrity.check_integrity(root=root).problems == []

    # It is in the thing's block, under its kind, and in the register naming the thing.
    block = pv.block(name, root=root)
    assert block.kind == kind
    assert [v.id for v in block.entries[entry]] == [made.id]
    assert said in "\n".join(pv.block_lines(block))
    listed = next(v for v in pv.register(entry, root=root) if v.id == made.id)
    assert listed.about == targets.name_of(target_id, root)

    # It is beside the thing in the report, in the block's own words.
    if kind not in NOT_IN_THE_REPORT:
        report = markdown.render(ProjectPaths(root), pack="audit", ai=False)
        beside = [part.split("\n## ")[0] for part in report.split("### What is recorded about ")[1:]]
        row = dict(pv.block_rows(block))
        heading = next(k.heading for k in ENTRY_KINDS if k.name == entry)
        assert any(f"**{md_escape(block.name)}**" in part and md_escape(row[heading]) in part
                   for part in beside), f"a {entry} about a {kind} isn't shown beside it in the report"

    # The diff shows it, and says what it is about.
    events = [e for e in diff_commits(root, before, git.head_sha(root)) if e.target_id == target_id]
    assert events, f"the diff doesn't show a {entry} about a {kind}"
    if target_id is not None:
        assert any(targets.name_of(target_id, root) in e.summary for e in events)


def test_every_kind_is_in_the_report_or_says_why_not(project) -> None:
    assert set(NOT_IN_THE_REPORT) <= set(KINDS)
    assert all(reason.strip() for reason in NOT_IN_THE_REPORT.values())


@pytest.mark.parametrize("kind", sorted(REMOVERS))
def test_what_describes_a_removed_thing_goes_and_what_was_argued_stays(project, kind: str) -> None:
    root, things = project
    name, target_id = things[kind]
    made = {entry: _add(entry, kind, name, root)[0] for entry in ENTRIES if _takes(entry, kind)}

    REMOVERS[kind](name, root)

    assert not targets.exists(target_id, root)
    left = {e.id for e in provenance.list_entries(root=root)}
    for entry, was in made.items():
        assert (was.id in left) == (entry != "evidence"), f"a {entry} about a removed {kind}"
    # What stays is history about something since removed, not an error.
    problems = integrity.check_integrity(root=root).problems
    assert [p for p in problems if p.severity != "info"] == []
    assert {p.kind for p in problems} == {"audit_target_removed"}
    assert targets.name_of(target_id, root) == f"{targets.target_kind(kind).words} since removed"


def test_every_kind_that_can_be_removed_has_its_remover() -> None:
    assert set(REMOVERS) <= set(KINDS)
