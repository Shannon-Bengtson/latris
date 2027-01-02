"""A draft that is already there is tried in place through a host's runner (#570; DATA.md → "A draft step",
"Where it runs"): the draft an AI wrote gets its run and stays the AI's, and no second draft is made. A fake
runner is registered through a host's hook, and the AI is mocked."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from latris.ai.adapters import MockAdapter
from latris.ai.adapters.base import ChatResult
from latris.ai.proposals import ProposedStep
from latris.operations import recipe_drafts, recipe_edit, recipes
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.server import app as app_module
from latris.server.recipe_runner import register_runner
from tests.operations.test_recipe_runner import build
from tests.testing.fake_runner import FakeRunner

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

RUNS = "/api/data/runs"
DRAFTS = "/api/data/drafts"
BUSY = "def busy(table, *, above=0):\n    return table[table['hours'] > above]\n"
HALVED = "def halved(table, *, by=2):\n    table['hours'] = table['hours'] / by\n    return table\n"
_runner: FakeRunner | None = None


def register(app: FastAPI) -> None:
    assert _runner is not None
    register_runner(app, _runner)


@pytest.fixture(autouse=True)
def _ai_mock_mode(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LATRIS_AI_MOCK", "1")
    MockAdapter.reset_shared()
    yield
    MockAdapter.reset_shared()


@pytest.fixture
def root(tmp_path: Path, git_identity) -> Path:
    return build(tmp_path)


@pytest.fixture
def runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeRunner:
    global _runner
    monkeypatch.setattr("importlib.metadata.entry_points", lambda *, group: [])
    monkeypatch.setenv("LATRIS_SERVER_PLUGINS", f"{__name__}:register")
    _runner = FakeRunner(tmp_path / "sandbox")
    return _runner


@pytest.fixture
def client(root: Path, runner: FakeRunner) -> TestClient:
    return TestClient(app_module.create_app(project_root=root), raise_server_exceptions=False)


def _answer(**fields) -> None:
    MockAdapter.shared().register_default(
        response_cls=ProposedStep,
        result=ChatResult(parsed=ProposedStep(**fields), raw="(mock)", model_id="mock-model"))


def _proposed(client: TestClient, name: str = "busy", **fields) -> dict:
    """The draft `POST /api/data/drafts` answers with: an AI's, which nothing has run."""
    _answer(**(fields or {"function": "busy", "code": BUSY, "inputs": ["table=capped"], "settings": ["above=56"],
                          "key": ["id"]}))
    answer = client.post(DRAFTS, json={"recipe": "weekly", "name": name, "description": "Keep the long hours."})
    assert answer.status_code == 200, answer.text
    return answer.json()["result"]


def _finished(client: TestClient, runner: FakeRunner, started) -> dict:
    assert started.status_code == 200, started.text
    run = started.json()
    assert (run["kind"], run["state"], run["tried"]) == ("try", "queued", None)
    runner.start(run["run_id"])
    runner.finish(run["run_id"])
    return client.get(f"{RUNS}/{run['run_id']}").json()


def _listed(client: TestClient) -> list[str]:
    return [d["id"] for d in client.get(DRAFTS).json()]


def test_with_no_runner_there_is_no_route_that_tries_a_draft(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("importlib.metadata.entry_points", lambda *, group: [])
    client = TestClient(app_module.create_app(project_root=root))
    assert f"{DRAFTS}/{{draft}}/try" not in client.get("/openapi.json").json()["paths"]
    assert client.post(f"{DRAFTS}/draft_01J0000000000000000000DRAF/try").status_code in (404, 405)


def test_the_route_says_what_it_answers(client: TestClient) -> None:
    route = client.get("/openapi.json").json()["paths"][f"{DRAFTS}/{{draft}}/try"]["post"]
    assert route["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/HostedRun")
    assert route["x-latris-place"] == "data"


def test_an_ai_s_draft_is_tried_in_place_and_the_step_kept_is_still_the_ai_s(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    draft = _proposed(client)["draft"]
    head = git.head_sha(root)  # after the proposal, which records the AI's call
    before = recipe_drafts.find_draft(ProjectPaths(root), draft["id"])
    assert draft["tried"] is False and draft["origin"] == "ai-proposed" and before.step.source_id
    assert _listed(client) == [draft["id"]]

    started = client.post(f"{DRAFTS}/{draft['id']}/try")
    assert _listed(client) == [draft["id"]]  # one draft while the run waits, untried as it was
    assert client.get(DRAFTS).json()[0]["tried"] is False
    done = _finished(client, runner, started)
    assert done["state"] == "finished" and done["error"] is None and done["isolated"] is True
    tried = done["tried"]
    assert tried["draft"]["id"] == draft["id"] and tried["draft"]["tried"] is True
    assert tried["draft"]["succeeded"] is True and tried["draft"]["rows"] == 1 and tried["draft"]["origin"] == "ai-proposed"
    assert tried["ran"] == ["long", "capped"] and tried["view"] is not None
    assert _listed(client) == [draft["id"]]  # one draft throughout
    after = recipe_drafts.find_draft(ProjectPaths(root), draft["id"])
    assert after.step == before.step  # origin, source_id and the rest as the AI wrote them
    assert (after.copied, after.written) == (before.copied, before.written) and after.run is not None
    assert recipes.list_runs(root=root) == [] and git.head_sha(root) == head  # a try records nothing

    kept = client.post(f"{DRAFTS}/{draft['id']}/keep")
    assert kept.status_code == 200, kept.text
    step = recipe_edit._step(recipes.get_recipe("weekly", root), "busy")
    assert step.origin == "ai-proposed" and step.source_id == before.step.source_id
    message = git.run_git(["log", "-1", "--format=%B", kept.json()["commit_sha"]], cwd=root).stdout
    assert "Provenance: ai-proposed" in message
    assert git.run_git(["ls-files", "data/steps/busy.py"], cwd=root).stdout.strip() == "data/steps/busy.py"
    assert _listed(client) == []


def test_a_draft_is_found_by_a_prefix_of_its_id_and_takes_how_much_its_view_shows(
    client: TestClient, runner: FakeRunner,
) -> None:
    draft = _proposed(client)["draft"]
    done = _finished(client, runner, client.post(f"{DRAFTS}/{draft['id'][:12]}/try", json={"sample": 0}))
    assert done["tried"]["draft"]["id"] == draft["id"]
    assert client.post(f"{DRAFTS}/{draft['id']}/try", json={"sample": -1}).status_code == 422
    assert client.post(f"{DRAFTS}/{draft['id']}/try", json={"run": "steps/mine.py:keep"}).status_code == 422
    assert len(runner.requests) == 1  # the step is the draft's own: nothing else is taken


def test_a_failed_try_leaves_the_draft_whole_and_it_can_be_tried_again(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    draft = _proposed(client, "sorted", template="sort_rows", settings=["by=[nowhere]"], inputs=["table=capped"])["draft"]
    copy = ProjectPaths(root).data_steps_dir / "sort_rows.py"
    done = _finished(client, runner, client.post(f"{DRAFTS}/{draft['id']}/try"))
    assert done["state"] == "finished" and done["tried"]["draft"]["succeeded"] is False  # no column 'nowhere'
    assert done["tried"]["draft"]["id"] == draft["id"] and copy.is_file()
    assert client.post(f"{DRAFTS}/{draft['id']}/keep").status_code == 422
    again = _finished(client, runner, client.post(f"{DRAFTS}/{draft['id']}/try"))
    assert again["tried"]["draft"]["id"] == draft["id"] and _listed(client) == [draft["id"]]
    # A run the runner couldn't carry out takes nothing of the draft's either.
    started = client.post(f"{DRAFTS}/{draft['id']}/try").json()
    runner.inputs[started["run_id"]] = {fp: b"other" for fp in runner.inputs[started["run_id"]]}
    runner.start(started["run_id"])
    runner.finish(started["run_id"])
    assert client.get(f"{RUNS}/{started['run_id']}").json()["state"] == "failed"
    assert _listed(client) == [draft["id"]] and copy.is_file()


def test_a_draft_whose_basis_changed_is_refused_and_discarded(client: TestClient, root: Path, runner: FakeRunner) -> None:
    draft = _proposed(client)["draft"]
    recipe_edit.add_step("weekly", "other", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    refused = client.post(f"{DRAFTS}/{draft['id']}/try")
    assert refused.status_code == 422 and "has changed since, so it is discarded" in refused.json()["detail"]
    assert _listed(client) == [] and runner.requests == {}
    assert not (ProjectPaths(root).data_steps_dir / "busy.py").exists()  # the AI's unedited code went with it
    assert client.post(f"{DRAFTS}/{draft['id']}/try").status_code == 404
    assert client.post(f"{DRAFTS}/weekly/try").status_code == 422  # not a draft's ID


def test_a_combined_draft_is_refused(client: TestClient, runner: FakeRunner) -> None:
    _answer(function="both", code="def both(table, *, above=0, most):\n    return table\n",
            inputs=["table=roster"], settings=["above=45", "most=58"], key=["id"])
    answer = client.post(DRAFTS, json={"recipe": "weekly", "name": "capped", "combine": ["long", "capped"]})
    assert answer.status_code == 200, answer.text
    draft = answer.json()["result"]["draft"]
    assert draft["combines"] == ["long", "capped"]
    refused = client.post(f"{DRAFTS}/{draft['id']}/try")
    assert refused.status_code == 422 and "latris data step combine weekly long capped --run" in refused.json()["detail"]
    assert runner.requests == {} and _listed(client) == [draft["id"]]


def test_a_draft_that_changes_or_goes_while_it_runs_gets_no_run(client: TestClient, root: Path, runner: FakeRunner) -> None:
    draft = _proposed(client)["draft"]
    started = client.post(f"{DRAFTS}/{draft['id']}/try")
    assert client.delete(f"{DRAFTS}/{draft['id']}").status_code == 200
    done = _finished(client, runner, started)
    assert done["state"] == "failed" and "kept or discarded while it ran" in done["error"] and done["tried"] is None
    assert _listed(client) == []  # the run doesn't bring a discarded draft back

    second = _proposed(client, "busier")["draft"]
    started = client.post(f"{DRAFTS}/{second['id']}/try")
    recipe_edit.add_step("weekly", "other", run="steps/mine.py:keep", inputs={"table": "roster"}, root=root)
    done = _finished(client, runner, started)
    assert done["state"] == "failed" and "changed while it ran" in done["error"]


def test_a_draft_whose_code_was_sent_with_a_try_is_tried_again_with_that_code(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    first = _finished(client, runner, client.post("/api/data/recipes/weekly/steps/halved/try", json={
        "run": "steps/halve.py:halved", "inputs": ["table=capped"], "key": ["id"],
        "code": {"file": "steps/halve.py", "text": HALVED}}))
    draft = first["tried"]["draft"]
    file = ProjectPaths(root).data_steps_dir / "halve.py"
    assert draft["succeeded"] is True and not file.exists()
    started = client.post(f"{DRAFTS}/{draft['id']}/try")
    assert started.status_code == 200, started.text
    assert runner.requests[started.json()["run_id"]].code["steps/halve.py"] == HALVED
    again = _finished(client, runner, started)
    assert again["state"] == "finished" and again["tried"]["draft"]["id"] == draft["id"]
    assert again["tried"]["draft"]["output"] == draft["output"] and not file.exists()
    assert _listed(client) == [draft["id"]]
    assert client.post(f"{DRAFTS}/{draft['id']}/keep").status_code == 200 and file.read_text(encoding="utf-8") == HALVED


def test_the_draft_s_code_never_runs_in_the_server(client: TestClient, runner: FakeRunner, monkeypatch) -> None:
    draft = _proposed(client)["draft"]

    def never(*args, **kwargs):
        raise AssertionError("a route ran a step in the server's own process")

    monkeypatch.setattr(recipes, "_run_step", never)
    monkeypatch.setattr(recipes, "_step_code", never)
    started = client.post(f"{DRAFTS}/{draft['id']}/try")
    assert started.status_code == 200 and client.get(f"{RUNS}/{started.json()['run_id']}").json()["state"] == "queued"
