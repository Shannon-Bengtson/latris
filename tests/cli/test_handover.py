"""Getting a model ready to hand over: checking sources, the handover list, and the docs that ship."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.cli.app import app
from latris.operations import build as build_ops
from latris.operations.gates import gate
from latris.operations.init import init_project
from latris.operations.project import update_selected_models
from latris.repo.layout import ProjectPaths
from latris.repo.yaml_io import load_model
from latris.schema import DecisionLog, EvidenceLog

SPEC = """
outcome: Departures
factors:
  - label: Workload
  - label: Burnout
  - label: Departures
links:
  - {from: Workload, to: Burnout, polarity: "+", sources: [smith2024]}
  - {from: Burnout, to: Departures, polarity: "+"}
  - {from: Departures, to: Workload, polarity: "+", confidence: by-definition}
sources:
  - {key: smith2024, title: Burnout among community volunteers}
findings:
  - {statement: Workload drives departures through burnout., category: dynamics}
decisions:
  - {statement: Left out paid staff., rationale: The program has none., target: Workload}
"""


@pytest.fixture
def project(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "vol"
    init_project(root, statement="Why do volunteers leave?")
    update_selected_models(["cld"], root=root)
    build_ops.build_from_spec(build_ops.load_spec(SPEC), root=root)
    monkeypatch.chdir(root)
    return root


def _kinds(root: Path) -> dict[str, int]:
    return {i.kind: i.count for i in gate("communicate", root=root).items}


def test_handover_lists_what_is_left(project: Path) -> None:
    kinds = _kinds(project)
    # The by-definition link needs no source; Burnout -> Departures does.
    assert kinds["unsourced_links"] == 1
    assert kinds["unchecked_citations"] == 1
    assert kinds["unapproved_findings"] == 1
    assert kinds["missing_prose"] == 1

    result = CliRunner().invoke(app, ["gate", "communicate"])
    assert result.exit_code == 1
    assert "interpret → communicate" in result.output and "Burnout → Departures" in result.output
    data = json.loads(CliRunner().invoke(app, ["--json", "gate", "communicate"]).output)
    assert data["result"]["ready"] is False


def test_a_person_can_check_a_citation_against_its_source(project: Path) -> None:
    result = CliRunner().invoke(app, [
        "evidence", "check", "Workload -> Burnout", "polarity", "smith2024", "supports",
        "--rationale", "Table 3: hours predict exhaustion.",
    ])
    assert result.exit_code == 0, result.output
    link = load_model(EvidenceLog, ProjectPaths(project).evidence_yaml).entries[0]
    assert link.support_verdict == "supports"
    assert link.origin == "human-direct"  # who attached it is unchanged
    assert "(checked by a person)" in (link.notes or "")
    assert "unchecked_citations" not in _kinds(project)

    bad = CliRunner().invoke(app, ["evidence", "check", "Workload -> Burnout", "polarity", "smith2024", "maybe",
                                   "-r", "x"])
    assert bad.exit_code == 2 and "supports" in bad.output


def test_links_resolve_by_name(project: Path) -> None:
    ok = CliRunner().invoke(app, ["attr", "set", "Burnout → Departures", "confidence", "low"])
    assert ok.exit_code == 0, ok.output
    missing = CliRunner().invoke(app, ["attr", "set", "Departures -> Burnout", "confidence", "low"])
    assert missing.exit_code != 0 and "no link from" in missing.output


def test_decisions_come_in_from_the_spec_and_travel_in_the_link(project: Path) -> None:
    from latris.operations.share_link import export_spec

    entries = load_model(DecisionLog, ProjectPaths(project).decisions_yaml).entries
    assert [d.statement for d in entries] == ["Left out paid staff."]
    _, spec = export_spec(root=project)
    assert spec.decisions[0].target == "Workload"


def test_spec_rejects_unknown_confidence_and_names_the_choices(project: Path) -> None:
    with pytest.raises(ValueError) as err:
        build_ops.load_spec('links:\n  - {from: A, to: B, confidence: moderate}\n')
    assert "by-definition" in str(err.value)


def test_docs_ship_with_the_package() -> None:
    result = CliRunner().invoke(app, ["docs"])
    assert result.exit_code == 0
    assert result.output.startswith("## For AI agents") and "latris build --spec" in result.output
    assert "# Latris" in CliRunner().invoke(app, ["docs", "llms"]).output
    assert CliRunner().invoke(app, ["docs", "nonsense"]).exit_code == 2


def test_init_speaks_json(tmp_path: Path, git_identity, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(app, ["--json", "init", "p", "-q", "Why?"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["result"]["question"] == "Why?"


def test_initialise_fills_claims_and_ai_findings_say_so(project: Path, monkeypatch) -> None:
    from latris.operations.findings import record_new_finding
    from latris.operations.interpret import initialise_sections

    store, _, _ = initialise_sections(root=project)
    assert store.sections and all(s.generation_state == "claims_only" for s in store.sections)
    assert any(s.claims for s in store.sections)

    monkeypatch.setenv("LATRIS_DEFAULT_ORIGIN", "ai-proposed")
    finding, _ = record_new_finding("Burnout matters.", "dynamics", "cld", root=project)
    assert (finding.origin, finding.source_type) == ("ai-proposed", "ai-interaction")


def test_maturity_accepts_link_names(project: Path) -> None:
    result = CliRunner().invoke(app, ["mature", "propose", "Workload -> Burnout"])
    assert result.exit_code == 0, result.output


CONTEXT_SPEC = """
context:
  background: The food bank lost a third of its volunteers since 2023.
  audience: The food bank's board
  boundary: Current volunteers only.
  intuition: Rostering changes pushed people out.
factors:
  - label: Rostering
sources:
  - {key: lee2022, title: Rostering and retention, url: "https://example.org/lee", extract: "Abstract: rigid rosters predicted exits."}
"""


def test_context_and_extracts_from_a_spec_reach_the_report(tmp_path: Path, git_identity, monkeypatch) -> None:
    from latris.exporters.markdown import render
    from latris.operations.share_link import export_spec
    from latris.schema import ReferenceLibrary

    root = tmp_path / "ctx"
    init_project(root, statement="Why do volunteers leave?")
    update_selected_models(["cld"], root=root)
    build_ops.build_from_spec(build_ops.load_spec(CONTEXT_SPEC), root=root)

    ref = load_model(ReferenceLibrary, ProjectPaths(root).references_yaml).entries[0]
    assert ref.source_snapshot.extract.startswith("Abstract:")
    md = render(ProjectPaths(root), model_type="cld", pack="client", ai=False)
    assert "**Prepared for:** The food bank's board" in md
    assert "**Background.** The food bank lost a third" in md
    assert "Rostering changes pushed people out." in md
    # Context travels in `latris link`, and so do extracts, so the copy can re-verify carried checks (#55).
    _, spec = export_spec(root=root)
    assert spec.context.audience == "The food bank's board"
    assert spec.sources[0].extract == ref.source_snapshot.extract
    assert spec.sources[0].extract_url == "https://example.org/lee"

    with pytest.raises(ValueError, match="extract needs"):
        build_ops.build_from_spec(build_ops.load_spec("sources:\n  - {key: x, title: X, extract: text}\n"),
                                  root=root)


def test_record_listings_speak_json(project: Path) -> None:
    findings = json.loads(CliRunner().invoke(app, ["--json", "finding", "list"]).output)["result"]["findings"]
    assert findings[0]["statement"] == "Workload drives departures through burnout."
    CliRunner().invoke(app, ["challenge", "add", "It may follow intent to leave.", "--target", "Burnout"])
    challenges = json.loads(CliRunner().invoke(app, ["--json", "challenge", "list"]).output)["result"]
    assert challenges[0]["statement"] == "It may follow intent to leave."
    shown = json.loads(CliRunner().invoke(app, ["--json", "project", "show"]).output)["result"]
    assert shown["statement"] == "Why do volunteers leave?"


def test_items_say_what_to_do_where_and_to_what(project: Path) -> None:
    from latris.operations.nodes import list_nodes

    items = {i.kind: i for i in gate("communicate", root=project).items}
    unsourced = items["unsourced_links"]
    assert unsourced.area == "links" and "`" not in unsourced.fix and "latris evidence add" in unsourced.command
    labels = {n.id: n.label for n in list_nodes(root=project)}
    assert len(unsourced.target_ids) == 1 and unsourced.target_ids[0] not in labels  # a link, not a factor
    assert items["unchecked_citations"].area == "links" and items["unchecked_citations"].target_ids
    assert items["unapproved_findings"].area == "findings"
    assert items["missing_prose"].area == "interpretation"
    assert all("`" not in i.fix for i in items.values())


def test_handover_route(project: Path) -> None:
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    client = TestClient(create_app(project_root=project))
    body = client.get("/api/gates", params={"stage": "communicate"}).json()
    assert body["ready"] is False
    item = next(i for i in body["items"] if i["kind"] == "unsourced_links")
    assert set(item) >= {"fix", "command", "area", "target_ids", "examples", "model_type"}


def test_choosing_a_model_type_with_a_reason_clears_its_item(project: Path) -> None:
    item = next(i for i in gate("communicate", root=project).items if i.kind == "missing_rationale")
    assert item.area == "approach" and "latris project choose" in item.command
    out = CliRunner().invoke(app, ["project", "choose", "cld", "--rationale", "Feedback between workload and departures."])
    assert out.exit_code == 0, out.output
    assert "missing_rationale" not in _kinds(project)


def test_a_description_that_contradicts_its_polarity_is_on_the_list(tmp_path: Path, git_identity) -> None:
    root = tmp_path / "vol"
    init_project(root, statement="Why do volunteers leave?")
    update_selected_models(["cld"], root=root)
    spec = """
factors:
  - label: Support
  - label: Stress
links:
  - {from: Support, to: Stress, polarity: "+", rationale: Peers help., description: Good support reduces stress.}
"""
    build_ops.build_from_spec(build_ops.load_spec(spec), root=root)
    item = next(i for i in gate("communicate", root=root).items if i.kind == "contradictions")
    assert item.count == 1 and item.area == "links" and len(item.target_ids) == 1
    assert item.examples == ["Support → Stress"]


def test_writing_every_section_clears_missing_prose(project: Path) -> None:
    from latris.operations.interpret import initialise_sections, update_prose

    store, _, _ = initialise_sections(root=project)
    assert _kinds(project)["missing_prose"] == len(store.sections)
    for section in store.sections:
        update_prose(section.id, "What the model says.", root=project)
    assert "missing_prose" not in _kinds(project)
