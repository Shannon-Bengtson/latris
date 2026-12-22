"""Sources, datasets and results as things an entry can be about (``schema/targets.py``).

How each is named, that each stands on the ladder like everything else, and that an entry about a
result follows the analysis when it is run again. ``test_every_entry_every_target.py`` is the guard
that every kind of entry goes on every kind of target; this file is what is particular to these three.

Design: docs/engineering/PROVENANCE.md → "Targets" and "Results".
"""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.exporters import markdown
from latris.operations import analysis_results, maturity, provenance, targets
from latris.operations import provenance_view as pv
from latris.operations._resolve import ResolveError
from latris.operations.analysis_runs import iter_runs, record_run
from latris.operations.datasets import add_dataset, get_dataset, update_column_metadata
from latris.operations.init import init_project
from latris.operations.nodes import add_node
from latris.operations.references import add_reference, get_reference, update_reference
from latris.repo.layout import ProjectPaths
from latris.repo.project import require_project


@pytest.fixture
def project(tmp_path: Path, git_identity):
    root = tmp_path / "demo"
    init_project(root, statement="Why are nurses leaving?")
    add_node("Workload", root=root)
    source, _ = add_reference("smith2023", "Workload and burnout", authors=["Smith, J", "Lee, K"], year=2023, root=root)
    csv = tmp_path / "survey.csv"
    csv.write_text("hours,burnout\n40,2\n55,4\n70,\n", encoding="utf-8")
    dataset, _ = add_dataset(csv, name="Staff survey", description="Staff survey, 2023.", root=root)
    run, _ = record_run(purpose="other", algorithm="hand count", library_version="1", root=root)
    return root, source, dataset, run


# ── Naming one ──────────────────────────────────────────────────────────


def test_a_source_by_its_key_a_dataset_by_its_name_a_result_by_its_id(project) -> None:
    root, source, dataset, run = project
    assert targets.resolve("smith2023", root) == targets.Address("source", source.id)
    assert targets.resolve("staff SURVEY", root) == targets.Address("dataset", dataset.id)
    assert targets.resolve(dataset.id, root, attribute="description").attribute == "description"
    assert targets.resolve(run.id, root) == targets.Address("result", run.id)
    for thing in (source, dataset, run):  # enough of an ID's start names it, as for a factor
        assert targets.resolve(thing.id[:-6], root).target_id == thing.id
    with pytest.raises(ResolveError, match="nothing matches 'analysis-run_0000'"):
        targets.resolve("analysis-run_0000", root)


def test_names_for_a_reader(project) -> None:
    root, source, dataset, run = project
    assert targets.name_of(source.id, root) == "Smith & Lee 2023"  # never its key
    assert targets.name_of(dataset.id, root) == "Staff survey"
    assert targets.name_of(run.id, root).startswith("hand count, 20")
    assert targets.name_of("dataset_01ZZZZZZZZZZZZZZZZZZZZZZZZ", root) == "a dataset since removed"


def test_a_name_that_is_two_things_asks_which(project) -> None:
    root, _, dataset, _ = project
    factor, _ = add_node("Staff survey", root=root)
    with pytest.raises(ResolveError, match="names a factor and a dataset; say which: `factor:Staff survey` or "
                                           "`dataset:Staff survey`"):
        targets.resolve("Staff survey", root)
    assert targets.resolve("dataset:Staff survey", root).target_id == dataset.id
    assert targets.resolve("factor: Staff survey", root).target_id == factor.id
    with pytest.raises(ResolveError, match="nothing matches 'smith2023': not a dataset"):
        targets.resolve("dataset:smith2023", root)


def test_a_label_with_a_colon_is_still_a_label(project) -> None:
    root, *_ = project
    factor, _ = add_node("Result: staff leave", root=root)
    assert targets.resolve("Result: staff leave", root).target_id == factor.id


def test_an_attribute_a_source_or_a_result_does_not_have_is_refused(project) -> None:
    root, _, _, run = project
    with pytest.raises(ValueError, match="a source has no attribute 'polarity'. It can be: none"):
        targets.resolve("smith2023", root, attribute="polarity")
    with pytest.raises(ValueError, match="a result has no attribute"):
        targets.resolve(run.id, root, attribute="description")


# ── The block and the ladder ────────────────────────────────────────────


def test_each_carries_the_block_and_says_where_it_came_from(project, monkeypatch) -> None:
    root, source, dataset, run = project
    assert (source.origin, dataset.origin, run.origin) == ("human-direct", "human-direct", "computed")
    monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    by_agent, _ = add_reference("lee2024", "Hours and exhaustion", root=root)
    assert by_agent.origin == "ai-proposed"
    assert pv.block_lines(pv.block("lee2024", root=root)) == ["Hours and exhaustion    proposed by an AI"]
    assert pv.block_lines(pv.block(run.id, root=root))[0].endswith("    computed")


def test_a_person_checks_a_source_and_correcting_it_clears_the_check(project) -> None:
    root, *_ = project
    assert maturity.mark_checked("smith2023", root=root)[0] == "checked"
    assert get_reference("smith2023", root=root).checked.author.name == "Test Runner"
    assert "checked by Test Runner" in pv.block_lines(pv.block("smith2023", root=root))[0]
    update_reference("smith2023", year=2022, root=root)
    assert get_reference("smith2023", root=root).checked is None
    assert maturity.rung("smith2023", root=root) == "proposed"


def test_changing_a_dataset_clears_its_check_and_lapses_its_signoff(project) -> None:
    root, _, dataset, _ = project
    maturity.mark_checked("Staff survey", root=root)
    update_column_metadata(dataset.id, "hours", description="Contracted hours a week.", root=root)
    assert get_dataset(dataset.id, root=root).checked is None

    maturity.approve("Staff survey", role="Data owner", root=root)
    assert maturity.rung("Staff survey", root=root) == "signed-off"
    # The same columns and rows, one value changed: the dataset is its bytes as well as its description.
    changed = root.parent / "survey-changed.csv"
    changed.write_text("hours,burnout\n40,2\n55,4\n70,3\n", encoding="utf-8")
    add_dataset(changed, name="Staff survey", root=root)
    assert maturity.rung("Staff survey", root=root) == "proposed"
    signoff = pv.block("Staff survey", root=root).entries["signoff"][0]
    assert "given for an earlier state" in signoff.statement


def test_a_result_is_checked_like_anything_else(project) -> None:
    root, _, _, run = project
    assert maturity.mark_checked(run.id, root=root)[0] == "checked"
    assert next(r for r in iter_runs(root=root) if r.id == run.id).checked is not None
    assert maturity.propose(run.id, root=root)[0] == "proposed"


# ── An entry about a result follows the analysis ────────────────────────

SETTINGS = {"final_time": 10, "dt": 0.25, "saveper": 1, "method": "euler"}


def test_an_entry_about_a_result_is_shown_with_the_newest_run(sd_bathtub_root: Path) -> None:
    pytest.importorskip("scipy")
    from latris.operations import sd as sd_ops

    root = sd_bathtub_root
    _, first = sd_ops.record_simulation(sd_ops.simulate(**SETTINGS, root=root), root=root)
    question, _ = provenance.add_entry("question", "Why does the level overshoot?", target=first, root=root)
    assert question.target_id == first
    assert pv.block(first, root=root).entries["question"][0].note == ""

    # Run again on the same model: the entry is shown with the new run, and says which run it is about.
    _, second = sd_ops.record_simulation(sd_ops.simulate(**SETTINGS, root=root), root=root)
    carried = pv.block(second, root=root).entries["question"][0]
    assert (carried.id, carried.note) == (question.id, "about an earlier run")
    assert "Why does the level overshoot? (about an earlier run)" in "\n".join(pv.block_lines(pv.block(second, root=root)))
    # The entry still names the run it was written about, and that run's own block still has it.
    assert provenance.get_entry(question.id, root=root).target_id == first
    assert [v.id for v in pv.block(first, root=root).entries["question"]] == [question.id]

    # Change the model and run again: now the numbers differ from the ones the entry was written about.
    sd_ops.set_constant("Inflow Rate", 7, "liter/year", root=root)
    _, third = sd_ops.record_simulation(sd_ops.simulate(**SETTINGS, root=root), root=root)
    assert pv.block(third, root=root).entries["question"][0].note == (
        "about an earlier run; the numbers have changed since")
    assert pv.register("question", root=root)[0].note == "about an earlier run; the numbers have changed since"

    # The report shows it beside the result, for a reader too.
    for pack in ("audit", "client"):
        report = markdown.render(require_project(root), pack=pack, ai=False)
        beside = report.split("What is recorded about these results")[1].split("\n## ")[0]
        assert "- Questions: Why does the level overshoot? (about an earlier run; the numbers have changed since)" in beside
    shown = {r.run.id for r in analysis_results.report_results(root=root)}
    assert shown == {third}


def test_a_dataset_and_a_source_have_their_block_in_the_report(project) -> None:
    root, *_ = project
    provenance.add_entry("assumption", "Respondents are representative", rationale="Stratified sample.",
                         target="Staff survey", root=root)
    provenance.add_entry("challenge", "The sample is one hospital", target="smith2023", root=root)
    report = markdown.render(ProjectPaths(root), pack="audit", ai=False)
    datasets = report.split("### What is recorded about each dataset")[1].split("\n## ")[0]
    assert "**Staff survey** (written by a person)" in datasets
    assert "- Assumptions: Respondents are representative: Stratified sample." in datasets
    sources = report.split("### What is recorded about each source")[1].split("\n## ")[0]
    assert "**Smith & Lee 2023** (written by a person)" in sources
    assert "- Challenges: The sample is one hospital" in sources
