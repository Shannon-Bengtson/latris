"""The routes that run a recipe exist only when a host supplies a runner (#397; DATA.md → "Where it runs").
A fake runner is registered by a test plugin, through the same hook a host uses."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from latris.operations import recipe_drafts, recipes
from latris.repo import git, store
from latris.server import app as app_module
from latris.server.recipe_runner import register_runner
from tests.operations.test_recipe_runner import build, tables_stored
from tests.testing.fake_runner import FakeRunner

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

RUNS = "/api/data/runs"
_runner: FakeRunner | None = None  # the runner the plugin below registers


def register(app: FastAPI) -> None:
    """The test plugin: what a host's plugin does."""
    assert _runner is not None
    register_runner(app, _runner)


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


def _data_paths(client: TestClient) -> set[str]:
    return {p for p in client.get("/openapi.json").json()["paths"] if p.startswith("/api/data")}


def test_with_no_runner_there_is_no_route_that_runs_step_code(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("importlib.metadata.entry_points", lambda *, group: [])
    client = TestClient(app_module.create_app(project_root=root))
    assert not [p for p in _data_paths(client) if "run" in p.split("/") or "runs" in p.split("/") or p.endswith("/try")]
    assert client.post("/api/data/recipes/weekly/run").status_code in (404, 405)
    assert client.post("/api/data/recipes/weekly/steps/tighter/try", json={}).status_code in (404, 405)
    assert client.get(f"{RUNS}/run-1").status_code == 404
    assert client.post(f"{RUNS}/run-1/cancel").status_code in (404, 405)
    assert recipes.list_runs(root=root) == []


def test_with_a_runner_the_routes_exist_and_say_what_they_answer(client: TestClient) -> None:
    described = client.get("/openapi.json").json()
    assert {"/api/data/recipes/{recipe}/run", "/api/data/recipes/{recipe}/steps/{name}/try",
            "/api/data/runs/{run_id}", "/api/data/runs/{run_id}/cancel"} <= set(described["paths"])
    for path, method in (("/api/data/recipes/{recipe}/run", "post"), ("/api/data/runs/{run_id}", "get")):
        route = described["paths"][path][method]
        assert route["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/HostedRun")
        assert route["x-latris-place"] == "data"


def test_a_second_runner_is_refused(root: Path, runner: FakeRunner) -> None:
    app = app_module.create_app(project_root=root)
    with pytest.raises(RuntimeError, match="already has a runner"):
        register_runner(app, runner)


def test_a_run_goes_queued_running_finished_and_is_stored_marked_isolated(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    head = git.head_sha(root)
    started = client.post("/api/data/recipes/weekly/run")
    assert started.status_code == 200, started.text
    run = started.json()
    run_id = run["run_id"]
    assert (run["state"], run["place"], run["kind"], run["recipe"]) == ("queued", 1, "run", "weekly")
    assert run["result"] is None and run["tried"] is None
    assert recipes.list_runs(root=root) == []  # nothing ran here, and nothing has run yet

    runner.start(run_id)
    at = client.get(f"{RUNS}/{run_id}").json()
    assert (at["state"], at["step"], at["place"], at["result"]) == ("running", "long", None, None)

    runner.finish(run_id)
    done = client.get(f"{RUNS}/{run_id}").json()
    assert done["state"] == "finished" and done["isolated"] is True and done["error"] is None
    result = done["result"]
    assert result["recipe"] == "weekly" and result["succeeded"] is True and result["reused"] == []
    assert [s["step"] for s in result["steps"]] == ["long", "capped"] and all(s["isolated"] for s in result["steps"])
    records = recipes.list_runs(root=root)
    assert [r.id for r in records] == [s["id"] for s in result["steps"]] and all(r.isolated for r in records)
    assert result["outputs"] == {"capped": records[1].output} and store.has(root, records[1].stored_as)
    assert git.head_sha(root) != head
    # Asking again changes nothing: the run was recorded once.
    assert client.get(f"{RUNS}/{run_id}").json() == done and len(recipes.list_runs(root=root)) == 2
    assert client.post(f"{RUNS}/{run_id}/cancel").json() == done


def test_one_output_can_be_asked_for_and_a_wrong_one_is_refused(client: TestClient, runner: FakeRunner) -> None:
    assert client.post("/api/data/recipes/weekly/run", json={"output": "capped"}).status_code == 200
    refused = client.post("/api/data/recipes/weekly/run", json={"output": "long"})
    assert refused.status_code == 422 and "isn't an output" in refused.json()["detail"]
    assert client.post("/api/data/recipes/nothing/run").status_code == 404
    assert len(runner.requests) == 1


def test_an_output_whose_fingerprint_does_not_match_its_bytes_is_refused(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    def corrupt(results):
        runner.corrupt = set(results.outputs.values())
        return results

    runner.change = corrupt
    head = git.head_sha(root)
    run_id = client.post("/api/data/recipes/weekly/run").json()["run_id"]
    runner.start(run_id)
    runner.finish(run_id)
    answer = client.get(f"{RUNS}/{run_id}")
    assert answer.status_code == 200
    done = answer.json()
    assert done["state"] == "failed" and done["result"] is None
    assert "refused" in done["error"] and "bytes don't match their fingerprint" in done["error"]
    assert recipes.list_runs(root=root) == [] and tables_stored(root) == 0 and git.head_sha(root) == head


def test_an_undeclared_output_is_dropped(client: TestClient, root: Path, runner: FakeRunner) -> None:
    runner.change = lambda results: results.model_copy(
        update={"outputs": {**results.outputs, "long": results.steps[0].stored_as}})
    run_id = client.post("/api/data/recipes/weekly/run").json()["run_id"]
    runner.start(run_id)
    runner.finish(run_id)
    done = client.get(f"{RUNS}/{run_id}").json()
    assert done["state"] == "finished"
    long, capped = done["result"]["steps"]
    assert long["stored_as"] is None and capped["stored_as"] is not None
    assert tables_stored(root) == 1 and runner.asked_for == [capped["stored_as"]]


def test_a_runner_that_fails_gives_the_route_an_error_not_a_crash(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    runner.broken = "the box is unplugged"
    refused = client.post("/api/data/recipes/weekly/run")
    assert refused.status_code == 502
    assert refused.json()["error"] == "runner_error" and "unplugged" in refused.json()["detail"]
    runner.broken = None
    run_id = client.post("/api/data/recipes/weekly/run").json()["run_id"]
    runner.start(run_id)
    runner.finish(run_id)
    runner.broken = "gone"
    for answer in (client.get(f"{RUNS}/{run_id}"), client.post(f"{RUNS}/{run_id}/cancel")):
        assert answer.status_code == 502 and answer.json()["error"] == "runner_error"
    assert recipes.list_runs(root=root) == []
    runner.broken = None  # it comes back: the run is still there to take
    assert client.get(f"{RUNS}/{run_id}").json()["state"] == "finished"
    assert client.get(f"{RUNS}/run-99").status_code == 404
    assert client.get(f"{RUNS}/..%2Fx").status_code == 404


def test_a_state_of_another_run_is_a_runner_error_and_the_run_stays_to_take(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    from latris.schema.hosted_runs import RunState

    run_id = client.post("/api/data/recipes/weekly/run").json()["run_id"]
    other = RunState(run_id="run-9", state="failed", error="not this one")
    real_state, real_cancel = runner.state, runner.cancel
    runner.state = lambda _run_id: other  # type: ignore[method-assign]
    runner.cancel = lambda _run_id: other  # type: ignore[method-assign]
    for answer in (client.get(f"{RUNS}/{run_id}"), client.post(f"{RUNS}/{run_id}/cancel")):
        assert answer.status_code == 502 and answer.json()["error"] == "runner_error"
        assert "answered about run 'run-9'" in answer.json()["detail"]
    runner.state, runner.cancel = real_state, real_cancel  # type: ignore[method-assign]
    runner.start(run_id)
    runner.finish(run_id)
    assert client.get(f"{RUNS}/{run_id}").json()["state"] == "finished"
    assert len(recipes.list_runs(root=root)) == 2


def test_a_run_the_runner_says_failed_is_a_failed_run_with_its_reason(client: TestClient, runner: FakeRunner) -> None:
    run_id = client.post("/api/data/recipes/weekly/run").json()["run_id"]
    runner.inputs[run_id] = {fingerprint: b"other" for fingerprint in runner.inputs[run_id]}
    runner.start(run_id)
    runner.finish(run_id)
    failed = client.get(f"{RUNS}/{run_id}").json()
    assert failed["state"] == "failed" and "aren't its fingerprint's" in failed["error"]


def test_cancelling_a_queued_run_stops_it(client: TestClient, root: Path, runner: FakeRunner) -> None:
    first = client.post("/api/data/recipes/weekly/run").json()["run_id"]
    second = client.post("/api/data/recipes/weekly/run").json()
    assert second["place"] == 2
    stopped = client.post(f"{RUNS}/{second['run_id']}/cancel")
    assert stopped.status_code == 200 and stopped.json()["state"] == "cancelled"
    runner.start(first)
    runner.finish(first)
    runner.finish(second["run_id"])  # the runner going on regardless changes nothing here
    assert client.get(f"{RUNS}/{second['run_id']}").json()["state"] == "cancelled"
    assert client.get(f"{RUNS}/{first}").json()["state"] == "finished"
    assert {r.step for r in recipes.list_runs(root=root)} == {"long", "capped"} and len(recipes.list_runs(root=root)) == 2


def test_trying_a_draft_step_answers_as_the_command_does_and_records_nothing(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    head = git.head_sha(root)
    started = client.post("/api/data/recipes/weekly/steps/tighter/try", json={
        "run": "steps/mine.py:capped", "inputs": ["table=long"], "settings": ["most=50"], "key": ["id"]})
    assert started.status_code == 200, started.text
    run = started.json()
    assert (run["kind"], run["state"], run["tried"]) == ("try", "queued", None)
    runner.start(run["run_id"])
    runner.finish(run["run_id"])
    done = client.get(f"{RUNS}/{run['run_id']}").json()
    assert done["state"] == "finished" and done["result"] is None and done["isolated"] is True
    tried = done["tried"]
    assert tried["ran"] == ["long"] and tried["reused"] == []
    assert tried["draft"]["succeeded"] is True and tried["draft"]["rows"] == 2 and tried["draft"]["step"]["name"] == "tighter"
    assert tried["view"]["comparison"] == "change" and tried["view"]["change"]["cells_changed"] == 2
    assert recipes.list_runs(root=root) == [] and git.head_sha(root) == head
    assert [d.id for d in recipe_drafts.list_drafts(root=root)] == [tried["draft"]["id"]]
    # The draft is one the other draft routes know.
    assert [d["id"] for d in client.get("/api/data/drafts").json()] == [tried["draft"]["id"]]
    bad = client.post("/api/data/recipes/weekly/steps/odd/try", json={"run": "steps/mine.py:capped"})
    assert bad.status_code == 422 and len(runner.requests) == 1


def test_the_step_code_never_runs_in_the_server(client: TestClient, root: Path, runner: FakeRunner, monkeypatch) -> None:
    """The routes hand the run over: the in-process runner is never reached from them."""
    def never(*args, **kwargs):
        raise AssertionError("a route ran a step in the server's own process")

    monkeypatch.setattr(recipes, "_run_step", never)
    monkeypatch.setattr(recipes, "_step_code", never)
    run_id = client.post("/api/data/recipes/weekly/run").json()["run_id"]
    assert client.get(f"{RUNS}/{run_id}").json()["state"] == "queued"
    tried = client.post("/api/data/recipes/weekly/steps/tighter/try", json={
        "run": "steps/mine.py:capped", "inputs": ["table=long"], "settings": ["most=50"]})
    assert tried.status_code == 200
    monkeypatch.undo()  # the fake runner is the sandbox here, and uses them
