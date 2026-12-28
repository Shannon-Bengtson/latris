"""Bindings through the API (``/api/data/bindings``; #368): bound, listed, accepted, changed (#474), removed."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from latris.operations import bindings, recipes
from latris.operations.commit import auto_commit
from latris.operations.datasets import add_dataset
from latris.operations.nodes import add_node
from latris.repo.layout import ProjectPaths
from latris.server.app import create_app

CODE = "def fill(table, *, with_value=0.0):\n    table['rain'] = table['rain'].fillna(with_value)\n    return table\n"
BASE = "/api/data/bindings"


@pytest.fixture
def project(empty_project_root: Path, tmp_path: Path) -> Path:
    """A factor, a dataset and a recipe with one output, run once."""
    root = empty_project_root
    add_node("Rainfall", kind="variable", root=root)
    csv = tmp_path / "rain.csv"
    csv.write_text("station,day,rain\na,1,2.0\na,2,\n", encoding="utf-8")
    add_dataset(csv, name="rain", root=root)
    steps = ProjectPaths(root).data_steps_dir
    steps.mkdir(parents=True, exist_ok=True)
    (steps / "rain.py").write_text(CODE, encoding="utf-8")
    auto_commit(root, subject="Steps", paths=[steps / "rain.py"])
    recipes.create_recipe("wet", datasets={"rain": "rain"}, outputs=["filled"], root=root, steps=[
        {"name": "filled", "run": "steps/rain.py:fill", "inputs": {"table": "rain"}}])
    assert recipes.run("wet", root=root)[0].succeeded
    return root


@pytest.fixture
def client(project: Path) -> TestClient:
    return TestClient(create_app(project_root=project))


def test_a_factor_is_bound_listed_accepted_and_unbound_through_the_routes(client: TestClient, project: Path) -> None:
    assert client.get(BASE).json() == []

    done = client.post(BASE, json={"factor": "Rainfall", "dataset": "wet/filled", "column": "rain", "units": "mm"})
    assert done.status_code == 200, done.text
    made = done.json()["result"]
    assert done.json()["commit_sha"] and made["id"].startswith("binding_")
    assert (made["factor"], made["dataset"], made["column"], made["units"]) == ("Rainfall", "wet/filled", "rain", "mm")
    assert made["statement"] == "Rainfall: column rain of wet/filled (mm)"
    assert (made["rung"], made["accepted"], made["column_present"]) == ("proposed", False, True)

    block = client.get("/api/provenance", params={"target": made["id"]})
    assert block.status_code == 200, block.text
    assert (block.json()["kind"], block.json()["name"]) == ("binding", "Rainfall: column rain of wet/filled (mm)")

    signed = client.post("/api/provenance/signoffs", json={"statement": "Accepted as the measure of rainfall",
                                                "target": made["id"], "role": "Lead modeller"})
    assert signed.status_code == 200, signed.text
    (listed,) = client.get(BASE).json()
    assert listed["id"] == made["id"] and listed["accepted"] is True and listed["rung"] == "signed-off"

    gone = client.delete(f"{BASE}/{made['id']}")
    assert gone.status_code == 200, gone.text
    assert gone.json()["result"]["id"] == made["id"] and client.get(BASE).json() == []


def test_binding_a_bound_factor_through_the_route_changes_its_binding_and_says_so(client: TestClient) -> None:
    first = client.post(BASE, json={"factor": "Rainfall", "dataset": "wet/filled", "column": "rain", "units": "mm"})
    made = first.json()["result"]
    assert made["changed"] is False
    signed = client.post("/api/provenance/signoffs", json={"statement": "Accepted as the measure of rainfall",
                                                "target": made["id"], "role": "Lead modeller"})
    assert signed.status_code == 200, signed.text

    again = client.post(BASE, json={"factor": "Rainfall", "dataset": "rain", "column": "rain", "units": "mm"})

    assert again.status_code == 200, again.text
    now = again.json()["result"]
    assert again.json()["commit_sha"] and (now["id"], now["changed"]) == (made["id"], True)
    assert (now["dataset"], now["statement"]) == ("rain", "Rainfall: column rain of rain (mm)")
    assert (now["rung"], now["accepted"]) == ("proposed", False)  # the acceptance was of the other data
    (listed,) = client.get(BASE).json()
    assert listed["id"] == made["id"] and listed["dataset"] == "rain" and "changed" not in listed

    same = client.post(BASE, json={"factor": "Rainfall", "dataset": "rain", "column": "rain", "units": "mm"})
    assert same.status_code == 422 and "is the binding already" in same.text and "nothing to change" in same.text


@pytest.mark.parametrize(("sent", "status", "said"), [
    ({"factor": "Nobody", "dataset": "wet/filled", "column": "rain"}, 404, "a binding is of a factor of the model"),
    ({"factor": "Rainfall", "dataset": "wet/nothing", "column": "rain"}, 422, "no dataset or recipe output"),
    ({"factor": "Rainfall", "dataset": "wet/filled", "column": "snow"}, 422, "has no column 'snow'"),
    ({"factor": "Rainfall", "dataset": "wet/filled"}, 422, "column"),
    ({"factor": "Rainfall", "dataset": "wet/filled", "column": "rain", "unit": "mm"}, 422, "unit"),
    ({"factor": "Rainfall", "dataset": "wet/filled", "column": "rain", "attribute": "sd:constant"}, 422,
     "Rainfall holds no 'sd:constant'"),  # latris#479: a value the factor doesn't hold
])
def test_a_binding_the_route_cannot_make_is_refused_in_words_and_nothing_is_written(
    client: TestClient, project: Path, sent: dict[str, str], status: int, said: str,
) -> None:
    refused = client.post(BASE, json=sent)
    assert refused.status_code == status, refused.text
    assert said in refused.text
    assert bindings.load(ProjectPaths(project)) == []


def test_removing_a_binding_that_is_not_there_is_not_found(client: TestClient) -> None:
    assert client.delete(f"{BASE}/binding_00000000000000000000000009").status_code == 404
