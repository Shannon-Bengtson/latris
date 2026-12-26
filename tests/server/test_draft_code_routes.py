"""A client of a server whose host supplies a runner can give a step new code and keep the draft (#519;
DATA.md → "A draft step", "Where it runs"): the code goes with the try, is written to the project only when
the draft is kept, and a discarded draft leaves nothing. A fake runner is registered through a host's hook."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from latris.operations import pending_code, recipe_drafts, recipes
from latris.repo import git
from latris.repo.layout import ProjectPaths
from latris.server import app as app_module
from latris.server.recipe_runner import register_runner
from tests.operations.test_recipe_runner import MINE, build
from tests.testing.fake_runner import FakeRunner

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")

RUNS = "/api/data/runs"
DRAFTS = "/api/data/drafts"
HALVED = "def halved(table, *, by=2):\n    table['hours'] = table['hours'] / by\n    return table\n"
# mine.py with `capped` doing something else: every hour over the cap becomes the cap less one.
EDITED = MINE.replace("clip(upper=limit(most))", "clip(upper=limit(most) - 1)")
_runner: FakeRunner | None = None


def register(app: FastAPI) -> None:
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


def _tried(client: TestClient, runner: FakeRunner, name: str, body: dict) -> dict:
    started = client.post(f"/api/data/recipes/weekly/steps/{name}/try", json=body)
    assert started.status_code == 200, started.text
    run_id = started.json()["run_id"]
    runner.start(run_id)
    runner.finish(run_id)
    done = client.get(f"{RUNS}/{run_id}").json()
    assert done["state"] == "finished", done["error"]
    return done["tried"]


def _new_step(client: TestClient, runner: FakeRunner) -> dict:
    return _tried(client, runner, "halved", {
        "run": "steps/halve.py:halved", "inputs": ["table=capped"], "key": ["id"],
        "code": {"file": "steps/halve.py", "text": HALVED}})


def _status(root: Path) -> str:
    return git.run_git(["status", "--porcelain", "--untracked-files=all"], cwd=root).stdout


def test_with_no_runner_there_is_no_route_that_keeps_a_draft(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("importlib.metadata.entry_points", lambda *, group: [])
    client = TestClient(app_module.create_app(project_root=root))
    assert f"{DRAFTS}/{{draft}}/keep" not in client.get("/openapi.json").json()["paths"]
    assert client.post(f"{DRAFTS}/draft_01J0000000000000000000DRAF/keep").status_code in (404, 405)


def test_the_keep_route_says_what_it_answers(client: TestClient) -> None:
    route = client.get("/openapi.json").json()["paths"][f"{DRAFTS}/{{draft}}/keep"]["post"]
    assert route["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].endswith("Result_StepShown_")
    assert route["x-latris-place"] == "data"


def test_a_new_step_is_tried_with_code_the_project_does_not_hold_and_kept(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    head, clean = git.head_sha(root), _status(root)
    file = ProjectPaths(root).data_steps_dir / "halve.py"
    tried = _new_step(client, runner)
    # The runner was sent the text; the project holds none of it, and nothing is committed.
    assert runner.requests["run-1"].code["steps/halve.py"] == HALVED
    assert "steps/halve.py" in runner.requests["run-1"].uncommitted
    assert tried["draft"]["succeeded"] is True and tried["draft"]["rows"] == 2
    assert tried["view"]["change"]["cells_changed"] == 2
    assert not file.exists() and git.head_sha(root) == head and _status(root) == clean
    draft = tried["draft"]["id"]
    assert [d["id"] for d in client.get(DRAFTS).json()] == [draft]  # it stands, though its file isn't there

    kept = client.post(f"{DRAFTS}/{draft}/keep")
    assert kept.status_code == 200, kept.text
    answer = kept.json()
    assert answer["result"]["name"] == "halved" and answer["commit_sha"] == git.head_sha(root) != head
    assert file.read_text(encoding="utf-8") == HALVED and _status(root) == clean
    committed = git.run_git(["show", "--name-only", "--format=", "HEAD"], cwd=root).stdout.split()
    assert sorted(committed) == ["data/recipes/weekly.yaml", "data/steps/halve.py"]
    step = next(s for s in recipes.get_recipe("weekly", root).steps if s.name == "halved")
    assert step.run == "steps/halve.py:halved" and recipes.problems_of(recipes.get_recipe("weekly", root),
                                                                       ProjectPaths(root)) == []
    assert client.get(DRAFTS).json() == []
    assert client.post(f"{DRAFTS}/{draft}/keep").status_code == 404  # a draft is kept once


def test_the_kept_step_is_what_was_tried(client: TestClient, root: Path, runner: FakeRunner) -> None:
    """The command line's run of the kept step makes the output the try showed."""
    tried = _new_step(client, runner)
    assert client.post(f"{DRAFTS}/{tried['draft']['id']}/keep").status_code == 200
    from latris.operations import recipe_edit

    recipe_edit.set_output("weekly", "halved", root=root)
    ran, _ = recipes.run("weekly", root=root)
    assert {r.step: r.output for r in ran.runs}["halved"] == tried["draft"]["output"]


def test_an_edited_step_is_tried_beside_the_current_one_and_its_file_changes_only_when_kept(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    file = ProjectPaths(root).data_steps_dir / "mine.py"
    head = git.head_sha(root)
    tried = _tried(client, runner, "capped", {"replace": "capped", "code": {"file": "steps/mine.py", "text": EDITED}})
    assert tried["draft"]["replaces"] is not None and tried["draft"]["succeeded"] is True
    assert file.read_text(encoding="utf-8") == MINE and git.head_sha(root) == head
    # The step that the draft reads ran with the same text: one file, one text, for the whole run.
    assert runner.requests["run-1"].code["steps/mine.py"] == EDITED

    kept = client.post(f"{DRAFTS}/{tried['draft']['id']}/keep")
    assert kept.status_code == 200, kept.text
    assert file.read_text(encoding="utf-8") == EDITED and _status(root) == ""
    assert "replace step capped" in git.run_git(["log", "-1", "--format=%s"], cwd=root).stdout
    ran, _ = recipes.run("weekly", root=root)
    assert {r.step: r.output for r in ran.runs}["capped"] == tried["draft"]["output"]


def test_discarding_leaves_nothing_behind(client: TestClient, root: Path, runner: FakeRunner) -> None:
    head, clean = git.head_sha(root), _status(root)
    tried = _new_step(client, runner)
    gone = client.delete(f"{DRAFTS}/{tried['draft']['id']}")
    assert gone.status_code == 200, gone.text
    assert not (ProjectPaths(root).data_steps_dir / "halve.py").exists()
    assert git.head_sha(root) == head and _status(root) == clean and client.get(DRAFTS).json() == []


def test_a_draft_is_not_kept_over_a_file_that_changed_since_it_was_tried(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    steps = ProjectPaths(root).data_steps_dir
    # A new file's place was taken meanwhile.
    new = _new_step(client, runner)
    (steps / "halve.py").write_text("def halved(table):\n    return table\n", encoding="utf-8")
    refused = client.post(f"{DRAFTS}/{new['draft']['id']}/keep")
    assert refused.status_code == 422 and "changed since" in refused.json()["detail"]
    assert (steps / "halve.py").read_text(encoding="utf-8") == "def halved(table):\n    return table\n"
    (steps / "halve.py").unlink()
    # An edited file was edited by someone else meanwhile: their text stays.
    edit = _tried(client, runner, "capped", {"replace": "capped", "code": {"file": "steps/mine.py", "text": EDITED}})
    theirs = MINE + "\n# a note\n"
    (steps / "mine.py").write_text(theirs, encoding="utf-8")
    refused = client.post(f"{DRAFTS}/{edit['draft']['id']}/keep")
    assert refused.status_code == 422 and "changed since" in refused.json()["detail"]
    assert (steps / "mine.py").read_text(encoding="utf-8") == theirs and client.get(DRAFTS).json() == []


def test_a_keep_that_fails_puts_the_files_back(client: TestClient, root: Path, runner: FakeRunner, monkeypatch) -> None:
    from latris.operations import recipe_edit

    steps = ProjectPaths(root).data_steps_dir
    new = _new_step(client, runner)
    edit = _tried(client, runner, "capped", {"replace": "capped", "code": {"file": "steps/mine.py", "text": EDITED}})

    def fails(*args, **kwargs):
        raise ValueError("the commit could not be made")

    monkeypatch.setattr(recipe_edit, "_save", fails)
    for draft in (new, edit):
        assert client.post(f"{DRAFTS}/{draft['draft']['id']}/keep").status_code == 422
    assert not (steps / "halve.py").exists() and (steps / "mine.py").read_text(encoding="utf-8") == MINE
    monkeypatch.undo()
    assert client.post(f"{DRAFTS}/{new['draft']['id']}/keep").status_code == 200  # and it can still be kept


def test_code_that_does_not_fit_is_refused_before_anything_is_handed_over(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    def refused(name: str, body: dict) -> str:
        answer = client.post(f"/api/data/recipes/weekly/steps/{name}/try", json=body)
        assert answer.status_code == 422, answer.text
        return str(answer.json()["detail"])

    new = {"run": "steps/halve.py:halved", "inputs": ["table=capped"]}
    # Held to the recipe check as a file is: not Python, no such function, a parameter with no input.
    assert "isn't valid Python" in refused("halved", {**new, "code": {"file": "steps/halve.py", "text": "def ("}})
    assert "defines no function" in refused("halved", {**new, "code": {"file": "steps/halve.py", "text": "x = 1\n"}})
    assert "needs data for" in refused("halved", {"run": "steps/halve.py:halved",
                                                   "code": {"file": "steps/halve.py", "text": HALVED}})
    # Only the step's own file, under data/steps/, and never a template's as well.
    assert "the step runs" in refused("halved", {**new, "code": {"file": "steps/helper.py", "text": HALVED}})
    for file in ("../outside.py", "steps/../../outside.py", "halve.py", "steps/halve.txt", "/etc/passwd.py"):
        assert "isn't a Python file under steps/" in refused("halved", {**new, "code": {"file": file, "text": HALVED}})
    assert "not both" in refused("x", {"template": "set_cells", "code": {"file": "steps/set_cells.py", "text": "x"}})
    # A file named like a module Python already has couldn't be told from it when the step runs.
    assert "name of a module Python" in refused("halved", {
        "run": "steps/json.py:halved", "inputs": ["table=capped"], "code": {"file": "steps/json.py", "text": HALVED}})
    big = client.post("/api/data/recipes/weekly/steps/halved/try", json={
        **new, "code": {"file": "steps/halve.py", "text": "#" * (pending_code.MOST + 1)}})
    assert big.status_code == 422
    unknown = client.post("/api/data/recipes/weekly/steps/halved/try", json={
        **new, "code": {"file": "steps/halve.py", "text": HALVED, "mode": "w"}})
    assert unknown.status_code == 422
    assert runner.requests == {} and _status(root) == "" and recipe_drafts.list_drafts(root=root) == []


def test_code_is_not_written_through_a_link_out_of_the_project(
    client: TestClient, root: Path, runner: FakeRunner, tmp_path: Path,
) -> None:
    outside = tmp_path / "outside.py"
    outside.write_text("kept = True\n", encoding="utf-8")
    link = ProjectPaths(root).data_steps_dir / "halve.py"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("this machine makes no symbolic links")
    answer = client.post("/api/data/recipes/weekly/steps/halved/try", json={
        "run": "steps/halve.py:halved", "inputs": ["table=capped"], "code": {"file": "steps/halve.py", "text": HALVED}})
    assert answer.status_code == 422 and runner.requests == {}
    assert outside.read_text(encoding="utf-8") == "kept = True\n"


def test_keeping_and_trying_with_code_run_no_step_in_the_server(
    client: TestClient, root: Path, runner: FakeRunner, monkeypatch,
) -> None:
    tried = _new_step(client, runner)

    def never(*args, **kwargs):
        raise AssertionError("a route ran a step in the server's own process")

    monkeypatch.setattr(recipes, "_run_step", never)
    monkeypatch.setattr(recipes, "_step_code", never)
    assert client.post(f"{DRAFTS}/{tried['draft']['id']}/keep").status_code == 200
    started = client.post("/api/data/recipes/weekly/steps/capped/try", json={
        "replace": "capped", "code": {"file": "steps/mine.py", "text": EDITED}})
    assert started.status_code == 200


def test_the_command_line_keeps_and_lists_a_draft_that_carries_code(
    client: TestClient, root: Path, runner: FakeRunner,
) -> None:
    """The draft is the one the commands know: `data step drafts` lists it and `data step keep` keeps it."""
    tried = _new_step(client, runner)
    assert [d.id for d in recipe_drafts.list_drafts(root=root)] == [tried["draft"]["id"]]
    _, step, sha = recipe_drafts.keep_step(tried["draft"]["id"], root=root)
    assert step.name == "halved" and sha == git.head_sha(root)
    assert (ProjectPaths(root).data_steps_dir / "halve.py").read_text(encoding="utf-8") == HALVED


def test_a_keep_holds_the_projects_write_lock_from_its_check_to_its_commit(
    client: TestClient, root: Path, runner: FakeRunner, monkeypatch,
) -> None:
    """The route is a mutating request, so the server's app-wide dependency holds the project's write lock
    for the whole of it (``server/deps.serialise_writes``): a second keep can't start until this one has
    checked the draft, written its file and committed."""
    from latris.operations import write_lock

    tried = _new_step(client, runner)
    held: dict[str, bool] = {}
    lock = write_lock._lock_for(write_lock._key(root))
    real_current, real_write, real_commit = recipe_drafts._current, pending_code.write, git.commit_staged

    def current(*args, **kwargs):
        held["check"] = lock.locked()
        return real_current(*args, **kwargs)

    def write(*args, **kwargs):
        held["write"] = lock.locked()
        return real_write(*args, **kwargs)

    def commit(*args, **kwargs):
        held["commit"] = lock.locked()
        return real_commit(*args, **kwargs)

    monkeypatch.setattr(recipe_drafts, "_current", current)
    monkeypatch.setattr(pending_code, "write", write)
    monkeypatch.setattr(git, "commit_staged", commit)
    assert not lock.locked()
    assert client.post(f"{DRAFTS}/{tried['draft']['id']}/keep").status_code == 200
    assert held == {"check": True, "write": True, "commit": True} and not lock.locked()
