from __future__ import annotations

from pathlib import Path

import pytest

from latris.operations import datasets as data_ops
from latris.operations import evidence as evidence_ops
from latris.operations import nodes as node_ops
from latris.operations.init import init_project


@pytest.fixture
def project_with_dataset(tmp_path: Path, git_identity):
    root = tmp_path / "demo"
    init_project(root, statement="Q?")
    node, _ = node_ops.add_node("Temperature", root=root)

    # Create a minimal CSV for upload
    csv = tmp_path / "sample.csv"
    csv.write_text("temperature,rainfall\n20,100\n25,80\n", encoding="utf-8")
    ds, _ = data_ops.upload_dataset(csv, name="weather", root=root)

    return root, node, ds


def test_data_evidence_creates_and_commits(project_with_dataset) -> None:
    root, node, ds = project_with_dataset
    link, sha = evidence_ops.add_data_evidence(
        node.id,
        ds.id,
        column_names=["temperature"],
        statistic="distribution",
        value="mean=22.5",
        rationale="Column maps to concept",
        root=root,
    )
    assert link.target_id == node.id
    assert link.dataset_id == ds.id
    assert link.column_names == ["temperature"]
    assert link.statistic == "distribution"
    assert link.value == "mean=22.5"
    assert link.origin == "human-direct"
    assert link.rationale == "Column maps to concept"
    assert sha
    # It is an evidence entry, in the one evidence log, written by the one writer.
    from latris.operations.provenance import load_entries
    from latris.repo.project import require_project
    from latris.schema import Evidence

    assert isinstance(link, Evidence) and link.id.startswith("evidence_") and link.author.name == "Test Runner"
    assert [e.id for e in load_entries(require_project(root), Evidence).entries] == [link.id]


def test_data_evidence_rejects_unknown_dataset(project_with_dataset) -> None:
    root, node, _ = project_with_dataset
    with pytest.raises(ValueError, match="unknown dataset"):
        evidence_ops.add_data_evidence(node.id, "nonexistent_id", root=root)


def test_data_evidence_resolves_target_by_label(project_with_dataset) -> None:
    root, node, ds = project_with_dataset
    link, _ = evidence_ops.add_data_evidence(
        "Temperature",
        ds.id,
        root=root,
    )
    assert link.target_id == node.id


def test_data_evidence_model_level(project_with_dataset) -> None:
    root, _, ds = project_with_dataset
    link, _ = evidence_ops.add_data_evidence(
        None,
        ds.id,
        rationale="Dataset supports overall model",
        root=root,
    )
    assert link.target_id is None and link.attribute == "statement"
    assert link.dataset_id == ds.id


def test_it_reads_as_evidence_wherever_evidence_is_shown(project_with_dataset) -> None:
    from latris.exporters.markdown import render
    from latris.operations import provenance_view as pv
    from latris.repo.project import require_project

    root, node, ds = project_with_dataset
    evidence_ops.add_data_evidence(node.id, ds.id, column_names=["temperature"], statistic="distribution",
                                   value="mean=22.5", statement="Measured daily", root=root)
    block = pv.block("Temperature", root=root)
    lines = "\n".join(pv.block_lines(block))
    assert "data: weather, temperature, distribution mean=22.5" in lines and "Measured daily" in lines
    report = render(require_project(root))
    assert "### From the project's data" in report
    assert "- Temperature: data: weather, temperature, distribution mean=22.5" in report


def test_citation_readers_do_not_mistake_it_for_a_source(project_with_dataset) -> None:
    from latris.operations.checks.integrity import check_integrity
    from latris.operations.gates import gate
    from latris.operations.provenance import load_entries
    from latris.repo.project import require_project
    from latris.schema import Evidence

    root, node, ds = project_with_dataset
    evidence_ops.add_data_evidence(node.id, ds.id, root=root)
    log = load_entries(require_project(root), Evidence)
    assert log.citations == [] and len(log.from_data) == 1
    assert not [p for p in check_integrity(root=root).problems if p.severity == "error"]
    gate("communicate", root=root)  # reads citations; evidence from data has no source to look up


def test_removing_the_dataset_removes_the_evidence_that_cites_it(project_with_dataset) -> None:
    from latris.operations.checks.integrity import check_integrity
    from latris.operations.provenance import load_entries
    from latris.repo.project import require_project
    from latris.schema import Evidence

    root, node, ds = project_with_dataset
    evidence_ops.add_data_evidence(node.id, ds.id, root=root)
    data_ops.remove_dataset(ds.id, root=root)
    assert load_entries(require_project(root), Evidence).entries == []
    assert not [p for p in check_integrity(root=root).problems if p.severity == "error"]


def test_the_command_takes_a_dataset_in_place_of_a_source(project_with_dataset, monkeypatch) -> None:
    from typer.testing import CliRunner

    from latris.cli.app import app

    root, node, ds = project_with_dataset
    monkeypatch.chdir(root)
    run = CliRunner().invoke(app, ["evidence", "add", "Temperature", "existence", "--dataset", "weather",
                                   "--column", "temperature", "--statistic", "mean", "--value", "22.5"])
    assert run.exit_code == 0, run.output
    shown = CliRunner().invoke(app, ["provenance", "Temperature"])
    assert "data: weather, temperature, mean 22.5" in shown.output
    both = CliRunner().invoke(app, ["evidence", "add", "Temperature", "existence", "k", "--dataset", "weather"])
    assert both.exit_code != 0 and "not both" in both.output
    neither = CliRunner().invoke(app, ["evidence", "add", "Temperature", "existence"])
    assert neither.exit_code != 0 and "Name the source" in neither.output


def test_evidence_names_one_source_or_one_dataset() -> None:
    from pydantic import ValidationError

    from latris.schema import Evidence, HumanActor

    who = HumanActor(name="A", email="a@example.org")
    with pytest.raises(ValidationError, match="one source or one dataset"):
        Evidence(id="evidence_1", attribute="existence", author=who)
    with pytest.raises(ValidationError, match="one source or one dataset"):
        Evidence(id="evidence_1", attribute="existence", author=who, bibkey="k", dataset_id="dataset_1")
    with pytest.raises(ValidationError, match="belong to evidence from a dataset"):
        Evidence(id="evidence_1", attribute="existence", author=who, bibkey="k", statistic="pearson")
    held = Evidence(id="evidence_1", attribute="existence", author=who, dataset_id="dataset_1", column_names=["a"])
    assert held.from_dataset and Evidence.model_validate(held.model_dump(mode="json")) == held
