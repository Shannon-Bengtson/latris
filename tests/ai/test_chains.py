"""Tests for prompt chain definitions and chain runner."""

from __future__ import annotations

from pathlib import Path

import pytest

from latris.ai.chains import CHAIN_LIBRARY, get_chain, list_chains

# ---------- Chain library ----------


def test_chain_library_has_expected_chains():
    assert "draft-model" in CHAIN_LIBRARY
    assert "find-connections" in CHAIN_LIBRARY


def test_list_chains_returns_sorted():
    chains = list_chains()
    assert len(chains) == 2
    assert chains[0].name == "draft-model"
    assert chains[1].name == "find-connections"


def test_get_chain_valid():
    spec = get_chain("draft-model")
    assert spec.name == "draft-model"
    assert spec.step_count == 3
    assert spec.steps[0].prompt_name == "DraftConceptualModel"
    assert spec.steps[1].prompt_name == "GenerateAssumptions"
    assert spec.steps[2].prompt_name == "SuggestCitations"


def test_get_chain_invalid_raises():
    with pytest.raises(KeyError, match="unknown chain"):
        get_chain("nonexistent")


def test_find_connections_chain_structure():
    spec = get_chain("find-connections")
    assert spec.step_count == 2
    assert spec.steps[0].prompt_name == "FindNewConnections"
    assert spec.steps[1].prompt_name == "GenerateAssumptions"


# ---------- Input builders ----------


def test_draft_inputs_passthrough():
    from latris.ai.chains import _draft_inputs

    trigger = {"focus": "air quality", "candidate_count": 3}
    result = _draft_inputs(trigger, [])
    assert result == trigger


def _outcome(applied_ids: list[str], prompt_name: str = "DraftConceptualModel"):
    from latris.ai.call import CallOutcome

    return CallOutcome(
        prompt_name=prompt_name,
        model="test",
        interaction_id="int_123",
        adoption="approved",
        applied_ids=applied_ids,
        cost_usd=0.01,
        token_usage={},
    )


def test_assumptions_from_draft_uses_first_applied_node():
    from latris.ai.chains import _assumptions_from_draft
    from latris.schema.ids import new_id

    n1, n2, e1 = new_id("node"), new_id("node"), new_id("edge")
    result = _assumptions_from_draft({"focus": "test"}, [_outcome([n1, n2, e1])])
    assert result == {"target_id": n1}


def test_draft_follow_ups_skip_provenance_ids_to_reach_an_element():
    # A draft that reused an existing node lists that node's bound assumption first.
    from latris.ai.chains import _assumptions_from_draft, _citations_from_draft
    from latris.schema.ids import new_id

    assumption, node = new_id("assumption"), new_id("node")
    prior = [_outcome([assumption, node])]
    assert _assumptions_from_draft({"focus": "x"}, prior) == {"target_id": node}
    assert _citations_from_draft({}, prior) == {"target_id": node, "target_attribute": "description"}


def test_draft_follow_ups_fall_back_to_an_edge_when_no_node_was_created():
    from latris.ai.chains import _assumptions_from_draft
    from latris.schema.ids import new_id

    edge = new_id("edge")
    prior = [_outcome([new_id("assumption"), edge, "not-an-id"])]
    assert _assumptions_from_draft({"focus": "x"}, prior) == {"target_id": edge}


def test_citations_from_draft_with_nothing_applied_has_an_empty_target():
    from latris.ai.chains import _citations_from_draft

    assert _citations_from_draft({}, []) == {"target_id": "", "target_attribute": "description"}
    assert _citations_from_draft({}, [_outcome([])]) == {"target_id": "", "target_attribute": "description"}


def test_connections_follow_up_targets_the_first_new_edge():
    from latris.ai.chains import _assumptions_from_connections, _connections_inputs
    from latris.schema.ids import new_id

    trigger = {"focus": "x"}
    assert _connections_inputs(trigger, []) == trigger
    e1, e2 = new_id("edge"), new_id("edge")
    prior = [_outcome([new_id("assumption"), e1, e2], "FindNewConnections")]
    assert _assumptions_from_connections(trigger, prior) == {"target_id": e1}
    assert _assumptions_from_connections(trigger, []) == {"target_id": ""}


def test_every_chain_step_names_a_prompt_in_the_library():
    from latris.ai.chains import list_chains
    from latris.ai.prompts import PROMPT_LIBRARY

    for chain in list_chains():
        assert chain.step_count == len(chain.steps) > 0
        for step in chain.steps:
            assert step.prompt_name in PROMPT_LIBRARY, (chain.name, step.prompt_name)


def test_assumptions_from_draft_fallback_on_empty():
    from latris.ai.chains import _assumptions_from_draft

    result = _assumptions_from_draft({"focus": "water quality"}, [])
    assert result == {"target_id": "water quality"}


# ---------- Chains in progress (operations/ai_chains.py) ----------


@pytest.fixture
def chain_project(tmp_path: Path, git_identity, monkeypatch):
    from latris.ai.adapters.base import ChatResult
    from latris.ai.adapters.mock_adapter import MockAdapter
    from latris.ai.proposals import DraftEdge, DraftEntity, DraftFraming, DraftModelProposal
    from latris.operations.init import init_project

    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    root = tmp_path / "proj"
    init_project(root, statement="Test question")
    framing = DraftFraming(name="F1", rationale="test", entities=[DraftEntity(label="Rain"), DraftEntity(label="Mud")],
                           edges=[DraftEdge(from_label="Rain", to_label="Mud")])
    MockAdapter.shared().register_default(
        response_cls=DraftModelProposal,
        result=ChatResult(parsed=DraftModelProposal(framings=[framing]), raw="{}", model_id="test-model"),
    )
    yield root
    MockAdapter.shared().clear()


def test_a_chain_is_kept_between_steps_and_stops_when_aborted(chain_project: Path):
    from latris.ai.interactions import get_interaction
    from latris.operations import ai_chains

    session, called = ai_chains.start("draft-model", {"focus": "test phenomenon"}, root=chain_project)
    assert (session.status, session.current_step, session.total_steps) == ("active", 0, 3)
    assert called is not None and (called.prompt_name, called.adoption) == ("DraftConceptualModel", "pending")

    again = ai_chains.get_session(session.id, root=chain_project)  # read back from the cache, as a new command would
    assert again.steps[0].interaction_id == called.interaction_id

    aborted = ai_chains.abort(session.id, root=chain_project)
    assert aborted.status == "aborted"
    assert get_interaction(called.interaction_id, root=chain_project).adoption == "pending"  # still for ai apply
    with pytest.raises(ValueError, match="aborted"):
        ai_chains.advance(session.id, root=chain_project)


def test_advancing_applies_the_step_and_feeds_the_next(chain_project: Path, monkeypatch):
    from latris.ai.adapters.base import ChatResult
    from latris.ai.adapters.mock_adapter import MockAdapter
    from latris.ai.proposals import AssumptionsProposal
    from latris.operations import ai_chains

    MockAdapter.shared().register_default(
        response_cls=AssumptionsProposal,
        result=ChatResult(parsed=AssumptionsProposal(target_id="x", assumptions=[]), raw="{}", model_id="test-model"),
    )
    session, _ = ai_chains.start("draft-model", {"focus": "mud"}, root=chain_project)
    session, called = ai_chains.advance(session.id, selected_index=0, root=chain_project)
    first = session.steps[0]
    assert first.adoption == "approved" and first.applied_ids  # the framing's factors and link were written
    assert called is not None and called.prompt_name == "GenerateAssumptions"
    assert session.current_step == 1


def test_a_step_with_nothing_to_target_is_skipped(chain_project: Path):
    from latris.operations import ai_chains

    session, _ = ai_chains.start("draft-model", {"focus": ""}, root=chain_project)
    session, called = ai_chains.reject_step(session.id, rationale="wrong-scope", root=chain_project)
    # Nothing was applied, so neither later step has a target: both are skipped and the chain ends.
    assert [s.adoption for s in session.steps] == ["rejected", "skipped", "skipped"]
    assert called is None and session.status == "completed"


def test_an_unknown_chain_session_is_not_found(chain_project: Path):
    from latris.operations import ai_chains
    from latris.operations.errors import NotFoundError

    with pytest.raises(NotFoundError, match="no prompt chain"):
        ai_chains.get_session("chain_NONEXISTENT", root=chain_project)
