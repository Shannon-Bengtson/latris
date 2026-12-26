"""Reviewing a step of a recipe through the API (``POST /api/maturity/review`` with ``how``; #459)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.operations import recipes
from latris.operations.commit import auto_commit
from latris.operations.datasets import add_dataset
from latris.repo.layout import ProjectPaths
from latris.server.app import create_app

CODE = "def fill(table, *, with_value=0.0):\n    table['rain'] = table['rain'].fillna(with_value)\n    return table\n"


@pytest.fixture
def project(empty_project_root: Path, tmp_path: Path) -> Path:
    root = empty_project_root
    csv = tmp_path / "rain.csv"
    csv.write_text("station,day,rain\na,1,2.0\na,2,\n", encoding="utf-8")
    add_dataset(csv, name="rain", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "rain.py").write_text(CODE, encoding="utf-8")
    auto_commit(root, subject="Steps", paths=[steps / "rain.py"])
    recipes.create_recipe("wet", datasets={"rain": "rain"}, outputs=["filled"], root=root, steps=[
        {"name": "filled", "run": "steps/rain.py:fill", "inputs": {"table": "rain"}}])
    return root


@pytest.fixture
def client(project: Path) -> TestClient:
    return TestClient(create_app(project_root=project))


def _step(root: Path):
    return recipes.get_recipe("wet", root).steps[0]


def test_a_step_is_reviewed_through_the_route_saying_how(client: TestClient, project: Path) -> None:
    done = client.post("/api/maturity/review", json={"target": "wet/filled", "how": "code"})
    assert done.status_code == 200, done.text
    assert done.json()["result"] == {"target": "wet/filled", "attribute": None, "level": "checked"} and done.json()["commit_sha"]
    review = _step(project).checked
    assert review is not None and review.how == "code" and review.definition and review.run_id is None

    block = client.get("/api/provenance", params={"target": "wet/filled"})
    assert block.status_code == 200, block.text
    body = block.json()
    assert (body["kind"], body["name"], body["rung"]) == ("step", "wet/filled", "checked")
    assert body["checked"].endswith(", by reading its code")


@pytest.mark.parametrize(("sent", "said"), [
    ({"target": "wet/filled"}, "say how you reviewed the step"),
    ({"target": "wet/filled", "how": "thoroughly"}, "say how you reviewed the step"),
    ({"target": "wet/filled", "how": "behaviour"}, "no successful run as it is defined now"),
    ({"target": "rain", "how": "code"}, "step of a recipe"),
])
def test_a_review_the_route_cannot_record_is_refused_in_words_and_nothing_is_written(
    client: TestClient, project: Path, sent: dict[str, str], said: str
) -> None:
    refused = client.post("/api/maturity/review", json=sent)
    assert refused.status_code == 422, refused.text
    assert said in refused.text
    assert _step(project).checked is None
    assert client.get("/api/provenance", params={"target": "rain"}).json()["rung"] == "proposed"


def test_a_review_by_behaviour_through_the_route_names_the_run(client: TestClient, project: Path) -> None:
    outcome, _ = recipes.run("wet", root=project)
    done = client.post("/api/maturity/review", json={"target": "wet/filled", "how": "behaviour"})
    assert done.status_code == 200, done.text
    review = _step(project).checked
    assert review is not None and review.how == "behaviour" and review.run_id == outcome.runs[0].id
    assert client.get("/api/provenance", params={"target": "wet/filled"}).json()["checked"].endswith("by its behaviour")
