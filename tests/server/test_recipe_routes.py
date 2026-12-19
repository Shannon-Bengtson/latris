"""``/api/data/recipes`` (list, show, check, a step's view) and the ``latris data recipe``, ``data run`` and
``data view`` commands (#358, #364).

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
        "/api/data/recipes", "/api/data/recipes/{recipe}", "/api/data/recipes/{recipe}/check",
        "/api/data/recipes/{recipe}/steps/{step}/view"}  # the view reads a run's record and tables; it runs nothing
    assert set(client.get("/openapi.json").json()["paths"]["/api/data/recipes/{recipe}/steps/{step}/view"]) == {"get"}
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


# ── Seeing a step (#364) ───────────────────────────────────────────────────────────────────────────────

VIEW = "/api/data/recipes/long-hours/steps/{step}/view"


@pytest.fixture
def ran(root: Path) -> Path:
    assert recipes.run("long-hours", root=root)[0].succeeded
    return root


def test_view_route_gives_the_change_for_a_step_with_a_key(ran: Path) -> None:
    r = TestClient(create_app(project_root=ran)).get(VIEW.format(step="long"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["recipe"], body["step"], body["comparison"], body["key"]) == ("long-hours", "long", "side_by_side",
                                                                                ["team"])
    # The roster has two red rows, so `team` can't match the input's rows: said, and not called a change.
    assert "doesn't identify a row of the input" in body["explanation"] and "team='red' (2 rows)" in body["explanation"]
    assert body["change"] is None
    assert body["output"]["rows"] == 2 and body["inputs"][0]["table"]["rows"] == 3
    assert body["output"]["sample"]["sampled"] is True
    assert body["output"]["sample"]["rows"] == [{"team": "red", "hours": 55}, {"team": "blue", "hours": 60}]


def test_view_route_takes_sample_and_listed_and_holds_them_to_their_range(ran: Path) -> None:
    client = TestClient(create_app(project_root=ran))
    r = client.get(VIEW.format(step="per_team"), params={"sample": 1, "listed": 0})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["comparison"] == "side_by_side" and "has no key" in body["explanation"]
    assert body["output"]["sample"] == {"sampled": True, "how": "the first 1 of 2 rows, in the table's order",
                                        "shown": 1, "of": 2, "complete": False,
                                        "rows": [{"team": "blue", "people": 1}]}
    assert body["inputs"][0]["kind"] == "step" and body["inputs"][0]["source"] == "long"
    assert client.get(VIEW.format(step="long"), params={"sample": 1001}).status_code == 422
    assert client.get(VIEW.format(step="long"), params={"listed": -1}).status_code == 422


def test_view_route_refusals(root: Path, ran: Path) -> None:
    client = TestClient(create_app(project_root=ran))
    assert client.get(VIEW.format(step="nope")).status_code == 404
    assert client.get("/api/data/recipes/nope/steps/long/view").status_code == 404
    never = client.get("/api/data/recipes/misspelt/steps/long/view")
    assert never.status_code == 422 and "has no run to show" in never.text
    file = client.get(VIEW.format(step="long"), params={"html": str(ran / "page.html")})
    assert file.status_code == 422 and "html is for the command line" in file.text
    assert not (ran / "page.html").exists()


def test_view_route_runs_no_step_code(ran: Path) -> None:
    marker = ProjectPaths(ran).data_steps_dir / "imported.txt"
    marker.unlink()
    assert TestClient(create_app(project_root=ran)).get(VIEW.format(step="long")).status_code == 200
    assert not marker.exists()


def test_view_command_reads_as_a_summary_and_as_the_same_json(ran: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ran)
    shown = runner.invoke(cli, ["data", "view", "long-hours", "per_team"])
    assert shown.exit_code == 0, shown.output
    text = " ".join(shown.output.split())
    assert "per_team of long-hours" in text and "has no key" in text
    assert "Output — 2 rows, 2 columns (every row)" in text and "Input table (from step long) — 2 rows" in text
    assert "rows (every row): every row (2)" in text
    few = " ".join(runner.invoke(cli, ["data", "view", "long-hours", "per_team", "--sample", "1"]).output.split())
    assert "rows (a sample): the first 1 of 2 rows" in few
    as_json = json.loads(runner.invoke(cli, ["--json", "data", "view", "long-hours", "per_team"]).output)
    route = TestClient(create_app(project_root=ran)).get(VIEW.format(step="per_team")).json()
    assert as_json["result"] == route and "commit_sha" not in as_json


def test_view_command_writes_one_self_contained_page(ran: Path, monkeypatch: pytest.MonkeyPatch,
                                                      tmp_path: Path) -> None:
    monkeypatch.chdir(ran)
    page = tmp_path / "out" / "step.html"
    page.parent.mkdir()
    assert runner.invoke(cli, ["data", "view", "long-hours", "long", "--html", str(page)]).exit_code == 0
    html = page.read_text(encoding="utf-8")
    assert html.startswith("<!doctype html>") and html.rstrip().endswith("</html>")
    for outside in ("http://", "https://", "<script", "<link", "<img", "src=", "@import", "url("):
        assert outside not in html
    assert "<style>" in html and "Step long" in html and "side by side" in html


def test_view_command_refuses_a_key_that_is_not_unique(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(root)
    recipes.create_recipe("by-team", datasets={"roster": "roster"}, outputs=["all"], root=root, steps=[
        {"name": "all", "run": "steps/roster.py:keep", "inputs": {"table": "roster"}, "key": ["team"]}])
    assert recipes.run("by-team", root=root)[0].succeeded
    refused = runner.invoke(cli, ["data", "view", "by-team", "all"])
    said = " ".join(refused.output.split())
    assert refused.exit_code == 2 and "doesn't identify a row of the step's output" in said
    assert "team='red' (2 rows)" in said
    assert TestClient(create_app(project_root=root)).get("/api/data/recipes/by-team/steps/all/view").status_code == 422
