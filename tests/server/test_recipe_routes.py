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


def numbered(table):
    table.insert(0, "row", range(1, len(table) + 1))
    return table


def capped(table, *, most):
    """Hours above ``most`` become ``most``; row 1 is dropped and a row 9 added."""
    table["hours"] = table["hours"].clip(upper=most)
    table.loc[table["row"] == 3, "team"] = None
    table = table[table["row"] != 1]
    table.loc[len(table) + 1] = [9, "green", 10]
    return table
'''


def _project(base: Path) -> Path:
    from latris.operations import datasets
    from latris.operations.init import init_project

    root = base / "proj"
    init_project(root, statement="Who is overworked?")
    csv = base / "roster.csv"
    csv.write_text("team,hours\nred,40\nred,55\nblue,60\n", encoding="utf-8")
    datasets.add_dataset(csv, name="roster", root=root)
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
        "/api/data/recipes/{recipe}/steps/{step}/view",  # the view and the chart read a run's record and tables;
        "/api/data/recipes/{recipe}/steps/{step}/chart",  # they run nothing
        "/api/data/recipes/{recipe}/steps/{step}/grid",  # nor does a grid step's view (#370): records and stored grids
        "/api/data/recipes/{recipe}/steps/{step}/shapes",  # nor that of a step that made shapes (#371)
        "/api/data/recipes/{recipe}/steps/{step}/map",  # nor a map preview, from stored data only (#399)
        "/api/data/recipes/{recipe}/steps/{step}/map-series",
        # building a recipe (#360) edits files and runs no step's code
        "/api/data/recipes/{recipe}/datasets", "/api/data/recipes/{recipe}/outputs/{step}",
        "/api/data/recipes/{recipe}/steps", "/api/data/recipes/{recipe}/steps/{step}",
        "/api/data/recipes/{recipe}/steps/{step}/rename"}
    for read in ("view", "chart", "grid", "shapes", "map", "map-series"):
        assert set(client.get("/openapi.json").json()["paths"][f"/api/data/recipes/{{recipe}}/steps/{{step}}/{read}"]) == {"get"}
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
    assert result["reused"] == ["long", "per_team"]  # nothing changed: the stored outputs are reused
    assert again["commit_sha"] is None and len(recipes.list_runs(root=root)) == 2
    reused = runner.invoke(cli, ["data", "run", "long-hours"])
    assert "reused long: 2 rows, 2 columns" in reused.output and "unchanged since run" in reused.output
    fresh = json.loads(runner.invoke(cli, ["--json", "data", "run", "long-hours", "--fresh"]).output)
    assert fresh["result"]["reused"] == [] and fresh["commit_sha"] and len(recipes.list_runs(root=root)) == 4
    assert [s["fingerprint"] for s in fresh["result"]["steps"]] == [s["fingerprint"] for s in result["steps"]]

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


def test_data_run_prints_why_a_step_was_stopped_and_what_it_was_seen_to_read(
        root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _checked(root, at_most=5, function="keep_and_peek")
    monkeypatch.chdir(root)
    ran = runner.invoke(cli, ["data", "run", "watched"])
    assert ran.exit_code == 1, ran.output  # a run that stopped, as one whose check failed
    flat = " ".join(ran.output.split())
    assert ("failed long: Step `long` opened `data/steps/imported.txt`. A step reads only what it is handed: add it "
            "under `datasets:` at the top of the recipe and pass it in as an input.") in flat
    assert "observed beyond what it was handed: file data/steps/imported.txt (read)" in flat
    assert "not everything the step read" in flat
    assert "stopped watched" in flat
    steps = json.loads(runner.invoke(cli, ["--json", "data", "run", "watched"]).output)["result"]["steps"]
    assert [s["step"] for s in steps] == ["long"] and not steps[0]["succeeded"]
    assert steps[0]["observed"]["seen"] == [
        {"kind": "file", "what": "data/steps/imported.txt", "mode": "read", "outside": False}]


def test_data_run_says_a_file_was_outside_the_project() -> None:
    from latris.cli.data_cmd import _seen
    from latris.schema.recipes import Seen

    assert _seen(Seen(kind="file", what="notes.txt", mode="read", outside=True)) == \
        "file notes.txt (read, outside the project)"
    assert _seen(Seen(kind="file", what="data/x.csv", mode="write")) == "file data/x.csv (write)"
    assert _seen(Seen(kind="process", what="gdal_translate")) == "process gdal_translate"


# ── Seeing a step (#364) ───────────────────────────────────────────────────────────────────────────────

VIEW = "/api/data/recipes/long-hours/steps/{step}/view"


@pytest.fixture
def ran(root: Path) -> Path:
    assert recipes.run("long-hours", root=root)[0].succeeded
    return root


def test_view_route_is_side_by_side_when_the_key_cannot_match_the_input(ran: Path) -> None:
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


def test_view_route_and_command_give_the_whole_change(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A keyed step that changes cells, drops a row and adds one: every part of the change, as the route
    and the command's JSON give it. The roster is (red, 40), (red, 55), (blue, 60), numbered 1 to 3."""
    recipes.create_recipe("capped", datasets={"roster": "roster"}, outputs=["capped"], root=root, steps=[
        {"name": "numbered", "run": "steps/roster.py:numbered", "inputs": {"table": "roster"}},
        {"name": "capped", "run": "steps/roster.py:capped", "inputs": {"table": "numbered"}, "params": {"most": 50},
         "key": ["row"]}])
    assert recipes.run("capped", root=root)[0].succeeded
    r = TestClient(create_app(project_root=root)).get("/api/data/recipes/capped/steps/capped/view")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["comparison"], body["key"]) == ("change", ["row"])
    assert "matched by row" in body["explanation"]
    change = dict(body["change"])
    columns = {c["name"]: c for c in change.pop("columns")}
    assert change == {
        "input": "table", "key": ["row"], "rows_before": 3, "rows_after": 3, "rows_matched": 2, "rows_added": 1,
        "rows_removed": 1, "row_order_changed": False, "cells_compared": 4, "cells_changed": 3, "listed": 10,
        "largest": [  # 60 → 50 before 55 → 50
            {"key": {"row": 3}, "column": "hours", "before": 60, "after": 50, "difference": -10},
            {"key": {"row": 2}, "column": "hours", "before": 55, "after": 50, "difference": -5}],
        "other_changes": [{"key": {"row": 3}, "column": "team", "before": "blue", "after": None, "difference": None}],
        "added_keys": [{"row": 9}], "removed_keys": [{"row": 1}],
    }
    assert list(columns) == ["row", "team", "hours"]
    assert {n: (c["status"], c["is_key"], c["cells_changed"]) for n, c in columns.items()} == {
        "row": ("in_both", True, 0), "team": ("in_both", False, 1), "hours": ("in_both", False, 2)}
    hours = columns["hours"]
    assert (hours["type_before"], hours["type_after"]) == ("int64", "int64")
    assert (hours["before"]["minimum"], hours["before"]["maximum"], hours["before"]["mean"]) == (40, 60, 155 / 3)
    assert (hours["after"]["minimum"], hours["after"]["maximum"], hours["after"]["mean"]) == (10, 50, 110 / 3)
    assert (columns["team"]["before"]["missing"], columns["team"]["after"]["missing"]) == (0, 1)
    assert {"change.largest", "change.cells_changed", "change.columns"} <= set(body["whole_table"])
    assert body["inputs"][0]["table"]["rows"] == 3 and body["output"]["rows"] == 3

    monkeypatch.chdir(root)
    as_json = json.loads(runner.invoke(cli, ["--json", "data", "view", "capped", "capped"]).output)
    assert as_json["result"] == body
    one = json.loads(runner.invoke(cli, ["--json", "data", "view", "capped", "capped", "--listed", "1"]).output)
    assert [c["difference"] for c in one["result"]["change"]["largest"]] == [-10]
    assert one["result"]["change"]["cells_changed"] == 3  # the count doesn't follow what is listed
    shown = " ".join(runner.invoke(cli, ["data", "view", "capped", "capped"]).output.split())
    assert "3 rows before, 3 after · 1 added · 1 removed · 3 of 4 cells changed" in shown
    assert "Largest changes (every row)" in shown and "rows added (1; the first 1): row=9" in shown


def test_view_gives_the_results_of_the_checks_of_the_run_it_shows(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A step that lists two checks: the view of its run holds what each found, as the run's record has it,
    from the route and from the command (#487). A step that lists none has none."""
    _checked(root, at_most=5)
    outcome, _ = recipes.run("watched", root=root)
    assert outcome.succeeded
    record = {r.step: r for r in outcome.runs}["long"]
    client = TestClient(create_app(project_root=root))
    r = client.get("/api/data/recipes/watched/steps/long/view")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["run_id"] == record.id
    assert body["checks"] == [
        {"check": "columns-present", "params": {"columns": ["team", "hours"]}, "passed": True, "problems": []},
        {"check": "steps/roster.py:few_teams", "params": {"at_most": 5}, "passed": True, "problems": []},
    ]
    assert body["checks"] == [c.model_dump(mode="json") for c in record.checks]
    assert client.get("/api/data/recipes/watched/steps/per_team/view").json()["checks"] == []

    monkeypatch.chdir(root)
    as_json = json.loads(runner.invoke(cli, ["--json", "data", "view", "watched", "long"]).output)
    assert as_json["result"] == body
    shown = " ".join(runner.invoke(cli, ["data", "view", "watched", "long"]).output.split())
    assert "check columns-present (columns=['team', 'hours']): passed" in shown
    assert "check steps/roster.py:few_teams (at_most=5): passed" in shown


def test_view_of_the_run_before_a_failed_check_holds_that_runs_results(root: Path) -> None:
    """A check that fails makes its run a failed one, so the view is of the run before it: the results it
    shows are that earlier run's, and the newer failure is named beside them."""
    from latris.operations import recipe_edit

    _checked(root, at_most=1)
    recipe_edit.set_step("watched", "long", params={"above": 55}, root=root)  # blue alone: one team
    first, _ = recipes.run("watched", root=root)
    assert first.succeeded, [r.error for r in first.runs]
    recipe_edit.set_step("watched", "long", params={"above": 50}, root=root)  # red and blue: more than one
    assert not recipes.run("watched", root=root)[0].succeeded
    body = TestClient(create_app(project_root=root)).get("/api/data/recipes/watched/steps/long/view").json()
    assert body["run_id"] == first.runs[0].id
    assert [(c["check"], c["passed"], c["problems"]) for c in body["checks"]] == [
        ("columns-present", True, []), ("steps/roster.py:few_teams", True, [])]
    assert body["failed_since"] == "1 check failed on the output: steps/roster.py:few_teams"


def test_step_show_gives_the_text_of_the_steps_code(client: TestClient, root: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    """`data step show` holds the text of the step's file, for the project's own code and for a template's
    copy, and nothing for a file that isn't there. The file is read, never imported (#487)."""
    from latris.operations import recipe_edit

    steps = ProjectPaths(root).data_steps_dir
    own = client.get("/api/data/recipes/long-hours/steps/long")
    assert own.status_code == 200, own.text
    code = own.json()["code"]
    assert (code["file"], code["status"]) == ("data/steps/roster.py", "own")
    assert code["text"] == CODE == (steps / "roster.py").read_text(encoding="utf-8")
    assert not (steps / "imported.txt").exists()  # importing the file would have written it

    recipe_edit.add_step("long-hours", "lagged", template="lag", inputs={"table": "roster"},
                         params={"column": "hours", "order": "hours"}, root=root)
    copy = client.get("/api/data/recipes/long-hours/steps/lagged").json()["code"]
    assert (copy["status"], copy["edit"]) == ("unmodified", "")
    assert copy["text"] == recipe_edit.get_template("lag").text and "def " in copy["text"]

    lag = steps / "lag.py"
    lag.write_bytes(lag.read_bytes().replace(b"steps earlier", b"steps before", 1).replace(b"\n", b"\r\n"))
    edited = client.get("/api/data/recipes/long-hours/steps/lagged").json()["code"]
    assert edited["status"] == "edited" and "steps before" in edited["edit"]
    assert edited["text"] == recipe_edit.get_template("lag").text.replace("steps earlier", "steps before", 1)

    monkeypatch.chdir(root)
    as_json = json.loads(runner.invoke(cli, ["--json", "data", "step", "show", "long-hours", "lagged"]).output)
    assert as_json["result"]["code"] == edited
    shown = runner.invoke(cli, ["data", "step", "show", "long-hours", "long"]).output
    assert f"the code: {len(CODE.splitlines())} lines in data/steps/roster.py (--json gives its text)" in " ".join(
        shown.split())

    (steps / "roster.py").write_bytes(b"def keep(table):\n    return table  # caf\xe9\n")  # not UTF-8
    assert client.get("/api/data/recipes/long-hours/steps/long").json()["code"]["text"] == (
        "def keep(table):\n    return table  # caf\ufffd\n")
    (steps / "roster.py").write_text("", encoding="utf-8")  # a file that is there and empty
    empty = client.get("/api/data/recipes/long-hours/steps/long").json()["code"]
    assert (empty["status"], empty["text"]) == ("own", "")
    shown = " ".join(runner.invoke(cli, ["data", "step", "show", "long-hours", "long"]).output.split())
    assert "the code: 0 lines in data/steps/roster.py" in shown
    (steps / "roster.py").unlink()
    gone = client.get("/api/data/recipes/long-hours/steps/long").json()["code"]
    assert (gone["status"], gone["text"]) == ("missing", "")
    assert "the code:" not in runner.invoke(cli, ["data", "step", "show", "long-hours", "long"]).output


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


# ── Templates, described for a form (#381) ──


def test_a_template_route_describes_each_setting_for_a_form(client: TestClient) -> None:
    r = client.get("/api/data/templates/rank")
    assert r.status_code == 200, r.text
    shown = r.json()
    assert shown["inputs"] == ["table"] and shown["summary"].startswith("Replace each value") and shown["doc"]
    by_name = {s["name"]: s for s in shown["settings"]}
    # A required setting has no default; only a choice has choices.
    assert by_name["column"] == {"name": "column", "type": "column", "required": True,
                                 "help": "the column of numbers to rank."}
    assert by_name["method"] == {"name": "method", "type": "choice", "required": False, "default": "average",
                                 "choices": ["average", "min", "max", "first", "dense"],
                                 "help": "the rank tied values get."}
    assert by_name["descending"]["type"] == "boolean" and by_name["descending"]["default"] is False
    # Optional with nothing set: the default is there, and is null.
    assert by_name["into"]["type"] == "text" and by_name["into"]["default"] is None and "choices" not in by_name["into"]


def test_the_template_list_gives_every_template_with_its_inputs_and_settings(client: TestClient) -> None:
    r = client.get("/api/data/templates")
    assert r.status_code == 200, r.text
    listed = {t["name"]: t for t in r.json()}
    assert listed["rank"]["settings"] == client.get("/api/data/templates/rank").json()["settings"]
    grids = {"climatology": ["field"], "anomaly": ["field", "climatology"],  # the grid templates take grids
             "area_weighted_mean": ["field", "regions"]}  # and shapes beside one
    for name, template in listed.items():
        assert template["inputs"] == grids.get(name, ["table"]) and template["summary"]
        for setting in template["settings"]:
            assert {"name", "type", "required", "help"} <= set(setting) <= {"name", "type", "required", "help",
                                                                              "default", "choices"}
            assert ("default" in setting) == (not setting["required"])
            assert ("choices" in setting) == (setting["type"] == "choice")
    # A default is the value itself, as JSON has it, not Python's way of writing it.
    by_name = {s["name"]: s for s in listed["remove_outliers"]["settings"]}
    assert by_name["factor"] == {"name": "factor", "type": "number", "required": False, "default": 1.5,
                                 "help": by_name["factor"]["help"]}
    assert by_name["ddof"]["default"] == 1 and by_name["ddof"]["type"] == "integer"


def test_the_api_description_says_a_default_and_choices_may_be_left_out(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()["components"]["schemas"]["TemplateSetting"]
    assert set(schema["required"]) == {"name", "type", "required", "help"}
    assert set(schema["properties"]["type"]["enum"]) == {"column", "columns", "integer", "number", "text",
                                                          "boolean", "choice", "value"}
