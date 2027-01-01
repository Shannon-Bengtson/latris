"""Combining steps where the host runs them (#552; DATA.md → "Combining steps", "Where it runs"): the route
exists only with a runner, hands over both the draft and the steps it replaces, and answers and refuses as
`data step combine` does. A fake runner is registered by a test plugin, through the hook a host uses."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from latris.operations import recipe_drafts, recipe_edit, recipes
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.server import app as app_module
from latris.server.recipe_runner import register_runner
from tests.operations.test_recipe_runner import tables_stored
from tests.operations.test_step_combine import build
from tests.testing.fake_runner import FakeRunner

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

COMBINE = "/api/data/recipes/roster/steps/combine"
RUNS = "/api/data/runs"
FIXES = ["fix1", "fix2", "fix3"]
AT_ONCE = {"steps": FIXES, "run": "steps/mine.py:all_at_once"}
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


def _both(runner: FakeRunner) -> tuple[str, str]:
    """The runner's ids of a combine's two runs: the draft's, and the steps' as they are."""
    [theirs] = [i for i, r in runner.requests.items() if r.draft is None]
    [mine] = [i for i, r in runner.requests.items() if r.draft is not None]
    return mine, theirs


def _combined(client: TestClient, runner: FakeRunner, body: dict) -> dict:
    """A combine carried through: started, both runs finished by the runner, and asked for."""
    started = client.post(COMBINE, json=body)
    assert started.status_code == 200, started.text
    for run_id in _both(runner):
        runner.start(run_id)
        runner.finish(run_id)
    done = client.get(f"{RUNS}/{started.json()['run_id']}")
    assert done.status_code == 200, done.text
    return done.json()


def test_with_no_runner_no_route_combines_steps(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("importlib.metadata.entry_points", lambda *, group: [])
    client = TestClient(app_module.create_app(project_root=root))
    assert not [p for p in client.get("/openapi.json").json()["paths"] if "combine" in p]
    assert client.post(COMBINE, json={"steps": FIXES}).status_code in (404, 405)
    assert recipe_drafts.list_drafts(root=root) == []


def test_with_a_runner_the_route_exists_and_says_what_it_answers(client: TestClient) -> None:
    route = client.get("/openapi.json").json()["paths"]["/api/data/recipes/{recipe}/steps/combine"]["post"]
    assert route["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("/HostedRun")
    assert route["x-latris-place"] == "data"


def test_set_cells_steps_combine_with_no_code_given_and_the_runner_runs_both(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    head = git.head_sha(root)
    started = client.post(COMBINE, json={"steps": FIXES})
    assert started.status_code == 200, started.text
    run = started.json()
    assert (run["kind"], run["state"], run["place"], run["recipe"], run["tried"]) == (
        "combine", "queued", 1, "roster", None)
    # Two runs were handed over, each whole: the draft in place of fix3, and the recipe as it stands.
    mine, theirs = _both(runner)
    assert run["run_id"] == mine and len(runner.requests) == 2
    assert runner.requests[mine].outputs == ["fix3"] and runner.requests[mine].draft.inputs == {"table": "people"}
    assert runner.requests[theirs].outputs == ["fix3"]
    assert [s.name for s in runner.requests[theirs].to_run.steps] == ["fix1", "fix2", "fix3", "sorted"]

    # One finished and the other not: the combine is still running, and nothing has been taken.
    runner.start(mine)
    runner.finish(mine)
    at = client.get(f"{RUNS}/{mine}").json()
    assert (at["state"], at["tried"]) == ("running", None) and recipe_drafts.list_drafts(root=root) == []
    runner.start(theirs)
    assert client.get(f"{RUNS}/{mine}").json()["step"] == "fix1"
    runner.finish(theirs)

    done = client.get(f"{RUNS}/{mine}").json()
    assert done["state"] == "finished" and done["isolated"] is True and done["result"] is None
    draft = done["tried"]["draft"]
    assert draft["combines"] == FIXES and draft["identical"] is True and draft["difference"] is None
    assert draft["succeeded"] is True and draft["step"]["name"] == "fix3"
    assert draft["step"]["run"] == "steps/set_cells.py:set_cells"
    # Nothing was recorded or committed, and the recipe is as it was; asking again changes nothing.
    assert recipes.list_runs(root=root) == [] and git.head_sha(root) == head
    assert [s.name for s in recipes.get_recipe("roster", root).steps] == ["fix1", "fix2", "fix3", "sorted"]
    assert client.get(f"{RUNS}/{mine}").json() == done
    assert [d["id"] for d in client.get("/api/data/drafts").json()] == [draft["id"]]
    # The run it was compared with is no run of its own to ask about.
    assert client.get(f"{RUNS}/{theirs}").status_code == 404

    # Identical, so the keep route keeps it: the three steps are one, in a commit that says so.
    kept = client.post(f"/api/data/drafts/{draft['id']}/keep")
    assert kept.status_code == 200, kept.text
    assert [s.name for s in recipes.get_recipe("roster", root).steps] == ["fix3", "sorted"]
    assert "combine steps fix1, fix2, fix3 into fix3" in git.run_git(["log", "-1", "--format=%s"], cwd=root).stdout
    assert kept.json()["commit_sha"] == git.head_sha(root)


def test_a_combined_step_whose_output_differs_says_the_first_difference_and_is_not_kept(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    done = _combined(client, runner, {**AT_ONCE, "settings": ["third=51"]})
    assert done["state"] == "finished"
    draft = done["tried"]["draft"]
    assert draft["succeeded"] is True and draft["identical"] is False
    assert draft["difference"] == "column 'hours', id=3: 51 here, 50 in 'fix3''s output"
    head = git.head_sha(root)
    refused = client.post(f"/api/data/drafts/{draft['id']}/keep")
    assert refused.status_code == 422 and "column 'hours', id=3" in refused.json()["detail"]
    assert git.head_sha(root) == head
    assert [s.name for s in recipes.get_recipe("roster", root).steps] == ["fix1", "fix2", "fix3", "sorted"]


def test_code_of_the_projects_own_that_makes_the_same_table_is_identical(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    done = _combined(client, runner, {**AT_ONCE, "settings": ["third=50"], "rationale": "One step."})
    draft = done["tried"]["draft"]
    assert draft["identical"] is True and draft["step"]["run"] == "steps/mine.py:all_at_once"
    [kept] = [d for d in recipe_drafts.list_drafts(root=root) if d.id == draft["id"]]
    assert kept.step.rationale == "One step."
    assert client.post(f"/api/data/drafts/{draft['id']}/keep").status_code == 200


def test_steps_that_cannot_be_combined_are_refused_as_the_command_refuses_and_nothing_is_handed_over(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    apart = client.post(COMBINE, json={"steps": ["fix1", "fix3"]})
    assert apart.status_code == 422 and "aren't consecutive" in apart.json()["detail"]
    one = client.post(COMBINE, json={"steps": ["fix1"]})
    assert one.status_code == 422 and "at least two steps" in one.json()["detail"]
    no_code = client.post(COMBINE, json={"steps": ["fix3", "sorted"]})
    assert no_code.status_code == 422 and "doesn't run the set_cells template" in no_code.json()["detail"]
    assert client.post(COMBINE, json={"steps": FIXES, "code": {"file": "steps/x.py", "text": ""}}).status_code == 422
    assert client.post(COMBINE, json={}).status_code == 422
    assert client.post("/api/data/recipes/nothing/steps/combine", json={"steps": FIXES}).status_code == 404
    assert runner.requests == {} and recipe_drafts.list_drafts(root=root) == []


def test_a_combined_draft_is_discarded_when_a_step_it_replaces_changes(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    done = _combined(client, runner, {**AT_ONCE, "settings": ["third=50"]})
    draft = done["tried"]["draft"]
    assert draft["identical"] is True
    # The set_cells template's own file is what fix1 to fix3 run, and the draft doesn't: an edit to it changes
    # only what the draft was compared with.
    template = ProjectPaths(root).data_steps_dir / "set_cells.py"
    template.write_text(template.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    assert client.get("/api/data/drafts").json() == []
    refused = client.post(f"/api/data/drafts/{draft['id']}/keep")
    assert refused.status_code == 422 and "changed since, so it is discarded" in refused.json()["detail"]
    assert [s.name for s in recipes.get_recipe("roster", root).steps] == ["fix1", "fix2", "fix3", "sorted"]


def test_a_step_it_replaces_changing_while_the_runs_are_out_leaves_no_draft(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    run_id = client.post(COMBINE, json={**AT_ONCE, "settings": ["third=50"]}).json()["run_id"]
    template = ProjectPaths(root).data_steps_dir / "set_cells.py"
    template.write_text(template.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    for one in _both(runner):
        runner.start(one)
        runner.finish(one)
    done = client.get(f"{RUNS}/{run_id}").json()
    assert done["state"] == "failed" and "a step the draft replaces" in done["error"] and done["tried"] is None
    assert recipe_drafts.list_drafts(root=root) == [] and tables_stored(root) == 0


def test_the_steps_it_replaces_failing_leaves_a_draft_that_says_so_and_cannot_be_kept(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    recipe_edit.set_step("roster", "fix2", params={"edits": [{"key": 2, "column": "nothing", "value": 1}]}, root=root)
    done = _combined(client, runner, {**AT_ONCE, "settings": ["third=50"]})
    assert done["state"] == "finished"
    draft = done["tried"]["draft"]
    assert draft["succeeded"] is True and draft["identical"] is False
    assert draft["difference"].startswith("the steps it replaces made nothing to compare with: step 'fix2' failed")
    assert client.post(f"/api/data/drafts/{draft['id']}/keep").status_code == 422


def test_the_last_step_it_replaces_failing_says_it_failed_as_the_command_does(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    """The run to compare with stopping at the last replaced step itself: the draft says that step failed,
    and why, as `data step combine` says it, never that it made no table."""
    recipe_edit.set_step("roster", "fix3", params={"edits": [{"key": 2, "column": "nothing", "value": 1}]}, root=root)
    done = _combined(client, runner, {**AT_ONCE, "settings": ["third=52"]})
    assert done["state"] == "finished"
    draft = done["tried"]["draft"]
    assert draft["identical"] is False
    assert draft["difference"].startswith("the steps it replaces made nothing to compare with: step 'fix3' failed (")
    assert "made no table" not in draft["difference"]
    # The command, on the same project, says the same.
    from latris.operations import step_combine

    said = step_combine.combine_step("roster", FIXES, run="steps/mine.py:all_at_once", params={"third": 52},
                                     root=root).draft.combines
    assert said is not None and said.difference == draft["difference"]
    assert client.post(f"/api/data/drafts/{draft['id']}/keep").status_code == 422


def test_results_of_either_run_that_do_not_hold_are_refused_whole(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    """The run of the steps as they are is held to its request as any run is: an output whose bytes aren't
    its fingerprint's refuses the combine, and nothing of either run is stored."""
    run_id = client.post(COMBINE, json={**AT_ONCE, "settings": ["third=51"]}).json()["run_id"]
    mine, theirs = _both(runner)
    for one in (mine, theirs):
        runner.start(one)
        runner.finish(one)
    runner.corrupt = set(runner.made[theirs].outputs.values())
    done = client.get(f"{RUNS}/{run_id}").json()
    assert done["state"] == "failed" and done["tried"] is None
    assert "refused: of the steps it replaces" in done["error"] and "bytes don't match" in done["error"]
    assert tables_stored(root) == 0 and recipe_drafts.list_drafts(root=root) == []


def test_cancelling_stops_both_runs_and_a_failed_one_stops_the_other(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    run_id = client.post(COMBINE, json={"steps": FIXES}).json()["run_id"]
    stopped = client.post(f"{RUNS}/{run_id}/cancel").json()
    assert stopped["state"] == "cancelled"
    assert {s.state for s in runner.states.values()} == {"cancelled"}

    second = client.post(COMBINE, json={"steps": FIXES}).json()["run_id"]
    mine = second
    [theirs] = [i for i, state in runner.states.items() if state.state == "queued" and i != mine]
    runner.inputs[theirs] = {fingerprint: b"other" for fingerprint in runner.inputs[theirs]}
    runner.start(theirs)
    runner.finish(theirs)  # it can't be carried out: the runner says the run failed
    failed = client.get(f"{RUNS}/{second}").json()
    assert failed["state"] == "failed"
    assert failed["error"].startswith("the steps it replaces (fix1, fix2, fix3) couldn't be run to compare with")
    assert runner.states[mine].state == "cancelled"
    assert recipe_drafts.list_drafts(root=root) == []


def test_a_runner_that_takes_only_one_of_the_two_runs_is_left_with_neither(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    taken = runner.submit

    def once(request, read):
        if runner.requests:
            raise ConnectionError("full")
        return taken(request, read)

    runner.submit = once  # type: ignore[method-assign]
    refused = client.post(COMBINE, json={"steps": FIXES})
    assert refused.status_code == 502 and refused.json()["error"] == "runner_error"
    assert [s.state for s in runner.states.values()] == ["cancelled"]
    assert not list(ProjectPaths(root).data_submitted_runs_dir.glob("*.yaml"))


def test_no_step_runs_in_the_server(client: TestClient, runner: FakeRunner, monkeypatch) -> None:
    """Both runs are handed over: the in-process runner is never reached from the route."""
    def never(*args, **kwargs):
        raise AssertionError("a route ran a step in the server's own process")

    monkeypatch.setattr(recipes, "_run_step", never)
    monkeypatch.setattr(recipes, "_step_code", never)
    started = client.post(COMBINE, json={"steps": FIXES})
    assert started.status_code == 200, started.text
    assert client.get(f"{RUNS}/{started.json()['run_id']}").json()["state"] == "queued"
    monkeypatch.undo()  # the fake runner is the sandbox here, and uses them
