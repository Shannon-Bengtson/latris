"""``/api/data/recipes`` (list, show, check) and the ``latris data recipe`` and ``data run`` commands (#358).

Running a recipe has a command and no route: no server route runs a project's step code.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from latris.cli.app import app as cli
from latris.operations import recipes
from latris.repo.layout import ProjectPaths
from latris.server.app import create_app

runner = CliRunner()

CODE = '''
import pathlib

pathlib.Path(__file__).with_name("imported.txt").write_text("this file was imported", encoding="utf-8")


def keep(table, *, above=0):
    return table[table["hours"] > above]


def count(table):
    return table.groupby("team").size().to_frame("people")
'''


def _project(base: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="Who is overworked?")
    csv = base / "roster.csv"
    csv.write_text("team,hours\nred,40\nred,55\nblue,60\n", encoding="utf-8")
    datasets.upload_dataset(csv, name="roster", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True)
    (steps / "roster.py").write_text(CODE, encoding="utf-8")
    recipes.create_recipe("long-hours", datasets={"roster": "roster"}, outputs=["per_team"], root=root, steps=[
        {"name": "per_team", "run": "steps/roster.py:count", "inputs": {"table": "long"}},
        {"name": "long", "run": "steps/roster.py:keep", "inputs": {"table": "roster"}, "params": {"above": 50},
         "key": ["team"]},
    ])
    recipes.create_recipe("misspelt", datasets={"roster": "roster"}, outputs=["long"], root=root, steps=[
        {"name": "long", "run": "steps/roster.py:keep", "inputs": {"tabel": "roster"}, "params": {"above": 50}}])
    return root


@pytest.fixture
def root(built_once) -> Path:
    return built_once(_project)


@pytest.fixture
def client(root: Path) -> TestClient:
    return TestClient(create_app(project_root=root))


def test_list(client: TestClient) -> None:
    r = client.get("/api/data/recipes")
    assert r.status_code == 200
    assert [(x["name"], x["steps"], x["outputs"]) for x in r.json()] == [("long-hours", 2, ["per_team"]),
                                                                        ("misspelt", 1, ["long"])]
    assert all(x["id"].startswith("recipe_") for x in r.json())


def test_show_gives_the_steps_in_running_order_with_what_each_reads(client: TestClient, root: Path) -> None:
    r = client.get("/api/data/recipes/long-hours")
    assert r.status_code == 200
    shown = r.json()
    assert shown["in_order"] is True and shown["outputs"] == ["per_team"]
    assert [(d["name"], d["dataset"]) for d in shown["datasets"]] == [("roster", "roster")]
    assert shown["datasets"][0]["dataset_id"].startswith("dataset_")
    long, per_team = shown["steps"]
    assert {k: long[k] for k in ("name", "run", "reads", "params", "key", "keep", "output")} == {
        "name": "long", "run": "steps/roster.py:keep", "params": {"above": 50}, "key": ["team"], "keep": False,
        "output": False, "reads": [{"argument": "table", "source": "roster", "kind": "dataset"}]}
    assert per_team["reads"] == [{"argument": "table", "source": "long", "kind": "step"}] and per_team["output"]
    by_id = client.get(f"/api/data/recipes/{shown['id']}")
    assert by_id.json() == shown
    assert client.get("/api/data/recipes/nothing").status_code == 404


def test_check_says_what_does_not_fit_and_imports_nothing(client: TestClient, root: Path) -> None:
    ok = client.get("/api/data/recipes/long-hours/check")
    assert ok.status_code == 200
    assert ok.json() == {"ok": True, "recipe": "long-hours", "checked": 2, "problems": []}
    bad = client.get("/api/data/recipes/misspelt/check").json()
    assert bad["ok"] is False and bad["checked"] == 1
    assert [(p["step"], p["kind"]) for p in bad["problems"]] == [("long", "unknown_parameter"),
                                                                 ("long", "missing_parameter")]
    assert bad["problems"][0]["message"] == ("step 'long': input 'tabel' names no parameter of keep() in "
                                             "data/steps/roster.py; its data inputs are: table")
    client.get("/api/data/recipes/long-hours")
    assert not (ProjectPaths(root).data_steps_dir / "imported.txt").exists()


def test_no_route_runs_a_recipe(client: TestClient, root: Path) -> None:
    paths = set(client.get("/openapi.json").json()["paths"])
    assert {p for p in paths if p.startswith("/api/data/recipes")} == {
        "/api/data/recipes", "/api/data/recipes/{recipe}", "/api/data/recipes/{recipe}/check"}
    assert not [p for p in paths if "run" in p.split("/") and p.startswith("/api/data")]
    for method in ("post", "put"):
        for url in ("/api/data/run", "/api/data/recipes/long-hours/run", "/api/data/recipes/long-hours"):
            assert getattr(client, method)(url).status_code in (404, 405)
    assert not ProjectPaths(root).data_runs_jsonl.exists()


def test_the_commands(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(root)
    listed = runner.invoke(cli, ["data", "recipe", "list"])
    assert listed.exit_code == 0 and "long-hours" in listed.output and "per_team" in listed.output
    shown = runner.invoke(cli, ["data", "recipe", "show", "long-hours"])
    assert shown.exit_code == 0, shown.output
    assert shown.output.index("1. long") < shown.output.index("2. per_team (output)")
    assert "table ← dataset roster" in shown.output and "table ← step long" in shown.output
    assert "above = 50" in shown.output and "key: team" in shown.output
    ok = runner.invoke(cli, ["data", "recipe", "check", "long-hours"])
    assert ok.exit_code == 0 and "2 steps fit their functions" in ok.output
    bad = runner.invoke(cli, ["data", "recipe", "check", "misspelt"])
    assert bad.exit_code == 1 and "can't run" in bad.output and "unknown_parameter" in bad.output
    as_json = json.loads(runner.invoke(cli, ["--json", "data", "recipe", "check", "misspelt"]).output)
    assert as_json["result"]["ok"] is False and len(as_json["result"]["problems"]) == 2


def test_data_run(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(root)
    ran = runner.invoke(cli, ["data", "run", "long-hours"])
    assert ran.exit_code == 0, ran.output
    assert "ran long: 2 rows, 2 columns" in ran.output and "ran per_team: 2 rows, 2 columns" in ran.output
    assert "done long-hours: per_team stored" in ran.output
    again = json.loads(runner.invoke(cli, ["--json", "data", "run", "long-hours", "--output", "per_team"]).output)
    result = again["result"]
    assert result["succeeded"] is True and [s["step"] for s in result["steps"]] == ["long", "per_team"]
    assert result["outputs"] == {"per_team": result["steps"][1]["output"]}
    assert result["steps"][1]["columns"][1] == {"name": "people", "type": "int64", "missing": 0, "distinct": 1,
                                                "minimum": 1.0, "maximum": 1.0, "mean": 1.0, "std": 0.0}
    assert again["commit_sha"] and len(recipes.list_runs(root=root)) == 4

    refused = runner.invoke(cli, ["data", "run", "misspelt"])
    assert refused.exit_code == 2 and "recipe 'misspelt' can't run" in refused.output
    assert "input 'tabel' names no parameter" in " ".join(refused.output.split())
    unknown = runner.invoke(cli, ["data", "run", "long-hours", "--output", "long"])
    assert unknown.exit_code == 2 and "isn't an output" in unknown.output


def test_a_failed_step_exits_non_zero(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(root)
    (ProjectPaths(root).data_steps_dir / "roster.py").write_text(
        CODE.replace('table[table["hours"] > above]', 'table[table["minutes"] > above]'), encoding="utf-8")
    ran = runner.invoke(cli, ["data", "run", "long-hours"])
    assert ran.exit_code == 1
    assert "failed long: KeyError: 'minutes'" in ran.output and "stopped long-hours" in ran.output
    as_json = json.loads(runner.invoke(cli, ["--json", "data", "run", "long-hours"]).output)
    assert as_json["result"]["succeeded"] is False and as_json["result"]["steps"][0]["error"] == "KeyError: 'minutes'"


# ── Checks, and what the runner saw a step read (#362) ─────────────────────────────────────────────────

CHECKED = CODE + '''

def keep_and_peek(table, *, above=0):
    """Reads a file it was never handed."""
    pathlib.Path(__file__).with_name("imported.txt").read_text(encoding="utf-8")
    return table[table["hours"] > above]


def few_teams(output, *, at_most):
    teams = output["team"].nunique()
    return [f"{teams} teams, more than {at_most}"] if teams > at_most else []
'''


def _checked(root: Path, *, at_most: int, function: str = "keep") -> None:
    (ProjectPaths(root).data_steps_dir / "roster.py").write_text(CHECKED, encoding="utf-8")
    recipes.create_recipe("watched", datasets={"roster": "roster"}, outputs=["per_team"], root=root, steps=[
        {"name": "long", "run": f"steps/roster.py:{function}", "inputs": {"table": "roster"}, "params": {"above": 50},
         "checks": [{"check": "columns-present", "params": {"columns": ["team", "hours"]}},
                    {"run": "steps/roster.py:few_teams", "params": {"at_most": at_most}}]},
        {"name": "per_team", "run": "steps/roster.py:count", "inputs": {"table": "long"}},
    ])


def test_show_lists_a_steps_checks(client: TestClient, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _checked(root, at_most=5)
    steps = client.get("/api/data/recipes/watched").json()["steps"]
    assert steps[0]["checks"] == [
        {"check": "columns-present", "built_in": True, "params": {"columns": ["team", "hours"]}},
        {"check": "steps/roster.py:few_teams", "built_in": False, "params": {"at_most": 5}},
    ]
    assert steps[1]["checks"] == []
    monkeypatch.chdir(root)
    shown = runner.invoke(cli, ["data", "recipe", "show", "watched"]).output
    assert "check: columns-present (columns=['team', 'hours'])" in shown
    assert "check: steps/roster.py:few_teams (at_most=5)" in shown


def test_a_check_that_cannot_run_is_a_problem_of_its_own_kind(client: TestClient, root: Path) -> None:
    (ProjectPaths(root).data_steps_dir / "roster.py").write_text(CHECKED, encoding="utf-8")
    recipes.create_recipe("unset", datasets={"roster": "roster"}, outputs=["long"], root=root, steps=[
        {"name": "long", "run": "steps/roster.py:keep", "inputs": {"table": "roster"},
         "checks": [{"run": "steps/roster.py:few_teams"}, {"check": "in-range", "params": {"column": "hours"}}]}])
    body = client.get("/api/data/recipes/unset/check").json()
    assert body["ok"] is False and [p["kind"] for p in body["problems"]] == ["check", "check"]
    assert "needs the setting 'at_most'" in body["problems"][0]["message"]
    assert "needs minimum, maximum or both" in body["problems"][1]["message"]


def test_data_run_says_which_checks_held(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _checked(root, at_most=5)
    monkeypatch.chdir(root)
    ran = runner.invoke(cli, ["data", "run", "watched"])
    assert ran.exit_code == 0, ran.output
    assert "2 checks held" in ran.output and "observed" not in ran.output
    steps = json.loads(runner.invoke(cli, ["--json", "data", "run", "watched"]).output)["result"]["steps"]
    assert [(c["check"], c["passed"], c["problems"]) for c in steps[0]["checks"]] == [
        ("columns-present", True, []), ("steps/roster.py:few_teams", True, [])]
    assert steps[0]["observed"]["seen"] == [] and steps[0]["isolated"] is False


def test_a_failed_check_exits_non_zero_and_says_why(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _checked(root, at_most=1)
    monkeypatch.chdir(root)
    ran = runner.invoke(cli, ["data", "run", "watched"])
    assert ran.exit_code == 1
    flat = " ".join(ran.output.split())
    assert "failed long: 1 check failed on the output: steps/roster.py:few_teams" in flat
    assert "steps/roster.py:few_teams: 2 teams, more than 1" in flat
    assert "the steps after it didn't run" in flat and "per_team" not in flat
    result = json.loads(runner.invoke(cli, ["--json", "data", "run", "watched"]).output)["result"]
    assert result["succeeded"] is False and result["outputs"] == {} and len(result["steps"]) == 1
    assert result["steps"][0]["output"] and result["steps"][0]["succeeded"] is False


def test_data_run_prints_what_a_step_was_seen_to_read(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _checked(root, at_most=5, function="keep_and_peek")
    monkeypatch.chdir(root)
    ran = runner.invoke(cli, ["data", "run", "watched"])
    assert ran.exit_code == 0, ran.output
    flat = " ".join(ran.output.split())
    assert "observed beyond what it was handed: file data/steps/imported.txt (read)" in flat
    assert "not everything the step read" in flat
    steps = json.loads(runner.invoke(cli, ["--json", "data", "run", "watched"]).output)["result"]["steps"]
    assert steps[0]["observed"]["seen"] == [{"kind": "file", "what": "data/steps/imported.txt", "mode": "read"}]
    assert steps[1]["observed"]["seen"] == []
