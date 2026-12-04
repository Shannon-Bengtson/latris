"""What an applied AI proposal creates says which call made it.

Whoever's session applies it (a person approving in the app, a person running the CLI), each thing
the proposal creates is ``origin: ai-proposed`` with ``source_id`` the call's ID, and an entry also
names the model as its ``agent``. Design: docs/engineering/PROVENANCE.md → "Provenance fields".
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from typer.testing import CliRunner

import latris
from latris.ai import interactions as inter_ops
from latris.ai import proposals as proposal_module
from latris.ai.adapters.base import ChatResult
from latris.ai.adapters.mock_adapter import MockAdapter
from latris.cli.app import app
from latris.operations import nodes as node_ops
from latris.operations import provenance
from latris.operations import references as ref_ops
from latris.operations.init import init_project
from latris.repo.layout import ProjectPaths
from latris.schema import Assumption, Evidence, Question
from latris.schema.common import default_origin, default_provenance, produced_by


@pytest.fixture(autouse=True)
def _mock_mode(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    MockAdapter.reset_shared()
    yield
    MockAdapter.reset_shared()


@pytest.fixture
def project(tmp_path: Path, git_identity, monkeypatch):
    root = tmp_path / "demo"
    init_project(root, statement="Does X cause Y?")
    price, _ = node_ops.add_node("Price", kind="variable", root=root)
    monkeypatch.chdir(root)
    return root, price


def test_the_stamp_is_a_persons_unless_a_record_is_producing() -> None:
    assert default_provenance() == {"origin": "human-direct", "source_id": None}
    with produced_by("interaction_01A", agent="some-model"):
        assert default_provenance() == {"origin": "ai-proposed", "source_id": "interaction_01A"}
        with produced_by("analysis-run_01B", origin="data-derived"):
            assert default_provenance() == {"origin": "data-derived", "source_id": "analysis-run_01B"}
        assert default_origin() == "ai-proposed"
    assert default_provenance() == {"origin": "human-direct", "source_id": None}


def test_entries_an_ai_call_proposes_point_at_the_call(project) -> None:
    root, price = project
    MockAdapter.shared().register_default(
        response_cls=proposal_module.AttackResult,
        result=ChatResult(
            parsed=proposal_module.AttackResult(
                weakest_assumption="Price is set independently of demand.",
                argument="Retailers reprice weekly on sales.",
                affected_node_ids=[price.id],
                follow_up_question="How often is price reviewed?",
            ),
            raw="(raw)",
            model_id="claude-opus-4-6",
        ),
    )
    result = CliRunner().invoke(app, ["ai", "call", "attack", "--yes"])
    assert result.exit_code == 0, result.output

    (call,) = inter_ops.list_interactions(root=root)
    paths = ProjectPaths(root)
    (assumption,) = provenance.load_entries(paths, Assumption).entries
    (question,) = provenance.load_entries(paths, Question).entries
    for entry in (assumption, question):
        assert (entry.origin, entry.source_id) == ("ai-proposed", call.id)
        assert entry.agent == call.model_id
        assert entry.author.name == "Test Runner"  # the person stays responsible
        assert entry.id in call.proposal_ids
    # The reason is the argument as written: no tool name in front of it.
    assert assumption.rationale == "Retailers reprice weekly on sales."


def test_evidence_an_ai_call_attaches_points_at_the_call(project) -> None:
    root, price = project
    ref_ops.add_reference("existing2024", title="An existing ref", root=root)
    MockAdapter.shared().register_default(
        response_cls=proposal_module.CitationsProposal,
        result=ChatResult(
            parsed=proposal_module.CitationsProposal(
                new_references=[],
                evidence_links=[
                    proposal_module.EvidenceAttachment(
                        target_id=price.id, attribute="description", bibkey="existing2024", rationale="Defines it.",
                    ),
                ],
            ),
            raw="(raw)",
            model_id="claude-opus-4-6",
        ),
    )
    result = CliRunner().invoke(app, ["ai", "call", "suggest-citations", price.id, "description", "--yes"])
    assert result.exit_code == 0, result.output

    (call,) = inter_ops.list_interactions(root=root)
    (link,) = provenance.load_entries(ProjectPaths(root), Evidence).entries
    assert (link.origin, link.source_id, link.agent) == ("ai-proposed", call.id, call.model_id)
    assert link.checked is None


def test_what_a_person_adds_afterwards_is_their_own(project) -> None:
    root, _ = project
    with produced_by("interaction_01A", agent="some-model"):
        proposed, _ = node_ops.add_node("Demand", root=root)
    mine, _ = node_ops.add_node("Supply", root=root)
    assert (proposed.origin, proposed.source_id) == ("ai-proposed", "interaction_01A")
    assert (mine.origin, mine.source_id) == ("human-direct", None)


def test_a_proposal_is_applied_in_one_place() -> None:
    """``apply_proposal`` is the only caller of a proposal's ``apply(paths)``, so nothing an AI call
    proposed is written without the call's ID."""
    package = Path(latris.__file__).parent
    callers = []
    for path in sorted(package.rglob("*.py")):
        rel = path.relative_to(package).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "apply"
                and [a.id for a in node.args if isinstance(a, ast.Name)] == ["paths"]
            ):
                callers.append(rel)
    assert callers == ["ai/interactions.py"]
