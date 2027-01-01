"""`POST /api/data/drafts` with `combine` (#382): a proposal that replaces consecutive steps, with or without a
description; and no route of the server's own runs `data step combine` (the one a host's runner adds is
`test_step_combine_runner_routes.py`'s)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.server.app import create_app
from tests.operations.test_step_combine import build

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")


@pytest.fixture
def client(tmp_path: Path, git_identity, monkeypatch: pytest.MonkeyPatch):
    from latris.ai.adapters import MockAdapter
    from latris.ai.adapters.base import ChatResult
    from latris.ai.proposals import ProposedStep

    root = build(tmp_path)
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    MockAdapter.reset_shared()
    MockAdapter.shared().register_default(response_cls=ProposedStep, result=ChatResult(
        parsed=ProposedStep(template="set_cells", settings=["key=id", "edits=[{key: 2, column: team, value: blue, "
                                                            "rationale: x}]"], inputs=["table=people"], key=["id"],
                            rationale="One set_cells."),
        raw="(mock)", model_id="mock-model"))
    yield TestClient(create_app(project_root=root))
    MockAdapter.reset_shared()


def test_a_combined_proposal_needs_no_description_and_says_what_it_combines(client: TestClient) -> None:
    answer = client.post("/api/data/drafts", json={"recipe": "roster", "name": "fix2", "combine": ["fix1", "fix2"]})
    assert answer.status_code == 200, answer.text
    draft = answer.json()["result"]["draft"]
    assert draft["combines"] == ["fix1", "fix2"] and draft["tried"] is False and draft["identical"] is None
    assert draft["replaces"] is not None and draft["step"]["name"] == "fix2"


def test_without_combine_a_description_is_needed(client: TestClient) -> None:
    answer = client.post("/api/data/drafts", json={"recipe": "roster", "name": "other"})
    assert answer.status_code == 422 and "say what the step should do" in answer.text


def test_a_combined_proposal_takes_the_last_steps_name(client: TestClient) -> None:
    answer = client.post("/api/data/drafts", json={"recipe": "roster", "name": "fresh", "combine": ["fix1", "fix2"]})
    assert answer.status_code == 422 and "takes the name of the last of them" in answer.text


def test_no_route_combines_steps(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert not [p for p in paths if "combine" in p]
