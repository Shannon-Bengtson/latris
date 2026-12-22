"""`latris interpret`: sections, claims and prose — flags, output modes and error paths."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from latris.ai.adapters.base import ChatResult
from latris.ai.adapters.mock_adapter import MockAdapter
from latris.ai.proposals import InterpretProseResult
from latris.cli.app import app
from latris.operations import edges as edge_ops
from latris.operations import nodes as node_ops
from latris.operations import view_attributes as view_attr_ops
from latris.operations.init import init_project
from latris.operations.interpret import load_interpretation
from latris.operations.project import update_selected_models

runner = CliRunner()


@pytest.fixture(autouse=True)
def _mock(monkeypatch):
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    MockAdapter.reset_shared()
    yield
    MockAdapter.reset_shared()


def _prose(text: str = "Generated prose.") -> None:
    MockAdapter.shared().register_default(
        response_cls=InterpretProseResult,
        result=ChatResult(
            parsed=InterpretProseResult(prose=text), raw="(mock)", model_id="mock-model", cost_usd=0.0012
        ),
    )


@pytest.fixture
def empty(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "empty"
    init_project(root, statement="Why?")
    update_selected_models(["cld"], root=root)
    monkeypatch.chdir(root)
    return root


@pytest.fixture
def loop(tmp_path: Path, git_identity, monkeypatch) -> Path:
    root = tmp_path / "loop"
    init_project(root, statement="Why are volunteers leaving?")
    update_selected_models(["cld"], root=root)
    w, _ = node_ops.add_node("Workload", kind="variable", root=root)
    b, _ = node_ops.add_node("Burnout", kind="state", root=root)
    for src, dst in ((w, b), (b, w)):
        e, _ = edge_ops.add_edge(src.id, dst.id, kind="causal", root=root)
        view_attr_ops.set_view_attribute(e.id, "cld", "polarity", "+", root=root)
    monkeypatch.chdir(root)
    assert runner.invoke(app, ["interpret", "initialise"]).exit_code == 0
    return root


def _first(root: Path):
    return load_interpretation(root=root).sections[0]


def test_nothing_initialised(empty: Path) -> None:
    out = runner.invoke(app, ["interpret", "list"]).output
    assert "no sections" in out
    result = runner.invoke(app, ["interpret", "show", "answer_to_question"])
    assert result.exit_code == 2
    assert "run `latris interpret initialise` first" in result.output
    result = runner.invoke(app, ["interpret", "generate-all"])
    assert result.exit_code == 0
    assert "no sections to generate" in result.output


def test_initialise_reports_skipped_types(empty: Path) -> None:
    result = runner.invoke(app, ["interpret", "initialise"])
    assert result.exit_code == 0, result.output
    assert "skipped" in result.output
    result = runner.invoke(app, ["--json", "interpret", "initialise"])
    payload = json.loads(result.output)["result"]
    assert payload["skipped"] and payload["skipped"][0]["model_type"] == "cld"


def test_initialise_and_list_as_json(loop: Path) -> None:
    result = runner.invoke(app, ["--json", "interpret", "initialise"])
    sections = json.loads(result.output)["result"]["sections"]
    assert sections and {"section_type", "title", "claims", "prose", "generation_state", "stale"} <= set(sections[0])
    listed = json.loads(runner.invoke(app, ["--json", "interpret", "list"]).output)["result"]["sections"]
    assert len(listed) == len(sections)
    out = runner.invoke(app, ["interpret", "list"]).output
    assert "claims=" in out and "prose=0c" in out


def test_show_and_set_prose(loop: Path) -> None:
    sec = _first(loop)
    out = runner.invoke(app, ["interpret", "show", sec.id]).output
    assert "Claims" in out and "Prose" in out and "(empty)" in out

    result = runner.invoke(app, ["interpret", "set-prose", sec.id, "My words.", "--by", "robot"])
    assert result.exit_code == 2
    assert "'robot' is not one of 'human', 'ai'" in result.output

    result = runner.invoke(app, ["interpret", "set-prose", sec.id, "My words."])
    assert result.exit_code == 0, result.output
    assert "wrote" in result.output
    shown = json.loads(runner.invoke(app, ["--json", "interpret", "show", sec.id]).output)["result"]
    assert shown["prose"] == "My words."


def test_set_prose_by_human_under_an_agent(loop: Path, monkeypatch) -> None:
    sec = _first(loop)
    monkeypatch.setenv("LATRIS_AGENT", "test-agent")
    result = runner.invoke(app, ["interpret", "set-prose", sec.id, "x", "--by", "human"])
    assert result.exit_code == 2
    assert "--confirmed-by-person" in result.output
    # Left unset, an agent's prose is recorded as AI-written and needs no confirmation.
    assert runner.invoke(app, ["interpret", "set-prose", sec.id, "x"]).exit_code == 0


def test_restore_prose(loop: Path, monkeypatch) -> None:
    sec = _first(loop)
    runner.invoke(app, ["interpret", "set-prose", sec.id, "First draft."])
    runner.invoke(app, ["interpret", "set-prose", sec.id, "Second draft."])
    from latris.cli import interpret_cmd

    interpret_cmd.console.width = 40  # a narrow terminal
    try:
        out = runner.invoke(app, ["interpret", "show", sec.id]).output
    finally:
        interpret_cmd.console._width = None  # back to the terminal's own width
    assert "Earlier versions" in out and "First draft." in out
    # Each earlier version is one line, however narrow the terminal (Rich wrapped it at 80 columns).
    assert any(line.strip().startswith("version_") and line.rstrip().endswith("First draft.") for line in out.splitlines())
    first = json.loads(runner.invoke(app, ["--json", "interpret", "show", sec.id]).output)["result"]["prose_versions"][0]

    monkeypatch.setenv("LATRIS_AGENT", "test-agent")  # choosing the text is a person's call
    refused = runner.invoke(app, ["interpret", "restore-prose", sec.id, first["version_id"]])
    assert refused.exit_code == 2 and "--confirmed-by-person" in refused.output
    monkeypatch.delenv("LATRIS_AGENT")

    result = runner.invoke(app, ["interpret", "restore-prose", sec.id, first["version_id"]])
    assert result.exit_code == 0, result.output
    assert f"to version {first['version_id']}" in result.output
    shown = json.loads(runner.invoke(app, ["--json", "interpret", "show", sec.id]).output)["result"]
    assert shown["prose"] == "First draft."
    assert len(shown["prose_versions"]) == 3 and shown["prose_versions"][-1]["restored_from"] == first["version_id"]


def test_show_unknown_section(loop: Path) -> None:
    result = runner.invoke(app, ["interpret", "show", "no_such_section"])
    assert result.exit_code == 2
    assert "no interpretation section" in result.output


def test_refresh_claims_all_and_one(loop: Path) -> None:
    sec = _first(loop)
    runner.invoke(app, ["interpret", "set-prose", sec.id, "Old prose."])
    # Change the model so the claims move under the prose.
    node_ops.add_node("Recognition", kind="variable", root=loop)
    result = runner.invoke(app, ["interpret", "refresh-claims"])
    assert result.exit_code == 0, result.output
    assert "refreshed" in result.output

    result = runner.invoke(app, ["interpret", "refresh-claims", "--section", sec.id])
    assert result.exit_code == 0, result.output
    assert f"refreshed {sec.section_type}" in result.output


def test_stale_prose_is_flagged(loop: Path) -> None:
    from latris.operations.interpret import update_prose

    sec = _first(loop)
    update_prose(sec.id, "Written against old claims.", source="human-edit", root=loop)
    store = load_interpretation(root=loop)
    target = next(s for s in store.sections if s.id == sec.id)
    if not target.claims:
        pytest.skip("this section has no claims to change")
    # Make the stored claims differ from those the prose was written against.
    from latris.repo.layout import ProjectPaths
    from latris.repo.yaml_io import dump_model

    target.claims = [*target.claims, "A new claim."]
    dump_model(store, ProjectPaths(loop).interpretation_yaml)
    assert "out of date" in runner.invoke(app, ["interpret", "show", sec.id]).output
    assert "(out of date)" in runner.invoke(app, ["interpret", "list"]).output


def test_generate_prose_and_all(loop: Path) -> None:
    _prose("AI wrote this.")
    sec = _first(loop)
    result = runner.invoke(app, ["interpret", "generate-prose", sec.id])
    assert result.exit_code == 0, result.output
    assert f"generated {sec.section_type}" in result.output
    assert "cost $0.0012" in result.output
    assert load_interpretation(root=loop).sections[0].prose == "AI wrote this."

    result = runner.invoke(app, ["interpret", "generate-all"])
    assert result.exit_code == 0, result.output
    n = len(load_interpretation(root=loop).sections)
    assert f"{n}/{n} sections" in result.output


def test_generate_all_reports_failures(loop: Path) -> None:
    # No mock response registered: every section's call fails, and the command says so.
    result = runner.invoke(app, ["interpret", "generate-all"])
    assert result.exit_code == 1
    assert "0/" in result.output


def _block_on_a_required_gap(root: Path, model_type: str) -> None:
    from latris.ai import config as ai_config
    from latris.operations.completeness import save_report
    from latris.repo.layout import ProjectPaths
    from latris.schema import CompletenessReport, MissingVariable

    paths = ProjectPaths(root)
    cfg = ai_config.load(paths)
    cfg.completeness_gate_blocking = True
    ai_config.save(paths, cfg)
    gap = MissingVariable(
        name="Rainfall", rationale="Required driver.", required_for=["answer"], severity="required", confidence="high"
    )
    save_report(CompletenessReport(model_type=model_type, entries=[gap]), subject="seed gap", root=root)


def test_generate_prose_applies_the_completeness_gate_like_the_server(loop: Path) -> None:
    """The CLI refuses where POST /api/interpret/generate-prose answers 409, and writes nothing."""
    from fastapi.testclient import TestClient

    from latris.server.app import create_app

    _prose("Should not be written.")
    sec = _first(loop)
    _block_on_a_required_gap(loop, sec.model_type)

    result = runner.invoke(app, ["interpret", "generate-prose", sec.id])
    assert result.exit_code != 0
    assert "The gate into interpret is closed" in result.output

    resp = TestClient(create_app(project_root=loop)).post(f"/api/interpret/sections/{sec.id}/generate-prose")
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert detail["error"] == "gate_blocked" and detail["stage"] == "interpret"
    assert [i["kind"] for i in detail["items"]] == ["missing_variables"]
    assert load_interpretation(root=loop).sections[0].prose != "Should not be written."


def test_the_ai_commands_take_no_yes_option(loop: Path) -> None:
    """``--yes`` did nothing on these two (#446): it is gone, so passing it is an unknown option."""
    sec = _first(loop)
    for command in (["interpret", "generate-prose", sec.id], ["interpret", "generate-all"]):
        for flag in ("--yes", "-y"):
            result = runner.invoke(app, [*command, flag])
            assert result.exit_code != 0, (command, flag)
            assert "No such option" in result.output, result.output
